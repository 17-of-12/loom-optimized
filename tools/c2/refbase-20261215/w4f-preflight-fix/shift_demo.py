#!/usr/bin/env python3
"""shift_demo.py - show what the *shifted* ids did when a tensor of that id actually appeared.

`spans.json` happens to contain only ids 0, 8, 30 and 40, so the id-2-onward shift in the old table
was latent for that evidence: the spans still matched. It is not latent in general - a Q4_0 tensor is
id 2, and the old table sized id 2 as BF16 (1 elem / 2 B). This script sizes a few synthetic records
with both tables and prints the two answers.

usage: shift_demo.py --before PATH --after PATH
"""
import argparse
import importlib.util
import os

CASES = [                                   # (name, dtype id, dims, correct span, why)
    ("q4_0.weight", 2, [2304, 2304], 2985984,
     "Q4_0 is 18 B per 32; old table had id 2 = BF16, 2 B/elem"),
    ("q5_0.weight", 6, [2304, 2304], 3649536,
     "Q5_0 is 22 B per 32; old table had id 6 = Q5_1, 24 B/32"),
    ("q8_0.weight", 8, [2304, 2304], 5640192,
     "Q8_0 is 34 B per 32; old spelling (64,68) sizes identically but is not q8_0"),
    ("bf16.weight", 30, [2304, 24], 110592, "absent from the old table -> unknown"),
    ("nvfp4.weight", 40, [1152, 2304, 128], 191102976, "absent from the old table -> unknown"),
]


def load(path):
    spec = importlib.util.spec_from_file_location("m_" + os.path.basename(path).replace(".", "_"),
                                                  path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def size(table, dtype, dims):
    if dtype not in table:
        return None
    elems, block = table[dtype]
    n = 1
    for d in dims:
        n *= d
    return (n + elems - 1) // elems * block if elems > 1 else n * block


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    a = ap.parse_args()
    bt, at = load(a.before).GGUF_TYPE_BYTES, load(a.after).GGUF_TYPE_BYTES
    print("%-14s %3s  %-22s %-12s %-12s %s" % ("tensor", "id", "dims", "before", "after", "verdict"))
    bad = 0
    for name, did, dims, want, why in CASES:
        b, f = size(bt, did, dims), size(at, did, dims)
        ok = (f == want)
        bad += 0 if ok else 1
        print("%-14s %3d  %-22s %-12s %-12s %s  [%s]" % (
            name, did, "x".join(str(d) for d in dims),
            "unknown" if b is None else b, "unknown" if f is None else f,
            "ok" if ok else "WRONG", why))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())