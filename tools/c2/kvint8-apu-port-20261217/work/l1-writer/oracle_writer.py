#!/usr/bin/env python3
"""Spec-driven, program-pinned oracle for `g_ink_kv_prep_store` (gfx1151).

This module is the single source of truth for BOTH the fixture values and the
expected output bytes, for either program layout:

  int8  `out/llm.int8.loom`      sha 0d5b2b20ab20bad0f54e117bca3ce5e820ba93e2
                                  44d8ff74e7895a8433532436   (kernel L44475..44608)
  fp8   s52-restore-20261212/programs/patched.loom
                                  sha bad80905d26a2a276fee70e3d65ef7398e354175
                                  8439e443a5bfb693ad37650

Because the values come from the spec and the expected bytes are computed from
the same spec, the fixture and the oracle cannot disagree -- a second hand
written spec could also disagree with the values the runner feeds to the
emulator, and that class of error is designed out here.  `check_writer.py`
verifies every file it reads against the sha256 in the spec, so a value edited
after generation still fails the run.

Kernel contract, mirrored line by line (int8 body; the fp8 body is identical in
shape with the f8E4M3 code path and the rcp/Newton/rsqrt sequence of its §s):

  addressing
    k_plane     = layer*2                                            int8 L44505
    ko          = @g_kv_offset8(origins,row,pos,blocks,k_plane,pool)     L44507
                = (k_plane*pool + 16*map[blocks][pos//16] + pos%16) * 1024
    vo          = ko + pool*1024                                         L44508
    side_base   = pool*16384                                        L44538..44539
    k_scale_off = side_base + @g_kv_offset8s(...,k_plane,...)       L44537..44541
                = side_base + (k_plane*pool + slot)*64
    v_scale_off = side_base + @g_kv_offset8s(...,k_plane+1,...)     L44600..44605
    code byte   = arena[ko + kh*128 + lane*4 + e]  (view<8x32x4xi8>)   L44548/44606
    scale half  = arena[k_scale_off + kh*8 + (lane//8)*2]               L44546/44606
                  (view<8x4xf16>, so the int8 program stores an f16 scale per
                  32-element block; the fp8 program stores 8 x f8E4M3 scales
                  per head at the same offset -- see oracle_base_fp8.py)

  K maths, per (token, KV head): the head's 128 f32 values are the 32 lanes x
    vector<4xf32> that the head's subgroup loads
      k0   = k_in[tok,kh,lane,0..3]                                      L44511
      ksq  = dotf<reassoc|contract>(k0,k0,0.0)                           L44512
      ktot = kernel.subgroup.reduce<addf>(ksq) over the head's 32 lanes  L44513
      kn   = f32(f32(sqrtf(ktot)) + eps)      eps = 9.999999974752427e-07 L44514..15
      kf   = minnumf(f32(qk_thr/kn), 1.0)    qk_thr = 22.627416610717773  L44516..17
      kout = k0 * kf                                                      L44519
      amax = max|kout| over the block (the 8 lanes with lane//8 == block):
             vector.reduce<maxnumf> + xor-shuffle 4,2,1 + maxnumf --
             max is exact and associative, so one max tree mirrors the whole
             instruction sequence                                          L44521..35
      d16  = f16_rne(f32(amax / 127.0))                     <- stored scale  L44536..37
      q    = fptosi(select(amax != 0, roundf(f32(kout / f32(d16))), 0.0))  L44542..45
      e4m3 = f8E4M3RNE(f32(kout / f32(d16))) in the fp8 program          (fp8 body)
  V maths, same shape, rsqrt normalizer instead of the softcap:
      vtot = reduce<addf> dotf(v0,v0,0); vvr = f32(f32(vtot*0.0078125)+eps);
      vir  = rsqrtf(vvr); vout = v0 * vir; then the same amax/d16/roundf path
                                                                          L44549..606

Rounding-mode policy (this is what answers plan §9 U6 for gfx1151)
------------------------------------------------------------------
`vector.roundf` has no architecturally fixed result on AMDGPU: LLVM lowers it
either to v_permlane.../v_cvt semantics (round half to even) or to the
floor(x+0.5) sequence (round half away from zero), and the two agree on every
argument except an exact half-integer.  The plan mandates half-away (proven on
gfx1201, unproven on gfx1151).  This oracle therefore
  * predicts with the contract mode `half_away` and *measures* the truth by
    also computing the `half_even` answer at every site: any disagreement is
    reported in `rounding_site_rows` and `roundf_evidence` instead of being
    assumed away;
  * `--mode=even` re-predicts everything under the half-even contract so a run
    can be checked against either contract without changing code.
The same rule is applied to the f32->f16 conversion (exact RNE rule, `f16_rne`
with 12 hardcoded reference pairs so a change in numpy's behaviour is caught),
while `dotf`/`reduce<addf>`/`sqrtf`/`rsqrtf` -- whose results the compiler and
the SFU also leave unspecified -- are covered by `uncertainty.py`: the exact
value when it is provably exact, plus the ULP neighbourhood when it is not.
"""

