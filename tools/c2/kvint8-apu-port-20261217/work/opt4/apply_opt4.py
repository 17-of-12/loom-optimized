#!/usr/bin/env python3
"""opt4: reduce q1 non-dequant overhead in llm.int8so.loom (scaleout candidate).

Input pin:  out/llm.int8so.loom  sha256 7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe
Scope:      ONLY the q1 kernel extent (kernel.def export("g_ink_attn_split_span_q1")
            up to the next column-0 def). q2/q4 carry byte-identical anchor text but
            are NEVER edited (extent scoping is the guard; selftest N5 proves it).

Steps (each independently applicable, recorded separately):
  p1  FAR-loop pipeline depth 3 -> 1 (controller-provided quick experiment,
      re-verified here; NOT claimed as a new discovery). 1 site.
  s   scale-view flatten: the 16 NEAR scale sites read view<16x8x4xf16> at
      [2j+hf, kh, chunk]; the lowering rebuilds a full 64-bit vaddr chain per
      site (phys<<10, kh<<3, chunk<<1, hf<<6 + 4 add_co pairs each, ~17 instr).
      Replace the two NEAR scale views with flat view<512xf16> at the SAME
      displacements (kv8_39/kv8_40) and index each site with a single
      linear index  lin_j = 64*j + (32*hf + 4*kh + chunk)   (<= 511),
      where the workgroup-invariant base o4_lane is named once (hand-LICM) and
      the per-site delta is a constant add recomputed at the site (keeps
      VGPR liveness at +2; up-front hoisting of all 15 indices would cost ~+14
      and threaten the rounded-96 gate). j=0 uses o4_lane directly.
      19 ops: 1 base insert, 2 view rewrites, 16 site rewrites.
  c   code-view flatten: the 16 NEAR code sites + 2 FAR staging sites read
      view<8x2x8x16x8xi8> at [si, hf, kh, c, 0]; same per-site 64-bit chain
      problem (si<<11, hf<<10, kh<<7, c<<3 + scalar prefixes). Replace with
      flat view<2048x8xi8> at the SAME displacements (ko/vo far+nr) and index
      by group  g = 256*si + (128*hf + 16*kh + c)   (<= 2047, 8-byte groups),
      base o8_lane named once, per-site constant delta recomputed at the site.
      Staging loop computes g once per %si iteration (2 loads share it).
      23 ops: 1 base insert, 4 view rewrites, 2 staging rewrites, 16 NEAR
      rewrites (8 K + 8 V sites; each recomputes its own g with a unique name).

Equivalence argument (static): every replacement preserves the byte offset of
every load exactly. Scale: lin_j*2 + base = (2j+hf)*64 + kh*8 + chunk*2 + base
(element stride 2 B, view<16x8x4xf16> strides 32/4/1). Code: g*8 = si*2048 +
hf*1024 + kh*128 + c*8 (view<8x2x8x16x8xi8> strides 2048/1024/128/8/1, xi8
stride 1). View displacements are unchanged; only the shape metadata and the
index decomposition change. Bounds: lin <= 511 elements (< 512), g <= 2047
groups (< 2048); both fit the flat view extents. Runtime equivalence is then
checked by the emulator differential (L1 compare vs expected.npz and vs the
base arm outputs) - this script does NOT claim it.

Fail-closed rules:
  * every op must match exactly its expected number of sites in the q1 extent;
  * removed names (old views + per-site index chains) must have ZERO residual
    uses in the q1 extent after the step;
  * every new name must be defined exactly once (uses may repeat);
  * brace balance of the q1 extent must be unchanged;
  * the input sha256 must equal the pin unless --no-pin is passed.

Usage:
  apply_opt4.py --base variants/base.loom --steps s --out variants/scaleflat.loom
  apply_opt4.py --selftest
"""
import argparse
import hashlib
import json
import re
import sys

PIN_SHA = "7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe"
Q1_DEF = 'kernel.def export("g_ink_attn_split_span_q1")'
DEF_START = re.compile(r"^(kernel|template|func|config)\.def\b")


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


