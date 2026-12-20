#!/usr/bin/env python3
"""gen_buckets.py — regenerate records/buckets.json for NemoChonk d7abdb56.

Inputs (all absolute, all committed):
  * tools/c2/nemochonk-profile-analysis-d7abdb56-20261220/records/analysis.json
  * tools/c2/nemochonk-profile-analysis-d7abdb56-20261220/records/dispatches-{short,2k,32k}.csv
  * tools/c2/nemochonk-profile-d7abdb56-20261220/result-{short,2k,32k}.json   (token cross-check)
  * bench/roofline-nemochonk.json

Output: records/buckets.json (schema nemochonk-buckets/2), deterministic bytes.

Every measured number is recomputed here from the raw dispatch CSVs; the roofline floors come
from bench/roofline-nemochonk.json; nothing is typed by hand. Token counts and prompt lengths
are read from the analysis / capture results and cross-checked against each other, so the
revision move 0f0e1e17 -> d7abdb56 cannot leave a stale pinned constant behind.

Rules carried over from the audited 0f0e1e17 bucket record
(tools/c2/nemochonk-0f0e1e17-bucket-20261219/gen_buckets.py, AUDIT-INVESTIGATOR.md B1-B6):
  B1  nc_linear_q8_0_t4_k1536 is the GDP attn_output GEMM -> attn (not ffn). The 8 DSA
      attn_output GEMMs inside nc_linear_*_t4_k32 are not separable and stay in ffn.
  B2  kv rows come from the roofline floors (2k: decode_tps_2k kv bucket; 32k: full-f16 KV
      prompt_tokens x 8,192 B / bw). Actual DSA sparse KV is much smaller, so the attn verdict
      at 32k context stays undecidable under full-KV vs sparse.
  B3  Budget divisor 0.9 per OPTIMIZATION-PLAYBOOK.md 2.2 (shared-weight buckets divide by
      tokens_per_step and 0.9; experts (active) divide by 0.9 only). Both 0.9 and 1.0 recorded.
  B4  32k is the primary decode capture; 2k is a lower-bound cross-check; the short capture is
      never published (its decode phase busy exceeds the client decode window: phase
      segmentation leak). The three roles are re-derived here, not inherited as prose.
  B5  MTP inference is a documented caveat, never a silent move out of experts (active); the
      per-capture estimate is recomputed from the new dispatch counts.
  B6  Prefill 32k MoE-pair and Q8_0 qkvg rates recomputed from the CSV totals with the pinned
      flop formulas; same-MMA caveat attached.
  R1  (this revision) trap 47b: the 0f0e1e17 table is valid for the 0f0e1e17 artifact only, so
      this file pins REVISION to d7abdb56 and fails closed if bench/roofline-nemochonk.json
      carries any other revision. The 0f0e1e17 record stays in its own directory as historical.
  R2  Promotion gate: d7abdb56 has no published rank until lean-kernel cell
      20261220-A10-SRM-SLOT-01 resolves, so this table is recorded but marked not promotable.

Decode-slice segmentation mirrors the analysis phase_split exactly (first nc_head_q4_build_lazy
after the last nc_packet_decode .. end of capture), and the kernel-family rules are the
analysis family() verbatim, plus the bucket rules below.

Usage:
  python3 gen_buckets.py            # regenerate records/buckets.json
  python3 gen_buckets.py --check    # regenerate in memory, require byte-identity with the
                                    # committed records/buckets.json (rc 0 = match)
Self-checks run on every invocation and fail closed (assert with a named error).
"""

import csv
import hashlib
import json
import os
import sys

BASE = "/home/user/projects/loom-optimized"
ANALYSIS = f"{BASE}/tools/c2/nemochonk-profile-analysis-d7abdb56-20261220/records/analysis.json"
PROFILE = f"{BASE}/tools/c2/nemochonk-profile-d7abdb56-20261220"
PROFILE_REL = "tools/c2/nemochonk-profile-d7abdb56-20261220"
CSV = {k: f"{BASE}/tools/c2/nemochonk-profile-analysis-d7abdb56-20261220/records/dispatches-{k}.csv"
       for k in ("short", "2k", "32k")}
