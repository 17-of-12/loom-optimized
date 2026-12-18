#!/usr/bin/env python3
"""Comparator for the deep-q1-far FAR fixture (q1, scale-out arm).

Same checks and same pre-registered tolerances as
kvint8-apu-port-20261217/work/l1-reader/compare_q1.py, with the geometry
parameterized (this fixture: start=8191, 512 pages, all 64 splits active):
  1. no 0x5A5A5A5A sentinel bytes remain in pm/pl/po;
  2. (no inactive splits in this shape — the check is asserted vacuous);
  3. active splits match the f64 oracle within:
       pm: abs 1e-3 ;  pl: 1e-2 + 1e-3*|orc| ;  po: 1e-2 + 1e-3*|orc|.
Usage: compare_far.py <rundir> [--json out.json]
"""
import argparse
import json
import os

import numpy as np

NEG = np.float32(-3.40282347e+38)
SENT = b"\x5a\x5a\x5a\x5a"
TOL = {"pm": 1e-3, "pl_rel": 1e-3, "pl_abs": 1e-2, "po_rel": 1e-3, "po_abs": 1e-2}


def geometry(start):
    nk = start + 1
    s_eff = min(64, (nk + 7) // 8)
    n_pages = start // 16 + 1
    pg_chunk = (n_pages + s_eff - 1) // s_eff
    per = []
    for sp in range(64):
        pg0 = min(sp * pg_chunk, n_pages)
        pg1 = min(pg0 + pg_chunk, n_pages)
        per.append((sp < s_eff and pg0 < pg1, pg0, pg1))
    return s_eff, n_pages, per


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    d = a.rundir
    spec = json.load(open(os.path.join(d, "spec.json")))
    start = spec["_meta"]["start"]
    s_eff, n_pages, per = geometry(start)
    pm = np.fromfile(os.path.join(d, "pm.raw"), dtype="<f4").reshape(1, 24, 64)
    pl = np.fromfile(os.path.join(d, "pl.raw"), dtype="<f4").reshape(1, 24, 64)
    po = np.fromfile(os.path.join(d, "po.raw"), dtype="<f4").reshape(1, 24, 64, 16, 8)
    exp = np.load(os.path.join(d, "expected.npz"))

    out = {"rundir": d, "start": start, "s_eff": s_eff, "n_pages": n_pages}
    ok = True
    # 1. sentinel
    for name, arr in (("pm", pm), ("pl", pl), ("po", po)):
        raw = open(os.path.join(d, name + ".raw"), "rb").read()
        n_sent = raw.count(SENT)
        out[f"{name}_sentinel_words"] = n_sent
        out[f"{name}_sentinel_ok"] = n_sent == 0
        ok = ok and n_sent == 0
        out[f"{name}_all_finite"] = bool(np.all(np.isfinite(arr)))
        ok = ok and out[f"{name}_all_finite"]
    # 2. inactive splits (vacuous here, asserted)
    inactive = [sp for sp in range(64) if not per[sp][0]]
    out["inactive_splits"] = inactive
    if inactive:
        for sp in inactive:
            e = (np.all(pm[0, :, sp] == NEG) and np.all(pl[0, :, sp] == 0)
                 and np.all(po[0, :, sp] == 0))
            ok = ok and e
        out["inactive_exact"] = True
    else:
        out["inactive_exact"] = "vacuous (all 64 splits active)"
    # 3. oracle deltas
    deltas = {}
    n_over = {}
    for name, got, orc, atol, rtol in (
            ("pm", pm, exp["pm"], TOL["pm"], 0.0),
            ("pl", pl, exp["pl"], TOL["pl_abs"], TOL["pl_rel"]),
            ("po", po, exp["po"], TOL["po_abs"], TOL["po_rel"])):
        diff = np.abs(got.astype(np.float64) - orc.astype(np.float64))
        limit = atol + rtol * np.abs(orc.astype(np.float64))
        over = int(np.sum(diff > limit))
        deltas[name] = float(np.max(diff))
        n_over[name] = over
        ok = ok and over == 0
    out["oracle_max_abs_delta"] = deltas
    out["oracle_n_over"] = n_over
    out["verdict"] = "PASS" if ok else "FAIL"
    print(json.dumps(out, indent=1))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(out, f, indent=1, sort_keys=True)
            f.write("\n")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()