#!/usr/bin/env python3
"""Independent f64 attention oracle for the kv6 (6-bit g16) reader differential,
R1 arm g_ink_attn_direct (kv6-apu-port-fix-20261219/out/llm.int6g16.loom, sha 4dd2db53...).

Decode is the DOCUMENTED 6-bit g16 layout, implemented from the spec text
(kv6-unpack-proto-20261218/REPORT.md section 1 / oracle.py), never from the
kernel body: per 12-byte group, low4 nibbles in bytes 0..7 (byte i low = code i,
high = code i+8), high2 bits in bytes 8..11 (byte j bits[1:0]=code j,
[3:2]=code j+4, [5:4]=code j+8, [7:6]=code j+12), u = low4 | (high2<<4),
value = (u-32) * f32(f16 scale), offset-binary. Scale = scb + (plane*pool +
slot)*128 + h*16 + g*2, scb = pool*12288; code = (plane*pool + slot)*768 +
h*96 + g*12; slot = page_map[pos//16]*16 + pos%16 (g_kv_offset8 /
g_kv_offset8s, read out of the program as contract, not as decode).

Attention is the kernel's contract, re-derived independently:
  q4 = f32(q_raw * f32(0.08838834764831843)) in f64
  for kp in [w_low, pos]: s = q4.K[kp] (+ dot(r, rel_bias[pos-kp]) when
  pos-kp < 1024); online softmax seeded m = sinks[t,hd], l = 1.0, acc = 0;
  out = (acc/l) * logistic(gate[t,hd,lane,j]).
Verified against the kernel body at kernel_body_direct.gir.

--corrupt MODE (negative controls): remaps ONE oracle input so the comparison
against the clean kernel output must FAIL. Modes:
  vplane   V dequantized from the K plane (plane 0) instead of plane 1
  group0   scale of group (g+1)%8 used for group g (scale addressing)
  scb      scale base 0 (scb ignored)
  sink     sinks read from hd+1 mod 24
  layer0   KV decoded from planes 0/1 (a reader that ignores the %layer argument)
--out DIR writes expected_{f32/,}.npz/raw into DIR (default: the rundir).

Writes expected_f32/out.raw (float32, kernel layout [T,24,32,4]) + expected.npz.
"""
import argparse
import json
import os
import struct

import numpy as np

QSCALE = np.float32(0.08838834764831843)


def unpack_group(b):
    """12 documented layout bytes -> 16 codes (independent of the packer)."""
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


