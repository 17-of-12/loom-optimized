#!/usr/bin/env python3
"""gen_fixtures.py — host fixture + geometry reference for the split128 card window.

Pure stdlib (no numpy on the box). Deterministic: one seeded stream per tensor;
run twice into two dirs and sha-compare (the runner does this).

Writes per fixture dir (f1/f2):
  ids_i32.npy        [4096, 8]      expert id per (token, slot); expert e appears exactly
                                    counts[e] times; 8 distinct experts per token
  info_i32.npy       [4096, 4]      col 2 = 1 (live); others 0
  h16_f16.npy        [4096, 2304]   U[-1, 1]
  s_h_f32.npy        [4096, 2]      (s, 1/s), s ~ U[0.25, 4]
  mgu_i8.npy         [382205952]    128 experts x 2304 rows x 1296 B; row = 36 blocks x
                                    (32 B e2m1 code bytes || 4 B ue4m3 scale bytes);
                                    scale bytes = randbyte & 0x7E (excludes 0x7F NaN)
  gus_f32.npy        [128]          U[0.5, 1.5]
  ref_tile_info_i32.npy    [640, 2]  legacy 64-tile layout (host reference, deterministic)
  ref_tile_info128_i32.npy [640, 4]  pair geometry: (expert, rowsp, off, 0), used prefix
  ref_tile_info64s_i32.npy [128, 4]  odd-tile entries: (expert, lrows, lastoff, 0), used prefix
  ref_cnt128_i32.npy       [1]
  ref_cnt64_i32.npy        [1]
  manifest.json      sizes, shas, seeds, counts, algorithm notes
"""
import argparse
import json
import os
import random
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C   # noqa: E402
import npy           # noqa: E402

SEED_BASE = 20261205
ROW_BYTES = 1296
EXPERT_BYTES = 2985984  # 2304 * 1296
WG_TOTAL = C.WG_BYTES   # 128 * EXPERT_BYTES


def build_ids(counts, seed):
    """Token-major ids [T][K]: expert e exactly counts[e] times, K distinct per token.

    Greedy pick-by-largest-remaining (max count 641 << T=4096 tokens, so the
    distinctness constraint is never binding). Deterministic."""
    r = random.Random(seed)
    remaining = list(counts)
    # heap of (-remaining, expert) for largest-first
    import heapq
    heap = [(-remaining[e], e) for e in range(C.E) if remaining[e] > 0]
    heapq.heapify(heap)
    ids = []
    for t in range(C.T):
        pickset = set()
        stash = []
        while len(pickset) < C.K:
            neg, e = heapq.heappop(heap)
            if e in pickset:
                stash.append((neg, e))  # already picked this token: hold, keep popping
                continue
            pickset.add(e)
            ids.append(e)
            remaining[e] -= 1
            if remaining[e] > 0:
                heapq.heappush(heap, (neg + 1, e))  # -remaining increased by 1
        for item in stash:
            heapq.heappush(heap, item)
    got = [0] * C.E
    for e in ids:
        got[e] += 1
    if got != counts:
        raise SystemExit("ids do not realize the fixture counts")
    return ids


