#!/usr/bin/env bash
# swap_draft0.sh — W4-A: serve program 113c95b7 under the undrafted deck.
# Runs AS austinsr ON CASPER. Drop-in-only swap (attnvar recipe). Fail closed.
set -Eeuo pipefail
W=/home/austinsr/wt/w4a-draft0-c4/work
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf
SVC=loom-serve-gfx12
PORT=8402
DRAFT0=/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json
PKG=/opt/loom/Inkling-2-Mini-fp8kv
SHA_DROPIN_PROD=7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
SHA_DECK_D0=50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516
SHA_PROG=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
SHA_PREP=3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
LOG=$W/swap.log
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "[swap] $(ts) $*" | tee -a "$LOG"; }
die() { say "REFUSING: $*"; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }

mkdir -p "$W"
[ "$(systemctl is-active $SVC)" = "active" ] || die "unit not active before swap"

# --- pinned inputs ---
[ "$(sha $DROPIN)" = "$SHA_DROPIN_PROD" ] || die "production drop-in sha mismatch: $(sha $DROPIN)"
say "production drop-in sha ok: $SHA_DROPIN_PROD"
[ "$(sha $DRAFT0)" = "$SHA_DECK_D0" ] || die "draft0 deck sha mismatch: $(sha $DRAFT0)"
say "draft0 deck sha ok: $SHA_DECK_D0"
[ "$(python3 -c 'import json;print(json.load(open("'"$DRAFT0"'"))["definition"]["draft_depth"])')" = "0" ] || die "deck draft_depth != 0"
[ "$(python3 -c 'import json;print(json.load(open("'"$DRAFT0"'"))["name"])')" = "inkling-fp8-4x192k" ] || die "deck name unexpected"
[ "$(sha $PKG/program/llm.loom)" = "$SHA_PROG" ] || die "program sha mismatch: $(sha $PKG/program/llm.loom)"
say "program sha ok: $SHA_PROG"
[ "$(sha $PKG/program/prepare.loom)" = "$SHA_PREP" ] || die "prepare sha mismatch"
say "prepare.loom sha ok: $SHA_PREP"

# --- backup current drop-in (fresh; never overwritten) ---
if [ -f "$W/backup-10-variant.conf" ]; then
  [ "$(sha $W/backup-10-variant.conf)" = "$SHA_DROPIN_PROD" ] || die "existing backup sha mismatch"
  say "backup already present, sha ok"
else
  cp "$DROPIN" "$W/backup-10-variant.conf"
  sha "$DROPIN" > "$W/backup-10-variant.conf.sha256"
  [ "$(head -1 $W/backup-10-variant.conf.sha256 | awk '{print $1}')" = "$SHA_DROPIN_PROD" ] || die "backup sha mismatch"
  say "backup saved: $W/backup-10-variant.conf sha $SHA_DROPIN_PROD"
fi

# --- generate draft0 drop-in: exactly one line differs (--model=) ---
python3 - "$DROPIN" "$DRAFT0" "$W/dropin_draft0.conf" <<'EOF'
import sys
src, deck, dst = sys.argv[1], sys.argv[2], sys.argv[3]
lines = open(src).read().splitlines(keepends=True)
assert sum(l.count("--model=") for l in lines) == 1, "expected exactly one --model="
out = []
for l in lines:
    if "--model=" in l:
        l = l.replace("--model=" + l.split("--model=")[1].strip(), "--model=" + deck)
    out.append(l)
open(dst, "w").write("".join(out))
EOF
NDIFF=$(diff "$DROPIN" "$W/dropin_draft0.conf" | grep -c '^[<>]' || true)
[ "$NDIFF" = "2" ] || die "expected exactly 2 diff lines (one < one >), got $NDIFF"
grep -q -- "--device=amdgpu://GPU-df296ae94fa9916a" "$W/dropin_draft0.conf" || die "device flag not preserved"
grep -q -- "--memory_bytes=32256mib" "$W/dropin_draft0.conf" || die "pool flag not preserved"
grep -oE -- '--model=[^ ]+' "$W/dropin_draft0.conf" | grep -q "$DRAFT0" || die "model arg not retargeted"
say "draft0 drop-in generated; diff is exactly the --model= line"
sha "$W/dropin_draft0.conf" | tee -a "$LOG"

# --- install + restart ---
say "installing drop-in + restart"
sudo -n cp "$W/dropin_draft0.conf" "$DROPIN"
[ "$(sha $DROPIN)" = "$(sha $W/dropin_draft0.conf)" ] || die "installed drop-in sha mismatch"
sudo -n systemctl daemon-reload
sudo -n systemctl restart "$SVC"

# --- wait ready ---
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
[ "$READY" = "1" ] || die "service not ready after 900s"

# --- verify served arm ---
MID=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys;print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID" = "inkling-fp8-4x192k" ] || die "model id $MID != inkling-fp8-4x192k"
say "model id ok: $MID"
python3 - "$PORT" <<'EOF'
import json, sys, urllib.request
port = sys.argv[1]
body = json.dumps({"model": "inkling-fp8-4x192k",
                   "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                   "max_tokens": 12, "temperature": 1.0, "seed": 7}).encode()
req = urllib.request.Request("http://127.0.0.1:%s/v1/chat/completions" % port, data=body,
                             headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=300) as r:
    ev = json.loads(r.read())
m = ev["choices"][0]["message"]
text = (m.get("content") or m.get("reasoning_content") or "").strip()
assert text, "completion returned no text"
print("[swap] completion ok: %r" % text[:40])
EOF
say "SWAP DRAFT0 COMPLETE: program $SHA_PROG, deck $SHA_DECK_D0, model $MID, completion ok"