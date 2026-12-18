#!/usr/bin/env python3
"""Independent f64 attention oracle for the R1 g_ink_attn_split differential.

Reads the fixture arena + inputs from a run dir, dequantizes K/V exactly
(int8 arm: f64(code) * f64(f32(f16 scale)); fp8 arm: exact e4m3 decode), and
recomputes pm/pl/po for every (tok=0, hd 0..23, sp 0..15) in f64:

  s(kp) = sum_e q4[hd,e] * K[kh,kp,e]  +  dot16(r[hd], rel_bias[POS-kp])
  m = max s ; l = sum exp(s-m) ; acc[e] = sum exp(s-m) * V[kh,kp,e]
  pm[0,hd,sp]=m ; pl[0,hd,sp]=l ; po[0,hd,sp,lane,j]=acc[lane*4+j]
  splits sp 16..63 inactive -> expected sentinel.

q4 = q_raw * f32(0.08838834764831843) (the kernel's f32 constant, widened).
kh = hd // 3 (GQA 3:1; kernel loads KV head %kh with hd = kh*3+wave).
Splits: n_keys=128, s_eff=16, chunk=8 -> keys [8sp, 8sp+8), one page each.

Corruption flags (negative controls; each must make the comparison FAIL):
  --corrupt scb      : drop the pool*16384 side-arena base
  --corrupt block0   : always read block 0's scale
  --corrupt vplane   : read V scales from the K plane
  --corrupt head     : read head 0's scale for every head

Writes expected.npz (f64 pm/pl/po + sentinel masks) and expected_f32/*.raw.
"""
import argparse
import json
import os
import struct

import numpy as np

QSCALE = np.float32(0.08838834764831843)
SENT32 = np.uint32(0x5A5A5A5A)


