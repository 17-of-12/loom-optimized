#!/usr/bin/env python3
"""probe_fallback.py -- run the program's OWN tile-list generator on the fixture info.

The harness hand-authors `tiles` (word 0 = count, then each tile's start token). This
probe compiles `@g_attention_fallback_list` out of the same arm_f_small.llm, feeds it
the fixture's `info`, and compares what the program's generator writes against the
hand-authored list -- so "the reduced program authors this tile list" is a measurement,
not an assumption (REPORT2 task 1).

Usage: python3 probe_fallback.py [--out runs/probe/fallback]
"""
import json
import os
import shutil
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_inputs as gi  # noqa: E402

PRESET = "gfx1151"
HSACO = os.path.join(HERE, "runs", "controls", "fb_list")


def main():
    out = os.path.join(HERE, "runs", "probe", "fallback")
    os.makedirs(out, exist_ok=True)
    sh = gi.shape_table()
    arrays = gi.make_arrays(sh)
    t = sh["tokens"]

    # stage: info = the fixture's info; tiles/list/count poisoned so an unwritten
    # entry cannot pass as a match
    d = os.path.join(out, "gfx1151", "fb_list")
    os.makedirs(d, exist_ok=True)
    hs = os.path.join(d, os.path.basename(HSACO))
    if os.path.abspath(hs) != os.path.abspath(HSACO):
        shutil.copy2(HSACO, hs)
    spec = {
        "hsaco": os.path.basename(hs), "kernel": "g_attention_fallback_list",
        "grid": [1, 1, 1], "block": [256, 1, 1],
        "args": [
            {"type": "index", "value": t},
            {"type": "buffer", "name": "info", "role": "input",
             "file": "info.raw", "size_bytes": t * 4 * 4, "dtype": "i32"},
            {"type": "buffer", "name": "tiles", "role": "output",
             "file": "tiles.raw", "size_bytes": t * 4, "dtype": "i32",
             "init": 255},
            {"type": "buffer", "name": "list", "role": "output",
             "file": "list.raw", "size_bytes": t * 4, "dtype": "i32",
             "init": 255},
            {"type": "buffer", "name": "count", "role": "output",
             "file": "count.raw", "size_bytes": 4, "dtype": "i32", "init": 255},
        ],
        "_meta": {"preset": PRESET, "kind": "fb_list_probe",
                  "hsaco_sha256": gi.sha256_file(HSACO),
                  "program": sh["program"], "program_sha256": sh["program_sha256"]},
    }
    with open(os.path.join(d, "spec.json"), "w") as f:
        json.dump(spec, f, indent=2)
        f.write("\n")
    arrays["info"].tofile(os.path.join(d, "info.raw"))

    rc, txt = gi.run_one(d, os.path.join(d, "spec.json"), PRESET, 300,
                         log=os.path.join(d, "run.log"))
    res = {"rc": rc, "last": [l for l in txt.strip().split("\n") if l][-1] if txt else ""}
    if rc == 0:
        tiles = np.fromfile(os.path.join(d, "tiles.raw"), dtype=np.int32)
        lst = np.fromfile(os.path.join(d, "list.raw"), dtype=np.int32)
        cnt = np.fromfile(os.path.join(d, "count.raw"), dtype=np.int32)
        authored = arrays["tiles"]
        res["tiles_authored"] = authored[:1 + int(authored[0])].tolist()
        res["tiles_program"] = tiles[:1 + int(tiles[0])].tolist()
        res["tiles_match"] = bool(np.array_equal(
            tiles[:1 + int(authored[0])], authored[:1 + int(authored[0])]))
        res["tiles_poison_left"] = int((tiles == np.int32(-1)).sum())  # 0xFF memset
        res["list_first8"] = lst[:8].tolist()
        res["count_first4"] = cnt[:4].tolist()
        res["tiles_sha256"] = gi.sha256_file(os.path.join(d, "tiles.raw"))
    with open(os.path.join(out, "fallback_probe.json"), "w") as f:
        json.dump(res, f, indent=2)
        f.write("\n")
    print(json.dumps(res, indent=2))
    return 0 if rc == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
