#!/usr/bin/env python3
"""Fixture generator for the kvint8 L1 reader differential (R8 g_ink_attn_split_span_q1).

Geometry (derived from out/llm.int8.loom sha 0d5b2b20..., kernel at line 45620):
  pool=1056, blocks=66, tokens=1, spans=1, layer=0, length=1, start=1040, row=0, first=0.
  -> nk=1041, s_eff=min(64,(nk+7)//8)=64, n_pages=1040//16+1=66, pg_num=66+63=129,
     pg_chunk=129//64=2, pg0=min(2*sp,66), pg1=min(pg0+2,66).
     Active splits: sp 0..32 (pg0<pg1); sp 33..63 inactive -> kernel stores
     (pm,pl,po) = (-3.40282347e38, 0, 0)  [NOT the 0x5a sentinel].
  far_pg_end = (1040>=1024) ? (1040-1024+1)//16 = 1 : 0.
     sp=0: FAR pages [0,1) = page 0 (LDS-staged path), NEAR [1,2) = page 1.
     sp>=1: far_hi=pg0 -> FAR empty, NEAR [pg0,pg1) (direct-load path).
  Layout (layer 0): K codes page p at p*16384, V codes at pool*1024 + p*16384;
     page view<8x2x8x16x8xi8>[si,hf,kh,c,e], pos=2*si+hf, dim=c*8+e.
     K scales page p at SCB2 + p*1024, V scales at SCB2 + pool*64 + p*1024,
     SCB2 = pool*16384; scale view<16x8x4xf16>[pos,kh,blk], blk = dim//32.
  scale_int(p,t,kh,b) = 8 + ((kh*4+b) + 33*t + 17*p) % 24   (values [8,31]/512)
     bounded-score design: |k| <= 2*31/512 = 0.121, |dot| <= 128*0.1275*0.121 ~= 1.98,
     |bias| <= 16*1.44*0.005 = 0.115  =>  |score| <= ~2.1, FAR tau-trigger margin >= 3.8
     (no trigger after block 0; oracle also asserts the realized margin).
  fp8 arm: e4m3 codes, exponent field fixed to 4 -> values in [0.125,0.234].

Sensitivity variants (scale x4 at one f16 cell; blk covers 32 dims):
  sensK: K (p=30,t=5,kh=2,b=1)   -> NEAR page 30 (pos 485), splits of page 30 (sp=15), kh=2 -> hd 6,7,8
  sensV: V (p=10,t=3,kh=5,b=3)   -> NEAR page 10 (pos 163), sp=5, kh=5 -> hd 15,16,17; po only
  sensF: K (p=0, t=3,kh=1,b=2)   -> FAR page 0 (pos 3), sp=0 only, kh=1 -> hd 3,4,5; pl/po (pm optional)

Deterministic: numpy default_rng(20261217), fixed call order.
"""
import hashlib
import json
import os
import struct
import sys

import numpy as np

POOL, BLOCKS, TOKENS, SPANS, LAYER = 1056, 66, 1, 1, 0
LENGTH, START, ROW, FIRST = 1, 1040, 0, 0
SCB2 = POOL * 16384                       # 17,301,504
KPLANE = 0
VPLANE_OFF = POOL * 1024                  # 1,081,344
VSCALE_OFF = POOL * 64                    # 67,584
NPAGES = BLOCKS                           # 66, identity map
CODE_PAGE = lambda p, plane: (VPLANE_OFF if plane else 0) + p * 16384
SCALE_PAGE = lambda p, plane: SCB2 + (VSCALE_OFF if plane else 0) + p * 1024
ARENA_INT8_BYTES = SCALE_PAGE(NPAGES - 1, 1) + 1024        # 17,436,672
ARENA_FP8_BYTES = CODE_PAGE(NPAGES - 1, 1) + 16384         # 2,179,072
QSCALE = np.float32(0.12751743082459868)
LOG2E = np.float32(1.4426950408889634)
NEG_INF_F32 = np.float32(-3.40282347e+38)
SENT = b"\x5a\x5a\x5a\x5a"


def scale_int(p, t, kh, b):
    return 8 + ((kh * 4 + b) + 33 * t + 17 * p) % 24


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


