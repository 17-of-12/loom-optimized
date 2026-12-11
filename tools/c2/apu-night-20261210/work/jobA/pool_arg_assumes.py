#!/usr/bin/env python3
"""pool_arg_assumes.py PROGRAM [PROGRAM ...] — every %pool_arg assume site in a .loom program.

Job A step 1 asks for the fp4 program's pool_arg bounds and their SITE COUNT, not an
eyeballed summary, so this script

  * walks the program once, tracking the enclosing definition
        func.def inline @name(...) {   /   kernel.def export("name") @name(...) {
  * finds every constraint attached to %pool_arg in any of the shapes used by the Inkling
    programs:
        %pool = index.assume %pool_arg [range(%pool_arg, LO, HI)] : index
        %pool = scalar.assume %pool_arg [range(%pool_arg, LO, HI)] : index
        and range(...) inside a multi-constraint assume list [range(..), multiple_of(..)]
  * prints one line per site:  <line>\t<kind>\t[lo,hi]\t<def>\t<text>
  * prints the histogram {(lo,hi): count} plus, per distinct bound, up to 3 example sites.

Only %pool_arg is reported (other assumed indices are counted and reported separately as
`# other_assumed_indices`) so the output cannot be mistaken for "all assumes".
"""
import re
import sys
from collections import Counter

ASSUME_LINE = re.compile(
    r"^\s*(?:%(?P<dst>[A-Za-z0-9_]+)\s*=\s*)?"
    r"(?P<kind>index|scalar|vector)\.assume\s+(?P<src>%[A-Za-z0-9_]+)"
    r"(?:\s*\((?P<bindings>[^)]*\))?)?\s*\[(?P<cons>[^\]]*)\]"
)
DEF_LINE = re.compile(r"^\s*(?:func\.def|kernel\.def|func\.decl|kernel\.decl)\b(?P<rest>[^\n]*)")
AT_NAME = re.compile(r"@([A-Za-z0-9_.]+)")
RANGE = re.compile(r"range\(\s*%(?P<idx>[A-Za-z0-9_]+)\s*,\s*(?P<lo>-?\d+)\s*,\s*(?P<hi>-?\d+)\s*\)")


def scan(path):
    rows, hist, other, first = [], Counter(), Counter(), {}
    cur = "-"
    with open(path, "r", errors="replace") as fh:
        for ln, line in enumerate(fh, 1):
            d = DEF_LINE.match(line)
            if d:
                n = AT_NAME.search(d.group("rest"))
                cur = "@" + n.group(1) if n else d.group("rest")[:60].strip()
            m = ASSUME_LINE.match(line)
            if not m:
                continue
            kind, src, constraints = m.group("kind"), m.group("src"), m.group("cons")
            for rng in RANGE.finditer(constraints):
                idx, lo, hi = rng.group("idx"), int(rng.group("lo")), int(rng.group("hi"))
                if idx != "pool_arg":
                    other[src] += 1
                    continue
                key = (lo, hi)
                rows.append((ln, kind, key, cur, line.strip()))
                hist[key] += 1
                first.setdefault(key, [])
                if len(first[key]) < 3:
                    first[key].append((ln, kind, cur))
    return rows, hist, other, first


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    for path in argv:
        rows, hist, other, first = scan(path)
        print(f"=== {path}")
        print(f"# pool_arg assume sites: {len(rows)}")
        for (lo, hi), n in sorted(hist.items()):
            print(f"#   bound [{lo}, {hi}]: {n} site(s); up to 3 examples: "
                  + "; ".join(f"L{ln}:{fn}" for ln, _k, fn in first[(lo, hi)]))
        print(f"# other assumed indices (not pool_arg): {len(other)} distinct names, "
              f"{sum(other.values())} range constraints total")
        for ln, kind, (lo, hi), fn, text in rows:
            print(f"{ln}\t{kind}\t[{lo},{hi}]\t{fn}\t{text[:120]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
