#!/usr/bin/env bash
# L1 runner for the C1 rel-bias-hoist pairs.
#
# Per shape: three emulator runs (one at a time; run_bridge.sh flocks):
#   1. base/spec.json            -> base/   outputs (pm/pl/po or part_acc/part_ml)
#   2. variant/spec_producer.json-> variant/ rel_bias.raw slab fill (output role)
#   3. variant/spec.json         -> variant/ outputs
#
# rc is the harness' (0 ok; 2 entry_not_found; 3 hsaco_missing; 4 spec error;
# 5 HIP/runtime error; 75 lock timeout). Nonzero rcs are recorded and reported.
set -u
QUAL=/home/austinsr/rocjitsu-venus
export PRESET=gfx1151
export HARNESS=$QUAL/guest/harness-gfx1151
export QUAL
RUN=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
# Campaign dir = parent of work/ (where this script lives); C1F_D overrides.
# Never a hard-coded worktree: the old c1f path made the runner (and check_l1.py,
# which inherited it) read another checkout's fixtures (investigation 2026-12-12).
D="${C1F_D:-$(cd "$(dirname "$0")/.." && pwd)}"
FIX=$D/work/fixtures
TIMEOUT=${TIMEOUT:-900}
RES=$D/work/results-l1

mkdir -p "$RES"
SHAPES=("$@")
if [ ${#SHAPES[@]} -eq 0 ]; then
  SHAPES=($(ls "$FIX" | sort))
fi

overall=0
for s in "${SHAPES[@]}"; do
  log=$RES/$s.log
  : > "$log"
  for specfile in base/spec.json variant/spec_producer.json variant/spec.json; do
    wd=$(dirname "$FIX/$s/$specfile")
    t0=$(date +%s)
    if timeout $((TIMEOUT + 60)) bash "$RUN" "$wd" "$FIX/$s/$specfile" "$TIMEOUT" >>"$log" 2>&1; then
      rc=0
    else
      rc=$?
    fi
    t1=$(date +%s)
    echo "rc=$rc shape=$s spec=$specfile secs=$((t1 - t0))" | tee -a "$log"
    if [ $rc -ne 0 ]; then overall=1; fi
  done
done
echo "runner overall rc=$overall (0 = all runs ok)"
exit $overall
