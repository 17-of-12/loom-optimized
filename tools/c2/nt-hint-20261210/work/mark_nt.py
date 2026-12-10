#!/usr/bin/env python3
"""mark_nt.py — produce the non-temporal variant of a program for the nt-hint campaign.

Marks every weight/scale load op with the cache-hint attribute pair
`cache_temporal = non_temporal, cache_scope = device` — the exact spelling verified to
compile and to change the gfx1201 HSACO in `work/smoke/` — and leaves every other load
(activations, KV, metadata) untouched. The edit is byte-local to each load op:

    %q = vector.load %w_view[0] : view<8xi8> -> vector<8xi8>
becomes
    %q = vector.load %w_view[0] {cache_temporal = non_temporal, cache_scope = device} : view<8xi8> -> vector<8xi8>

Which operands count as weights is decided by `sites.py:classify`, i.e. by the same
parsed table published in `records/SITES.md` — the marking and the audit cannot drift.

Usage: mark_nt.py <in.loom> <out.loom> [--report FILE.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sites import parse_units, resolve, classify, call_sites_of, expand_arg  # noqa: E402

ATTRS = "cache_temporal = non_temporal, cache_scope = device"
WEIGHT_CATS = ("w_expert", "w_attn", "w_dense", "w_other", "scale", "weight_generic")

LINE_RE = re.compile(
    r"^(?P<ind>\s*)(?:(?P<dst>[%\w.,\s]+?)\s*=\s*)?"
    r"(?P<op>vector\.load|view\.load|scalar\.load)\s+(?P<view>%[\w.]+)"
    r"(?P<idx>\[[^\]]*\]|\([^\)]*\))?"
    r"(?P<attrs>\s*\{[^}]*\})?"
    r"\s*(?P<rest>:.*|)$")


def rebuild(line, new_attrs):
    m = LINE_RE.match(line)
    if not m:
        return None
    dst = (m.group("dst") + " = ") if m.group("dst") else ""
    idx = m.group("idx") or ""
    rest = m.group("rest").strip()
    return f"{m.group('ind')}{dst}{m.group('op')} {m.group('view')}{idx} {new_attrs} {rest}"


def merge_attrs(existing, add):
    """Merge `add` (k = v pairs) into an existing `{...}` attribute set, keeping the
    existing entries; existing cache_* keys win (never silently overwrite a policy)."""
    if not existing:
        return "{%s}" % add
    inner = existing.strip().strip("{}").strip()
    have = {k.strip(): v.strip() for k, v in (p.split("=", 1) for p in inner.split(",")
                                              if "=" in p)}
    for kv in add.split(","):
        k, v = kv.split("=", 1)
        have.setdefault(k.strip(), v.strip())
    return "{%s}" % ", ".join("%s = %s" % (k, v) for k, v in have.items())


def mark(text, only=None):
    """Return (new_text, report_dict). `only` restricts marking to those declaration
    names (the variant scope chosen in PRE-REGISTER.md); everything else is untouched."""
    units, _ = parse_units(text)
    only = set(only) if only else None
    edits, counts = {}, {}
    for name, u in sorted(units.items()):
        if only is not None and name not in only:
            continue
        n = 0
        # A load instruction reads a parameter; what that parameter *is* is decided by
        # the call sites (all instantiations). A register is a weight register if any
        # instantiation binds it to a weight/scale tensor — that is what gets marked.
        env = {}
        for caller, c_args in call_sites_of(name, units):
            for p, a in zip(u.params, c_args):
                env.setdefault(p, set()).add(expand_arg(a, caller, units))
        for raw in u.body:
            lm = LINE_RE.match(raw)
            if not lm:
                continue
            operand = resolve(lm.group("view"), u)
            cats = [classify(t, True) for t in env.get(operand, {operand})] or \
                   [classify(operand, lm.group("view") in u.params)]
            cat = "w_expert" if "w_expert" in cats else \
                  ("scale" if "scale" in cats else \
                   next((c for c in cats if c in WEIGHT_CATS), cats[0]))
            if cat not in WEIGHT_CATS:
                continue
            new_attrs = merge_attrs(lm.group("attrs"), ATTRS)
            new_line = rebuild(raw, new_attrs)
            if new_line is None or new_line == raw:
                continue
            if raw in edits and edits[raw] != new_line:
                raise SystemExit("conflicting rewrite for line: %r" % raw[:120])
            edits[raw] = new_line
            n += 1
        if n:
            counts[name] = n
    out, changed = [], 0
    for l in text.split("\n"):
        if l in edits:
            out.append(edits[l])
            changed += 1
        else:
            out.append(l)
    by_kind = {}
    for name, n in counts.items():
        k = units[name].kind
        by_kind[k] = by_kind.get(k, 0) + n
    return "\n".join(out), {"marked_load_ops": changed, "units_touched": len(counts),
                            "marks_by_declaration_kind": by_kind,
                            "per_unit": {k: v for k, v in sorted(counts.items())}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp")
    ap.add_argument("out")
    ap.add_argument("--report")
    ap.add_argument("--only", default="",
                    help="comma-separated declaration names to mark (default: every "
                         "weight/scale load in the program)")
    args = ap.parse_args()
    text = open(args.inp).read()
    only = [x.strip() for x in args.only.split(",") if x.strip()] or None
    if only:
        missing = [n for n in only if n not in parse_units(text)[0]]
        if missing:
            raise SystemExit("--only names not found in %s: %s" % (args.inp, missing))
    new, rep = mark(text, only)
    rep["input"] = os.path.abspath(args.inp)
    rep["input_sha256"] = hashlib.sha256(text.encode()).hexdigest()
    rep["output"] = os.path.abspath(args.out)
    rep["output_sha256"] = hashlib.sha256(new.encode()).hexdigest()
    rep["attribute"] = ATTRS
    rep["scope"] = only if only else "all weight/scale loads in the program"
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    open(args.out, "w").write(new)
    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        json.dump(rep, open(args.report, "w"), indent=1)
    print(json.dumps({k: v for k, v in rep.items() if k != "per_unit"}, indent=1))
    if rep["marked_load_ops"] == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