def page_off(pos, kh, dim):
    """Byte offset within a 16384 B code page: view<8x2x8x16x8xi8>[pos//2, pos%2, kh, dim//8, dim%8]."""
    return (pos // 2) * 2048 + (pos % 2) * 1024 + kh * 128 + (dim // 8) * 8 + (dim % 8)


def scale_off(pos, kh, blk):
    """Byte offset within a 1024 B scale page: view<16x8x4xf16>[pos, kh, blk]."""
    return pos * 64 + kh * 8 + blk * 2


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "runs", "q1")
    rng = np.random.default_rng(20261217)

    # ---- shared inputs -------------------------------------------------
    q = rng.uniform(-1.0, 1.0, size=(TOKENS, 24, 16, 8)).astype(np.float32)
    r = rng.uniform(-1.0, 1.0, size=(TOKENS, 24, 16)).astype(np.float32)
    rb = rng.uniform(-0.005, 0.005, size=(1024, 16)).astype(np.float32)
    metadata = struct.pack("<4i", 1, 0, 0, 0) + struct.pack("<9i", LENGTH, START, 0, ROW, FIRST, 0, 0, 0, 0)
    origins = struct.pack("<5q", 0, 0, 0, 0, 40) + struct.pack("<66i", *range(66))

    # ---- int8 arena ----------------------------------------------------
    codes = rng.integers(-2, 3, size=(2, NPAGES, 16, 8, 128), dtype=np.int16).astype(np.int8)
    # pinned boundary / sensitivity-support values (sens cells must be nonzero)
    # indices are (plane, page, pos, kh, dim)
    codes[0, 0, 0, 0, 0] = 2
    codes[0, 0, 0, 0, 1] = -2
    codes[0, NPAGES - 1, 15, 7, 127] = -2
    codes[0, NPAGES - 1, 15, 7, 126] = 2
    codes[0, 30, 5, 2, 32] = 1        # sensK cell support (blk 1 = dims 32..63)
    codes[0, 10, 3, 5, 96] = 1        # sensV cell support (blk 3 = dims 96..127)
    codes[0, 0, 3, 1, 64] = 1         # sensF cell support (blk 2 = dims 64..95)
    scales = np.zeros((2, NPAGES, 16, 8, 4), dtype=np.float16)
    for p in range(2):
        for t in range(NPAGES):
            for kh in range(8):
                for b in range(4):
                    v = np.float16(np.float32(scale_int(p, t, kh, b)) / np.float32(512.0))
                    scales[p, t, :, kh, b] = v
    arena = np.zeros(ARENA_INT8_BYTES, dtype=np.uint8)
    for p in range(2):
        for t in range(NPAGES):
            base = CODE_PAGE(t, p)
            pg = arena[base:base + 16384].view(np.int8).reshape(8, 2, 8, 16, 8)
            pg[...] = codes[p, t].reshape(8, 2, 8, 16, 8)
            assert np.array_equal(pg, codes[p, t].reshape(8, 2, 8, 16, 8))
            sbase = SCALE_PAGE(t, p)
            arena[sbase:sbase + 1024] = np.frombuffer(scales[p, t].reshape(-1).tobytes(), dtype=np.uint8)
            got = np.frombuffer(arena[sbase:sbase + 1024].tobytes(), dtype="<f2")
            assert np.array_equal(got, scales[p, t].reshape(-1)), (p, t)
    arena = arena.tobytes()

    # ---- fp8 arena -----------------------------------------------------
    fb = rng.integers(0, 256, size=(2, NPAGES, 16, 8, 128), dtype=np.uint16).astype(np.uint8)
    fb = ((fb & 0x87) | (4 << 3)).astype(np.uint8)      # exponent field == 4 -> [0.125,0.234]
    arena_fp8 = np.zeros(ARENA_FP8_BYTES, dtype=np.uint8)
    for p in range(2):
        for t in range(NPAGES):
            base = CODE_PAGE(t, p)
            arena_fp8[base:base + 16384] = fb[p, t].reshape(-1)
    dec = e4m3_decode(arena_fp8[:CODE_PAGE(NPAGES - 1, 1) + 16384])
    assert np.all(np.isfinite(dec)) and np.max(np.abs(dec)) < 0.25, "fp8 arena out of intended range"
    arena_fp8 = arena_fp8.tobytes()

    # ---- run dirs ------------------------------------------------------
    hsaco = {
        "int8": ("../../compile/int8__g_ink_attn_split_span_q1.hsaco", "g_ink_attn_split_span_q1"),
        "fp8": ("../../compile/fp8__g_ink_attn_split_span_q1.hsaco", "g_ink_attn_split_span_q1"),
    }
    manifest = {}
    variants = {
        "int8": None,
        "fp8": None,
        "int8_sensK": ("K", 30, 5, 2, 1),    # plane K, page, pos, kh, blk
        "int8_sensV": ("V", 10, 3, 5, 3),
        "int8_sensF": ("K", 0, 3, 1, 2),
    }
    for name, var in variants.items():
        d = os.path.join(root, name)
        os.makedirs(d, exist_ok=True)
        base_arena = arena_fp8 if name == "fp8" else arena
        ar = bytearray(base_arena)
        if var:
            which, p, t, kh, b = var   # p=page, t=pos_in_page
            off = SCALE_PAGE(p, 0 if which == "K" else 1) + scale_off(t, kh, b)
            old = struct.unpack("<e", bytes(ar[off:off + 2]))[0]
            new = np.float16(np.float32(old) * np.float32(4.0))
            ar[off:off + 2] = np.frombuffer(new.view(np.uint16).tobytes(), dtype=np.uint8).tobytes()
            print(f"{name}: scale[{which} p={p} pos={t} kh={kh} blk={b}] @{off} {old} -> {new}")
        files = {}
        files["arena.raw"] = write(os.path.join(d, "arena.raw"),
                                   bytes(ar) if var else base_arena)
        files["metadata.raw"] = write(os.path.join(d, "metadata.raw"), metadata)
        files["origins.raw"] = write(os.path.join(d, "origins.raw"), origins)
        files["q_in.raw"] = write(os.path.join(d, "q_in.raw"), q.tobytes())
        files["r_in.raw"] = write(os.path.join(d, "r_in.raw"), r.tobytes())
        files["rel_bias.raw"] = write(os.path.join(d, "rel_bias.raw"), rb.tobytes())
        rel, kern = hsaco["fp8" if name == "fp8" else "int8"]
        write(os.path.join(d, "kernel.hsaco"), open(os.path.join(root, rel), "rb").read())
        files["kernel.hsaco"] = sha(os.path.join(d, "kernel.hsaco"))
        args = [
            {"type": "index", "value": TOKENS},
            {"type": "index", "value": SPANS},
            {"type": "index", "value": BLOCKS},
            {"type": "index", "value": POOL},
            {"type": "index", "value": LAYER},
            {"type": "buffer", "role": "input", "file": "metadata.raw", "size_bytes": len(metadata)},
            {"type": "buffer", "role": "input", "file": "origins.raw", "size_bytes": len(origins)},
            {"type": "buffer", "role": "input", "file": "q_in.raw", "size_bytes": q.nbytes},
            {"type": "buffer", "role": "input", "file": "r_in.raw", "size_bytes": r.nbytes},
            {"type": "buffer", "role": "input", "file": "rel_bias.raw", "size_bytes": rb.nbytes},
            {"type": "buffer", "role": "input", "file": "arena.raw",
             "size_bytes": ARENA_FP8_BYTES if name == "fp8" else ARENA_INT8_BYTES},
            {"type": "buffer", "role": "output", "file": "pm.raw", "size_bytes": TOKENS * 24 * 64 * 4, "init": 90},
            {"type": "buffer", "role": "output", "file": "pl.raw", "size_bytes": TOKENS * 24 * 64 * 4, "init": 90},
            {"type": "buffer", "role": "output", "file": "po.raw",
             "size_bytes": TOKENS * 24 * 64 * 16 * 8 * 4, "init": 90},
        ]
        spec = {"hsaco": "kernel.hsaco", "kernel": kern, "grid": [SPANS, 8, 64],
                "block": [96, 1, 1], "args": args,
                "_meta": {"variant": name, "arena_format": "e4m3" if name == "fp8" else "int8+f16scales",
                          "sens": None if not var else {"which": var[0], "page": var[1], "pos": var[2],
                                                        "kh": var[3], "blk": var[4], "factor": 4.0}}}
        with open(os.path.join(d, "spec.json"), "w") as f:
            json.dump(spec, f, indent=1)
        manifest[name] = {"files": files, "spec": "spec.json"}

    with open(os.path.join(root, "manifest.json"), "w") as f:
        json.dump({"params": {"pool": POOL, "blocks": BLOCKS, "tokens": TOKENS, "spans": SPANS,
                              "layer": LAYER, "length": LENGTH, "start": START, "row": ROW,
                              "first": FIRST, "scb2": SCB2, "vplane_off": VPLANE_OFF,
                              "vscale_off": VSCALE_OFF, "arena_int8_bytes": ARENA_INT8_BYTES,
                              "arena_fp8_bytes": ARENA_FP8_BYTES, "qscale_f32": float(QSCALE)},
                   "variants": manifest}, f, indent=1)
    print("wrote", root)
    for name in manifest:
        print(name, {k: v[:16] for k, v in manifest[name]["files"].items()})


if __name__ == "__main__":
    main()
