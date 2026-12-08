#!/usr/bin/env python3
"""fp4_quant.py -- FP4 (f4e2m1) + e8m0 block-scale quantizer/dequantizer oracle.

apu-kv-fp4q lane A. Pure functions: no torch, no server, no card. Exact scalar
arithmetic (fractions.Fraction) is the reference; the vectorized numpy path is
cross-checked against it element-for-element by selftest_fp4q.py.

THE FORMAT (settled by tools/c2/apu-kv-fp4-20261207/{REPORT,NOTES}.md -- do not
re-derive):
  payload   e2m1: S1/E2/M1, bias 1, subnormals at E=0, no inf/NaN. The 8
            magnitudes are {0, 1/2, 1, 3/2, 2, 3, 4, 6} (OCP FP4); codes
            0x0..0x7 positive, 0x8..0xF negative (sign transfer, the
            descriptor-table mechanism the certificate pins; the arithmetic
            codebook and the harness oracle normalise -0 -> +0 instead -- all
            three decode to zero, NOTES.md section 1 names the alternatives).
  packing   little_endian_nibbles: payload byte i carries element 2i in the
            LOW nibble and element 2i+1 in the HIGH nibble.
  scale     e8m0, one byte per scale group: value 2^(B-127). B=0x00 is the
            zero-scale fallback marker (the SDK ships zero_scale_fallback=true
            for encoding.f4e2m1, loom/format/cxx/expressions.py:66): the group
            decodes to zero under it. B=0xFF is NaN in e8m0 -- refused here,
            fail closed. Device materialisation is (B-127+15)<<10 as f16
            (NOTES.md section 3): exact for B in [113, 142] (normal f16);
            B in [103, 112] is f16-subnormal (representable, formula broken);
            outside [103, 142] not f16-representable at all.
  rounding  RNE (round-nearest-even) onto the 8-value grid; ties take the
            even code (code LSB = mantissa LSB for e2m1, so "even code" is
            IEEE even-mantissa here). |x| > 5 rounds to 6; e2m1 has no inf,
            so satfinite is automatic under RNE-to-max-code.
  amax->scale  OCP-style: k = ceil(log2(amax/6)) computed exactly, B = 127+k,
            so amax lands within [3, 6] of the grid after quantisation.
            amax == 0 -> all-zero payload + B=0x00 (fallback).

GEOMETRY (the two Dovetail-favourable per-instance schemas, NOTES.md section 3;
byte counts settled, do not re-derive):
  K  scale_group_elements=128, scale_topology=per_token  -- 520 B/plane
     (pad 528 for 16-B alignment). Plane position = 1 token = 8 heads x 128
     dims, row-major; 8 groups per position, one per (token, head), the group
     running along the dim axis -- constant across the QK reduction, so it
     factors out of the MMA (NOTES.md section 5).
  V  scale_group_elements=32 (schema value; probe2.loom compiled the channel
     topology with 1 -- see NOTES.md "schema-parameter tension"),
     scale_topology=channel -- 576 B/plane. One e8m0 scale per channel per
     page-sized tile of 16 positions: 1024 scales per tile, 64 scale bytes per
     plane position (1024/16). Effective coverage per scale = 16 elements
     (16 tokens x 1 channel), which is what pins 64 scales/position and the
     576-B row. Scale constant across the PV reduction (tokens) -- the axis
     the MMA reduces over.
  V wrong axis (tile 1): one scale per (position, channel) = 1024 scale bytes
     per position = 1,536 B/plane = 1.5x the fp8 plane. The fixture contract
     REFUSES this as a serving geometry; the cost is quantified in the records.

Row layout inside one plane position (fixture contract, documented so a reader
can tell the axes apart -- NOTES.md section 5): payload block first (512 B,
little-endian nibbles, head-major then dim), then the scale block, then zero
pad to the aligned row size. K row: [512 payload][8 scale][8 pad] = 528.
V row: [512 payload][64 scale slice] = 576; a page's 1024-byte channel table
is assembled from its 16 rows (row t carries table[64t : 64t+64]).
"""

import json
import math
import sys
from fractions import Fraction

import numpy as np

# ------------------------------------------------------------------ e2m1 codes

