#!/bin/bash
python3 -c 'import json; d=json.load(open("/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json")); print(d["name"]); print(d["model"]["path"])'
MP=$(python3 -c 'import json; print(json.load(open("/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json"))["model"]["path"])' | xargs dirname)
echo "prod pkg dir: $MP"
sha256sum $MP/program/llm.loom $MP/program/storage.loom
echo "=== dmesg_restrict: $(cat /proc/sys/kernel/dmesg_restrict)"
echo "=== journalctl -k gpu (since 2026-12-09)"
timeout 20 journalctl -k --since "2026-12-09 00:00" 2>&1 | grep -i -E "amdgpu|gpu|kfd|hang|reset" | tail -8
echo "=== loom-serve version"
timeout 10 /home/austinsr/loom03/bin/loom-serve --version 2>&1 | head -2
echo "=== /v1/status on production (baseline shape)"
curl -s -m 5 http://127.0.0.1:8402/v1/status; echo
echo "=== /v1/models"
curl -s -m 5 http://127.0.0.1:8402/v1/models | head -c 600; echo
