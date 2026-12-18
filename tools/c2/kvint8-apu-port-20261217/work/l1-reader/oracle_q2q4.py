#!/usr/bin/env python3
"""f64 oracle for g_ink_attn_split_span_q2 / _q4 — ALL query rows.

Written for this lane 2026-12-18 (investigation
7fdd3cb1-497f-4e11-905b-db80aeb83ab2), generalizing oracle_q1.py, whose
single-row math is verified against the q1 runs (see runs/q1/int8/compare.json,
PASS). Per-row pipeline (identical to oracle_q1.py, exp2 domain):

  FAR  pages [pg0, far_hi): tau-hysteresis online softmax (tau=8.0), no bias,
       no mask (every FAR position is causal for the row);
  NEAR pages [far_hi, pg1): standard online softmax; per position
       sc = dot + (dist < 1024 ? log2e*sum_c r[c]*rb[dist,c] : 0),
       causal mask kp > pos_row -> -3.40282347e38, p = 0;
  stores: pm = m_final * ln2, pl = l, po = o (f32 in the kernel);
  inactive splits (sp >= s_eff or pg0 == pg1): (pm, pl, po) = (-3.40282347e38, 0, 0)
  — the kernel writes these (verified: no 0x5a sentinel residue in any run).

Chunk geometry (read from the IR, work/opt2/q2_body.txt / q4_body.txt):
  the row loop runs in chunks (q2: one 2-row chunk, cb step 1, length == 2;
  q4: cb step 4 over length). Per chunk:
    pos_0    = start + cb                    (first row of the chunk)
    pos_last = max position of the chunk's valid rows
    nk_min   = pos_0 + 1
    s_eff    = min(64, (nk_min + 7) // 8)
    n_pages  = pos_last // 16 + 1
    pg_chunk = (n_pages + s_eff - 1) // s_eff
    pg0 = min(sp*pg_chunk, n_pages); pg1 = min(pg0 + pg_chunk, n_pages)
  Per row r (position pos_r = start + r, token first + r):
    far_hi(r) = min(pg1, max(pg0, (pos_r-1024+1)//16)) when pos_r >= 1024 else pg0
  Rows carry separate m/l/o accumulators over the same page list, so row r's
  output is exactly the q1 oracle's output for row r's q/r at position pos_r
  under the chunk geometry. For the adopted fixtures (start=1040) every row
  gets s_eff=64, n_pages=66, pg_chunk=2; row 0 reproduces runs/q1/int8
  expected.npz byte-for-byte in the kernel (delta = the recorded q1 arm deltas).

Decode (int8 arm): k = f16(f32(code_i8) * f16_scale) then f32, carried to f64
— verbatim from oracle_q1.py (the empirically validated model for this kernel
family). fp8 multi-row fixtures do not exist in this campaign; fail closed.

Usage: oracle_q2q4.py <rundir> [--out DIR]
Writes expected.npz (f64) + expected_f32/expected.npz, shapes
(tokens, 24, 64) / (tokens, 24, 64, 16, 8).
"""
import argparse
import json
import os
import struct

import numpy as np

QSCALE = np.float32(0.12751743082459868)
LOG2E_F = np.float32(1.4426950408889634)
LN2 = np.float32(0.6931471805599453)
NEG = np.float32(-3.40282347e+38)   # kernel %neg_inf literal
TAU = 8.0
EXT = 1024
SPLITS = 64
HD = 24
NEG_F64 = float(NEG)


