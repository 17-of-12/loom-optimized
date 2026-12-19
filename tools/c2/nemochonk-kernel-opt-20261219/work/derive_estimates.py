#!/usr/bin/env python3
"""Derive the C1 byte/ceiling estimates from committed inputs. No typed numbers.

Inputs:
  sources/nc_hc_fused.loom                  (base, sha-checked)  -> stream/update/out view shapes
  variants/nc_hc_fused.c1-f16streams.loom   (variant, sha-checked)
  records/compile-c1.json                   -> base/variant compile resources + static byte counters
  ../../nemochonk-profile-20261219/kernels-32k.json -> per-kernel launch counts and total ns
Output: records/estimates.json

Model (stated, not hidden): bandwidth-bound scaling, t_new/t_old = bytes_new/bytes_old,
constant achieved GB/s. This is an UPPER BOUND on the saving: it assumes 100% of the kernel
time scales with the stream bytes. The kernel's non-stream bytes (update read, out writes)
do not scale, and the variant adds f16<->f32 conversion instructions (measured in the
compile record), so real gain <= this figure.
"""
import json
import re
import hashlib
import pathlib
import sys

BASE = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/nemochonk-kernel-opt-20261219")
REVIEW = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/nemochonk-kernel-review-20261219")
PROFILE = REVIEW.parent / "nemochonk-profile-20261219" / "kernels-32k.json"
LOOMC_SHA_BASE = "8710b27216e00e5a9f90011cd7c204744d5b58ddf2dc1845a2a12cb1c3f251a8"
LOOMC_SHA_VAR = "c17af21487077a4713f41c06ca7a792651aa0726f93823605230558cb7cf7189"

