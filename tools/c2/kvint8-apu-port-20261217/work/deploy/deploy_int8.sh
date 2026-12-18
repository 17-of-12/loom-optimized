#!/usr/bin/env bash
set -uo pipefail
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
PROD=/home/austinsr/models/Inkling-attnv2-pool64
CAND=/home/austinsr/models/Inkling-attnv2-pool64-kvint8
BK=/home/austinsr/deploy-backups/kvint8-$STAMP
DECK=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json
SMOKE=/home/austinsr/int8-smoke
OLD_LLM=bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501
OLD_STOR=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
NEW_LLM=5ade575ff7f7adbe235d2c7d117479f1b0f9f295d4a8247488b2a4ca27045a59
NEW_STOR=8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce
KEEP=0
log(){ echo "[$(date -u +%FT%TZ)] $*"; }
die(){ log "DEPLOY FAIL: $*"; exit 1; }
restore_old(){
  log "ROLLBACK: restoring production program/storage"
  cp -p "$BK/llm.loom" "$PROD/program/llm.loom.new" && mv "$PROD/program/llm.loom.new" "$PROD/program/llm.loom"
  cp -p "$BK/storage.loom" "$PROD/program/storage.loom.new" && mv "$PROD/program/storage.loom.new" "$PROD/program/storage.loom"
  chmod 644 "$PROD/program/llm.loom" "$PROD/program/storage.loom" 2>/dev/null || true
  cd "$SMOKE"
  PROBE_TIMEOUT=180 timeout 300 bash ./serve_deck.sh "$DECK" inkling-apu-pool64-d3-rebased 64gib rollback-kvint8 || log "ROLLBACK serve_deck failed"
  log "post-rollback shas: $(sha256sum $PROD/program/llm.loom $PROD/program/storage.loom | tr '\n' ' ')"
}
trap 'rc=$?; if [ $rc -ne 0 ] && [ $KEEP -ne 1 ]; then restore_old; fi; exit $rc' EXIT

log "preflight"
[ "$(hostname)" = "strix-play" ] || die "not strix-play"
systemctl is-active --quiet loom-serve-apu && systemctl is-active --quiet loom-pool-guard-apu || die "units inactive"
[ "$(sha256sum $PROD/program/llm.loom | cut -d' ' -f1)" = "$OLD_LLM" ] || die "live llm sha != old pin"
[ "$(sha256sum $PROD/program/storage.loom | cut -d' ' -f1)" = "$OLD_STOR" ] || die "live storage sha != old pin"
[ "$(sha256sum $CAND/program/llm.loom | cut -d' ' -f1)" = "$NEW_LLM" ] || die "candidate llm sha mismatch"
[ "$(sha256sum $CAND/program/storage.loom | cut -d' ' -f1)" = "$NEW_STOR" ] || die "candidate storage sha mismatch"
DIFF=$(diff -rq "$PROD" "$CAND" || true)
BAD=$(printf '%s\n' "$DIFF" | grep -vE 'program/(llm|storage)\.loom' | grep -vE '^$' || true)
[ -z "$BAD" ] || die "candidate differs outside program files: $BAD"
dmesg 2>/dev/null | grep -icE 'amdgpu.*(fault|hwsan|null pointer)' > /home/austinsr/kvint8-deploy-dmesg.before || echo 0 > /home/austinsr/kvint8-deploy-dmesg.before
mkdir -p "$BK"
cp -p "$PROD/program/llm.loom" "$BK/llm.loom"
cp -p "$PROD/program/storage.loom" "$BK/storage.loom"
(cd "$BK" && sha256sum llm.loom storage.loom > SHA256SUMS)
log "backup $BK: $(cat $BK/SHA256SUMS | tr '\n' ' ')"
log "swap program+storage via .new + mv"
cp -p "$CAND/program/llm.loom" "$PROD/program/llm.loom.new" || die "copy llm.new"
mv "$PROD/program/llm.loom.new" "$PROD/program/llm.loom" || die "mv llm"
cp -p "$CAND/program/storage.loom" "$PROD/program/storage.loom.new" || die "copy storage.new"
mv "$PROD/program/storage.loom.new" "$PROD/program/storage.loom" || die "mv storage"
[ "$(sha256sum $PROD/program/llm.loom | cut -d' ' -f1)" = "$NEW_LLM" ] || die "post-swap llm sha mismatch"
[ "$(sha256sum $PROD/program/storage.loom | cut -d' ' -f1)" = "$NEW_STOR" ] || die "post-swap storage sha mismatch"
log "restart+verify via serve_deck.sh"
cd "$SMOKE"
PROBE_TIMEOUT=240 timeout 420 bash ./serve_deck.sh "$DECK" inkling-apu-pool64-d3-rebased 64gib deploy-kvint8-initial > "$BK/serve.log" 2>&1 || { tail -30 "$BK/serve.log"; die "serve_deck rc=$?"; }
grep -E "registration=|completion probe|^OK:" "$BK/serve.log" || true
curl -s -m 10 http://127.0.0.1:8402/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"inkling-apu-pool64-d3-rebased","messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],"max_tokens":64,"temperature":0}' | python3 -c 'import json,sys; d=json.load(sys.stdin); m=(d.get("choices") or [{}])[0].get("message",{}); print("probe_content",repr((m.get("content") or "")[:80]))'
systemctl is-active --quiet loom-serve-apu && systemctl is-active --quiet loom-pool-guard-apu || die "units inactive after deploy"
dmesg 2>/dev/null | grep -icE 'amdgpu.*(fault|hwsan|null pointer)' > /home/austinsr/kvint8-deploy-dmesg.after || echo 0 > /home/austinsr/kvint8-deploy-dmesg.after
BEFORE=$(cat /home/austinsr/kvint8-deploy-dmesg.before); AFTER=$(cat /home/austinsr/kvint8-deploy-dmesg.after)
[ "$AFTER" -le "$BEFORE" ] || die "dmesg fault count rose $BEFORE -> $AFTER"
KEEP=1
log "DEPLOY OK llm=$NEW_LLM storage=$NEW_STOR backup=$BK dmesg_faults=$AFTER"
