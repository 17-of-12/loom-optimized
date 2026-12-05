#!/usr/bin/env python3
"""gen_split128.py — fail-closed generator for the MoE gu split-128 patch.

Adds to ours.llm (Inkling-attnv2-pool64, sha256 4632583b...):

  1. @g_moe_bucket_pair128      — clone of @g_moe_bucket plus 128-row pairing
                                  metadata. Keeps the legacy expert-major 64-tile
                                  rowmap/tile_info/pos EXACTLY as g_moe_bucket
                                  writes them (so g_row_scale_f16_tiles, dn and
                                  combine_sorted_lv are untouched) and adds:
                                    tile_info128[p] = (expert, rows, row_off, 0)
                                      for each 128-row pair of adjacent legacy
                                      64-tiles of the same expert,
                                    cnt128[0]       = total 128-tile count,
                                    tile_info64s[q] = (expert, rows, row_off, 0)
                                      for each unpaired (odd-last) legacy tile,
                                    cnt64[0]        = total remainder-tile count.
                                  Pairing reads-per-expert = ceil(ceil(count/64)/2)
                                  = floor(count/128) + [count mod 128 > 0],
                                  identically the reference split128i read count
                                  for every count (proved by case analysis; see
                                  FINDINGS.md "Traffic equivalence").
  2. @g_nvfp4_deq16_low         — verbatim transplant of the reference's
                                  low.func.def nvfp4->f16 helper (ref.llm:63843),
                                  required by the two transplanted kernels.
  3. @g_moe_ggu_nvfp4_fused_sc_k2304_m128i — transplant of the reference bulk
                                  kernel (ref.llm:4876) with OUR f32 ABI:
                                  - export renamed (no f16o),
                                  - %scales_out removed from the launch signature,
                                  - the scales_out live-mask store block deleted,
                                  - y_view 128x64xf16 -> 128x64xf32, tile_offset
                                    scale 2 -> 4 (f32), fragment stores retyped,
                                  - tile source switched from the compacted
                                    reference layout to tile_info128: the tile
                                    view becomes 4-wide and row_origin is loaded
                                    from field 2 instead of row_group*128.
                                  The glu activation chain (4.0/0.5/25.0/0.08/
                                  2.0/1.0 constants), the inverse-scale stage and
                                  the wave/MMA mapping are the donor's, unchanged.
  4. @g_moe_ggu_nvfp4_fused_sc_k2304_s64i — transplant of the reference
                                  remainder kernel (ref.llm:5443) with the same
                                  f32-ABI edits, plus %split_meta removed and
                                  row_origin loaded from tile_info64s field 2.

  5. Rewires all 88 nvfp4 MoE gu sites: the @g_moe_bucket launch becomes
     @g_moe_bucket_pair128 (4 extra buffer args) and the
     template.apply<@sel10_...> becomes a command.concurrent { m128i[cnt128];
     s64i[cnt64] } pair writing our f32 %act_sorted. The 8 q8_0 sites
     (template.apply<@sel13_...>, fed by the untouched @g_moe_bucket) are
     passed through and any other adjacency is a refusal.

  6. Adds the tile_info128/tile_info64s/cnt128/cnt64 allocas to both step-body
     clusters (the two `%pos = buffer.alloca...` sites).

Every site count, anchor uniqueness and edit marker is checked; any surprise
raises Refuse(<NAME>) and nothing is written. Exit 0 = patched program written;
exit 2 = refusal (name printed on stderr).

usage: gen_split128.py --ours PATH --ref PATH --out PATH [--selftest]
"""

import argparse
import hashlib
import re
import sys

OURS_SHA = "4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef"
REF_SHA = "a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5"

N_SEL10 = 88          # nvfp4 gu sites to rewire
N_SEL13 = 8           # q8_0 gu sites to pass through
N_BUCKET = N_SEL10 + N_SEL13
N_POS_ALLOCA = 2      # step-body clusters


class Refuse(Exception):
    pass


def need(cond, name):
    if not cond:
        raise Refuse(name)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def count_sub(text, needle):
    return text.count(needle)


def replace_once(text, old, new, name):
    n = text.count(old)
    need(n == 1, f"{name}: marker found {n} times, expected 1")
    return text.replace(old, new)


def find_line(lines, pred, name):
    idx = [i for i, l in enumerate(lines) if pred(l)]
    need(len(idx) == 1, f"{name}: anchor found {len(idx)} times, expected 1")
    return idx[0]


def close_brace_after(lines, start):
    """First column-0 '}' at or after start."""
    for i in range(start, len(lines)):
        if lines[i] == "}":
            return i
    raise Refuse("close_brace_after: no column-0 '}' found")


