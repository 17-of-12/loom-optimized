#!/usr/bin/env python3
"""Run one W1 fixture arm under the gfx1151 rocjitsu bridge.

Builds the bridge spec from the fixture spec.json (hsaco copied in as
kernel.hsaco), runs run_bridge.sh with PRESET=gfx1151 and the gfx1151
harness, and reports rc. The arena arg is role "rw": staged from
arena_in.raw, copied back to arena_out.raw (ring reads are real).
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
QUAL = "/home/austinsr/rocjitsu-venus"
RUN = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
HSACO = os.path.join(HERE, "g_ink_sconv1_dyn_kv_prep_store.int8.gfx1151.hsaco")


def main(arm, timeout=600):
    d = os.path.join(HERE, "fixtures", arm)
    fs = json.load(open(os.path.join(d, "spec.json")))
    shutil.copyfile(HSACO, os.path.join(d, "kernel.hsaco"))
    args = []
    for a in fs["args"]:
        if a["type"] == "index":
            args.append({"type": "index", "value": a["value"]})
        elif a["role"] == "rw":
            args.append({"type": "buffer", "role": "rw", "file": a["file"],
                         "file_out": a["file_out"]})
        else:
            fn = os.path.basename(a["file"])
            args.append({"type": "buffer", "role": "input", "file": fn,
                         "size_bytes": os.path.getsize(os.path.join(d, fn))})
    spec = {"hsaco": "kernel.hsaco", "kernel": fs["kernel"], "grid": fs["grid"],
            "block": fs["block"], "args": args}
    bp = os.path.join(d, "bridge-spec.json")
    json.dump(spec, open(bp, "w"), indent=1)
    env = dict(os.environ, QUAL=QUAL, PRESET="gfx1151",
               HARNESS=QUAL + "/guest/harness-gfx1151")
    r = subprocess.run(["bash", RUN, d, bp, str(timeout)], env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, timeout=timeout + 120)
    print("rc", r.returncode)
    print(r.stdout[-3000:])
    return r.returncode


if __name__ == "__main__":
    sys.exit(0 if main(sys.argv[1] if len(sys.argv) > 1 else "run0_fresh_t0") == 0
             else 1)