ROOFLINE = f"{BASE}/bench/roofline-nemochonk.json"
OUT = f"{BASE}/tools/c2/nemochonk-d7abdb56-bucket-20261220/records/buckets.json"

# Pinned identity (the campaign pin; fail closed if the inputs disagree).
REVISION = "d7abdb56b95e6f542b46dfe6c354befefad24495"
HISTORICAL = "tools/c2/nemochonk-0f0e1e17-bucket-20261219/records/buckets.json"
RANK_CELL = "20261220-A10-SRM-SLOT-01"
KV_BYTES_PER_TOKEN = 8192               # roofline full-f16 KV model: 8 layers x 1,024 B
CTX_2K = 2000                           # decode_tps_2k context length (roofline metric)
TRUNK_MOE_LAYERS = 28                   # trunk MoE layers per verified token (model card)
PREFILL_CHUNK_TOKENS = 5632             # prefill_capacity of the d7abdb56 chat-1m preset
                                        # (upstream/gguf-loom-d7abdb56/model.json, README.md:122)

# Bucket rules (order matters; first match wins).
ATTN_MOVE = "nc_linear_q8_0_t4_k1536"   # B1: GDP attn_output GEMM -> attn
EXPERTS_ACTIVE = ("nc_moe_mxfp4_up_act_t6_b16", "nc_moe_mxfp4_dn_km_sk2_w16")
# B6: prefill 32k pair + qkvg (pinned formulas from PLAN-ARCHITECT-v2.md / task)
PF_PAIR = ("nc_moe_pf_up_tm128_t6", "nc_moe_pf_dn_tm128_f16ys")
QKVG = "nc_linear_q8_0_wmma_128x256_f16x_gdp_qkvg_f16_panelA_k64"
GDP_QKVG_LAYERS = 32                    # gdp layers (model card) — the qkvg GEMM launch count basis


def family(name):
    # analysis family(), verbatim (keep the two classifications aligned).
    if name.startswith("__command"):
        return "command"
    if name == "nc_prep_f32_bf16_kern":
        return "prep"
    if "mtp" in name:
        return "mtp"
    if name.startswith("nc_head_"):
        return "lm_head"
    if name.startswith("nc_dsa_"):
        return "dsa"
    if name.startswith("nc_gdp_") or "gdp_qkvg" in name:
        return "gdp"
    if (name.startswith("nc_moe_") or "shdn_latup" in name
            or name.startswith(("nc_t8d_", "nc_t8e_"))
            or "row_scale_f16_768" in name or "router_latdn" in name
            or "decode_combine_rmsnorm" in name):
        return "moe"
    if name.startswith(("nc_rmsnorm", "nc_layernorm", "nc_hc_")):
        return "norm_resid"
    if name.startswith("nc_linear_"):
        return "linear"
    if "embed" in name:
        return "embed"
    return "other"


def bucket_of(name):
    if "mtp" in name:
        return "mtp"
    if name in EXPERTS_ACTIVE:
        return "experts (active)"
    if name == ATTN_MOVE:
        return "attn"
    f = family(name)
    if f in ("gdp", "dsa"):
        return "recurrent state" if name.startswith("nc_gdp_conv_recur") else "attn"
    if f in ("moe", "linear"):
        return "ffn"
    if f in ("embed", "lm_head"):
        return "embed/head"
    return "other"


def load_rows(path):
    rows = list(csv.DictReader(open(path)))
    for r in rows:
        r["dur_ns"] = float(r["duration_ns"])
        r["start"] = float(r["start_ns"])
    rows.sort(key=lambda r: r["start"])
    return rows


def decode_slice(rows):
    # analysis phase_split(): first nc_head_q4_build_lazy after the last nc_packet_decode.
    pd = [i for i, r in enumerate(rows) if r["kernel"] == "nc_packet_decode"]
    hb = [i for i, r in enumerate(rows) if r["kernel"] == "nc_head_q4_build_lazy"]
    if not pd:
        raise SystemExit(f"FAIL_CLOSED: no nc_packet_decode among {len(rows)} rows")
    last = pd[-1]
    ds = next((h for h in hb if h > last), None)
    if ds is None:
        raise SystemExit("FAIL_CLOSED: no decode head_build after last packet_decode")
    return rows[ds:]


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def r4(x):
    return round(x + 0.0, 4)


