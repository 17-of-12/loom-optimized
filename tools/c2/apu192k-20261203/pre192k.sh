#!/bin/bash
# pre192k.sh — the apu192k-20261203 window body, run on strix-play while the window owns the GPU.
#
#   step 3  registration smoke for each of the three decks (spec: "registration smoke per arm
#           BEFORE any measurement"), with the 192,000-token prompt bisection (step 5) done on the
#           live stock server, so the prompt is measured on the same tokenizer the arms measure
#           with and the same string is then used for every arm;
#   steps 4-6  the nine pre-registered blocks A1 B1 C1 | C2 B2 A2 | A3 B3 C3 via window192k.sh.
#
# The gate itself was written and selftested before this script ran (gate192k.py,
# gate-selftest.txt). Production services are stopped by the operator before this runs and are
# restored by the operator after the quality step — this script never touches systemd.
set -u
OUT=/home/austinsr/apu192k-20261203
PROF=/home/austinsr/apuprof
D=/home/austinsr/loom-decks
log() { echo "[$(date -u +%FT%TZ)] $*"; }
mkdir -p "$OUT"

log "STEP 3 registration smoke a192-stock (+ STEP 5 prompt bisection at 192000 tokens)"
PROMPT_TARGET=192000 OUT=$OUT bash $PROF/runarm192k.sh $D/a192-stock.json a192-stock SMK-A 0 smoke \
  > "$OUT/smoke-SMK-A.log" 2>&1
RC=$?
log "SMK-A rc=$RC"; sed -n '1,12p' "$OUT/smoke-SMK-A.log"
[ $RC -eq 0 ] || exit 3
CHARS=$(python3 -c "import json;print(json.load(open('$OUT/prompt192000.json'))['chosen_chars'])")
log "STEP 5 measured chars=$CHARS for 192000 tokens"

log "STEP 3 registration smoke b192-int8"
OUT=$OUT bash $PROF/runarm192k.sh $D/b192-int8.json b192-int8 SMK-B 0 smoke > "$OUT/smoke-SMK-B.log" 2>&1
RC=$?
log "SMK-B rc=$RC"; sed -n '1,12p' "$OUT/smoke-SMK-B.log"
[ $RC -eq 0 ] || exit 3

log "STEP 3 registration smoke c192-v2"
OUT=$OUT bash $PROF/runarm192k.sh $D/c192-v2.json c192-v2 SMK-C 0 smoke > "$OUT/smoke-SMK-C.log" 2>&1
RC=$?
log "SMK-C rc=$RC"; sed -n '1,12p' "$OUT/smoke-SMK-C.log"
[ $RC -eq 0 ] || exit 3

log "STEPS 4-6 nine blocks A1 B1 C1 | C2 B2 A2 | A3 B3 C3 with chars=$CHARS"
OUT=$OUT bash $PROF/window192k.sh "$CHARS"
RC=$?
log "window192k rc=$RC"
exit $RC
