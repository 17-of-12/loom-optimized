#!/usr/bin/env python3
"""sites.py — load-site inventory for the nt-hint campaign (L1).

Parses a program source (here the deployed
`/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom`, sha 113c95b7...) and reports, per
kernel: every load op it performs (its own body plus the loads that reach it through
inlined `func.def` callees and through `template.def`/`template.apply` instantiation),
which operand each load reads, its byte width, and per-kernel totals split by operand
category (expert weight / expert scale / attention weight / KV / activation /
metadata). It also records the program's own token-count dispatch, which decides
*which* kernels a measured 4-row decode step runs — the fact that decides the variant
scope for this campaign.

Usage:
    sites.py <llm.loom> [--out records/sites.json] [--md records/SITES.md] [--all]

`--all` keeps every kernel in the table; the default restricts it to kernels that
participate in the nvfp4 weight stream (nvfp4 in the name or in an operand), which is
what the cache-hint window is about. Exits non-zero if a structural invariant fails.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

# ------------------------------------------------------------------ types ---------
ELEM_BYTES = {"i1": 0, "i8": 1, "i16": 2, "i32": 4, "i64": 8,
              "f16": 2, "f32": 4, "f64": 8, "f8E4M3": 1, "f8E5M2": 1,
              "f8E8M0FNU": 1, "f4E2M1FN": 1}


def type_bytes(t):
    """Byte width of `i8`, `f32`, `vector<4xf32>`, `view<382205952xi8>`,
    `view<32x4x4xf32>`; None if the element type is unknown."""
    if not t:
        return None
    t = t.strip().rstrip(";")
    m = re.match(r"^(?:view|vector|tensor)<(.+)>$", t)
    if m:
        parts = m.group(1).split("x")
        elem, dims = parts[-1], parts[:-1]
        if elem not in ELEM_BYTES or not all(d.isdigit() for d in dims):
            return None
        n = 1
        for d in dims:
            n *= int(d)
        return n * ELEM_BYTES[elem]
    return ELEM_BYTES.get(t)


# ----------------------------------------------------------------- parsing --------
HEADER_RE = re.compile(
    r"^(kernel\.def|func\.def|template\.decl|template\.def|config\.def|type\.def|"
    r"program\.def|command\.def)\s*(?:<\s*@([A-Za-z0-9_.]+)\s*>)?(.*)$")
NAME_RE = re.compile(
    r"(?:target\(([^)]*)\)\s*)?(?:public\s+|private\s+|inline\s+|export\s*(?:\(([^)]*)\))?\s*)?"
    r"@([A-Za-z0-9_.]+)\s*(\(([^)]*)\))?")
DECL_AT_RE = re.compile(r"(kernel\.def|func\.def|template\.def|config\.def|command\.def)"
                       r"\s*(?:<\s*@([A-Za-z0-9_.]+)\s*>)?(.*)$")
CALL_ANY_RE = re.compile(
    r"(?:func\.call|kernel\.launch|template\.apply)\s*(?:<\s*@([A-Za-z0-9_.]+)\s*>)?\s*"
    r"@?([A-Za-z0-9_.]+)\s*(?:\[[^\]]*\])?\s*\(([^)]*)\)")
LOAD_ANY_RE = re.compile(
    r"(?:(%[\w.,\s]+?)\s*=\s*)?(vector\.load|view\.load|scalar\.load)\s+"
    r"(%[\w.]+)\s*(?:\[[^\]]*\]|\([^\)]*\))?\s*(\{[^}]*\})?\s*:\s*"
    r"(\S+)(?:\s*->\s*([^\s;]+))?")


class Unit:
    """One declaration: name, target, parameters, its own load ops and its callees."""

    __slots__ = ("name", "kind", "target", "params", "loads", "calls", "views", "aliases",
                 "body", "is_nvfp4")

    def __init__(self, name, kind, target, params, loads, calls, views, aliases, body=()):
        self.name, self.kind, self.target = name, kind, target
        self.params, self.loads, self.calls = params, loads, calls
        self.views, self.aliases = views, aliases
        self.body = list(body)
        # `nvfp4` in the name or in any operand/type: the set the cache-hint window is about.
        self.is_nvfp4 = ("nvfp4" in name) or any("nvfp4" in str(l.get("dst_type", ""))
                                                 for l in loads) or bool(body) and (
            "nvfp4" in " ".join(body[:64]))


def norm_params(raw):
    """`(%x: buffer, %y: index)` body -> `['%x', '%y']`."""
    return [p.split(":")[0].strip() for p in raw.split(",") if p.strip()]


def parse_units(text):
    """Parse every top-level declaration into Units (memo-safe, single pass).

    Handles the header shapes present in real programs:
      kernel.def target(@rdna4) export("K") @K(%a: index, ...)   (index params)
      kernel.def export("K") @K(%a: index, ...)                   (default target)
      `} launch(%x: buffer, %w: view<...>) {`                      (buffer params)
      template.def<@T> target(@rdna4) @T_rdna4(...) {              (aliased template)
      func.def private inline @f(...)                              (inline helper)
      command.def public target(@device) @llm_advance() launch(...)
    """
    lines = text.split("\n")
    heads = [(i, HEADER_RE.match(l)) for i, l in enumerate(lines) if HEADER_RE.match(l)]
    units, dupes = {}, 0
    for n, (i, m) in enumerate(heads):
        kind, angle, rest = m.group(1), m.group(2), m.group(3)
        end = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
        body = lines[i + 1:end]
        nm = NAME_RE.search(rest) if kind != "kernel.def" else NAME_RE.search(rest)
        if not nm and angle:
            name, target, pgrp = angle, "", ""
        elif nm:
            target = nm.group(1) or ""
            name = nm.group(3) or angle
            pgrp = nm.group(5) or ""
        else:
            continue
        aliases = [angle] if angle and angle != name else []
        params = norm_params(pgrp)
        # a kernel/command/template body may re-declare parameters on a `} launch(...)`
        # or `launch(...)` line — those are the buffer parameters used by the body.
        for raw in body:
            ls = re.match(r"^\}?\s*launch\s*\(([^)]*)\)\s*\{?\s*$", raw.strip())
            if ls:
                lp = norm_params(ls.group(1))
                if lp:
                    params = lp
                break
        loads, calls, views = [], [], {}
        for raw in body:
            line = raw.strip()
            if not line:
                continue
            pm = re.match(r"^(%[\w.]+)\s*=\s*command\.parameter\s+(%[\w.]+)\s*,\s*"
                          r"\"([^\"]+)\"\s*(?::\s*(view<[^>]+>|[a-z0-9_]+))?", line)
            if pm:
                views[pm.group(1)] = pm.group(3)          # view var -> tensor name
                continue
            vm = re.match(r"^(%[\w.]+)\s*=\s*buffer\.view\s+(%[\w.]+)(?:\[[^\]]*\])?\s*"
                          r"(?::\s*\w+\s*->\s*(view<[^>]+>|[a-z0-9_]+))?", line)
            if vm:
                if vm.group(1) not in views:
                    views[vm.group(1)] = vm.group(2)      # view var -> buffer var
                continue
            lm = LOAD_ANY_RE.search(line)
            if lm:
                dst_t = lm.group(6) or lm.group(5)
                loads.append({"op": lm.group(2), "view": lm.group(3), "dst_type": dst_t,
                              "bytes": type_bytes(dst_t), "attrs": (lm.group(4) or "").strip()})
                continue
            cm = CALL_ANY_RE.search(line)
            if cm:
                callee = cm.group(1) or cm.group(2)
                args = norm_params(cm.group(3))
                if callee and callee != name:
                    calls.append((callee, args))
        if name in units:
            dupes += 1
            if units[name].params and len(params) < len(units[name].params):
                continue                                  # keep the richest declaration
        units[name] = Unit(name, kind, target, params, loads, calls, views, aliases,
                       body)
    return units, dupes


def inline(name, units, _stack=()):
    """Every load op reachable from `name` (its own plus every callee's, transitively).
    Returns [(op, view_var, dst_type, bytes, via_path)] with via_path naming the chain,
    so a load inside `@g_nvfp4_values` stays attributed to the caller that inlines it.
    Memoised: this is what makes the whole program parse in seconds, not minutes."""
    u = units.get(name)
    if u is None:
        return []
    own = [(l["op"], l["view"], l["dst_type"], l["bytes"], (name,)) for l in u.loads]
    out = list(own)
    if name in _stack:
        return out
    for callee, args in u.calls:
        if callee in units:
            for s in inline(callee, units, _stack + (name,)):
                out.append((s[0], s[1], s[2], s[3], (name,) + s[4][1:] if False else (name, callee)))
    return out


INLINE_CACHE = {}


def inline_cached(name, units):
    if name in INLINE_CACHE:
        return INLINE_CACHE[name]
    v = inline(name, units)
    INLINE_CACHE[name] = v
    return v


def resolve(var, unit, depth=0):
    """%view -> the operand name it reads (tensor name via command.parameter, or the
    buffer var it was cast from)."""
    while depth <= 8:
        nxt = unit.views.get(var)
        if nxt is None:
            return var
        var = nxt
        depth += 1
    return var


CATEGORIES = [
    ("w_expert", r"\.ffn_(gate_up|down)_exps\.(weight|scale|scales|nvfp4_b32|nvfp4_scales)$"),
    ("w_attn",   r"\.attn_(qkv|o|q|k|v)\.weight$|\.attn_norm\.weight$"),
    ("w_dense",  r"\.double_stream\.|\.ffn_(gate|up|down|up_proj|gate_proj|down_proj)\.weight$"),
    ("w_other",  r"\.(weight|bias|scale|scales)$"),
]


def classify(operand, is_param):
    """Operand category. `operand` is a tensor name (`blk.7.ffn_down_exps.nvfp4_scales`)
    or a bare buffer (`%x`, `%s_w1`)."""
    if operand.startswith("blk.") or re.match(r"^[a-z_]+\.\d+\.", operand):
        for cat, pat in CATEGORIES:
            if re.search(pat, operand):
                return cat
        return "other_named"
    if re.search(r"KVCache|kvcache|\.cache\.|_k_view|_v_view", operand):
        return "kv"
    if re.search(r"tile_info|rowmap|row_map|slot|rowcount|row_count|indices|_ids?$", operand):
        return "metadata"
    if re.search(r"scales?$", operand):
        return "scale"
    if re.search(r"weight", operand) or re.match(r"^%w(\w*)?$", operand) \
            or re.search(r"(^|_)w\d*$", operand.lstrip("%")):
        # `%w`, `%wv`, `%w1`, `%s_w1`: a weight register even when the tensor name is
        # only visible at the call site (checked before the activation rule).
        return "weight_generic"
    if re.search(r"^%(x|h|act|input|output|out|temp|gus|h16|h16q|s_h|activations|hidden|"
                 r"q|k|v|y)(\w*)$", operand):
        return "activation"
    return "other"


def t_dispatch(text):
    """The program's own token-count dispatch, verbatim (this decides which kernels a
    decode step runs and therefore what the NT variant must cover)."""
    out = {}
    m = re.search(r"^\s*(%\w+)\s*=\s*config\.get\s+(@llm\.tokens)\s*:\s*index\s*$", text, re.M)
    if m:
        out["t"] = "%s = %s" % (m.group(1), m.group(2))
    for name in ("single", "gemm", "big", "huge"):
        pat = r"^\s*(%" + name + r")\s*=\s*index\.cmp\s+([a-z]+),\s*(%\w+),\s*(%\w+)\s*:\s*index\s*$"
        m = re.search(pat, text, re.M)
        if m:
            out[name] = "%s = index.cmp %s, %s, %s" % (m.group(1), m.group(2), m.group(3),
                                                       m.group(4))
    if out.get("t") and out.get("single") and out.get("gemm"):
        out["reading"] = ("t = token-rows in the step; single = t==1, gemm = t>=64 "
                          "(big = t>=128, huge = t>=256). A 4-row decode step is t=4: it "
                          "takes neither the single-token path nor the generated gemm path, "
                          "so it runs the authored *_r4 kernels.")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("program")
    ap.add_argument("--out")
    ap.add_argument("--md")
    ap.add_argument("--all", action="store_true", help="table every kernel, not just nvfp4 ones")
    args = ap.parse_args()

    text = open(args.program).read()
    sha = hashlib.sha256(text.encode()).hexdigest()
    units, dupes = parse_units(text)
    kinds = {}
    for u in units.values():
        kinds[u.kind] = kinds.get(u.kind, 0) + 1
    checks = {"declarations": len(units), "duplicate_names_collapsed": dupes,
              "by_kind": kinds, "declared_kernels": sum(
                  1 for l in text.split("\n") if l.startswith("kernel.def"))}
    ok = checks["declarations"] > 0 and checks["by_kind"].get("kernel.def", 0) > 0

    t_ranges = t_ranges_for(text, units)

    rows = []
    for name in sorted(units):
        u = units[name]
        if u.kind != "kernel.def":
            continue
        sites = inline_cached(name, units)
        # --- own-body operand table: bytes per parameter this kernel reads ---------
        per_param = {}
        for op, view, dst_t, b, _path in sites:
            operand = resolve(view, u)
            if operand not in u.params and view not in u.views:
                continue
            per_param[operand] = max(per_param.get(operand, 0), b or 0)
        # --- instances: what the kernel is actually launched with ------------------
        instances = []
        for callee, c_args in call_sites_of(name, units):
            env = dict(zip(u.params, [expand_arg(a, callee, units) for a in c_args]))
            per_op = {}
            for op, view, dst_t, b, _p in sites:
                key = resolve(view, u)
                tgt = env.get(key, key) if key.startswith("%") else key
                cat = classify(tgt, True)
                if cat == "other":
                    continue
                per_op[tgt] = per_op.get(tgt, 0) + (b or 0)   # sum: every site streams
            instances.append({
                "call_site": callee,
                "args": c_args[:8],
                "operands_by_target": per_op,
                "weight_bytes": sum(v for k, v in per_op.items()
                                    if classify(k, True) in ("w_expert", "w_attn", "w_dense",
                                                             "w_other", "scale", "weight_generic")),
            })
        nvfp4 = ("nvfp4" in name) or any("nvfp4" in (s.get("attrs") or "") for s in u.loads) \
            or any("nvfp4" in str(k) for k in per_param)
        if not args.all and not nvfp4:
            continue
        w_bytes = sum(i["weight_bytes"] for i in instances) / max(len(instances), 1)
        rows.append({
            "kernel": name,
            "target": u.target,
            "nvfp4": bool(nvfp4),
            "load_sites_own": len(u.loads),
            "load_sites_inlined": len(sites),
            "bytes_per_body": sum(s[3] or 0 for s in sites),
            "max_load_bytes": max([s[3] or 0 for s in sites] or [0]),
            "weight_bytes_per_launch": int(round(w_bytes)),
            "t_ranges": t_ranges.get(name, "unreachable"),
            "params_bytes": {k: v for k, v in sorted(per_param.items(), key=lambda kv: -kv[1])[:10]},
            "instances": instances[:6],
            "instance_count": len(instances),
        })
    ok = ok and bool(rows)

    out = {"program": os.path.abspath(args.program), "program_sha256": sha,
           "parser": {"checks": checks, "inline_cache_entries": len(INLINE_CACHE)},
           "dispatch": t_dispatch(text), "kernels": rows}
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w") as fh:
            json.dump(out, fh, indent=1)
    out["coverage"] = coverage(rows)
    md = render(out)
    if args.md:
        os.makedirs(os.path.dirname(os.path.abspath(args.md)), exist_ok=True)
        with open(args.md, "w") as fh:
            fh.write(md)
    print(md)
    if not ok:
        sys.stderr.write("ERROR parser invariants: %s\n" % checks)
        sys.exit(1)


def expand_arg(arg, caller, units, depth=0):
    """Resolve one argument of a call site as far as the source allows: a
    `command.parameter` view resolves to its tensor name; a template parameter resolves
    through the template's own call sites, so a kernel reached via
    `template.apply<@sel10_...>(..., %m_gu_3, ...)` is attributed to
    `blk.3.ffn_gate_up_exps.weight` instead of `%a8`."""
    c = units.get(caller)
    if c is None or not arg.startswith("%"):
        return arg
    tgt = c.views.get(arg)
    if tgt is not None:
        return expand_arg(tgt, units.get(tgt, c), units, depth + 1) if str(tgt).startswith("%") else tgt
    if arg in c.params and depth < 4 and c.kind in ("template.def", "config.def", "program.def"):
        for up_caller, up_args in call_sites_of(caller, units):
            i = c.params.index(arg)
            if i < len(up_args):
                return expand_arg(up_args[i], up_caller, units, depth + 1)
    return arg


_CS_CACHE = {}


PRED_LABEL = {("single", "true"): "t=1", ("gemm", "true"): "t>=64", ("gemm", "false"): "t<64",
              ("single", "false"): "t!=1", ("big", "true"): "t>=128", ("big", "false"): "t<128",
              ("huge", "true"): "t>=256", ("huge", "false"): "t<256"}


def guards(lines):
    """line -> the chain of `scf.if` branches enclosing it, as [(pred, branch), ...].

    The file is formatted one brace per line, so a plain brace stack reproduces the
    lexical nesting exactly: `scf.if %p (...) {` pushes (%p, true), `} else {` swaps the
    top to (%p, false), a bare `}` pops. Any other `{...}` block pushes (None, None).
    """
    stack, res = [], {}
    for i, l in enumerate(lines):
        res[i] = [(p, b) for (p, b) in stack if p]
        s = l.strip()
        m_if = re.match(r"scf\.if\s+(\S+)", s)
        m_else = re.match(r"^\}\s*else\b", s)
        if m_if:
            stack.append((m_if.group(1).rstrip("({"), "true"))
        elif m_else:
            if stack:
                pred, _ = stack.pop()
                stack.append((pred, "false"))
        elif s.startswith("}"):
            if stack:
                stack.pop()
        elif s.endswith("{"):
            stack.append((None, None))
    return res


def nm_name(hm):
    """Best-effort declaration name from a header match (used only for call edges)."""
    rest = hm.group(3) if hm.lastindex and hm.lastindex >= 3 else ""
    m = NAME_RE.search(rest or "")
    return m.group(3) if m and m.lastindex and m.lastindex >= 3 else None


def t_ranges_for(text, units):
    """kernel -> the token-count ranges in which it can be launched.

    Direct call sites get their labels from `guards`. Labels then propagate along the
    call graph to a fixpoint, so a kernel that is only ever launched from inside
    `template.def<@sel10...>` (whose own body has no guard) inherits the ranges of the
    `template.apply` sites that instantiate that template.
    """
    lines = text.split("\n")
    g = guards(lines)
    # `template.apply<@sel10_g_moe_ggu_nvfp4_fused_sc_k2304>` names the template's alias;
    # the declarations are `@..._rdna3` / `@..._rdna4`. Credit the canonical name too.
    # every name a declaration answers to -> every declaration of that name. A
    # `template.def<@T> target(@rdna4) @T_rdna4(...)` block is addressed as `@T` by the
    # `template.apply` sites and as `@T_rdna4` by its own header, so both spellings and
    # all target variants must share one label set.
    canon = {}
    for name, u in units.items():
        for a in [name] + list(u.aliases):
            canon.setdefault(a, set()).add(name)
    direct, edges = {}, []
    for i, l in enumerate(lines):
        for m in CALL_ANY_RE.finditer(l):
            callee = m.group(1) or m.group(2)
            if not callee:
                continue
            names = sorted(canon.get(callee, {callee}))
            chain = g.get(i, [])
            labels = {PRED_LABEL.get((p.lstrip("%"), b)) for p, b in chain} - {None}
            for n in names:
                direct.setdefault(n, set()).update(labels)
            head = l[: m.start()].strip()
            caller = None
            hm = HEADER_RE.match(l) or (DECL_AT_RE.match(head) if head else None)
            if hm:
                caller = hm.group(2) or nm_name(hm)
            for n in names:
                direct.setdefault(n, set()).update(labels)
    # edges declared inside units (exact nesting) are the authoritative caller links
    for name, u in units.items():
        for callee, _args in u.calls:
            if callee != name:
                labels = direct.get(name, set())
                edges.append((name, callee, frozenset(labels)))
    labels_of = {k: set(v) for k, v in direct.items()}
    for _ in range(4):                                     # fixpoint (graph depth <= 4)
        changed = False
        for caller, callee, own in edges:
            src = labels_of.get(caller, set()) | own
            if not src:
                continue
            tgt = labels_of.setdefault(callee, set())
            if not src <= tgt:
                tgt |= src
                changed = True
        if not changed:
            break
    return {k: ", ".join(sorted(v)) or "unreachable" for k, v in labels_of.items()}


def call_sites_of(name, units):
    """All (caller, args) places `name` is invoked, from the per-unit call graph."""
    if not _CS_CACHE:
        idx = {}
        for n, u in units.items():
            for callee, args in u.calls:
                idx.setdefault(callee, []).append((n, args))
        _CS_CACHE.update(idx)
    return _CS_CACHE.get(name, [])


def coverage(rows):
    """The decision the site table exists to support: which kernels the measured 4-row
    decode step (t=4) runs, what fraction of the program's nvfp4 weight stream they
    carry, and therefore what the NT variant must mark."""
    decode = [r for r in rows if r["nvfp4"] and ("t<64" in r["t_ranges"] or "t=1" in r["t_ranges"])]
    prefill = [r for r in rows if r["nvfp4"] and "t>=64" in r["t_ranges"]]
    other = [r for r in rows if r["nvfp4"] and r not in decode and r not in prefill]
    db = sum(r["weight_bytes_per_launch"] * r["instance_count"] for r in decode)
    pb = sum(r["weight_bytes_per_launch"] * r["instance_count"] for r in prefill)
    ob = sum(r["weight_bytes_per_launch"] * r["instance_count"] for r in other)
    tot = db + pb + ob
    L = ["",
         "Kernels that carry nvfp4 weight bytes, split by the token-count range in which",
         "the program launches them (bytes = weight+scale bytes per launch x instantiations):",
         ""]
    L.append("| range | kernels | weight B | share |")
    L.append("|---|---:|---:|---:|")
    for label, grp, b in (("1<t<64 / t=1 (decode)", decode, db), ("t>=64 (prefill)", prefill, pb),
                          ("other/unreachable", other, ob)):
        L.append("| %s | %d | %s | %s%% |" % (label, len(grp), f"{b:,}",
                                              f"{(100.0 * b / tot):.1f}" if tot else "n/a"))
    L += ["",
          "**Decision:** the NT variant marks every load site in the kernels labelled `yes`",
          "in the nvfp4 column above — the full nvfp4 weight operand set (all instantiations,",
          "decode and prefill paths alike), so no weight load can be left in the cache while",
          "another is marked non-temporal, and the HSACO diff is exactly the cache policy.",
          "",
          "Weight-only marking is deliberate: activation/KV/metadata loads keep their",
          "default policy because the K-cache is re-read every step and must stay resident;",
          "marking it would defeat the purpose of the experiment."]
    return L


def render(out):
    d = out["dispatch"]
    L = ["# nvfp4 weight-load site table — program `%s`" % out["program_sha256"][:12], "",
         "Source: `%s`. Produced by `work/sites.py`; full data in `records/sites.json`."
         % out["program"], "",
         "## Dispatch (verbatim from the program)", ""]
    for k in ("t", "single", "gemm", "big", "huge"):
        if k in d:
            L.append("* `%s`" % d[k])
    L += ["", d.get("reading", ""), "", "## Parser checks", "", "```"]
    for k, v in out["parser"]["checks"].items():
        L.append("%-26s %s" % (k, v))
    L += ["```", "", "## Kernel table", "",
          "Columns: `sites own` = load ops written in the kernel body; `sites inlined` =",
          "including loads that reach the kernel through inlined `func.def` callees (the",
          "nvfp4 dequant helpers are where the authored kernels' weight loads live);",
          "`B/load op` = static byte width of the widest load the kernel issues per operand;",
          "`weight B per launch` = bytes the kernel reads per instantiation (weight + scale",
          "operands only, summed over its inlined load ops); `t-ranges` and `operands` come",
          "from the kernel's call sites in the command body.", "",
          "| kernel | target | sites own | sites inlined | B/load op | weight B per launch | t-ranges | operands (example instantiation) |",
          "|---|---|---:|---:|---:|---:|---|---|"]
    for r in out["kernels"]:
        ops = ", ".join(sorted({o for i in r["instances"] for o in list(i["operands_by_target"])[:6]})[:6]) or "-"
        L.append("| `%s` | %s | %d | %d | %s | %s | %s | %s |" % (
            r["kernel"], r["target"] or "-", r["load_sites_own"], r["load_sites_inlined"],
            f"{r['max_load_bytes']:,}", f"{r['weight_bytes_per_launch']:,}",
            r["t_ranges"], ops))
    L.append("")
    L.append("## What the variant must cover")
    L.append("")
    L.extend(out["coverage"])
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
