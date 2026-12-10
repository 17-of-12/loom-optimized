#!/bin/bash
# fp4l2 card smoke — arm-fp8 (control), runs ON the APU.
# Window: stop unit -> start smoke serve (smoke deck) -> health (<=300s) -> one
# 16-token generate (<=150s) -> stop smoke -> restore unit -> verify (health +
# one 16-token generate on the restored production serve).
# Every phase is bounded; any stop writes its reason and a tail of the serve log.
set -u
ARM=/home/austinsr/models/Inkling-apu-smoke-arm-fp8
DECK=/home/austinsr/loom-decks/inkling-apu-smoke-arm-fp8.json
LOG=$ARM/smoke-arm-fp8.log
DEV="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295"
SERVE=/home/austinsr/loom03/bin/loom-serve
PORT=8402
SMOKE_ID=inkling-apu-smoke-arm-fp8
PROD_ID=inkling-apu-pool64-d3-rebased
t0=$(date +%s)
say() { echo "[$(date +%H:%M:%S)] $*" | tee -a "$LOG"; }

say "PHASE 0 preflight"
st=$(systemctl is-active loom-serve-apu 2>/dev/null)
[ "$st" = active ] || { say "STOP unit not active pre-smoke ($st)"; exit 2; }
curl -fsS -m 5 http://127.0.0.1:$PORT/health -o /dev/null || { say "STOP no health pre-smoke"; exit 2; }
sha256sum "$ARM/program/llm.loom" "$ARM/program/storage.loom" | tee -a "$LOG"
sudo dmesg --time-format=relative 2>/dev/null | wc -l | tee -a "$LOG.dmesg-start"
say "preflight ok (prod active, health ok, arm staged)"

say "PHASE 1 stop unit"
sudo systemctl stop loom-serve-apu | tee -a "$LOG"
for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
if pgrep -x loom-serve >/dev/null; then say "STOP loom-serve still running after unit stop"; exit 2; fi
say "unit stopped, no loom-serve process"

say "PHASE 2 start smoke serve"
cd /home/austinsr/loom03 || exit 2
LD_LIBRARY_PATH=/home/austinsr/loom03/lib nohup $SERVE --device=$DEV --model=$DECK \
  --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:$PORT \
  > "$ARM/smoke-serve.log" 2>&1 &
SPID=$!
echo "smoke serve pid $SPID (launch $(date -Is))" | tee -a "$LOG"

say "PHASE 3 wait for health (<=300s)"
ok=""
for i in $(seq 1 300); do
  if curl -fsS -m 3 http://127.0.0.1:$PORT/health > "$ARM/health.json" 2>/dev/null; then ok=1; break; fi
  if ! kill -0 $SPID 2>/dev/null; then
    say "STOP smoke serve died during registration (t=$i s)"; tail -40 "$ARM/smoke-serve.log" | tee -a "$LOG"; exit 3
  fi
  sleep 1
done
if [ -z "$ok" ]; then
  say "STOP no health within 300s (registration)"; tail -40 "$ARM/smoke-serve.log" | tee -a "$LOG"
  kill $SPID 2>/dev/null; exit 3
fi
say "health ok after $i s: $(cat $ARM/health.json)"

say "PHASE 4 one 16-token generate (<=150s)"
if curl -fsS -m 150 http://127.0.0.1:$PORT/v1/chat/completions -H 'Content-Type: application/json' \
  -d "{\"model\":\"$SMOKE_ID\",\"messages\":[{\"role\":\"user\",\"content\":\"Count from 1 to 8, one number per line.\"}],\"max_tokens\":16,\"temperature\":0}" \
  > "$ARM/gen.json" 2> "$ARM/gen.err"; then
  say "GEN rc=0: $(head -c 400 "$ARM/gen.json")"
else
  say "STOP generate failed rc=$?"; head -c 500 "$ARM/gen.err" | tee -a "$LOG"; tail -40 "$ARM/smoke-serve.log" | tee -a "$LOG"
  kill $SPID 2>/dev/null; exit 3
fi

say "PHASE 5 stop smoke, restore unit"
kill $SPID 2>/dev/null
for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
pgrep -x loom-serve >/dev/null && kill -9 $(pgrep -x loom-serve) 2>/dev/null
sudo systemctl start loom-serve-apu | tee -a "$LOG"
rok=""
for i in $(seq 1 120); do
  if systemctl is-active --quiet loom-serve-apu && curl -fsS -m 3 http://127.0.0.1:$PORT/health > "$ARM/health-restore.json" 2>/dev/null; then rok=1; break; fi
  sleep 1
done
if [ -z "$rok" ]; then
  say "STOP restore failed (unit/health within 120s)"; sudo systemctl status loom-serve-apu --no-pager | head -25 | tee -a "$LOG"; exit 4
fi
say "restored: unit active, health $(cat "$ARM/health-restore.json")"

say "PHASE 6 verify production responds (16-token, <=150s)"
if curl -fsS -m 150 http://127.0.0.1:$PORT/v1/chat/completions -H 'Content-Type: application/json' \
  -d "{\"model\":\"$PROD_ID\",\"messages\":[{\"role\":\"user\",\"content\":\"Say exactly: production restored.\"}],\"max_tokens\":16,\"temperature\":0}" \
  > "$ARM/gen-restore.json" 2> "$ARM/gen-restore.err"; then
  say "RESTORE GEN rc=0: $(head -c 400 "$ARM/gen-restore.json")"
else
  say "RESTORE GEN FAILED rc=$? (unit active; investigate)"; head -c 500 "$ARM/gen-restore.err" | tee -a "$LOG"
fi
n0=$(cat "$LOG.dmesg-start" 2>/dev/null || echo 0)
n1=$(sudo dmesg --time-format=relative 2>/dev/null | wc -l)
if [ "$n1" -gt "$n0" ]; then
  say "DMESG DELTA $((n1-n0)) lines:"; sudo dmesg --time-format=relative 2>/dev/null | tail -n "$((n1-n0))" | tee -a "$LOG"
else say "DMESG delta 0"; fi
say "SMOKE DONE total $(( $(date +%s) - t0 )) s"
