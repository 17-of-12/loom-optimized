#!/usr/bin/env bash
# run.sh — apu-rebase-l2-20261207 orchestrator (on strix-play).
#
#   preflight -> serve A -> run A (2k,32k,180k) -> serve B -> run B (2k,32k,180k)
#   -> restore A -> gate.py
#
# Single instance: a second launch refuses instead of restarting the unit twice in one
# second (the apu-l2-bisect-20261204 double-orchestrator incident). The restore safety
# net lives in driver.py (atexit + SIGINT/SIGTERM -> serve the production deck), and
# serve_deck.sh reverts its own unit backups whenever a serve fails to come up ready.
#
#   usage: ./run.sh            (refuses if a driver is already running)
#          ./run.sh --detach   (background + return immediately)
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
DRIVER="$HERE/driver.py"
LOG="$HERE/run.log"
mkdir -p "$HERE/data"

DETACH=0
[ "${1:-}" = "--detach" ] && DETACH=1

if pgrep -f "python3 $DRIVER" >/dev/null 2>&1; then
  echo "another driver is already running: $(pgrep -f "python3 $DRIVER" | tr '\n' ' ')" >&2
  echo "refusing to start a second one (serve_deck.sh would also refuse on its lock)" >&2
  exit 2
fi

if [ "$DETACH" = "1" ]; then
  setsid python3 "$DRIVER" runall >>"$LOG" 2>&1 &
  echo "launched: $DRIVER runall (pid $!), log $LOG"
else
  exec python3 "$DRIVER" runall 2>&1 | tee -a "$LOG"
fi
