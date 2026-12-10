#!/bin/bash
# run_cell.sh CELL ARM DECK CAP — one bisect cell, runs ON the APU.
# stop unit -> serve (bounded, timeout-wrapped) -> poll /v1/status + /health + CPU
# every 5s -> (ready: 16-token gen | died: log | hang: status+stacks+wchan+fds)
# -> restore unit -> full verify (drop-in, unit, prod sha, /v1/models, 1 completion, journal)
set -u
CELL=$1; ARM=$2; DECK=$3; CAP=$4
SCRATCH=/home/austinsr/loom-bisect-fp4l2
D=$SCRATCH/cell-$CELL
DEV="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295"
SERVE=/home/austinsr/loom03/bin/loom-serve
PORT=8402
PROD_ID=inkling-apu-pool64-d3-rebased
PROD_PKG=/home/austinsr/models/Inkling-attnv2-pool64
mkdir -p $D/status $D/hang
t0=$(date +%s); echo $t0 > $D/.t0
say() { echo "[$(date +%H:%M:%S)] $*" | tee -a $D/cell.log; }
ticks() { # pid -> utime+stime (100 Hz)
  local s rest
  s=$(cat /proc/$1/stat 2>/dev/null) || { echo -1; return; }
  rest=${s##*) }
  set -- $rest
  local u=${12} v=${13}
  echo $((u + v))
}
say "CELL $CELL arm=$ARM deck=$DECK cap=${CAP}s"
sha256sum $ARM/program/llm.loom $ARM/program/storage.loom | tee -a $D/cell.log

say "P0 preflight"
st=$(systemctl is-active loom-serve-apu)
[ "$st" = active ] || { say "STOP unit not active ($st)"; exit 2; }
curl -fsS -m 5 http://127.0.0.1:$PORT/health -o /dev/null || { say "STOP no prod health"; exit 2; }
ls -A /etc/systemd/system/loom-serve-apu.service.d > $D/dropin-before.txt
[ -s $D/dropin-before.txt ] && say "NOTE drop-in dir not empty before"
say "P0 ok (prod active, health ok, drop-in bytes=$(wc -c < $D/dropin-before.txt))"

say "P1 stop unit"
sudo systemctl stop loom-serve-apu 2>>$D/cell.log
for i in $(seq 1 30); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
pgrep -x loom-serve >/dev/null && { say "STOP loom-serve survives unit stop"; exit 2; }
say "P1 ok (no loom-serve process)"

say "P2 start serve"
cd /home/austinsr/loom03
LD_LIBRARY_PATH=/home/austinsr/loom03/lib nohup timeout $((CAP+40)) $SERVE --device=$DEV --model=$DECK \
  --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:$PORT \
  > $D/serve.log 2>&1 &
TPID=$!   # timeout wrapper; the serve process is its child
SPID=""
for i in $(seq 1 15); do
  SPID=$(pgrep -x loom-serve | head -1)
  [ -n "$SPID" ] && break
  sleep 1
done
[ -n "$SPID" ] || { say "STOP no loom-serve process after launch (wrapper pid $TPID)"; kill $TPID 2>/dev/null; exit 3; }
echo "$TPID $SPID" > $D/spid
say "P2 serve pid $SPID (wrapper $TPID, launch $(date -Is))"
sleep 3

ready=""; died=""
i=0
while :; do
  i=$((i+1))
  t=$(( $(date +%s) - t0 ))
  [ $t -ge $CAP ] && break
  scode=$(curl -s -m 3 -o $D/status/s$i.json -w '%{http_code}' http://127.0.0.1:$PORT/v1/status 2>/dev/null || echo 000)
  hcode=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/health 2>/dev/null || echo 000)
  tk=$(ticks $SPID)
  echo "$t $scode $hcode $tk" >> $D/poll.tsv
  python3 - "$D/status/s$i.json" >> $D/progress.tsv 2>>$D/progress.err <<'PY'
import json,sys
try:
    d=json.load(open(sys.argv[1]))
    rows=[]
    for m in d.get("data",[]):
        l=m.get("loom") or {}
        p=(l.get("parameters") or {}).get("primary") or {}
        c=l.get("compilation") or {}
        rows.append("%s reg=%s pphase=%s comp=%s kernels=%s reused=%s err=%s" % (
            m.get("id"), l.get("registration"), p.get("phase"), c.get("event"),
            c.get("kernels"), c.get("reused_kernels"), json.dumps(l.get("error"))))
    print("\n".join(rows) if rows else "(no model data)")
except Exception as e:
    print("ERR %r" % (e,))
PY
  if [ "$hcode" = 200 ]; then ready=1; break; fi
  if ! kill -0 $SPID 2>/dev/null; then died=1; break; fi
  sleep 5
done
say "P3 ended t=$(( $(date +%s) - t0 ))s ready=${ready:-no} died=${died:-no}"

if [ -n "${died:-}" ]; then
  say "P4 SERVE DIED — log tail:"
  tail -60 $D/serve.log | tee -a $D/cell.log
elif [ -n "${ready:-}" ]; then
  say "P4 ready — 16-token generate (<=150s)"
  MODEL=$(python3 -c 'import json;print(json.load(open("'"$DECK"'"))["name"])')
  cp $D/status/s$i.json $D/status-ready.json 2>/dev/null
  if curl -fsS -m 150 http://127.0.0.1:$PORT/v1/chat/completions -H 'Content-Type: application/json' \
    -d "{\"model\":\"$MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"Count from 1 to 8, one number per line.\"}],\"max_tokens\":16,\"temperature\":0}" \
    > $D/gen.json 2> $D/gen.err; then
    say "GEN rc=0: $(head -c 300 $D/gen.json)"
  else
    say "GEN FAILED rc=$?"; head -c 400 $D/gen.err | tee -a $D/cell.log
  fi
else
  say "P4' HANG CAPTURE (t=$(($(date +%s) - t0))s)"
  curl -s -m 5 http://127.0.0.1:$PORT/v1/status > $D/hang/status-last.json
  curl -s -m 5 http://127.0.0.1:$PORT/health  > $D/hang/health-last.json
  say "health body: $(cat $D/hang/health-last.json)"
  ps -o pid,ppid,stat,wchan:30,args -p $SPID > $D/hang/ps-main.txt 2>&1
  ps -L -o lwp,stat,wchan:30,args -p $SPID > $D/hang/ps-threads.txt 2>&1
  : > $D/hang/stacks.txt
  for tid in $(ls /proc/$SPID/task 2>/dev/null); do
    echo "=== tid $tid state=$(awk '{print $3}' /proc/$SPID/task/$tid/stat 2>/dev/null)" >> $D/hang/stacks.txt
    echo "wchan: $(cat /proc/$SPID/task/$tid/wchan 2>/dev/null)" >> $D/hang/stacks.txt
    sudo cat /proc/$SPID/task/$tid/stack >> $D/hang/stacks.txt 2>&1 || echo "(stack unreadable)" >> $D/hang/stacks.txt
  done
  ls -l /proc/$SPID/fd 2>/dev/null > $D/hang/fds.txt
  say "P4' serve log tail:"
  tail -60 $D/serve.log | tee -a $D/cell.log
fi

say "P5 restore"
kill $SPID 2>/dev/null
kill $TPID 2>/dev/null
for i in $(seq 1 20); do pgrep -x loom-serve >/dev/null || break; sleep 1; done
pgrep -x loom-serve >/dev/null && kill -9 $(pgrep -x loom-serve) 2>/dev/null
sleep 1
sudo systemctl start loom-serve-apu 2>>$D/cell.log
rok=""
for i in $(seq 1 120); do
  if systemctl is-active --quiet loom-serve-apu && curl -fsS -m 3 http://127.0.0.1:$PORT/health >/dev/null 2>&1; then rok=1; break; fi
  sleep 1
done
[ -n "$rok" ] || { say "STOP RESTORE FAILED (unit/health within 120s)"; exit 4; }
say "P5 ok (unit active, health ok after ${i}s)"

say "P6 verify"
ls -A /etc/systemd/system/loom-serve-apu.service.d > $D/dropin-after.txt
if cmp -s $D/dropin-before.txt $D/dropin-after.txt; then say "P6 drop-in unchanged ($(wc -c < $D/dropin-before.txt) bytes)"; else say "P6 WARNING drop-in CHANGED"; fi
say "P6 unit=$(systemctl is-active loom-serve-apu) guard=$(systemctl is-active loom-pool-guard-apu)"
sha256sum $PROD_PKG/program/llm.loom | tee -a $D/cell.log
curl -s -m 5 http://127.0.0.1:$PORT/v1/models > $D/v1-models.json
grep -q "$PROD_ID" $D/v1-models.json && say "P6 v1/models has $PROD_ID ($(grep -o '"id":"[^"]*"' $D/v1-models.json | tr '\n' ' '))" || say "P6 WARNING v1/models missing prod id"
if curl -fsS -m 150 http://127.0.0.1:$PORT/v1/chat/completions -H 'Content-Type: application/json' \
  -d "{\"model\":\"$PROD_ID\",\"messages\":[{\"role\":\"user\",\"content\":\"Say exactly: production restored.\"}],\"max_tokens\":16,\"temperature\":0}" \
  > $D/verify-gen.json 2> $D/verify-gen.err; then
  say "P6 VERIFY GEN rc=0: $(head -c 250 $D/verify-gen.json)"
else
  say "P6 VERIFY GEN FAILED rc=$?"; head -c 400 $D/verify-gen.err | tee -a $D/cell.log
fi
timeout 20 journalctl -k --since "@$t0" 2>/dev/null | grep -i -E "amdgpu|gpu|kfd|hang|reset" | tail -10 > $D/journal-gpu.txt
say "P6 journal gpu lines since t0: $(wc -l < $D/journal-gpu.txt)"
say "CELL $CELL DONE total $(( $(date +%s) - t0 ))s"