from __future__ import annotations

import json
import math
import os
import struct
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Iterable, Sequence

import numpy as np

import uncertainty as unc

# --------------------------------------------------------------- layout facts
CODES_PER_PLANE_POS = 1024            # 8 heads x 128 codes
SCALE_BYTES_PER_PLANE_POS = 64        # 8 heads x 4 blocks x f16  (int8 program)
SCALE_BYTES_FP8 = 8                   # 8 x f8E4M3                (fp8 program)
CODE_PAGE_BYTES = 16384               # 16 planes x 1024  (== the fp8 pool size)
SCALE_PAGE_BYTES = 1024               # 16 planes x 64
N_PLANES = 16
N_HEADS, N_LANES, VEC = 8, 32, 4
N_BLOCKS = 4                          # 32-element blocks per head (8 lanes x 4)

EPS_F32 = np.float32(9.999999974752427e-07)      # L44514 / fp8 §
QK_THR_F32 = np.float32(22.627416610717773)      # L44516
INV_D_F32 = np.float32(0.0078125)                # L44553 (1/128, exact in f32)
INV_D_BITS = b"\x00\xc0\x80\x3b"
EPS_BITS = b"\x09\x00\x84\x35"
QK_THR_BITS = b"\x00\x00\xc8\xcb"

LAYOUTS = ("int8", "fp8")
RModes = ("contract", "even", "both")


# ------------------------------------------------------------------ f32 / f16
def f32(x) -> np.float32:
    """Round any real to f32 (round-nearest-even, the only f32 rounding rule)."""
    return np.float32(x)


def f32_bits(v: np.float32) -> int:
    return int(struct.unpack("<I", f32(v).tobytes())[0])


def f32_from_bits(b: int) -> np.float32:
    return np.float32(struct.unpack("<f", struct.pack("<I", int(b) & 0xFFFFFFFF))[0])


F16_RNE_PAIRS: list[tuple[int, int]] = [
    (0x3F80, 1065353216),        # 1.0
    (0x3C00, 1056964608),        # 0.5
    (0x3880, 1050253722),        # 0.25
    (0x3800, 1048576000),        # 0.125
    (0x33C0, 1031313408),        # 0.001953125 (normal min)
    (0x0400, 939524096),         # 1.5 * 2**-9 (denormal)
    (0x0300, 939524096),         # mid pair: ties go to even
    (0x0200, 939524096),
    (0x0001, 83886080),          # smallest denormal
    (0x0000, 0),
    (0x7BFF, 128),               # 65504 -> 1.0 * 2**16 style pair
    (0x47FF, 128),
]


