#!/usr/bin/env python3
"""kv-sites.py — enumerate every reader/writer of KV-pool bytes in a Loom program.

Written for the apu-kv-fp4-20261207 feasibility study (f4e2m1 + e8m0 KV arena). Derived from
the artifact, not from a docstring: AGENTS.md trap 41 records that gen_fp8.py's docstring says
11 while the live program carries 12, so a count quoted from a docstring is a claim about that
docstring's scope, and the program text is the only admissible source.

WHAT COUNTS AS A KV SITE (the same structural rule arena-geometry-check.py applies)
  1. a definition that CALLS a KV addresser — `func.call @g_kv_offset8(...)` (the 1,024 B/plane
     e4m3 addresser) or `func.call @g_kv_offset(...)` (the 2,048 B/plane f16 addresser); and
  2. a definition that FOLDS A PER-POSITION STRIDE into its own addressing — any
     `%pos_bytes / %position_bytes / %plane_bytes / %block_bytes = index|scalar.constant N`
     where N is a stride this toolchain uses for a KV plane (2048 f16, 1024 e4m3, 544 f4e2m1).
     These are the sites that bypass the shared addresser, which is why a stride change is a
     per-site edit (gen_fp8.py: "in every one of the 11 kernels: %pos_bytes 2048 -> 1024") and
     why the f16 window needed patch_f16_writers.py rather than a one-line change.

For each site it also resolves the VIEWS materialised on those offsets — the exact line an
f4e2m1 payload/scale read would replace — by following the offset symbols transitively through
`index.add / index.scale / index.madd / index.cast / index.sub` from the addresser result.

Usage: kv-sites.py PROGRAM [--json OUT] [--only-kv]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys

DEF_RE = re.compile(r"^(kernel\.def|func\.def|command\.def|template\.def)\b(.*)$")
EXPORT_RE = re.compile(r"export\(\"([^\"]+)\"\)")
AT_NAME_RE = re.compile(r"@([A-Za-z0-9_.]+)")

# the per-position strides a KV region carries in this toolchain
KV_STRIDES = {2048: "f16", 1024: "e4m3", 544: "f4e2m1+e8m0"}

ADDRESSER_RE = re.compile(r"%(?P<res>\w+)\s*=\s*func\.call\s+@g_kv_offset(?P<kind>8|s8|s|_f16)?\s*\(")
DERIVE_RE = re.compile(
    r"%(?P<dst>\w+)\s*=\s*(?:index|scalar)\.(?P<op>add|sub|scale|madd|cast|addi|subi|muli)\b(?P<rest>[^\n]*)")
VIEW_RE = re.compile(
    r"%(?P<view>\w+)\s*=\s*buffer\.view\s+(?P<buf>%?\w+)\[(?P<off>[^\]]+)\]\s*:\s*buffer\s*->\s*(?P<type>\S+)")
LOAD_RE = re.compile(r"\bview\.load|\bvector\.load|\bbuffer\.load\b")
STORE_RE = re.compile(r"\bview\.store|\bvector\.store|\bbuffer\.store\b")
E4M3_RE = re.compile(r"f8E4M3|f8e4m3")
EXTF_RE = re.compile(r"vector\.extf|scalar\.extf")


def parse(path: str):
    defs, lines = [], []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for idx, line in enumerate(fh, 1):
            lines.append(line)
            m = DEF_RE.match(line)
            if m:
                # `kernel.def target(@rdna4) export("g_x_rdna4") @g_x_rdna4(...)`:
                # the export("...") spelling is the addressable root — take it first.
                nm = EXPORT_RE.search(line) or AT_NAME_RE.search(line)
                defs.append((m.group(1), nm.group(1) if nm else "<anonymous>", idx))
    return defs, lines


def body_of(defs, lines, i) -> str:
    start = defs[i][2]
    end = defs[i + 1][2] - 1 if i + 1 < len(defs) else len(lines)
    return "".join(lines[start - 1:end])


def resolve_offsets(body: str):
    """(offset symbol -> origin) and the views built on those symbols.

    Seeds: the results of `func.call @g_kv_offset*`. Then a fixed point over
    index.add/sub/scale/madd/cast so derived addresses (%vo = index.add %ko, %plane_stride)
    are attributed to the region their base came from (AGENTS.md trap 42: trace the command
    binding before concluding two regions alias)."""
    origins = {}                                     # symbol -> 'g_kv_offset8' | 'g_kv_offset'
    for m in ADDRESSER_RE.finditer(body):
        kind = m.group("kind") or ""
        origins[m.group("res")] = "g_kv_offset" if kind == "" else "g_kv_offset" + kind
    changed = True
    while changed:
        changed = False
        for m in DERIVE_RE.finditer(body):
            if m.group("dst") in origins:
                continue
            src = AT_NAME_RE.search(m.group("rest")) if False else re.search(r"%(?:\w+)", m.group("rest"))
            parents = [p[1:] for p in re.findall(r"%(\w+)", m.group("rest"))]
            known = [p for p in parents if p in origins]
            if known:
                origins[m.group("dst")] = origins[known[0]] + "<-" + m.group("op")
                changed = True
    views = []
    for m in VIEW_RE.finditer(body):
        inner = m.group("off").strip()
        if inner.startswith("%") and inner[1:] in origins:
            views.append({"buffer": m.group("buf"), "view": m.group("view"),
                          "type": m.group("type"), "offset": inner,
                          "region": origins[inner[1:]].split("<-")[0]})
    return origins, views


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("program")
    ap.add_argument("--json", default=None)
    ap.add_argument("--only-kv", action="store_true")
    args = ap.parse_args(argv)

    with open(args.program, "rb") as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    defs, lines = parse(args.program)

    rows = []
    for i, (kind, name, lineno) in enumerate(defs):
        body = body_of(defs, lines, i)
        origins, views = resolve_offsets(body)
        calls8 = len(re.findall(r"func\.call\s+@g_kv_offset8\b", body))
        callsf = len(re.findall(r"func\.call\s+@g_kv_offset\b(?!8)", body))
        strides = sorted({(n, int(v)) for n, v in
                          re.findall(r"%(position_bytes|pos_bytes|plane_bytes|block_bytes|"
                                     r"kv_position_bytes)\s*=\s*(?:index|scalar)\.constant\s+(\d+)",
                                     body)})
        kv_strides = [s for s in strides if s[1] in KV_STRIDES]
        is_addresser = kind in ("func.def", "template.def") and name.startswith("g_kv_offset")
        kv = bool(calls8 or callsf or kv_strides or is_addresser)
        if not kv:
            continue
        loads, stores = len(LOAD_RE.findall(body)), len(STORE_RE.findall(body))
        rows.append({
            "name": name, "kind": kind, "line": lineno,
            "calls_g_kv_offset8": calls8, "calls_g_kv_offset_f16": callsf,
            "is_addresser": is_addresser,
            "inline_strides": [{"name": n, "bytes": v, "dtype": KV_STRIDES.get(v, "?")}
                               for n, v in kv_strides],
            "e4m3_sites": len(E4M3_RE.findall(body)), "extf_sites": len(EXTF_RE.findall(body)),
            "loads": loads, "stores": stores,
            "direction": ("read+write" if loads and stores else "read" if loads else
                          "write" if stores else "none"),
            "offset_symbols": len(origins),
            "views_on_kv_offsets": views,
        })

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"schema": "kv-sites/1", "program": args.program, "sha256": sha,
                       "definitions": len(defs), "kv_sites": len(rows), "sites": rows},
                      fh, indent=1, sort_keys=True)

    print("program      %s" % args.program)
    print("sha256       %s" % sha)
    print("definitions  %d (%d kernel.def)" % (len(defs),
          sum(1 for d in defs if d[0] == "kernel.def")))
    print("kv sites     %d definitions resolve KV-pool bytes (addresser call or own stride)"
          % len(rows))
    print()
    hdr = "%-44s %-11s %5s %6s %-22s %6s %6s %s" % (
        "name", "kind", "off8", "off2048", "inline_stride", "e4m3", "extf", "dir")
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        strides = ",".join(str(s["bytes"]) for s in r["inline_strides"]) or "-"
        print("%-44s %-11s %5d %6d %-22s %6d %6d %s" % (
            r["name"][:44], r["kind"], r["calls_g_kv_offset8"], r["calls_g_kv_offset_f16"],
            strides[:22], r["e4m3_sites"], r["extf_sites"], r["direction"]))
    print()
    print("--- views materialised on KV-pool offsets ---")
    for r in rows:
        for v in r["views_on_kv_offsets"]:
            print("%-44s %-14s %-12s %s" % (r["name"][:44], v["buffer"][:14],
                                            v["offset"][:12], v["type"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