def mtp_inference(rows, steps, kind):
    """B5 as a derivation, not prose: the trunk launches TRUNK_MOE_LAYERS x steps; every
    extra expert launch on top of that is inferred MTP draft-block traffic. Cost estimate =
    extra launches x that kernel's own measured mean duration (both expert kernels).
    Measured experts (active) totals are left unchanged (no silent move out of the bucket)."""
    n_mean = {}
    for name in EXPERTS_ACTIVE:
        d = [r["dur_ns"] for r in rows if r["kernel"] == name]
        if not d:
            raise SystemExit(f"FAIL_CLOSED: {kind} has no {name} dispatches")
        n_mean[name] = {"n": len(d), "mean_us": round(sum(d) / len(d) / 1e3, 1)}
    if steps <= 0:
        raise SystemExit(f"FAIL_CLOSED: {kind} has no observed decode steps")
    est_ms = 0.0
    per_step = {}
    for name in EXPERTS_ACTIVE:
        n = n_mean[name]["n"]
        extra = n - TRUNK_MOE_LAYERS * steps
        if extra < 0:
            raise SystemExit(f"FAIL_CLOSED: {kind} {name} n={n} < trunk {TRUNK_MOE_LAYERS}x{steps}")
        per_step[name] = round(n / steps, 2)
        est_ms += extra * n_mean[name]["mean_us"] / 1e3  # us -> ms
    return {
        "moved": False,
        "trunk_moe_layers": TRUNK_MOE_LAYERS,
        "observed_decode_steps": steps,
        "expert_launches_per_step": per_step,
        "expert_launches": {k: v for k, v in n_mean.items()},
        "estimated_extra_launches": {r["kernel"]: r["n"] - TRUNK_MOE_LAYERS * steps
                                     for r in [{"kernel": EXPERTS_ACTIVE[0], "n": n_mean[EXPERTS_ACTIVE[0]]["n"]},
                                               {"kernel": EXPERTS_ACTIVE[1], "n": n_mean[EXPERTS_ACTIVE[1]]["n"]}]},
        "estimated_ms_per_capture": round(est_ms, 1),
        "estimated_ms_per_step": round(est_ms / steps, 3),
        "detail": (f"{kind}: {per_step[EXPERTS_ACTIVE[0]]} {EXPERTS_ACTIVE[0]} and "
                   f"{per_step[EXPERTS_ACTIVE[1]]} {EXPERTS_ACTIVE[1]} launches per observed decode "
                   f"step vs {TRUNK_MOE_LAYERS} trunk MoE layers; the excess "
                   f"({n_mean[EXPERTS_ACTIVE[0]]['n'] - TRUNK_MOE_LAYERS * steps} + "
                   f"{n_mean[EXPERTS_ACTIVE[1]]['n'] - TRUNK_MOE_LAYERS * steps} launches, "
                   f"~{est_ms:.1f} ms) is inferred MTP draft-block traffic. Inferred, not traced; "
                   f"the measured experts (active) sum is left unchanged."),
    }


