#!/usr/bin/env python3
"""patch_arm_f.py -- assemble the arm-F candidate program (the `far` port).

Task: docs/PREFILL-PLAN-20261205.md (commit 6b4a1ea), executed under
tools/c2/apu-far-port-20261205/.

Port pattern taken from tools/c2/apu-prefill-port-20261203/work/patch_arm_d.py
(and from /tmp/patched_ref_far.llm, the reference-only far port kept there).
Arm F keeps arm A's numerics -- D's fp8 relative-bias change is NOT part of it.

    ./work/patch_arm_f.py --ours  ../apu-prefill-gemm-20261203/work/ours.llm \
                           --ref   ../apu-prefill-gemm-20261203/work/ref.llm \
                           --out   work/arm_f.llm

    ./work/patch_arm_f.py --ours ... --ref ... --check-only   # anchors only
    ./work/patch_arm_f.py --ours ... --ref ... --selftest     # refusal battery

Every line of the output is derived from one of the two source programs; the
script never synthesises Loom syntax, it copies blocks and edits documented
constants. Provenance per part of the program:

  1. g_ink_attention_flash2_far (ref.llm:1004-1590) -- copied verbatim with the
     one documented A1 adaptation for our fp8 KV arena. Every arena byte offset
     that derives from the KV element size is halved, because our arena stores
     e4m3 (1 byte/dim) where the donor stored f16 (2 bytes/dim):

         %pos_bytes  2048 -> 1024    one position row
         %page_bytes 32768 -> 16384  16 positions per page
         %c256_o       256 -> 128    one head row (128 dims)
         %c16_o         16 -> 8      one 8-element load slot
         %c128_o       128 -> 64     dim + 64 within a head row

     Those five constants are the entire body of @g_kv_offset8's arithmetic
     (bytes = plane_slot * pos_bytes + head * 128 + dim); the donor hoists the
     page map instead of calling @g_kv_offset8, so the constants are edited in
     place rather than replaced by a call. The four arena reads become
     view<8xf8E4M3> + vector.load -> vector<8xf8E4M3> + vector.extf -> 
     vector<8xf16>, keeping the donor's SSA names, so the f16 LDS staging, the
     fragments and the MMAs downstream are untouched. No f16 relative-bias
     staging and no f16 numerics are imported.

  2. g_ink_far_zero (ref.llm:52672-52691) -- copied verbatim (no KV access).

  3. g_ink_attention_flash2_ts2 -- arm A's body with exactly four edits: the
     donor's launch signature (arm A's args + %far_m/%far_l/%far_end), the
     donor's far-end read + `%key_low = ... %far_pos`, the donor's far-merge
     prologue (which for far_end == 0 yields arm A's own %sink_raw/%one_init/
     %init values bit-identically), and loop-header initialisers taken from the
     prologue. Nothing else in ts2 changes.

  4. Driver: the donor's %far_m/%far_l/%far_end allocas in both command bodies,
     `kernel.launch @g_ink_far_zero` + `kernel.launch @g_ink_attention_flash2_far`
     in front of all 16 ts2 launch sites (8 global slots x 2 loop passes), and
     the three extra arguments on the ts2 template decl / both template defs /
     both template kernel.launch lines / all 16 template.apply sites, so that
     template.decl and every template.def stay in agreement (STRUCTURE/013).

Fail-closed: every anchor is asserted to exist and to be unique in its scope;
if any anchor is missing or ambiguous the build writes nothing and exits 1.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

WORK = Path(__file__).resolve().parent
TS2_SLOT_COUNT = 16          # 8 global slots x 2 loop passes

# --------------------------------------------------------------------- anchors

OURS_TS2_RDNA3_HEADER = (
    "kernel.def target(@rdna3) export(\"g_ink_attention_flash2_ts2\") "
    "@g_ink_attention_flash2_ts2(%tokens: index) {"
)
OURS_TS2_RDNA4_HEADER = (
    "kernel.def target(@rdna4) export(\"g_ink_attention_flash2_ts2_rdna4\") "
    "@g_ink_attention_flash2_ts2_rdna4(%tokens: index) {"
)
REF_TS2_HEADER = (
    "kernel.def export(\"g_ink_attention_flash2_ts2\") "
    "@g_ink_attention_flash2_ts2(%tokens: index) {"
)
REF_FAR_HEADER = (
    "kernel.def export(\"g_ink_attention_flash2_far\") "
    "@g_ink_attention_flash2_far(%tokens: index) {"
)
REF_FAR_ZERO_HEADER = (
    "kernel.def export(\"g_ink_far_zero\") @g_ink_far_zero(%tokens: index) {"
)

# arm A's ts2 launch signature == the donor's minus the three far buffers
TS2_LAUNCH_NOFAR = (
    "} launch(%tokens_arg: index, %layer_arg: index, %sliding: i32, "
    "%context_arg: index, %pool_arg: index, %q: buffer, %r: buffer, "
    "%rel_bias: buffer, %sinks: buffer, %gate: buffer, %info: buffer, "
    "%tiles: buffer, %origins: buffer, %arena: buffer, %out: buffer) {"
)
# the donor's ts2 launch signature
TS2_LAUNCH_FAR = TS2_LAUNCH_NOFAR[:-len(") {")
                                 ] + ", %far_m: buffer, %far_l: buffer, " \
                                  "%far_end: buffer) {"

OURS_IS_SLIDING = "  %is_sliding = scalar.cmpi ne, %sliding, %c0_i32 : i32"
OURS_KEY_LOW = "  %key_low = scf.select %use_window, %window_start, %c0 : index"
REF_KEY_LOW = "  %key_low = scf.select %use_window, %window_start, %far_pos : index"
REF_ZERO_F = "  %zero_f = scalar.constant 0.0 : f32"
REF_ONE_INIT = "  %one_init = scalar.constant 1.0 : f32"
REF_SINKS_VIEW = ("  %sinks_view = buffer.view %sinks[%origin] : buffer "
                  "-> view<[%tokens]x24xf32>")
REF_SINK_RAW0 = ("  %sink_raw0 = view.load %sinks_view[%q_token, %head] "
                 ": view<[%tokens]x24xf32> -> f32")
REF_SINK_RAW = "  %sink_raw = scalar.addf %sink_raw0, %zero_f : f32"
REF_ZERO8 = "  %zero8 = vector.splatf 0.0 : vector<8xf32>"
REF_INIT = "  %init = vector.fragment<init> %zero8 shape [%c16, %c16] : vector<8xf32>"
REF_L_INIT = "  %l_init = scalar.addf %l_init_tot, %zero_f : f32"
REF_FAR_END_V = ("  %far_end_v = buffer.view %far_end[%origin] : buffer "
                 "-> view<[%tokens]xi32>")
REF_HAS_FAR_INIT = "  %has_far_init = index.cmp ugt, %far_pos, %c0 : index"

# arm A's own sink/accumulator block (7 lines) -- provenance of arm A numerics
OURS_PROLOGUE = [
    REF_ZERO_F,
    REF_ONE_INIT,
    REF_SINKS_VIEW,
    "  %sink_raw = view.load %sinks_view[%q_token, %head] : view<[%tokens]x24xf32> -> f32",
    "  %m_init = scalar.addf %sink_raw, %zero_f : f32",
    REF_ZERO8,
    REF_INIT,
]

# names the donor prologue newly defines in ts2 scope; none may already exist
# in arm A's body (asserted before writing anything).
DONOR_PROLOGUE_NEW_NAMES = [
    "%sink_raw0", "%fm_view", "%fl_view", "%cqd_i", "%out_in_layout",
    "%out_in_fa", "%cdim_i", "%head_col_i", "%out_in_f", "%four_i",
    "%out_in_off", "%out_in_view", "%l_init_tot", "%l_init",
    "%ai0", "%ai1", "%ai2", "%ai3", "%ai4", "%ai5", "%ai6", "%ai7",
    "%fm_v0", "%fm_v", "%fl_v", "%mi_v", "%df_v", "%af_v", "%ds_v", "%bs_v",
    "%lf_sc", "%li_v", "%af_v8",
    "%of_in0", "%of_in1", "%of_in2", "%of_in3", "%of_in4", "%of_in5",
    "%of_in6", "%of_in7",
    "%o_in0", "%o_in1", "%o_in2", "%o_in3", "%o_in4", "%o_in5", "%o_in6",
    "%o_in7",
]

# A1: the f16 -> fp8 arena constant edits (exact source line -> replacement)
FAR_A1_CONSTANTS = [
    ("    %pos_bytes = index.constant 2048 : offset",
     "    %pos_bytes = index.constant 1024 : offset"),
    ("    %page_bytes = index.constant 32768 : offset",
     "    %page_bytes = index.constant 16384 : offset"),
    ("    %c256_o = index.constant 256 : offset",
     "    %c256_o = index.constant 128 : offset"),
    ("    %c16_o = index.constant 16 : offset",
     "    %c16_o = index.constant 8 : offset"),
    ("    %c128_o = index.constant 128 : offset",
     "    %c128_o = index.constant 64 : offset"),
]

# A1: the two arena read blocks. The donor groups them as
#   <view of slot 0><view of slot 1><load of slot 0><load of slot 1>
# so each 4-line block becomes 6 lines: two fp8 views, two fp8 loads and the
# two vector.extf ops that hand back the donor's original f16 SSA names.
FAR_A1_READ_SITES = [
    (["    %lv0_pro = buffer.view %arena[%la0_pro] : buffer -> view<8xf16>",
      "    %lv1_pro = buffer.view %arena[%la1_pro] : buffer -> view<8xf16>",
      "    %pr0 = vector.load %lv0_pro[%c0] : view<8xf16> -> vector<8xf16>",
      "    %pr1 = vector.load %lv1_pro[%c0] : view<8xf16> -> vector<8xf16>"],
     ["    %lv0_pro = buffer.view %arena[%la0_pro] : buffer -> view<8xf8E4M3>",
      "    %lv1_pro = buffer.view %arena[%la1_pro] : buffer -> view<8xf8E4M3>",
      "    %pr0_8 = vector.load %lv0_pro[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>",
      "    %pr0 = vector.extf %pr0_8 : vector<8xf8E4M3> to vector<8xf16>",
      "    %pr1_8 = vector.load %lv1_pro[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>",
      "    %pr1 = vector.extf %pr1_8 : vector<8xf8E4M3> to vector<8xf16>"]),
    (["      %lv0_nxt = buffer.view %arena[%la0_nxt] : buffer -> view<8xf16>",
      "      %lv1_nxt = buffer.view %arena[%la1_nxt] : buffer -> view<8xf16>",
      "      %nr0 = vector.load %lv0_nxt[%c0] : view<8xf16> -> vector<8xf16>",
      "      %nr1 = vector.load %lv1_nxt[%c0] : view<8xf16> -> vector<8xf16>"],
     ["      %lv0_nxt = buffer.view %arena[%la0_nxt] : buffer -> view<8xf8E4M3>",
      "      %lv1_nxt = buffer.view %arena[%la1_nxt] : buffer -> view<8xf8E4M3>",
      "      %nr0_8 = vector.load %lv0_nxt[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>",
      "      %nr0 = vector.extf %nr0_8 : vector<8xf8E4M3> to vector<8xf16>",
      "      %nr1_8 = vector.load %lv1_nxt[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>",
      "      %nr1 = vector.extf %nr1_8 : vector<8xf8E4M3> to vector<8xf16>"]),
]

# driver: the ts2 template plumbing
TS2_TMPL_DECL = "template.decl @sel_f2_1_g_ink_attention_flash2_ts2("
TS2_TMPL_DEF_RDNA3 = ("template.def<@sel_f2_1_g_ink_attention_flash2_ts2> "
                      "target(@rdna3) @sel_f2_1_g_ink_attention_flash2_ts2_rdna3(")
TS2_TMPL_DEF_RDNA4 = ("template.def<@sel_f2_1_g_ink_attention_flash2_ts2> "
                      "target(@rdna4) @sel_f2_1_g_ink_attention_flash2_ts2_rdna4(")
TS2_TMPL_LAUNCH_RDNA3 = "  kernel.launch @g_ink_attention_flash2_ts2[%g0]("
TS2_TMPL_LAUNCH_RDNA4 = "  kernel.launch @g_ink_attention_flash2_ts2_rdna4[%g0]("
TS2_TMPL_LAUNCH_ARGS = ", ".join(f"%a{n}" for n in range(15))
TS2_TMPL_LAUNCH_TYPES = ("index, index, i32, index, index, buffer, buffer, "
                         "view<65536xi8>, buffer, buffer, buffer, buffer, "
                         "buffer, buffer, buffer")
TS2_APPLY_RE = re.compile(
    r"^(?P<indent> *)template\.apply<@sel_f2_1_g_ink_attention_flash2_ts2>"
    r"\((?P<args>[^)]*)\) : \((?P<types>[^)]*)\)$"
)
TS2_APPLY_TYPES = ("(index, index, index, i32, index, index, buffer, buffer, "
                   "view<65536xi8>, buffer, buffer, buffer, buffer, buffer, "
                   "buffer, buffer)")
TS2_APPLY_NEW_TYPES = TS2_APPLY_TYPES[:-1] + ", buffer, buffer, buffer)"

FB_ML_ALLOCA = "  %fb_ml = buffer.alloca<global> align(256) %fb_ml_size : buffer"
FB_ML_SITES = 2                      # @llm_advance + @llm_verify
FAR_ALLOCAS = [
    "  %far_ml_bytes = index.constant 96 : offset",
    "  %far_ml_size = index.scale %t, %far_ml_bytes : index, offset -> offset",
    "  %far_m = buffer.alloca<global> align(256) %far_ml_size : buffer",
    "  %far_l = buffer.alloca<global> align(256) %far_ml_size : buffer",
    "  %far_end = buffer.alloca<global> align(256) %list_size : buffer",
]

# --------------------------------------------------------------------- helpers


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


def find_one_starting(lines: list[str], prefix: str, what: str,
                      start: int = 0) -> int:
    hits = [i for i in range(start, len(lines)) if lines[i].startswith(prefix)]
    if not hits:
        raise BuildError(f"{what}: prefix not found after line {start + 1}: "
                         f"{prefix!r}")
    if len(hits) > 1:
        raise BuildError(
            f"{what}: prefix is ambiguous ({len(hits)} hits at lines "
            f"{[h + 1 for h in hits[:6]]}): {prefix!r}"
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


def kernel_region(lines: list[str], header: str, what: str) -> tuple[int, int]:
    """(first, last) line index of a kernel definition: header .. closing '}'."""
    start = find_one(lines, header, what)
    end = start
    while end < len(lines) and lines[end] != "}":
        end += 1
    if end >= len(lines):
        raise BuildError(f"{what}: no closing '}}' after line {start + 1}")
    return start, end


def extract_kernel(lines: list[str], header: str, what: str) -> list[str]:
    start, end = kernel_region(lines, header, what)
    return lines[start:end + 1]


# -------------------------------------------------------------------- ts2 body


def ref_ts2_region(ref: list[str]) -> list[str]:
    return extract_kernel(ref, REF_TS2_HEADER, "ref g_ink_attention_flash2_ts2")


def donor_prologue(ref_ts2: list[str]) -> list[str]:
    """The donor's %zero_f .. %l_init far-merge prologue, verbatim."""
    start = find_one(ref_ts2, REF_ZERO_F, "ref ts2 %zero_f")
    end = find_one(ref_ts2, REF_L_INIT, "ref ts2 %l_init")
    if end <= start:
        raise BuildError("ref ts2 prologue: %l_init precedes %zero_f")
    block = ref_ts2[start:end + 1]
    for needle in (REF_ONE_INIT, REF_SINKS_VIEW, REF_SINK_RAW0, REF_SINK_RAW,
                   REF_ZERO8, REF_INIT,
                   "  %fm_view = buffer.view %far_m[%origin] : buffer "
                   "-> view<[%tokens]x24xf32>",
                   "  %fl_view = buffer.view %far_l[%origin] : buffer "
                   "-> view<[%tokens]x24xf32>",
                   "  %out_in_view = buffer.view %out[%out_in_off] : buffer "
                   "-> view<128x16xf32, %out_in_layout>"):
        if needle not in block:
            raise BuildError(f"ref ts2 prologue: missing {needle!r}")
    return block


