#!/bin/bash
# resume.sh — single-instance resume for apu-l2-bisect-20261204 after the
# 16:02-16:10Z double-orchestrator incident. Arms A and B are already complete
# (12 graded requests, verified: correct live sha per arm, probe sha pinned,
# content "391" in every cell). This runs the remainder of PLAN.md §2 (arms D,
# BD), the gate, the conditional §5 step, and the §6 restore — same trap
# semantics as run.sh. Must be the ONLY driver process on the box.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
DRIVER="python3 $HERE/driver.py"
LOG="$HERE/data/resume-orchestration.log"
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
  echo "=== apu-l2-bisect-20261204 RESUME start $(date -u +%FT%TZ) pid $$"
  # exactly one of run.sh/resume.sh may be alive
  if pgrep -f "apu-l2-bisect-20261204/(run|resume)\.sh" | grep -v "^$$\$" | grep -q .; then
    echo "ABORT: another orchestrator is alive"
    exit 2
  fi
  for arm in D BD; do
    $DRIVER serve --what "$arm" || { echo "SERVE $arm FAILED — aborting to trap"; exit 1; }
    $DRIVER run --arm "$arm" || echo "run $arm incomplete (deadline or error)"
  done
  python3 "$HERE/gate.py" || echo "gate (bisect) failed"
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
  $DRIVER serve --what restore || { echo "RESTORE SERVE FAILED"; exit 1; }
  $DRIVER restore-check || { echo "RESTORE-CHECK FAILED"; exit 1; }
  RESTORED=1
  python3 "$HERE/gate.py" || true
  echo "=== RESUME done $(date -u +%FT%TZ)"
} >>"$LOG" 2>&1
