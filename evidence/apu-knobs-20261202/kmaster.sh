#!/bin/bash
# kmaster.sh — APU KNOBS measurement driver (balthasar only)
LOG=~/kbench-raw.log
: > $LOG
run_phase() {
  local doc="$1" spec="$2" tag="$3"
  echo "=== PHASE $tag : $doc  start $(date -u +%FT%TZ) ===" >> $LOG
  bash ~/pc-restart.sh "$doc" "kb-$tag" >> $LOG 2>&1 || echo "RESTART_FAILED $tag" >> $LOG
  python3 ~/kbench.py "$spec" >> $LOG 2>&1 || echo "KBENCH_FAILED $tag" >> $LOG
  echo "=== PHASE $tag : end $(date -u +%FT%TZ) ===" >> $LOG
}
run_phase ~/pc-p4096-c8.json  ~/spec-r4.json       r4p4096
run_phase ~/k-r6-p4096.json   ~/spec-r6.json       r6p4096
run_phase ~/k-r8-p4096.json   ~/spec-r8.json       r8p4096
run_phase ~/k-r8-p8191.json   ~/spec-r8p8191.json  r8p8191
run_phase ~/pc-int8v3-deep.json ~/spec-int8.json   int8v3
echo "=== KMASTER ALL DONE $(date -u +%FT%TZ) ===" >> $LOG
