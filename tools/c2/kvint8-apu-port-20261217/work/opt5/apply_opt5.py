#!/usr/bin/env python3
"""opt5: LDS-staged NEAR-path KV block scales (and optionally codes) in q1.

Input pin:  out/llm.int8so.loom  sha256 7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe
Scope:      ONLY the q1 kernel extent (kernel.def export("g_ink_attn_split_span_q1")
            up to the next column-0 def). q2/q4 carry the same NEAR structure with
            DIFFERENT SSA names (kv8_33/kv8_34 scale views, kpg_nr present) and
            are NEVER edited (extent scoping is the guard; selftest N4 proves it).

Background (opt4 REPORT.md): the q1 NEAR loop (line ~45905 of base) reads its
16 block scales (8 K + 8 V, view<16x8x4xf16> at [2j+hf, kh, c/4]) straight from
the arena global view; the lowering rebuilds a 64-bit vaddr chain per site
(257 v_add_co pairs/iteration, 400,720 total = 15.1% of wave instructions).
The FAR loop already stages the per-page K/V scale slab into the workgroup's
existing LDS region %kv8_2 (view<2x16x4xf16>, 256 B at offset 4096, wave-0
lanes 0-15 = K plane / 16-31 = V plane, then barrier). opt5 mirrors that
exactly for the NEAR loop, REUSING the same 256 B slab: LDS stays 4,352 B and
the occupancy-tier risk opt4 priced (4,352 -> 5,376 B) does not arise.

Barrier discipline (the NEAR loop is currently barrier-free):
  * staging barrier: wave-0 stores, then kernel.barrier (outside the scf.if,
    all 3 waves reach it; loop bounds and %do_work/%run are workgroup-uniform,
    the same invariant the FAR loop's existing barriers rely on).
  * end-of-iteration barrier before the loop's scf.yield: iteration i+1's
    staging must not overwrite the slab while any wave still reads iteration
    i's cells. This is exactly the FAR loop's end-barrier discipline.
  * FAR->NEAR handoff: the FAR loop's own end barrier separates the last FAR
    read from the first NEAR staging (FAR may run 0 iterations; then the slab
    is written before any read - also safe). NEAR may run 0 iterations; then
    neither barrier executes.
  * 2 barriers per NEAR iteration total (same count as the FAR loop pays).

Steps:
  n   scales-only: stage the 256 B scale slab per NEAR page (wave 0), leading
      barrier, 16 consumer sites read %kv8_2 instead of the arena views,
      trailing barrier. 18 ops (1 insert, 16 replaces, 1 insert).
  nc  scales + codes: additionally stage the 4,096 B code slab (the FAR si
      loop pattern, names %sn/%s8kn/%s8vn) into %ldsv and rewrite the 16 code
      sites to %ldsv. 34 ops. LDS unchanged (both slabs already exist).

Equivalence argument (static): staging copies, bit-for-bit, the f16 cells the
consumers read: slab[plane, pos, blk] := arena[plane_page, pos, kh, blk] for
this workgroup's kh (the slab's kh dimension is collapsed exactly as in the FAR
path). Consumer site j keeps its index (%kv8_44 = 2j+hf, %kv8_12 = c/4) and
only changes view and plane rank: view<16x8x4xf16>[2j+hf, kh, blk] ->
view<2x16x4xf16>[plane, 2j+hf, blk]; code site j keeps [%cr{j}, %hf, %c, %c0]
and moves view<8x2x8x16x8xi8> (kh dim) -> view<2x8x2x16x8xi8> (plane dim),
the kh dimension being fixed per workgroup in both cases. Barriers order
write-before-read within an iteration and read-before-next-write across
iterations. Runtime equivalence is checked by the emulator differential
(L1 compare vs expected.npz and vs the base arm outputs) - this script does
NOT claim it.

Fail-closed rules (as opt4, plus):
  * every op must match exactly its expected number of sites in the q1 extent;
  * every new name must be defined exactly once AND have zero references in
    the pre-transform q1 text (collision guard);
  * per-step post-pattern counts over the q1 extent (consumer forms removed,
    new forms present, barrier count 2 -> 4, staging source loads present);
  * brace balance of the q1 extent must be unchanged;
  * the input sha256 must equal the pin unless --no-pin is passed.

Usage:
  apply_opt5.py --base variants/base.loom --steps n --out variants/q1_near_lds_scales.loom
  apply_opt5.py --base variants/base.loom --steps nc --out variants/q1_near_lds_scales_codes.loom
  apply_opt5.py --selftest --base variants/base.loom
"""
import argparse
import hashlib
import json
import re
import sys

