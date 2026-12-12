#!/bin/bash
# stage_swa1p.sh — stage the apu-swa1p-20261212 window on strix-play (run from the worktree;
# nothing here restarts the service: the window itself does the serving).
#
#   1. refuse if the live production program/storage/deck are not the pre-registered arm A
#   2. create $HOME/apu-swa1p-20261212 with THIS lane's window tree (plan.json,
#      spanwin_swa1p.py, gate_swa1p.py, run_window_swa1p.sh) plus the burstn.py / serve_deck.sh
#      the c2 window used on this box (the measurement engine and the serve engine, imported
#      rather than reimplemented) and windowlib/registration_poll.py (the shared fail-fast
#      poller the lock-conformant serve_deck.sh needs, L4 contract), then run the gate's own
#      selftest as a pre-flight; a staged serve_deck.sh without the shared flock is fatal
#   3. assemble arm B: the production package with ONE swapped program file
#      (llm.loom -> variant1p.loom f38d9917), staged the way docs/50 row 117 requires -
#      copied into .archive/llm.loom-<sha>.program and moved into place atomically, with a
#      .sha256 sidecar - plus a deck pointing at it with a distinct model id
#   4. verify every sha the preflight and the gate will read back
#
# Usage: stage_swa1p.sh [abort|measured]   (which $HOME dir to create; default both)
set -euo pipefail
D="$(cd "$(dirname "$0")/.." && pwd)"          # tools/c2/apu-swa1p-20261212
W="$D/work/window"
SSH_TARGET="austinsr@192.168.6.143"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=15 $SSH_TARGET"
# scp needs an absolute remote path (OpenSSH >= 9 runs no remote shell for the sftp backend, so
# $HOME is passed through literally); ssh lines may use \$HOME.
REMOTE_HOME=/home/austinsr

PROD_SHA=c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
PROD_DECK_SHA=6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07
PROD_STORAGE_SHA=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
ARM_B_SHA=f38d9917efbe6df4f40a46f2179eaae63ccfc8d62cf5036a7c584c0a6ae8b809
ARM_B_LOOM="$D/variant1p.loom"
ARM_B_PKG="$REMOTE_HOME/models/Inkling-attnv2-pool64-swa1p"
ARM_B_DECK="$REMOTE_HOME/loom-decks/inkling-apu-pool64-swa1p.json"
MEASURED_DIR="$REMOTE_HOME/apu-swa1p-20261212"
ABORT_DIR="$REMOTE_HOME/apu-swa1p-20261212-abort"

echo "== 0. the arm-B program file we are about to stage ($ARM_B_LOOM)"
LOCAL_B=$(sha256sum "$ARM_B_LOOM" | cut -d' ' -f1)
echo "local arm-B llm.loom: $LOCAL_B"
[ "$LOCAL_B" = "$ARM_B_SHA" ] || { echo "FATAL: arm-B program file != plan arms.B.program_sha256"; exit 1; }

echo "== 1. live production program/storage/deck must be arm A"
LIVE=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64/program/llm.loom | cut -d' ' -f1")
echo "live production llm.loom: $LIVE"
[ "$LIVE" = "$PROD_SHA" ] || { echo "FATAL: live production program != pre-registered arm A"; exit 1; }
LIVE_STORE=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64/program/storage.loom | cut -d' ' -f1")
echo "live production storage.loom: $LIVE_STORE"
[ "$LIVE_STORE" = "$PROD_STORAGE_SHA" ] || { echo "FATAL: live storage != the pinned storage both arms share"; exit 1; }
LIVE_DECK=$($SSH "sha256sum \$HOME/loom-decks/inkling-apu-pool64-d3-rebased.json | cut -d' ' -f1")
echo "live production deck: $LIVE_DECK"
[ "$LIVE_DECK" = "$PROD_DECK_SHA" ] || { echo "FATAL: live deck != the pinned production deck (arm A's deck)"; exit 1; }
$SSH "systemctl is-active loom-serve-apu.service loom-pool-guard-apu.service"

echo "== 2. window trees on the box"
for DIR in "$MEASURED_DIR" "$ABORT_DIR"; do
  $SSH "mkdir -p $DIR/windowlib"
  scp -q "$W/plan.json" "$W/spanwin_swa1p.py" "$W/gate_swa1p.py" "$W/run_window_swa1p.sh" \
      "$W/burstn.py" "$W/serve_deck.sh" "$SSH_TARGET:$DIR/"
  scp -q "$W/windowlib/registration_poll.py" "$SSH_TARGET:$DIR/windowlib/"
  $SSH "chmod +x $DIR/run_window_swa1p.sh $DIR/serve_deck.sh $DIR/*.py"
  # Fail closed (L4 contract, docs/50 row 116): a staged serve_deck.sh that is not the
  # lock-conformant shared variant does not serialize deck swaps with other windows
  # (double-orchestrator restart -> amdgpu MODE2 reset, apu-l2-bisect-20261204).
  $SSH "grep -q 'flock -n 9' $DIR/serve_deck.sh" || { echo "FATAL: staged serve_deck.sh has no shared lock"; exit 1; }
  $SSH "test -f $DIR/windowlib/registration_poll.py" || { echo "FATAL: staged windowlib/registration_poll.py missing"; exit 1; }
  $SSH "cd $DIR && python3 gate_swa1p.py --selftest | tail -2"
  echo "  staged $DIR:"; $SSH "ls $DIR"
