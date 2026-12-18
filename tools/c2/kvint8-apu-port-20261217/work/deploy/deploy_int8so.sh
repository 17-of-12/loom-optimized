#!/usr/bin/env bash
# Deploy scale_out int8 KV candidate 7f5aefe6 on strix-play production package.
# Only program/llm.loom changes (5ade575f -> 7f5aefe6); storage.loom 8d386b65 unchanged.
set -uo pipefail
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
PROD=/home/austinsr/models/Inkling-attnv2-pool64
CAND=/home/austinsr/models/Inkling-attnv2-pool64-kvint8so
BK=/home/austinsr/deploy-backups/int8so-$STAMP
DECK=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json
MODEL=inkling-apu-pool64-d3-rebased
SMOKE=/home/austinsr/int8-smoke
SERVE=/home/austinsr/kvint8-apu-port-20261217/serve_deck.sh
OLD_LLM=5ade575ff7f7adbe235d2c7d117479f1b0f9f295d4a8247488b2a4ca27045a59
OLD_STOR=8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce
NEW_LLM=7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe
KEEP=0
log(){ echo "[$(date -u +%FT%TZ)] $*"; }
die(){ log "DEPLOY FAIL: $*"; exit 1; }
restore_old(){
  log "ROLLBACK: restoring production llm.loom $OLD_LLM"
  cp -p "$BK/llm.loom" "$PROD/program/llm.loom.new" && mv "$PROD/program/llm.loom.new" "$PROD/program/llm.loom"
  chmod 644 "$PROD/program/llm.loom" 2>/dev/null || true
  cd "$SMOKE"
  PROBE_TIMEOUT=180 timeout 300 bash "$SERVE" "$DECK" "$MODEL" 64gib rollback-int8so || log "ROLLBACK serve_deck failed"
  log "post-rollback sha: $(sha256sum $PROD/program/llm.loom)"
}
trap 'rc=$?; if [ $rc -ne 0 ] && [ $KEEP -ne 1 ]; then restore_old; fi; exit $rc' EXIT

log "preflight"
[ "$(hostname)" = "strix-play" ] || die "not strix-play"
systemctl is-active --quiet loom-serve-apu && systemctl is-active --quiet loom-pool-guard-apu || die "units inactive"
[ "$(sha256sum $PROD/program/llm.loom | cut -d' ' -f1)" = "$OLD_LLM" ] || die "live llm sha != old pin"
[ "$(sha256sum $PROD/program/storage.loom | cut -d' ' -f1)" = "$OLD_STOR" ] || die "live storage sha != old pin"
[ "$(sha256sum $CAND/program/llm.loom | cut -d' ' -f1)" = "$NEW_LLM" ] || die "candidate llm sha mismatch"
[ "$(sha256sum $CAND/program/storage.loom | cut -d' ' -f1)" = "$OLD_STOR" ] || die "candidate storage sha mismatch"
[ -f "$SERVE" ] || die "serve_deck.sh missing at $SERVE"
dmesg 2>/dev/null | grep -icE 'amdgpu.*(fault|hwsan|null pointer)' > /home/austinsr/int8so-deploy-dmesg.before || echo 0 > /home/austinsr/int8so-deploy-dmesg.before
mkdir -p "$BK"
cp -p "$PROD/program/llm.loom" "$BK/llm.loom"
cp -p "$PROD/program/storage.loom" "$BK/storage.loom"
(cd "$BK" && sha256sum llm.loom storage.loom > SHA256SUMS)
log "backup $BK: $(cat $BK/SHA256SUMS | tr '\n' ' ')"
log "swap llm.loom via .new + mv"
cp -p "$CAND/program/llm.loom" "$PROD/program/llm.loom.new" || die "copy llm.new"
mv "$PROD/program/llm.loom.new" "$PROD/program/llm.loom" || die "mv llm"
[ "$(sha256sum $PROD/program/llm.loom | cut -d' ' -f1)" = "$NEW_LLM" ] || die "post-swap llm sha mismatch"
[ "$(sha256sum $PROD/program/storage.loom | cut -d' ' -f1)" = "$OLD_STOR" ] || die "post-swap storage sha mismatch"
log "restart+verify via serve_deck.sh"
cd "$SMOKE"
PROBE_TIMEOUT=240 timeout 420 bash "$SERVE" "$DECK" "$MODEL" 64gib deploy-int8so > "$BK/serve.log" 2>&1 || { tail -30 "$BK/serve.log"; die "serve_deck rc=$?"; }
grep -E "registration=|completion probe|^OK:" "$BK/serve.log" || true
curl -s -m 10 http://127.0.0.1:8402/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"inkling-apu-pool64-d3-rebased","messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],"max_tokens":64,"temperature":0}' | python3 -c 'import json,sys; d=json.load(sys.stdin); m=(d.get("choices") or [{}])[0].get("message",{}); c=(m.get("content") or ""); print("probe_content",repr(c[:80])); sys.exit(0 if "391" in c else 1)' || die "probe 391 failed"
curl -s -m 30 http://127.0.0.1:8402/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"inkling-apu-pool64-d3-rebased","messages":[{"role":"user","content":"Say hello in one word."}],"max_tokens":64,"temperature":0}' | python3 -c 'import json,sys; d=json.load(sys.stdin); m=(d.get("choices") or [{}])[0].get("message",{}); print("hello_probe",repr(((m.get("content") or "")+(m.get("reasoning_content") or ""))[:120]))'
systemctl is-active --quiet loom-serve-apu && systemctl is-active --quiet loom-pool-guard-apu || die "units inactive after deploy"
dmesg 2>/dev/null | grep -icE 'amdgpu.*(fault|hwsan|null pointer)' > /home/austinsr/int8so-deploy-dmesg.after || echo 0 > /home/austinsr/int8so-deploy-dmesg.after
BEFORE=$(cat /home/austinsr/int8so-deploy-dmesg.before); AFTER=$(cat /home/austinsr/int8so-deploy-dmesg.after)
[ "$AFTER" -le "$BEFORE" ] || die "dmesg fault count rose $BEFORE -> $AFTER"
KEEP=1
log "DEPLOY OK llm=$NEW_LLM storage=$OLD_STOR backup=$BK dmesg_faults=$AFTER"
