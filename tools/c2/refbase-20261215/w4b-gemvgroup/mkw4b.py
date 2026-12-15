#!/usr/bin/env python3
"""mkw4b.py — W4-B: the COMPLETE gemv group fusion (both arms) on a copy of our monolith.

Lane W4-B, 2026-12-15. Reads (READ ONLY):
    /home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom
Writes:
    w4b-gemvgroup/casper-deployed.w4b.loom        the edited copy (the patch target)
    w4b-gemvgroup/attngrp8_standalone.loom        the fused kernel alone (compile iteration)

What it builds
--------------
One new exported kernel `g_ink_attngrp8_t4_q8_r1` covering ONE visit's eight attention-input
projections in ONE launch, the reference's shape (tmp/ref-r9700/program/kernel/dense/gemv.loom:236
`@inkling_gemv_attn_group`: one uniform branch on the workgroup index + select chains):

  q8 arm   (wg_y < 8576):  q 3072 | rel 384 | gate 3072 | k 1024 | v 1024
             body VERBATIM from g_mv_q8_0_k2304_t4_q8_r1 (:965-1276) + the W2-F selector
             (w2f-densemv/mkproto.py) + an activation-origin select chain (xq_a/xq_k/xq_v).
  bf16 arm (wg_y >= 8576): sink 24 | k_conv 32 | v_conv 32
             body from g_ink_bf16_proj (:19360-19422) remapped from a (token_tile, row) grid
             to the (token_group, row) grid: one workgroup per (tensor row, 4-token column
             group); same weight load, same extf, same dotf<reassoc|contract>, same
             kernel.workgroup.reduce<addf>, same store guard.

Grid: workgroups(ceil(tokens/4), rows_total, 1) x 96 lanes; rows_total = 8600 (SWA visit) or
8664 (global visit: + k_conv/v_conv). One kernel definition, two grid values — the same
trick the reference uses with conv_on (hooks_dense.loom:250/:256), here compile-time because
our dispatch is unrolled per step.

Dispatch edits — ALL inside @llm_advance (lines 50837..66598). @llm_verify (66599..) is
deliberately NOT touched: the W2-F census (240 t4 launches/step) binds to @llm_advance only.
Per visit N (0..47):
  a. q/gate block: the non-single le4 branch's two t4 launches -> ONE fused launch.
  b. k/v block:    the non-single le4 branch's two t4 launches -> comment (fused covers them).
  c. rel block:    the le4 branch's t4 launch -> comment (fused covers it).
  d. sink launch:  wrapped in `scf.if %w4sep_N` (runs only when t==1 or t>4; for 2<=t<=4 the
                   fused launch already wrote sink_buf).
  e. conv visits (the 8 FULL visits, a subset of the 32 visits whose k/v read %hk16q/%hv16q):
     the two conv launches wrapped in the same `scf.if %w4sep_N`, and the %wkcp_N/%wvcp_N
     parameter bindings moved up to before the q/gate block (the fused launch consumes them;
     they are used nowhere else — asserted).
  f. two constants near %nSINK/%nDYN: %nGRPS = 8600, %nGRPG = 8664.

Visit properties are extracted from the launch lines themselves (k-activation buffer for the
q8 arm's activation origins; presence of the %wkcp_N binding for the conv tensors), never
assumed from the FULL/SWA header — the two classifications differ (24 loop-layer visits are
SWA yet read %hk16q). The header is only cross-checked for the visit number and for
conv_visit == FULL.

Every substitution asserts its expected count and fails loudly otherwise.
"""
import hashlib, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = "/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom"
OUT = os.path.join(HERE, "casper-deployed.w4b.loom")
STANDALONE = os.path.join(HERE, "attngrp8_standalone.loom")
PIN = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"

lines = open(SRC).read().split("\n")
sha = hashlib.sha256("\n".join(lines).encode()).hexdigest()
assert sha == PIN, f"monolith changed: {sha} != {PIN}"