def apply_ops(lines, ops):
    """ops: list of (name, kind, old, new, expected_count). kind: 'replace'|'insert_after'."""
    out = list(lines)
    for name, kind, old, new, expected in ops:
        idxs = [i for i, l in enumerate(out) if l == old]
        if len(idxs) != expected:
            raise TransformError(
                f"SITE_COUNT {name}: expected {expected}, found {len(idxs)}")
        if kind == "replace":
            for i in idxs:
                out[i] = new
        else:  # insert_after: insert a COPY after every match (each insert independent)
            block = new if isinstance(new, list) else [new]
            for i in reversed(idxs):
                out[i + 1:i + 1] = block
    return out


def residual_check(lines, start, end, removed_names, new_names):
    seg = lines[start:end]
    text = "\n".join(seg)
    bad = []
    for nm in removed_names:
        # count references (%name not part of a longer name)
        n = len(re.findall(r"%" + re.escape(nm) + r"(?![\w])", text))
        if n:
            bad.append(f"RESIDUAL {nm}: {n} refs remain")
    for nm, ndef in new_names.items():
        n = len(re.findall(r"%" + re.escape(nm) + r"\s*=", text))
        if n != ndef:
            bad.append(f"NEW_DEF_COUNT {nm}: expected {ndef} defs, found {n}")
    if bad:
        raise TransformError("; ".join(bad))


def brace_balance(lines, start, end):
    seg = "\n".join(lines[start:end])
    # strip // comments before counting (Loom comments may carry braces)
    seg = re.sub(r"//[^\n]*", "", seg)
    return seg.count("{") - seg.count("}")


# ---------------------------------------------------------------- step builders
def step_p1():
    ops = [(
        "p1_pdepth", "replace",
        "          %sp_pdepth = index.constant 3 : index",
        "          %sp_pdepth = index.constant 1 : index",
        1,
    )]
    removed, new_names = [], {}
    return ops, removed, new_names


