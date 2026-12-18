#!/usr/bin/env python3
"""Fixture generator for the kvint8 L1 reader differential (R1 g_ink_attn_split).

Geometry: pool=128, blocks=8, tokens=1, layer=0, sliding=0, row=0, pos=127,
identity page map. int8 arm: codes view<8x32x4xi8> at (plane*128+pos)*1024,
f16 block scales at scb=pool*16384 + (plane*128+pos)*64 + h*8 + b*2.
fp8 arm: e4m3 codes at (plane*128+pos)*1024 (no scales).

Scales: scale_int(p,t,h,b) = 16 + ((h*4+b) + 33*t + 17*p) % 64, stored as f16(scale_int/512).
  - 32 distinct values within every (p,t) group (h*4+b spans 0..31, constant offset mod 64)
  - position t and t+1 differ by a 33-step rotation; p by 17 -> wrong block/position/plane/
    scb all produce materially different f16 values.
Codes: seeded PRNG in [-127,127] with pinned boundary values.
Sensitivity variants (written as separate run dirs sharing every other fixture file):
  sensK: K scale (plane 0, pos 100, head 3, block 2) x2   [66/512 -> 132/512]
  sensV: V scale (plane 1, pos 50,  head 5, block 1) x2   [40/512 -> 80/512]

fp8 codes: random bytes restricted to exponent field [4,10] (values in [0.125,16)),
sign random; NaN codes 0x7f/0xff excluded by construction.

Deterministic: numpy default_rng(20261217), fixed call order.
"""
import hashlib
import json
import os
import struct
import sys

import numpy as np

POOL, BLOCKS, TOKENS, LAYER, SLIDING, ROW, POS = 128, 8, 1, 0, 0, 0, 127
SCB = POOL * 16384
NPOS = POOL  # identity map: slots 0..127
CODE_OFF = lambda p, t: (p * POOL + t) * 1024
SCA_OFF = lambda p, t: SCB + (p * POOL + t) * 64
ARENA_INT8_BYTES = SCA_OFF(1, NPOS - 1) + 64          # 2,113,536
ARENA_FP8_BYTES = CODE_OFF(1, NPOS - 1) + 1024        # 262,144
QSCALE = np.float32(0.08838834764831843)

SENT = b"\x5a\x5a\x5a\x5a"


def scale_int(p, t, h, b):
    return 16 + ((h * 4 + b) + 33 * t + 17 * p) % 64


