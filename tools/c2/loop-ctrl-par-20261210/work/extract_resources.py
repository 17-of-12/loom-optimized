#!/usr/bin/env python3
"""Derive records/compile.json's `resources` block from the raw compile reports.

Investigation 2a4b5ccb-9f17-4430-8529-24516d312ada (L5, 2026-12-11): the record
carried `max_subgroups_per_simd` as null on all 24 kernel x target entries while
every `loom-compile` report carried 16. Root cause: the raw
`--compile-report=details` reports were never committed and the record's
resource block was hand-transcribed, so a field the report carries can silently
drop out of the record. The SDK side is not the defect: the field is populated
in target_resources of BOTH summary and details reports, in both the 0.2.0
(APU serve pin) and 0.3.0 compiler, with no extra flag or env var (see
records/compile-determinism-20261211.json for the recompile evidence).

This script is the record path that replaces the hand transcription. It reads
the six committed raw reports (records/compile-reports/) and derives the
resource block from a FIXED key list. Any field missing or null in a report is
a hard error (fail-closed, like gate/derive.py): a resource field can no longer
silently read null downstream.

    python3 work/extract_resources.py            # rewrite records/compile.json `resources`
    python3 work/extract_resources.py --check    # verify the committed block matches; exit 1 on drift

Run from the campaign directory (or anywhere; paths resolve from this file).
"""
import json
import os
import sys

D = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS = os.path.join(D, "records", "compile-reports")
REC = os.path.join(D, "records", "compile.json")

# The module files compile to these entries (full-module compile, no --root,
# exactly the command in records/compile.json). 4 + 5 + 3 = 12 entries per
# target, 24 total.
MODULES = {
    "base": "kernels/ctrl_chain.loom",
    "fused": "kernels/ctrl_full.loom",
    "par": "kernels/ctrl_par.loom",
}
TARGETS = ("gfx1151", "gfx1201")

# Fixed key list -- the 13 resource fields the record carries. The 2026-12-11
# verification diffed the 12-field subset (24 report entries x 12 = 288);
# body_instruction_count is the record's 13th field and is kept. A field may
# not be dropped from this list silently: occupancy comparisons read them.
KEYS = (
    "sgpr",
    "vgpr",
    "vgpr_peak_live",
    "subgroup_size",
    "max_subgroups_per_simd",
    "resident_subgroups_per_simd",
    "occupancy_percent",
    "limiting_resource",
    "local_memory_bytes",
    "schedule_node_count",
    "code_byte_count",
    "instruction_count",
    "body_instruction_count",
)


def fail(msg):
    print(f"extract_resources: {msg}", file=sys.stderr)
    raise SystemExit(1)


def entry_fields(path, row):
    """One report entry row -> the 12 record fields. Fail-closed on missing/null."""
    tr = row.get("target_resources") or {}
    got = {
        "sgpr": (((tr.get("scalar") or {}).get("final") or {}).get("register_count")),
        "vgpr": (((tr.get("vector") or {}).get("final") or {}).get("register_count")),
        "vgpr_peak_live": (((tr.get("vector") or {}).get("scheduled_pressure") or {}).get("peak_live_units")),
        "subgroup_size": tr.get("subgroup_size"),
        "max_subgroups_per_simd": tr.get("max_subgroups_per_simd"),
        "resident_subgroups_per_simd": tr.get("resident_subgroups_per_simd"),
        "occupancy_percent": tr.get("occupancy_percent"),
        "limiting_resource": tr.get("limiting_resource"),
        "local_memory_bytes": row.get("local_memory_bytes"),
        "schedule_node_count": row.get("schedule_node_count"),
        "code_byte_count": row.get("code_byte_count"),
        "instruction_count": row.get("instruction_count"),
        "body_instruction_count": row.get("body_instruction_count"),
    }
    for k in KEYS:
        if got[k] is None:
            fail(f"{os.path.basename(path)}: entry {row.get('function')!r}: "
                 f"field {k!r} is missing or null in the raw report - "
                 f"refusing to carry it (this is the 2a4b5ccb null-field defect)")
    return {k: got[k] for k in KEYS}


def derive():
    resources = {}
    for mod, _src in MODULES.items():
        for tgt in TARGETS:
            p = os.path.join(REPORTS, f"{mod}-{tgt}.report.json")
            if not os.path.exists(p):
                fail(f"missing raw report {p} (commit it under records/compile-reports/)")
            rep = json.load(open(p))
            rows = (rep.get("entries") or {}).get("rows") or []
            if not rows:
                fail(f"{os.path.basename(p)}: no entries in the raw report")
            for row in rows:
                resources.setdefault(row["function"], {})[tgt] = entry_fields(p, row)
    return resources


def main():
    check = "--check" in sys.argv[1:]
    derived = derive()
    doc = json.load(open(REC))
    recorded = doc.get("resources") or {}
    diffs = []
    for fn, tgts in derived.items():
        rc = recorded.get(fn) or {}
        for tgt, blk in tgts.items():
            rcb = rc.get(tgt) or {}
            for k in KEYS:
                if rcb.get(k) != blk[k]:
                    diffs.append((fn, tgt, k, rcb.get(k, "<absent>"), blk[k]))
    if check:
        if diffs:
            for d in diffs[:20]:
                print(f"DRIFT {d[0]} {d[1]} {d[2]}: record={d[3]} report={d[4]}")
            fail(f"{len(diffs)} field(s) differ between records/compile.json and the raw reports")
        print(f"extract_resources --check: ok "
              f"({sum(len(v) for v in derived.values())} kernel x target blocks, "
              f"{len(KEYS)} fields each, all populated)")
        return
    doc["resources"] = derived
    # keep the block key order identical to the existing record; unknown/new kernels append
    ordered = {k: derived[k] for k in recorded if k in derived}
    for k in derived:
        if k not in ordered:
            ordered[k] = derived[k]
    if set(ordered) != set(derived) or set(ordered) != set(recorded):
        fail(f"kernel set drift: record={sorted(recorded)} report={sorted(derived)}")
    doc["resources"] = ordered
    doc["resources_source"] = {
        "path": "records/compile-reports/*.report.json (+ matching .hsaco)",
        "derivation": "work/extract_resources.py -- fixed key list, fail-closed on missing/null",
        "note": "regenerated 2026-12-11 (investigation 2a4b5ccb): the block was previously "
                "hand-transcribed and dropped max_subgroups_per_simd on all 24 entries; the raw "
                "reports are now the ground truth",
    }
    with open(REC, "w") as fh:
        fh.write(json.dumps(doc, indent=1))
    print(f"extract_resources: wrote {len(KEYS)} fields x "
          f"{sum(len(v) for v in derived.values())} blocks into {REC} "
          f"(key order preserved)")


if __name__ == "__main__":
    main()
