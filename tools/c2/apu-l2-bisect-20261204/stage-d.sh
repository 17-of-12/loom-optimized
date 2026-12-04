#!/bin/bash
# stage-d.sh — assemble arm D on the box: package + deck. No build: the package is a
# byte-copy of the production package with only program/llm.loom replaced by D.llm
# (the BD window's assembly method), and the deck is the production deck with name +
# model.path changed. Refuses to touch anything that already exists.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
WANT_SHA="36d1798cfb21d3d31628ed273fb58cf5b2de3178f8102e27bee96ec18b897480"
PKG=~/models/Inkling-attnv2-pool64-dts2
DECK=~/loom-decks/inkling-apu-pool64-dts2.json
BASE=~/models/Inkling-attnv2-pool64

[ "$(hostname)" = "strix-play" ] || { echo "ABORT: not strix-play"; exit 2; }
[ -f "$HERE/D.llm" ] || { echo "ABORT: no $HERE/D.llm"; exit 2; }
[ "$(sha256sum < "$HERE/D.llm" | cut -d' ' -f1)" = "$WANT_SHA" ] || { echo "ABORT: D.llm sha mismatch"; exit 2; }
[ ! -e "$PKG" ] || { echo "ABORT: $PKG already exists"; exit 2; }
[ ! -e "$DECK" ] || { echo "ABORT: $DECK already exists"; exit 2; }

cp -a "$BASE" "$PKG"
cp "$HERE/D.llm" "$PKG/program/llm.loom"
GOT=$(sha256sum "$PKG/program/llm.loom" | cut -d' ' -f1)
[ "$GOT" = "$WANT_SHA" ] || { echo "ABORT: staged program sha $GOT"; rm -rf "$PKG"; exit 3; }
# everything else byte-identical to the production package (the program file is the one swap)
diff -r -x llm.loom "$BASE" "$PKG" >"$HERE/data/stage-d.diff" 2>&1 || { echo "ABORT: package differs outside llm.loom"; cat "$HERE/data/stage-d.diff"; rm -rf "$PKG"; exit 3; }
python3 - "$DECK" <<'PY'
import json, sys
deck_path = sys.argv[1]
d = json.load(open("/home/austinsr/loom-decks/inkling-apu-pool64.json"))
d["name"] = "inkling-apu-pool64-dts2"
d["model"]["path"] = "/home/austinsr/models/Inkling-attnv2-pool64-dts2/model.json"
with open(deck_path, "w") as fh:
    json.dump(d, fh, indent=1)
    fh.write("\n")
PY
echo "stage-d: package $PKG (program sha $GOT)"
echo "stage-d: deck $DECK"
sha256sum "$DECK"
