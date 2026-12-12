#!/bin/bash
# stage.sh — copy this window's files to strix-play:$HOME/apu-profile-20261212 (files only,
# no service action). Per contract C3 the stage copies the canonical tools/serve_deck.sh
# windowlib/registration_poll.py fresh next to the driver instead of copying a past window's.
#
#   usage: stage.sh                       (from the repo / any worktree of it)
#   env:   SSH_TARGET (default austinsr@192.168.6.143)  REMOTE_DIR (default ~/apu-profile-20261212)
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
SSH_TARGET=${SSH_TARGET:-austinsr@192.168.6.143}
REMOTE_DIR=${REMOTE_DIR:-apu-profile-20261212}
SSH="ssh -o BatchMode=yes -o ConnectTimeout=15 $SSH_TARGET"

command -v bash >/dev/null
bash -n "$HERE/window.sh" || exit 2
python3 -c "import ast,sys; ast.parse(open('$HERE/capture.py').read())" || exit 2
[ -f "$REPO/tools/c2/windowlib/registration_poll.py" ] || { echo "ABORT: canonical poller missing"; exit 2; }

timeout 120 $SSH "mkdir -p $REMOTE_DIR/windowlib $REMOTE_DIR/fixtures" || exit 1
timeout 120 scp -o BatchMode=yes -q "$HERE/window.sh" "$HERE/capture.py" \
  "$SSH_TARGET:$REMOTE_DIR/." || exit 1
timeout 120 scp -o BatchMode=yes -q "$HERE/fixtures/status.failed.json" \
  "$SSH_TARGET:$REMOTE_DIR/fixtures/." || exit 1
timeout 120 scp -o BatchMode=yes -q "$REPO/tools/c2/windowlib/registration_poll.py" \
  "$SSH_TARGET:$REMOTE_DIR/windowlib/." || exit 1
timeout 60 ssh -o BatchMode=yes "$SSH_TARGET" \
  "cd $REMOTE_DIR && sha256sum window.sh capture.py windowlib/registration_poll.py fixtures/status.failed.json" || exit 1
echo "staged -> $SSH_TARGET:$REMOTE_DIR (poller from $REPO/tools/c2/windowlib/registration_poll.py)"
