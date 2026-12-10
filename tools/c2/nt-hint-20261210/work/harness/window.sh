#!/usr/bin/env bash
# window.sh — the pre-registered window: four blocks, arms strictly alternating, and a
# trap that restores production on EVERY exit path (records/PREGISTER.md §7).
#
#   window.sh                       # A1=base B1=nt A2=base B2=nt, 8 reps per block
#   window.sh --blocks A1 --reps 8  # one block only (this is how the abort test runs it)
#   window.sh --dry-run             # exercise deploy/measure/restore without the card
#
# The plan (which block is which arm, and the rep count) and the restore-on-exit behaviour
# are the two things the protocol fixes; this script is the only place either is executed
# from, so the trap cannot be skipped by "just running one block by hand".
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CAMPAIGN="$(dirname "$(dirname "$HERE")")"
PY="$(command -v python3)"
DEPLOY="$PY $HERE/deploy_program.py"
RUN="$PY $HERE/run_block.py"
RESULTS="$CAMPAIGN/results"

BLOCKS="A1,B1,A2,B2"
REPS=8
DRY=""

# block -> arm, straight out of PREGISTER §6 (no inference, no defaults at runtime)
arm_for() {
  case "$1" in
    A1|A2) echo base ;;
    B1|B2) echo nt ;;
    *) echo "window.sh: '$1' is not a pre-registered block (A1,B1,A2,B2)" >&2; return 2 ;;
  esac
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --blocks)  BLOCKS="$2"; shift 2 ;;
    --reps)    REPS="$2";   shift 2 ;;
    --dry-run) DRY="--dry-run"; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

[[ "$REPS" =~ ^[0-9]+$ && "$REPS" -ge 1 ]] || { echo "REFUSE: --reps must be >= 1" >&2; exit 2; }

RESTORED=0
restore_once() {                       # idempotent: the trap and the normal path share it
  [[ -n "${LOOM_RESTORE_DONE:-}" ]] && return 0
  if [[ -n "$DRY" ]]; then
    echo "restore: dry-run (would run $DEPLOY --dry-run restore)"
    LOOM_RESTORE_DONE=1
    return 0
  fi
  $DEPLOY restore --quiet && LOOM_RESTORE_DONE=1
}
trap 'restore_once' EXIT
trap 'echo "window: interrupted" >&2; exit 130' INT TERM

valid_reps() {                          # count ok rows for one block in results/rounds.jsonl
  python3 - "$RESULTS/rounds.jsonl" "$1" <<'PY'
import json, sys
p, block = sys.argv[1], sys.argv[2]
try:
    rows = [json.loads(l) for l in open(p) if l.strip()]
except FileNotFoundError:
    print(0); raise SystemExit
print(sum(1 for r in rows if r.get("block") == block and r.get("ok")))
PY
}

run_block() {
  local block="$1" arm reps bad
  arm="$(arm_for "$block")"
  # LOOM_STEP_DELAY makes the (otherwise instant) dry-run path interruptible; the abort
  # test uses it instead of racing the clock. Real blocks are slow anyway.
  [[ -n "${LOOM_STEP_DELAY:-}" ]] && sleep "$LOOM_STEP_DELAY"
  reps="$REPS"
  echo "==== block $block ($arm, $reps reps) ===="
  mkdir -p "$RESULTS"
  if [[ -n "$DRY" ]]; then
    $RUN "$block" "$reps" --arm "$arm" --dry-run
    return 0
  fi
  $DEPLOY deploy --variant "$arm" --quiet
  if [[ ! -s "$RESULTS/g2a_${arm}.json" ]]; then
    # L1 equivalence evidence (PREGISTER §5): the pinned greedy probe, once per arm.
    scp -q -o StrictHostKeyChecking=no "$HERE/g2a_probe.py" \
        austinsr@192.168.4.15:/home/austinsr/.nt-hint-g2a_probe.py
    ssh -o StrictHostKeyChecking=no austinsr@192.168.4.15 \
        "python3 /home/austinsr/.nt-hint-g2a_probe.py $arm $RESULTS" \
        > "$RESULTS/g2a_${arm}.json" || true
  fi
  $RUN "$block" "$reps" --arm "$arm"
  bad=$(( reps - $(valid_reps "$block") ))
  if (( bad >= 3 )); then                 # PREGISTER §8: too many invalid reps to trust it
    echo "ABORT: block $block has $bad invalid rows (>=3)" >&2
    exit 1                               # the trap still restores
  fi
}

for block in ${BLOCKS//,/ }; do
  run_block "$block"
done
echo "window: all blocks complete"
