#!/usr/bin/env python3
"""Deterministic q1 (g_ink_attn_split_span_q1) fixtures: R rows x CTX context.

Kernel signature (from the deployed program c8ab834b):
    launch(tokens, spans, blocks, pool, layer,
           metadata, origins, q_in, r_in, rel_bias, arena, pm, pl, po)

Layouts (verified against the kernel body, /tmp/q1body.txt of this campaign):
  metadata : [4xi32 header (count, eos, 0, 0)] ++ spans x [9xi32] packets
             packet = (length, start, 0, row, first, 0, flags, top_k, 0);
             the q1 body reads [0]=length, [1]=start, [3]=row, [4]=first and
             exits (kernel.return, no work) when span >= count or length != 1.
  origins  : rows x [5xi64] records (record[4] = byte offset of that row's
             page map in the same buffer) ++ rows x blocks x i32 maps.
             map[b] = pool index of the row's b-th 16-position page.
  q_in     : [tokens]x24x16x8xf32   (token index = packet `first`)
  r_in     : [tokens]x24x16xf32
  rel_bias : 1024x16xf32 (NEAR table; indexed [dist 0..1022, lane col 0..15])
  arena    : 2 planes (layer 0): K at [0, pool*1024), V at [pool*1024, 2*pool*1024);
             page b of a row sits at pool-index map[b], byte offset idx*1024, 16 KiB.
  pm/pl    : [tokens]x24x64xf32 out (init fill)
  po       : [tokens]x24x64x16x8xf32 out (init fill)

Per row: CTX=1024 stored keys (in-row positions 0..1023) + the query token at
in-row position 1024. n_pages = 1024/16+1 = 65, s_eff = 64,
pg_chunk = (65+64-1)/64 = 2: splits 0..31 take 2 pages, split 32 takes 1,
splits 33..63 take none. Row r's pool footprint is [r*1040, r*1040+1040)
(65 pages x 16 + 8 padding). Pool = ROWS*1040, blocks = ROWS*65.

Two launch shapes per row count:
  active : grid x = ROWS        (only the WGs that do work)
  prod   : grid x = 96*ROWS     (the live production grid; spans beyond count
             are zero-length packets -> kernel.return, the 95 dormant WGs
             per row that the 2026-12-12 trace shows at 384x8x64 for 4 rows)
"""
import json
import os
import struct
import sys

MASK64 = (1 << 64) - 1
CTX = 1024
PAGES_PER_ROW = CTX // 16 + 1          # 65
POOL_PER_ROW = 1040                    # 65 pages * 16 + 8
INIT = 0x5A


def splitmix64(state):
    state = (state + 0x9E3779B97F4A7C15) & MASK64
    z = state
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
    return state, (z ^ (z >> 31))


def f32_bytes(n, lo, hi, seed):
    out = bytearray(n * 4)
    st = seed
    i = 0
    while i < n:
        st, z = splitmix64(st)
        v = lo + (hi - lo) * ((z >> 40) & 0xFFFFFF) / 16777216.0
        struct.pack_into("<f", out, i * 4, v)
        i += 1
    return bytes(out)


def e4m3_bytes(n, seed):
    out = bytearray(n)
    st = seed
    for i in range(n):
        st, z = splitmix64(st)
        out[i] = (z % 125) | (((z >> 61) & 1) << 7)   # 0x7E/0x7F never, like the real arena
    return bytes(out)


def build(rows, active, workdir):
    spans_total = rows if active else 96 * rows
    grid_x = rows if active else 96 * rows
    pool = rows * POOL_PER_ROW
    blocks = pool // 16                      # rows * 65

    # metadata
    meta = struct.pack("<4i", rows, 0, 0, 0)
    for i in range(spans_total):
        if i < rows:
            meta += struct.pack("<9i", 1, CTX, 0, i, i, 0, 0, 0, 0)
        else:
            meta += struct.pack("<9i", *([0] * 9))

    # origins: records then per-row maps
    map_off = rows * 40
    recs = bytearray()
    for r in range(rows):
        recs += struct.pack("<5Q", 0, 0, 0, 0, map_off + r * blocks * 4)
    maps = []
    for r in range(rows):
        for b in range(blocks):
            # map value = physical page id in [0, blocks); page p sits at
            # plane offset p*16384 (kernel: %pg_off = %phys * 16384)
            maps.append(r * (POOL_PER_ROW // 16) + min(b, PAGES_PER_ROW - 1))
    origins = bytes(recs) + struct.pack("<%di" % (rows * blocks), *maps)

    nq = rows * 24 * 16 * 8
    q_in = f32_bytes(nq, -0.9, 0.9, 0x5A17C0DE + rows)
    r_in = f32_bytes(rows * 24 * 16, -0.9, 0.9, 0x71C2A3B4 + rows)
    rel_bias = f32_bytes(1024 * 16, -2.0, 2.0, 0x0D0C0FF1 + rows)
    arena = e4m3_bytes(pool * 2048, 0xE4B500 + rows)

    args = [
        {"type": "index", "value": rows},          # tokens
        {"type": "index", "value": spans_total},   # spans
        {"type": "index", "value": blocks},        # blocks
        {"type": "index", "value": pool},          # pool
        {"type": "index", "value": 0},             # layer
        {"type": "buffer", "role": "input", "file": "metadata.raw"},
        {"type": "buffer", "role": "input", "file": "origins.raw"},
        {"type": "buffer", "role": "input", "file": "q_in.raw"},
        {"type": "buffer", "role": "input", "file": "r_in.raw"},
        {"type": "buffer", "role": "input", "file": "rel_bias.raw"},
        {"type": "buffer", "role": "input", "file": "arena.raw"},
        {"type": "buffer", "role": "output", "file": "pm.raw",
         "size_bytes": rows * 24 * 64 * 4, "init": INIT},
        {"type": "buffer", "role": "output", "file": "pl.raw",
         "size_bytes": rows * 24 * 64 * 4, "init": INIT},
        {"type": "buffer", "role": "output", "file": "po.raw",
         "size_bytes": rows * 24 * 64 * 16 * 8 * 4, "init": INIT},
    ]
    spec = {"hsaco": "kernel.hsaco", "kernel": "g_ink_attn_split_span_q1",
            "grid": [grid_x, 8, 64], "block": [96, 1, 1], "args": args}

    os.makedirs(workdir, exist_ok=True)
    for name, data in [("metadata.raw", meta), ("origins.raw", origins),
                       ("q_in.raw", q_in), ("r_in.raw", r_in),
                       ("rel_bias.raw", rel_bias), ("arena.raw", arena)]:
        with open(os.path.join(workdir, name), "wb") as f:
            f.write(data)
    with open(os.path.join(workdir, "spec.json"), "w") as f:
        json.dump(spec, f, indent=2)
    sizes = {n: len(d) for n, d in
             [("metadata.raw", meta), ("origins.raw", origins), ("q_in.raw", q_in),
              ("r_in.raw", r_in), ("rel_bias.raw", rel_bias), ("arena.raw", arena)]}
    print("rows=%d active=%s grid=%d x 8 x 64 pool=%d blocks=%d %s"
          % (rows, active, grid_x, pool, blocks, sizes))


if __name__ == "__main__":
    base = sys.argv[1]
    for rows in (4, 8):
        for active in (True, False):
            build(rows, active, os.path.join(base, "rows%d-%s" % (rows, "active" if active else "prod")))
