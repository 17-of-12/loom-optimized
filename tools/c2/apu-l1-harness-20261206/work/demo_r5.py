#!/usr/bin/env python3
"""demo_r5.py -- the refusal that a content-only check cannot make.

A content-level comparison asks "are the bytes the kernel was supposed to write the
bytes we expected?" and nothing else. Take the writer at layer 7 and hand it a
layer-0-sized (2-plane) arena: every store the writer makes lands in planes 14/15,
entirely outside that arena, so the arena's expected content is its own staged
content -- a content-only check sees zero unexpected bytes and would PASS. The
bound-aware check refuses before the kernel ever runs, because the kernel's own
constants and the fixture's page map reach byte 20,971,519 of a 2,621,440-byte
arena (margin -18,350,080).

This script records both facts from the same fixture: the bounds refusal (bounds.py)
and the content-only counterfactual (the overlay's minimum offset vs the arena).
Optionally (--probe) it also runs the writer in the emulator against the too-small
arena to record what the device does with the out-of-bounds stores; the probe is
bounded by --timeout and its result is recorded, not assumed.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_inputs as gi    # noqa: E402
import oracle as orcl      # noqa: E402
import bounds as bnd       # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "runs", "chain3", "r5-demo"))
    ap.add_argument("--preset", default="gfx1151")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--probe", action="store_true",
                    help="also run the writer against the too-small arena")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    sh = gi.shape_table(gi.DEFAULT_PROGRAM, kernels=("kv_prep_store",), layer=7)
    arrays = gi.make_arrays(sh)
    overlay = orcl.writer_reference(arrays["k_in"], arrays["v_in"], arrays["info"],
                                    arrays["origins"], sh)
    pool = sh["pool"]

    # the arena we hand the writer: layer-0 sized (2 planes)
    small = 2 * pool * 1024
    results = {"small_arena_bytes": small, "layer": 7}

    # ---- the bounds refusal
    geom = bnd.kernel_geometry(sh["program"], "g_ink_kv_prep_store")
    rec = bnd.stage_bound("kv_prep_store", sh, arrays["origins"], geom)
    spec = {"kernel": "g_ink_kv_prep_store",
            "args": [{"type": "buffer", "name": "arena", "size_bytes": small}]}
    try:
        bounds_out = bnd.check_spec(spec, rec)
        results["bounds"] = bounds_out          # would be a harness bug: must refuse
        rc = 2
    except bnd.BoundsRefusal as e:
        results["bounds"] = e.as_dict()
        rc = 0
    results["bounds"]["refused_before_run"] = True

    # ---- the content-only counterfactual
    min_off = min((p * pool + s) * 1024 for (p, s) in overlay)
    max_off = max((p * pool + s) * 1024 + 1023 for (p, s) in overlay)
    results["overlay_offsets"] = {"min": min_off, "max": max_off,
                                  "n_slots": len(overlay)}
    results["content_only"] = {
        "overlay_inside_small_arena": min_off < small,
        "expected_content_diff_bytes": 0 if min_off >= small else -1,
        "verdict": "PASS (wrong)" if min_off >= small else "n/a"}

    # ---- optional emulator probe: what does the device do with OOB stores?
    if a.probe:
        d = os.path.join(a.out, "probe")
        shutil.rmtree(d, ignore_errors=True)
        dd, sp = gi.write_run(sh, "kv_prep_store", a.preset,
                              gi.find_hsaco(os.path.join(HERE, "compile1151_small"),
                                            "kv_prep_store"),
                              d, arrays, suffix="probe")
        # declare + stage the too-small arena the probe is about (the writer never
        # READS the arena, so staged zeros are the content baseline)
        with open(os.path.join(dd, "arena.raw"), "wb") as f:
            f.write(np.zeros(small, np.uint8).tobytes())
        for arg in sp["args"]:
            if arg.get("name") == "arena":
                arg["size_bytes"] = small
        with open(os.path.join(dd, "spec.json"), "w") as f:
            json.dump(sp, f, indent=2)
        try:
            rc2, txt = gi.run_one(dd, os.path.join(dd, "spec.json"), a.preset,
                                  a.timeout, log=os.path.join(dd, "run.log"))
            back = open(os.path.join(dd, "arena.raw"), "rb").read()
            results["probe"] = {
                "rc": rc2,
                "last": [l for l in txt.strip().split("\n") if l][-1] if txt else "",
                "writeback_sha256": hashlib.sha256(back).hexdigest(),
                "writeback_equals_staged_zeros": back == np.zeros(small, np.uint8).tobytes(),
            }
        except Exception as e:                      # bounded: record, never raise
            results["probe"] = {"error": repr(e)}

    with open(os.path.join(a.out, "r5_results.json"), "w") as f:
        json.dump(results, f, indent=2)
        f.write("\n")
    print(json.dumps(results, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main())
