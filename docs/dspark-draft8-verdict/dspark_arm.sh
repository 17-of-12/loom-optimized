#!/bin/bash
# dspark_arm.sh <deck.json> <model-id> <tag> <kind: probe|burst>
# probe: start, await registration outcome (ready|failed|death), dump status+log, stop.
# burst: start, await registration, status, burst1 (4x60K), status, burst2, status,
#        speed (2 pings + 5 fresh 127K) if survived, stop.
set -u
DECK="$1"; MODEL="$2"; TAG="$3"; KIND="${4:-burst}"
W=/home/austinsr/dspark20261202
A=/home/austinsr/apuprof
LOG=$W/serve-$TAG.log
PIDF=$W/pid
LIBDIR=$(dirname $(find ~/loom03 -name libiree.so | head -1))
PORT=8402

alive() { [ -f "$PIDF" ] && kill -0 "$(cat $PIDF)" 2>/dev/null; }
stop_server() {
  if alive; then
    kill -TERM "$(cat $PIDF)" 2>/dev/null
    for i in $(seq 1 60); do alive || break; sleep 2; done
    if alive; then kill -KILL "$(cat $PIDF)" 2>/dev/null; fi
    rm -f "$PIDF"
  fi
  sleep 2
}
status_dump() { # $1 = label
  curl -sS -m 10 "http://127.0.0.1:$PORT/v1/status" -o "$W/status-$1.json" || echo "ARM $TAG: status-$1 fetch failed"
  curl -sS -m 10 "http://127.0.0.1:$PORT/v1/models" -o "$W/models-$1.json" || true
}
reg_state() { python3 - "$W/status-$1.json" << 'PYEOF'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
    for m in d.get("data", []):
        loom = (m.get("model") or {}).get("loom") or m.get("loom") or {}
        print(loom.get("registration"), m.get("id") or m.get("name"))
except Exception as e:
    print("parse-error", e)
PYEOF
}
reg_check() { # $1 = json file ; prints ready|failed|not-ready
  python3 - "$1" << 'PYEOF'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
    for m in d.get("data", []):
        loom = (m.get("model") or {}).get("loom") or m.get("loom") or {}
        r = loom.get("registration")
        if r in ("ready", "failed"):
            print(r)
            break
    else:
        print("not-ready")
except Exception:
    print("not-ready")
PYEOF
}
pool_dump() { # $1 = json file ; print retained pool bytes in GiB
  python3 - "$1" << 'PYEOF'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
    r = d["server"]["resources"]["pools"][0]["memory"]["retained"]
    print("  retained: limit %.3f reserved %.3f committed %.3f cached %.3f peak %.3f (GiB)" % (
        r["limit_bytes"]/2**30, r["reserved_bytes"]/2**30, r["committed_bytes"]/2**30,
        r["cached_bytes"]/2**30, r["peak_bytes"]/2**30))
except Exception as e:
    print("  pool parse error:", e)
PYEOF
}

if ss -ltn | grep -q ":$PORT "; then echo "ARM $TAG: ABORT port $PORT busy"; exit 1; fi
: > $LOG
env LD_LIBRARY_PATH=$LIBDIR nohup $A/apuproc \
  --device="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295" \
  --model="$DECK" --pool_backing=elastic --memory_bytes=28gib \
  --listen=0.0.0.0:$PORT --device_profiling_mode=dispatch-events,executable-metadata \
  --device_profiling_flush_interval_ms=5 --print_device_statistics >> $LOG 2>&1 &
PID=$!; echo $PID > $PIDF
echo "ARM $TAG: start pid=$PID deck=$DECK"

ready=0
for i in $(seq 1 200); do
  if grep -qF "\"address\":\"0.0.0.0:$PORT" $LOG 2>/dev/null; then ready=1; break; fi
  alive || break
  sleep 3
done
if [ $ready -ne 1 ]; then echo "ARM $TAG: FAILED ready timeout (log tail):"; tail -30 $LOG; stop_server; exit 2; fi
echo "ARM $TAG: ready"

if [ "$KIND" = "probe" ]; then
  outcome=timeout
  for i in $(seq 1 80); do
    alive || { outcome=death; break; }
    curl -sS -m 5 "http://127.0.0.1:$PORT/v1/status" -o $W/status-probe.json 2>/dev/null
    state=$(reg_check $W/status-probe.json)
    case "$state" in
      ready)  outcome=ready;  break ;;
      failed) outcome=failed; break ;;
    esac
    sleep 3
  done
  status_dump probe
  echo "ARM $TAG PROBE outcome=$outcome registration=$(reg_state probe)"
  echo "ARM $TAG PROBE pool at probe:"; pool_dump $W/status-probe.json
  echo "ARM $TAG PROBE log diagnostics:"
  grep -inE "error|fail|reject|invalid|required|violation|diagnostic|assert|draft" $LOG | head -40
  echo "ARM $TAG PROBE log tail:"
  tail -25 $LOG
  stop_server
  echo "ARM $TAG: done (probe)"
  exit 0
fi

# ---- burst kind ----
reg_ok=0
for i in $(seq 1 100); do
  status_dump start
  st=$(reg_check $W/status-start.json)
  case "$st" in
    ready)  reg_ok=1; break ;;
    failed) echo "ARM $TAG: registration failed at poll $i"; break ;;
  esac
  alive || break
  sleep 3
done
if [ $reg_ok -ne 1 ]; then echo "ARM $TAG: FAILED registration (log tail):"; tail -30 $LOG; stop_server; exit 3; fi
echo "ARM $TAG: registration ready"
echo "ARM $TAG pool at start:"; pool_dump $W/status-start.json

echo "ARM $TAG: burst1 (4 x 60K concurrent, seeds 0-3)"
python3 $W/burst4.py "http://127.0.0.1:$PORT" "$MODEL" "$TAG" b1 0 165000 > $W/burst1-$TAG.jsonl
ok1=$(grep -c '"ok": true' $W/burst1-$TAG.jsonl)
status_dump b1
echo "ARM $TAG: burst1 ok=$ok1/4"; echo "ARM $TAG pool after b1:"; pool_dump $W/status-b1.json
cat $W/burst1-$TAG.jsonl

echo "ARM $TAG: burst2 (4 x 60K concurrent, seeds 4-7)"
python3 $W/burst4.py "http://127.0.0.1:$PORT" "$MODEL" "$TAG" b2 4 165000 > $W/burst2-$TAG.jsonl
ok2=$(grep -c '"ok": true' $W/burst2-$TAG.jsonl)
status_dump b2
echo "ARM $TAG: burst2 ok=$ok2/4"; echo "ARM $TAG pool after b2:"; pool_dump $W/status-b2.json
cat $W/burst2-$TAG.jsonl
echo "ARM $TAG: registration after=$(reg_state b2)"

survive=0
[ $((ok1 + ok2)) -ge 2 ] && [ "$(reg_state b2 | awk '{print $1}')" = "ready" ] && alive && survive=1
if [ $survive -eq 1 ]; then
  echo "ARM $TAG: SURVIVED (ok total $((ok1+ok2))/8) -> speed: 2 pings + 5 fresh 385000-char"
  python3 $A/driver.py --url http://127.0.0.1:$PORT --model "$MODEL" --tag "$TAG" --mode run --chars 385000 --new 5 --cached 0 > $W/speed-$TAG.jsonl
  cat $W/speed-$TAG.jsonl
else
  echo "ARM $TAG: NOT survived (ok total $((ok1+ok2))/8) -> no speed run"
fi
stop_server
echo "ARM $TAG: done"
