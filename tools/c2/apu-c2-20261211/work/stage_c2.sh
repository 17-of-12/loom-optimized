#!/bin/bash
# stage_c2.sh — stage the C2 merged-route window on strix-play (run from the repo host /
# the worktree; nothing here touches the service: no stop, no restart, no deck swap).
#
#   1. refuse if the live production program is not the pre-registered arm-A sha c8ab834b
#   2. create $HOME/apu-c2-20261211 on the box with the window scripts (plan.json,
#      spanwin_c2.py, gate_c2.py, run_window_c2.sh) + burstn.py from the spanl1 window tree
#      (proven on this box) + THE SHARED serve_deck.sh and windowlib/registration_poll.py
#      from the repo (tools/serve_deck.sh, tools/c2/windowlib/ — the L4 load-rehearsal
#      contract, docs/50 row 116: fail-fast registration poll + --probe-only rehearsal)
#   3. assemble arm B: the production package with ONE swapped program file
#      (llm.loom -> the C2 arm-B program b3690433), plus a deck pointing at it with a
#      distinct model id — the pre-registration's "one program file swapped in the copied
#      package ... production deck 6db07d0a, 64 GiB pool" form
#   4. verify every sha the gate and the preflight will read back
#
# The window itself (run_window_c2.sh) does the serving, with its own restore discipline.
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"          # tools/c2/apu-c2-20261211/work
SSH="ssh -o BatchMode=yes -o ConnectTimeout=15 austinsr@192.168.6.143"
# Absolute remote home: since OpenSSH >= 9, scp uses the sftp backend and runs NO remote
# shell, so $HOME in an scp target is passed to sftp verbatim and fails. ssh lines may
# keep \$HOME (the remote shell expands it); scp targets must be absolute (or ~).
REMOTE_HOME=/home/austinsr
SSH_TARGET="austinsr@192.168.6.143"
HOSTDIR="$REMOTE_HOME/apu-c2-20261211"
SRC="$REMOTE_HOME/apu-spanl1-lds-20261203"  # source of burstn.py (serve_deck.sh now comes
                                            # from the repo: tools/serve_deck.sh, shared)
REPO="$(cd "$D/../../.." && pwd)"              # the loom-optimized repo root
SHARED_SERVE_DECK="$REPO/tools/serve_deck.sh"
SHARED_WINDOWLIB="$REPO/tools/c2/windowlib/registration_poll.py"

PROD_SHA=c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
PROD_DECK_SHA=6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07
PROD_STORAGE_SHA=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
ARM_B_SHA=b3690433fabb6219f15bac49d9c5a23e708588d0b18aa95183a4d93359591f36
ARM_B_PKG="$REMOTE_HOME/models/Inkling-attnv2-pool64-c2route"
ARM_B_DECK="$REMOTE_HOME/loom-decks/inkling-apu-pool64-c2route.json"
ARM_B_LOOM="$(ls "$D/../../c2-register-20261211/work/armB/llm.armB.loom" \
                 2>/dev/null || echo /home/user/projects/loom-optimized/tools/c2/c2-register-20261211/work/armB/llm.armB.loom)"

echo "== 0. the arm-B program file we are about to stage ($ARM_B_LOOM)"
LOCAL_B=$(sha256sum "$ARM_B_LOOM" | cut -d' ' -f1)
echo "local arm-B llm.loom: $LOCAL_B"
[ "$LOCAL_B" = "$ARM_B_SHA" ] || { echo "FATAL: arm-B program file != plan arms.B.program_sha256"; exit 1; }

