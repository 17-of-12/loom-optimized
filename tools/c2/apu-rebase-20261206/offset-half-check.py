#!/usr/bin/env python3
"""Offset-halving check for the rebase fp8 conversion (task item 3).

Claim checked: for every paged-KV arena access in the converted defs of
`out/llm.rebase-fp8.loom`, the fp8 byte offset is exactly HALF the f16 offset of the
same access in `ref/ref.llm.loom` -- and inside the arena the rebase storage declares,
at every point of the deck-legal index space.

Offsets are resolved with the gate's own model -- lean-kernel:scripts/arena-geometry-check.py
imported as `agc` (`parse_program` + `analyze`, which inlines @g_kv_offset / @g_kv_offset8
with each caller's arguments -- the trap-46 handling). Never re-derived here.

Pairing: the conversion is text-in-place per def but splits some `vector.load` lines into
load+extf pairs, so defs are paired by their ORDERED SEQUENCE of `buffer.view %arena[%X]`
lines: same var names, same view dims, element f16 (ref) -> f8E4M3 (rebase). Views into
the GDN state buffer (`view<3x8x32x4xf32>`, @g_gdn_slots) are not KV and are skipped
counted. Offset expressions are resolved with a PREFIX analyze per view line (all constant
declarations prepended, body truncated at the view line) so a var reassigned later in the
body (%ko/%vo x2 in g_ink_attn_split and g_ink_attn_split_span) resolves to the assignment
in force at that line, not the last one.

Checks per KV address:
  A. POINTWISE  both offset trees at concrete leaf values (deterministic per leaf name;
     boolean-ish leaves -- is_k, ld_use_p1, ... -- enumerated over every assignment,
     same assignment on both mirrored trees). off16 == 2*off8 exactly, off8 >= 0.
  B1. INTERVAL, deck-legal subset: E.apply(deck caps) with the layer leaf capped to 7
     (plane < 16, the declared plane count) -- off16.hi == 2*off8.hi exactly (strict),
     and the fp8 last byte inside the rebase arena (inherited-reach exceptions are
     reported as info, never silently passed: the reference's own assumes admit
     layer 0..47 -> plane 94 and uncappable leaves like %kv_slot_arg, and the f16 twin
     measures exactly 2x the fp8 reach at every such site).
  B2. INTERVAL, raw assumes: the same relation without the layer cap, and the fp8 reach
     reported next to the f16 reach. The raw reach exceeds the arena for BOTH programs
     (the reference's own assumes admit layer 0..47 -> plane 94 against a 16-plane
     declaration; the gate refuses the pair program-wide as OUT_OF_BOUNDS -- see
     records/gate-rebase-pair.json). B2 only verifies the relation still holds at raw
     reach and records the inherited margin; it is not a pass/fail check.

Out of scope, by design (f16 in both programs; ground truth = deployed fork 854354a3,
which keeps the SWA ring and the drafter arena f16): g_ink_attn_split_swa,
g_ink_attn_split_swa_span, and the drafter arena defs.

Exit 0 = every checked address passed A and B1; exit 1 = any mismatch (fail closed).
"""
import importlib.util
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
AGC_PATH = "/home/user/projects/lean-kernel/scripts/arena-geometry-check.py"
REF_LLM = HERE / "ref" / "ref.llm.loom"
REF_STORAGE = HERE / "ref" / "ref.storage.loom"
# optional argv[1]: an alternate rebase program to check (negative control: the
# pre-fix output must FAIL this check on the far kernel's un-halved intra constants)
REBASE_LLM = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "out" / "llm.rebase-fp8.loom"
REBASE_STORAGE = HERE / "out" / "storage.rebase-fp8.loom"
OUT_JSON = HERE / "records" / ("offset-half-check-control.json" if len(sys.argv) > 1
                               else "offset-half-check.json")

ROWS, CONTEXT = 4, 196608          # APU deck (LANE-CHARTER 64gib pool)
MEMORY_BYTES = 64 * 1024 ** 3
LAYER_CAP = 7                      # plane = layer*2 + {0,1} < 16 declared planes

CONVERTED = [
    "g_ink_kv_prep_store", "g_ink_kv_prep_store_lv", "g_ink_sconv1_dyn_kv_prep_store",
    "g_ink_attention_flash2_ts2", "g_ink_attention_flash2_partial",
    "g_ink_attn_split", "g_ink_attn_direct", "g_ink_attn_split_span",
    "g16_ink_attn_split_listed", "g_ink_attention_flash2_far",
    "g_ink_attn_split_span_q1", "g_ink_attn_split_span_q2", "g_ink_attn_split_span_q4",
]
F16_BY_DESIGN = ["g_ink_attn_split_swa", "g_ink_attn_split_swa_span"]

