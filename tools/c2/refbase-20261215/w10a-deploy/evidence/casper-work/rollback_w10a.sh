#!/usr/bin/env bash
# rollback_w10a.sh — W10-A restore path. Runs AS austinsr ON CASPER.
# Usage: rollback_w10a.sh <backup-file>   (must be /home/austinsr/deploy/llm.loom.pre-w10acombined.*)
# Restores the pre-deploy program 113c95b7… via .new + sha verify + atomic mv,
# recovery-restarts the unit, verifies, writes rollback_receipt.json.
set -Eeuo pipefail
W=/home/austinsr/wt/w10a-deploy/work
SVC=loom-serve-gfx12
PORT=8402
PKG=/opt/loom/Inkling-2-Mini-fp8kv
SHA_FROM=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
SHA_PREP=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
MODEL=inkling-4x192k-agent
BACKUP="${1:?usage: rollback_w10a.sh <backup-file>}"
mkdir -p "$W"
mark() { echo "[w10a-rollback $(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"; }
sha() { sha256sum "$1" | cut -d' ' -f1; }

case "$BACKUP" in
  /home/austinsr/deploy/llm.loom.pre-w10acombined.*) ;;
  *) mark "REFUSING: backup path not a w10a rollback file: $BACKUP"; exit 1 ;;
esac
[ -f "$BACKUP" ] || { mark "REFUSING: backup file missing: $BACKUP"; exit 1; }
[ "$(sha "$BACKUP")" = "$SHA_FROM" ] || { mark "REFUSING: backup sha $(sha "$BACKUP") != $SHA_FROM"; exit 1; }
mark "backup verified: $BACKUP = $SHA_FROM"

cp "$BACKUP" "$PKG/program/llm.loom.new" || { mark "CRITICAL: cp to .new failed"; exit 1; }
[ "$(sha "$PKG/program/llm.loom.new")" = "$SHA_FROM" ] || { rm -f "$PKG/program/llm.loom.new"; mark "CRITICAL: .new sha mismatch"; exit 1; }
mv "$PKG/program/llm.loom.new" "$PKG/program/llm.loom" || { mark "CRITICAL: mv failed"; exit 1; }
[ "$(sha "$PKG/program/llm.loom")" = "$SHA_FROM" ] || { mark "CRITICAL: read-back sha mismatch"; exit 1; }
mark "program restored: $(sha "$PKG/program/llm.loom")"

[ "$(sha "$PKG/program/prepare.loom")" = "$SHA_PREP" ] || { mark "CRITICAL: prepare.loom changed unexpectedly"; exit 1; }

sudo -n systemctl stop "$SVC" || { mark "CRITICAL: stop failed"; exit 1; }
sudo -n systemctl reset-failed "$SVC" || true
sudo -n systemctl start "$SVC" || { mark "CRITICAL: start failed"; exit 1; }

ready=0
for i in $(seq 1 90); do
  r=$(curl -s -m 5 "http://127.0.0.1:$PORT/v1/status" 2>/dev/null | python3 -c '
import json,sys
try: d=json.load(sys.stdin)
except Exception: print("?"); raise SystemExit
print(((d.get("data") or [{}])[0].get("loom") or {}).get("registration") or "?")' 2>/dev/null || echo "?")
  if [ "$r" = "ready" ]; then mark "ready after $((i * 10))s"; ready=1; break; fi
  sleep 10
done
[ "$ready" = "1" ] || { mark "CRITICAL: not ready after 900s"; exit 1; }

[ "$(systemctl is-active "$SVC")" = "active" ] || { mark "CRITICAL: unit not active"; exit 1; }
mid=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$mid" = "$MODEL" ] || { mark "CRITICAL: model id $mid != $MODEL"; exit 1; }
python3 - "$PORT" "$MODEL" <<'EOF' || { mark "CRITICAL: completion failed"; exit 1; }
import json, sys, urllib.request
port, model = sys.argv[1], sys.argv[2]
body = json.dumps({"model": model,
                   "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                   "max_tokens": 12, "temperature": 1.0, "seed": 7}).encode()
req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port, data=body,
                             headers={"Content-Type": "application/json", "X-Loom-Model": model})
with urllib.request.urlopen(req, timeout=300) as r:
    ev = json.loads(r.read())
m = ev["choices"][0]["message"]
text = (m.get("content") or m.get("reasoning_content") or "").strip()
if not text:
    sys.exit("completion returned no text")
print("completion ok: %r" % text[:40])
EOF

faults=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
pid=$(systemctl show "$SVC" -p ExecMainPID --value)
python3 - "$BACKUP" "$SHA_FROM" "$SHA_PREP" "$mid" "$pid" "$faults" "$W/rollback_receipt.json" <<'EOF'
import json, sys, datetime
backup, sha_from, sha_prep, mid, pid, faults, out = sys.argv[1:8]
json.dump({"rolled_back_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           "backup": backup, "program_sha": sha_from, "prepare_sha": sha_prep,
           "model_id": mid, "ExecMainPID": int(pid), "gpu_page_faults_cum": int(faults)},
          open(out, "w"), indent=1)
EOF
mark "ROLLBACK OK: program $SHA_FROM, model $mid, faults $faults, receipt $W/rollback_receipt.json"