#!/usr/bin/env python3
"""Comparator for q2/q4 L1 reader runs: structural checks on ALL rows, exact
inactive-split check, full-row f64-oracle comparison, and row-0 cross-kernel
consistency. Fail-closed (missing files, unexpected tokens, sentinel residue,
or oracle mismatch all exit non-zero).

Adopted 2026-12-18 from work/verify-scaleout/compare_q2q4.py (investigation
7fdd3cb1-497f-4e11-905b-db80aeb83ab2): its structural + row-0 cross-kernel
checks are kept, and its placeholder rows 1..3 check ("finite") is replaced by
the real oracle comparison that work/l1-reader/oracle_q2q4.py enables.
Tolerances are the q1 arm tolerances (runs/q1/manifest.json): pm abs 1e-3;
pl/po abs 1e-2 + rel 1e-3.

Usage:
  compare_q2q4.py <q2_rundir> <q4_rundir> [--json OUT] [--q1dir PATH]
Writes <q2_rundir>/compare.json + <q4_rundir>/compare.json (q1 style) and
COMPARE-q2q4.txt next to this script.
"""
import argparse
import hashlib
import json
import os
import struct

import numpy as np

NEG = np.float32(-3.40282347e+38)
SENTINEL = np.float32(0x5A5A5A5A)
TOL = {"pm": 1e-3, "pl_abs": 1e-2, "pl_rel": 1e-3,
       "po_abs": 1e-2, "po_rel": 1e-3}
BKEYS = {2: "q2", 4: "q4"}


def sha_b(b):
    return hashlib.sha256(b).hexdigest()


