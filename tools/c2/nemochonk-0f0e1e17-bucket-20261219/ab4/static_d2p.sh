#!/usr/bin/env bash
# D2' static pre-check for the NemoChonk@0f0e1e17 bundle-A campaign. CPU only.
#
# Compiles the pinned prefill/decode MoE roots with the 0.3.0 loom-compile
# (production SDK per lean-kernel/AGENTS.md §2 — /home/austinsr/loom-0.3.0/.venv)
# and records VGPR/SGPR, LDS, occupancy_percent, limiting_resource, spill count
# and the compile rc (plus the verbatim refusal for any non-OK root) into
# ../records/d2p-static.json.
#
# No card, no ROCm device, no loom-serve. This produces compile-report facts
# only; it claims nothing about card performance. Fail closed: a missing
# binary, a missing pinned source, or a root the compiler refuses is recorded,
# not worked around.
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
PROGRAM_DIR="/home/user/projects/loom-optimized/tools/c2/nemochonk-20261218/upstream/gguf-loom-0f0e1e17/program"
LOOM_COMPILE="/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
OUT="$HERE/compile"
mkdir -p "$OUT"

if [ ! -x "$LOOM_COMPILE" ]; then
  echo "REFUSAL: $LOOM_COMPILE is missing or not executable; nothing was compiled." >&2
  exit 1
fi

# name|root|program-file (file lives under $PROGRAM_DIR)
JOBS=(
  "pfup|@nc_moe_pf_up_tm128_t6|kernel/nc_moe_mxfp4_pf.loom"
  "pfdn|@nc_moe_pf_dn_tm128_f16ys|kernel/nc_moe_mxfp4_pf.loom"
  "upact|@nc_moe_mxfp4_up_act_t6_b16|kernel/nc_moe_mxfp4_dec.loom"
  "dnkm|@nc_moe_mxfp4_dn_km_sk2_w16|kernel/nc_moe_mxfp4_dn_km.loom"
  "t8e|@nc_t8e_moe_in_t4|kernel/nc_linear_t8de.loom"
  "t8d|@nc_t8d_shdn_latup_t8|kernel/nc_linear_t8.loom"
)

for job in "${JOBS[@]}"; do
  IFS='|' read -r name root file <<< "$job"
  src="$PROGRAM_DIR/$file"
  log="$OUT/$name.log"
  : > "$OUT/$name.rc"
  if [ ! -f "$src" ]; then
    echo "REFUSAL: pinned source $src missing" | tee "$log" >&2
    echo 1 > "$OUT/$name.rc"
    continue
  fi
  timeout 300 "$LOOM_COMPILE" "$src" --target=amdgpu:gfx1151 --format=amdgpu-hsaco \
    --root="$root" --output="$OUT/$name.hsaco" --compile-report=details \
    --compile-report-output="$OUT/$name.report.json" > "$log" 2>&1
  rc=$?
  echo "$rc" > "$OUT/$name.rc"
  echo "$name: rc=$rc ($root from $file)"
done

