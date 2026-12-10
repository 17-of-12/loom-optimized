#!/usr/bin/env bash
# One bridge run + counter extraction. Usage: run_one.sh <workdir> <tag> <kernel>
# workdir must contain spec.json + inputs + <kernel>.hsaco.
set -eu
D=/home/austinsr/wt/gu2/tools/c2/apu-ggu-addr-20261210
QUAL=/home/austinsr/rocjitsu-venus
BRIDGE=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
EXTRACT=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/extract_counters.py
WD=$1; TAG=$2; K=$3
WD=$(cd "$WD" && pwd)
t0=$(date +%s)
PRESET=gfx1151 HARNESS=$QUAL/guest/harness-gfx1151 timeout 1800 bash $BRIDGE "$WD" "$WD/spec.json" 1800 > "$WD/bridge.log" 2>&1
rc=$?
t1=$(date +%s)
echo "bridge rc=$rc wall=$((t1-t0))s"
rm -rf "$D/counter/plugin-out-$TAG"
cp -r $QUAL/guest/plugin-out "$D/counter/plugin-out-$TAG"
python3 $EXTRACT "$D/counter/plugin-out-$TAG" "$K" > "$D/counter/$TAG.counters.json"
echo "counters -> $D/counter/$TAG.counters.json"
