#!/bin/bash
# stage_c1.sh — stage the C1 rel-bias window on strix-play (run from the repo host).
#
#   1. refuse if the live production program is not the pre-registered arm-A sha c8ab834b
#   2. create $HOME/apu-c1-relbias-20261210 on the box with the window scripts +
#      burstn.py from the spanl1 window tree (proven on this box) + THE SHARED serve_deck.sh
#      and windowlib/registration_poll.py from the repo (tools/serve_deck.sh,
#      tools/c2/windowlib/ — the L4 load-rehearsal contract, docs/50 row 116: fail-fast
#      registration poll + --probe-only rehearsal)
#   3. assemble arm B: the production package with ONE swapped program file (llm.loom ->
#      the C1 variant), plus a deck pointing at it with a distinct model id
#   4. verify every sha the gate and the preflight will read back
#
# Nothing here touches the service: no stop, no restart, no deck swap. The window
# (run_window_c1.sh) does that, with its own restore discipline.
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"          # work/
SSH="ssh -o BatchMode=yes -o ConnectTimeout=15 austinsr@192.168.6.143"
# Absolute remote home: since OpenSSH >= 9, scp uses the sftp backend and runs NO
# remote shell, so $HOME in an scp target is passed to sftp verbatim and fails
# ("remote mkdir \"$HOME/...\": No such file or directory"). ssh lines may keep
# \$HOME (the remote shell expands it); scp targets must be absolute (or ~).
REMOTE_HOME=/home/austinsr
HOSTDIR="$REMOTE_HOME/apu-c1-relbias-20261210"
SRC="$REMOTE_HOME/apu-spanl1-lds-20261203"  # source of burstn.py (serve_deck.sh now comes
                                            # from the repo: tools/serve_deck.sh, shared)
REPO="$(cd "$D/../../.." && pwd)"              # the loom-optimized repo root
SHARED_SERVE_DECK="$REPO/tools/serve_deck.sh"
SHARED_WINDOWLIB="$REPO/tools/c2/windowlib/registration_poll.py"

PLAN_B_SHA=bbdd8e01a19758937ef5c3e0a7997913032a347f2bea40c97b17ae4a0f9e09ab
PROD_SHA=c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3

echo "== 1. live production program must be arm A (c8ab834b)"
LIVE=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64/program/llm.loom | cut -d' ' -f1")
echo "live production llm.loom: $LIVE"
[ "$LIVE" = "$PROD_SHA" ] || { echo "FATAL: live production program != pre-registered arm A; the plan must be rewritten, aborting"; exit 1; }

echo "== 2. window tree on the box"
$SSH "mkdir -p $HOSTDIR"
scp -q "$D/window/spanwin_c1.py" "$D/window/gate_c1.py" "$D/window/plan.json" "$D/window/run_window_c1.sh" \
    austinsr@192.168.6.143:$HOSTDIR/
$SSH "cp $SRC/burstn.py $HOSTDIR/ && chmod +x $HOSTDIR/*.sh $HOSTDIR/*.py"
# the SHARED serve_deck.sh + fail-fast poller (L4 contract, docs/50 row 116): the canonical
# copies live in the repo; the box gets them fresh at every stage, never the frozen
# per-campaign copies.
[ -f "$SHARED_SERVE_DECK" ] || { echo "FATAL: shared serve_deck.sh missing at $SHARED_SERVE_DECK"; exit 1; }
[ -f "$SHARED_WINDOWLIB" ] || { echo "FATAL: shared poller missing at $SHARED_WINDOWLIB"; exit 1; }
scp -q "$SHARED_SERVE_DECK" austinsr@192.168.6.143:$HOSTDIR/serve_deck.sh
$SSH "mkdir -p $HOSTDIR/windowlib"
scp -q "$SHARED_WINDOWLIB" austinsr@192.168.6.143:$HOSTDIR/windowlib/registration_poll.py
$SSH "chmod +x $HOSTDIR/serve_deck.sh $HOSTDIR/windowlib/registration_poll.py"
$SSH "sha256sum $HOSTDIR/serve_deck.sh $HOSTDIR/windowlib/registration_poll.py"
# fail closed: a staged copy without the shared flock is a pre-lock fork (docs/50 row 116)
$SSH "grep -q 'flock -n 9' $HOSTDIR/serve_deck.sh" || { echo "FATAL: staged serve_deck.sh has no shared lock"; exit 1; }
$SSH "test -f $HOSTDIR/windowlib/registration_poll.py" || { echo "FATAL: staged windowlib/registration_poll.py missing"; exit 1; }
$SSH "ls -la $HOSTDIR && sha256sum $HOSTDIR/plan.json $HOSTDIR/gate_c1.py $HOSTDIR/spanwin_c1.py"

echo "== 3. arm B package: production package + one swapped program file"
$SSH "
set -e
if [ -d \$HOME/models/Inkling-attnv2-pool64-c1relbias ]; then
  echo 'arm-B package already exists; refusing to overwrite (remove it manually if intentional)'
  exit 1
fi
cp -a \$HOME/models/Inkling-attnv2-pool64 \$HOME/models/Inkling-attnv2-pool64-c1relbias
"
scp -q "$D/../programs/variant.loom" austinsr@192.168.6.143:$REMOTE_HOME/models/Inkling-attnv2-pool64-c1relbias/program/llm.loom
B_SHA=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64-c1relbias/program/llm.loom | cut -d' ' -f1")
echo "arm-B program on box: $B_SHA"
[ "$B_SHA" = "$PLAN_B_SHA" ] || { echo "FATAL: arm-B program sha != pre-registered $PLAN_B_SHA"; exit 1; }

echo "== 4. arm B deck (derived from the production d3-rebased deck: distinct model id, absolute model.json path; arm B then differs from arm A only in the program)"
$SSH "
set -e
python3 - <<'PY'
import json, os
src = os.path.expanduser('~/loom-decks/inkling-apu-pool64-d3-rebased.json')
d = json.load(open(src))
d['name'] = 'inkling-apu-pool64-c1relbias'
d['model']['path'] = os.path.expanduser('~/models/Inkling-attnv2-pool64-c1relbias/model.json')
out = os.path.expanduser('~/loom-decks/inkling-apu-pool64-c1relbias.json')
assert d['model']['path'].startswith('/'), 'model.path must be absolute (the server does not expand ~ in a deck)'
assert os.path.exists(d['model']['path']), 'model.json missing: %s' % d['model']['path']
json.dump(d, open(out, 'w'), indent=1)
print('deck written:', out)
print('name:', d['name'])
print('model.path:', d['model']['path'])
PY
"
$SSH "sha256sum \$HOME/loom-decks/inkling-apu-pool64-c1relbias.json"

echo "== staged. Verify:"
$SSH "
echo 'window tree:';   ls $HOSTDIR
echo 'arm-B package:'; ls \$HOME/models/Inkling-attnv2-pool64-c1relbias/program/
echo 'program shas:';  sha256sum \$HOME/models/Inkling-attnv2-pool64/program/llm.loom \$HOME/models/Inkling-attnv2-pool64-c1relbias/program/llm.loom
echo 'decks:';         ls \$HOME/loom-decks/ | grep inkling-apu-pool64
"
echo "STAGE OK"