echo "== 1. live production program must be arm A (c8ab834b), its storage and deck too"
LIVE=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64/program/llm.loom | cut -d' ' -f1")
echo "live production llm.loom: $LIVE"
[ "$LIVE" = "$PROD_SHA" ] || { echo "FATAL: live production program != pre-registered arm A; the plan must be rewritten, aborting"; exit 1; }
LIVE_STORE=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64/program/storage.loom | cut -d' ' -f1")
echo "live production storage.loom: $LIVE_STORE"
[ "$LIVE_STORE" = "$PROD_STORAGE_SHA" ] || { echo "FATAL: live storage != the pinned storage both arms share"; exit 1; }
LIVE_DECK=$($SSH "sha256sum \$HOME/loom-decks/inkling-apu-pool64-d3-rebased.json | cut -d' ' -f1")
echo "live production deck: $LIVE_DECK"
[ "$LIVE_DECK" = "$PROD_DECK_SHA" ] || { echo "FATAL: live deck != the pinned production deck (arm A's deck)"; exit 1; }

echo "== 2. window tree on the box"
$SSH "mkdir -p $HOSTDIR"
scp -q "$D/window/plan.json" "$D/window/spanwin_c2.py" "$D/window/gate_c2.py" \
    "$D/window/run_window_c2.sh" "$SSH_TARGET:$HOSTDIR/"
# the merged kernel file, staged next to the driver: spanwin_c2 --phase g4-audit checks that
# the arm-B program embeds this exact file verbatim (plan arms.B.merged_kernel_file).
MERGED_KERNEL="$(ls "$D/../../c2-route-20261210/work/g_moe_route_bucket_split128i.loom" \
                   2>/dev/null || echo /home/user/projects/loom-optimized/tools/c2/c2-route-20261210/work/g_moe_route_bucket_split128i.loom)"
MK_SHA=$(sha256sum "$MERGED_KERNEL" | cut -d' ' -f1)
[ "$MK_SHA" = "8b9a7cbaaa1e129183783d880a07cf8305e4a56e0472d0b1c92bad96237262c2" ] \
  || { echo "FATAL: merged kernel file sha $MK_SHA != the pinned 8b9a7cba..."; exit 1; }
scp -q "$MERGED_KERNEL" "$SSH_TARGET:$HOSTDIR/g_moe_route_bucket_split128i.loom"
$SSH "cp -n $SRC/burstn.py $HOSTDIR/ && chmod +x $HOSTDIR/*.sh $HOSTDIR/*.py"
# the SHARED serve_deck.sh + fail-fast poller (L4 contract, docs/50 row 116): the canonical
# copies live in the repo; the box gets them fresh at every stage, never the frozen
# per-campaign copies.
[ -f "$SHARED_SERVE_DECK" ] || { echo "FATAL: shared serve_deck.sh missing at $SHARED_SERVE_DECK"; exit 1; }
[ -f "$SHARED_WINDOWLIB" ] || { echo "FATAL: shared poller missing at $SHARED_WINDOWLIB"; exit 1; }
scp -q "$SHARED_SERVE_DECK" "$SSH_TARGET:$HOSTDIR/serve_deck.sh"
$SSH "mkdir -p $HOSTDIR/windowlib"
scp -q "$SHARED_WINDOWLIB" "$SSH_TARGET:$HOSTDIR/windowlib/registration_poll.py"
$SSH "chmod +x $HOSTDIR/serve_deck.sh $HOSTDIR/windowlib/registration_poll.py"
$SSH "sha256sum $HOSTDIR/serve_deck.sh $HOSTDIR/windowlib/registration_poll.py"
# fail closed: a staged copy without the shared flock is a pre-lock fork (docs/50 row 116)
$SSH "grep -q 'flock -n 9' $HOSTDIR/serve_deck.sh" || { echo "FATAL: staged serve_deck.sh has no shared lock"; exit 1; }
$SSH "test -f $HOSTDIR/windowlib/registration_poll.py" || { echo "FATAL: staged windowlib/registration_poll.py missing"; exit 1; }
$SSH "ls -la $HOSTDIR && sha256sum $HOSTDIR/plan.json $HOSTDIR/gate_c2.py $HOSTDIR/spanwin_c2.py"
$SSH "set -o pipefail; cd $HOSTDIR && python3 gate_c2.py --selftest | tail -1"   # the gate's own pre-flight (pipefail INSIDE the remote string: the pipe runs remote, so the local pipefail at the top of this script cannot see it)

