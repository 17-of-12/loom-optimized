#!/usr/bin/env bash
# kl_arm_c1.sh <A|B>
# One KL capture arm for the C1 lane on strix-play (192.168.6.143, gfx1151 APU).
#
# Adapted from spangard's kl_arm.sh (tools/c2/spangard-20261130/card/scripts/kl_arm.sh,
# headp40-proven) with the strix-play differences, each documented here:
#
#  1. UNIT=loom-serve-apu (not loom-serve-gfx12); DDIR=/etc/systemd/system/loom-serve-apu.service.d
#  2. This host has NO production drop-in: the production ExecStart lives in the main unit
#     file. The production config is pinned by UNIT_SHA instead of a drop-in backup, and the
#     precondition is that the drop-in dir is EMPTY. Restore verification = dir empty again
#     + main unit sha unchanged.
#  3. --memory_bytes stays 64gib (the APU pool regime the pool arithmetic is based on:
#     64 GiB / 20,480 B = 3,355,440 positions; docs/50 row 104). The spangard 28->26 gib
#     trim was that host's VRAM policy; it does not apply to the APU unified pool.
#  4. loom-pool-guard-apu is LEFT RUNNING: its only action is a restart when :8402 is
#     reachable AND the production model reports registration "failed". During the arm
#     window :8402 is closed (the arm serves :8405), so the guard only logs "unreachable".
#     Verified in /home/austinsr/loom03/tools/loom-pool-guard.py step(): unreachable -> no
#     restart; absent model -> no restart.
#  5. Analyzer + npz check use the lane venv ($PY): /usr/bin/python3 on this host has no
#     numpy/tokenizers (KL-CAPTURE-NOTES trap 4; the spangard host's system python did).
#  6. TOK = the production pool64 package tokenizer (sha 440cd8cf...; byte-identical to the
#     c1relbias package tokenizer the C1 lane used). Capture row 800,256 B = 200,064 padded
#     f32 (llm_config vocab 200058) - the analyzer constants and the probe divisor match.
#
# Protocol (same as spangard): preconditions -> deploy second drop-in 10-klc1.conf running
# the capture package on :8405 -> bounded capture probe (30 x 20 s) -> capture (184k corpus,
# 512-token appends, 360-row check) -> restore (drop-in removed, byte-verified empty dir,
# full prod check: unit sha, active, /v1/models, real completion).
# The HOST driver wraps this whole call in `timeout 2400`.
#
# LOAD REHEARSAL + FAIL-FAST (L4 contract, docs/50 row 116): the :8405 readiness loop and
# the post-restore :8402 readiness loop both end with the SHARED poller
# (tools/c2/windowlib/registration_poll.py, staged into the lane's windowlib/ on the box;
# override with REGISTRATION_POLL). A terminal registration rejection ends the window here
# with the error block pasted, instead of waiting out the 96 x 10 s loop for a state
# /v1/models cannot describe. The bounded capture probe that follows is this arm's own
# load rehearsal: the capture path must produce rows before the 184k capture is spent.
set -Eeuo pipefail
ARM=${1:?usage: kl_arm_c1.sh <A|B>}
W=/home/austinsr/kl-c1-20261211/window
mkdir -p "$W"
B=$W/kl-$ARM
mkdir -p "$B"
exec > >(tee "$B/log") 2>&1
UNIT=loom-serve-apu
UNITFILE=/etc/systemd/system/loom-serve-apu.service
DDIR=/etc/systemd/system/loom-serve-apu.service.d
ARM_DROPIN=$DDIR/10-klc1.conf
UNIT_SHA=7f0f25a92c6322e24eea81bd6f770e9a8bd4e1ac1bdb7c0d9ab1c010106c4ff5
PORT=8405
PROD_PORT=8402
CAPS=/home/austinsr/kl-c1-20261211
TOK=/home/austinsr/models/Inkling-attnv2-pool64/tokenizer.json
TOK_SHA=440cd8cf3b7f6ba2dcd37e710aa2880e2a306306b2af2f075703177d84c2c8be
PY=$CAPS/venv/bin/python3
CORPUS=/tmp/kl-entropy.txt
CORPUS_SHA=030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3
LIVE_PATH=/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom
LIVE_SHA=c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
MODEL="klc1-kl-$ARM-seq"
NPZ=$B/kl-$ARM.npz
sha_of() { sha256sum "$1" | cut -d' ' -f1; }
die() { echo "[kl-$ARM] REFUSING: $*" >&2; exit 1; }
log() { echo "[$(date -u +%H:%M:%S)] [kl-$ARM] $*"; }

