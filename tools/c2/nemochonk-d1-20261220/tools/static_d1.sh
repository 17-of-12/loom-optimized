#!/usr/bin/env bash
# D1 static compile pre-check for the nemochonk-d1-20261220 candidate (Bundle A / TODO 8d90ed3f A4).
# CPU only: no card, no ROCm device, no loom-serve.
#
# Compiles with the 0.3.0 loom-compile (production SDK per lean-kernel/AGENTS.md §2):
#   1. the five new D1 prep kernels (candidate/program/kernel/nc_glue_mxfp4_prep.loom);
#   2. the six d2p regression roots (same pinned sources, unchanged in the candidate;
#      resource facts MUST stay identical to nemochonk-0f0e1e17-bucket-20261219/records/d2p-static.json).
#
# Records VGPR/SGPR, LDS, occupancy, spills, instruction counts and the compile rc (plus the
# verbatim refusal for any non-OK root) into ../records/d1-static.json. Fail closed: a missing
# binary or source is recorded, not worked around.
#
# Known SDK limit recorded verbatim, not worked around: loom-compile 0.3.0 refuses command-program
# roots ("command-program roots require loomc_cmd_program_product_build"), so @nc_verify / @nc_epoch
# (the patched view<> command programs) cannot be compile-proved by this tool; their evidence is the
# patcher's positional rewrite + tools/check_d1_layout.py, and the card window (A5) is the verdict.
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
D1ROOT="$(cd "$HERE/.." && pwd)"
CAND="$D1ROOT/candidate"
LOOM_COMPILE="/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
OUT="$D1ROOT/tools/compile"
mkdir -p "$OUT"

if [ ! -x "$LOOM_COMPILE" ]; then
  echo "REFUSAL: $LOOM_COMPILE is missing or not executable; nothing was compiled." >&2
  exit 1
fi

PREP="program/kernel/nc_glue_mxfp4_prep.loom"

# name|root|program-file (file lives under $CAND)
JOBS=(
  "gcopy|@nc_glue_copy_kern|$PREP"
  "gsu|@nc_glue_quant_su_kern|$PREP"
  "gsd|@nc_glue_quant_sd_kern|$PREP"
  "glu|@nc_glue_quant_lu_kern|$PREP"
  "gld|@nc_glue_quant_ld_kern|$PREP"
  "reg_pfup|@nc_moe_pf_up_tm128_t6|program/kernel/nc_moe_mxfp4_pf.loom"
  "reg_pfdn|@nc_moe_pf_dn_tm128_f16ys|program/kernel/nc_moe_mxfp4_pf.loom"
  "reg_upact|@nc_moe_mxfp4_up_act_t6_b16|program/kernel/nc_moe_mxfp4_dec.loom"
  "reg_dnkm|@nc_moe_mxfp4_dn_km_sk2_w16|program/kernel/nc_moe_mxfp4_dn_km.loom"
  "reg_t8e|@nc_t8e_moe_in_t4|program/kernel/nc_linear_t8de.loom"
  "reg_t8d|@nc_t8d_shdn_latup_t8|program/kernel/nc_linear_t8.loom"
)

for job in "${JOBS[@]}"; do
  IFS='|' read -r name root file <<< "$job"
  src="$CAND/$file"
  log="$OUT/$name.log"
  : > "$OUT/$name.rc"
  if [ ! -f "$src" ]; then
    echo "REFUSAL: candidate source $src missing" | tee "$log" >&2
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

# Assemble ../records/d1-static.json from the fresh reports + rc sidecars.
python3 - "$OUT" "$CAND" "$LOOM_COMPILE" <<'PYEOF'
import hashlib, json, os, sys
out, cand, lc = sys.argv[1], sys.argv[2], sys.argv[3]
NEW = [
    ("gcopy", "@nc_glue_copy_kern", "program/kernel/nc_glue_mxfp4_prep.loom"),
    ("gsu", "@nc_glue_quant_su_kern", "program/kernel/nc_glue_mxfp4_prep.loom"),
    ("gsd", "@nc_glue_quant_sd_kern", "program/kernel/nc_glue_mxfp4_prep.loom"),
    ("glu", "@nc_glue_quant_lu_kern", "program/kernel/nc_glue_mxfp4_prep.loom"),
    ("gld", "@nc_glue_quant_ld_kern", "program/kernel/nc_glue_mxfp4_prep.loom"),
]
REG = [
    ("reg_pfup", "@nc_moe_pf_up_tm128_t6", "program/kernel/nc_moe_mxfp4_pf.loom"),
    ("reg_pfdn", "@nc_moe_pf_dn_tm128_f16ys", "program/kernel/nc_moe_mxfp4_pf.loom"),
    ("reg_upact", "@nc_moe_mxfp4_up_act_t6_b16", "program/kernel/nc_moe_mxfp4_dec.loom"),
    ("reg_dnkm", "@nc_moe_mxfp4_dn_km_sk2_w16", "program/kernel/nc_moe_mxfp4_dn_km.loom"),
    ("reg_t8e", "@nc_t8e_moe_in_t4", "program/kernel/nc_linear_t8de.loom"),
    ("reg_t8d", "@nc_t8d_shdn_latup_t8", "program/kernel/nc_linear_t8.loom"),
]
def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

