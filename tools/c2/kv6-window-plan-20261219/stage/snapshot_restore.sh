#!/usr/bin/env bash
# snapshot_restore.sh — the window's package-level snapshot and restore, modelled on the proven
# deploy_int8so.sh (backup -> .new + mv -> restart -> verify -> rollback on any failure) and on
# serve_deck.sh (the one shared deck-swap tool, docs/50 row 116).
#
#   bash snapshot_restore.sh snapshot        # DRY RUN unless --apply
#   bash snapshot_restore.sh restore [--from <snapshot dir>]   # DRY RUN unless --apply
#   bash snapshot_restore.sh verify          # read-only production verification (safe)
#
# snapshot: copies arm A's program/llm.loom + program/storage.loom into
#           $HOME/deploy-backups/kv6-window-<UTC>/ with sha256 sidecars, and records the unit files'
#           sha256 + the deck path/sha that production is serving. It refuses to overwrite a backup.
# restore:  puts the snapshot back via .new + mv (atomic), then runs serve_deck.sh against the
#           production deck, then verifies EVERY item of the window's G6 list and prints each one.
#           Any verification failure is a hard failure (exit 1) and is reported as RESTORE-FAILED.
# verify:   the same verification without touching anything (safe to run at any time).
#
# This script never starts a second loom-serve, never edits a unit's fields beyond passing the
# production deck to serve_deck.sh, and never writes outside $HOME/deploy-backups and the
# production package's program/ directory (which is exactly what production itself is).
# Exit codes: 0 ok, 1 verification/restore failure, 2 usage/refusal.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
MODE="${1:-}"
case "$MODE" in snapshot|restore|verify) ;; *) echo "usage: snapshot_restore.sh {snapshot|restore|verify} [--apply] [--from <snapshot dir>]"; exit 2 ;; esac
shift
APPLY=0
FROM=""
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1; shift ;;
    --from) FROM="${2:-}"; [ -n "$FROM" ] || { echo "--from needs a directory"; exit 2; }; shift 2 ;;
    *) echo "usage: snapshot_restore.sh {snapshot|restore|verify} [--apply] [--from <snapshot dir>]"; exit 2 ;;
  esac
done

