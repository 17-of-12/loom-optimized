#!/bin/bash
# window192k.sh <chars> — run the nine pre-registered blocks of apu192k-20261203 on strix-play.
#
# Block order is pre-registered: A1 B1 C1 | C2 B2 A2 | A3 B3 C3  (A=stock, B=int8v3, C=attnv2),
# fresh server per block, so no arm is measured twice in a row and no arm always runs first.
#
# Every block carries its own timeout (inside runarm192k.sh), and the window aborts on the first
# failed block instead of continuing with a partial design — AGENTS.md rule 29 ("a card run that
# can hang is not a measurement"). The window itself never touches the production units: stopping
# and restarting loom-serve-apu / loom-pool-guard-apu is the operator's step around it.
set -u
CHARS="${1:-0}"
OUT="${OUT:-/home/austinsr/apu192k-20261203}"
REPO=/home/austinsr/apuprof
[ "$CHARS" -gt 0 ] || { echo "usage: window192k.sh <chars>"; exit 2; }
mkdir -p "$OUT"
ORDER="A1 B1 C1 C2 B2 A2 A3 B3 C3"
declare -A DECK=( [A1]=a192-stock [B1]=b192-int8 [C1]=c192-v2 \
                  [C2]=c192-v2 [B2]=b192-int8 [A2]=a192-stock \
                  [A3]=a192-stock [B3]=b192-int8 [C3]=c192-v2 )
declare -A MODEL=([A]=inkling-apu-agent)
arm_files() {  # deck path + model id for a tag
  local f=${DECK[$1]}
  echo "/home/austinsr/loom-decks/$f.json $f"
}
rc_total=0
for TAG in $ORDER; do
  read -r DECK_PATH MODEL_ID <<< "$(arm_files "$TAG")"
  echo "=== $TAG ($DECK_PATH) start $(date -u +%FT%TZ) ==="
  OUT=$OUT bash $REPO/runarm192k.sh "$DECK_PATH" "$MODEL_ID" "$TAG" "$CHARS" ""
  rc=$?
  echo "=== $TAG rc=$rc end $(date -u +%FT%TZ) ==="
  rc_total=$rc
  [ $rc -eq 0 ] || break
done
echo "window192k finished rc=$rc_total $(date -u +%FT%TZ)"
exit $rc_total
