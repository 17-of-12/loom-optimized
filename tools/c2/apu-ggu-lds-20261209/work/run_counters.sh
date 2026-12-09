#!/usr/bin/env bash
# Emulator counter runs for the gu m128i LDS trade: base vs A-lds64 vs B-lds68,
# one dispatch each, identical inputs (the chain F1/S2 case), fresh plugin-out
# per arm. Run AFTER the chain runs (they share the emulator).
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
TASK=$(cd "$HERE/.." && pwd)
QUAL=/home/austinsr/rocjitsu-venus
BRIDGE=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
EXTRACT=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/extract_counters.py
HARNESS=$QUAL/guest/harness-gfx1151
K=g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i
SRC=/home/austinsr/wt/lds-chain-A/F1/S2      # staged spec + inputs (inputs sha-verified identical to the base run)
mkdir -p "$TASK/counter"
for arm in base A B; do
  case $arm in
    base) HSACO=/home/austinsr/tmp/moe-chain/compile1151/$K.hsaco ;;
    A)    HSACO=$TASK/compile/A-lds64.$K.hsaco ;;
    B)    HSACO=$TASK/compile/B-lds68.$K.hsaco ;;
  esac
  WD=/home/austinsr/wt/lds-counter-$arm
  rm -rf "$WD"; mkdir -p "$WD"
  cp "$SRC/spec.json" "$WD/"
  for f in "$SRC"/*.raw; do cp "$f" "$WD/"; done
  cp "$HSACO" "$WD/$K.hsaco"
  echo "== $arm: hsaco $(sha256sum "$WD/$K.hsaco" | cut -c1-16)"
  rc=0
  PRESET=gfx1151 HARNESS=$HARNESS timeout 3600 bash "$BRIDGE" "$WD" "$WD/spec.json" 3600 \
    > "$WD/bridge.log" 2>&1 || rc=$?
  echo "   bridge rc=$rc"
  rm -rf "$TASK/counter/plugin-out-$arm"
  cp -r "$QUAL/guest/plugin-out" "$TASK/counter/plugin-out-$arm"
  python3 "$EXTRACT" "$TASK/counter/plugin-out-$arm" "$K" > "$TASK/counter/$arm-S2.counters.json"
  echo "   counters: $TASK/counter/$arm-S2.counters.json"
done
echo DONE