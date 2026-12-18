#!/usr/bin/env bash
# run.sh — s52-window-20261212 orchestrator (on strix-play). This is the "one command"
# the window was pre-registered to become (PLAN.md §8):
#
#   bash run.sh --arm-b-sha <sha>              # the measured run (16 adjacent pairs)
#   bash run.sh --pairs 4 --arm-b-sha <sha>    # a shorter schedule (the gate says INSUFFICIENT)
#   bash run.sh --abort-test [--arm-b-sha S]   # rehearse the EXIT path, take no measurement
#   bash run.sh --dry-run [--arm-b-sha S]      # init+preflight+capture only, no serve
#
# Sequence (PLAN.md §3-§6): single-instance guard -> init -> preflight -> capture ->
# pair --index 1..N (serve A -> round A -> serve B -> round B) -> analyze.py -> report.
#
# Safety: an EXIT trap rolls production back and re-verifies unless data/state.json is
# finalized (trap 46: a GPU fault is a STOP with no retry — the restore path must exist
# before it is needed). The trap's restore-check is the first line of the report, exactly
# as in apu-spanl1-deploy-20261205/run.sh. Every readiness wait inside driver.py goes
# through windowlib/registration_poll.py (docs/WINDOW-LOAD-REHEARSAL.md C1); a serve that
# ends in a terminal registration state fails in ~0.2 s instead of waiting out 900 s.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
DRIVER="$HERE/driver.py"
ANALYZE="$HERE/analyze.py"
LOG="$HERE/run.log"
DATA="$HERE/records"
mkdir -p "$DATA"

# --- arguments ---------------------------------------------------------------
MODE="measure"          # measure | abort-test | dry-run
PAIRS=16
SHA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --abort-test) MODE="abort-test"; shift ;;
    --dry-run) MODE="dry-run"; shift ;;
    --pairs) PAIRS="${2:-16}"; shift 2 ;;
    --arm-b-sha) SHA="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
# driver.py takes --arm-b-sha on the top-level parser, i.e. before the subcommand
TOP=()
[ -n "$SHA" ] && TOP=(--arm-b-sha "$SHA")

# --- single instance ---------------------------------------------------------
if pgrep -f "python3 $DRIVER" >/dev/null 2>&1; then
  echo "another driver is running; refusing to start" >&2
  exit 2
fi

# --- the exit path -----------------------------------------------------------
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
    echo "=== [$(date -u +%FT%TZ)] trap fired (exit code $rc, mode $MODE) ==="
    if finalized || [ "$MODE" = "abort-test" ]; then
      # --abort-test restores through driver.py's own atexit/signal path, which already
      # rolled back and re-verified; restoring twice would only add noise.
      echo "state finalized (or the abort-test restored it itself); analyzing for the record"
      python3 "$ANALYZE" --records "$DATA/records.jsonl" --quiet || true
    else
      echo "state not finalized; emergency rollback engaged"
      python3 "$DRIVER" rollback || echo "EMERGENCY ROLLBACK FAILED — box state unresolved"
      python3 "$DRIVER" restore-check || echo "EMERGENCY RESTORE-CHECK FAILED"
      python3 "$ANALYZE" --records "$DATA/records.jsonl" --quiet || true
    fi
  } >>"$LOG" 2>&1
  exit "$rc"
}
trap final_trap EXIT

run() {
  local what="$1"; shift
  echo "=== [$(date -u +%FT%TZ)] $what ===" | tee -a "$LOG"
  # TOP belongs BEFORE the subcommand (driver.py's top-level parser owns --arm-b-sha for
  # init/preflight/capture, which take no options of their own).
  python3 "$DRIVER" "${TOP[@]}" "$@" 2>&1 | tee -a "$LOG"
  local rc=${PIPESTATUS[0]}
  [ "$rc" -ne 0 ] && echo "!! $what failed (rc=$rc)" | tee -a "$LOG"
  return "$rc"
}

(
  set -o pipefail
  if [ "$MODE" = "abort-test" ]; then
    # the whole rehearsal of the exit path: init -> capture -> serve A -> abort before any
    # measured round; driver.py's exit path does rollback + restore-check + analyze.
    python3 "$DRIVER" "${TOP[@]}" --abort-test 2>&1 | tee -a "$LOG"
    exit "${PIPESTATUS[0]}"
  fi

  run "init" init || exit 1
  run "preflight" preflight || exit 1
  run "capture" capture || exit 1

  if [ "$MODE" = "dry-run" ]; then
    echo "dry-run: preflight+capture done, no serve and no measured round" | tee -a "$LOG"
    exit 0
  fi

  for i in $(seq 1 "$PAIRS"); do
    run "pair $i" pair --series S1 --index "$i" "${TOP[@]}" || {
      echo "pair $i failed — stopping the schedule (analyze.py counts what exists)" | tee -a "$LOG"
      break
    }
  done
) >>"$LOG" 2>&1
_rc=$?

echo "=== [$(date -u +%FT%TZ)] run.sh done (rc=$_rc) ===" | tee -a "$LOG"
python3 "$ANALYZE" --records "$DATA/records.jsonl" --quiet 2>>"$LOG" || true
sed -n '1,40p' "$DATA/GATE.txt" 2>/dev/null
exit "$_rc"