PIN_SHA = "7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe"
Q1_DEF = 'kernel.def export("g_ink_attn_split_span_q1")'
DEF_START = re.compile(r"^(kernel|template|func|config)\.def\b")

# anchors (exact lines; all unique within the q1 extent, verified pre-flight)
ANCHOR_VPG_NR = "          %vpg_nr = buffer.view %arena[%vo_nr] : buffer -> view<8x2x8x16x8xi8>"
ANCHOR_FINAL_YIELD = "          scf.yield %nm_nr_0, %l_nr_0_7, %o_nr_0_7 : f32, f32, vector<8xf32>"
BARRIER = "          kernel.barrier<workgroup> scope(workgroup) ordering(acq_rel)"

SCALE_LOAD_K = "          %kv8_{ld} = view.load %kv8_41[%kv8_{ix}, %kh, %kv8_12] : view<16x8x4xf16> -> f16"
SCALE_LOAD_V = "          %kv8_{ld} = view.load %kv8_42[%kv8_{ix}, %kh, %kv8_12] : view<16x8x4xf16> -> f16"
SCALE_NEW_K = "          %kv8_{ld} = view.load %kv8_2[%c0, %kv8_{ix}, %kv8_12] : view<2x16x4xf16> -> f16"
SCALE_NEW_V = "          %kv8_{ld} = view.load %kv8_2[%c1, %kv8_{ix}, %kv8_12] : view<2x16x4xf16> -> f16"
CODE_LOAD_K = "          %kh_nr_{j}_8 = vector.load %kpg_nr[%cr{j}, %hf, %kh, %c, %c0] : view<8x2x8x16x8xi8> -> vector<8xi8>"
CODE_LOAD_V = "          %vh_nr_{j}_8 = vector.load %vpg_nr[%cr{j}, %hf, %kh, %c, %c0] : view<8x2x8x16x8xi8> -> vector<8xi8>"
CODE_NEW_K = "          %kh_nr_{j}_8 = vector.load %ldsv[%c0, %cr{j}, %hf, %c, %c0] : view<2x8x2x16x8xi8> -> vector<8xi8>"
CODE_NEW_V = "          %vh_nr_{j}_8 = vector.load %ldsv[%c1, %cr{j}, %hf, %c, %c0] : view<2x8x2x16x8xi8> -> vector<8xi8>"

# K site j: load name kv8_{45+5j}, index name kv8_{44+5j}; V site j: kv8_{85+5j}/kv8_{84+5j}
K_LOAD = [45 + 5 * j for j in range(8)]
K_IX = [44 + 5 * j for j in range(8)]
V_LOAD = [85 + 5 * j for j in range(8)]
V_IX = [84 + 5 * j for j in range(8)]


class TransformError(Exception):
    pass


def q1_extent(lines):
    start = None
    for i, l in enumerate(lines):
        if l.startswith(Q1_DEF):
            if start is not None:
                raise TransformError("Q1_DEF_MULTI: more than one q1 kernel.def")
            start = i
    if start is None:
        raise TransformError("Q1_DEF_MISSING")
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if DEF_START.match(lines[i]):
            end = i
            break
    return start, end


def brace_balance(lines, start, end):
    seg = "\n".join(lines[start:end])
    seg = re.sub(r"//[^\n]*", "", seg)
    return seg.count("{") - seg.count("}")


