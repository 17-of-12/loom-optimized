#!/bin/bash
# serve_deck.sh <deck.json> <model-id> <memory_bytes> [label] [--no-test] [--probe-only]
#
# THE shared deck-swap tool for every strix-play window driver (L4 contract, docs/50 row
# 116). Canonical copy: loom-optimized:tools/serve_deck.sh — stage scripts copy THIS file
# (plus tools/c2/windowlib/registration_poll.py into a windowlib/ dir next to it); the
# per-campaign copies under tools/c2/apu-*/ are the frozen history of it, not sources.
#
# Point strix-play's loom-serve-apu at a deck / pool combination, restart it, verify, and
# put the previous units back if the new combination does not come up ready.
#
#   1. refuse unless the host is strix-play and both units exist
#   2. back up /etc/systemd/system/{loom-serve-apu,loom-pool-guard-apu}.service into
#      $HOME/deploy-backups/<name>.pre-<label>.<UTC>Z  (refuses to overwrite a backup)
#   3. render the new units (serve: Description/Documentation/--model/--memory_bytes;
#      guard: --model) — everything else in each file is preserved byte-for-byte
#   4. daemon-reload, restart the serve unit, restart the guard
#   5. poll /v1/status THROUGH THE SHARED POLLER
#      (windowlib/registration_poll.py): stop immediately on registration == ready (exit
#      0 path) or on the terminal registration == failed/refused (exit 10 path, the error
#      block pasted verbatim). The old inline loop waited out the full PROBE_TIMEOUT for a
#      failure the status object already stated — C2's arm B cost 921.7 s for a rejection
#      visible in ~4.6 s (apu-c2-20261211/REPORT.md §5). Then refuse a model whose compile
#      block reports errors, then run one real completion ("17 x 23" -> 391)
#   6. on any failure: restore the backups, restart, exit non-zero with the reason
#
# Profiling (F2 instrument, apu-refprofile-20261206 precedent): set PROF_FLAGS to a
# space-separated list of --flag=value tokens and they are APPENDED to the serve unit's
# ExecStart for that one serve only (the restore path reverts the pre-label unit, so the
# production serve never carries them). Off by default; every token must start with --.
#
# --probe-only (the load rehearsal): after the arm serves AND the completion probe passes,
# restore the pre-<label> units anyway, verify production is healthy again, and exit
# 0 with "OK-PROBE:". A window driver runs this BEFORE its measured block so the
# treatment arm's first-ever load never happens inside measured rounds (C1's arm wedged
# the iGPU on a launch-ABI drift and C2's arm was rejected by the command-schedule check;
# both were invisible to compile and L1, and both were found by card time). Exit codes:
#   0  OK / OK-PROBE (arm served, verified, and — for --probe-only — production restored)
#   1  abort (host, units, deck, lock, render)
#   2  usage / backup collision
#   3  render failed
#   4  the arm did not come up ready (FAILED / FAILED-PROBE; backups restored)
#   5  --probe-only: the arm was fine but the RESTORE did not come back healthy
#
# Env overrides (offline proofs and non-standard hosts): SERVE_UNIT, GUARD_UNIT,
# BACKUP_DIR, SERVE_DECK_LOCK, PROBE_TIMEOUT, PROBE_PORT_URL, WINDOW_REGISTRATION_POLL.
set -uo pipefail

DECK="${1:?usage: serve_deck.sh <deck.json> <model-id> <memory_bytes> [label] [--no-test] [--probe-only]}"
MODEL="${2:?model id, e.g. inkling-apu-pool64}"
MEM="${3:?memory_bytes, e.g. 32gib or 48gib}"
LABEL="${4:-change}"
NOTEST=0
PROBE_ONLY=0
for arg in "${@:5}"; do
  case "$arg" in
    --no-test)    NOTEST=1 ;;
    --probe-only) PROBE_ONLY=1 ;;
    *) echo "ABORT: unknown option '$arg' (only --no-test and --probe-only)"; exit 2 ;;
  esac
done
SERVE_UNIT=${SERVE_UNIT:-/etc/systemd/system/loom-serve-apu.service}
GUARD_UNIT=${GUARD_UNIT:-/etc/systemd/system/loom-pool-guard-apu.service}
URL=http://127.0.0.1:8402
BACKUP_DIR=${BACKUP_DIR:-$HOME/deploy-backups}
PROBE_TIMEOUT=${PROBE_TIMEOUT:-900}
PROBE_PORT_URL=${PROBE_PORT_URL:-$URL}
export PROF_FLAGS="${PROF_FLAGS:-}"
if [ -n "$PROF_FLAGS" ]; then
  for _t in $PROF_FLAGS; do
    case "$_t" in --*) : ;; *) echo "ABORT: PROF_FLAGS token '$_t' must be a --flag=value"; exit 2 ;; esac
  done
