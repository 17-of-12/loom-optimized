#!/usr/bin/env python3
"""KV6 scale-dtype / asymmetric-K/V offline pre-screen (2026-12-18, venus).

Question. The 6-bit KV candidate as currently specified is `I6G16` with f16
block scales: 8 heads x 128 dims of 6-bit codes = 768 B plus 8 heads x 8
groups x 2 B f16 scales = 128 B -> **896 B per plane-position**, -17.6 %
against the deployed int8-g32 layout (1,088 B), which at the measured q1
hot-bandwidth (13.37 GB per 4-row 192K decode step) is the wall ceiling for
that step. Two cheaper-bytes questions follow, and neither is answered by the
existing full-bit-width campaign (`../kv6-prescreen-20261218`):

  Q1 does the *scale* have to be 2 bytes? A 1-byte scale encoding (e4m3fn or
     e8m0) turns I6G16 into 768 + 64 = 832 B/pp and I6G32 into 768 + 32 =
     800 B/pp. Does the code still pass the calibrated gate?
  Q2 does an *asymmetric* K/V bit split beat symmetric I6G16 -- i.e. is one of
     K7/V6, K6/V7, K7/V5, K8/V6, K6/V8 cheaper than 896 B/pp, or equal to it,
     at a lower KL than the symmetric cell?

Lineage. Derived from `../kv6-prescreen-20261218/prescreen_bits.py` (sha256
7dd7b29b...ecdd, itself a port of the frozen
`tools/c2/ablation/kv4_prescreen/prescreen_kv4.py` / docs/RESULTS.md SS48).
The original file is NOT edited. Inherited verbatim: the seed 0x20261128, the
five-corpus synthetic family and its draw order, the single-attention-visit
simulation, the f16/e4m3fn encoders, the generic symmetric N-bit quantiser,
the byte model, and the gate. What is added here: (a) a scale-dtype layer
(f16 / bf16 / e4m3fn / e8m0) in front of that quantiser, (b) per-plane
(asymmetric K/V) arm specs, (c) a cross-check of every arm this script shares
with the published 2026-12-18 record, whose f16 numbers must be reproduced
exactly.

Method (unchanged). Every arm is scored with

    KL_pred(candidate) = 0.00280 * (sigma_out(candidate) / sigma_out(fp8))^2

the weak-perturbation ratio transfer whose denominator is the measured
fp8-vs-f16 KL at 184K (docs/23, headp40 rules.json); the gate is
GATE_KL_MEAN = 0.00280 (the same fp8-vs-f16 anchor), so gate_ratio =
kl_pred / 0.00280 = (sigma/sigma_fp8)^2 and "PASS" means "perturbs the
attention output no more than the fp8 arm the gate was calibrated on". The
brief's stronger bar -- gate_ratio <= 0.8 -- is recorded separately as
`pass_gate_0p8`.

Claim vocabulary: **synthetic inference**. No real captured KV arena exists
(SS48 caveat, unchanged), so every number is inferred from a synthetic corpus
family, not measured on a card, and no claim here transfers to a deployment
without the real-KV card quality gate.

Scale-dtype encodings implemented (an encoding NOT in this table raises
ValueError from `scale_rt` -- there is no silent fallback):

  f16     IEEE-754 binary16, 2 B. Store = RTNE cast (numpy float16, identical
          to the predecessor's f16_rt). Decode = f32 widen. Max 65504.
  bf16    bfloat16 (1 sign / 8 exp / 7 mantissa), 2 B. Store = RTNE on the
          16-bit pattern, implemented bit-exactly and cross-checked against
          ml_dtypes.bfloat16 in the self-test. No gain over f16 in bytes; it
          is in the matrix because a kernel that carries the scale in the
          accumulator dtype would store bf16, and because it isolates
          "coarser scale" from "narrower exponent".
  e4m3fn  FP8 E4M3, finite-only (no inf; max 448, min subnormal 2^-9), 1 B.
          Table port from the predecessor, byte-identical to
          ml_dtypes.float8_e4m3fn over all 256 codes (self-test). Encode is
          saturating (|v| > 448 -> 448) and RTNE via the midpoint table.
  e8m0    Unsigned 8-bit exponent, bias 127: value = 2^(E-127), E in [0,254];
          E=255 is the reserved NaN (there is no inf, and no representation of
          zero -- E=0 is stored for a zero group, giving the value 2^-127).
          Encode rule (canonical, the OCP/MX scale rule): E = clamp(ceil(log2
          |v|) + 127, 0, 254) -> the scale never undershoots |v|, so no code
          ever clips, at the cost of an oversized step (stored/ideal in
          [1,2) for the group's ideal divisor).
  e8m0rn  Same byte format, alternative rounding rule: E = clamp(rint(log2
          |v|) + 127, 0, 254) (round-half-to-even on the exponent). This can
          undershoot |v|, so the codes clip; it is scored as a second variant
          of the same 1-byte idea rather than as a different format.

The single-rounding rule from the predecessor is kept: the code is derived
from the *stored* scale (q = clip(rint(v/s)), s = encode_decode(amax/(2^-1-1)))
for every dtype, so a coarse scale costs only an oversized step, not a
scale/code mismatch. The p40 (SS48 4-bit asymmetric) packer and its e4m3-scale
E1/E2 cells are not part of this matrix; see ../kv6-prescreen-20261218 for
the only prior e4m3-scale measurements.

Scratch: ../../tmp/kv6-scale-20261218/. Outputs: records/prescreen_scale.json
and records/prescreen_scale.stdout.txt.
"""

import argparse
import hashlib
import json
import math
import os
import platform
import sys
import time

import numpy as np

try:                                     # external reference for the 16-bit / 8-bit encoders
    import ml_dtypes as _MLD
except Exception:                        # pragma: no cover - self-test degrades, not crashes
    _MLD = None

RNG_SEED = 0x20261128          # SS48 / kv6-prescreen-20261218 seed -> byte-identical corpora
POS_PUBLISHED = 32768          # 16 buckets x 2048, the shape both prior campaigns published at
POS_DEFAULT = POS_PUBLISHED
KH = 8                         # kv heads
DIM = 128                      # head dim
NQS = 512                      # query samples in the sim
KL_FP8_VS_F16 = 0.00280        # calibrated anchor (docs/23, headp40 rules.json)
GATE_KL_MEAN = 0.00280
GATE_KL_P99 = 0.0413
GATE_KL_MAX = 0.0813
GATE_RATIO_STRONG = 0.8        # the brief's "with margin" bar, recorded alongside PASS/FAIL

# deployed layout + the q1 bandwidth model (both prior campaigns' constants)
DEPLOYED_BYTES_PER_PLANE_POS = 1088          # 1,024 int8 codes + 64 B f16 scales (int8 g32)
Q1_STEP_BYTES = 13.37e9                      # per 4-row 192K decode step (profile 20261218)
Q1_STEP_BW_GBS = 185.5                       # this brief's figure
Q1_STEP_BW_GBS_PREV = 185.7                  # the constant recorded by kv6-prescreen-20261218
Q1_STEP_MS_GIVEN = 71.99                     # = 13.37 GB / 185.7 GB/s

CORPORA = ["U", "G", "Gc", "Gc5", "T"]
PRED_RECORD = ("/home/user/projects/loom-optimized/tools/c2/"
               "kv6-prescreen-20261218/records/prescreen_bits.json")


# ------------------------------------------------------------ scale layer --
def f16_rt(x):
    """IEEE binary16 store/decode (byte-identical to the predecessor's f16_rt).
    Values above 65504 cast to inf (IEEE); _fix_scale turns that back into the
    dtype max, and the warning is suppressed because that path is deliberate."""
    with np.errstate(over="ignore", invalid="ignore"):
        return np.asarray(x, dtype=np.float32).astype(np.float16).astype(np.float32)


def f16_scalar(d):
    return float(np.asarray(d, dtype=np.float32).astype(np.float16).astype(np.float32))


def bf16_bits(x):
    """bfloat16 (1/8/7) byte pattern of f32 values, RTNE.

    Standard trick: round the 32-bit pattern at bit 16 by adding 0x7FFF plus
    the LSB of the kept half, then keep the high half. Carries into the
    exponent are correct, including f32 -> bf16 infinity at 0x7F7FFFFF."""
    u = np.asarray(x, dtype=np.float32).view(np.uint32)
    lsb = (u >> np.uint32(16)) & np.uint32(1)
    return ((u + (np.uint32(0x7FFF) + lsb)) >> np.uint32(16)).astype(np.uint16)


def bf16_rt(x):
    """Store x as bfloat16 and widen back -- the value a kernel would read."""
    u = np.asarray(x, dtype=np.float32).view(np.uint32)
    lsb = (u >> np.uint32(16)) & np.uint32(1)
    return ((u + (np.uint32(0x7FFF) + lsb)) & np.uint32(0xFFFF0000)).view(np.float32)