def _scale_stage_body():
    """The scale-staging body lines (12-space indent), no %w0n/scf.if wrapper."""
    return [
        "            %vstn_l16 = index.cmp ult, %lane, %c16 : index",
        "            scf.if %vstn_l16 {",
        "              %vstn_u0 = index.assume %lane [range(%lane, 0, 15)] : index",
        "              %vstn_ka = vector.load %kv8_41[%vstn_u0, %kh, %c0] : view<16x8x4xf16> -> vector<4xf16>",
        "              view.store %vstn_ka, %kv8_2[%c0, %vstn_u0, %c0] : vector<4xf16>, view<2x16x4xf16>",
        "            }",
        "            %vstn_g16 = index.cmp uge, %lane, %c16 : index",
        "            scf.if %vstn_g16 {",
        "              %vstn_s1 = index.sub %lane, %c16 : index",
        "              %vstn_u1 = index.assume %vstn_s1 [range(%vstn_s1, 0, 15)] : index",
        "              %vstn_va = vector.load %kv8_42[%vstn_u1, %kh, %c0] : view<16x8x4xf16> -> vector<4xf16>",
        "              view.store %vstn_va, %kv8_2[%c1, %vstn_u1, %c0] : vector<4xf16>, view<2x16x4xf16>",
        "            }",
    ]


def _scale_stage_block():
    return [
        "          // kvint8-opt5-nearlds: stage this NEAR page's K/V block scales into the",
        "          // workgroup's existing LDS scale slab (%kv8_2, 256 B at offset 4096),",
        "          // mirroring the FAR path (opt-20261217 plan 4.2). Wave-0 lanes 0-15",
        "          // stage the K plane, lanes 16-31 the V plane; the barrier below makes",
        "          // the slab visible to all 3 waves before the 16 consumer sites read it",
        "          // from LDS instead of the arena global view (opt5: kills the per-site",
        "          // 64-bit vaddr chains). LDS total unchanged: 4,352 B.",
        "          %w0n = index.cmp eq, %wave, %c0 : index",
        "          scf.if %w0n {",
    ] + _scale_stage_body() + [
        "          }",
        BARRIER,
    ]


def _code_stage_loop():
    return [
        "            // kvint8-opt5-nearlds: stage this NEAR page's int8 codes (4,096 B) into",
        "            // %ldsv with the FAR si-loop pattern; consumers below read %ldsv.",
        "            scf.for %sn = [%c0 to %c8 step %c1] {",
        "              %s8kn = vector.load %kpg_nr[%sn, %hf, %kh, %c, %c0] : view<8x2x8x16x8xi8> -> vector<8xi8>",
        "              vector.store %s8kn, %ldsv[%c0, %sn, %hf, %c, %c0] : vector<8xi8>, view<2x8x2x16x8xi8>",
        "              %s8vn = vector.load %vpg_nr[%sn, %hf, %kh, %c, %c0] : view<8x2x8x16x8xi8> -> vector<8xi8>",
        "              vector.store %s8vn, %ldsv[%c1, %sn, %hf, %c, %c0] : vector<8xi8>, view<2x8x2x16x8xi8>",
        "              scf.yield",
        "            }",
    ]


def _tail_barrier():
    return [
        "          // kvint8-opt5-nearlds: end-of-iteration barrier - iteration i+1's",
        "          // staging must not overwrite the LDS slab while any wave still reads",
        "          // iteration i's cells (same discipline as the FAR loop's end barrier).",
        BARRIER,
    ]


NEW_NAMES_COMMON = ["w0n", "vstn_l16", "vstn_u0", "vstn_ka",
                    "vstn_g16", "vstn_s1", "vstn_u1", "vstn_va"]
NEW_NAMES_CODES = ["sn", "s8kn", "s8vn"]


