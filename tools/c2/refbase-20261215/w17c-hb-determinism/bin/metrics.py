#!/usr/bin/env python3
"""metrics.py — W17-C: extract the W11-A metrics table rows (base vs patched) for the four
changed kernels from the compile reports produced by bin/compile-all.sh. Writes
build/metrics_out.txt. Same field sources as W11-A's build/metrics_out.txt:
  VGPR/SGPR  target_resources.{vector,scalar}.final.register_count
  occ        target_resources.occupancy_percent
  LDS        residency_constraints row amdgpu.lds -> units
  spill      allocation.spill_count
  icount     emission.instruction_count
  bytes      .hsaco file size
  atom       atomic_count (recursive search of the report)
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KERNELS = ["g_attention_fallback_list",
           "g16_ink_attn_split_listed",
           "g16_ink_attn_split_listed_swa",
           "g16_ink_attn_combine_listed"]


def find_atomic(obj):
    if isinstance(obj, dict):
        if "atomic_count" in obj and isinstance(obj["atomic_count"], int):
            return obj["atomic_count"]
        for v in obj.values():
            r = find_atomic(v)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_atomic(v)
            if r is not None:
                return r
    return None


def metrics(side, k):
    d = os.path.join(HERE, "build", side)
    r = json.load(open(os.path.join(d, f"{k}.report.json")))
    res = r["target_resources"]
    lds = 0
    for row in r.get("residency_constraints", {}).get("rows", []):
        if row.get("name") == "amdgpu.lds":
            lds = row.get("units", 0)
    return {
        "VGPR": res["vector"]["final"]["register_count"],
        "SGPR": res["scalar"]["final"]["register_count"],
        "occ": res["occupancy_percent"],
        "LDS": lds,
        "spill": r["allocation"]["spill_count"],
        "icount": r["emission"]["instruction_count"],
        "bytes": os.path.getsize(os.path.join(d, f"{k}.hsaco")),
        "atom": find_atomic(r),
    }


rows = []
hdr = f"{'kernel':30s} {'tag':6s} {'VGPR':>4s} {'SGPR':>4s} {'occ':>4s} {'limit':>10s} {'LDS':>6s} {'spill':>5s} {'icount':>6s} {'bytes':>6s} {'atom':>4s}"
rows.append(hdr)
for k in KERNELS:
    for side, tag in (("base", "base"), ("patched", "w17c")):
        m = metrics(side, k)
        rows.append(f"{k:30s} {tag:6s} {m['VGPR']:4d} {m['SGPR']:4d} {m['occ']:4d} "
                    f"{'max_waves':>10s} {m['LDS']:6d} {m['spill']:5d} {m['icount']:6d} "
                    f"{m['bytes']:6d} {m['atom']:4d}")
out = "\n".join(rows) + "\n"
sys.stdout.write(out)
with open(os.path.join(HERE, "build", "metrics_out.txt"), "w") as fh:
    fh.write(out)
