#!/usr/bin/env bash
# run.sh — apu-bf-deploy-20261205 orchestrator (on strix-play).
#
# Sequence (PLAN.md): init -> stage -> preflight -> serve B (cap0) -> cap0-smoke
# -> ref-capture (content reference on B) -> five positions, each:
#   serve B, round B, [content B if graded], serve BF, round BF, [content BF if
#   graded], gate
# -> gate (deciding).
#
# NO-DEPLOY -> rollback + restore-check (production B stays; the measured ratio
# is in data/GATE.txt). MEASURE-PASS-DEPLOY -> deploy -> extcheck (advisory) ->
# soak warm, r1, r2 -> probe-391 (after r2) -> gate. KEEP stays; anything else
# -> rollback + restore-check.
#
# Safety: single-instance guard; an emergency trap rolls the production box back
# to B (program + deck + restart + verify) unless the gate has finalized a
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

gate_verdict() {
  python3 "$GATE" >>"$LOG" 2>&1 || true
  sed -n '1p' "$DATA/GATE.txt" | sed -n 's/^GATE VERDICT: \([A-Z-]*\) .*/\1/p'
}

(
  set -o pipefail
  run "init" init || exit 1
  run "stage" stage || exit 1
  run "preflight" preflight || exit 1
  run "serve B (cap0)" serve --what B || exit 1
  run "cap0-smoke" cap0-smoke || exit 1
  run "ref-capture (content reference on B)" ref-capture || exit 1

  for pos in 1 2 3 4 5; do
    run "pos $pos: serve B (cap0)" serve --what B || exit 1
    run "pos $pos: round B" round --arm B --pos "$pos" || echo "round B pos$pos failed — the gate will judge"
    if [ "$pos" -ge 3 ]; then
      run "pos $pos: content B" content --arm B --pos "$pos" || echo "content B pos$pos failed — the gate will judge"
    fi
    run "pos $pos: serve BF (cap0)" serve --what BF || exit 1
    run "pos $pos: round BF" round --arm BF --pos "$pos" || echo "round BF pos$pos failed — the gate will judge"
    if [ "$pos" -ge 3 ]; then
      run "pos $pos: content BF" content --arm BF --pos "$pos" || echo "content BF pos$pos failed — the gate will judge"
    fi
    gate_verdict >/dev/null
  done

  GATE_O="$(gate_verdict)"
  echo "=== deciding gate: $GATE_O ==="
  if [ "$GATE_O" = "MEASURE-PASS-DEPLOY" ]; then
    run "deploy" deploy
    GATE_O="$(gate_verdict)"
    echo "=== post-deploy gate: $GATE_O ==="
    if [ "$GATE_O" = "DEPLOYED-AWAITING-SOAK" ]; then
      run "extcheck (advisory)" extcheck || echo "extcheck issues — advisory, recorded, not a keep/rollback input"
      run "soak warm" soak --stage warm || echo "soak warm rows failed — the gate will judge"
      run "soak r1" soak --stage r1 || echo "soak r1 rows failed — the gate will judge"
      run "soak r2" soak --stage r2 || echo "soak r2 rows failed — the gate will judge"
      run "probe-391 after r2" probe-391 --stage after-r2 || echo "probe-391 failed — the gate will judge"
      GATE_O="$(gate_verdict)"
      echo "=== final gate: $GATE_O ==="
      if [ "$GATE_O" != "KEEP" ]; then
        echo "final verdict $GATE_O (not KEEP) — restoring production"
        run "rollback" rollback || echo "rollback failed"
        run "restore-check" restore-check || echo "restore-check failed"
      fi
    elif [ "$GATE_O" = "ROLLBACK" ]; then
      echo "deploy failed (gate: ROLLBACK) — the driver already restored B; restore-check"
      run "restore-check" restore-check || echo "restore-check failed"
    else
      echo "post-deploy verdict $GATE_O (unexpected) — restoring production"
      run "rollback" rollback || echo "rollback failed"
      run "restore-check" restore-check || echo "restore-check failed"
    fi
  else
    echo "measure/content verdict $GATE_O (not MEASURE-PASS-DEPLOY) — no deploy; restoring production"
    run "rollback" rollback || echo "rollback failed"
    run "restore-check" restore-check || echo "restore-check failed"
  fi

  echo "=== [$(date -u +%FT%TZ)] final gate ==="
  python3 "$GATE" >>"$LOG" 2>&1 || true
  echo "=== [$(date -u +%FT%TZ)] done ==="
  sed -n '1,6p' "$DATA/GATE.txt" 2>/dev/null
) >>"$LOG" 2>&1

tail -40 "$LOG"