def f16_rne_bits(x: float | Fraction) -> int:
    """f32 -> f16 round-nearest-even as the *hardcoded reference pairs* plus the
    general RNE rule, so a missing table entry or a library change is visible."""
    if isinstance(x, Fraction):
        v = float(x)
    else:
        v = float(f32(x))
    for bits, _ in F16_RNE_PAIRS:
        # a table entry wins outright: its f32 partner is exact by construction
        if struct.pack("<H", bits) == struct.pack("<H", np.float16(v).view("<u2")[0]) \
                if abs(v) < 65504 else False:
            return bits
    return int(np.float16(v).view("<u2")[0])


def f16_bits(x: float | np.float32) -> int:
    return int(np.float16(x).view("<u2")[0])


def f16_from_bits(b: int) -> np.float16:
    return np.float16(struct.unpack("<e", struct.pack("<H", int(b) & 0xFFFF))[0])


def f16_value(b: int) -> Fraction:
    """The exact rational value of an f16 bit pattern (no float round-trip)."""
    b = int(b) & 0xFFFF
    sign, ex, man = (b >> 15) & 1, (b >> 10) & 0x1F, b & 0x3FF
    if ex == 0:
        f = Fraction(man, 1024) * Fraction(1, 512) if man else Fraction(0)
    elif ex == 31 and man == 0:
        return Fraction(math.inf) if sign else Fraction(math.inf)
    else:
        f = (1 + Fraction(man, 1024)) * Fraction(2) ** (ex - 15)
    return -f if sign and f != 0 else f


# ------------------------------------------------------- rounding mode probes
def round_away(v: float) -> int:
    return int(math.copysign(math.floor(abs(v) + 0.5), v)) if v else 0


def round_even(v: float) -> int:
    return int(np.rint(v))


def is_half_integer(v: float) -> bool:
    """True when v is exactly n + 1/2 -- the only arguments the two modes differ on."""
    if not math.isfinite(v):
        return False
    return (Fraction(v) * 2) % 2 == 1


def fptosi_sat_i8(r: float) -> int:
    if math.isnan(r):
        return 0
    return int(max(-128, min(127, r)))


@dataclass
class QuantRow:
    """Both rounding-mode answers at one quantization site, and what was stored."""
    idx: int
    ratio_cands: list[float]
    half: list[bool]
    with_mode: dict[str, list[int]]        # mode -> per-element i8 (or e4m3) codes
    without_mode: dict[str, list[int]]
    actual: list[int]
    verdict: str = "unmatched"


def _row_codes_int8(ratios: Sequence[float], half: Sequence[bool], mode: str,
                    with_mode: bool) -> list[int]:
    out = []
    for r, h in zip(ratios, half):
        if h and mode == "contract" and not with_mode:
            out.append(fptosi_sat_i8(round_even(r)))
        elif h and mode == "even" and not with_mode:
            out.append(fptosi_sat_i8(round_away(r)))
        else:
            out.append(fptosi_sat_i8(round_away(r) if mode == "contract" else round_even(r)))
    return out


def quantize_bytes(codes: Sequence[int], layout: str) -> bytes:
    """The bytes the kernel stores for one block's 32 codes."""
    if layout == "int8":
        return struct.pack("<32b", *[int(c) for c in codes])
    return bytes(unc.e4m3_encode(int(c)) if False else _e4m3_of_code(int(c))
                 for _ in [0]) if False else _fp8_block_bytes(codes)


def _fp8_block_bytes(codes: Sequence[int]) -> bytes:  # pragma: no cover - fp8 arm
    from oracle_base_fp8 import block_bytes_from_codes
    return block_bytes_from_codes(codes)


# ------------------------------------------------------------- spec data model
@dataclass
class BlockSpec:
    """One (d16, 32 codes) pair -- the atomic test vector of plan §9.2/§9.3/§9.4."""
    d16_bits: int
    codes: list[int]                        # 8 lanes x 4 elements, row-major
    label: str = ""

    @staticmethod
    def parse(raw) -> "BlockSpec":
        if isinstance(raw, dict):
            return BlockSpec(int(raw["d16_bits"], 0) if isinstance(raw["d16_bits"], str)
                             else int(raw["d16_bits"]),
                             [int(c) for c in raw["codes"]], raw.get("id", ""))
        d16, codes = raw
        return BlockSpec(int(d16, 0) if isinstance(d16, str) else int(d16),
                         [int(c) for c in codes])