# --------------------------------------------------------------------------
# donor extraction (ref.llm)
# --------------------------------------------------------------------------

M128I_DEF = 'kernel.def export("g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i") @g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i(%cnt_buf: buffer, %n: index) {'
S64I_DEF = 'kernel.def export("g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i") @g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i(%cnt_buf: buffer, %n: index) {'
HELPER_HEAD = "low.func.def target<amdgpu.gfx11.generic.core>(@t_nvfp4_gfx11) @g_nvfp4_deq16_low("
TARGET_DEF = "amdgpu.target<gfx11-generic> @t_nvfp4_gfx11 {subgroup_size = 32}"


def extract_donor(ref_lines):
    m_start = find_line(ref_lines, lambda l: l == M128I_DEF, "donor.m128i.def")
    m_end = close_brace_after(ref_lines, m_start + 1)
    # boundary: next non-blank after m128i must be the s64i def
    j = m_end + 1
    while j < len(ref_lines) and ref_lines[j].strip() == "":
        j += 1
    need(j < len(ref_lines) and ref_lines[j] == S64I_DEF, "donor.m128i.boundary")
    s_start = j
    s_end = close_brace_after(ref_lines, s_start + 1)
    j = s_end + 1
    while j < len(ref_lines) and ref_lines[j].strip() == "":
        j += 1
    need(j < len(ref_lines)
         and ref_lines[j].startswith('kernel.def export("g_moe_ggu_q8_0_fused_f16o_k2304_m128i")'),
         "donor.s64i.boundary")

    h_start = find_line(ref_lines, lambda l: l == HELPER_HEAD, "donor.helper.head")
    h_end = close_brace_after(ref_lines, h_start + 1)
    t_line = find_line(ref_lines, lambda l: l == TARGET_DEF, "donor.target.def")
    need(t_line < h_start, "donor.target.before_helper")

    m128i = ref_lines[m_start:m_end + 1]
    s64i = ref_lines[s_start:s_end + 1]
    helper = ref_lines[h_start:h_end + 1]
    target = ref_lines[t_line]
    need(len(m128i) > 400 and len(s64i) > 400 and len(helper) > 40,
         "donor.extent.sanity")
    return m128i, s64i, helper, target


# --------------------------------------------------------------------------
# m128i / s64i f32-ABI edits
# --------------------------------------------------------------------------

def edit_m128i(body):
    t = "\n".join(body)
    t = replace_once(t, M128I_DEF,
                     'kernel.def export("g_moe_ggu_nvfp4_fused_sc_k2304_m128i") '
                     '@g_moe_ggu_nvfp4_fused_sc_k2304_m128i(%cnt_buf: buffer, %n: index) {',
                     "m128i.rename")
    # grid bound: our pair count can reach 575 under the tokens<=8192 contract
    t = replace_once(t, "%cnt_bnd = scalar.assume %cnt_word [range(%cnt_word, 0, 512)] : i32",
                     "%cnt_bnd = scalar.assume %cnt_word [range(%cnt_word, 0, 640)] : i32",
                     "m128i.cnt_bound")
    t = replace_once(t,
                     "} launch(%rows_arg: index, %k_arg: index, %n_arg: index, %xrows_arg: index, %tile_info: buffer, %rowmap: buffer, %x: buffer, %scales: buffer, %w: buffer, %w2: buffer, %gus: buffer, %y: buffer, %scales_out: buffer) {",
                     "} launch(%rows_arg: index, %k_arg: index, %n_arg: index, %xrows_arg: index, %tile_info: buffer, %rowmap: buffer, %x: buffer, %scales: buffer, %w: buffer, %w2: buffer, %gus: buffer, %y: buffer) {",
                     "m128i.launch_sig")
    # tile view 2-wide -> 4-wide (field 2 = row_off in the legacy layout)
    t = replace_once(t,
                     "%ti_view = buffer.view %tile_info[%origin] : buffer -> view<[%row_tile_count]x2xi32>",
                     "%ti_view = buffer.view %tile_info[%origin] : buffer -> view<[%row_tile_count]x4xi32>",
                     "m128i.ti_view")
    t = replace_once(t,
                     "%tile_expert = view.load %ti_view[%row_group, 0] : view<[%row_tile_count]x2xi32> -> i32",
                     "%tile_expert = view.load %ti_view[%row_group, 0] : view<[%row_tile_count]x4xi32> -> i32",
                     "m128i.tile_expert")
    t = replace_once(t,
                     "%wave_rows32 = view.load %ti_view[%row_group, 1] : view<[%row_tile_count]x2xi32> -> i32",
                     "%wave_rows32 = view.load %ti_view[%row_group, 1] : view<[%row_tile_count]x4xi32> -> i32",
                     "m128i.wave_rows32")
    # row_origin: compacted row_group*128 -> explicit row_off from tile_info128
    t = replace_once(t, "  %row_origin = index.mul %row_group, %c128 : index\n",
                     "  %tile_rowoff32 = view.load %ti_view[%row_group, 2] : view<[%row_tile_count]x4xi32> -> i32\n"
                     "  %tile_rowoff_b = scalar.assume %tile_rowoff32 [range(%tile_rowoff32, 0, 73728)] : i32\n"
                     "  %row_origin = index.cast %tile_rowoff_b : i32 to index\n",
                     "m128i.row_origin")
    # delete the scales_out live-mask block (f16o ABI)
    so_start = t.index("  %so_n0 = index.cmp eq, %out_group, %c0 : index\n")
    so_end_marker = "    view.store %so_val, %so_view[%so_row, %c1] : f32, view<[%rows]x2xf32>\n  }\n"
    so_end = t.index(so_end_marker, so_start) + len(so_end_marker)
    so_block = t[so_start:so_end]
    need(so_block.count("%so_") >= 15 and "%scales_out" in so_block, "m128i.so_block.extent")
    t = t[:so_start] + t[so_end:]
    # f32 output ABI
    t = replace_once(t, "  %tile_offset = index.scale %tile_first, %two : index, offset -> offset\n",
                     "  %tile_offset = index.scale %tile_first, %four : index, offset -> offset\n",
                     "m128i.tile_offset")
    t = replace_once(t,
                     "%y_view = buffer.view %y[%tile_offset] : buffer -> view<128x64xf16, %y_layout>",
                     "%y_view = buffer.view %y[%tile_offset] : buffer -> view<128x64xf32, %y_layout>",
                     "m128i.y_view")
    n_st = t.count(": vector<8xf32>, view<128x64xf16, %y_layout>")
    need(n_st == 4, f"m128i.fragment_stores: found {n_st}, expected 4")
    t = t.replace(": vector<8xf32>, view<128x64xf16, %y_layout>",
                  ": vector<8xf32>, view<128x64xf32, %y_layout>")
    need("%scales_out" not in t and "xf16, %y_layout" not in t, "m128i.residue")
    return t