done

echo "== 3. arm B package: production package + one swapped program file (row 117 staging)"
if $SSH "test -d $ARM_B_PKG"; then
  EXIST=$($SSH "sha256sum $ARM_B_PKG/program/llm.loom | cut -d' ' -f1")
  echo "arm-B package exists; program sha $EXIST"
  [ "$EXIST" = "$ARM_B_SHA" ] || { echo "FATAL: existing arm-B package program sha != $ARM_B_SHA"; exit 1; }
else
  echo "  cp -a \$HOME/models/Inkling-attnv2-pool64 -> $ARM_B_PKG (18G; parameter is a symlink and stays one)"
  $SSH "cp -a \$HOME/models/Inkling-attnv2-pool64 $ARM_B_PKG"
  # docs/50 row 117: stage the program into .archive/<name>-<sha>.program, then an atomic mv
  $SSH "mkdir -p $ARM_B_PKG/.archive"
  scp -q "$ARM_B_LOOM" "$SSH_TARGET:$ARM_B_PKG/.archive/llm.loom-$ARM_B_SHA.program"
  $SSH "cd $ARM_B_PKG && sha256sum .archive/llm.loom-$ARM_B_SHA.program | cut -d' ' -f1 > /tmp/armb.sha \
        && [ \"\$(cat /tmp/armb.sha)\" = '$ARM_B_SHA' ] \
        && echo \"  staged copy verified\" \
        && mv -f .archive/llm.loom-$ARM_B_SHA.program program/llm.loom.tmp \
        && mv -f program/llm.loom.tmp program/llm.loom \
        && echo \"  $ARM_B_SHA  program/llm.loom\" > program/llm.loom.sha256"
fi
B_SHA=$($SSH "sha256sum $ARM_B_PKG/program/llm.loom | cut -d' ' -f1")
echo "arm-B program on box: $B_SHA"
[ "$B_SHA" = "$ARM_B_SHA" ] || { echo "FATAL: arm-B program sha != pre-registered $ARM_B_SHA"; exit 1; }
STORAGE_B=$($SSH "sha256sum $ARM_B_PKG/program/storage.loom | cut -d' ' -f1")
[ "$STORAGE_B" = "$PROD_STORAGE_SHA" ] || { echo "FATAL: arm-B storage differs from arm A (pool neutrality broken before the window)"; exit 1; }
echo "arm-B storage: $STORAGE_B (identical to arm A)"
for f in control.loom prepare.loom service.loom; do
  a=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64/program/$f | cut -d' ' -f1")
  b=$($SSH "sha256sum $ARM_B_PKG/program/$f | cut -d' ' -f1")
  [ "$a" = "$b" ] || { echo "FATAL: $f differs between the arms ($a vs $b)"; exit 1; }
  echo "  program/$f identical across arms ($a)"
done

echo "== 4. arm B deck (derived from the production deck: distinct model id, absolute path)"
if $SSH "test -f $ARM_B_DECK"; then
  $SSH "python3 -c \"import json;d=json.load(open('$ARM_B_DECK'));assert d['name']=='inkling-apu-pool64-swa1p',d['name'];assert d['model']['path']=='$ARM_B_PKG/model.json',d['model']['path'];print('deck matches the plan')\""
else
  $SSH "
set -e
python3 - <<'PY'
import json, os
src = os.path.expanduser('~/loom-decks/inkling-apu-pool64-d3-rebased.json')
d = json.load(open(src))
d['name'] = 'inkling-apu-pool64-swa1p'
d['model']['path'] = '$ARM_B_PKG/model.json'
out = '$ARM_B_DECK'
assert d['model']['path'].startswith('/'), 'model.path must be absolute'
assert os.path.exists(d['model']['path']), 'model.json missing: %s' % d['model']['path']
json.dump(d, open(out, 'w'), indent=1)
print('deck written:', out, 'name:', d['name'], 'model.path:', d['model']['path'])
PY
"
fi
$SSH "sha256sum $ARM_B_DECK"

echo "== staged. Final readback:"
$SSH "
echo 'measured window dir:'; ls $MEASURED_DIR
echo 'abort window dir:';    ls $ABORT_DIR
echo 'arm-B package:';       ls $ARM_B_PKG/program/ | head -6
echo 'program shas:';        sha256sum \$HOME/models/Inkling-attnv2-pool64/program/llm.loom $ARM_B_PKG/program/llm.loom
echo 'decks:';               ls \$HOME/loom-decks/ | grep -E 'd3-rebased|swa1p'
echo 'service:';             systemctl is-active loom-serve-apu.service loom-pool-guard-apu.service
"
echo "STAGE OK"
