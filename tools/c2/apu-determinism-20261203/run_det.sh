#!/bin/bash
# run_det.sh — the apu-determinism-20261203 window on strix-play (runs ON the box, in this
# directory: $HOME/apu-determinism-20261203).
#
# Sequence (PLAN.md §2): baseline -> preflight cap8 -> makecap0 -> fit -> smoke(S0) ->
# S-depth -> S-cache8 [cap8] -> serve cap0 -> preflight cap0 -> S-cache0 [cap0] -> serve
# production -> preflight cap8 -> S-replay -> S-order-alone -> S-order-aside [cap8] ->
# verify A -> diff -> cost. Every step has a hard timeout; the EXIT trap re-serves the
# production deck and re-verifies arm A whenever any step fails, so a failure can never
# leave the service on the cap0 deck (or on a half-swapped unit). serve_deck.sh itself
# backs up the units before each swap and auto-reverts on probe failure.
#
#   usage: PLAN_COMMIT=<git commit of the pre-registration> ./run_det.sh
#
# Data: data/ under this directory. The matrix is data/matrix.txt.
set -uo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
cd "$DIR"
PROD_DECK="$HOME/loom-decks/inkling-apu-pool64.json"
CAP0_DECK="$HOME/loom-decks/inkling-apu-pool64-cap0.json"
LOG="$DIR/data/run.log"
mkdir -p "$DIR/data"
RESTORED=0
restore_prod() {
  [ "$RESTORED" = 1 ] && return
  RESTORED=1
  echo "[$(date -u +%FT%TZ)] TRAP: restoring production (cap8 deck)" | tee -a "$LOG"
  timeout 1000 bash "$DIR/serve_deck.sh" "$PROD_DECK" inkling-apu-pool64 64gib det-trap-restore >>"$LOG" 2>&1 || true
  timeout 900 python3 "$DIR/det.py" --phase verify --expect A >>"$LOG" 2>&1 || \
    echo "[$(date -u +%FT%TZ)] TRAP: verify[A] after restore FAILED — operator attention" | tee -a "$LOG"
}
trap 'rc=$?; if [ "$rc" -ne 0 ]; then restore_prod; fi' EXIT
step() { # step <label> <timeout> <cmd...>
  local label="$1" tmo="$2"; shift 2
  echo "[$(date -u +%FT%TZ)] STEP $label (timeout ${tmo}s)" | tee -a "$LOG"
  timeout "$tmo" "$@" >>"$LOG" 2>&1
  local rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "[$(date -u +%FT%TZ)] FAIL $label rc=$rc (last 25 log lines:)" | tee -a "$LOG"
    tail -25 "$LOG" | tee -a "$LOG"
    exit 1
  fi
}

echo "[$(date -u +%FT%TZ)] window start; pre-registration commit: ${PLAN_COMMIT:-UNSET}" | tee -a "$LOG"
python3 - "$DIR" "${PLAN_COMMIT:-UNSET}" >>"$LOG" 2>&1 <<'PY' || exit 1
import json, sys, time
d, commit = sys.argv[1], sys.argv[2]
with open(d + "/data/records.jsonl", "a") as fh:
    json.dump({"rec": "window-start", "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "plan_commit": commit}, fh)
    fh.write("\n")
print("window-start recorded")
PY
step baseline      120  python3 "$DIR/det.py" --phase baseline
step preflight-cap8 300 python3 "$DIR/det.py" --phase preflight --expect A --cap 8
step makecap0       120 python3 "$DIR/det.py" --phase makecap0
step fit            900 python3 "$DIR/det.py" --phase fit
step metrics-start  120 python3 "$DIR/det.py" --phase metrics --label pre-depth
step smoke           600 python3 "$DIR/det.py" --phase smoke
# ---- cap8 graded sets (production deck, unchanged) --------------------------------
step run-depth     3600 python3 "$DIR/det.py" --phase run --set depth --cap 8
step run-cache8    3600 python3 "$DIR/det.py" --phase run --set cache8 --cap 8
step metrics-cache8-end 120 python3 "$DIR/det.py" --phase metrics --label cache8-end
# ---- swap to cap0 (the only deck field that varies: prefix_cache_capacity 8 -> 0) --
step serve-cap0    1000 bash "$DIR/serve_deck.sh" "$CAP0_DECK" inkling-apu-pool64 64gib det-cap0
step preflight-cap0 300 python3 "$DIR/det.py" --phase preflight --expect A --cap 0
step metrics-cap0-start 120 python3 "$DIR/det.py" --phase metrics --label cap0-start
step run-cache0    3600 python3 "$DIR/det.py" --phase run --set cache0 --cap 0
step metrics-cap0-end 120 python3 "$DIR/det.py" --phase metrics --label cap0-end
# ---- restore production (cap8) and run the remaining cap8 sets --------------------
step serve-cap8    1000 bash "$DIR/serve_deck.sh" "$PROD_DECK" inkling-apu-pool64 64gib det-restore
step preflight-cap8b 300 python3 "$DIR/det.py" --phase preflight --expect A --cap 8
step metrics-cap8-restored 120 python3 "$DIR/det.py" --phase metrics --label cap8-restored
step run-replay    3600 python3 "$DIR/det.py" --phase run --set replay --cap 8
step run-order-alone 3600 python3 "$DIR/det.py" --phase run --set order-alone --cap 8
step run-order-aside 3600 python3 "$DIR/det.py" --phase run --set order-aside --cap 8
step metrics-final 120 python3 "$DIR/det.py" --phase metrics --label final
# ---- final state + analysis (local; production is already on the production deck) --
step verify-A      900 python3 "$DIR/det.py" --phase verify --expect A
step diff          600 python3 "$DIR/det.py" --phase diff
step cost          600 python3 "$DIR/det.py" --phase cost
trap - EXIT
RESTORED=1
echo "[$(date -u +%FT%TZ)] determinism window done (production cap8 deck live, verified)" | tee -a "$LOG"
grep -m1 -E "R1|R3" "$DIR/data/matrix.txt" 2>/dev/null || true
exit 0
