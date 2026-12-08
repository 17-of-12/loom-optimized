#!/usr/bin/env python3
"""KV address-path union analysis (kv-path-gates lane, 2026-12-07).

Reads the `--all-constructs` census rows (scripts/refusal-census.py, lean-kernel)
over the deployed APU program (sha256 c8ab834b...) and produces:

  1. the union of the 9 `@g_kv_offset8` caller kernels and the 13 kernels on
     the fp8 KV surface (NOTES.md §7 of apu-kv-fp4-20261207) -- recomputed
     from the program here, fail-closed against the recorded lists;
  2. the per-kernel construct table (first gate marked);
  3. the inverted construct -> kernels table, with the per-kernel computation
     of "becomes bindable if this construct alone were accepted";
  4. the exact minimal-set search (2^13 kernel-subset enumeration: S unlocks
     K iff refused-constructs(K) subseteq S);
  5. the honest classification of every distinct refused construct, against
     the model facts read off the verifier tree (Index: Model.lean:57-68;
     Binary = add/sub/mul/max: Model.lean:77-81; DTYPES: loom.py:66;
     buffer.view offset-0 rule: loom.py buffer_view; loaded-address wall:
     loom.py index_cast + Indirect.lean:3-7).

Run:  python3 union_analysis.py <all-constructs.json> <llm.loom>
"""
import importlib.util
import itertools
import json
import re
import sys

CENSUS = "/home/user/projects/lean-kernel/scripts/refusal-census.py"
PROGRAM_SHA_PREFIX = "c8ab834b"

# --- the recorded sets, asserted against a recomputation from the program ---
CALLERS_9 = {
    "g_ink_attention_flash2_ts2", "g_ink_sconv1_dyn_kv_prep_store",
    "g_ink_kv_prep_store", "g_ink_attn_split", "g_ink_attn_direct",
    "g_ink_attn_split_span", "g_ink_attention_flash2_partial",
    "g16_ink_attn_split_listed", "g_ink_kv_prep_store_lv",
}
FP8_13 = {
    "g_ink_attention_flash2_partial", "g_ink_attention_flash2_ts2",
    "g_ink_attn_split", "g_ink_attn_split_span", "g16_ink_attn_split_listed",
    "g_ink_attn_direct", "g_ink_kv_prep_store", "g_ink_kv_prep_store_lv",
    "g_ink_sconv1_dyn_kv_prep_store", "g_ink_attn_split_span_q1",
    "g_ink_attn_split_span_q2", "g_ink_attn_split_span_q4",
    "g_ink_attention_flash2_far",
}