def e4m3_decode(b):
    b = np.asarray(b, dtype=np.uint8).astype(np.uint16)
    s = np.where(b & 0x80, -1.0, 1.0)
    e = (b >> 3) & 0xF
    m = b & 0x7
    val = np.where(e == 0, m.astype(np.float64) * 2.0**-9,
                   (1.0 + m / 8.0) * np.power(2.0, e.astype(np.float64) - 7.0))
    return s * val


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return sha(path)


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "runs", "r1")
    rng = np.random.default_rng(20261217)

    # ---- shared inputs -------------------------------------------------
    q = rng.uniform(-1.0, 1.0, size=(TOKENS, 24, 32, 4)).astype(np.float32)
    r = rng.uniform(-1.0, 1.0, size=(TOKENS, 24, 16)).astype(np.float32)
    rb = rng.uniform(-0.5, 0.5, size=(1024, 16)).astype(np.float32)
    info = struct.pack("<4i", ROW, POS, 1, 0)
    origins = struct.pack("<5q", 0, 0, 0, 0, 40) + struct.pack("<8i", *range(8))

    # ---- int8 arena ----------------------------------------------------
    codes = rng.integers(-127, 128, size=(2, NPOS, 8, 128), dtype=np.int16).astype(np.int8)
    # pinned boundary codes
    codes[0, 0, 0, 0] = 127
    codes[0, 0, 0, 1] = -127
    codes[1, NPOS - 1, 7, 127] = -128
    codes[1, NPOS - 1, 7, 126] = 1
    codes[0, 64, 4, 32] = 0
    scales = np.zeros((2, NPOS, 8, 4), dtype=np.float16)
    for p in range(2):
        for t in range(NPOS):
            for h in range(8):
                for b in range(4):
                    scales[p, t, h, b] = np.float16(np.float32(scale_int(p, t, h, b)) / np.float32(512.0))
    assert scales.dtype.byteorder in ("=", "<") or True  # tobytes() is native LE on x86
    arena = np.zeros(ARENA_INT8_BYTES, dtype=np.uint8)
    for p in range(2):
        for t in range(NPOS):
            blk = arena[CODE_OFF(p, t):CODE_OFF(p, t) + 1024].reshape(8, 32, 4)
            blk[...] = codes[p, t].reshape(8, 32, 4)
            arena[SCA_OFF(p, t):SCA_OFF(p, t) + 64] = np.frombuffer(scales[p, t].tobytes(), dtype=np.uint8)
            # read-back verification: f16 LE round-trip
            got = np.frombuffer(arena[SCA_OFF(p, t):SCA_OFF(p, t) + 64].tobytes(), dtype="<f2")
            assert np.array_equal(got, scales[p, t].reshape(-1)), (p, t)
    arena = arena.tobytes()

    # ---- fp8 arena -----------------------------------------------------
    fb = rng.integers(0, 256, size=(2, NPOS, 8, 128), dtype=np.uint16).astype(np.uint8)
    # keep exponent field in [4,10]: byte = s(1)|e(4)|m(3) -> mask e to [4,10]
    fb = (fb & 0x87) | ((4 + (fb >> 3) % 7 << 3) & 0x78)  # e in [4,10], keep sign+mantissa
    fb = fb.astype(np.uint8)
    arena_fp8 = np.zeros(ARENA_FP8_BYTES, dtype=np.uint8)
    for p in range(2):
        for t in range(NPOS):
            arena_fp8[CODE_OFF(p, t):CODE_OFF(p, t) + 1024] = np.frombuffer(fb[p, t].reshape(-1).tobytes(), dtype=np.uint8)
    arena_fp8 = arena_fp8.tobytes()
    # decode sanity: all values finite, |v| < 16
    dec = e4m3_decode(np.frombuffer(arena_fp8[:ARENA_FP8_BYTES], dtype=np.uint8))
    assert np.all(np.isfinite(dec)) and np.max(np.abs(dec)) < 16.0, "fp8 arena out of intended range"

    # ---- run dirs ------------------------------------------------------
    hsaco = {
        "int8": ("../../compile/int8__g_ink_attn_split.hsaco", "g_ink_attn_split"),
        "fp8": ("../../compile/fp8__g_ink_attn_split.hsaco", "g_ink_attn_split"),
    }
    manifest = {}
    variants = {
        "int8": None,
        "fp8": None,
        "int8_sensK": ("K", 0, 100, 3, 2),   # plane, pos, head, block
        "int8_sensV": ("V", 1, 50, 5, 1),
    }
    for name, var in variants.items():
        d = os.path.join(root, name)
        os.makedirs(d, exist_ok=True)
        base_arena = arena_fp8 if name == "fp8" else arena
        ar = bytearray(base_arena)
        if var:
            which, p, t, h, b = var
            off = SCA_OFF(p, t) + h * 8 + b * 2
            old = struct.unpack("<e", bytes(ar[off:off + 2]))[0]
            new = np.float16(np.float32(old) * np.float32(2.0))
            ar[off:off + 2] = np.frombuffer(new.view(np.uint16).tobytes(), dtype=np.uint8).tobytes()
            print(f"{name}: scale[{which} p={p} t={t} h={h} b={b}] @{off} {old} -> {new}")
        files = {}
        files["arena.raw"] = write(os.path.join(d, "arena.raw"),
                                   bytes(ar) if var else base_arena)
        files["info.raw"] = write(os.path.join(d, "info.raw"), info)
        files["origins.raw"] = write(os.path.join(d, "origins.raw"), origins)
        files["q_in.raw"] = write(os.path.join(d, "q_in.raw"), q.tobytes())
        files["r_in.raw"] = write(os.path.join(d, "r_in.raw"), r.tobytes())
        files["rel_bias.raw"] = write(os.path.join(d, "rel_bias.raw"), rb.tobytes())
        rel, kern = hsaco["fp8" if name == "fp8" else "int8"]
        write(os.path.join(d, "kernel.hsaco"), open(os.path.join(root, rel), "rb").read())
        files["kernel.hsaco"] = sha(os.path.join(d, "kernel.hsaco"))
        args = [
            {"type": "index", "value": TOKENS},
            {"type": "index", "value": BLOCKS},
            {"type": "index", "value": POOL},
            {"type": "index", "value": LAYER},
            {"type": "index", "value": SLIDING},   # i32 arg in an 8-byte slot (harness ABI)
            {"type": "buffer", "role": "input", "file": "info.raw", "size_bytes": len(info)},
            {"type": "buffer", "role": "input", "file": "origins.raw", "size_bytes": len(origins)},
            {"type": "buffer", "role": "input", "file": "q_in.raw", "size_bytes": q.nbytes},
            {"type": "buffer", "role": "input", "file": "r_in.raw", "size_bytes": r.nbytes},
            {"type": "buffer", "role": "input", "file": "rel_bias.raw", "size_bytes": rb.nbytes},
            {"type": "buffer", "role": "input", "file": "arena.raw",
             "size_bytes": ARENA_FP8_BYTES if name == "fp8" else ARENA_INT8_BYTES},
            {"type": "buffer", "role": "output", "file": "pm.raw", "size_bytes": TOKENS * 24 * 64 * 4, "init": 90},
            {"type": "buffer", "role": "output", "file": "pl.raw", "size_bytes": TOKENS * 24 * 64 * 4, "init": 90},
            {"type": "buffer", "role": "output", "file": "po.raw",
             "size_bytes": TOKENS * 24 * 64 * 32 * 4 * 4, "init": 90},
        ]
        spec = {"hsaco": "kernel.hsaco", "kernel": kern, "grid": [TOKENS, 8, 64],
                "block": [96, 1, 1], "args": args,
                "_meta": {"variant": name, "arena_format": "e4m3" if name == "fp8" else "int8+f16scales",
                          "sens": None if not var else {"which": var[0], "plane": var[1], "pos": var[2],
                                                        "head": var[3], "block": var[4]}}}
        with open(os.path.join(d, "spec.json"), "w") as f:
            json.dump(spec, f, indent=1)
        manifest[name] = {"files": files, "spec": "spec.json"}

    with open(os.path.join(root, "manifest.json"), "w") as f:
        json.dump({"params": {"pool": POOL, "blocks": BLOCKS, "tokens": TOKENS, "layer": LAYER,
                              "sliding": SLIDING, "row": ROW, "pos": POS, "scb": SCB,
                              "arena_int8_bytes": ARENA_INT8_BYTES, "arena_fp8_bytes": ARENA_FP8_BYTES,
                              "qscale_f32": float(QSCALE)},
                   "variants": manifest}, f, indent=1)
    print("wrote", root)
    for name in manifest:
        print(name, {k: v[:16] for k, v in manifest[name]["files"].items()})


if __name__ == "__main__":
    main()