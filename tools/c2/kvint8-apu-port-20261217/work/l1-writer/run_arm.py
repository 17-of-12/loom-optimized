#!/usr/bin/env python3
"""Build the bridge spec from the fixture spec, copy the hsaco, run one arm."""
import json, os, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
QUAL = "/home/austinsr/rocjitsu-venus"
RUN = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
def main(arm, timeout=900):
    d = os.path.join(HERE, "fixtures", arm)
    fs = json.load(open(os.path.join(d, "spec.json")))
    shutil.copyfile(fs["hsaco"], os.path.join(d, "kernel.hsaco"))
    args = []
    for a in fs["args"]:
        if a["kind"] == "index":
            args.append({"type": "index", "value": a["value"]})
        elif a["role"] == "arena":
            args.append({"type": "buffer", "role": "output", "file": "arena.out.raw",
                         "size_bytes": fs["arena_bytes"], "init": fs["poison"]})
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
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                       timeout=timeout + 60)
    print("rc", r.returncode); print(r.stdout[-2000:])
    return r.returncode
if __name__ == "__main__":
    sys.exit(0 if main(sys.argv[1] if len(sys.argv) > 1 else "A") == 0 else 1)