# Assemble ../records/d2p-static.json from the fresh reports + rc sidecars.
python3 - "$OUT" "$PROGRAM_DIR" "$LOOM_COMPILE" <<'PYEOF'
import hashlib, json, os, sys
out, prog_dir, lc = sys.argv[1], sys.argv[2], sys.argv[3]
JOBS = [
    ("pfup", "@nc_moe_pf_up_tm128_t6", "kernel/nc_moe_mxfp4_pf.loom"),
    ("pfdn", "@nc_moe_pf_dn_tm128_f16ys", "kernel/nc_moe_mxfp4_pf.loom"),
    ("upact", "@nc_moe_mxfp4_up_act_t6_b16", "kernel/nc_moe_mxfp4_dec.loom"),
    ("dnkm", "@nc_moe_mxfp4_dn_km_sk2_w16", "kernel/nc_moe_mxfp4_dn_km.loom"),
    ("t8e", "@nc_t8e_moe_in_t4", "kernel/nc_linear_t8de.loom"),
    ("t8d", "@nc_t8d_shdn_latup_t8", "kernel/nc_linear_t8.loom"),
]
roots = {}
for name, root, file in JOBS:
    logp = os.path.join(out, name + ".log")
    rcp = os.path.join(out, name + ".rc")
    driver_rc = open(rcp).read().strip() if os.path.exists(rcp) else None
    reportp = os.path.join(out, name + ".report.json")
    e = {"root": root, "program_file": file,
         "loom_compile": lc, "target": "amdgpu:gfx1151",
         "driver_rc": int(driver_rc) if (driver_rc or "").isdigit() else None}
    if os.path.exists(reportp):
        r = json.load(open(reportp))
        tr = r.get("target_resources", {})
        res = tr.get("residency", {})
        ulr = res.get("unique_limiting_resource", {})
        entry = (r.get("entries", {}).get("rows") or [{}])[0]
        u, d = ulr.get("units"), ulr.get("reduction_units_to_next_better_tier")
        e.update({
            "status": r.get("status"),
            "workgroup_flat": (r.get("workload", {}).get("workgroup_size") or {}).get("flat"),
            "vgpr": (tr.get("vector", {}).get("final") or {}).get("register_count"),
            "sgpr": (tr.get("scalar", {}).get("final") or {}).get("register_count"),
            "vgpr_peak_live": (tr.get("vector", {}).get("scheduled_pressure") or {}).get("peak_live_units"),
            "lds_bytes": r.get("memory", {}).get("local_bytes"),
            "private_bytes": r.get("memory", {}).get("private_bytes"),
            "spill_count": entry.get("allocation_spill_count"),
            "instruction_count": entry.get("instruction_count"),
            "wmma_count": (r.get("static_instruction_mix") or {}).get("wmma_count"),
            "occupancy_percent": tr.get("occupancy_percent"),
            "limiting_resource": tr.get("limiting_resource"),
            "residency_tier_required": res.get("required_tier"),
            "residency_tier_current": res.get("current_tier"),
            "residency_tier_next_better": res.get("next_better_tier"),
            "vgpr_units": u,
            "vgpr_reduction_to_next_tier": d,
            "vgpr_needed_for_next_tier": (u - d) if (u is not None and d is not None) else None,
            "report_sha256": hashlib.sha256(open(reportp, "rb").read()).hexdigest(),
        })
        e["compile_rc"] = (r.get("status") or {}).get("code")
    else:
        e["compile_rc"] = None
        tail = open(logp, errors="replace").read().splitlines()[-15:] if os.path.exists(logp) else []
        e["refusal_verbatim_tail"] = tail
        e["note"] = "root compile produced no report; refusal recorded verbatim, not worked around"
    roots[name] = e
doc = {
    "kind": "d2p-static",
    "campaign": "nemochonk@0f0e1e17 bundle A",
    "purpose": "D2' arm(ii) static pre-check: LDS/occupancy headroom vs the 64 KiB/CU limit; "
               "decode-arm register facts for the up-activation arm. CPU-only, no card.",
    "loom_compile": lc,
    "target": "amdgpu:gfx1151",
    "program_dir": prog_dir,
    "package_revision": "0f0e1e17",
    "generated_by": "ab4/static_d2p.sh",
    "roots": roots,
    "notes": [
        "occupancy_percent and residency tiers are the compiler's own static analysis for a single "
        "workgroup size; they are inputs to the D2' arm(ii) LDS calculation, not card measurements.",
        "up-activation arm(ii) adds 32,768 B to the up kernel's own LDS; the dn-km arm(ii) adds 32,768 B "
        "to the dn kernel's own LDS. Compare (own lds_bytes + 32768) against 65,536 B/CU.",
        "driver_rc is the loom-compile process exit code; compile_rc is the report status.code.",
    ],
}
dest = os.path.normpath(os.path.join(out, "..", "..", "records", "d2p-static.json"))
with open(dest, "w") as f:
    json.dump(doc, f, indent=1)
    f.write("\n")
print("wrote", dest)
for name in [j[0] for j in JOBS]:
    e = roots[name]
    if e.get("status") is None:
        print(f"  {name}: NO REPORT (driver_rc={e.get('driver_rc')}; refusal recorded)")
    else:
        print(f"  {name}: status={e['status']} vgpr={e['vgpr']} sgpr={e['sgpr']} lds={e['lds_bytes']} "
              f"occ={e['occupancy_percent']}% limiting={e['limiting_resource']} "
              f"next-tier-vgpr<={e.get('vgpr_needed_for_next_tier')}")
PYEOF