# --- preconditions -------------------------------------------------------
[ "$(sha_of $CORPUS)" = "$CORPUS_SHA" ] || die "corpus sha moved (no re-synthesis pre-registered)"
[ "$(sha_of $TOK)" = "$TOK_SHA" ] || die "tokenizer sha moved"
[ "$(sha_of $UNITFILE)" = "$UNIT_SHA" ] || die "production unit file changed (re-pin before running)"
[ -z "$(ls -A $DDIR 2>/dev/null)" ] || die "drop-in dir not empty - another lane may hold the window: $(ls -A $DDIR)"
[ "$(sha_of $LIVE_PATH)" = "$LIVE_SHA" ] || die "production program moved"
[ -d "$CAPS/$ARM-seq/program" ] || die "capture package missing: $CAPS/$ARM-seq"
[ -f "$CAPS/doc-$ARM.json" ] || die "capture doc missing: $CAPS/doc-$ARM.json"
[ -x "$PY" ] || die "lane venv python missing: $PY"
[ -f "$CAPS/kl_depth2.py" ] || die "analyzer missing: $CAPS/kl_depth2.py"
[ "$(sha_of $CAPS/kl_depth2.py)" = "4a12e557c03c4178a40016884803f03cebc3ab3765b3c121b6baaa9c98ba99c9" ] || die "analyzer sha moved"
systemctl is-active loom-pool-guard-apu >/dev/null 2>&1 || log "WARN: pool guard not active (it is passive during the window, but noting)"

# --- deploy: second drop-in on :8405 --------------------------------------
base=$(sed -n 's/^ExecStart=//p' "$UNITFILE" | grep -v '^[[:space:]]*$' | tail -1)
[ -n "$base" ] || die "cannot parse production ExecStart from unit file"
arm_cmd=$(echo "$base" \
  | sed -e "s|--model=[^ ]*|--model=$CAPS/doc-$ARM.json|" \
        -e 's|--listen=0.0.0.0:8402|--listen=0.0.0.0:8405|')
[ "$arm_cmd" != "$base" ] || die "no substitution happened"
[ "$(echo "$arm_cmd" | grep -o -- '--model=' | wc -l)" = "1" ] || die "expected exactly one --model="
[ "$(echo "$arm_cmd" | grep -o -- '--memory_bytes=64gib' | wc -l)" = "1" ] || die "memory_bytes must stay 64gib (APU pool regime)"
log "arm cmd: $arm_cmd"
{
  echo "[Service]"
  echo "ExecStart="
  echo "ExecStart=$arm_cmd"
  echo "Restart=on-failure"
  echo "RestartSec=10"
} | timeout 30 sudo -n tee "$ARM_DROPIN" >/dev/null
timeout 30 sudo -n systemctl daemon-reload
timeout 600 sudo -n systemctl restart "$UNIT"
ready=0
for i in $(seq 1 96); do
  if timeout 10 curl -sf "http://127.0.0.1:${PORT}/v1/models" 2>/dev/null | head -c 200 | grep -q .; then
    log ":$PORT ready after ~$((i * 10))s"
    ready=1; break
  fi
  sleep 10
done
[ "$ready" = 1 ] || die "service not ready on :$PORT after deploy"
# L4 fail-fast (docs/50 row 116): the shared poller reads /v1/status on :8405; a terminal
# registration rejection ends the window here with the error block pasted.
REGISTRATION_POLL=${REGISTRATION_POLL:-$HOME/kl-c1-20261211/windowlib/registration_poll.py}
[ -f "$REGISTRATION_POLL" ] || die "shared poller missing at $REGISTRATION_POLL (stage tools/c2/windowlib/registration_poll.py into the lane's windowlib/ on the box; L4 contract, docs/50 row 116)"
timeout 660 python3 "$REGISTRATION_POLL" --url "http://127.0.0.1:$PORT" --model "$MODEL" --timeout 600 --interval 5 || die "arm registration not ready / terminally rejected on :$PORT (poller output above)"

