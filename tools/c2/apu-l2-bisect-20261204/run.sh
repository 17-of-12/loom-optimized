#!/bin/bash
# run.sh — orchestration for the apu-l2-bisect-20261204 window on strix-play.
#
# Order (PLAN.md §2, §5, §6):
#   init -> preflight -> [serve A, run A] -> [serve B, run B] -> [serve D, run D]
#   -> [serve BD, run BD] -> gate -> (if STEP-5 TRIGGER: serve A, l2r A 2k/32k/180k,
#   serve BD, l2r BD 2k/32k/180k, gate) -> final gate -> serve restore -> restore-check.
#
# Failure paths: every serve_deck.sh restores the previous units itself on failure;
# the EXIT trap performs the final production restore (once) no matter how this
# script dies, so the box is never left on a non-production arm. A failed restore
# is the first line of the report.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
DRIVER="python3 $HERE/driver.py"
LOG="$HERE/data/run-orchestration.log"
mkdir -p "$HERE/data"
RESTORED=0

final_restore() {
  if [ "$RESTORED" = "1" ]; then
    echo "=== trap: production already restored, skipping duplicate" >>"$LOG"
    return
  fi
  echo "=== trap/final: restoring production $(date -u +%FT%TZ)" >>"$LOG"
  $DRIVER serve --what restore >>"$LOG" 2>&1 || echo "RESTORE SERVE FAILED" >>"$LOG"
  $DRIVER restore-check >>"$LOG" 2>&1 || echo "RESTORE-CHECK FAILED" >>"$LOG"
  python3 "$HERE/gate.py" >>"$LOG" 2>&1 || true
}
trap final_restore EXIT

{
  echo "=== apu-l2-bisect-20261204 orchestration start $(date -u +%FT%TZ) pid $$"
  $DRIVER init || { echo "INIT FAILED"; exit 1; }
  $DRIVER preflight || { echo "PREFLIGHT FAILED"; exit 1; }

  # ---- step 2: the bisect (hard deadline inside the driver: 2026-12-04T16:00:00Z)
  for arm in A B D BD; do
    $DRIVER serve --what "$arm" || { echo "SERVE $arm FAILED — aborting to trap"; exit 1; }
    $DRIVER run --arm "$arm" || echo "run $arm incomplete (deadline or error)"
  done
  python3 "$HERE/gate.py" || echo "gate (bisect) failed"

  # ---- step 5: conditional on the R4 trigger (hard deadline 2026-12-05T05:00:00Z)
  if grep -q "STEP-5 TRIGGER" "$HERE/data/GATE.txt"; then
    echo "=== step 5 triggered"
    $DRIVER serve --what A || { echo "SERVE A (step5) FAILED — aborting to trap"; exit 1; }
    for depth in 2k 32k 180k; do
      $DRIVER l2r --arm A --depth "$depth" || echo "l2r A $depth incomplete"
    done
    $DRIVER serve --what BD || { echo "SERVE BD (step5) FAILED — aborting to trap"; exit 1; }
    for depth in 2k 32k 180k; do
      $DRIVER l2r --arm BD --depth "$depth" || echo "l2r BD $depth incomplete"
    done
  fi

  python3 "$HERE/gate.py" || echo "final gate failed"

  # ---- restore (the normal path; the trap skips it after this)
  $DRIVER serve --what restore || { echo "RESTORE SERVE FAILED"; exit 1; }
  $DRIVER restore-check || { echo "RESTORE-CHECK FAILED"; exit 1; }
  RESTORED=1
  python3 "$HERE/gate.py" || true
  echo "=== orchestration done $(date -u +%FT%TZ)"
} >>"$LOG" 2>&1