def edit_s64i(body):
    t = "\n".join(body)
    t = replace_once(t, S64I_DEF,
                     'kernel.def export("g_moe_ggu_nvfp4_fused_sc_k2304_s64i") '
                     '@g_moe_ggu_nvfp4_fused_sc_k2304_s64i(%cnt_buf: buffer, %n: index) {',
                     "s64i.rename")
    t = replace_once(t,
                     "} launch(%rows_arg: index, %k_arg: index, %n_arg: index, %xrows_arg: index, %tile_info: buffer, %split_meta: buffer, %rowmap: buffer, %x: buffer, %scales: buffer, %w: buffer, %w2: buffer, %gus: buffer, %y: buffer, %scales_out: buffer) {",
                     "} launch(%rows_arg: index, %k_arg: index, %n_arg: index, %xrows_arg: index, %tile_info: buffer, %rowmap: buffer, %x: buffer, %scales: buffer, %w: buffer, %w2: buffer, %gus: buffer, %y: buffer) {",
                     "s64i.launch_sig")
    t = replace_once(t,
                     "%ti_view = buffer.view %tile_info[%origin] : buffer -> view<[%row_tile_count]x2xi32>",
                     "%ti_view = buffer.view %tile_info[%origin] : buffer -> view<[%row_tile_count]x4xi32>",
                     "s64i.ti_view")
    t = replace_once(t,
                     "%tile_expert = view.load %ti_view[%row_group, 0] : view<[%row_tile_count]x2xi32> -> i32",
                     "%tile_expert = view.load %ti_view[%row_group, 0] : view<[%row_tile_count]x4xi32> -> i32",
                     "s64i.tile_expert")
    t = replace_once(t,
                     "%wave_rows32 = view.load %ti_view[%row_group, 1] : view<[%row_tile_count]x2xi32> -> i32",
                     "%wave_rows32 = view.load %ti_view[%row_group, 1] : view<[%row_tile_count]x4xi32> -> i32",
                     "s64i.wave_rows32")
    old_origin = ("  %sm_v64 = buffer.view %split_meta[%origin] : buffer -> view<2xi32>\n"
                  "  %sm_base32 = view.load %sm_v64[0] : view<2xi32> -> i32\n"
                  "  %sm_base_b = scalar.assume %sm_base32 [range(%sm_base32, 0, 2097151)] : i32\n"
                  "  %sm_base = index.cast %sm_base_b : i32 to index\n"
                  "  %row_rel64 = index.mul %row_group, %c64 : index\n"
                  "  %row_origin = index.add %sm_base, %row_rel64 : index\n")
    new_origin = ("  %tile_rowoff32 = view.load %ti_view[%row_group, 2] : view<[%row_tile_count]x4xi32> -> i32\n"
                  "  %tile_rowoff_b = scalar.assume %tile_rowoff32 [range(%tile_rowoff32, 0, 73728)] : i32\n"
                  "  %row_origin = index.cast %tile_rowoff_b : i32 to index\n")
    t = replace_once(t, old_origin, new_origin, "s64i.row_origin")
    so_start = t.index("  %so_n0 = index.cmp eq, %out_group, %c0 : index\n")
    so_end_marker = "    view.store %so_val, %so_view[%so_row, %c1] : f32, view<[%rows]x2xf32>\n  }\n"
    so_end = t.index(so_end_marker, so_start) + len(so_end_marker)
    so_block = t[so_start:so_end]
    need(so_block.count("%so_") >= 15 and "%scales_out" in so_block, "s64i.so_block.extent")
    t = t[:so_start] + t[so_end:]
    t = replace_once(t, "  %tile_offset = index.scale %tile_first, %two : index, offset -> offset\n",
                     "  %tile_offset = index.scale %tile_first, %four : index, offset -> offset\n",
                     "s64i.tile_offset")
    t = replace_once(t,
                     "%y_view = buffer.view %y[%tile_offset] : buffer -> view<64x64xf16, %y_layout>",
                     "%y_view = buffer.view %y[%tile_offset] : buffer -> view<64x64xf32, %y_layout>",
                     "s64i.y_view")
    n_st = t.count(": vector<8xf32>, view<64x64xf16, %y_layout>")
    need(n_st == 2, f"s64i.fragment_stores: found {n_st}, expected 2")
    t = t.replace(": vector<8xf32>, view<64x64xf16, %y_layout>",
                  ": vector<8xf32>, view<64x64xf32, %y_layout>")
    need("%scales_out" not in t and "%split_meta" not in t and "xf16, %y_layout" not in t,
         "s64i.residue")
    return t