# --- honest classification of every distinct refused construct in the union.
# class vocabulary:
#   reader-only   expressible in the existing model algebra; the work is a
#                 reader table + emitter (measured cost ~0: z axis 25061c0,
#                 lane.id 2867838, scale/madd b07577b, splat/defarg 3ef1727/
#                 c72c960 -- none moved the elaboration budget; the +0.3%
#                 precedent 610000->612000 is the index.min/max class, i.e.
#                 NEW Index constructors, which none of these are)
#   machine-model new constructor / new type / new semantics; carries the
#                 measured precedent where one exists, else "not measured"
#   impossible    needs an extension the programme does not have -- excluded
#                 from the plan by name (loaded addresses as indices;
#                 cross-lane ops)
#   unknown       neither table and no model site found -- named, not guessed
REFINE = {
    # -- the addresser entry itself ---------------------------------------
    "func.call": ("reader-only",
                  "inlining the callee is the fix the census already names; "
                  "NOTE: for the 9 callers this only moves the wall INTO the "
                  "inlined body, whose loaded-address wall remains"),
    # -- scalar arithmetic over the existing Expr.bin ----------------------
    "scalar.addf": ("reader-only", "Expr.bin add exists (Model.lean:77-81, applyBinary :209)"),
    "scalar.mulf": ("reader-only", "Expr.bin mul exists"),
    "scalar.subf": ("reader-only", "Expr.bin sub exists"),
    "scalar.maxnumf": ("reader-only", "Expr.bin max exists"),
    "scalar.divf": ("machine-model",
                    "Binary has NO div (Model.lean:77-81: add/sub/mul/max); "
                    "census READER_ONLY_OPS lists it -- divergence, reported"),
    "scalar.minnumf": ("machine-model",
                       "Binary has NO min; census READER_ONLY_OPS lists it -- "
                       "divergence, reported"),
    # -- integer scalar ops -------------------------------------------------
    "scalar.addi": ("reader-only", "same constructors as addf over the int instance"),
    "scalar.subi": ("reader-only", "same constructors as subf over the int instance"),
    "scalar.andi": ("machine-model", "no bitwise op in Binary/Ops; not measured"),
    "scalar.xori": ("machine-model", "no bitwise op in Binary/Ops; not measured"),
    "scalar.ori": ("machine-model", "no bitwise op in Binary/Ops; not measured"),
    # -- comparisons ---------------------------------------------------------
    "scalar.cmpi": ("machine-model",
                    "Value-level predicate; the model's Predicate is over Index "
                    "only (Model.lean:70-74); precedent: none measured"),
    "scalar.cmpf": ("machine-model", "as scalar.cmpi, float instance"),
    # -- transcendentals: no model semantics at all -------------------------
    "scalar.expf": ("machine-model",
                    "no exp in Ops; also a numerics-fidelity decision "
                    "(docs/02 section 4 fail-closed list)"),
    "scalar.exp2f": ("machine-model", "as scalar.expf; census: neither table"),
    "scalar.rsqrtf": ("machine-model", "no rsqrt in Ops"),
    "scalar.sqrtf": ("machine-model", "no sqrt in Ops"),
    "scalar.logisticf": ("machine-model", "no logistic in Ops"),
    # -- conversions ----------------------------------------------------------
    "vector.fptrunc": ("machine-model",
                       "the fp8 device path (vector.fptrunc, 121-186 sites); "
                       "no conversion op in the model; f8E4M3 values carry no "
                       "numerical claim (loom.py docstring, docs/02 section 4); "
                       "census: neither table (scalar.fptrunc is listed, the "
                       "vector form is not)"),
    "vector.extf": ("machine-model",
                    "f16<->f32 width extension; no conversion op in the model; "
                    "census: neither table"),
    "vector.bitcast": ("machine-model", "census MACHINE_OPS"),
    # -- vector lane-wise forms of the scalar ops above ----------------------
    "vector.mulf": ("reader-only", "lane-wise lowering of scalar.mulf; the reader "
                                   "already lowers vector load/store to contiguous "
                                   "scalar accesses"),
    "vector.addf": ("reader-only", "lane-wise scalar.addf"),
    "vector.subf": ("reader-only", "lane-wise scalar.subf"),
    "vector.fmaf": ("reader-only", "lane-wise; fma has no single model op -- "
                                   "lowering is mul+add per lane (not measured)"),
    "vector.splat": ("reader-only",
                     "the operand form: repeat one named element N times; the "
                     "reader's vector value IS a list of element names"),
    "vector.extract": ("reader-only", "pick one element name (list representation)"),
    "vector.from_elements": ("reader-only", "build the element-name list"),
    "vector.reduce": ("reader-only", "sequential scalar ops over the element list"),
    "vector.select": ("unknown",
                      "census READER_ONLY_OPS lists it, but no select site exists "
                      "in the bounded model (machine.py/ir.py/Model.lean); sites "
                      "exist only in the other verifier developments "
                      "(collective/rotary/silu) -- divergence, reported"),
    "vector.addi": ("unknown", "lane-wise int op; census: neither table"),
    "vector.cmpi": ("unknown", "lane-wise predicate; census: neither table"),
    "vector.andi": ("unknown", "lane-wise bitwise; census: neither table"),
    "vector.ori": ("unknown", "lane-wise bitwise; census: neither table"),
    "vector.expf": ("machine-model", "lane-wise scalar.expf"),
    "vector.exp2f": ("machine-model", "lane-wise scalar.exp2f; census: neither table"),
    "vector.logisticf": ("machine-model", "lane-wise scalar.logisticf"),
    "vector.iota": ("machine-model", "no lane-index producer in the model; "
                                     "census: neither table"),
    "vector.interleave": ("machine-model", "lane permutation; no model "
                                           "representation; census: neither table"),
    # -- control flow ----------------------------------------------------------
    "scf.for": ("reader-only",
                "census READER_ONLY_OPS; the machine executes a translated "
                "straight-line program -- loops unroll at translation"),
    "scf.if": ("unknown",
               "the gate here is the ASSIGNMENT/value form (`%x = scf.if %c -> "
               "(types) { scf.yield } else { ... }`, e.g. sconv1's kv reload); "
               "the statement form is accepted (STMT_OPS). The value form is in "
               "neither census table; the model has no branch-value construct "
               "(Model.lean Instr has no conditional; machine.py runs a "
               "straight-line per-thread program)"),
    "scf.if-else": ("reader-only", "the scf.if sibling; census READER_ONLY_OPS "
                                   "(scf.if itself landed)"),
    "scf.yield": ("unknown", "census: neither table; the value-carrying sibling "
                             "of the assignment-form scf.if above"),
    "scf.select": ("unknown",
                   "census READER_ONLY_OPS, but no select site in the bounded "
                   "model -- divergence, reported"),
    # -- sync / memory ----------------------------------------------------------
    "buffer.alloca": ("reader-only",
                      "the machine has the shared space (machine.py location() "
                      "else-branch; Model.lean location .shared)"),
    "kernel.barrier": ("reader-only",
                       "Cut has warp/block/grid (Model.lean Cut); census "
                       "READER_ONLY_OPS"),
    # -- collectives / MMA: cross-lane, the model is per-thread ---------------
    "kernel.subgroup.reduce": ("impossible",
                               "cross-lane: the bounded model is per-thread with "
                               "no lane communication; developments exist in the "
                               "verifier tree (Collective.lean, DownReduction.lean) "
                               "but are NOT the loom reader's machine"),
    "kernel.subgroup.shuffle": ("impossible", "as kernel.subgroup.reduce"),
    "kernel.subgroup.broadcast": ("impossible", "as kernel.subgroup.reduce"),
    "kernel.subgroup.vote.any": ("impossible",
                                 "as kernel.subgroup.reduce; census: neither table"),
    "vector.mma": ("impossible",
                   "MFMA: the developments exist (MFMA.lean, MFMATile.lean) but "
                   "are not the loom reader's machine; census MACHINE_OPS"),
    "vector.dotf": ("machine-model",
                    "census MACHINE_OPS lists it (a hardware dot); it could lower "
                    "to per-lane mul + add (Expr.bin), but the rounding/semantics "
                    "agreement is unverified -- not measured"),
    "vector.fragment": ("impossible", "MFMA fragment; census MACHINE_OPS"),
    "vector.fragment.load": ("impossible", "as vector.fragment"),
    "vector.fragment.store": ("impossible", "as vector.fragment"),
    "encoding.layout.strided": ("unknown",
                                "the reader has an opaque layout-parameter mechanism "
                                "(buffer_view's [%layout]) but no table for this op"),
    # -- the loaded-address wall (the KV path's core) --------------------------
    "view-dtype:i64": ("impossible",
                       "the origins record / page-map sidecar is i64; the model's "
                       "dtype profile is f32/f16/i32/f8E4M3 (loom.py DTYPES) and "
                       "its int profile is 2^31 (machine.py ix); exists only to "
                       "feed the loaded-address casts below"),
    "buffer.view": ("impossible",
                    "as a union gate it is g16_listed's KERNEL.DEF BODY: the grid "
                    "is computed from a LOADED value (count buffer -> view.load -> "
                    "scalar.assume -> index.cast -> workgroups(%count, ...)); the "
                    "model's geometry is task-fixed and docs/44's def grammar "
                    "excludes the op -- accepting it changes geometry semantics; "
                    "the alternative is task retargeting (authoring), not a "
                    "reader extension"),
    "view.load": ("impossible", "g16_listed's def body, as buffer.view above"),
    "index.cast": ("impossible",
                   "g16_listed's def body, as buffer.view above; in a LAUNCH "
                   "body the loaded-source cast is the loom-symbolic wall "
                   "(peel P5)"),
    "scalar.assume": ("machine-model",
                      "census MACHINE_OPS; on the KV path every union occurrence "
                      "is on a LOADED value, where it is only meaningful if the "
                      "loaded-address gap (view-dtype:i64 / the cast wall) is "
                      "filled first -- peel P2/P4 -- but as a gate blocker it is "
                      "an independent machine-model item"),
    # -- the census's stale axis gate ------------------------------------------
    "kernel.workgroup.id<z>": ("reader-only",
                               "CENSUS ARTEFACT: reader commit 25061c0 landed the "
                               "z workgroup axis (workgroup_axis; kernel_id accepts "
                               "x/y/z), but the census's hardcoded axis check still "
                               "gates it as loom-yz -- reported as a finding, not "
                               "fixed in this lane (boundary: no census changes "
                               "beyond the one mode)"),
}

