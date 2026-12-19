#!/usr/bin/env python3
"""Compile-gate driver for the C1 f16-stream variant (static only; no card, no emulator).

1. Recompile the 4 family roots from the BASE source; fail closed unless every field
   matches the review sweep (records/compile-sweep.json of nemochonk-kernel-review-20261219).
2. Compile the 4 roots from the VARIANT source; record full reports.
3. Write records/compile-c1.json.
"""
import json
import subprocess
import sys
import pathlib
import hashlib

BASE = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/nemochonk-kernel-opt-20261219")
REVIEW = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/nemochonk-kernel-review-20261219")
LOOMC = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
WORK = BASE / "work" / "reports"

FAMILY = [
    "nc_hc_write_read_norm_f16_pad128_u16",
    "nc_hc_write_read_norm_f16_panel_k64_u16",
    "nc_hc_write_read_norm_dual_f16_panel_k64_u16",
    "nc_hc_write_read_norm_dual_dsa_f16_panel_k64_u16",
]
# fields that must match the review sweep for the base recompile
MATCH_FIELDS = ["status", "artifact_bytes", "vgpr", "sgpr", "occupancy_percent",
                "limiting_resource", "lds_bytes", "static_instructions", "spill_count",
                "code_bytes"]


def die(msg):
    print("FATAL: " + msg, file=sys.stderr)
    sys.exit(1)


def one(src, root, tag):
    stem = f"{tag}__{root}"
    hsaco = WORK / (stem + ".hsaco")
    rep = WORK / (stem + ".report.json")
    cmd = [LOOMC, str(src), "--target=amdgpu:gfx1151", "--format=amdgpu-hsaco",
           f"--root=@{root}", f"--output={hsaco}", "--compile-report=details",
           f"--compile-report-output={rep}"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    row = {"source": str(src), "root": root, "tag": tag, "rc": r.returncode,
           "stderr_tail": (r.stderr or "").strip().splitlines()[-3:],
           "hsaco_sha256": hashlib.sha256(hsaco.read_bytes()).hexdigest() if hsaco.exists() else None}
    if r.returncode == 0 and rep.exists():
        d = json.load(open(rep))
        e = d["entries"]["rows"][0]
        tr = d.get("target_resources") or e.get("target_resources") or {}
        rc = d.get("residency_constraints", {})
        lim = [x for x in rc.get("rows", []) if x.get("limiting")]
        row.update({
            "status": d.get("status", {}).get("name"),
            "artifact_bytes": d.get("artifact_size"),
            "vgpr": tr.get("vector", {}).get("final", {}).get("register_count"),
            "sgpr": tr.get("scalar", {}).get("final", {}).get("register_count"),
            "occupancy_percent": tr.get("occupancy_percent"),
            "resident_subgroups_per_simd": tr.get("resident_subgroups_per_simd"),
            "max_subgroups_per_simd": tr.get("max_subgroups_per_simd"),
            "limiting_resource": tr.get("limiting_resource"),
            "workgroup_size": e.get("workload", {}).get("workgroup_size"),
            "lds_bytes": next((x["units"] for x in rc.get("rows", []) if x.get("name") == "amdgpu.lds"), None),
            "limiting_rows": [{"name": x["name"], "units": x.get("units"),
                               "pool_units": x.get("pool_units"),
                               "reduction_to_next_tier": x.get("reduction_units_to_next_better_tier")} for x in lim],
            "static_instructions": e.get("instruction_count"),
            "spill_count": e.get("allocation_spill_count"),
            "code_bytes": e.get("code_byte_count"),
            "report": str(rep),
        })
        mix = e.get("static_instruction_mix") or {}
        row["mix"] = {k: v for k, v in sorted(mix.items()) if isinstance(v, int) and v}
    return row


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    sweep = json.load(open(REVIEW / "records" / "compile-sweep.json"))
    sweep_by_root = {e["root"]: e for e in sweep["kernels"] if e["root"] in FAMILY}
    if len(sweep_by_root) != 4:
        die(f"sweep lookup: found {len(sweep_by_root)} of 4 family roots")

    base_src = BASE / "sources" / "nc_hc_fused.loom"
    var_src = BASE / "variants" / "nc_hc_fused.c1-f16streams.loom"
    for p in (base_src, var_src):
        if not p.exists():
            die(f"missing input: {p}")

    rows = []
    # --- base recompile, fail closed against the review sweep ---
    for root in FAMILY:
        row = one(base_src, root, "base")
        rows.append(row)
        ref = sweep_by_root[root]
        if row["rc"] != 0:
            die(f"base recompile failed for {root}: rc={row['rc']} stderr={row['stderr_tail']}")
        mism = []
        for f in MATCH_FIELDS:
            a, b = row.get(f), ref.get(f)
            if f == "status":
                if a != "OK" or b != "OK":
                    mism.append((f, a, b))
            elif a != b:
                mism.append((f, a, b))
        if mism:
            die(f"base recompile of {root} does NOT reproduce the review sweep: {mism}")
        print(f"  base   {root}: reproduces sweep OK")

    # --- variant compile ---
    for root in FAMILY:
        row = one(var_src, root, "variant")
        rows.append(row)
        if row["rc"] != 0:
            die(f"variant compile failed for {root}: rc={row['rc']} stderr={row['stderr_tail']}")
        if row.get("status") != "OK":
            die(f"variant status != OK for {root}: {row.get('status')}")
        print(f"  variant {root}: vgpr={row['vgpr']} sgpr={row['sgpr']} "
              f"occ={row['occupancy_percent']} lim={row['limiting_resource']} "
              f"icount={row['static_instructions']} code={row['code_bytes']}B "
              f"artifact={row['artifact_bytes']}B")

    out = BASE / "records" / "compile-c1.json"
    json.dump({
        "tool": LOOMC,
        "target": "amdgpu:gfx1151",
        "base_source_sha256": hashlib.sha256(base_src.read_bytes()).hexdigest(),
        "variant_source_sha256": hashlib.sha256(var_src.read_bytes()).hexdigest(),
        "base_gate": "all 4 base roots reproduce nemochonk-kernel-review-20261219 records/compile-sweep.json on "
                     + str(MATCH_FIELDS),
        "kernels": rows,
        "note": "static compile reports only; no card, no emulator, no counters, no runtime claim",
    }, open(out, "w"), indent=1)
    print("wrote", out)


if __name__ == "__main__":
    main()