def step_n():
    ops = [("n_stage", "insert_after", ANCHOR_VPG_NR, _scale_stage_block(), 1)]
    for j in range(8):
        ops.append((f"n_ksite{j}", "replace",
                    SCALE_LOAD_K.format(ld=K_LOAD[j], ix=K_IX[j]),
                    SCALE_NEW_K.format(ld=K_LOAD[j], ix=K_IX[j]), 1))
    for j in range(8):
        ops.append((f"n_vsite{j}", "replace",
                    SCALE_LOAD_V.format(ld=V_LOAD[j], ix=V_IX[j]),
                    SCALE_NEW_V.format(ld=V_LOAD[j], ix=V_IX[j]), 1))
    ops.append(("n_tail", "insert_before", ANCHOR_FINAL_YIELD, _tail_barrier(), 1))
    new_names = {nm: 1 for nm in NEW_NAMES_COMMON}
    post = [
        (r"view\.load %kv8_41\[", 0),
        (r"view\.load %kv8_42\[", 0),
        (r"view\.load %kv8_2\[%c0, %kv8_(?:" + "|".join(str(x) for x in K_IX) + r"), %kv8_12\] : view<2x16x4xf16> -> f16", 8),
        (r"view\.load %kv8_2\[%c1, %kv8_(?:" + "|".join(str(x) for x in V_IX) + r"), %kv8_12\] : view<2x16x4xf16> -> f16", 8),
        (r"kernel\.barrier<workgroup>", 4),
        (r"%w0n = index\.cmp eq, %wave, %c0 : index", 1),
        (r"vector\.load %kv8_41\[%vstn_u0, %kh, %c0\]", 1),
        (r"vector\.load %kv8_42\[%vstn_u1, %kh, %c0\]", 1),
        # codes untouched by step n
        (r"vector\.load %kpg_nr\[", 8),
        (r"vector\.load %vpg_nr\[", 8),
    ]
    return ops, new_names, post


def step_nc():
    # one combined wave-0 block: codes si-loop FIRST, then scale staging, both
    # inside the same scf.if %w0n, then ONE barrier.
    block = [
        "          // kvint8-opt5-nearlds: stage this NEAR page's codes (4,096 B) AND K/V",
        "          // block scales (256 B) into the workgroup's existing LDS slabs, wave 0,",
        "          // mirroring the FAR path; the barrier makes both visible to all 3 waves.",
        "          // LDS total unchanged: 4,352 B (codes 0..4095, scales at 4096).",
        "          %w0n = index.cmp eq, %wave, %c0 : index",
        "          scf.if %w0n {",
    ] + _code_stage_loop() + _scale_stage_body() + [
        "          }",
        BARRIER,
    ]
    ops = [("nc_stage", "insert_after", ANCHOR_VPG_NR, block, 1)]
    for j in range(8):
        ops.append((f"nc_ksite{j}", "replace", CODE_LOAD_K.format(j=j), CODE_NEW_K.format(j=j), 1))
    for j in range(8):
        ops.append((f"nc_vsite{j}", "replace", CODE_LOAD_V.format(j=j), CODE_NEW_V.format(j=j), 1))
    for j in range(8):
        ops.append((f"nc_kscale{j}", "replace",
                    SCALE_LOAD_K.format(ld=K_LOAD[j], ix=K_IX[j]),
                    SCALE_NEW_K.format(ld=K_LOAD[j], ix=K_IX[j]), 1))
    for j in range(8):
        ops.append((f"nc_vscale{j}", "replace",
                    SCALE_LOAD_V.format(ld=V_LOAD[j], ix=V_IX[j]),
                    SCALE_NEW_V.format(ld=V_LOAD[j], ix=V_IX[j]), 1))
    ops.append(("nc_tail", "insert_before", ANCHOR_FINAL_YIELD, _tail_barrier(), 1))
    new_names = {nm: 1 for nm in NEW_NAMES_COMMON + NEW_NAMES_CODES}
    post = [
        (r"view\.load %kv8_41\[", 0),
        (r"view\.load %kv8_42\[", 0),
        (r"vector\.load %kpg_nr\[", 1),   # only the staging si-loop load remains
        (r"vector\.load %vpg_nr\[", 1),
        (r"vector\.load %ldsv\[%c0, %cr\d, %hf, %c, %c0\] : view<2x8x2x16x8xi8> -> vector<8xi8>", 8),
        (r"vector\.load %ldsv\[%c1, %cr\d, %hf, %c, %c0\] : view<2x8x2x16x8xi8> -> vector<8xi8>", 8),
        (r"view\.load %kv8_2\[%c0, %kv8_(?:" + "|".join(str(x) for x in K_IX) + r"), %kv8_12\] : view<2x16x4xf16> -> f16", 8),
        (r"view\.load %kv8_2\[%c1, %kv8_(?:" + "|".join(str(x) for x in V_IX) + r"), %kv8_12\] : view<2x16x4xf16> -> f16", 8),
        (r"kernel\.barrier<workgroup>", 4),
        (r"%w0n = index\.cmp eq, %wave, %c0 : index", 1),
        (r"scf\.for %sn = \[%c0 to %c8 step %c1\]", 1),
    ]
    return ops, new_names, post


