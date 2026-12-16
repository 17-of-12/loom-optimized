#!/usr/bin/env bash
# W15-B emulator runs: one fixture dir per case under work/emulator/, default preset
# gfx1201_r9700 (the deployed card's target), driven by the lean-kernel loom-bridge harness.
# The run writes each spec's output buffers back into the fixture dir; bin/verify_fixtures.py
# compares them to work/expected/*. Generate first with bin/gen_fixtures.py.
set -u
LANE="$(dirname "$(dirname "$(readlink -f "$0")")")"
RUN=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh
export QUAL=/home/austinsr/rocjitsu-venus
[ -f "$RUN" ] || { echo "missing $RUN"; exit 1; }
rc_all=0
for d in "$LANE"/work/emulator/*/; do
  name=$(basename "$d")
  [ -f "$d/spec.json" ] || { echo "[$name] SKIP: no spec.json"; continue; }
  out="$d/emulator-out"
  rm -rf "$out" && mkdir -p "$out"
  timeout 840 bash "$RUN" "$d" "$d/spec.json" 840 > "$out/run.log" 2>&1
  rc=$?
  cp "$QUAL/guest/plugin-out/"*.log "$out/" 2>/dev/null
  echo "[$name] rc=$rc $(tail -1 "$out/run.log" | cut -c1-110)"
  [ $rc -ne 0 ] && rc_all=1
done
exit $rc_all
