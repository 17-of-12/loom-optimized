#!/usr/bin/env bash
# =============================================================================
# window.sh - NemoChonk prefix/draft card-window driver for strix-play.
#
# One invocation = one or more SERIALIZED deck windows (AGENTS.md: one loom-serve
# per device, so a card window is stop -> serve -> measure -> restore -> verify).
# For each requested deck:
#
#   preflight (once)   the loom03 binary/lib exist, every requested deck parses
#                      (check-decks.py), the two production units exist, sudo -n works
#   snapshot (once)    copy /etc/systemd/system/{loom-serve,loom-pool-guard}-apu.service
#                      and hash llm.loom / storage.loom / the production deck, then
#                      compare against the recorded pins 7f5aefe6 / 8d386b65 / 6db07d0a.
#                      A mismatch aborts before anything is stopped
#                      (--allow-sha-mismatch overrides; nothing is ever rewritten).
#   stop Inkling       loom-pool-guard-apu, then loom-serve-apu; wait for :8402 free
#   start NemoChonk    setsid nohup /home/austinsr/loom03/bin/loom-serve
#                        --device=<uri> --model=<deck.json> --pool_backing=elastic
#                        --listen=127.0.0.1:8402       (exact PID -> <run>/serve.pid)
#   wait ready         poll http://127.0.0.1:8402/v1/models; abort if the PID dies
#   measure            client.py --mode prefix -> <run>/prefix.json  (bounded sequence)
#                      client.py --mode draft  -> <run>/draft.json   (warm-up + 2 probes)
#   stop NemoChonk     kill the recorded PID only (never pkill); SIGTERM then SIGKILL
#   restore Inkling    start both units, wait for ready, probe "17 x 23" -> 391
#
# The restore path runs on EVERY exit (EXIT/INT/TERM trap) and is idempotent, so an
# interrupt or a failed measurement still puts production back. Nothing is built on
# strix; the kit is used as it is. Logs and results go under $WORK
# (default /home/austinsr/nemochonk-prefix-test-20261219).
#
# Usage:
#   window.sh --decks all [--work DIR] [--kit DIR] [--skip-prefix] [--skip-draft]
#             [--limit N] [--dry-run] [--yes] [--allow-sha-mismatch]
#   window.sh --deck nemochonk-p16-d7 --deck nemochonk-p64-d7 --yes
#
# Exit codes: 0 every requested window ok, 1 a window or a restore failed,
#             2 usage or preflight refused.
# =============================================================================
set -u -o pipefail

# --------------------------------------------------------------- configuration
DEFAULT_WORK=/home/austinsr/nemochonk-prefix-test-20261219
LOOM_BIN=/home/austinsr/loom03/bin/loom-serve
LOOM_LIB=/home/austinsr/loom03/lib
SERVE_CWD=/home/austinsr/loom03
DEVICE='amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295'
LISTEN=127.0.0.1:8402
UNITS=(loom-serve-apu loom-pool-guard-apu)
UNIT_FILES=(/etc/systemd/system/loom-serve-apu.service
            /etc/systemd/system/loom-pool-guard-apu.service)
# Production artifacts with the pins the record holds (docs/APU-KNOBS-20261202.md,
# tools/c2/nemochonk-20261218/window-20261219/restore-eval.sh). Checked before Inkling
# is stopped; the window never rewrites them.
PRODUCTION_ARTIFACTS=(/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom
                      /home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom
                      /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json)
PRODUCTION_PINS=(7f5aefe6 8d386b65 6db07d0a)
INKLING_MODEL=inkling-apu-pool64-d3-rebased
INKLING_PROBE='What is 17 x 23? Reply with only the number.'
INKLING_EXPECT=391
READY_POLL_SECONDS=300           # NemoChonk cold activation is ~4.5 s; 300 s is the ceiling
INKLING_READY_POLL_SECONDS=180   # production Inkling restore budget (2 s per poll)
PORT_FREE_POLL_SECONDS=60

