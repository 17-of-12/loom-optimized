#!/bin/bash
set -u
WORK=/home/austinsr/nemochonk-eval-20261219
exec > >(tee "$WORK/restore.log") 2>&1
echo "RESTORE START $(date -u +%Y-%m-%dT%H:%M:%SZ)"
if [ -f "$WORK/nemochonk.pid" ]; then
  p=$(cat "$WORK/nemochonk.pid")
  if kill -0 "$p" 2>/dev/null; then
    kill "$p" 2>/dev/null || true
    for i in $(seq 1 60); do kill -0 "$p" 2>/dev/null || break; sleep 1; done
    kill -9 "$p" 2>/dev/null || true
  fi
fi
sleep 2
sudo -n systemctl start loom-serve-apu || true
sudo -n systemctl start loom-pool-guard-apu || true
for i in $(seq 1 240); do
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
  echo "probe:"; head -c 500 "$WORK/restore-probe.json" || true; echo
  echo "units_diff:"; systemctl cat loom-serve-apu > "$WORK/restore-loom-serve-apu.service" 2>&1 || true
  diff -u "$WORK/snapshot-loom-serve-apu.service" "$WORK/restore-loom-serve-apu.service" || true
} > "$WORK/restore.txt" 2>&1
cat "$WORK/restore.txt"
echo "RESTORE DONE $(date -u +%Y-%m-%dT%H:%M:%SZ)"