def e4m3_decode(b):
    b = np.asarray(b, dtype=np.uint8).astype(np.uint16)
    s = np.where(b & 0x80, -1.0, 1.0)
    e = (b >> 3) & 0xF
    m = b & 0x7
    return np.where(e == 0, m.astype(np.float64) * 2.0**-9,
                    (1.0 + m / 8.0) * np.power(2.0, e.astype(np.float64) - 7.0)) * s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--corrupt", choices=["none", "scb", "block0", "vplane", "head"], default="none")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    d = a.rundir
    out = a.out or d
    man = json.load(open(os.path.join(os.path.dirname(os.path.abspath(d)), "manifest.json")))
    P = man["params"]
    POOL, POS, SCB = P["pool"], P["pos"], P["scb"]
    variant = json.load(open(os.path.join(d, "spec.json")))["_meta"]["variant"]
    fp8 = variant == "fp8"

    q = np.fromfile(os.path.join(d, "q_in.raw"), dtype=np.float32).reshape(1, 24, 32, 4)
    r = np.fromfile(os.path.join(d, "r_in.raw"), dtype=np.float32).reshape(1, 24, 16)
    rb = np.fromfile(os.path.join(d, "rel_bias.raw"), dtype=np.float32).reshape(1024, 16)
    info = struct.unpack("<4i", open(os.path.join(d, "info.raw"), "rb").read(16))
    assert info[0] == 0 and info[1] == POS and info[2] == 1, info

    n_keys = POS + 1
    s_eff = min(64, (n_keys + 7) // 8)
    chunk = (n_keys + s_eff - 1) // s_eff
    assert s_eff == 16 and chunk == 8, (s_eff, chunk)

    # ---- dequantize ----------------------------------------------------
    # K64/V64: [plane][pos][elem] f64, elem 0..127 per kv head 0..7
    if fp8:
        ar = np.fromfile(os.path.join(d, "arena.raw"), dtype=np.uint8)
        KV = np.zeros((2, POOL, 8, 128), dtype=np.float64)
        for p in range(2):
            for t in range(POOL):
                off = (p * POOL + t) * 1024
                KV[p, t] = e4m3_decode(ar[off:off + 1024].reshape(8, 128))
    else:
        ar = np.fromfile(os.path.join(d, "arena.raw"), dtype=np.uint8)
        scb = 0 if a.corrupt == "scb" else SCB
        KV = np.zeros((2, POOL, 8, 128), dtype=np.float64)
        for p in range(2):
            for t in range(POOL):
                coff = (p * POOL + t) * 1024
                codes = ar[coff:coff + 1024].reshape(8, 128).astype(np.int8).astype(np.float64)
                soff = scb + (p * POOL + t) * 64
                scales = np.frombuffer(ar[soff:soff + 64].tobytes(), dtype="<f2").reshape(8, 4).astype(np.float64)
                if a.corrupt == "block0":
                    scales = np.repeat(scales[:, :1], 4, axis=1)
                if a.corrupt == "head":
                    scales = np.repeat(scales[:1], 8, axis=0)
                blk = np.repeat(scales, 32, axis=1)          # [8, 128] block-per-elem
                KV[p, t] = codes * blk
        if a.corrupt == "vplane":
            # V scales were read from the K plane: redo plane 1 with K-plane offsets
            for t in range(POOL):
                coff = (1 * POOL + t) * 1024
                codes = ar[coff:coff + 1024].reshape(8, 128).astype(np.int8).astype(np.float64)
                soff = scb + (0 * POOL + t) * 64
                scales = np.frombuffer(ar[soff:soff + 64].tobytes(), dtype="<f2").reshape(8, 4).astype(np.float64)
                KV[1, t] = codes * np.repeat(scales, 32, axis=1)

    # ---- attention ------------------------------------------------------
    q4 = (q.astype(np.float64) * np.float64(QSCALE))          # [1,24,32,4]
    pm = np.full((1, 24, 64), np.nan)
    pl = np.full((1, 24, 64), np.nan)
    po = np.full((1, 24, 64, 32, 4), np.nan)
    for hd in range(24):
        kh = hd // 3
        qh = q4[0, hd].reshape(128)                            # elem order lane*4+j == e
        for sp in range(s_eff):
            ks, ke = sp * chunk, min((sp + 1) * chunk, n_keys)
            ss = np.empty(ke - ks)
            for i, kp in enumerate(range(ks, ke)):
                sq = float(np.dot(qh, KV[0, kp, kh]))
                dist = POS - kp
                assert 0 <= dist < 1024
                rr = float(np.dot(r[0, hd].astype(np.float64), rb[dist].astype(np.float64)))
                ss[i] = sq + rr
            m = float(np.max(ss))
            w = np.exp(ss - m)
            l = float(np.sum(w))
            acc = np.zeros(128)
            for i, kp in enumerate(range(ks, ke)):
                acc += w[i] * KV[1, kp, kh]
            pm[0, hd, sp] = m
            pl[0, hd, sp] = l
            po[0, hd, sp] = acc.reshape(32, 4)

    os.makedirs(out, exist_ok=True)
    np.savez(os.path.join(out, "expected.npz"), pm=pm, pl=pl, po=po,
             s_eff=np.int64(s_eff), corrupt=a.corrupt)
    os.makedirs(os.path.join(out, "expected_f32"), exist_ok=True)
    pm.astype(np.float32).tofile(os.path.join(out, "expected_f32", "pm.raw"))
    pl.astype(np.float32).tofile(os.path.join(out, "expected_f32", "pl.raw"))
    po.astype(np.float32).tofile(os.path.join(out, "expected_f32", "po.raw"))
    print(f"oracle: variant={variant} corrupt={a.corrupt} s_eff={s_eff} "
          f"pm range [{np.nanmin(pm):.6g}, {np.nanmax(pm):.6g}] "
          f"pl range [{np.nanmin(pl):.6g}, {np.nanmax(pl):.6g}] -> {out}")


if __name__ == "__main__":
    main()