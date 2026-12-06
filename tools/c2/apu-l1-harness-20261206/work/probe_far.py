#!/usr/bin/env python3
"""probe_far.py -- experiment probe for the far_end == 128 diagnosis (REPORT2 task).

Runs the far kernel on mutated fixtures and reads back far_end / far_m / far_l / out
statistics. Each experiment answers one question:

  E0 baseline            reproduce the reported all-128 far_end
  E1 init_aa             far_end init 0xAA instead of 0xFF -> which entries did the
                         kernel actually write (unwritten keep 0xAAAAAAAA)
  E2 listed_one          tiles[0] = 1 -> only tile 0 listed; do entries 16..127 change?
  E3 pos_2048            every info pos = 2048 -> F = 1024 everywhere; is far_end 1024?
  E4 pos_stride2         pos = 1152 + 2*t (non-contiguous tiles) -> cont_prev false,
                         owner pattern changes; does far_end follow F per tile?

Usage: ./probe_far.py E0,E1,... [--out runs/probe] [--timeout 600]
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_inputs as gi  # noqa: E402

PRESET = "gfx1151"
HDIR = os.path.join(HERE, "compile1151_small")


def stats(a):
    a = np.asarray(a)
    if a.dtype == np.int32:
        u = np.unique(a)
        return {"uniq": u[:12].tolist(), "n_uniq": int(u.size),
                "first16": a[:16].tolist(), "last16": a[-16:].tolist()}
    return {"nan": int(np.isnan(a).sum()), "n": int(a.size),
            "first4": a[:4].tolist()}


def run(tag, mutate, init_override=None, timeout=600, out=None):
    sh = gi.shape_table()
    arrays = mutate(gi.make_arrays(sh))
    out = out or os.path.join(HERE, "runs", "probe")
    os.makedirs(out, exist_ok=True)
    hs = gi.find_hsaco(HDIR, "far")
    if init_override is not None:
        # patch the spec's far_end init by regenerating the spec after write_run
        d, spec = gi.write_run(sh, "far", PRESET, hs, out, arrays, suffix=tag)
        for a in spec["args"]:
            if a["type"] == "buffer" and a["name"] == "far_end":
                a["init"] = init_override
        json.dump(spec, open(os.path.join(d, "spec.json"), "w"), indent=2)
    else:
        d, spec = gi.write_run(sh, "far", PRESET, hs, out, arrays, suffix=tag)
    rc, txt = gi.run_one(d, os.path.join(d, "spec.json"), PRESET, timeout,
                         log=os.path.join(d, "run.log"))
    res = {"tag": tag, "rc": rc, "rundir": d,
           "run": [l for l in txt.strip().split("\n") if l][-1] if txt else ""}
    if rc == 0:
        for name in ("far_end", "far_m", "far_l", "out"):
            p = os.path.join(d, "%s.raw" % name)
            if not os.path.exists(p):
                continue
            dt = np.int32 if name == "far_end" else np.float32
            res[name] = stats(np.fromfile(p, dtype=dt))
    return res


def m_none(a):
    return a


def m_listed_one(a):
    a["tiles"] = a["tiles"].copy()
    a["tiles"][0] = 1
    return a


def m_pos_2048(a):
    a["info"] = a["info"].copy()
    a["info"][:, 1] = 2048 + np.arange(a["info"].shape[0])
    return a


def m_pos_stride2(a):
    a["info"] = a["info"].copy()
    a["info"][:, 1] = 1152 + 2 * np.arange(a["info"].shape[0])
    return a


EXPERIMENTS = {
    "E0": (m_none, None),
    "E1": (m_none, 0xAA),
    "E2": (m_listed_one, None),
    "E3": (m_pos_2048, None),
    "E4": (m_pos_stride2, None),
}


def main():
    which = (sys.argv[1] if len(sys.argv) > 1 else ",".join(EXPERIMENTS)).split(",")
    results = []
    for tag in [w.strip().upper() for w in which]:
        mutate, init = EXPERIMENTS[tag]
        r = run(tag, mutate, init_override=init)
        results.append(r)
        print(json.dumps(r, indent=1)[:1500])
    path = os.path.join(HERE, "runs", "probe", "probe_results.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(results, f, indent=2)
        f.write("\n")
    print("probe results: %s" % path)


if __name__ == "__main__":
    main()