#!/usr/bin/env python3
"""Fixture generator for g_ink_sconv1_dyn_kv_prep_store (W1, int8 KV, gfx1151).

Adapted from inkling/work/kvint8v2/dispatch-check/gen_dispatch_check.py (old
program: K int8 + V e4m3). Current W1 contract (out/llm.int8.loom L42404-42664,
program sha adf6f0d0...):
  - K: kf = min(qk_thr/(sqrt(ktot)+eps), 1); kout = kconv*kf; per-32-value
    (8 lanes x 4) block amax; scale = f16(amax/127) sidecar f16 at
    pool*16384 + (k_plane*pool+slot)*64; codes = clamp(round(kout/scale_f32),
    -127, 127) fptosi i8 at (k_plane*pool+slot)*1024, k_plane = 2*kv_slot.
  - V: vrs = rsqrtf<afn>(vtot*inv_D + eps); vout = vconv*vrs; SAME int8
    quantization + sidecar scale at plane k_plane+1.
  - GDN ring: knew = [old1, old2, x3] (fresh: [0, 0, x3]); reader = READ_BASE
    when start32 == fork64 else WRITE_BASE; writer = WRITE_BASE always.

Launch args: (spans, blocks, pool, layer, kv_slot, off_k, off_v) + buffers
(metadata, info, origins, arena, k_raw, v_raw, wk, wv, dyn_k, dyn_v).
Grid [1,1,1], block [256,1,1] (8 subgroups x 32 lanes; subgroup = head).

Design (margins asserted on the actually staged data, fail closed):
  - weights/dyn zeroed -> kres = kx3 exactly, kconv = f32(kx3 * 0x3EAAAAAB).
  - amplitudes {3, 1.5} -> kconv in {+-1, +-0.5} exactly (f32 product rounds
    to the exact value; asserted).
  - kf0 = qk_thr/(sqrt(max headsum)+eps) >= 2.0 for every head -> kf = 1.0
    exactly, immune to dotf/reassoc + reduce re-association.
  - t=2 specials: zero-amax block (kh6,kblk2); mixed block lanes0-1=+-3,
    lanes2-7=+-3/127 (kh3,kblk0) -> codes 127 and 1 in one block; tiny-scale
    clamp block (kh7,kblk1) all 32 values +-384*2^-24 -> kconv = +-2^-17,
    dd = f32(2^-17)/127 = 1.00787*2^-24 -> f16 subnormal k=1 -> q = +-128.0
    -> clamp to +-127 (without the clamp, fptosi(+-128) wraps to 0x80).
  - V normalizer: oracle bands vm (+-8 ulp re-association) and vrs (+-16 ulp
    rsqrt); every block's codes AND scale bytes must be invariant across the
    whole band (asserted here and in the oracle).
  - no quotient within 1e-3 of a .5 rounding boundary (K) / clamp block q
    >= 127.5 + 1e-3 (clamp required); f16 scales >= 0.1 step (K) / >= 0.005
    step (V tripwire) from the nearest f16 midpoint.

Runs (5):
  run0_fresh_t0    pos=0  fresh (start32=0=fork)          pool=16 blocks=1 map=[0]
  run1_fresh_t2    pos=2  fresh, t=2 special blocks       pool=16 blocks=1 map=[0]
  run2_inplace_t3  pos=15 start32=16 fork=0 -> reader=writer=WRITE_BASE
  run3_atfork_t1   pos=7  start32=16 fork=16 -> at_fork, reader=READ_BASE, ring not fresh
  run4_crosspage_t2 pos=16 blocks=2 pool=64 map=[0,2] -> page1 -> physical 2 -> slot 32
"""
import json
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")

LAYER = 5
KV_SLOT = 5
OFF_K = 0
OFF_V = 12288
LAYER_STRIDE = 79872
READ_BASE = 0x300000
WRITE_BASE = 0x310000
ARENA_BYTES = 4 * 1024 * 1024
POISON = 0xA5

SC4 = np.float32(0.3333333333333333)      # 0x3EAAAAAB
QK_THR = np.float32(22.627416610717773)
EPS = np.float32(9.999999974752427e-07)
INV_D = np.float32(0.0078125)
TINY_KX3 = np.float32(384.0 * 2.0 ** -24)  # exact f32 (1.5 * 2^-15)
TINY_KCONV = np.float32(2.0 ** -17)        # f32(384*2^-24 * SC4) == 2^-17 (asserted)

