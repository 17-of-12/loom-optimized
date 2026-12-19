#!/bin/bash
set -u
WORK=/home/austinsr/nemochonk-eval-20261219
mkdir -p "$WORK"
exec > >(tee "$WORK/start.log") 2>&1
echo "START $(date -u +%Y-%m-%dT%H:%M:%SZ)"
MODEL_DIR=/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom
LOOM=/home/austinsr/loom03/bin/loom-serve
export LD_LIBRARY_PATH=/home/austinsr/loom03/lib
DEVICE='amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295'
systemctl is-active loom-serve-apu loom-pool-guard-apu > "$WORK/snapshot-units.txt" 2>&1 || true
systemctl cat loom-serve-apu > "$WORK/snapshot-loom-serve-apu.service" 2>&1 || true
systemctl cat loom-pool-guard-apu > "$WORK/snapshot-loom-pool-guard-apu.service" 2>&1 || true
sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom \
  /home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom \
  /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json > "$WORK/snapshot-shas.txt" 2>&1 || true
sudo -n systemctl stop loom-pool-guard-apu || true
sudo -n systemctl stop loom-serve-apu || true
for i in $(seq 1 60); do ss -ltnp 2>/dev/null | grep -q ':8402' || break; sleep 1; done
cd /home/austinsr/loom03
setsid nohup "$LOOM" --device="$DEVICE" --model="$MODEL_DIR" --pool_backing=elastic \
  --listen=127.0.0.1:8402 > "$WORK/nemochonk-serve.log" 2>&1 &
echo $! > "$WORK/nemochonk.pid"
echo "nemochonk pid=$(cat "$WORK/nemochonk.pid")"
for i in $(seq 1 300); do
  if curl -s --max-time 3 http://127.0.0.1:8402/v1/models 2>/dev/null | grep -q '"ready"'; then
    echo "READY after $((i*2))s"; break
  fi
  sleep 2
done
curl -s --max-time 10 http://127.0.0.1:8402/v1/models > "$WORK/models.json" || true
python3 - <<'PY'
import json,urllib.request
d=json.load(open('/home/austinsr/nemochonk-eval-20261219/models.json'))
ids=[m.get('id') for m in d.get('data',[])]
print('models',ids)
body=json.dumps({"model":ids[0],"messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],"max_tokens":64,"temperature":0,"reasoning_effort":"low"}).encode()
r=urllib.request.Request('http://127.0.0.1:8402/v1/chat/completions',data=body,headers={'Content-Type':'application/json'})
try:
    j=json.load(urllib.request.urlopen(r,timeout=120))
    print('probe',j['choices'][0]['message'].get('content'),j.get('usage'))
except Exception as e:
    print('probe error',repr(e))
PY
echo "START DONE $(date -u +%Y-%m-%dT%H:%M:%SZ)"