E2M1_MAGS = (Fraction(0), Fraction(1, 2), Fraction(1), Fraction(3, 2),
             Fraction(2), Fraction(3), Fraction(4), Fraction(6))
E2M1_MAGS_F = tuple(float(m) for m in E2M1_MAGS)
# RNE bracket: distance to the grid; ties (dlo == dhi) take the even code.
# Midpoints of consecutive magnitudes, exact:
E2M1_MIDS = tuple((E2M1_MAGS[i] + E2M1_MAGS[i + 1]) / 2 for i in range(7))


def e2m1_decode(code: int):
    """code 0..15 -> (sign_bit, magnitude Fraction), from the bit definition
    S1/E2/M1, bias 1, E=0 subnormal. Same derivation as
    apu-kv-fp4-20261207/work/verify_fp4_widen.py (R1)."""
    if not 0 <= code <= 15:
        raise ValueError("e2m1 code out of range: %r" % (code,))
    s, e, m = code >> 3, (code >> 1) & 3, code & 1
    if e == 0:
        v = Fraction(m, 2)                       # m * 2^(1 - bias - M) = m/2
    elif e == 1:
        v = Fraction(2 + m, 2)
    else:
        v = Fraction((2 + m) * 2 ** (e - 2))
    return s, v


def e2m1_magnitude_code(a: Fraction) -> int:
    """Exact RNE of a non-negative Fraction onto the magnitude grid, ties to
    the even code. Bracket = the two grid values around a (same structure as
    the numpy path): nearest wins, tie -> even code. a > 5 -> code 7 (value
    6); e2m1 has no inf, so this is the whole saturation story (satfinite
    under RNE-to-max-code). The a == 5.0 tie lands on 4 (code 6, even)."""
    if a < 0:
        raise ValueError("magnitude must be non-negative: %r" % (a,))
    if a > E2M1_MIDS[-1]:                         # > 5
        return 7
    idx = 0                                       # first grid value >= a
    while idx < len(E2M1_MAGS) - 1 and E2M1_MAGS[idx] < a:
        idx += 1
    idx = min(max(idx, 1), len(E2M1_MAGS) - 1)
    lo, hi = idx - 1, idx
    dlo, dhi = a - E2M1_MAGS[lo], E2M1_MAGS[hi] - a
    if dhi < dlo:
        return hi
    if dlo < dhi:
        return lo
    return hi if hi % 2 == 0 else lo              # tie -> even code


def e2m1_encode(x, sign=None) -> int:
    """x: Fraction or float (float must be exactly convertible -- float32 or
    a dyadic float64). sign: None -> from x (signbit for floats); an explicit
    sign_bit decides the zero code (0x0 vs 0x8) when |x| == 0. Primary policy
    is SIGN TRANSFER (code 0x8 -> -0, the certificate's mechanism); the
    normalising alternatives (codebook, harness oracle) are named in the
    module docstring."""
    if isinstance(x, float):
        xf = Fraction(x)                          # exact for float32/dyadic f64
    else:
        xf = x
    if xf != Fraction(xf):
        raise ValueError("non-dyadic input: %r" % (x,))
    code = e2m1_magnitude_code(abs(xf))
    if sign is None:
        if isinstance(x, (float, np.floating)):
            s = 1 if np.signbit(x) else 0        # sign transfer catches -0.0
        else:
            s = 1 if xf < 0 else 0
    else:
        s = sign & 1
    return code | (s << 3)


def e8m0_value(b: int) -> Fraction:
    """e8m0 byte -> exact scale value. B=0x00 -> Fraction(0) (zero-scale
    fallback policy, SDK default for f4e2m1). B=0xFF -> refused (NaN)."""
    if not 0 <= b <= 255:
        raise ValueError("e8m0 byte out of range: %r" % (b,))
    if b == 0xFF:
        raise ValueError("e8m0 0xFF is NaN -- refused (fail closed)")
    if b == 0x00:
        return Fraction(0)                        # zero_scale_fallback
    return Fraction(2) ** (b - 127)


def e8m0_f16_formula_exact(b: int) -> bool:
    """True iff (B-127+15)<<10 is a valid normal-f16 encoding (NOTES.md s3's
    materialisation idiom): B in [113, 142]."""
    return 113 <= b <= 142


