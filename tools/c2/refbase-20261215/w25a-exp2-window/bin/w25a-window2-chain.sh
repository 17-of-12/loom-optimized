#!/usr/bin/env bash
# w25a-window2-chain.sh — RUNS ON CASPER. Sequential EXP-2 phases with RUN-SHEET-AUDIT §4
# per-phase timeouts. Stops the chain at the first non-zero phase (production may be DOWN
# then: operator must restore; see RUN-SHEET-AUDIT §5).
set -u
cd "/home/austinsr/w23b-$TS2" || exit 9
run_phase() { # <name> <timeout>
  echo "$(date -u +%FT%TZ) PHASE $1 START (timeout $2)" >> chain.log
  if timeout "$2" env TS="$TS2" bash window_w23b.sh --stop-after "$1" >> "chain-$1.log" 2>&1; then
    echo "$(date -u +%FT%TZ) PHASE $1 OK" >> chain.log
  else
    rc=$?
    echo "$(date -u +%FT%TZ) PHASE $1 FAILED rc=$rc — CHAIN STOPPED" >> chain.log
    exit $rc
  fi
}
run_phase preflight 600
run_phase install 1800
run_phase arm-a 6600
run_phase arm-b 6600
run_phase arm-c 11400
run_phase restore 1800
echo "$(date -u +%FT%TZ) CHAIN COMPLETE" >> chain.log
