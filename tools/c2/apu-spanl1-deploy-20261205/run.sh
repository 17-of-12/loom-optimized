#!/usr/bin/env bash
# run.sh — apu-spanl1-deploy-20261205 orchestrator (on strix-play).
#
# Sequence (PLAN.md sections 3-6): init -> preflight -> drafter preflight
# (advisory) -> L2 A (2k,32k,180k) -> serve B -> L2 B (2k,32k,180k) -> gate.
# L2 PASS -> deploy (in-place production swap + verify) -> gate -> soak
# (warm, r1, r2, probe-391) -> gate. L2 not PASS -> rollback + restore-check.
# Soak not keep -> rollback + restore-check.
#
# Safety: single-instance guard; an emergency trap rolls the production box back
# to A (program + deck + restart + verify) unless the gate has finalized a
# decision in data/state.json. The trap's restore-check is the first line of the
# report. Hard per-phase timeouts live in driver.py.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
DRIVER="$HERE/driver.py"
GATE="$HERE/gate.py"
LOG="$HERE/run.log"
DATA="$HERE/data"
mkdir -p "$DATA"

# --- single instance ---------------------------------------------------------
if pgrep -f "python3 $DRIVER" >/dev/null 2>&1; then
  echo "another driver is running; refusing to start" >&2
  exit 2
fi

# --- emergency trap ----------------------------------------------------------
finalized() {
  python3 - "$DATA/state.json" <<'EOF' 2>/dev/null
import json, sys
try:
    d = json.load(open(sys.argv[1]))
    sys.exit(0 if d.get("final") else 1)
except Exception:
    sys.exit(1)
EOF
}

final_trap() {
  local rc=$?
  trap - EXIT
  {
    echo "=== trap fired (exit code $rc) ==="
    if finalized; then
      echo "state finalized; nothing to do"
    else
      echo "state not finalized; emergency rollback engaged"
      python3 "$DRIVER" rollback || echo "EMERGENCY ROLLBACK FAILED — box state unresolved"
      python3 "$DRIVER" restore-check || echo "EMERGENCY RESTORE-CHECK FAILED"
      python3 "$GATE" || true
    fi
  } >>"$LOG" 2>&1
  exit "$rc"
}
trap final_trap EXIT

run() {
  local what="$1"; shift
  echo "=== [$(date -u +%FT%TZ)] $what ==="
  python3 "$DRIVER" "$@"
  local rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "!! $what failed (rc=$rc)"
  fi
  return "$rc"
}

(
  set -o pipefail
  run "init" init || exit 1
  run "preflight" preflight || exit 1
  run "drafter-preflight" drafter-preflight || echo "(advisory drafter preflight non-zero — recorded, not fatal at draft_depth 0)"

  # L2 arm A: production, no swap (preflight proved it live at 4632583b)
  for depth in 2k 32k 180k; do
    run "L2 arm A depth $depth" l2 --arm A --depth "$depth" || echo "L2 A $depth incomplete (deadline or failure) — gate will call INSUFFICIENT"
  done

  # L2 arm B: serve the B deck (production package untouched until deploy)
  run "serve arm B" serve --what B || exit 1
  for depth in 2k 32k 180k; do
    run "L2 arm B depth $depth" l2 --arm B --depth "$depth" || echo "L2 B $depth incomplete — gate will call INSUFFICIENT"
  done

  python3 "$GATE" >>"$LOG" 2>&1 || true
  GATE_L2="$(sed -n 's/^L2 (budget .*overall=\([A-Z-]*\).*/\1/p' "$DATA/GATE.txt" | head -1)"

  if [ "$GATE_L2" = "PASS" ]; then
    run "deploy" deploy
    python3 "$GATE" >>"$LOG" 2>&1 || true
    GATE_O="$(sed -n '1p' "$DATA/GATE.txt" | sed -n 's/^GATE VERDICT: \([A-Z-]*\) .*/\1/p')"
    if [ "$GATE_O" = "DEPLOYED-AWAITING-SOAK" ]; then
      run soak --stage warm || echo "soak warm failed"
      run soak --stage r1 || echo "soak r1 failed"
      run soak --stage r2 || echo "soak r2 failed"
      run "probe-391" probe-391 || echo "probe-391 failed"
      python3 "$GATE" >>"$LOG" 2>&1 || true
      GATE_O="$(sed -n '1p' "$DATA/GATE.txt" | sed -n 's/^GATE VERDICT: \([A-Z-]*\) .*/\1/p')"
      if [ "$GATE_O" = "ROLLBACK" ]; then
        echo "soak verdict ROLLBACK — restoring production"
        run "rollback" rollback || echo "rollback failed"
        run "restore-check" restore-check || echo "restore-check failed"
      elif [ "$GATE_O" != "KEEP" ]; then
        echo "soak verdict $GATE_O (not KEEP, not ROLLBACK) — treating as rollback"
        run "rollback" rollback || echo "rollback failed"
        run "restore-check" restore-check || echo "restore-check failed"
      fi
    elif [ "$GATE_O" != "ROLLBACK" ]; then
      echo "deploy verdict $GATE_O (unexpected) — restoring production"
      run "rollback" rollback || echo "rollback failed"
      run "restore-check" restore-check || echo "restore-check failed"
    fi
  else
    echo "L2 verdict $GATE_L2 (not PASS) — no deploy; restoring production"
    run "rollback" rollback || echo "rollback failed"
    run "restore-check" restore-check || echo "restore-check failed"
  fi

  echo "=== [$(date -u +%FT%TZ)] final gate ==="
  python3 "$GATE" >>"$LOG" 2>&1 || true
  echo "=== [$(date -u +%FT%TZ)] done ==="
  sed -n '1,6p' "$DATA/GATE.txt" 2>/dev/null
) >>"$LOG" 2>&1

tail -40 "$LOG"
