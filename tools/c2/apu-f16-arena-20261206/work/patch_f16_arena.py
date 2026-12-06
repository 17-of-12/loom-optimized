#!/usr/bin/env python3
"""patch_f16_arena.py -- the f16-arena variant of the deployed program.

Programme: `tools/c2/apu-fp8-mma-20261206/FINDINGS.md` §3(b)/§4 rec 1. With fp8
MMA refuted on gfx1151 and the fp8 decode chain proven immovable
(`apu-far-vgpr-20261205` -- the 38-register delta is allocator footprint, not a
movable live set), the only remaining route to the donor's 43 % on
`g_ink_attention_flash2_far` is the f16 arena: the donor reads f16 directly at
2,048 B/position and compiles to 200 VGPR / tier 7 / 43 %, ours reads
`view<8x128xf8E4M3>` + `vector.extf` and compiles to 238/240 / tier 6 / 37 %.

    ./patch_f16_arena.py --program work/base.llm --out work/ours_f16.llm
    ./patch_f16_arena.py --program work/base.llm --check-only
    ./patch_f16_arena.py --program work/base.llm --selftest          # refusals
    ./patch_f16_arena.py --program work/base.llm --out work/ours_f16.llm \
                          --donor ../apu-far-port-20261205/work/far_ref.llm

What it changes, and only this (the KV element type of the global planes, as
seen by the two kernels that together walk >99 % of the keys at 261k):

  A. `g_ink_attention_flash2_far` (header-pinned region, L25210-25800)
     the five arena-size constants the fp8 fork halved are restored to the
     donor's f16 values and the two fp8 read blocks become the donor's f16 reads:

       %pos_bytes   1024 -> 2048    one position row (8 KV heads x 128 dims)
       %page_bytes 16384 -> 32768   16 positions per page
       %c256_o          128 -> 256  one head row (128 f16)
       %c16_o               8 -> 16 one 8-element load slot
       %c128_o             64 -> 128 dim + 64 within a head row
       2 x (view<8xf8E4M3> + vector.load + vector.extf)
                                 -> (view<8xf16> + vector.load)   (6 lines -> 4)

     With exactly these edits the far body is byte-identical to the donor's
     kernel (`--donor` verifies that instead of asserting it in prose), which is
     why this variant's far compile *is* the donor compile. The constants are
     the inlined form of `@g_kv_offset8`'s arithmetic
     (`bytes = plane_slot * pos_bytes + head * 128 + dim`), exactly as the far
     port documented (`apu-far-port-20261205/work/build_manifest.txt`).

  B. `g_ink_attention_flash2_ts2` target @rdna3 (L25825-26916)
       %pos_bytes  1024 -> 2048                    (its own %plane_stride)
       2 x func.call @g_kv_offset8 -> @g_kv_offset (the program's f16
                                                     addresser, L12-35)
       2 x (view<8x128xf8E4M3> + load + extf) -> (view<8x128xf16> + load)

  C. Nothing else. `@g_kv_offset8` itself is untouched, so every other caller
     (`g_ink_attn_split`, `g_ink_attn_split_span`, `g_ink_attn_split_span_l1`,
     `g_ink_attention_flash2_partial`, the three `*_kv_prep_store` writers,
     `g16_ink_attn_split_listed`, `g_ink_kv_prep_store_lv` and every `_rdna4`
     twin) keeps its fp8 addressing and its machine code byte-for-byte -- that
     is what makes the sibling-identity check meaningful. Converting the rest of
     the pool readers plus `storage.loom` %kv_position_bytes 1024 -> 2048 is the
     deploy-time completion of the same move (REPORT.md §1); this build is the
     compile-level proof of the lever.

Fail-closed: the program's sha256 must equal the deployed one; the two
addressers must be the same function apart from name and element size; every
anchor must exist exactly once in the region it names; and the post-build
residue counts (f8E4M3 lines, @g_kv_offset8/@g_kv_offset calls, vector.extf
lines) must match the prediction exactly. Any mismatch writes nothing, exit 1.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import sys
from pathlib import Path

WORK = Path(__file__).resolve().parent

DEPLOYED_SHA = "854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360"

FAR_HEADER = ('kernel.def export("g_ink_attention_flash2_far") '
              "@g_ink_attention_flash2_far(%tokens: index) {")
TS2_HEADER = ('kernel.def target(@rdna3) export("g_ink_attention_flash2_ts2") '
              "@g_ink_attention_flash2_ts2(%tokens: index) {")
OFFS8_DEF = ("func.def inline @g_kv_offset8(%origins: buffer, %row: index, "
             "%position: index, %blocks: index, %plane: index, "
             "%pool: index) -> (offset) {")
OFF16_DEF = ("func.def inline @g_kv_offset(%origins: buffer, %row: index, "
             "%position: index, %blocks: index, %plane: index, "
             "%pool: index) -> (offset) {")
OFFS8_POS_BYTES = "  %position_bytes = index.constant 1024 : offset"
OFF16_POS_BYTES = "  %position_bytes = index.constant 2048 : offset"

# --- A: far. The five constants the fp8 fork halved, and its two read blocks.
FAR_CONSTANTS = [
    ("    %pos_bytes = index.constant 1024 : offset",
     "    %pos_bytes = index.constant 2048 : offset"),
    ("    %page_bytes = index.constant 16384 : offset",
     "    %page_bytes = index.constant 32768 : offset"),
    ("    %c256_o = index.constant 128 : offset",
     "    %c256_o = index.constant 256 : offset"),
    ("    %c16_o = index.constant 8 : offset",
     "    %c16_o = index.constant 16 : offset"),
    ("    %c128_o = index.constant 64 : offset",
     "    %c128_o = index.constant 128 : offset"),
]
FAR_READ_SITES = [
    (["    %lv0_pro = buffer.view %arena[%la0_pro] : buffer -> view<8xf8E4M3>",
      "    %lv1_pro = buffer.view %arena[%la1_pro] : buffer -> view<8xf8E4M3>",
      "    %pr0_8 = vector.load %lv0_pro[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>",
      "    %pr0 = vector.extf %pr0_8 : vector<8xf8E4M3> to vector<8xf16>",
      "    %pr1_8 = vector.load %lv1_pro[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>",
      "    %pr1 = vector.extf %pr1_8 : vector<8xf8E4M3> to vector<8xf16>"],
     ["    %lv0_pro = buffer.view %arena[%la0_pro] : buffer -> view<8xf16>",
      "    %lv1_pro = buffer.view %arena[%la1_pro] : buffer -> view<8xf16>",
      "    %pr0 = vector.load %lv0_pro[%c0] : view<8xf16> -> vector<8xf16>",
      "    %pr1 = vector.load %lv1_pro[%c0] : view<8xf16> -> vector<8xf16>"]),
    (["      %lv0_nxt = buffer.view %arena[%la0_nxt] : buffer -> view<8xf8E4M3>",
      "      %lv1_nxt = buffer.view %arena[%la1_nxt] : buffer -> view<8xf8E4M3>",
      "      %nr0_8 = vector.load %lv0_nxt[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>",
      "      %nr0 = vector.extf %nr0_8 : vector<8xf8E4M3> to vector<8xf16>",
      "      %nr1_8 = vector.load %lv1_nxt[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>",
      "      %nr1 = vector.extf %nr1_8 : vector<8xf8E4M3> to vector<8xf16>"],
     ["      %lv0_nxt = buffer.view %arena[%la0_nxt] : buffer -> view<8xf16>",
      "      %lv1_nxt = buffer.view %arena[%la1_nxt] : buffer -> view<8xf16>",
      "      %nr0 = vector.load %lv0_nxt[%c0] : view<8xf16> -> vector<8xf16>",
      "      %nr1 = vector.load %lv1_nxt[%c0] : view<8xf16> -> vector<8xf16>"]),
]

# --- B: ts2 (rdna3).
TS2_POS_BYTES = "  %pos_bytes = index.constant 1024 : offset"
TS2_POS_BYTES_F16 = "  %pos_bytes = index.constant 2048 : offset"
TS2_CALLS = [
    ("      %k_off_p0 = func.call @g_kv_offset8(%origins, %row, %kp_p0, "
     "%blocks, %k_plane, %pool) : (buffer, index, index, index, index, "
     "index) -> (offset)",
     "      %k_off_p0 = func.call @g_kv_offset(%origins, %row, %kp_p0, "
     "%blocks, %k_plane, %pool) : (buffer, index, index, index, index, "
     "index) -> (offset)"),
    ("        %k_off_p1 = func.call @g_kv_offset8(%origins, %row, %kp_p1, "
     "%blocks, %k_plane, %pool) : (buffer, index, index, index, index, "
     "index) -> (offset)",
     "        %k_off_p1 = func.call @g_kv_offset(%origins, %row, %kp_p1, "
     "%blocks, %k_plane, %pool) : (buffer, index, index, index, index, "
     "index) -> (offset)"),
]
TS2_READ_SITES = [
    (["      %k_cache_p0 = buffer.view %arena[%k_off_p0] : buffer -> view<8x128xf8E4M3>",
      "      %v_cache_p0 = buffer.view %arena[%v_off_p0] : buffer -> view<8x128xf8E4M3>",
      "      %kh8_p0 = vector.load %k_cache_p0[%kv, %st_dim_p0] : view<8x128xf8E4M3> -> vector<16xf8E4M3>",
      "      %vh8_p0 = vector.load %v_cache_p0[%kv, %st_dim_p0] : view<8x128xf8E4M3> -> vector<16xf8E4M3>",
      "      %kh_p0 = vector.extf %kh8_p0 : vector<16xf8E4M3> to vector<16xf16>",
      "      %vh_p0 = vector.extf %vh8_p0 : vector<16xf8E4M3> to vector<16xf16>"],
     ["      %k_cache_p0 = buffer.view %arena[%k_off_p0] : buffer -> view<8x128xf16>",
      "      %v_cache_p0 = buffer.view %arena[%v_off_p0] : buffer -> view<8x128xf16>",
      "      %kh_p0 = vector.load %k_cache_p0[%kv, %st_dim_p0] : view<8x128xf16> -> vector<16xf16>",
      "      %vh_p0 = vector.load %v_cache_p0[%kv, %st_dim_p0] : view<8x128xf16> -> vector<16xf16>"]),
    (["        %k_cache_p1 = buffer.view %arena[%k_off_p1] : buffer -> view<8x128xf8E4M3>",
      "        %v_cache_p1 = buffer.view %arena[%v_off_p1] : buffer -> view<8x128xf8E4M3>",
      "        %kh8_p1 = vector.load %k_cache_p1[%kv, %st_dim_p1] : view<8x128xf8E4M3> -> vector<16xf8E4M3>",
      "        %vh8_p1 = vector.load %v_cache_p1[%kv, %st_dim_p1] : view<8x128xf8E4M3> -> vector<16xf8E4M3>",
      "        %kh_p1 = vector.extf %kh8_p1 : vector<16xf8E4M3> to vector<16xf16>",
      "        %vh_p1 = vector.extf %vh8_p1 : vector<16xf8E4M3> to vector<16xf16>"],
     ["        %k_cache_p1 = buffer.view %arena[%k_off_p1] : buffer -> view<8x128xf16>",
      "        %v_cache_p1 = buffer.view %arena[%v_off_p1] : buffer -> view<8x128xf16>",
      "        %kh_p1 = vector.load %k_cache_p1[%kv, %st_dim_p1] : view<8x128xf16> -> vector<16xf16>",
      "        %vh_p1 = vector.load %v_cache_p1[%kv, %st_dim_p1] : view<8x128xf16> -> vector<16xf16>"]),
]

# Expected residue, measured on the deployed program, so a build that misses a
# site or over-reaches is caught by arithmetic and not by reading the diff.
EXPECT = {
    "program.f8E4M3":            219,
    "program.func.call @g_kv_offset8(": 24,
    "program.func.call @g_kv_offset(":   2,
    "program.vector.extf":        73,
    "built.f8E4M3":              195,   # 219 - far 12 - ts2 12
    "built.func.call @g_kv_offset8(": 22,
    "built.func.call @g_kv_offset(":   4,
    "built.vector.extf":          65,    # 73 - far 4 - ts2 4
}


class BuildError(Exception):
    """A violated anchor: the build writes nothing and exits 1."""


def read_lines(path: Path) -> list[str]:
    try:
        return path.read_text().split("\n")
    except OSError as exc:  # pragma: no cover
        raise BuildError(f"cannot read {path}: {exc}") from exc


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def find_all(lines: list[str], line: str) -> list[int]:
    return [i for i, text in enumerate(lines) if text == line]


def find_one(lines: list[str], line: str, what: str) -> int:
    hits = find_all(lines, line)
    if not hits:
        raise BuildError(f"{what}: anchor not found: {line!r}")
    if len(hits) > 1:
        raise BuildError(
            f"{what}: anchor is ambiguous ({len(hits)} hits at lines "
            f"{[h + 1 for h in hits[:6]]}): {line!r}"
        )
    return hits[0]


def find_block(lines: list[str], block: list[str], what: str) -> int:
    """Index of the unique occurrence of `block` as consecutive lines."""
    n = len(block)
    hits = [i for i in range(len(lines) - n + 1) if lines[i:i + n] == block]
    if not hits:
        raise BuildError(f"{what}: block not found (first line {block[0]!r})")
    if len(hits) > 1:
        raise BuildError(f"{what}: block is ambiguous ({len(hits)} hits)")
    return hits[0]


def region_end(lines: list[str], start: int, what: str) -> int:
    """First line equal to '}' at or after `start` (the body's closing brace)."""
    for i in range(start + 1, len(lines)):
        if lines[i] == "}":
            return i
    raise BuildError(f"{what}: no closing '}}' after line {start + 1}")


def kernel_region(lines: list[str], header: str, what: str) -> tuple[int, int]:
    """(first, last) line index of a kernel/function definition body."""
    start = find_one(lines, header, what)
    return start, region_end(lines, start, what)


def extract_kernel(lines: list[str], header: str, what: str) -> list[str]:
    start, end = kernel_region(lines, header, what)
    return lines[start:end + 1]


def count_containing(lines: list[str], needle: str) -> int:
    return sum(1 for line in lines if needle in line)


# ------------------------------------------------- the two addressers, checked


def check_addressers(lines: list[str], manifest: list[str]) -> None:
    """@g_kv_offset (f16) and @g_kv_offset8 (fp8) must be the same function.

    ts2 is retargeted from the fp8 addresser to the f16 one, so the f16 one has
    to be the same function -- same body, same assumes, only %position_bytes
    2048 instead of 1024. Anything else means the program does not carry a
    single f16 pool geometry and this variant would be reading the wrong bytes.
    """
    i8 = find_one(lines, OFFS8_DEF, "program @g_kv_offset8")
    i16 = find_one(lines, OFF16_DEF, "program @g_kv_offset (f16 addresser)")
    body8 = lines[i8 + 1:region_end(lines, i8, "program @g_kv_offset8 body")]
    body16 = lines[i16 + 1:region_end(lines, i16, "program @g_kv_offset body")]
    if len(body8) != len(body16):
        raise BuildError(
            f"addressers: @g_kv_offset has {len(body16)} body lines, "
            f"@g_kv_offset8 has {len(body8)} -- they are not the same function")
    diffs = [(a, b) for a, b in zip(body8, body16) if a != b]
    if diffs != [(OFFS8_POS_BYTES, OFF16_POS_BYTES)]:
        raise BuildError(
            "addressers: the only intended difference is %position_bytes "
            f"1024 vs 2048; found {len(diffs)} differing lines, e.g. "
            f"{[a for a, _ in diffs][:2]}")
    manifest.append(
        f"L{i16 + 1}: @g_kv_offset (f16 addresser, %position_bytes 2048) "
        f"verified identical to @g_kv_offset8 (L{i8 + 1}) apart from name and "
        "element size; ts2 is retargeted to it and @g_kv_offset8 is left in "
        "place for every other caller")


# ---------------------------------------------------------------- the builders


def patch_far(far: list[str], manifest: list[str]) -> list[str]:
    out = list(far)
    n = count_containing(out, "f8E4M3")
    if n != 12:
        raise BuildError(f"far: expected 12 f8E4M3 lines in the region, "
                         f"found {n}")
    if count_containing(out, "vector.extf") != 4:
        raise BuildError(f"far: expected 4 vector.extf lines in the region, "
                         f"found {count_containing(out, 'vector.extf')}")
    for old, new in FAR_CONSTANTS:
        i = find_one(out, old, f"far constant {old.strip()}")
        out[i] = new
        manifest.append(f"far L{i + 1}: {old.strip()} -> {new.strip()}")
    for fp8_block, f16_block in FAR_READ_SITES:
        i = find_block(out, fp8_block, f"far read block {fp8_block[0].strip()}")
        out[i:i + len(fp8_block)] = f16_block
        manifest.append(
            f"far L{i + 1}: "
            + ", ".join(n.strip().split(" = ")[0] for n in fp8_block)
            + " (fp8 + vector.extf) -> "
            + ", ".join(n.strip().split(" = ")[0] for n in f16_block)
            + " (the donor's f16 arena read)")
    if count_containing(out, "f8E4M3") or count_containing(out, "vector.extf"):
        raise BuildError("far: fp8 residue remains after the conversion")
    return out


def patch_ts2(ts2: list[str], manifest: list[str]) -> list[str]:
    out = list(ts2)
    n = count_containing(out, "f8E4M3")
    if n != 12:
        raise BuildError(f"ts2: expected 12 f8E4M3 lines in the region, "
                         f"found {n}")
    if count_containing(out, "vector.extf") != 4:
        raise BuildError(f"ts2: expected 4 vector.extf lines in the region, "
                         f"found {count_containing(out, 'vector.extf')}")
    if count_containing(out, "func.call @g_kv_offset8(") != 2:
        raise BuildError(f"ts2: expected 2 @g_kv_offset8 call sites, found "
                         f"{count_containing(out, 'func.call @g_kv_offset8(')}")
    i = find_one(out, TS2_POS_BYTES, "ts2 %pos_bytes")
    out[i] = TS2_POS_BYTES_F16
    manifest.append(f"ts2 L{i + 1}: {TS2_POS_BYTES.strip()} -> "
                    f"{TS2_POS_BYTES_F16.strip()}")
    for old, new in TS2_CALLS:
        j = find_one(out, old, f"ts2 call site {old.strip().split(' =')[0]}")
        out[j] = new
        manifest.append(f"ts2 L{j + 1}: func.call @g_kv_offset8 -> "
                        f"@g_kv_offset ({new.strip().split(' =')[0]})")
    for fp8_block, f16_block in TS2_READ_SITES:
        j = find_block(out, fp8_block, f"ts2 read block {fp8_block[0].strip()}")
        out[j:j + len(fp8_block)] = f16_block
        manifest.append(
            f"ts2 L{j + 1}: "
            + ", ".join(n.strip().split(" = ")[0] for n in fp8_block)
            + " (fp8 + vector.extf) -> "
            + ", ".join(n.strip().split(" = ")[0] for n in f16_block)
            + " (f16 arena read)")
    if count_containing(out, "f8E4M3") or count_containing(out, "vector.extf"):
        raise BuildError("ts2: fp8 residue remains after the conversion")
    return out


def check_residue(program: list[str], built: list[str],
                  manifest: list[str]) -> None:
    for key, got in (
            ("program.f8E4M3", count_containing(program, "f8E4M3")),
            ("program.func.call @g_kv_offset8(",
             count_containing(program, "func.call @g_kv_offset8(")),
            ("program.func.call @g_kv_offset(",
             count_containing(program, "func.call @g_kv_offset(")),
            ("program.vector.extf", count_containing(program, "vector.extf")),
            ("built.f8E4M3", count_containing(built, "f8E4M3")),
            ("built.func.call @g_kv_offset8(",
             count_containing(built, "func.call @g_kv_offset8(")),
            ("built.func.call @g_kv_offset(",
             count_containing(built, "func.call @g_kv_offset(")),
            ("built.vector.extf", count_containing(built, "vector.extf"))):
        if EXPECT[key] != got:
            raise BuildError(f"residue check {key}: expected {EXPECT[key]}, "
                             f"got {got}")
    manifest.append(
        f"residue: f8E4M3 lines {EXPECT['program.f8E4M3']} -> "
        f"{EXPECT['built.f8E4M3']}, @g_kv_offset8 calls "
        f"{EXPECT['program.func.call @g_kv_offset8(']} -> "
        f"{EXPECT['built.func.call @g_kv_offset8(']}, @g_kv_offset calls "
        f"{EXPECT['program.func.call @g_kv_offset(']} -> "
        f"{EXPECT['built.func.call @g_kv_offset(']}, vector.extf "
        f"{EXPECT['program.vector.extf']} -> {EXPECT['built.vector.extf']} "
        "(all eight counts asserted)")


def build_lines(program: list[str], program_sha: str,
                donor: list[str] | None = None
                ) -> tuple[list[str], list[str]]:
    """The file-free core: every mutated input goes through this exact path."""
    if program_sha != DEPLOYED_SHA:
        raise BuildError(f"program sha256 {program_sha} is not the deployed "
                         f"{DEPLOYED_SHA} -- refusing to build a variant of a "
                         "program other than the one in production")
    manifest: list[str] = [f"program sha256 {program_sha} (deployed)",
                           f"deployed        {DEPLOYED_SHA}"]

    check_addressers(program, manifest)
    far_start, far_end = kernel_region(program, FAR_HEADER,
                                       "g_ink_attention_flash2_far")
    ts2_start, ts2_end = kernel_region(program, TS2_HEADER,
                                       "g_ink_attention_flash2_ts2")
    if ts2_start <= far_end:
        raise BuildError(f"layout: ts2 (L{ts2_start + 1}) does not follow far "
                         f"(L{far_start + 1}-{far_end + 1})")
    manifest.append(f"far region: L{far_start + 1}-{far_end + 1} "
                    f"({far_end - far_start + 1} lines)")
    manifest.append(f"ts2 region: L{ts2_start + 1}-{ts2_end + 1} "
                    f"({ts2_end - ts2_start + 1} lines)")

    new_far = patch_far(program[far_start:far_end + 1], manifest)
    new_ts2 = patch_ts2(program[ts2_start:ts2_end + 1], manifest)

    if donor is not None:
        ref_far = extract_kernel(donor, FAR_HEADER, "donor far kernel")
        if new_far != ref_far:
            bad = next((n for n, (a, b) in enumerate(zip(new_far, ref_far))
                        if a != b), None)
            raise BuildError(
                "donor check: the built far body is not byte-identical to the "
                f"donor's (first difference at far L{bad + 1}: "
                f"{new_far[bad]!r} vs {ref_far[bad]!r})")
        manifest.append("donor check: the built far kernel body is "
                        "byte-identical to the donor's far kernel "
                        "(apu-far-port-20261205/work/far_ref.llm) -- this "
                        "variant's far IS the donor's kernel, not an "
                        "approximation of it")

    built = (program[:far_start] + new_far + program[far_end + 1:ts2_start]
             + new_ts2 + program[ts2_end + 1:])
    check_residue(program, built, manifest)
    return built, manifest


def build(program_path: Path, donor_path: Path | None
          ) -> tuple[list[str], list[str]]:
    return build_lines(read_lines(program_path), sha256(program_path),
                       read_lines(donor_path) if donor_path else None)


# --------------------------------------------------------------------- selftest
#
# Every case mutates exactly one thing about the input program (or swaps the
# program for a different file) and must be refused with the named reason; the
# unmutated program must build. A mutation the builder fails to notice would
# silently produce a wrong program, so each case protects a real compile.

def _replace_line(text: str, old: str, new: str) -> str:
    lines = text.split("\n")
    hits = [i for i, line in enumerate(lines) if line == old]
    if not hits:
        raise BuildError(f"mutation target {old!r} not present")
    lines[hits[0]] = new
    return "\n".join(lines)


def _replace_at(text: str, anchor: str, offset: int, new: str) -> str:
    """Rewrite the line `offset` lines below `anchor` (unique by anchor)."""
    lines = text.split("\n")
    hits = [i for i, line in enumerate(lines) if line == anchor]
    if not hits:
        raise BuildError(f"mutation anchor {anchor!r} not present")
    i = hits[0] + offset
    if i >= len(lines):
        raise BuildError(f"mutation anchor {anchor!r}: nothing at offset {offset}")
    lines[i] = new
    return "\n".join(lines)


def _replace_under(text: str, header: str, needle: str, new: str) -> str:
    """Rewrite the first `needle` at or after `header` (raises if either is
    absent) -- scopes a mutation to the region it names instead of relying on
    the string being globally unique."""
    lines = text.split("\n")
    hits = [i for i, line in enumerate(lines) if line == header]
    if not hits:
        raise BuildError(f"mutation header {header!r} not present")
    start = hits[0]
    for i in range(start, min(start + 4000, len(lines))):
        if lines[i] == needle:
            lines[i] = new
            return "\n".join(lines)
    raise BuildError(f"mutation needle {needle!r} not found under {header!r}")


def _drop_line(text: str, line: str) -> str:
    lines = text.split("\n")
    hits = [i for i, l in enumerate(lines) if l == line]
    if not hits:
        raise BuildError(f"mutation target {line!r} not present")
    return "\n".join(lines[:hits[0]] + lines[hits[0] + 1:])


def _insert_line(text: str, line: str) -> str:
    lines = text.split("\n")
    hits = [i for i, l in enumerate(lines) if l == line]
    if not hits:
        raise BuildError(f"mutation target {line!r} not present")
    i = hits[0]
    return "\n".join(lines[:i] + [line] + lines[i:])


def _insert_block(text: str, block: list[str]) -> str:
    """Duplicate a whole block (the first occurrence, inserted before itself)."""
    lines = text.split("\n")
    n = len(block)
    hits = [i for i in range(len(lines) - n + 1) if lines[i:i + n] == block]
    if not hits:
        raise BuildError(f"mutation block not found: {block[0]!r}")
    i = hits[0]
    return "\n".join(lines[:i] + block + lines[i:])


MUTATIONS = [
    ("far kernel header renamed",
     lambda t: _replace_line(t, FAR_HEADER, FAR_HEADER.replace(
         '"g_ink_attention_flash2_far"', '"g_ink_attention_flash2_farx"')),
     "g_ink_attention_flash2_far: anchor not found"),
    ("far %pos_bytes is neither 1024 (fp8) nor 2048 (f16)",
     lambda t: _replace_under(t, FAR_HEADER, FAR_CONSTANTS[0][0],
                              "    %pos_bytes = index.constant 3072 : offset"),
     "far constant %pos_bytes = index.constant 1024 : offset: anchor not found"),
    ("far loses one fp8 read block (the prologue read deleted)",
     lambda t: _insert_block(t, FAR_READ_SITES[0][0]),
     "far: expected 12 f8E4M3 lines in the region, found 18"),
    ("far loses one extf line",
     lambda t: _drop_line(t, FAR_READ_SITES[0][0][3]),
     "far: expected 12 f8E4M3 lines in the region, found 11"),
    ("far's %c128_o replaced by something else entirely",
     lambda t: _replace_under(t, FAR_HEADER, FAR_CONSTANTS[4][0],
                              "    %c128_o = index.cast %c0 : index to offset"),
     "far constant %c128_o = index.constant 64 : offset: anchor not found"),
    ("ts2 rdna3 header renamed",
     lambda t: _replace_under(t, TS2_HEADER, TS2_HEADER,
                              TS2_HEADER.replace('"g_ink_attention_flash2_ts2"',
                                                 '"g_ink_attention_flash2_tsx"')),
     "g_ink_attention_flash2_ts2: anchor not found"),
    ("ts2 %pos_bytes is not 1024",
     lambda t: _replace_under(t, TS2_HEADER, TS2_POS_BYTES,
                              "  %pos_bytes = index.constant 1536 : offset"),
     "ts2 %pos_bytes: anchor not found"),
    ("ts2 gains a third @g_kv_offset8 call site",
     lambda t: _insert_line(t, TS2_CALLS[0][0]),
     "ts2: expected 2 @g_kv_offset8 call sites, found 3"),
    ("ts2 read block p1 has a wrong row type (8x64)",
     lambda t: _replace_under(t, TS2_HEADER, TS2_READ_SITES[1][0][0],
                              TS2_READ_SITES[1][0][0].replace("8x128xf8E4M3",
                                                              "8x64xf8E4M3")),
     "ts2 read block"),
    ("ts2 read block p0 loads the wrong width",
     lambda t: _replace_under(t, TS2_HEADER, TS2_READ_SITES[0][0][2],
                              TS2_READ_SITES[0][0][2].replace(
                                  "vector<16xf8E4M3>", "vector<8xf8E4M3>")),
     "ts2 read block"),
    ("the f16 addresser @g_kv_offset is missing",
     lambda t: _replace_line(t, OFF16_DEF, OFF16_DEF.replace("@g_kv_offset(",
                                                             "@g_kv_offsetq(")),
     "program @g_kv_offset (f16 addresser): anchor not found"),
    ("the f16 addresser's %position_bytes is not 2048",
     lambda t: _replace_line(t, OFF16_POS_BYTES, OFFS8_POS_BYTES),
     "addressers: the only intended difference is %position_bytes"),
    ("the f16 addresser's body differs from the fp8 one",
     lambda t: _replace_at(t, OFF16_DEF, 1, "  %c1 = index.constant 2 : index"),
     "addressers:"),
    ("the fp8 addresser @g_kv_offset8 is missing",
     lambda t: _replace_line(t, OFFS8_DEF, OFFS8_DEF.replace("@g_kv_offset8(",
                                                            "@g_kv_offset9(")),
     "program @g_kv_offset8: anchor not found"),
]


def selftest(program_path: Path, donor_path: Path | None) -> int:
    text = program_path.read_text()
    sha = sha256(program_path)
    ok = True
    print(f"[patch_f16_arena] selftest -- {len(MUTATIONS)} mutations of "
          f"{program_path.name} ({sha[:8]}...), each must be refused")
    for label, mutate, want in MUTATIONS:
        try:
            mutated = mutate(text)
        except BuildError as exc:
            ok = False
            print(f"  FAIL  {label}\n          mutation error: {exc}")
            continue
        try:
            build_lines(mutated.split("\n"), sha)
        except BuildError as exc:
            if want in str(exc):
                print(f"  PASS  {label}\n          refused: {exc}")
            else:
                ok = False
                print(f"  FAIL  {label}\n          refused the wrong thing: "
                      f"{exc}\n          expected: {want}")
            continue
        ok = False
        print(f"  FAIL  {label}\n          built without refusing")

    other = WORK.parent.parent / "apu-prefill-gemm-20261203" / "work" / "ours.llm"
    try:
        build_lines(read_lines(other), sha256(other))
        ok = False
        print("  FAIL  a program other than the deployed one built")
    except BuildError as exc:
        if "is not the deployed" in str(exc):
            print(f"  PASS  wrong program (arm A 4632583b...) refused: {exc}")
        else:
            ok = False
            print(f"  FAIL  wrong program refused for the wrong reason: {exc}")

    try:
        build_lines(text.split("\n"), sha,
                    read_lines(donor_path) if donor_path else None)
        print("  PASS  unmutated program builds"
              + ("" if donor_path else " (no --donor given)"))
    except BuildError as exc:
        ok = False
        print(f"  FAIL  unmutated program did not build: {exc}")
    print(f"[patch_f16_arena] selftest {'PASS' if ok else 'FAIL'} "
          f"({len(MUTATIONS) + 2} cases)")
    return 0 if ok else 1


# ------------------------------------------------------------------------ main


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Build the f16-arena variant of the deployed program.")
    p.add_argument("--program", required=True, type=Path,
                   help="the deployed program (arm BF, 854354a3...)")
    p.add_argument("--out", type=Path, default=None,
                   help="where to write the f16-arena variant")
    p.add_argument("--donor", type=Path,
                   default=WORK.parent.parent / "apu-far-port-20261205"
                   / "work" / "far_ref.llm",
                   help="the donor far kernel, for the byte-identity check")
    p.add_argument("--manifest", type=Path, default=WORK / "build_manifest.txt")
    p.add_argument("--diff", type=Path, default=WORK / "diff.txt",
                   help="unified diff base program -> variant (written on build)")
    p.add_argument("--check-only", action="store_true")
    p.add_argument("--selftest", action="store_true")
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    donor = args.donor if args.donor and args.donor.exists() else None
    if args.selftest:
        return selftest(args.program, donor)
    if args.out is None and not args.check_only:
        print("[patch_f16_arena] --out is required unless "
              "--check-only/--selftest", file=sys.stderr)
        return 2
    try:
        lines, manifest = build(args.program, donor)
    except BuildError as exc:
        print(f"[patch_f16_arena] BUILD FAILED: {exc}", file=sys.stderr)
        return 1
    text = "\n".join(lines) + "\n"
    if args.check_only:
        print(f"[patch_f16_arena] anchors OK ({len(manifest)} edits); "
              "--check-only, nothing written")
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
        args.manifest.write_text("\n".join(manifest) + "\n")
        diff = difflib.unified_diff(
            args.program.read_text().split("\n"), text.split("\n"),
            fromfile=args.program.name, tofile=args.out.name, n=0, lineterm="")
        args.diff.parent.mkdir(parents=True, exist_ok=True)
        args.diff.write_text("\n".join(diff))
        print(f"[patch_f16_arena] wrote {args.out} ({len(lines)} lines, "
              f"{len(text.encode())} B, sha256 {sha256(args.out)})")
        print(f"[patch_f16_arena] wrote {args.manifest} and {args.diff}")
    for line in manifest:
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
