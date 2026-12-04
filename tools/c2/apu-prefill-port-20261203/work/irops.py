#!/usr/bin/env python3
"""irops.py — IR-level op census for one `kernel.def` body of a Loom program.

The ISA-side comparison in ../apu-prefill-gemm-20261203/listing/ counts *machine*
instructions; this counts *IR* ops, which is what a port actually changes and which is
the only way to attribute a codegen gap to a source construct (the compiler report has
no source-line attribution — see that report's Friction §).

usage:  irops.py <program.llm> <kernel.def export name> [...]
        irops.py --body <body.llm>            (a single extracted body, no lookup)

Prints one row per requested body: line count, `target(...)` qualifier, every
`buffer.alloca` size/view, and the count of each op mnemonic (descending).
"""
import collections
import re
import sys

OPS = [
    "kernel.def", "kernel.launch.config", "kernel.barrier", "kernel.workitem.id",
    "kernel.subgroup.id", "kernel.subgroup.lane.id", "kernel.subgroup.broadcast",
    "kernel.subgroup.shuffle",
    "scf.for", "scf.if", "scf.select", "scf.yield", "func.call",
    "index.constant", "index.assume", "index.cast", "index.add", "index.sub",
    "index.mul", "index.madd", "index.div", "index.rem", "index.min", "index.max",
    "index.scale", "index.cmp",
    "scalar.constant", "scalar.assume", "scalar.cmpi", "scalar.addi", "scalar.subi",
    "scalar.muli", "scalar.andi", "scalar.ori", "scalar.xori", "scalar.splati",
    "scalar.addf", "scalar.subf", "scalar.mulf", "scalar.divf", "scalar.maxnumf",
    "scalar.expf", "scalar.cmpf",
    "buffer.alloca", "buffer.view", "view.load", "view.store",
    "vector.load", "vector.store", "vector.splat", "vector.splatf",
    "vector.extract", "vector.insert", "vector.from_elements", "vector.interleave",
    "vector.shuffle",
    "vector.mma", "vector.dotf", "vector.dot",
    "vector.fptrunc", "vector.extf", "vector.fptruncf8",
    "vector.cmpi", "vector.cmpf", "vector.select", "vector.mulf", "vector.addf",
    "vector.subf", "vector.divf", "vector.maxnumf", "vector.expf",
    "vector.reduce", "vector.fragment", "vector.fragment.load",
    "vector.fragment.store", "vector.splat",
]
OP_RE = re.compile(r"%[\w]+ = ([a-z0-9_.]+)|^\s*((?:kernel|scf|func|index|scalar|buffer|view|vector|encoding|amdgpu|template)\.[a-z0-9_.]+)")


def find_body(path, export):
    want = f'export("{export}")'
    lines = open(path, "r", errors="strict").read().split("\n")
    start = next((n for n, line in enumerate(lines)
                  if line.startswith("kernel.def") and want in line), None)
    if start is None:
        raise SystemExit(f"irops: no kernel.def with {want} in {path}")
    end = start
    for n in range(start + 1, len(lines)):
        if lines[n] == "}":
            end = n
            break
    return lines[start:end + 1]


def census(lines):
    c = collections.Counter()
    allocas, targets, launches = [], [], []
    for line in lines:
        head = line.strip()
        if head.startswith("kernel.def"):
            m = re.search(r"target\((@?[A-Za-z0-9_]+)\)", head)
            targets.append(m.group(1) if m else "(generic)")
        if "buffer.alloca" in head:
            allocas.append(head)
        if head.startswith("kernel.launch.config"):
            launches.append(head)
        m = OP_RE.search(line)
        if m:
            c[m.group(1) or m.group(2)] += 1
    return c, allocas, targets, launches


def main(argv):
    if argv and argv[0] == "--body":
        body = open(argv[1]).read().split("\n")
        bodies = [(argv[1], body)]
        argv = argv[2:]
    else:
        prog = argv[0]
        bodies = [(k, find_body(prog, k)) for k in argv[1:]]
    for name, body in bodies:
        c, allocas, targets, launches = census(body)
        print(f"=== {name}  ({len(body)} lines)")
        print(f"    target: {', '.join(sorted(set(targets)))}")
        for a in allocas:
            print(f"    alloca: {a}")
        for l in launches:
            print(f"    launch: {l.strip()}")
        items = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
        cols = 4
        rows = [items[i:i + cols] for i in range(0, len(items), cols)]
        w = [max(len(str(v[0])) + len(str(v[1])) + 1 for v in (r if len(r) == cols else [("~", 0)]))
             for r in rows]
        for r, width in zip(rows, w):
            cells = [f"{k} {v}" for k, v in r]
            print("    " + "  ".join(cell.ljust(width) for cell in cells))
        print()


if __name__ == "__main__":
    main(sys.argv[1:])