def donor_far_end_read(ref_ts2: list[str]) -> list[str]:
    """The donor's %far_end_v .. %has_far_init lines (6), verbatim."""
    start = find_one(ref_ts2, REF_FAR_END_V, "ref ts2 %far_end_v")
    block = ref_ts2[start:start + 6]
    if len(block) < 6:
        raise BuildError("ref ts2 far read: truncated")
    if block[1] != "  %fe32_r = view.load %far_end_v[%anchor] : view<[%tokens]xi32> -> i32":
        raise BuildError(f"ref ts2 far read: unexpected 2nd line {block[1]!r}")
    if block[5] != REF_HAS_FAR_INIT:
        raise BuildError(f"ref ts2 far read: unexpected 6th line {block[5]!r}")
    return block


def patch_ts2(ours_body: list[str], ref: list[str],
              manifest: list[str]) -> list[str]:
    """arm A's ts2 body + the donor's far plumbing -> arm F's ts2 body."""
    ref_ts2 = ref_ts2_region(ref)
    body = list(ours_body)

    # 1. the donor's launch signature (arm A's args + the three far buffers)
    if TS2_LAUNCH_FAR in body:
        raise BuildError("arm A ts2 already carries the far launch signature")
    i = find_one(body, TS2_LAUNCH_NOFAR, "arm A ts2 launch line")
    body[i] = TS2_LAUNCH_FAR
    manifest.append(f"ts2 L{i + 1}: launch signature += "
                    "%far_m/%far_l/%far_end (the donor's signature)")

    # 2. the donor's far-end read, then key_low = far_end
    i = find_one(body, OURS_IS_SLIDING, "arm A %is_sliding")
    body[i + 1:i + 1] = donor_far_end_read(ref_ts2)
    manifest.append(f"ts2 L{i + 2}: inserted the donor's "
                    "%far_end_v..%has_far_init read (6 lines)")
    i = find_one(body, OURS_KEY_LOW, "arm A %key_low")
    body[i] = REF_KEY_LOW
    manifest.append(f"ts2 L{i + 1}: %key_low -> "
                    "scf.select %use_window, %window_start, %far_pos")

    # 3. the donor's far-merge prologue replaces arm A's sink/init block
    for name in DONOR_PROLOGUE_NEW_NAMES:
        if any(ln.startswith(f"  {name} =") or ln.startswith(f"    {name} =")
               for ln in body):
            raise BuildError(f"arm F ts2: {name} is already defined in arm A")
    start = find_block(body, OURS_PROLOGUE, "arm A sink/init block")
    prologue = donor_prologue(ref_ts2)
    body[start:start + len(OURS_PROLOGUE)] = prologue
    manifest.append(f"ts2 L{start + 1}: arm A's 7-line sink/init block -> the "
                    f"donor's {len(prologue)}-line far-merge prologue "
                    "(%m_init/%l_init/%ai0..%ai7)")

    # 4. the loop header takes its initialisers from the prologue
    hits = [j for j, ln in enumerate(body)
            if "scf.for %kt = [%c0 to %key_tiles step %c1]" in ln
            and ln.strip().startswith("%m_final, %l_final,")]
    if len(hits) != 1:
        raise BuildError(f"arm A loop header: expected exactly 1 scf.for %kt "
                         f"header, found {len(hits)}")
    j = hits[0]
    old = body[j]
    new = old.replace("(%m = %m_init : f32, %l = %one_init : f32, ",
                      "(%m = %m_init : f32, %l = %l_init : f32, ")
    for n in range(8):
        new = new.replace(f"%a{n} = %init : vector<8xf32>",
                          f"%a{n} = %ai{n} : vector<8xf32>")
    if new == old:
        raise BuildError(f"arm A loop header L{j + 1}: nothing to replace")
    if "%l = %one_init" in new or "%a0 = %init" in new or "%a7 = %init" in new:
        raise BuildError(f"arm A loop header L{j + 1}: incomplete rewrite")
    body[j] = new
    manifest.append(f"ts2 L{j + 1}: loop header initialisers %l -> %l_init, "
                    "%a0..%a7 -> %ai0..%ai7")
    return body