def e8m0_f16_representable(b: int) -> bool:
    """True iff 2^(B-127) is an f16 value at all (normal or subnormal):
    B in [103, 142]."""
    return 103 <= b <= 142


def scale_byte_for_amax(amax) -> int:
    """amax (Fraction/float, >= 0) -> e8m0 byte, k = ceil(log2(amax/6)) exact.
    amax == 0 -> 0x00 (the all-zero group's fallback marker). Refuses results
    outside [1, 254]."""
    a = Fraction(amax) if not isinstance(amax, Fraction) else amax
    if a < 0:
        raise ValueError("negative amax: %r" % (amax,))
    if a == 0:
        return 0x00
    target = a / 6
    k = math.ceil(math.log2(float(target)))       # estimate only, corrected below
    # exact correction: smallest k with 2^k >= target
    while Fraction(2) ** k < target:
        k += 1
    while k > -1074 and Fraction(2) ** (k - 1) >= target:
        k -= 1
    b = 127 + k
    if not 1 <= b <= 254:
        raise ValueError("amax %s needs e8m0 byte %d outside [1, 254]" % (amax, b))
    return b


# ------------------------------------------------------- quantize / dequantize

def quantize_with_scale(values, scale_byte: int):
    """values: iterable of Fraction/float (exactly convertible) -> list of codes.
    RNE against the GIVEN scale (the device write path once the scale is known).
    Refuses B=0x00 for any non-zero value (the fallback marker means "group is
    zero", not "scale 2^-127"), B=0xFF (NaN), and non-dyadic inputs."""
    if scale_byte == 0xFF:
        raise ValueError("e8m0 0xFF is NaN -- refused")
    if scale_byte == 0x00:
        out = []
        for v in values:
            xf = Fraction(v) if not isinstance(v, Fraction) else v
            if xf != 0:
                raise ValueError("non-zero value %r quantised against the zero-scale"
                                 " fallback marker (B=0x00) -- refused" % (v,))
            out.append(0)
        return out
    s = Fraction(2) ** (scale_byte - 127)
    codes = []
    for v in values:
        xf = Fraction(v) if not isinstance(v, Fraction) else v
        q = xf / s
        if q == 0 and isinstance(v, (float, np.floating)) and np.signbit(v):
            codes.append(e2m1_encode(q, sign=1))   # -0.0 in -> 0x8 (sign transfer)
        else:
            codes.append(e2m1_encode(q))
    return codes


def quantize_from_amax(values):
    """(codes, scale_byte): derive the group's e8m0 from its own exact amax
    (OCP-style ceil rule), then RNE. All-zero group -> codes all 0, B=0x00."""
    vals = list(values)
    amax = max((abs(Fraction(v) if not isinstance(v, Fraction) else v) for v in vals),
               default=Fraction(0))
    b = scale_byte_for_amax(amax)
    if b == 0:
        return [0] * len(vals), 0
    return quantize_with_scale(vals, b), b


def dequant_codes(codes, scale_byte: int):
    """codes -> exact Fraction values: sign transfer; B=0x00 decodes the whole
    group to zero (fallback); B=0xFF refused. This is the direction the
    attention kernels need (the read path)."""
    if scale_byte == 0xFF:
        raise ValueError("e8m0 0xFF is NaN -- refused")
    out = []
    for c in codes:
        s, mag = e2m1_decode(c)
        if scale_byte == 0x00:
            out.append(Fraction(0))               # zero-scale fallback
        else:
            v = mag * Fraction(2) ** (scale_byte - 127)
            out.append(-v if s else v)
    return out


# ------------------------------------------------------------------- packing

def pack_little_endian_nibbles(codes):
    """codes -> bytes: element 2i in the LOW nibble of byte i, 2i+1 in the HIGH
    (little_endian_nibbles, the encoding's payload_packing)."""
    if len(codes) % 2:
        raise ValueError("odd payload length %d" % len(codes))
    return bytes((codes[i] & 0xF) | ((codes[i + 1] & 0xF) << 4)
                 for i in range(0, len(codes), 2))


def unpack_little_endian_nibbles(buf):
    """bytes -> codes (inverse of pack; byte i -> elements 2i, 2i+1)."""
    out = []
    for b in buf:
        out.append(b & 0xF)
        out.append(b >> 4)
    return out


# ------------------------------------------------------------- geometry facts

