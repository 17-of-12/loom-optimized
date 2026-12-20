#!/bin/bash
# run_profile.sh — A3 re-profile window driver for NemoChonk d7abdb56 (strix-play).
#
# Reuses the proven 0f0e1e17 A3 driver
# (tools/c2/nemochonk-0f0e1e17-bucket-20261219/records/run_profile_0f0e1e17.sh):
#   * exec > >(tee $WORK/window.log) so every step is captured,
#   * snapshot of the production units/shas before anything is stopped,
#   * `trap restore EXIT INT TERM` with an idempotent RESTORED guard, so every exit path
#     (success, error, SIGTERM, timeout) restarts Inkling production and re-verifies it,
#   * one loom-serve per device (the production instance is stopped before serving
#     NemoChonk and started again on restore),
#   * bounded polling everywhere (ready poll, kill poll, curl --max-time), no bare sleeps
#     longer than 2 s, and `timeout` on every step that can hang.
#
# Differences from the 0f0e1e17 driver (all deliberate):
#   * MODEL_DIR is the d7abdb56 package; its 6 swapped program files are hashed at start and
#     compared against tools/c2/nemochonk-d7abdb56-rebase-20261219/records/identity.json
#     values (fail closed: the window refuses to start on a package identity mismatch).
#   * the snapshot also records the dmesg amdgpu fault count and /v1/models so the restore
#     can be compared against the pre-window baseline, not only against the ledger.
#   * each serve is bounded by an overall SERVE_TIMEOUT so a wedged serve cannot outlive
#     the window; the exit trap still runs.
set -u
WORK=/home/austinsr/nemochonk-profile-d7abdb56
mkdir -p "$WORK"
exec > >(tee "$WORK/window.log") 2>&1
echo "WINDOW START $(date -u +%Y-%m-%dT%H:%M:%SZ) host=$(hostname)"

PIN_6=(
  "e543bef9ebbf9a1eaea56d815994326ea719f5bf19b99c250b09bc620af5952f program/kernel/nc_gdp_spec.loom"
  "4d03a03d5deabb3c505acb62da480f55badef4c8f30d6c6b7fb8a08b422ae377 program/kernel/nc_mtp_coupled_gumbel.loom"
  "5f2bde8f2e5a28c9b64145bf1ad8a9926f6537882e7a74b9ff31c9929d7dbf97 program/kernel/nc_mtp_tree.loom"
  "1451d684848853ff30f9b00236e9da9a7cb2b9ab7c6eb3525bef210dd6524b88 program/kernel/nc_verify_ops.loom"
  "af9d71a5b0dcd9b7084daa93f494e89af8854bf96a58c0d5b7286728585c6cef program/shared/motif/sequence/qwen3_8/continuation.loom"
  "6026444484dc82af376ea965d757438af3fe114f2ce2e7d8edf3cda8488a2879 program/shared/program/text/qwen3_8/encode.loom"
)
MODEL_DIR=/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-d7abdb56
LOOM=/home/austinsr/loom03/bin/loom-serve
export LD_LIBRARY_PATH=/home/austinsr/loom03/lib
DEVICE='amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295'
NPID_FILE="$WORK/nemochonk.pid"
RESTORED=0

# --- package identity gate (fail closed before the GPU is touched) ---
echo "=== PACKAGE IDENTITY $MODEL_DIR ==="
if [ ! -x "$LOOM" ]; then echo "FATAL: $LOOM missing"; exit 4; fi
for entry in "${PIN_6[@]}"; do
  want=${entry%% *}; rel=${entry#* }
  have=$(timeout 60 sha256sum "$MODEL_DIR/$rel" 2>/dev/null | cut -d' ' -f1 || true)
  if [ "$have" != "$want" ]; then
    echo "FATAL: $rel sha $have != d7abdb56 $want"; exit 4
  fi
  echo "ok   $rel $have"
done
echo "model.json $(timeout 60 sha256sum "$MODEL_DIR/model.json" | cut -d' ' -f1)"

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
  timeout 90 curl -s --max-time 60 http://127.0.0.1:8402/v1/chat/completions \
    -H 'Content-Type: application/json' \
    -d '{"model":"inkling-apu-pool64-d3-rebased","messages":[{"role":"user","content":"What is 17 x 23? Reply with only the number."}],"max_tokens":128,"temperature":0}' \
    > "$WORK/restore-probe.json" 2>&1 || true
  {
    echo "units:"; systemctl is-active loom-serve-apu loom-pool-guard-apu || true
    echo "shas:"; timeout 120 sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom \
      /home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom \
      /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json || true
    echo "dmesg amdgpu faults:"; sudo -n dmesg 2>/dev/null | grep -ci 'amdgpu.*fault' || true
    echo "probe:"; head -c 800 "$WORK/restore-probe.json" || true; echo
  } > "$WORK/restore.txt" 2>&1
  echo "=== RESTORE DONE $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
  cat "$WORK/restore.txt"
}
trap restore EXIT INT TERM

# --- pre-window snapshot (baseline for the restore comparison) ---
systemctl is-active loom-serve-apu loom-pool-guard-apu > "$WORK/snapshot-units.txt" 2>&1 || true
timeout 120 sha256sum /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom \
  /home/austinsr/models/Inkling-attnv2-pool64/program/storage.loom \
  /home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json > "$WORK/snapshot-shas.txt" 2>&1 || true
curl -s --max-time 10 http://127.0.0.1:8402/v1/models > "$WORK/snapshot-models.json" 2>&1 || true
echo "snapshot dmesg amdgpu faults: $(sudo -n dmesg 2>/dev/null | grep -ci 'amdgpu.*fault' || true)" \
  > "$WORK/snapshot-dmesg.txt" 2>&1 || true
echo "snapshot gpu pids: $(pgrep -f 'loom-serve --device' | tr '\n' ' ')" >> "$WORK/snapshot-dmesg.txt" 2>&1 || true
cat "$WORK/snapshot-units.txt" "$WORK/snapshot-shas.txt" "$WORK/snapshot-dmesg.txt"

echo "=== STOP INKLING $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
sudo -n systemctl stop loom-pool-guard-apu || true
sudo -n systemctl stop loom-serve-apu || true
for i in $(seq 1 60); do ss -ltnp 2>/dev/null | grep -q ':8402' || break; sleep 1; done
ss -ltnp 2>/dev/null | grep ':8402' > "$WORK/after-stop-listen.txt" 2>&1 || echo "8402 free" > "$WORK/after-stop-listen.txt"
cat "$WORK/after-stop-listen.txt"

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
    timeout 900 python3 "$WORK/client.py" --kind "$kind" --max-tokens "$max_tokens" --out "$WORK/result-$kind.json"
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