def build():
    analysis = json.load(open(ANALYSIS))
    roof = json.load(open(ROOFLINE))
    if roof.get("revision") != REVISION:
        raise SystemExit(f"FAIL_CLOSED: roofline revision {roof.get('revision')} != {REVISION}")
    if analysis.get("revision") != REVISION:
        raise SystemExit(f"FAIL_CLOSED: analysis revision {analysis.get('revision')} != {REVISION}")

    by_name = {m["metric"]: m for m in roof["metrics"]}
    f2k = {k: v["floor_ms"] for k, v in by_name["decode_tps_2k"]["buckets"].items()}
    fbase = {k: v["floor_ms"] for k, v in by_name["decode_tps"]["buckets"].items()}
    bw = roof["bw"]

    # token counts come from the capture results and must agree with the analysis
    toks = {}
    for key in ("short", "2k", "32k"):
        res = json.load(open(f"{PROFILE}/result-{key}.json"))
        got = res["usage"]["completion_tokens"]
        if analysis["captures"][key]["completion_tokens"] != got:
            raise SystemExit(f"FAIL_CLOSED: {key} analysis completion_tokens "
                             f"{analysis['captures'][key]['completion_tokens']} != result {got}")
        toks[key] = got
    prompt_32k = analysis["captures"]["32k"]["prompt_tokens"]
    if prompt_32k != json.load(open(f"{PROFILE}/result-32k.json"))["usage"]["prompt_tokens"]:
        raise SystemExit("FAIL_CLOSED: 32k prompt token mismatch between analysis and result")
    kv32_step = prompt_32k * KV_BYTES_PER_TOKEN / bw * 1e3  # ms/step

    caps = {}
    for key in ("32k", "2k"):
        cap = analysis["captures"][key]
        rows = load_rows(CSV[key])
        dec = decode_slice(rows)
        busy = sum(r["dur_ns"] for r in dec) / 1e6
        an_busy = cap["phases"]["decode"]["busy_ms"]
        if abs(busy - an_busy) > 0.01:
            raise SystemExit(f"FAIL_CLOSED: {key} decode busy {busy:.3f} != analysis {an_busy}")
        steps = cap["decode_steps"]["n_observed"]
        if steps <= 0:
            raise SystemExit(f"FAIL_CLOSED: {key} has no observed decode steps")
        tps = toks[key] / steps
        aggb = {}
        for r in dec:
            b = bucket_of(r["kernel"])
            aggb[b] = aggb.get(b, 0.0) + r["dur_ns"]
        tot = sum(aggb.values()) / 1e6
        if abs(tot - busy) > 1e-3:
            raise SystemExit(f"FAIL_CLOSED: {key} bucket sum {tot:.3f} != decode busy {busy:.3f}")

        shared_floors = {"2k": f2k, "32k": fbase}
        fl = shared_floors[key]
        out_b = {}
        for b in ("ffn", "attn", "experts (active)", "embed/head", "recurrent state",
                  "mtp", "other", "kv"):
            if b == "kv":
                floor_step = f2k.get("kv") if key == "2k" else kv32_step
                out_b[b] = {
                    "measured_ms_per_tok": None,
                    "total_ms": None,
                    "floor_ms_per_step": r4(floor_step),
                    "budget_ms_per_tok": r4(floor_step / tps / 0.9),
                    "over_ms_per_tok": None,
                    "budget_ms_per_tok_div1.0": r4(floor_step / tps),
                    "note": ("kv floor = full-f16 KV read (8 layers x 1024 B/token); actual DSA "
                             "sparse KV is much smaller, so the attn verdict at this context is "
                             "undecidable under full-KV vs sparse"),
                }
                continue
            if b not in aggb:
                raise SystemExit(f"FAIL_CLOSED: {key} bucket {b} has no decode records")
            meas = aggb[b] / 1e6 / toks[key]
            row = {
                "measured_ms_per_tok": r4(meas),
                "total_ms": round(aggb[b] / 1e6, 2),
                "floor_ms_per_step": r4(fl.get(b, 0.0)),
            }
            if b in fl:
                if b == "experts (active)":
                    b09, b10 = fl[b] / 0.9, fl[b]          # per verified token, not per step
                else:
                    b09, b10 = fl[b] / tps / 0.9, fl[b] / tps
                row.update({
                    "budget_ms_per_tok": r4(b09),
                    "over_ms_per_tok": r4(meas - b09),
                    "budget_ms_per_tok_div1.0": r4(b10),
                    "over_ms_per_tok_div1.0": r4(meas - b10),
                })
            else:
                row.update({"budget_ms_per_tok": None, "over_ms_per_tok": None,
                            "budget_ms_per_tok_div1.0": None,
                            "note": "no roofline floor (draft cost, no budget)"})
            out_b[b] = row

        over = {b: v["over_ms_per_tok"] for b, v in out_b.items()
                if v["over_ms_per_tok"] is not None}
        top = max(over, key=over.get)
        role = "primary" if key == "32k" else "lower_bound_cross_check"
        client_dec = cap["client"]["decode_s"] * 1e3
        leak_ms = busy - client_dec
        if key == "32k":
            note = ("primary decode capture (lowest record drop of the two published shapes; "
                    f"decode-phase coverage of the client window {100 * busy / client_dec:.1f} %)")
        else:
            note = (f"lower-bound cross-check only (record drop "
                    f"{cap['dropped_fraction_pct']} %; steps not called internally complete)")
        caps[key] = {
            "role": role,
            "tokens": toks[key],
            "steps": steps,
            "tokens_per_step": round(tps, 3),
            "decode_busy_ms": round(busy, 2),
            "client_decode_ms": round(client_dec, 2),
            "coverage_of_client_window": r4(busy / client_dec),
            "decode_minus_client_ms": r4(leak_ms),
            "record_drop_fraction": r4(cap["dropped_fraction_pct"] / 100),
            "decode_ms_per_tok": r4(busy / toks[key]),
            "buckets": out_b,
            "top_over_budget_bucket": top,
            "top_over_budget_ms_per_tok": over[top],
            "mtp_inference": mtp_inference(rows, steps, key),
            "note": note,
        }
    for key, extra in (("32k", "32k"), ("2k", "2k")):
        assert caps[key]["tokens"] == toks[extra]

    # short capture: never published (B4), reason recomputed from this capture
    short = analysis["captures"]["short"]
    short_busy = short["phases"]["decode"]["busy_ms"]
    short_client = short["client"]["decode_s"] * 1e3
    if short_busy <= short_client:
        raise SystemExit("FAIL_CLOSED: short decode busy no longer exceeds the client decode "
                         "window; the never-publish rule needs re-review")
    short_rows = load_rows(CSV["short"])

    # prefill 32k section (B6), formulas parameterised on this capture's prompt token count
    rows32 = load_rows(CSV["32k"])
    dec32 = decode_slice(rows32)
    dec_start32 = dec32[0]["start"]
    pair_n = sum(1 for r in rows32 if r["kernel"] in PF_PAIR)
    pair_dec_n = sum(1 for r in rows32 if r["kernel"] in PF_PAIR and r["start"] >= dec_start32)
    if pair_dec_n:
        raise SystemExit(f"FAIL_CLOSED: pf pair has {pair_dec_n} decode dispatches")
    pair_ms = sum(r["dur_ns"] for r in rows32 if r["kernel"] in PF_PAIR) / 1e6
    qk_ms = sum(r["dur_ns"] for r in rows32 if r["kernel"] == QKVG) / 1e6
    qk_n = sum(1 for r in rows32 if r["kernel"] == QKVG)
    # Each prefill chunk launches one qkvg GEMM per gdp layer and one MoE pair per MoE layer,
    # so both counts must imply the same number of chunks (and that many full 5,632-token
    # chunks plus one partial must cover the prompt).
    if pair_n % (2 * TRUNK_MOE_LAYERS):
        raise SystemExit(f"FAIL_CLOSED: pf pair n={pair_n} is not a whole number of chunks "
                         f"of {TRUNK_MOE_LAYERS} MoE layers")
    chunks_from_pair = pair_n // (2 * TRUNK_MOE_LAYERS)
    if qk_n != GDP_QKVG_LAYERS * chunks_from_pair:
        raise SystemExit(f"FAIL_CLOSED: qkvg n={qk_n} != {GDP_QKVG_LAYERS} gdp layers x "
                         f"{chunks_from_pair} chunks implied by the MoE pair count")
    if not ((chunks_from_pair - 1) * PREFILL_CHUNK_TOKENS < prompt_32k <= chunks_from_pair * PREFILL_CHUNK_TOKENS):
        raise SystemExit(f"FAIL_CLOSED: {chunks_from_pair} chunks x {PREFILL_CHUNK_TOKENS} "
                         f"cannot cover a {prompt_32k}-token prompt "
                         f"(want {(chunks_from_pair - 1) * PREFILL_CHUNK_TOKENS} < p <= "
                         f"{chunks_from_pair * PREFILL_CHUNK_TOKENS})")
    prefill_busy = analysis["captures"]["32k"]["phases"]["prefill"]["busy_ms"]
    pair_flops = prompt_32k * TRUNK_MOE_LAYERS * 10 * 2 * (768 * 4096) * 2
    qkvg_flops = GDP_QKVG_LAYERS * 2 * prompt_32k * 18432 * 3072

    out = {
        "schema": "nemochonk-buckets/2",
        "revision": REVISION,
        "generated_by": "gen_buckets.py (this file; regenerate: python3 gen_buckets.py)",
        "roofline": "bench/roofline-nemochonk.json",
        "profile_analysis": "tools/c2/nemochonk-profile-analysis-d7abdb56-20261220/records/analysis.json",
        "profile_capture": PROFILE_REL,
        "dispatch_csvs": {k: f"tools/c2/nemochonk-profile-analysis-d7abdb56-20261220/records/dispatches-{k}.csv"
                          for k in ("short", "2k", "32k")},
        "input_hashes": {
            "roofline-nemochonk.json": sha256(ROOFLINE),
            "analysis.json": sha256(ANALYSIS),
            "dispatches-short.csv": sha256(CSV["short"]),
            "dispatches-2k.csv": sha256(CSV["2k"]),
            "dispatches-32k.csv": sha256(CSV["32k"]),
            "result-short.json": sha256(f"{PROFILE}/result-short.json"),
            "result-2k.json": sha256(f"{PROFILE}/result-2k.json"),
            "result-32k.json": sha256(f"{PROFILE}/result-32k.json"),
        },
        "measured_on": {
            "host": "strix-play (gfx1151, Radeon 8060S iGPU, 124.5 GiB unified)",
            "package": "/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-d7abdb56",
            "package_model_json_sha256": analysis["package_model_json_sha256"],
            "served_with": analysis["served_with"],
            "window": "2026-12-20T03:12:53Z-03:14:12Z leased window (owner bundle-a-profile-d7abdb56)",
        },
        "historical": HISTORICAL,
        "promotion": {
            "status": "recorded, not promotable",
            "blocker": (f"lean-kernel rank cell {RANK_CELL} (SRM-SLOT-01) unresolved: d7abdb56 has "
                        "no published rank, so this table cannot replace the 0f0e1e17 published "
                        "table until that cell closes"),
            "checklist": [
                "A3 profile on d7abdb56 (this record) — done 2026-12-20",
                f"rank cell {RANK_CELL} closes and publishes a d7abdb56 rank — open",
                "A4/A5 consume the d7abdb56 table instead of the 0f0e1e17 table — blocked on the above",
            ],
        },
        "divisor": 0.9,
        "budget_rule": ("OPTIMIZATION-PLAYBOOK.md 2.2: shared-weight buckets "
                        "budget_ms_per_tok = floor_ms_per_step / tokens_per_step / 0.9; "
                        "experts (active) budget_ms_per_tok = floor_ms_per_step / 0.9 "
                        "(per verified token; not divided by tokens/step); "
                        "both divisor 0.9 (primary) and 1.0 (reference) recorded"),
        "bucket_rules": {
            "mtp": "name contains mtp",
            "experts (active)": "nc_moe_mxfp4_up_act_t6_b16, nc_moe_mxfp4_dn_km_sk2_w16",
            "attn": (f"{ATTN_MOVE} (GDP attn_output GEMM, nc_verify.loom:1816,1864,1871,548-556) "
                     "plus gdp/dsa family except nc_gdp_conv_recur*"),
            "recurrent state": "nc_gdp_conv_recur* (serial state read/write)",
            "ffn": "remaining moe/linear family (incl. dense FFN, latent projections, router, "
                   "t8e/t8d, decode combine)",
            "embed/head": "embed/lm_head family",
            "other": "everything else (command, prep, norm/resid, orchestration)",
        },
        "attn_note": (f"{ATTN_MOVE} is the GDP attn_output GEMM (32/step) moved from ffn to attn "
                      "(AUDIT-INVESTIGATOR B1). The 8 DSA attn_output GEMMs inside "
                      "nc_linear_*_t4_k32 are NOT separable from dense ffn and remain in ffn."),
        "captures": caps,
        "short": {
            "never_published": True,
            "decode_busy_ms": round(short_busy, 2),
            "client_decode_ms": round(short_client, 2),
            "reason": (f"decode busy {short_busy:.2f} ms > client decode window {short_client:.2f} ms "
                       "= phase segmentation leak (device decode region includes prefill tail); "
                       "short never appears in a published bucket table"),
            "mtp_inference": mtp_inference(short_rows, short["decode_steps"]["n_observed"], "short"),
        },
        "prefill_32k": {
            "busy_ms": round(prefill_busy, 3),
            "prompt_tokens": prompt_32k,
            "us_per_token": round(prefill_busy / prompt_32k * 1e3, 1),
            "moe_pf_pair": {
                "kernels": list(PF_PAIR),
                "n": pair_n,
                "total_ms": round(pair_ms, 3),
                "share_of_prefill_busy": r4(pair_ms / prefill_busy),
                "flops": pair_flops,
                "flops_formula": (f"{prompt_32k:,} tokens * {TRUNK_MOE_LAYERS} MoE layers * 10 active "
                                  "experts * 2 * (768*4096) * 2 (up+dn)"),
                "tflops_per_s": r4(pair_flops / (pair_ms / 1e3) / 1e12),
            },
            "qkvg_q8_0": {
                "kernel": QKVG,
                "n": qk_n,
                "total_ms": round(qk_ms, 3),
                "share_of_prefill_busy": r4(qk_ms / prefill_busy),
                "flops": qkvg_flops,
                "flops_formula": f"{GDP_QKVG_LAYERS} gdp layers * 2 * {prompt_32k:,} tokens * 18,432 * 3,072",
                "tflops_per_s": r4(qkvg_flops / (qk_ms / 1e3) / 1e12),
                "caveat": ("same-MMA caveat: compare MXFP4 vs Q8_0 rates only with the same v_wmma "
                           "mnemonic; the Q8_0 qkvg rate is the Q8_0 reference, not a mixed-family mean"),
            },
        },
    }
    return out