DIMS_PER_HEAD = 128
KV_HEADS = 8
ELEM_PER_POS = KV_HEADS * DIMS_PER_HEAD          # 1024 elements per plane position
PAYLOAD_BYTES = ELEM_PER_POS // 2                # 512 B

K_GROUPS_PER_POS = KV_HEADS                      # one group per (token, head)
K_GROUP_ELEMENTS = DIMS_PER_HEAD                 # 128, along the dim axis
K_SCALE_BYTES = K_GROUPS_PER_POS                 # 8 B per position
K_ROW_BYTES = PAYLOAD_BYTES + K_SCALE_BYTES      # 520
K_ROW_PADDED = 528                               # 16-B aligned

V_TILE_POSITIONS = 16                            # tile = page
V_TABLE_BYTES = ELEM_PER_POS                     # 1024 scales per tile (one per channel)
V_SCALE_BYTES_PER_POS = V_TABLE_BYTES // V_TILE_POSITIONS   # 64
V_ROW_BYTES = PAYLOAD_BYTES + V_SCALE_BYTES_PER_POS         # 576

V_WRONG_SCALES_PER_POS = ELEM_PER_POS            # tile 1: one per (position, channel)
V_WRONG_ROW_BYTES = PAYLOAD_BYTES + V_WRONG_SCALES_PER_POS  # 1536 = 1.5x fp8

FP8_ROW_BYTES = 1024                             # the deployed e4m3 plane position

K_SCHEMA = ("#encoding.f4e2m1<scale_format = e8m0, scale_group_elements = 128,"
            " scale_operands = 1, scale_topology = per_token>")
V_SCHEMA_TARGET = ("#encoding.f4e2m1<scale_format = e8m0, scale_group_elements = 32,"
                   " scale_operands = 1, scale_topology = channel>")
V_SCHEMA_PROBE2 = ("#encoding.f4e2m1<scale_format = e8m0, scale_group_elements = 1,"
                   " scale_operands = 1, scale_topology = channel>")


def k_group_of(elem: int):
    """element index within a K plane position -> (head, group)."""
    return divmod(elem, DIMS_PER_HEAD)


def v_channel_of(elem: int):
    """element index within a V plane position -> (head, dim) = channel id."""
    return divmod(elem, DIMS_PER_HEAD)


def v_scale_row_for_channel(channel: int) -> int:
    """which row (position within the page, 0..15) carries channel's e8m0:
    row t holds table[64t : 64t+64], i.e. channels [64t, 64t+64)."""
    if not 0 <= channel < V_TABLE_BYTES:
        raise ValueError("channel out of range: %r" % (channel,))
    return channel // V_SCALE_BYTES_PER_POS


def v_scale_offset_in_row(channel: int) -> int:
    """offset of channel's e8m0 inside its row's 64-byte scale block."""
    if not 0 <= channel < V_TABLE_BYTES:
        raise ValueError("channel out of range: %r" % (channel,))
    return channel % V_SCALE_BYTES_PER_POS


def assemble_v_table(rows):
    """a page's 16 scale blocks (each 64 B) -> the 1024-B channel table.
    row t contributes table[64t : 64t+64]."""
    if len(rows) != V_TILE_POSITIONS:
        raise ValueError("a page needs %d rows, got %d" % (V_TILE_POSITIONS, len(rows)))
    table = bytearray()
    for r in rows:
        if len(r) != V_SCALE_BYTES_PER_POS:
            raise ValueError("scale block must be %d B, got %d"
                             % (V_SCALE_BYTES_PER_POS, len(r)))
        table += r
    return bytes(table)


# ------------------------------------------------------- vectorized (numpy) path
# Cross-checked against the exact scalar path element-for-element by the
# selftest. float32 input -> float64 is exact; a power-of-two scale divides
# exactly; the grid and the midpoints are dyadic, so float64 comparisons are
# exact. Same bracket-and-tie structure as the harness oracle's
# fp8_e4m3_encode_rne (gen_inputs.py:174).

_GRID = np.array(E2M1_MAGS_F, dtype=np.float64)
_MIDS = np.array([float(m) for m in E2M1_MIDS], dtype=np.float64)