def step_s():
    ops = []
    # 1. hoisted base, inserted at the top of the do_work block (8-space indent)
    base = [
        "        // kvint8-opt4-scaleflat: named workgroup-invariant linear base for the",
        "        // flat page-scale views: o4_lane = 32*hf + 4*kh + chunk (hand-LICM).",
        "        %o4_c32 = index.constant 32 : index",
        "        %o4_c64 = index.constant 64 : index",
        "        %o4_c128 = index.constant 128 : index",
        "        %o4_c192 = index.constant 192 : index",
        "        %o4_c256 = index.constant 256 : index",
        "        %o4_c320 = index.constant 320 : index",
        "        %o4_c384 = index.constant 384 : index",
        "        %o4_c448 = index.constant 448 : index",
        "        %o4_s32 = index.mul %hf, %o4_c32 : index",
        "        %o4_k4 = index.mul %kh, %c4 : index",
        "        %o4_sk = index.add %o4_s32, %o4_k4 : index",
        "        %o4_lane = index.add %o4_sk, %kv8_12 : index",
    ]
    ops.append(("s_base", "insert_after", "      scf.if %do_work {", base, 1))
    # 2. flat views at the SAME displacements
    ops.append(("s_view_k", "replace",
                "          %kv8_41 = buffer.view %arena[%kv8_39] : buffer -> view<16x8x4xf16>",
                "          %o4_sflat = buffer.view %arena[%kv8_39] : buffer -> view<512xf16>", 1))
    ops.append(("s_view_v", "replace",
                "          %kv8_42 = buffer.view %arena[%kv8_40] : buffer -> view<16x8x4xf16>",
                "          %o4v_flat = buffer.view %arena[%kv8_40] : buffer -> view<512xf16>", 1))
    removed = ["kv8_41", "kv8_42"]
    new_names = {"o4_c32": 1, "o4_c64": 1, "o4_c128": 1, "o4_c192": 1,
                 "o4_c256": 1, "o4_c320": 1, "o4_c384": 1, "o4_c448": 1,
                 "o4_s32": 1, "o4_k4": 1, "o4_sk": 1, "o4_lane": 1,
                 "o4_sflat": 1, "o4v_flat": 1}
    # 3. the 16 sites (8 K on kv8_41, 8 V on kv8_42); cr{j}, chain kv8_{43+5j}/kv8_{44+5j}
    #    Each site recomputes its own linear index (unique name, single def, low
    #    liveness): K site j -> %o4_lk{j}, V site j -> %o4_lv{j}.
    for j in range(8):
        cmul, cadd = 43 + 5 * j, 44 + 5 * j
        cload = 45 + 5 * j
        # K site j
        old_k = (
            f"          %kv8_{cmul} = index.mul %cr{j}, %kv8_9 : index\n"
            f"          %kv8_{cadd} = index.add %kv8_{cmul}, %hf : index\n"
            f"          %kv8_{cload} = view.load %kv8_41[%kv8_{cadd}, %kh, %kv8_12] : view<16x8x4xf16> -> f16"
        )
        if j == 0:
            new_k = f"          %kv8_{cload} = view.load %o4_sflat[%o4_lane] : view<512xf16> -> f16"
        else:
            new_k = (
                f"          %o4_lk{j} = index.add %o4_lane, %o4_c{64 * j} : index\n"
                f"          %kv8_{cload} = view.load %o4_sflat[%o4_lk{j}] : view<512xf16> -> f16"
            )
            new_names[f"o4_lk{j}"] = 1
        ops.append((f"s_ksite{j}", "replace_block", old_k, new_k, 1))
        removed += [f"kv8_{cmul}", f"kv8_{cadd}"]
        # V site j
        vmul, vadd, vload = 83 + 5 * j, 84 + 5 * j, 85 + 5 * j
        old_v = (
            f"          %kv8_{vmul} = index.mul %cr{j}, %kv8_9 : index\n"
            f"          %kv8_{vadd} = index.add %kv8_{vmul}, %hf : index\n"
            f"          %kv8_{vload} = view.load %kv8_42[%kv8_{vadd}, %kh, %kv8_12] : view<16x8x4xf16> -> f16"
        )
        if j == 0:
            new_v = f"          %kv8_{vload} = view.load %o4v_flat[%o4_lane] : view<512xf16> -> f16"
        else:
            new_v = (
                f"          %o4_lv{j} = index.add %o4_lane, %o4_c{64 * j} : index\n"
                f"          %kv8_{vload} = view.load %o4v_flat[%o4_lv{j}] : view<512xf16> -> f16"
            )
            new_names[f"o4_lv{j}"] = 1
        ops.append((f"s_vsite{j}", "replace_block", old_v, new_v, 1))
        removed += [f"kv8_{vmul}", f"kv8_{vadd}"]
    return ops, removed, new_names


