#!/usr/bin/env python3
"""f64 oracle for g_ink_attn_split_span_q1 (kv6, 6-bit g16), derived from the
kernel body of tools/c2/kv6-apu-port-fix-20261219/out/llm.int6g16.loom
(sha256 4dd2db53...), def at lines 46526-47766 (saved as kernel_body_q1.gir).
Score pipeline identical in structure to the int8 q1 arm's oracle
(kvint8-apu-port-20261217/work/l1-reader/oracle_q1.py), which PASSED at
pool=1056/start=1040; decode differs: 6-bit g16 unpack + f16 dequant.

Per (hd, sp) the kernel runs, in order:
  FAR  pages [pg0, far_hi): tau-hysteresis online softmax (exp2 domain, tau=8.0):
       per row block ri (positions 2ri, 2ri+1 of the page):
         rmxb = max(sa, sb)
         if rmxb > m + 8.0:  m' = max(m, rmxb); l *= exp2(m-m'); o *= exp2(m-m'); m = m'
         else:               m' = m (no rescale)
         l += exp2(sa-m') + exp2(sb-m');  o += exp2(sa-m')*va + exp2(sb-m')*vb
  NEAR pages [far_hi, pg1): standard online softmax (exp2 domain):
       per page: sc(pos) = dot + (dist<1024 ? log2e*sum_c r[c]*rb[dist,c] : 0),
                 masked pos (pos > start) -> -3.40282347e38, p = 0
         mxb = max over the page's 16 positions; nm = max(m, mxb)
         l, o *= exp2(m-nm); m = nm; p = exp2(sc-nm) (0 if masked)
         l += sum p;  o += sum p*v
  stores: pm = m_final * ln2, pl = l (both halves combined), po = o (both halves)
  inactive splits (sp >= s_eff or pg0 == pg1): (pm, pl, po) = (-3.40282347e38, 0, 0)

Decode (kv6, documented 6-bit g16 layout + the kernel's f16 dequant):
  per 12-byte group: low4 bytes 0..7 (byte i: low nibble = code i, high = code
  i+8), high2 bytes 8..11 (byte j: bits[1:0]=code j, [3:2]=j+4, [5:4]=j+8,
  [7:6]=j+12); u = low4 | (high2<<4); q = u-32 (i8);
  value = f32( f16( f16(q) * f16(scale) ) )   [kernel: vector.subi 32,
          vector.sitofp ->f16, vector.mulf f16, vector.extf ->f32; the f16
          multiply of an exact small int by an f16 is single-rounded, so the
          f32-product-then-f16 route is bit-identical]

Geometry comes from the run dir's spec.json _meta (pool, blocks, start);
fail-closed if absent. Negative-control modes (--corrupt) corrupt the ORACLE's
own addressing only, to prove the oracle is not blind: scb | vplane | group0 |
page0 | head.

Usage: oracle_q1.py <rundir> [--corrupt MODE] [--out DIR]
"""
import argparse
import json
import os
import sys

import numpy as np

QSCALE = np.float32(0.12751743082459868)
LOG2E_F = np.float32(1.4426950408889634)
LN2 = np.float32(0.6931471805599453)
NEG = np.float32(-3.40282347e+38)   # kernel %neg_inf literal
TAU = 8.0

CORRUPT = None


def code_page_base(plane, page, POOL):
    return plane * POOL * 768 + page * 12288


def scale_page_base(plane, page, POOL):
    return POOL * 12288 + plane * POOL * 128 + page * 2048


def unpack_group(b):
    """12 documented layout bytes -> 16 codes (independent of the packer;
    identical function to kv6-reader-l1-20261219/oracle_attn.py)."""
    u = np.zeros(16, dtype=np.uint8)
    for i in range(8):
        u[i] = b[i] & 0x0F
        u[i + 8] = (b[i] >> 4) & 0x0F
    for j in range(4):
        u[j] |= ((b[8 + j] >> 0) & 0x03) << 4
        u[j + 4] |= ((b[8 + j] >> 2) & 0x03) << 4
        u[j + 8] |= ((b[8 + j] >> 4) & 0x03) << 4
        u[j + 12] |= ((b[8 + j] >> 6) & 0x03) << 4
    return u


