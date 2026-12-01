#!/bin/bash
# kmaster3.sh — phase 3: ceiling repeats + r8 6-stream point
LOG=~/kbench-raw3.log
: > $LOG
run_phase() {
  local doc="$1" spec="$2" tag="$3"
  echo "=== PHASE $tag : $doc  start $(date -u +%FT%TZ) ===" >> $LOG
  bash ~/pc-restart.sh "$doc" "kb3-$tag" >> $LOG 2>&1 || echo "RESTART_FAILED $tag" >> $LOG
  python3 ~/kbench.py "$spec" >> $LOG 2>&1 || echo "KBENCH_FAILED $tag" >> $LOG
  echo "=== PHASE $tag : end $(date -u +%FT%TZ) ===" >> $LOG
}
run_phase ~/pc-p4096-c8.json ~/spec-r4c.json r4c
run_phase ~/k-r8-p4096.json  ~/spec-r8b.json r8b
echo "=== KMASTER3 ALL DONE $(date -u +%FT%TZ) ===" >> $LOG
