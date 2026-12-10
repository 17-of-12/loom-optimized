#!/bin/bash
# fp4l2 fp4-arm registration diagnostic (runs ON the APU). NOT the smoke: the
# smoke already stopped at its 3-min bound (no health in 300 s). This observes,
# for one bounded 600 s, whether the fp4 arm registration completes, hangs or
# fails, and what /health actually reports during the window (status + body),
# listener state, and process CPU. Then restores production and verifies it.
set -u
ARM=/home/austinsr/models/Inkling-apu-smoke-arm-fp4
DECK=/home/austinsr/loom-decks/inkling-apu-smoke-arm-fp4.json
LOG=$ARM/diag-arm-fp4.log
DEV="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295"
SERVE=/home/austinsr/loom03/bin/loom-serve
PORT=8402
SMOKE_ID=inkling-apu-smoke-arm-fp4
PROD_ID=inkling-apu-pool64-d3-rebased
t0=$(date +%s)
say() { echo "[$(date +%H:%M:%S)] $*" | tee -a "$LOG"; }

say "DIAG preflight"
st=$(systemctl is-active loom-serve-apu 2>/dev/null)
[ "$st" = active ] || { say "STOP unit not active pre-diag ($st)"; exit 2; }
curl -fsS -m 5 http://127.0.0.1:$PORT/health -o /dev/null || { say "STOP no health pre-diag"; exit 2; }

say "DIAG stop unit"
sudo systemctl stop loom-serve-apu
for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
pgrep -x loom-serve >/dev/null && { say "STOP loom-serve still running after stop"; exit 2; }

say "DIAG start fp4 smoke serve (fresh log)"
: > "$ARM/smoke-serve.log"
cd /home/austinsr/loom03 || exit 2
LD_LIBRARY_PATH=/home/austinsr/loom03/lib nohup $SERVE --device=$DEV --model=$DECK \
  --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:$PORT \
  >> "$ARM/smoke-serve.log" 2>&1 &
SPID=$!
echo "pid $SPID launch $(date -Is)" | tee -a "$LOG"

say "DIAG observe (<=600 s, sample every 20 s)"
health_ok=""
for i in $(seq 1 30); do
  sleep 20
  el=$(( $(date +%s) - t0 ))
  alive=$(kill -0 $SPID 2>/dev/null && echo yes || echo no)
  cpu=$(ps -o %cpu=,etime=,time= -p $SPID 2>/dev/null | tr -s ' ' || echo "-")
  lst=$(ss -tln 2>/dev/null | grep -c ":$PORT " || true)
  lns=$(wc -l < "$ARM/smoke-serve.log" 2>/dev/null || echo 0)
  if [ -z "$health_ok" ]; then
    hb=$(curl -s -m 3 -o /tmp/diag_health_body -w '%{http_code}' http://127.0.0.1:$PORT/health 2>/dev/null || echo conn-fail)
    hbody=$(head -c 200 /tmp/diag_health_body 2>/dev/null)
    if [ "$hb" = "200" ] && [ -s /tmp/diag_health_body ]; then health_ok=$el; fi
    hbline="health=$hb body=$hbody"
  else
    hbline="health=ok-since-${health_ok}s"
  fi
  say "t=${el}s alive=$alive cpu=[$cpu] listener8402=$lst loglines=$lns $hbline"
  [ "$alive" = no ] && { say "DIAG serve process died at t=${el}s"; break; }
done

if [ -n "$health_ok" ]; then
  say "DIAG health achieved at t=${health_ok}s -> 16-token generate (<=150 s)"
  if curl -fsS -m 150 http://127.0.0.1:$PORT/v1/chat/completions -H 'Content-Type: application/json' \
    -d "{\"model\":\"$SMOKE_ID\",\"messages\":[{\"role\":\"user\",\"content\":\"Count from 1 to 8, one number per line.\"}],\"max_tokens\":16,\"temperature\":0}" \
    > "$ARM/gen.json" 2> "$ARM/gen.err"; then
    say "GEN rc=0: $(head -c 400 "$ARM/gen.json")"
  else
    say "GEN FAILED rc=$?"; head -c 500 "$ARM/gen.err" | tee -a "$LOG"
  fi
else
  say "DIAG no health by window end (600 s) or process died"
fi

say "DIAG stop smoke, restore unit"
kill $SPID 2>/dev/null
for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
pgrep -x loom-serve >/dev/null && kill -9 $(pgrep -x loom-serve) 2>/dev/null
sudo systemctl start loom-serve-apu
rok=""
for i in $(seq 1 120); do
  if systemctl is-active --quiet loom-serve-apu && curl -fsS -m 3 http://127.0.0.1:$PORT/health > "$ARM/health-restore.json" 2>/dev/null; then rok=1; break; fi
  sleep 1
done
[ -n "$rok" ] || { say "STOP restore failed"; sudo systemctl status loom-serve-apu --no-pager | head -25 | tee -a "$LOG"; exit 4; }
say "restored: unit active, health $(cat "$ARM/health-restore.json")"
if curl -fsS -m 150 http://127.0.0.1:$PORT/v1/chat/completions -H 'Content-Type: application/json' \
  -d "{\"model\":\"$PROD_ID\",\"messages\":[{\"role\":\"user\",\"content\":\"Say exactly: production restored.\"}],\"max_tokens\":16,\"temperature\":0}" \
  > "$ARM/gen-restore.json" 2>/dev/null; then
  say "RESTORE GEN rc=0: $(head -c 300 "$ARM/gen-restore.json")"
else
  say "RESTORE GEN FAILED"
fi
say "DIAG DONE total $(( $(date +%s) - t0 )) s"
say "=== smoke-serve.log full ==="
cat "$ARM/smoke-serve.log" | tee -a "$LOG"