echo "== 3. arm B package: production package + one swapped program file"
if $SSH "test -d $ARM_B_PKG"; then
  EXIST=$($SSH "sha256sum $ARM_B_PKG/program/llm.loom | cut -d' ' -f1")
  echo "arm-B package exists; program sha $EXIST"
  [ "$EXIST" = "$ARM_B_SHA" ] || { echo "FATAL: existing arm-B package program sha != $ARM_B_SHA"; exit 1; }
else
  $SSH "cp -a \$HOME/models/Inkling-attnv2-pool64 $ARM_B_PKG"
  scp -q "$ARM_B_LOOM" "$SSH_TARGET:$ARM_B_PKG/program/llm.loom"
fi
B_SHA=$($SSH "sha256sum $ARM_B_PKG/program/llm.loom | cut -d' ' -f1")
echo "arm-B program on box: $B_SHA"
[ "$B_SHA" = "$ARM_B_SHA" ] || { echo "FATAL: arm-B program sha != pre-registered $ARM_B_SHA"; exit 1; }
STORAGE_B=$($SSH "sha256sum $ARM_B_PKG/program/storage.loom | cut -d' ' -f1")
echo "arm-B storage on box: $STORAGE_B (must equal arm A's $PROD_STORAGE_SHA)"
[ "$STORAGE_B" = "$PROD_STORAGE_SHA" ] || { echo "FATAL: arm-B storage differs from arm A (G3 pool neutrality broken before the window started)"; exit 1; }
for f in control.loom prepare.loom service.loom; do
  a=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64/program/$f | cut -d' ' -f1")
  b=$($SSH "sha256sum $ARM_B_PKG/program/$f | cut -d' ' -f1")
  [ "$a" = "$b" ] || { echo "FATAL: $f differs between the arms ($a vs $b)"; exit 1; }
  echo "  program/$f identical across arms ($a)"
done

echo "== 4. arm B deck (derived from the production d3-rebased deck: distinct model id,
         absolute model.json path; arm B then differs from arm A only in program/llm.loom)"
if $SSH "test -f $ARM_B_DECK"; then
  echo "deck exists: $ARM_B_DECK"
  $SSH "sha256sum $ARM_B_DECK"
  $SSH "python3 -c \"import json;d=json.load(open('$ARM_B_DECK'));assert d['name']=='inkling-apu-pool64-c2route',d['name'];assert d['model']['path']=='$ARM_B_PKG/model.json',d['model']['path'];print('deck matches the plan')\""
else
  $SSH "
set -e
python3 - <<'PY'
import json, os
src = os.path.expanduser('~/loom-decks/inkling-apu-pool64-d3-rebased.json')
d = json.load(open(src))
d['name'] = 'inkling-apu-pool64-c2route'
d['model']['path'] = os.path.expanduser('~/models/Inkling-attnv2-pool64-c2route/model.json')
out = os.path.expanduser('~/loom-decks/inkling-apu-pool64-c2route.json')
assert d['model']['path'].startswith('/'), 'model.path must be absolute (the server does not expand ~ in a deck)'
assert os.path.exists(d['model']['path']), 'model.json missing: %s' % d['model']['path']
json.dump(d, open(out, 'w'), indent=1)
print('deck written:', out)
print('name:', d['name'])
print('model.path:', d['model']['path'])
PY
"
  $SSH "sha256sum $ARM_B_DECK"
fi

echo "== staged. Verify:"
$SSH "
echo 'window tree:';   ls $HOSTDIR
echo 'arm-B package:'; ls $ARM_B_PKG/program/
echo 'program shas:';  sha256sum \$HOME/models/Inkling-attnv2-pool64/program/llm.loom $ARM_B_PKG/program/llm.loom
echo 'decks:';         ls \$HOME/loom-decks/ | grep -E 'd3-rebased|c2route'
echo 'service:';       systemctl is-active loom-serve-apu.service loom-pool-guard-apu.service
"
echo "STAGE OK"
