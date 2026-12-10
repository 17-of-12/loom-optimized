#!/usr/bin/env bash
# One emulator run of the m128i kernel for a given hsaco + grid + tag.
# usage: run_arm.sh <tag> <hsaco> <grid "gx,gy,gz">
set -eu
TAG=$1 HACO=$2 GRID=$3
HERE=$(cd "$(dirname "$0")" && pwd)
TASK=$(cd "$HERE/.." && pwd)
QUAL=/home/austinsr/rocjitsu-venus
BRIDGE=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
EXTRACT=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/extract_counters.py
HARNESS=$QUAL/guest/harness-gfx1151
K=g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i
SRC=/home/austinsr/wt/lds-chain-B/F1/S2

WD=/home/austinsr/wt/gguw-run-$TAG
rm -rf "$WD"; mkdir -p "$WD"
cp "$SRC/spec.json" "$WD/"
for f in "$SRC"/*.raw; do cp "$f" "$WD/"; done
python3 - "$WD/spec.json" "$GRID" <<'EOF'
import json,sys
p,grid=sys.argv[1],sys.argv[2]
s=json.load(open(p)); s["grid"]=[int(x) for x in grid.split(",")]
json.dump(s,open(p,"w"),indent=1)
EOF
cp "$HACO" "$WD/$K.hsaco"
echo "== $TAG hsaco $(sha256sum "$WD/$K.hsaco" | cut -d' ' -f1 | cut -c1-16) grid=$GRID"
rc=0
PRESET=gfx1151 HARNESS=$HARNESS timeout 3600 bash "$BRIDGE" "$WD" "$WD/spec.json" 3600 \
  > "$WD/bridge.log" 2>&1 || rc=$?
echo "bridge rc=$rc"
[ "$rc" -eq 0 ] || { tail -20 "$WD/bridge.log"; exit 1; }
OUT="$TASK/counter/plugin-out-$TAG"
rm -rf "$OUT"
cp -r "$QUAL/guest/plugin-out" "$OUT"
python3 "$EXTRACT" "$OUT" "$K" > "$TASK/counter/$TAG.counters.json"
python3 -c "
import json
c=json.load(open('$TASK/counter/$TAG.counters.json'))
print('$TAG','wave_instructions',c['wave_instructions'],'wg',c['workgroups'],'grid',c['grid'])
print('  families',c['families'])
print('  sgprs',c['sgprs'],'vgprs',c['vgprs'],'unique_mnemonics',c['unique_mnemonics'])
"
