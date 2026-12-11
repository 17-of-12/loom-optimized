#!/usr/bin/env python3
"""Independent defs + launch census for one Loom program.

Defs: loom-kernel-diff.parse() (matches all five def spellings: kernel/func/
template/command/config, exported and non-exported, target-prefixed) PLUS the
`command.def public target(...) @name ... {` command defs, which lkd's
DEF_RX does not match (it does not allow `public`). Commands are counted,
not launchable, but their bodies carry launch sites and are needed for
per-def site attribution.

Launch sites: lines matching `kernel.launch @name` followed by `[grid]` OR
`(grid,args...)` — the program uses BOTH forms:
  kernel.launch @g_x[%t](%t, ...) : [index](index, ...)      (2D+ grid)
  kernel.launch @g_y(%t, ...)    : (index, ...)              (scalar grid)
`kernel.launch.config ...` lines are per-def launch-CONFIG headers (grid +
workgroup size in each kernel def's prologue), not sites: they must not be
counted. Fail closed: a def whose body cannot be parsed is a hard error.

Usage: census.py <prog.loom> <out.json>
"""
import json, re, sys
from collections import Counter
from pathlib import Path

import importlib.util
spec = importlib.util.spec_from_file_location(
    "lkd", "/home/user/projects/lean-kernel/scripts/loom-kernel-diff.py")
lkd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lkd)

LAUNCH_RX = re.compile(r"^\s*kernel\.launch @([\w.]+)\s*[\[(]")
COMMAND_RX = re.compile(r"^command\.def\s+public\s+target\((@[\w]+)\)\s*@([\w.]+)")

def main(prog: str, out: str) -> None:
    inv = lkd.parse(Path(prog))
    lines = Path(prog).read_text().splitlines()
    assert len(lines) == inv["lines"], "line count mismatch vs parser"
    defs = dict(inv["defs"])
    per_kind = Counter(d["kind"] for d in defs.values())

    # command defs (lkd's DEF_RX misses the `public` prefix)
    for i, ln in enumerate(lines):
        m = COMMAND_RX.match(ln)
        if not m:
            continue
        sym = m.group(2)
        first, last = lkd.brace_body(lines, i)
        defs[sym] = {"kind": "command", "target": m.group(1), "export": "",
                     "line": i + 1, "span": last - first + 1, "args": "",
                     "body": "\n".join(lines[first:last + 1])}
        per_kind["command"] += 1

    kernels = sorted(n for n, d in defs.items() if d["kind"] == "kernel")
    spans = sorted((d["line"], d["line"] + d["span"] - 1, n) for n, d in defs.items())
    by_def = Counter()
    launched = Counter()
    unattributed = []
    sites = 0
    for i, ln in enumerate(lines, 1):
        m = LAUNCH_RX.match(ln)
        if not m:
            continue
        if ".config " in ln.split("@", 1)[0]:
            continue  # kernel.launch.config header
        sites += 1
        launched[m.group(1)] += 1
        owner = None
        for s0, s1, n in reversed(spans):
            if s0 <= i:
                if s1 >= i:
                    owner = n
                break
        if owner is None:
            unattributed.append((i, m.group(1)))
        else:
            by_def[owner] += 1
    dead = [n for n in kernels if n not in launched]
    dead_moe = [n for n in dead if "moe" in n]
    result = {
        "program": prog,
        "lines": len(lines),
        "kinds": dict(per_kind),
        "total_defs": sum(per_kind.values()),
        "kernel_defs": len(kernels),
        "launch_sites": sites,
        "distinct_launched": len(launched),
        "launched_not_defined": sorted(set(launched) - set(defs)),
        "dead_defs": len(dead),
        "dead_moe_defs": len(dead_moe),
        "dead": dead,
        "dead_moe": dead_moe,
        "launch_sites_by_def": dict(by_def),
        "unattributed_sites": unattributed,
        "launch_counts": dict(launched),
        "note": "command/config defs are counted, not launchable",
    }
    json.dump(result, open(out, "w"), indent=1)
    print(f"defs={result['total_defs']} {dict(per_kind)} kernels={len(kernels)} "
          f"sites={sites} launched={len(launched)} dead={len(dead)} dead_moe={len(dead_moe)}")
    print("launched_not_defined:", result["launched_not_defined"])
    print("unattributed:", unattributed)
    print("launch_sites_by_def:", dict(by_def))
    print("dead:"); [print("  ", n) for n in dead]

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