# -------------------------------------------------------------------- far body


def port_far(ref: list[str], manifest: list[str]) -> list[str]:
    """The donor's far kernel with the A1 f16 -> fp8 arena adaptation."""
    far = extract_kernel(ref, REF_FAR_HEADER, "ref g_ink_attention_flash2_far")

    for old, new in FAR_A1_CONSTANTS:
        i = find_one(far, old, f"far A1 constant {old.strip()}")
        far[i] = new
        manifest.append(f"far L{i + 1}: {old.strip()} -> {new.strip()}")

    for block, replacement in FAR_A1_READ_SITES:
        i = find_block(far, block, f"far A1 read block {block[0].strip()}")
        far[i:i + len(block)] = replacement
        manifest.append(
            f"far L{i + 1}: "
            + ", ".join(name.strip().split(" = ")[0] for name in block)
            + " (f16) -> "
            + ", ".join(name.strip().split(" = ")[0] for name in replacement)
            + " (fp8 arena + vector.extf, A1)")

    leftovers = [n + 1 for n, ln in enumerate(far) if "view<8xf16>" in ln]
    if leftovers:
        raise BuildError(f"far: unconverted f16 arena views remain at {leftovers}")
    for name in ("%pr0_8", "%pr1_8", "%nr0_8", "%nr1_8"):
        if sum(1 for ln in far if ln.strip().startswith(f"{name} =")) != 1:
            raise BuildError(f"far: {name} must be defined exactly once")
    return far


