#!/usr/bin/env python3
"""compare.py -- gate a span-arm run's kernel outputs against the oracle.

Usage: compare.py <rundir>              (e.g. runs/span_r1)

Tolerances are the pre-registered ones from the int8 R1 round
(tools/c2/kvint8-apu-port-20261217/work/l1-reader/compare_l1.py), carried over
unchanged -- not relaxed for this campaign:

    pm  |d - ref| <= 1e-3 + 1e-4 * |ref|
    pl  |d - ref| <= 1e-3 * max(1, |ref|)
    po  |d - ref| <= 1e-3 * max(1, |ref|) + 1e-5

Gate (stricter than the l1 campaign's sentinel scheme, because the span kernel
writes every (token, head, split) cell exactly once -- there is no untouched
region to excuse):
  1. each output buffer's size matches what spec.json declares;
  2. the oracle expectation covers the same shape, and no kernel cell is NaN;
  3. unwritten-cell signature (the 0x5a5a5a5a init pattern the harness memsets)
     is counted per cell: an arm with any such cell did not write what it
     should have, and cells that merely *contain* a 0x5a byte are not counted;
  4. active cells (keys accumulated) must fall inside the tolerance;
  5. inactive cells must be bit-exact: the kernel's own %neg_inf / 0.0 / 0.0
     constants, delta exactly 0.

Exit 0 iff PASS. Writes <rundir>/compare.json, prints a summary.
"""
import hashlib
import json
import os
import struct
import sys

import numpy as np

POISON_BYTE = 0x5A
SHAPE = {"pm": ("tokens", 24, 64), "pl": ("tokens", 24, 64),
         "po": ("tokens", 24, 64, 32, 4)}


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tol_array(name, ref):
    ref = np.asarray(ref, dtype=np.float64)
    if name == "pm":
        return 1e-3 + 1e-4 * np.abs(ref)
    if name == "pl":
        return 1e-3 * np.maximum(1.0, np.abs(ref))
    return 1e-3 * np.maximum(1.0, np.abs(ref)) + 1e-5


def poison_cells(raw):
    """Count of 4-byte cells still holding the harness init byte (0x5a) -- the
    signature of a cell the kernel never wrote. Cells that merely contain a
    0x5a byte in one position are not counted."""
    b = np.frombuffer(raw, dtype=np.uint8)
    if b.size % 4:
        raise SystemExit("output buffer is not a whole number of f32 cells")
    return int((b.reshape(-1, 4) == 0x5A).all(axis=1).sum())


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    rundir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "runs", "span_r1")
    spec = json.load(open(os.path.join(rundir, "spec.json")))
    exp = np.load(os.path.join(rundir, "expected.npz"))
    oracle = json.load(open(os.path.join(rundir, "oracle.json")))

    raws = {name: open(os.path.join(rundir, f"{name}.raw"), "rb").read()
            for name in ("pm", "pl", "po")}
    arrays = {"pm": exp["pm"], "pl": exp["pl"], "po": exp["po"]}
    sizes, fail = {}, False
    for name, arr in arrays.items():
        want = next(a["size_bytes"] for a in spec["args"] if a.get("file") == f"{name}.raw")
        got = raws[name]
        if len(got) != want:
            raise SystemExit(f"{name}.raw is {len(got)} B, spec declares {want} B")
        if len(got) != arr.nbytes:
            raise SystemExit(f"{name}.raw is {len(got)} B, oracle needs {arr.nbytes} B")
        sizes[name] = list(arr.shape)

    detail, poison = {}, {}
    for name, ref in arrays.items():
        got = np.frombuffer(raws[name], dtype="<f4").reshape(ref.shape)
        fail |= bool(np.isnan(got).any())
        poison[name] = poison_cells(raws[name])
        d = np.abs(got.astype(np.float64) - ref.astype(np.float64))
        act2d = exp["active"]
        if name == "po":
            a4 = np.broadcast_to(act2d[:, :, :, None, None], ref.shape)
            sel = {"active": a4, "inactive": ~a4}
        else:
            sel = {"active": act2d, "inactive": ~act2d}
        detail[name] = {"all": {"n": int(d.size), "max_abs_delta": float(d.max())}}
        for kind, mask in sel.items():
            dsel = d[mask]
            if dsel.size == 0:
                detail[name][kind] = {"n": 0, "n_over": 0, "max_abs_delta": 0.0}
                continue
            if kind == "inactive":
                bad = int((dsel != 0.0).sum())          # bit-exact required
            else:
                bad = int((dsel > tol_array(name, ref[mask])).sum())
            detail[name][kind] = {"n": int(dsel.size), "n_over": bad,
                                  "max_abs_delta": float(dsel.max())}
            fail |= bad > 0
        detail[name]["all"]["n_over"] = sum(detail[name][k]["n_over"]
                                            for k in ("active", "inactive"))

    out = {
        "arm": oracle["arm"], "kernel": oracle["kernel"],
        "verdict": "FAIL" if fail else "PASS",
        "tolerances": {"pm": "1e-3 + 1e-4*|ref|", "pl": "1e-3*max(1,|ref|)",
                       "po": "1e-3*max(1,|ref|) + 1e-5",
                       "provenance": "pre-registered in kvint8-apu-port-20261217 R1, "
                                     "carried over unchanged (not relaxed)"},
        "output_sizes": sizes,
        "nan_cells": {n: int(np.isnan(np.frombuffer(raws[n], "<f4")).sum())
                      for n in ("pm", "pl", "po")},
        "unwritten_cells_poison": poison,
        "oracle_cells": oracle["cells_expected"],
        "detail": detail,
        "inputs": {k: sha(os.path.join(rundir, k))
                   for k in ("spec.json", "expected.npz", "pm.raw", "pl.raw", "po.raw")},
    }
    with open(os.path.join(rundir, "compare.json"), "w") as f:
        json.dump(out, f, indent=1)
    print(f"verdict: {out['verdict']}  ({oracle['arm']} / {oracle['kernel']})")
    for name in ("pm", "pl", "po"):
        row = detail[name]
        print(f"  {name}: {row['all']['n']} cells, {row['all']['n_over']} over "
              f"tolerance, max|d| {row['all']['max_abs_delta']:.3e} "
              f"(active {row['active']['n_over']}/{row['active']['n']} "
              f"{row['active']['max_abs_delta']:.3e}, "
              f"inactive {row['inactive']['n_over']}/{row['inactive']['n']} "
              f"{row['inactive']['max_abs_delta']:.3e})")
    print(f"  nan_cells {out['nan_cells']}  unwritten(0x5a5a5a5a) cells {poison}")
    sys.exit(0 if not fail else 1)


if __name__ == "__main__":
    main()