def geometry(tokens, start):
    """Per-row active splits + row info, mirroring oracle_q2q4.py exactly."""
    chunk = 2 if tokens == 2 else 4
    rows_meta = {}
    for cb in range(0, tokens, chunk):
        rows = [cb + i for i in range(chunk) if cb + i < tokens]
        pos_0 = start + cb
        pos_last = max(start + rr for rr in rows)
        nk_min = pos_0 + 1
        s_eff = min(64, (nk_min + 7) // 8)
        n_pages = pos_last // 16 + 1
        pg_chunk = (n_pages + s_eff - 1) // s_eff
        for rr in rows:
            active = []
            for sp in range(64):
                pg0 = min(sp * pg_chunk, n_pages)
                pg1 = min(pg0 + pg_chunk, n_pages)
                if sp < s_eff and pg0 < pg1:
                    active.append(sp)
            rows_meta[rr] = {"pos": start + rr, "active": active,
                             "inactive": [sp for sp in range(64) if sp not in active]}
    return rows_meta


def load(d):
    spec = json.load(open(os.path.join(d, "spec.json")))
    tokens = spec["args"][0]["value"]
    m = list(struct.unpack("<13i", open(os.path.join(d, "metadata.raw"), "rb").read()))
    assert m[4] == tokens, f"{d}: metadata length {m[4]} != tokens {tokens}"
    pm = np.fromfile(os.path.join(d, "pm.raw"), dtype="<f4").reshape(tokens, 24, 64)
    pl = np.fromfile(os.path.join(d, "pl.raw"), dtype="<f4").reshape(tokens, 24, 64)
    po = np.fromfile(os.path.join(d, "po.raw"), dtype="<f4").reshape(tokens, 24, 64, 16, 8)
    return tokens, m[5], spec["_meta"]["start"], (pm, pl, po)


def structural(d, tokens, bufs, rows_meta):
    """Sentinel + finiteness on every (row, hd, sp[, dim]) of every buffer."""
    bad = []
    for name, arr in bufs:
        for rr in range(tokens):
            flat = arr[rr].astype(np.float32).reshape(-1)
            sents = np.where(flat == SENTINEL)[0]
            if sents.size:
                bad.append(f"{name}[row {rr}] sentinel 0x5a5a5a5a at {list(sents[:8])}"
                           f"{'...' if sents.size > 8 else ''}")
            nonfin = np.where(~np.isfinite(flat) & (flat != NEG))[0]
            if nonfin.size:
                bad.append(f"{name}[row {rr}] non-finite non-NEG at {list(nonfin[:8])}")
    return bad


def compare_arm(d, label):
    tokens, start, meta_start, bufs = load(d)
    assert meta_start == start, f"{d}: spec/meta start mismatch"
    pm, pl, po = bufs
    rows_meta = geometry(tokens, start)
    active_all = [rr for rr in range(tokens)]
    rep = {"run_dir": os.path.abspath(d), "tokens": tokens, "start": start}

    bad = structural(d, tokens, (("pm", pm), ("pl", pl), ("po", po)), rows_meta)
    rep["sentinel_ok"] = not bad
    rep["structural_bad"] = bad[:12]

    ok_inactive = True
    for rr in active_all:
        for sp in rows_meta[rr]["inactive"]:
            if not (np.all(pm[rr, :, sp] == NEG) and np.all(pl[rr, :, sp] == 0)
                    and np.all(po[rr, :, sp] == 0)):
                ok_inactive = False
                rep.setdefault("inactive_bad", []).append([rr, sp])
    rep["inactive_exact"] = ok_inactive
    rep["n_active_spl"] = len(rows_meta[0]["active"])

    exp_path = os.path.join(d, "expected.npz")
    if not os.path.exists(exp_path):
        raise SystemExit(f"missing {exp_path} — run oracle_q2q4.py {d} first")
    exp = np.load(exp_path)
    res, all_over = {}, 0
    for name, kern, o in (("pm", pm, exp["pm"]), ("pl", pl, exp["pl"]),
                          ("po", po, exp["po"])):
        per_row, over_any = [], 0
        for rr in range(tokens):
            delta = np.abs(kern[rr].astype(np.float64) - o[rr].astype(np.float64))
            act = rows_meta[rr]["active"]
            if name == "pm":
                dact, oact = delta[:, act], o[rr][:, act]
                tol = np.full_like(dact, TOL["pm"])
            else:
                dact, oact = delta[:, act], o[rr][:, act]
                tol = TOL[f"{name}_abs"] + TOL[f"{name}_rel"] * np.abs(oact)
            over = dact > tol
            per_row.append({"n": int(dact.size), "max_abs_delta": float(dact.max()),
                            "n_over": int(over.sum())})
            over_any += int(over.sum())
            if over.any():
                ii = list(zip(*np.where(over)))[:5]
                per_row[-1]["first_over"] = \
                    [[int(i), int(j), float(dact[i, j]), float(tol[i, j])] for i, j in ii]
        res[name] = {"n": int(sum(p["n"] for p in per_row)),
                     "max_abs_delta": float(max(p["max_abs_delta"] for p in per_row)),
                     "n_over": over_any, "per_row": per_row}
        all_over += over_any
    rep["oracle_cmp"] = res
    rep["oracle_verdict"] = "PASS" if (all_over == 0 and not bad and ok_inactive) else "FAIL"
    rep["PASS"] = rep["oracle_verdict"] == "PASS"
    with open(os.path.join(d, "compare.json"), "w") as f:
        json.dump(rep, f, indent=1)
    return rep


def cross_kernels(rep2, rep4, q2d, q4d, q1dir):
    out = {}
    pm2 = np.fromfile(os.path.join(q2d, "pm.raw"), dtype="<f4").reshape(2, 24, 64)
    pl2 = np.fromfile(os.path.join(q2d, "pl.raw"), dtype="<f4").reshape(2, 24, 64)
    po2 = np.fromfile(os.path.join(q2d, "po.raw"), dtype="<f4").reshape(2, 24, 64, 16, 8)
    pm4 = np.fromfile(os.path.join(q4d, "pm.raw"), dtype="<f4").reshape(4, 24, 64)
    pl4 = np.fromfile(os.path.join(q4d, "pl.raw"), dtype="<f4").reshape(4, 24, 64)
    po4 = np.fromfile(os.path.join(q4d, "po.raw"), dtype="<f4").reshape(4, 24, 64, 16, 8)
    bit_ok = all(np.array_equal(a[0], b[0]) for a, b in ((pm2, pm4), (pl2, pl4), (po2, po4)))
    out["q2_row0_vs_q4_row0_bit_identical"] = bit_ok
    out["q2_row0_sha"] = {"pm": sha_b(pm2[0].tobytes()), "pl": sha_b(pl2[0].tobytes()),
                          "po": sha_b(po2[0].tobytes())}
    out["q4_row0_sha"] = {"pm": sha_b(pm4[0].tobytes()), "pl": sha_b(pl4[0].tobytes()),
                          "po": sha_b(po4[0].tobytes())}
    if q1dir and os.path.exists(os.path.join(q1dir, "expected.npz")):
        e1 = np.load(os.path.join(q1dir, "expected.npz"))
        out["q2_row0_vs_q1_oracle"] = {
            n: float(np.abs(a[0].astype(np.float64) - e1[n][0].astype(np.float64)).max())
            for n, a in (("pm", pm2), ("pl", pl2), ("po", po2))}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("q2_rundir")
    ap.add_argument("q4_rundir")
    ap.add_argument("--json", default=None, help="combined report path")
    ap.add_argument("--q1dir", default=None)
    a = ap.parse_args()
    rep2 = compare_arm(a.q2_rundir, "q2")
    rep4 = compare_arm(a.q4_rundir, "q4")
    cross = cross_kernels(rep2, rep4, a.q2_rundir, a.q4_rundir, a.q1dir)
    ok = rep2["PASS"] and rep4["PASS"] and cross["q2_row0_vs_q4_row0_bit_identical"]
    combined = {"q2": rep2, "q4": rep4, "cross_kernel": cross, "PASS": bool(ok)}
    outdir = os.path.dirname(os.path.abspath(__file__))
    lines = ["q2/q4 L1 compare (l1-reader, full-row f64 oracle)",
             f"  q2: {rep2['oracle_verdict']}  pm max|d| "
             f"{rep2['oracle_cmp']['pm']['max_abs_delta']:.6e}  "
             f"pl {rep2['oracle_cmp']['pl']['max_abs_delta']:.6e}  "
             f"po {rep2['oracle_cmp']['po']['max_abs_delta']:.6e}  "
             f"(n_over {rep2['oracle_cmp']['pm']['n_over'] + rep2['oracle_cmp']['pl']['n_over'] + rep2['oracle_cmp']['po']['n_over']})",
             f"  q4: {rep4['oracle_verdict']}  pm max|d| "
             f"{rep4['oracle_cmp']['pm']['max_abs_delta']:.6e}  "
             f"pl {rep4['oracle_cmp']['pl']['max_abs_delta']:.6e}  "
             f"po {rep4['oracle_cmp']['po']['max_abs_delta']:.6e}  "
             f"(n_over {rep4['oracle_cmp']['pm']['n_over'] + rep4['oracle_cmp']['pl']['n_over'] + rep4['oracle_cmp']['po']['n_over']})",
             f"  row0 q2==q4 bit-identical: {cross['q2_row0_vs_q4_row0_bit_identical']}  "
             f"(pm sha {cross['q2_row0_sha']['pm'][:12]})",
             ""]
    for rr in range(2):
        for name in ("pm", "pl", "po"):
            p = rep2["oracle_cmp"][name]["per_row"][rr]
            lines.append(f"  q2 row{rr} {name}: max|d| {p['max_abs_delta']:.6e} "
                         f"n_over {p['n_over']}")
    for rr in range(4):
        for name in ("pm", "pl", "po"):
            p = rep4["oracle_cmp"][name]["per_row"][rr]
            lines.append(f"  q4 row{rr} {name}: max|d| {p['max_abs_delta']:.6e} "
                         f"n_over {p['n_over']}")
    lines.append(f"PASS: {ok}")
    txt = "\n".join(lines) + "\n"
    with open(os.path.join(outdir, "COMPARE-q2q4.txt"), "w") as f:
        f.write(txt)
    if a.json:
        with open(a.json, "w") as f:
            json.dump(combined, f, indent=1)
    print(txt)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