def page_off(pos, kh, dim):
    return (pos // 2) * 2048 + (pos % 2) * 1024 + kh * 128 + (dim // 8) * 8 + (dim % 8)


def scale_off(pos, kh, blk):
    return pos * 64 + kh * 8 + blk * 2


def decode_arena(arena, npages, pool):
    """-> K, V f64 arrays [npages*16, 8, 128] (pos_global, kh, dim)."""
    a = np.frombuffer(arena, dtype=np.uint8)
    K = np.zeros((npages * 16, 8, 128), dtype=np.float64)
    V = np.zeros((npages * 16, 8, 128), dtype=np.float64)
    scb = pool * 16384
    vplane, vscale = pool * 1024, pool * 64
    for p in range(npages):
        for pos in range(16):
            for kh in range(8):
                for blk in range(4):
                    so = scb + p * 1024 + scale_off(pos, kh, blk)
                    sc = np.float32(np.frombuffer(a[so:so + 2].tobytes(), dtype="<f2")[0])
                    vo = scb + vscale + p * 1024 + scale_off(pos, kh, blk)
                    sv = np.float32(np.frombuffer(a[vo:vo + 2].tobytes(), dtype="<f2")[0])
                    for dim in range(blk * 32, blk * 32 + 32):
                        kc = np.int8(a[(p * 16384) + page_off(pos, kh, dim)])
                        vc = np.int8(a[(vplane + p * 16384) + page_off(pos, kh, dim)])
                        K[p * 16 + pos, kh, dim] = np.float32(np.float16(np.float32(kc) * sc))
                        V[p * 16 + pos, kh, dim] = np.float32(np.float16(np.float32(vc) * sv))
    return K, V


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    d = a.rundir

    spec = json.load(open(os.path.join(d, "spec.json")))
    meta = spec["_meta"]
    if meta["arena_format"] != "int8+f16scales":
        raise SystemExit("oracle_q2q4: only int8+f16scales fixtures are supported "
                         f"(got {meta['arena_format']}); fp8 multi-row is not built")
    tokens = spec["args"][0]["value"]
    if tokens not in (2, 4):
        raise SystemExit(f"oracle_q2q4: tokens={tokens} not a q2/q4 fixture (2 or 4)")
    m = list(struct.unpack("<13i", open(os.path.join(d, "metadata.raw"), "rb").read()))
    length, start, row, first = m[4], m[5], m[7], m[8]
    assert length == tokens, (length, tokens)
    assert meta["start"] == start and meta["row"] == row and meta["first"] == first

    pool = spec["args"][3]["value"]
    blocks = spec["args"][2]["value"]
    npages_max = blocks
    arena = open(os.path.join(d, "arena.raw"), "rb").read()
    q = np.frombuffer(open(os.path.join(d, "q_in.raw"), "rb").read(),
                      dtype="<f4").reshape(tokens, 24, 16, 8)
    r = np.frombuffer(open(os.path.join(d, "r_in.raw"), "rb").read(),
                      dtype="<f4").reshape(tokens, 24, 16)
    rb = np.frombuffer(open(os.path.join(d, "rel_bias.raw"), "rb").read(),
                       dtype="<f4").reshape(1024, 16)

    # n_pages is per chunk; compute the chunk list first (geometry inputs).
    chunk = 2 if tokens == 2 else 4
    chunks = []
    for cb in range(0, tokens, chunk):
        rows = [cb + i for i in range(chunk) if cb + i < tokens]
        pos_0 = start + cb
        pos_last = max(start + rr for rr in rows)
        nk_min = pos_0 + 1
        s_eff = min(SPLITS, (nk_min + 7) // 8)
        n_pages = pos_last // 16 + 1
        pg_chunk = (n_pages + s_eff - 1) // s_eff
        chunks.append((rows, pos_0, s_eff, n_pages, pg_chunk))

    npages = max(c[3] for c in chunks)
    assert npages <= npages_max, f"n_pages {npages} exceeds arena blocks {npages_max}"
    K, V = decode_arena(arena, npages, pool)

    pm = np.full((tokens, HD, SPLITS), NEG_F64, dtype=np.float64)
    pl = np.zeros((tokens, HD, SPLITS), dtype=np.float64)
    po = np.zeros((tokens, HD, SPLITS, 16, 8), dtype=np.float64)

    first_triggers = 0
    min_margin = float("inf")
    with np.errstate(under="ignore"):
        for rows, pos_0, s_eff, n_pages, pg_chunk in chunks:
            for sp in range(SPLITS):
                pg0 = min(sp * pg_chunk, n_pages)
                pg1 = min(pg0 + pg_chunk, n_pages)
                if not (sp < s_eff and pg0 < pg1):
                    continue                       # stays (NEG, 0, 0)
                for rr in rows:
                    pos_r = start + rr
                    far_pg_end = (pos_r - EXT + 1) // 16 if pos_r >= EXT else 0
                    far_hi = min(pg1, max(pg0, far_pg_end))
                    for hd in range(HD):
                        kh = hd // 3
                        q8 = (q[rr, hd].reshape(-1).astype(np.float32) * QSCALE) \
                            .astype(np.float64).reshape(128)
                        scores = K[:n_pages * 16, kh, :] @ q8
                        r1 = (r[rr, hd].astype(np.float32) * LOG2E_F).astype(np.float64)
                        bias = np.zeros(1024, dtype=np.float64)
                        for dist in range(1024):
                            bias[dist] = float(r1 @ rb[dist].astype(np.float64))
                        m = NEG_F64
                        l = 0.0
                        o = np.zeros(128, dtype=np.float64)
                        # ---- FAR: tau hysteresis, per 2-position row block ----
                        for pg in range(pg0, far_hi):
                            for ri in range(8):
                                pa_, pb_ = pg * 16 + 2 * ri, pg * 16 + 2 * ri + 1
                                sa, sb = scores[pa_], scores[pb_]
                                rmxb = max(sa, sb)
                                rmt = m + TAU
                                if rmxb > rmt:
                                    if m == NEG_F64:
                                        first_triggers += 1
                                    else:
                                        min_margin = min(min_margin, rmt - rmxb)
                                    mn = max(m, rmxb)
                                    al = np.exp2(m - mn)
                                    l *= al
                                    o *= al
                                    m = mn
                                else:
                                    mn = m
                                ea, eb = np.exp2(sa - mn), np.exp2(sb - mn)
                                l += ea + eb
                                o += ea * V[pa_, kh] + eb * V[pb_, kh]
                        # ---- NEAR: causal mask + rel_bias ----
                        for pg in range(far_hi, pg1):
                            scs = []
                            for j in range(8):
                                for h in range(2):
                                    pos = pg * 16 + 2 * j + h
                                    if pos <= pos_r:
                                        dist = pos_r - pos
                                        sc = scores[pos] + (bias[dist] if dist < EXT else 0.0)
                                    else:
                                        sc = NEG_F64
                                    scs.append((pos <= pos_r, sc, pos))
                            mxb = max(sc for _, sc, _ in scs)
                            nm = max(m, mxb)
                            al = np.exp2(m - nm)
                            l *= al
                            o *= al
                            m = nm
                            for val, sc, pos in scs:
                                p = np.exp2(sc - nm) if val else 0.0
                                l += p
                                o += p * V[pos, kh]
                        pm[rr, hd, sp] = m * float(LN2)
                        pl[rr, hd, sp] = l
                        po[rr, hd, sp] = o.reshape(16, 8)
    n_far = 0
    for rows, pos_0, s_eff, n_pages, pg_chunk in chunks:
        for sp in range(SPLITS):
            pg0 = min(sp * pg_chunk, n_pages)
            pg1 = min(pg0 + pg_chunk, n_pages)
            if not (sp < s_eff and pg0 < pg1):
                continue
            for rr in rows:
                pos_r = start + rr
                far_pg_end = (pos_r - EXT + 1) // 16 if pos_r >= EXT else 0
                far_hi = min(pg1, max(pg0, far_pg_end))
                if far_hi > pg0:
                    n_far += 1
    assert first_triggers == HD * n_far, \
        f"expected {HD * n_far} FAR first-triggers, got {first_triggers}"
    if min_margin != float("inf"):
        assert min_margin >= 1e-3, f"trigger knife-edge: margin {min_margin} < 1e-3"

    act = sum(1 for c in chunks for sp in range(SPLITS)
              if sp < c[2] and min(sp * c[4], c[3]) < min(min(sp * c[4], c[3]) + c[4], c[3]))
    outdir = a.out or d
    os.makedirs(outdir, exist_ok=True)
    np.savez(os.path.join(outdir, "expected.npz"), pm=pm, pl=pl, po=po)
    os.makedirs(os.path.join(outdir, "expected_f32"), exist_ok=True)
    np.savez(os.path.join(outdir, "expected_f32", "expected.npz"),
             pm=pm.astype(np.float32), pl=pl.astype(np.float32), po=po.astype(np.float32))
    marg = "inf (no FAR blocks after first)" if min_margin == float("inf") else f"{min_margin:.6f}"
    print(f"FAR first-triggers: {first_triggers} (expected {HD * n_far})  "
          f"min realized trigger margin: {marg}")
    print(f"expected written: {tokens} rows, active (row,sp) splits {act}, "
          f"inactive -> (-3.40282347e38, 0, 0)")
    actm = pm.copy()
    actm[~np.isfinite(actm)] = 0.0
    print(f"pm range [{actm.min():.6f}, {actm.max():.6f}]  "
          f"pl range [{pl.min():.4f}, {pl.max():.4f}]  po absmax {np.abs(po).max():.4f}")


if __name__ == "__main__":
    main()