# --------------------------------------------------------------------- helpers
usage() { sed -n '2,40p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

die() { # die <code> <message> [detail...]
  local code=$1 message=$2; shift 2
  printf 'window.sh: %s\n' "$message" >&2
  while [ $# -gt 0 ]; do printf '  %s\n' "$1" >&2; shift; done
  exit "$code"
}

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }

is_number() { case "$1" in (''|*[!0-9]*) return 1;; (*) return 0;; esac; }

# write_json <file> key value [key value ...] - integer-looking values become numbers
write_json() {
  local out=$1; shift
  python3 - "$out" "$@" <<'PY' || die 1 "could not write $out"
import json, sys

out, pairs = sys.argv[1], sys.argv[2:]
if len(pairs) % 2:
    sys.exit("write_json needs key/value pairs")

def coerce(value):
    if value == "null":
        return None
    try:
        number = int(value)
    except ValueError:
        return value
    return number if str(number) == value else value

with open(out, "w") as fh:
    json.dump({pairs[i]: coerce(pairs[i + 1]) for i in range(0, len(pairs), 2)},
              fh, indent=1, sort_keys=True)
    fh.write("\n")
PY
}

# deck_fields <deck-file> -> "prefix_cache_capacity draft_depth" (empty on a bad file)
deck_fields() {
  python3 - "$1" <<'PY' 2>/dev/null || echo "- -"
import json, sys
definition = json.load(open(sys.argv[1]))["definition"]
print(definition["prefix_cache_capacity"], definition["draft_depth"])
PY
}

# ------------------------------------------------------------------- selftest
selftest() { # exercises the pure helpers without touching any service
  local root=${TMPDIR:-$SCRIPT_DIR/tmp} checks=0 failures=0
  mkdir -p "$root" || { echo "FAIL cannot create $root"; return 1; }
  local dir
  dir=$(mktemp -d "$root/window-selftest.XXXXXX") || { echo "FAIL mktemp"; return 1; }

  check() { # check <name> <exit code of the thing under test>
    checks=$((checks + 1))
    if [ "$2" = 0 ]; then
      printf 'ok   %s\n' "$1"
    else
      printf 'FAIL %s\n' "$1"
      failures=$((failures + 1))
    fi
  }

  # write_json: numbers stay numbers, "null" becomes JSON null, strings stay strings
  write_json "$dir/meta.json" deck nemochonk-p16-d7 ready_seconds 12 \
    model_id "" status ok prefix_cache_capacity 16 extra null
  python3 - "$dir/meta.json" <<'PY'
import json, sys
expected = {"deck": "nemochonk-p16-d7", "ready_seconds": 12, "model_id": "", "status": "ok",
            "prefix_cache_capacity": 16, "extra": None}
with open(sys.argv[1]) as fh:
    stored = json.load(fh)
assert stored == expected, stored
PY
  check "write_json types (int / empty string / null)" $?

  # an unwritable work dir must be loud (die), never silent
  local rc=0
  ( cd "$SCRIPT_DIR" && ./window.sh --work /proc/nope --decks all --yes >/dev/null 2>&1 ) || rc=$?
  check "unwritable --work exits non-zero (got $rc)" \
    "$( [ "$rc" -ge 1 ] && echo 0 || echo 1 )"

  # is_number
  local ok=0
  is_number 12 || ok=1; is_number 0 || ok=1
  is_number abc && ok=1; is_number "" && ok=1; is_number "1 2" && ok=1
  check "is_number accepts 12/0 and rejects abc/empty/'1 2'" $ok

  # deck_fields agrees with the deck file itself, and survives an unreadable file
  local deck=$SCRIPT_DIR/decks/nemochonk-p64-d7.json
  if [ -f "$deck" ]; then
    local fields want
    fields=$(deck_fields "$deck"); ok=0
    want=$(python3 - "$deck" <<'PY'
import json, sys
definition = json.load(open(sys.argv[1]))["definition"]
print(definition["prefix_cache_capacity"], definition["draft_depth"])
PY
)
    [ "$fields" = "$want" ] || ok=1
    check "deck_fields matches decks/nemochonk-p64-d7.json" $ok
    ok=0; deck_fields /proc/nope.json >/dev/null 2>&1 || ok=1
    check "deck_fields on an unreadable file does not crash" $ok
  fi

  # the argument surface, exercised by calling this script as a subprocess
  local args rc
  for args in "--bogus" "" "--decks nope --dry-run" "--decks all --skip-prefix --skip-draft" \
              "--decks all --limit abc"; do
    ( cd "$SCRIPT_DIR" && ./window.sh $args >/dev/null 2>&1 ); rc=$?
    checks=$((checks + 1))
    if [ "$rc" = 2 ]; then
      printf 'ok   arg "%s" -> usage/preflight exit 2\n' "${args:-<none>}"
    else
      printf 'FAIL arg "%s" returned %s, want 2\n' "${args:-<none>}" "$rc"
      failures=$((failures + 1))
    fi
  done

  rm -rf "$dir"
  printf 'window.sh selftest: %s (%s checks, %s failure(s))\n' \
    "$([ "$failures" = 0 ] && echo PASS || echo FAIL)" "$checks" "$failures"
  return "$([ "$failures" = 0 ] && echo 0 || echo 1)"
}

# ------------------------------------------------------------------------ args
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" 2>/dev/null && pwd) \
  || die 2 "cannot resolve the directory of ${BASH_SOURCE[0]}"
KIT=${SCRIPT_DIR}
WORK=${DEFAULT_WORK}
DECKS=""
LIMIT=""
SKIP_PREFIX=0
SKIP_DRAFT=0
DRY_RUN=0
SELFTEST=0
ASSUME_YES=0
ALLOW_SHA_MISMATCH=0

while [ $# -gt 0 ]; do
  case "$1" in
    --decks)      [ $# -ge 2 ] || die 2 "--decks needs a value"; DECKS=$2; shift 2;;
    --deck)       [ $# -ge 2 ] || die 2 "--deck needs a value"
                  DECKS=${DECKS:+$DECKS,}$2; shift 2;;
    --work)       [ $# -ge 2 ] || die 2 "--work needs a value"; WORK=$2; shift 2;;
    --kit)        [ $# -ge 2 ] || die 2 "--kit needs a value"; KIT=$2; shift 2;;
    --limit)      [ $# -ge 2 ] || die 2 "--limit needs a value"; LIMIT=$2; shift 2;;
    --skip-prefix) SKIP_PREFIX=1; shift;;
    --skip-draft)  SKIP_DRAFT=1; shift;;
    --dry-run)     DRY_RUN=1; shift;;
    --selftest)    SELFTEST=1; shift;;
    --yes|-y)      ASSUME_YES=1; shift;;
    --allow-sha-mismatch) ALLOW_SHA_MISMATCH=1; shift;;
    -h|--help)     usage; exit 0;;
    *)             die 2 "unknown argument: $1" "run window.sh --help";;
  esac
