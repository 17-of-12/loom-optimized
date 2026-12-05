#!/usr/bin/env bash
# run.sh — apu-bfcache-20261205 orchestrator (on strix-play).
#
# Sequence (PLAN.md): init -> stage -> preflight -> ladder, per arm in
# B8 BF16 BF24 BF32: serve arm, round warm, round repeat, probe-391 ->
# gate (the only interpreter).
#
#   DEPLOY-BF<cap> -> deploy --cap <cap> -> deploy-soak (post-deploy 4x192K
#                     repeat on production) -> final gate.
#                     DEPLOY-OK stays; ROLLBACK -> rollback + restore-check.
#   KEEP-B         -> rollback + restore-check (converge to production after
#                     the ladder; the box must never end on a test deck).
#
# Safety: single-instance guard; an emergency trap converges production
# (deck + program bbd1589a + serve + verify) unless the gate has finalized a
# decision in data/state.json. The trap's restore-check is the first line of
# the report. Hard per-phase timeouts live in driver.py.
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
  sed -n '1p' "$DATA/GATE.txt" | sed -n 's/^GATE VERDICT: \([A-Z0-9-]*\) .*/\1/p'
}

(
  set -o pipefail
  run "init" init || exit 1
  run "stage" stage || exit 1
  run "preflight" preflight || exit 1

  for arm in B8 BF16 BF24 BF32; do
    if run "serve $arm" serve --arm "$arm"; then
      run "round $arm warm" round --arm "$arm" --stage warm || echo "round $arm warm failed — the gate will judge"
      run "round $arm repeat" round --arm "$arm" --stage repeat || echo "round $arm repeat failed — the gate will judge"
      run "probe-391 $arm" probe-391 --arm "$arm" || echo "probe-391 $arm failed — the gate will judge"
    else
      echo "serve $arm failed — skipping its rounds (the gate records the arm FAIL; the ladder continues)"
    fi
  done

  GATE_O="$(gate_verdict)"
  echo "=== ladder gate: $GATE_O ==="
  case "$GATE_O" in
    DEPLOY-BF16|DEPLOY-BF24|DEPLOY-BF32)
      cap="${GATE_O#DEPLOY-BF}"
      run "deploy cap $cap" deploy --cap "$cap"
      run "deploy-soak (post-deploy 4x192K repeat)" deploy-soak || echo "deploy-soak failed — the gate will judge"
      GATE_O="$(gate_verdict)"
      echo "=== post-deploy gate: $GATE_O ==="
      if [ "$GATE_O" != "DEPLOY-OK" ]; then
        echo "post-deploy verdict $GATE_O (not DEPLOY-OK) — restoring production"
        run "rollback" rollback || echo "rollback failed"
        run "restore-check" restore-check || echo "restore-check failed"
      fi
      ;;
    KEEP-B)
      echo "verdict KEEP-B — no cache size passed; converging to production (ladder left a test deck served)"
      run "rollback" rollback || echo "rollback failed"
      run "restore-check" restore-check || echo "restore-check failed"
      ;;
    *)
      echo "ladder verdict $GATE_O (unexpected) — restoring production"
      run "rollback" rollback || echo "rollback failed"
      run "restore-check" restore-check || echo "restore-check failed"
      ;;
  esac

  echo "=== [$(date -u +%FT%TZ)] final gate ==="
  python3 "$GATE" >>"$LOG" 2>&1 || true
  echo "=== [$(date -u +%FT%TZ)] done ==="
  sed -n '1,8p' "$DATA/GATE.txt" 2>/dev/null
) >>"$LOG" 2>&1

tail -40 "$LOG"
