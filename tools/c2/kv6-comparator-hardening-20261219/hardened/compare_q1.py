#!/usr/bin/env python3
"""Comparator for the kv6 q1 (R8) L1 reader differential.

HARDENED copy of kv6-reader-q1-20261219/compare_q1.py
(sha256 9f43c5372f5f756423dee1ea890050426397611673be1c9bbd4e5a6e4f17db05)
for campaign kv6-comparator-hardening-20261219. The audit (kv6-l1-audit-
20261219, REPORT.md §4) found this comparator NaN-blind: `over = delta > tol`
scores a NaN/Inf delta or oracle reference as within tolerance (NaN > tol is
False); the live NaN probe in records/sanity.json returned rc=0 PASS. Fix:
fail-closed on non-finite kernel value, oracle value or delta (pattern:
kv6-reader-direct-20261219/compare_direct.py). Tolerances are UNCHANGED and
remain the pre-registered q1-family set below; nothing is relaxed.

VERBATIM copy of the int8-q1 comparator
tools/c2/kvint8-apu-port-20261217/work/l1-reader/compare_q1.py
(sha256 ae5e3bd3ffc455eceed22e81bee233fa347846d6df47cc37347b3fabb4d2d063);
tolerances pre-registered there for the q1 span family (f32 accumulation +
exp2f<afn> class) are carried over UNCHANGED -- the kv6 kernel's score
pipeline is structurally identical (kernel_body_q1.gir). Not relaxed.

Checks, fail-closed:
  1. no 0x5A5A5A5A sentinel bytes remain in pm/pl/po (every split is written:
     active -> computed, inactive -> (-3.40282347e38, 0, 0));
  2. inactive splits (sp >= s_eff or pg0 == pg1) hold exactly
     (pm, pl, po) = (f32(-3.40282347e38), 0, 0);
  3. active splits match the f64 oracle within pre-registered tolerances:
       pm: abs 1e-3 ;  pl: 1e-2 + 1e-3*|orc| ;  po: 1e-2 + 1e-3*|orc|
     (f32 accumulation + exp2f<afn> approximation class; the smallest genuine
      bug signal -- one wrong f16 scale cell -- moves pl/po by >= 1e-2, and a
      wrong scale-addressing term moves po by O(1)+);
  4. with --sens W page pos kh blk --base <dir>: every cell that differs from
     the base run lies inside the predicted mask (splits covering the page x
     heads kh*3..kh*3+2); pl/po diffs must be non-empty inside the mask; for
     --sens V, pm/pl must be bit-identical to base (V does not enter scores).

Usage: compare_q1.py <rundir> [--sens K|V|F --page P --pos T --kh H --blk B --base <dir>] [--json out.json]
"""
import argparse
import json
import os
import sys

import numpy as np

NEG = np.float32(-3.40282347e+38)
SENT = b"\x5a\x5a\x5a\x5a"
START = 1040
TOL = {"pm": 1e-3, "pl_rel": 1e-3, "pl_abs": 1e-2, "po_rel": 1e-3, "po_abs": 1e-2}