# --------------------------------------------------------------------- driver


def template_edits(lines: list[str], manifest: list[str]) -> dict[int, str]:
    """The three ts2 template signature lines + the two kernel.launch lines."""
    edits: dict[int, str] = {}
    for header, label in ((TS2_TMPL_DECL, "template.decl"),
                          (TS2_TMPL_DEF_RDNA3, "template.def target(@rdna3)"),
                          (TS2_TMPL_DEF_RDNA4, "template.def target(@rdna4)")):
        i = find_one_starting(lines, header, f"ts2 {label}")
        line = lines[i]
        match = re.fullmatch(r"(?P<head>.*)\((?P<args>[^)]*)\)(?P<tail> \{)?",
                             line)
        if not match:
            raise BuildError(f"ts2 {label}: unparsable signature {line!r}")
        if not match.group("args").endswith("%a14: buffer"):
            raise BuildError(f"ts2 {label}: unexpected arg list "
                             f"{match.group('args')[-40:]!r}")
        open_close = " {" if line.endswith(" {") else ""
        edits[i] = (f"{match.group('head')}({match.group('args')}, "
                    f"%a15: buffer, %a16: buffer, %a17: buffer){open_close}")
        manifest.append(f"driver L{i + 1}: ts2 {label} args += "
                        "%a15/%a16/%a17")

    for prefix, label in ((TS2_TMPL_LAUNCH_RDNA3, "target(@rdna3)"),
                          (TS2_TMPL_LAUNCH_RDNA4, "target(@rdna4)")):
        i = find_one_starting(lines, prefix, f"ts2 kernel.launch {label}")
        match = re.fullmatch(
            r"(  kernel\.launch @[\w]+\[%(?:g0|t)\])\((.*?)\) : \[(\w+)\]\((.*)\)",
            lines[i])
        if not match:
            raise BuildError(f"ts2 kernel.launch {label}: unparsable "
                             f"{lines[i]!r}")
        head, args, grid_type, types = match.groups()
        if args != TS2_TMPL_LAUNCH_ARGS or types != TS2_TMPL_LAUNCH_TYPES:
            raise BuildError(f"ts2 kernel.launch {label}: unexpected "
                             f"args/types {args!r} {types!r}")
        edits[i] = (f"{head}({args}, %a15, %a16, %a17) : [{grid_type}]"
                    f"({types}, buffer, buffer, buffer)")
        manifest.append(f"driver L{i + 1}: ts2 kernel.launch {label} += "
                        "%a15/%a16/%a17 (+3 buffer ABI types)")
    return edits


