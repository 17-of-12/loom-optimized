#!/usr/bin/env bash
# Check 1 driver: 5 store dispatches x {patched, legacy}, gfx1201 bridge.
# Mirrors the previous agent's inline driver (see ../NOTES.md in the copy).
set -u
cd "$(dirname "$0")"
BRIDGE=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
export QUAL=/home/austinsr/rocjitsu-venus
PATCHED_STORE=$1   # recompiled patched sconv1_dyn hsaco
LEGACY_STORE=$2    # recompiled stock sconv1_dyn hsaco

run_arm() {  # $1 = arm(patched|legacy), $2 = hsaco, $3 = specfile, $4 = out.json
  python3 gen_dispatch_check.py || exit 1   # pristine arenas for this arm
  for n in 0 1 2 3 4; do
    d=$(ls -d work/run${n}_* | head -1)
    cp "$2" "$d/sconv1_dyn$( [ "$1" = legacy ] && echo _legacy ).hsaco"
    timeout 300 bash "$BRIDGE" "$d" "$d/$3" 300 > "$d/.bridge_${1}.log" 2>&1 || {
      echo "DISPATCH FAIL $1 $d rc=$?"; tail -5 "$d/.bridge_${1}.log"; exit 1; }
    echo "$1 $d $(grep -o 'rc=[0-9]*' "$d/.bridge_${1}.log" | tail -1)"
  done
  python3 check_dispatch_result.py --mode "$1" --out "$4" || exit 1
}
run_arm patched  "$PATCHED_STORE" spec.json        dispatch_check.json
run_arm legacy   "$LEGACY_STORE"  spec_legacy.json dispatch_check_legacy.json
echo "CHECK1 DRIVER DONE"
