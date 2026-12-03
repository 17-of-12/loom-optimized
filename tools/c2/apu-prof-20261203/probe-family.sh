#!/bin/bash
# probe-family.sh <family> <tag> — bring up the profiled instance with ONE data family,
# wait for readyz (hard cap 90 s), fire one small request, SIGTERM, inspect the bundle.
set -u
FAM="$1"; TAG="$2"
D="$HOME/apu-prof-20261203"
LOG="$D/probe-$TAG.log"
BUNDLE="$D/probe-$TAG.irpf"
rm -f "$BUNDLE"
cd /home/austinsr/loom03
LD_LIBRARY_PATH=/home/austinsr/loom03/lib nohup /home/austinsr/loom03/bin/loom-serve \
  --device="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295" \
  --model=/home/austinsr/loom-decks/inkling-apu-pool64.json \
  --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib \
  --listen=127.0.0.1:8402 \
  --device_profiling_mode="$FAM" --device_profiling_output="$BUNDLE" \
  > "$LOG" 2>&1 &
PID=$!
ready=""
for i in $(seq 1 18); do
  sleep 5
  if ! kill -0 $PID 2>/dev/null; then echo "DIED after ~$((i*5))s"; break; fi
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 3 http://127.0.0.1:8402/v1/readyz 2>/dev/null)
  if [ "$code" = "200" ]; then ready=yes; echo "READY after ~$((i*5))s"; break; fi
done
if [ -n "$ready" ]; then
  curl -s -m 120 http://127.0.0.1:8402/v1/chat/completions \
    -H "Content-Type: application/json" \
    -d '{"model":"inkling-apu-pool64","messages":[{"role":"user","content":"Count from 1 to 10 in words, one per line."}],"max_tokens":48,"stream":false}' \
    > "$D/probe-$TAG-completion.json"
  echo "completion: $(head -c 200 $D/probe-$TAG-completion.json)"
  sleep 5
  kill -TERM $PID
  for i in $(seq 1 24); do kill -0 $PID 2>/dev/null || break; sleep 5; done
  if kill -0 $PID 2>/dev/null; then echo "STILL ALIVE after 120 s, KILL"; kill -KILL $PID; fi
fi
echo "--- log tail:"; tail -n 5 "$LOG"
if [ -f "$BUNDLE" ]; then ls -l "$BUNDLE"; echo "first12: $(head -c 12 "$BUNDLE" | od -An -tx1)"; else echo "NO BUNDLE"; fi
