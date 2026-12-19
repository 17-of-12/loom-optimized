#!/usr/bin/env python3
"""Compile each hot NemoChonk kernel root for gfx1151 and record target resources.

Static facts only: no card, no ROCm, no package context beyond the single .loom file
(the sources are self-contained: every kernel.def in these files compiles --root=@NAME
without its sibling files, verified 2026-12-19).
"""
import json
import subprocess
import sys
import pathlib

BASE = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/nemochonk-kernel-review-20261219")
SRC = BASE / "sources"
OUT = BASE / "work" / "reports"
LOOMC = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"

# (source file, kernel root, profile role)
KERNELS = [
    ("kernel/nc_linear_wmma.loom", "nc_linear_q8_0_wmma_128x256_f16x_gdp_qkvg_f16_panelA_k64", "32k prefill 23.1%"),
    ("kernel/nc_moe_mxfp4_pf.loom", "nc_moe_pf_up_tm128", "32k prefill 14.9%"),
    ("kernel/nc_moe_mxfp4_pf.loom", "nc_moe_pf_dn_tm128_f16ys", "32k prefill 14.1%"),
    ("kernel/nc_linear_wmma.loom", "nc_linear_q8_0_wmma_128x256_f16x_relu2_f16_pad128_to_panel_k64", "32k prefill 6.5%"),
    ("kernel/nc_linear_wmma.loom", "nc_linear_q8_0_wmma_128x256_f16x_shdn_latup_panelA_k64_f16out", "32k prefill 5.4%"),
    ("kernel/nc_gdp_prefill_f16.loom", "nc_gdp_prefill_f16_panel_k64", "32k prefill 5.2%"),
    ("kernel/nc_dsa_attn.loom", "nc_dsa_prefill_sparse_wmma_panel_k64", "32k prefill 4.2%"),
    ("kernel/nc_hc_fused.loom", "nc_hc_write_read_norm_f16_pad128_u16", "32k prefill 3.5%"),
    ("kernel/nc_linear_wmma.loom", "nc_linear_q8_0_wmma_128x256_panelA_k64_f16out", "32k prefill 3.4%"),
    ("kernel/nc_hc_fused.loom", "nc_hc_write_read_norm_dual_f16_panel_k64_u16", "32k prefill 2.4%"),
    ("kernel/nc_linear_wmma.loom", "nc_linear_q8_0_wmma_128x256_f16x_sw4_panelA_k64_f16out", "32k prefill 2.2%"),
    ("kernel/nc_dsa_topk_1wg_b128.loom", "nc_dsa_topk_1wg_b128", "32k prefill 2.2%"),
    ("kernel/nc_dsa_idx_pf_v4.loom", "nc_dsa_idx_score_pf_v4", "32k prefill 2.1%"),
    ("kernel/nc_linear_wmma.loom", "nc_linear_bf16_q8_router_latdn", "32k prefill 1.9%"),
    ("kernel/nc_linear_wmma.loom", "nc_linear_q8_0_wmma_128x256_f16x_dsa_qkvik_panelA_k64", "32k prefill 1.5%"),
    ("kernel/nc_hc_fused.loom", "nc_hc_write_read_norm_f16_panel_k64_u16", "32k prefill 1.2%"),
    ("kernel/nc_hc_fused.loom", "nc_hc_write_read_norm_dual_dsa_f16_panel_k64_u16", "32k prefill 1.2%"),
    ("kernel/nc_moe_mxfp4_pf.loom", "nc_moe_combine_sorted_rmsnorm_768_f16ys", "32k prefill 0.5%"),
    ("kernel/nc_moe_mxfp4_dec.loom", "nc_moe_mxfp4_up_act", "short decode 21.8%"),
    ("kernel/nc_linear_fast.loom", "nc_gdp_in_proj_q8_0_t4_g", "short decode 13.6%"),
    ("kernel/nc_moe_mxfp4_dec.loom", "nc_moe_mxfp4_down_split", "short decode 12.6%"),
    ("kernel/nc_moe_mxfp4_dec.loom", "nc_moe_mxfp4_down_split_r2", "short decode 9.8%"),
    ("kernel/nc_linear_wmma.loom", "nc_linear_q8_0_wmma_64x256_f16x_gdp_qkvg_f16", "short decode 5.8%"),
    ("kernel/nc_linear_t8de.loom", "nc_t8e_moe_in_t4", "short decode 3.9%"),
    ("kernel/nc_linear_t8de.loom", "nc_t8d_shdn_latup_t4", "short decode 3.5%"),
    ("kernel/nc_head_screen_q4.loom", "nc_head_q4_scan_wmma_ep", "short decode 3.5%"),
]


def one(src, root):
    stem = root.replace("nc_", "", 1)[:70]
    hsaco = OUT / (stem + ".hsaco")
    rep = OUT / (stem + ".report.json")
    cmd = [LOOMC, str(SRC / src), "--target=amdgpu:gfx1151", "--format=amdgpu-hsaco",
           f"--root=@{root}", f"--output={hsaco}", "--compile-report=details",
           f"--compile-report-output={rep}"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    row = {"source": src, "root": root, "rc": r.returncode,
           "stderr_tail": (r.stderr or "").strip().splitlines()[-3:]}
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
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for src, root, role in KERNELS:
        row = one(src, root)
        row["profile_role"] = role
        rows.append(row)
        print("%-64s rc=%d occ=%s vgpr=%s lds=%s lim=%s" % (
            root[:64], row["rc"], row.get("occupancy_percent"), row.get("vgpr"),
            row.get("lds_bytes"), row.get("limiting_resource")), flush=True)
    out = BASE / "records" / "compile-sweep.json"
    json.dump({"tool": LOOMC, "target": "amdgpu:gfx1151", "kernels": rows,
               "note": "static compile reports only; no card, no emulator, no counters"},
              open(out, "w"), indent=1)
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())