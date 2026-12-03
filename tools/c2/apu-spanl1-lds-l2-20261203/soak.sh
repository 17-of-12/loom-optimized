#!/bin/bash
# soak.sh — the post-deploy soak on strix-play: verify arm B, then two consecutive four-session
# 192K rounds (round 1 cold, round 2 the same four prompts -> prefix-cache hit), /v1/status
# after each, dmesg/journal fault deltas, final 391. Hard timeouts on every step.
#
#   usage: ./soak.sh
#
# A soak failure does NOT auto-roll-back: production is fully installed (not half-installed)
# and the keep/rollback decision is made on the recorded evidence (data/soak.json).
set -uo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
cd "$DIR"
LOG="$DIR/data/soak-run.log"
mkdir -p "$DIR/data"
step() {
  local label="$1" tmo="$2"; shift 2
  echo "[$(date -u +%FT%TZ)] STEP $label (timeout ${tmo}s)" | tee -a "$LOG"
  timeout "$tmo" "$@" >>"$LOG" 2>&1
  local rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "[$(date -u +%FT%TZ)] FAIL $label rc=$rc (last 25 log lines:)" | tee -a "$LOG"
    tail -25 "$LOG" | tee -a "$LOG"
    exit 1
  fi
}
step verify-B  900  python3 "$DIR/l2.py" --phase verify --expect B
step soak      7200 python3 "$DIR/l2.py" --phase soak --expect B
step verify-B2 900  python3 "$DIR/l2.py" --phase verify --expect B
echo "[$(date -u +%FT%TZ)] soak window done" | tee -a "$LOG"
python3 - <<PY
import json
d = json.load(open("$DIR/data/soak.json"))
print("soak verdict:", "PASS" if d["pass"] else "FAIL",
      "| criteria:", d["criteria"],
      "| peak pool GiB:", d["pool_peak_gib"],
      "| dmesg new:", d["dmesg"]["new"],
      "| journal errors:", d["journal_since_soak_start"]["count"])
PY
# exit code reflects the soak verdict so the operator (and the caller) sees it
python3 -c "import json,sys; sys.exit(0 if json.load(open('$DIR/data/soak.json'))['pass'] else 1)"
