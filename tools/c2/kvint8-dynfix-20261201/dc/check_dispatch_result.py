#!/usr/bin/env python3
"""Byte-exact oracle for the g_ink_sconv1_dyn_kv_prep_store dispatch check.

Single-token kernel: each run processes the one token at info[0] / k_raw[0]
and does one GDN ring step. The oracle recomputes every write from the
staged inputs (same IEEE operations the kernel performs) and compares the
read-back 4 MiB arena byte-for-byte against input-arena + expected writes:

  K pool plane  : arena[(kv_slot*2*POOL + slot)*1024 .. +1024]
                  patched: int8 codes | legacy: e4m3 (negative control)
  K sidecar     : arena[POOL*16384 + (kv_slot*2*POOL + slot)*64 .. +64],
                  8 heads x 4 blocks x f16, little-endian (patched only)
  V pool plane  : arena[((kv_slot*2+1)*POOL + slot)*1024 .. +1024], e4m3
  GDN rings     : knew = [old1, old2, x3]  (in-place, start32 != fork64)
                   knew = [0,    0,    x3]  (fresh,      start32 == 0)
                   old_i = the pattern staged at slot i of the reader base

Determinism margins (asserted on the actual staged data, not assumed):
  kf = min(qk_thr/sqrt(headsum+eps), 1) > 2.0 for every head (clamp exact);
  no kout/kdf within 1e-3 of a .5 rounding boundary (covers even an
  approximate v_div_f32 lowering of divf);
  every f16 scale >= 0.1 f16 step from the nearest f16 midpoint;
  e4m3 V bucket stable under +-16 ulp rsqrtf<afn> error.
"""
import json
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")

POOL = 16
LAYER = 5
KV_SLOT = 0
OFF_K = 0
OFF_V = 12288
LAYER_STRIDE = 79872
READ_BASE = 0x300000
WRITE_BASE = 0x310000
ARENA_BYTES = 4 * 1024 * 1024

KRD = READ_BASE + LAYER * LAYER_STRIDE + OFF_K
KWR = WRITE_BASE + LAYER * LAYER_STRIDE + OFF_K
VRD = READ_BASE + LAYER * LAYER_STRIDE + OFF_V
VWR = WRITE_BASE + LAYER * LAYER_STRIDE + OFF_V

QK_THR = np.float32(22.627416610717773)
SC4 = np.float32(0.3333333333333333)
EPS = np.float32(9.999999974752427e-07)
INV_D = np.float32(0.0078125)
ONE_ULP_F32 = float(np.spacing(np.float32(1.0)))

RUNS = ["run0_fresh_t0", "run1_fresh_t1", "run2_fresh_t2",
        "run3_fresh_t3", "run4_inplace_t3"]


def e4m3_byte(x):
    """RTNE f32 -> e4m3 (1 sign, 4 exp bias 7, 3 mantissa, no inf, subnorm 2^-9)."""
    import math
    v = float(x)
    sign = 0x80 if math.copysign(1.0, v) < 0 else 0
    v = abs(v)
    if v == 0.0:
        return sign
    if v < 2.0 ** -6:  # subnormal range [2^-9, 2^-6): value = mi * 2^-9, mi 0..7
        mi = int(np.round(v / 2.0 ** -9))
        if mi == 8:  # tie up to the smallest normal, 2^-6 = 0x08
            return sign | 0x08
        assert mi < 8, f"subnormal overflow {v}"
        return sign | (mi & 7)
    import math
    E = math.floor(math.log2(v)) + 7
    m = v / 2.0 ** (E - 7) - 1.0
    mi = int(np.round(m * 8.0))
    if mi == 8:
        mi = 0
        E += 1
    assert E <= 15 and mi <= 7, f"e4m3 out of range for {v}"
    return sign | (E << 3) | mi


for _v, _b in ((1.0, 0x38), (1.25, 0x3A), (0.5, 0x30), (0.625, 0x32),
               (2.0, 0x40), (448.0, 0x7E), (-1.0, 0xB8), (0.0, 0x00),
               (-0.0, 0x80), (2.0 ** -6, 0x08), (1 * 2 ** -9, 0x01),
               (6 * 2 ** -9, 0x06), (7 * 2 ** -9, 0x07),
               (4.5 * 2 ** -9, 0x04), (5.5 * 2 ** -9, 0x06)):
    assert e4m3_byte(np.float32(_v)) == _b, (float(_v), e4m3_byte(np.float32(_v)), _b)


def f16_midpoint_dist_rel(dd):
    """Distance (in f16 steps) from f32 value dd to the nearest f16 midpoint."""
    d16 = float(np.float16(dd))
    hi16 = float(np.nextafter(np.float16(d16), np.float16(np.inf)))
    lo16 = float(np.nextafter(np.float16(d16), np.float16(-np.inf)))
    steps = hi16 - lo16
    return min(abs(dd - (d16 + hi16) / 2.0), abs(dd - (d16 + lo16) / 2.0)) / steps