def rdna4_ts2_launch_edit(lines: list[str], after: int,
                          manifest: list[str]) -> dict[int, str]:
    """The rdna4 twin of ts2 shares template.decl, so it takes the same args."""
    header = find_one_starting(lines, OURS_TS2_RDNA4_HEADER,
                               "ours g_ink_attention_flash2_ts2_rdna4",
                               start=after)
    end = len(lines)
    for j in range(header + 1, len(lines)):
        if lines[j].startswith("kernel.def ") or lines[j].startswith("template.def"):
            end = j
            break
    hits = [i for i in range(header, end) if lines[i] == TS2_LAUNCH_NOFAR]
    if len(hits) != 1:
        raise BuildError(f"rdna4 ts2 launch line: expected 1 occurrence in "
                         f"lines {header + 1}-{end}, found {len(hits)}")
    manifest.append(f"driver L{hits[0] + 1}: ts2 rdna4 signature += "
                    "%far_m/%far_l/%far_end (shared template.decl arity)")
    return {hits[0]: TS2_LAUNCH_FAR}


def apply_site_edits(lines: list[str], manifest: list[str]
                     ) -> tuple[dict[int, str], dict[int, list[str]]]:
    """Extend every ts2 template.apply, and queue the far launches before it.

    The far kernel's arguments are read off the ts2 site itself, so each far
    launch provably addresses the same q / info / tiles / origins / arena / out
    that the ts2 launch of that slot uses.
    """
    replaces: dict[int, str] = {}
    inserts: dict[int, list[str]] = {}
    count = 0
    for i, line in enumerate(lines):
        match = TS2_APPLY_RE.match(line)
        if not match:
            continue
        count += 1
        indent, args, types = match.group("indent"), match.group("args"), \
            match.group("types")
        if f"({types})" != TS2_APPLY_TYPES:
            raise BuildError(f"ts2 apply L{i + 1}: unexpected types "
                             f"{types!r}")
        arg_list = [a.strip() for a in args.split(", ")]
        if len(arg_list) != 16 or arg_list[-1] != "%att" or arg_list[-2] != "%arena":
            raise BuildError(f"ts2 apply L{i + 1}: unexpected args {args!r}")
        (grid, _tokens, layer, _sliding, context, pool, q, _r, _rbias,
         _sink, _gate, info, tiles, origins, arena, out) = arg_list
        replaces[i] = (f"{indent}template.apply"
                       f"<@sel_f2_1_g_ink_attention_flash2_ts2>"
                       f"({args}, %far_m, %far_l, %far_end) : "
                       f"{TS2_APPLY_NEW_TYPES}")
        inserts[i] = [
            f"{indent}kernel.launch @g_ink_far_zero[%t]({grid}, %far_end) : "
            "[index](index, buffer)",
            f"{indent}kernel.launch @g_ink_attention_flash2_far[%t]"
            f"({grid}, {layer}, {context}, {pool}, {q}, {info}, {tiles}, "
            f"{origins}, {arena}, {out}, %far_m, %far_l, %far_end) : [index]"
            "(index, index, index, index, buffer, buffer, buffer, buffer, "
            "buffer, buffer, buffer, buffer, buffer)",
        ]
    if count != TS2_SLOT_COUNT:
        raise BuildError(f"ts2 apply sites: expected {TS2_SLOT_COUNT}, "
                         f"found {count}")
    manifest.append(f"driver: {count} ts2 apply sites "
                    f"({TS2_SLOT_COUNT // 2} global slots x 2 loop passes) -- "
                    "each gains the (far_zero, far) launches and the three far "
                    "arguments")
    return replaces, inserts