done

[ -d "$KIT" ] || die 2 "kit directory does not exist" "$KIT"
if [ "$SELFTEST" = 1 ]; then
  selftest
  exit $?
fi
[ -n "$DECKS" ] || { usage >&2; die 2 "no decks given" "--decks all | --decks a,b,c | --deck a --deck b"; }
if [ -n "$LIMIT" ]; then is_number "$LIMIT" || die 2 "--limit must be a non-negative integer" "got: $LIMIT"; fi
[ "$SKIP_PREFIX" = 1 ] && [ "$SKIP_DRAFT" = 1 ] && \
  die 2 "--skip-prefix and --skip-draft together measure nothing"
for required in "$KIT/client.py" "$KIT/check-decks.py" "$KIT/analyze.py"; do
  [ -f "$required" ] || die 2 "kit is missing $required"
done

# -------------------------------------------------------------- resolve decks
DECK_FILES=()
DECK_NAMES=()
add_deck() { # <name-or-path>
  local ref=$1 file=""
  if   [ -f "$ref" ];             then file=$ref
  elif [ -f "$KIT/decks/$ref.json" ]; then file=$KIT/decks/$ref.json
  elif [ -f "$ref.json" ];        then file=$ref.json
  else return 1
  fi
  DECK_FILES+=("$file")
  DECK_NAMES+=("$(basename "$file" .json)")
}

