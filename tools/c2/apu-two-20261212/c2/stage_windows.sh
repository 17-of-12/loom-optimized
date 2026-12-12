#!/bin/bash
# stage_windows.sh — stage the C2 (arm-B v2) window trees on strix-play. Files only.
#
#   $HOME/apu-two-20261212-c2          the measured window
#   $HOME/apu-two-20261212-c2-abort    the live abort test (the pre-registration's
#                                      "abort test before the measured window" rule)
#
# Mirrors tools/c2/apu-c2-20261211/work/stage_c2.sh (the v1 lane) with the v2 arm-B pin, and
# follows the L4 load-rehearsal contract (docs/WINDOW-LOAD-REHEARSAL.md): the box always gets
# the CANONICAL tools/serve_deck.sh + tools/c2/windowlib/registration_poll.py copied fresh
# from the repo at every stage, never a frozen per-campaign copy.
#
# The prior (v1) window tree $HOME/apu-c2-20261211 keeps its DEPLOY-FAILED data untouched;
# this lane never writes into it, so the two runs cannot share a data/ dir.
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"            # tools/c2/apu-two-20261212/c2
SSH="ssh -o BatchMode=yes -o ConnectTimeout=15 austinsr@192.168.6.143"
SSH_TARGET="austinsr@192.168.6.143"
REMOTE_HOME=/home/austinsr                     # scp targets must be absolute (sftp runs no shell)
MAIN="$REMOTE_HOME/apu-two-20261212-c2"
ABORT="$REMOTE_HOME/apu-two-20261212-c2-abort"
W="$D/window"
REPO="$(cd "$D/../../../.." && pwd)"          # the loom-optimized repo root (this worktree)

# The pins this lane is allowed to stage (all copied from the pre-registrations).
PROD_SHA=c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
PROD_DECK_SHA=6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07
PROD_STORAGE_SHA=5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f
ARM_B_SHA=3e9165f75fe23f0aa59e6163df7a2d80f5b66d0563bc93adb23bab2dd56002dc
ARM_B_DECK_SHA=20dab588f4bebbaa9a245f096e537dd549e597c0adb66ef226a0315b66f8e856
MERGED_KERNEL_SHA=8b9a7cbaaa1e129183783d880a07cf8305e4a56e0472d0b1c92bad96237262c2
BURSTN_SRC="$REMOTE_HOME/apu-spanl1-lds-20261203/burstn.py"   # proven on this box (v1's source)
BURSTN_MD5=23edcdb0838690e8921160b041a3722e

fail() { echo "FATAL: $*" >&2; exit 1; }

echo "== 1. local pins (the files this lane is allowed to stage)"
[ -s "$W/plan.json" ] || fail "no plan.json"
LOCAL_B=$(sha256sum "$REPO/tools/c2/c2-register-20261211/work/armB/llm.armB.v2.loom" | cut -d' ' -f1)
[ "$LOCAL_B" = "$ARM_B_SHA" ] || fail "repo arm-B v2 program $LOCAL_B != the pre-registered pin"
[ "$(sha256sum "$W/g_moe_route_bucket_split128i.loom" | cut -d' ' -f1)" = "$MERGED_KERNEL_SHA" ] \
  || fail "merged kernel file != the pinned 8b9a7cba..."
[ -f "$REPO/tools/serve_deck.sh" ] || fail "canonical tools/serve_deck.sh missing at $REPO/tools/serve_deck.sh"
[ "$(sha256sum "$W/serve_deck.sh" | cut -d' ' -f1)" = "$(sha256sum "$REPO/tools/serve_deck.sh" | cut -d' ' -f1)" ] \
  || fail "staged serve_deck.sh is not the canonical tools/serve_deck.sh (L4 contract C3)"
[ -f "$REPO/tools/c2/windowlib/registration_poll.py" ] || fail "canonical windowlib/registration_poll.py missing"
[ "$(sha256sum "$W/windowlib/registration_poll.py" | cut -d' ' -f1)" = \
  "$(sha256sum "$REPO/tools/c2/windowlib/registration_poll.py" | cut -d' ' -f1)" ] \
  || fail "staged windowlib/registration_poll.py is not the canonical copy"
python3 "$W/gate_c2.py" --selftest | tail -1
python3 "$W/gate_c2.py" --selftest | grep -q "ALL EXPECTATIONS MET" || fail "gate_c2 selftest regressed"
echo "arm-B v2 program (repo): $LOCAL_B"

echo "== 2. live box pins (read-only)"
$SSH "test -d $MAIN" 2>/dev/null && fail "$MAIN already exists (this lane never re-stages a tree it has run)"
$SSH "test -d $ABORT" 2>/dev/null && fail "$ABORT already exists"
LIVE=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64/program/llm.loom | cut -d' ' -f1")
[ "$LIVE" = "$PROD_SHA" ] || fail "live production program $LIVE != arm A $PROD_SHA"
[ "$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64/program/storage.loom | cut -d' ' -f1")" = "$PROD_STORAGE_SHA" ] \
  || fail "live storage.loom != the storage both arms share"
[ "$($SSH "sha256sum \$HOME/loom-decks/inkling-apu-pool64-d3-rebased.json | cut -d' ' -f1")" = "$PROD_DECK_SHA" ] \
  || fail "live production deck != the pinned arm-A deck"
LIVEB=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64-c2route/program/llm.loom | cut -d' ' -f1")
[ "$LIVEB" = "$ARM_B_SHA" ] || fail "arm-B program on box $LIVEB != v2 $ARM_B_SHA (HANDOFF: re-verify, do not re-copy blindly)"
[ "$($SSH "sha256sum \$HOME/loom-decks/inkling-apu-pool64-c2route.json | cut -d' ' -f1")" = "$ARM_B_DECK_SHA" ] \
  || fail "arm-B deck != the pinned c2route deck"
STORAGE_B=$($SSH "sha256sum \$HOME/models/Inkling-attnv2-pool64-c2route/program/storage.loom | cut -d' ' -f1")
[ "$STORAGE_B" = "$PROD_STORAGE_SHA" ] || fail "arm-B storage != arm A storage (G3 pool neutrality)"
[ "$($SSH "md5sum $BURSTN_SRC | cut -d' ' -f1")" = "$BURSTN_MD5" ] || fail "burstn.py source changed"
$SSH "systemctl is-active loom-serve-apu loom-pool-guard-apu" >/dev/null || fail "units not active"

echo "== 3. stage the two trees (files only; the service is not touched here)"
for t in "$MAIN" "$ABORT"; do
  $SSH "mkdir -p $t/windowlib"
  scp -q "$W/plan.json" "$W/spanwin_c2.py" "$W/gate_c2.py" "$W/run_window_c2.sh" \
         "$W/serve_deck.sh" "$W/g_moe_route_bucket_split128i.loom" "$SSH_TARGET:$t/"
  scp -q "$W/windowlib/registration_poll.py" "$SSH_TARGET:$t/windowlib/registration_poll.py"
  $SSH "cp -n $BURSTN_SRC $t/burstn.py && chmod +x $t/*.sh $t/*.py $t/windowlib/*.py"
  echo "-- $t"
  $SSH "cd $t && ls && sha256sum serve_deck.sh windowlib/registration_poll.py plan.json | sed 's/^/   /'"
  $SSH "cd $t && python3 gate_c2.py --selftest | tail -1"
done
echo "STAGE OK: $MAIN  $ABORT"
