#!/bin/bash
# kmaster5.sh — phase 5: interleaved fp8/int8 A/B per depth (crossover)
LOG=~/kbench-raw5.log
: > $LOG
gpu() { rocm-smi --showuse 2>/dev/null | grep -E 'GPU use' | sed 's/^/GPU: /' >> $LOG; }
run_phase() {
  local doc="$1" spec="$2" tag="$3"
  echo "=== PHASE $tag : $doc  start $(date -u +%FT%TZ) ===" >> $LOG
  gpu
  bash ~/pc-restart.sh "$doc" "kb5-$tag" >> $LOG 2>&1 || echo "RESTART_FAILED $tag" >> $LOG
  python3 ~/kbench.py "$spec" >> $LOG 2>&1 || echo "KBENCH_FAILED $tag" >> $LOG
  echo "=== PHASE $tag : end $(date -u +%FT%TZ) ===" >> $LOG
}
FP=~/pc-p4096-c8.json
I8=~/pc-int8v3-deep.json
# alternate model order per depth to cancel directional drift
run_phase $FP ~/spec-p5-fp8-10k.json   a5c-fp8-10k
run_phase $I8 ~/spec-p5-int8-10k.json  a5c-int8-10k
run_phase $I8 ~/spec-p5-int8-32k.json  a5c-int8-32k
run_phase $FP ~/spec-p5-fp8-32k.json   a5c-fp8-32k
run_phase $FP ~/spec-p5-fp8-64k.json   a5c-fp8-64k
run_phase $I8 ~/spec-p5-int8-64k.json  a5c-int8-64k
run_phase $I8 ~/spec-p5-int8-127k.json a5c-int8-127k
run_phase $FP ~/spec-p5-fp8-127k.json  a5c-fp8-127k
echo "=== KMASTER5 ALL DONE $(date -u +%FT%TZ) ===" >> $LOG