def alloca_edits(lines: list[str], manifest: list[str]) -> dict[int, list[str]]:
    """The donor's far allocas after every %fb_ml alloca (one per command)."""
    hits = find_all(lines, FB_ML_ALLOCA)
    if len(hits) != FB_ML_SITES:
        raise BuildError(f"driver: expected {FB_ML_SITES} %fb_ml allocas "
                         f"(one per command), found {len(hits)}")
    manifest.append(f"driver L{[h + 1 for h in hits]}: inserted "
                    "%far_ml_bytes/%far_ml_size/%far_m/%far_l/%far_end "
                    f"({len(FAR_ALLOCAS)} lines x {FB_ML_SITES} commands)")
    return {h: FAR_ALLOCAS for h in hits}


# ----------------------------------------------------------------------- main


def build_lines(ours: list[str], ref: list[str], ours_sha: str = "",
                ref_sha: str = "") -> tuple[list[str], list[str]]:
    """Assemble arm F from the two programs' lines (the file-free core).

    Kept separate from `build()` so `--selftest` can feed mutated sources
    through the exact code path a real build uses.
    """
    manifest: list[str] = [
        f"ours sha256 {ours_sha}",
        f"ref  sha256 {ref_sha}",
    ]

    ts2_start, ts2_end = kernel_region(ours, OURS_TS2_RDNA3_HEADER,
                                       "ours g_ink_attention_flash2_ts2")
    manifest.insert(2, f"ts2 definition: ours.llm lines "
                      f"{ts2_start + 1}-{ts2_end + 1}")

    # 1. ts2 (arm A body + the donor's far plumbing)
    new_ts2 = patch_ts2(ours[ts2_start:ts2_end + 1], ref, manifest)
    # 2. the ported kernels, inserted ahead of the ts2 definition
    far_kernel = port_far(ref, manifest)
    far_zero_kernel = extract_kernel(ref, REF_FAR_ZERO_HEADER,
                                     "ref g_ink_far_zero")
    manifest.insert(2, f"far + far_zero: {len(far_kernel) + len(far_zero_kernel)} "
                       "lines inserted at "
                       f"line {ts2_start + 1} (ahead of the ts2 definition)")
    lines = (ours[:ts2_start] + far_kernel + [""] + far_zero_kernel + [""]
             + new_ts2 + ours[ts2_end + 1:])

    # 3. driver plumbing
    replaces: dict[int, str] = {}
    replaces.update(template_edits(lines, manifest))
    replaces.update(rdna4_ts2_launch_edit(lines, ts2_start + len(far_kernel) +
                                          len(far_zero_kernel) + 2, manifest))
    apply_replaces, apply_inserts = apply_site_edits(lines, manifest)
    replaces.update(apply_replaces)
    inserts = alloca_edits(lines, manifest)
    inserts.update(apply_inserts)

    out: list[str] = []
    for i, line in enumerate(lines):
        if i in inserts:
            out.extend(inserts[i])
        out.append(replaces.get(i, line))
    return out, manifest


