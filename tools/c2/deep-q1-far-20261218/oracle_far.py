#!/usr/bin/env python3
"""f64 oracle for g_ink_attn_split_span_q1 — FAR-dominated fixture variant.

Derived from kvint8-apu-port-20261217/work/l1-reader/oracle_q1.py (the oracle
that validated both the base and the scale-out arm at R8), with two changes:
  1. geometry is parameterized (--start/--npages/--pool, defaults from the
     fixture spec's _meta) instead of pinned to start=1040/66 pages/1056;
  2. arena decode is vectorized (same semantics, bit-identical by receipt:
     this file is cross-validated against the proven scalar oracle on the R8
     fixture — see records/oracle-xcheck.json).
Decode keeps the proven f16 semantics: kf = f32(f16(f32(code) * f32(scale))),
and asserts the fixture's code*scale cells are f16-EXACT, which makes the same
oracle valid for the base arm (f16 multiply) and the scale-out arm (post-dot
f32 multiply) alike. The attention pipeline (tau-hysteresis FAR, online-softmax
NEAR, mask/bias, stores, inactive sentinel) is unchanged from oracle_q1.py.

Usage: oracle_far.py <rundir> [--start S --npages N --pool P --out DIR]
"""
import argparse
import json
import os
import sys

import numpy as np

QSCALE = np.float32(0.12751743082459868)
LOG2E_F = np.float32(1.4426950408889634)
LN2 = np.float32(0.6931471805599453)
NEG = np.float32(-3.40282347e+38)
TAU = 8.0


