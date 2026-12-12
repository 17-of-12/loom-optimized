#!/bin/bash
# window.sh MODE [BASE] [ROUNDS_FILE] — the Part B card window for row 64 (W=64 padding).
#
#   MODE = abort           one (base, gemm) pair; used as the trap 29 abort test — the driver
#                          SIGTERMs this run mid-window and the evidence is the trap's own
#                          output (program sha read back == registered baseline, unit healthy).
#   MODE = gemm|gdn|both   the pre-registered measurement: 16 adjacent (base, variant) pairs
#                          per variant, appended live to rounds.jsonl.
#
# One measurement = verify the package's program sha is a registered one -> stop
# loom-serve-apu -> rm + cp the arm's program (trap 38: never write through a hardlink) ->
# start the unit -> wait for /health -> one streaming decode probe -> record the sha read
# back from the package. The rule, the workload and the probe hash come from
# preregistration.json; the analysis is analyze.py's, unchanged.
#
# LOAD REHEARSAL + FAIL-FAST (L4 contract, docs/50 row 116):
#   * before the measured pairs, ONE cycle per variant runs as a probe (its record is
#     diverted to $W/probe-<variant>.jsonl, never to the measurement file): the treatment
#     arm's first-ever load must not happen inside a measured round.
#   * every cycle's unit start is watched by the SHARED poller
#     (tools/c2/windowlib/registration_poll.py, staged into $BASE/windowlib/) in the
#     background: a terminal registration rejection (failed/refused) ends the wait
#     immediately with the error block pasted, instead of burning the 180 s /health cap on
#     a state /health cannot describe (trap 50). The health loop and health_s are unchanged
#     on the success path.
set -u
MODE=${1:?abort|gemm|gdn|both}
BASE=${2:-/home/austinsr/loom-bench-20261210}
PKG=/home/austinsr/models/Inkling-attnv2-pool64
PORT=8402
W=$BASE/partB
D=$BASE/preregistration.json
[ -f "$D" ] || { echo "window.sh: $BASE/preregistration.json missing — run preregister.py first"; exit 2; }
[ -f "$BASE/probe.py" ] || { echo "window.sh: $BASE/probe.py missing"; exit 2; }
[ -f "$BASE/probe-spec.json" ] || { echo "window.sh: $BASE/probe-spec.json missing"; exit 2; }
mkdir -p "$W"
say() { echo "[$(date -Is)] $*" | tee -a "$W/window.log"; }

BASE_SHA=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["baseline"]["program_sha"])' "$D")
PAIRS_REG=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["protocol"]["pairs_per_variant"])' "$D")
case "$MODE" in
  abort)   ARMS="gemm"; PAIRS=1 ;;
  both)    ARMS="gemm gdn"; PAIRS=$PAIRS_REG ;;
  gemm|gdn) ARMS="$MODE"; PAIRS=$PAIRS_REG ;;
  *) echo "window.sh: bad MODE $1"; exit 2 ;;
esac
ROUNDS=${3:-$W/rounds.$MODE.jsonl}
ORIG_ROUNDS=$ROUNDS
touch "$ROUNDS"

# The shared fail-fast poller (L4 contract): one implementation, staged next to this tree.
REGISTRATION_POLL=${REGISTRATION_POLL:-$BASE/windowlib/registration_poll.py}
[ -f "$REGISTRATION_POLL" ] || { echo "window.sh: shared poller missing at $REGISTRATION_POLL — stage tools/c2/windowlib/registration_poll.py into $BASE/windowlib/ (L4 contract, docs/50 row 116)"; exit 2; }

known_sha() { case " $*" in *" $1 "*) return 0;; *) return 1;; esac; }
restore_ok=1
TRAPPED=
restore_production() {   # trap 29 — the only way this script may exit
  local want got i
  [ -f "$BASE/prog/base.loom" ] || { say "RESTORE: no staged base program"; restore_ok=0; return 1; }
  want=$(sha256sum "$BASE/prog/base.loom" | cut -d" " -f1)
  [ "$want" = "$BASE_SHA" ] || { say "RESTORE: staged base sha $want != registered $BASE_SHA"; restore_ok=0; return 1; }
  sudo systemctl stop loom-serve-apu >/dev/null 2>&1
  rm -f "$PKG/program/llm.loom"; cp "$BASE/prog/base.loom" "$PKG/program/llm.loom"
  got=$(sha256sum "$PKG/program/llm.loom" | cut -d" " -f1)
  if [ "$got" = "$BASE_SHA" ]; then
    say "RESTORE: $PKG/program/llm.loom sha read back $got (== registered baseline)"
  else
    say "RESTORE FAILED: sha $got != $BASE_SHA"; restore_ok=0
  fi
  sudo systemctl start loom-serve-apu >/dev/null 2>&1
  for i in $(seq 1 180); do curl -fsS -m 3 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && break; sleep 1; done
  if curl -fsS -m 5 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
    say "RESTORE: unit healthy after ${i}s"
  else
    say "RESTORE: unit not healthy"; restore_ok=0
  fi
  local jn
  jn=$(timeout 30 sudo -n journalctl -k --since "-3h" 2>/dev/null | grep -icE "amdgpu|kfd|gpu|hang|reset" || true)
  say "RESTORE: gpu/amdgpu/kfd journal lines in the last 3h: ${jn:-unknown}"
  return $restore_ok
}
trap 'rc=$?; [ -n "$TRAPPED" ] && exit $rc; TRAPPED=1; restore_production; \
     say "window exit rc=$rc restore_ok=$restore_ok"; exit $((rc==0 ? restore_ok : rc))' EXIT INT TERM