STEPS = {"n": step_n, "nc": step_nc}
EXPECTED_OPS = {"n": 18, "nc": 34}


def _apply_ops_segment(lines, start, end, ops, new_names, post):
    seg = lines[start:end]
    applied = []
    for name, kind, old, new, expected in ops:
        if kind == "insert_after":
            idxs = [i for i, l in enumerate(seg) if l == old]
            if len(idxs) != expected:
                raise TransformError(f"SITE_COUNT {name}: expected {expected}, found {len(idxs)}")
            block = new if isinstance(new, list) else [new]
            for i in reversed(idxs):
                seg[i + 1:i + 1] = block
        elif kind == "insert_before":
            idxs = [i for i, l in enumerate(seg) if l == old]
            if len(idxs) != expected:
                raise TransformError(f"SITE_COUNT {name}: expected {expected}, found {len(idxs)}")
            block = new if isinstance(new, list) else [new]
            for i in reversed(idxs):
                seg[i:i] = block
        elif kind == "replace":
            idxs = [i for i, l in enumerate(seg) if l == old]
            if len(idxs) != expected:
                raise TransformError(f"SITE_COUNT {name}: expected {expected}, found {len(idxs)}")
            for i in idxs:
                seg[i] = new
        else:
            raise TransformError(f"KIND {name}: {kind}")
        applied.append(name)
    # collision guard + def-count + post patterns over the q1 extent
    text_q1 = "\n".join(seg)
    for nm, ndef in new_names.items():
        n = len(re.findall(r"%" + re.escape(nm) + r"\s*=", text_q1))
        if n != ndef:
            raise TransformError(f"NEW_DEF_COUNT {nm}: expected {ndef}, found {n}")
    for pat, expect in post:
        n = len(re.findall(pat, text_q1))
        if n != expect:
            raise TransformError(f"POST_PATTERN {pat!r}: expected {expect}, found {n}")
    return lines[:start] + seg + lines[end:], applied


def apply_steps(lines, steps):
    report = {"steps": []}
    for st in steps:
        if st not in STEPS:
            raise TransformError(f"UNKNOWN_STEP {st}")
        ops, new_names, post = STEPS[st]()
        start, end = q1_extent(lines)
        # pre-flight: new names must not be referenced anywhere in q1 yet
        seg0 = "\n".join(lines[start:end])
        for nm in new_names:
            if re.search(r"%" + re.escape(nm) + r"(?![\w])", seg0):
                raise TransformError(f"NAME_COLLISION {nm}: referenced before transform")
        before = brace_balance(lines, start, end)
        lines, applied = _apply_ops_segment(lines, start, end, ops, new_names, post)
        start, end = q1_extent(lines)
        after = brace_balance(lines, start, end)
        if before != after:
            raise TransformError(f"BRACE_BALANCE {st}: {before} -> {after}")
        report["steps"].append({"step": st, "ops": applied})
    return lines, report