def dequant(ar, POOL, SCB, mp, base_plane, corrupt=None):
    """KV[plane-relative][pos][head][elem] f64 for the K and V plane of `layer`."""
    if corrupt == "layer0":
        base_plane = 0            # a reader that ignores the %layer argument reads KV planes 0/1
    KV = np.zeros((2, POOL, 8, 128), dtype=np.float64)
    for p in range(2):
        p_eff = base_plane if (corrupt == "vplane" and p == 1) else base_plane + p
        for t in range(POOL):
            page = t // 16
            slot = mp[page] * 16 + t % 16
            base = (p_eff * POOL + slot) * 768
            sbase = (0 if corrupt == "scb" else SCB) + ((base_plane + p) * POOL + slot) * 128
            for h in range(8):
                for g in range(8):
                    u = unpack_group(bytes(ar[base + h * 96 + g * 12: base + h * 96 + g * 12 + 12]))
                    gs = (g + 1) % 8 if corrupt == "group0" else g
                    d16 = np.frombuffer(bytes(ar[sbase + h * 16 + gs * 2: sbase + h * 16 + gs * 2 + 2]), dtype="<f2")[0]
                    d32 = np.float64(np.float32(d16))
                    KV[p, t, h, g * 16:(g + 1) * 16] = (u.astype(np.float64) - 32.0) * d32
    return KV


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--corrupt", choices=["vplane", "group0", "scb", "sink", "layer0"], default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    d = os.path.abspath(a.rundir)
    man = json.load(open(os.path.join(d, "manifest.json")))
    P = man["params"]
    POOL, TOKENS, SCB = P["pool"], P["tokens"], P["scb"]
    BASE_PLANE = P["base_plane"]
    outdir = os.path.abspath(a.out) if a.out else d
    os.makedirs(outdir, exist_ok=True)

    info = struct.unpack(f"<{4 * TOKENS}i", open(os.path.join(d, "info.raw"), "rb").read())
    rows = [info[4 * t + 0] for t in range(TOKENS)]
    pos = [info[4 * t + 1] for t in range(TOKENS)]
    live = [info[4 * t + 2] for t in range(TOKENS)]
    origins = open(os.path.join(d, "origins.raw"), "rb").read()
    map_origin = struct.unpack("<q", origins[32:40])[0]
    nblocks = (len(origins) - map_origin) // 4
    mp = struct.unpack(f"<{nblocks}i", origins[map_origin:])

    ar = np.fromfile(os.path.join(d, "arena.raw"), dtype=np.uint8)
    q = np.fromfile(os.path.join(d, "q_in.raw"), dtype=np.float32).reshape(TOKENS, 24, 32, 4)
    r = np.fromfile(os.path.join(d, "r_in.raw"), dtype=np.float32).reshape(TOKENS, 24, 16)
    rb = np.fromfile(os.path.join(d, "rel_bias.raw"), dtype=np.float32).reshape(1024, 16)
    sinks = np.fromfile(os.path.join(d, "sinks.raw"), dtype=np.float32).reshape(TOKENS, 24)
    gate = np.fromfile(os.path.join(d, "gate.raw"), dtype=np.float32).reshape(TOKENS, 24, 32, 4)

    KV = dequant(ar, POOL, SCB, mp, BASE_PLANE, a.corrupt)

    out = np.zeros((TOKENS, 24, 32, 4), dtype=np.float32)
    w_low_all = []
    for t in range(TOKENS):
        n_keys = pos[t] + 1
        w_low = max(0, pos[t] - 1023) if P["sliding"] else 0
        w_low_all.append(w_low)
        assert len(mp) * 16 >= n_keys, "pool too small for the fixture (AGENTS 4: pool >= max_slot+1)"
        for hd in range(24):
            kh = hd // 3
            if not live[t]:
                continue                       # kernel stores zeros on the live=0 path
            sk = sinks[t, (hd + 1) % 24] if a.corrupt == "sink" else sinks[t, hd]
            q4 = (q[t, hd].reshape(128).astype(np.float32) * QSCALE).astype(np.float64)
            r16 = r[t, hd].astype(np.float64)
            m, l, acc = float(sk), 1.0, np.zeros(128, dtype=np.float64)
            for kp in range(w_low, pos[t] + 1):
                dist = pos[t] - kp
                s = float(np.dot(q4, KV[0, kp, kh]))
                if 0 <= dist < 1024:
                    s += float(np.dot(r16, rb[dist].astype(np.float64)))
                nm = max(m, s)
                al = np.exp(m - nm)
                l = l * al
                acc = acc * al
                pv = np.exp(s - nm)
                l = l + pv
                acc = acc + pv * KV[1, kp, kh]
                m = nm
            att = acc / l
            sig = 1.0 / (1.0 + np.exp(-gate[t, hd].astype(np.float64)))
            out[t, hd] = (att.reshape(32, 4) * sig).astype(np.float32)

    os.makedirs(os.path.join(outdir, "expected_f32"), exist_ok=True)
    out.astype(np.float32).tofile(os.path.join(outdir, "expected_f32", "out.raw"))
    np.savez(os.path.join(outdir, "expected.npz"), out=out,
             pos=np.array(pos), rows=np.array(rows), live=np.array(live),
             w_low=np.array(w_low_all), corrupt=str(a.corrupt))
    nz = out.view(np.uint32)
    print(f"oracle direct corrupt={a.corrupt}: layer={P['layer']} base_plane={BASE_PLANE} "
          f"pos={pos} live={live} w_low={w_low_all} "
          f"out range [{out.min():.6g}, {out.max():.6g}] n_zero={int((nz == 0).sum())} -> {outdir}")


if __name__ == "__main__":
    main()