# cycle VARIANT ARM ROUND — one measurement of one arm, appended to $ROUNDS
cycle() {
  local v=$1 arm=$2 n=$3 src sha cur i out_p err_p prc health_s t0
  if [ "$arm" = base ]; then src=$BASE/prog/base.loom; else src=$BASE/prog/$v.loom; fi
  [ -f "$src" ] || { say "cycle $v/$arm#$n: missing $src"; return 1; }
  sha=$(timeout 20 sha256sum "$src" | cut -d" " -f1)
  cur=$(timeout 20 sha256sum "$PKG/program/llm.loom" 2>/dev/null | cut -d" " -f1)
  local known
  known=$(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print(" ".join([d["baseline"]["program_sha"]]+[x["program_sha"] for x in d["variants"].values()]))' "$D")
  known_sha "$cur" "$known" \
    || { say "cycle $v/$arm#$n: package program sha $cur is not a registered program — refusing to touch it"; return 1; }
  t0=$(date +%s%3N)
  sudo systemctl stop loom-serve-apu >/dev/null 2>&1
  for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
  pgrep -x loom-serve >/dev/null && { say "cycle $v/$arm#$n: loom-serve survives unit stop"; return 1; }
  rm -f "$PKG/program/llm.loom"; cp "$src" "$PKG/program/llm.loom"
  got=$(timeout 20 sha256sum "$PKG/program/llm.loom" | cut -d" " -f1)
  [ "$got" = "$sha" ] || { say "cycle $v/$arm#$n: installed sha $got != $sha"; return 1; }
  sudo systemctl start loom-serve-apu >/dev/null 2>&1
  health_s=-1
  # L4 fail-fast (docs/50 row 116): the shared poller runs in the background while we wait
  # for /health; a terminal registration rejection ends the wait immediately with the error
  # block pasted, instead of burning the 180 s health cap on a state /health cannot describe.
  local poll_out="$W/reg-poll-$v-$arm-$n.out" poll_rc="$W/reg-poll-$v-$arm-$n.rc" poll_pid=""
  rm -f "$poll_out" "$poll_rc"
  ( python3 "$REGISTRATION_POLL" --url "http://127.0.0.1:$PORT" --model-any \
      --timeout 600 --interval 3 > "$poll_out" 2>&1; echo $? > "$poll_rc" ) &
  poll_pid=$!
  for i in $(seq 1 180); do
    if curl -fsS -m 3 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then health_s=$i; break; fi
    if [ -f "$poll_rc" ] && [ "$(cat "$poll_rc" 2>/dev/null)" != 0 ]; then break; fi
    sleep 1
  done
  if [ "$health_s" -ge 0 ]; then kill "$poll_pid" 2>/dev/null; fi
  wait "$poll_pid" 2>/dev/null
  local prc; prc=$(cat "$poll_rc" 2>/dev/null || echo 1)
  if [ "$prc" = 10 ]; then
    say "cycle $v/$arm#$n: registration TERMINALLY rejected (shared poller rc=10):"
    sed 's/^/    /' "$poll_out" | tee -a "$W/window.log" >/dev/null
    return 1
  fi
  [ "$health_s" -ge 0 ] || { say "cycle $v/$arm#$n: unit never became healthy"; return 1; }
  out_p=$W/probe.json; err_p=$W/probe.err
  timeout 200 python3 "$BASE/probe.py" "$BASE/probe-spec.json" "http://127.0.0.1:$PORT" \
    >"$out_p" 2>"$err_p"
  prc=$?
  python3 - "$out_p" "$err_p" "$v" "$arm" "$n" "$got" "$health_s" "$(date -Is)" "$ROUNDS" <<'PY'
import json, sys
out_p, err_p, v, arm, n, sha, health, utc, rounds = sys.argv[1:10]
try:
    r = json.loads(open(out_p).read().strip().splitlines()[-1])
except Exception as exc:                       # probe crashed: record the failure, keep the round
    r = {"ok": False, "error": (open(err_p).read()[:200] or repr(exc))}
r.update({"variant": v, "arm": arm, "round": int(n), "program_sha": sha,
          "health_s": int(health), "utc": utc})
with open(rounds, "a") as fh:
    fh.write(json.dumps(r, sort_keys=True) + "\n")
PY
  say "cycle $v/$arm#$n ok in ${prc}ms-of-probe call; total $(( $(date +%s%3N) - t0 ))ms: $(head -c 170 "$out_p")"
}

say "window start MODE=$MODE arms=[$ARMS] pairs=$PAIRS rounds=$ROUNDS rule=$D"
# LOAD REHEARSAL (L4 contract, docs/50 row 116): one cycle per variant before the measured
# pairs, record diverted to probe-<variant>.jsonl. A probe failure stops the window before
# any measured round is spent on an arm that cannot load.
for v in $ARMS; do
  say "probe: $v load rehearsal (one cycle, record -> $W/probe-$v.jsonl)"
  ROUNDS="$W/probe-$v.jsonl"
  cycle "$v" "$v" 1 || { say "window: $v probe FAILED - the treatment arm cannot load; window stops before the measured pairs"; exit 1; }
  ROUNDS=$ORIG_ROUNDS
  say "probe: $v loaded, served one probe round, and is ready for the measured pairs"
done
for v in $ARMS; do
  for ((n=1; n<=PAIRS; n++)); do
    cycle "$v" base "$n" || { say "window: base cycle failed, stopping"; exit 1; }
    cycle "$v" "$v"  "$n" || { say "window: variant cycle failed, stopping"; exit 1; }
    sleep 2
  done
done
say "window complete: $(wc -l < "$ROUNDS") measurements in $ROUNDS"
exit 0
