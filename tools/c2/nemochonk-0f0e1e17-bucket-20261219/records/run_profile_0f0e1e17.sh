#!/bin/bash
set -u
WORK=/home/austinsr/nemochonk-profile-0f0e1e17
mkdir -p "$WORK"
exec > >(tee "$WORK/window.log") 2>&1
echo "WINDOW START $(date -u +%Y-%m-%dT%H:%M:%SZ) host=$(hostname)"
MODEL_DIR=/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-0f0e1e17
LOOM=/home/austinsr/loom03/bin/loom-serve
export LD_LIBRARY_PATH=/home/austinsr/loom03/lib
DEVICE='amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295'
NPID_FILE="$WORK/nemochonk.pid"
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
  sleep 2
  sudo -n systemctl start loom-serve-apu || true
  sudo -n systemctl start loom-pool-guard-apu || true
  for i in $(seq 1 180); do
    if curl -s --max-time 3 http://127.0.0.1:8402/v1/models 2>/dev/null | grep -q '"ready"'; then break; fi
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
  } > "$WORK/restore.txt" 2>&1
  echo "=== RESTORE DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
  cat "$WORK/restore.txt"
}
trap restore EXIT INT TERM
# snapshot
systemctl is-active loom-serve-apu loom-pool-guard-apu > "$WORK/snapshot-units.txt" 2>&1 || true
sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom \
  /home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom \
  /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json > "$WORK/snapshot-shas.txt" 2>&1 || true
echo "=== STOP INKLING ==="
sudo -n systemctl stop loom-pool-guard-apu || true
sudo -n systemctl stop loom-serve-apu || true
for i in $(seq 1 60); do ss -ltnp 2>/dev/null | grep -q ':8402' || break; sleep 1; done

run_one() {
  local kind="$1" irpf="$2" max_tokens="$3"
  echo "=== RUN $kind -> $irpf $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
  rm -f "$irpf" "$WORK/serve-$kind.log"
  cd /home/austinsr/loom03
  setsid nohup "$LOOM" --device="$DEVICE" --model="$MODEL_DIR" --pool_backing=elastic \
    --listen=127.0.0.1:8402 \
    --device_profiling_mode=dispatch-events,executable-metadata,queue-events \
    --device_profiling_flush_interval_ms=200 \
    --device_profiling_output="$irpf" > "$WORK/serve-$kind.log" 2>&1 &
  local pid=$!
  echo $pid > "$NPID_FILE"
  echo "pid=$pid"
  local ready=0
  for i in $(seq 1 300); do
    if ! kill -0 "$pid" 2>/dev/null; then echo "NemoChonk died"; tail -80 "$WORK/serve-$kind.log"; break; fi
    if curl -s --max-time 3 http://127.0.0.1:8402/v1/models 2>/dev/null | grep -q '"ready"'; then ready=1; echo "ready after ${i} polls"; break; fi
    sleep 1
  done
  if [ "$ready" = 1 ]; then
    curl -s --max-time 10 http://127.0.0.1:8402/v1/models > "$WORK/models-$kind.json" || true
    curl -s --max-time 10 http://127.0.0.1:8402/v1/status > "$WORK/status-$kind.json" || true
    python3 "$WORK/client.py" --kind "$kind" --max-tokens "$max_tokens" --out "$WORK/result-$kind.json"
  else
    echo "not ready; skip request"
  fi
  echo "=== STOP NEMO $kind ==="
  kill "$pid" 2>/dev/null || true
  for i in $(seq 1 60); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
  kill -9 "$pid" 2>/dev/null || true
  sleep 2
  ls -lh "$irpf" 2>/dev/null || echo "no irpf $irpf"
}
run_one short "$WORK/short.irpf" 64
run_one 2k "$WORK/2k.irpf" 64
run_one 32k "$WORK/32k.irpf" 16
restore