# --------------------------------------------------------------------------
# splitter: clone of g_moe_bucket + pairing metadata
# --------------------------------------------------------------------------

BUCKET_DEF = 'kernel.def export("g_moe_bucket") @g_moe_bucket(%tokens: index) {'
BUCKET_LAUNCH = "} launch(%tokens_arg: index, %max_tiles_arg: index, %info: buffer, %ids: buffer, %tile_info: buffer, %rowmap: buffer, %pos: buffer) {"

PAIR_PHASE_ANCHOR = ("    view.store %minus_one, %rowmap_view[%row] : i32, view<[%rowmap_rows]xi32>\n"
                     "  }\n"
                     "  kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)\n")

SCAN_ANCHOR = "  %total32 = kernel.workgroup.reduce<addi> %tiles32 : i32\n"

PAIR_PHASE = """  %pairs32 = scalar.shrui %tiles32, %c1_i32 : i32
  %odd32 = scalar.andi %tiles32, %c1_i32 : i32
  %pbase32 = kernel.workgroup.scan<addi> %pairs32 {direction = forward, mode = exclusive} : i32
  %ptotal32 = kernel.workgroup.reduce<addi> %pairs32 : i32
  %obase32 = kernel.workgroup.scan<addi> %odd32 {direction = forward, mode = exclusive} : i32
  %ototal32 = kernel.workgroup.reduce<addi> %odd32 : i32
"""