IFS=',' read -r -a REQUESTED <<< "$DECKS"
for ref in "${REQUESTED[@]}"; do
  ref=${ref//[[:space:]]/}
  [ -n "$ref" ] || continue
  if [ "$ref" = "all" ]; then
    shopt -s nullglob
    matches=("$KIT"/decks/*.json)
    shopt -u nullglob
    [ ${#matches[@]} -gt 0 ] || die 2 "--decks all matched nothing" "no files in $KIT/decks"
    for file in "${matches[@]}"; do
      DECK_FILES+=("$file"); DECK_NAMES+=("$(basename "$file" .json)")
    done
    break
  fi
  add_deck "$ref" || { available=$(cd "$KIT/decks" 2>/dev/null && ls *.json 2>/dev/null \
                                   | sed 's/\.json$//' | paste -sd, -)
                       die 2 "unknown deck '$ref'" "kit: $KIT/decks" \
                         "available: ${available:-<none>}"; }
done
[ ${#DECK_FILES[@]} -gt 0 ] || die 2 "no decks resolved"

# ------------------------------------------------------------------- preflight
preflight() { # returns 1 with one log line per problem
  local problems=0 path
  for path in "$LOOM_BIN" "$LOOM_LIB"; do
    [ -e "$path" ] || { log "PREFLIGHT missing $path"; problems=1; }
  done
  if [ -e "$LOOM_BIN" ] && [ ! -x "$LOOM_BIN" ]; then
    log "PREFLIGHT not executable: $LOOM_BIN"; problems=1
  fi
  [ -d "$SERVE_CWD" ] || { log "PREFLIGHT missing $SERVE_CWD"; problems=1; }
  command -v python3 >/dev/null 2>&1 || { log "PREFLIGHT missing python3"; problems=1; }
  command -v curl >/dev/null 2>&1    || { log "PREFLIGHT missing curl"; problems=1; }
  command -v ss >/dev/null 2>&1      || { log "PREFLIGHT missing ss (port check)"; problems=1; }
  for unit in "${UNITS[@]}"; do
    # systemd >= 250 treats the argument as a glob: pass "$unit.service"
    systemctl list-unit-files "$unit.service" 2>/dev/null | grep -q "^$unit" \
      || { log "PREFLIGHT systemd unit $unit not found"; problems=1; }
  done
  sudo -n true >/dev/null 2>&1 \
    || { log "PREFLIGHT sudo -n failed (systemctl start/stop needs it)"; problems=1; }
  local file dir
  for dir in $(printf '%s\n' "${DECK_FILES[@]}" | xargs -n1 dirname | sort -u); do
    python3 "$KIT/check-decks.py" --decks-dir "$dir" --quiet >/dev/null 2>&1 \
      || { log "PREFLIGHT check-decks.py rejected decks in $dir"; problems=1; }
  done
  return "$problems"
}

check_pins() { # report-only: compare the live hashes with the recorded pins
  local i actual pin bad=0
  for i in "${!PRODUCTION_ARTIFACTS[@]}"; do
    actual=$(sha256sum "${PRODUCTION_ARTIFACTS[$i]}" 2>/dev/null | awk '{print $1}')
    pin=${PRODUCTION_PINS[$i]}
    if [ -z "$actual" ]; then
      log "PIN ${PRODUCTION_ARTIFACTS[$i]} is missing (expected $pin...)"
      bad=1
    elif [ "${actual#"$pin"}" != "$actual" ]; then
      : # matches the recorded prefix
    else
      log "PIN ${PRODUCTION_ARTIFACTS[$i]} sha ${actual:0:8} != recorded pin ${pin}"
      bad=1
    fi
  done
  return "$bad"
}

snapshot_production() { # <dir>: copy unit files, record hashes, then check pins
  local dir=$1 file name
  mkdir -p "$dir" || die 2 "cannot create $dir"
  for file in "${UNIT_FILES[@]}"; do
    name=${file##*/}
    cp -p "$file" "$dir/$name" 2>/dev/null || log "snapshot: cannot read $file"
  done
  ( cd / && sha256sum "${PRODUCTION_ARTIFACTS[@]}" > "$dir/snapshot-shas.txt" ) 2>/dev/null \
    || log "snapshot: some artifacts are missing"
  systemctl is-active "${UNITS[@]}" > "$dir/snapshot-units.txt" 2>/dev/null || true
  if ! check_pins; then
    [ "$DRY_RUN" = 1 ] && return 0
    [ "$ALLOW_SHA_MISMATCH" = 1 ] && { log "snapshot: sha mismatch accepted (--allow-sha-mismatch)";
                                       return 0; }
    die 2 "production artifacts do not match the recorded pins" \
          "see $dir/snapshot-shas.txt" "re-run with --allow-sha-mismatch to proceed anyway"
  fi
  log "snapshot ok: $(tr '\n' ' ' < "$dir/snapshot-units.txt" 2>/dev/null)"
}

