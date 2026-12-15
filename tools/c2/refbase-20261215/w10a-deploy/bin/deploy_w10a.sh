#!/usr/bin/env bash
# deploy_w10a.sh — W10-A deploy driver. Runs AS austinsr ON CASPER.
# Pre-registered in w10a-deploy/DEPLOY.md. Installs candidate 534f6e73… over 113c95b7…
# with a sha-sidecared backup in /home/austinsr/deploy/ and AUTOMATIC rollback on any
# verification failure (lean-kernel:AGENTS.md §1 deployment conditions).
set -Eeuo pipefail
W=/home/austinsr/wt/w10a-deploy/work
SVC=loom-serve-gfx12
PORT=8402
PKG=/opt/loom/Inkling-2-Mini-fp8kv
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
SHA_FROM=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
SHA_TO=534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb
SHA_PREP=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
SHA_DROPIN=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
SHA_DECK=ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed
MODEL=inkling-4x192k-agent
DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
CAND=$W/llm.loom.candidate
TS=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP=/home/austinsr/deploy/llm.loom.pre-w10acombined.$TS
live_changed=0
mkdir -p "$W"
mark() { echo "[w10a $(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
gpu_state() {
  local vram faults pid
  vram=$( { rocm-smi -d 1 --showmeminfo vram 2>/dev/null || true; } | grep -m1 -oE 'Used Memory \(B\): [0-9]+' || true)
  faults=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
  pid=$(systemctl show "$SVC" -p ExecMainPID --value)
  echo "$vram|$faults|$pid"
}
fail() { # <reason> — auto-rollback if the live program was already changed
  mark "FAIL: $*"
  if [ "$live_changed" = "1" ]; then
    mark "auto-rollback: invoking rollback_w10a.sh $BACKUP"
    if bash "$W/rollback_w10a.sh" "$BACKUP"; then
      mark "auto-rollback complete; service back on $SHA_FROM"
    else
      mark "CRITICAL: rollback script failed — MANUAL INTERVENTION REQUIRED (backup at $BACKUP)"
    fi
  fi
  exit 1
}

# ---- P0 preflight (read-only; any mismatch aborts before any mutation) -------
[ "$(systemctl is-active "$SVC")" = "active" ] || fail "unit not active"
[ "$(sha "$PKG/program/llm.loom")" = "$SHA_FROM" ] || fail "live program sha != $SHA_FROM"
[ "$(sha "$PKG/program/prepare.loom")" = "$SHA_PREP" ] || fail "prepare.loom sha mismatch"
[ "$(sha "$DROPIN")" = "$SHA_DROPIN" ] || fail "drop-in sha mismatch"
[ "$(sha "$DECK")" = "$SHA_DECK" ] || fail "deck sha mismatch"
[ -f "$CAND" ] || fail "candidate not uploaded"
[ "$(sha "$CAND")" = "$SHA_TO" ] || fail "candidate sha $(sha "$CAND") != $SHA_TO"
strays=$(ls "$PKG/program/"*.new 2>/dev/null || true)
[ -z "$strays" ] || fail "stray .new files in program dir: $strays"
MID=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID" = "$MODEL" ] || fail "model id $MID != $MODEL"
PRE_GPU=$(gpu_state)
mark "P0 preflight OK: program $SHA_FROM, prepare ok, drop-in ok, deck ok, candidate $SHA_TO, model $MID, gpu=[$PRE_GPU]"

# ---- P1 backup (ledger naming; sha256 sidecar; verify) ------------------------
cp "$PKG/program/llm.loom" "$BACKUP" || fail "backup cp failed"
echo "$SHA_FROM  $(basename "$BACKUP")" > "$BACKUP.sha256"
( cd /home/austinsr/deploy && sha256sum -c "$(basename "$BACKUP").sha256" ) || fail "backup sidecar check failed"
[ "$(sha "$BACKUP")" = "$SHA_FROM" ] || fail "backup sha mismatch"
mark "P1 backup OK: $BACKUP = $SHA_FROM (+ sidecar)"

# ---- P2 install (.new + sha verify + atomic mv) --------------------------------
cp "$CAND" "$PKG/program/llm.loom.new" || fail "cp to llm.loom.new failed"
nsha=$(sha "$PKG/program/llm.loom.new")
if [ "$nsha" != "$SHA_TO" ]; then
  rm -f "$PKG/program/llm.loom.new"
  fail "llm.loom.new sha $nsha != $SHA_TO — removed, live program untouched"
fi
mv "$PKG/program/llm.loom.new" "$PKG/program/llm.loom" || fail "mv over llm.loom failed"
live_changed=1
lsha=$(sha "$PKG/program/llm.loom")
[ "$lsha" = "$SHA_TO" ] || fail "llm.loom sha after mv $lsha != $SHA_TO"
mark "P2 install OK: llm.loom = $lsha"

# ---- P3 restart (casper recovery pattern) --------------------------------------
sudo -n systemctl stop "$SVC" || fail "systemctl stop failed"
sudo -n systemctl reset-failed "$SVC" || true
sudo -n systemctl start "$SVC" || fail "systemctl start failed"
ready=0
for i in $(seq 1 90); do
  r=$(curl -s -m 5 "http://127.0.0.1:$PORT/v1/status" 2>/dev/null | python3 -c '
import json,sys
try: d=json.load(sys.stdin)
except Exception: print("?"); raise SystemExit
print(((d.get("data") or [{}])[0].get("loom") or {}).get("registration") or "?")' 2>/dev/null || echo "?")
  if [ "$r" = "ready" ]; then mark "P3 ready after $((i * 10))s"; ready=1; break; fi
  sleep 10
done
[ "$ready" = "1" ] || fail "registration not ready after 900s"

# ---- P4 verify --------------------------------------------------------------------
[ "$(systemctl is-active "$SVC")" = "active" ] || fail "unit not active after restart"
[ "$(sha "$PKG/program/llm.loom")" = "$SHA_TO" ] || fail "program sha drifted after restart"
[ "$(sha "$PKG/program/prepare.loom")" = "$SHA_PREP" ] || fail "prepare.loom changed"
[ "$(sha "$DROPIN")" = "$SHA_DROPIN" ] || fail "drop-in changed"
[ "$(sha "$DECK")" = "$SHA_DECK" ] || fail "deck changed"
MID2=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID2" = "$MODEL" ] || fail "model id $MID2 != $MODEL"
CTEXT=$(python3 - "$PORT" "$MODEL" <<'EOF'
import json, sys, urllib.request
port, model = sys.argv[1], sys.argv[2]
body = json.dumps({"model": model,
                   "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                   "max_tokens": 12, "temperature": 1.0, "seed": 7}).encode()
req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port, data=body,
                             headers={"Content-Type": "application/json", "X-Loom-Model": model})
with urllib.request.urlopen(req, timeout=300) as r:
    code = r.status
    ev = json.loads(r.read())
m = ev["choices"][0]["message"]
text = (m.get("content") or m.get("reasoning_content") or "").strip()
if code != 200 or not text:
    sys.exit("completion code=%s text=%r" % (code, text[:40]))
print("200 %r" % text[:60])
EOF
) || fail "completion check failed"
POST_GPU=$(gpu_state)
mark "P4 verify OK: program $SHA_TO, prepare unchanged, drop-in/deck unchanged, model $MID2, completion $CTEXT, gpu=[$POST_GPU] (baseline [$PRE_GPU])"

# ---- receipt ----------------------------------------------------------------------
python3 - "$TS" "$BACKUP" "$SHA_FROM" "$SHA_TO" "$SHA_PREP" "$SHA_DROPIN" "$SHA_DECK" "$MID2" "$CTEXT" "$PRE_GPU" "$POST_GPU" "$W/deploy_receipt.json" <<'EOF'
import json, sys, datetime
(ts, backup, sha_from, sha_to, sha_prep, sha_dropin, sha_deck, mid, ctext,
 pre_gpu, post_gpu, out) = sys.argv[1:13]
def gpu(s):
    vram, faults, pid = s.split("|")
    return {"vram_used_B": vram, "gpu_page_faults_cum": int(faults), "ExecMainPID": int(pid)}
json.dump({"deployed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           "ts": ts, "backup": backup, "sha_from": sha_from, "sha_to": sha_to,
           "prepare_sha": sha_prep, "dropin_sha": sha_dropin, "deck_sha": sha_deck,
           "model_id": mid, "completion": ctext,
           "gpu_before": gpu(pre_gpu), "gpu_after": gpu(post_gpu),
           "verdict": "DEPLOY_OK"}, open(out, "w"), indent=1)
EOF
mark "DEPLOY_OK — receipt $W/deploy_receipt.json; soak next (soak_w10a.sh)"