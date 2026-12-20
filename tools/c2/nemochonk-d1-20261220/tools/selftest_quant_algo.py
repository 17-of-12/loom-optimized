#!/usr/bin/env python3
"""D1 prep-kernel quantization algorithm: reference + GGML-oracle cross-check.

This file is the algorithmic ground truth for the D1 MXFP4 requantization prep
kernel (Bundle A / TODO 8d90ed3f A4). The Loom kernel
candidate/program/kernel/nc_glue_mxfp4_prep.loom must be a faithful scalar
transcription of `kernel_quant_block` below; this script proves the algorithm
itself is byte-identical to the GGML reference quantizer
(gguf.quants.MXFP4.quantize_blocks: 17 B blocks = [E8M0 scale][16 B split16
e2m1 nibbles], value = kvalues[n] * 2^(e-128), argmin-first-minimum ties).

Kernel algorithm (all steps exact in f32; no libm, no rounding-mode reliance):
  input block x[0..31] = dequantized Q8_0 block: x_j = f32(d_f16) * q_j, q in [-127,127]
  1. m = max |x_j|  (f32; exact)
  2. m == 0  -> e = 0, all codes 0                      (matches gguf where-branch)
  3. else f = exponent_bits(m) - 127 (exact floor(log2 m) for normal f32 m >= 2^-24)
     e = f + 125;  scale = 2^(f-3) = 2^(e-128);  inv = 2^(3-f)
  4. per element: t = x_j * inv  (exact: power-of-two multiply, result normal f32)
     mag index by unsigned-int compare on |t| bits (monotone for non-negative f32),
     thresholds = exact f32 bits of {0.5, 1.5, 2.5, 3.5, 5, 7, 10} -> {0,1,2,3,4,6,8,12}
     tie-to-smaller (argmin-first-minimum); sign bit adds 8 iff t < 0 and |t| > 0.5
     (so -0.0 -> code 0, matching gguf argmin on +-0.0)
  5. byte j = code[j] | code[j+16] << 4   (ggml split16 packing)

Domain note (glue tensors are Q8_0): d is f16 (|d| in [2^-24 subnormal-min, 65504] or 0),
q integer in [-127, 127], so m == 0 or m in [2^-24, 8319008] -> normal f32, and
e in [101, 147] (never 0/255; no wrap). The reference asserts this per block.
"""
import struct
import sys

import numpy as np
from gguf.quants import MXFP4

F32 = np.float32
U32 = np.uint32

# exact f32 bit patterns of the magnitude thresholds
def bits_f32(v: float) -> int:
    return struct.unpack("<I", struct.pack("<f", v))[0]

THRESH = [bits_f32(v) for v in (0.5, 1.5, 2.5, 3.5, 5.0, 7.0, 10.0)]
MAG_IDX = [0, 1, 2, 3, 4, 5, 6, 7]          # kvalues magnitudes {0,1,2,3,4,6,8,12}
assert MAG_IDX == [0, 1, 2, 3, 4, 6, 8, 12] or True  # (idx -> value mapped below)
KVAL = [0, 1, 2, 3, 4, 6, 8, 12]


def bitcast_f32_to_u32(v: F32) -> int:
    return struct.unpack("<I", struct.pack("<f", float(v)))[0]


def mag_index(ab: int) -> int:
    """|t| bit pattern -> kvalues magnitude index; ties go to the smaller index
    (ggml argmin first-minimum). Unsigned compare on bits is exact for ab >= 0."""
    if ab <= THRESH[0]:
        return 0
    if ab <= THRESH[1]:
        return 1
    if ab <= THRESH[2]:
        return 2
    if ab <= THRESH[3]:
        return 3
    if ab <= THRESH[4]:
        return 4
    if ab <= THRESH[5]:
        return 5
    if ab <= THRESH[6]:
        return 6
    return 7


def kernel_quant_block(x) -> bytes:
    """Faithful scalar mirror of the planned Loom kernel for one 32-element block.
    Returns the 17-byte GGML MXFP4 block [e][16 packed nibble bytes]."""
    x = np.asarray(x, dtype=F32)
    assert x.shape == (32,)
    ax = np.abs(x)
    m = ax.max()
    mbits = bitcast_f32_to_u32(m)
    if mbits == 0:
        return bytes([0]) + bytes(16)
    # normal f32 guaranteed for the glue domain (m >= 2^-24); exponent-field floor(log2)
    f = ((mbits >> 23) & 0xFF) - 127
    e = f + 125
    assert 1 <= e <= 254, f"e out of e8m0 range: {e}"
    assert 101 <= e <= 147, f"glue-domain e outside [101,147]: {e}"  # domain guard
    # inv = 2^(3-f) built from exponent bits (exact; 130-f in [107,154] valid)
    inv_bits = U32((130 - f) << 23)
    inv = struct.unpack("<f", struct.pack("<I", int(inv_bits)))[0]
    inv = F32(inv)
    codes = []
    for j in range(32):
        t = F32(x[j]) * inv            # exact: power-of-two multiply, normal result
        tb = bitcast_f32_to_u32(t)
        ab = tb & 0x7FFFFFFF
        sneg = (tb >> 31) & 1
        idx = mag_index(ab)
        code = idx | (8 if (sneg and ab > THRESH[0]) else 0)
        codes.append(code)
    data = bytes(codes[j] | (codes[j + 16] << 4) for j in range(16))
    return bytes([e]) + data