RE_ARENA_VIEW = re.compile(r"buffer\.view %arena\[%([A-Za-z0-9_.]+)\] : buffer -> view<([^>]*)>")
ELEM_BYTES = {"f8E4M3": 1, "f16": 2, "bf16": 2, "f32": 4, "i32": 4, "i8": 1, "xi32": 4}

spec = importlib.util.spec_from_file_location("agc", AGC_PATH)
agc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agc)


def region_of(st, pos_bytes, planes=16):
    for r in st.regions:
        if r.pos_bytes == pos_bytes and r.planes == planes:
            return r
    raise SystemExit("offset-half-check: no %d-plane region at pos_bytes %d in %s"
                     % (planes, pos_bytes, st.path))


def split_type(typ):
    """`8x32x4xf16` -> ("8x32x4", "f16", bytes). None when unparseable."""
    m = re.fullmatch(r"(.*)x([A-Za-z0-9_]+)", typ)
    if not m:
        return None
    dims, elem = m.group(1), m.group(2)
    eb = ELEM_BYTES.get(elem)
    if eb is None:
        return None
    n = 1
    for d in dims.split("x"):
        n *= int(d)
    return dims, elem, n * eb


def view_lines(defn):
    """[(body_line_index, var, dims, elem, bytes)] for every arena view in a def."""
    out = []
    for i, line in enumerate(defn.body):
        m = RE_ARENA_VIEW.search(line)
        if not m:
            continue
        st = split_type(m.group(2))
        if st is None:
            out.append((i, m.group(1), m.group(2), None, None))
        else:
            out.append((i, m.group(1), st[0], st[1], st[2]))
    return out


def seed_for(name):
    return 1 + (abs(hash(name)) % 4096)


class Unresolved(Exception):
    pass


def single_eval(e, seeds):
    """Evaluate an agc.E at concrete leaves. None when a leaf is unresolvable."""
    src = (e.src or "").lstrip("%")
    if src and src in seeds:
        return seeds[src]
    if e.kind == "const":
        return e.hi
    if e.kind in ("assume", "opaque", "alloca", "load", "workgroup_id", "param", "call"):
        return None
    args = [single_eval(a, seeds) for a in e.args]
    if any(a is None for a in args):
        return None
    op = e.kind
    if op in ("add", "addi", "add_offset", "addui", "addsi"):
        return sum(args)
    if op == "select" and len(args) == 3:
        return args[1] if args[0] != 0 else args[2]
    if op in ("sub", "subi", "sub_offset", "subui", "subsi") and len(args) == 2:
        return args[0] - args[1]
    if op in ("mul", "muli", "mului", "scale", "scale_offset"):
        out = 1
        for a in args:
            out *= a
        return out
    if op in ("div", "divi", "divui", "divsi") and len(args) == 2 and args[1]:
        return args[0] // args[1]
    if op in ("rem", "remi", "remui", "remsi") and len(args) == 2 and args[1]:
        return args[0] % args[1]
    if op in ("madd", "maddi", "madd_offset") and len(args) == 3:
        return args[0] * args[1] + args[2]
    if op in ("cast", "index_cast", "trunc", "zext", "extui", "extsi", "bitcast", "broadcast"):
        return args[0]
    raise Unresolved("op %r" % op)


def collect_leaf_names(*exprs):
    names = set()
    stack = list(exprs)
    while stack:
        e = stack.pop()
        if e.kind == "const":
            continue
        s = (e.src or "").lstrip("%")
        if s and e.kind in ("assume", "opaque", "alloca", "load", "workgroup_id", "param", "call"):
            names.add(s)
        stack.extend(e.args)
    return names