PROD_PKG="${PROD_PKG:-$HOME/models/Inkling-attnv2-pool64}"
DECK="${DECK:-$HOME/loom-decks/inkling-apu-pool64-d3-rebased.json}"
MODEL=inkling-apu-pool64-d3-rebased
URL=http://127.0.0.1:8402
SERVE="${SERVE:-$HOME/kv6-window-20261219/serve_deck.sh}"   # staged copy of tools/serve_deck.sh
BK_ROOT="${BK_ROOT:-$HOME/deploy-backups}"
PROD_LLM_SHA=7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe
PROD_STOR_SHA=8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce
DECK_SHA=6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BK="$BK_ROOT/kv6-window-$STAMP"
log(){ echo "[$(date -u +%FT%TZ)] $*"; }
die(){ log "REFUSE: $*"; exit 2; }
fail(){ log "RESTORE-FAILED: $*"; exit 1; }
sha(){ sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

if [ "$(hostname)" != "strix-play" ]; then
  # verify reads live state and --apply mutates: both are strix-play only. A dry run may be
  # inspected anywhere, with the banner, and creates nothing.
  if [ "$MODE" = verify ] || [ "$APPLY" -eq 1 ]; then die "not strix-play ($(hostname)): '$MODE'"$([ "$APPLY" -eq 1 ] && echo " --apply")" is strix-play only"; fi
  [ "$MODE" = restore ] && die "not strix-play ($(hostname)): restore resolves its snapshot on the box"
  log "OFF-HOST DRY RUN ($(hostname)): the snapshot plan is printed, nothing is created"
fi
# the box-state guards apply to anything that reads or writes live state; a dry-run plan does not
if [ "$APPLY" -eq 1 ] || [ "$MODE" = verify ]; then
  [ -d "$PROD_PKG" ] || die "production package $PROD_PKG missing"
  command -v systemctl >/dev/null || die "no systemctl"
  sudo -n true 2>/dev/null || die "no passwordless sudo"
  grep -q 'kernel.def\|func.def' "$PROD_PKG/program/llm.loom" 2>/dev/null || die "production program is not a Loom program"
fi

dmesg_count(){ dmesg 2>/dev/null | grep -icE 'amdgpu.*(fault|hwsan|null pointer)'; }

# ------------------------------------------------------------------ verify
verify(){
  local bad=0
  local llm stor dsha
  llm=$(sha "$PROD_PKG/program/llm.loom"); stor=$(sha "$PROD_PKG/program/storage.loom")
  dsha=$(sha "$DECK")
  log "verify: program $llm (want $PROD_LLM_SHA)"
  [ "$llm" = "$PROD_LLM_SHA" ] || { log "  FAIL program sha"; bad=1; }
  log "verify: storage $stor (want $PROD_STOR_SHA)"
  [ "$stor" = "$PROD_STOR_SHA" ] || { log "  FAIL storage sha"; bad=1; }
  log "verify: deck $DECK $dsha (want $DECK_SHA)"
  [ "$dsha" = "$DECK_SHA" ] || { log "  FAIL deck sha/path"; bad=1; }
  # the live unit must be pointed at that deck (read the unit, not the file)
  if systemctl cat loom-serve-apu.service 2>/dev/null | grep -q -- "--model=$DECK"; then
    log "verify: unit --model == $DECK  ok"
  else
    log "  FAIL unit --model is not $DECK"; bad=1
  fi
  # /v1/models non-empty (trap 25b: no capacity_tokens here; non-empty list is the check)
  if curl -s -m 10 "$URL/v1/models" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if (d.get("data") or []) else 1)' 2>/dev/null; then
    log "verify: /v1/models non-empty  ok"
  else
    log "  FAIL /v1/models empty or unreachable"; bad=1
  fi
  # a real completion, not a health probe (trap 50: ready is emitted at bind)
  if curl -s -m 120 "$URL/v1/chat/completions" -H 'Content-Type: application/json' \
       -d '{"model":"'"$MODEL"'","messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],"max_tokens":64,"temperature":0}' \
     | python3 -c 'import json,sys; d=json.load(sys.stdin); m=(d.get("choices") or [{}])[0].get("message",{}) or {}; c=(m.get("content") or "")+(m.get("reasoning_content") or ""); sys.exit(0 if "391" in c else 1)' 2>/dev/null; then
    log "verify: completion 17 x 23 -> 391  ok"
  else
    log "  FAIL completion probe (expected 391)"; bad=1
  fi
  systemctl is-active --quiet loom-serve-apu && log "verify: loom-serve-apu active  ok" || { log "  FAIL offer unit inactive"; bad=1; }
  systemctl is-active --quiet loom-pool-guard-apu && log "verify: loom-pool-guard-apu active  ok" || { log "  FAIL guard unit inactive"; bad=1; }
  # one server per device: the serve unit's MainPID must be the only holder of /dev/kfd
  local mainpid holders
  mainpid=$(systemctl show -p MainPID --value loom-serve-apu 2>/dev/null)
  holders=$(fuser -v /dev/kfd 2>&1 | grep -c loom-serve || true)
  log "verify: /dev/kfd holders matching loom-serve: $holders (MainPID $mainpid)"
  [ "${holders:-0}" -le 1 ] || { log "  FAIL more than one loom-serve holds /dev/kfd"; bad=1; }
  if [ -f "$BK/dmesg.baseline" ]; then
    local base now; base=$(cat "$BK/dmesg.baseline"); now=$(dmesg_count)
    log "verify: dmesg fault count $now (baseline $base)"
    [ "$now" -le "$base" ] || { log "  FAIL dmesg fault count rose"; bad=1; }
  fi
  return $bad
}

