#!/usr/bin/env python3
"""Dispatch-level check inputs for g_ink_sconv1_dyn_kv_prep_store (int8 K patch).

The kernel is SINGLE-TOKEN per dispatch: no workgroup-id reads, grid is
1x1x1, the one token comes from info[0] and k_raw[0]/v_raw[0] (one token each),
and the GDN ring update is one step: knew = [old1, old2, x3] (or [0, 0, x3]
when the span is fresh, start32 == 0).

Five runs, each its own workdir with a pristine 4 MiB sentinel arena:
  run 0..3 : fresh row (start32=0, fork64=0), token t, pos=t
  run 4    : in-place ring (start32=16 != fork64=0 -> at_fork=false ->
             reader = writer = WRITE_BASE), token 3, pos=15

Input values keep the oracle deterministic (asserted margins in the checker):
  - weights/dynamics zeroed   -> kres = kx3 exactly
  - kx3 amplitudes in {3, 1.5, 3/127, 0} -> kconv = f32(kx3/3) in
    {+-1, +-0.5, ~+-1/127, 0}; kf clamps to exactly 1.0 with > 2x margin
  - run 2, head 3, kblk 0 is mixed (lanes 0-1 at +-3, lanes 2-7 at +-3/127)
    -> one block holds BOTH code 127 and code 1
  - no kout/kdf within 1e-3 of a .5 rounding boundary
  - f16 scale > 0.1 f16 step from the nearest f16 midpoint
  - e4m3 V buckets stable under +-4 ulp rsqrtf<afn> error (V stays on the
    clean {+-3, +-1.5} pattern -> exact 80.0 sum)
"""
import json
import os
import struct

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
FORK_FRESH = 0
ARENA_BYTES = 4 * 1024 * 1024

KRD = READ_BASE + LAYER * LAYER_STRIDE + OFF_K
KWR = WRITE_BASE + LAYER * LAYER_STRIDE + OFF_K
VRD = READ_BASE + LAYER * LAYER_STRIDE + OFF_V
VWR = WRITE_BASE + LAYER * LAYER_STRIDE + OFF_V


def kx3_value(t, kh, lane, e):
    kblk = lane // 8
    # all-zero block: exercises the amax == 0 guard (scale 0, code 0)
    if t == 2 and kh == 6 and kblk == 2:
        return 0.0
    # mixed block: small codes alongside large ones
    if t == 2 and kh == 3 and kblk == 0:
        if lane < 2:
            mag = 3.0
        else:
            mag = 3.0 / 127.0
    elif kblk in (0, 2):
        mag = 3.0
    else:
        mag = 1.5
    sign = 1.0 if (lane + e + t) % 2 == 0 else -1.0
    return sign * mag


def ring_pattern():
    """Deterministic f32 pattern for the staged GDN ring slots."""
    return (np.arange(3 * 8 * 32 * 4, dtype=np.float32) * np.float32(0.001)
            - np.float32(0.5))


RUNS = [
    dict(name="run0_fresh_t0", t=0, pos=0, fresh=True, fork=0),
    dict(name="run1_fresh_t1", t=1, pos=1, fresh=True, fork=0),
    dict(name="run2_fresh_t2", t=2, pos=2, fresh=True, fork=0),
    dict(name="run3_fresh_t3", t=3, pos=3, fresh=True, fork=0),
    # start32=16 != fork64=0 -> at_fork=false -> reader = writer (in-place ring)
    dict(name="run4_inplace_t3", t=3, pos=15, fresh=False, fork=0),
]


def main():
    os.makedirs(WORK, exist_ok=True)
    pat = ring_pattern()
    for r in RUNS:
        d = os.path.join(WORK, r["name"])
        os.makedirs(d, exist_ok=True)
        w = lambda name: open(os.path.join(d, name), "wb")
        t, pos = r["t"], r["pos"]

        kraw = np.empty((8, 32, 4), dtype=np.float32)
        vraw = np.empty((8, 32, 4), dtype=np.float32)
        for kh in range(8):
            for lane in range(32):
                for e in range(4):
                    kraw[kh, lane, e] = kx3_value(t, kh, lane, e)
                    vraw[kh, lane, e] = kx3_value(t, kh, lane, e)
        w("k_raw.raw").write(kraw.tobytes())
        w("v_raw.raw").write(vraw.tobytes())

        # info: 1 record [fork_id, pos, live, span]
        w("info.raw").write(struct.pack("<4i", 0, pos, 1, 0))

        # metadata: header [count=1,0,0,0] + packet
        #   [length=1, start32, x, row=0, first=0, x, flags=0, x, x]
        start32 = 0 if r["fresh"] else 16
        w("metadata.raw").write(
            struct.pack("<4i", 1, 0, 0, 0)
            + struct.pack("<9i", 1, start32, 0, 0, 0, 0, 0, 0, 0))

        # origins: [read64, write64, 0, fork64, map64@40] + 1 page i32 [0]
        w("origins.raw").write(
            struct.pack("<5q", READ_BASE, WRITE_BASE, 0, r["fork"], 40)
            + struct.pack("<i", 0))

        w("wk.raw").write(b"\x00" * (8 * 32 * 4 * 4 * 4))
        w("wv.raw").write(b"\x00" * (8 * 32 * 4 * 4 * 4))
        w("dyn_k.raw").write(b"\x00" * (8 * 4 * 4))
        w("dyn_v.raw").write(b"\x00" * (8 * 4 * 4))

        # arena: sentinel fill; deterministic pattern in the ring regions
        arena = np.full(ARENA_BYTES, 0xA5, dtype=np.uint8)
        for base in (KRD, KWR, VRD, VWR):
            arena[base:base + 12288] = np.frombuffer(pat.tobytes(), dtype=np.uint8)
        w("arena.raw").write(arena.tobytes())
        w("arena_in.raw").write(arena.tobytes())

        spec = {
            "hsaco": "sconv1_dyn.hsaco",
            "kernel": "g_ink_sconv1_dyn_kv_prep_store",
            "grid": [1, 1, 1],
            "block": [256, 1, 1],
            "args": [
                {"type": "index", "value": 1},   # %spans_arg
                {"type": "index", "value": 1},   # %blocks_arg (1 context block)
                {"type": "index", "value": POOL},   # %pool_arg
                {"type": "index", "value": LAYER},  # %layer_arg
                {"type": "index", "value": KV_SLOT},# %kv_slot_arg
                {"type": "index", "value": OFF_K},  # %off_k_arg
                {"type": "index", "value": OFF_V},  # %off_v_arg
                {"type": "buffer", "role": "input", "file": "metadata.raw"},
                {"type": "buffer", "role": "input", "file": "info.raw"},
                {"type": "buffer", "role": "input", "file": "origins.raw"},
                {"type": "buffer", "role": "rw", "file": "arena.raw", "size_bytes": ARENA_BYTES},
                {"type": "buffer", "role": "input", "file": "k_raw.raw"},
                {"type": "buffer", "role": "input", "file": "v_raw.raw"},
                {"type": "buffer", "role": "input", "file": "wk.raw"},
                {"type": "buffer", "role": "input", "file": "wv.raw"},
                {"type": "buffer", "role": "input", "file": "dyn_k.raw"},
                {"type": "buffer", "role": "input", "file": "dyn_v.raw"},
            ],
        }
        with open(os.path.join(d, "spec.json"), "w") as f:
            json.dump(spec, f, indent=1)
        print(r["name"], f"pos={pos} start32={start32} fork={r['fork']}")
    print("workdirs under", WORK)


if __name__ == "__main__":
    main()
