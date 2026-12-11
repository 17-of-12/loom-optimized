#!/usr/bin/env bash
# Capture per-dispatch plugin stats (throughput + instruction-mix) for one arm.
# $1 = fixture shape, $2 = arm (base|producer|variant), $3 = spec path under fixtures/<shape>/
set -u
QUAL=/home/austinsr/rocjitsu-venus
export PRESET=gfx1151
export HARNESS=$QUAL/guest/harness-gfx1151
RUN=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
D=/home/austinsr/wt/c1/tools/c2/c1-relbias-20261210
shape=$1 arm=$2 spec=$3
wd=$D/work/fixtures/$shape/$(dirname "$spec")
out=$D/work/emulator/$shape-$arm
rm -rf "$out" && mkdir -p "$out"
timeout 900 bash "$RUN" "$wd" "$D/work/fixtures/$shape/$spec" 840 >"$out/run.log" 2>&1
rc=$?
cp $QUAL/guest/plugin-out/*.log "$out/" 2>/dev/null
tail -2 "$wd/.run-stdout" >> "$out/run.log"
echo "shape=$shape arm=$arm rc=$rc"