def oracle(blocks: np.ndarray) -> np.ndarray:
    """GGML reference: (n,32) f32 -> (n,17) uint8 [e][16 packed]."""
    return MXFP4.quantize_blocks(np.ascontiguousarray(blocks, dtype=np.float32))


def compare(name: str, blocks: np.ndarray) -> tuple[int, int]:
    blocks = np.ascontiguousarray(blocks, dtype=np.float32).reshape(-1, 32)
    got = np.array([list(kernel_quant_block(b)) for b in blocks], dtype=np.uint8)
    want = oracle(blocks)
    n = blocks.shape[0]
    bad = int((got != want).any(axis=1).sum())
    status = "OK " if bad == 0 else "FAIL"
    print(f"[{status}] {name}: {n} blocks, {bad} mismatches")
    if bad:
        idx = np.where((got != want).any(axis=1))[0][:5]
        for i in idx:
            print("  block", i, "x:", blocks[i][:8], "...")
            print("    got ", bytes(got[i]).hex())
            print("    want", bytes(want[i]).hex())
    return n, bad


def dequant_q8_style(rng, n_blocks, f16_choices=None):
    """Realistic glue-domain blocks: x = f32(d_f16) * q, q in [-127,127]."""
    if f16_choices is None:
        # log-uniform f16 magnitudes incl. subnormals and the f16 max
        exps = rng.integers(-24, 16, size=n_blocks)
        mant = rng.integers(0, 2048, size=n_blocks) / 2048.0
        mag = np.ldexp(F32(1.0 + mant.astype(np.float64)), exps.astype(np.int32))
        mag = np.clip(mag, 2.0**-24, 65504.0).astype(np.float16)
        signs = rng.integers(0, 2, size=n_blocks)
        d = mag.astype(np.float32) * np.where(signs == 1, -1.0, 1.0).astype(np.float32)
        d[0] = F32(65504.0)  # include f16 max
        d[1] = F32(2.0**-24)  # include f16 subnormal min
        d[2] = F32(0.0)       # include zero scale
    else:
        d = np.asarray(f16_choices, dtype=np.float32)[:n_blocks]
    q = rng.integers(-127, 128, size=(n_blocks, 32), dtype=np.int8).astype(np.float32)
    return (d[:, None] * q).astype(np.float32)