def grab(a, b, want_first):
    """1-based inclusive; assert the first line contains want_first."""
    assert want_first in lines[a - 1], (a, lines[a - 1][:80])
    return "\n".join(lines[a - 1:b])

# ---------------------------------------------------------------- extraction
store = grab(305, 321, "@g_store_row")
icodes = grab(543, 552, "@g_q8_0_icodes")
t4 = grab(965, 1276, 'kernel.def export("g_mv_q8_0_k2304_t4_q8_r1")')
bf16 = grab(19360, 19423, 'kernel.def export("g_ink_bf16_proj")')

# ------------------------------------------------- q8 arm from the t4 body
# Take the launch part of the t4 kernel (everything from "} launch(" on).
li = t4.index("} launch(")
t4_launch = t4[li:]
assert t4_launch.rstrip().endswith("kernel.return\n}") or t4_launch.rstrip().endswith("kernel.return\n}"), t4_launch[-40:]

old_launch = ("} launch(%n_arg: index, %tokens_arg: index, %accumulate: i32, %x: buffer, "
              "%w: buffer, %y: buffer) {")
new_launch = ("} launch(%rows_total_arg: index, %tokens_arg: index, %accumulate: i32,\n"
              "         %xq_a: buffer, %xq_k: buffer, %xq_v: buffer,\n"
              "         %xf_a: buffer, %xf_k: buffer, %xf_v: buffer, %info: buffer,\n"
              "         %w_q: buffer, %w_rel: buffer, %w_gate: buffer, %w_k: buffer, %w_v: buffer,\n"
              "         %w_sink: buffer, %w_kc: buffer, %w_vc: buffer,\n"
              "         %o_q: buffer, %o_rel: buffer, %o_gate: buffer, %o_k: buffer, %o_v: buffer,\n"
              "         %o_sink: buffer, %o_kc: buffer, %o_vc: buffer) {")
assert t4_launch.count(old_launch) == 1
q8_arm = t4_launch.replace(old_launch, new_launch)

old_head = ("  %n = index.assume %n_arg [range(%n_arg, 1, 262144), multiple_of(%n_arg, 1)] : index\n"
            "  %tokens = index.assume %tokens_arg [range(%tokens_arg, 1, 8192)] : index")
new_head = """  // q8 arm row boundaries (compile-time; our dispatch is unrolled per step):
  //   q [0,3072) | rel [3072,3456) | gate [3456,6528) | k [6528,7552) | v [7552,8576)
  %c3072 = index.constant 3072 : index
  %c384 = index.constant 384 : index
  %c1024 = index.constant 1024 : index
  %b1 = index.constant 3072 : index
  %b2 = index.constant 3456 : index
  %b3 = index.constant 6528 : index
  %b4 = index.constant 7552 : index
  %tokens = index.assume %tokens_arg [range(%tokens_arg, 1, 8192)] : index"""
assert q8_arm.count(old_head) == 1
q8_arm = q8_arm.replace(old_head, new_head)

old_row = "  %row_base = index.mul %group_id, %rows_per : index"
new_row = """  %lt1 = index.cmp ult, %group_id, %b1 : index
  %lt2 = index.cmp ult, %group_id, %b2 : index
  %lt3 = index.cmp ult, %group_id, %b3 : index
  %lt4 = index.cmp ult, %group_id, %b4 : index
  %base4 = scf.select %lt4, %b3, %b4 : index
  %base3 = scf.select %lt3, %b2, %base4 : index
  %base2 = scf.select %lt2, %b1, %base3 : index
  %base = scf.select %lt1, %c0, %base2 : index
  %wt4 = scf.select %lt4, %w_k, %w_v : buffer
  %wt3 = scf.select %lt3, %w_gate, %wt4 : buffer
  %wt2 = scf.select %lt2, %w_rel, %wt3 : buffer
  %w = scf.select %lt1, %w_q, %wt2 : buffer
  %ot4 = scf.select %lt4, %o_k, %o_v : buffer
  %ot3 = scf.select %lt3, %o_gate, %ot4 : buffer
  %ot2 = scf.select %lt2, %o_rel, %ot3 : buffer
  %y = scf.select %lt1, %o_q, %ot2 : buffer
  %nt4 = scf.select %lt4, %c1024, %c1024 : index
  %nt3 = scf.select %lt3, %c3072, %nt4 : index
  %nt2 = scf.select %lt2, %c384, %nt3 : index
  %n_sel = scf.select %lt1, %c3072, %nt2 : index
  %n = index.assume %n_sel [range(%n_sel, 1, 262144)] : index
  // activation origin: q/rel/gate read column a, k reads column k, v reads column v
  %xt4 = scf.select %lt4, %xq_k, %xq_v : buffer
  %xt3 = scf.select %lt3, %xq_a, %xt4 : buffer
  %xt2 = scf.select %lt2, %xq_a, %xt3 : buffer
  %xa = scf.select %lt1, %xq_a, %xt2 : buffer
  %row_base0 = index.sub %group_id, %base : index
  // The verifier cannot see that a selected workgroup is >= its own tensor's base; assert it.
  %row_base = index.assume %row_base0 [range(%row_base0, 0, 262143)] : index"""