PAIR_PHASE_TAIL = """  %pbase_bound = scalar.assume %pbase32 [range(%pbase32, 0, 65535)] : i32
  %pbase = index.cast %pbase_bound : i32 to index
  %pairs_bound = scalar.assume %pairs32 [range(%pairs32, 0, 65535)] : i32
  %pairs = index.cast %pairs_bound : i32 to index
  %odd_bound = scalar.assume %odd32 [range(%odd32, 0, 1)] : i32
  %odd = index.cast %odd_bound : i32 to index
  %obase_bound = scalar.assume %obase32 [range(%obase32, 0, 127)] : i32
  %obase = index.cast %obase_bound : i32 to index
  %is_l0 = index.cmp eq, %lane, %c0 : index
  %c640 = index.constant 640 : index
  %ti128_view = buffer.view %tile_info128[%zero] : buffer -> view<640x4xi32>
  %ti64s_view = buffer.view %tile_info64s[%zero] : buffer -> view<128x4xi32>
  scf.if %is_l0 {
    %cnt128_v = buffer.view %cnt128[%zero] : buffer -> view<1xi32>
    view.store %ptotal32, %cnt128_v[0] : i32, view<1xi32>
    %cnt64_v = buffer.view %cnt64[%zero] : buffer -> view<1xi32>
    view.store %ototal32, %cnt64_v[0] : i32, view<1xi32>
  }
  scf.for %pj = [%c0 to %pairs step %c1] {
    %pv = index.add %pbase, %pj : index
    %pv_b = index.assume %pv [lt(%pv, %c640)] : index
    %jw = index.mul %pj, %cE : index
    %off = index.add %first_row, %jw : index
    %remrows = index.sub %count, %jw : index
    %fullp = index.cmp uge, %remrows, %cE : index
    %rowsp = scf.select %fullp, %cE, %remrows : index
    %rowsp32 = index.cast %rowsp : index to i32
    %off32 = index.cast %off : index to i32
    view.store %lane32, %ti128_view[%pv_b, 0] : i32, view<640x4xi32>
    view.store %rowsp32, %ti128_view[%pv_b, 1] : i32, view<640x4xi32>
    view.store %off32, %ti128_view[%pv_b, 2] : i32, view<640x4xi32>
    view.store %c0_i32, %ti128_view[%pv_b, 3] : i32, view<640x4xi32>
  }
  scf.for %oj = [%c0 to %odd step %c1] {
    %ptile = index.add %base, %tiles : index
    %ptile_m1 = index.sub %ptile, %c1 : index
    %lastoff = index.mul %ptile_m1, %cT : index
    %lrows = index.sub %count, %lastoff : index
    %lrows32 = index.cast %lrows : index to i32
    %lastoff32 = index.cast %lastoff : index to i32
    %oi = index.add %obase, %oj : index
    %oi_b = index.assume %oi [lt(%oi, %cE)] : index
    view.store %lane32, %ti64s_view[%oi_b, 0] : i32, view<128x4xi32>
    view.store %lrows32, %ti64s_view[%oi_b, 1] : i32, view<128x4xi32>
    view.store %lastoff32, %ti64s_view[%oi_b, 2] : i32, view<128x4xi32>
    view.store %c0_i32, %ti64s_view[%oi_b, 3] : i32, view<128x4xi32>
  }
"""


def build_splitter(ours_text):
    start = find_line(ours_text.split("\n"), lambda l: l == BUCKET_DEF, "splitter.bucket_def")
    lines = ours_text.split("\n")
    end = close_brace_after(lines, start + 1)
    body = "\n".join(lines[start:end + 1])
    # the clone must be the 64-row bucket (sanity on shape markers)
    need("%cTm1 = scalar.constant 63 : i32" in body and "shrui %padded, %cshift" in body,
         "splitter.bucket_shape")
    t = replace_once(body, BUCKET_DEF,
                     'kernel.def export("g_moe_bucket_pair128") @g_moe_bucket_pair128(%tokens: index) {',
                     "splitter.rename_def")
    t = replace_once(t, BUCKET_LAUNCH,
                     "} launch(%tokens_arg: index, %max_tiles_arg: index, %info: buffer, %ids: buffer, %tile_info: buffer, %rowmap: buffer, %pos: buffer, %tile_info128: buffer, %cnt128: buffer, %tile_info64s: buffer, %cnt64: buffer) {",
                     "splitter.launch_sig")
    t = replace_once(t, SCAN_ANCHOR, SCAN_ANCHOR + PAIR_PHASE, "splitter.scan_anchor")
    t = replace_once(t, PAIR_PHASE_ANCHOR,
                     PAIR_PHASE_ANCHOR.replace("  kernel.barrier", PAIR_PHASE_TAIL + "  kernel.barrier"),
                     "splitter.phase_anchor")
    # sanity: no stray references, constants used exist in the clone
    for sym in ("%c1_i32", "%cE = index.constant 128", "%cT = index.constant 64",
                "%first_row", "%count_bound", "%tiles_bound", "%base_bound"):
        need(sym in t, f"splitter.sym_missing:{sym}")
    return t


# --------------------------------------------------------------------------
# step-body rewiring
# --------------------------------------------------------------------------

BUCKET_LINE = ("    kernel.launch @g_moe_bucket[%c1](%t, %max_tiles, %info, %ids, "
               "%tile_info, %rowmap, %pos) : [index](index, index, buffer, buffer, buffer, buffer, buffer)")
BUCKET_LINE_NEW = ("    kernel.launch @g_moe_bucket_pair128[%c1](%t, %max_tiles, %info, %ids, "
                   "%tile_info, %rowmap, %pos, %tile_info128, %cnt128, %tile_info64s, %cnt64) : "
                   "[index](index, index, buffer, buffer, buffer, buffer, buffer, buffer, buffer, buffer, buffer)")