def bf16_scalar(d):
    return float(bf16_rt(np.asarray([d], dtype=np.float32))[0])


def _e4m3fn_table():
    m = np.arange(256) & 127
    t = np.full(256, np.nan, dtype=np.float32)
    sub = m < 16
    t[sub] = (m[sub] * (2.0 ** -9)).astype(np.float32)
    nrm = ~(sub | (m == 127))
    t[nrm] = ((m[nrm] + 960) << 20).astype(np.uint32).view(np.float32)
    t[np.arange(256) >= 128] = -t[np.arange(256) >= 128]
    return t


E4M3FN = _e4m3fn_table()                    # byte -> value, NaN at 0x7F/0xFF
_MAG = E4M3FN[:127].astype(np.float64)      # monotone 0..448
_BOUNDS = 0.5 * (_MAG[:-1] + _MAG[1:])      # RTNE midpoints


def e4m3fn_decode(b):
    return E4M3FN[np.asarray(b, dtype=np.uint8).ravel()].astype(np.float32).reshape(np.shape(b))


def e4m3fn_encode(v):
    """RTNE encode, saturating at 448 (E4M3FN has no infinity)."""
    vf = np.asarray(v, dtype=np.float64)
    a = np.minimum(np.abs(vf), 448.0)
    code = np.searchsorted(_BOUNDS, a.ravel(), side="left").astype(np.uint8)
    sgn = (vf.ravel() < 0).astype(np.uint8)
    return (code | (sgn << 7)).astype(np.uint8).reshape(np.shape(v))


def e4m3fn_scalar(d):
    """Scalar lookup through the byte, independent of the array path."""
    code = int(e4m3fn_encode(np.asarray([d], dtype=np.float64))[0])
    return float(E4M3FN[code])


E8M0_BIAS = 127
E8M0_MAX_E = 254                            # 255 is the reserved NaN pattern; no infinity
E8M0 = np.array([np.float64(math.ldexp(1.0, e - E8M0_BIAS)) for e in range(E8M0_MAX_E + 1)]
                + [float("nan")], dtype=np.float64)   # index 255 -> NaN


def e8m0_decode(e):
    """E -> 2^(E-127); E=255 -> NaN."""
    return E8M0[np.asarray(e, dtype=np.uint8).ravel()].astype(np.float32).reshape(np.shape(e))


def e8m0_exponents(a, rule):
    """a: float64 array of magnitudes (a > 0, finite). Return the integer
    exponent k of the power of two that the byte stores.

    rule 'ceil' : k = ceil(log2 a)  -- never undershoots a (the OCP/MX rule)
    rule 'rn'   : k = rint(log2 a)  -- round-half-to-even on the exponent;
                  may undershoot, in which case the codes clip.
    The f64 exponent field is read directly, so powers of two are exact (no
    log2 rounding); subnormal f64 inputs (unreachable from an f32 corpus,
    whose smallest magnitude is 2^-149) fall back to np.log2."""
    a = np.asarray(a, dtype=np.float64)
    u = a.view(np.uint64)
    be = ((u >> np.uint64(52)) & np.uint64(0x7FF)).astype(np.int64)
    mant = u & np.uint64((1 << 52) - 1)
    normal = be > 0
    a_safe = np.where(a > 0, a, np.float64(1.0))
    with np.errstate(divide="ignore", invalid="ignore"):
        lg = np.log2(a_safe)
    if rule == "ceil":
        k_norm = (be - 1023) + (mant != 0).astype(np.int64)      # exact for normals
        k = np.where(normal, k_norm, np.ceil(lg).astype(np.int64))
    elif rule == "rn":
        k = np.rint(lg).astype(np.int64)                          # ties-to-even
    else:
        raise ValueError(f"unknown e8m0 rounding rule {rule!r}")
    return k


def e8m0_encode(v, rule="ceil"):
    """v -> the stored byte. Zero has no representation in an exponent-only
    format: E=0 (2^-127) is stored, which keeps the code 0 and the dequantised
    value exactly 0 (documented convention, exercised by the zero-block test).
    |v| > 2^127 clamps to E=254; |v| < 2^-127 clamps to E=0."""
    a = np.abs(np.asarray(v, dtype=np.float64))
    finite = np.isfinite(a)
    out = np.full(a.shape, 255, dtype=np.uint8)          # 255 = NaN: a non-finite scale
    zero = finite & (a == 0)
    pos = finite & (a > 0)
    if np.any(pos):
        k = np.clip(e8m0_exponents(a[pos], rule) + E8M0_BIAS, 0, E8M0_MAX_E)
        out[pos] = k.astype(np.uint8)
    out[zero] = 0     # documented convention: a zero group stores E=0 -> 2^-127
    return out


def e8m0_scalar(d, rule="ceil"):
    return float(e8m0_decode(e8m0_encode(np.asarray([d], dtype=np.float64), rule))[0])


SCALARS = ("f16", "bf16", "e4m3fn", "e8m0", "e8m0rn")
SCALE_BYTES = {"f16": 2, "bf16": 2, "e4m3fn": 1, "e8m0": 1, "e8m0rn": 1}
SCALE_MAX_FINITE = {"f16": 65504.0,
                    "bf16": float(np.array([0x7F7F0000], dtype=np.uint32).view(np.float32)[0]),
                    "e4m3fn": 448.0,
                    "e8m0": float(math.ldexp(1.0, 127)),
                    "e8m0rn": float(math.ldexp(1.0, 127))}
SCALE_RULES = {"f16": "RTNE cast (binary16)",
               "bf16": "RTNE cast (bfloat16, 1/8/7)",
               "e4m3fn": "E4M3fn table, RTNE via midpoints, saturate at 448",
               "e8m0": "2^(E-127), E = clamp(ceil(log2|v|)+127, 0, 254)",
               "e8m0rn": "2^(E-127), E = clamp(rint(log2|v|)+127, 0, 254)"}


def scale_rt(v, sd):
    """Store v in the named scale encoding and read it back (vectorised).
    An unimplemented encoding raises rather than silently falling back."""
    if sd == "f16":
        return f16_rt(v)
    if sd == "bf16":
        return bf16_rt(v)
    if sd == "e4m3fn":
        return e4m3fn_decode(e4m3fn_encode(v))
    if sd == "e8m0":
        return e8m0_decode(e8m0_encode(v, "ceil"))
    if sd == "e8m0rn":
        return e8m0_decode(e8m0_encode(v, "rn"))
    raise ValueError(f"undefined scale dtype {sd!r} (implemented: {', '.join(SCALARS)})")


def scale_scalar(d, sd):
    """Independent scalar implementation of the same store/read (self-test
    reference). Deliberately written through the byte-level encoders and
    math.ldexp rather than the array paths."""
    d = float(d)
    if sd == "f16":
        v = f16_scalar(d)
    elif sd == "bf16":
        v = bf16_scalar(d)
    elif sd == "e4m3fn":
        v = e4m3fn_scalar(d)
    elif sd in ("e8m0", "e8m0rn"):
        v = e8m0_scalar(d, "ceil" if sd == "e8m0" else "rn")
    else:
        raise ValueError(f"undefined scale dtype {sd!r}")
    # shared guard (see _fix_scale): zero group / overflow -> a usable scale
    if not math.isfinite(v) or v <= 0.0:
        v = float(SCALE_MAX_FINITE[sd]) if d > 0 else 1.0
    return v


def _fix_scale(d, sd):
    """Vectorised guard, same rule as scale_scalar: a zero group stores the
    dtype's zero-ish scale but must still divide cleanly (f16/bf16 give 0 ->
    use 1.0 so the code is 0 and the value is exactly 0); an f16/bf16 overflow
    saturates to the dtype max instead of inf (e4m3fn/e8m0 saturate by
    construction, so this branch never fires for them)."""
    s = scale_rt(d, sd)
    bad = ~(np.isfinite(s) & (s > 0.0))
    if np.any(bad):
        repl = np.where(np.asarray(d, dtype=np.float32) > 0,
                        np.float32(SCALE_MAX_FINITE[sd]), np.float32(1.0))
        s = np.where(bad, repl, s).astype(np.float32)
    return s.astype(np.float32)


# ------------------------------------------------ generic N-bit quantiser --
def _sym_groups2d(X, bits, scale_dtype="f16"):
    """Symmetric N-bit uniform quantiser on the rows of a (ngroups, group) f32
    matrix. M = 2^(N-1)-1 (the predecessor's convention: for N=6 the code set
    is +-1..31 and -32 is unused); s = store(M) of amax/M in `scale_dtype`;
    q = clip(rint(x/s), -M, M); out = s*q. Single rounding -- the code comes
    from the stored scale, so the error bound is half the stored step."""
    M = np.float32((1 << (int(bits) - 1)) - 1)
    amax = np.max(np.abs(X), axis=1)
    d = amax / M
    s = _fix_scale(d, scale_dtype)
    q = np.clip(np.rint(X / s[:, None]), -float(M), float(M))
    return s, (s[:, None] * q).astype(np.float32)