def page_off(pos, kh, dim):
    return (pos // 2) * 2048 + (pos % 2) * 1024 + kh * 128 + (dim // 8) * 8 + (dim % 8)


def scale_off(pos, kh, blk):
    return pos * 64 + kh * 8 + blk * 2


def geometry(start, npages_chk=None):
    nk = start + 1
    s_eff = min(64, (nk + 7) // 8)
    n_pages = start // 16 + 1
    pg_num = n_pages + s_eff - 1
    pg_chunk = pg_num // s_eff
    far_pg_end = (start - 1024 + 1) // 16 if start >= 1024 else 0
    per = []
    for sp in range(64):
        pg0 = min(sp * pg_chunk, n_pages)
        pg1 = min(pg0 + pg_chunk, n_pages)
        active = sp < s_eff and pg0 < pg1
        far_hi = max(pg0, min(pg1, far_pg_end)) if active else pg0
        per.append((active, pg0, pg1, far_hi))
    return s_eff, n_pages, pg_chunk, far_pg_end, per


def decode_arena(arena, npages, pool):
    """-> K, V f64 [npages*16, 8, 128]; bit-identical to oracle_q1.decode_arena."""
    a = np.frombuffer(arena, dtype=np.uint8)
    scb2 = pool * 16384
    vplane = pool * 1024
    vscale = pool * 64
    P, T, KH, D = npages, 16, 8, 128
    p_i = np.arange(P)[:, None, None, None]
    t_i = np.arange(T)[None, :, None, None]
    kh_i = np.arange(KH)[None, None, :, None]
    d_i = np.arange(D)[None, None, None, :]
    pos = t_i * np.ones((1, 1, KH, D), dtype=int)
    # page_off is separable: (pos//2)*2048 + (pos%2)*1024 + kh*128 + (d//8)*8 + d%8
    poff = (pos // 2) * 2048 + (pos % 2) * 1024 + kh_i * 128 + (d_i // 8) * 8 + (d_i % 8)
    code_idx = np.broadcast_to(p_i * 16384 + poff, (P, T, KH, D))
    K8 = a[code_idx + 0].astype(np.int8)             # K plane
    V8 = a[code_idx + vplane].astype(np.int8)        # V plane
    blk_i = np.arange(4)[None, None, None, :]
    soff = t_i * 64 + kh_i * 8 + blk_i * 2   # scale_off(pos=t, kh, blk), shape (1,T,KH,4)

    def read_f16(idx):
        b = a[idx]
        # idx addresses the low byte of each f16 (offsets are even)
        lo = b.astype(np.uint16)
        hi = a[idx + 1].astype(np.uint16)
        return (lo | (hi << 8)).view(np.float16).reshape(idx.shape)

    SK = read_f16(np.broadcast_to(scb2 + p_i * 1024 + soff, (P, T, KH, 4)))
    SV = read_f16(np.broadcast_to(scb2 + vscale + p_i * 1024 + soff, (P, T, KH, 4)))
    # exactness receipt: f32(code)*f32(scale) must equal its own f16 rounding
    ck = K8.astype(np.float32)
    cv = V8.astype(np.float32)
    sk32 = np.repeat(SK.astype(np.float32)[:, :, :, :, None], 32, axis=3).reshape(P, T, KH, D)
    sv32 = np.repeat(SV.astype(np.float32)[:, :, :, :, None], 32, axis=3).reshape(P, T, KH, D)
    pk32 = ck * sk32
    pv32 = cv * sv32
    k_exact = np.all(pk32 == pk32.astype(np.float16).astype(np.float32))
    v_exact = np.all(pv32 == pv32.astype(np.float16).astype(np.float32))
    if not (k_exact and v_exact):
        raise SystemExit("BLOCKED: code*scale not f16-exact; single-oracle "
                         "validity for base+scaleout arms breaks")
    kf16 = pk32.astype(np.float16)
    vf16 = pv32.astype(np.float16)
    K = kf16.astype(np.float64).reshape(P * T, KH, D)
    V = vf16.astype(np.float64).reshape(P * T, KH, D)
    return K, V, dict(k_exact=bool(k_exact), v_exact=bool(v_exact))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--start", type=int, default=None)
    ap.add_argument("--npages", type=int, default=None)
    ap.add_argument("--pool", type=int, default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    spec = json.load(open(os.path.join(a.rundir, "spec.json")))
    meta = spec.get("_meta", {})
    start = a.start if a.start is not None else meta.get("start", 1040)
    npages = a.npages if a.npages is not None else meta.get("blocks", 66)
    pool = a.pool if a.pool is not None else meta.get("pool", 1056)
    assert spec["kernel"] == "g_ink_attn_split_span_q1"

    arena = open(os.path.join(a.rundir, "arena.raw"), "rb").read()
    q = np.frombuffer(open(os.path.join(a.rundir, "q_in.raw"), "rb").read(),
                      dtype="<f4").reshape(1, 24, 16, 8)
    r = np.frombuffer(open(os.path.join(a.rundir, "r_in.raw"), "rb").read(), dtype="<f4").reshape(1, 24, 16)
    rb = np.frombuffer(open(os.path.join(a.rundir, "rel_bias.raw"), "rb").read(), dtype="<f4").reshape(1024, 16)

    K, V, exact = decode_arena(arena, npages, pool)
    print("decode exactness:", exact)
    q8 = (q.astype(np.float32) * QSCALE).astype(np.float64).reshape(24, 128)
    r1 = (r[0].astype(np.float32) * LOG2E_F).astype(np.float64)
    bias = np.zeros((24, 1024), dtype=np.float64)
    for dist in range(1024):
        bias[:, dist] = r1 @ rb[dist].astype(np.float64)

    s_eff, n_pages, pg_chunk, far_pg_end, per = geometry(start)
    assert n_pages == npages, (n_pages, npages)
    n_far_splits = sum(1 for act, pg0, pg1, fh in per if act and fh > pg0)
    pm = np.full((24, 64), float(NEG), dtype=np.float64)
    pl = np.zeros((24, 64), dtype=np.float64)
    po = np.zeros((24, 64, 128), dtype=np.float64)
    first_triggers = 0
    min_margin = np.inf
    with np.errstate(under="ignore"):
        for hd in range(24):
            kh = hd // 3
            scores = K[:, kh, :] @ q8[hd]
            for sp in range(64):
                active, pg0, pg1, far_hi = per[sp]
                if not active:
                    continue
                m = float(NEG)
                l = 0.0
                o = np.zeros(128, dtype=np.float64)
                for pg in range(pg0, far_hi):
                    for ri in range(8):
                        x = pg * 16 + 2 * ri
                        sa, sb = scores[x], scores[x + 1]
                        rmxb = max(sa, sb)
                        rmt = m + TAU
                        if rmxb > rmt:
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
                        pa = np.exp2(sa - mn)
                        pb = np.exp2(sb - mn)
                        l += pa + pb
                        o += pa * V[x, kh] + pb * V[x + 1, kh]
                for pg in range(far_hi, pg1):
                    scs = []
                    for j in range(8):
                        for h in range(2):
                            pos = pg * 16 + 2 * j + h
                            val = pos <= start
                            if val:
                                dist = start - pos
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
    assert first_triggers == 24 * n_far_splits, \
        f"expected {24 * n_far_splits} FAR first-triggers, got {first_triggers}"
    marg = "inf (no FAR blocks after first)" if min_margin == np.inf else f"{min_margin:.6f}"
    print(f"FAR first-triggers: {first_triggers}  min realized trigger margin: {marg}")
    if min_margin != np.inf:
        assert min_margin >= 1e-3, f"trigger knife-edge: margin {min_margin} < 1e-3"

    outdir = a.out or a.rundir
    os.makedirs(outdir, exist_ok=True)
    np.savez(os.path.join(outdir, "expected.npz"),
             pm=pm.reshape(1, 24, 64), pl=pl.reshape(1, 24, 64),
             po=po.reshape(1, 24, 64, 16, 8))
    os.makedirs(os.path.join(outdir, "expected_f32"), exist_ok=True)
    np.savez(os.path.join(outdir, "expected_f32", "expected.npz"),
             pm=pm.reshape(1, 24, 64).astype(np.float32),
             pl=pl.reshape(1, 24, 64).astype(np.float32),
             po=po.reshape(1, 24, 64, 16, 8).astype(np.float32))
    act = [sp for sp in range(64) if per[sp][0]]
    print(f"expected written to {outdir}: active splits {act[0]}..{act[-1]} ({len(act)}), "
          f"inactive {64 - len(act)}")
    print(f"pm range [{pm[:, act].min():.6f}, {pm[:, act].max():.6f}]  "
          f"pl range [{pl[:, act].min():.4f}, {pl[:, act].max():.4f}]  "
          f"po absmax {np.abs(po[:, act]).max():.4f}")


if __name__ == "__main__":
    main()