SEL10_RE = re.compile(
    r"^    template\.apply<@sel10_g_moe_ggu_nvfp4_fused_sc_k2304>"
    r"\(%max_rows, %nFE, %max_rows, %nH, %nFE, %t, %tile_info, %rowmap, %h16, %s_h, "
    r"%m_gu_(\d+), %m_gu_\1, %m_gus_\1, %act_sorted\) : "
    r"\(index, index, index, index, index, index, buffer, buffer, buffer, buffer, "
    r"view<382205952xi8>, view<382205952xi8>, view<128xf32>, buffer\)$")

SEL13_RE = re.compile(
    r"^    template\.apply<@sel13_g_moe_ggu_q8_0_fused_k2304>"
    r"\(%max_rows, %nFE, %max_rows, %nH, %nFE, %t, %tile_info, %rowmap, %h16, %s_h, "
    r"%m_gu_(\d+), %m_gu_\1, %act_sorted\) : "
    r"\(index, index, index, index, index, index, buffer, buffer, buffer, buffer, "
    r"view<721944576xi8>, view<721944576xi8>, buffer\)$")


def concurrent_block(n):
    return (
        "    command.concurrent {\n"
        "      kernel.launch @g_moe_ggu_nvfp4_fused_sc_k2304_m128i[%cnt128, %nFE]"
        "(%max_rows, %nH, %nFE, %t, %tile_info128, %rowmap, %h16, %s_h, "
        f"%m_gu_{n}, %m_gu_{n}, %m_gus_{n}, %act_sorted) : "
        "[buffer, index](index, index, index, index, buffer, buffer, buffer, buffer, "
        "view<382205952xi8>, view<382205952xi8>, view<128xf32>, buffer)\n"
        "      kernel.launch @g_moe_ggu_nvfp4_fused_sc_k2304_s64i[%cnt64, %nFE]"
        "(%max_rows, %nH, %nFE, %t, %tile_info64s, %rowmap, %h16, %s_h, "
        f"%m_gu_{n}, %m_gu_{n}, %m_gus_{n}, %act_sorted) : "
        "[buffer, index](index, index, index, index, buffer, buffer, buffer, buffer, "
        "view<382205952xi8>, view<382205952xi8>, view<128xf32>, buffer)\n"
        "    }\n")


POS_ALLOCA = "  %pos = buffer.alloca<global> align(256) %pos_size : buffer"
POS_ALLOCA_NEW = POS_ALLOCA + """
  %ti128_size = index.constant 10240 : offset
  %tile_info128 = buffer.alloca<global> align(256) %ti128_size : buffer
  %ti64s_size = index.constant 2048 : offset
  %tile_info64s = buffer.alloca<global> align(256) %ti64s_size : buffer
  %cnt_size = index.constant 256 : offset
  %cnt128 = buffer.alloca<global> align(256) %cnt_size : buffer
  %cnt64 = buffer.alloca<global> align(256) %cnt_size : buffer"""

DEFS_ANCHOR = 'kernel.def export("g_row_scale_f16_tiles") @g_row_scale_f16_tiles(%rows: index) {'


def rewire(ours_text, splitter, helper, m128i, s64i, target):
    need("command.concurrent" not in ours_text, "rewire.double_patch")
    for name in ("g_moe_bucket_pair128", "g_moe_ggu_nvfp4_fused_sc_k2304_m128i",
                 "g_moe_ggu_nvfp4_fused_sc_k2304_s64i", "g_nvfp4_deq16_low",
                 "t_nvfp4_gfx11",
                 "tile_info128", "cnt128", "cnt64", "tile_info64s",
                 "ti128_size", "ti64s_size", "cnt_size"):
        need(name not in ours_text, f"rewire.name_collision:{name}")

    lines = ours_text.split("\n")
    out = []
    i = 0
    n_replaced = 0
    n_q80 = 0
    n_bucket = 0
    while i < len(lines):
        line = lines[i]
        if line == BUCKET_LINE:
            n_bucket += 1
            need(i + 1 < len(lines), "rewire.bucket_at_eof")
            nxt = lines[i + 1]
            m10 = SEL10_RE.match(nxt)
            m13 = SEL13_RE.match(nxt)
            if m10:
                out.append(BUCKET_LINE_NEW)
                out.append(concurrent_block(m10.group(1)))
                n_replaced += 1
                i += 2
                continue
            elif m13:
                n_q80 += 1
                out.append(line)  # untouched q8_0 path
                i += 1
                continue
            else:
                raise Refuse(f"rewire.unexpected_bucket_successor:line {i+2}")
        out.append(line)
        i += 1
    need(n_bucket == N_BUCKET, f"rewire.bucket_count:{n_bucket}!={N_BUCKET}")
    need(n_replaced == N_SEL10, f"rewire.sel10_count:{n_replaced}!={N_SEL10}")
    need(n_q80 == N_SEL13, f"rewire.sel13_count:{n_q80}!={N_SEL13}")
    text = "\n".join(out)

    # allocas: both clusters
    n_pos = text.count(POS_ALLOCA)
    need(n_pos == N_POS_ALLOCA, f"rewire.pos_alloca_count:{n_pos}!={N_POS_ALLOCA}")
    text = text.replace(POS_ALLOCA, POS_ALLOCA_NEW)

    # kernel defs
    need(text.count(DEFS_ANCHOR) == 1, "rewire.defs_anchor")
    defs = ("// ==== apu-moe-split128-20261205: MoE gu split-128 additions "
            "(generator gen_split128.py) ====\n"
            + splitter + "\n\n"
            + target + "\n"
            + helper + "\n\n"
            + m128i + "\n\n"
            + s64i + "\n\n"
            + DEFS_ANCHOR)
    text = text.replace(DEFS_ANCHOR, defs)
    return text


