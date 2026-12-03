#!/bin/bash
# start-prof.sh <mode> <tag> — start the profiled instance (production ExecStart + the
# profiling flags, --listen narrowed to 127.0.0.1), wait for registration=ready
# (bounded 300 s). Exit 0 = ready, 3 = instance died, 4 = not ready in time.
#
# <mode>  e.g. "dispatch-events,queue-events,executable-metadata" or "dispatch-events"
# <tag>   decode4x192k or prefill4x192k (bundle is $D/<tag>.irpf, log $D/serve-<tag>.log)
set -u
MODE="${1:?mode}"; TAG="${2:?tag}"
D="$HOME/apu-prof-20261203"
LOG="$D/serve-$TAG.log"
BUNDLE="$D/$TAG.irpf"
rm -f "$BUNDLE" "$LOG"
cd /home/austinsr/loom03
LD_LIBRARY_PATH=/home/austinsr/loom03/lib nohup /home/austinsr/loom03/bin/loom-serve \
  --device="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295" \
  --model=/home/austinsr/loom-decks/inkling-apu-pool64.json \
  --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib \
  --listen=127.0.0.1:8402 \
  --device_profiling_mode="$MODE" \
  --device_profiling_flush_interval_ms=200 \
  --device_profiling_output="$BUNDLE" \
  > "$LOG" 2>&1 &
PID=$!
echo "$PID" > "$D/serve.pid"
echo "started pid=$PID mode=$MODE bundle=$BUNDLE"
t0=$(date +%s)
reg=""
for i in $(seq 1 60); do
  sleep 5
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "DIED after $(( $(date +%s) - t0 ))s"
    tail -n 30 "$LOG"
    exit 3
  fi
  reg=$(curl -s -m 5 http://127.0.0.1:8402/v1/status 2>/dev/null | python3 -c '
import json,sys
try: d=json.load(sys.stdin)
except Exception: print(""); raise SystemExit
for m in d.get("data",[]):
    if m.get("id")=="inkling-apu-pool64":
        print((m.get("loom") or {}).get("registration","")); break
else: print("")' 2>/dev/null)
  if [ "$reg" = "ready" ]; then
    echo "READY after $(( $(date +%s) - t0 ))s mode=$MODE"
    exit 0
  fi
done
echo "NOT READY after 300s (last reg='${reg:-none}')"
tail -n 30 "$LOG"
exit 4
