#!/usr/bin/env bash
# W11-B emulator runs: one spec per fixture dir under work/emulator/, default
# preset gfx1201_r9700 (the card's target). Outputs (ids.raw/wts.raw/dump.raw)
# land in each fixture dir per the harness copy-back; plugin logs snapshot to
# <dir>/plugin-out.
set -u
W=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w11b-expert-tap
RUN=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
export QUAL=/home/austinsr/rocjitsu-venus
rc_all=0
for d in topk-tie topk-distinct tap-synthetic tap-v47 tap-t1 tap-t5-gate tap-chained; do
  wd=$W/work/emulator/$d
  [ -f "$wd/spec.json" ] || { echo "[$d] SKIP: no spec.json"; continue; }
  out=$wd/emulator-out
  rm -rf "$out" && mkdir -p "$out"
  timeout 840 bash "$RUN" "$wd" "$wd/spec.json" 840 > "$out/run.log" 2>&1
  rc=$?
  cp "$QUAL/guest/plugin-out/"*.log "$out/" 2>/dev/null
  tail -2 "$wd/.run-stdout" 2>/dev/null >> "$out/run.log"
  echo "[$d] rc=$rc $(tail -1 "$out/run.log" | cut -c1-100)"
  [ $rc -ne 0 ] && rc_all=1
done
exit $rc_all