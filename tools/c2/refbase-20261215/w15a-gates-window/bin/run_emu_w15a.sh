#!/usr/bin/env bash
# W15-A emulator runs for the g_ink_records_tap fixtures (venus).
# One spec per fixture dir under work/emulator/; preset gfx1201_r9700 (the card's
# target). Outputs land in each fixture dir; plugin logs snapshot to <dir>/plugin-out.
# Harness: lean-kernel scripts/rocjitsu-qual/loom-bridge/run_bridge.sh (W11-B pattern).
set -u
W=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window
RUN=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
export QUAL=/home/austinsr/rocjitsu-venus
rc_all=0
for d in tap-basic tap-cap16 tap-rowgate; do
  wd=$W/work/emulator/$d
  [ -f "$wd/spec.json" ] || { echo "[$d] SKIP: no spec.json"; rc_all=1; continue; }
  out=$wd/emulator-out
  rm -rf "$out" && mkdir -p "$out"
  timeout 840 bash "$RUN" "$wd" "$wd/spec.json" 840 > "$out/run.log" 2>&1
  rc=$?
  cp "$QUAL/guest/plugin-out/"*.log "$out/" 2>/dev/null
  echo "[$d] rc=$rc $(tail -1 "$out/run.log" | cut -c1-100)"
  [ $rc -ne 0 ] && rc_all=1
done
exit $rc_all