def decode_arena(arena, POOL, NPAGES):
    """-> K, V f64 arrays [NPAGES*16, 8, 128] (pos_global, kh, dim).
    Vectorized documented-layout decode; corrupt modes remap the oracle's own
    page/head/group/plane/scale-base indices."""
    a = np.frombuffer(arena, dtype=np.uint8)
    npos = NPAGES * 16
    lp = np.arange(16)
    si, hf = lp // 2, lp % 2
    K = np.zeros((npos, 8, 128), dtype=np.float64)
    V = np.zeros((npos, 8, 128), dtype=np.float64)
    for plane in range(2):
        out = K if plane == 0 else V
        for page in range(NPAGES):
            c_page = 0 if CORRUPT == "page0" else page
            # code byte offsets for all (local pos, kh, g, b)
            c_kh = np.arange(8)
            c_g = np.arange(8)
            kh_idx = c_kh if CORRUPT != "head" else np.zeros(8, dtype=int)
            g_idx = c_g if CORRUPT != "group0" else np.zeros(8, dtype=int)
            plane_eff = plane if CORRUPT != "vplane" else 0
            cb = code_page_base(plane_eff, c_page, POOL)
            offs = (si[:, None, None, None] * 1536 + hf[:, None, None, None] * 768
                    + kh_idx[None, :, None, None] * 96
                    + g_idx[None, None, :, None] * 12
                    + np.arange(12)[None, None, None, :]).reshape(-1, 12)
            G = a[cb + offs]                                  # (N, 12)
            low4 = G[:, 0:8].astype(np.uint16)
            hi2 = G[:, 8:12].astype(np.uint16)
            u = np.empty((G.shape[0], 16), dtype=np.uint16)
            u[:, 0:8] = low4 & 0x0F
            u[:, 8:16] = low4 >> 4
            u[:, 0:4] |= (hi2[:, 0:4] & 0x03) << 4
            u[:, 4:8] |= ((hi2[:, 0:4] >> 2) & 0x03) << 4
            u[:, 8:12] |= ((hi2[:, 0:4] >> 4) & 0x03) << 4
            u[:, 12:16] |= ((hi2[:, 0:4] >> 6) & 0x03) << 4
            # scales: (local pos, kh, g) f16
            sb = scale_page_base(plane_eff, c_page, POOL)
            if CORRUPT == "scb":
                sb = 0
            so = (lp[:, None, None] * 128
                  + kh_idx[None, :, None] * 16
                  + g_idx[None, None, :] * 2).reshape(-1)
            S = np.frombuffer(a[sb + so[:, None] + np.arange(2)[None, :]].tobytes(),
                              dtype="<f2").reshape(so.shape[0]).astype(np.float64)
            # dequant: q = u-32 (exact in f16); value = f32(f16(q * S))
            q = (u.astype(np.int32) - 32).astype(np.float32)          # (N, 16) exact
            Sv = S.reshape(-1, 1)                                     # (N, 1)
            kf = (q * Sv.astype(np.float32)).astype(np.float16).astype(np.float32)
            # place into (pos_global, kh, dim) at the TRUE indices; the corrupt
            # mode only changes which bytes were READ (int8-oracle semantics)
            vals = kf.reshape(16, 8, 8, 16).astype(np.float64)        # (lp, kh_slot, g, e)
            pos_g = page * 16 + lp
            for kslot in range(8):
                out[np.ix_(pos_g, [kslot], np.arange(128))] = \
                    vals[:, kslot, :, :].reshape(16, 1, 128)
    return K, V