def step_c():
    ops = []
    base = [
        "        // kvint8-opt4-codeflat: named workgroup-invariant group base for the",
        "        // flat page-code views: o8_lane = 128*hf + 16*kh + c (hand-LICM).",
        "        %o8_c128 = index.constant 128 : index",
        "        %o8_c256 = index.constant 256 : index",
        "        %o8_c512 = index.constant 512 : index",
        "        %o8_c768 = index.constant 768 : index",
        "        %o8_c1024 = index.constant 1024 : index",
        "        %o8_c1280 = index.constant 1280 : index",
        "        %o8_c1536 = index.constant 1536 : index",
        "        %o8_c1792 = index.constant 1792 : index",
        "        %o8_h128 = index.mul %hf, %o8_c128 : index",
        "        %o8_k16 = index.mul %kh, %c16 : index",
        "        %o8_hk = index.add %o8_h128, %o8_k16 : index",
        "        %o8_lane = index.add %o8_hk, %c : index",
    ]
    ops.append(("c_base", "insert_after", "      scf.if %do_work {", base, 1))
    # view rewrites (same displacements)
    ops.append(("c_view_knr", "replace",
                "          %kpg_nr = buffer.view %arena[%ko_nr] : buffer -> view<8x2x8x16x8xi8>",
                "          %o8_kflat = buffer.view %arena[%ko_nr] : buffer -> view<2048x8xi8>", 1))
    ops.append(("c_view_vnr", "replace",
                "          %vpg_nr = buffer.view %arena[%vo_nr] : buffer -> view<8x2x8x16x8xi8>",
                "          %o8_vflat = buffer.view %arena[%vo_nr] : buffer -> view<2048x8xi8>", 1))
    ops.append(("c_view_kfar", "replace",
                "          %kpg_far = buffer.view %arena[%ko_far] : buffer -> view<8x2x8x16x8xi8>",
                "          %o8_kfar = buffer.view %arena[%ko_far] : buffer -> view<2048x8xi8>", 1))
    ops.append(("c_view_vfar", "replace",
                "          %vpg_far = buffer.view %arena[%vo_far] : buffer -> view<8x2x8x16x8xi8>",
                "          %o8_vfar = buffer.view %arena[%vo_far] : buffer -> view<2048x8xi8>", 1))
    # FAR staging loads (si loop): g computed once per si iteration, shared by K+V
    old_s8k = "              %s8k = vector.load %kpg_far[%si, %hf, %kh, %c, %c0] : view<8x2x8x16x8xi8> -> vector<8xi8>"
    new_s8k = ("              %o8_gsi = index.mul %si, %o8_c256 : index\n"
               "              %o8_g = index.add %o8_gsi, %o8_lane : index\n"
               "              %s8k = vector.load %o8_kfar[%o8_g, %c0] : view<2048x8xi8> -> vector<8xi8>")
    ops.append(("c_stage_k", "replace_block", old_s8k, new_s8k, 1))
    old_s8v = "              %s8v = vector.load %vpg_far[%si, %hf, %kh, %c, %c0] : view<8x2x8x16x8xi8> -> vector<8xi8>"
    new_s8v = "              %s8v = vector.load %o8_vfar[%o8_g, %c0] : view<2048x8xi8> -> vector<8xi8>"
    ops.append(("c_stage_v", "replace_block", old_s8v, new_s8v, 1))
    removed = ["kpg_nr", "vpg_nr", "kpg_far", "vpg_far"]
    new_names = {"o8_c128": 1, "o8_c256": 1, "o8_c512": 1, "o8_c768": 1,
                 "o8_c1024": 1, "o8_c1280": 1, "o8_c1536": 1, "o8_c1792": 1,
                 "o8_h128": 1, "o8_k16": 1, "o8_hk": 1, "o8_lane": 1,
                 "o8_kflat": 1, "o8_vflat": 1, "o8_kfar": 1, "o8_vfar": 1,
                 "o8_gsi": 1, "o8_g": 1}
    # NEAR sites: 8 K (kh_nr_j) + 8 V (vh_nr_j); per-site g recomputed (low liveness),
    # unique names: K site j -> %o8_gk{j}, V site j -> %o8_gv{j}.
    for j in range(8):
        gk = "%o8_lane" if j == 0 else f"%o8_gk{j}"
        gv = "%o8_lane" if j == 0 else f"%o8_gv{j}"
        pre_k = "" if j == 0 else f"          %o8_gk{j} = index.add %o8_lane, %o8_c{256 * j} : index\n"
        pre_v = "" if j == 0 else f"          %o8_gv{j} = index.add %o8_lane, %o8_c{256 * j} : index\n"
        old_k = f"          %kh_nr_{j}_8 = vector.load %kpg_nr[%cr{j}, %hf, %kh, %c, %c0] : view<8x2x8x16x8xi8> -> vector<8xi8>"
        new_k = f"{pre_k}          %kh_nr_{j}_8 = vector.load %o8_kflat[{gk}, %c0] : view<2048x8xi8> -> vector<8xi8>"
        ops.append((f"c_ksite{j}", "replace_block", old_k, new_k, 1))
        old_v = f"          %vh_nr_{j}_8 = vector.load %vpg_nr[%cr{j}, %hf, %kh, %c, %c0] : view<8x2x8x16x8xi8> -> vector<8xi8>"
        new_v = f"{pre_v}          %vh_nr_{j}_8 = vector.load %o8_vflat[{gv}, %c0] : view<2048x8xi8> -> vector<8xi8>"
        ops.append((f"c_vsite{j}", "replace_block", old_v, new_v, 1))
        if j:
            new_names[f"o8_gk{j}"] = 1
            new_names[f"o8_gv{j}"] = 1
    return ops, removed, new_names


