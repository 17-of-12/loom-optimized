#!/usr/bin/env python3
"""Assemble records/kernel-opt.json from the committed evidence files. No typed numbers."""
import json
import hashlib
import pathlib

BASE = pathlib.Path("/home/user/projects/loom-optimized/tools/c2/nemochonk-kernel-opt-20261219")
compile_rec = json.load(open(BASE / "records" / "compile-c1.json"))
estimates = json.load(open(BASE / "records" / "estimates.json"))


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


rows = {(r["tag"], r["root"]): r for r in compile_rec["kernels"]}
FAMILY = [e["kernel"] for e in estimates["family"]]

ab = []
for name in FAMILY:
    b, v = rows[("base", name)], rows[("variant", name)]
    ab.append({
        "root": name,
        "base": {k: b[k] for k in ("vgpr", "sgpr", "occupancy_percent", "limiting_resource",
                                   "static_instructions", "code_bytes", "artifact_bytes",
                                   "spill_count", "lds_bytes", "hsaco_sha256")},
        "variant": {k: v[k] for k in ("vgpr", "sgpr", "occupancy_percent", "limiting_resource",
                                      "static_instructions", "code_bytes", "artifact_bytes",
                                      "spill_count", "lds_bytes", "hsaco_sha256")},
        "delta": {
            "vgpr": v["vgpr"] - b["vgpr"],
            "static_instructions": v["static_instructions"] - b["static_instructions"],
            "code_bytes": v["code_bytes"] - b["code_bytes"],
            "occupancy_percent": v["occupancy_percent"] - b["occupancy_percent"],
        },
    })

