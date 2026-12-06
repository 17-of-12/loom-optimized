#!/usr/bin/env bash
# run.sh — apu-f16-arena-20261206 orchestrator (on strix-play).
#
# Runs window.py (Stage 0 refutation gate -> quality -> measurements -> gate ->
# restore/deploy -> final verify) with a hard wall timeout. window.py itself
# restores production on every failure path; this trap is the backstop for a
# kill -9 / OOM / power event: it converges the production units (serve +
# guard) unless the window finalized a decision in data/decision.json.
#
# Single instance: refuses to start if another copy is running.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
WINDOW="$HERE/window.py"
LOG="$HERE/run.log"
DECISION="$HERE/data/decision.json"
mkdir -p "$HERE/data" "$HERE/results" "$HERE/logs"

if pgrep -f "python3 $WINDOW" >/dev/null 2>&1; then
  echo "another window is running; refusing to start" >&2
  exit 2
fi

finalized() {
  python3 - "$DECISION" <<'EOF' 2>/dev/null
import json, sys
try:
    d = json.load(open(sys.argv[1]))
    sys.exit(0 if d.get("final") else 1)
except Exception:
    sys.exit(1)
EOF
}

trap_on_exit() {
  local rc=$?
  trap - EXIT
  {
    echo "=== trap fired (exit code $rc) at $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
    if finalized; then
      echo "decision finalized; nothing to do"
    else
      echo "decision NOT finalized; converging production"
      sudo -n systemctl start loom-serve-apu 2>&1 || true
      for i in $(seq 1 120); do
        if [ "$(sudo -n systemctl is-active loom-serve-apu 2>/dev/null)" = "active" ]; then
          curl -s -m 5 http://127.0.0.1:8402/readyz >/dev/null 2>&1 && break
        fi
        sleep 5
      done
      sudo -n systemctl start loom-pool-guard-apu 2>&1 || true
      echo "converge done: serve=$(sudo -n systemctl is-active loom-serve-apu 2>/dev/null) guard=$(sudo -n systemctl is-active loom-pool-guard-apu 2>/dev/null)"
    fi
  } >> "$LOG" 2>&1
}
trap trap_on_exit EXIT

echo "=== apu-f16-arena-20261206 window start $(date -u +%Y-%m-%dT%H:%M:%SZ) ===" >> "$LOG"
# hard wall: window deadline 150 min + 30 min margin
timeout -k 60 180m python3 "$WINDOW" >> "$LOG" 2>&1
rc=$?
echo "=== window exit rc=$rc at $(date -u +%Y-%m-%dT%H:%M:%SZ) ===" >> "$LOG"
exit $rc
