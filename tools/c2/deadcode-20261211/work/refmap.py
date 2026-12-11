#!/usr/bin/env python3
"""Reference map for dead defs: every identifier occurrence of each dead
symbol in the program (line: context), plus def span, export name, and
target annotation. For classification: occurrences beyond the def's own
lines are the only possible reachability paths (template dispatch tables,
comment docs, other defs)."""
import json, re, sys
from pathlib import Path

import importlib.util
spec = importlib.util.spec_from_file_location(
    "lkd2", "/home/user/projects/lean-kernel/scripts/loom-kernel-diff.py")
lkd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lkd)

def main(prog: str, deadjson: str, out: str) -> None:
    dead = json.load(open(deadjson))["dead"]
    lines = Path(prog).read_text().splitlines()
    inv = lkd.parse(Path(prog))
    defs = inv["defs"]
    rx_cache = {}
    result = {}
    for name in dead:
        d = defs[name]
        own = set(range(d["line"] - 1, d["line"] - 1 + d["span"]))
        rx = rx_cache.setdefault(name, re.compile(r"\b" + re.escape(name) + r"\b"))
        refs = []
        for i, ln in enumerate(lines):
            if i in own:
                continue
            if rx.search(ln):
                refs.append({"line": i + 1, "text": ln.strip()[:150]})
        result[name] = {
            "kind": d["kind"], "target": d["target"], "export": d["export"],
            "line": d["line"], "span": d["span"],
            "body_first": d["body"].splitlines()[0][:120] if d["body"] else "",
            "refs_outside_def": refs,
            "n_refs_outside": len(refs),
        }
    json.dump(result, open(out, "w"), indent=1)
    for name in dead:
        r = result[name]
        print(f"{name}: line {r['line']} span {r['span']} export={r['export']!r} "
              f"target={r['target']!r} refs_outside={r['n_refs_outside']}")
        for ref in r["refs_outside_def"][:6]:
            print(f"    L{ref['line']}: {ref['text']}")

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