def build(ours_path: Path, ref_path: Path) -> tuple[list[str], list[str]]:
    return build_lines(read_lines(ours_path), read_lines(ref_path),
                       sha256(ours_path), sha256(ref_path))


# --------------------------------------------------------------- selftest
#
# The plan requires the generator to "refuse on any site that is not where it
# expects, and demonstrate a refusal". Each case below mutates exactly one
# thing about the inputs and asserts the build fails with the expected reason;
# the last case is the unmutated pair, which must succeed. A mutation that the
# builder does not notice would silently produce a wrong program, so every case
# here is a test of a check that protects a real compile.

def _drop_line(text: str, needle: str, times: int = 1) -> str:
    """Delete the first `times` lines equal to `needle` (raise if not there)."""
    lines = text.split("\n")
    hits = [i for i, line in enumerate(lines) if line == needle]
    if len(hits) < times:
        raise BuildError(f"mutation target {needle!r} appears {len(hits)}x, "
                         f"wanted {times}")
    drop = set(sorted(hits)[:times])
    return "\n".join(line for i, line in enumerate(lines) if i not in drop)


def _replace_line(text: str, old: str, new: str, times: int = 1) -> str:
    """Rewrite the first `times` lines equal to `old` (raise if not there)."""
    lines = text.split("\n")
    hits = [i for i, line in enumerate(lines) if line == old]
    if len(hits) < times:
        raise BuildError(f"mutation target {old!r} appears {len(hits)}x, "
                         f"wanted {times}")
    for i in sorted(hits)[:times]:
        lines[i] = new
    return "\n".join(lines)


def _first_line_starting(text: str, prefix: str) -> int:
    hits = [i for i, line in enumerate(text.split("\n"))
            if line.startswith(prefix)]
    if not hits:
        raise BuildError(f"mutation target not found: {prefix!r}")
    return hits[0]


def _drop_line_starting(text: str, prefix: str) -> str:
    """Delete the first line starting with `prefix` (raise if there is none)."""
    lines = text.split("\n")
    i = _first_line_starting(text, prefix)
    return "\n".join(lines[:i] + lines[i + 1:])


def _repl_line_starting(text: str, prefix: str, new: str) -> str:
    """Rewrite the first line starting with `prefix` (raise if there is none)."""
    lines = text.split("\n")
    i = _first_line_starting(text, prefix)
    lines[i] = new
    return "\n".join(lines)


def _first_apply(text: str) -> str:
    """The first ts2 template.apply line (its text is generated per slot)."""
    for line in text.split("\n"):
        if TS2_APPLY_RE.match(line):
            return line
    raise BuildError("no ts2 template.apply line in the source")


def first_apply(ours_path: Path) -> str:
    return _first_apply(ours_path.read_text())


