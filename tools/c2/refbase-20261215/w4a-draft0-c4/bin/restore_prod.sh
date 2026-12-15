#!/usr/bin/env bash
# restore_prod.sh — W4-A: restore the production drop-in byte-identical and verify.
# Runs AS austinsr ON CASPER. Every exit path attempts the restore.
set -Eeuo pipefail
W=/home/austinsr/wt/w4a-draft0-c4/work
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
SVC=loom-serve-gfx12
PORT=8402
SHA_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
SHA_PROG=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
SHA_PREP=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
LOG=$W/restore.log
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "[restore] $(ts) $*" | tee -a "$LOG"; }

restore() {
  say "installing saved production drop-in + restart"
  [ "$(sha256sum $W/backup-10-variant.conf | cut -d' ' -f1)" = "$SHA_DROPIN_PROD" ] \
    || { say "CRITICAL: backup sha mismatch — not installing"; return 1; }
  sudo -n cp "$W/backup-10-variant.conf" "$DROPIN"
  local act; act=$(sha256sum "$DROPIN" | cut -d' ' -f1)
  [ "$act" = "$SHA_DROPIN_PROD" ] || { say "CRITICAL: installed drop-in sha $act != $SHA_DROPIN_PROD"; return 1; }
  say "drop-in restored byte-identical: $act"
  sudo -n systemctl daemon-reload
  sudo -n systemctl restart "$SVC"
}

if ! restore; then
  say "CRITICAL: restore failed — MANUAL INTERVENTION REQUIRED"
  exit 1
fi

READY=0
for i in $(seq 1 90); do
  r=$(curl -s -m 5 "http://127.0.0.1:$PORT/v1/status" 2>/dev/null | python3 -c '
import json,sys
try: d=json.load(sys.stdin)
except Exception: print("?"); raise SystemExit
print(((d.get("data") or [{}])[0].get("loom") or {}).get("registration") or "?")' 2>/dev/null || echo "?")
  if [ "$r" = "ready" ]; then READY=1; say "registration ready after $((i*10))s"; break; fi
  sleep 10
done
[ "$READY" = "1" ] || { say "CRITICAL: service not ready after 900s — MANUAL INTERVENTION REQUIRED"; exit 1; }

[ "$(systemctl is-active $SVC)" = "active" ] || { say "CRITICAL: unit not active"; exit 1; }
P=$(sha256sum /opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom | cut -d' ' -f1)
[ "$P" = "$SHA_PROG" ] || { say "CRITICAL: program sha $P != $SHA_PROG"; exit 1; }
say "program sha ok: $P"
PR=$(sha256sum /opt/loom/Inkling-2-Mini-fp8kv/program/prepare.loom | cut -d' ' -f1)
[ "$PR" = "$SHA_PREP" ] || { say "CRITICAL: prepare sha $PR != $SHA_PREP"; exit 1; }
say "prepare sha ok: $PR"
MID=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys;print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID" = "inkling-4x192k-agent" ] || { say "CRITICAL: model id $MID != inkling-4x192k-agent"; exit 1; }
say "model id ok: $MID"
python3 - "$PORT" <<'EOF'
import json, sys, urllib.request
port = sys.argv[1]
body = json.dumps({"model": "inkling-4x192k-agent",
                   "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                   "max_tokens": 12, "temperature": 1.0, "seed": 7}).encode()
req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port, data=body,
                             headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=300) as r:
    ev = json.loads(r.read())
m = ev["choices"][0]["message"]
text = (m.get("content") or m.get("reasoning_content") or "").strip()
assert text, "completion returned no text"
print("[restore] completion ok: %r" % text[:40])
EOF
python3 - "$W/restore_receipt.json" "$(ts)" "$SHA_DROPIN_PROD" "$P" "$PR" "$MID" <<'EOF'
import json, sys
path, at, di, prog, prep, mid = sys.argv[1:7]
json.dump({"at": at, "dropin_sha": di, "program_sha": prog, "prepare_sha": prep,
           "model_id": mid, "unit_active": True}, open(path, "w"), indent=1)
EOF
say "RESTORE COMPLETE + VERIFIED"