# The census's stale axis gate: reader commit 25061c0 landed the z workgroup
# axis (workgroup_axis, loom.py; kernel_id accepts x/y/z), but the census's
# hardcoded axis check still gates kernel.workgroup.id<z> as loom-yz.  This is
# a census artefact, not a reader refusal; the analysis reports both views.
STALE_AXIS = "kernel.workgroup.id<z>"


def load_census_module():
    spec = importlib.util.spec_from_file_location("rc", CENSUS)
    rc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rc)
    return rc


def recompute_union(lines, rc):
    """Fail-closed recomputation of both halves of the union from the program."""
    import hashlib
    sha = hashlib.sha256("\n".join(lines).encode()).hexdigest()
    assert sha.startswith(PROGRAM_SHA_PREFIX), f"program sha {sha} != {PROGRAM_SHA_PREFIX}..."
    # (a) callers of @g_kv_offset8: every `func.call @g_kv_offset8` line, mapped
    #     to its enclosing kernel.def by the census's own block matcher.
    callers, sites = set(), []
    for i, line in enumerate(lines):
        if "func.call @g_kv_offset8" in line:
            sites.append(i + 1)
            owner = None
            for (d, name) in rc.kernel_defs(lines):
                if d <= i <= rc.block_end(lines, d):
                    owner = name
            assert owner is not None, f"call at line {i+1} is not inside a kernel.def"
            callers.add(owner)
    assert len(sites) == 15, f"expected 15 call sites, found {len(sites)}: {sites}"
    assert callers == CALLERS_9, f"caller set mismatch: {sorted(callers)}"
    # (b) the fp8 KV surface: kernel.def bodies carrying a view<...xf8E4M3...>
    #     (the apu-kv-fp4-20261207 NOTES.md §7 scan).
    fp8 = set()
    view_re = re.compile(r"view<[^>]*xf8E4M3[^>]*>")
    for (d, name) in rc.kernel_defs(lines):
        end = rc.block_end(lines, d)
        if any(view_re.search(lines[j]) for j in range(d, end + 1)):
            fp8.add(name)
    assert fp8 == FP8_13, f"fp8 surface mismatch: {sorted(fp8)}"
    return sorted(callers | fp8), sorted(callers), sites


