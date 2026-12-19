#!/usr/bin/env python3
"""Comparator: kv6 g_ink_attn_direct emulator output vs the f64 oracle.

Pre-registered tolerance, carried over UNCHANGED from the int8 R1 reader
differential (kvint8-apu-port-20261217/work/l1-reader/compare_l1.py) and the
6-bit split arm (kv6-reader-l1-20261219/compare_l1.py). The direct kernel writes
one final attention output (the value the split arm calls `po`), so the `po`
row applies and nothing is re-derived:

  out : |delta| <= 1e-3 * max(1, |ref|) + 1e-5

Poison gate: every (token, head, lane, j) cell of a live token must have been
written (no 0x5a5a5a5a left). There is no split sentinel in this kernel - it
writes the full 24x32x4 grid per live token, and zeros on the live=0 path.

Exit 0 iff the comparison PASSes.
"""
import argparse
import json
import os
import sys

import numpy as np

SENT32 = np.uint32(0x5A5A5A5A)


def f32(a):
    return a.view(np.float32).astype(np.float64)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--expected-dir", default=None,
                    help="dir holding expected.npz (default: rundir; negative controls pass their own)")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    d = os.path.abspath(a.rundir)
    edir = os.path.abspath(a.expected_dir) if a.expected_dir else d
    man = json.load(open(os.path.join(d, "manifest.json")))
    TOKENS = man["params"]["tokens"]
    res = {"rundir": d, "expected_dir": edir, "tokens": TOKENS,
           "layer": man["params"]["layer"]}

    exp = np.load(os.path.join(edir, "expected.npz"))
    live = [int(x) for x in exp["live"]]
    pos = [int(x) for x in exp["pos"]]
    eout = exp["out"]                                    # f32 [T,24,32,4]

    g = np.fromfile(os.path.join(d, "out.raw"), dtype="<u4").reshape(TOKENS, 24, 32, 4)

    # ---- poison gate -----------------------------------------------------
    poison = 0
    for t in range(TOKENS):
        if live[t]:
            poison += int(np.sum(g[t] == SENT32))
    res["poison_cells"] = poison
    res["live"] = live
    res["pos"] = pos
    res["n_cells_per_token"] = 24 * 32 * 4

    # ---- tolerance comparison (live tokens) -------------------------------
    per_tok, n_over_all, first_over = [], 0, []
    for t in range(TOKENS):
        if not live[t]:
            continue
        got = f32(g[t]).reshape(24, 128)
        # (the poison sentinel is a huge finite value, so it cannot hide a NaN)
        ref = eout[t].astype(np.float64).reshape(24, 128)
        delta = np.abs(got - ref)
        bound = 1e-3 * np.maximum(1.0, np.abs(ref)) + 1e-5
        # a non-finite delta or reference is a FAILURE, never a silent pass:
        # NaN > bound is False, so a bare `delta > bound` would score a NaN
        # reference as within tolerance (this bit the neg_oracle_scb control).
        nonfinite = ~np.isfinite(delta) | ~np.isfinite(ref) | ~np.isfinite(got)
        bad = nonfinite | (delta > bound)
        n_over = int(bad.sum())
        n_over_all += n_over
        n_nonfinite = int(nonfinite.sum())
        per_tok.append({"tok": t, "n": int(ref.size), "n_over": n_over,
                        "n_nonfinite": n_nonfinite,
                        "max_abs_delta": float(delta[~nonfinite].max()) if (~nonfinite).any() else None,
                        "max_ref_abs": float(np.abs(ref).max())})
        for h, e in np.argwhere(bad)[:6].tolist():
            if len(first_over) < 12:
                first_over.append({"tok": t, "hd": int(h), "elem": int(e),
                                   "lane": int(e // 4), "j": int(e % 4),
                                   "got": float(got[h, e]), "ref": float(ref[h, e]),
                                   "bound": float(bound[h, e])})
    res["per_token"] = per_tok
    res["n_over_total"] = n_over_all
    res["first_over"] = first_over

    ok = poison == 0 and n_over_all == 0
    res["oracle_verdict"] = "PASS" if ok else "FAIL"
    res["PASS"] = ok
    print(json.dumps(res, indent=1))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res, f, indent=1)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()