fi
# The shared fail-fast poller: one implementation for every driver (L4 contract).
SELF_DIR=$(cd "$(dirname "$0")" && pwd)
REGISTRATION_POLL=${WINDOW_REGISTRATION_POLL:-$SELF_DIR/windowlib/registration_poll.py}
[ -f "$REGISTRATION_POLL" ] || { echo "ABORT: shared poller missing at $REGISTRATION_POLL (set WINDOW_REGISTRATION_POLL; stage windowlib/registration_poll.py next to serve_deck.sh)"; exit 2; }

[ "$(hostname)" = "strix-play" ] || { echo "ABORT: not strix-play ($(hostname))"; exit 2; }
command -v systemctl >/dev/null || { echo "ABORT: no systemctl"; exit 2; }
sudo -n true 2>/dev/null || { echo "ABORT: no passwordless sudo"; exit 2; }
[ -f "$DECK" ] || { echo "ABORT: deck $DECK does not exist"; exit 2; }
[ -f "$SERVE_UNIT" ] && [ -f "$GUARD_UNIT" ] || { echo "ABORT: unit files missing"; exit 2; }
case "$MEM" in *[!0-9gibGIB]*) echo "ABORT: bad memory_bytes '$MEM'"; exit 2 ;; esac

# Serialize deck swaps across processes: concurrent invocations restart the same
# unit in the same second, which tripped an amdgpu ring timeout + MODE2 GPU reset
# (apu-l2-bisect-20261204 double-orchestrator incident, 2026-12-04T16:06Z,
# dmesg [864769-864770]). The backup-name check alone does not prevent this.
LOCKFILE="${SERVE_DECK_LOCK:-$HOME/.serve-deck-loom-serve-apu.lock}"
exec 9>"$LOCKFILE" || { echo "ABORT: cannot create lock $LOCKFILE"; exit 2; }
flock -n 9 || { echo "ABORT: another serve_deck.sh holds $LOCKFILE"; exit 2; }

TS=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$BACKUP_DIR"
BK_SERVE="$BACKUP_DIR/loom-serve-apu.service.pre-$LABEL.$TS"
BK_GUARD="$BACKUP_DIR/loom-pool-guard-apu.service.pre-$LABEL.$TS"
for f in "$BK_SERVE" "$BK_GUARD"; do
  [ -e "$f" ] && { echo "ABORT: $f already exists (a backup is never overwritten)"; exit 2; }
done
sudo -n cat "$SERVE_UNIT" > "$BK_SERVE" || { echo "ABORT: cannot read $SERVE_UNIT"; exit 2; }
sudo -n cat "$GUARD_UNIT" > "$BK_GUARD" || { echo "ABORT: cannot read $GUARD_UNIT"; exit 2; }
sudo -n chmod 644 "$BK_SERVE" "$BK_GUARD"
( cd "$BACKUP_DIR" && sha256sum "$(basename "$BK_SERVE")" "$(basename "$BK_GUARD")" > "shas.pre-$LABEL.$TS" )
echo "backups: $BK_SERVE"
echo "         $BK_GUARD"

# ---- render --------------------------------------------------------------------
NEW_SERVE=$(mktemp); NEW_GUARD=$(mktemp)
python3 - "$BK_SERVE" "$BK_GUARD" "$DECK" "$MEM" "$MODEL" "$NEW_SERVE" "$NEW_GUARD" <<'PY' || { echo "ABORT: render failed"; exit 3; }
import os, re, sys
serve_src, guard_src, deck, mem, model, serve_dst, guard_dst = sys.argv[1:8]
prof = os.environ.get("PROF_FLAGS", "").strip()

s = open(serve_src).read()
s = re.sub(r"(?m)^Description=.*$", f"Description=loom-serve 0.3.0 on gfx1151 ({model}, deck {model})", s, count=1)
s = re.sub(r"(?m)^Documentation=.*$", f"Documentation=file://{deck}", s, count=1)
def fix_exec(m):
    line = m.group(0)
    line = re.sub(r"--model=\S+", f"--model={deck}", line, count=1)
    line = re.sub(r"--memory_bytes=\S+", f"--memory_bytes={mem}", line, count=1)
    if prof:
        line = line.rstrip() + " " + prof
    return line
s, n = re.subn(r"(?m)^ExecStart=.*$", fix_exec, s, count=1)
assert n == 1 and f"--model={deck}" in s and f"--memory_bytes={mem}" in s, "serve ExecStart not rewritten"
open(serve_dst, "w").write(s)

g = open(guard_src).read()
g2, n = re.subn(r"(?<=--model )\S+", model, g, count=1)
assert n == 1, "guard --model not rewritten"
open(guard_dst, "w").write(g2)
PY

echo "--- new serve ExecStart:";  grep -E "^ExecStart=" "$NEW_SERVE"
echo "--- new guard ExecStart:";  grep -E "^ExecStart=" "$NEW_GUARD"

