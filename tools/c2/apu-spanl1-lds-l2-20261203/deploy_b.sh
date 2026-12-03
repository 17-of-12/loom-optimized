#!/bin/bash
# deploy_b.sh — install the spanl1-lds patched program (arm B) into the PRODUCTION package on
# strix-play, restart, verify. Only run when the L2 diff verdict is CLEAN.
#
#   1. preflight: production must be arm A (live read-back sha 4632583b…), units active
#   2. backup $HOME/models/Inkling-attnv2-pool64/program/llm.loom to a timestamped file with a
#      sha256 sidecar (verified == arm A)
#   3. install atomically: copy the arm-B program (sha + size verified) to llm.loom.new,
#      verify, mv -f over llm.loom
#   4. serve_deck.sh on the production deck (re-renders the identical unit, restarts, probes
#      registration + compile + a real 391 completion; auto-reverts the UNITS on failure)
#   5. verify: program sha bbd1589a… read back from the live unit, /v1/models, 391, units,
#      device held only by the unit
#
# TRAP: from the moment the backup exists until verify passes, ANY failure restores the backup
# program, re-serves production, and re-verifies arm A — production can never be left on a
# half-installed program. Exit 0 = deployed+verified; exit 1 = rolled back (or never installed).
set -uo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
cd "$DIR"
PKG="$HOME/models/Inkling-attnv2-pool64/program"
SRC="$HOME/models/Inkling-attnv2-pool64-spanl1lds/program/llm.loom"
PROD_DECK="$HOME/loom-decks/inkling-apu-pool64.json"
LOG="$DIR/data/deploy.log"
mkdir -p "$DIR/data"
TS=$(date -u +%Y%m%dT%H%M%SZ)
BAK="$PKG/llm.loom.pre-spanl1lds.$TS"
SHA_A=4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef
SHA_B=bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426
SIZE_B=5855563
ROLLBACK=0
rollback() {
  [ "$ROLLBACK" = 1 ] && return
  ROLLBACK=1
  echo "[$(date -u +%FT%TZ)] TRAP: rolling back to $BAK" | tee -a "$LOG"
  if [ -f "$BAK" ]; then
    timeout 120 bash -c "mv -f '$BAK' '$PKG/llm.loom'" >>"$LOG" 2>&1 || true
  fi
  timeout 1000 bash "$DIR/serve_deck.sh" "$PROD_DECK" inkling-apu-pool64 64gib l2-rollback >>"$LOG" 2>&1 || true
  timeout 900 python3 "$DIR/l2.py" --phase verify --expect A >>"$LOG" 2>&1 || \
    echo "[$(date -u +%FT%TZ)] TRAP: verify[A] after rollback FAILED — operator attention" | tee -a "$LOG"
}
trap 'rc=$?; if [ "$rc" -ne 0 ]; then rollback; fi' EXIT
step() { # step <label> <timeout> <cmd...>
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
sha_of() { sha256sum "$1" | awk '{print $1}'; }

# 1. preflight: production is arm A
step preflight-A 300 python3 "$DIR/l2.py" --phase preflight --expect A
# 2. the source program is exactly arm B (sha + size), and the live program is exactly arm A
live_sha=$(sha_of "$PKG/llm.loom")
src_sha=$(sha_of "$SRC")
src_size=$(stat -c %s "$SRC")
echo "live=$live_sha src=$src_sha src_size=$src_size" | tee -a "$LOG"
[ "$live_sha" = "$SHA_A" ]   || { echo "ABORT: live program is not arm A ($live_sha)" | tee -a "$LOG"; exit 1; }
[ "$src_sha" = "$SHA_B" ]    || { echo "ABORT: source is not arm B ($src_sha)" | tee -a "$LOG"; exit 1; }
[ "$src_size" = "$SIZE_B" ]  || { echo "ABORT: source size $src_size != $SIZE_B" | tee -a "$LOG"; exit 1; }
# 3. backup with sidecar
step backup 120 bash -c "cp -a '$PKG/llm.loom' '$BAK' && (cd \"$(dirname "$BAK")\" && sha256sum \"$(basename "$BAK")\" > \"$(basename "$BAK").sha256\")"
[ "$(sha_of "$BAK")" = "$SHA_A" ] || { echo "ABORT: backup sha is not arm A" | tee -a "$LOG"; exit 1; }
echo "[$(date -u +%FT%TZ)] backup: $BAK (sha verified arm A)" | tee -a "$LOG"
# 4. atomic install: .new + mv
step install 120 bash -c "cp '$SRC' '$PKG/llm.loom.new' && [ \"\$(sha256sum '$PKG/llm.loom.new' | awk '{print \$1}')\" = '$SHA_B' ] && mv -f '$PKG/llm.loom.new' '$PKG/llm.loom'"
[ "$(sha_of "$PKG/llm.loom")" = "$SHA_B" ] || { echo "FAIL: install sha check" | tee -a "$LOG"; exit 1; }
echo "[$(date -u +%FT%TZ)] installed: $PKG/llm.loom sha=$SHA_B" | tee -a "$LOG"
# 5. serve (re-renders the identical production unit) + verify
step serve 1000 bash "$DIR/serve_deck.sh" "$PROD_DECK" inkling-apu-pool64 64gib spanl1lds-deploy
step verify-B 900 python3 "$DIR/l2.py" --phase verify --expect B
trap - EXIT
echo "[$(date -u +%FT%TZ)] DEPLOYED + verified arm B (backup $BAK)" | tee -a "$LOG"
exit 0