def post_check(text):
    checks = [
        ("post.concurrent_count", text.count("command.concurrent {"), N_SEL10),
        ("post.pair128_launches", text.count("@g_moe_bucket_pair128[%c1]("), N_SEL10),
        ("post.sel10_gone", text.count("template.apply<@sel10_g_moe_ggu_nvfp4_fused_sc_k2304>"), 0),
        ("post.sel13_kept", text.count("template.apply<@sel13_g_moe_ggu_q8_0_fused_k2304>"), N_SEL13),
        ("post.old_bucket_launches", text.count("@g_moe_bucket[%c1]("), N_SEL13),
        ("post.old_bucket_def", text.count(BUCKET_DEF), 1),
        ("post.m128i_def", text.count('export("g_moe_ggu_nvfp4_fused_sc_k2304_m128i")'), 1),
        ("post.s64i_def", text.count('export("g_moe_ggu_nvfp4_fused_sc_k2304_s64i")'), 1),
        ("post.helper_def", text.count(HELPER_HEAD), 1),
        ("post.target_def", text.count(TARGET_DEF), 1),
        ("post.m128i_launches", text.count("@g_moe_ggu_nvfp4_fused_sc_k2304_m128i[%cnt128, %nFE]("), N_SEL10),
        ("post.s64i_launches", text.count("@g_moe_ggu_nvfp4_fused_sc_k2304_s64i[%cnt64, %nFE]("), N_SEL10),
        ("post.tile_info128_allocas", text.count("%tile_info128 = buffer.alloca<global>"), N_POS_ALLOCA),
        ("post.no_scales_out_in_new", text.count("%scales_out"), 0),
        ("post.no_split_meta", text.count("%split_meta"), 0),
    ]
    for name, got, want in checks:
        need(got == want, f"{name}:{got}!={want}")


def generate(ours_path, ref_path, out_path):
    ours_sha = sha256_file(ours_path)
    need(ours_sha == OURS_SHA, f"input.ours_sha:{ours_sha}")
    ref_sha = sha256_file(ref_path)
    need(ref_sha == REF_SHA, f"input.ref_sha:{ref_sha}")

    with open(ours_path) as f:
        ours_text = f.read()
    with open(ref_path) as f:
        ref_lines = f.read().split("\n")

    m128i_donor, s64i_donor, helper, target = extract_donor(ref_lines)
    m128i = edit_m128i(m128i_donor)
    s64i = edit_s64i(s64i_donor)
    helper_text = "\n".join(helper)
    need("@g_nvfp4_deq16_low(" in helper_text and helper_text.rstrip().endswith("}"),
         "donor.helper.extent")
    splitter = build_splitter(ours_text)
    text = rewire(ours_text, splitter, helper_text, m128i, s64i, target)
    post_check(text)

    with open(out_path, "w") as f:
        f.write(text)
    out_sha = sha256_file(out_path)
    import os
    print(f"ok  {out_path}")
    print(f"    sha256 {out_sha}")
    print(f"    size   {os.path.getsize(out_path)}")
    print(f"    rewired {N_SEL10} nvfp4 sites; {N_SEL13} q8_0 sites untouched; "
          f"+4 defs (pair128, deq16_low helper, m128i, s64i); +7 allocas x{N_POS_ALLOCA} clusters")
    return out_sha


