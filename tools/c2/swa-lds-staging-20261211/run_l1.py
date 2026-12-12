#!/usr/bin/env python3
"""L1 byte-identity gate: base vs LDS-staged `g_ink_attn_split_swa` through the
rocjitsu-venus emulator bridge (gfx1151 preset), identical inputs per shape.

Shapes (tokens=1, spans=1, swa_off=0, grid [1,8,64] = this program's %cS, block [96,1,1]):
  near:  info pos=10   -> n_keys=11,  s_eff=2,  chunk=6  (partial pages 6+5, dead sp 2..63)
  deep:  info pos=1023 -> n_keys=1024, s_eff=64, chunk=16 (all 64 sp live, full 8-depth pages)

Output buffers are sized to the CURRENT program's views (sp extent 64, not the
256 of the historical gen_swa_inputs): pm/pl = 24*64 f32, po = 24*64*32*4 f32,
init fill 0x5A so untouched (dead-workgroup) regions are deterministic.

Usage:
  run_l1.py                 # run all 4 bridge legs + write records
  run_l1.py --only near     # one shape
"""
import json
import os
import shutil
import subprocess
import sys
import hashlib

D = os.path.dirname(os.path.abspath(__file__))
BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge"
QUAL = "/home/austinsr/rocjitsu-venus"
sys.path.insert(0, BRIDGE)
import gen_swa_inputs as g  # noqa: E402  (data-generation functions, imported verbatim)

SHAPES = {
    "near": {"pos": 10, "note": "pos=10: n_keys=11, s_eff=2, chunk=6 -> partial pages 6+5; sp 2..63 dead (early scf.return)"},
    "deep": {"pos": 1023, "note": "pos=1023: n_keys=1024, s_eff=64, chunk=16 -> all 64 sp live, 2 full 8-depth pages per sp"},
}
ARMS = {
    "base": "base_swa.hsaco",
    "variant": "variant_swa.hsaco",
}
OUTPUTS = {  # current-program view extents (sp extent 64)
    "pm": 24 * 64,            # [1]x24x64xf32
    "pl": 24 * 64,            # [1]x24x64xf32
    "po": 24 * 64 * 32 * 4,   # [1]x24x64x32x4xf32
}


def sha256(p):
    with open(p, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def gen_shape(workdir, shape_key, pos):
    os.makedirs(workdir, exist_ok=True)
    t = 1
    sz = {"q_in": t * 24 * 32 * 4, "r_in": t * 24 * 16, "rel_bias": 1024 * 16,
          "arena": 2 * 1040 * 8 * 32 * 4}
    files = []
    files.append(g.write(workdir, "metadata.raw", g.metadata(1, 1)))
    files.append(g.write(workdir, "info.raw", __import__("struct").pack("<4i", 0, pos, 1, 0)))
    files.append(g.write(workdir, "origins.raw", g.origins(1)))
    for name, kind in [("q_in", "f32"), ("r_in", "f32"), ("rel_bias", "f32"), ("arena", "f16")]:
        n_bytes = sz[name] * (4 if kind == "f32" else 2)
        files.append(g.write(workdir, name + ".raw",
                             g.make_buffer(g.seed_for(shape_key, name), n_bytes, kind)))
    argspec = [{"type": "index", "value": t}, {"type": "index", "value": 1},
               {"type": "index", "value": 0}]
    order = ["metadata", "info", "origins", "q_in", "r_in", "rel_bias", "arena",
             "pm", "pl", "po"]
    for name in order:
        a = {"type": "buffer", "role": "output" if name in OUTPUTS else "input",
             "file": name + ".raw"}
        if name in OUTPUTS:
            a["size_bytes"] = OUTPUTS[name] * 4
            a["init"] = 0x5A
        argspec.append(a)
    spec = {"hsaco": "<set per arm>", "kernel": "g_ink_attn_split_swa",
            "grid": [1, 8, 64], "block": [96, 1, 1], "args": argspec}
    return files, spec, files[1]["sha256"]


def run_bridge(workdir, spec_path, timeout=900):
    env = dict(os.environ, QUAL=QUAL, PRESET="gfx1151")
    cmd = ["bash", os.path.join(BRIDGE, "run_bridge.sh"), workdir, spec_path, str(timeout)]
    last = None
    for attempt in range(2):  # exit 75 is the bridge's retryable lock denial
        p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout + 120)
        last = p
        if p.returncode != 75:
            break
        print(f"  bridge exit 75 (lock denial) attempt {attempt + 1}, retrying", file=sys.stderr)
    tail = (p.stderr or p.stdout).strip().splitlines()[-3:]
    return p.returncode, tail


def main():
    only = [a for a in sys.argv[1:] if a in SHAPES] or list(SHAPES)
    results = {}
    for shape in only:
        pos = SHAPES[shape]["pos"]
        shape_key = f"l3-{shape}"
        legs = {}
        for arm, hsaco in ARMS.items():
            workdir = os.path.join(D, "l1", shape, arm)
            os.makedirs(workdir, exist_ok=True)
            files, spec, info_sha = gen_shape(workdir, shape_key, pos)
            spec["hsaco"] = "kernel.hsaco"
            shutil.copyfile(os.path.join(D, ARMS[arm]), os.path.join(workdir, "kernel.hsaco"))
            spec_path = os.path.join(workdir, "spec.json")
            with open(spec_path, "w") as fh:
                json.dump(spec, fh, indent=2)
            code, tail = run_bridge(workdir, spec_path)
            out = {}
            if code == 0:
                for name in ("pm", "pl", "po"):
                    out[name] = {"sha256": sha256(os.path.join(workdir, name + ".raw"))}
            legs[arm] = {"exit": code, "tail": tail, "outputs": out,
                         "input_info_sha256": info_sha,
                         "workdir": workdir}
            print(f"[{shape}/{arm}] exit {code} {tail}")
        b, v = legs["base"], legs["variant"]
        identical = (b["exit"] == 0 and v["exit"] == 0
                     and all(b["outputs"][n]["sha256"] == v["outputs"][n]["sha256"]
                             for n in ("pm", "pl", "po")))
        results[shape] = {
            "record": f"swa-lds-staging L1 {shape}",
            "shape": SHAPES[shape]["note"],
            "grid": [1, 8, 64], "block": [96, 1, 1], "tokens": 1,
            "base_hsaco_sha256": sha256(os.path.join(D, "base_swa.hsaco")),
            "variant_hsaco_sha256": sha256(os.path.join(D, "variant_swa.hsaco")),
            "legs": legs,
            "pm_pl_po_byte_identical": identical,
        }
        os.makedirs(os.path.join(D, "records"), exist_ok=True)
        with open(os.path.join(D, "records", f"l1-{shape}.json"), "w") as fh:
            json.dump(results[shape], fh, indent=2)
        print(f"[{shape}] pm/pl/po byte-identical: {identical}")
    sys.exit(0 if all(r["pm_pl_po_byte_identical"] for r in results.values()) else 1)


if __name__ == "__main__":
    main()