# --------------------------------------------------------------- serve control
SERVE_PID=""
RUN_DIR=""
RUN_PID=""
RESTORED=1

stop_serve() { # stop exactly the process whose pid we recorded - never pkill
  local pid=${1:-$SERVE_PID}
  [ -n "$pid" ] || return 0
  if ! kill -0 "$pid" 2>/dev/null; then
    log "pid $pid is already gone"
    [ "$pid" = "$SERVE_PID" ] && SERVE_PID=""
    return 0
  fi
  log "stopping NemoChonk pid $pid"
  kill "$pid" 2>/dev/null || true
  local i
  for i in $(seq 1 60); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
  done
  if kill -0 "$pid" 2>/dev/null; then
    log "pid $pid survived SIGTERM; sending SIGKILL"
    kill -9 "$pid" 2>/dev/null || true
  fi
  [ "$pid" = "$SERVE_PID" ] && SERVE_PID=""
  return 0
}

wait_port_free() {
  local i port=${LISTEN##*:}
  for i in $(seq 1 "$PORT_FREE_POLL_SECONDS"); do
    ss -ltnp 2>/dev/null | grep -q ":$port " || return 0
    sleep 1
  done
  log "port $port still listening after ${PORT_FREE_POLL_SECONDS}s"
  return 1
}

start_serve() { # <deck-file> <serve-log>; sets SERVE_PID
  local deck_file=$1 serve_log=$2
  # loom-serve is given a deck JSON through --model (exactly what the production unit
  # does); the working directory matters because decks resolve program paths relatively.
  cd "$SERVE_CWD" 2>/dev/null || { log "cannot cd to $SERVE_CWD"; return 1; }
  LD_LIBRARY_PATH=$LOOM_LIB setsid nohup "$LOOM_BIN" \
    --device="$DEVICE" --model="$deck_file" --pool_backing=elastic --listen="$LISTEN" \
    > "$serve_log" 2>&1 &
  SERVE_PID=$!
  echo "$SERVE_PID" > "$RUN_DIR/serve.pid"
  log "launched $LOOM_BIN --model=$deck_file pid=$SERVE_PID"
}

models_listed() { # 0 when /v1/lists a non-empty data array (the client's own gate;
  # a bare grep for '"ready"' or '"data"' false-positives on the empty list
  # {"object":"list","data":[]} and on 503 bodies containing the word ready)
  curl -s --max-time 3 "http://$LISTEN/v1/models" 2>/dev/null \
    | python3 -c 'import json,sys
try:
    data = json.load(sys.stdin).get("data")
except Exception:
    data = None
sys.exit(0 if data else 1)' 2>/dev/null
}

wait_ready() { # <pid> <seconds>; 0 when http://$LISTEN/v1/models lists a model
  local pid=$1 budget=$2 i
  for i in $(seq 1 "$budget"); do
    kill -0 "$pid" 2>/dev/null || { log "pid $pid died while waiting for ready"; return 1; }
    if models_listed; then
      return 0
    fi
    sleep 1
  done
  log "no model listed by http://$LISTEN/v1/models after ${budget}s"
  return 1
}

restore_inkling() { # start production, wait for ready, probe; writes $RUN_DIR/restore-*
  local budget=${1:-$INKLING_READY_POLL_SECONDS} out_dir=${2:-$WORK}
  local i=0 ready=0 poll_seconds=2
  sudo -n systemctl start loom-pool-guard-apu || log "restore: start loom-pool-guard-apu failed"
  sudo -n systemctl start loom-serve-apu      || log "restore: start loom-serve-apu failed"
  for i in $(seq 1 "$budget"); do
    if models_listed; then
      ready=1
      break
    fi
    sleep "$poll_seconds"
  done
  log "restore: units started, ready=$ready after ~$((i * poll_seconds))s"
  local probe=$out_dir/restore-probe.json verdict
  curl -s --max-time 90 "http://$LISTEN/v1/chat/completions" \
    -H 'Content-Type: application/json' \
    -d "{\"model\":\"$INKLING_MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"$INKLING_PROBE\"}],\"max_tokens\":128,\"temperature\":0}" \
    > "$probe" 2>/dev/null || true
  verdict=$(python3 - "$probe" "$INKLING_EXPECT" <<'PY' 2>/dev/null || echo "error parser failed"
import json, re, sys
path, expected = sys.argv[1], sys.argv[2]
try:
    with open(path) as fh:
        body = json.load(fh)
    content = (body.get("choices") or [{}])[0].get("message", {}).get("content") or ""
except Exception as exc:                                    # noqa: BLE001 - reported, not raised
    print(f"error {type(exc).__name__}: {exc}")
    sys.exit(0)
if re.search(re.escape(expected), str(content)):
    print(f"ok {content.strip()[:80]}")
else:
    print(f"mismatch {content.strip()[:80]}")
PY
)
  log "restore probe [$INKLING_PROBE] expected $INKLING_EXPECT: $verdict"
  {
    echo "restored_at_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "ready_after_seconds: $((i * poll_seconds))"
    echo "units: $(systemctl is-active "${UNITS[@]}" 2>&1 | paste -sd' ' -)"
    echo "probe_model: $INKLING_MODEL"
    echo "probe_prompt: $INKLING_PROBE"
    echo "probe_expected: $INKLING_EXPECT"
    echo "probe_verdict: $verdict"
  } > "$out_dir/restore.txt" 2>/dev/null || true
  case "$verdict" in ok*) return 0;; *) return 1;; esac
}