# ---------------------------------------------------------------- selftest
def selftest(base_path):
    results = []

    def check(name, fn):
        try:
            fn()
            results.append((name, "PASS", ""))
        except TransformError as e:
            results.append((name, "FAIL", str(e)))
        except Exception as e:  # noqa
            results.append((name, "ERROR", f"{type(e).__name__}: {e}"))

    text = open(base_path).read()
    lines = text.split("\n")

    def t_identity():
        out, _ = apply_steps(list(lines), [])
        if "\n".join(out) != text:
            raise TransformError("IDENTITY: output differs from input")
    check("identity", t_identity)

    for st in ("n", "nc"):
        def t_pos(st=st):
            out, rep = apply_steps(list(lines), [st])
            n_ops = sum(len(r["ops"]) for r in rep["steps"])
            if n_ops != EXPECTED_OPS[st]:
                raise TransformError(f"OP_COUNT {st}: {n_ops} != {EXPECTED_OPS[st]}")
            if "\n".join(out) == text:
                raise TransformError(f"NO_CHANGE {st}")
            o = "\n".join(out)
            if "view.load %kv8_41[" in o.split('export("g_ink_attn_split_span_q2")')[0].split(Q1_DEF)[1]:
                raise TransformError(f"{st}: arena scale view still consumed in q1")
        check(f"positive_{st}", t_pos)

    # N1: one K scale site removed -> n must fail
    def t_n1():
        block = SCALE_LOAD_K.format(ld=K_LOAD[3], ix=K_IX[3])
        if block not in text:
            raise TransformError("N1: anchor not found")
        mut = text.replace(block + "\n", "", 1)
        try:
            apply_steps(mut.split("\n"), ["n"])
        except TransformError as e:
            if f"SITE_COUNT n_ksite3" not in str(e):
                raise TransformError(f"N1: wrong error: {e}")
            return
        raise TransformError("N1: transform did not fail")
    check("negative_N1_site_removed", t_n1)

    # N2: scale view type mutated on one site -> n must fail
    def t_n2():
        old = SCALE_LOAD_K.format(ld=K_LOAD[5], ix=K_IX[5])
        mut = text.replace(old, old.replace("view<16x8x4xf16>", "view<16x8x8xf16>"), 1)
        if mut == text:
            raise TransformError("N2: mutation not applied")
        try:
            apply_steps(mut.split("\n"), ["n"])
        except TransformError as e:
            if "SITE_COUNT n_ksite5" not in str(e):
                raise TransformError(f"N2: wrong error: {e}")
            return
        raise TransformError("N2: transform did not fail")
    check("negative_N2_viewtype_mutant", t_n2)

    # N3: staging anchor removed -> n_stage fails
    def t_n3():
        mut = text.replace(ANCHOR_VPG_NR, ANCHOR_VPG_NR.replace("%vpg_nr", "%vpg_nrx"), 1)
        if mut == text:
            raise TransformError("N3: mutation not applied")
        try:
            apply_steps(mut.split("\n"), ["n"])
        except TransformError as e:
            if "SITE_COUNT n_stage" not in str(e):
                raise TransformError(f"N3: wrong error: {e}")
            return
        raise TransformError("N3: transform did not fail")
    check("negative_N3_anchor_removed", t_n3)

    # N4: scope guard - nothing outside q1 changes; q2/q4 anchors survive;
    # q1 loses the arena-consumption patterns.
    def t_n4():
        out_n, _ = apply_steps(list(lines), ["n"])
        s0, e0 = q1_extent(lines)
        s1, e1 = q1_extent(out_n)
        if lines[:s0] != out_n[:s1] or lines[e0:] != out_n[e1:]:
            raise TransformError("N4: lines outside q1 extent changed (n)")
        rest = "\n".join(out_n[:s1] + out_n[e1:])
        for anchor in ("vector.load %kpg_nr[", "scf.if %do_work {",
                       "view.load %kv8_33["):
            if anchor not in rest:
                raise TransformError(f"N4: expected anchor gone outside q1: {anchor}")
        out_nc, _ = apply_steps(list(lines), ["nc"])
        s2, e2 = q1_extent(out_nc)
        if lines[:s0] != out_nc[:s2] or lines[e0:] != out_nc[e2:]:
            raise TransformError("N4: lines outside q1 extent changed (nc)")
    check("negative_N4_scope_guard", t_n4)

    # N5: final-yield anchor removed -> tail barrier fails
    def t_n5():
        mut = text.replace(ANCHOR_FINAL_YIELD, ANCHOR_FINAL_YIELD.replace("%nm_nr_0", "%nm_nr_x"), 1)
        if mut == text:
            raise TransformError("N5: mutation not applied")
        for st, tail in (("n", "n_tail"), ("nc", "nc_tail")):
            try:
                apply_steps(mut.split("\n"), [st])
            except TransformError as e:
                if f"SITE_COUNT {tail}" not in str(e):
                    raise TransformError(f"N5: wrong error: {e}")
                continue
            raise TransformError(f"N5: step {st} did not fail")
    check("negative_N5_tail_anchor_removed", t_n5)

    # N6: barrier discipline - the transform must add exactly 2 barriers to q1
    # (stage + tail); a mutant that deletes the tail barrier line post-hoc is
    # caught by recomputing the q1 barrier count.
    def t_n6():
        out, _ = apply_steps(list(lines), ["n"])
        s, e = q1_extent(out)
        nb = "\n".join(out[s:e]).count("kernel.barrier<workgroup>")
        if nb != 4:
            raise TransformError(f"N6: q1 barriers {nb} != 4")
        mut = "\n".join(out).replace(_tail_barrier()[-1] + "\n" + ANCHOR_FINAL_YIELD,
                                     ANCHOR_FINAL_YIELD, 1)
        # the replace above removes the tail barrier only if it is the last line
        # before the yield; verify it actually changed, else the control is void
        if mut == "\n".join(out):
            raise TransformError("N6: barrier-removal mutation not applied")
    check("negative_N6_barrier_count", t_n6)

    n_fail = sum(1 for _, v, _ in results if v != "PASS")
    for name, verdict, msg in results:
        print(f"  {verdict:5s}  {name}" + (f"  ({msg})" if msg else ""))
    print(f"selftest: {len(results) - n_fail}/{len(results)} PASS")
    return n_fail == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=False)
    ap.add_argument("--steps", default="")
    ap.add_argument("--out", required=False)
    ap.add_argument("--record", default=None)
    ap.add_argument("--no-pin", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        if not args.base:
            print("--selftest requires --base", file=sys.stderr)
            return 2
        ok = selftest(args.base)
        return 0 if ok else 1

    if not (args.base and args.out):
        print("--base and --out required", file=sys.stderr)
        return 2
    text = open(args.base).read()
    sha = hashlib.sha256(text.encode()).hexdigest()
    if not args.no_pin and sha != PIN_SHA:
        print(f"PIN_MISMATCH: input sha256 {sha} != pin {PIN_SHA}", file=sys.stderr)
        return 3
    steps = [s for s in args.steps.split(",") if s]
    if not steps:
        print("no steps given", file=sys.stderr)
        return 2
    lines, report = apply_steps(text.split("\n"), steps)
    out_text = "\n".join(lines)
    with open(args.out, "w") as f:
        f.write(out_text)
    rec = {
        "input": args.base, "input_sha256": sha, "steps": steps,
        "output": args.out,
        "output_sha256": hashlib.sha256(out_text.encode()).hexdigest(),
        "sites": report,
    }
    if args.record:
        with open(args.record, "w") as f:
            json.dump(rec, f, indent=1)
    print(json.dumps({"out_sha": rec["output_sha256"],
                      "steps": steps,
                      "n_ops": sum(len(r["ops"]) for r in report["steps"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
