#!/usr/bin/env bash
# run.sh — one emulator dispatch for this campaign, the way the ggu-instr lane did it.
#
#   work/run.sh <hsaco> <workdir> <run_name>
#
# Three things this has to get right, each of which cost a wasted run:
#   1. PRESET=gfx1151 + HARNESS=$GUEST/harness-gfx1151. The Loom 0.3.0
#      --target=amdgpu:gfx1151 code objects only load under the gfx1151
#      harness; with the default gfx1201 harness the emulator answers
#      "error=hsaco_load_failed no kernel image is available for execution
#      on the device" (rc=5) for a perfectly good hsaco.
#   2. Output-role buffers must exist at their declared size before the run
#      (materialised below with the spec's 0x5A init fill).
#   3. $GUEST/plugin-out is wiped and rewritten by every run, so runs are
#      strictly serial; logs are copied out to runs/<name>/ immediately.
set -euo pipefail

CAM=/home/austinsr/wt/spanl1/tools/c2/apu-spanl1-attr-20261209
QUAL=/home/austinsr/rocjitsu-venus
LB=/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge

HSACO=${1:?hsaco}
WD=${2:?workdir}
NAME=${3:?run name}
TIMEOUT=${4:-1800}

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
     > "$CAM/runs/$NAME.raw.log" 2>&1; then
  echo "run_bridge failed (see runs/$NAME.raw.log)" >&2
  cat "$CAM/runs/$NAME.raw.log" >&2
  exit 1
fi

KNAME=$(python3 -c "import json,sys;print(json.load(open('$WD/spec.json'))['kernel'])")
rm -rf "$CAM/runs/$NAME"
mkdir -p "$CAM/runs/$NAME"
cp "$QUAL/guest/plugin-out"/*.log "$CAM/runs/$NAME"/
cp "$WD/.run-stdout" "$CAM/runs/$NAME/bridge.out" 2>/dev/null || true
python3 "$LB/extract_counters.py" "$CAM/runs/$NAME" "$KNAME" > "$CAM/runs/$NAME/counters.json"
mkdir -p "$CAM/work/sha"
python3 - "$WD" "$CAM/work/sha/$NAME.sha" <<'PY'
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
python3 -c "import json;print(json.dumps(json.load(open('$CAM/runs/$NAME/counters.json'))))"