def e4m3_robust(vconv, vm):
    """e4m3 byte of vout = f32(vconv * rsqrt(vm)) under +-16 ulp rsqrt error.
    (The 16 ulp band also absorbs f32 reassociation of the kernel's
    dotf|reassoc + subgroup.reduce sum that produces vm.)"""
    r = np.float32(np.sqrt(1.0 / float(vm)))
    outs = []
    for f in (r,
              r * (np.float32(1.0) - np.float32(16 * ONE_ULP_F32)),
              r * (np.float32(1.0) + np.float32(16 * ONE_ULP_F32))):
        outs.append(e4m3_byte(np.float32(float(vconv) * float(f))))
    return outs[0], len(set(outs)) == 1


def check_run(name, mode, pool=POOL):
    """pool: the %pool launch argument of the store run (slots per K/V
    half-plane); the original single-page dispatch check used 16."""
    d = os.path.join(WORK, name)
    meta = np.fromfile(os.path.join(d, "metadata.raw"), dtype=np.int32)
    info = np.fromfile(os.path.join(d, "info.raw"), dtype=np.int32)
    origins = np.fromfile(os.path.join(d, "origins.raw"), dtype=np.uint8)
    kraw = np.fromfile(os.path.join(d, "k_raw.raw"), dtype=np.float32).reshape(8, 32, 4)
    vraw = np.fromfile(os.path.join(d, "v_raw.raw"), dtype=np.float32).reshape(8, 32, 4)
    pat = (np.arange(3 * 8 * 32 * 4, dtype=np.float32) * np.float32(0.001)
           - np.float32(0.5))
    arena_in = np.fromfile(os.path.join(d, "arena_in.raw"), dtype=np.uint8)
    arena_got = np.fromfile(os.path.join(d, "arena.raw"), dtype=np.uint8)
    assert len(arena_in) == ARENA_BYTES and len(arena_got) == ARENA_BYTES

    pos = int(info[1])
    start32 = int(meta[5])            # packet field 1 (header is 4 i32)
    read64, write64, _z, fork64, map64 = struct.unpack("<5q", origins[:40])
    n_pages = pos // 16 + 1
    if len(origins) < 40 + 4 * n_pages:
        raise SystemExit(f"ORIGINS_TOO_SHORT {name}: need {n_pages} page "
                         f"entries for pos={pos}, file has "
                         f"{(len(origins) - 40) // 4}")
    pages = struct.unpack(f"<{n_pages}i", origins[40:40 + 4 * n_pages])
    page = pages[pos // 16]
    assert int(meta[0]) == 1 and int(meta[4]) == 1, "metadata count/length"

    at_fork = (start32 == fork64)
    fresh = (start32 == 0)
    reader = READ_BASE + LAYER * LAYER_STRIDE if at_fork else (WRITE_BASE + LAYER * LAYER_STRIDE)
    writer = WRITE_BASE + LAYER * LAYER_STRIDE
    slot = page * 16 + (pos % 16)

    kplane = (KV_SLOT * 2 + 0) * pool + slot
    vplane = (KV_SLOT * 2 + 1) * pool + slot
    k_off = kplane * 1024
    v_off = vplane * 1024
    s_off = pool * 16384 + (KV_SLOT * 2 + 0) * pool * 64 + slot * 64

    # ---- margins on the actual data ------------------------------------------
    failures = []
    margins = {}
    kconv = kraw * SC4          # f32 product, exactly as the kernel computes
    vconv = vraw * SC4
    headsums = []
    for kh in range(8):
        s = float(np.sum(kconv[kh].astype(np.float64) ** 2))
        headsums.append(s)
    worst = max(headsums)
    kf0 = float(QK_THR) / (float(np.float32(np.sqrt(worst))) + float(EPS))
    margins["kf_clamp_ratio_worst_head"] = round(kf0, 4)
    if kf0 < 2.0:
        failures.append(f"kf0={kf0} not safely > 1 (need exact clamp to 1.0)")

    min_half = 1.0
    f16_min = 1.0
    amaxes = set()
    for kh in range(8):
        for kblk in range(4):
            blk = kconv[kh, kblk * 8:(kblk + 1) * 8].reshape(-1).astype(np.float64)
            amax = float(np.max(np.abs(blk)))
            amaxes.add(amax)
    for amax in amaxes:
        if amax == 0.0:
            continue
        dd = float(np.float32(amax) / np.float32(127.0))
        d16f = float(np.float16(dd))
        kdf = np.float32(d16f)
        f16_min = min(f16_min, f16_midpoint_dist_rel(dd))
        for v in np.unique(kconv.reshape(-1)):
            v = float(np.float32(v))
            if v == 0.0:
                continue
            x = v / float(kdf)
            min_half = min(min_half, abs(x - np.floor(x) - 0.5))
    margins["min_dist_to_half"] = round(min_half, 6)
    margins["min_f16_midpoint_dist_steps"] = round(f16_min, 4)
    if min_half < 1e-3:
        failures.append(f"kout/kdf within 1e-3 of a .5 rounding boundary: {min_half}")
    if f16_min < 0.1:
        failures.append(f"f16 scale within 0.1 step of a midpoint: {f16_min}")

    # ---- expected writes -------------------------------------------------------
    arena_exp = arena_in.copy()
    kbytes = bytearray(1024)
    vbytes = bytearray(1024)
    sbytes = bytearray(64)
    # per-head V normalizer: vm = f32(sum(vconv^2) * INV_D) + EPS, computed
    # from the staged data. The kernel's dotf|reassoc + subgroup.reduce may
    # reassociate the f32 sum; the e4m3_robust +-16 ulp band covers that.
    vm_per_head = []
    for kh in range(8):
        vsq = float(np.sum(vconv[kh].astype(np.float64) ** 2))
        assert 0.0 <= vsq < 1000.0, vsq
        vm_per_head.append(np.float32(vsq) * INV_D + EPS)
    for kh in range(8):
        for kblk in range(4):
            blk = kconv[kh, kblk * 8:(kblk + 1) * 8].reshape(-1)  # f32 [32]
            amax = float(np.max(np.abs(blk)))
            if amax == 0.0:
                d16 = np.float16(0.0)
                q = np.zeros(32, dtype=np.int32)
            else:
                dd = np.float32(amax) / np.float32(127.0)
                d16 = np.float16(dd)
                kdf = float(np.float32(d16))
                q = np.round(blk.astype(np.float64) / kdf).astype(np.int32)
            if int(np.max(np.abs(q))) > 127:
                failures.append(f"kh={kh} blk={kblk}: q out of int8 range: {np.max(np.abs(q))}")
            sbytes[kh * 8 + kblk * 2: kh * 8 + kblk * 2 + 2] = struct.pack("<e", float(d16))
            for i in range(32):
                l = kblk * 8 + (i // 4)
                e = i % 4
                off = kh * 128 + l * 4 + e
                if mode == "patched":
                    kbytes[off] = int(q[i]) & 0xFF
                else:
                    kbytes[off] = e4m3_byte(np.float32(blk[i]))  # legacy: e4m3(kout=kconv)
                vb, ok = e4m3_robust(float(vconv[kh, l, e]), vm_per_head[kh])
                vbytes[off] = vb
                if not ok:
                    failures.append(f"e4m3 V not robust kh={kh} l={l} e={e}")

    arena_exp[k_off:k_off + 1024] = np.frombuffer(bytes(kbytes), dtype=np.uint8)
    arena_exp[v_off:v_off + 1024] = np.frombuffer(bytes(vbytes), dtype=np.uint8)
    if mode == "patched":
        arena_exp[s_off:s_off + 64] = np.frombuffer(bytes(sbytes), dtype=np.uint8)

    # GDN rings: writer base, [slot0, slot1, slot2] each 4096 B
    old1 = pat[1 * 1024:2 * 1024]
    old2 = pat[2 * 1024:3 * 1024]
    zero32 = np.zeros(1024, dtype=np.float32)
    for base, cur in ((KWR, kraw), (VWR, vraw)):
        s0 = zero32 if fresh else old1
        s1 = zero32 if fresh else old2
        arena_exp[base:base + 4096] = np.frombuffer(s0.tobytes(), dtype=np.uint8)
        arena_exp[base + 4096:base + 2 * 4096] = np.frombuffer(s1.tobytes(), dtype=np.uint8)
        arena_exp[base + 2 * 4096:base + 3 * 4096] = np.frombuffer(cur.tobytes(), dtype=np.uint8)

    # ---- compare ---------------------------------------------------------------
    if not np.array_equal(arena_exp, arena_got):
        diff = np.nonzero(arena_exp != arena_got)[0]
        for dd in diff[:12]:
            failures.append(f"arena[0x{int(dd):x}] exp=0x{arena_exp[dd]:02x} got=0x{arena_got[dd]:02x}")
        failures.append(f"differing bytes: {len(diff)} of {ARENA_BYTES}")

    return {
        "run": name, "mode": mode, "pos": pos, "start32": start32,
        "fresh": fresh, "at_fork": at_fork,
        "k_off": hex(k_off), "v_off": hex(v_off), "s_off": hex(s_off),
        "margins": margins,
        "arena_bytes_compared": ARENA_BYTES,
        "verdict": "PASS" if not failures else "FAIL",
        "failures": failures[:24],
    }


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["patched", "legacy"], default="patched")
    ap.add_argument("--out", default=os.path.join(HERE, "dispatch_check.json"))
    a = ap.parse_args()

    recs = [check_run(r, a.mode) for r in RUNS]
    verdict = "PASS" if all(r["verdict"] == "PASS" for r in recs) else "FAIL"
    rec = {"kernel": "g_ink_sconv1_dyn_kv_prep_store", "mode": a.mode,
           "runs": recs, "verdict": verdict}
    with open(a.out, "w") as f:
        json.dump(rec, f, indent=1)
    print(json.dumps(rec, indent=1)[:4000])
    sys.exit(0 if verdict == "PASS" else 1)


if __name__ == "__main__":
    main()
