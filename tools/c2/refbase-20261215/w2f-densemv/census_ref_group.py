#!/usr/bin/env python3
"""census_ref_group.py — workgroup-count census of the reference's grouped attention GEMV.

Input (read-only): tools/c2/refbase-20261215/h1-capture-attr/dispatches.json (287 MB, one JSON
record per line, the dispatch-events pager output of ref-step.irpf sha256 c8704c5e9db52e06...).
The capture's "grid" field is the flat workitem count in x (workgroup count * local size); the
workgroup count is grid_x / workgroup_x, which is how h1-capture-attr/REPORT.md derives its
activation-row proxy.

Writes evidence/ref_group_grids.json.
"""
import collections, hashlib, json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/h1-capture-attr/dispatches.json"
OUT = os.path.join(HERE, "evidence", "ref_group_grids.json")
KEYS = ("inkling_gemv_attn_group", "inkling_gemv_q8_0", "inkling_gemm_q8_0")

# The pager wrote the records back-to-back (a JSON array without per-record newlines), so scan the
# text for each kernel name and read the grid/workgroup fields that follow it.
text = open(SRC, "r", encoding="utf-8").read()
hits = collections.defaultdict(collections.Counter)
for name in KEYS:
    key = '"kernel":"%s"' % name
    i = text.find(key)
    while i >= 0:
        j = text.find('"workgroup":"', i)
        k = text.find('"', j + 13)
        g0 = text.find('"grid":"', i) + 8
        g1 = text.find('"', g0)
        gx = int(text[g0:g1].split(" ")[0])
        wx = int(text[j + 13:k].split(" ")[0])
        hits[name][(gx, wx)] += 1
        i = text.find(key, i + 1)

out = {}
for k, c in hits.items():
    out[k] = [{"grid_x": g, "workgroup_x": w, "workgroups": g // w, "launches": n}
              for (g, w), n in sorted(c.items(), key=lambda kv: -kv[1])]
json.dump({"source": SRC, "kernels": out}, open(OUT, "w"), indent=1)

for k, rows in out.items():
    print(k)
    for r in rows:
        print(f"   grid_x={r['grid_x']:7d} / wg_x={r['workgroup_x']:4d} = "
              f"{r['workgroups']:6d} workgroups   launches={r['launches']}")