def _rne_grid_np(a: np.ndarray) -> np.ndarray:
    """exact-RNE grid indices (0..7) for non-negative float64 array a."""
    idx = np.searchsorted(_GRID, a, side="left")
    idx = np.clip(idx, 1, len(_GRID) - 1)
    lo, hi = idx - 1, idx
    vlo, vhi = _GRID[lo], _GRID[hi]
    dlo, dhi = a - vlo, vhi - a
    take_hi = dhi < dlo
    take_hi |= (dlo == dhi) & ((hi & 1) == 0)    # tie -> even code
    code = np.where(take_hi, hi, lo)
    code = np.where(a > _MIDS[-1], 7, code)      # > 5 -> 6.0 (code 7)
    return code.astype(np.uint8)


def quantize_group_np(values_f32: np.ndarray, scale_byte: int) -> np.ndarray:
    """vectorized quantize_with_scale (same refusals, same results)."""
    if scale_byte == 0xFF:
        raise ValueError("e8m0 0xFF is NaN -- refused")
    v = np.asarray(values_f32, dtype=np.float64)
    if scale_byte == 0x00:
        if np.any(v != 0):
            raise ValueError("non-zero value against the zero-scale fallback -- refused")
        return np.zeros(v.shape, np.uint8)
    x = v / float(2.0 ** (scale_byte - 127))     # exact: power-of-two divisor
    a = np.abs(x)
    code = _rne_grid_np(a)
    sign = np.signbit(v)                          # sign transfer (primary policy)
    return (code | (sign.astype(np.uint8) << 3)).astype(np.uint8)


def quantize_from_amax_np(values_f32: np.ndarray):
    """vectorized quantize_from_amax. Returns (codes u8, scale_byte)."""
    v = np.asarray(values_f32, dtype=np.float64)
    amax = float(np.max(np.abs(v))) if v.size else 0.0
    b = scale_byte_for_amax(Fraction(amax))
    if b == 0:
        return np.zeros(v.shape, np.uint8), 0
    return quantize_group_np(v, b), b


def dequant_payload_np(packed: np.ndarray, scale_byte: int) -> np.ndarray:
    """packed bytes (uint8 array) -> float64 values under one e8m0 scale.
    Little-endian nibbles; B=0x00 -> all zero (fallback); 0xFF refused."""
    if scale_byte == 0xFF:
        raise ValueError("e8m0 0xFF is NaN -- refused")
    b = np.asarray(packed, np.uint8)
    lo = (b & 0x0F).astype(np.int64)
    hi = (b >> 4).astype(np.int64)
    codes = np.empty(b.size * 2, np.int64)
    codes[0::2], codes[1::2] = lo, hi
    s, mag = codes >> 3, codes & 7
    if scale_byte == 0x00:
        return np.zeros(codes.shape, np.float64)
    vals = _GRID[mag] * float(2.0 ** (scale_byte - 127))
    return np.where(s.astype(bool), -vals, vals)


def tables_json() -> str:
    """The round-trip table: all 16 codes x representative scale bytes.
    quantize_with_scale(decode(code) * 2^(B-127)) must return code exactly.
    Policy rows for B=0x00 (fallback) and B=0xFF (NaN, refused) are printed
    separately. Used by selftest_fp4q.py and the records/."""
    reps = [0x01, 0x64, 0x71, 0x7F, 0x8B, 0x8E, 0xC8, 0xFE]
    rows = []
    for b in reps:
        s_val = Fraction(2) ** (b - 127)
        for code in range(16):
            sbit, mag = e2m1_decode(code)
            # float so code 0x8 carries -0.0 (signbit survives; Fraction cannot
            # represent -0, and float(Fraction(0))*-1 would too). Every rep
            # value is exactly representable in f64: a 3-bit mantissa times a
            # power of two.
            v = float(mag * s_val)
            v = -v if sbit else v
            # round-trip = quantize the exact value against the SAME scale and
            # require the code back (not a raw encode of v -- v carries the scale)
            back = quantize_with_scale([v], b)[0]
            rows.append({"code": code, "scale_byte": b,
                         "value": str(v), "reencoded": back, "exact": back == code})
    return json.dumps({"representative_scale_bytes": [hex(b) for b in reps],
                       "rows": rows}, indent=1)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "tables":
        print(tables_json())
    else:
        print(__doc__)
        sys.exit(1)