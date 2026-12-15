#!/usr/bin/env python3
"""W8-A: pairwise hunk-overlap check for the three patches, in pristine
line coordinates. Each patch was generated against the pristine monolith
(113c95b7...), so a-side hunk numbers are pristine coordinates. A patch's
touched region = each hunk's a-side span [start, start+count-1] extended by
3 context lines on each side (patch(1)'s matching window). Two patches can
be applied sequentially with fuzz=0 only if their extended regions are
pairwise disjoint (then every context line of patch N+1 is untouched by
patch N; only line offsets shift).
Exit 0 = disjoint; exit 1 = overlap found (fail closed)."""
import re
import sys

PATCHES = {
    "w4b": "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w4b-gemvgroup/w4b.patch",
    "w6d": "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w6d-o1-impl/w6d-o1.patch",
    "w7b": "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w7b-fk3-sound/w7b-fk3.patch",
}
CTX = 3

def hunks(path):
    out = []
    with open(path) as fh:
        for line in fh:
            m = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            if m:
                a_start = int(m.group(1))
                a_count = int(m.group(2)) if m.group(2) is not None else 1
                # count==0 means pure insertion after line a_start-1... GNU
                # diff convention: -X,0 => insertion after line X-1; but the
                # header here for w6d is "-20421,0" meaning insert before
                # line 20421. Treat span as empty at position a_start.
                out.append((a_start, a_count))
    return out

def extended(rs):
    spans = []
    for start, count in rs:
        if count == 0:
            lo, hi = start - CTX, start + CTX - 1
        else:
            lo, hi = start - CTX, start + count - 1 + CTX
        spans.append((lo, hi))
    return spans

def overlaps(spans_a, spans_b):
    hits = []
    for la, ha in spans_a:
        for lb, hb in spans_b:
            if la <= hb and lb <= ha:
                hits.append(((la, ha), (lb, hb)))
    return hits

def main():
    regions = {}
    for name, path in PATCHES.items():
        hs = hunks(path)
        regions[name] = extended(hs)
        lo = min(s[0] for s in regions[name])
        hi = max(s[1] for s in regions[name])
        print("%s: %d hunks, pristine extent [%d, %d]" % (name, len(hs), lo, hi))
    bad = 0
    for a, b in (("w4b", "w6d"), ("w4b", "w7b"), ("w6d", "w7b")):
        hits = overlaps(regions[a], regions[b])
        if hits:
            bad = 1
            print("OVERLAP %s x %s: %d pair(s), first: %s" % (a, b, len(hits), hits[:3]))
        else:
            print("DISJOINT %s x %s (extended by %d context lines)" % (a, b, CTX))
    # also: w6d x w7b disjointness is the one that matters for sequential
    # application onto the w4b output (both rewrite the verify band).
    sys.exit(bad)

if __name__ == "__main__":
    main()