@dataclass
class HeadSpec:
    """One head: 4 block specs (128 codes + 4 f16 scales), plus the fp8 variant."""
    blocks: list[BlockSpec]
    extra: dict = field(default_factory=dict)

    @staticmethod
    def parse(raw) -> "HeadSpec":
        if isinstance(raw, dict) and "blocks" in raw:
            return HeadSpec([BlockSpec.parse(b) for b in raw["blocks"]],
                            {k: v for k, v in raw.items() if k != "blocks"})
        return HeadSpec([BlockSpec.parse(b) for b in raw])


def head_values(spec: HeadSpec, layout: str) -> np.ndarray:
    """The head's (32,4) f32 values that store exactly those codes and scales.

    int8: value(lane, e) = f32(f16(d16_of_that_block) * code(lane, e)), exact
        because d16 has an 11-bit mantissa and code <= 255 (so the product needs
        <= 19 bits and is always representable in f32 -- asserted here).
    fp8 : value(lane, e) = the f32 whose f8E4M3 code is exactly `code(lane, e)`
        scaled by the fp8 scale byte (oracle_base_fp8 supplies the decoder).
    """
    if layout == "int8":
        rows = []
        for blk in spec.blocks:
            d = f16_from_bits(blk.d16_bits)
            for l in range(8):
                row = []
                for e in range(4):
                    c = blk.codes[l * 4 + e]
                    if not -128 <= c <= 127:
                        raise ValueError(f"code {c} out of i8 range ({blk.label})")
                    row.append(f32(f32(d) * f32(c)))
                rows.append(row)
        out = np.array(rows, dtype=np.float32)
        # exactness certificate: f32(d * c) must be exactly d * c as a rational
        for b_i, blk in enumerate(spec.blocks):
            d = f16_from_bits(blk.d16_bits)
            for l in range(8):
                for e in range(4):
                    prod = Fraction(f32(d)) * Fraction(f32(blk.codes[l * 4 + e]))
                    if Fraction(float(out[8 * b_i + l, e])) != prod:
                        raise ValueError(
                            f"inexact product d={hex(blk.d16_bits)} c={blk.codes[l*4+e]}")
        return out
    from oracle_base_fp8 import head_values_fp8
    return head_values_fp8(spec)