def selftest(ours_path, ref_path, tmpdir):
    """Demonstrate refusals. Each case must raise Refuse; a case that writes
    output or passes is a generator failure."""
    import os
    import shutil
    cases = []

    with open(ours_path) as f:
        ours_text = f.read()
    with open(ref_path) as f:
        ref_lines = f.read().split("\n")

    # case 1: wrong ours sha (one byte perturbed on disk)
    d = os.path.join(tmpdir, "case1_sha")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "ours.llm")
    with open(p, "w") as f:
        f.write(ours_text.replace("template.apply<@sel13", "template.apply<@sel13 ", 1))
    cases.append(("input.ours_sha", p, ref_path, os.path.join(d, "out.llm"),
                  None, None, ()))

    # case 2: corrupt the FIRST sel10 site's type list. Bypasses the ours-sha
    # gate in memory so the *site* gate is what fires; the corrupted successor
    # no longer matches SEL10_RE/SEL13_RE -> unexpected_bucket_successor.
    d = os.path.join(tmpdir, "case2_site")
    os.makedirs(d, exist_ok=True)
    first_sel10 = next(l for l in ours_text.split("\n") if SEL10_RE.match(l))
    corrupted = ours_text.replace(first_sel10, first_sel10.replace("buffer)", "bufferx)", 1), 1)
    need(corrupted != ours_text, "selftest.corruption_noop")
    need(not any(SEL10_RE.match(l) for l in [corrupted.split("\n")[ours_text.split("\n").index(first_sel10)]]),
         "selftest.corruption_still_matches")
    cases.append(("rewire.unexpected_bucket_successor", ours_path, ref_path,
                  os.path.join(d, "out.llm"), corrupted, None, ("ours",)))

    # case 3: donor marker edited INSIDE the m128i range (cnt bound 512->513).
    # The marker text occurs 4x in ref.llm; corrupting any other occurrence
    # would not test this gate. Bypasses the ref-sha gate in memory.
    d = os.path.join(tmpdir, "case3_donor")
    os.makedirs(d, exist_ok=True)
    ref_text = "\n".join(ref_lines)
    m_pos = ref_text.index(M128I_DEF)
    marker = "%cnt_bnd = scalar.assume %cnt_word [range(%cnt_word, 0, 512)] : i32"
    m_hit = ref_text.index(marker, m_pos)
    ref_corrupt = ref_text[:m_hit] + marker.replace("512", "513") + ref_text[m_hit + len(marker):]
    need(ref_corrupt != ref_text, "selftest.ref_corruption_noop")
    cases.append(("m128i.cnt_bound", ours_path, ref_path,
                  os.path.join(d, "out.llm"), None, ref_corrupt, ("ref",)))

    failures = 0
    for name, o_path, r_path, out, ours_override, ref_override, skip in cases:
        try:
            _generate_core(o_path, r_path, out, ours_override=ours_override,
                           ref_override=ref_override, skip_sha=skip)
            print(f"SELFTEST FAIL: case {name} did NOT refuse")
            failures += 1
        except Refuse as e:
            hit = name in str(e)
            print(f"refused  case {name}: {e}" + ("" if hit else "   <-- WRONG REFUSAL NAME"))
            if not hit:
                failures += 1
        if os.path.exists(out):
            print(f"SELFTEST FAIL: case {name} wrote output despite refusal")
            failures += 1
    print("selftest:", "PASS" if failures == 0 else f"FAIL ({failures})")
    return 1 if failures else 0


def _generate_core(ours_path, ref_path, out_path, ours_override=None, ref_override=None,
                   skip_sha=()):
    """generate() with in-memory overrides (selftest only: exercises the gates
    behind the sha checks without forging shas)."""
    if "ours" not in skip_sha:
        need(sha256_file(ours_path) == OURS_SHA, "input.ours_sha")
    if "ref" not in skip_sha:
        need(sha256_file(ref_path) == REF_SHA, "input.ref_sha")
    ours_text = ours_override if ours_override is not None else open(ours_path).read()
    if ref_override is not None:
        ref_lines = ref_override.split("\n")
    else:
        with open(ref_path) as f:
            ref_lines = f.read().split("\n")
    m128i_donor, s64i_donor, helper, target = extract_donor(ref_lines)
    m128i = edit_m128i(m128i_donor)
    s64i = edit_s64i(s64i_donor)
    splitter = build_splitter(ours_text)
    text = rewire(ours_text, splitter, "\n".join(helper), m128i, s64i, target)
    post_check(text)
    with open(out_path, "w") as f:
        f.write(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ours", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    try:
        if args.selftest:
            import tempfile
            with tempfile.TemporaryDirectory(prefix="split128_selftest_") as td:
                return selftest(args.ours, args.ref, td)
        generate(args.ours, args.ref, args.out)
        return 0
    except Refuse as e:
        print(f"REFUSE {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())