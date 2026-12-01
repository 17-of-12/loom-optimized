#!/usr/bin/env python3
"""Fragment check: one full-attention store (17 sequential steps, pos 0..16,
crossing a 16-position page boundary) + one full-attention reader (single
query token at pos 16, all 24 heads, 256 splits).

@llm_advance cannot be driven standalone through the bridge (it is a command,
not a kernel; the bridge launches one kernel per spec). Per the task, this is
the largest fragment that includes one full-attention store and one reader,
with the store kernel (g_ink_sconv1_dyn_kv_prep_store) exactly as launched by
the real dispatch:
    sconv1_dyn[%t](%spans, %blocks, %pool, %slot_5, %fslot_5, %off_k, %off_v,
                 %metadata, %info, %origins, %arena, %k_raw, %v_raw,
                 %wk, %wv, %dyn_k, %dyn_v)
i.e. layer=slot_5=5 (ring), kv_slot=fslot_5=0 -> pool planes 0 (K) / 1 (V),
identical to the reader's launch (layer=fslot_5=0 -> k_plane=0).

Two arms, identical inputs:
  patched : llm-sc17.loom kernels (int8+scale K, side arena, e4m3 V)
  stock   : stock-deployed.loom kernels (e4m3 K, e4m3 V)

Each store step n is a fresh span (start32=0, fork=0) with zeroed conv
weights, so kres = kx3 exactly and the ring history does not leak into K/V
(the ring path is stock code, unmodified by the int8 patch). K inputs use
the same clean-margin pattern as gen_dispatch_check.py so the stored codes
and scales are byte-deterministic.
"""
import json
import os
import shutil
import struct

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work-fragment")

N_STEPS = 17          # pos 0..16 -> crosses page 0 -> page 1 (16 pos/page)
Q_POS = 16            # reader query token position (17 keys)

POOL = 64            # slots per K/V half; 2 pages x 16 pos = 32 slots used, 64 leaves the K/V halves disjoint
LAYER = 5             # ring layer (slot_5)
KV_SLOT = 0           # pool plane slot (fslot_5) -> planes 0/1
OFF_K = 0
OFF_V = 12288
LAYER_STRIDE = 79872
READ_BASE = 0x300000
WRITE_BASE = 0x310000
ARENA_BYTES = 4 * 1024 * 1024

BLOCKS = 2            # 16 positions x 2 pages


def kx3_value(pos, kh, lane, e):
    """Same clean-margin pattern as gen_dispatch_check.kx3_value."""
    kblk = lane // 8
    if pos == 2 and kh == 6 and kblk == 2:
        return 0.0
    if pos == 2 and kh == 3 and kblk == 0:
        mag = 3.0 if lane < 2 else 3.0 / 127.0
    elif kblk in (0, 2):
        mag = 3.0
    else:
        mag = 1.5
    sign = 1.0 if (lane + e + pos) % 2 == 0 else -1.0
    return sign * mag


def ring_pattern():
    return (np.arange(3 * 8 * 32 * 4, dtype=np.float32) * np.float32(0.001)
            - np.float32(0.5))


def store_step_dir(arm, step):
    d = os.path.join(WORK, arm, f"store{step:02d}")
    os.makedirs(d, exist_ok=True)
    return d


