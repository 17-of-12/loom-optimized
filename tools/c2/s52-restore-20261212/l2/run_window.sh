#!/usr/bin/env bash
# SUPERSEDED: see SUPERSEDED.md beside this file. The S52 window of record is
# tools/c2/s52-window-20261212/, which pins the deck the box actually serves and was rehearsed
# (probe-only + abort test) on strix-play. This harness pins inkling-apu-pool64.json, which the
# service stopped running when it moved to the d3-rebased deck; running it would either STOP on
# registration drift or measure the wrong program set.
echo "run_window: SUPERSEDED by tools/c2/s52-window-20261212/ (see l2/SUPERSEDED.md)" >&2
exit 3

# ---- retained body, unreachable (reference only) ----
# run_window.sh — the apu-s52q1-lds-20261212 window, in protocol order (PLAN.md v2).
#
#   preflight -> snapshot -> serve A -> warm A -> block A (16) -> bar decision
#   -> serve B -> warm B -> block B (16) -> serve restore -> restore-check -> gate
#
# Any failure (or SIGINT/SIGTERM) takes the restore path: serve_deck.sh with the
# production deck, verified by spanwin.py restore-check; if that does not verify, the
# snapshot units from data/restore/ are installed (hard fallback) and re-checked.
# data/GATE.txt is ALWAYS produced, on every path: the gate reads the jsonl that exists.
set -u
cd "$(dirname "$0")"
PY=python3
WLOG=data/window.log
mkdir -p data
touch "$WLOG"

log() { echo "[window $(date -u +%FT%TZ)] $*" | tee -a "$WLOG"; }

RESTORED=0
GATED=0

run_gate() {
  [ "$GATED" = 1 ] && return 0
  GATED=1
  log "GATE"
  $PY spanwin.py --phase gate >>"$WLOG" 2>&1 || log "gate rc=$? (GATE.txt written)"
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
  $PY spanwin.py --phase serve --what restore >>"$WLOG" 2>&1
  if $PY spanwin.py --phase restore-check >>"$WLOG" 2>&1; then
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
    if $PY spanwin.py --phase restore-check >>"$WLOG" 2>&1; then
      log "restore verified (hard fallback)"
    else
      log "FATAL: restore unverified - production state NOT confirmed; manual intervention required"
    fi
  fi
  run_gate
}

trap 'restore_now $?' EXIT
trap 'restore_now 130; exit 130' INT TERM

log "=== apu-s52q1-lds window start (pid $$, $(date -u +%FT%TZ)) ==="
log "preflight"
$PY spanwin.py --phase preflight >>"$WLOG" 2>&1 || { log "preflight FAILED"; exit 1; }
log "snapshot"
$PY spanwin.py --phase snapshot >>"$WLOG" 2>&1 || { log "snapshot FAILED"; exit 1; }

log "serve A"
$PY spanwin.py --phase serve --what A >>"$WLOG" 2>&1 || { log "serve A FAILED"; exit 1; }
log "warm A"
timeout -k 60 1800 $PY spanwin.py --phase fit-warm --arm A >>"$WLOG" 2>&1 || { log "warm A FAILED"; exit 1; }
log "block A"
$PY spanwin.py --phase block --arm A >>"$WLOG" 2>&1 || { log "block A FATAL (rc=$?)"; exit 1; }
log "bar decision (arm A variance only; written before any B round)"
$PY spanwin.py --phase bar-decision >>"$WLOG" 2>&1 || { log "bar-decision FAILED"; exit 1; }

log "serve B"
$PY spanwin.py --phase serve --what B >>"$WLOG" 2>&1 || { log "serve B FAILED (deployment failure recorded)"; exit 1; }
log "warm B"
timeout -k 60 1800 $PY spanwin.py --phase fit-warm --arm B >>"$WLOG" 2>&1 || { log "warm B FAILED"; exit 1; }
log "block B"
$PY spanwin.py --phase block --arm B >>"$WLOG" 2>&1 || { log "block B FATAL (rc=$?)"; exit 1; }

log "final restore"
$PY spanwin.py --phase serve --what restore >>"$WLOG" 2>&1 || { log "final restore serve FAILED"; exit 1; }
$PY spanwin.py --phase restore-check >>"$WLOG" 2>&1 || { log "final restore-check FAILED"; exit 1; }
RESTORED=1
run_gate
log "=== window complete ==="
exit 0
