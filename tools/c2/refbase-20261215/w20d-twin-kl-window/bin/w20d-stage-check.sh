#!/usr/bin/env bash
# w20d-stage-check.sh — venus-side dry check of the W20-D staging layout (NO card, NO service).
#
# Mirrors the RUN-SHEET §2 staging into a local tree (stage/pkg-b, stage/pkg-c, decks),
# writes stage/PINS exactly as the RUN-SHEET does on casper, then runs the window
# driver's --stage-check mode: the same pin verification the preflight phase runs,
# minus systemctl/sudo/curl. This is the smoke test W19-A's Friction asked for — pin
# comparisons exercised against the real files before any card window exists.
#
# Fail closed: set -e; any sha mismatch, missing file, or pairwise-integrity failure
# aborts with a named error. Usage:
#   bash w20d-stage-check.sh            # mirror under $LANE/work/stage-mirror
set -eu
LANE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w20d-twin-kl-window
MIRROR=${MIRROR:-$LANE/work/stage-mirror}
PKG_B=/home/user/projects/loom-optimized/tmp/w18d-20261217/pkg-kl-B
PKG_C=/home/user/projects/loom-optimized/tmp/w18c-fp8-twin/build/pkg-kl-C
W15A_BIN=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w15a-gates-window/bin
POLL=/home/user/projects/loom-optimized/tools/c2/windowlib/registration_poll.py
DECK_SRC=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w18d-kl-twoarm/bin/deploy-w18d-kl.json

# source pins, checked BEFORE copying (fail here, not after a partial mirror)
for f in "$PKG_B/program/llm.loom" "$PKG_B/program/storage.loom" "$PKG_B/program/prepare.loom" \
         "$PKG_B/program/control.loom" "$PKG_B/program/service.loom" "$PKG_B/model.json" \
         "$PKG_C/program/llm.loom" "$PKG_C/program/storage.loom" "$PKG_C/program/prepare.loom" \
         "$PKG_C/program/control.loom" "$PKG_C/program/service.loom" "$PKG_C/model.json" \
         "$W15A_BIN/kl_probe.py" "$W15A_BIN/kl_capture.py" "$W15A_BIN/l2-ids-103.json" \
         "$POLL" "$DECK_SRC"; do
  [ -f "$f" ] || { echo "STAGE-CHECK FAIL: missing source $f"; exit 1; }
done

rm -rf "$MIRROR"
mkdir -p "$MIRROR"/stage/pkg-b/program "$MIRROR"/stage/pkg-c/program \
         "$MIRROR"/decks "$MIRROR"/backup "$MIRROR"/kl "$MIRROR"/records "$MIRROR"/log "$MIRROR"/dd
cp "$PKG_B"/program/llm.loom "$PKG_B"/program/storage.loom "$PKG_B"/program/prepare.loom \
   "$PKG_B"/program/control.loom "$PKG_B"/program/service.loom "$MIRROR/stage/pkg-b/program/"
cp "$PKG_B"/model.json "$MIRROR/stage/pkg-b/"
cp "$PKG_C"/program/llm.loom "$PKG_C"/program/storage.loom "$PKG_C"/program/prepare.loom \
   "$PKG_C"/program/control.loom "$PKG_C"/program/service.loom "$MIRROR/stage/pkg-c/program/"
cp "$PKG_C"/model.json "$MIRROR/stage/pkg-c/"
cp "$W15A_BIN"/kl_probe.py "$W15A_BIN"/kl_capture.py "$W15A_BIN"/l2-ids-103.json "$MIRROR/stage/"
cp "$POLL" "$MIRROR/stage/registration_poll.py"
# deck: content byte-identical to 5a2d7b11 (name line w18d-kl-seq unchanged); staged under
# the W20-D filename — the pin is on content, not name
cp "$DECK_SRC" "$MIRROR/decks/deploy-w20d-kl.json"
# PINS exactly as RUN-SHEET §2 writes it on casper
( cd "$MIRROR/stage" && sha256sum pkg-b/program/*.loom pkg-b/model.json pkg-c/program/*.loom \
    pkg-c/model.json kl_probe.py kl_capture.py registration_poll.py l2-ids-103.json > PINS )
echo "--- stage/PINS (casper would write this same file) ---"
cat "$MIRROR/stage/PINS"
echo "--- driver --stage-check ---"
WORK="$MIRROR" TS=drycheck bash "$LANE/bin/window_w20d-twin.sh" --stage-check
echo "STAGE-CHECK PASS: mirror at $MIRROR"
