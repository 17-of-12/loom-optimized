#!/bin/bash
# stage.sh — put the apu-rebase-batch-20261206 driver and the arm-B program onto strix-play.
# Pure disk: scp window.py + preflight.py + the sha-pinned candidate program pair, then re-verify
# the shas ON THE BOX (window.py's stage step refuses to touch a unit if the hash disagrees, and
# preflight.py refuses a package whose declared weight policy contradicts the program).
# Nothing is restarted here.
#   usage: ./stage.sh            (from the repo root or the window directory)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
HOST="austinsr@192.168.6.143"
REPO=/home/user/projects/loom-optimized
BASE=/home/austinsr/apu-rebase-batch-20261206
CAND="$REPO/tools/c2/apu-rebase-20261206/out/llm.rebase-fp8.honest.loom"
CAND_SHA=c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
STORAGE="$REPO/tools/c2/apu-rebase-20261206/out/storage.rebase-fp8.loom"
STORAGE_SHA=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f

[ "$(sha256sum "$CAND" | cut -d' ' -f1)" = "$CAND_SHA" ] || { echo "stage: candidate sha drift"; exit 1; }
[ "$(sha256sum "$STORAGE" | cut -d' ' -f1)" = "$STORAGE_SHA" ] || { echo "stage: storage sha drift"; exit 1; }
ssh -o BatchMode=yes "$HOST" "mkdir -p $BASE/results $BASE/logs $BASE/incoming"
scp -o BatchMode=yes "$HERE/window.py" "$HERE/preflight.py" "$HOST:$BASE/"
if [ "$(ssh -o BatchMode=yes "$HOST" "sha256sum $BASE/incoming/storage.rebase-fp8.loom 2>/dev/null | cut -d' ' -f1" || true)" != "$STORAGE_SHA" ]; then
  scp -o BatchMode=yes "$STORAGE" "$HOST:$BASE/incoming/storage.rebase-fp8.loom"
fi
sha_local=$(sha256sum "$CAND" | cut -d' ' -f1)
if [ "$(ssh -o BatchMode=yes "$HOST" "sha256sum $BASE/incoming/llm.rebase-fp8.honest.loom 2>/dev/null | cut -d' ' -f1" || true)" != "$sha_local" ]; then
  scp -o BatchMode=yes "$CAND" "$HOST:$BASE/incoming/llm.rebase-fp8.honest.loom"
fi
echo "staged on $HOST: $BASE/window.py, $BASE/preflight.py,"
echo "                 $BASE/incoming/llm.rebase-fp8.honest.loom ($(echo "$sha_local" | cut -c1-12)...),"
echo "                 $BASE/incoming/storage.rebase-fp8.loom (${STORAGE_SHA:0:12}...)"
