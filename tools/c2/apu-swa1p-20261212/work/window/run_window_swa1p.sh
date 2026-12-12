#!/bin/bash
# run_window_swa1p.sh — the apu-swa1p-20261212 APU window, in protocol order (plan.json v1).
#
#   measured window (the default):
#     preflight -> snapshot -> serve A -> fit-warm A -> block A (16) -> bar-decision A
#     -> serve B --probe-only (the arm-B rehearsal of docs/50 row 116; restores afterwards)
#     -> serve B -> fit-warm B -> block B (16) -> bar-decision B
#     -> serve restore -> restore-check -> gate
#
#   --abort-test (run in $HOME/apu-swa1p-20261212-abort BEFORE the measured window):
#     preflight -> snapshot -> serve A -> fit-warm A -> 2 rounds -> SIGTERM to self, so the
#     trap's restore path is what finishes the window, and the gate renders from the partial
#     records. This is the pre-registered abort test: it proves the trap restores production,
#     and it produces an INSUFFICIENT GATE.txt for a window that never completed.
#
# The EXIT/INT/TERM trap is the abort contract: serve the production deck back, verify with
# restore-check (hard fallback: reinstall the snapshotted unit files), and ALWAYS write
# data/GATE.txt, on every path.
set -u
cd "$(dirname "$0")"
PY=python3
WIN=spanwin_swa1p.py
WLOG=data/window.log
MODE=measured
ROUNDS=${SWA1P_ROUNDS:-16}
while [ $# -gt 0 ]; do
  case "$1" in
    --abort-test) MODE=abort ;;
    --rounds) shift; ROUNDS="$1" ;;
    *) echo "usage: run_window_swa1p.sh [--abort-test] [--rounds N]" >&2; exit 2 ;;
  esac
  shift
done
mkdir -p data
touch "$WLOG"
log() { echo "[window $(date -u +%FT%TZ)] $*" | tee -a "$WLOG"; }

RESTORED=0
GATED=0

run_gate() {
  [ "$GATED" = 1 ] && return 0
  GATED=1
  log "GATE"
  $PY gate_swa1p.py --data data >>"$WLOG" 2>&1 || log "gate rc=$? (GATE.txt written)"
}

restore_now() {
  local rc=$1
  if [ "$RESTORED" = 1 ]; then
    log "window end (exit=$rc); restore already done"
    run_gate
    return
  fi
  RESTORED=1
  log "RESTORE PATH (window exit=$rc)"
  $PY $WIN --phase serve --what restore >>"$WLOG" 2>&1
  if $PY $WIN --phase restore-check >>"$WLOG" 2>&1; then
    log "restore verified (serve_deck.sh path)"
  else
    log "serve_deck.sh restore did not verify -> HARD FALLBACK (snapshot units from data/restore/)"
    sudo -n cp data/restore/loom-serve-apu.service /etc/systemd/system/
    sudo -n cp data/restore/loom-pool-guard-apu.service /etc/systemd/system/
    sudo -n systemctl daemon-reload
    sudo -n systemctl restart loom-serve-apu
    sleep 60
    sudo -n systemctl restart loom-pool-guard-apu
    sleep 20
    if $PY $WIN --phase restore-check >>"$WLOG" 2>&1; then
      log "restore verified (hard fallback)"
    else
      log "FATAL: restore unverified - production state NOT confirmed; manual intervention required"
    fi
  fi
  run_gate
}

trap 'restore_now $?' EXIT
trap 'restore_now 130; exit 130' INT TERM

log "=== apu-swa1p-20261212 window start (mode=$MODE rounds=$ROUNDS pid $$, $(date -u +%FT%TZ)) ==="
log "preflight"
$PY $WIN --phase preflight >>"$WLOG" 2>&1 || { log "preflight FAILED"; exit 1; }
log "snapshot"
$PY $WIN --phase snapshot >>"$WLOG" 2>&1 || { log "snapshot FAILED"; exit 1; }
log "serve A"
$PY $WIN --phase serve --what A >>"$WLOG" 2>&1 || { log "serve A FAILED"; exit 1; }
log "fit-warm A"
timeout -k 60 2400 $PY $WIN --phase fit-warm --arm A >>"$WLOG" 2>&1 || { log "fit-warm A FAILED"; exit 1; }

if [ "$MODE" = abort ]; then
  log "abort test: two counted rounds, then SIGTERM to the window process"
  $PY $WIN --phase round --arm A --index 1 >>"$WLOG" 2>&1 || log "round A01 invalid (recorded)"
  sleep "${SWA1P_ABORT_SLEEP:-30}"
  log "sending SIGTERM to $$ (the trap must restore and gate)"
  kill -TERM "$$"
  exit 0   # the trap runs first; this line only runs if the trap's handler returns
fi

log "block A ($ROUNDS rounds)"
SWA1P_ROUNDS=$ROUNDS $PY $WIN --phase block --arm A >>"$WLOG" 2>&1 || { log "block A FATAL (rc=$?)"; exit 1; }
log "bar-decision A (published before arm B is served)"
$PY $WIN --phase bar-decision --arm A >>"$WLOG" 2>&1 || { log "bar-decision A FAILED"; exit 1; }

log "serve B --probe-only (arm-B rehearsal, docs/50 row 116)"
$PY $WIN --phase serve --what B --probe-only >>"$WLOG" 2>&1 || { log "arm B rehearsal FAILED"; exit 1; }
log "serve B (measured)"
$PY $WIN --phase serve --what B >>"$WLOG" 2>&1 || { log "serve B FAILED"; exit 1; }
log "fit-warm B"
timeout -k 60 2400 $PY $WIN --phase fit-warm --arm B >>"$WLOG" 2>&1 || { log "fit-warm B FAILED"; exit 1; }
log "block B ($ROUNDS rounds)"
SWA1P_ROUNDS=$ROUNDS $PY $WIN --phase block --arm B >>"$WLOG" 2>&1 || { log "block B FATAL (rc=$?)"; exit 1; }
log "bar-decision B"
$PY $WIN --phase bar-decision --arm B >>"$WLOG" 2>&1 || { log "bar-decision B FAILED"; exit 1; }

log "final restore"
$PY $WIN --phase serve --what restore >>"$WLOG" 2>&1 || { log "final restore serve FAILED"; exit 1; }
$PY $WIN --phase restore-check >>"$WLOG" 2>&1 || { log "final restore-check FAILED"; exit 1; }
RESTORED=1
run_gate
log "=== window complete ==="
exit 0
