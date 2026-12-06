#!/bin/bash
# flagtest.sh — verify that --device_profiling_mode=dispatch-events + --print_device_statistics
# makes the HAL print per-dispatch-function rows at shutdown. Runs on strix-play.
set -u
T=/tmp/flagtest
rm -f $T.log $T.err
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
  --device_profiling_mode=dispatch-events --print_device_statistics > $T.log 2>&1 &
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
import requests
body = {"model": "inkling-apu-pool64",
        "messages": [{"role": "user", "content": "Write a 200 word essay about lighthouses."}],
        "max_tokens": 8, "temperature": 0.0, "stream": True,
        "stream_options": {"include_usage": True}}
with requests.post("http://127.0.0.1:8402/v1/chat/completions", json=body,
                   stream=True, timeout=600) as r:
    n = sum(1 for line in r.iter_lines() if line.startswith(b"data: {"))
print("request ok, chunks:", n)
PY
kill -TERM $SPID
wait $SPID
echo "serve exit rc=$?"
