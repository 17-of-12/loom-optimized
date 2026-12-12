#!/bin/bash
# stage_c1f.sh — stage the L2 C1 window (repaired arm B) on strix-play (run from the repo host).
#
# L2 deltas vs stage_c1.sh (c1-relbias-20261210):
#   * arm B program is the REPAIRED C1 program e47eac5e (rel-bias slab merged into the
#     %rel_bias buffer at offset 65536; allocation-check 0 findings; L1 12/12 EXACT on the
#     rebuilt merged-layout fixtures) — not bbdd8e01, which wedged the iGPU (docs/50 row 116)
#   * the box window tree is a FRESH $HOME/apu-c1relbias-20261212 (the 20261210 tree keeps
#     its DEPLOY-FAILED records intact as evidence; the window reads only its own data/)
#   * the stale arm-B package (production copy + the wedged program bbdd8e01) is replaced
#     IN PLACE: verified byte-identical to the production package apart from llm.loom, then
#     the one program file is overwritten. A full 18 GB cp -a is only the fallback if the
#     verification fails, and even then the script stops and says so.
#
#   1. refuse if the live production program is not the pre-registered arm-A sha c8ab834b
#   2. create the fresh window tree with the L4 window scripts + burstn.py + the SHARED
#      serve_deck.sh / windowlib/registration_poll.py from the repo
#   3. replace the stale arm-B program file in place (verified)
#   4. re-derive the arm-B deck from the d3-rebased production deck
#   5. verify every sha the gate and the preflight will read back
#
# Nothing here touches the service: no stop, no restart, no deck swap. The rehearsal
# (handoff step 2) and the window do that, with their own restore discipline.
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"          # work/ of c1-fixtures-20261212
SSH="ssh -o BatchMode=yes -o ConnectTimeout=15 austinsr@192.168.6.143"
# Absolute remote home: since OpenSSH >= 9, scp uses the sftp backend and runs NO
# remote shell, so $HOME in an scp target is passed to sftp verbatim and fails
# ("remote mkdir \"$HOME/...\": No such file or directory"). ssh lines may keep
# \$HOME (the remote shell expands it); scp targets must be absolute (or ~).
REMOTE_HOME=/home/austinsr
HOSTDIR="$REMOTE_HOME/apu-c1relbias-20261212"
SRC="$REMOTE_HOME/apu-spanl1-lds-20261203"  # source of burstn.py (proven on this box)
REPO="$(cd "$D/../../../.." && pwd)"          # the loom-optimized repo root
SHARED_SERVE_DECK="$REPO/tools/serve_deck.sh"
SHARED_WINDOWLIB="$REPO/tools/c2/windowlib/registration_poll.py"

PLAN_B_SHA=e47eac5ee9a3c571dbabfddde9b91e0ea3cb9b7dbf338c847780dba5fed735f3
STALE_B_SHA=bbdd8e01a19758937ef5c3e0a7997913032a347f2bea40c97b17ae4a0f9e09ab
PROD_SHA=c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3

echo "== 1. live production program must be arm A (c8ab834b)"
LIVE=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64/program/llm.loom | cut -d' ' -f1")
echo "live production llm.loom: $LIVE"
[ "$LIVE" = "$PROD_SHA" ] || { echo "FATAL: live production program != pre-registered arm A; the plan must be rewritten, aborting"; exit 1; }
[ -f "$D/../programs/variant-l1.loom" ] || { echo "FATAL: repaired program missing at $D/../programs/variant-l1.loom"; exit 1; }
LOCAL_B_SHA=$(sha256sum "$D/../programs/variant-l1.loom" | cut -d' ' -f1)
[ "$LOCAL_B_SHA" = "$PLAN_B_SHA" ] || { echo "FATAL: local repaired program sha $LOCAL_B_SHA != pre-registered $PLAN_B_SHA"; exit 1; }

echo "== 2. fresh window tree on the box (L4 scripts + shared serve_deck.sh + poller)"
[ -f "$SHARED_SERVE_DECK" ] || { echo "FATAL: shared serve_deck.sh missing at $SHARED_SERVE_DECK"; exit 1; }
[ -f "$SHARED_WINDOWLIB" ] || { echo "FATAL: shared poller missing at $SHARED_WINDOWLIB"; exit 1; }
# An existing tree is only dangerous when it holds a previous window's data. A tree with no data/
# is a staging re-run (a previous run stopped after staging, before measuring), so it is archived
# as $HOSTDIR.pre-stage.<stamp> and restaged instead of refusing forever.
if ! $SSH "test ! -e $HOSTDIR"; then
  if $SSH "test -e $HOSTDIR/data"; then
    echo "FATAL: $HOSTDIR already holds a previous window's data/; refusing to mix two windows (archive it manually)"; exit 1
  fi
  STAMP=$(date -u +%Y%m%dT%H%M%SZ)
  $SSH "mv $HOSTDIR $HOSTDIR.pre-stage.$STAMP" || { echo "FATAL: could not archive the data-less $HOSTDIR"; exit 1; }
  echo "existing data-less tree archived as $HOSTDIR.pre-stage.$STAMP"