restore_window() { # idempotent per-window cleanup, wired to the EXIT trap
  [ "$RESTORED" = 1 ] && return 0
  RESTORED=1
  log "=== RESTORE (window cleanup) ==="
  stop_serve "${RUN_PID:-}"
  sleep 2
  restore_inkling "$INKLING_READY_POLL_SECONDS" "${RUN_DIR:-$WORK}" \
    || log "restore reported a problem; see ${RUN_DIR:-$WORK}/restore.txt"
  log "=== RESTORE DONE ==="
}

# ------------------------------------------------------------------ one window
run_window() { # <deck-name> <deck-file>; returns 0 only if serve, measure and restore all worked
  local deck=$1 deck_file=$2
  RUN_DIR=$WORK/run-$deck
  RUN_PID=""
  RESTORED=1
  local started status=ok ready_seconds="" model_id=""
  started=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  mkdir -p "$RUN_DIR" || { log "cannot create $RUN_DIR"; return 1; }
  trap 'restore_window' EXIT INT TERM
  log "=== WINDOW START deck=$deck work=$RUN_DIR ==="

  local deck_sha cap depth fields
  deck_sha=$(sha256sum "$deck_file" 2>/dev/null | awk '{print $1}')
  fields=$(deck_fields "$deck_file")
  read -r cap depth <<< "$fields"
  if [ -z "$deck_sha" ] || [ "$cap" = "-" ]; then
    log "deck $deck_file is unusable (no sha or unreadable definition)"
    write_json "$RUN_DIR/meta.json" deck "$deck" deck_file "$deck_file" status invalid_deck \
      started_utc "$started" finished_utc "$(date -u +%Y-%m-%dT%H:%M:%SZ)" || return 1
    trap - EXIT INT TERM
    return 1
  fi

  log "--- stop Inkling ---"
  sudo -n systemctl stop loom-pool-guard-apu || log "stop loom-pool-guard-apu failed"
  sudo -n systemctl stop loom-serve-apu      || log "stop loom-serve-apu failed"
  if ! wait_port_free; then
    status=port_busy
  else
    log "--- start NemoChonk on $LISTEN ---"
    local launch_at
    launch_at=$(date +%s)
    if start_serve "$deck_file" "$RUN_DIR/serve.log"; then
      RUN_PID=$SERVE_PID
      RESTORED=0
      if wait_ready "$SERVE_PID" "$READY_POLL_SECONDS"; then
        ready_seconds=$(( $(date +%s) - launch_at ))
        curl -s --max-time 10 "http://$LISTEN/v1/models" > "$RUN_DIR/models.json" 2>/dev/null || true
        model_id=$(python3 - "$RUN_DIR/models.json" <<'PY' 2>/dev/null || echo ""
import json, sys
try:
    print((json.load(open(sys.argv[1])).get("data") or [{}])[0].get("id", ""))
except Exception:
    print("")
PY
)
        log "ready in ${ready_seconds}s, model id: ${model_id:-<unknown>}"
      else
        status=not_ready
        tail -n 120 "$RUN_DIR/serve.log" > "$RUN_DIR/serve.tail.log" 2>/dev/null || true
      fi
    else
      status=launch_failed
    fi
  fi

  if [ "$status" = ok ] && { [ "$SKIP_PREFIX" = 0 ] || [ "$SKIP_DRAFT" = 0 ]; }; then
    local client_args=()
    if [ "$SKIP_PREFIX" = 0 ]; then
      client_args=(--mode prefix --deck "$deck" --out "$RUN_DIR/prefix.json")
      [ -n "$LIMIT" ] && client_args+=(--limit "$LIMIT")
      log "--- client ${client_args[*]} ---"
      python3 "$KIT/client.py" "${client_args[@]}" >> "$RUN_DIR/client.log" 2>&1 \
        || log "client (prefix) exited non-zero; see $RUN_DIR/client.log"
    fi
    if [ "$SKIP_DRAFT" = 0 ]; then
      log "--- client --mode draft --deck $deck ---"
      python3 "$KIT/client.py" --mode draft --deck "$deck" --out "$RUN_DIR/draft.json" \
        >> "$RUN_DIR/client.log" 2>&1 \
        || log "client (draft) exited non-zero; see $RUN_DIR/client.log"
    fi
  fi

  log "--- stop NemoChonk and restore Inkling ---"
  stop_serve "$RUN_PID"
  RUN_PID=""
  RESTORED=1
  if ! restore_inkling "$INKLING_READY_POLL_SECONDS" "$RUN_DIR" && [ "$status" = ok ]; then
    status=restore_unverified
  fi
  trap - EXIT INT TERM

  write_json "$RUN_DIR/meta.json" \
    deck "$deck" deck_file "$deck_file" deck_sha256 "$deck_sha" \
    prefix_cache_capacity "$cap" draft_depth "$depth" \
    status "$status" started_utc "$started" finished_utc "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    ready_seconds "${ready_seconds:-null}" model_id "$model_id" \
    serve_log "$RUN_DIR/serve.log" client_log "$RUN_DIR/client.log" || return 1
  log "=== WINDOW END deck=$deck status=$status -> $RUN_DIR ==="
  [ "$status" = ok ]
}

