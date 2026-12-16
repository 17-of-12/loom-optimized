#!/usr/bin/env bash
# deploy_w18a.sh — W18-A deploy driver. Runs AS austinsr ON CASPER.
# Pre-registered in w18a-deck-deploy/DEPLOY.md. Installs the draft_depth 0 deck
# (7581042b…) over the live draft_depth 2 deck (ab5de9d3…) at the same path, with a
# sha-sidecared backup in /home/austinsr/deploy/ and AUTOMATIC rollback on any
# verification failure. Program 534f6e73… / prepare 3a111c8a… / drop-in 7c5804bf…
# must be byte-identical before and after.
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
SHA_DECK_TO=7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e
MODEL=inkling-4x192k-agent
DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
CAND=$W/deck.d0.candidate
TS=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP=/home/austinsr/deploy/deploy-inkling-4x192k-agent.json.pre-w18adraft0.$TS
live_changed=0
mkdir -p "$W"
mark() { echo "[w18a $(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
gpu_state() {
  local vram faults pid
  vram=$( { rocm-smi -d 1 --showmeminfo vram 2>/dev/null || true; } | grep -m1 -oE 'Used Memory \(B\): [0-9]+' || true)
  faults=$(sudo -n dmesg 2>/dev/null | grep -c '0000:64:00.0.*page fault' || true)
  pid=$(systemctl show "$SVC" -p ExecMainPID --value)
  echo "$vram|$faults|$pid"
}
draft_counters() {
  curl -s -m 10 "http://127.0.0.1:$PORT/metrics" 2>/dev/null \
    | grep -E 'draft_proposed_tokens|draft_accepted_inputs' | tr '\n' ';' || true
}
fail() { # <reason> — auto-rollback if the live deck was already changed
  mark "FAIL: $*"
  if [ "$live_changed" = "1" ]; then
    mark "auto-rollback: invoking rollback_w18a.sh $BACKUP"
    if bash "$W/rollback_w18a.sh" "$BACKUP"; then
      mark "auto-rollback complete; service back on $SHA_DECK_FROM"
    else
      mark "CRITICAL: rollback script failed — MANUAL INTERVENTION REQUIRED (backup at $BACKUP)"
    fi
  fi
  exit 1
}

# ---- P0 preflight (read-only; any mismatch aborts before any mutation) -------
[ "$(systemctl is-active "$SVC")" = "active" ] || fail "unit not active"
[ "$(sha "$PKG/program/llm.loom")" = "$SHA_PROG" ] || fail "live program sha != $SHA_PROG"
[ "$(sha "$PKG/program/prepare.loom")" = "$SHA_PREP" ] || fail "prepare.loom sha mismatch"
[ "$(sha "$DROPIN")" = "$SHA_DROPIN" ] || fail "drop-in sha mismatch"
[ "$(sha "$DECK")" = "$SHA_DECK_FROM" ] || fail "deck sha mismatch (expected $SHA_DECK_FROM)"
[ -f "$CAND" ] || fail "candidate not uploaded"
[ "$(sha "$CAND")" = "$SHA_DECK_TO" ] || fail "candidate sha $(sha "$CAND") != $SHA_DECK_TO"
# the diff live-vs-candidate must be exactly the draft_depth line
NDIFF=$(diff "$DECK" "$CAND" | grep -c '^[<>]' || true)
[ "$NDIFF" = "2" ] || fail "deck diff is $NDIFF lines, expected 2 (one < one >) — refusing"
python3 - "$CAND" <<'EOF' || fail "candidate deck field assertions"
import json, sys
d = json.load(open(sys.argv[1]))
assert d["name"] == "inkling-4x192k-agent", d["name"]
f = d["definition"]
assert f["draft_depth"] == 0, f["draft_depth"]
assert f["rows"] == 4 and f["context_capacity"] == 196608
assert f["max_tokens"] == 8192 and f["admission_overtakes"] == 0
assert f["prefix_cache_capacity"] == 2
EOF
strays=$(ls "$PKG/program/"*.new 2>/dev/null || true)
[ -z "$strays" ] || fail "stray .new files in program dir: $strays"
MID=$(curl -s -m 6 "http://127.0.0.1:$PORT/v1/models" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])')
[ "$MID" = "$MODEL" ] || fail "model id $MID != $MODEL"
curl -s -m 10 "http://127.0.0.1:$PORT/v1/status" > "$W/status_pre.json" 2>/dev/null || true
draft_counters > "$W/draft_counters_pre.txt" 2>/dev/null || true
PRE_GPU=$(gpu_state)
mark "P0 preflight OK: program $SHA_PROG, prepare ok, drop-in ok, deck $SHA_DECK_FROM, candidate $SHA_DECK_TO (diff = draft_depth line only), model $MID, gpu=[$PRE_GPU], draft_counters=$(cat "$W/draft_counters_pre.txt")"

