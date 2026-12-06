#!/usr/bin/env python3
"""gen_checks.py — emit the check cases + benchmarks for the split128 card window.

Case map (f in f1/f2):
  m128_mat_a_<f>   g_moe_bucket; dumps tile_info/rowmap/pos; expect ti == host ref
  m128_mat_b_<f>   g_moe_bucket_pair128; dumps + ti128/cnt128/ti64s/cnt64;
                   expect ti == arm-A ti, ti == ref, ti128 == ref128, ti64s == ref64s,
                   cnt128 == ref, cnt64 == ref  (graded gate-S core: legacy layout kept)
  m128_act_a_<f>   base gu; y zero-filled; dumps y
  m128_act_b_<f>   m128i + s64i chain (same y); dumps y
  m128_rs_a_<f> / m128_rs_b_<f>   g_row_scale_f16_tiles on the arm's own y + ti;
                   dumps s_rows, act16
  m128_gu_<f> / m128_pair_<f> / m128_m128_<f> / m128_s64_<f> /
  m128_bkta_<f> / m128_bktb_<f>   timing cases (no expectations, no writes)
Benchmarks: @moe128bm_<suffix> per case (one per case, c25 style).

Check-dialect constraints (learned from the 12-06 parse diagnostics):
  * launch argument type annotations must be the EXACT value types of the
    operands (tensor<...>/index), never `buffer` or `view<...>`;
  * kernel.launch is the LAST op of a case: file writes of kernel outputs are
    authored before the launch (they capture the post-launch buffer, c25 style);
  * the case body ends with check.return;
  * launch workloads must be SCALAR (the tool specializes the kernel's
    launch-config from them): m128i/s64i's device-cnt config is replaced by a
    scalar-config wrapper in build_module.py (launch body verbatim); the cnt
    workload is a host-baked check.literal equal to the bucket kernel's output.

Cross-arm correctness (Gate E/S) is judged in TOKEN SPACE on the host (the bucket
row order is atomic-order dependent); in-module expectations cover only the
deterministic geometry (see PLAN.md, "In-expert row order").
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

REQ = '  check.requires<hal.amdgpu.target> {targets = ["gfx11-generic"]}'
GU = "g_moe_ggu_nvfp4_fused_sc_k2304"
GU128 = "g_moe_ggu_nvfp4_fused_sc_k2304_m128i"
GU64 = "g_moe_ggu_nvfp4_fused_sc_k2304_s64i"
RS = "g_row_scale_f16_tiles"
BT = "g_moe_bucket"
BT128 = "g_moe_bucket_pair128"

# exact value-type annotations for every tensor used in a launch
T = {
    "ti": "tensor<%dx2xi32>" % C.MAX_TILES,
    "ti128": "tensor<%dx4xi32>" % C.MAX_TILES,
    "ti64s": "tensor<%dx4xi32>" % C.E,
    "cnt": "tensor<1xi32>",
    "rm": "tensor<%dxi32>" % C.MAX_ROWS,
    "pos": "tensor<%dxi32>" % C.TA,
    "ids": "tensor<4096x8xi32>",
    "info": "tensor<4096x4xi32>",
    "h16": "tensor<4096x2304xf16>",
    "sh": "tensor<4096x2xf32>",
    "mgu": "tensor<382205952xi8>",
    "gus": "tensor<128xf32>",
    "y": "tensor<%dx%df32>" % (C.MAX_ROWS, C.NFE),
    "y16": "tensor<%dx%df16>" % (C.MAX_ROWS, C.NFE),
    "sr": "tensor<%dx2xf32>" % C.MAX_ROWS,
}

cases = []
benchmarks = []


def fixture_cnts(f):
    """Host-computed (cnt128, cnt64) for fixture f — the scalar workloads the
    m128i/s64i scalar-config wrappers need (identical to the bucket kernel's
    device output; the check dialect cannot specialize a config that reads a
    device buffer)."""
    path = "work/fixture_%s_counts.json" % f
    doc = json.load(open(path))
    counts = doc["counts"]
    assert len(counts) == C.E, path
    tiles = [(c + 63) // 64 for c in counts]
    return sum(t // 2 for t in tiles), sum(t % 2 for t in tiles)


def lit(name, val):
    return "  %%%s = check.literal value(%d) : index" % (name, val)


def read(sym, path, shape):
    return '  %%%s = check.file.read.npy path("%s") : %s' % (sym, path, shape)


def fill(sym, shape, val):
    return "  %%%s = check.generate.fill value(%s) : %s" % (sym, val, shape)


def wr(sym, path, shape):
    return '  check.file.write.npy value(%%%s) path("%s") mode(always) : %s' % (sym, path, shape)


def eq(actual, expected, shape):
    return "  check.expect.equal actual(%(a)s) expected(%(e)s) : %(s)s" % {
        "a": actual, "e": expected, "s": shape}


def emit(name, body):
    cases.append("check.case public @%s {\n%s\n" % (name, REQ) + body.rstrip("\n")
                 + "\n  check.return\n}")
    benchmarks.append("check.benchmark<@%s> @moe128bm_%s" % (name, name[5:]))


def shared_inputs(f, y=None):
    fx = "fixtures/%s" % f
    b = [
        read("h16", fx + "/h16_f16.npy", T["h16"]),
        read("sh", fx + "/s_h_f32.npy", T["sh"]),
        read("mgu", fx + "/mgu_i8.npy", T["mgu"]),
        read("gus", fx + "/gus_f32.npy", T["gus"]),
    ]
    if y:
        b.append(y)
    return b


# launch argument annotations, in the kernel's launch() parameter order
def gu_launch(args_ti, kern, spec, wtypes, ti_type=T["ti"]):
    args = "(index, index, index, index, %s, %s, %s, %s, %s, %s, %s, %s)" % (
        ti_type, T["rm"], T["h16"], T["sh"], T["mgu"], T["mgu"], T["gus"], T["y"])
    return ("  kernel.launch @%s[%s](%%rows, %%k, %%n, %%xrows, %s, %%rm, %%h16, %%sh, "
            "%%mgu, %%mgu, %%gus, %%y) : %s%s" % (kern, spec, args_ti, wtypes, args))


def mat_a(f):
    fx = "fixtures/%s" % f
    body = "\n".join([
        lit("t", C.T),
        lit("mt", C.MAX_TILES),
        read("ids", fx + "/ids_i32.npy", T["ids"]),
        read("info", fx + "/info_i32.npy", T["info"]),
        fill("ti", T["ti"], "0"),
        fill("rm", T["rm"], "-1"),
        fill("pos", T["pos"], "-1"),
        read("ti_ref", fx + "/ref_tile_info_i32.npy", T["ti"]),
        eq("%ti", "%ti_ref", T["ti"]),
        wr("ti", "mat_a_%s_tile_info.npy" % f, T["ti"]),
        wr("rm", "mat_a_%s_rowmap.npy" % f, T["rm"]),
        wr("pos", "mat_a_%s_pos.npy" % f, T["pos"]),
        "  kernel.launch @%s[%%t](%%t, %%mt, %%info, %%ids, %%ti, %%rm, %%pos) "
        ": [index](index, index, %s, %s, %s, %s, %s)" % (
            BT, T["info"], T["ids"], T["ti"], T["rm"], T["pos"]),
    ])
    emit("m128_mat_a_%s" % f, body)


def mat_b(f):
    fx = "fixtures/%s" % f
    body = "\n".join([
        lit("t", C.T),
        lit("mt", C.MAX_TILES),
        read("ids", fx + "/ids_i32.npy", T["ids"]),
        read("info", fx + "/info_i32.npy", T["info"]),
        fill("ti", T["ti"], "0"),
        fill("rm", T["rm"], "-1"),
        fill("pos", T["pos"], "-1"),
        fill("ti128", T["ti128"], "0"),
        fill("cnt128", T["cnt"], "0"),
        fill("ti64s", T["ti64s"], "0"),
        fill("cnt64", T["cnt"], "0"),
        read("ti_a", "mat_a_%s_tile_info.npy" % f, T["ti"]),
        eq("%ti", "%ti_a", T["ti"]),
        read("ti_ref", fx + "/ref_tile_info_i32.npy", T["ti"]),
        eq("%ti", "%ti_ref", T["ti"]),
        read("ti128_ref", fx + "/ref_tile_info128_i32.npy", T["ti128"]),
        eq("%ti128", "%ti128_ref", T["ti128"]),
        read("ti64s_ref", fx + "/ref_tile_info64s_i32.npy", T["ti64s"]),
        eq("%ti64s", "%ti64s_ref", T["ti64s"]),
        read("cnt128_ref", fx + "/ref_cnt128_i32.npy", T["cnt"]),
        eq("%cnt128", "%cnt128_ref", T["cnt"]),
        read("cnt64_ref", fx + "/ref_cnt64_i32.npy", T["cnt"]),
        eq("%cnt64", "%cnt64_ref", T["cnt"]),
        wr("ti", "mat_b_%s_tile_info.npy" % f, T["ti"]),
        wr("rm", "mat_b_%s_rowmap.npy" % f, T["rm"]),
        wr("pos", "mat_b_%s_pos.npy" % f, T["pos"]),
        wr("ti128", "mat_b_%s_tile_info128.npy" % f, T["ti128"]),
        wr("cnt128", "mat_b_%s_cnt128.npy" % f, T["cnt"]),
        wr("ti64s", "mat_b_%s_tile_info64s.npy" % f, T["ti64s"]),
        wr("cnt64", "mat_b_%s_cnt64.npy" % f, T["cnt"]),
        "  kernel.launch @%s[%%t](%%t, %%mt, %%info, %%ids, %%ti, %%rm, %%pos, %%ti128, "
        "%%cnt128, %%ti64s, %%cnt64) : [index](index, index, %s, %s, %s, %s, %s, "
        "%s, %s, %s, %s)" % (
            BT128, T["info"], T["ids"], T["ti"], T["rm"], T["pos"], T["ti128"],
            T["cnt"], T["ti64s"], T["cnt"]),
    ])
    emit("m128_mat_b_%s" % f, body)


def act_a(f):
    body = "\n".join([
        lit("rows", C.MAX_ROWS),
        lit("k", C.NH),
        lit("n", C.NFE),
        lit("xrows", C.T),
        read("ti", "mat_a_%s_tile_info.npy" % f, T["ti"]),
        read("rm", "mat_a_%s_rowmap.npy" % f, T["rm"]),
    ] + shared_inputs(f, fill("y", T["y"], "0.0")) + [
        wr("y", "act_a_%s_y.npy" % f, T["y"]),
        gu_launch("%ti", GU, "%rows, %n", "[index, index]"),
    ])
    emit("m128_act_a_%s" % f, body)


def act_b(f):
    c128, c64 = fixture_cnts(f)
    body = "\n".join([
        lit("rows", C.MAX_ROWS),
        lit("k", C.NH),
        lit("n", C.NFE),
        lit("xrows", C.T),
        lit("cnt128", c128),
        lit("cnt64", c64),
        read("ti128", "mat_b_%s_tile_info128.npy" % f, T["ti128"]),
        read("ti64s", "mat_b_%s_tile_info64s.npy" % f, T["ti64s"]),
        read("rm", "mat_b_%s_rowmap.npy" % f, T["rm"]),
    ] + shared_inputs(f, fill("y", T["y"], "0.0")) + [
        wr("y", "act_b_%s_y.npy" % f, T["y"]),
        gu_launch("%ti128", GU128, "%cnt128, %n", "[index, index]", T["ti128"]),
        gu_launch("%ti64s", GU64, "%cnt64, %n", "[index, index]", T["ti64s"]),
    ])
    emit("m128_act_b_%s" % f, body)


def rs(f, arm):
    yf = "act_%s_%s_y.npy" % (arm, f)
    tif = "mat_%s_%s_tile_info.npy" % (arm, f)
    body = "\n".join([
        lit("rows", C.MAX_ROWS),
        lit("n", C.NFE),
        read("y", yf, T["y"]),
        read("ti", tif, T["ti"]),
        fill("sr", T["sr"], "0.0"),
        fill("a16", T["y16"], "0.0"),
        wr("sr", "rs_%s_%s_srows.npy" % (arm, f), T["sr"]),
        wr("a16", "rs_%s_%s_act16.npy" % (arm, f), T["y16"]),
        "  kernel.launch @%s[%%rows](%%rows, %%n, %%y, %%sr, %%a16, %%ti) "
        ": [index](index, index, %s, %s, %s, %s)" % (RS, T["y"], T["sr"], T["y16"], T["ti"]),
    ])
    emit("m128_rs_%s_%s" % (arm, f), body)


def timing_case(f, suffix, launches, reads):
    body = "\n".join([
        lit("rows", C.MAX_ROWS),
        lit("k", C.NH),
        lit("n", C.NFE),
        lit("xrows", C.T),
    ] + reads + shared_inputs(f, fill("y", T["y"], "0.0")) + launches)
    emit("m128_%s" % suffix, body)


def t_cases(f):
    c128, c64 = fixture_cnts(f)
    # gu (arm A, single dispatch)
    timing_case(f, "gu_%s" % f,
                [gu_launch("%ti", GU, "%rows, %n", "[index, index]")],
                [read("ti", "mat_a_%s_tile_info.npy" % f, T["ti"]),
                 read("rm", "mat_a_%s_rowmap.npy" % f, T["rm"])])
    # pair (arm B, two-launch chain)
    timing_case(f, "pair_%s" % f,
                [gu_launch("%ti128", GU128, "%cnt128, %n", "[index, index]", T["ti128"]),
                 gu_launch("%ti64s", GU64, "%cnt64, %n", "[index, index]", T["ti64s"])],
                [lit("cnt128", c128), lit("cnt64", c64),
                 read("ti128", "mat_b_%s_tile_info128.npy" % f, T["ti128"]),
                 read("ti64s", "mat_b_%s_tile_info64s.npy" % f, T["ti64s"]),
                 read("rm", "mat_b_%s_rowmap.npy" % f, T["rm"])])
    # per-kernel attribution: m128 / s64 alone
    timing_case(f, "m128_%s" % f,
                [gu_launch("%ti128", GU128, "%cnt128, %n", "[index, index]", T["ti128"])],
                [lit("cnt128", c128),
                 read("ti128", "mat_b_%s_tile_info128.npy" % f, T["ti128"]),
                 read("rm", "mat_b_%s_rowmap.npy" % f, T["rm"])])
    timing_case(f, "s64_%s" % f,
                [gu_launch("%ti64s", GU64, "%cnt64, %n", "[index, index]", T["ti64s"])],
                [lit("cnt64", c64),
                 read("ti64s", "mat_b_%s_tile_info64s.npy" % f, T["ti64s"]),
                 read("rm", "mat_b_%s_rowmap.npy" % f, T["rm"])])
    # buckets
    body = "\n".join([
        lit("t", C.T),
        lit("mt", C.MAX_TILES),
        read("ids", "fixtures/%s/ids_i32.npy" % f, T["ids"]),
        read("info", "fixtures/%s/info_i32.npy" % f, T["info"]),
        fill("ti", T["ti"], "0"),
        fill("rm", T["rm"], "-1"),
        fill("pos", T["pos"], "-1"),
        "  kernel.launch @%s[%%t](%%t, %%mt, %%info, %%ids, %%ti, %%rm, %%pos) "
        ": [index](index, index, %s, %s, %s, %s, %s)" % (
            BT, T["info"], T["ids"], T["ti"], T["rm"], T["pos"]),
    ])
    emit("m128_bkta_%s" % f, body)
    body = "\n".join([
        lit("t", C.T),
        lit("mt", C.MAX_TILES),
        read("ids", "fixtures/%s/ids_i32.npy" % f, T["ids"]),
        read("info", "fixtures/%s/info_i32.npy" % f, T["info"]),
        fill("ti", T["ti"], "0"),
        fill("rm", T["rm"], "-1"),
        fill("pos", T["pos"], "-1"),
        fill("ti128", T["ti128"], "0"),
        fill("cnt128", T["cnt"], "0"),
        fill("ti64s", T["ti64s"], "0"),
        fill("cnt64", T["cnt"], "0"),
        "  kernel.launch @%s[%%t](%%t, %%mt, %%info, %%ids, %%ti, %%rm, %%pos, %%ti128, "
        "%%cnt128, %%ti64s, %%cnt64) : [index](index, index, %s, %s, %s, %s, %s, "
        "%s, %s, %s, %s)" % (
            BT128, T["info"], T["ids"], T["ti"], T["rm"], T["pos"], T["ti128"],
            T["cnt"], T["ti64s"], T["cnt"]),
    ])
    emit("m128_bktb_%s" % f, body)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "checks.loom"
    for f in ("f1", "f2"):
        mat_a(f)
        mat_b(f)
        act_a(f)
        act_b(f)
        rs(f, "a")
        rs(f, "b")
        t_cases(f)
    text = "\n".join(cases) + "\n" + "\n".join(benchmarks) + "\n"
    open(out, "w").write(text)
    print("checks written: %d cases, %d benchmarks -> %s" % (len(cases), len(benchmarks), out))


if __name__ == "__main__":
    main()
