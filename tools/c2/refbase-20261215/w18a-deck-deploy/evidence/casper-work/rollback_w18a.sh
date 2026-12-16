#!/usr/bin/env bash
# rollback_w18a.sh — W18-A restore path. Runs AS austinsr ON CASPER.
# Usage: rollback_w18a.sh <backup-file>   (must be /home/austinsr/deploy/deploy-inkling-4x192k-agent.json.pre-w18adraft0.*)
# Restores the pre-deploy deck ab5de9d3… (draft_depth 2) via .new + sha verify +
# atomic mv, recovery-restarts the unit, verifies program/prepare/drop-in untouched,
# writes rollback_receipt.json.
set -Eeuo pipefail
W=/home/austinsr/wt/w18a-deck-deploy/work
SVC=loom-serve-gfx12
PORT=8402
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
SHA_PROG=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
SHA_PREP=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
SHA_DROPIN=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
SHA_DECK_FROM=ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed
MODEL=inkling-4x192k-agent
DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
BACKUP="${1:?usage: rollback_w18a.sh <backup-file>}"
mkdir -p "$W"
mark() { echo "[w18a-rollback $(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"; }
sha() { sha256sum "$1" | cut -d' ' -f1; }

case "$BACKUP" in
  /home/austinsr/deploy/deploy-inkling-4x192k-agent.json.pre-w18adraft0.*) ;;
  *) mark "REFUSING: backup path not a w18a rollback file: $BACKUP"; exit 1 ;;
esac
[ -f "$BACKUP" ] || { mark "REFUSING: backup file missing: $BACKUP"; exit 1; }
[ "$(sha "$BACKUP")" = "$SHA_DECK_FROM" ] || { mark "REFUSING: backup sha $(sha "$BACKUP") != $SHA_DECK_FROM"; exit 1; }
mark "backup verified: $BACKUP = $SHA_DECK_FROM"

cp "$BACKUP" "$DECK.new" || { mark "CRITICAL: cp to .new failed"; exit 1; }
[ "$(sha "$DECK.new")" = "$SHA_DECK_FROM" ] || { rm -f "$DECK.new"; mark "CRITICAL: .new sha mismatch"; exit 1; }
mv "$DECK.new" "$DECK" || { mark "CRITICAL: mv failed"; exit 1; }
[ "$(sha "$DECK")" = "$SHA_DECK_FROM" ] || { mark "CRITICAL: read-back sha mismatch"; exit 1; }
mark "deck restored: $(sha "$DECK")"

[ "$(sha "$PKG/program/llm.loom")" = "$SHA_PROG" ] || { mark "CRITICAL: program changed unexpectedly"; exit 1; }
[ "$(sha "$PKG/program/prepare.loom")" = "$SHA_PREP" ] || { mark "CRITICAL: prepare.loom changed unexpectedly"; exit 1; }
[ "$(sha "$DROPIN")" = "$SHA_DROPIN" ] || { mark "CRITICAL: drop-in changed unexpectedly"; exit 1; }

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
python3 - "$BACKUP" "$SHA_DECK_FROM" "$SHA_PROG" "$SHA_PREP" "$SHA_DROPIN" "$mid" "$pid" "$faults" "$W/rollback_receipt.json" <<'EOF'
import json, sys, datetime
backup, deck, prog, prep, dropin, mid, pid, faults, out = sys.argv[1:10]
json.dump({"rolled_back_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           "backup": backup, "deck_sha": deck, "program_sha": prog, "prepare_sha": prep,
           "dropin_sha": dropin, "model_id": mid,
           "ExecMainPID": int(pid), "gpu_page_faults_cum": int(faults)},
          open(out, "w"), indent=1)
EOF
mark "ROLLBACK OK: deck $SHA_DECK_FROM, program/prepare/drop-in untouched, model $mid, faults $faults, receipt $W/rollback_receipt.json"