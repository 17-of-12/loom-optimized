#!/usr/bin/env bash
# w26a-chain.sh — RUNS ON CASPER. W26-A EXP-2 arm D/D2 window: sequential phases with
# per-phase timeouts sized per RUN-SHEET-AUDIT §4 (D4 class). Stops the chain at the first
# non-zero phase (production may be DOWN then: operator must restore; see RUN-SHEET-AUDIT §5).
# Adapted from w25a-window2-chain.sh (W25-A): phase list + WORK override.
set -u
cd "/home/austinsr/w26a-$TS2" || exit 9
run_phase() { # <name> <timeout>
  echo "$(date -u +%FT%TZ) PHASE $1 START (timeout $2)" >> chain.log
  if timeout "$2" env TS="$TS2" WORK="/home/austinsr/w26a-$TS2" bash window_w26a.sh --stop-after "$1" >> "chain-$1.log" 2>&1; then
    echo "$(date -u +%FT%TZ) PHASE $1 OK" >> chain.log
  else
    rc=$?
    echo "$(date -u +%FT%TZ) PHASE $1 FAILED rc=$rc — CHAIN STOPPED" >> chain.log
    exit $rc
  fi
}
run_phase preflight 600
run_phase install 1800
run_phase arm-d 6600
run_phase arm-d2 6600
run_phase restore 1800
echo "$(date -u +%FT%TZ) CHAIN COMPLETE" >> chain.log