# ---- P1 backup (ledger naming; sha256 sidecar; verify) ------------------------
cp "$DECK" "$BACKUP" || fail "backup cp failed"
echo "$SHA_DECK_FROM  $(basename "$BACKUP")" > "$BACKUP.sha256"
( cd /home/austinsr/deploy && sha256sum -c "$(basename "$BACKUP").sha256" ) || fail "backup sidecar check failed"
[ "$(sha "$BACKUP")" = "$SHA_DECK_FROM" ] || fail "backup sha mismatch"
mark "P1 backup OK: $BACKUP = $SHA_DECK_FROM (+ sidecar)"

# ---- P2 install (.new + sha verify + atomic mv over the live deck path) -------
cp "$CAND" "$DECK.new" || fail "cp to deck.new failed"
nsha=$(sha "$DECK.new")
if [ "$nsha" != "$SHA_DECK_TO" ]; then
  rm -f "$DECK.new"
  fail "deck.new sha $nsha != $SHA_DECK_TO — removed, live deck untouched"
fi
mv "$DECK.new" "$DECK" || fail "mv over live deck failed"
live_changed=1
lsha=$(sha "$DECK")
[ "$lsha" = "$SHA_DECK_TO" ] || fail "deck sha after mv $lsha != $SHA_DECK_TO"
python3 - "$DECK" <<'EOF' || fail "installed deck field re-parse"
import json, sys
d = json.load(open(sys.argv[1]))
assert d["name"] == "inkling-4x192k-agent" and d["definition"]["draft_depth"] == 0
EOF
mark "P2 install OK: $DECK = $lsha (draft_depth 0)"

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
[ "$(sha "$PKG/program/llm.loom")" = "$SHA_PROG" ] || fail "program sha drifted after restart"
[ "$(sha "$PKG/program/prepare.loom")" = "$SHA_PREP" ] || fail "prepare.loom changed"
[ "$(sha "$DROPIN")" = "$SHA_DROPIN" ] || fail "drop-in changed"
[ "$(sha "$DECK")" = "$SHA_DECK_TO" ] || fail "deck sha drifted after restart"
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
curl -s -m 10 "http://127.0.0.1:$PORT/v1/status" > "$W/status_post.json" 2>/dev/null || true
draft_counters > "$W/draft_counters_post.txt" 2>/dev/null || true
POST_GPU=$(gpu_state)
mark "P4 verify OK: program $SHA_PROG unchanged, prepare unchanged, drop-in unchanged, deck $SHA_DECK_TO, model $MID2, completion $CTEXT, gpu=[$POST_GPU] (baseline [$PRE_GPU]), draft_counters=$(cat "$W/draft_counters_post.txt")"

# ---- receipt ----------------------------------------------------------------------
python3 - "$TS" "$BACKUP" "$SHA_PROG" "$SHA_PREP" "$SHA_DROPIN" "$SHA_DECK_FROM" "$SHA_DECK_TO" "$MID2" "$CTEXT" "$PRE_GPU" "$POST_GPU" "$W/deploy_receipt.json" <<'EOF'
import json, sys, datetime
(ts, backup, prog, prep, dropin, deck_from, deck_to, mid, ctext,
 pre_gpu, post_gpu, out) = sys.argv[1:13]
def gpu(s):
    vram, faults, pid = s.split("|")
    return {"vram_used_B": vram, "gpu_page_faults_cum": int(faults), "ExecMainPID": int(pid)}
json.dump({"deployed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           "ts": ts, "backup": backup,
           "program_sha_unchanged": prog, "prepare_sha_unchanged": prep,
           "dropin_sha_unchanged": dropin,
           "deck_sha_from": deck_from, "deck_sha_to": deck_to,
           "change": "definition.draft_depth 2 -> 0; every other deck field byte-identical",
           "model_id": mid, "completion": ctext,
           "gpu_before": gpu(pre_gpu), "gpu_after": gpu(post_gpu),
           "verdict": "DEPLOY_OK"}, open(out, "w"), indent=1)
EOF
# NOTE 2026-12-16: the first execution of this driver hit a slice bug here
# (sys.argv[1:12] for 12 args -> ValueError, receipt not written; the deploy
# itself had already passed P0-P4). Fixed to [1:13]; the first run's receipt
# was regenerated on casper from the driver log's recorded values.
mark "DEPLOY_OK — receipt $W/deploy_receipt.json; soak next (soak_w18a.sh)"