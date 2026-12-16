#!/usr/bin/env python3
"""W18-C: compare the fp8-converted def bodies across monolith programs.

For each def in the fp8 surface of 534f6e73, extract the body from each program
and report byte-identity + a unified diff when different.
"""
import difflib
import hashlib
import sys

sys.path.insert(0, "/home/user/projects/loom-optimized/tmp/w18c-fp8-twin")
from extract_defs import all_defs

P534 = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom"
P113 = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/step0-pristine.loom"
PF8 = "/home/user/projects/inkling/work/fp8/llm.fp8.loom"
PSPL = "/home/user/projects/inkling/work/llm.spliced.loom"

PROGS = {"534f6e73": P534, "113c95b7": P113, "fp8-Nov21": PF8, "spliced-f16": PSPL}

# the 12 fp8 defs of 534f6e73 (census) + the two helpers + attn_direct (in the
# Nov-21 fork, dropped from the deployed lineage)
DEFS = [
    "g_ink_sconv1_dyn_kv_prep_store",
    "g_ink_sconvt_dyn_kv_prep_store",
    "g_ink_kv_prep_store",
    "g_ink_kv_prep_store_lv",
    "g_ink_attn_split",
    "g_ink_attn_split_span",
    "g_ink_attn_split_span_l1",
    "g16_ink_attn_split_listed",
    "g_ink_attention_flash2_ts2",
    "g_ink_attention_flash2_ts2_rdna4",
    "g_ink_attention_flash2_partial",
    "g_ink_attention_flash2_partial_rdna4",
    "g_kv_offset",
    "g_kv_offset8",
    "g_ink_attn_direct",
]


def body(prog, name):
    text = open(prog).read()
    lines, spans = all_defs(text)
    if name not in spans:
        return None
    i, j = spans[name]
    return "\n".join(lines[i:j])


def main():
    bodies = {}
    for pname, path in PROGS.items():
        for d in DEFS:
            bodies[(pname, d)] = body(path, d)

    print("%-38s %s" % ("def", "  ".join("%-12s" % p for p in PROGS)))
    for d in DEFS:
        row = []
        for pname in PROGS:
            b = bodies[(pname, d)]
            if b is None:
                row.append("%-12s" % "ABSENT")
            else:
                row.append("%-12s" % hashlib.sha256(b.encode()).hexdigest()[:12])
        print("%-38s %s" % (d, "  ".join(row)))

    print("\n=== pairwise body diffs ===")
    pairs = [
        ("534f6e73", "113c95b7"),
        ("534f6e73", "fp8-Nov21"),
    ]
    for a, b in pairs:
        for d in DEFS:
            ba, bb = bodies[(a, d)], bodies[(b, d)]
            if ba is None or bb is None:
                continue
            if ba == bb:
                continue
            la, lb = ba.split("\n"), bb.split("\n")
            diff = list(difflib.unified_diff(la, lb, lineterm="", n=1,
                                             fromfile="%s/%s" % (a, d), tofile="%s/%s" % (b, d)))
            print("\n".join(diff[:60]))
            if len(diff) > 60:
                print("... (%d diff lines total)" % len(diff))
            print()


if __name__ == "__main__":
    main()