#!/bin/bash
# stage.sh — stage the upstream kit (unmodified) + window.py onto strix-play,
# sha256-verify every file after transfer. Writes only under $HOME on the box.
set -euo pipefail
BOX=austinsr@192.168.6.143
WIN="$(cd "$(dirname "$0")" && pwd)"
SK=/home/austinsr/.agents/skills
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/kit/loom-benchmark/scripts" "$STAGE/kit/loom-benchmark/data" "$STAGE/kit/loom-port-llm/starter"
cp "$SK/loom-benchmark/scripts/profile_requests.py" \
   "$SK/loom-benchmark/scripts/profile_stats.py" \
   "$SK/loom-benchmark/scripts/bench_common.py" \
   "$SK/loom-benchmark/scripts/shell_command.py" \
   "$SK/loom-benchmark/scripts/profile_families.json" \
   "$STAGE/kit/loom-benchmark/scripts/"
cp "$SK/loom-benchmark/data/doc_2000.txt" "$SK/loom-benchmark/data/doc_32000.txt" \
   "$STAGE/kit/loom-benchmark/data/"
cp "$SK/loom-port-llm/starter/chat_probe.py" "$STAGE/kit/loom-port-llm/starter/"
cp "$WIN/window.py" "$STAGE/window.py"

# local manifest
( cd "$STAGE" && find . -type f | sed 's|^\./||' | sort | xargs sha256sum ) > /tmp/stage-manifest-local.txt

ssh -o StrictHostKeyChecking=no "$BOX" "mkdir -p \$HOME/apu-bf-profile-20261206/logs \$HOME/apu-bf-profile-20261206/results"
tar -C "$STAGE" -cf - . | ssh -o StrictHostKeyChecking=no "$BOX" "tar -C \$HOME/apu-bf-profile-20261206 -xf -"

# remote manifest, compared locally
ssh -o StrictHostKeyChecking=no "$BOX" "cd \$HOME/apu-bf-profile-20261206 && find . -type f -not -path './logs/*' -not -path './results/*' | sed 's|^\./||' | sort | xargs sha256sum" > /tmp/stage-manifest-remote.txt
if diff -u /tmp/stage-manifest-local.txt /tmp/stage-manifest-remote.txt; then
  echo "STAGE-OK: $(wc -l < /tmp/stage-manifest-local.txt) files sha-verified"
else
  echo "STAGE-FAIL: manifest mismatch" >&2
  exit 1
fi