assert q8_arm.count(old_row) == 1
q8_arm = q8_arm.replace(old_row, new_row)

# the activation views read the SELECTED packed-q8 buffer, not a single %x
for old, new in [
    ("  %xq_view = buffer.view %x[%zero] : buffer -> view<[%tokens]x72x8xi32>",
     "  %xq_view = buffer.view %xa[%zero] : buffer -> view<[%tokens]x72x8xi32>"),
    ("  %xm_view = buffer.view %x[%xm_off] : buffer -> view<[%tokens]x72x2xf32>",
     "  %xm_view = buffer.view %xa[%xm_off] : buffer -> view<[%tokens]x72x2xf32>"),
]:
    assert q8_arm.count(old) == 1, old
    q8_arm = q8_arm.replace(old, new)

# the views must come AFTER the selector that binds %xa; move the 4-line view block down
view_block = ("  %xq_view = buffer.view %xa[%zero] : buffer -> view<[%tokens]x72x8xi32>\n"
              "  %xm_k = index.constant 2304 : offset\n"
              "  %xm_off = index.scale %tokens, %xm_k : index, offset -> offset\n"
              "  %xm_view = buffer.view %xa[%xm_off] : buffer -> view<[%tokens]x72x2xf32>\n")
assert q8_arm.count(view_block) == 1
q8_arm = q8_arm.replace(view_block, "")
anchor = "  %xa = scf.select %lt1, %xq_a, %xt2 : buffer\n"
assert q8_arm.count(anchor) == 1
q8_arm = q8_arm.replace(anchor, anchor + view_block)

# strip the trailing kernel.return + closing brace: the fused kernel returns once, after both arms
q8_arm = q8_arm.rstrip()
assert q8_arm.endswith("kernel.return\n}"), q8_arm[-30:]
q8_arm = q8_arm[: -len("kernel.return\n}")].rstrip() + "\n"

# strip the launch signature (the fused template carries it) — keep the body only
sig_end = q8_arm.index("%o_vc: buffer) {") + len("%o_vc: buffer) {")
q8_arm = q8_arm[sig_end:]

# drop the bindings the common prologue already provides (nested redefinitions are not needed)
for dup in [
    "  %group_id = kernel.workgroup.id<y> : index\n",
    "  %tgroup_id = kernel.workgroup.id<x> : index\n",
    "  %workitem_id = kernel.workitem.id<x> : index\n",
    "  %workitem = index.assume %workitem_id [range(%workitem_id, 0, 95)] : index\n",
    "  %zero = index.constant 0 : offset\n",
    "  %c0 = index.constant 0 : index\n",
    "  %c1 = index.constant 1 : index\n",
    "  %zero_f = scalar.constant 0.0 : f32\n",
    "  %zero32 = vector.splatf 0.0 : vector<32xf32>\n",
]:
    assert q8_arm.count(dup) == 1, f"dup-binding not found: {dup!r}"
    q8_arm = q8_arm.replace(dup, "", 1)