def geometry(sp, START, NPAGES):
    nk = START + 1
    s_eff = min(64, (nk + 7) // 8)
    n_pages = NPAGES
    pg_num = n_pages + s_eff - 1
    pg_chunk = pg_num // s_eff
    pg0 = min(sp * pg_chunk, n_pages)
    pg1 = min(pg0 + pg_chunk, n_pages)
    active = sp < s_eff and pg0 < pg1
    far_pg_end = (START - 1024 + 1) // 16 if START >= 1024 else 0
    far_hi = max(pg0, min(pg1, far_pg_end))
    return active, pg0, pg1, far_hi


def main():
    global CORRUPT
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--corrupt", choices=["scb", "vplane", "group0", "page0", "head"], default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    CORRUPT = a.corrupt
    d = os.path.abspath(a.rundir)
    arena = open(os.path.join(d, "arena.raw"), "rb").read()
    spec = json.load(open(os.path.join(d, "spec.json")))
    meta = spec.get("_meta", {})
    for k in ("pool", "blocks", "start"):
        if k not in meta:
            sys.exit(f"oracle: spec _meta.{k} missing (fail closed)")
    POOL, NPAGES, START = meta["pool"], meta["blocks"], meta["start"]

    q = np.frombuffer(open(os.path.join(d, "q_in.raw"), "rb").read(), dtype="<f4").reshape(1, 24, 16, 8)
    r = np.frombuffer(open(os.path.join(d, "r_in.raw"), "rb").read(), dtype="<f4").reshape(1, 24, 16)
    rb = np.frombuffer(open(os.path.join(d, "rel_bias.raw"), "rb").read(), dtype="<f4").reshape(1024, 16)

    K, V = decode_arena(arena, POOL, NPAGES)              # [pos, kh, dim] f64
    q8 = (q.astype(np.float32) * QSCALE).astype(np.float64).reshape(24, 128)   # [hd, dim]
    r1 = (r[0].astype(np.float32) * LOG2E_F).astype(np.float64)                # [hd, c]
    bias = np.zeros((24, 1024), dtype=np.float64)
    for dist in range(1024):
        bias[:, dist] = r1 @ rb[dist].astype(np.float64)

    NPOS = NPAGES * 16
    pm = np.full((24, 64), float(NEG), dtype=np.float64)
    pl = np.zeros((24, 64), dtype=np.float64)
    po = np.zeros((24, 64, 128), dtype=np.float64)
    min_margin = np.inf
    first_triggers = 0
    with np.errstate(under="ignore"):
        for hd in range(24):
            kh = hd // 3
            scores = K[:, kh, :] @ q8[hd]           # [NPOS]
            for sp in range(64):
                active, pg0, pg1, far_hi = geometry(sp, START, NPAGES)
                if not active:
                    continue                        # stays (-NEG, 0, 0)
                m = float(NEG)
                l = 0.0
                o = np.zeros(128, dtype=np.float64)
                # ---- FAR: tau hysteresis ----
                for pg in range(pg0, far_hi):
                    for ri in range(8):
                        pa_ = pg * 16 + 2 * ri
                        pb_ = pa_ + 1
                        sa, sb = scores[pa_], scores[pb_]
                        rmxb = max(sa, sb)
                        rmt = m + TAU
                        trig = rmxb > rmt
                        if trig:
                            if m == float(NEG):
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
                        p_a = np.exp2(sa - mn)
                        p_b = np.exp2(sb - mn)
                        l += p_a + p_b
                        o += p_a * V[pa_, kh] + p_b * V[pb_, kh]
                # ---- NEAR: standard online softmax ----
                for pg in range(far_hi, pg1):
                    scs = []
                    for j in range(8):
                        for h in range(2):
                            # kernel NEAR slot (j, lane-half h) -> page position 2j+h
                            pos = pg * 16 + 2 * j + h
                            val = pos <= START
                            if val:
                                dist = START - pos
                                sc = scores[pos] + (bias[hd, dist] if dist < 1024 else 0.0)
                            else:
                                sc = float(NEG)
                            scs.append((val, sc, pos))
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
                pm[hd, sp] = m * float(LN2)
                pl[hd, sp] = l
                po[hd, sp] = o
    n_far_splits = sum(1 for sp in range(64)
                       if geometry(sp, START, NPAGES)[0] and geometry(sp, START, NPAGES)[3] > geometry(sp, START, NPAGES)[1])
    if CORRUPT is None:
        assert first_triggers == 24 * n_far_splits, \
            f"expected {24 * n_far_splits} FAR first-triggers, got {first_triggers}"
    marg = "inf (no FAR blocks after first)" if min_margin == np.inf else f"{min_margin:.6f}"
    print(f"FAR first-triggers: {first_triggers}  min realized trigger margin: {marg}")
    if min_margin != np.inf and CORRUPT is None:
        assert min_margin >= 1e-3, f"trigger knife-edge: margin {min_margin} < 1e-3"

    outdir = a.out or d
    os.makedirs(outdir, exist_ok=True)
    np.savez(os.path.join(outdir, "expected.npz"),
             pm=pm.reshape(1, 24, 64), pl=pl.reshape(1, 24, 64),
             po=po.reshape(1, 24, 64, 16, 8))
    act = [sp for sp in range(64) if geometry(sp, START, NPAGES)[0]]
    print(f"expected written: active splits {act[0]}..{act[-1]} ({len(act)}), "
          f"inactive {64 - len(act)} -> (-3.40282347e38, 0, 0)")
    print(f"pm range [{pm[:, act].min():.6f}, {pm[:, act].max():.6f}]  "
          f"pl range [{pl[:, act].min():.4f}, {pl[:, act].max():.4f}]  "
          f"po absmax {np.abs(po[:, act]).max():.4f}")


if __name__ == "__main__":
    main()