# ------------------------------------------------------------------ snapshot
if [ "$MODE" = snapshot ]; then
  log "snapshot plan: $BK"
  log "  $PROD_PKG/program/llm.loom -> $BK/llm.loom        (want $PROD_LLM_SHA)"
  log "  $PROD_PKG/program/storage.loom -> $BK/storage.loom (want $PROD_STOR_SHA)"
  log "  $DECK -> $BK/deck.json                          (want $DECK_SHA)"
  log "  + SHA256SUMS, dmesg.baseline, units.txt"
  if [ "$APPLY" -eq 0 ]; then log "DRY RUN: nothing written. Re-run with --apply."; exit 0; fi
  [ "$(sha "$PROD_PKG/program/llm.loom")" = "$PROD_LLM_SHA" ] || die "production llm.loom is not the pinned arm-A program; snapshotting it would freeze the wrong artifact"
  [ "$(sha "$PROD_PKG/program/storage.loom")" = "$PROD_STOR_SHA" ] || die "production storage.loom is not the pinned arm-A storage"
  [ -e "$BK" ] && die "$BK already exists (refuses to overwrite a backup)"
  mkdir -p "$BK" || die "cannot create $BK"
  cp -p "$PROD_PKG/program/llm.loom" "$BK/llm.loom" || die "copy llm.loom"
  cp -p "$PROD_PKG/program/storage.loom" "$BK/storage.loom" || die "copy storage.loom"
  cp -p "$DECK" "$BK/deck.json" || die "copy deck"
  dmesg_count > "$BK/dmesg.baseline"
  systemctl cat loom-serve-apu.service loom-pool-guard-apu.service > "$BK/units.txt" 2>&1 || true
  ( cd "$BK" && sha256sum llm.loom storage.loom deck.json > SHA256SUMS )
  log "snapshot written:"; ( cd "$BK" && cat SHA256SUMS )
  exit 0
fi

# ------------------------------------------------------------------ restore
if [ "$MODE" = restore ]; then
  SRC="${FROM:-${BK_SRC:-}}"
  if [ -z "$SRC" ]; then
    SRC=$(ls -1d "$BK_ROOT"/kv6-window-* 2>/dev/null | sort | tail -1)
  fi
  [ -n "$SRC" ] && [ -d "$SRC" ] || die "no snapshot found (run 'snapshot --apply' first, or pass BK_SRC)"
  log "restore from $SRC"
  log "  -> $PROD_PKG/program/llm.loom (want $PROD_LLM_SHA), storage.loom (want $PROD_STOR_SHA)"
  log "  -> serve_deck.sh $DECK $MODEL 64gib kv6-restore"
  log "  -> verify (G6 list)"
  if [ "$APPLY" -eq 0 ]; then log "DRY RUN: nothing written. Re-run with --apply."; exit 0; fi
  [ "$(sha "$SRC/llm.loom")" = "$PROD_LLM_SHA" ] || fail "snapshot llm.loom is not $PROD_LLM_SHA"
  [ "$(sha "$SRC/storage.loom")" = "$PROD_STOR_SHA" ] || fail "snapshot storage.loom is not $PROD_STOR_SHA"
  BK="$SRC"
  cp -p "$SRC/llm.loom" "$PROD_PKG/program/llm.loom.new" || fail "stage llm.loom"
  cp -p "$SRC/storage.loom" "$PROD_PKG/program/storage.loom.new" || fail "stage storage.loom"
  mv "$PROD_PKG/program/llm.loom.new" "$PROD_PKG/program/llm.loom" || fail "mv llm.loom"
  mv "$PROD_PKG/program/storage.loom.new" "$PROD_PKG/program/storage.loom" || fail "mv storage.loom"
  [ "$(sha "$PROD_PKG/program/llm.loom")" = "$PROD_LLM_SHA" ] || fail "post-restore llm sha"
  [ "$(sha "$PROD_PKG/program/storage.loom")" = "$PROD_STOR_SHA" ] || fail "post-restore storage sha"
  [ -f "$SERVE" ] || fail "serve_deck.sh missing at $SERVE (stage tools/serve_deck.sh + windowlib/registration_poll.py)"
  PROBE_TIMEOUT=240 timeout 420 bash "$SERVE" "$DECK" "$MODEL" 64gib kv6-restore \
    || fail "serve_deck.sh rc=$? (see its log; production state NOT assumed healthy)"
  verify || fail "verification after restore"
  log "RESTORE OK — production is arm A ($PROD_LLM_SHA), verified, completion 391"
  exit 0
fi

# ------------------------------------------------------------------ verify
log "verify-only (nothing is written)"
verify || fail "production verification (run 'restore --apply' with a snapshot)"
log "PRODUCTION VERIFIED"