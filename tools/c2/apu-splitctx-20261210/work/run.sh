#!/usr/bin/env bash
# run.sh — one emulator dispatch for this campaign (same wiring as
# apu-spanl1-attr-20261209/work/run.sh: PRESET=gfx1151 + harness-gfx1151,
# output buffers materialised at declared size with the spec's init fill).
#
#   work/run.sh <hsaco> <workdir> <run_name> [timeout_s]
set -euo pipefail

D=/home/austinsr/wt/splits/tools/c2/apu-splitctx-20261210
QUAL=/home/austinsr/rocjitsu-venus
LB=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge
LOCK=$QUAL/.emulator-lock

HSACO=${1:?hsaco}
WD=${2:?workdir}
NAME=${3:?run name}
TIMEOUT=${4:-1800}

# The emulator guest ($QUAL/guest/plugin-out) is host-shared: every run wipes
# and rewrites it, so a concurrent run from another lane can land its logs in
# ours between the dispatch and the copy-out. Serialize on a lock and verify
# the copied logs actually contain this kernel; retry the dispatch if not.
exec 200>$LOCK
flock 200

cp "$HSACO" "$WD/kernel.hsaco"
python3 - "$WD" <<'PY'
import json, os, sys
wd = sys.argv[1]
spec = json.load(open(os.path.join(wd, "spec.json")))
for a in spec["args"]:
    if a.get("role") != "output":
        continue
    p = os.path.join(wd, a["file"])
    want = a["size_bytes"]
    if os.path.exists(p) and os.path.getsize(p) == want:
        continue
    with open(p, "wb") as f:
        f.write(bytes([a.get("init", 0x5A)]) * want)
PY

if ! QUAL=$QUAL PRESET=gfx1151 HARNESS=$QUAL/guest/harness-gfx1151 \
     bash "$LB/run_bridge.sh" "$WD" "$WD/spec.json" "$TIMEOUT" \
     > "$D/runs/$NAME.raw.log" 2>&1; then
  echo "run_bridge failed (see runs/$NAME.raw.log)" >&2
  cat "$D/runs/$NAME.raw.log" >&2
  exit 1
fi

KNAME=$(python3 -c "import json,sys;print(json.load(open('$WD/spec.json'))['kernel'])")
for attempt in 1 2 3; do
  rm -rf "$D/runs/$NAME"
  mkdir -p "$D/runs/$NAME"
  cp "$QUAL/guest/plugin-out"/*.log "$D/runs/$NAME"/ 2>/dev/null || true
  cp "$WD/.run-stdout" "$D/runs/$NAME/bridge.out" 2>/dev/null || true
  if python3 "$LB/extract_counters.py" "$D/runs/$NAME" "$KNAME" > "$D/runs/$NAME/counters.json" 2>/dev/null \
     && python3 -c "import json;d=json.load(open('$D/runs/$NAME/counters.json'));assert d['workgroups']>0" 2>/dev/null; then
    break
  fi
  if [ "$attempt" -eq 3 ]; then
    echo "run $NAME: plugin logs incomplete/contaminated after 3 attempts; aborting" >&2
    exit 1
  fi
  echo "run $NAME: plugin logs contaminated by a concurrent run (attempt $attempt), re-dispatching" >&2
  if ! QUAL=$QUAL PRESET=gfx1151 HARNESS=$QUAL/guest/harness-gfx1151 \
       bash "$LB/run_bridge.sh" "$WD" "$WD/spec.json" "$TIMEOUT" \
       > "$D/runs/$NAME.raw.log" 2>&1; then
    echo "run_bridge failed (see runs/$NAME.raw.log)" >&2
    cat "$D/runs/$NAME.raw.log" >&2
    exit 1
  fi
done
mkdir -p "$D/work/sha"
python3 - "$WD" "$D/work/sha/$NAME.sha" <<'PY'
import hashlib, json, os, sys
wd, out = sys.argv[1], sys.argv[2]
spec = json.load(open(os.path.join(wd, "spec.json")))
lines = []
for a in spec["args"]:
    if a.get("role") != "output":
        continue
    p = os.path.join(wd, a["file"])
    lines.append("%s %d %s" % (a["file"], os.path.getsize(p),
                               hashlib.sha256(open(p, "rb").read()).hexdigest()))
open(out, "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
PY
python3 -c "import json;print(json.dumps(json.load(open('$D/runs/$NAME/counters.json'))))"
