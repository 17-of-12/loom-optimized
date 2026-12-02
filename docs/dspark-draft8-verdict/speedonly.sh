#!/bin/bash
# speedonly.sh <deck.json> <model-id> <tag>
set -u
DECK="$1"; MODEL="$2"; TAG="$3"
W=/home/austinsr/dspark20261202
A=/home/austinsr/apuprof
LOG=$W/serve-$TAG-spd.log
PIDF=$W/pid-spd
LIBDIR=$(dirname $(find ~/loom03 -name libiree.so | head -1))
PORT=8402
alive() { [ -f "$PIDF" ] && kill -0 "$(cat $PIDF)" 2>/dev/null; }
if ss -ltn | grep -q ":$PORT "; then echo "SPEED $TAG: ABORT port busy"; exit 1; fi
: > $LOG
env LD_LIBRARY_PATH=$LIBDIR nohup $A/apuproc \
  --device="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295" \
  --model="$DECK" --pool_backing=elastic --memory_bytes=28gib \
  --listen=0.0.0.0:$PORT --device_profiling_mode=dispatch-events,executable-metadata \
  --device_profiling_flush_interval_ms=5 --print_device_statistics >> $LOG 2>&1 &
PID=$!; echo $PID > $PIDF
echo "SPEED $TAG: start pid=$PID"
for i in $(seq 1 200); do
  grep -qF "\"address\":\"0.0.0.0:$PORT" $LOG 2>/dev/null && break
  alive || { echo "SPEED $TAG: FAILED no-ready"; tail -20 $LOG; exit 2; }
  sleep 3
done
for i in $(seq 1 100); do
  curl -sS -m 10 "http://127.0.0.1:$PORT/v1/status" -o $W/status-spd-$TAG.json
  st=$(python3 - $W/status-spd-$TAG.json << "PYEOF"
import json, sys
try:
    d = json.load(open(sys.argv[1]))
    for m in d.get("data", []):
        loom = (m.get("model") or {}).get("loom") or m.get("loom") or {}
        r = loom.get("registration")
        if r in ("ready", "failed"):
            print(r); break
    else:
        print("not-ready")
except Exception:
    print("not-ready")
PYEOF
)
  [ "$st" = "ready" ] && { echo "SPEED $TAG: registration ready"; break; }
  [ "$st" = "failed" ] && { echo "SPEED $TAG: registration FAILED"; cat $W/status-spd-$TAG.json | head -40; exit 3; }
  alive || break
  sleep 3
done
python3 $A/driver.py --url http://127.0.0.1:$PORT --model "$MODEL" --tag "$TAG" --mode run --chars 385000 --new 5 --cached 0 > $W/speed-$TAG.jsonl
echo "SPEED $TAG: driver done"
cat $W/speed-$TAG.jsonl
kill -TERM "$(cat $PIDF)" 2>/dev/null
for i in $(seq 1 45); do alive || break; sleep 2; done
alive && kill -KILL "$(cat $PIDF)" 2>/dev/null
rm -f $PIDF
echo "SPEED $TAG: done"
