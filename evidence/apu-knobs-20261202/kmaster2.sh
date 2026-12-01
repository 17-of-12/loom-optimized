#!/bin/bash
# kmaster2.sh — phase 2: reruns + error capture
LOG=~/kbench-raw2.log
: > $LOG
run_phase() {
  local doc="$1" spec="$2" tag="$3"
  echo "=== PHASE $tag : $doc  start $(date -u +%FT%TZ) ===" >> $LOG
  bash ~/pc-restart.sh "$doc" "kb2-$tag" >> $LOG 2>&1 || echo "RESTART_FAILED $tag" >> $LOG
  python3 ~/kbench.py "$spec" >> $LOG 2>&1 || echo "KBENCH_FAILED $tag" >> $LOG
  echo "=== PHASE $tag : end $(date -u +%FT%TZ) ===" >> $LOG
}
run_phase ~/pc-p4096-c8.json     ~/spec-r4b.json      r4b
run_phase ~/k-r4-p8191.json      ~/spec-r4p8191.json  r4p8191
run_phase ~/pc-int8v3-deep.json  ~/spec-int8b.json    int8b
echo "=== KMASTER2 ALL DONE $(date -u +%FT%TZ) ===" >> $LOG