# ------------------------------------------------------------- bf16 arm
# Same body as g_ink_bf16_proj (:19360-19422), remapped to the fused (token_group, row) grid.
bf16_arm = """  // bf16 arm: sink [8576,8600) | k_conv [8600,8632) | v_conv [8632,8664).
  // Body from g_ink_bf16_proj (:19360): same weight view<[%n]x72x32xbf16> + extf, same
  // activation view<[%tokens]x72x32xf32>, same vector.dotf<reassoc|contract>, same
  // kernel.workgroup.reduce<addf> over 96 lanes (72 active), same store under the info
  // live flag. The original grid was (token_tile of 32, row); here it is (token_group of 4,
  // row): for tokens <= 4 both maps put every live token in workgroup x = 0, so each
  // (row, token) output is produced by the identical instruction sequence.
  %c24 = index.constant 24 : index
  %c32 = index.constant 32 : index
  %c4 = index.constant 4 : index
  %cHG = index.constant 72 : index
  %c8600 = index.constant 8600 : index
  %c8632 = index.constant 8632 : index
  %lt5 = index.cmp ult, %group_id, %c8600 : index
  %lt6 = index.cmp ult, %group_id, %c8632 : index
  %base_b = scf.select %lt6, %c8600, %c8632 : index
  %base = scf.select %lt5, %c8576, %base_b : index
  %row_base0 = index.sub %group_id, %base : index
  %row_base = index.assume %row_base0 [range(%row_base0, 0, 127)] : index
  %wt6 = scf.select %lt6, %w_kc, %w_vc : buffer
  %w = scf.select %lt5, %w_sink, %wt6 : buffer
  %ot6 = scf.select %lt6, %o_kc, %o_vc : buffer
  %y = scf.select %lt5, %o_sink, %ot6 : buffer
  %xt6 = scf.select %lt6, %xf_k, %xf_v : buffer
  %xf = scf.select %lt5, %xf_a, %xt6 : buffer
  %nt = scf.select %lt5, %c24, %c32 : index
  %n = index.assume %nt [range(%nt, 1, 128)] : index
  %row = index.assume %row_base [lt(%row_base, %n)] : index
  %token0 = index.mul %tgroup_id, %c4 : index
  %ok = index.cmp ult, %workitem, %cHG : index
  %c0_i32 = scalar.constant 0 : i32
  %wf = scf.if %ok -> (vector<32xf32>) {
    %g = index.assume %workitem [range(%workitem, 0, 71)] : index
    %wv = buffer.view %w[%zero] : buffer -> view<[%n]x72x32xbf16>
    %wb = vector.load %wv[%row, %g, %c0] : view<[%n]x72x32xbf16> -> vector<32xbf16>
    %wfv = vector.extf %wb : vector<32xbf16> to vector<32xf32>
    scf.yield %wfv : vector<32xf32>
  } else {
    scf.yield %zero32 : vector<32xf32>
  }
  %iv = buffer.view %info[%zero] : buffer -> view<[%tokens]x4xi32>
  %xv = buffer.view %xf[%zero] : buffer -> view<[%tokens]x72x32xf32>
  %ov = buffer.view %y[%zero] : buffer -> view<[%tokens]x[%n]xf32>
  %is_t0 = index.cmp eq, %workitem, %c0 : index
  scf.for %dt = [%c0 to %c4 step %c1] {
    %tok_raw = index.add %token0, %dt : index
    %tok_ok = index.cmp ult, %tok_raw, %tokens : index
    scf.if %tok_ok {
      %tok = index.assume %tok_raw [lt(%tok_raw, %tokens)] : index
      %lv32 = view.load %iv[%tok, 2] : view<[%tokens]x4xi32> -> i32
      %live = scalar.cmpi ne, %lv32, %c0_i32 : i32
      scf.if %live {
        %part = scf.if %ok -> (f32) {
          %g = index.assume %workitem [range(%workitem, 0, 71)] : index
          %xg = vector.load %xv[%tok, %g, %c0] : view<[%tokens]x72x32xf32> -> vector<32xf32>
          %d = vector.dotf<reassoc|contract> %wf, %xg, %zero_f : vector<32xf32>, vector<32xf32>, f32
          scf.yield %d : f32
        } else {
          scf.yield %zero_f : f32
        }
        %tot = kernel.workgroup.reduce<addf> %part : f32
        scf.if %is_t0 {
          view.store %tot, %ov[%tok, %row] : f32, view<[%tokens]x[%n]xf32>
        }
      }
    }
  }
"""