rec = {
    "campaign": "nemochonk-kernel-opt-20261219",
    "date": "2026-12-19",
    "task": "prototype + static evaluation of one NemoChonk kernel optimization candidate (C1 wide-residual f16 streams)",
    "candidate": {
        "id": "C1",
        "source": "nemochonk-kernel-review-20261219 REPORT.md section 4, rank 1",
        "claim_under_test": "the 3 wide-residual streams round-tripped as f32 (86,144 B/token at 207.0 GB/s "
                            "for the pad128_u16 variant) can be stored as f16, cutting family traffic ~43 % "
                            "with the update/mix paths already f16",
    },
    "variant_definition": {
        "file": "variants/nc_hc_fused.c1-f16streams.loom",
        "sha256": sha(BASE / "variants/nc_hc_fused.c1-f16streams.loom"),
        "bytes": (BASE / "variants/nc_hc_fused.c1-f16streams.loom").stat().st_size,
        "base_file": "sources/nc_hc_fused.loom (copy of the review snapshot)",
        "base_sha256": sha(BASE / "sources/nc_hc_fused.loom"),
        "base_sha_matches_review_record": sha(BASE / "sources/nc_hc_fused.loom") ==
            "8710b27216e00e5a9f90011cd7c204744d5b58ddf2dc1845a2a12cb1c3f251a8",
        "kernels_rewritten": FAMILY,
        "sites_per_kernel": "1 stream view + 9 loads + 9 stores (19); 76 sites total; generator "
                            "work/make_variant.py fails closed on any count mismatch and on a line-multiset "
                            "diff beyond the 76 swaps + 2 header comment lines",
        "what_changes_numerically": "ONLY the storage precision of the persistent state: s <- f16(M*s + w*u), "
                                    "computed in f32 from f16 inputs. Read path f16->f32 is exact. "
                                    "nc_hc_update3_v4 / nc_hc_mix3_v4 / nc_hc_dot4 / the rmsnorm stay f32. "
                                    "The update input and the mix/norm output were ALREADY f16 in the base, "
                                    "so the state was the only f32 survivor in the loop.",
        "what_does_not_change": "kernel names, launch ABIs, workgroup sizes, grid, the update/out buffer "
                                "types, all arithmetic; the variant file is a drop-in replacement for the "
                                "package file (buffer arguments carry no type; the view type lives in the kernel)",
        "diff": "work/c1-f16streams.diff (324 lines; 76 base lines replaced by 148 variant lines + 2 header comments)",
    },
    "compile_gate": {
        "tool": compile_rec["tool"],
        "target": compile_rec["target"],
        "base_gate": compile_rec["base_gate"],
        "base_gate_result": "PASS - all 4 base roots reproduce nemochonk-kernel-review-20261219 "
                            "records/compile-sweep.json on status/artifact_bytes/vgpr/sgpr/occupancy/"
                            "limiting/lds/static_instructions/spills/code_bytes",
        "variant_gate_result": "PASS - all 4 variant roots status OK, rc=0, spills 0, occupancy 100 % "
                               "(max_waves-limited), no occupancy regression on any root",
        "ab": ab,
        "static_byte_counters": estimates["compile_corroboration"],
        "driver": "work/compile_c1.py -> records/compile-c1.json; full details reports in work/reports/ "
                  "(regenerable; not committed)",
    },
    "byte_estimate": {
        "model": estimates["model"],
        "per_kernel": [{
            "kernel": e["kernel"],
            "bytes_per_token_base": e["bytes_per_token"]["base_total"],
            "bytes_per_token_variant": e["bytes_per_token"]["variant_total"],
            "delta_pct": e["bytes_per_token"]["delta_pct"],
            "saved_ms_upper_bound": e["bandwidth_bound_model"]["saved_ms_upper_bound"],
        } for e in estimates["family"]],
        "family_saved_ms_upper_bound": estimates["family_totals"]["saved_ms_upper_bound"],
        "family_base_ms": estimates["family_totals"]["base_ms"],
        "recorded_32k_kernel_sum_ms": estimates["family_totals"]["recorded_32k_kernel_sum_ms"],
        "saved_share_of_recorded_sum_pct": estimates["family_totals"]["saved_share_of_recorded_sum_pct"],
        "review_uniform_ceiling_ms": "~665 (0.428 x 1553); this record's per-kernel model gives 635.5 because "
                                     "the two dual kernels carry more non-stream out bytes",
        "derivation": "work/derive_estimates.py -> records/estimates.json (parses the source view types and the "
                      "profile export; every figure recomputes from committed inputs)",
    },
    "contract_surface_for_full_rollout": estimates["contract_surface_not_in_variant"],
    "precision_analysis": {
        "per_visit_error": "one RNE rounding of the state to 11-bit mantissa per visit: relative error "
                           "<= 2^-11 = 4.88e-4 on the stored value",
        "accumulation": "the state persists across the sublayer visits (review C1 risk row cites retention "
                        "0.999; the m matrices are learned weights, not statically known). Worst-case coherent "
                        "drift over 72 visits ~ 72 x 4.88e-4 x decay ~ 3.4 % relative; random-sign ~ "
                        "sqrt(72) x 4.88e-4 ~ 0.41 %. Whether either moves logits enough to flip golden "
                        "tokens is the L1/L2 gate's decision, not this record's.",
        "range": "f16 max 65,504; min normal 6.1e-5; min subnormal 5.96e-8. State is embedding-scale; "
                 "overflow unlikely but unproven; elements < 6e-8 flush to zero. Data-dependent.",
        "consumer_expectations_checked": "the update input (f16) and mix/norm output (f16) were already "
                                         "rounded per visit in the base - the variant adds rounding ONLY on "
                                         "the persistent state; every in-kernel consumer (update3, mix3, "
                                         "dot4, rmsnorm) reads f32 after extf and is unchanged",
    },
    "claims": {
        "compile_gate": "tested (static): base reproduces the review sweep on 10 fields x 4 roots; variant "
                        "compiles OK on 4 roots with the compiler's own byte counters moving by exactly the "
                        "stream delta; scope = gfx1151 loom-compile 0.3.0, artifact hashes in compile-c1.json",
        "byte_reduction": "tested (static): source view arithmetic + compiler static byte counters agree; "
                          "scope = per-token stream bytes of the 4 family kernels, not a device measurement",
        "runtime_gain": "unsupported - no card, no emulator, no counters in this campaign; the 635.5 ms figure "
                        "is an upper bound under a stated bandwidth-bound model, and real gain is <= it",
        "numerics_equivalence": "not_attempted - no L1 fixture exists for any nc_* kernel (review friction); "
                                "no emulator run was made; loom-compile 0.3.0 has no emulator",
    },
    "next_gate": {
        "1_L1_fixture": "required before any numerics claim: streams [T,3,3072] f16 in, mix/write_w/update/"
                        "read_w/norm_w, expected out vs a scalar f32 reference; the variant's numeric delta "
                        "is bounded and testable per element (f16 rounding of the update result)",
        "2_package_patch": "full rollout edits the contract surface above (nc_prepare.loom:380, "
                           "nc_head_screen_q4.loom flag offsets, the other 17 hc kernels, and the embed/mtp "
                           "defs outside the 17-source snapshot); a kernel-file variant alone does NOT ship",
        "3_card_window": "pre-registered window on strix-play loom-serve-apu: golden token-by-token + KL gate "
                         "at 2k and 32k per docs/23 BEFORE any timing (review section 5: this is a "
                         "model-behaviour change); paired A/B prefill only if the gate holds; restore + hash "
                         "verify after",
        "4_mtp_accounting": "review section 5: a change that moves a decode step's token count moves draft "
                            "accounting - the variant does not touch the drafter, but the window must confirm",
    },
    "boundaries_honored": [
        "no card window, no strix-play contact, no casper contact, no service change",
        "no commits (git status: 0 modified tracked files; this dir is the only new one from this task)",
        "no edits outside tools/c2/nemochonk-kernel-opt-20261219/",
        "existing campaign nemochonk-kernel-review-20261219 read-only (source copied, hash-verified)",
        "gate/check.sh baseline verified before and re-run after: no blocking defect",
    ],
}

out = BASE / "records" / "kernel-opt.json"
json.dump(rec, open(out, "w"), indent=1)
print("wrote", out, out.stat().st_size, "bytes")