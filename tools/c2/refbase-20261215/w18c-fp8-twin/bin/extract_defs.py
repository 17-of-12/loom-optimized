#!/usr/bin/env python3
"""W18-C: extract def bodies (kernel.def/func.def, brace/def-boundary matched the
same way gen_fp8.py does) from Loom programs, for cross-program fp8-body comparison.

Usage: extract_defs.py PROGRAM.loom NAME [NAME...]   -> prints body of each def
       extract_defs.py PROGRAM.loom --list [filter]  -> list def names
"""
import re
import sys

PAT_K = re.compile(r'^kernel\.def (?:target\(@\w+\) )?export\("([^"]+)"\) @(\S+)\(')
PAT_F = re.compile(r'^func\.def (?:inline |public )?@(\S+)\(')


def all_defs(text):
    lines = text.split("\n")
    defs = []
    for i, ln in enumerate(lines):
        m = PAT_K.match(ln)
        if m:
            defs.append((i, m.group(2)))
            continue
        m = PAT_F.match(ln)
        if m:
            defs.append((i, m.group(1)))
    defs.sort()
    spans = {}
    for j, (i, name) in enumerate(defs):
        end = defs[j + 1][0] if j + 1 < len(defs) else len(lines)
        if name in spans:
            sys.exit("duplicate def: %s" % name)
        spans[name] = (i, end)
    return lines, spans


def main():
    prog, rest = sys.argv[1], sys.argv[2:]
    text = open(prog).read()
    lines, spans = all_defs(text)
    if rest and rest[0] == "--list":
        filt = rest[1] if len(rest) > 1 else ""
        for name in sorted(spans):
            if filt in name:
                i, j = spans[name]
                print("%s\t%d-%d" % (name, i + 1, j))
        return
    for name in rest:
        if name not in spans:
            sys.exit("def not found: %s" % name)
        i, j = spans[name]
        sys.stdout.write("\n".join(lines[i:j]) + "\n")


if __name__ == "__main__":
    main()