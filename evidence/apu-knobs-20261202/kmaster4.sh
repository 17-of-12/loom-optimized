#!/bin/bash
# kmaster4.sh — phase 4: ceiling repeats + full A5 rerun in the known prompt format
LOG=~/kbench-raw4.log
: > $LOG
gpu() { rocm-smi --showuse 2>/dev/null | grep -E 'GPU use' | sed 's/^/GPU: /' >> $LOG; }
run_phase() {
  local doc="$1" spec="$2" tag="$3"
  echo "=== PHASE $tag : $doc  start $(date -u +%FT%TZ) ===" >> $LOG
  gpu
  bash ~/pc-restart.sh "$doc" "kb4-$tag" >> $LOG 2>&1 || echo "RESTART_FAILED $tag" >> $LOG
  python3 ~/kbench.py "$spec" >> $LOG 2>&1 || echo "KBENCH_FAILED $tag" >> $LOG
  echo "=== PHASE $tag : end $(date -u +%FT%TZ) ===" >> $LOG
}
run_phase ~/pc-p4096-c8.json    ~/spec-r4d.json   r4d
run_phase ~/k-r8-p4096.json     ~/spec-r8b.json   r8b
run_phase ~/pc-int8v3-deep.json ~/spec-int8c.json int8c
echo "=== KMASTER4 ALL DONE $(date -u +%FT%TZ) ===" >> $LOG