# (label, mutator(ours, ref) -> (ours, ref), expected error substring)
SELFTESTS = [
    ("ours: the rdna3 ts2 kernel header is renamed",
     lambda o, r: (_replace_line(o, OURS_TS2_RDNA3_HEADER,
                                 OURS_TS2_RDNA3_HEADER.replace(
                                     '"g_ink_attention_flash2_ts2"',
                                     '"g_ink_attention_flash2_tsx"')), r),
     "ours g_ink_attention_flash2_ts2: anchor not found"),
    ("ours: one of the 16 ts2 apply sites is missing",
     lambda o, r: (_drop_line(o, _first_apply(o)), r),
     "ts2 apply sites: expected 16, found 15"),
    ("ours: one ts2 apply site has the wrong argument types",
     lambda o, r: (_replace_line(o, _first_apply(o),
                                 _first_apply(o).replace(
                                     TS2_APPLY_TYPES,
                                     TS2_APPLY_TYPES[:-1] + ", buffer)")), r),
     "unexpected types"),
    ("ours: the rdna4 ts2 template.def is missing",
     lambda o, r: (_drop_line_starting(o, TS2_TMPL_DEF_RDNA4), r),
     "ts2 template.def target(@rdna4): prefix not found"),
    ("ours: one %fb_ml alloca is missing (a command loses its scratch)",
     lambda o, r: (_drop_line(o, FB_ML_ALLOCA), r),
     "driver: expected 2 %fb_ml allocas (one per command), found 1"),
    ("ours: the ts2 rdna4 launch line loses its %a14 argument",
     lambda o, r: (_repl_line_starting(
         o, TS2_TMPL_LAUNCH_RDNA4,
         TS2_TMPL_LAUNCH_RDNA4 + TS2_TMPL_LAUNCH_ARGS.replace(", %a14", "")
         + ") : [index](" + TS2_TMPL_LAUNCH_TYPES + ")"), r),
     "ts2 kernel.launch target(@rdna4): unexpected args/types"),
    ("ref: the far kernel header is renamed",
     lambda o, r: (o, _replace_line(r, REF_FAR_HEADER,
                                    REF_FAR_HEADER.replace(
                                        '"g_ink_attention_flash2_far"',
                                        '"g_ink_attention_flash2_farx"'))),
     "ref g_ink_attention_flash2_far: anchor not found"),
    ("ref: the far_zero kernel is missing",
     lambda o, r: (o, _drop_line(r, REF_FAR_ZERO_HEADER)),
     "ref g_ink_far_zero: anchor not found"),
    ("ref: far's %pos_bytes is neither 2048 (donor) nor 1024 (ours)",
     lambda o, r: (o, _replace_line(r, FAR_A1_CONSTANTS[0][0],
                                    "    %pos_bytes = index.constant 3072 : offset")),
     "far A1 constant %pos_bytes = index.constant 2048 : offset: anchor not found"),
    ("inputs swapped: ours.llm fed as the donor",
     lambda o, r: (r, o),
     "ours g_ink_attention_flash2_ts2: anchor not found"),
]


def selftest(ours_path: Path, ref_path: Path) -> int:
    """Run the refusal battery. Exit 0 only if every case behaves."""
    ours = ours_path.read_text()
    ref = ref_path.read_text()
    ok = True
    print(f"[patch_arm_f] selftest -- {len(SELFTESTS)} mutations of the "
          "inputs, each must be refused")
    for label, mutate, want in SELFTESTS:
        try:
            mutated_ours, mutated_ref = mutate(ours, ref)
        except BuildError as exc:      # the mutation itself could not be applied
            ok = False
            print(f"  FAIL  {label}\n          mutation error: {exc}")
            continue
        try:
            build_lines(mutated_ours.split("\n"), mutated_ref.split("\n"),
                        "mutated", "mutated")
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

    try:
        lines, _ = build_lines(ours.split("\n"), ref.split("\n"),
                               sha256(ours_path), sha256(ref_path))
        print(f"  PASS  unmutated pair builds ({len(lines)} lines)")
    except BuildError as exc:
        ok = False
        print(f"  FAIL  unmutated pair did not build: {exc}")
    print(f"[patch_arm_f] selftest {'PASS' if ok else 'FAIL'} "
          f"({len(SELFTESTS) + 1} cases)")
    return 0 if ok else 1


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Assemble the arm-F candidate program (the far port).")
    parser.add_argument("--ours", required=True, type=Path,
                        help="our deployed program (arm A)")
    parser.add_argument("--ref", required=True, type=Path,
                        help="the reference program (the donor)")
    parser.add_argument("--out", type=Path, default=None,
                        help="where to write the arm-F candidate "
                             "(required unless --check-only/--selftest)")
    parser.add_argument("--manifest", type=Path, default=WORK / "build_manifest.txt",
                        help="where to write the per-edit manifest")
    parser.add_argument("--check-only", action="store_true",
                        help="validate every anchor without writing the output")
    parser.add_argument("--selftest", action="store_true",
                        help="run the mutation/refusal battery and exit")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.selftest:
        return selftest(args.ours, args.ref)
    if args.out is None:
        print("[patch_arm_f] --out is required unless --check-only/--selftest",
              file=sys.stderr)
        return 2
    try:
        lines, manifest = build(args.ours, args.ref)
    except BuildError as exc:
        print(f"[patch_arm_f] BUILD FAILED: {exc}", file=sys.stderr)
        return 1

    text = "\n".join(lines) + "\n"
    if args.check_only:
        print(f"[patch_arm_f] anchors OK ({len(manifest)} edits); "
              "--check-only, nothing written")
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
        args.manifest.write_text("\n".join(manifest) + "\n")
        print(f"[patch_arm_f] wrote {args.out} ({len(lines)} lines, "
              f"sha256 {sha256(args.out)})")
    for line in manifest:
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