# ------------------------------------------------------------- the fused kernel
fused = f"""kernel.def export("g_ink_attngrp8_t4_q8_r1") @g_ink_attngrp8_t4_q8_r1(%rows_total: index, %tokens: index) {{
  %c1 = index.constant 1 : index
  %lanes = index.constant 96 : index
  %rows_per = index.constant 1 : index
  %tg = index.constant 4 : index
  %tg_less = index.constant 3 : index
  %row_groups = index.div %rows_total, %rows_per : index
  %tg_pad = index.add %tokens, %tg_less : index
  %token_groups = index.div %tg_pad, %tg : index
  kernel.launch.config workgroups(%token_groups, %row_groups, %c1) workgroup_size(%lanes, %c1, %c1) : index
}} launch(%rows_total_arg: index, %tokens_arg: index, %accumulate: i32,
         %xq_a: buffer, %xq_k: buffer, %xq_v: buffer,
         %xf_a: buffer, %xf_k: buffer, %xf_v: buffer, %info: buffer,
         %w_q: buffer, %w_rel: buffer, %w_gate: buffer, %w_k: buffer, %w_v: buffer,
         %w_sink: buffer, %w_kc: buffer, %w_vc: buffer,
         %o_q: buffer, %o_rel: buffer, %o_gate: buffer, %o_k: buffer, %o_v: buffer,
         %o_sink: buffer, %o_kc: buffer, %o_vc: buffer) {{
  // W4-B: one visit's eight attention-input projections in one launch.
  //   q8 arm   wg_y <  8576: q 3072 | rel 384 | gate 3072 | k 1024 | v 1024   (Q8_0 weights)
  //   bf16 arm wg_y >= 8576: sink 24 | k_conv 32 | v_conv 32                   (BF16 weights)
  // rows_total = 8600 (SWA visit, no conv tensors) or 8664 (global visit). The branch below
  // is uniform per workgroup; %wtype is a compile-time constant inside each arm, exactly the
  // reference's construction (ref-r9700 gemv.loom:257-283).
  %tokens = index.assume %tokens_arg [range(%tokens_arg, 1, 8192)] : index
  %group_id = kernel.workgroup.id<y> : index
  %tgroup_id = kernel.workgroup.id<x> : index
  %workitem_id = kernel.workitem.id<x> : index
  %workitem = index.assume %workitem_id [range(%workitem_id, 0, 95)] : index
  %zero = index.constant 0 : offset
  %c0 = index.constant 0 : index
  %c1 = index.constant 1 : index
  %c8576 = index.constant 8576 : index
  %zero_f = scalar.constant 0.0 : f32
  %zero32 = vector.splatf 0.0 : vector<32xf32>
  %is_q8 = index.cmp ult, %group_id, %c8576 : index
  scf.if %is_q8 {{
{q8_arm}  }} else {{
{bf16_arm}  }}
  kernel.return
}}
"""

hdr = f"""// W4-B fused attention-projection group, extracted from casper-deployed.loom (sha256 {PIN[:16]}...).
// Standalone compile-iteration copy: helpers + the fused kernel only. The deployment patch is
// casper-deployed.w4b.loom (same kernel, dispatch rewired in @llm_advance).

"""
open(STANDALONE, "w").write(hdr + store + "\n\n" + icodes + "\n\n" + fused)

# ------------------------------------------------------------- dispatch rewrite
R1A, R1B = 50837, 66598  # @llm_advance region, 1-based inclusive
region = lines[R1A - 1:R1B]