def gen_store(arm, hsaco_name):
    pat = ring_pattern()
    for n in range(N_STEPS):
        d = store_step_dir(arm, n)
        w = lambda name: open(os.path.join(d, name), "wb")
        pos = n

        kraw = np.empty((8, 32, 4), dtype=np.float32)
        vraw = np.empty((8, 32, 4), dtype=np.float32)
        for kh in range(8):
            for lane in range(32):
                for e in range(4):
                    kraw[kh, lane, e] = kx3_value(pos, kh, lane, e)
                    vraw[kh, lane, e] = kx3_value(pos, kh, lane, e)
        w("k_raw.raw").write(kraw.tobytes())
        w("v_raw.raw").write(vraw.tobytes())
        w("info.raw").write(struct.pack("<4i", 0, pos, 1, 0))
        # fresh span every step: [length=1, start32=0, x, row=0, first=0, x,
        # flags=0, x, x]
        w("metadata.raw").write(
            struct.pack("<4i", 1, 0, 0, 0)
            + struct.pack("<9i", 1, 0, 0, 0, 0, 0, 0, 0, 0))
        # origins: [read64, write64, 0, fork64=0, map64@40] + 2 page i32 [0, 1]
        w("origins.raw").write(
            struct.pack("<5q", READ_BASE, WRITE_BASE, 0, 0, 40)
            + struct.pack("<2i", 0, 1))
        w("wk.raw").write(b"\x00" * (8 * 32 * 4 * 4 * 4))
        w("wv.raw").write(b"\x00" * (8 * 32 * 4 * 4 * 4))
        w("dyn_k.raw").write(b"\x00" * (8 * 4 * 4))
        w("dyn_v.raw").write(b"\x00" * (8 * 4 * 4))

        # arena: pristine sentinel + deterministic ring patterns for step 0;
        # for step n>0, carry the previous step's arena out.
        if n == 0:
            arena = np.full(ARENA_BYTES, 0xA5, dtype=np.uint8)
            for base in (READ_BASE + LAYER * LAYER_STRIDE + OFF_K,
                         READ_BASE + LAYER * LAYER_STRIDE + OFF_V,
                         WRITE_BASE + LAYER * LAYER_STRIDE + OFF_K,
                         WRITE_BASE + LAYER * LAYER_STRIDE + OFF_V):
                arena[base:base + 12288] = np.frombuffer(
                    pat.tobytes(), dtype=np.uint8)
        else:
            prev = os.path.join(store_step_dir(arm, n - 1), "arena.raw")
            arena = np.fromfile(prev, dtype=np.uint8).copy()
        w("arena.raw").write(arena.tobytes())
        w("arena_in.raw").write(arena.tobytes())

        spec = {
            "hsaco": hsaco_name,
            "kernel": "g_ink_sconv1_dyn_kv_prep_store",
            "grid": [1, 1, 1],
            "block": [256, 1, 1],
            "args": [
                {"type": "index", "value": 1},    # %spans_arg
                {"type": "index", "value": BLOCKS},
                {"type": "index", "value": POOL},
                {"type": "index", "value": LAYER},
                {"type": "index", "value": KV_SLOT},
                {"type": "index", "value": OFF_K},
                {"type": "index", "value": OFF_V},
                {"type": "buffer", "role": "input", "file": "metadata.raw"},
                {"type": "buffer", "role": "input", "file": "info.raw"},
                {"type": "buffer", "role": "input", "file": "origins.raw"},
                {"type": "buffer", "role": "rw", "file": "arena.raw",
                 "size_bytes": ARENA_BYTES},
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
    print(arm, "store steps 0..", N_STEPS - 1, "generated")


def gen_reader(arm):
    d = os.path.join(WORK, arm, "read")
    os.makedirs(d, exist_ok=True)
    w = lambda name: open(os.path.join(d, name), "wb")
    rng = np.random.default_rng(0x5EED)  # identical inputs for both arms

    # reader info: one live query token, row 0, pos 16
    w("info.raw").write(struct.pack("<4i", 0, Q_POS, 1, 0))
    w("origins.raw").write(
        struct.pack("<5q", READ_BASE, WRITE_BASE, 0, 0, 40)
        + struct.pack("<2i", 0, 1))
    # q_in: 1 tok x 24 heads x 32 lanes x 4 f32
    q = (rng.standard_normal((1, 24, 32, 4)) * 2.0).astype(np.float32)
    w("q_in.raw").write(q.tobytes())
    # r_in: 1 tok x 24 heads x 16 f32
    r = (rng.standard_normal((1, 24, 16)) * 1.0).astype(np.float32)
    w("r_in.raw").write(r.tobytes())
    # rel_bias: 1024 x 16 f32
    rb = (rng.standard_normal((1024, 16)) * 0.5).astype(np.float32)
    w("rel_bias.raw").write(rb.tobytes())
    w("pm.raw").write(b"\x00" * (1 * 24 * 256 * 4))
    w("pl.raw").write(b"\x00" * (1 * 24 * 256 * 4))
    w("po.raw").write(b"\x00" * (1 * 24 * 256 * 32 * 4 * 4))

    arena_in = os.path.join(store_step_dir(arm, N_STEPS - 1), "arena.raw")
    shutil.copyfile(arena_in, os.path.join(d, "arena.raw"))

    spec = {
        "hsaco": "attn_split.hsaco",
        "kernel": "g_ink_attn_split",
        "grid": [1, 8, 256],
        "block": [96, 1, 1],
        "args": [
            {"type": "index", "value": 1},     # %tokens_arg
            {"type": "index", "value": BLOCKS},
            {"type": "index", "value": POOL},
            {"type": "index", "value": KV_SLOT},  # %layer_arg = fslot -> plane 0
            {"type": "index", "value": 0},      # %sliding_arg (i32 via index)
            {"type": "buffer", "role": "input", "file": "info.raw"},
            {"type": "buffer", "role": "input", "file": "origins.raw"},
            {"type": "buffer", "role": "input", "file": "q_in.raw"},
            {"type": "buffer", "role": "input", "file": "r_in.raw"},
            {"type": "buffer", "role": "input", "file": "rel_bias.raw"},
            {"type": "buffer", "role": "rw", "file": "arena.raw",
             "size_bytes": ARENA_BYTES},
            {"type": "buffer", "role": "rw", "file": "pm.raw"},
            {"type": "buffer", "role": "rw", "file": "pl.raw"},
            {"type": "buffer", "role": "rw", "file": "po.raw"},
        ],
    }
    with open(os.path.join(d, "spec.json"), "w") as f:
        json.dump(spec, f, indent=1)
    print(arm, "reader generated (pos", Q_POS, ", 24 heads, 256 splits)")


def main():
    import sys
    arms = sys.argv[1:] or ["patched", "stock"]
    for arm in arms:
        gen_store(arm, "sconv1_dyn.hsaco")
        gen_reader(arm)
    print("workdirs under", WORK)


if __name__ == "__main__":
    main()