def geometry(sp):
    nk = START + 1
    s_eff = min(64, (nk + 7) // 8)
    n_pages = START // 16 + 1
    pg_chunk = (n_pages + s_eff - 1) // s_eff
    pg0 = min(sp * pg_chunk, n_pages)
    pg1 = min(pg0 + pg_chunk, n_pages)
    return sp < s_eff and pg0 < pg1, pg0, pg1


def load(d):
    pm = np.fromfile(os.path.join(d, "pm.raw"), dtype="<f4").reshape(1, 24, 64)
    pl = np.fromfile(os.path.join(d, "pl.raw"), dtype="<f4").reshape(1, 24, 64)
    po = np.fromfile(os.path.join(d, "po.raw"), dtype="<f4").reshape(1, 24, 64, 16, 8)
    return pm, pl, po


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--sens", choices=["K", "V", "F"], default=None)
    ap.add_argument("--page", type=int)
    ap.add_argument("--pos", type=int)
    ap.add_argument("--kh", type=int)
    ap.add_argument("--blk", type=int)
    ap.add_argument("--base", default=None)
    ap.add_argument("--json", default=None)
    ap.add_argument("--start", type=int, default=1040)
    a = ap.parse_args()
    global START
    START = a.start
    d = a.rundir
    rep = {"rundir": os.path.abspath(d), "sens": a.sens}

    pm, pl, po = load(d)
    # 1. sentinel residue
    sentinel_ok = True
    for name, arr in (("pm", pm), ("pl", pl), ("po", po)):
        raw = open(os.path.join(d, f"{name}.raw"), "rb").read()
        if SENT in raw:
            sentinel_ok = False
            rep[f"sentinel_{name}"] = "0x5a5a5a5a bytes present"
    rep["sentinel_ok"] = sentinel_ok

    # 2. inactive splits exactly (-3.40282347e38, 0, 0)
    active = [sp for sp in range(64) if geometry(sp)[0]]
    inactive = [sp for sp in range(64) if not geometry(sp)[0]]
    ok_inactive = True
    for sp in inactive:
        if not (np.all(pm[0, :, sp] == np.float32(NEG))
                and np.all(pl[0, :, sp] == 0)
                and np.all(po[0, :, sp] == 0)):
            ok_inactive = False
            rep[f"inactive_bad_sp{sp}"] = True
    rep["inactive_exact"] = ok_inactive
    rep["n_active"] = len(active)

    # 3. oracle comparison on active splits
    exp = np.load(os.path.join(d, "expected.npz"))
    res = {}
    all_over = 0
    n_nonfinite_all = 0
    for name, kern, o in (("pm", pm[0][:, active], exp["pm"][0][:, active]),
                          ("pl", pl[0][:, active], exp["pl"][0][:, active]),
                          ("po", po[0][:, active].reshape(24, -1), exp["po"][0][:, active].reshape(24, -1))):
        kd = kern.astype(np.float64)
        od = o.astype(np.float64)
        delta = np.abs(kd - od)
        tol = (TOL[f"{name}_abs"] + TOL[f"{name}_rel"] * np.abs(od)) if name != "pm" else np.full_like(delta, TOL["pm"])
        # HARDENED: a non-finite kernel value, oracle value or delta is a
        # FAILURE, never a silent pass (NaN > tol is False).
        nonfinite = ~np.isfinite(delta) | ~np.isfinite(kd) | ~np.isfinite(od)
        over = nonfinite | (delta > tol)
        fin = ~nonfinite
        res[name] = {"n": int(delta.size),
                     "max_abs_delta": float(delta[fin].max()) if fin.any() else None,
                     "n_over": int(over.sum()),
                     "n_nonfinite": int(nonfinite.sum()),
                     "first_over": [[int(i), int(j), float(delta[i, j]), float(tol[i, j])]
                                    for i, j in zip(*np.where(over))][:5]}
        all_over += int(over.sum())
        n_nonfinite_all += int(nonfinite.sum())
    rep["oracle_cmp"] = res
    rep["nonfinite_cells"] = n_nonfinite_all
    rep["oracle_verdict"] = "PASS" if (all_over == 0 and sentinel_ok and ok_inactive) else "FAIL"

    # 4. sensitivity diff vs base
    if a.sens:
        assert a.base and a.page is not None and a.kh is not None
        bpm, bpl, bpo = load(a.base)
        splits = [sp for sp in range(64) if geometry(sp)[0] and geometry(sp)[1] <= a.page < geometry(sp)[2]]
        heads = [a.kh * 3 + w for w in range(3)]
        mask = {(h, s) for h in heads for s in splits}
        dpm = bpm[0] != pm[0]                      # (24, 64)
        dpl = bpl[0] != pl[0]                      # (24, 64)
        dpo = (np.abs(bpo[0].astype(np.float64) - po[0].astype(np.float64)) > 0).any(axis=(2, 3))  # (24, 64)
        cells = {}
        for nm, dd in (("pm", dpm), ("pl", dpl), ("po", dpo)):
            got = sorted({(int(h), int(s)) for h in range(24) for s in range(64) if dd[h, s]})
            unexpected = [c for c in got if c not in mask]
            cells[nm] = {"changed": got, "unexpected": unexpected}
        no_unexpected = not any(cells[n]["unexpected"] for n in cells)
        if a.sens == "V":
            # V enters only the weighted sum: po must change, pm/pl must be bit-identical
            sens_ok = no_unexpected and cells["po"]["changed"] \
                and not cells["pm"]["changed"] and not cells["pl"]["changed"]
        else:
            # K changes a score: pl and po must change (pm optional argmax move)
            sens_ok = no_unexpected and cells["pl"]["changed"] and cells["po"]["changed"]
        rep["sens"] = {"mask": sorted(mask), **cells, "ok": bool(sens_ok)}
        if rep["oracle_verdict"] != "PASS" or not sens_ok:
            rep["oracle_verdict"] = "FAIL"

    rep["PASS"] = rep["oracle_verdict"] == "PASS"
    if a.json:
        with open(a.json, "w") as f:
            json.dump(rep, f, indent=1)
    print(json.dumps(rep, indent=1))
    return 0 if rep["PASS"] else 1


if __name__ == "__main__":
    sys.exit(main())