def ridx(pat, what, expect=1):
    """find regex matches in region; assert count; return 0-based indices"""
    hits = [i for i, l in enumerate(region) if re.search(pat, l)]
    assert len(hits) == expect, f"{what}: expected {expect}, found {len(hits)}"
    return hits

def ridx01(pat, what):
    """find 0 or 1 matches (for property detection); return 0-based index or None"""
    hits = [i for i, l in enumerate(region) if re.search(pat, l)]
    assert len(hits) <= 1, f"{what}: expected at most 1, found {len(hits)}"
    return hits[0] if hits else None

# (f) constants after %nDYN in region 1
ndyn = ridx(r"^  %nDYN = index\.constant 32 : index$", "%nDYN", 1)[0]
region[ndyn + 1:ndyn + 1] = [
    "  %nGRPS = index.constant 8600 : index  // W4-B fused group grid y: q+rel+gate+k+v+sink",
    "  %nGRPG = index.constant 8664 : index  // W4-B fused group grid y: + k_conv + v_conv",
]

edits = 0
for N in range(48):
    global_visit = None  # (superseded by kv_own / conv_visit below)
    # ---- locate the five t4 launches of visit N
    q_l, = ridx(rf"kernel\.launch @g_mv_q8_0_k2304_t4_q8_r1\[%nQ, %t\]\(%nQ, %t, %zero_i32, %h16q, %wq_{N}, %q\)", f"q t4 v{N}")
    gate_l, = ridx(rf"kernel\.launch @g_mv_q8_0_k2304_t4_q8_r1\[%nQ, %t\]\(%nQ, %t, %zero_i32, %h16q, %wg_{N}, %gate\)", f"gate t4 v{N}")
    assert gate_l == q_l + 1, f"visit {N}: gate launch not adjacent to q launch"
    k_l, = ridx(rf"kernel\.launch @g_mv_q8_0_k2304_t4_q8_r1\[%nKV, %t\]\(%nKV, %t, %zero_i32, %(hk16q|h16q), %wk_{N}, %k_raw\)", f"k t4 v{N}")
    v_l, = ridx(rf"kernel\.launch @g_mv_q8_0_k2304_t4_q8_r1\[%nKV, %t\]\(%nKV, %t, %zero_i32, %(hv16q|h16q), %wv_{N}, %v_raw\)", f"v t4 v{N}")
    # SWA visits pack k+v in one block (adjacent); global visits give each its own block.
    # The substitution below is per-line either way; only the order is checked here.
    if k_l > v_l:
        raise AssertionError(f"visit {N}: v launch before k launch")
    r_l, = ridx(rf"kernel\.launch @g_mv_q8_0_k2304_t4_q8_r1\[%nR, %t\]\(%nR, %t, %zero_i32, %h16q, %wr_{N}, %r_buf\)", f"rel t4 v{N}")
    # visit properties, both extracted from the launch lines themselves:
    #   kv_own:   k/v read their own normalised activations (%hk16q/%hv16q) — 32 of 48 visits
    #   conv:     the visit has k_conv/v_conv bf16 projections (the 8 FULL visits) — subset of kv_own
    k_act = re.search(r"%zero_i32, (%hk16q|%h16q), %wk_", region[k_l]).group(1)
    v_act = re.search(r"%zero_i32, (%hv16q|%h16q), %wv_", region[v_l]).group(1)
    kv_own = k_act == "%hk16q"
    assert kv_own == (v_act == "%hv16q"), f"visit {N}: k/v activation origins disagree"
    conv_visit = ridx01(rf"^  %wkcp_{N} = command\.parameter", f"wkcp decl v{N}") is not None
    assert not conv_visit or kv_own, f"visit {N}: conv visit without own k/v norm"
    # cross-check the visit number against the step header above this visit
    head = None
    for i in range(q_l, -1, -1):
        m = re.search(r"==== step (\d+) \(phys blk\.\d+, pass -?\d+, (FULL|SWA),", region[i])
        if m:
            head = m
            break
    assert head is not None and int(head.group(1)) == N, f"visit {N}: header mismatch {head}"
    assert (head.group(2) == "FULL") == conv_visit, f"visit {N}: header/conv disagree"

    # ---- (e) conv visits: move the conv parameter bindings up, before block1's scf.if %gemm
    if conv_visit:
        wkcp_l, = ridx(rf"^  %wkcp_{N} = command\.parameter", f"wkcp decl v{N}")
        wvcp_l, = ridx(rf"^  %wvcp_{N} = command\.parameter", f"wvcp decl v{N}")
        conv_params = [region[wkcp_l], region[wvcp_l]]
        del region[max(wkcp_l, wvcp_l)]
        del region[min(wkcp_l, wvcp_l)]
        # walk back from the q launch to block1's visit-level "scf.if %gemm {"
        g_i = None
        for i in range(q_l, -1, -1):
            if region[i] == "  scf.if %gemm {":
                g_i = i
                break
        assert g_i is not None, f"visit {N}: block1 gemm scf.if not found"
        region[g_i:g_i] = conv_params
        q_l += len(conv_params); gate_l += len(conv_params)
        k_l += len(conv_params); v_l += len(conv_params); r_l += len(conv_params)
        edits += 2

    # ---- (e) conv launches wrapped (conv visits) — BOTTOM-UP order so that
    # indices found above stay valid while earlier (smaller-index) sites are edited.
    if conv_visit:
        kcv_l, = ridx(rf"^  kernel\.launch @g_ink_bf16_proj\[%t, %nDYN\]\(%t, %nDYN, %info, %hk, %wkcp_{N}, %dyn_k\)", f"kc v{N}")
        vcv_l, = ridx(rf"^  kernel\.launch @g_ink_bf16_proj\[%t, %nDYN\]\(%t, %nDYN, %info, %hv, %wvcp_{N}, %dyn_v\)", f"vc v{N}")
        assert vcv_l == kcv_l + 1, f"visit {N}: conv launches not adjacent"
        kc_line, vc_line = region[kcv_l], region[vcv_l]
        region[kcv_l:vcv_l + 1] = [
            f"  scf.if %w4sep_{N} {{  // W4-B: t==1 or t>4; for 2<=t<=4 the fused group wrote dyn_k/dyn_v",
            kc_line,
            vc_line,
            "  }",
        ]

    # ---- (d) sink launch wrapped in scf.if %w4sep_N
    sink_l, = ridx(rf"^  kernel\.launch @g_ink_bf16_proj\[%t, %nSINK\]\(%t, %nSINK, %info, %h, %wsink_{N}, %sink_buf\)", f"sink v{N}")
    sink_line = region[sink_l]
    wrap = [
        f"  %w4c1_{N} = index.constant 1 : index",
        f"  %w4c4_{N} = index.constant 4 : index",
        f"  %w4gt1_{N} = index.cmp ugt, %t, %w4c1_{N} : index",
        f"  %w4le4_{N} = index.cmp ule, %t, %w4c4_{N} : index",
        f"  %w4fused_{N} = scalar.andi %w4gt1_{N}, %w4le4_{N} : i1",
        f"  %w4true_{N} = scalar.constant true : i1",
        f"  %w4sep_{N} = scalar.xori %w4fused_{N}, %w4true_{N} : i1",
        f"  scf.if %w4sep_{N} {{  // W4-B: t==1 or t>4; for 2<=t<=4 the fused group wrote sink_buf",
        sink_line,
        "  }",
    ]
    region[sink_l:sink_l + 1] = wrap

    # ---- (c) rel t4 -> comment
    region[r_l:r_l + 1] = [
        "          // W4-B: rel of the 2<=t<=4 band is computed by the fused group launch above.",
    ]

    # ---- (b) k and v t4 launches -> comments (per-line; global visits keep them in
    # separate blocks, SWA visits adjacent — bottom-up keeps indices valid)
    region[v_l:v_l + 1] = [
        "          // W4-B: v of the 2<=t<=4 band is computed by the fused group launch above.",
    ]
    region[k_l:k_l + 1] = [
        "          // W4-B: k of the 2<=t<=4 band is computed by the fused group launch above;",
        "          // the single-token arm below is unchanged.",
    ]

    # ---- (a) fused launch replaces the q+gate t4 pair
    grp = "nGRPG" if conv_visit else "nGRPS"
    xq_k, xq_v = ("%hk16q", "%hv16q") if kv_own else ("%h16q", "%h16q")
    if conv_visit:
        xf_k, xf_v = "%hk", "%hv"
        w_kc, w_vc, o_kc, o_vc = f"%wkcp_{N}", f"%wvcp_{N}", "%dyn_k", "%dyn_v"
        tensors = "q, rel, gate, k, v + sink, k_conv, v_conv"
    else:
        xf_k = xf_v = "%h"
        w_kc = w_vc = f"%wsink_{N}"    # never selected: grid y ends at the sink end (8600)
        o_kc = o_vc = "%sink_buf"      # never stored: same reason
        tensors = "q, rel, gate, k, v + sink"
    args = (f"%{grp}, %t, %zero_i32, %h16q, {xq_k}, {xq_v}, %h, {xf_k}, {xf_v}, %info, "
            f"%wq_{N}, %wr_{N}, %wg_{N}, %wk_{N}, %wv_{N}, %wsink_{N}, {w_kc}, {w_vc}, "
            f"%q, %r_buf, %gate, %k_raw, %v_raw, %sink_buf, {o_kc}, {o_vc}")
    # launch type annotations: activations/outputs are plain buffers (command-side alloca),
    # weights are the typed views command.parameter binds — the launch coerces view -> buffer
    # exactly as the existing t4 launches do (:51115 passes view<7520256xi8> into %w: buffer).
    w_types = ["view<7520256xi8>", "view<940032xi8>", "view<7520256xi8>",
               "view<2506752xi8>", "view<2506752xi8>", "view<110592xi8>"]
    w_types += ["view<147456xi8>", "view<147456xi8>"] if conv_visit else ["view<110592xi8>", "view<110592xi8>"]
    types = "[index, index](index, index, i32, " + ", ".join(["buffer"] * 7 + w_types + ["buffer"] * 8) + ")"
    fused_line = (f"          // W4-B: {tensors} of this visit in ONE launch"
                  f" (was 5 separate g_mv_q8_0_k2304_t4_q8_r1 + bf16 proj launch(es)).\n"
                  f"          kernel.launch @g_ink_attngrp8_t4_q8_r1[%{grp}, %t]({args}) : {types}")
    region[q_l:gate_l + 1] = [fused_line]

