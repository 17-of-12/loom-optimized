#!/bin/bash
# stage.sh — build the two Part A probe packages and their decks on strix-play, then ship
# the two probe programs into the campaign worktree. Idempotent and sha-strict: an existing
# package whose program sha is neither the pinned probe nor a pristine copy of the arm is a
# hard stop (the lane never overwrites state it did not create).
#
# A probe package is the arm package with ONE file replaced (program/llm.loom): the tree is
# built with hardlinks (cp -al, symlinks preserved) and the single file is unlinked and
# rewritten, so the arm's 18 GB of weights is not duplicated and the pair stays matched
# (trap 46: the only thing that changes is the program's proof hint, and a probe never
# registers, so nothing from it ever runs a kernel).
set -eu
W=/home/austinsr/wt/bench/tools/c2/apu-bench-20261210/work
A8_SRC=/home/austinsr/models/Inkling-apu-smoke-arm-fp8
A4_SRC=/home/austinsr/models/Inkling-apu-smoke-arm-fp4
A8_PKG=/home/austinsr/models/Inkling-apu-bench-probe-fp8
A4_PKG=/home/austinsr/models/Inkling-apu-bench-probe-fp4
A8_DECK=/home/austinsr/loom-decks/inkling-apu-bench-probe-fp8.json
A4_DECK=/home/austinsr/loom-decks/inkling-apu-bench-probe-fp4.json

mk_pkg() {   # mk_pkg SRC PKG PROGRAM_PROBE_FILE PROG_SHA
  local src=$1 pkg=$2 prog=$3 want=$4
  [ -f "$prog" ] || { echo "stage: missing $prog"; exit 2; }
  got=$(sha256sum "$prog" | cut -d" " -f1)
  [ "$got" = "$want" ] || { echo "stage: $prog sha $got != $want"; exit 2; }
  if [ -d "$pkg" ]; then
    cur=$(sha256sum "$pkg/program/llm.loom" | cut -d" " -f1)
    srcprog=$(sha256sum "$src/program/llm.loom" | cut -d" " -f1)
    if [ "$cur" != "$want" ] && [ "$cur" != "$srcprog" ]; then
      echo "stage: $pkg/program/llm.loom is $cur, neither the probe nor the arm; refusing"; exit 2
    fi
    [ "$cur" = "$want" ] && { echo "stage: reuse $pkg (program sha verified)"; return 0; }
  else
    cp -al "$src" "$pkg"
  fi
  rm -f "$pkg/program/llm.loom"          # break the hardlink, never edit through it
  cp "$prog" "$pkg/program/llm.loom"
  after=$(sha256sum "$pkg/program/llm.loom" | cut -d" " -f1)
  [ "$after" = "$want" ] || { echo "stage: $pkg write-back sha $after != $want"; exit 2; }
  # one-file-diff proof against the source arm (sha of every other entry must match)
  diff -rq --no-dereference "$src" "$pkg" > "$W/stage-diff-$(basename "$pkg").txt" 2>&1 || true
  echo "stage: $pkg program=$after diff_against_arm=$(wc -l < "$W/stage-diff-$(basename "$pkg").txt") entry(ies)"
}

mk_deck() {  # mk_deck SRC_DECK NEW_NAME NEW_MODEL_PATH OUT_DECK
  python3 - "$1" "$2" "$3" "$4" <<'PY'
import json, sys
src, name, mpath, out = sys.argv[1:5]
d = json.load(open(src))
d["name"] = name
if isinstance(d.get("model"), dict):
    d["model"]["path"] = mpath
else:
    raise SystemExit("deck %s has no model.path object" % src)
note = "Part A pool-divisor probe deck (tools/c2/apu-bench-20261210). Copy of %s with only name and model.path changed." % src
d.setdefault("definition", {}).setdefault("options", {})["notes"] = note
open(out, "w").write(json.dumps(d, indent=1, sort_keys=True) + "\n")
print("deck %s -> %s (%s)" % (src, out, name))
PY
}

mk_pkg "$A8_SRC" "$A8_PKG" "$W/variants/llm.probe-fp8.loom" \
      1b7735139073e2dac6dcba224e6a73ef2e6d5211cf39dccbe77fde9e1ac4aa32
mk_pkg "$A4_SRC" "$A4_PKG" "$W/variants/llm.probe-fp4.loom" \
      928b3a311b47d2d57272b77769e4de2440fe5526c2617a369664c47a9a6a9a0f
mk_deck /home/austinsr/loom-decks/inkling-apu-smoke-arm-fp8.json \
        inkling-apu-bench-probe-fp8 "$A8_PKG/model.json" "$A8_DECK"
mk_deck /home/austinsr/loom-decks/inkling-apu-smoke-arm-fp4.json \
        inkling-apu-bench-probe-fp4 "$A4_PKG/model.json" "$A4_DECK"
sha256sum "$A8_DECK" "$A4_DECK" | tee "$W/decks.sha256"
