#!/usr/bin/env bash
# driver.sh — casper per-dispatch IRPF capture window (2026-12-14), run on casper as austinsr.
set -Eeuo pipefail

W=/home/austinsr/profwin-20261214
SVC=loom-serve-gfx12
PORT=8402
DROPIN=/etc/systemd/system/loom-serve-gfx12.service.d/99-profile.conf
BUNDLE=$W/step.irpf
LOG=$W/driver.log
WL=/home/austinsr/profwin-20261214
PROG=/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom
DECK=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
EXPECT_PROG=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
EXPECT_PROMPTS=9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c

mkdir -p "$W"; touch "$LOG"
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
mark() { echo "=== $(ts) $*" | tee -a "$LOG"; }

wait_ready() { # seconds; returns 2 if the unit is restart-looping (3 restarts)
  local n=${1:-300} i mid
  local n0; n0=$(systemctl show "$SVC" -p NRestarts --value 2>/dev/null || echo 0)
  for i in $(seq 1 "$n"); do
    mid=$(curl -s -m 5 "http://127.0.0.1:$PORT/v1/models" 2>/dev/null | python3 -c '
import json,sys
try:
    d=json.load(sys.stdin); print(d["data"][0]["id"] if d.get("data") else "")
except Exception: print("")' || true)
    if [ -n "$mid" ]; then echo "$mid"; return 0; fi
    local n1; n1=$(systemctl show "$SVC" -p NRestarts --value 2>/dev/null || echo 0)
    if [ $((n1 - n0)) -ge 3 ]; then return 2; fi
    sleep 2
  done
  return 1
}

restore() {
  local rc=$?
  trap - EXIT
  mark "restore start (rc=$rc)"
  sudo -n systemctl stop "$SVC" >/dev/null 2>&1 || true
  sudo -n rm -f "$DROPIN"
  sudo -n systemctl daemon-reload
  sudo -n systemctl reset-failed "$SVC" >/dev/null 2>&1 || true
  sudo -n systemctl start "$SVC" || true
  if m=$(wait_ready 60); then mark "restore: model $m active=$(systemctl is-active $SVC)"; else mark "RESTORE FAIL: model not listed"; fi
  mark "restore: program=$(sha256sum $PROG | cut -d' ' -f1)"
  python3 - <<'PY' 2>&1 | tee -a "$LOG" || mark "RESTORE WARN: completion failed"
import json, urllib.request
body=json.dumps({"model":"inkling-4x192k-agent","messages":[{"role":"user","content":"Reply with the single word: ok"}],"max_tokens":12,"temperature":1.0,"seed":7}).encode()
req=urllib.request.Request("http://127.0.0.1:8402/v1/chat/completions", data=body, headers={"Content-Type":"application/json","X-Loom-Model":"inkling-4x192k-agent"})
with urllib.request.urlopen(req, timeout=300) as r: ev=json.loads(r.read())
print("restore completion:", repr(ev["choices"][0]["message"].get("content","")[:40]))
PY
  mark "restore done"
  exit "$rc"
}
trap restore EXIT

mark "PRE unit=$(systemctl is-active $SVC) pid=$(systemctl show $SVC -p ExecMainPID --value)"
mark "PRE program=$(sha256sum $PROG | cut -d' ' -f1) deck=$(sha256sum $DECK | cut -d' ' -f1)"
[ "$(sha256sum $PROG | cut -d' ' -f1)" = "$EXPECT_PROG" ] || { mark "REFUSING: program sha mismatch"; exit 3; }

sudo -n tee "$DROPIN" >/dev/null <<'CONF'
[Service]
ExecStart=
ExecStart=/opt/loom/venv03/bin/loom-serve --device=amdgpu://GPU-df296ae94fa9916a --pool_backing=elastic --memory_bytes=32256mib --parameter_idle_ms=0 --listen=0.0.0.0:8402 --model=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json --device_profiling_mode=dispatch-events --device_profiling_output=/home/austinsr/profwin-20261214/step.irpf --device_profiling_flush_interval_ms=100
CONF
sudo -n systemctl daemon-reload
sudo -n systemctl stop "$SVC"
for i in $(seq 1 30); do [ "$(systemctl is-active $SVC || true)" = "inactive" ] && break; sleep 2; done
sudo -n systemctl reset-failed "$SVC" >/dev/null 2>&1 || true
rm -f "$BUNDLE"
sudo -n systemctl start "$SVC"
if m=$(wait_ready 300); then mark "profiled instance ready: model $m"; else mark "READY FAIL rc=$?"; exit 1; fi

mark "workload start (4x33k, max_new 16, temp 0, seed 7)"
python3 "$WL/workload.py" profwin --model inkling-4x192k-agent --prompts "$WL/prompts.json" \
  --expect-sha "$EXPECT_PROMPTS" --max-new 16 --temperature 0.0 --seed 7 --nsess 4 \
  --out "$W/summary.json" 2>&1 | tee -a "$LOG"
mark "workload done"

mark "stopping profiled instance to flush bundle"
sudo -n systemctl stop "$SVC" >/dev/null 2>&1 || true
sleep 2
ls -la "$BUNDLE" 2>/dev/null | tee -a "$LOG" || mark "NO BUNDLE"
sha256sum "$BUNDLE" 2>/dev/null | tee -a "$LOG" || true
exit 0