# --- capture probe (bounded 30 x 20 s) ------------------------------------
$PY - "$PORT" "$MODEL" <<'EOF' || die "capture probe failed"
import base64, json, sys, time, urllib.request, urllib.error
port, model = sys.argv[1], sys.argv[2]
toks = [49956, 99876, 1590, 468, 957, 374, 2762, 2152] * 8
t0 = time.time()
for attempt in range(1, 31):
    body = json.dumps({"model": model, "position": 0, "token_ids": toks}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/sequences", data=body,
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream"})
    try:
        rows = 0
        with urllib.request.urlopen(req, timeout=180) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").rstrip("\n")
                if line.startswith("data: "):
                    d = json.loads(line[6:])
                    if "data" in d:
                        rows += len(base64.b64decode(d["data"])) // 800256
        if rows >= 1:
            print(f"[probe] capture path live: {rows} row(s) (attempt {attempt}, {time.time()-t0:.0f}s)")
            sys.exit(0)
        print(f"[probe] attempt {attempt}: no capture rows", flush=True)
    except urllib.error.HTTPError as e:
        detail = ""
        if e.code in (500, 502, 503):
            detail = e.read()[:300].decode(errors="replace")
        print(f"[probe] attempt {attempt} ({time.time()-t0:.0f}s): HTTP {e.code} {detail}", flush=True)
        if "unable to open file" in detail:
            sys.exit(f"probe: model.path missing (not a warm-up race): {detail}")
    except Exception as e:  # noqa: BLE001
        print(f"[probe] attempt {attempt} ({time.time()-t0:.0f}s): {type(e).__name__}: {e}", flush=True)
    time.sleep(20)
sys.exit("probe: capture path not live after 30 attempts")
EOF
log "probe OK; capturing"

# --- capture: 184k corpus, 512-token appends, 360 rows ---------------------
timeout 1800 $PY $CAPS/kl_depth2.py "http://127.0.0.1:$PORT" "$MODEL" "$TOK" "$CORPUS" "$NPZ" 512
[ -f "$NPZ" ] || die "npz missing ($NPZ)"
$PY - "$NPZ" <<'EOF' || die "npz row check failed"
import sys, hashlib
import numpy as np
p = sys.argv[1]
z = np.load(p)
keys = sorted((k for k in z.files if k.startswith("d")), key=lambda k: int(k[1:]))
h = hashlib.sha256(open(p, "rb").read()).hexdigest()
print(f"[npz] {p}: {len(keys)} rows, sha256 {h}")
assert len(keys) == 360, f"expected 360 rows (184000/512), got {len(keys)}"
EOF

# --- restore: byte-identical production + full prod check -----------------
timeout 30 sudo -n rm -f "$ARM_DROPIN"
[ -z "$(ls -A $DDIR 2>/dev/null)" ] || die "drop-in dir not empty after restore"
[ "$(sha_of $UNITFILE)" = "$UNIT_SHA" ] || die "unit file sha changed during the arm"
timeout 30 sudo -n systemctl daemon-reload
timeout 600 sudo -n systemctl restart "$UNIT"
ready=0
for i in $(seq 1 96); do
  if timeout 10 curl -sf "http://127.0.0.1:${PROD_PORT}/v1/models" 2>/dev/null | head -c 200 | grep -q .; then
    log "production ready on :$PROD_PORT after ~$((i * 10))s"
    ready=1; break
  fi
  sleep 10
done
[ "$ready" = 1 ] || die "production not ready after restore"
timeout 660 python3 "$REGISTRATION_POLL" --url "http://127.0.0.1:$PROD_PORT" --model-any --timeout 600 --interval 5 || die "production registration not ready / terminally rejected after restore (poller output above)"
timeout 30 sudo -n systemctl is-active "$UNIT" | grep -q '^active$' || die "unit not active after restore"
[ "$(sha_of $LIVE_PATH)" = "$LIVE_SHA" ] || die "program sha != live after restore"
timeout 20 curl -sf "http://127.0.0.1:${PROD_PORT}/v1/models" | grep -q . || die "/v1/models empty after restore"
$PY - "$PROD_PORT" <<'EOF' || die "completion failed after restore"
import json, sys, time, os, urllib.request
port = sys.argv[1]
salt = f"klc1-kl-restore-{int(time.time())}-{os.getpid()}"
body = json.dumps({"model": "inkling-apu-pool64-d3-rebased",
                   "messages": [{"role": "user",
                                 "content": f"Reply with the single word: ok ({salt})"}],
                   "max_tokens": 32, "temperature": 1.0}).encode()
req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions",
                             data=body, headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=120) as r:
    ev = json.loads(r.read())
text = ev["choices"][0]["message"].get("content") or ev["choices"][0]["message"].get("reasoning_content") or ""
if not text.strip():
    sys.exit("completion returned no text")
print(f"[prod] {salt}: completion ok, len={len(text)}, first={text.strip()[:60]!r}")
EOF
log "ARM $ARM DONE: captured + production restored + verified"
