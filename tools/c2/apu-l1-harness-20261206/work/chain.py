#!/usr/bin/env python3
"""chain.py -- the reduced-shape far chain in pipeline order: far_zero -> far -> ts2.

REPORT2's fix for the reported failure. The rev-1 harness ran each kernel standalone
over the same staged fixture, so ts2 consumed the NaN poison that stands in for
"unwritten buffer": far_end = -1 (poison) made has_far_init true, ts2 loaded the NaN
far_m/far_l/att, and its `out` came back all-NaN. In the real program the three
kernels share one scratch arena inside a single llm_advance command: far_zero zeroes
far_end, far publishes far_end/far_m/far_l/out, ts2 consumes them. This script
reproduces that dataflow across three bridge runs:

  1. far_zero  (far_end role "output", memset 255)          -> far_end = 0
  2. far       (far_end role patched "output"->"rw", staged
                 from far_zero's writeback)                 -> out/far_m/far_l/far_end
  3. ts2       (far_end/out/far_m/far_l staged from far's
                 writeback files before the run)            -> out (role "rw")

Each run is scored by oracle.check against the rev-2 reference (far_reference for
far, att_reference with the fixture's real positions for ts2). Usage:

    python3 chain.py [--out runs/chain] [--preset gfx1151] [--timeout 600]
"""
import argparse
import json
import os
import shutil
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_inputs as gi   # noqa: E402
import oracle as orcl     # noqa: E402

PRESET_DEFAULT = "gfx1151"


def patch_spec(rundir, name, role, drop_init=True, stage_from=None):
    """Rewrite one buffer arg's role in rundir/spec.json and (optionally) restage."""
    p = os.path.join(rundir, "spec.json")
    spec = json.load(open(p))
    for a in spec["args"]:
        if a["type"] == "buffer" and a["name"] == name:
            a["role"] = role
            if drop_init:
                a.pop("init", None)
            break
    else:
        gi.die("chain: no buffer arg %r in %s" % (name, rundir))
    with open(p, "w") as f:
        json.dump(spec, f, indent=2)
        f.write("\n")
    if stage_from is not None:
        shutil.copy2(stage_from, os.path.join(rundir, "%s.raw" % name))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "runs", "chain"))
    ap.add_argument("--preset", default=PRESET_DEFAULT)
    ap.add_argument("--hsaco-dir", default=os.path.join(HERE, "compile1151_small"))
    ap.add_argument("--timeout", type=int, default=600)
    a = ap.parse_args()

    sh = gi.shape_table()
    arrays = gi.make_arrays(sh)
    runs = {}
    rc_all = 0

    # 1. far_zero
    hs = gi.find_hsaco(a.hsaco_dir, "far_zero")
    d, _ = gi.write_run(sh, "far_zero", a.preset, hs, a.out, arrays)
    rc, txt = gi.run_one(d, os.path.join(d, "spec.json"), a.preset, a.timeout,
                         log=os.path.join(d, "run.log"))
    runs["far_zero"] = {"rundir": d, "rc": rc,
                        "last": [l for l in txt.strip().split("\n") if l][-1] if txt else ""}
    rc_all |= rc

    # 2. far -- far_end staged from far_zero's writeback (role rw, no memset)
    hs = gi.find_hsaco(a.hsaco_dir, "far")
    d, _ = gi.write_run(sh, "far", a.preset, hs, a.out, arrays)
    patch_spec(d, "far_end", "rw", stage_from=os.path.join(runs["far_zero"]["rundir"],
                                                           "far_end.raw"))
    rc, txt = gi.run_one(d, os.path.join(d, "spec.json"), a.preset, a.timeout,
                         log=os.path.join(d, "run.log"))
    runs["far"] = {"rundir": d, "rc": rc,
                   "last": [l for l in txt.strip().split("\n") if l][-1] if txt else ""}
    rc_all |= rc

    # 3. ts2 -- every far-published input staged from far's writeback
    hs = gi.find_hsaco(a.hsaco_dir, "ts2")
    d, _ = gi.write_run(sh, "ts2", a.preset, hs, a.out, arrays)
    for name in ("far_end", "out", "far_m", "far_l"):
        patch_spec(d, name, "input" if name != "out" else "rw",
                   stage_from=os.path.join(runs["far"]["rundir"], "%s.raw" % name))
    rc, txt = gi.run_one(d, os.path.join(d, "spec.json"), a.preset, a.timeout,
                         log=os.path.join(d, "run.log"))
    runs["ts2"] = {"rundir": d, "rc": rc,
                   "last": [l for l in txt.strip().split("\n") if l][-1] if txt else ""}
    rc_all |= rc

    # score every stage
    for kind in ("far_zero", "far", "ts2"):
        rows = orcl.check(runs[kind]["rundir"], kind, chained=True)
        runs[kind]["oracle"] = rows
        runs[kind]["oracle_rows"] = [
            {k: r.get(k) for k in ("buffer", "max_abs", "mean_abs", "max_rel",
                                   "n_exact", "n", "n_over_1e-3", "n_over_1e-2",
                                   "n_expected_nan", "n_got_nan_where_expected_number",
                                   "n_got_number_where_expected_nan", "sha256")}
            for r in rows]

    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "chain_results.json"), "w") as f:
        json.dump(runs, f, indent=2)
        f.write("\n")
    print(json.dumps({k: {"rc": v["rc"], "last": v["last"],
                          "oracle": v["oracle_rows"]} for k, v in runs.items()},
                     indent=2))
    return 0 if rc_all == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
