#!/usr/bin/env python3
"""Deterministic inputs + bridge specs for combine + mix2_norm at t in {1,4}.

Shape: spans = t, each span length 1 (one token per span), start32 = 100000+s
(never 0 -> non-fresh arena-read path; never == fork64 -> reader=writer=0).
Seed 20261210+t.
"""
import json, os, random, struct, sys

D = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H = "combine_norm-gfx1151.hsaco"

def f32(n, lo=-1.0, hi=1.0, rng=None):
    return struct.pack(f"<{n}f", *[(rng or random).uniform(lo, hi) for _ in range(n)])

def gen(t, rng):
    w = os.path.join(D, "work", "runs", f"t{t}")
    os.makedirs(w, exist_ok=True)
    CH = 2304
    # ---- combine ----
    meta = struct.pack("<4i", t, 0, 0, 0)
    for s in range(t):
        meta += struct.pack("<9i", 1, 100000 + s, 0, s, s, 0, 0, 0, 0)  # len,start,_,row,first,_,flags=0
    info = struct.pack(f"<{4*t}i", *([0, 0, 1, 0] * t))  # [2]=1 live (per-token 4-i32 record)
    origins = b"".join(struct.pack("<5q", 0, 0, 0, 0x7FFFFFFF, 0) for _ in range(t))
    arena = f32(81920 // 4, rng=rng)
    ys = f32(t * 8 * CH, rng=rng)
    wts = f32(t * 8, rng=rng)
    weight = f32(CH * 4, rng=rng)
    res_in = f32(t * CH, rng=rng)
    for n, b in (("meta", meta), ("info", info), ("origins", origins), ("arena", arena),
                 ("ys", ys), ("wts", wts), ("weight", weight), ("res_in", res_in)):
        open(os.path.join(w, f"cb-{n}.raw"), "wb").write(b)
    spec_cb = {"hsaco": H, "kernel": "g_ink_moe_combine_sconv_span_add_c2304",
               "grid": [t, 9, 1], "block": [256, 1, 1],
               "args": [
                   {"type": "index", "value": t},
                   {"type": "index", "value": t},
                   {"type": "index", "value": 0},
                   {"type": "index", "value": 52224},
                   {"type": "buffer", "role": "input", "file": "cb-meta.raw"},
                   {"type": "buffer", "role": "input", "file": "cb-info.raw"},
                   {"type": "buffer", "role": "input", "file": "cb-origins.raw"},
                   {"type": "buffer", "role": "rw", "file": "cb-arena.raw", "size_bytes": 81920, "file_out": "cb-arena.out.raw"},
                   {"type": "buffer", "role": "input", "file": "cb-ys.raw"},
                   {"type": "buffer", "role": "input", "file": "cb-wts.raw"},
                   {"type": "buffer", "role": "input", "file": "cb-weight.raw"},
                   {"type": "buffer", "role": "input", "file": "cb-res_in.raw"},
                   {"type": "buffer", "role": "output", "file": "cb-out.raw", "size_bytes": t * CH * 4},
               ]}
    json.dump(spec_cb, open(os.path.join(w, "cb.spec.json"), "w"), indent=1)
    # ---- mix2_norm_q8f ----
    H4 = 576
    blocks = f32(8 * t * H4 * 4, rng=rng)
    cur = f32(t * H4 * 4, rng=rng)
    query = f32(H4 * 4, rng=rng)
    nw = f32(H4 * 4, rng=rng)
    for n, b in (("blocks", blocks), ("cur", cur), ("query", query), ("nw", nw), ("info2", info)):
        open(os.path.join(w, f"mx-{n}.raw"), "wb").write(b)
    spec_mx = {"hsaco": H, "kernel": "g_ink_mix2_norm_q8f",
               "grid": [t, 1, 1], "block": [256, 1, 1],
               "args": [
                   {"type": "index", "value": t},
                   {"type": "index", "value": 0},
                   {"type": "buffer", "role": "input", "file": "mx-blocks.raw"},
                   {"type": "buffer", "role": "input", "file": "mx-cur.raw"},
                   {"type": "buffer", "role": "input", "file": "mx-query.raw"},
                   {"type": "buffer", "role": "input", "file": "mx-nw.raw"},
                   {"type": "buffer", "role": "input", "file": "mx-info2.raw"},
                   {"type": "buffer", "role": "output", "file": "mx-out.raw", "size_bytes": t * H4 * 4 * 4},
                   {"type": "buffer", "role": "output", "file": "mx-outq.raw", "size_bytes": t * (72 * 8 * 4 + 72 * 2 * 4)},
               ]}
    json.dump(spec_mx, open(os.path.join(w, "mx.spec.json"), "w"), indent=1)
    print(f"t={t}: wrote specs + inputs to work/runs/t{t}")

for t in (1, 4):
    gen(t, random.Random(20261210 + t))
