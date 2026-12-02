#!/usr/bin/env python3
"""attnsib emulator check: bridge specs for stock / v2p8 / v2p16 /
v2badp8 / v2badp16 g_ink_attn_split_swa HSACOs on identical synthetic
inputs.

Cases (window = last 1024 keys; w_low = max(0, pos-1023)):
  A: pos=4095, n_keys=1024, s_eff=32, chunk=32 -> every one of the 32
     spans is a full 32-key span (the fast path everywhere); the ring
     index kp % 1040 wraps (kp 3072..4095 -> rp 992..1039, 0..979).
  B: pos=999,  n_keys=1000, s_eff=32, chunk=32 -> spans 0..30 full
     (fast path) + span 31 = 8 keys (unchanged else path) + w_low=0.
  C: pos=32,   n_keys=33,  s_eff=2,  chunk=17 -> two active spans, both
     partial (else path only) + 30 inactive spans (must stay zero):
     variants must be bit-identical to stock here.

The fp16 ring (arena) is filled with the deterministic pattern
f16((code(rp, kh, lane, e) - 128) / 1024), code = (pos*131 + kh*57 +
lane*29 + e*7) % 256 (same formula family as the attnfast/attnvar
generators). The V plane uses code((rp+639) % 1040) so V[rp] != K[rp]
byte-wise for every slot (a plane-swap corruption like SWABAD's must be
detectable). q/r/rel_bias are fixed-seed f32 (seed 0xA11FA5), same
scales as attnvar.
"""
import json
import os
import shutil
import struct

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work-check")

RINGSZ = 1040
RING_BYTES = RINGSZ * 8 * 32 * 4 * 2      # 2129920 per plane
ARENA_BYTES = 2 * RING_BYTES              # K plane + V plane
SPANS = 32

CASES = {
    "A": {"pos": 4095},
    "B": {"pos": 999},
    "C": {"pos": 32},
}
# (arm, hsaco file, role): positive arms must pass; control arms must fail
# cases A and B (case C exercises only the unchanged else path).
ARMS = (
    ("stock", "stock_swa_gfx1201.hsaco", "positive"),
    ("v2p8", "swa_v2p8_swa_gfx1201.hsaco", "positive"),
    ("v2p16", "swa_v2p16_swa_gfx1201.hsaco", "positive"),
    ("v2badp8", "swa_v2badp8_swa_gfx1201.hsaco", "control"),
    ("v2badp16", "swa_v2badp16_swa_gfx1201.hsaco", "control"),
)
CONTROL_FAIL_CASES = ("A", "B")


def code(rp, kh, lane, e):
    return (rp * 131 + kh * 57 + lane * 29 + e * 7) % 256


def build_shared(case):
    d = os.path.join(WORK, f"case{case}-shared")
    os.makedirs(d, exist_ok=True)
    pos = CASES[case]["pos"]

    k = np.empty((RINGSZ, 8, 32, 4), dtype=np.float16)
    v = np.empty((RINGSZ, 8, 32, 4), dtype=np.float16)
    for rp in range(RINGSZ):
        for kh in range(8):
            for lane in range(32):
                for e in range(4):
                    k[rp, kh, lane, e] = np.float16(
                        (code(rp, kh, lane, e) - 128) / 1024.0)
                    v[rp, kh, lane, e] = np.float16(
                        (code((rp + 639) % RINGSZ, kh, lane, e) - 128) / 1024.0)
    arena = np.concatenate([k.view(np.uint8).ravel(),
                            v.view(np.uint8).ravel()])
    assert arena.size == ARENA_BYTES

    w = lambda name, b: open(os.path.join(d, name), "wb").write(b)
    w("arena.raw", arena)
    w("info.raw", struct.pack("<4i", 0, pos, 1, 0))
    w("origins.raw", struct.pack("<5q", 0, 0, 0, 0, 0))
    # metadata: header [count, 0, 0, 0] + 8192 packets of 9 i32
    # [length=1, start=1, 0, row=0, first=0, 0, 0, 0, 0]
    meta = struct.pack("<4i", 8192, 0, 0, 0) + \
        struct.pack("<9i", 1, 1, 0, 0, 0, 0, 0, 0, 0) * 8192
    w("metadata.raw", meta)
    rng = np.random.default_rng(0xA11FA5)
    q = (rng.standard_normal((1, 24, 32, 4)) * 4.0).astype(np.float32)
    w("q_in.raw", q.tobytes())
    r = (rng.standard_normal((1, 24, 16)) * 2.0).astype(np.float32)
    w("r_in.raw", r.tobytes())
    rb = (rng.standard_normal((1024, 16)) * 0.5).astype(np.float32)
    w("rel_bias.raw", rb.tobytes())
    return d


def gen_arm(arm, case):
    sd = os.path.join(WORK, f"case{case}-shared")
    d = os.path.join(WORK, f"case{case}-{arm}")
    os.makedirs(d, exist_ok=True)
    for f in ("arena.raw", "info.raw", "origins.raw", "metadata.raw",
              "q_in.raw", "r_in.raw", "rel_bias.raw"):
        shutil.copyfile(os.path.join(sd, f), os.path.join(d, f))
    shutil.copyfile(os.path.join(sd, "arena.raw"),
                    os.path.join(d, "arena.raw.in"))
    for a, hsaco, _ in ARMS:
        if a == arm:
            shutil.copyfile(os.path.join(HERE, hsaco),
                            os.path.join(d, "attn_split_swa.hsaco"))
            break
    w = lambda name, b: open(os.path.join(d, name), "wb").write(b)
    # NOTE: pm/pl/po layouts are [1]x24x256[.32.4] -- the span stride is
    # 256 slots even though only z<32 launches; size them from the view.
    w("pm.raw", b"\x00" * (1 * 24 * 256 * 4))
    w("pl.raw", b"\x00" * (1 * 24 * 256 * 4))
    w("po.raw", b"\x00" * (1 * 24 * 256 * 32 * 4 * 4))
    spec = {
        "hsaco": "attn_split_swa.hsaco",
        "kernel": "g_ink_attn_split_swa",
        "grid": [1, 8, SPANS],
        "block": [96, 1, 1],
        "args": [
            {"type": "index", "value": 1},          # %tokens_arg
            {"type": "index", "value": SPANS},      # %spans_arg
            {"type": "index", "value": 0},          # %swa_off_arg
            {"type": "buffer", "role": "input", "file": "metadata.raw"},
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


def main():
    for case in CASES:
        build_shared(case)
    for arm, _, _ in ARMS:
        for case in CASES:
            gen_arm(arm, case)
    print("workdirs under", WORK)


if __name__ == "__main__":
    main()
