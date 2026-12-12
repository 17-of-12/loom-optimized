#!/usr/bin/env python3
"""L1 byte-identity gate for the 1-page SWA LDS staging (base vs variant1p), plus
the emulator counters of the same two legs.

Ported from `tools/c2/swa-lds-staging-20261211/run_l1.py` (the 8-page lane) with
three changes, nothing else:
  * ARMS   : variant -> variant1p_swa.hsaco (the 4,608 B build)
  * seeds  : shape_key `swa1p-<shape>` (the parent used `l3-<shape>`; inputs must be
             identical between the two arms of THIS pair, not across lanes)
  * records: each leg also feeds records/emulator-{mix,ticks}.json through
             extract_emulator.py, so no emulator number is hand-summed (AGENTS.md §1)

Shapes (tokens=1, spans=1, swa_off=0, grid [1,8,64] = this program's %cS, block [96,1,1]):
  near:  info pos=10   -> n_keys=11,  s_eff=2,  chunk=6  (partial pages 6+5, dead sp 2..63)
  deep:  info pos=1023 -> n_keys=1024, s_eff=64, chunk=16 (all 64 sp live, 2 one-slot pages)

Usage:
  run_l1.py                 # both shapes
  run_l1.py --only near     # one shape
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import hashlib

D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(D))
import extract_emulator as ee  # noqa: E402

BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge"
QUAL = "/home/austinsr/rocjitsu-venus"
sys.path.insert(0, BRIDGE)
import gen_swa_inputs as g  # noqa: E402  (data-generation functions, imported verbatim)

SHAPES = {
    "near": {"pos": 10, "note": "pos=10: n_keys=11, s_eff=2, chunk=6 -> partial pages 6+5; sp 2..63 dead (early scf.return)"},
    "deep": {"pos": 1023, "note": "pos=1023: n_keys=1024, s_eff=64, chunk=16 -> all 64 sp live, 2 full 1-slot pages per sp"},
}
ARMS = {
    "base": "base_swa.hsaco",
    "variant": "variant1p_swa.hsaco",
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
    p = None
    for attempt in range(2):  # exit 75 is the bridge's retryable lock denial
        p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout + 120)
        if p.returncode != 75:
            break
        print(f"  bridge exit 75 (lock denial) attempt {attempt + 1}, retrying", file=sys.stderr)
    tail = (p.stderr or p.stdout).strip().splitlines()[-3:]
    return p.returncode, tail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=list(SHAPES), action="append",
                    help="shape(s) to run (default: all)")
    args, extra = ap.parse_known_args()
    only = args.only or extra or list(SHAPES)
    os.makedirs(os.path.join(D, "records"), exist_ok=True)
    mix_file = os.path.join(D, "records", "emulator-mix.json")
    ticks_file = os.path.join(D, "records", "emulator-ticks.json")
    mix_all = json.load(open(mix_file)) if os.path.exists(mix_file) else {}
    ticks_all = json.load(open(ticks_file)) if os.path.exists(ticks_file) else {}

    results = {}
    for shape in only:
        pos = SHAPES[shape]["pos"]
        shape_key = f"swa1p-{shape}"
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
                ex = ee.extract(os.path.join(workdir, "plugin-out"))
                mix_all[f"{shape}/{arm}"] = ex["mix"]
                ticks_all[f"{shape}/{arm}"] = ex["ticks"]
            legs[arm] = {"exit": code, "tail": tail, "outputs": out,
                         "input_info_sha256": info_sha,
                         "hsaco_sha256": sha256(os.path.join(D, ARMS[arm])),
                         "workdir": workdir}
            print(f"[{shape}/{arm}] exit {code} {tail}")
        b, v = legs["base"], legs["variant"]
        identical = (b["exit"] == 0 and v["exit"] == 0
                     and all(b["outputs"][n]["sha256"] == v["outputs"][n]["sha256"]
                             for n in ("pm", "pl", "po")))
        results[shape] = {
            "record": f"swa-lds-staging 1-page L1 {shape}",
            "shape": SHAPES[shape]["note"],
            "grid": [1, 8, 64], "block": [96, 1, 1], "tokens": 1,
            "base_hsaco_sha256": b["hsaco_sha256"],
            "variant_hsaco_sha256": v["hsaco_sha256"],
            "legs": legs,
            "pm_pl_po_byte_identical": identical,
        }
        with open(os.path.join(D, "records", f"l1-{shape}.json"), "w") as fh:
            json.dump(results[shape], fh, indent=2)
        print(f"[{shape}] pm/pl/po byte-identical: {identical}")

    with open(mix_file, "w") as fh:
        json.dump(mix_all, fh, indent=2, sort_keys=True)
    with open(ticks_file, "w") as fh:
        json.dump(ticks_all, fh, indent=2, sort_keys=True)
    sys.exit(0 if all(r["pm_pl_po_byte_identical"] for r in results.values()) else 1)


if __name__ == "__main__":
    main()