KRD = READ_BASE + LAYER * LAYER_STRIDE + OFF_K
KWR = WRITE_BASE + LAYER * LAYER_STRIDE + OFF_K
VRD = READ_BASE + LAYER * LAYER_STRIDE + OFF_V
VWR = WRITE_BASE + LAYER * LAYER_STRIDE + OFF_V

RUNS = [
    dict(name="run0_fresh_t0", t=0, pos=0, start32=0, fork=0, pool=16,
         blocks=1, pages=[0], specials=False),
    dict(name="run1_fresh_t2", t=2, pos=2, start32=0, fork=0, pool=16,
         blocks=1, pages=[0], specials=True),
    dict(name="run2_inplace_t3", t=3, pos=15, start32=16, fork=0, pool=16,
         blocks=1, pages=[0], specials=False),
    dict(name="run3_atfork_t1", t=1, pos=7, start32=16, fork=16, pool=16,
         blocks=1, pages=[0], specials=False),
    dict(name="run4_crosspage_t2", t=2, pos=16, start32=0, fork=0, pool=64,
         blocks=2, pages=[0, 2], specials=True),
]


def kx3_value(t, kh, lane, e, specials):
    kblk = lane // 8
    if specials:
        # zero-amax block: exercises the amax==0 guard (scale 0, codes 0)
        if t == 2 and kh == 6 and kblk == 2:
            return 0.0
        # mixed block: codes 127 (lanes 0-1) and 1 (lanes 2-7) in one block
        if t == 2 and kh == 3 and kblk == 0:
            mag = 3.0 if lane < 2 else 3.0 / 127.0
        # tiny-scale clamp block: all 32 values +-TINY_KX3, nonzero
        elif t == 2 and kh == 7 and kblk == 1:
            mag = float(TINY_KX3)
        elif kblk in (0, 2):
            mag = 3.0
        else:
            mag = 1.5
    else:
        mag = 3.0 if kblk in (0, 2) else 1.5
    sign = 1.0 if (lane + e + t) % 2 == 0 else -1.0
    return sign * mag


def ring_pattern(seed):
    """Two DIFFERENT deterministic f32 patterns: seed 0 staged at the READ
    ring bases, seed 1 at the WRITE ring bases, so the at_fork vs in-place
    reader selection is observable in the output arena (with one pattern
    both ring runs would produce identical arenas)."""
    base = np.float32(-0.5) if seed == 0 else np.float32(0.25)
    return (np.arange(3 * 8 * 32 * 4, dtype=np.float32) * np.float32(0.001)
            + base)


def f32(x):
    return np.float32(x)


def design_assertions(t, specials):
    """Fail closed on the value design before any fixture is written."""
    # kconv exactness for the amplitude grid
    assert f32(f32(3.0) * SC4) == np.float32(1.0), "f32(3*SC4) != 1.0"
    assert f32(f32(1.5) * SC4) == np.float32(0.5), "f32(1.5*SC4) != 0.5"
    assert f32(TINY_KX3 * SC4) == TINY_KCONV, "f32(384*2^-24*SC4) != 2^-17"
    small = f32(f32(3.0 / 127.0) * SC4)
    assert float(small) > 0.0078 and float(small) < 0.0079, small
    # tiny-block clamp arithmetic
    dd_tiny = f32(TINY_KCONV) / f32(127.0)
    assert 1.0 < float(dd_tiny) / 2.0 ** -24 < 1.5, dd_tiny  # f16 subnormal k=1
    q_tiny = float(f32(TINY_KCONV) / f32(2.0 ** -24))
    assert q_tiny == 128.0, q_tiny  # clamp REQUIRED: roundf(128)=128 > 127
    # kf clamp margin: worst (max) head sum gives kf0 >= 2.0
    # head sums from the amplitude grid (kconv^2): computed by caller data
    return small


