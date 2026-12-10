#!/usr/bin/env python3
"""gen_variant_m16.py -- emit the 16m x 128n wave-tiling variant of the gdn base kernel.

Input : work/base-kernel.loom  (== lines 3251-3709 of llm.loom; recompiling it with loom-compile
        0.3.0 --target=amdgpu:gfx1151 --format=amdgpu-hsaco reproduces compile/base.m128i.hsaco,
        sha256 98a64c13802e8c39bf2165be0d3b6ae8b318bdd12768778ee6e0e4177b15a3ed)
Output: work/variant-kernel.loom  (kernel g_moe_gdn_nvfp4_sc_f16o_k1152_m128i_m16)

Four things change; every other line is copied byte-for-byte:
  1. kernel name                     -> ..._m16
  2. wave tiling                     : 4 row-groups x 2 col-groups, 32m x 64n per wave
                                       -> 8 row-groups x 1 col-group, 16m x 128n per wave
  3. the mma region (32 wmma)        : per k-step 2 m-subtiles x 4 n-subtiles (2 lhs + 4 rhs)
                                       -> per k-step 1 m-subtile x 8 n-subtiles (1 lhs + 8 rhs)
  4. the epilogue (8 result fragments): rows wave_row / wave_row1 x cols 0..63
                                       -> row wave_row x cols 0..112, single inverse scale
The staging half of the loop body (x row store, w dequant + stores, prefetch), both barriers, the
scf.for header's carrier set, the x_stage/w_stage/inverse views and every preamble assume are
untouched, so the 36,864 B LDS stage and the staged byte content stay identical.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "base-kernel.loom")
DST = os.path.join(HERE, "variant-kernel.loom")

BASE_K = "g_moe_gdn_nvfp4_sc_f16o_k1152_m128i"
# llm.loom launches @g_moe_gdn_nvfp4_sc_f16o_k1152_m128i from its host program, so the symbol
# name is kept identical and the variant is identified by file/artifact name (variant.m16n128).
VAR_K = BASE_K  # was BASE_K + "_m16"; renaming breaks the launcher reference in llm.loom
V8 = ", ".join(["vector<8xf32>"] * 8)
ROWS = 8          # row groups (was 4 at 32 rows each; now 8 at 16 rows each)
COLS = 1          # col groups (was 2 at 64 cols each; now 1 covering all 128 cols)
M = 16            # rows per wave
N = 128           # cols per wave


def tiling():
    return [
        "  %wave_row_value = index.mul %bounded_subgroup, %c16 : index",
        "  %wave_row = index.assume %wave_row_value [range(%wave_row_value, 0, "
        + str(128 - M) + ")] : index",
        "  %wave_col_group = index.constant 0 : index",
        "  %wave_cols = index.constant " + str(N) + " : index",
        "  %wave_col_value = index.mul %wave_col_group, %wave_cols : index",
        "  %wave_col = index.assume %wave_col_value [range(%wave_col_value, 0, "
        + str(N) + ")] : index",
    ]


def mma_region(live, acc):
    """scf.if %wave_live with 4 k-steps x (1 lhs + 8 rhs + 8 mma) = 32 wmma, 9 operands/k-step."""
    out = ["    %s = scf.if %%wave_live -> (%s) {" % (", ".join(live), V8)]
    for k in range(4):
        fk = "fk%d" % k
        out.append("      %%%s = index.constant %d : index" % (fk, 16 * k))
        out.append("      %%l0_%d = vector.fragment.load<lhs> %%x_stage_view[%%wave_row, %%%s] "
                   "shape [%%c16, %%c16] : view<128x72xf16> -> vector<16xf16>" % (k, fk))
        for c in range(N // 16):
            out.append("      %%wr0%d_%d_c = index.constant %d : index" % (c, k, 16 * c))
            out.append("      %%wr0%d_%d_b = index.add %%wave_col, %%wr0%d_%d_c : index" % (c, k, c, k))
            out.append("      %%wr0%d_%d = index.add %%wr0%d_%d_b, %%lane_row : index" % (c, k, c, k))
            out.append("      %%rv0%d_%d = vector.load %%w_stage_view[%%wr0%d_%d, %%%s] "
                       ": view<128x72xf16> -> vector<16xf16>" % (c, k, c, k, fk))
            out.append("      %%rf0%d_%d = vector.fragment<rhs> %%rv0%d_%d "
                       "shape [%%c16, %%c16] : vector<16xf16>" % (c, k, c, k))
            acc_in = acc[c] if k == 0 else "%%m0r0c%d_%d" % (c, k - 1)
            out.append("      %%m0r0c%d_%d = vector.mma %%l0_%d, %%rf0%d_%d, %s "
                       ": vector<16xf16>, vector<16xf16>, vector<8xf32>" % (c, k, k, c, k, acc_in))
    out.append("      scf.yield %s : %s" % (", ".join("%%m0r0c%d_3" % c for c in range(8)), V8))
    out.append("    } else {")
    out.append("      scf.yield %s : %s" % (", ".join(acc), V8))
    out.append("    }")
    return out


def epilogue(acc):
    """8 result fragments on row wave_row, cols 0,16,...,112, each scaled by inv0 * gus."""
    out = []
    for c in range(N // 16):
        out.append("  %%oc0%d_c = index.constant %d : index" % (c, 16 * c))
        out.append("  %%oc0%d = index.add %%wave_col, %%oc0%d_c : index" % (c, c))
        out.append("  %%v0%d_s = vector.mulf %s, %%inv0 : vector<8xf32>" % (c, acc[c]))
        out.append("  %%v0%d = vector.mulf %%v0%d_s, %%gus_v : vector<8xf32>" % (c, c))
        out.append("  vector.fragment.store<result> %%v0%d, %%y_view[%%wave_row, %%oc0%d] "
                   "shape [%%c16, %%c16] : vector<8xf32>, view<128x128xf16, %%y_layout>" % (c, c))
    out.append("  }")          # closes scf.if %tile_used
    return out


def find(lines, prefix, lo=0):
    for i in range(lo, len(lines)):
        if lines[i].startswith(prefix):
            return i
    sys.exit("gen_variant_m16: no line starts with %r (from line %d)" % (prefix, lo))


def main():
    text = open(SRC).read().replace(BASE_K, VAR_K)
    lines = text.split("\n")
    pre = list(lines)

    acc = ["%%i0r0c%d" % c for c in range(8)]           # loop-carried accumulators (renamed set)
    live = ["%%lv%d" % c for c in range(8)]             # body-if results

    i_ret = find(lines, "  kernel.return")
    i_oc = find(lines, "  %oc00_c = index.constant 0 : index")
    i_inv1 = find(lines, "  %inv1 = vector.fragment.load<result>")
    i_ifend = find(lines, "    }", find(lines, "    } else {",
                                      find(lines, "    %live_m0r0c0_3, %live_m0r0c1_3") + 1) + 1)
    i_if = find(lines, "    %live_m0r0c0_3, %live_m0r0c1_3")
    i_for = find(lines, "  %o0r0c0, %o0r0c1")
    i_wrg = find(lines, "  %wave_row_group = index.div %bounded_subgroup, %c2 : index")
    assert i_wrg < i_for < i_if < i_ifend < i_inv1 < i_oc < i_ret, "unexpected layout"
    assert lines[i_wrg + 7].startswith("  %wave_col = index.assume"), lines[i_wrg + 7]
    old_yield = lines[i_ifend + 2]
    assert old_yield.startswith("    scf.yield %live_m0r0c0_3"), old_yield

    # splice from the bottom up so the earlier indices stay valid
    lines[i_oc:i_ret] = epilogue(["%%o0r0c%d" % c for c in range(8)])
    del lines[i_inv1]
    # rebuild that yield exactly: new result names + the original extra carriers and type list
    cols_part, types_part = old_yield[len("    scf.yield "):].split(" : ", 1)
    new_cols = ", ".join(live) + ", " + ", ".join(cols_part.split(", ")[8:])
    lines[i_ifend + 2] = "    scf.yield %s : %s" % (new_cols, types_part)
    lines[i_if:i_ifend + 1] = mma_region(live, acc)
    lines[i_for] = (lines[i_for]
                    .replace("%o0r1c0", "%o0r0c4").replace("%o0r1c1", "%o0r0c5")
                    .replace("%o0r1c2", "%o0r0c6").replace("%o0r1c3", "%o0r0c7")
                    .replace("%i0r1c0", "%i0r0c4").replace("%i0r1c1", "%i0r0c5")
                    .replace("%i0r1c2", "%i0r0c6").replace("%i0r1c3", "%i0r0c7"))
    lines[i_wrg:i_wrg + 8] = tiling()

    out = "\n".join(lines)
    assert VAR_K in out
    assert "%wave_row1" not in out, "stale %wave_row1"
    assert "%i0r1c0" not in out and "%o0r1c0" not in out, "stale row-block-1 accumulator"
    assert out.count("vector.mma") == 32, out.count("vector.mma")
    # the mma region must read 1 lhs + 8 rhs per k-step, i.e. 36 operand loads in the loop
    assert out.count("vector.load %w_stage_view") == 32, out.count("vector.load %w_stage_view")
    open(DST, "w").write(out)

    same = sum(1 for a, b in zip(pre, lines) if a == b)
    print("wrote %s: %d lines (base %d), 32 vector.mma, %d w_stage loads, %d lines unchanged"
          % (DST, len(lines), len(pre), out.count("vector.load %w_stage_view"), same))


if __name__ == "__main__":
    main()
