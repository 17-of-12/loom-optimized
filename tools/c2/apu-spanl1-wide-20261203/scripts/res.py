#!/usr/bin/env python3
"""Compare loom-compile compile-report.json files: target resources, occupancy,
emission, and the static instruction mix.  Handles both report shapes seen in this
lineage: the flat report (arm A, `apu-spanl1-lds-20261203/base.report.json`) and
the `pipeline_stages` report (arm B / arm C, compiled with an explicit --root).

usage: res.py REPORT.json [REPORT.json ...]
"""
import json
import sys


def stages(doc):
    """Yield (stage_name, stage_dict) for both report shapes."""
    if "pipeline_stages" in doc:
        for k, v in sorted(doc["pipeline_stages"].items()):
            if isinstance(v, dict):
                yield k, v
    else:
        yield "(flat)", doc


def rows(report_paths):
    out = []
    for p in report_paths:
        doc = json.load(open(p))
        for stage, s in stages(doc):
            tr = s.get("target_resources") or {}
            row = {
                "report": p,
                "stage": stage,
                "target": s.get("target_key") or doc.get("target_key"),
                "vgpr": tr.get("vgpr_count", tr.get("num_vgprs")),
                "sgpr": tr.get("sgpr_count", tr.get("num_sgprs")),
                "spills": tr.get("spills", tr.get("spill_count")),
                "lds_bytes": tr.get("lds", tr.get("lds_size")),
                "workgroup_size": tr.get("workgroup_size"),
                "occupancy_pct": tr.get("occupancy_percent"),
                "resident_subgroups_per_simd": tr.get("resident_subgroups_per_simd"),
                "emission": s.get("emission"),
            }
            lr = s.get("limiting_resources") or s.get("resource_limits")
            if lr is not None:
                row["limiting_resources"] = lr
            out.append(row)
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    rows_out = rows(argv[1:])
    print(json.dumps(rows_out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
