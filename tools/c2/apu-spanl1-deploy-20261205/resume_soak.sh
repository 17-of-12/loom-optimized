#!/usr/bin/env bash
# resume_soak.sh — apu-spanl1-deploy-20261205 continuation (on strix-play).
#
# Context: run.sh completed L2 (270/270, verdict PASS), the in-place deploy
# (ok, verified at bbd1589a... via the production deck) and then stopped:
# the first gate pass after the deploy mis-adjudicated ROLLBACK on an EMPTY
# soak (protocol fix dfcb655-lineage: a soak that has not started is not a
# failed soak; gate.py now reports DEPLOYED-AWAITING-SOAK with no soak
# records). No soak request was sent; the stale data/state.json
# (final=ROLLBACK, 2026-12-05T18:23:33Z) was removed before this ran.
#
# This script runs the pre-registered soak exactly as planned — warm, r1, r2,
# probe-391 — then the gate. KEEP finalizes; ROLLBACK (or any unexpected
# verdict) runs the pre-registered rollback + restore-check. The emergency
# trap is the same as run.sh's: unresolved state -> rollback + restore-check.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
DRIVER="$HERE/driver.py"
GATE="$HERE/gate.py"
LOG="$HERE/resume_soak.log"
DATA="$HERE/data"
mkdir -p "$DATA"

if pgrep -f "python3 $DRIVER" >/dev/null 2>&1; then
  echo "another driver is running; refusing to start" >&2
  exit 2
fi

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
    echo "=== [$(date -u +%FT%TZ)] trap fired (exit code $rc) ==="
    if finalized; then
      echo "state finalized; nothing to do"
    else
      echo "state not finalized; emergency rollback engaged"
      python3 "$DRIVER" rollback || echo "EMERGENCY ROLLBACK FAILED — box state unresolved"
      python3 "$DRIVER" restore-check || echo "EMERGENCY RESTORE-CHECK FAILED"
      python3 "$GATE" >>"$LOG" 2>&1 || true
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
  # Convergence to the deployed state: if the production deck is not live with
  # arm B's program (e.g. a harness rollback ran), redeploy per the pre-registered
  # deploy protocol (backup + sidecar + atomic swap + verify), then re-verify.
  LIVE_SHA="$(python3 -c "import sys; sys.path.insert(0, '.'); import commonbd as cb; print(cb.readback()['program_sha256'])")"
  if [ "$LIVE_SHA" != "bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426" ]; then
    echo "live program is $LIVE_SHA (not arm B) — redeploying per the pre-registered deploy protocol"
    run "redeploy" deploy || exit 1
  fi
  run "verify-deployed" verify-deployed || exit 1

  run "soak warm" soak --stage warm || echo "soak warm failed"
  run "soak r1" soak --stage r1 || echo "soak r1 failed"
  run "soak r2" soak --stage r2 || echo "soak r2 failed"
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

  echo "=== [$(date -u +%FT%TZ)] final gate ==="
  python3 "$GATE" >>"$LOG" 2>&1 || true
  echo "=== [$(date -u +%FT%TZ)] done ==="
  sed -n '1,6p' "$DATA/GATE.txt" 2>/dev/null
) >>"$LOG" 2>&1

tail -40 "$LOG"