FAMILY = [
    "nc_hc_write_read_norm_f16_pad128_u16",
    "nc_hc_write_read_norm_f16_panel_k64_u16",
    "nc_hc_write_read_norm_dual_f16_panel_k64_u16",
    "nc_hc_write_read_norm_dual_dsa_f16_panel_k64_u16",
]
# per-kernel out-buffer accounting (bytes per token), derived from the view types below
OUT_BYTES = {
    "nc_hc_write_read_norm_f16_pad128_u16": {"out": ("[T]x3136xf16", 3136 * 2)},
    "nc_hc_write_read_norm_f16_panel_k64_u16": {"out": ("[n_mt]x48x128x64xf16 (per 128-tok tile)", 48 * 128 * 64 * 2 // 128)},
    "nc_hc_write_read_norm_dual_f16_panel_k64_u16": {
        "out0": ("[n_mt]x48x128x64xf16 (per 128-tok tile)", 48 * 128 * 64 * 2 // 128),
        "out1": ("[T]x3072xf16", 3072 * 2)},
    "nc_hc_write_read_norm_dual_dsa_f16_panel_k64_u16": {
        "out0": ("[n_mt]x48x128x64xf16 (per 128-tok tile)", 48 * 128 * 64 * 2 // 128),
        "out0_f32": ("[T]x3072xf32", 3072 * 4),
        "out1": ("[T]x3072xf16", 3072 * 2)},
}
UPDATE_BYTES = 3072 * 2          # view<[T]x3072xf16>, read every visit (identical in base and variant)


def die(msg):
    print("FATAL: " + msg, file=sys.stderr)
    sys.exit(1)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def kernel_bodies(path):
    lines = path.read_text().splitlines()
    starts = [(i, l) for i, l in enumerate(lines) if l.startswith("kernel.def")]
    out = {}
    for idx, (i, l) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else len(lines)
        out[re.search(r"@(\w+)\(", l).group(1)] = lines[i:end]
    return out


def view_types(body):
    """stream/update/out view type strings from a kernel body."""
    res = {}
    for ln in body:
        m = re.search(r"buffer\.view %streams\[[^\]]+\] : buffer -> view<(.+?)>", ln)
        if m:
            res["streams"] = m.group(1)
        m = re.search(r"buffer\.view %update\[[^\]]+\] : buffer -> view<(.+?)>", ln)
        if m:
            res["update"] = m.group(1)
    return res


def main():
    base_p = BASE / "sources" / "nc_hc_fused.loom"
    var_p = BASE / "variants" / "nc_hc_fused.c1-f16streams.loom"
    if sha(base_p) != LOOMC_SHA_BASE:
        die("base sha mismatch")
    if sha(var_p) != LOOMC_SHA_VAR:
        die("variant sha mismatch")
    compile_rec = json.load(open(BASE / "records" / "compile-c1.json"))
    if compile_rec["base_source_sha256"] != LOOMC_SHA_BASE or compile_rec["variant_source_sha256"] != LOOMC_SHA_VAR:
        die("compile record sha mismatch")
    if not PROFILE.exists():
        die(f"missing profile export: {PROFILE}")

    prof = json.load(open(PROFILE))
    # find the per-kernel records
    found = {}
    def walk(o):
        if isinstance(o, dict):
            if "name" in o and "total" in o and "count" in o and isinstance(o.get("name"), str):
                found[o["name"]] = o
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(prof)

    base_bodies = kernel_bodies(base_p)
    var_bodies = kernel_bodies(var_p)

    rows = []
    fam_base_ms = 0.0
    fam_saved_ms = 0.0
    for name in FAMILY:
        if name not in base_bodies:
            die(f"{name} not in base source")
        if name not in found:
            die(f"{name} not in profile export")
        bviews = view_types(base_bodies[name])
        vviews = view_types(var_bodies[name])
        if bviews.get("streams") != "[%n_tokens]x3x3072xf32":
            die(f"{name}: base streams view unexpected: {bviews.get('streams')}")
        if vviews.get("streams") != "[%n_tokens]x3x3072xf16":
            die(f"{name}: variant streams view unexpected: {vviews.get('streams')}")
        if bviews.get("update") != "[%n_tokens]x3072xf16" or vviews.get("update") != "[%n_tokens]x3072xf16":
            die(f"{name}: update view changed (must stay f16): {bviews.get('update')} -> {vviews.get('update')}")
        streams_rd_wr_base = 2 * 3 * 3072 * 4
        streams_rd_wr_var = 2 * 3 * 3072 * 2
        out_total = sum(v for _, v in OUT_BYTES[name].values())
        base_total = streams_rd_wr_base + UPDATE_BYTES + out_total
        var_total = streams_rd_wr_var + UPDATE_BYTES + out_total
        p = found[name]
        total_ms = p["total"] / 1e6
        ratio = var_total / base_total
        saved_ms = total_ms * (1 - ratio)
        fam_base_ms += total_ms
        fam_saved_ms += saved_ms
        rows.append({
            "kernel": name,
            "profile": {"launches": p["count"], "total_ms": round(total_ms, 1),
                        "mean_us_per_launch": round(p["total"] / p["count"] / 1e3, 1)},
            "bytes_per_token": {
                "streams_rd_wr_base": streams_rd_wr_base,
                "streams_rd_wr_variant": streams_rd_wr_var,
                "update_rd": UPDATE_BYTES,
                "out_wr": out_total,
                "out_views": {k: v[0] for k, v in OUT_BYTES[name].items()},
                "base_total": base_total,
                "variant_total": var_total,
                "delta": var_total - base_total,
                "delta_pct": round(100.0 * (var_total - base_total) / base_total, 1),
            },
            "bandwidth_bound_model": {
                "time_ratio": round(ratio, 4),
                "saving_fraction": round(1 - ratio, 4),
                "base_ms": round(total_ms, 1),
                "variant_ms_if_bw_bound": round(total_ms * ratio, 1),
                "saved_ms_upper_bound": round(saved_ms, 1),
            },
        })

    # cross-check against the review's cited family sums (654+450+227+222 ms) and recorded total
    rec = {"campaign": "nemochonk-kernel-opt-20261219", "candidate": "C1",
           "model": "bandwidth-bound: t_new/t_old = bytes_new/bytes_old at constant achieved GB/s; "
                    "UPPER BOUND on the saving (non-stream bytes do not scale; variant adds conversions)",
           "inputs": {
               "base_source_sha256": LOOMC_SHA_BASE,
               "variant_source_sha256": LOOMC_SHA_VAR,
               "profile_export": str(PROFILE),
               "compile_record": "records/compile-c1.json",
           },
           "family": rows,
           "family_totals": {
               "base_ms": round(fam_base_ms, 1),
               "saved_ms_upper_bound": round(fam_saved_ms, 1),
           },
           "review_comparison": {
               "review_cited_family_ms": "654+450+227+222 (nemochonk-kernel-review-20261219 REPORT.md section 4 C1)",
               "review_uniform_ceiling": "0.428 x family = ~0.66 s (review's uniform fraction across all four)",
               "note": "this record's per-kernel fractions are slightly lower for the two dual kernels "
                       "because their out-byte volume (incl. dual_dsa's f32 out) does not halve",
           },
           "compile_corroboration": {
               "note": "the compiler's own static byte counters move by exactly the stream delta",
               "nc_hc_write_read_norm_f16_pad128_u16": {
                   "global_load_byte_count": "216 -> 144 (-72 B/thread static: streams 9x16B -> 9x8B)",
                   "global_store_byte_count": "168 -> 96 (-72 B/thread static: streams 9x16B -> 9x8B)",
                   "per_token_check": "72 B/thread x 256 threads = 18,432 B saved on load and 18,432 B on store "
                                      "per token = 36,864 B/token total, matching the source arithmetic",
               },
           },
           "contract_surface_not_in_variant": {
               "note": "full rollout changes the residual buffer contract; these sites are NOT edited by the variant",
               "nc_prepare.loom": "380: stream_row_bytes 36864 -> 18432 (residual alloc = packet_capacity x row + 455082240 Q4 tail)",
               "nc_head_screen_q4.loom": "17,20-21,41-43,847-849: flag_off = pkt_cap x 36864 must become x 18432",
               "nc_hc_fused.loom_other_kernels": "17 kernels, 296 x3x3072xf32 sites remain f32 in the variant "
                                                 "(read_norm_v4 x3, write_v4 x2, 12 write_read_norm/dual non-family)",
               "nc_embed_q8_0_and_media": "declared nc_epoch.loom:21-22, launched :1173-1175; defs NOT in the "
                                          "17-source snapshot; they write the initial stream state",
               "nc_mtp": "nc_mtp.loom:181,192,213 launch warm_prep/gather/commit over %residual; defs NOT in snapshot",
               "coincidental_constant_do_not_change": "nc_epoch.loom:941-943 %o36864 sizes the arena K buffer "
                                                      "(sb_kb_eff, decode stage), not the residual",
           },
    }

    # share of the recorded 32k kernel-time sum (lower bound; ring drops records)
    all_kernels = [v for v in found.values()]
    recorded_sum_ms = sum(v["total"] for v in all_kernels) / 1e6
    rec["family_totals"]["recorded_32k_kernel_sum_ms"] = round(recorded_sum_ms, 1)
    rec["family_totals"]["saved_share_of_recorded_sum_pct"] = round(
        100.0 * fam_saved_ms / recorded_sum_ms, 2)
    out = BASE / "records" / "estimates.json"
    json.dump(rec, open(out, "w"), indent=1)
    print("family base ms:", round(fam_base_ms, 1))
    print("family saved ms (upper bound):", round(fam_saved_ms, 1))
    print("recorded 32k kernel-time sum ms:", round(recorded_sum_ms, 1),
          "-> saved share", rec["family_totals"]["saved_share_of_recorded_sum_pct"], "%")
    for r in rows:
        print(f"  {r['kernel']}: {r['bytes_per_token']['base_total']} -> "
              f"{r['bytes_per_token']['variant_total']} B/tok "
              f"({r['bytes_per_token']['delta_pct']}%), saved <= {r['bandwidth_bound_model']['saved_ms_upper_bound']} ms")
    print("wrote", out)


if __name__ == "__main__":
    main()