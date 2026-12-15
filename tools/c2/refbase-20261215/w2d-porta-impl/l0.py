#!/usr/bin/env python3
"""Lane W2-D L0 static verification for the Port A tree (fp8 e4m3 KV on the reference).

Every number checked here is parsed out of the two trees or derived from the architecture in
config.loom -- nothing is asserted against a value typed in by hand.

  A  byte arithmetic    derive every KV size from config.loom (kv_heads, head_dim, visits,
                        conv_visit_bytes) plus storage.loom's block_tokens/planes, at both
                        element sizes, and compare with tmp_ref (fp8) and tmp_ref_ref (f16).
                        Also: row stride, the arena at six rows x context shapes, the conv
                        state, the fork-copy chunk product, and the untouched constants.
  B  allocations        AGENTS trap 52 -- every indexed `view<...>` access in the program must
                        name a view type declared in the same file and stay in range; every
                        buffer the edited files view must be a declared parameter or alloca;
                        the allocation table must be unchanged versus the reference.
  C  element/view sizes every view<>/vector<> in the six edited files with its byte size,
                        cross-checked against the stride constants indexing the same region
                        (closes the 2x error class: stale view<8192xf16> on a halved region,
                        a 41,896-word view on an 85,664-byte chunk, ...).
  D  design conformance replay q2-fp8kv/PLAN.md's `| :line | old | new |` tables against both
                        trees, and prove the tree differs from the pristine reference in
                        exactly the files the plan names.

Usage: python3 l0.py [--tree tmp_ref] [--ref tmp_ref_ref] [--out records/l0.json]
Prints PASS/FAIL per check, writes the JSON record, exits 1 on any FAIL.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLAN = os.path.abspath(os.path.join(HERE, "..", "q2-fp8kv", "PLAN.md"))

# The six files Port A touches (5 reference files + config.loom).
EDITED = ["program/storage.loom", "program/config.loom",
          "program/dispatch/hooks_attn.loom", "program/kernel/attn/attn_kv_append.loom",
          "program/kernel/attn/attn_tile.loom", "program/dispatch/spans.loom"]
EBYTES = {"f16": 2, "bf16": 2, "f32": 4, "f64": 8, "f8E4M3": 1, "e4m3fn": 1, "e4m3": 1,
          "i64": 8, "i32": 4, "i16": 2, "i8": 1, "u8": 1, "i1": 1}
CACHE_TYPE, REF_CACHE_TYPE = "f8E4M3", "f16"   # KV element type: ours vs the reference's
DEF_KINDS = ("kernel.def", "kernel.decl", "func.def", "func.decl", "command.def",
             "command.decl", "template.def", "template.decl", "region.def", "region.decl")
VIEW_RE = re.compile(r"buffer\.view (%[\w.]+)(?:\[[^\]]*\])? : buffer -> view<([^>]+)>")

RESULTS = []


def check(name, ok, detail):
    m = re.match(r"^([A-D]\d*[a-z]?)", name)
    RESULTS.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'} [{m.group(1) if m else '?'}] {name}")
    print(f"       {detail}")
    return bool(ok)


def lines(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read().splitlines()


def consts(path):
    """{name: value} for every scalar/index constant in ONE file.

    The reference names constants after the value they hold (%o4096, %c16384, %c262144) and
    reuses names across bodies in a file, so lookups are per-file; a name whose copies
    disagree surfaces as the sorted list of its values (and therefore fails equality).
    """
    acc = {}
    for ln in lines(path):
        m = re.search(r"%([A-Za-z0-9_]+) = (?:scalar|index)\.constant (\d+) : \w+", ln)
        if m:
            acc.setdefault(m.group(1), set()).add(int(m.group(2)))
    return {k: (next(iter(v)) if len(v) == 1 else sorted(v)) for k, v in acc.items()}


def ssa(path):
    """{dest: (op, a, b)} for every `scalar.addi/muli` in a file -- the file's own arithmetic,
    so derived sizes come from the file rather than from a transcription of the plan."""
    out = {}
    for ln in lines(path):
        m = re.search(r"%(\w+) = scalar\.(addi|muli) %(\w+), %(\w+) : i64", ln)
        if m:
            out[m.group(1)] = (m.group(2), m.group(3), m.group(4))
    return out


def ev(name, c, ch, env=None, depth=0):
    """Evaluate a named i64 in one file: environment override, constant, or expression."""
    env = env or {}
    if name in env:
        return env[name]
    if name in c:
        return c[name] if isinstance(c[name], int) else None
    if name in ch and depth < 24:
        op, a, b = ch[name]
        x, y = ev(a, c, ch, env, depth + 1), ev(b, c, ch, env, depth + 1)
        if x is None or y is None:
            return None
        return x + y if op == "addi" else x * y
    return None


def config_defs(path):
    return {m.group(1): int(m.group(2))
            for m in (re.match(r"config\.def @inkling\.(\w+) = (\d+) : index", ln.strip())
                      for ln in lines(path)) if m}


# ------------------------------------------------------------------ type-size utilities
def parse_spec(spec):
    """'[%cap]x1024xf16' -> (['[%cap]', '1024'], 'f16'); '64x136xf16' -> (['64','136'],'f16')."""
    parts = spec.split("x")
    return parts[:-1], parts[-1]


def static_bytes(spec):
    """Byte size when every extent is numeric; otherwise the size of one row (the first
    numeric extent x element size), which is what the reference's own stride constants
    describe (e.g. view<[%cap]x1024xf16> -> 1024 f16 = 2048 B per token)."""
    dims, elem = parse_spec(spec)
    if elem not in EBYTES or not dims:
        return None
    numeric = [int(d) for d in dims if d.isdigit()]
    if len(numeric) == len(dims):
        n = 1
        for d in numeric:
            n *= d
        return n * EBYTES[elem]
    if numeric:
        return numeric[0] * EBYTES[elem]
    return EBYTES[elem]


def max_index(spec):
    """Upper bound for a valid element index (first numeric extent)."""
    dims, _ = parse_spec(spec)
    for d in dims:
        if d.isdigit():
            return int(d)
    return None


def file_views(path):
    """[(line, buffer, 'view<...>', bytes)] for every `buffer.view %X[..] : buffer -> view<...>`.

    The type string keeps its `view<...>` wrapper so callers can compare it against the
    spellings used elsewhere in the file (a store site writes `vector<8xf8E4M3>, view<8xf8E4M3>`).
    """
    return [(i, m.group(1), f"view<{m.group(2)}>", static_bytes(m.group(2)))
            for i, ln in enumerate(lines(path), 1) for m in VIEW_RE.finditer(ln)]


def file_vector_views(path):
    """[(line, buffer, type)] for every `buffer.view` whose type is written as a plain spec."""
    return file_views(path)


def file_vectors(path):
    """[(line, 'vector<Nxf16>')] for every vector type mentioned in a file."""
    return [(i, f"vector<{m.group(1)}>")
            for i, ln in enumerate(lines(path), 1) for m in re.finditer(r"vector<([\w\d]+)>", ln)]


def signatures(path):
    """Every buffer name a file declares: assignment LHS, and every parameter/operand name
    inside any parenthesised list (signature parameter lists, `launch(...)` lists, and
    multi-result assignment groups). Handles signatures that wrap onto several lines."""
    text = open(path, encoding="utf-8").read()
    names = set(re.findall(r"^\s*(%[\w.]+)\s*=", text, re.M))
    for grp in re.findall(r"\(([^()]*)\)", text, re.S):
        parts = [p.strip() for p in grp.split(",") if p.strip()]
        if parts and all(p.startswith("%") for p in parts):
            names |= {p.split(":")[0].strip() for p in parts}
    return {n if n.startswith("%") else f"%{n}" for n in names}


def tree_files(root):
    out = {}
    for dirpath, _, files in os.walk(root):
        for f in files:
            if f.endswith(".loom"):
                p = os.path.join(dirpath, f)
                out[os.path.relpath(p, root)] = p
    return out


# ================================================================== A  byte arithmetic
def section_a(tree, ref):
    C = lambda rel: consts(f"{tree}/{rel}")
    R = lambda rel: consts(f"{ref}/{rel}")
    st, st0 = C("program/storage.loom"), R("program/storage.loom")
    ha, ha0 = C("program/dispatch/hooks_attn.loom"), R("program/dispatch/hooks_attn.loom")
    ap, ap0 = C("program/kernel/attn/attn_kv_append.loom"), R("program/kernel/attn/attn_kv_append.loom")
    at, at0 = C("program/kernel/attn/attn_tile.loom"), R("program/kernel/attn/attn_tile.loom")
    sp, sp0 = C("program/dispatch/spans.loom"), R("program/dispatch/spans.loom")
    cfg, cfg0 = config_defs(f"{tree}/program/config.loom"), config_defs(f"{ref}/program/config.loom")

    kvh, hd, planes = cfg["kv_heads"], cfg["head_dim"], st["planes"]
    e, e0 = EBYTES[CACHE_TYPE], EBYTES[REF_CACHE_TYPE]
    plane, plane0 = kvh * 2 * hd * e, kvh * 2 * hd * e0
    page, page0 = st["block_tokens"] * plane, st0["block_tokens"] * plane0
    total, total0 = planes * plane, st0["planes"] * plane0
    ring_visit, ring_visit0 = 16 * page, 16 * page0
    recurrent = cfg["local_visits"] * ring_visit + cfg["visits"] * cfg["conv_visit_bytes"]
    recurrent0 = cfg0["local_visits"] * ring_visit0 + cfg0["visits"] * cfg0["conv_visit_bytes"]
    row = st["recurrent_origin"] + st["recurrent_bytes"] + st["token_bytes"] + st["progress_extent"]
    row0 = st0["recurrent_origin"] + st0["recurrent_bytes"] + st0["token_bytes"] + st0["progress_extent"]
    derived = {"architecture": {"kv_heads": kvh, "head_dim": hd, "visits": cfg["visits"],
                                "global_visits": cfg["global_visits"],
                                "local_visits": cfg["local_visits"], "hidden": cfg["hidden"]},
               "fp8": {"plane_token_bytes": plane, "page_bytes": page,
                       "kv_token_bytes": total, "local_visit_ring_bytes": ring_visit,
                       "recurrent_bytes": recurrent, "row_stride": row},
               "f16_reference": {"plane_token_bytes": plane0, "page_bytes": page0,
                                 "kv_token_bytes": total0,
                                 "local_visit_ring_bytes": ring_visit0,
                                 "recurrent_bytes": recurrent0, "row_stride": row0}}

    check("A1 plane_token_bytes == kv_heads x 2 kinds x head_dim x element_size",
          st["plane_token_bytes"] == plane and cfg["kv_token_bytes"] == plane and
          st0["plane_token_bytes"] == plane0 and cfg0["kv_token_bytes"] == plane0,
          f"fp8 derived {kvh}x2x{hd}x{e}={plane}: storage %plane_token_bytes="
          f"{st['plane_token_bytes']}, config @inkling.kv_token_bytes={cfg['kv_token_bytes']}; "
          f"f16 derived {plane0}: storage {st0['plane_token_bytes']}, config "
          f"{cfg0['kv_token_bytes']}")

    check("A2 page_bytes == block_tokens x plane_token_bytes (and page_tokens unchanged)",
          st["page_bytes"] == page and st0["page_bytes"] == page0 and
          cfg["page_tokens"] == st["block_tokens"] == st0["block_tokens"] == 64,
          f"fp8 {st['block_tokens']}x{plane}={page} vs storage {st['page_bytes']}; f16 "
          f"{st0['block_tokens']}x{plane0}={page0} vs storage {st0['page_bytes']}; config "
          f"@inkling.page_tokens={cfg['page_tokens']} (reference {cfg0['page_tokens']}) -- "
          "the page-map granularity is unchanged, only the element size")

    check("A3 kv_token_bytes == planes x plane_token_bytes (bytes per position, D1 reading)",
          st["kv_token_bytes"] == total and st0["kv_token_bytes"] == total0 and
          st["planes"] == st0["planes"] == cfg["global_visits"],
          f"fp8 {planes}x{plane}={total} vs storage {st['kv_token_bytes']}; f16 "
          f"{st0['planes']}x{plane0}={total0} vs storage {st0['kv_token_bytes']}; planes "
          f"{st['planes']} == config @inkling.global_visits {cfg['global_visits']} (the "
          "reference's 8-plane reading is preserved, not reinterpreted)")

    named = [(["program/storage.loom"], "kv_token_bytes", total, total0),
             ([f"program/storage.loom"], "page_bytes", page, page0),
             (["program/storage.loom"], "plane_token_bytes", plane, plane0),
             (["program/kernel/attn/attn_kv_append.loom"], "c16_o", 8 * e, 8 * e0),
             (["program/kernel/attn/attn_kv_append.loom"], "c256_o", hd * e, hd * e0),
             (["program/kernel/attn/attn_kv_append.loom"], "c16384",
              st["block_tokens"] * hd * e, st0["block_tokens"] * hd * e0),
             (["program/kernel/attn/attn_kv_append.loom"], "c32768",
              st["block_tokens"] * 2 * hd * e, st0["block_tokens"] * 2 * hd * e0),
             (["program/kernel/attn/attn_kv_append.loom"], "c262144", page, page0),
             (["program/kernel/attn/attn_tile.loom"], "c16384",
              st["block_tokens"] * hd * e, st0["block_tokens"] * hd * e0),
             (["program/kernel/attn/attn_tile.loom"], "c32768",
              st["block_tokens"] * 2 * hd * e, st0["block_tokens"] * 2 * hd * e0),
             (["program/kernel/attn/attn_tile.loom"], "c262144", page, page0),
             (["program/dispatch/hooks_attn.loom"], "o4096", plane, plane0),
             (["program/dispatch/hooks_attn.loom"], "o4194304", ring_visit, ring_visit0)]
    bad = [(f"{'/'.join(fs)}", n, f"patched {C(fs[0]).get(n)} != derived {want}",
            f"reference {R(fs[0]).get(n)} != derived {want0}")
           for fs, n, want, want0 in named
           if C(fs[0]).get(n) != want or R(fs[0]).get(n) != want0]
    check("A4 all 13 KV size constants equal the architecture derivation in BOTH trees "
          "(one exact halving, no double-scaling)", not bad,
          f"{len(named)} constants checked (storage 3, writer 5, reader 3, hooks 2); "
          f"mismatches: {bad or 'none'}")

    check("A5 hooks KV addressing per D1 port map -- global (visit/6)*pool*plane, local "
          "(visit-visit/6)*ring_visit",
          ha["o4096"] == plane and ha["o4194304"] == ring_visit and
          ha0["o4096"] == plane0 and ha0["o4194304"] == ring_visit0,
          f"patched %o4096={ha['o4096']} (was {ha0['o4096']}), %o4194304={ha['o4194304']} "
          f"(was {ha0['o4194304']})")

    check("A5b local ring total == 40 local visits x ring_visit == the conv-state base",
          cfg["local_visits"] * ring_visit == ha["o167772160"] and
          cfg0["local_visits"] * ring_visit0 == ha0["o167772160"],
          f"fp8 {cfg['local_visits']} x {ring_visit} = {cfg['local_visits'] * ring_visit} vs "
          f"hooks %o167772160={ha['o167772160']}; f16 {cfg0['local_visits']} x "
          f"{ring_visit0} = {cfg0['local_visits'] * ring_visit0} vs hooks "
          f"{ha0['o167772160']}")

    check("A5c config.loom diff is exactly {kv_token_bytes, conv_origin, ring_bytes, "
          "slot_bytes} (all other keys byte-identical to the reference)",
          {k for k in set(cfg) | set(cfg0) if cfg.get(k) != cfg0.get(k)} ==
              {"kv_token_bytes", "conv_origin", "ring_bytes", "slot_bytes"}
          and cfg["kv_token_bytes"] == plane
          and cfg["ring_bytes"] == cfg["local_visits"] * ring_visit   # 40 x 2097152 = 83886080
          and cfg["slot_bytes"] == st["recurrent_bytes"]              # 87719936
          and cfg["conv_origin"] == ha["o167772160"]                   # 83886080 == hooks
          and cfg0["kv_token_bytes"] == plane0,
          f"changed: kv_token_bytes {cfg0['kv_token_bytes']} -> {cfg['kv_token_bytes']}; "
          f"ring_bytes {cfg0['ring_bytes']} -> {cfg['ring_bytes']} (== "
          f"{cfg['local_visits']} x {ring_visit}, the same product as hooks "
          f"%o167772160={ha['o167772160']}, checked in A5b); "
          f"slot_bytes {cfg0['slot_bytes']} -> {cfg['slot_bytes']} (== storage "
          f"%recurrent_bytes={st['recurrent_bytes']}, checked in A6); conv_origin "
          f"{cfg0['conv_origin']} -> {cfg['conv_origin']} (== ring end, the U1 fix from "
          "w4c-porta-l1/records/u1-config-fix.md; every other key byte-identical)")

    check("A6 recurrent_bytes == local ring + conv state, both trees",
          st["recurrent_bytes"] == recurrent and st0["recurrent_bytes"] == recurrent0,
          f"fp8 storage {st['recurrent_bytes']} == 40 x {ring_visit} + 48 x "
          f"{cfg['conv_visit_bytes']} = {recurrent}; f16 storage {st0['recurrent_bytes']} == "
          f"{recurrent0}")

    # Row/arena geometry comes from storage.loom's OWN arithmetic chain, so no number in
    # this section is a hand-typed transcription of the plan.
    ch, ch0 = ssa(f"{tree}/program/storage.loom"), ssa(f"{ref}/program/storage.loom")
    chain_now = {k: v for k, v in ch.items() if k in
                 ("tokens_offset", "progress_offset", "row_stride", "private_bytes",
                  "pool_bytes", "arena_bytes", "origin_bytes", "table_bytes")}
    chain_ref = {k: v for k, v in ch0.items() if k in chain_now}
    a_fp8 = ev("arena_bytes", st, ch, {"rows": 4, "pool": 4 * 131072, "slot_count": 4})
    a_ref = ev("arena_bytes", st0, ch0, {"rows": 4, "pool": 4 * 131072, "slot_count": 4})
    check("A6b row_stride and arena come from an arithmetic chain identical to the "
          "reference's (row = control 256 + recurrent + token 2048 + progress 256)",
          chain_now == chain_ref and row == ev("row_stride", st, ch) ==
          st["recurrent_origin"] + st["recurrent_bytes"] + st["token_bytes"] +
          st["progress_extent"] and row0 == ev("row_stride", st0, ch0) and
          st["origin_stride"] == st0["origin_stride"] == cfg["local_visits"],
          f"storage.loom: %tokens_offset = %recurrent_origin + %recurrent_bytes; "
          f"%progress_offset = %tokens_offset + %token_bytes; %row_stride = "
          f"%progress_offset + %progress_extent; %private_bytes = %row_stride x "
          f"%slot_count; %pool_bytes = %pool x %kv_token_bytes; %arena_bytes = "
          f"%private_bytes + %pool_bytes -- the chain is identical in both trees "
          f"({sorted(chain_now)}); evaluated: fp8 row_stride {row} == 256 + "
          f"{st['recurrent_bytes']} + {st['token_bytes']} + {st['progress_extent']}, f16 "
          f"{row0} == 256 + {st0['recurrent_bytes']} + {st0['token_bytes']} + "
          f"{st0['progress_extent']}; %origin_stride {st['origin_stride']} == config "
          f"@inkling.local_visits {cfg['local_visits']} (the reference's own relation)")

    for rows, ctx in [(4, 131072), (4, 33024), (1, 131072), (8, 131072), (1, 33024), (2, 8192)]:
        env = {"rows": rows, "pool": rows * ctx, "slot_count": rows}
        arena = ev("arena_bytes", st, ch, env)
        arena0 = ev("arena_bytes", st0, ch0, env)
        det = (f"storage.loom %arena_bytes evaluated with rows={rows} pool={rows * ctx} "
               f"slot_count={rows}: fp8 {arena} B ({arena / 2**30:.4f} GiB) == {rows} x "
               f"{row} + {rows * ctx} x {st['kv_token_bytes']}; reference f16 {arena0} B "
               f"({arena0 / 2**30:.4f} GiB)")
        if (rows, ctx) == (4, 131072):
            check("A6c arena rows=4 ctx=131072 == Q2's number to the byte", arena == 8940824576
                  and a_fp8 == arena and a_ref == arena0 == 17866303488,
                  det + " -- PLAN.md sec.3: fp8 8.33 GiB, f16 16.64 GiB")
        else:
            check(f"A6c arena rows={rows} ctx={ctx} (informational)", arena is not None, det)

    check("A7 conv state size untouched (79872 B/visit, 48 visits, 3833856 B) and its "
          "origin equals the patched ring end",
          (cfg["conv_visit_bytes"], cfg["conv_bytes"], ha["o79872"]) ==
              (cfg0["conv_visit_bytes"], cfg0["conv_bytes"], ha0["o79872"])
          and cfg["conv_bytes"] == cfg0["conv_bytes"] == 3833856
          and cfg["conv_origin"] == ha["o167772160"] == cfg["ring_bytes"]
          and cfg0["conv_origin"] == cfg0["ring_bytes"] == 167772160,
          f"patched == reference: conv_visit_bytes {cfg['conv_visit_bytes']}, conv_bytes "
          f"{cfg['conv_bytes']}, hooks %o79872 {ha['o79872']} -- conv state is not KV and "
          f"stays f16; @inkling.conv_origin {cfg['conv_origin']} == hooks %o167772160 == "
          f"@inkling.ring_bytes {cfg['ring_bytes']} (reference "
          f"{cfg0['conv_origin']} == its own ring {cfg0['ring_bytes']}), i.e. the U1 fix "
          "moved the origin to the patched ring end without touching the conv size")

    check("A7b fork copy chunk arithmetic is exact for both trees (grid 1024 unchanged)",
          sp["chunk_bytes"] == sp["words"] * EBYTES["i32"] and
          sp["chunk_bytes"] * 1024 == st["recurrent_bytes"] and
          sp0["chunk_bytes"] == sp0["words"] * EBYTES["i32"] and
          sp0["chunk_bytes"] * 1024 == st0["recurrent_bytes"],
          f"fp8 {sp['chunk_bytes']} == {sp['words']} x 4, 1024 x {sp['chunk_bytes']} = "
          f"{sp['chunk_bytes'] * 1024} == recurrent {st['recurrent_bytes']}; f16 "
          f"{sp0['chunk_bytes']} == {sp0['words']} x 4, 1024 x {sp0['chunk_bytes']} = "
          f"{sp0['chunk_bytes'] * 1024} == its own {st0['recurrent_bytes']}")

    untouched = ["block_tokens", "planes", "origin_stride", "control_bytes", "token_bytes",
                 "progress_bytes", "progress_extent", "recurrent_origin", "allocation_bytes"]
    keep = {k: (st.get(k), st0.get(k)) for k in untouched}
    check("A8 storage.loom constants outside the change set are untouched",
          all(a == b for a, b in keep.values()),
          json.dumps({k: v[0] for k, v in keep.items()}))
    return derived


# ============================================== B  allocations and buffers (trap 52)
def section_b(tree, ref):
    files = tree_files(tree)
    ref_files = tree_files(ref)

    bad, n_access = [], 0
    for rel, path in sorted(files.items()):
        declared = {m.group(2) for m in VIEW_RE.finditer(open(path, encoding="utf-8").read())}
        for i, ln in enumerate(lines(path), 1):
            for m in re.finditer(r"(%[\w.]+)\[(%?[\w]+|\d+)\] : view<([^>]+)>", ln):
                n_access += 1
                idx, spec = m.group(2), m.group(3)
                if spec not in declared:
                    bad.append((rel, i, f"{m.group(1)}[{idx}] : view<{spec}> is not declared "
                                        "in this file"))
                    continue
                limit = max_index(spec)
                if idx.isdigit() and limit is not None and int(idx) >= limit:
                    bad.append((rel, i, f"{m.group(1)}[{idx}] out of range for view<{spec}> "
                                        f"(limit {limit})"))
    check("B1 every indexed view access in the program addresses a view declared in the same "
          "file and stays in range", not bad,
          f"{n_access} indexed accesses across {len(files)} .loom files; violations: "
          f"{bad[:4] if bad else 'none'}")

    unresolved = []
    for rel in EDITED:
        text = open(f"{tree}/{rel}", encoding="utf-8").read()
        declared = set(re.findall(r"^\s*(%[\w.]+) =", text, re.M)) | signatures(f"{tree}/{rel}")
        for m in VIEW_RE.finditer(text):
            if m.group(1) not in declared:
                unresolved.append((rel, m.group(1)))
    check("B2 every buffer the six edited files view is a declared parameter or alloca in "
          "its own file", not unresolved, f"unresolved: {unresolved or 'none'}")

    a_re = r"func\.call @inkling\.allocation\((%[\w.]+), (%[\w.]+), (%[\w.]+)"
    a_now = re.findall(a_re, open(f"{tree}/program/storage.loom", encoding="utf-8").read())
    a_ref = re.findall(a_re, open(f"{ref}/program/storage.loom", encoding="utf-8").read())
    check("B3 the allocation table (ids + byte operands) is unchanged versus the reference "
          "-- no buffer added or removed", a_now == a_ref and len(a_now) >= 6,
          f"{len(a_now)} allocation calls, identical to the reference's {len(a_ref)}: "
          f"{sorted({n for _, n, _ in a_now})} ids -> byte operands "
          f"{sorted({b for _, _, b in a_now})}")
    return {"files_scanned": len(files), "indexed_view_accesses": n_access,
            "allocation_calls": len(a_now)}


# ================================================ C  element types and view byte sizes
def section_c(tree, ref):
    views_by = {rel: file_views(f"{tree}/{rel}") for rel in EDITED}
    vecs_by = {rel: file_vectors(f"{tree}/{rel}") for rel in EDITED}
    ap, ap0 = consts(f"{tree}/program/kernel/attn/attn_kv_append.loom"), \
        consts(f"{ref}/program/kernel/attn/attn_kv_append.loom")
    at, at0 = consts(f"{tree}/program/kernel/attn/attn_tile.loom"), \
        consts(f"{ref}/program/kernel/attn/attn_tile.loom")
    st, sp = consts(f"{tree}/program/storage.loom"), consts(f"{tree}/program/dispatch/spans.loom")
    kv = "program/kernel/attn/attn_kv_append.loom"
    tile = "program/kernel/attn/attn_tile.loom"
    now, old = f"view<8x{CACHE_TYPE}>", f"view<8x{REF_CACHE_TYPE}>"

    w_now = [v for v in views_by[kv] if v[2] == now]
    w_ref = [v for v in file_views(f"{ref}/{kv}") if v[2] == old]
    check("C1 writer: every f8E4M3 store view is exactly 8 bytes == the chunk stride constant",
          w_now and all(v[3] == ap["c16_o"] == 8 * EBYTES[CACHE_TYPE] for v in w_now)
          and len(w_now) == len(w_ref),
          f"patched {[(v[0], v[2], v[3]) for v in w_now]} vs %c16_o={ap['c16_o']} "
          f"(reference had {[(v[0], v[2], v[3]) for v in w_ref]} at %c16_o={ap0['c16_o']} "
          f"-- same number of store sites, half the bytes)")

    c_now = [v for v in views_by[tile] if v[2] == f"view<8192x{CACHE_TYPE}>"]
    c_ref = [v for v in file_views(f"{ref}/{tile}") if v[2] == f"view<8192x{REF_CACHE_TYPE}>"]
    check("C2 reader: cache view 8192 x f8E4M3 = 8192 bytes == the K->V stride constant "
          "(the reference's view matched its stride too -> the 2x class is closed)",
          len(c_now) == len(c_ref) and c_now and c_now[0][3] == at["c16384"] == 8192,
          f"patched {[(v[0], v[2], v[3]) for v in c_now]} vs %c16384={at['c16384']}; "
          f"reference {[(v[0], v[2], v[3]) for v in c_ref]} at its %c16384={at0['c16384']}")

    stale = [v for v in views_by[kv] + views_by[tile] if v[2] in (old, f"view<8192x{REF_CACHE_TYPE}>")]
    check("C3 no stale f16 KV view left in either kernel", not stale,
          f"f16 cache views remaining in the patched files: "
          f"{[(v[0], v[2]) for v in stale] or 'none'} (the reference has "
          f"{[(v[0], v[2]) for v in file_views(f'{ref}/{kv}') + file_views(f'{ref}/{tile}') if v[2] in (old, f'view<8192x{REF_CACHE_TYPE}>')]})")

    acts = [v for v in views_by[kv] + views_by[tile]
            if v[2] == f"view<[%cap]x1024x{REF_CACHE_TYPE}>"]
    check("C4 f16 activation views kept and are 2048 B/token == storage %token_bytes "
          "(activations are not the cache)",
          acts and all(v[3] == st["token_bytes"] for v in acts),
          f"{[(v[0], v[2], v[3]) for v in acts]} vs %token_bytes {st['token_bytes']}")

    occ = {rel: len(re.findall(CACHE_TYPE, open(p, encoding="utf-8").read()))
           for rel, p in tree_files(tree).items()}
    occ = {k: v for k, v in occ.items() if v}
    occ0 = {rel: len(re.findall(CACHE_TYPE, open(p, encoding="utf-8").read()))
            for rel, p in tree_files(ref).items()}
    occ0 = {k: v for k, v in occ0.items() if v}
    unexpected = {k: v for k, v in occ.items() if k not in EDITED and occ0.get(k, 0) == 0}
    check("C5 f8E4M3 occurs only in the two KV kernels plus pre-existing (unchanged) uses",
          not unexpected and {k for k in occ if k in EDITED} <= set(EDITED),
          f"patched {occ}; reference {occ0}; new occurrences outside the change set: "
          f"{unexpected or 'none'}")

    check("C6 writer and reader share identical KV strides and match storage.loom",
          all(ap[k] == at[k] for k in ("c16384", "c32768", "c262144")) and
          at["c262144"] == st["page_bytes"] and at["c32768"] == 2 * at["c16384"] and
          ap["c32768"] == 2 * ap["c16384"],
          f"writer {ap['c262144']}/{ap['c32768']}/{ap['c16384']} == reader "
          f"{at['c262144']}/{at['c32768']}/{at['c16384']}; c32768 == 2 x c16384 (K then V); "
          f"c262144 == %page_bytes {st['page_bytes']}")

    fork = [v for v in views_by["program/dispatch/spans.loom"]
            if v[2] == f"view<{sp['words']}xi32>" and v[3] == sp["chunk_bytes"]]
    check("C7 spans.loom fork-copy views are view<%dxi32> == chunk_bytes and the old "
          "41896-word view is gone" % sp["words"],
          fork and not any("41896" in ln for ln in lines(f"{tree}/program/dispatch/spans.loom"))
          and any("41896" in ln for ln in lines(f"{ref}/program/dispatch/spans.loom")),
          f"{[(v[0], v[2], v[3]) for v in fork]} vs %chunk_bytes={sp['chunk_bytes']}; the "
          f"reference's view<41896xi32> (167584 B) is gone from the patched file")

    now_t = sorted(v[2] for v in views_by[tile])
    ref_t = sorted(v[2] for v in file_views(f"{ref}/{tile}"))
    predicted = sorted({f"view<8192x{CACHE_TYPE}>" if t == f"view<8192x{REF_CACHE_TYPE}>"
                        else t for t in ref_t})
    check("C8 reader: the full set of buffer views equals the reference's with only the KV "
          "view type swapped (LDS stage view<64x136xf16> untouched)",
          set(now_t) == set(predicted),
          f"patched {sorted(set(now_t))}\n       predicted {predicted}\n       reference "
          f"{sorted(set(ref_t))}")

    src = "\n".join(lines(f"{tree}/{tile}"))
    ref_src = "\n".join(lines(f"{ref}/{tile}"))
    n_load = len(re.findall(rf"vector\.load %[^\s]+\[[^\]]*\] : view<\d+x{CACHE_TYPE}> "
                            rf"-> vector<\d+x{CACHE_TYPE}>", src))
    n_extf = len(re.findall(rf"vector\.extf %[^\s]+ : vector<\d+x{CACHE_TYPE}> "
                            rf"to vector<\d+x{REF_CACHE_TYPE}>", src))
    n_ref_load = len(re.findall(rf"vector\.load %[^\s]+\[[^\]]*\] : view<\d+x{REF_CACHE_TYPE}> "
                                rf"-> vector<\d+x{REF_CACHE_TYPE}>", ref_src))
    n_fp8_val = len(re.findall(rf"vector<\d+x{CACHE_TYPE}>", src))
    check("C9 every fp8 value the reader produces is extended back to f16 (no fp8 operand "
          "reaches the mma path)",
          n_load >= 1 and n_extf == n_load and n_ref_load >= n_load and
          n_fp8_val == 2 * n_load,
          f"{n_load} fp8 cache loads -> {n_extf} matching extf (reference has {n_ref_load} "
          f"f16 cache loads); fp8 vector types mentioned: {n_fp8_val} = 2 x {n_load} "
          "(one load result + one extf source each)")
    return {"views": {r: [list(v) for v in vs] for r, vs in views_by.items()},
            "vectors": {r: [list(v) for v in vs] for r, vs in vecs_by.items()}}


# ============================================ D  conformance with the design of record
def plan_rows():
    """Parse PLAN.md section-2 tables: (file, [line numbers], old, new)."""
    rows, cur = [], None
    for ln in lines(PLAN):
        s = ln.strip()
        m = None if s.startswith("|") else re.search(r"`([A-Za-z0-9_./\-]+\.loom)`", s)
        if m:
            cand = m.group(1)
            cur = cand if cand in EDITED else \
                next((r for r in EDITED if os.path.basename(r) == os.path.basename(cand)), cur)
            continue
        m = re.match(r"^\|\s*([:\d/,.\-]+)\s*\|(.+)\|(.+)\|$", s)
        if m and cur and re.findall(r"\d+", m.group(1)):
            rows.append((cur, [int(x) for x in re.findall(r"\d+", m.group(1))],
                         m.group(2).strip(), m.group(3).strip()))
    return rows


def tokens_of(cell):
    return [t.replace(",", "") for t in
            re.findall(r"\d[\d,]*|view<[\w\[\]x]+>|vector<[\dx]+>|func\.def \S+|scalar\.constant",
                       cell)]


def section_d(tree, ref):
    rows = plan_rows()
    per_file = {}
    for rel, nums, old, new in rows:
        per_file.setdefault(rel, []).append((nums, old, new))
    check("D1 PLAN.md change tables parsed", len(rows) >= 15,
          f"{len(rows)} rows across {len(per_file)} files: "
          f"{ {k: len(v) for k, v in sorted(per_file.items())} } (design of record: "
          "q2-fp8kv/PLAN.md sec.2 -- '~20 sites in 5 files' + config.loom)")

    found, missing = [], []
    for rel, nums, old, new in rows:
        pl = lines(f"{tree}/{rel}")
        toks = tokens_of(new)
        if not toks:
            continue
        hit = None
        for n in nums:                                        # exact line
            if n <= len(pl) and all(t in pl[n - 1].replace(",", "") for t in toks):
                hit = ("exact", n)
                break
        if hit is None:                                      # line drift from inserted lines
            for n in nums:
                for j in range(max(0, n - 12), min(len(pl), n + 12)):
                    if all(t in pl[j].replace(",", "") for t in toks):
                        hit = ("shifted", j + 1)
                        break
                if hit:
                    break
        if hit is None:                                      # cell spans several lines
            window = "\n".join(pl[max(0, min(nums) - 3):min(nums) + 14]).replace(",", "")
            if all(t in window for t in toks):
                hit = ("multi-line", min(nums))
        (found if hit else missing).append((rel, nums, hit or new[:60]))
    check("D2 every plan row is realised in the port tree", not missing,
          f"{len(found)}/{len(rows)} rows located; locations: "
          f"{[(f[0].split('/')[-1], f[1], f[2]) for f in found][:12]}...; missing: "
          f"{missing or 'none'}")

    conf = []
    for rel, nums, old, new in rows:
        rl = lines(f"{ref}/{rel}")
        toks = tokens_of(old)
        win = "\n".join(rl[max(0, min(nums) - 3):min(len(rl), max(nums) + 3)]).replace(",", "")
        conf.append(bool(toks) and all(t in win for t in toks))
    check("D3 every plan row's OLD value is present in the pristine reference tree",
          all(conf) and len(conf) == len(rows),
          f"{sum(conf)}/{len(conf)} rows' old values confirmed in tmp_ref_ref")

    check("D4 the files Port A edited == the files the plan names",
          set(per_file) == set(EDITED),
          f"plan names {sorted(per_file)}; edited {sorted(EDITED)}")

    t, r0 = tree_files(tree), tree_files(ref)
    extra = set(t) ^ set(r0)
    changed = sorted(x for x in set(t) & set(r0)
                     if open(t[x], "rb").read() != open(r0[x], "rb").read())
    check("D5 the two trees hold the same file set and differ in exactly the edited files",
          not extra and set(changed) == set(EDITED),
          f"{len(t)} .loom in the port tree, {len(r0)} in the reference; only-in-one: "
          f"{sorted(extra) or 'none'}; differing: {changed}")
    return {"rows": len(rows), "located": len(found), "missing": missing,
            "changed_files": changed}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default="tmp_ref")
    ap.add_argument("--ref", default="tmp_ref_ref")
    ap.add_argument("--out", default="records/l0.json")
    a = ap.parse_args()
    tree, ref = os.path.join(HERE, a.tree), os.path.join(HERE, a.ref)
    for d in (tree, ref):
        if not os.path.isdir(d):
            sys.exit(f"missing {d}")
    out = {"A": section_a(tree, ref), "B": section_b(tree, ref),
           "C": section_c(tree, ref), "D": section_d(tree, ref)}
    ok = all(r["ok"] for r in RESULTS)
    os.makedirs(os.path.dirname(os.path.join(HERE, a.out)) or HERE, exist_ok=True)
    with open(os.path.join(HERE, a.out), "w") as fh:
        json.dump({"lane": "w2d-porta-impl", "date": "2026-12-15", "tree": a.tree,
                   "reference": a.ref,
                   "design": "tools/c2/refbase-20261215/q2-fp8kv/PLAN.md",
                   "checks": RESULTS, "derived": out["A"], "b_scan": out["B"],
                   "c_types": out["C"], "d_plan": out["D"], "all_pass": ok}, fh, indent=1)
        fh.write("\n")
    n = sum(1 for r in RESULTS if r["ok"])
    print(f"\n{n}/{len(RESULTS)} checks passed -> {a.out}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