def refused_set(row):
    return {g[1] for g in row["gates"]}


def main():
    rows = json.load(open(sys.argv[1]))
    program = open(sys.argv[2], encoding="utf-8", errors="replace").read().split("\n")
    rc = load_census_module()
    union, callers, call_sites = recompute_union(program, rc)
    total_sites = sum(r["launches"] for r in rows.values())
    union_sites = sum(rows[k]["launches"] for k in union)
    print(f"program sha prefix OK ({PROGRAM_SHA_PREFIX}); "
          f"call sites {len(call_sites)}; callers {len(callers)}; fp8 surface {len(FP8_13)}")
    print(f"UNION = {len(union)} kernels, {union_sites} launch sites "
          f"(of {total_sites} program-wide); callers subset of fp8 surface: "
          f"{set(callers) <= FP8_13}")

    print("\n=== 1. union table: every construct, first gate marked ===")
    for name in union:
        r = rows[name]
        order, seen = rc.distinct_constructs([tuple(e) for e in r["constructs"]])
        fg = r["gates"][0] if r["gates"] else None
        print(f"\n{name}  [def @{r['def']}, {r['launches']} sites; "
              f"first gate: {rc.first_gate_label(r)}]")
        parts = []
        for op in order:
            cnt, status, code, where, ln = seen[op]
            if status == "accept":
                parts.append(f"{op} x{cnt}")
            else:
                cls = rc.classify(code, op)
                mark = "*" if fg and op == fg[1] else ""
                parts.append(f"{op} x{cnt} [{cls}{mark}]")
        for p in parts:
            print(f"    {p}")
    print("\n    (* = first gate; [class] = refused; unmarked = accepted)")

    print("\n=== 2. inverted: construct -> union kernels blocked at ANY position ===")
    inv = {}
    for name in union:
        for c in refused_set(rows[name]):
            inv.setdefault(c, set()).add(name)
    for c in sorted(inv, key=lambda c: (-len(inv[c]), c)):
        alone = [n for n in union
                 if refused_set(rows[n]) == {c}]
        print(f"  {c:32s} {len(inv[c]):2d} kernels; unlocked-if-alone: {len(alone)}")
    any_alone = {c: [n for n in union if refused_set(rows[n]) == {c}]
                 for c in inv}
    print(f"  constructs that alone unblock a kernel: "
          f"{sum(1 for v in any_alone.values() if v)}")

    # exact search over kernel subsets (2^13): S unlocks K iff refused_set(K)
    # subseteq S; an optimal S is a union of refused sets, so enumerating the
    # kernel subsets covers the frontier.
    R = {n: frozenset(refused_set(rows[n])) for n in union}
    IMPOSSIBLE = frozenset(c for c, (k, _) in REFINE.items() if k == "impossible")

    print("\n=== 3. minimal set (exact, 2^13 enumeration) ===")
    sizes = sorted((len(R[n]), n) for n in union)
    print(f"  per-kernel |R_K|: min {sizes[0][0]} ({sizes[0][1]}), "
          f"max {sizes[-1][0]} ({sizes[-1][1]})")
    print(f"  no kernel has a single refused construct: "
          f"{all(len(R[n]) > 1 for n in union)}")
    groups = {}
    for n in union:
        groups.setdefault(R[n], []).append(n)
    for s, ns in sorted(groups.items(), key=lambda kv: len(kv[0])):
        if len(ns) > 1:
            print(f"  |R|={len(s)} shared by {sorted(ns)}")

    def frontier(z_fix):
        pts = {}
        for mask in range(1, 1 << len(union)):
            U = [union[i] for i in range(len(union)) if mask >> i & 1]
            S = frozenset().union(*(R[n] for n in U))
            if z_fix:
                S = S - {STALE_AXIS}
            unlocked = sum(1 for n in union
                           if (R[n] - {STALE_AXIS} if z_fix else R[n]) <= S)
            pts.setdefault((unlocked, len(S)), []).append((U, S))
        keys = sorted(pts, key=lambda p: (-p[0], p[1]))
        pareto, best_s = [], 10**9
        for (u, s) in keys:
            if s < best_s:
                pareto.append((u, s))
                best_s = s
        return pareto, pts

    for z_fix in (False, True):
        tag = ("z-axis gate removed (census artefact; reader 25061c0 accepts it)"
               if z_fix else "as the census measures it")
        pareto, pts = frontier(z_fix)
        print(f"\n  {tag}:")
        print("  Pareto frontier (kernels unlocked, |S| constructs):")
        for (u, s) in pareto:
            ex = sorted(pts[(u, s)][0][1])
            shown = ex if s <= 16 else ex[:16] + [f"... (+{s - 16} more)"]
            print(f"    {u:2d} kernels @ |S|={s:2d}   S = {shown}")
        full = frozenset().union(*R.values())
        if z_fix:
            full = full - {STALE_AXIS}
        print(f"  whole union (13/13) needs |S_full| = {len(full)}")

    # exclusion view: which kernels need what the model does not have
    print("\n=== 3b. exclusion view: impossible-without-extension items per kernel ===")
    for n in union:
        imp = sorted(R[n] & IMPOSSIBLE)
        rest = len(R[n]) - len(imp)
        print(f"  {n:40s} |R|={len(R[n]):2d}  impossible items: {imp if imp else 'NONE'}"
              f"  reachable-remainder: {rest}")
    reachable = [n for n in union if not (R[n] & IMPOSSIBLE)]
    print(f"  kernels with NO impossible item: "
          f"{reachable if reachable else 'NONE -- every union kernel needs cross-lane '
          'ops (kernel.subgroup.* / vector.mma/fragment/dotf), a loaded-address '
          'grid (g16_listed) or the i64 record sidecar'}")

    print("\n=== 4. classification of every distinct refused construct ===")
    distinct = sorted({c for n in union for c in refused_set(rows[n])})
    missing = [c for c in distinct if c not in REFINE]
    if missing:
        raise SystemExit(f"UNCLASSIFIED constructs (fail closed): {missing}")
    for c in distinct:
        cls, note = REFINE[c]
        census_cls = rc.classify("loom-op", c) if not c.startswith(("view-dtype:", "defarg:")) \
            else rc.classify("x", c)
        print(f"  {c:32s} refine={cls:14s} census={census_cls}")
        print(f"      {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
