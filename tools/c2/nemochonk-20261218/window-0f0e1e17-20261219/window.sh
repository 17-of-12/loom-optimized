#!/bin/bash
# Bounded NemoChonk perf window on strix-play. Stops Inkling, starts NemoChonk,
# runs bench.py, and ALWAYS restores Inkling in the EXIT trap.
set -u
WORK=/home/austinsr/nemochonk-perf-0f0e1e17
mkdir -p "$WORK"
exec > >(tee "$WORK/window.log") 2>&1
echo "WINDOW START $(date -u +%Y-%m-%dT%H:%M:%SZ) host=$(hostname)"
MODEL_DIR=/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-0f0e1e17
LOOM=/home/austinsr/loom03/bin/loom-serve
export LD_LIBRARY_PATH=/home/austinsr/loom03/lib
DEVICE='amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295'
NPID_FILE="$WORK/nemochonk.pid"

# snapshot production state
echo "=== SNAPSHOT $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
systemctl is-active loom-serve-apu loom-pool-guard-apu | tee "$WORK/snapshot-units.txt"
systemctl cat loom-serve-apu > "$WORK/snapshot-loom-serve-apu.service" 2>&1 || true
systemctl cat loom-pool-guard-apu > "$WORK/snapshot-loom-pool-guard-apu.service" 2>&1 || true
sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom \
  /home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom \
  /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json > "$WORK/snapshot-shas.txt" 2>&1 || true
free -g > "$WORK/snapshot-mem.txt"

RESTORED=0
restore() {
  [ "$RESTORED" = 1 ] && return 0
  RESTORED=1
  echo "=== RESTORE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
  if [ -f "$NPID_FILE" ]; then
    p=$(cat "$NPID_FILE" 2>/dev/null || true)
    if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then
      echo "stopping NemoChonk pid $p"
      kill "$p" 2>/dev/null || true
      for i in $(seq 1 60); do kill -0 "$p" 2>/dev/null || break; sleep 1; done
      kill -9 "$p" 2>/dev/null || true
    fi
  fi
  # ensure port free / no leftover loom-serve
  sleep 2
  echo "starting Inkling units"
  sudo -n systemctl start loom-serve-apu || true
  sudo -n systemctl start loom-pool-guard-apu || true
  for i in $(seq 1 180); do
    if curl -s --max-time 3 http://127.0.0.1:8402/v1/models 2>/dev/null | grep -q '"ready"'; then
      break
    fi
    sleep 2
  done
  curl -s --max-time 60 http://127.0.0.1:8402/v1/chat/completions \
    -H 'Content-Type: application/json' \
    -d '{"model":"inkling-apu-pool64-d3-rebased","messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],"max_tokens":128,"temperature":0}' \
    > "$WORK/restore-probe.json" 2>&1 || true
  {
    echo "units:"; systemctl is-active loom-serve-apu loom-pool-guard-apu || true
    echo "shas:"; sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom \
      /home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom \
      /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json || true
    echo "probe:"; head -c 800 "$WORK/restore-probe.json" || true; echo
    echo "units_diff:"; systemctl cat loom-serve-apu > "$WORK/restore-loom-serve-apu.service" 2>&1 || true
    diff -u "$WORK/snapshot-loom-serve-apu.service" "$WORK/restore-loom-serve-apu.service" || true
  } > "$WORK/restore.txt" 2>&1
  echo "=== RESTORE DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
  cat "$WORK/restore.txt"
}
trap restore EXIT INT TERM

echo "=== STOP INKLING $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
sudo -n systemctl stop loom-pool-guard-apu || true
sudo -n systemctl stop loom-serve-apu || true
for i in $(seq 1 60); do
  if ! ss -ltnp 2>/dev/null | grep -q ':8402'; then break; fi
  sleep 1
done
ss -ltnp 2>/dev/null | grep ':8402' || echo "port 8402 free"
free -g

echo "=== START NEMOCHONK $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
cd /home/austinsr/loom03
setsid nohup "$LOOM" --device="$DEVICE" --model="$MODEL_DIR" --pool_backing=elastic \
  --listen=127.0.0.1:8402 > "$WORK/nemochonk-serve.log" 2>&1 &
NPID=$!
echo "$NPID" > "$NPID_FILE"
echo "nemochonk pid=$NPID"
for i in $(seq 1 300); do
  if ! kill -0 "$NPID" 2>/dev/null; then echo "nemochonk died"; tail -80 "$WORK/nemochonk-serve.log"; exit 1; fi
  if curl -s --max-time 3 http://127.0.0.1:8402/v1/models 2>/dev/null | grep -q '"ready"'; then
    echo "ready after ${i} polls ($((i*2))s)"; break
  fi
  if [ "$i" = 300 ]; then echo "nemochonk not ready after 600s"; tail -100 "$WORK/nemochonk-serve.log"; exit 1; fi
  sleep 2
done
free -g
curl -s --max-time 10 http://127.0.0.1:8402/v1/models > "$WORK/models.json" || true
head -c 1500 "$WORK/models.json"; echo

echo "=== BENCH $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
SUITE="${1:-quick}"
python3 /home/austinsr/nemochonk-perf-0f0e1e17/bench.py --out "$WORK/${SUITE}.json" --suite "$SUITE"
echo "=== BENCH DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
# explicit restore now, trap will be a no-op
restore
