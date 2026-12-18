#!/usr/bin/env python3
"""f64 oracle for g_ink_attn_split_span_q1 (R8), derived from out/llm.int8.loom
sha 0d5b2b20... kernel at line 45620 (and the identical score pipeline in the
base fp8 program bad80905... at line 45273).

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

Decode (int8 arm): k_f16 = f16(f32(code_i8) * f16_scale)  [f16 multiply], then f32.
Decode (fp8 arm):  e4m3 -> f16 -> f32 (exact).
Sensitivity runs need no special handling: the oracle decodes the arena in its own
run dir, which already carries the perturbed f16 scale.

Usage: oracle_attn_q1.py <rundir>   (reads arena.raw, q_in.raw, r_in.raw, rel_bias.raw)
"""
import json
import os
import sys

import numpy as np

QSCALE = np.float32(0.12751743082459868)
LOG2E_F = np.float32(1.4426950408889634)
LN2 = np.float32(0.6931471805599453)
NEG = np.float32(-3.40282347e+38)   # kernel %neg_inf literal
TAU = 8.0
START = 1040
NPAGES = 66
POOL = 1056


a_out = []


def _cli():
    global START, NPAGES, POOL
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--start", type=int, default=1040)
    ap.add_argument("--npages", type=int, default=66)
    ap.add_argument("--pool", type=int, default=1056)
    ap.add_argument("--corrupt", choices=["scb", "block0", "vplane", "head", "page0"], default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    global CORRUPT
    CORRUPT = a.corrupt
    START, NPAGES, POOL = a.start, a.npages, a.pool
    a_out.append(a.out)
    return a.rundir
def SCB2():
    return POOL * 16384


def VPLANE_OFF():
    return POOL * 1024


def VSCALE_OFF():
    return POOL * 64
FP8 = False


def page_off(pos, kh, dim):
    return (pos // 2) * 2048 + (pos % 2) * 1024 + kh * 128 + (dim // 8) * 8 + (dim % 8)


def scale_off(pos, kh, blk):
    return pos * 64 + kh * 8 + blk * 2


CORRUPT = None  # negative-control mode: scb | block0 | vplane | head | page0


def decode_arena(arena):
    """-> K, V f64 arrays [NPAGES*16, 8, 128] (pos_global, kh, dim)."""
    a = np.frombuffer(arena, dtype=np.uint8)
    K = np.zeros((NPAGES * 16, 8, 128), dtype=np.float64)
    V = np.zeros((NPAGES * 16, 8, 128), dtype=np.float64)
    if FP8:
        for p in range(NPAGES):
            for pos in range(16):
                for kh in range(8):
                    kb = a[CODE(p, 0) + page_off(pos, kh, 0):CODE(p, 0) + page_off(pos, kh, 0) + 128]
                    vb = a[CODE(p, 1) + page_off(pos, kh, 0):CODE(p, 1) + page_off(pos, kh, 0) + 128]
                    K[p * 16 + pos, kh] = e4m3(kb)
                    V[p * 16 + pos, kh] = e4m3(vb)
    else:
        for p in range(NPAGES):
            for pos in range(16):
                for kh in range(8):
                    for blk in range(4):
                        c_scb = SCB2() if CORRUPT != "scb" else 0
                        c_page = p if CORRUPT != "page0" else 0
                        c_kh = kh if CORRUPT != "head" else 0
                        c_blk = blk if CORRUPT != "block0" else 0
                        c_vpl = (p, 1) if CORRUPT != "vplane" else (p, 0)
                        so = c_scb + c_page * 1024 + scale_off(pos, c_kh, c_blk)
                        sc = np.float32(np.frombuffer(a[so:so + 2].tobytes(), dtype="<f2")[0])
                        vo = c_scb + (VSCALE_OFF() if CORRUPT != "vplane" else 0) + c_vpl[0] * 1024 + scale_off(pos, c_kh, c_blk)
                        sv = np.float32(np.frombuffer(a[vo:vo + 2].tobytes(), dtype="<f2")[0])
                        for dim in range(blk * 32, blk * 32 + 32):
                            kc = np.int8(a[CODE(p, 0) + page_off(pos, kh, dim)])
                            vc = np.int8(a[CODE(p, 1) + page_off(pos, kh, dim)])
                            kf = np.float16(np.float32(kc) * sc)   # f16 multiply, like the kernel
                            vf = np.float16(np.float32(vc) * sv)
                            K[p * 16 + pos, kh, dim] = np.float32(kf)
                            V[p * 16 + pos, kh, dim] = np.float32(vf)
    return K, V


def CODE(p, plane):
    return (VPLANE_OFF() if plane else 0) + p * 16384


def e4m3(b):
    b = np.asarray(b, dtype=np.uint8).astype(np.uint16)
    s = np.where(b & 0x80, -1.0, 1.0)
    e = (b >> 3) & 0xF
    m = b & 0x7
    val = np.where(e == 0, m.astype(np.float64) * 2.0**-9,
                   (1.0 + m / 8.0) * np.power(2.0, e.astype(np.float64) - 7.0))
    return s * val


def geometry(sp):
    nk = START + 1
    s_eff = min(64, (nk + 7) // 8)
    n_pages = START // 16 + 1
    pg_num = n_pages + s_eff - 1
    pg_chunk = pg_num // s_eff
    pg0 = min(sp * pg_chunk, n_pages)
    pg1 = min(pg0 + pg_chunk, n_pages)
    active = sp < s_eff and pg0 < pg1
    far_pg_end = (START - 1024 + 1) // 16 if START >= 1024 else 0
    far_hi = max(pg0, min(pg1, far_pg_end))
    return active, pg0, pg1, far_hi


def main():
    global FP8
    d = _cli()
    arena = open(os.path.join(d, "arena.raw"), "rb").read()
    spec = json.load(open(os.path.join(d, "spec.json")))
    FP8 = spec["_meta"]["arena_format"] == "e4m3"
    q = np.frombuffer(open(os.path.join(d, "q_in.raw"), "rb").read(), dtype="<f4").reshape(1, 24, 16, 8)
    r = np.frombuffer(open(os.path.join(d, "r_in.raw"), "rb").read(), dtype="<f4").reshape(1, 24, 16)
    rb = np.frombuffer(open(os.path.join(d, "rel_bias.raw"), "rb").read(), dtype="<f4").reshape(1024, 16)

    K, V = decode_arena(arena)                      # [pos, kh, dim] f64 (f32-exact values)
    q8 = (q.astype(np.float32) * QSCALE).astype(np.float64).reshape(24, 128)   # [hd, dim]
    r1 = (r[0].astype(np.float32) * LOG2E_F).astype(np.float64)                # [hd, c]
    # bias[hd, dist] = sum_c r1[hd,c] * rb[dist,c]   (dist 0..1023)
    bias = np.zeros((24, 1024), dtype=np.float64)
    for dist in range(1024):
        bias[:, dist] = r1 @ rb[dist].astype(np.float64)

    NPOS = NPAGES * 16                              # 1056
    pm = np.full((24, 64), float(NEG), dtype=np.float64)
    pl = np.zeros((24, 64), dtype=np.float64)
    po = np.zeros((24, 64, 128), dtype=np.float64)
    min_margin = np.inf
    first_triggers = 0
    with np.errstate(under="ignore"):
        for hd in range(24):
            kh = hd // 3
            # scores for all positions (f64 dot of q8 with K)
            scores = K[:, kh, :] @ q8[hd]           # [NPOS]
            for sp in range(64):
                active, pg0, pg1, far_hi = geometry(sp)
                if not active:
                    continue                        # stays (-NEG, 0, 0)
                m = float(NEG)
                l = 0.0
                o = np.zeros(128, dtype=np.float64)
                # ---- FAR: tau hysteresis ----
                for pg in range(pg0, far_hi):
                    for ri in range(8):
                        a = pg * 16 + 2 * ri
                        b = a + 1
                        sa, sb = scores[a], scores[b]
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
                        pa = np.exp2(sa - mn)
                        pb = np.exp2(sb - mn)
                        l += pa + pb
                        o += pa * V[a, kh] + pb * V[b, kh]
                # ---- NEAR: standard online softmax ----
                for pg in range(far_hi, pg1):
                    scs = []
                    for j in range(8):
                        for h in range(2):
                            # kernel NEAR slot (j, lane-half h) -> page position 2j+h
                            # (mask offsets ko_idx = cr_2j + hf; K/V page dims [si, hf, ...])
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
    n_far_splits = sum(1 for sp in range(64) if geometry(sp)[0] and geometry(sp)[3] > geometry(sp)[1])
    if CORRUPT is None:
        assert first_triggers == 24 * n_far_splits, f"expected {24 * n_far_splits} FAR first-triggers, got {first_triggers}"
    marg = "inf (no FAR blocks after first)" if min_margin == np.inf else f"{min_margin:.6f}"
    print(f"FAR first-triggers: {first_triggers}  min realized trigger margin: {marg}")
    if min_margin != np.inf and CORRUPT is None:
        assert min_margin >= 1e-3, f"trigger knife-edge: margin {min_margin} < 1e-3"

    outdir = (a_out[0] if a_out else None) or d
    os.makedirs(outdir, exist_ok=True)
    np.savez(os.path.join(outdir, "expected.npz"),
             pm=pm.reshape(1, 24, 64), pl=pl.reshape(1, 24, 64),
             po=po.reshape(1, 24, 64, 16, 8))
    os.makedirs(os.path.join(outdir, "expected_f32"), exist_ok=True)
    np.savez(os.path.join(outdir, "expected_f32", "expected.npz"),
             pm=pm.reshape(1, 24, 64).astype(np.float32),
             pl=pl.reshape(1, 24, 64).astype(np.float32),
             po=po.reshape(1, 24, 64, 16, 8).astype(np.float32))
    act = [sp for sp in range(64) if geometry(sp)[0]]
    print(f"expected written: active splits {act[0]}..{act[-1]} ({len(act)}), "
          f"inactive {64 - len(act)} -> (-3.40282347e38, 0, 0)")
    print(f"pm range [{pm[:, act].min():.6f}, {pm[:, act].max():.6f}]  "
          f"pl range [{pl[:, act].min():.4f}, {pl[:, act].max():.4f}]  "
          f"po absmax {np.abs(po[:, act]).max():.4f}")


if __name__ == "__main__":
    main()
