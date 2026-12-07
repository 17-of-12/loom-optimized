#!/bin/bash
# stage.sh — put the arm-B deck on strix-play and prove the bytes are the committed ones.
#
#   stage.sh [--dry-run]
#
# Why this exists as a script (the reused window's Friction row 2: `ssh host "cat > deck"` with no
# `< file` produced a 0-byte file that only the sha compare caught, and serve_deck.sh itself validates a
# deck with `[ -f "$DECK" ]` only): the expected sha is read from analyze.py — the same file the driver
# refuses to run without — and the staged file is re-hashed on the box before anything is pointed at it.
# It never overwrites a different remote file, and it never trusts the local copy either.
set -uo pipefail
cd "$(dirname "$0")"

HOST=austinsr@192.168.6.143
SSHOPTS=(-o BatchMode=yes -o ConnectTimeout=15)
LOCAL=deck-inkling-apu-pool64-d3.json
REMOTE=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json
DRY=${1:-}

# The expected sha comes from the analyzer's arm table, not from a second copy in this script.
EXPECT=$(python3 -c 'import analyze,sys; sys.stdout.write(analyze.ARMS_META["B"]["deck_sha"])') || {
  echo "ABORT: analyze.py did not answer"; exit 2; }
[ -s "$LOCAL" ] || { echo "ABORT: $LOCAL is missing or empty"; exit 2; }
LOCAL_SHA=$(sha256sum "$LOCAL" | cut -d" " -f1)
[ "$LOCAL_SHA" = "$EXPECT" ] || {
  echo "ABORT: local deck sha $LOCAL_SHA != the sha analyze.py registers ($EXPECT)"; exit 2; }
echo "local  $LOCAL  sha256 $LOCAL_SHA  (matches analyze.py:ARMS_META[B])"
python3 mkdeck.py verify "$LOCAL" "$EXPECT" >/dev/null || { echo "ABORT: mkdeck verify"; exit 2; }

REMOTE_SHA=$(ssh "${SSHOPTS[@]}" "$HOST" "sha256sum $REMOTE 2>/dev/null | cut -d' ' -f1" || true)
if [ -n "$REMOTE_SHA" ] && [ "$REMOTE_SHA" = "$EXPECT" ]; then
  echo "remote $REMOTE already staged, sha256 $REMOTE_SHA — nothing to do"; exit 0
fi
if [ -n "$REMOTE_SHA" ]; then
  echo "ABORT: $REMOTE exists with sha256 $REMOTE_SHA (expected $EXPECT); stage.sh never overwrites"; exit 2
fi
[ "$DRY" = "--dry-run" ] && { echo "would stage $LOCAL -> $HOST:$REMOTE"; exit 0; }

ssh "${SSHOPTS[@]}" "$HOST" "umask 022; cat > $REMOTE.tmp" < "$LOCAL" || {
  echo "ABORT: ssh write of $REMOTE.tmp failed"; exit 2; }
STAGED=$(ssh "${SSHOPTS[@]}" "$HOST" "sha256sum $REMOTE.tmp 2>/dev/null | cut -d' ' -f1" || true)
[ "$STAGED" = "$EXPECT" ] || {
  echo "ABORT: staged bytes sha256 ${STAGED:-unreadable} != $EXPECT (refusing to mv a bad file into place)"
  exit 2; }
ssh "${SSHOPTS[@]}" "$HOST" "mv $REMOTE.tmp $REMOTE" || { echo "ABORT: remote mv failed"; exit 2; }
echo "remote $REMOTE staged, sha256 $(ssh "${SSHOPTS[@]}" "$HOST" "sha256sum $REMOTE" | cut -d' ' -f1)"
# post-condition: the deck the driver will serve parses and declares the field it is supposed to
ssh "${SSHOPTS[@]}" "$HOST" "cat $REMOTE" | python3 -c '
import json,sys
d=json.load(sys.stdin)
print("remote deck name=%s draft_depth=%s rows=%s context_capacity=%s prefix_cache_capacity=%s"
      % (d["name"], d["definition"]["draft_depth"], d["definition"]["rows"],
         d["definition"]["context_capacity"], d["definition"]["prefix_cache_capacity"]))' || {
  echo "ABORT: the remote deck does not parse"; exit 2; }
