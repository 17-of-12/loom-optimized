#!/usr/bin/env bash
# drive.sh — run the kv6 micro-prototype cases through the gfx1151 emulator
# bridge (rocjitsu), one case at a time, then oracle-check each.
#
#   bash drive.sh <case>...        (default: all cases)
#
# Cases: decode block32 kv8 pack pack_tie neg_nibbleswap neg_byteflip neg_layoutswap
# Exit: 0 iff every requested case produced its expected verdict.
set -u
CAMP=/home/user/projects/loom-optimized/tools/c2/kv6-unpack-proto-20261218
SCRATCH=/home/user/projects/loom-optimized/tmp/kv6-unpack-proto-20261218
BRIDGE=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
export PRESET=gfx1151
export HARNESS=/home/austinsr/rocjitsu-venus/guest/harness-gfx1151
export QUAL=/home/austinsr/rocjitsu-venus
CASE_TIMEOUT=${CASE_TIMEOUT:-600}

hsaco_for() {
  case $1 in
    decode|neg_nibbleswap|neg_byteflip|neg_layoutswap) echo g_kv6_decode.hsaco ;;
    block32) echo g_kv6_decode_block32.hsaco ;;
    kv8) echo g_kv8_decode.hsaco ;;
    pack|pack_tie) echo g_kv6_pack.hsaco ;;
    *) echo "" ;;
  esac
}

cases=("$@")
[ ${#cases[@]} -gt 0 ] || cases=(decode block32 kv8 pack pack_tie neg_nibbleswap neg_byteflip neg_layoutswap)
overall=0
for case in "${cases[@]}"; do
  hs=$(hsaco_for "$case")
  if [ -z "$hs" ]; then echo "drive: unknown case '$case'" >&2; overall=1; continue; fi
  if [ ! -f "$SCRATCH/proto/$hs" ]; then echo "drive: missing $SCRATCH/proto/$hs (compile first)" >&2; overall=1; continue; fi
  work=$SCRATCH/run-$case
  mkdir -p "$work"
  cp "$SCRATCH/proto/$hs" "$work/$hs"
  echo "=== case $case : gen inputs ==="
  timeout 120 python3 "$CAMP/oracle.py" gen "$work" "$case" || { overall=1; continue; }
  echo "=== case $case : emulator run (timeout ${CASE_TIMEOUT}s) ==="
  timeout "$((CASE_TIMEOUT + 120))" bash "$BRIDGE" "$work" "$work/spec.json" "$CASE_TIMEOUT"
  rc=$?
  echo "=== case $case : bridge rc=$rc ==="
  if [ $rc -ne 0 ]; then overall=1; continue; fi
  timeout 120 python3 "$CAMP/oracle.py" check "$work" "$case"
  crc=$?
  [ $crc -eq 0 ] || overall=1
done
echo "=== drive overall rc=$overall ==="
exit $overall