apply_and_verify() {
  sudo -n cp "$NEW_SERVE" "$SERVE_UNIT" || return 1
  sudo -n cp "$NEW_GUARD" "$GUARD_UNIT" || return 1
  sudo -n chmod 644 "$SERVE_UNIT" "$GUARD_UNIT"
  sudo -n systemctl daemon-reload
  sudo -n systemctl restart loom-serve-apu || { echo "FAIL: systemctl restart"; return 1; }
  local t0=$(date +%s)
  # THE shared fail-fast poll: ready -> 0, terminal failed/refused -> 10 (error block
  # pasted by the poller), timeout/unreachable -> 1. Never waits out PROBE_TIMEOUT for a
  # state the server has already decided (docs/50 row 116: C2 lost 921.7 s to this).
  python3 "$REGISTRATION_POLL" --url "$PROBE_PORT_URL" --model "$MODEL" \
    --timeout "$PROBE_TIMEOUT" --interval 3
  local prc=$?
  if [ "$prc" -ne 0 ]; then
    echo "FAIL: registration poll rc=$prc after $(( $(date +%s) - t0 ))s"
    [ "$prc" -eq 10 ] && echo "FAIL: TERMINAL rejection — the error block above IS the reason; the arm will not load at any --memory_bytes"
    return 1
  fi
  echo "ready t=$(( $(date +%s) - t0 ))s"

  local comp
  comp=$(curl -s -m 5 "$PROBE_PORT_URL/v1/status" | python3 -c '
import json,sys
d=json.load(sys.stdin)
model=sys.argv[1]
for m in d.get("data",[]):
    if m.get("id")==model:
        c=(m.get("loom") or {}).get("compilation") or {}
        limit=""
        for p in (((d.get("server") or {}).get("resources") or {}).get("pools") or []):
            limit=(p.get("memory") or {}).get("retained",{}).get("limit_bytes","")
            break
        print(m.get("context_length"), c.get("commands"), c.get("kernels"), c.get("errors"), limit)
        break
else:
    print("missing")' "$MODEL" 2>/dev/null)
  echo "status ctx/commands/kernels/errors/pool_limit_bytes: $comp"
  [ "$comp" != "missing" ] && [ -n "$comp" ] || { echo "FAIL: model not in /v1/status"; return 1; }
  set -- $comp
  [ "$4" = "0" ] || { echo "FAIL: $4 compile errors"; curl -s -m 5 "$PROBE_PORT_URL/v1/status" | head -c 1500; return 1; }

  if [ "$NOTEST" = "1" ]; then echo "probe skipped (--no-test)"; return 0; fi
  local answer
  answer=$(python3 - "$MODEL" "$PROBE_PORT_URL" <<'PY'
import json,sys,urllib.request
model,url=sys.argv[1],sys.argv[2]
body={"model":model,"messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],
      "max_tokens":64,"temperature":0.0,"stream":False}
req=urllib.request.Request(url+"/v1/chat/completions",data=json.dumps(body).encode(),
                           headers={"Content-Type":"application/json"})
d=json.load(urllib.request.urlopen(req,timeout=600))
print(((d.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
PY
) || { echo "FAIL: completion probe errored"; return 1; }
  echo "completion probe: 17 x 23 -> '${answer}'"
  case "$answer" in *391*) return 0 ;; *) echo "FAIL: model did not answer 391"; return 1 ;; esac
}

restore() {
  echo "REVERTING to the pre-$LABEL units" >&2
  sudo -n cp "$BK_SERVE" "$SERVE_UNIT"; sudo -n cp "$BK_GUARD" "$GUARD_UNIT"
  sudo -n systemctl daemon-reload
  sudo -n systemctl restart loom-serve-apu >/dev/null 2>&1
  sleep 20
  sudo -n systemctl restart loom-pool-guard-apu >/dev/null 2>&1
}

wait_prod_healthy() {   # --probe-only: production must be back up before we say OK
  local i
  for i in $(seq 1 60); do
    curl -fsS -m 3 "$PROBE_PORT_URL/health" >/dev/null 2>&1 && return 0
    sleep 3
  done
  return 1
}

if apply_and_verify; then
  rm -f "$NEW_SERVE" "$NEW_GUARD"
  sudo -n systemctl restart loom-pool-guard-apu >/dev/null 2>&1   # pick up the new --model
  if [ "$PROBE_ONLY" = "1" ]; then
    echo "probe-only: arm served and verified; restoring the pre-$LABEL units"
    restore
    if wait_prod_healthy; then
      echo "OK-PROBE: $MODEL loaded, verified (registration ready + completion 391), production restored"
      exit 0
    fi
    echo "FAILED-PROBE: the arm was fine but production did not come back healthy within 180s — manual intervention required"
    exit 5
  fi
  echo "OK: $MODEL served at --memory_bytes=$MEM from $DECK"
  exit 0
fi
rm -f "$NEW_SERVE" "$NEW_GUARD"
restore
if [ "$PROBE_ONLY" = "1" ]; then
  echo "FAILED-PROBE: reverted to the pre-$LABEL units (the arm did not load; the reason is above)"
else
  echo "FAILED: reverted to the pre-$LABEL units"
fi
exit 4