# -------------------------------------------------------------------------- main
if [ "$DRY_RUN" = 1 ]; then
  echo "DRY RUN - nothing is started, stopped, or written"
  echo "  host:  $(hostname)"
  echo "  kit:   $KIT"
  echo "  work:  $WORK"
  echo "  decks: ${DECK_NAMES[*]}"
  for file in "${DECK_FILES[@]}"; do
    printf '    %-40s sha=%s\n' "$(basename "$file")" \
      "$(sha256sum "$file" 2>/dev/null | awk '{print substr($1,1,12)}')"
  done
  echo "  per deck:"
  echo "    1. sudo -n systemctl stop ${UNITS[*]}"
  echo "    2. LD_LIBRARY_PATH=$LOOM_LIB setsid nohup $LOOM_BIN \\"
  echo "         --device=\$DEVICE --model=<deck.json> --pool_backing=elastic --listen=$LISTEN &"
  echo "       (pid -> $WORK/run-<deck>/serve.pid; ready poll ${READY_POLL_SECONDS}s)"
  echo "    3. python3 $KIT/client.py --mode prefix --deck <deck> --out ... [--limit N]"
  echo "       python3 $KIT/client.py --mode draft  --deck <deck> --out ..."
  echo "    4. kill <recorded pid>; sudo -n systemctl start ${UNITS[*]}; probe -> $INKLING_EXPECT"
  echo "  after all decks: python3 $KIT/analyze.py --run-dir $WORK --json $WORK/analysis.json"
  check_pins || true
  preflight || echo "  (preflight problems are listed above; dry run reports without failing)"
  exit 0
