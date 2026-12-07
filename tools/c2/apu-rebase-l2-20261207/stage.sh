#!/usr/bin/env bash
# stage.sh — put the apu-rebase-l2-20261207 driver on strix-play and prove the copy.
# Pure disk: scp the window files, re-hash them ON THE BOX against the local hashes, and
# refuse on any mismatch. Nothing is restarted here (that is run.sh / driver.py serve).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
HOST="${STAGE_HOST:-austinsr@192.168.6.143}"
BASE="${STAGE_BASE:-/home/austinsr/apu-rebase-l2-20261207}"
FILES="driver.py gate.py plan.json commonbd.py serve_deck.sh run.sh l2prompts.json SUPPLEMENT.md supplement.json supplement.py"

ssh -o BatchMode=yes "$HOST" "mkdir -p $BASE/data"
for f in $FILES; do
  [ -f "$HERE/$f" ] || { echo "stage: missing $HERE/$f"; exit 1; }
  scp -o BatchMode=yes -q "$HERE/$f" "$HOST:$BASE/$f"
  local_sha=$(sha256sum "$HERE/$f" | cut -d' ' -f1)
  box_sha=$(ssh -o BatchMode=yes "$HOST" "sha256sum $BASE/$f | cut -d' ' -f1")
  [ "$local_sha" = "$box_sha" ] || { echo "stage: sha drift for $f (local $local_sha box $box_sha)"; exit 1; }
  printf 'staged %-16s %s\n' "$f" "$local_sha"
done
ssh -o BatchMode=yes "$HOST" "chmod +x $BASE/run.sh $BASE/serve_deck.sh"
echo "staged on $HOST:$BASE"
