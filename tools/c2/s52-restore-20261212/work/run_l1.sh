#!/usr/bin/env bash
# L1 runner for the S52 q1-LDS-staging pair (2 arms, no producer).
# Per shape: base/spec.json then variant/spec.json under the rocjitsu emulator.
set -u
QUAL=/home/austinsr/rocjitsu-venus
export PRESET=gfx1151
export HARNESS=$QUAL/guest/harness-gfx1151
export QUAL
RUN=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
D=/home/austinsr/wt/s52r/tools/c2/s52-restore-20261212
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
  for arm in base variant; do
    wd=$FIX/$s/$arm
    t0=$(date +%s)
    if timeout $((TIMEOUT + 60)) bash "$RUN" "$wd" "$FIX/$s/$arm/spec.json" "$TIMEOUT" >>"$log" 2>&1; then
      rc=0
    else
      rc=$?
    fi
    t1=$(date +%s)
    echo "rc=$rc shape=$s spec=$arm/spec.json secs=$((t1 - t0))" | tee -a "$log"
    [ $rc -ne 0 ] && overall=1
  done
done
echo "runner overall rc=$overall (0 = all runs ok)"
exit $overall