fi
$SSH "mkdir -p $HOSTDIR"
scp -q "$D/window/spanwin_c1.py" "$D/window/gate_c1.py" "$D/window/plan.json" "$D/window/run_window_c1.sh" \
    austinsr@192.168.6.143:$HOSTDIR/
$SSH "cp $SRC/burstn.py $HOSTDIR/ && chmod +x $HOSTDIR/*.sh $HOSTDIR/*.py"
scp -q "$SHARED_SERVE_DECK" austinsr@192.168.6.143:$HOSTDIR/serve_deck.sh
$SSH "mkdir -p $HOSTDIR/windowlib"
scp -q "$SHARED_WINDOWLIB" austinsr@192.168.6.143:$HOSTDIR/windowlib/registration_poll.py
$SSH "chmod +x $HOSTDIR/serve_deck.sh $HOSTDIR/windowlib/registration_poll.py"
$SSH "sha256sum $HOSTDIR/plan.json $HOSTDIR/gate_c1.py $HOSTDIR/spanwin_c1.py $HOSTDIR/serve_deck.sh $HOSTDIR/windowlib/registration_poll.py"
# fail closed: a staged copy without the shared flock is a pre-lock fork (docs/50 row 116)
$SSH "grep -q 'flock -n 9' $HOSTDIR/serve_deck.sh" || { echo "FATAL: staged serve_deck.sh has no shared lock"; exit 1; }
$SSH "test -f $HOSTDIR/windowlib/registration_poll.py" || { echo "FATAL: staged windowlib/registration_poll.py missing"; exit 1; }

echo "== 3. arm B package: replace the stale wedged program in place"
$SSH "
set -e
PKG=\$HOME/models/Inkling-attnv2-pool64-c1relbias
STALE=$STALE_B_SHA
[ -d \$PKG ] || { echo 'arm-B package missing; rebuild expected (cp -a production)'; cp -a \$HOME/models/Inkling-attnv2-pool64 \$PKG; echo 'rebuilt from production'; exit 0; }
CUR=\$(sha256sum \$PKG/program/llm.loom | cut -d' ' -f1)
echo \"existing arm-B program: \$CUR\"
# The three states this staging accepts: the stale wedged pin bbdd8e01 (the case it exists to
# repair), the pre-registered repaired program e47eac5e already in place (an idempotent re-run
# after the lane's own staging — without this the shipped fix can never be re-staged), or no
# package at all (handled above by the cp -a rebuild).
if [ \"\$CUR\" != \"\$STALE\" ] && [ \"\$CUR\" != \"$PLAN_B_SHA\" ]; then
  echo \"FATAL: arm-B program is neither the stale bbdd8e01 pin nor the pre-registered $PLAN_B_SHA nor absent; manual review required\"
  exit 1
fi
if [ \"\$CUR\" = \"\$STALE\" ]; then
  echo 'carries the stale bbdd8e01 pin: replacing it with the repaired program'
else
  echo 'already carries the pre-registered repaired program: idempotent re-stage, re-verifying and re-copying'
fi
# everything except the program file must be byte-identical to the production package
DIFF=\$(diff -rq -x 'llm.loom' -x 'model.json.lock' \$HOME/models/Inkling-attnv2-pool64 \$PKG || true)
if [ -n \"\$DIFF\" ]; then
  echo 'FATAL: arm-B package drifted from production beyond the program file:'
  echo \"\$DIFF\"
  echo 'rebuild it manually (rm -rf + cp -a production) and re-run; stopping'
  exit 1
fi
echo 'package verified identical to production apart from the program file'
"
scp -q "$D/../programs/variant-l1.loom" austinsr@192.168.6.143:$REMOTE_HOME/models/Inkling-attnv2-pool64-c1relbias/program/llm.loom
B_SHA=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64-c1relbias/program/llm.loom | cut -d' ' -f1")
echo "arm-B program on box: $B_SHA"
[ "$B_SHA" = "$PLAN_B_SHA" ] || { echo "FATAL: arm-B program sha != pre-registered $PLAN_B_SHA"; exit 1; }

echo "== 4. arm B deck (re-derived from the production d3-rebased deck: distinct model id, absolute model.json path; arm B differs from arm A only in the program)"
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

echo "== 5. staged. Verify (production untouched):"
$SSH "
echo 'window tree:';   ls $HOSTDIR
echo 'arm-B package:'; ls \$HOME/models/Inkling-attnv2-pool64-c1relbias/program/
echo 'program shas:';  sha256sum \$HOME/models/Inkling-attnv2-pool64/program/llm.loom \$HOME/models/Inkling-attnv2-pool64-c1relbias/program/llm.loom
echo 'decks:';         ls \$HOME/loom-decks/ | grep inkling-apu-pool64 | grep -E 'd3-rebased|c1relbias'
"
echo "STAGE OK"