STEPS = {"p1": step_p1, "s": step_s, "c": step_c}


def apply_steps(lines, steps):
    report = {"steps": []}
    for st in steps:
        if st not in STEPS:
            raise TransformError(f"UNKNOWN_STEP {st}")
        ops, removed, new_names = STEPS[st]()
        start, end = q1_extent(lines)
        before = brace_balance(lines, start, end)
        # ops carry multi-line old text -> handle via replace_block on joined segment
        lines, rep = _apply_ops_segment(lines, start, end, ops, removed, new_names)
        start, end = q1_extent(lines)
        after = brace_balance(lines, start, end)
        if before != after:
            raise TransformError(f"BRACE_BALANCE {st}: {before} -> {after}")
        report["steps"].append(rep)
    return lines, report


def _apply_ops_segment(lines, start, end, ops, removed, new_names):
    seg = lines[start:end]
    report = {"ops": []}
    for name, kind, old, new, expected in ops:
        if kind == "replace_block":
            # multi-line exact block replace; match on joined text
            old_lines = old.split("\n")
            hits = []
            for i in range(len(seg) - len(old_lines) + 1):
                if seg[i:i + len(old_lines)] == old_lines:
                    hits.append(i)
            if len(hits) != expected:
                raise TransformError(f"SITE_COUNT {name}: expected {expected}, found {len(hits)}")
            new_lines = new.split("\n")
            for i in reversed(hits):
                seg[i:i + len(old_lines)] = new_lines
        elif kind == "replace":
            idxs = [i for i, l in enumerate(seg) if l == old]
            if len(idxs) != expected:
                raise TransformError(f"SITE_COUNT {name}: expected {expected}, found {len(idxs)}")
            for i in idxs:
                seg[i] = new
        else:  # insert_after
            idxs = [i for i, l in enumerate(seg) if l == old]
            if len(idxs) != expected:
                raise TransformError(f"SITE_COUNT {name}: expected {expected}, found {len(idxs)}")
            block = new if isinstance(new, list) else [new]
            for i in reversed(idxs):
                seg[i + 1:i + 1] = block
        report["ops"].append(name)
    # residual + new-def checks over the whole file (q2/q4 carry some removed names
    # legitimately - check within the q1 extent only)
    text_q1 = "\n".join(seg)
    for nm in removed:
        n = len(re.findall(r"%" + re.escape(nm) + r"(?![\w])", text_q1))
        if n:
            raise TransformError(f"RESIDUAL {nm}: {n} refs remain in q1")
    for nm, ndef in new_names.items():
        n = len(re.findall(r"%" + re.escape(nm) + r"\s*=", text_q1))
        if n != ndef:
            raise TransformError(f"NEW_DEF_COUNT {nm}: expected {ndef}, found {n}")
    return lines[:start] + seg + lines[end:], report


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

    # identity: no steps -> byte-identical
    def t_identity():
        out, _ = apply_steps(list(lines), [])
        if "\n".join(out) != text:
            raise TransformError("IDENTITY: output differs from input")
    check("identity", t_identity)

    # positive: each step applies with expected counts and changes the text
    for st in ("p1", "s", "c", "all"):
        def t_pos(st=st):
            steps = ["p1", "s", "c"] if st == "all" else [st]
            out, rep = apply_steps(list(lines), steps)
            n_ops = sum(len(r["ops"]) for r in rep["steps"])
            expected_ops = {"p1": 1, "s": 19, "c": 23, "all": 43}[st]
            if n_ops != expected_ops:
                raise TransformError(f"OP_COUNT {st}: {n_ops} != {expected_ops}")
            if "\n".join(out) == text:
                raise TransformError(f"NO_CHANGE {st}")
            # rank-2 view loads must carry exactly 2 offsets (SUBRANGE/001 guard)
            for l in out:
                if "view<2048x8xi8> -> vector<8xi8>" in l:
                    if not re.search(r"\[%\w+, %c0\] : view<2048x8xi8>", l):
                        raise TransformError(f"RANK2_OFFSETS: {l.strip()[:80]}")
        check(f"positive_{st}", t_pos)

    # N1: pdepth value mutated -> p1 must fail
    def t_n1():
        mut = text.replace("          %sp_pdepth = index.constant 3 : index",
                           "          %sp_pdepth = index.constant 4 : index", 1)
        if mut == text:
            raise TransformError("N1: mutation not applied")
        try:
            apply_steps(mut.split("\n"), ["p1"])
        except TransformError as e:
            if "SITE_COUNT p1_pdepth" not in str(e):
                raise TransformError(f"N1: wrong error: {e}")
            return
        raise TransformError("N1: transform did not fail")
    check("negative_N1_pdepth_mutant", t_n1)

    # N2: one K scale site removed -> s must fail
    def t_n2():
        block = ("          %kv8_58 = index.mul %cr3, %kv8_9 : index\n"
                 "          %kv8_59 = index.add %kv8_58, %hf : index\n"
                 "          %kv8_60 = view.load %kv8_41[%kv8_59, %kh, %kv8_12] : view<16x8x4xf16> -> f16\n")
        if block not in text:
            raise TransformError("N2: anchor block not found in base")
        mut = text.replace(block, "", 1)
        try:
            apply_steps(mut.split("\n"), ["s"])
        except TransformError as e:
            if "SITE_COUNT s_ksite3" not in str(e):
                raise TransformError(f"N2: wrong error: {e}")
            return
        raise TransformError("N2: transform did not fail")
    check("negative_N2_site_removed", t_n2)

    # N3: code view type mutated -> c must fail
    def t_n3():
        mut = text.replace(
            "          %kpg_nr = buffer.view %arena[%ko_nr] : buffer -> view<8x2x8x16x8xi8>",
            "          %kpg_nr = buffer.view %arena[%ko_nr] : buffer -> view<8x2x8x16x8xi16>", 1)
        if mut == text:
            raise TransformError("N3: mutation not applied")
        try:
            apply_steps(mut.split("\n"), ["c"])
        except TransformError as e:
            if "SITE_COUNT c_view_knr" not in str(e):
                raise TransformError(f"N3: wrong error: {e}")
            return
        raise TransformError("N3: transform did not fail")
    check("negative_N3_viewtype_mutant", t_n3)

    # N4: do_work anchor removed -> base insert fails (both s and c)
    def t_n4():
        mut = text.replace("      scf.if %do_work {", "      scf.if %do_workx {", 1)
        if mut == text:
            raise TransformError("N4: mutation not applied")
        for st in ("s", "c"):
            try:
                apply_steps(mut.split("\n"), [st])
            except TransformError as e:
                if "SITE_COUNT" not in str(e):
                    raise TransformError(f"N4: wrong error: {e}")
                continue
            raise TransformError(f"N4: step {st} did not fail")
    check("negative_N4_anchor_removed", t_n4)

    # N5: scope guard - the transform must not touch a single line outside the
    # q1 extent, and q2/q4 anchor text must survive byte-identical.
    def t_n5():
        out, _ = apply_steps(list(lines), ["p1", "s", "c"])
        s0, e0 = q1_extent(lines)
        s1, e1 = q1_extent(out)
        if lines[:s0] != out[:s1] or lines[e0:] != out[e1:]:
            raise TransformError("N5: lines outside q1 extent changed")
        # q2/q4 still carry the original anchor lines (proving scoping, not luck)
        q2q4 = "\n".join(out[s1:e1])
        for anchor in ("view.load %kv8_41[", "vector.load %kpg_nr[",
                       "vector.load %kpg_far["):
            if anchor in q2q4:
                raise TransformError(f"N5: q1-only pattern leaked into extent: {anchor}")
        rest = "\n".join(out[:s1] + out[e1:])
        for anchor in ("vector.load %kpg_nr[", "vector.load %kpg_far["):
            if anchor not in rest:
                raise TransformError(f"N5: expected anchor still present outside q1: {anchor}")
    check("negative_N5_scope_guard", t_n5)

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