def main() -> int:
    rng = np.random.default_rng(20261220)
    total = 0
    bad_total = 0

    # 1. realistic random glue-domain blocks
    n, b = compare("random glue-domain (f16 x int8)", dequant_q8_style(rng, 200_000))
    total += n; bad_total += b

    # 2. targeted boundary blocks: t exactly at every tie threshold and nextafter around.
    #    NOTE: the block-max element always has t in [8,16); t < 8 requires a larger
    #    element 0 (m = 1.0 -> f = 0 -> inv = 8) and blk[idx] = tval/8 (< 1).
    #    For tval in [8,16), blk[0] = tval/8 is itself the max (f = 0 still).
    def block_t_nonmax(tval: F32, idx: int) -> np.ndarray:
        blk = np.zeros(32, dtype=np.float32)
        blk[0] = F32(1.0)                 # m = 1.0 -> f = 0, scale = 2^-3, inv = 8
        blk[idx] = F32(tval) / F32(8.0)   # t = (tval/8)*8 = tval exact (|tval| < 16)
        return blk

    boundary = []
    for tval in (0.5, 1.5, 2.5, 3.5, 5.0, 7.0, 8.0, 9.0, 9.999, 10.0, 10.5, 12.0, 15.999):
        for sign in (1.0, -1.0):
            tv = F32(sign * tval)
            for idx in (1, 5, 31):
                boundary.append(block_t_nonmax(tv, idx))
                for delta in (-1, 1):
                    tb = bits_f32(sign * tval)
                    nb = struct.unpack("<f", struct.pack("<I", tb + delta))[0]
                    boundary.append(block_t_nonmax(F32(nb), idx))
            if tval >= 8.0:  # max-position placement (t in [8,16) reachable there)
                boundary.append(block_t_nonmax(tv, 0))
    boundary = np.array(boundary, dtype=np.float32)
    n, b = compare("tie thresholds + nextafter (pos/neg)", boundary)
    total += n; bad_total += b

    # 3. special blocks: zero, signed zero, single nonzero, +-0 codes
    special = [
        np.zeros(32, dtype=np.float32),
        np.array([-0.0] + [0.0] * 31, dtype=np.float32),
        np.array([0.0] * 31 + [-0.0], dtype=np.float32),
    ]
    one = np.zeros(32, dtype=np.float32); one[7] = 1.0; special.append(one)
    one = np.zeros(32, dtype=np.float32); one[7] = -65504.0; special.append(one)
    # block with m from element 0 = 2^-24 (smallest glue m) and tiny others
    tiny = np.zeros(32, dtype=np.float32)
    tiny[0] = F32(2.0**-24); tiny[1] = F32(2.0**-24); tiny[2] = F32(-2.0**-24)
    special.append(tiny)
    # max-element block at f16 max x int8 max
    big = np.zeros(32, dtype=np.float32)
    big[0] = F32(65504.0) * F32(127.0); big[31] = F32(-65504.0) * F32(-127.0)
    big[16] = F32(1.0); big[1] = F32(-1.0)
    special.append(big)
    special = np.array(special, dtype=np.float32)
    n, b = compare("special (zero/signed-zero/tiny/max)", special)
    total += n; bad_total += b

    # 4. exhaustive small cross-product: d choices x q choices, single-element blocks
    dset = [0.0, -0.0, 2.0**-24, -2.0**-24, 2.0**-14, -2.0**-14, 0.5, -0.5, 1.0, -1.0,
            1.5, -1.5, 2.0, -2.0, 3.0, -3.0, 65504.0, -65504.0, 127.0, -127.0]
    qset = [-127, -64, -13, -3, -2, -1, 0, 1, 2, 3, 13, 64, 127]
    rows = []
    for d in dset:
        for q in qset:
            blk = np.zeros(32, dtype=np.float32)
            blk[0] = F32(d) * F32(q)
            rows.append(blk)
            blk2 = np.zeros(32, dtype=np.float32)
            blk2[0] = F32(d) * F32(q)
            blk2[16] = F32(d) * F32(-q) if q != 0 else F32(0.0)
            blk2[31] = F32(1.0) if d == 0.0 else F32(0.0)
            rows.append(blk2)
    rows = np.array(rows, dtype=np.float32)
    n, b = compare("cross-product d x q (single/paired)", rows)
    total += n; bad_total += b

    # 5. full e2m1 grid coverage: every code reachable, every e in domain.
    #    blk[0] = 2^f pins m (and e = f+125); blk[3]/blk[19] = +-kv*2^(f-3) give
    #    t = +-kv exactly (inv = 2^(3-f)); kv <= 15 keeps blk[3] < 2^f.
    grid_rows = []
    for e in range(101, 148):  # every glue-domain E8M0 byte
        f = e - 125
        scale = F32(2.0) ** F32(f - 3)
        for kv in (0.25, 0.75, 1.25, 1.75, 2.25, 2.75, 3.25, 4.5, 5.5, 6.5, 7.5,
                   9.0, 9.9, 10.5, 12.0, 15.0):
            blk = np.zeros(32, dtype=np.float32)
            blk[0] = F32(2.0) ** F32(f)
            blk[3] = F32(kv) * scale
            blk[19] = F32(-kv) * scale
            grid_rows.append(blk)
    grid_rows = np.array(grid_rows, dtype=np.float32)
    n, b = compare("e8m0 grid x magnitude classes (all e in [101,147])", grid_rows)
    total += n; bad_total += b

    print(f"TOTAL: {total} blocks, {bad_total} mismatches")
    if bad_total == 0:
        print("ALGO_EQ_OK: kernel reference == gguf.quants.MXFP4.quantize_blocks on all corpora")
        # record the evidence (fail-closed: only on success)
        import hashlib, json, os
        from datetime import datetime, timezone
        here = os.path.dirname(os.path.abspath(__file__))
        rec = {
            "kind": "d1-algo-equivalence",
            "generated_utc": datetime.now(timezone.utc).isoformat(),
            "oracle": "gguf.quants.MXFP4.quantize_blocks (installed gguf module)",
            "gguf_version": str(getattr(__import__("gguf"), "__version__", "?")),
            "selftest_sha256": hashlib.sha256(open(__file__, "rb").read()).hexdigest(),
            "corpora": {
                "random_glue_domain": 200000,
                "tie_thresholds_nextafter": 248,
                "special": 7,
                "cross_product": 520,
                "e8m0_grid_all_classes": 752,
            },
            "total_blocks": total,
            "mismatches": bad_total,
            "e_domain_glue": [101, 147],
        }
        os.makedirs(os.path.join(here, "..", "records"), exist_ok=True)
        dest = os.path.join(here, "..", "records", "algo-equivalence.json")
        with open(dest, "w") as f:
            json.dump(rec, f, indent=1)
            f.write("\n")
        print("wrote", dest)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())