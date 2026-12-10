#!/bin/bash
# Build the two bisect mixed arms on the APU. Hardlink-copy, swap ONE file.
set -eu
M=/home/austinsr/models
D=/home/austinsr/loom-decks
SRC8=$M/Inkling-apu-smoke-arm-fp8
SRC4=$M/Inkling-apu-smoke-arm-fp4
ARMC=$M/Inkling-apu-bisect-c-fp4prog-fp8stor   # fp4 program + fp8 storage
ARMD=$M/Inkling-apu-bisect-d-fp8prog-fp4stor   # fp8 program + fp4 storage

rm -rf "$ARMC" "$ARMD"
cp -al "$SRC4" "$ARMC"
cp -al "$SRC8" "$ARMD"
# remove stale smoke/diag artifacts (breaks hardlinks only)
for A in "$ARMC" "$ARMD"; do
  rm -f "$A"/smoke-arm-fp8.log "$A"/smoke-serve.log "$A"/diag-arm-fp4.log "$A"/diag.sh \
        "$A"/smoke.sh "$A"/gen*.json "$A"/gen*.err "$A"/health*.json "$A"/smoke.sh
done
# swap storage.loom (rm first: cp over a hardlink would truncate the donor)
rm "$ARMC/program/storage.loom"; cp "$SRC8/program/storage.loom" "$ARMC/program/storage.loom"
rm "$ARMD/program/storage.loom"; cp "$SRC4/program/storage.loom" "$ARMD/program/storage.loom"

echo "=== shas (expect: C llm=e13ed2b8 stor=5ca4b9c6; D llm=905e2742 stor=a12a4001)"
sha256sum "$ARMC/program/llm.loom" "$ARMC/program/storage.loom" "$ARMD/program/llm.loom" "$ARMD/program/storage.loom"
echo "=== donors untouched"
sha256sum "$SRC4/program/storage.loom" "$SRC8/program/storage.loom"
echo "=== diff vs source arms (only storage.loom may differ)"
diff -rq "$SRC4" "$ARMC" | grep -v "Only in" ; echo "(C rc=$?)"
diff -rq "$SRC8" "$ARMD" | grep -v "Only in" ; echo "(D rc=$?)"

mkdeck() { # $1=out $2=name $3=armpath $4=note
python3 - "$1" "$2" "$3" "$4" <<'PY'
import json,sys
out,name,armpath,note=sys.argv[1:5]
d=json.load(open("/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json"))
d["name"]=name
d["model"]["path"]=armpath+"/model.json"
d.setdefault("definition",{})["options"]={"notes":note}
json.dump(d,open(out,"w"),indent=1)
PY
}
mkdeck $D/inkling-apu-bisect-c.json inkling-apu-bisect-c-fp4prog-fp8stor "$ARMC" \
 "Bisect cell c (fp4 program + fp8 storage), tools/c2/apu-kv-fp4-l2-20261210 bisect. Copy of production deck inkling-apu-pool64-d3-rebased (sha256 6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07) with only name and model.path changed. Smoke artifact only."
mkdeck $D/inkling-apu-bisect-d.json inkling-apu-bisect-d-fp8prog-fp4stor "$ARMD" \
 "Bisect cell d (fp8 program + fp4 storage), tools/c2/apu-kv-fp4-l2-20261210 bisect. Copy of production deck inkling-apu-pool64-d3-rebased with only name and model.path changed. Smoke artifact only."
echo "=== decks"
sha256sum $D/inkling-apu-bisect-c.json $D/inkling-apu-bisect-d.json
python3 -c 'import json; d=json.load(open("/home/austinsr/loom-decks/inkling-apu-bisect-c.json")); print(d["name"], d["model"]["path"])'
python3 -c 'import json; d=json.load(open("/home/austinsr/loom-decks/inkling-apu-bisect-d.json")); print(d["name"], d["model"]["path"])'
echo BUILD-ARMS-DONE