roots = {}
for name, root, file in NEW + REG:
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
        entry = (r.get("entries", {}).get("rows") or [{}])[0]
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
            "occupancy_percent": tr.get("occupancy_percent"),
            "limiting_resource": tr.get("limiting_resource"),
            "report_sha256": sha256(reportp),
        })
        e["compile_rc"] = (r.get("status") or {}).get("code")
    else:
        e["compile_rc"] = None
        tail = open(logp, errors="replace").read().splitlines()[-15:] if os.path.exists(logp) else []
        e["refusal_verbatim_tail"] = tail
        e["note"] = "root compile produced no report; refusal recorded verbatim, not worked around"
    roots[name] = e

doc = {
    "kind": "d1-static",
    "campaign": "nemochonk-d1-20261220 (Bundle A / TODO 8d90ed3f A4)",
    "purpose": "D1 CPU candidate: compile evidence for the five new glue MXFP4 prep kernels and a "
               "six-root regression that the d7abdb56 decode/prefill roots are unchanged. CPU-only.",
    "loom_compile": lc,
    "target": "amdgpu:gfx1151",
    "candidate_dir": cand,
    "package_revision": "d7abdb56 + D1 patch (tools/patch_d1.py)",
    "generated_by": "tools/static_d1.sh",
    "tree_identity": {
        "kernel_nc_glue_mxfp4_prep_sha256": sha256(os.path.join(cand, "program/kernel/nc_glue_mxfp4_prep.loom")),
        "nc_weights_sha256": sha256(os.path.join(cand, "program/nc_weights.loom")),
        "nc_verify_sha256": sha256(os.path.join(cand, "program/nc_verify.loom")),
        "nc_epoch_sha256": sha256(os.path.join(cand, "program/nc_epoch.loom")),
    },
    "roots": roots,
    "notes": [
        "The five prep kernels are new code; their resource facts are inputs for the stage-2 decode "
        "variants, not card measurements.",
        "The six reg_* roots come from files that are byte-identical to the 0f0e1e17/d7abdb56 pinned "
        "sources (check_d1_layout.py proves provenance); their resource facts MUST equal "
        "nemochonk-0f0e1e17-bucket-20261219/records/d2p-static.json. Any diff is a red flag.",
        "loom-compile 0.3.0 refuses command-program roots verbatim: 'command-program roots require "
        "loomc_cmd_program_product_build'. @nc_verify / @nc_epoch are therefore NOT compile-proved "
        "here; evidence for the view<> rewrite is the patcher report + check_d1_layout.py.",
        "loom-lint has no semantic checking power over command programs (negative control: a copy of "
        "nc_verify.loom with an undefined launch SSA still lints rc=0); it is not evidence.",
    ],
}
dest = os.path.normpath(os.path.join(os.path.dirname(os.path.dirname(out)), "records", "d1-static.json"))
with open(dest, "w") as f:
    json.dump(doc, f, indent=1)
    f.write("\n")
print("wrote", dest)
for name, _, _ in NEW + REG:
    e = roots[name]
    if e.get("status") is None:
        print(f"  {name}: NO REPORT (driver_rc={e.get('driver_rc')}; refusal recorded)")
    else:
        print(f"  {name}: status={e['status']} vgpr={e['vgpr']} sgpr={e['sgpr']} "
              f"lds={e['lds_bytes']} occ={e['occupancy_percent']}% "
              f"limiting={e['limiting_resource']} instr={e['instruction_count']}")
PYEOF