def canon(obj):
    return json.dumps(obj, indent=1, sort_keys=True) + "\n"


def main():
    out = build()
    text = canon(out)
    if "--check" in sys.argv:
        try:
            committed = open(OUT).read()
        except FileNotFoundError:
            print(f"gen_buckets --check: MISSING {OUT}", file=sys.stderr)
            return 1
        if committed == text:
            print(f"gen_buckets --check: OK ({OUT} byte-identical to regenerated)")
            return 0
        print(f"gen_buckets --check: MISMATCH: {OUT} differs from regenerated output",
              file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write(text)
    top2 = out["captures"]["2k"]
    top32 = out["captures"]["32k"]
    print(f"wrote {OUT}")
    print(f"  revision      {out['revision']}")
    print(f"  2k  decode {top2['decode_ms_per_tok']:.4f} ms/tok, top over-budget: "
          f"{top2['top_over_budget_bucket']} {top2['top_over_budget_ms_per_tok']:+.4f} ms/tok (divisor 0.9)")
    print(f"  32k decode {top32['decode_ms_per_tok']:.4f} ms/tok, top over-budget: "
          f"{top32['top_over_budget_bucket']} {top32['top_over_budget_ms_per_tok']:+.4f} ms/tok (divisor 0.9)")
    print(f"  32k prefill {out['prefill_32k']['us_per_token']} us/token "
          f"({out['prefill_32k']['moe_pf_pair']['tflops_per_s']} TF/s MoE pair, "
          f"{out['prefill_32k']['qkvg_q8_0']['tflops_per_s']} TF/s Q8_0 qkvg)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