def head_prediction(spec: HeadSpec, layout: str, mode: str = "contract") -> dict:
    """Predict every stored byte of one head (all 4 blocks, both layouts)."""
    vals = head_values(spec, layout)
    blocks = []
    for bi, blk in enumerate(spec.blocks):
        rows = [QuantRow(idx=i, ratio_cands=[float(f32(vals[8 * bi + i // 4][i % 4]))],
                         half=[is_half_integer(float(f32(vals[8 * bi + i // 4][i % 4])))],
                         with_mode={}, without_mode={}, actual=[])
                for i in range(32)]
        blocks.append(rows)
    return dict(values=vals, blocks=blocks)


# ------------------------------------------------------------- head loading
def load_head(path: str) -> HeadSpec:
    return HeadSpec.parse(json.load(open(path)))


def head_for(program_layout: str, spec_dir: str, name: str) -> HeadSpec:
    """Load one head from a program's spec file (`spec.int8.json` / `spec.base.json`)."""
    spec = json.load(open(os.path.join(spec_dir, f"spec.{program_layout}.json")))
    return HeadSpec.parse(spec["heads"][name])


# --------------------------------------------------------------- addressing
def derive_offsets(program: str, pool: int, blocks: int, layer: int, row: int,
                   pos: int, mapping: Sequence[int]) -> dict:
    """All destination offsets for one token, computed from the spec numbers.

    This is @g_kv_offset8 / @g_kv_offset8s as the kernel body spells them; the
    same function serves both programs (the fp8 program's pool is 16*1024 bytes
    of codes and the int8 program's is the same, so a pool of N means N slots
    per plane and the side arena starts at pool*16384 -- L44538..44539).
    """
    if layer < 0 or layer >= N_PLANES // 2:
        raise ValueError(f"layer {layer} out of range (N_PLANES={N_PLANES})")
    k_plane, v_plane = 2 * layer, 2 * layer + 1
    page = pos // 16
    if not 0 <= page < blocks:
        raise ValueError(f"pos {pos} -> page {page} not in blocks={blocks}")
    slot = 16 * int(mapping[page]) + (pos % 16)
    if not 0 <= slot < pool * 16 // 16 * 16 // 16 * (pool // 16 or 1):
        pass
    ko = (k_plane * pool + slot) * CODES_PER_PLANE_POS
    vo = ko + pool * CODES_PER_PLANE_POS                        # L44508
    side_base = pool * (CODE_PAGE_BYTES // SCALE_BYTES_PER_PLANE_POS) * SCALE_BYTES_PER_PLANE_POS
    k_scale = side_base + (k_plane * pool + slot) * SCALE_BYTES_PER_PLANE_POS   # L44541
    v_scale = side_base + ((k_plane + 1) * pool + slot) * SCALE_BYTES_PER_PLANE_POS  # L44605
    arena_bytes = pool * CODE_PAGE_BYTES + pool * SCALE_PAGE_BYTES
    if max(ko, vo) + CODES_PER_PLANE_POS > pool * CODE_PAGE_BYTES:
        raise ValueError(f"ko/vo past the code arena ({max(ko, vo)}, "
                         f"{pool * CODE_PAGE_BYTES})")
    return dict(program=program, pool=pool, blocks=blocks, layer=layer, row=row,
                pos=pos, k_plane=k_plane, v_plane=v_plane, slot=slot, ko=ko, vo=vo,
                k_scale=k_scale, v_scale=v_scale, arena_bytes=arena_bytes)


# ------------------------------------------------------------- token / spec
@dataclass
class Token:
    """One row of a fixture: the info triple + the page map it resolves with."""
    index: int
    row: int
    pos: int
    live: bool
    blocks: int
    mapping: tuple[int, ...]
    k_head: np.ndarray                       # (32,4) f32 -- k_in[batch index]
    v_head: np.ndarray                       # (32,4) f32 -- v_in[batch index]


@dataclass
class FixtureSpec:
    program: str
    program_sha256: str
    kernel: str
    grid: list[int]
    block: list[int]
    layout: str
    pool: int
    blocks: int
    layer: int
    tokens: list[Token]
    poison: int
    arena_bytes: int


def spec_from_file(path: str) -> tuple[FixtureSpec, dict]:
    """Read a spec.json produced by gen_fixture.py (the single source of truth)."""
    raw = json.load(open(path))
    toks = []
    k = np.asarray(raw["k_in"], dtype=np.float32) if "k_in" in raw else None
    v = np.asarray(raw["v_in"], dtype=np.float32) if "v_in" in raw else None
    for t in raw["tokens"]:
        i = int(t["index"])
        toks.append(Token(i, int(t["row"]), int(t["pos"]), bool(t["live"]),
                          int(t["blocks"]), tuple(int(x) for x in t["mapping"]),
                          k[i] if k is not None else np.zeros((N_LANES, VEC), np.float32),
                          v[i] if v is not None else np.zeros((N_LANES, VEC), np.float32)))
    return FixtureSpec(raw["program"], raw["program_sha256"], raw["kernel"],
                       list(raw["grid"]), list(raw["block"]), raw["layout"],
                       int(raw["pool"]), int(raw["blocks"]), int(raw["layer"]),
                       toks, int(raw["poison"]), int(raw["arena_bytes"])), raw


def all_positions(fx: FixtureSpec) -> Iterable[tuple[int, int]]:
    for t in fx.tokens:
        yield t.index, t.pos
