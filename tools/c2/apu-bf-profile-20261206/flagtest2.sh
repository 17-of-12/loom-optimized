#!/bin/bash
# flagtest2.sh — same as flagtest.sh plus --device_profiling_flush_interval_ms=100,
# and a second (8k-prefill) request after a tiny warm-up: proves the ring keeps
# flushing instead of dropping everything after the first 4096 records.
set -u
T=/tmp/flagtest2
rm -f $T.log
sudo -n systemctl stop loom-pool-guard-apu
sudo -n systemctl stop loom-serve-apu
for i in $(seq 1 40); do
  sudo -n fuser /dev/kfd 2>/dev/null | grep -q . || break
  sleep 2
done
cd /home/austinsr/loom03
env LD_LIBRARY_PATH=/home/austinsr/loom03/lib /home/austinsr/loom03/bin/loom-serve \
  --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295 \
  --model=/home/austinsr/loom-decks/inkling-apu-pool64.json \
  --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:8402 \
  --device_profiling_mode=dispatch-events --print_device_statistics \
  --device_profiling_flush_interval_ms=100 > $T.log 2>&1 &
SPID=$!
ok=0
for i in $(seq 1 120); do
  r=$(curl -s -m 3 http://127.0.0.1:8402/readyz)
  if [ "$r" = '{"status":"ready"}' ]; then ok=1; break; fi
  kill -0 $SPID 2>/dev/null || break
  sleep 3
done
echo "ready=$ok after $i polls"
/usr/bin/python3 - <<'PY'
import requests, time
def chat(content, mt, label):
    body = {"model": "inkling-apu-pool64",
            "messages": [{"role": "user", "content": content}],
            "max_tokens": mt, "temperature": 0.0, "stream": True,
            "stream_options": {"include_usage": True}}
    t0 = time.time()
    with requests.post("http://127.0.0.1:8402/v1/chat/completions", json=body,
                       stream=True, timeout=900) as r:
        n = sum(1 for line in r.iter_lines() if line.startswith(b"data: {"))
    print(label, "ok, chunks:", n, "wall: %.1fs" % (time.time() - t0), flush=True)
chat("Say hi.", 4, "warmup")
doc = open("/home/austinsr/apu-bf-profile-20261206/kit/loom-benchmark/data/doc_32000.txt", "rb").read()[:36510].decode("utf-8")
chat("Summarize this documentation in one sentence.\n\n" + doc, 4, "pf8k")
PY
kill -TERM $SPID
wait $SPID
echo "serve exit rc=$?"
