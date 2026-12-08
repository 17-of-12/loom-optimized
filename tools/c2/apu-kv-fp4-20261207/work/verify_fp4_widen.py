#!/usr/bin/env python3
"""verify_fp4_widen.py — apu-kv-fp4 lane 2: the 16-code e2m1→e4m3fn map, the
deployed NVFP4 decode paths, and their equality. CPU-only, fail-closed.

Four receipts, every one from the format definitions or the deployed artifact:

  R1  The 16-code widening table. e2m1 decode from the bit definition
      (S1/E2/M1, bias 1, subnormals — the OCP FP4 convention; the SDK carries
      only the keyword "f4e2m1" at loom/dialect/encoding/numeric_formats.py:51,
      no Fp8Format record for it). e4m3fn encode by exact byte search from the
      SDK's own definition (numeric_formats.py:99-105: exponent_bits=4,
      mantissa_bits=3, exponent_bias=7, FINITE_NAN — NaN is S.1111.111 only,
      signed zero exists). Cross-checked against the harness oracle
      fp8_e4m3_encode_rne (apu-l1-harness-20261206/work/gen_inputs.py:174).

  R2  The deployed descriptor table is an exact widening + uniform scale:
      the v_perm LUT constants at inkling:tmp/reproduce/apu/llm.loom:63947-63948
      are the f16 high bytes of 2^8 × {0, 1/2, 1, 3/2, 2, 3, 4, 6} with zero
      low bytes, and the sign mask (0x80808080) ORs the nibble sign into the
      f16 sign bit independently.

  R3  The deployed arithmetic codebook (llm.loom:401) is 2 × the same
      magnitude set, sign transferred, code 0x8 landing on +0.

  R4  Exhaustive equality of the two deployed decode paths over all 16 payload
      codes × all 128 non-NaN ue4m3 scale bytes, in exact dyadic arithmetic:
      descriptor path = (2^8 × mag) × (ue4m3 × 2^-7) = 2 × mag × ue4m3 =
      codebook path. (The scale bitcast (B & 0x7F) << 7 is ue4m3 × 2^-7 for
      BOTH the normal and the subnormal ue4m3 range — checked, not assumed.)

Exact arithmetic throughout: fractions.Fraction, no floating-point rounding
anywhere except the oracle cross-check, where every value is exactly
representable in float64.
"""
import hashlib
import importlib.util
import pathlib
import struct
import sys
from fractions import Fraction

LLM = pathlib.Path("/home/user/projects/inkling/tmp/reproduce/apu/llm.loom")
LLM_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
ORACLE = pathlib.Path(
    "/home/user/projects/loom-optimized/tools/c2/apu-l1-harness-20261206/work/gen_inputs.py"
)

FAILURES: list[str] = []


def check(cond: bool, label: str) -> None:
    print(f"  {'ok  ' if cond else 'FAIL'}  {label}")
    if not cond:
        FAILURES.append(label)


# ---------------------------------------------------------------- formats ---
# e2m1: sign 1, exponent 2, mantissa 1, bias 1, subnormal when E = 0.
def e2m1_decode(code: int) -> tuple[int, Fraction]:
    """code 0..15 -> (sign, |value|) exactly."""
    s, e, m = code >> 3, (code >> 1) & 3, code & 1
    if e == 0:
        v = Fraction(m, 2)  # m * 2^(1 - bias - M) = m * 2^-1
    else:
        v = Fraction((2 + m) * 2 ** (e - 2)) if e >= 2 else Fraction(2 + m, 2)
    return s, v


# e4m3fn: sign 1, exponent 4, mantissa 3, bias 7, FINITE_NAN (numeric_formats.py:99-105).
def e4m3fn_decode(b: int) -> tuple[int, Fraction] | None:
    """byte 0..255 -> (sign, |value|); None for the NaN pattern S.1111.111."""
    if (b & 0x7F) == 0x7F:
        return None
    s, e, m = b >> 7, (b >> 3) & 15, b & 7
    if e == 0:
        v = Fraction(m, 2**9)  # m * 2^(1 - 7 - 3)
    elif e >= 10:
        v = Fraction((8 + m) * 2 ** (e - 10))
    else:
        v = Fraction(8 + m, 2 ** (10 - e))
    return s, v


def e4m3_decode_sign(b: int) -> int:
    return b >> 7


def e4m3fn_exact_encode(sign: int, mag: Fraction) -> int | None:
    """The unique non-NaN e4m3fn byte with this sign and this exact magnitude."""
    hits = [
        b
        for b in range(256)
        if ((d := e4m3fn_decode(b)) is not None and d[0] == sign and d[1] == mag)
    ]
    return hits[0] if len(hits) == 1 else None


def f16_bits(v: Fraction) -> int:
    """Exact f16 encoding of a dyadic value exactly representable in f16."""
    f = float(v)
    assert Fraction(f) == v, f"not exactly representable: {v}"
    return struct.unpack("<H", struct.pack("<e", f))[0]


