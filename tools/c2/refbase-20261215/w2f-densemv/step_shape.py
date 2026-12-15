#!/usr/bin/env python3
"""step_shape.py — how many rows does OUR captured decode step serve?

Three kernels in the deployed program take their grid straight from the runtime config, so the
captured grid reads the shape back out:

  g_embed           casper-deployed.loom:17522  workgroups(%tokens)            -> workgroup.id<x> = token
  g_ink_rms_norm_q8 casper-deployed.loom:19218 workgroups(%t)                 -> one workgroup per row
  g_ink_attn_split_span_l1 casper-deployed.loom:24441 workgroups(%spans, 8, 256) -> grid_x/96 = spans

`grid` in the capture is the flat workitem count in x = workgroups_x * workgroup_x.

Prints the derived (tokens, spans) for the clean and the drafted step windows.
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = ("/home/user/projects/loom-optimized/tools/c2/refbase-20261215/"
       "w2c-our-attr/dispatches.json")
WINDOWS = {"clean": (80974, 82956), "drafted": (82956, 85070)}


def gx(grid):
    return int(grid.split(" ")[0])


rows = json.load(open(SRC))
for lab, (a, b) in WINDOWS.items():
    seg = rows[a:b]
    seen = {}
    for r in seg:
        k = r["kernel"]
        if k in ("g_embed", "g_ink_rms_norm_q8", "g_ink_attn_split_span_l1"):
            wgx = int(r["workgroup"].split(" ")[0])
            seen.setdefault(k, set()).add(gx(r["grid"]) // wgx)
    print(f"{lab}: rows per kernel (workgroup count in x)")
    for k, v in sorted(seen.items()):
        print(f"   {k:26s} {sorted(v)}")
    print(f"   => tokens = {sorted(seen['g_embed'])}  spans = {sorted(seen['g_ink_attn_split_span_l1'])}")