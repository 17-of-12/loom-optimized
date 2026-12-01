#!/usr/bin/env bash
# Fragment check driver: 17 store steps + 1 reader, per arm, gfx1151 emulator.
set -u
cd "$(dirname "$0")"
BRIDGE=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
export QUAL=/home/austinsr/rocjitsu-venus

python3 gen_fragment.py patched stock || exit 1

cp scratch_patched_store.hsaco work-fragment/patched/store00/sconv1_dyn.hsaco
cp scratch_stock_store.hsaco  work-fragment/stock/store00/sconv1_dyn.hsaco
cp scratch_patched_split.hsaco work-fragment/patched/read/attn_split.hsaco
cp scratch_stock_split.hsaco  work-fragment/stock/read/attn_split.hsaco
for arm in patched stock; do
  for n in $(seq -w 0 16); do
    cp work-fragment/$arm/store00/sconv1_dyn.hsaco work-fragment/$arm/store$n/
  done
done

for arm in patched stock; do
  for n in $(seq -w 0 16); do
    d=work-fragment/$arm/store$n
    timeout 300 bash "$BRIDGE" "$d" "$d/spec.json" 300 >"$d/.bridge.log" 2>&1 || {
      echo "DISPATCH FAIL $arm store$n rc=$?"; tail -5 "$d/.bridge.log"; exit 1; }
    rc=$(grep -o 'rc=[0-9]*' "$d/.bridge.log" | tail -1)
    echo "$arm store$n $rc"
    if [ "$n" != "16" ]; then
      next=$(printf 'store%02d' $((10#$n + 1)))
      cp "$d/arena.raw" "work-fragment/$arm/$next/arena.raw"
      cp "$d/arena.raw" "work-fragment/$arm/$next/arena_in.raw"
    fi
  done
  cp work-fragment/$arm/store16/arena.raw work-fragment/$arm/read/arena.raw
  d=work-fragment/$arm/read
  timeout 300 bash "$BRIDGE" "$d" "$d/spec.json" 300 >"$d/.bridge.log" 2>&1 || {
    echo "DISPATCH FAIL $arm read rc=$?"; tail -5 "$d/.bridge.log"; exit 1; }
  echo "$arm read $(grep -o 'rc=[0-9]*' "$d/.bridge.log" | tail -1)"
done

python3 check_fragment.py
