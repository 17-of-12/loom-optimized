#!/usr/bin/env bash
# Step 0 SMOKE: reproduce the base arm's emulator count (14,459,072 wave-instructions)
# from this lane's copy. Inputs + spec are the chain F1/S2 case (sha-verified identical
# to the tile2 lane's runs-base inputs); hsaco is the lane's committed base compile
# (0453f540...). One dispatch, the tile2 lane's exact invocation.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
TASK=$(cd "$HERE/.." && pwd)
QUAL=/home/austinsr/rocjitsu-venus
BRIDGE=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
EXTRACT=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/extract_counters.py
HARNESS=$QUAL/guest/harness-gfx1151
K=g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i
SRC=/home/austinsr/wt/lds-chain-B/F1/S2     # staged spec + inputs (act16.raw sha d04665fe... = tile2 runs-base)

WD=/home/austinsr/wt/gguw-smoke-base
rm -rf "$WD"; mkdir -p "$WD"
cp "$SRC/spec.json" "$WD/"
for f in "$SRC"/*.raw; do cp "$f" "$WD/"; done
cp "$TASK/compile/base.m128i.hsaco" "$WD/$K.hsaco"
echo "== base hsaco $(sha256sum "$WD/$K.hsaco" | cut -c1-16)"
rc=0
PRESET=gfx1151 HARNESS=$HARNESS timeout 3600 bash "$BRIDGE" "$WD" "$WD/spec.json" 3600 \
  > "$WD/bridge.log" 2>&1 || rc=$?
echo "bridge rc=$rc"
[ "$rc" -eq 0 ] || { tail -20 "$WD/bridge.log"; exit 1; }
rm -rf "$TASK/counter/plugin-out-smoke-base"
cp -r "$QUAL/guest/plugin-out" "$TASK/counter/plugin-out-smoke-base"
python3 "$EXTRACT" "$TASK/counter/plugin-out-smoke-base" "$K" > "$TASK/counter/smoke-base.counters.json"
cat "$TASK/counter/smoke-base.counters.json"
python3 - "$TASK/counter/smoke-base.counters.json" "$TASK/counter/base.counters.json" <<'EOF'
import json, sys
new, ref = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
ok = True
for key in ("kernel", "workgroups", "waves_per_workgroup", "wave_instructions"):
    same = new.get(key) == ref.get(key)
    ok &= same
    print("compare %-22s new=%s ref=%s %s" % (key, new.get(key), ref.get(key), "OK" if same else "MISMATCH"))
for fam, v in ref["families"].items():
    same = new["families"].get(fam) == v
    ok &= same
    print("compare family.%-12s new=%s ref=%s %s" % (fam, new["families"].get(fam), v, "OK" if same else "MISMATCH"))
print("SMOKE", "PASS: base arm reproduces 14,459,072" if ok else "FAIL: base arm does NOT reproduce")
sys.exit(0 if ok else 1)
EOF
