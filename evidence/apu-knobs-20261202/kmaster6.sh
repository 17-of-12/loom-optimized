#!/bin/bash
# kmaster6.sh — phase 6: 4x127K paired fp8 vs int8 (four deep agents)
LOG=~/kbench-raw6.log
: > $LOG
gpu() { rocm-smi --showuse 2>/dev/null | grep -E 'GPU use' | sed 's/^/GPU: /' >> $LOG; }
run_phase() {
  local doc="$1" spec="$2" tag="$3"
  echo "=== PHASE $tag : $doc  start $(date -u +%FT%TZ) ===" >> $LOG
  gpu
  bash ~/pc-restart.sh "$doc" "kb6-$tag" >> $LOG 2>&1 || echo "RESTART_FAILED $tag" >> $LOG
  python3 ~/kbench.py "$spec" >> $LOG 2>&1 || echo "KBENCH_FAILED $tag" >> $LOG
  echo "=== PHASE $tag : end $(date -u +%FT%TZ) ===" >> $LOG
}
run_phase ~/pc-p4096-c8.json  ~/spec-p6-fp8r4.json a6-fp8-4x127k
run_phase ~/k-i8-r4.json      ~/spec-p6-i8r4.json  a6-int8-4x127k
echo "=== KMASTER6 ALL DONE $(date -u +%FT%TZ) ===" >> $LOG
