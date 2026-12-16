#!/usr/bin/env bash
# w22d-stage-check.sh — venus-side dry check of the W22-D staging layout (NO card, NO service).
#
# Mirrors the RUN-SHEET staging into two local trees (stage-m: pkg-b/pkg-c/pkg-d for window
# M; stage-o: pkg-ofp8/pkg-of16 for window O), writes stage/PINS exactly as the RUN-SHEET
# does on casper, then runs each window driver's --stage-check mode: the same pin
# verification the preflight phase runs, minus systemctl/sudo/curl.
#
# Fail closed: set -e; any sha mismatch, missing file, or pairwise-integrity failure aborts
# with a named error. Usage:
#   bash w22d-stage-check.sh            # mirrors under $LANE/work/stage-mirror-{m,o}
set -eu
LANE=/home/user/projects/loom-optimized/tmp/w22d-kl-followup
PKG_B=/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B
PKG_C=/home/user/projects/loom-optimized/tmp/w18c-fp8-twin/build/pkg-kl-C
PKG_D=$LANE/pkg-armD
PKG_OF8=$LANE/pkg-oldfp8
PKG_OF16=$LANE/pkg-oldf16
W15A_BIN=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/bin
POLL=/home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py
DECK_SRC=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm/bin/deploy-w18d-kl.json
DECK_CORPUS_SRC=$LANE/decks/deploy-w22d-kl-corpus.json
IDS_CORPUS_SRC=$LANE/corpus-ids-184k.json

for f in "$PKG_B"/program/llm.loom "$PKG_B"/program/storage.loom "$PKG_B"/program/prepare.loom \
         "$PKG_B"/program/control.loom "$PKG_B"/program/service.loom "$PKG_B"/model.json \
         "$PKG_C"/program/llm.loom "$PKG_C"/program/storage.loom "$PKG_C"/program/prepare.loom \
         "$PKG_C"/program/control.loom "$PKG_C"/program/service.loom "$PKG_C"/model.json \
         "$PKG_D"/program/llm.loom "$PKG_D"/program/storage.loom "$PKG_D"/program/prepare.loom \
         "$PKG_D"/program/control.loom "$PKG_D"/program/service.loom "$PKG_D"/model.json \
         "$PKG_OF8"/program/llm.loom "$PKG_OF8"/program/storage.loom "$PKG_OF8"/program/prepare.loom \
         "$PKG_OF8"/program/control.loom "$PKG_OF8"/program/service.loom "$PKG_OF8"/model.json \
         "$PKG_OF16"/program/llm.loom "$PKG_OF16"/program/storage.loom "$PKG_OF16"/program/prepare.loom \
         "$PKG_OF16"/program/control.loom "$PKG_OF16"/program/service.loom "$PKG_OF16"/model.json \
         "$W15A_BIN/kl_probe.py" "$W15A_BIN/kl_capture.py" "$W15A_BIN/l2-ids-103.json" \
         "$POLL" "$DECK_SRC" "$DECK_CORPUS_SRC" "$IDS_CORPUS_SRC"; do
  [ -f "$f" ] || { echo "STAGE-CHECK FAIL: missing source $f"; exit 1; }
done

mirror_for() { # <name> <stage-name:pkg-path>...
  local name=$1; shift
  local MIRROR=$LANE/work/stage-mirror-$name
  rm -rf "$MIRROR"
  mkdir -p "$MIRROR"/decks "$MIRROR"/backup "$MIRROR"/kl "$MIRROR"/records "$MIRROR"/log "$MIRROR"/dd
  for spec in "$@"; do
    local stage=${spec%%:*} p=${spec#*:}
    mkdir -p "$MIRROR/stage/$stage/program"
    cp "$p"/program/llm.loom "$p"/program/storage.loom "$p"/program/prepare.loom \
       "$p"/program/control.loom "$p"/program/service.loom "$MIRROR/stage/$stage/program/"
    cp "$p"/model.json "$MIRROR/stage/$stage/"
  done
  cp "$W15A_BIN"/kl_probe.py "$W15A_BIN"/kl_capture.py "$W15A_BIN"/l2-ids-103.json "$MIRROR/stage/"
  cp "$IDS_CORPUS_SRC" "$MIRROR/stage/corpus-ids-184k.json"
  cp "$POLL" "$MIRROR/stage/registration_poll.py"
  # deck: content byte-identical to the pins; staged under the driver's filenames
  cp "$DECK_SRC" "$MIRROR/decks/deploy-w20d-kl.json"
  cp "$DECK_CORPUS_SRC" "$MIRROR/decks/deploy-w22d-kl-corpus.json"
  ( cd "$MIRROR/stage" && sha256sum */program/*.loom */model.json kl_probe.py kl_capture.py \
      registration_poll.py l2-ids-103.json corpus-ids-184k.json > PINS )
  echo "--- $name: stage/PINS ---"
  cat "$MIRROR/stage/PINS"
}

mirror_for m "pkg-b:$PKG_B" "pkg-c:$PKG_C" "pkg-d:$PKG_D"
mirror_for o "pkg-ofp8:$PKG_OF8" "pkg-of16:$PKG_OF16"
echo "--- window M driver --stage-check ---"
WORK="$LANE/work/stage-mirror-m" TS=drycheck bash "$LANE/bin/window_w22d-multi.sh" --stage-check
echo "--- window O driver --stage-check ---"
WORK="$LANE/work/stage-mirror-o" TS=drycheck bash "$LANE/bin/window_w22d-oldpair.sh" --stage-check
echo "STAGE-CHECK PASS: mirrors at $LANE/work/stage-mirror-{m,o}"