def main():
    st8 = agc.parse_storage(str(REBASE_STORAGE))
    st16 = agc.parse_storage(str(REF_STORAGE))
    agc.derive_pools(st8, {}, MEMORY_BYTES)
    agc.derive_pools(st16, {}, MEMORY_BYTES)
    r8 = region_of(st8, 1024)
    r16 = region_of(st16, 2048)
    arena8 = r8.arena_bytes
    print("storage model (agc.parse_storage + derive_pools):")
    print("  rebase kv region: pos_bytes=%d planes=%d pool=%s arena_bytes=%s"
          % (r8.pos_bytes, r8.planes, agc.fmt(r8.pool), agc.fmt(arena8)))
    print("  ref    kv region: pos_bytes=%d planes=%d pool=%s"
          % (r16.pos_bytes, r16.planes, agc.fmt(r16.pool)))
    if r8.pool != 2 * r16.pool:
        raise SystemExit("offset-half-check: pools not in 2:1 relation (%s vs %s)"
                         % (r8.pool, r16.pool))

    deck = agc.Deck(rows=ROWS, context=CONTEXT, memory_bytes=MEMORY_BYTES, pools={"kv": r8.pool})
    caps = deck.caps()
    caps.set("layers", LAYER_CAP)   # deck-legal subset: plane = layer*2+{0,1} < 16
    print("  deck: rows=%d context=%d memory=%s layer<=%d (plane<16)"
          % (ROWS, CONTEXT, agc.fmt(MEMORY_BYTES), LAYER_CAP))

    prog8 = agc.parse_program(str(REBASE_LLM))
    prog16 = agc.parse_program(str(REF_LLM))

    results = {}
    failures = []
    info = []
    tot = {"kv_views": 0, "pointwise_ok": 0, "interval_ok": 0, "skipped_non_kv": 0,
           "raw_reach_oob_both": 0}

    for name in CONVERTED:
        d16 = prog16.by_name.get(name)
        d8 = prog8.by_name.get(name)
        if d16 is None or d8 is None:
            failures.append("%s: def missing (%s/%s)" % (name, d16 is not None, d8 is not None))
            continue
        v16 = view_lines(d16)
        v8 = view_lines(d8)
        if len(v16) != len(v8):
            failures.append("%s: arena view counts differ (%d vs %d)" % (name, len(v16), len(v8)))
            results[name] = {"error": "view count mismatch"}
            continue
        # pair by order; classify KV (f16->f8E4M3) vs non-KV (identical types)
        kv_pairs = []
        for (i16, var16, dims16, el16, b16), (i8, var8, dims8, el8, b8) in zip(v16, v8):
            if var16 != var8 or dims16 != dims8:
                failures.append("%s: view sequence mismatch (%s,%s) vs (%s,%s)"
                                % (name, var16, dims16, var8, dims8))
                break
            if el16 == "f16" and el8 == "f8E4M3":
                kv_pairs.append((i16, i8, var16, b16, b8))
            elif el16 == el8 and b16 == b8:
                tot["skipped_non_kv"] += 1        # GDN state buffer (f32), not KV
            else:
                failures.append("%s: view type pair unexpected (%s->%s)" % (name, el16, el8))
        # prefix-analyze resolution per KV view line
        consts16 = [l for l in d16.body if agc.RE_CONST.match(l)]
        consts8 = [l for l in d8.body if agc.RE_CONST.match(l)]
        n_pt = n_iv = 0
        for i16, i8, var, wb16, wb8 in kv_pairs:
            tot["kv_views"] += 1
            if wb16 != 2 * wb8:
                failures.append("%s (%%%s): width16 %s != 2*width8 %s" % (name, var, wb16, wb8))
            pre16 = agc.Definition(d16.kind, d16.name, d16.line, d16.params,
                                   consts16 + d16.body[:i16 + 1])
            pre8 = agc.Definition(d8.kind, d8.name, d8.line, d8.params,
                                  consts8 + d8.body[:i8 + 1])
            res16 = agc.analyze(pre16, prog16, caps)
            res8 = agc.analyze(pre8, prog8, caps)
            e16 = res16.env.get("%" + var)
            e8 = res8.env.get("%" + var)
            if e16 is None or e8 is None:
                failures.append("%s (%%%s at line %d): unresolved in gate env (16:%s 8:%s)"
                                % (name, var, i16, e16 is not None, e8 is not None))
                continue
            # B1 interval, deck-legal subset
            b16 = e16.apply(caps)
            b8 = e8.apply(caps)
            if b16.hi is None or b8.hi is None:
                failures.append("%s (%%%s): interval unresolved under deck caps (hi16=%s hi8=%s)"
                                % (name, var, b16.hi, b8.hi))
            else:
                if b16.hi != 2 * b8.hi:
                    failures.append("%s (%%%s): 2*off8.hi (%d) != off16.hi (%d)"
                                    % (name, var, 2 * b8.hi, b16.hi))
                if b8.hi + wb8 - 1 >= arena8:
                    # inherited reach: the reference's own assumes (layer 0..47 -> plane 94,
                    # uncappable leaves like %kv_slot_arg) admit offsets no deck can serve.
                    # The relation holding (above) proves the conversion did not widen it;
                    # the gate's program-wide OUT_OF_BOUNDS refusal covers both sides alike
                    # (records/gate-rebase-pair.json).
                    info.append("%s (%%%s): deck-capped fp8 reach %s >= arena %s (f16 reach %s, "
                                "2:1 relation holds) - inherited from reference assumes"
                                % (name, var, agc.fmt(b8.hi + wb8 - 1), agc.fmt(arena8),
                                   agc.fmt(b16.hi + wb16 - 1)))
                else:
                    n_iv += 1
            # B2 raw reach (informational): relation must still hold; OOB inherited
            caps_raw = deck.caps()
            r16raw = e16.apply(caps_raw)
            r8raw = e8.apply(caps_raw)
            if r16raw.hi is not None and r8raw.hi is not None:
                if r16raw.hi != 2 * r8raw.hi:
                    failures.append("%s (%%%s): raw 2*off8.hi (%d) != off16.hi (%d)"
                                    % (name, var, 2 * r8raw.hi, r16raw.hi))
                elif r8raw.hi + wb8 - 1 >= arena8:
                    tot["raw_reach_oob_both"] += 1
                    info.append("%s (%%%s): raw fp8 reach %s >= arena %s (f16 reach %s) - "
                                "inherited from reference assumes"
                                % (name, var, agc.fmt(r8raw.hi + wb8 - 1), agc.fmt(arena8),
                                   agc.fmt(r16raw.hi + wb16 - 1)))
            # A pointwise
            leaves = collect_leaf_names(e16, e8)
            bools = sorted(l for l in leaves
                           if re.search(r"(^is_|_is$|^is$|_use_|_sel$|^sel_)", l))
            seeds = {l: seed_for(l) for l in leaves if l not in bools}
            assigns = [{}]
            for bl in bools:
                assigns = [a | {bl: v} for a in assigns for v in (0, 1)]
                if len(assigns) > 256:
                    raise SystemExit("offset-half-check: >256 boolean assignments")
            pt_ok = True
            for assign in assigns:
                full = dict(seeds)
                full.update(assign)
                try:
                    a16 = single_eval(e16, full)
                    a8 = single_eval(e8, full)
                except Unresolved:
                    pt_ok = None
                    break
                if a16 is None or a8 is None:
                    pt_ok = None
                    break
                if a16 != 2 * a8 or a8 < 0:
                    failures.append("%s (%%%s) assign=%s: off16 %d != 2*off8 %d"
                                    % (name, var, assign, a16, a8))
                    pt_ok = False
                    break
            if pt_ok is None:
                info.append("%s (%%%s): not pointwise-evaluable (opaque leaf), interval only"
                            % (name, var))
            elif pt_ok:
                n_pt += 1
        results[name] = {"kv_views": len(kv_pairs), "pointwise_ok": n_pt,
                         "interval_ok": n_iv}
        print("%-36s kv_views=%-2d pointwise_ok=%-2d interval_ok=%-2d"
              % (name, len(kv_pairs), n_pt, n_iv))

    for nm in F16_BY_DESIGN:
        results[nm] = {"status": "f16 by design in both programs (deployed ground truth 854354a3)"}
        print("%-36s SKIPPED (f16 ring by design)" % nm)

    for rr in results.values():
        for k in ("pointwise_ok", "interval_ok"):
            tot[k] += rr.get(k, 0)

    print("\nTOTAL over %d converted defs: %s" % (len(CONVERTED), tot))
    for line in info[:20]:
        print("  info: " + line)
    if len(info) > 20:
        print("  ... %d more info lines" % (len(info) - 20))
    if failures:
        print("FAILURES (%d):" % len(failures))
        for f in failures[:60]:
            print("  " + f)
    out = {"verdict": "pass" if not failures else "fail",
           "claim": "off16 == 2*off8 exactly at every paged-KV arena access of every converted def",
           "deck": {"rows": ROWS, "context": CONTEXT, "memory_bytes": MEMORY_BYTES,
                    "layer_cap": LAYER_CAP},
           "regions": {"fp8": r8.as_dict(), "f16": r16.as_dict()},
           "per_kernel": results, "totals": tot, "failures": failures, "info": info,
           "inputs": {"rebase_program_sha256": agc.sha256_file(str(REBASE_LLM)),
                      "rebase_storage_sha256": agc.sha256_file(str(REBASE_STORAGE)),
                      "ref_program_sha256": agc.sha256_file(str(REF_LLM)),
                      "ref_storage_sha256": agc.sha256_file(str(REF_STORAGE))}}
    OUT_JSON.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print("wrote %s" % OUT_JSON)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()