def build_geometry(counts):
    """Host reference, the exact deterministic algorithm of g_moe_bucket /
    g_moe_bucket_pair128 (see PLAN.md window section):
      tiles32_e = ceil(count_e / 64); base_e = exclusive scan of tiles32 over e.
      tile_info[tile] = (expert, rows), unused tiles (-1, 0).
      pairs_e = tiles32_e // 2; pbase = exclusive scan of pairs.
      tile_info128[pv] = (expert, min(128, count - 128p), base*64 + 128p, 0).
      odd_e = tiles32_e % 2; obase = exclusive scan of odd.
      tile_info64s[oi] = (expert, count - (tiles-1)*64, (tiles-1)*64, 0).
      cnt128 = sum(pairs_e); cnt64 = sum(odd_e).
    Unused slots (>= totals) are left 0 (the harness fills the device buffers with
    0; the kernels do not write unused slots, so the graded comparison covers the
    used prefixes only)."""
    tiles32 = [(c + 63) // 64 for c in counts]
    base = []
    acc = 0
    for e in range(C.E):
        base.append(acc)
        acc += tiles32[e]
    total = acc
    tile_info = [[-1, 0]] * C.MAX_TILES
    for e in range(C.E):
        c = counts[e]
        for j in range(tiles32[e]):
            tile = base[e] + j
            tile_info[tile] = [e, min(64, c - 64 * j)]
    pairs = [t // 2 for t in tiles32]
    pbase = []
    acc = 0
    for e in range(C.E):
        pbase.append(acc)
        acc += pairs[e]
    cnt128 = acc
    ti128 = [[0, 0, 0, 0]] * C.MAX_TILES
    for e in range(C.E):
        c = counts[e]
        for p in range(pairs[e]):
            pv = pbase[e] + p
            ti128[pv] = [e, min(128, c - 128 * p), base[e] * 64 + 128 * p, 0]
    odd = [t % 2 for t in tiles32]
    obase = []
    acc = 0
    for e in range(C.E):
        obase.append(acc)
        acc += odd[e]
    cnt64 = acc
    ti64s = [[0, 0, 0, 0]] * C.E
    for e in range(C.E):
        if odd[e]:
            oi = obase[e]
            t = tiles32[e]
            # kernel: lastoff = (base + tiles - 1) * 64 (global rowmap origin of the
            # odd tile); lrows = counts[e] - lastoff (negative — the kernels never
            # read field 1; row validity comes from the rowmap -1 padding)
            lastoff = (base[e] + t - 1) * 64
            ti64s[oi] = [e, counts[e] - lastoff, lastoff, 0]
    return (tile_info, ti128, ti64s, cnt128, cnt64, total)


def f32_bytes(vals):
    return struct.pack("<%df" % len(vals), *vals)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="output dir for one fixture (f1 or f2)")
    ap.add_argument("--counts", required=True, help="work/fixture_fN_counts.json")
    args = ap.parse_args()

    doc = json.load(open(args.counts))
    counts = doc["counts"]
    assert len(counts) == C.E and sum(counts) == C.TA, "counts doc drift"

    d = args.dir
    os.makedirs(d, exist_ok=True)

    # ---- ids + info -------------------------------------------------------
    ids = build_ids(counts, SEED_BASE)
    ids_b = struct.pack("<%di" % C.TA, *ids)
    info_b = bytearray(C.T * 4 * 4)
    for t in range(C.T):
        struct.pack_into("<i", info_b, t * 16 + 8, 1)  # col 2 = live
    npy.write_npy(os.path.join(d, "ids_i32.npy"), ids_b, "i32", (C.T, C.K))
    npy.write_npy(os.path.join(d, "info_i32.npy"), bytes(info_b), "i32", (C.T, 4))

    # ---- h16 --------------------------------------------------------------
    r = random.Random(SEED_BASE + 1)
    h16 = b"".join(struct.pack("<65536e", *[r.uniform(-1.0, 1.0) for _ in range(65536)])
                   for _ in range(C.T * C.NH // 65536))
    npy.write_npy(os.path.join(d, "h16_f16.npy"), h16, "f16", (C.T, C.NH))

    # ---- s_h ---------------------------------------------------------------
    r = random.Random(SEED_BASE + 2)
    sh = []
    for _ in range(C.T):
        s = r.uniform(0.25, 4.0)
        sh.append(s)
        sh.append(1.0 / s)
    npy.write_npy(os.path.join(d, "s_h_f32.npy"), f32_bytes(sh), "f32", (C.T, 2))

    # ---- m_gu weights ------------------------------------------------------
    r = random.Random(SEED_BASE + 3)
    w = bytearray(r.randbytes(C.WG_BYTES))
    n_scale_bytes = C.E * 2304 * 36  # 10,616,832
    cleared_bits = 0
    for e in range(C.E):
        eoff = e * EXPERT_BYTES
        for blk in range(36 * 2304):
            pos = eoff + blk * 36 + 32
            for i in range(4):
                b = w[pos + i]
                w[pos + i] = b & 0x7E
                cleared_bits += b >> 7  # bit0 (the 0x7F-NaN maker) cleared count
    assert n_scale_bytes == C.E * 2304 * 36
    npy.write_npy(os.path.join(d, "mgu_i8.npy"), bytes(w), "i8", (C.WG_BYTES,))

    # ---- gus ---------------------------------------------------------------
    r = random.Random(SEED_BASE + 4)
    gus = [r.uniform(0.5, 1.5) for _ in range(C.E)]
    npy.write_npy(os.path.join(d, "gus_f32.npy"), f32_bytes(gus), "f32", (C.E,))

    # ---- geometry reference -------------------------------------------------
    tile_info, ti128, ti64s, cnt128, cnt64, total = build_geometry(counts)

    def i32rows(rows):
        out = []
        for row in rows:
            out.extend(row)
        return struct.pack("<%di" % len(out), *out)

    npy.write_npy(os.path.join(d, "ref_tile_info_i32.npy"), i32rows(tile_info),
                  "i32", (C.MAX_TILES, 2))
    npy.write_npy(os.path.join(d, "ref_tile_info128_i32.npy"), i32rows(ti128),
                  "i32", (C.MAX_TILES, 4))
    npy.write_npy(os.path.join(d, "ref_tile_info64s_i32.npy"), i32rows(ti64s),
                  "i32", (C.E, 4))
    npy.write_npy(os.path.join(d, "ref_cnt128_i32.npy"), struct.pack("<i", cnt128), "i32", (1,))
    npy.write_npy(os.path.join(d, "ref_cnt64_i32.npy"), struct.pack("<i", cnt64), "i32", (1,))

    # ---- manifest -----------------------------------------------------------
    man = {"t": C.T, "ta": C.TA, "k": C.K, "experts": C.E, "counts_sha":
           C.sha256_bytes(json.dumps(counts).encode()), "counts": counts,
           "max_tiles": C.MAX_TILES, "max_rows": C.MAX_ROWS,
           "tiles_total": total, "cnt128": cnt128, "cnt64": cnt64,
           "seeds": {"ids": SEED_BASE, "h16": SEED_BASE + 1, "s_h": SEED_BASE + 2,
                     "mgu": SEED_BASE + 3, "gus": SEED_BASE + 4},
           "files": {}}
    for fn in sorted(os.listdir(d)):
        p = os.path.join(d, fn)
        man["files"][fn] = {"size": os.path.getsize(p), "sha256": C.sha256_file(p)}
    man["scale_bytes_masked"] = "randbyte & 0x7E (excludes 0x7F ue4m3 NaN); cleared low bits: %d" % cleared_bits
    json.dump(man, open(os.path.join(d, "manifest.json"), "w"), indent=1)
    print("fixtures written to %s" % d)
    print("tiles_total=%d cnt128=%d cnt64=%d" % (total, cnt128, cnt64))
    for fn in sorted(man["files"]):
        print("  %-28s %10d  %s" % (fn, man["files"][fn]["size"],
                                    man["files"][fn]["sha256"][:16]))


if __name__ == "__main__":
    main()
