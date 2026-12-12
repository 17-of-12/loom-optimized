#!/usr/bin/env bash
# build_armB.sh — assemble the arm-B package + deck on strix-play (the APU).
# Run ON the box:  ssh austinsr@192.168.6.143 'bash -s' < build_armB.sh
#
# Prereq: the patched program is staged at $STAGE/patched.llm on the box
# (scp -p $D/patched.llm austinsr@192.168.6.143:$HOME/apu-s52q1-lds-20261212/patched.llm).
#
# It copies the PRODUCTION package (arm A, c8ab834b) to a sibling arm-B package,
# swaps program/llm.loom for the patched program, and verifies:
#   (1) the arm-B program sha256 == the registered patched sha;
#   (2) every other file in the package is byte-identical to the production package.
# It also installs the arm-B deck. No service is touched here (run_window.sh does that).
set -euo pipefail

PROD_PKG="$HOME/models/Inkling-attnv2-pool64"
ARM_PKG="$HOME/models/Inkling-attnv2-pool64-s52q1lds"
PATCHED="${1:-$HOME/apu-s52q1-lds-20261212/patched.llm}"
DECK_SRC="${2:-}"                      # deck json to install (default: alongside this script)
EXPECT_PATCHED=bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501
EXPECT_PROD=c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3
DECK_NAME="inkling-apu-pool64-s52q1lds"
DECK_DST="$HOME/loom-decks/$DECK_NAME.json"

die(){ echo "ARM-B BUILD FAIL: $*" >&2; exit 1; }

[ -d "$PROD_PKG" ] || die "production package $PROD_PKG not found"
[ -f "$PATCHED" ]  || die "patched program $PATCHED not found (scp it to the box first)"

# (0) verify the inputs
[ "$(sha256sum "$PATCHED" | cut -d' ' -f1)" = "$EXPECT_PATCHED" ] \
  || die "patched program sha != $EXPECT_PATCHED"
[ "$(sha256sum "$PROD_PKG/program/llm.loom" | cut -d' ' -f1)" = "$EXPECT_PROD" ] \
  || die "production program is NOT $EXPECT_PROD (refuse to build from an unexpected control)"

# (1) fresh arm-B package = a full copy of production
rm -rf "$ARM_PKG"
cp -a "$PROD_PKG" "$ARM_PKG"

# (2) swap the program
cp "$PATCHED" "$ARM_PKG/program/llm.loom"

# (3) verify: program sha + every other file identical
[ "$(sha256sum "$ARM_PKG/program/llm.loom" | cut -d' ' -f1)" = "$EXPECT_PATCHED" ] \
  || die "arm-B program sha mismatch after swap"
DIFF=$(diff -r "$PROD_PKG" "$ARM_PKG" 2>/dev/null || true)
# the ONLY allowed difference is program/llm.loom
NONPROG=$(printf '%s\n' "$DIFF" | grep -v 'program/llm.loom' | grep -vE '^(Only in|Binary .* differ|diff -r)' || true)
if [ -n "$NONPROG" ]; then
  die "arm-B package differs from production outside program/llm.loom:
$NONPROG"
fi
echo "arm-B package verified: program=$EXPECT_PATCHED, all other files identical to production"

# (4) install the deck
if [ -n "$DECK_SRC" ] && [ -f "$DECK_SRC" ]; then
  mkdir -p "$HOME/loom-decks"
  cp "$DECK_SRC" "$DECK_DST"
  echo "arm-B deck installed: $DECK_DST  sha256 $(sha256sum "$DECK_DST" | cut -d' ' -f1)"
fi
echo "ARM-B BUILD OK: $ARM_PKG"