# sanity: counts after rewrite
txt = "\n".join(region)
assert txt.count("kernel.launch @g_ink_attngrp8_t4_q8_r1") == 48, txt.count("attngrp8")
assert txt.count("kernel.launch @g_mv_q8_0_k2304_t4_q8_r1") == 0
assert txt.count("g_ink_bf16_proj[%t, %nSINK]") == 48
assert txt.count("g_ink_bf16_proj[%t, %nDYN]") == 16
assert txt.count("scf.if %w4sep_") == 48 + 8  # sink wrap + conv wrap x8

# ------------------------------------------------------------- assemble output
out_lines = lines[:R1A - 1] + region + lines[R1B:]
# insert the fused kernel after g_ink_bf16_proj's closing brace (original line 19423 = '}')
assert out_lines[19422] == "}", repr(out_lines[19422])
assert 'kernel.def export("g_ink_bf16_proj")' in out_lines[19359]
ins = 19423  # 0-based index of the line after '}'
out_lines[ins:ins] = ["", fused.rstrip("\n"), ""]
open(OUT, "w").write("\n".join(out_lines))

print(f"edits: {edits} conv-param moves; 48 fused launches; wrote {OUT}")
print(f"output lines: {len(out_lines)} (input {len(lines)})")
print(f"wrote {STANDALONE}")