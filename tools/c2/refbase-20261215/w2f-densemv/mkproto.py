#!/usr/bin/env python3
"""mkproto.py — build the 5-tensor attention-projection group prototype for OUR program.

Source of truth (read-only): tmp/from-tmp-20261210/feat/casper-deployed.loom (sha256 pinned below).
Extracted verbatim: the two inline helpers the mv kernel calls (g_store_row :305, g_q8_0_icodes :543)
and the whole g_mv_q8_0_k2304_t4_q8_r1 kernel body (:965-1276). The ONLY edits are (a) the launch
signature grows from one weight/output pair to five of each and (b) an entry-time tensor selector
that maps workgroup.id<y> -> (weight buffer, output buffer, row base, row count), the same
compare/select shape the reference uses (tmp/ref-r9700/program/kernel/dense/gemv.loom:262-283).
No arithmetic inside the row loop is touched, so the fused kernel must reproduce the five separate
launches bit-for-bit.

Writes proto_group.loom; prints how many edits applied. Fails loudly if a pattern is not unique.
"""
import hashlib, os, sys

SRC = "/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "proto_group.loom")
PIN = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"

lines = open(SRC).read().split("\n")
sha = hashlib.sha256("\n".join(lines).encode()).hexdigest()
assert sha == PIN, f"casper-deployed.loom changed: {sha} != {PIN}"


def grab(a, b, want_first):
    """a,b are 1-based inclusive line numbers; assert the first line matches."""
    assert want_first in lines[a - 1], (a, lines[a - 1][:80])
    return "\n".join(lines[a - 1:b])


store = grab(305, 321, "@g_store_row")
icodes = grab(543, 552, "@g_q8_0_icodes")
body = grab(965, 1276, 'kernel.def export("g_mv_q8_0_k2304_t4_q8_r1")')

# ---- def / launch signature -------------------------------------------------
old_def = 'kernel.def export("g_mv_q8_0_k2304_t4_q8_r1") @g_mv_q8_0_k2304_t4_q8_r1(%n: index, %tokens: index) {'
new_def = 'kernel.def export("g_mv_q8_0_attngrp5_t4_q8_r1") @g_mv_q8_0_attngrp5_t4_q8_r1(%rows_total: index, %tokens: index) {'
assert body.count(old_def) == 1
body = body.replace(old_def, new_def)

old_grid = "  %row_groups = index.div %n, %rows_per : index"
new_grid = "  %row_groups = index.div %rows_total, %rows_per : index"
assert body.count(old_grid) == 1
body = body.replace(old_grid, new_grid)

old_launch = ("} launch(%n_arg: index, %tokens_arg: index, %accumulate: i32, %x: buffer, "
              "%w: buffer, %y: buffer) {")
new_launch = ("} launch(%rows_total_arg: index, %tokens_arg: index, %accumulate: i32, %x: buffer,\n"
              "         %w_q: buffer, %w_rel: buffer, %w_gate: buffer, %w_k: buffer, %w_v: buffer,\n"
              "         %o_q: buffer, %o_rel: buffer, %o_gate: buffer, %o_k: buffer, %o_v: buffer) {")
assert body.count(old_launch) == 1
body = body.replace(old_launch, new_launch)

# ---- per-workgroup tensor selection ----------------------------------------
old_head = ("  %n = index.assume %n_arg [range(%n_arg, 1, 262144), multiple_of(%n_arg, 1)] : index\n"
            "  %tokens = index.assume %tokens_arg [range(%tokens_arg, 1, 8192)] : index")
new_head = """  // Row boundaries of the group: q 3072, rel 384, gate 3072, k 1024, v 1024 = 8576 (the same
  // total the reference's group_plan uses, gemv.loom:203). Boundaries are compile-time constants
  // here because our dispatch is fully unrolled per step; the reference must compute them at
  // runtime because one kernel serves prefill grids too.
  %c3072 = index.constant 3072 : index
  %c384 = index.constant 384 : index
  %c1024 = index.constant 1024 : index
  %b1 = index.constant 3072 : index
  %b2 = index.constant 3456 : index
  %b3 = index.constant 6528 : index
  %b4 = index.constant 7552 : index
  %tokens = index.assume %tokens_arg [range(%tokens_arg, 1, 8192)] : index"""
assert body.count(old_head) == 1
body = body.replace(old_head, new_head)

# selector goes right after we know which workgroup we are; the body's later
# "%row_base = index.mul %group_id, %rows_per" is replaced by "row_base = wg - base".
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
  %row_base0 = index.sub %group_id, %base : index
  // The verifier cannot see that a selected workgroup is >= its own tensor's base; assert it.
  %row_base = index.assume %row_base0 [range(%row_base0, 0, 262143)] : index"""
assert body.count(old_row) == 1
body = body.replace(old_row, new_row)

hdr = f"""// PROTO-GROUP: generated by mkproto.py from casper-deployed.loom (sha256 {PIN[:16]}...).
// 5 attention projections (q, rel, gate, k, v) of one visit in ONE launch, one workgroup per
// output row of any tensor, our existing 96-lane / 72-block / 4-token-column body unchanged.
// NOT a deployment artifact: it exists to prove the design compiles on hrx-loom 0.3.0 gfx1201
// and to read its register/occupancy cost against the single-tensor kernel it replaces.

"""
open(OUT, "w").write(hdr + store + "\n\n" + icodes + "\n\n" + body + "\n")
print("wrote", OUT, len(open(OUT).read().split("\n")), "lines")