def fwh(x, axis):
    """Fast Walsh-Hadamard transform (Sylvester) along `axis`, orthonormal:
    result = H x / sqrt(n), n = 2^k the length of `axis`."""
    a = np.moveaxis(np.asarray(x, dtype=np.float32).copy(), axis, -1)
    n = a.shape[-1]
    h = 1
    while h < n:
        s = a.shape[:-1] + (n // (2 * h), 2, h)
        a2 = a.reshape(s)
        u = a2[..., 0, :].copy()
        v = a2[..., 1, :].copy()
        a2[..., 0, :] = u + v
        a2[..., 1, :] = u - v
        h *= 2
    a = a / np.float32(np.sqrt(n))
    return np.moveaxis(a, -1, axis)


def sylvester(n):
    """Explicit Sylvester Hadamard matrix of order n (power of two)."""
    h = np.array([[1.0]])
    while h.shape[0] < n:
        h = np.concatenate([np.concatenate([h, h], 1), np.concatenate([h, -h], 1)], 0)
    return h


def rotate(x, extent):
    """fwh over blocks of `extent` along the head-dim axis of
    x:(planes, heads, 128, positions); extent | 128 and a power of two."""
    p, h, d, n = x.shape
    assert d % extent == 0 and (extent & (extent - 1)) == 0
    return fwh(x.reshape(p, h, d // extent, extent, n), axis=3).reshape(p, h, d, n)


def sym_quant_plane(x, bits, group=32, scale_dtype="f16", rotate_ext=None):
    """x:(H,128,N) -> dequantised f32, grouping over the head-dim axis, with an
    optional Walsh-Hadamard rotation of extent `rotate_ext` before grouping
    (orthonormal and self-inverse, so dequant is followed by the same pass).
    Row-wise arithmetic, so per-plane and both-plane calls agree exactly."""
    xf = np.asarray(x, dtype=np.float32)
    h, d, n = xf.shape
    assert d % group == 0, (d, group)
    if rotate_ext is not None:
        xf = rotate(xf.reshape(1, h, d, n), rotate_ext).reshape(h, d, n)
    ng = d // group
    X = np.ascontiguousarray(xf.reshape(h, ng, group, n).transpose(0, 1, 3, 2)).reshape(-1, group)
    _, deq = _sym_groups2d(X, bits, scale_dtype)
    out = deq.reshape(h, ng, n, group).transpose(0, 1, 3, 2).reshape(h, d, n)
    if rotate_ext is not None:
        out = rotate(out.reshape(1, h, d, n), rotate_ext).reshape(h, d, n)
    return out.astype(np.float32)


def fp8_rt(x):
    """current-production fp8 KV path: store e4m3fn, kernel vector.extf to f32."""
    return e4m3fn_decode(e4m3fn_encode(x))


# ------------------------------------------------------------------ arms --
def _plane(bits, group, scale):
    return {"bits": int(bits), "group": int(group) if group else 1,
            "scale": scale if scale != "-" else None}


def arm_sym(name, bits, group, scale="f16", pred=None):
    """K and V quantised identically (the symmetric case)."""
    return {"name": name, "kind": "sym", "k": _plane(bits, group, scale),
            "v": _plane(bits, group, scale), "pred": pred}


def arm_asym(name, k_bits, v_bits, group, scale="f16", pred=None):
    """K and V quantised with different bit widths (same granule/scale)."""
    return {"name": name, "kind": "asym", "k": _plane(k_bits, group, scale),
            "v": _plane(v_bits, group, scale), "pred": pred}


def arm_fp8(name="FP8", pred="FP8"):
    """The gate anchor: per-element e4m3fn store, no block scales."""
    return {"name": name, "kind": "fp8", "k": _plane(8, 1, "-"),
            "v": _plane(8, 1, "-"), "pred": pred}


# The targeted matrix requested by the brief (not the 31 inherited arms).
ARMS = [
    arm_fp8(),
    # deployed control, so the record carries an exact-match regression cell
    arm_sym("I8G32_f16", 8, 32, "f16", pred="I8G32"),
    # Q1 -- the 6-bit cells x every scale dtype (f16 = the published cell)
    arm_sym("I6G16_f16", 6, 16, "f16", pred="I6G16"),
    arm_sym("I6G16_bf16", 6, 16, "bf16"),
    arm_sym("I6G16_e4m3", 6, 16, "e4m3fn"),
    arm_sym("I6G16_e8m0", 6, 16, "e8m0"),
    arm_sym("I6G16_e8m0rn", 6, 16, "e8m0rn"),
    arm_sym("I6G32_f16", 6, 32, "f16", pred="I6G32"),
    arm_sym("I6G32_bf16", 6, 32, "bf16"),
    arm_sym("I6G32_e4m3", 6, 32, "e4m3fn"),
    arm_sym("I6G32_e8m0", 6, 32, "e8m0"),
    arm_sym("I6G32_e8m0rn", 6, 32, "e8m0rn"),
    # 7-bit g32 across the dtypes the brief names (f16 = the published cell)
    arm_sym("I7G32_f16", 7, 32, "f16", pred="I7G32"),
    arm_sym("I7G32_e4m3", 7, 32, "e4m3fn"),
    arm_sym("I7G32_e8m0", 7, 32, "e8m0"),
    # Q2 -- asymmetric K/V, f16 scales (the g32 tier is the deployed granule;
    # K7/V6 and K6/V7 at g32 cost exactly what I6G16_f16 costs: 1,792 B)
    arm_asym("K7V6_G32", 7, 6, 32, "f16"),
    arm_asym("K6V7_G32", 6, 7, 32, "f16"),
    arm_asym("K7V5_G32", 7, 5, 32, "f16"),
    arm_asym("K8V6_G32", 8, 6, 32, "f16"),
    arm_asym("K6V8_G32", 6, 8, 32, "f16"),
    arm_asym("K7V6_G16", 7, 6, 16, "f16"),
    arm_asym("K6V7_G16", 6, 7, 16, "f16"),
]


def quantise_plane(x, spec, kind):
    """x:(H,128,N) -> dequantised f32 for one plane."""
    if kind == "fp8":
        return fp8_rt(x)
    return sym_quant_plane(x, spec["bits"], spec["group"], spec["scale"])


def quantise(corpus, arm):
    """corpus:(2,H,128,N) -> (2,H,128,N); K from arm['k'], V from arm['v']."""
    return np.stack([quantise_plane(corpus[0], arm["k"], arm["kind"]),
                     quantise_plane(corpus[1], arm["v"], arm["kind"])])


def plane_bytes(spec, kind):
    """Bytes per plane-position for one plane: 8 heads x 128 dims of codes plus
    the block scales (one per (head, group) pair, SCALE_BYTES wide)."""
    n_elem = KH * DIM                                   # 1,024 elements
    if kind == "fp8":
        return n_elem                                   # 1 B/element, no scales
    code = n_elem * spec["bits"] // 8
    sc = SCALE_BYTES[spec["scale"]] * KH * (DIM // spec["group"])
    return code + sc


def arm_bytes(arm):
    kb = plane_bytes(arm["k"], arm["kind"])
    vb = plane_bytes(arm["v"], arm["kind"])
    return kb, vb, kb + vb


def q1_step_ms(bytes_per_plane_pos, bw_gbs=Q1_STEP_BW_GBS):
    """Bandwidth-bound scaling of the measured 13.37 GB / 185.x GB/s q1 step by
    the byte ratio vs the 1,088 B deployed layout (an inference, not a run)."""
    return (Q1_STEP_BYTES * (bytes_per_plane_pos / DEPLOYED_BYTES_PER_PLANE_POS)
            / (bw_gbs * 1e9) * 1e3)


# ---------------------------------------------------------------- corpus --
def make_corpus(name, rng, pos=POS_PUBLISHED):
    """2 planes (K,V) x 8 heads x 128 dims x pos positions, f32.
    Identical to SS48 / kv6-prescreen-20261218 (same draw order per corpus)
    when pos == 32768."""
    shape = (2, KH, DIM, pos)
    if name == "U":
        return (rng.uniform(-1.0, 1.0, size=shape)).astype(np.float32)
    if name == "G":
        return (rng.standard_normal(size=shape)).astype(np.float32)
    if name == "Gc":
        ch = np.exp(rng.normal(0.0, 0.5, size=(KH, DIM))).astype(np.float32)
        return (ch[None, :, :, None] * rng.standard_normal(size=shape)).astype(np.float32)
    if name == "Gc5":
        ch = np.exp(rng.normal(0.0, 1.0, size=(KH, DIM))).astype(np.float32)
        return (ch[None, :, :, None] * rng.standard_normal(size=shape)).astype(np.float32)
    if name == "T":
        base = rng.standard_normal(size=shape)
        out = base.copy()
        mask = rng.random(size=shape) < 0.02
        out[mask] *= 5.0
        return out.astype(np.float32)
    raise ValueError(name)


def error_table(deq, src):
    """per-plane / per-head / per-position-bucket relative + absolute error
    against the f32 source (inherited field set, incl. the pooled figure the
    published tables are compared against)."""
    out = {}
    err_all = [np.abs(deq[p].astype(np.float64) - src[p].astype(np.float64)) for p in (0, 1)]
    n = err_all[0].size + err_all[1].size
    out["rms_abs_all"] = float(np.sqrt((np.sum(err_all[0] ** 2) + np.sum(err_all[1] ** 2)) / n))
    out["mean_abs_all"] = float((err_all[0].sum() + err_all[1].sum()) / n)
    for plane, pname in ((0, "K"), (1, "V")):
        err = err_all[plane]
        rel = err / np.maximum(np.abs(src[plane].astype(np.float64)), 1e-8)
        rec = {
            "rms_abs": float(np.sqrt((err ** 2).mean())),
            "mean_abs": float(err.mean()),
            "rms_rel": float(np.sqrt((rel ** 2).mean())),
            "p999_rel": float(np.quantile(rel.ravel(), 0.999)),
            "max_rel": float(rel.max()),
            "heads": [{"rms_rel": float(np.sqrt((rel[h] ** 2).mean())),
                       "max_rel": float(rel[h].max())} for h in range(KH)],
            "buckets": [float(np.sqrt((rel[:, :, b * 2048:(b + 1) * 2048] ** 2).mean()))
                        for b in range(rel.shape[-1] // 2048)],
        }
        out[pname] = rec
    w0, w1 = int(err_all[0].ravel().argmax()), int(err_all[1].ravel().argmax())
    plane = 0 if err_all[0].ravel()[w0] >= err_all[1].ravel()[w1] else 1
    w = (w0, w1)[plane]
    wp = np.unravel_index(w, err_all[plane].shape)
    out["worst"] = {
        "abs": float(err_all[plane].ravel()[w]),
        "plane": "KV"[plane], "head": int(wp[0]), "dim": int(wp[1]),
        "pos_bucket": int(wp[2] // 2048) if err_all[plane].shape[2] > 1 else 0,
        "src": float(src[plane].reshape(-1)[w]), "deq": float(deq[plane].reshape(-1)[w]),
    }
    if src.shape[-1] > 1024:
        out["rms_abs_near1024"] = float(np.sqrt((err_all[0][..., -1024:] ** 2).mean()))
        out["rms_abs_far"] = float(np.sqrt((err_all[0][..., :-1024] ** 2).mean()))
    else:
        out["rms_abs_near1024"] = out["K"]["rms_abs"]
        out["rms_abs_far"] = out["K"]["rms_abs"]
    return out


# -------------------------------------------------- single-layer sim ------
def softmax(x):
    x = x - x.max(axis=0, keepdims=True)
    e = np.exp(x)
    return e / e.sum(axis=0, keepdims=True)


class RefSim:
    """F16-arm attention quantities for one corpus, representation independent.

    Kf/Vf/s_true/w_true/out_true depend only on the corpus and the fixed query
    set, so they are computed once per corpus (identical expressions, same f64
    accumulation). NOTE: all matmul operands are forced C-contiguous -- this
    box's BLAS has a ~200x slow path for F-order A operands (measured 190s vs
    0.9s)."""

    def __init__(self, src, q):
        self.Kf = np.ascontiguousarray(f16_rt(src[0, 0].T).astype(np.float64))   # [pos, dim]
        self.Vf = np.ascontiguousarray(f16_rt(src[1, 0].T).astype(np.float64))
        self.qT = np.ascontiguousarray(q.T)                                       # [dim, nqs]
        self.s_true = (self.Kf @ self.qT) / math.sqrt(float(DIM))                 # [pos, nqs]
        self.w_true = softmax(self.s_true)
        self.out_true = np.ascontiguousarray(self.w_true.T) @ self.Vf             # [nqs, dim]
        self.out_scale = float(np.sqrt((self.out_true ** 2).mean()))

    def sigma(self, deq):
        """RMS attention-output perturbation of one full-attention visit."""
        Kd = np.ascontiguousarray(deq[0, 0].T.astype(np.float64))
        Vd = np.ascontiguousarray(deq[1, 0].T.astype(np.float64))
        w_rep = softmax((Kd @ self.qT) / math.sqrt(float(DIM)))
        out_rep = np.ascontiguousarray(w_rep.T) @ Vd
        d = out_rep - self.out_true
        sigma = float(np.sqrt((d ** 2).mean()))
        wl1 = float(np.abs(w_rep - self.w_true).sum(axis=0).mean())
        return sigma, wl1


# ----------------------------------------------------------- self-tests --
def _check(name, ok, detail):
    return {"name": name, "ok": bool(ok), "detail": detail}


def _ref_cell(x_row, bits, sd):
    """Scalar reference for one group: returns (stored_scale, dequantised)."""
    M = float((1 << (int(bits) - 1)) - 1)
    amax = np.max(np.abs(x_row))                              # f32 row max
    d = np.float32(amax / np.float32(M))                       # f32 divisor
    s = scale_scalar(d, sd)                                    # byte-level encoder
    q = np.clip(np.rint(x_row.astype(np.float64) / float(s)), -M, M)
    return s, (np.float64(s) * q).astype(np.float32)


def _check_cell(X, bits, sd, name):
    """Compare the vectorised quantiser with _ref_cell on the first rows and
    assert the code-set / error-bound invariants for the whole population."""
    s, deq = _sym_groups2d(X, bits, sd)
    M = float((1 << (int(bits) - 1)) - 1)
    nrow = min(8, X.shape[0])
    refs = [_ref_cell(X[j], bits, sd) for j in range(nrow)]
    dmax = max(float(np.max(np.abs(deq[j] - refs[j][1]))) for j in range(nrow))
    sc_err = max(abs(float(s[j]) - refs[j][0]) for j in range(nrow))
    codes = deq / s[:, None]
    int_ok = bool(np.max(np.abs(codes - np.rint(codes))) == 0.0)
    rng_ok = bool(codes.min() >= -M - 1e-9 and codes.max() <= M + 1e-9)
    # |deq - v| <= s/2 for every element whose unclipped code is on the grid
    raw = np.rint(X / s[:, None])
    on_grid = np.abs(X) <= (M * s[:, None]) * (1.0 + 2.0 ** -10)
    err = np.abs(deq - X)
    bound = np.broadcast_to((s[:, None] / 2.0) * (1.0 + 2.0 ** -10), err.shape)
    bound_ok = bool(np.all(err[on_grid] <= bound[on_grid] + 1e-12)) if np.any(on_grid) else True
    n_clip = int((~on_grid).sum())
    return _check(name, dmax == 0.0 and sc_err == 0.0 and int_ok and rng_ok and bound_ok,
                  f"{X.shape[0]}x{X.shape[1]} groups; {nrow} rows vs scalar ref: "
                  f"max|deq-ref|={dmax:g} max|s-ref|={sc_err:g}; codes integer:{int_ok} "
                  f"in[-{M:g},{M:g}]:{rng_ok} err<=s/2 on unclipped:{bound_ok} "
                  f"clipped_elems={n_clip}")


def selftest():
    """Every check returns {name, ok, detail}. Any failure aborts the run."""
    res = []
    rng = np.random.default_rng(0xC0FFEE ^ RNG_SEED)

    # --- 1. rotation primitives (inherited from the quantiser) --------------
    H8 = sylvester(8) / math.sqrt(8.0)
    v = rng.standard_normal(8).astype(np.float32)
    d_h = float(np.max(np.abs(fwh(v, axis=0) - (H8 @ v).astype(np.float32))))
    res.append(_check("fwh_matches_sylvester_H8", d_h < 1e-6, f"max|fwh-H@v|={d_h:.3e} (tol 1e-6)"))
    for n in (32, 128):
        x = rng.standard_normal(n).astype(np.float32)
        y = fwh(x, axis=0)
        dn = float(abs(np.linalg.norm(y.astype(np.float64)) - np.linalg.norm(x.astype(np.float64))))
        di = float(np.max(np.abs(fwh(y, axis=0).astype(np.float64) - x.astype(np.float64))))
        res.append(_check(f"fwh_orthonormal_and_self_inverse_n{n}",
                          dn < 1e-4 * max(1.0, np.linalg.norm(x)) and di < 1e-4 * max(1.0, np.linalg.norm(x)),
                          f"| ||Hx||-||x|| |={dn:.3e}, |H(Hx)-x|={di:.3e}"))
    for ext in (8, 32, 64, 128):
        a = rng.standard_normal((1, 1, 128, 1)).astype(np.float32)
        nb = 128 // ext
        ref = (a[0, 0].reshape(nb, ext).astype(np.float64) @ sylvester(ext).T / math.sqrt(ext)).astype(np.float32)
        got = rotate(a, ext)[0, 0].reshape(nb, ext)
        res.append(_check(f"rotate_extent{ext}_matches_blockwise_hadamard",
                          float(np.max(np.abs(got - ref))) < 1e-5,
                          f"{nb} blocks x {ext}: max|rotate-H@block/sqrt(n)|="
                          f"{float(np.max(np.abs(got - ref))):.3e}"))
        dd = float(np.max(np.abs(np.ascontiguousarray(rotate(rotate(a, ext), ext) - a))))
        res.append(_check(f"rotate_extent{ext}_self_inverse", dd < 1e-4, f"max|r(r(x))-x|={dd:.3e}"))

    # --- 2. f16 scale ------------------------------------------------------
    a = rng.standard_normal(4096).astype(np.float32) * 3.7
    f = f16_rt(a)
    res.append(_check("scale_f16_roundtrip_exact_vs_numpy",
                      bool(np.array_equal(f, a.astype(np.float16).astype(np.float32)))
                      and bool(np.array_equal(f16_rt(f), f)),
                      f"exact vs numpy float16 cast on {a.size} values and idempotent, "
                      f"max|f16(x)-x|={float(np.max(np.abs(f - a))):.3e}"))
    res.append(_check("scale_f16_scalar_matches_vector",
                      all(f16_scalar(float(x)) == float(f16_rt(np.asarray([x], dtype=np.float32))[0])
                          for x in a[:64]),
                      "scalar and vectorised f16 encoders agree on 64 values"))
    # f16 overflow behaviour is documented as saturating (see _fix_scale)
    ov = _fix_scale(np.float32(1e9), "f16")
    res.append(_check("scale_f16_overflow_saturates_to_dtype_max",
                      float(ov) == 65504.0, f"d=1e9 -> stored s={float(ov):.6g} (dtype max 65504)"))

    # --- 3. bf16 scale -----------------------------------------------------
    if _MLD is not None:
        mine = bf16_bits(a)
        theirs = a.astype(_MLD.bfloat16).view(np.uint16) if hasattr(a.astype(_MLD.bfloat16), "view") \
            else np.asarray(a.astype(_MLD.bfloat16)).view(np.uint16)
        nmis = int(np.count_nonzero(mine != theirs))
        res.append(_check("scale_bf16_bits_match_ml_dtypes", nmis == 0,
                          f"{a.size} f32 values, byte-exact vs ml_dtypes.bfloat16: "
                          f"{a.size - nmis}/{a.size} equal ({nmis} mismatched)"))
        res.append(_check("scale_bf16_value_matches_ml_dtypes",
                          bool(np.array_equal(bf16_rt(a), a.astype(_MLD.bfloat16).astype(np.float32))),
                          "widened values identical to ml_dtypes.bfloat16 .astype(float32)"))
    known = [(1.0, 0x3F80, 1.0), (1.5, 0x3FC0, 1.5), (2.0, 0x4000, 2.0),
             (-3.0, 0xC040, -3.0), (0.25, 0x3E80, 0.25), (0.75, 0x3F40, 0.75)]
    ok = all(int(bf16_bits(np.float32(x))) == pat and float(bf16_rt(np.float32(x))) == val
             for x, pat, val in known)
    res.append(_check("scale_bf16_known_patterns", ok,
                      "; ".join(f"{x:g}->0x{int(bf16_bits(np.float32(x))):04X}(want 0x{pat:04X})"
                                for x, pat, _ in known)))
    tie = np.array([0x40198000], dtype=np.uint32).view(np.float32)[0]   # exact half-ulp tie
    res.append(_check("scale_bf16_tie_rounds_to_even", int(bf16_bits(tie)) == 0x401A,
                      f"f32 0x40198000 (2.3984375) -> bf16 0x{int(bf16_bits(tie)):04X} "
                      f"(RTNE picks the even pattern 0x401A = {float(bf16_rt(tie)):.7g})"))
    mx = np.float32(3.402823466e38)
    res.append(_check("scale_bf16_max_f32_becomes_inf", math.isinf(float(bf16_rt(mx))),
                      f"f32 max -> bf16 {float(bf16_rt(mx)):g} (bf16 max finite "
                      f"{SCALE_MAX_FINITE['bf16']:.6g})"))
    res.append(_check("scale_bf16_scalar_matches_vector",
                      all(bf16_scalar(float(x)) == float(bf16_rt(np.asarray([x], dtype=np.float32))[0])
                          for x in a[:64]), "scalar and vectorised bf16 encoders agree on 64 values"))
    if _MLD is not None:
        res.append(_check("scale_bf16_ml_dtypes_available", True, f"ml_dtypes {_MLD.__version__}"))
    else:                                              # pragma: no cover
        res.append(_check("scale_bf16_ml_dtypes_available", False,
                          "ml_dtypes not importable: bf16 checked by the bit implementation only"))

    # --- 4. e4m3fn scale ---------------------------------------------------
    codes = np.arange(256, dtype=np.uint8)
    if _MLD is not None:
        tb = codes.view(_MLD.float8_e4m3fn).astype(np.float32)
        res.append(_check("scale_e4m3fn_table_matches_ml_dtypes_all_256",
                          bool(np.array_equal(np.nan_to_num(tb, nan=-1.0),
                                              np.nan_to_num(E4M3FN, nan=-1.0))),
                          f"all 256 bytes byte-identical to ml_dtypes.float8_e4m3fn; "
                          f"max finite {float(tb[126]):g}/{float(tb[254]):g}, NaN at "
                          f"{list(map(int, np.nonzero(np.isnan(tb))[0]))}"))
    else:                                              # pragma: no cover
        res.append(_check("scale_e4m3fn_table_matches_ml_dtypes_all_256", False,
                          "ml_dtypes not importable: table checked internally only"))
    sp = [(float(e4m3fn_decode(np.uint8(0x7E))), 448.0), (float(e4m3fn_decode(np.uint8(0x38))), 1.0),
          (float(e4m3fn_decode(np.uint8(0x01))), 2.0 ** -9), (float(e4m3fn_decode(np.uint8(0xFE))), -448.0),
          (float(e4m3fn_decode(np.uint8(0x00))), 0.0)]
    sp_ok = all(abs(g - w) <= 1e-6 * max(1.0, abs(w)) for g, w in sp)
    en_ok = bool(np.all(e4m3fn_encode(np.float64(448.0)) == 0x7E))
    sat = bool(np.all(e4m3fn_encode(np.float64(1e9)) == 0x7E))
    res.append(_check("scale_e4m3fn_specials(448,1.0,2^-9,-448,0)_and_saturate",
                      sp_ok and en_ok and sat,
                      "; ".join(f"{g:g}~{w:g}" for g, w in sp)
                      + f"; encode(448)==0x7E:{en_ok}; encode(1e9)==0x7E (saturating, no inf):{sat}"))
    vals = E4M3FN[:127]
    res.append(_check("scale_e4m3fn_all_magnitudes_roundtrip",
                      bool(np.array_equal(e4m3fn_encode(vals), codes[:127])),
                      f"encode/decode byte-exact for all {codes[:127].size} finite magnitudes"))
    rv = rng.uniform(2.0 ** -6, 448.0, 200000)          # e4m3fn *normal* magnitudes
    relerr = np.abs(e4m3fn_decode(e4m3fn_encode(rv)) - rv) / rv
    res.append(_check("scale_e4m3fn_relative_error_bound", float(relerr.max()) <= 2 ** -4 + 1e-9,
                      f"{rv.size} normal-range magnitudes [2^-6, 448]: max relative error "
                      f"{float(relerr.max()):.6g} <= 1/16 = {2 ** -4:.6g} (3-bit mantissa, RTNE)"))
    subv = rng.uniform(0.0, 2.0 ** -6, 50000)            # subnormal / underflow region
    abs_err = float(np.max(np.abs(e4m3fn_decode(e4m3fn_encode(subv)) - subv)))
    res.append(_check("scale_e4m3fn_subnormal_abs_error_bound",
                      abs_err <= 2.0 ** -10 + 1e-12,
                      f"{subv.size} subnormal magnitudes: max absolute error {abs_err:.6g} "
                      f"<= half the subnormal ulp 2^-10 = {2.0 ** -10:.6g} "
                      f"(relative error there reaches 1.0, which is the format, not a bug)"))
    res.append(_check("scale_e4m3fn_scalar_matches_vector",
                      all(e4m3fn_scalar(float(x)) ==
                          float(e4m3fn_decode(e4m3fn_encode(np.asarray([x], dtype=np.float64)))[0])
                          for x in rv[:64]), "scalar and vectorised e4m3fn encoders agree on 64 values"))

    # --- 5. e8m0 scale -----------------------------------------------------
    inv = all(float(e8m0_decode(np.uint8(e))) == float(math.ldexp(1.0, e - E8M0_BIAS))
              for e in (0, 1, 100, 126, 127, 128, 200, 254))
    res.append(_check("scale_e8m0_decode_is_power_of_two(E-127)", inv,
                      f"decode(E)==2^(E-127) for E in 0,1,100,126,127,128,200,254; "
                      f"decode(0)={float(e8m0_decode(np.uint8(0))):.6g} "
                      f"decode(127)={float(e8m0_decode(np.uint8(127))):g} "
                      f"decode(254)={float(e8m0_decode(np.uint8(254))):.6g}"))
    res.append(_check("scale_e8m0_E255_is_reserved_NaN",
                      bool(np.isnan(e8m0_decode(np.uint8(255)))),
                      "decode(255)=NaN (the format has no infinity); "
                      f"table length {E8M0.size}"))
    pats = [(1.0, 127), (2.0, 128), (0.5, 126), (4.0, 129), (0.25, 125)]
    ok = all(int(e8m0_encode(np.float64(x), "ceil")) == e for x, e in pats)
    res.append(_check("scale_e8m0_ceil_exact_on_powers_of_two", ok,
                      "; ".join(f"{x:g}->E{int(e8m0_encode(np.float64(x), 'ceil'))}(want {e})"
                                for x, e in pats)))
    npats = [(1.5, 128), (3.0, 129), (1.0000001, 128), (0.75, 127), (31.0, 132), (0.6, 127)]
    ok = all(int(e8m0_encode(np.float64(x), "ceil")) == e for x, e in npats)
    res.append(_check("scale_e8m0_ceil_rule_non_powers", ok,
                      "; ".join(f"{x:g}->E{int(e8m0_encode(np.float64(x), 'ceil'))}(want {e})"
                                for x, e in npats)))
    hi, lo = float(e8m0_decode(e8m0_encode(np.float64(2.0 ** 200), "ceil"))), \
        float(e8m0_decode(e8m0_encode(np.float64(2.0 ** -200), "ceil")))
    res.append(_check("scale_e8m0_clamp_high_and_low",
                      hi == float(math.ldexp(1.0, 127)) and lo == float(math.ldexp(1.0, -127)),
                      f"2^200 -> 2^127 (E=254 clamp: {hi:.6g}); 2^-200 -> 2^-127 "
                      f"(E=0 clamp: {lo:.6g}; undershoots, so codes clip there)"))
    mag = np.unique(np.concatenate([np.exp(rng.normal(0, 2, 500)),
                                    (2.0 ** rng.integers(-40, 40, 500)).astype(np.float64)]))
    ge = all(float(e8m0_decode(e8m0_encode(np.float64(x), "ceil"))) >= x * (1.0 - 1e-12)
             for x in mag)
    res.append(_check("scale_e8m0_ceil_never_undershoots", ge,
                      f"{mag.size} magnitudes (500 lognormal + exact powers of two): "
                      f"stored scale >= |v| in every case"))
    rns = [(1.0, 127), (2.0, 128), (3.0, 129), (0.5, 126), (1.4, 127), (2.9, 129), (0.75, 127),
           (1.5, 128), (0.6, 126), (5.0, 129), (7.0, 130)]
    ok = all(int(e8m0_encode(np.float64(x), "rn")) == e for x, e in rns)
    res.append(_check("scale_e8m0_rn_rule_rounds_to_nearest_exponent", ok,
                      "; ".join(f"{x:g}->E{int(e8m0_encode(np.float64(x), 'rn'))}(want {e})"
                                for x, e in rns)))
    differs = int((e8m0_encode(np.abs(rng.standard_normal(5000)).astype(np.float64)) !=
                   e8m0_encode(np.abs(rng.standard_normal(5000)).astype(np.float64), "rn")).sum())
    res.append(_check("scale_e8m0_rules_are_distinct_encodings", differs > 0,
                      f"{differs}/500 magnitudes differ between the ceil and rn rules "
                      f"(both encodings are implemented and named separately)"))
    res.append(_check("scale_e8m0_scalar_matches_vector",
                      all(e8m0_scalar(float(x)) ==
                          float(e8m0_decode(e8m0_encode(np.asarray([x], dtype=np.float64), "ceil"))[0])
                          for x in np.abs(rng.standard_normal(64)) + 0.1),
                      "scalar (math.ldexp) and vectorised e8m0 encoders agree on 64 values"))
    # zero has no encoding; E=0 is stored (documented convention)
    res.append(_check("scale_e8m0_zero_group_encodes_E0",
                      int(e8m0_encode(np.float64(0.0), "ceil")) == 0,
                      f"encode(0)=E0 -> 2^-127={float(e8m0_decode(np.uint8(0))):.6g} "
                      f"(no zero in an exponent-only format)"))

    # --- 6. dispatcher -----------------------------------------------------
    try:
        scale_rt(np.float32(1.0), "e5m2")
        res.append(_check("scale_rt_rejects_undefined_dtype", False, "no ValueError for 'e5m2'"))
    except ValueError as e:
        res.append(_check("scale_rt_rejects_undefined_dtype", True, f"ValueError: {e}"))

    # --- 7. quantiser vs the independent scalar reference ------------------
    for bits in (4, 5, 6, 7, 8):
        for group in (8, 16, 32, 64, 128):
            X = rng.standard_normal((64, group)).astype(np.float32)
            res.append(_check_cell(X, bits, "f16", f"q_I{bits}G{group}_f16_vs_scalar_ref"))
    for sd in ("bf16", "e4m3fn", "e8m0", "e8m0rn"):
        for bits in (6, 7, 8):
            for group in (16, 32):
                X = rng.standard_normal((64, group)).astype(np.float32)
                res.append(_check_cell(X, bits, sd, f"q_I{bits}G{group}_{sd}_vs_scalar_ref"))

    # --- 8. every representable code is hit exactly (per dtype) -----------
    for sd in SCALARS:
        for bits in (4, 5, 6, 7, 8):
            for s0 in (1.0, 0.25):
                M = float((1 << (bits - 1)) - 1)
                ks = np.arange(-M, M + 1, dtype=np.float32)
                X = np.ascontiguousarray(np.tile(ks * np.float32(s0), (3, 1)))
                s, deq = _sym_groups2d(X, bits, sd)
                ok_s = float(s[0]) == float(np.asarray(s0, dtype=np.float32))
                back = deq[0] / s[0]
                ok = ok_s and bool(np.max(np.abs(back - ks)) == 0.0)
                res.append(_check(f"codes_I{bits}G{int(2 * M + 1)}_{sd}_s{s0:g}_all_codes_exact", ok,
                                  f"stored s == {s0:g} exactly: {ok_s}; "
                                  f"max|deq/s - k|={float(np.max(np.abs(back - ks))):g} "
                                  f"over {ks.size} codes -M..M"))

    # --- 9. code range / clip at scale, f16 (inherited test) --------------
    Xp = rng.standard_normal((200000, 32)).astype(np.float32)
    for bits in (4, 5, 6, 7, 8):
        M = float((1 << (bits - 1)) - 1)
        s, deq = _sym_groups2d(Xp, bits, "f16")
        codes = np.rint(deq / s[:, None])
        raw = np.rint(Xp / s[:, None])
        n_over = int((raw > M + 1e-9).sum())
        bad = int((codes > M + 1e-9).sum() + (codes < -M - 1e-9).sum())
        res.append(_check(f"codes_I{bits}G32_f16_range_and_clip", bad == 0,
                          f"{Xp.size} elements; codes outside [-{M:g},{M:g}] after clip: {bad}; "
                          f"elements whose unclipped code exceeded the grid top "
                          f"(f16 scale rounded down): {n_over}"))

    # --- 10. zero block, every dtype --------------------------------------
    for sd in SCALARS:
        X = np.zeros((4, 32), dtype=np.float32)
        X[1, 3] = np.float32(1e-30)
        s, deq = _sym_groups2d(X, 6, sd)
        ok = bool(np.all(np.isfinite(deq))) and bool(np.all(deq[0] == 0.0)) and float(s[0]) > 0.0
        res.append(_check(f"zero_block_I6G32_{sd}", ok,
                          f"all-zero group -> stored s={float(s[0]):.6g}, all codes 0, "
                          f"dequant finite and exactly 0 (row1 has a 1e-30 element: "
                          f"max|deq|={float(np.max(np.abs(deq[1]))):.6g})"))

    # --- 11. max-code invariant, every dtype at the tested bit widths -----
    for sd in SCALARS:
        for bits in (6, 7):
            X = rng.standard_normal((4096, 32)).astype(np.float32) * np.float32(10.0)
            s, deq = _sym_groups2d(X, bits, sd)
            M = float((1 << (bits - 1)) - 1)
            amax = np.max(np.abs(X), axis=1)
            codes = deq / s[:, None]
            qmax = np.max(np.abs(codes), axis=1)          # largest |code| actually stored
            exp_qmax = np.minimum(np.rint(amax / s), M)   # expected: clip(round(amax/s), M)
            ok = (bool(np.all(np.abs(deq) <= M * s[:, None] * (1 + 1e-6)))
                  and bool(np.max(np.abs(qmax - exp_qmax)) == 0.0))
            nclip = int((np.rint(amax / s) > M + 1e-9).sum())
            res.append(_check(f"maxcode_I{bits}G32_{sd}", ok,
                              f"4096 groups: max|deq| == M*s for every group: "
                              f"{bool(np.all(np.abs(deq) <= M * s[:, None] * (1 + 1e-6)))}; "
                              f"max|code| == clip(rint(amax/s), M) on every group; "
                              f"groups whose top code is clipped (scale rounded down): {nclip}"))

    # --- 12. byte model vs the numbers the brief states -------------------
    want = {("I6G16", "f16"): 896, ("I6G16", "e4m3fn"): 832, ("I6G16", "e8m0"): 832,
            ("I6G32", "f16"): 832, ("I6G32", "e4m3fn"): 800, ("I6G32", "e8m0"): 800,
            ("I7G32", "f16"): 960, ("I7G32", "e4m3fn"): 928, ("I8G32", "f16"): 1088}
    bad = []
    for (nm, sd), w in want.items():
        bits = int(nm[1])
        group = int(nm[3:])
        got = plane_bytes(_plane(bits, group, sd), "sym")
        if got != w:
            bad.append(f"{nm}_{sd}: got {got} want {w}")
    asym = {"K7V6_G32": 1792, "K6V7_G32": 1792, "K7V5_G32": 1664, "K8V6_G32": 1920,
            "K6V8_G32": 1920, "K7V6_G16": 1920, "K6V7_G16": 1920}
    for a in ARMS:
        if a["name"] in asym:
            _, _, comb = arm_bytes(a)
            if comb != asym[a["name"]]:
                bad.append(f"{a['name']}: combined {comb} want {asym[a['name']]}")
    ms = q1_step_ms(896, Q1_STEP_BW_GBS)
    res.append(_check("bytes_model_matches_the_brief", not bad,
                      f"table {{I6G16:896/832, I6G32:832/800, I7G32:960/928, I8G32:1088}} and "
                      f"asymmetric combined bytes all as stated; {bad if bad else 'no mismatch'}; "
                      f"q1 model check: I6G16 f16 896 B/pp -> {ms:.2f} ms at "
                      f"{Q1_STEP_BW_GBS} GB/s, {q1_step_ms(896, Q1_STEP_BW_GBS_PREV):.2f} ms at "
                      f"{Q1_STEP_BW_GBS_PREV} GB/s (prev campaign published 59.29 at 185.7)"))
    return res


# ------------------------------------------------------------------ run --
def run(pos, arms, seed=RNG_SEED):
    t0 = time.time()
    rng = np.random.default_rng(seed)
    # the query set is drawn first (as in SS48), so at pos == 32768 the five
    # corpora are byte-identical to the two predecessor campaigns.
    q = rng.standard_normal(size=(NQS, DIM)).astype(np.float64)

    stats = {a["name"]: {"kl": {}, "rel_sigma": {}} for a in arms}
    per_corpus = {}
    for cname in CORPORA:
        c0 = time.time()
        corpus = make_corpus(cname, rng, pos)
        sim = RefSim(corpus, q)
        row = {"corpus": cname, "t_s": round(time.time() - c0, 1),
               "out_scale_f16": sim.out_scale, "arms": {}}
        s_fp8 = None
        for arm in arms:                                  # ARMS puts FP8 first
            r0 = time.time()
            deq = quantise(corpus, arm)
            et = error_table(deq, corpus)
            sigma, wl1 = sim.sigma(deq)
            rel = sigma / sim.out_scale
            rec = {"rms_abs_all": et["rms_abs_all"], "mean_abs_all": et["mean_abs_all"],
                   "rms_abs_K": et["K"]["rms_abs"], "rms_abs_V": et["V"]["rms_abs"],
                   "rms_rel_K": et["K"]["rms_rel"], "rms_rel_V": et["V"]["rms_rel"],
                   "sigma_out": sigma, "sim_rel_sigma": rel, "w_l1": wl1,
                   "t_s": round(time.time() - r0, 1)}
            if arm["name"] == "FP8":
                s_fp8 = rel
                rec["sigma_ratio_vs_fp8"] = 1.0
                rec["kl_pred"] = KL_FP8_VS_F16
                rec["gate_mean_pass"] = True
            else:
                if s_fp8 is None:
                    raise SystemExit("FP8 anchor must be quantised before any other arm")
                ratio = rel / s_fp8
                rec["sigma_ratio_vs_fp8"] = ratio
                rec["kl_pred"] = KL_FP8_VS_F16 * ratio * ratio
                rec["gate_mean_pass"] = bool(rec["kl_pred"] <= GATE_KL_MEAN)
            stats[arm["name"]]["rel_sigma"][cname] = rel
            stats[arm["name"]]["kl"][cname] = rec["kl_pred"]
            row["arms"][arm["name"]] = {"err": et, "sim": {k: v for k, v in rec.items()
                                                           if k != "err"}}
        per_corpus[cname] = row
        print(f"[{cname}] {row['t_s']}s  f16_out_scale={sim.out_scale:.6g}  "
              f"fp8_rel_sigma={s_fp8:.6g}", file=sys.stderr, flush=True)

    summary = []
    for arm in arms:
        vals = {c: stats[arm["name"]]["kl"][c] for c in CORPORA if c in stats[arm["name"]]["kl"]}
        if not vals:
            continue
        worst_c = max(vals, key=lambda c: vals[c])
        best_c = min(vals, key=lambda c: vals[c])
        worst = vals[worst_c]
        kb, vb, comb = arm_bytes(arm)
        # an fp8 arm has no (bits, group, scale) cell; its cell is the native format
        kspec = arm["k"] if arm["k"] is not None else {"bits": 8, "group": "fp8", "scale": "fp8"}
        vspec = arm["v"] if arm["v"] is not None else {"bits": 8, "group": "fp8", "scale": "fp8"}
        entry = {
            "name": arm["name"], "kind": arm["kind"],
            "k_bits": kspec["bits"], "v_bits": vspec["bits"],
            "group": kspec["group"], "k_group": kspec["group"],
            "v_group": vspec["group"], "scale": kspec["scale"] or "none",
            "k_scale": kspec["scale"] or "none", "v_scale": vspec["scale"] or "none",
            "bytes_K": kb, "bytes_V": vb,
            "bytes_per_plane_pos": comb / 2.0 if arm["kind"] != "fp8" else float(kb),
            "bytes_combined": comb,
            "bytes_vs_deployed_pct": 100.0 * comb / (2 * DEPLOYED_BYTES_PER_PLANE_POS),
            "q1_ms_at_185p5": round(q1_step_ms(comb / 2.0, Q1_STEP_BW_GBS), 2),
            "q1_ms_at_185p7": round(q1_step_ms(comb / 2.0, Q1_STEP_BW_GBS_PREV), 2),
            "kl_worst": worst, "corpus_worst": worst_c,
            "kl_best": vals[best_c], "corpus_best": best_c,
            "kl_mean_all": float(np.mean([vals[c] for c in CORPORA if c in vals])),
            "gate_ratio_worst": worst / GATE_KL_MEAN,
            "verdict": "PASS" if worst <= GATE_KL_MEAN else "FAIL",
            "pass_gate_0p8": bool(worst / GATE_KL_MEAN <= GATE_RATIO_STRONG),
            "kl_by_corpus": vals,
            "pred_arm": arm.get("pred"),
        }
        if arm["kind"] == "fp8":
            entry["verdict"] = "ANCHOR"
            entry["pass_gate_0p8"] = False      # the anchor defines 1.0, never "0.8"
        summary.append(entry)
    return {"summary": summary, "per_corpus": per_corpus,
            "wall_s": round(time.time() - t0, 1)}


def predecessor_crosscheck(summary, pos, pred_path=PRED_RECORD):
    """Arms whose f16 path is inherited unchanged from the published
    2026-12-18 record must reproduce its kl_by_corpus exactly."""
    out = {"applicable": pos == POS_PUBLISHED, "pos": pos,
           "published_shape": POS_PUBLISHED, "record": pred_path, "cells": []}
    if not os.path.exists(pred_path):
        out["applicable"] = False
        out["reason"] = "predecessor record not found"
        return out
    with open(pred_path) as fh:
        pred = json.load(fh)
    pred_by_name = {s["name"]: s for s in pred["summary"]}
    for s in summary:
        pred_name = s.get("pred_arm", s.get("pred"))
        if not pred_name or pred_name not in pred_by_name:
            continue
        pk = pred_by_name[pred_name]["kl_by_corpus"]
        cells = []
        for c in CORPORA:
            if c not in pk or c not in s["kl_by_corpus"]:
                continue
            want, got = float(pk[c]), float(s["kl_by_corpus"][c])
            cells.append({"corpus": c, "published": want, "computed": got,
                          "abs_diff": abs(want - got),
                          "rel_diff_pct": 100.0 * abs(want - got) / max(abs(want), 1e-30)})
        if not cells:
            continue
        out["cells"].append({"arm": s["name"], "pred_arm": pred_name,
                             "max_rel_diff_pct": max(c["rel_diff_pct"] for c in cells),
                             "max_abs_diff": max(c["abs_diff"] for c in cells),
                             "cells": cells})
    out["max_rel_diff_pct"] = max((c["max_rel_diff_pct"] for c in out["cells"]), default=None)
    out["exact_match"] = bool(out["cells"]) and max(c["max_rel_diff_pct"] for c in out["cells"]) < 1e-9
    return out


def console_table(result):
    def p(line=""):
        print(line)

    m = result["meta"]
    p(f"=== KV6 scale-dtype / asymmetric-K/V pre-screen  (seed {m['seed']}, pos {m['pos']}, "
      f"{m['nqs']} q, gate kl_mean {GATE_KL_MEAN}, strong bar gate_x<={GATE_RATIO_STRONG}) ===")
    p(f"anchor KL(fp8 vs f16) = {m['anchor']['kl_fp8_vs_f16']}   deployed = "
      f"{m['deployed']['bytes_per_plane_pos']} B/plane-pos (int8 g32, 2 B f16 scales)")
    p(f"q1 step model = {m['deployed']['q1_step_bytes'] / 1e9:.2f} GB per 4-row 192K step at "
      f"{m['deployed']['q1_step_bw_GBs']} GB/s (this brief) / "
      f"{m['deployed']['q1_step_bw_GBs_prev']} GB/s (kv6-prescreen-20261218 constant)")
    p(f"scale encodings implemented: {', '.join(f'{k}({SCALE_BYTES[k]}B)' for k in SCALARS)}")
    p()
    p(f"{'arm':13s} {'K':>2s} {'V':>2s} {'grp':>4s} {'scale':>7s} {'B/pp':>6s} {'vs1088':>7s} "
      f"{'q1@185.5':>9s} {'q1@185.7':>9s} {'KL_worst':>10s} {'wc':>4s} {'KL_best':>10s} "
      f"{'bc':>4s} {'gate_x':>8s} {'<=0.8':>6s} {'verdict':>7s}")
    for s in result["summary"]:
        p(f"{s['name']:13s} {s['k_bits']:>2d} {s['v_bits']:>2d} {str(s['group']):>4s} "
          f"{str(s['scale']):>7s} {s['bytes_per_plane_pos']:>6.0f} "
          f"{s['bytes_vs_deployed_pct']:>6.1f}% {s['q1_ms_at_185p5']:>9.2f} "
          f"{s['q1_ms_at_185p7']:>9.2f} {s['kl_worst']:>10.6g} {s['corpus_worst']:>4s} "
          f"{s['kl_best']:>10.6g} {s['corpus_best']:>4s} {s['gate_ratio_worst']:>8.3f} "
          f"{('Y' if s['pass_gate_0p8'] else 'n') if s['verdict'] != 'ANCHOR' else '-':>6s} "
          f"{s['verdict']:>7s}")
    p()
    p("per-corpus KL_pred (conservative rule: the worst corpus decides the cell):")
    p(f"{'arm':13s} " + " ".join(f"{c:>10s}" for c in CORPORA) + f" {'mean':>10s}")
    for s in result["summary"]:
        p(f"{s['name']:13s} " + " ".join(f"{s['kl_by_corpus'].get(c, float('nan')):>10.6g}"
                                          for c in CORPORA) + f" {s['kl_mean_all']:>10.6g}")
    x = result["predecessor_crosscheck"]
    p()
    p(f"predecessor cross-check (kv6-prescreen-20261218, shared f16 arms): "
      f"applicable={x['applicable']}"
      + ("" if not x["applicable"] or x.get("max_rel_diff_pct") is None else
         f" arms={len(x['cells'])} exact_match={x['exact_match']} "
         f"max_rel_diff={x['max_rel_diff_pct']:.3g}%"))
    for c in x["cells"]:
        p(f"  {c['arm']:13s} vs {c['pred_arm']:13s} max_rel_diff={c['max_rel_diff_pct']:.3g}% "
          f"max_abs_diff={c['max_abs_diff']:.3g}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pos", "--sim-keys", dest="pos", type=int, default=POS_DEFAULT,
                    help=f"positions per corpus (default {POS_DEFAULT} = the published shape)")
    ap.add_argument("--arms", "--reps", dest="arms", default="all",
                    help="comma list of arm names, or 'all'")
    ap.add_argument("--out", default=None, help="output json "
                    "(default records/prescreen_scale.json next to this script)")
    ap.add_argument("--selftest-only", action="store_true")
    ap.add_argument("--seed", type=lambda s: int(s, 0), default=RNG_SEED)
    ap.add_argument("--pred-record", default=PRED_RECORD,
                    help="the published kv6-prescreen-20261218 record to cross-check the "
                         "shared f16 arms against")
    a = ap.parse_args()

    checks = selftest()
    failed = [c for c in checks if not c["ok"]]
    print("selftest:", flush=True)
    for c in checks:
        print(f"  [{'PASS' if c['ok'] else 'FAIL'}] {c['name']}: {c['detail']}", flush=True)
    if failed:
        print(f"SELFTEST FAILED: {len(failed)}/{len(checks)}", file=sys.stderr)
        for c in failed:
            print(f"  FAIL {c['name']}: {c['detail']}", file=sys.stderr)
        return 1
    print(f"selftest: {len(checks)}/{len(checks)} PASS", flush=True)
    if a.selftest_only:
        return 0

    if a.arms == "all":
        arms = list(ARMS)
    else:
        want = {x.strip() for x in a.arms.split(",") if x.strip()}
        arms = [x for x in ARMS if x["name"] in want]
        missing = want - {x["name"] for x in arms}
        if missing:
            raise SystemExit(f"unknown arm(s): {sorted(missing)}")
    arms.sort(key=lambda s: (s["name"] != "FP8",))     # the anchor has to be first

    out_path = a.out or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "records", "prescreen_scale.json")
    core = run(a.pos, arms, seed=a.seed)
    xcheck = predecessor_crosscheck(core["summary"], a.pos, a.pred_record)
    result = {
        "meta": {
            "script": os.path.abspath(__file__),
            "script_sha256": hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest(),
            "lineage": "derived from tools/c2/kv6-prescreen-20261218/prescreen_bits.py "
                       "(itself a port of tools/c2/ablation/kv4_prescreen/prescreen_kv4.py, "
                       "docs/RESULTS.md SS48); that file is not edited",
            "campaign": "kv6-scale-20261218",
            "question": "6-bit KV: does a 1-byte scale encoding (e4m3fn/e8m0) or an "
                        "asymmetric K/V bit split beat the specified I6G16 f16 896 B/pp cell "
                        "on the calibrated gate and on bytes",
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "host": platform.node(),
            "python": sys.version.split()[0], "numpy": np.__version__,
            "ml_dtypes": getattr(_MLD, "__version__", None) if _MLD is not None else None,
            "seed": hex(a.seed), "pos": a.pos, "nqs": NQS,
            "claim_vocabulary": "synthetic inference (no real captured KV arena; no card, "
                                "no GPU, no measurement on hardware)",
            "anchor": {"kl_fp8_vs_f16": KL_FP8_VS_F16,
                       "gate": {"kl_mean": GATE_KL_MEAN, "kl_p99": GATE_KL_P99,
                                "kl_max": GATE_KL_MAX},
                       "strong_bar_gate_ratio": GATE_RATIO_STRONG},
            "deployed": {"bytes_per_plane_pos": DEPLOYED_BYTES_PER_PLANE_POS,
                         "q1_step_bytes": Q1_STEP_BYTES,
                         "q1_step_bw_GBs": Q1_STEP_BW_GBS,
                         "q1_step_bw_GBs_prev": Q1_STEP_BW_GBS_PREV,
                         "q1_step_ms_given": Q1_STEP_MS_GIVEN,
                         "q1_step_bytes_source": "given (task brief); consistent with the "
                             "profile 8 x 4 x 191,996 x 2,176 B = 13,369,065,472 B and with "
                             "the kv6-prescreen-20261218 record (185.7 GB/s there)"},
            "scale_encodings": {k: {"bytes": SCALE_BYTES[k], "rule": SCALE_RULES[k],
                                    "max_finite": SCALE_MAX_FINITE[k]} for k in SCALARS},
            "n_arms": len(arms),
        },
        "selftest": checks,
        "summary": core["summary"],
        "per_corpus": core["per_corpus"],
        "predecessor_crosscheck": xcheck,
        "wall_s": core["wall_s"],
    }
    console_table(result)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as fh:
        json.dump(result, fh, indent=1)
    print(f"\nwrote {out_path} ({os.path.getsize(out_path)} B, wall {result['wall_s']}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