fi

mkdir -p "$WORK" || die 2 "cannot create $WORK"
LOG_FILE=$WORK/window-$(date -u +%Y%m%dT%H%M%SZ).log
exec > >(tee -a "$LOG_FILE") 2>&1
log "=== NEMOCHONK PREFIX TEST host=$(hostname) work=$WORK log=$LOG_FILE ==="
log "decks: ${DECK_NAMES[*]}"

if [ "$ASSUME_YES" != 1 ]; then
  printf 'Take a card window for [%s] on %s? [y/N] ' "${DECK_NAMES[*]}" "$(hostname)" >&2
  read -r answer || answer=""
  { [ "$answer" = "y" ] || [ "$answer" = "Y" ]; } || die 2 "aborted by operator"
fi

preflight || die 2 "preflight failed" "see the PREFLIGHT lines above"
snapshot_production "$WORK/preflight"

overall=0
for i in "${!DECK_NAMES[@]}"; do
  run_window "${DECK_NAMES[$i]}" "${DECK_FILES[$i]}" || overall=1
  if [ "$overall" = 1 ]; then
    log "window ${DECK_NAMES[$i]} failed; not running the remaining decks"
    break
  fi
done

log "=== ALL WINDOWS DONE exit=$overall ==="
if python3 "$KIT/analyze.py" --run-dir "$WORK" --json "$WORK/analysis.json" \
     > "$WORK/analysis.txt" 2>&1; then
  cat "$WORK/analysis.txt"
else
  log "analyze.py failed (see $WORK/analysis.txt)"
fi
exit "$overall"
