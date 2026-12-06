#!/usr/bin/env python3
"""compile_table.py -- resource table from loom-compile report.json.gz pairs.

    compile_table.py <cache_dir> <tag_base> <tag_new> [kernel ...]

Reads <cache>/<tag>.<kernel>.report.json.gz for both tags and prints one row per
(tag, kernel) with the fields the far/ts2 occupancy question is decided on:
emitted instructions and code bytes, the static instruction mix (VALU / SALU /
WMMA / conversions), VGPR raw and rounded, SGPR, LDS bytes, resident subgroups
per SIMD, occupancy %, the limiting resource, the VGPR reduction that would buy
the next better tier, materialized spills (count/bytes) and the scheduled
register-pressure peak. Defaults to every kernel both tags have a report for.
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

HDR = ["kernel", "tag", "instr", "code_B", "VALU", "SALU", "WMMA", "cvt",
       "VGPR", "rnd", "SGPR", "LDS_B", "sub/SIMD", "occ%", "limiting",
       "to_tier+", "sp", "mat_n", "mat_B", "peak", "nodes"]


def load(cache: Path, tag: str, kernel: str) -> dict:
    p = cache / f"{tag}.{kernel}.report.json.gz"
    if not p.exists():
        p = cache / f"{tag}.{kernel}.report.json"
    if not p.exists():
        raise SystemExit(f"compile_table.py: no report for {tag}.{kernel} in {cache}")
    return json.loads(gzip.open(p, "rt").read() if p.suffix == ".gz"
                      else p.read_text())


def row(kernel: str, tag: str, d: dict) -> list[str]:
    sim = d["static_instruction_mix"]
    tr = d["target_resources"]
    rows = {r["name"]: r for r in d["residency_constraints"]["rows"]}
    vgpr = rows["amdgpu.vgpr"]
    return [
        kernel, tag,
        str(d["emission"]["instruction_count"]),
        str(d["emission"]["code_byte_count"]),
        str(sim["vector_alu_count"]), str(sim["scalar_alu_count"]),
        str(sim["wmma_count"]), str(sim["conversion_count"]),
        str(tr["vector"]["final"]["register_count"]), str(vgpr["rounded_units"]),
        str(tr["scalar"]["final"]["register_count"]),
        str(rows["amdgpu.lds"]["units"]),
        str(tr["resident_subgroups_per_simd"]), str(tr["occupancy_percent"]),
        str(tr["limiting_resource"]).replace("amdgpu.", ""),
        str(vgpr.get("reduction_units_to_next_better_tier", "-")),
        # sp = allocator spill_count/spill_plan_count; mat_n/mat_B = the
        # materialized spill storage actually emitted (the field the
        # apu-far-vgpr-20261205 report quoted for the donor).
        str(d["allocation"]["spill_count"]),
        str(d["allocation"]["materialized_spill_storage_count"]),
        str(d["allocation"]["materialized_spill_storage_bytes"]),
        str(d["schedule"]["register_pressure_peak_live_units"]),
        str(d["schedule"]["node_count"]),
    ]


def main(argv: list[str]) -> int:
    if len(argv) < 4:
        print(__doc__)
        return 2
    cache, tag_base, tag_new = Path(argv[1]), argv[2], argv[3]
    kernels = argv[4:] or sorted(
        {p.name[len(tag_base) + 1:-len(".report.json.gz")]
         for p in cache.glob(f"{tag_base}.*.report.json.gz")}
        & {p.name[len(tag_new) + 1:-len(".report.json.gz")]
           for p in cache.glob(f"{tag_new}.*.report.json.gz")})
    rows = [f"# compiled by {cache}/<tag>.<kernel>.report.json.gz, target "
            "amdgpu:gfx1151, loom-compile 0.3.0",
            f"# base tag {tag_base}, new tag {tag_new}"]
    table = []
    for kernel in kernels:
        table.append(row(kernel, tag_base, load(cache, tag_base, kernel)))
        table.append(row(kernel, tag_new, load(cache, tag_new, kernel)))
    widths = [max(len(r[i]) for r in table + [HDR]) for i in range(len(HDR))]
    lines = [row and "  ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)).rstrip()
             for r in [HDR] + table]
    text = "\n".join(rows + lines) + "\n"
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
