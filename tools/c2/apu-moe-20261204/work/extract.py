#!/usr/bin/env python3
"""extract.py — pull the comparison columns out of loom-compile `--compile-report=details`
JSON files produced by work/compile.sh (one root per report).

Columns: kernel, instruction count, code bytes, static mix (MMA/MFMA/dot vs vector ALU
vs scalar ALU vs global/buffer/local loads and their bytes), conversions, VGPR, SGPR,
LDS bytes, workgroup size, resident subgroups/SIMD, occupancy %, limiting resource,
and wait_plan max outstanding depth.

usage: extract.py <report.json> [report.json ...]   (or: extract.py <prefix> — globs prefix.*.report.json)
"""
import glob
import json
import os
import sys

COLS = [
    ("kernel", "function"),
    ("instr", "emission.instruction_count"),
    ("code_B", "emission.code_byte_count"),
    ("mma", "static_instruction_mix.matrix_count"),
    ("mfma", "static_instruction_mix.mfma_count"),
    ("dot", "static_instruction_mix.dot_count"),
    ("valu", "static_instruction_mix.vector_alu_count"),
    ("salu", "static_instruction_mix.scalar_alu_count"),
    ("gld", "static_instruction_mix.global_load_count"),
    ("gst", "static_instruction_mix.global_store_count"),
    ("bld", "static_instruction_mix.buffer_load_count"),
    ("bst", "static_instruction_mix.buffer_store_count"),
    ("gld_B", "static_instruction_mix.global_load_byte_count"),
    ("bld_B", "static_instruction_mix.buffer_load_byte_count"),
    ("cvt", "static_instruction_mix.conversion_count"),
    ("bar", "static_instruction_mix.execution_barrier_count"),
    ("br", "static_instruction_mix.branch_count"),
    ("vgpr", "target_resources.vector.final.register_count"),
    ("sgpr", "target_resources.scalar.final.register_count"),
    ("lds_B", None),                      # from residency_constraints
    ("wgs", "workload.workgroup_size.flat"),
    ("subx", "target_resources.resident_subgroups_per_simd"),
    ("occ%", "target_resources.occupancy_percent"),
    ("limit", "target_resources.limiting_resource"),
    ("wout", "wait_plan.max_outstanding_before"),
    ("wfull", "wait_plan.max_full_drain_outstanding_before"),
    ("wact", "wait_plan.action_count"),
    ("wspill", "allocation.spill_count"),
]


def get(doc, path):
    cur = doc
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def lds_bytes(doc):
    rc = doc.get("residency_constraints", {})
    for r in rc.get("rows", []):
        if r.get("name") == "amdgpu.lds":
            return r.get("rounded_units", r.get("units"))
    return None


def row(path):
    doc = json.load(open(path))
    out = {}
    for name, path_ in COLS:
        out[name] = lds_bytes(doc) if path_ is None else get(doc, path_)
    # single-root reports are flat; multi-root reports key by stage.
    if out["kernel"] is None and "pipeline_stages" in doc:
        out["kernel"] = ",".join(sorted(doc["pipeline_stages"]))
    return out


def main(argv):
    paths = []
    for a in argv:
        if os.path.isdir(a) or a.endswith(".json"):
            paths.append(a)
        else:
            paths.extend(sorted(glob.glob(a + ".*.report.json")))
    rows = [row(p) for p in paths]
    widths = {}
    for c, _ in COLS:
        widths[c] = max([len(c)] + [len("" if r[c] is None else str(r[c])) for r in rows])
    print("  ".join(c.ljust(widths[c]) for c, _ in COLS))
    print("  ".join("-" * widths[c] for c, _ in COLS))
    for r in rows:
        print("  ".join(("" if r[c] is None else str(r[c])).ljust(widths[c]) for c, _ in COLS))


if __name__ == "__main__":
    main(sys.argv[1:])
