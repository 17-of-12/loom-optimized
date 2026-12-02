#!/usr/bin/env bash
# attnsib emulator check driver:
#   1. generate the bridge specs (gen_swa_check.py)
#   2. run every (arm, case) under the rocjitsu emulator via run_bridge.sh
#      (two at a time, timeout 300 each)
#   3. oracle + cross-arm + negative-control verification
#      (swa_check_check.py)
#
# Usage: bash run_check.sh [case ...]     (default: A B C)
set -u
cd "$(dirname "$0")"
LEAN_KERNEL_ROOT=${LEAN_KERNEL_ROOT:-/home/user/projects/lean-kernel}
QUAL=${QUAL:-$HOME/rocjitsu-venus}
BRIDGE=$LEAN_KERNEL_ROOT/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
CASES=("$@"); [ ${#CASES[@]} -eq 0 ] && CASES=(A B C)
ARMS=(stock v2p8 v2p16 v2badp8 v2badp16)

python3 gen_swa_check.py || exit 1

run_one() {
  local c=$1 arm=$2
  local d="work-check/case${c}-${arm}"
  echo "=== case ${c} arm ${arm} ==="
  if ! QUAL=$QUAL timeout 300 bash "$BRIDGE" "$d" "$d/spec.json" 300; then
    echo "RUN_FAILED case=${c} arm=${arm}" >&2
    return 1
  fi
  return 0
}
export -f run_one
export QUAL BRIDGE

# two bridge runs in parallel; collect failures
FAILS=0
while read -r c arm; do
  run_one "$c" "$arm" &
  while [ $(jobs -r | wc -l) -ge 2 ]; do wait -n || FAILS=$((FAILS+1)); done
done < <(for c in "${CASES[@]}"; do for arm in "${ARMS[@]}"; do echo "$c $arm"; done; done)
wait || FAILS=$((FAILS+1))
[ $FAILS -ne 0 ] && { echo "$FAILS bridge run(s) failed" >&2; exit 1; }
python3 swa_check_check.py "${CASES[@]}"