# ------------------------------------------------- R0: pinned input artifact -
def main() -> int:
    sha = hashlib.sha256(LLM.read_bytes()).hexdigest()
    check(sha == LLM_SHA, f"llm.loom sha256 == {LLM_SHA[:12]}… (got {sha[:12]}…)")
    text = LLM.read_text()

    # Constants parsed from the artifact, not typed by hand.
    import re

    lut_lo = int(re.search(r"%lut_lo = v_mov_b32 (\d+)", text).group(1))
    lut_hi = int(re.search(r"%lut_hi = v_mov_b32 (\d+)", text).group(1))
    signmask = int(re.search(r"%s0_lo_m = v_and_b32_lit %s0_lo, (\d+)", text).group(1))
    magmask = int(re.search(r"%m0_lo = v_and_b32_lit %q0, (\d+)", text).group(1))
    codebook_line = next(
        ln
        for ln in text.splitlines()
        if ln.strip().startswith("%codebook = vector.from_elements")
    )

    # ------------------------------------------------------------- R1: table -
    print("R1  16-code widening e2m1 -> e4m3fn (from the format definitions)")
    # The task's claimed map; the script recomputes every entry.
    claimed = {
        0x0: 0x00, 0x1: 0x30, 0x2: 0x38, 0x3: 0x3C,
        0x4: 0x40, 0x5: 0x44, 0x6: 0x48, 0x7: 0x4C,
    }  # magnitudes; sign transferred independently -> | 0x80 for codes 8..F

    spec = importlib.util.spec_from_file_location("gen_inputs", ORACLE)
    gi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gi)
    import numpy as np

    print("  nib  s e m   value        claimed  computed  oracle|v|  match")
    for code in range(16):
        s, v = e2m1_decode(code)
        mag_byte = e4m3fn_exact_encode(0, v)
        computed = mag_byte | (0x80 if s else 0)
        if code < 8:
            exp = claimed[code]
        else:
            exp = claimed[code & 7] | 0x80
        # The harness oracle gates its sign OR on `a > 0`, so it normalises
        # -0.0 to 0x00 (gen_inputs.py:200-201); compare magnitudes against it
        # and handle the zero policy separately below.
        oracle = int(gi.fp8_e4m3_encode_rne(np.float64(float(v))))
        ok = computed == exp and (computed & 0x7F) == oracle
        print(
            f"  0x{code:X}   {s} {(code >> 1) & 3} {code & 1}  {str(v):>8}   "
            f"  0x{exp:02X}     0x{computed:02X}    0x{oracle:02X}       {'ok' if ok else 'MISMATCH'}"
        )
        if not ok:
            FAILURES.append(f"R1 code 0x{code:X}")
    # Negative-zero policy, stated not hidden: three byte maps exist for code
    # 0x8 and all are value-zero.
    oracle_negzero = int(gi.fp8_e4m3_encode_rne(np.float64(-0.0)))
    check(oracle_negzero == 0x00,
          f"harness oracle normalises -0.0 to 0x{oracle_negzero:02X} (sign OR gated on a>0)")
    check(e4m3_decode_sign(0x80) == 1 and e4m3fn_decode(0x80)[1] == 0,
          "0x80 is a well-formed e4m3fn negative zero (FINITE_NAN keeps signed zero)")
    print("  note: code 0x8 -> 0x80 (sign transfer, the descriptor-table mechanism and the"
          " certificate); the codebook path (llm.loom:401) and the harness oracle both"
          " normalise it to 0x00. All three decode to zero; the certificate pins sign"
          " transfer and names the alternatives.")

    # Uniqueness: each magnitude has exactly one exact non-NaN e4m3fn encoding.
    uniq = all(
        len(
            [
                b
                for b in range(256)
                if (d := e4m3fn_decode(b)) is not None
                and d[0] == 0
                and d[1] == e2m1_decode(c)[1]
            ]
        )
        == 1
        for c in range(8)
    )
    check(uniq, "each e2m1 magnitude has a unique non-negative e4m3fn encoding")
    check(e4m3fn_decode(0x7F) is None and e4m3fn_decode(0xFF) is None,
          "e4m3fn NaN is exactly S.1111.111 (FINITE_NAN)")
    check(e4m3fn_decode(0x7E)[1] == 448, "max finite e4m3fn = 448 (0x7E)")

    # ------------------------------------------------- R2: descriptor table --
    print("R2  deployed descriptor table (llm.loom:63947-63948) = exact widening + 2^8")
    lut8 = (
        (lut_lo & 0xFFFFFFFF).to_bytes(4, "little")
        + (lut_hi & 0xFFFFFFFF).to_bytes(4, "little")
    )
    check(signmask == 0x80808080, f"sign mask is 0x80808080 (got {signmask:#x})")
    check(magmask == 0x07070707, f"magnitude mask is 0x07070707 (got {magmask:#x})")
    lut_ok = True
    for m in range(8):
        _, v = e2m1_decode(m)
        bits = f16_bits(v * 256)  # 2^8 × magnitude
        lut_ok &= lut8[m] == (bits >> 8) and (bits & 0xFF) == 0
        print(
            f"    mag {m}: value {str(v):>5}  2^8×v = {float(v) * 256:>6.1f}  "
            f"f16 = 0x{bits:04X}  LUT byte = 0x{lut8[m]:02X}"
        )
    check(lut_ok, "every LUT byte = f16 high byte of 2^8 × magnitude, low byte 0")
    # Sign transfer: OR of the sign mask cannot touch the magnitude LUT.
    check(all((lut8[m] | 0x80) == (lut8[m] + 0x80) for m in range(8)),
          "sign OR is disjoint from the LUT bytes (all < 0x80)")

    # ---------------------------------------------------- R3: codebook path --
    print("R3  deployed arithmetic codebook (llm.loom:401) = 2 × magnitude, -0 → +0")
    codes = [int(t) for t in re.findall(r"%k(\d+)", codebook_line)]
    # The from_elements list references %k0..%k15; recover the actual sequence:
    seq = re.findall(r"%(k\d+)", codebook_line)
    kvals = {}
    for name, val in re.findall(r"%k(\d+) = scalar.constant (-?\d+) : i8", text):
        kvals.setdefault(int(name), int(val))
    codebook = [kvals[int(n[1:])] for n in seq]
    expect = []
    for code in range(16):
        s, v = e2m1_decode(code)
        expect.append(0 if code == 8 else (-1 if s else 1) * int(v * 2))
    check(codebook == expect, f"codebook == 2×e2m1 with -0→+0: {codebook}")

    # ------------------------------------- R4: exhaustive path equality ------
    print("R4  descriptor path == arithmetic path, all 16 codes × 128 scale bytes")

    def ue4m3_value(b: int) -> Fraction:
        """The deployed ue4m3 scale semantics (g_ue4m3_to_f16, llm.loom:421-440):
        normal (E>0): (1 + M/8) × 2^(E-8); subnormal: M × 2^-10; 0x7F -> NaN->0."""
        if b == 0x7F:
            return Fraction(0)
        e, m = (b & 0x7F) >> 3, (b & 7)
        if e == 0:
            return Fraction(m, 2**10)
        return Fraction(8 + m, 8) * Fraction(2) ** (e - 8)

    def bitcast_scale(b: int) -> Fraction:
        """The dequant caller's scale materialization (llm.loom:3413-3421):
        f16 bitcast of (B & 0x7F) << 7."""
        if b == 0x7F:
            return Fraction(0)
        bits = (b & 0x7F) << 7
        e, m = (bits >> 10) & 0x1F, bits & 0x3FF
        if e == 0:
            return Fraction(m, 2**24)  # f16 subnormal: M_field × 2^-24
        return Fraction(1024 + m, 1024) * Fraction(2) ** (e - 15)

    # The bitcast is ue4m3 × 2^-7 over the WHOLE range (normal AND subnormal).
    bc_ok = all(bitcast_scale(b) == ue4m3_value(b) * Fraction(1, 128)
                for b in range(128))
    check(bc_ok, "(B & 0x7F) << 7 as f16 == ue4m3(B) × 2^-7 for all 128 bytes")

    eq_ok = True
    for code in range(16):
        s, v = e2m1_decode(code)
        sign = -1 if s else 1
        # descriptor path: the LUT byte is the f16 high byte of 2^8 × mag with
        # a zero low byte, the sign OR sets the f16 sign bit (bit 15);
        # |f16(2^8 × mag)| × sign is what the packed f16 carries.
        f16mag = desc_mag_bits_to_f16(f16_bits(v * 256))
        for b in range(128):
            d = sign * f16mag * bitcast_scale(b)
            # arithmetic path: codebook[code] × ue4m3 scale
            a = Fraction(codebook[code]) * ue4m3_value(b)
            if d != a:
                eq_ok = False
                print(f"    MISMATCH code 0x{code:X} scale 0x{b:02X}: {d} != {a}")
                break
    check(eq_ok, "all 16 codes × 128 scale bytes: descriptor == arithmetic (exact)")

    print()
    if FAILURES:
        print(f"FAIL ({len(FAILURES)}): " + "; ".join(FAILURES))
        return 1
    print("PASS — all receipts hold")
    return 0


def desc_mag_bits_to_f16(bits: int) -> Fraction:
    """f16 (16-bit pattern) -> exact Fraction (finite values only)."""
    e, m = (bits >> 10) & 0x1F, bits & 0x3FF
    if e == 0:
        return Fraction(m, 2**24)
    return Fraction(1024 + m, 1024) * Fraction(2) ** (e - 15)


if __name__ == "__main__":
    sys.exit(main())