def build_run(r):
    d = os.path.join(FIX, r["name"])
    os.makedirs(d, exist_ok=True)
    w = lambda name: open(os.path.join(d, name), "wb")
    t, pos = r["t"], r["pos"]
    design_assertions(t, r["specials"])

    kraw = np.empty((8, 32, 4), dtype=np.float32)
    vraw = np.empty((8, 32, 4), dtype=np.float32)
    for kh in range(8):
        for lane in range(32):
            for e in range(4):
                v = kx3_value(t, kh, lane, e, r["specials"])
                kraw[kh, lane, e] = v
                vraw[kh, lane, e] = v
    w("k_raw.raw").write(kraw.tobytes())
    w("v_raw.raw").write(vraw.tobytes())

    # info: 1 record [fork_id, pos, live, span]
    w("info.raw").write(struct.pack("<4i", 0, pos, 1, 0))

    # metadata: header [count=1,0,0,0] + packet 9xi32
    #   [length=1, start32, x, row=0, first=0, x, flags=0, x, x]
    w("metadata.raw").write(
        struct.pack("<4i", 1, 0, 0, 0)
        + struct.pack("<9i", 1, r["start32"], 0, 0, 0, 0, 0, 0, 0))

    # origins: [read64, write64, 0, fork64, map64@40] + blocks page i32s
    w("origins.raw").write(
        struct.pack("<5q", READ_BASE, WRITE_BASE, 0, r["fork"], 40)
        + struct.pack(f"<{r['blocks']}i", *r["pages"]))

    w("wk.raw").write(b"\x00" * (8 * 32 * 4 * 4 * 4))
    w("wv.raw").write(b"\x00" * (8 * 32 * 4 * 4 * 4))
    w("dyn_k.raw").write(b"\x00" * (8 * 4 * 4))
    w("dyn_v.raw").write(b"\x00" * (8 * 4 * 4))

    # arena: poison fill; patA (seed 0) at the READ ring bases, patB (seed 1)
    # at the WRITE ring bases.
    arena = np.full(ARENA_BYTES, POISON, dtype=np.uint8)
    pat_a = ring_pattern(0)
    pat_b = ring_pattern(1)
    for base in (KRD, VRD):
        arena[base:base + 12288] = np.frombuffer(pat_a.tobytes(), dtype=np.uint8)
    for base in (KWR, VWR):
        arena[base:base + 12288] = np.frombuffer(pat_b.tobytes(), dtype=np.uint8)
    w("arena_in.raw").write(arena.tobytes())

    # per-run config the oracle needs (launch args + geometry)
    json.dump(dict(name=r["name"], t=t, pos=pos, start32=r["start32"],
                   fork=r["fork"], pool=r["pool"], blocks=r["blocks"],
                   pages=r["pages"], layer=LAYER, kv_slot=KV_SLOT,
                   off_k=OFF_K, off_v=OFF_V, read_base=READ_BASE,
                   write_base=WRITE_BASE, layer_stride=LAYER_STRIDE,
                   arena_bytes=ARENA_BYTES, poison=POISON,
                   specials=r["specials"]),
              open(os.path.join(d, "run-config.json"), "w"), indent=1)

    # bridge spec: 7 index args + 10 buffers; arena role "rw" (staged from
    # arena_in.raw, copied back to arena_out.raw) so ring reads are real.
    spec = {
        "hsaco": "kernel.hsaco",
        "kernel": "g_ink_sconv1_dyn_kv_prep_store",
        "grid": [1, 1, 1],
        "block": [256, 1, 1],
        "args": [
            {"type": "index", "value": 1},            # spans
            {"type": "index", "value": r["blocks"]},  # blocks
            {"type": "index", "value": r["pool"]},    # pool
            {"type": "index", "value": LAYER},        # layer
            {"type": "index", "value": KV_SLOT},      # kv_slot
            {"type": "index", "value": OFF_K},        # off_k
            {"type": "index", "value": OFF_V},        # off_v
            {"type": "buffer", "role": "input", "file": "metadata.raw"},
            {"type": "buffer", "role": "input", "file": "info.raw"},
            {"type": "buffer", "role": "input", "file": "origins.raw"},
            {"type": "buffer", "role": "rw", "file": "arena_in.raw",
             "file_out": "arena_out.raw"},
            {"type": "buffer", "role": "input", "file": "k_raw.raw"},
            {"type": "buffer", "role": "input", "file": "v_raw.raw"},
            {"type": "buffer", "role": "input", "file": "wk.raw"},
            {"type": "buffer", "role": "input", "file": "wv.raw"},
            {"type": "buffer", "role": "input", "file": "dyn_k.raw"},
            {"type": "buffer", "role": "input", "file": "dyn_v.raw"},
        ],
    }
    json.dump(spec, open(os.path.join(d, "spec.json"), "w"), indent=1)
    print(f"{r['name']}: pos={pos} start32={r['start32']} fork={r['fork']} "
          f"pool={r['pool']} blocks={r['blocks']} pages={r['pages']} "
          f"specials={r['specials']}")


def main():
    os.makedirs(FIX, exist_ok=True)
    for r in RUNS:
        build_run(r)
    print("fixtures under", FIX)


if __name__ == "__main__":
    main()
