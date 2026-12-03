#!/bin/bash
# run_l2.sh — the L2 window on strix-play: run arm A (already live), swap to arm B, run arm B,
# diff (local), restore production arm A, verify. Every step has a hard timeout; the EXIT trap
# restores production + verifies whenever any step fails, so a failure can never leave the
# service on arm B (or on a half-swapped unit).
#
#   usage: ./run_l2.sh     (from the box, in this directory)
#
# Data: data/ under this directory. The diff verdict is data/L2-DIFF.txt.
set -uo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
cd "$DIR"
PROD_DECK="$HOME/loom-decks/inkling-apu-pool64.json"
ARM_B_DECK="$HOME/loom-decks/inkling-apu-pool64-spanl1lds.json"
LOG="$DIR/data/run.log"
mkdir -p "$DIR/data"
RESTORED=0
restore_prod() {
  [ "$RESTORED" = 1 ] && return
  RESTORED=1
  echo "[$(date -u +%FT%TZ)] TRAP: restoring production (arm A)" | tee -a "$LOG"
  timeout 1000 bash "$DIR/serve_deck.sh" "$PROD_DECK" inkling-apu-pool64 64gib l2-restore >>"$LOG" 2>&1 || true
  timeout 900 python3 "$DIR/l2.py" --phase verify --expect A >>"$LOG" 2>&1 || \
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

step baseline      120  python3 "$DIR/l2.py" --phase baseline
step preflight-A   300  python3 "$DIR/l2.py" --phase preflight --expect A
step smoke-A       900  python3 "$DIR/l2.py" --phase smoke
step run-A         7200 python3 "$DIR/l2.py" --phase run --arm A
step serve-B       1000 bash "$DIR/serve_deck.sh" "$ARM_B_DECK" inkling-apu-pool64-spanl1lds 64gib l2-armB
step preflight-B   300  python3 "$DIR/l2.py" --phase preflight --expect B
step run-B         7200 python3 "$DIR/l2.py" --phase run --arm B
step diff          900  python3 "$DIR/l2.py" --phase diff
# the diff is local; production goes back to arm A whether or not it was clean
step serve-A       1000 bash "$DIR/serve_deck.sh" "$PROD_DECK" inkling-apu-pool64 64gib l2-restoreA
step verify-A      900  python3 "$DIR/l2.py" --phase verify --expect A
trap - EXIT
echo "[$(date -u +%FT%TZ)] L2 window done (production restored to arm A)" | tee -a "$LOG"
grep -m1 "verdict" "$DIR/data/L2-DIFF.txt" 2>/dev/null || true
exit 0
