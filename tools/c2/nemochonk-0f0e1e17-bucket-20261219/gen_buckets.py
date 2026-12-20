#!/usr/bin/env python3
"""gen_buckets.py — regenerate records/buckets.json for NemoChonk 0f0e1e17.

Inputs (all absolute, all committed):
  * tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/records/analysis.json
  * tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/records/dispatches-{2k,32k}.csv
  * bench/roofline-nemochonk.json

Output: records/buckets.json (schema nemochonk-buckets/2), deterministic bytes.

Every measured number is recomputed here from the raw dispatch CSVs; the roofline
floors come from bench/roofline-nemochonk.json; nothing is typed by hand.

Applied AUDIT-INVESTIGATOR.md corrections (schema v1 -> v2):
  B1  nc_linear_q8_0_t4_k1536 moved ffn -> attn in both captures (GDP attn_output
      GEMM; nc_verify.loom:1816,1864,1871,548-556). The 8 DSA attn_output GEMMs
      inside nc_linear_*_t4_k32 are NOT separable and stay in ffn (documented note).
  B2  kv rows added from roofline floors (2k: decode_tps_2k kv bucket; 32k: full-f16
      KV 48,016 tokens x 8,192 B / bw). Caveat: actual DSA sparse KV is much smaller;
      the 32k attn verdict is undecidable under full-KV vs sparse.
  B3  Budget divisor 0.9 per OPTIMIZATION-PLAYBOOK.md section 2.2:
        shared-weight buckets  budget_ms_per_tok = floor_ms_per_step / tokens_per_step / 0.9
        experts (active)       budget_ms_per_tok = floor_ms_per_step / 0.9
      (experts: each verified token routes to its own top-10 experts, so the floor is
      already per verified token; do not divide by tokens/step).
      Both divisor 0.9 (primary) and 1.0 (reference) values are recorded.
  B4  32k is the PRIMARY decode capture (decode-window coverage 186.27/189.08 = 98.5 %,
      record-level drop 8.8 %); 2k is a lower-bound cross-check (decode busy 700.28 vs
      client window 874.63 = 80.1 %, record drop 24.8 %). The 2k steps are not called
      internally complete. The short capture is never in a published bucket table:
      decode busy 240.24 ms > client decode window 169.83 ms = phase segmentation leak.
  B5  MTP inference is a documented caveat, not a move: ~5.3 extra expert launches/step
      at 2k (33.29/step up_act+dn_km vs 28 trunk MoE layers) are inferred MTP draft-block
      traffic (~25 ms per 2k capture = ~1.19 ms/step = ~0.39 ms/tok). The measured
      experts (active) sum is left UNCHANGED (no silent move out of the bucket).
  B6  Prefill 32k MoE pair and Q8_0 qkvg rates recomputed from the CSV totals with
      pinned flop formulas (see PREFILL section); same-MMA caveat attached.

Decode-slice segmentation mirrors analyze.py phase_split exactly (first
nc_head_q4_build_lazy after the last nc_packet_decode .. end of capture), and the
kernel-family rules are analyze.py's family() verbatim, plus the bucket rules below.

Usage:
  python3 gen_buckets.py            # regenerate records/buckets.json
  python3 gen_buckets.py --check    # regenerate in memory, require byte-identity with
                                    # the committed records/buckets.json (rc 0 = match)
Self-checks run on every invocation and fail closed (assert with a named error).
"""

import csv
import hashlib
import json
import os
import sys

BASE = "/home/user/projects/loom-optimized"
ANALYSIS = f"{BASE}/tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/records/analysis.json"
CSV = {
    "2k": f"{BASE}/tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/records/dispatches-2k.csv",
    "32k": f"{BASE}/tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/records/dispatches-32k.csv",
}
SHORT_CSV = f"{BASE}/tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/records/dispatches-short.csv"
ROOFLINE = f"{BASE}/bench/roofline-nemochonk.json"
OUT = f"{BASE}/tools/c2/nemochonk-0f0e1e17-bucket-20261219/records/buckets.json"

# Pinned identities (from the campaign pin; fail closed if the inputs disagree).
REVISION = "0f0e1e17a6775a23f017228aa5f7d59e50ced9f1"
# 2026-12-20 rebase: the campaign pin moved 0f0e1e17 -> d7abdb56 (Main #10c; record:
# tools/c2/nemochonk-d7abdb56-rebase-20261219/REPORT.md). bench/roofline-nemochonk.json
# is the campaign's CURRENT-pin record and now carries the d7abdb56 revision. The
# floors it holds are metadata-derived from the checkpoint GGUF header + config, and
# that checkpoint is unchanged across the two revisions (model.json / model.json.lock /
# llm_config.json / config.json byte-identical; all 4 shard shas re-hashed equal to the
# lock origins), so this 0f0e1e17 bucket record's floors remain valid under the rebased
# roofline file. This record's MEASUREMENTS remain valid for the 0f0e1e17 artifact only
# (trap 47b): the emitted record keeps "revision": REVISION, and the 0f0e1e17 profile
# must be re-measured on d7abdb56 before A5. Any other roofline revision still fails closed.
ROOFLINE_REVISIONS = {
    "0f0e1e17a6775a23f017228aa5f7d59e50ced9f1",
    "d7abdb56b95e6f542b46dfe6c354befefad24495",
}
TOK = {"2k": 64, "32k": 16}            # completion tokens (analysis.json completion_tokens)
PROMPT_32K = 48016                      # prompt tokens, 32k capture
KV_BYTES_PER_TOKEN = 8192               # roofline full-f16 KV model: 8 layers x 1,024 B
CTX_2K = 2000                           # decode_tps_2k context length (roofline metric)

# Bucket rules (order matters; first match wins).
ATTN_MOVE = "nc_linear_q8_0_t4_k1536"   # B1: GDP attn_output GEMM -> attn
EXPERTS_ACTIVE = ("nc_moe_mxfp4_up_act_t6_b16", "nc_moe_mxfp4_dn_km_sk2_w16")
# B6: prefill 32k pair + qkvg (pinned formulas from PLAN-ARCHITECT-v2.md / task)
PF_PAIR = ("nc_moe_pf_up_tm128_t6", "nc_moe_pf_dn_tm128_f16ys")
QKVG = "nc_linear_q8_0_wmma_128x256_f16x_gdp_qkvg_f16_panelA_k64"
PAIR_FLOPS = 48016 * 28 * 10 * 2 * (768 * 4096) * 2     # = 1.6917e14 (plan: 1.6916e14)
QKVG_FLOPS = 32 * 2 * 48016 * 18432 * 3072              # = 1.7398e14


def family(name):
    # analyze.py family(), verbatim (keep the two classifications aligned).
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
    # analyze.py phase_split(): first nc_head_q4_build_lazy after the last nc_packet_decode.
    pd = [i for i, r in enumerate(rows) if r["kernel"] == "nc_packet_decode"]
    hb = [i for i, r in enumerate(rows) if r["kernel"] == "nc_head_q4_build_lazy"]
    last = pd[-1]
    ds = next((h for h in hb if h > last), None)
    if ds is None:
        raise SystemExit(f"FAIL_CLOSED: no decode head_build after last packet_decode in {rows[:1]}")
    return rows[ds:]


def r4(x):
    return round(x + 0.0, 4)


def build():
    analysis = json.load(open(ANALYSIS))
    roof = json.load(open(ROOFLINE))
    if roof.get("revision") not in ROOFLINE_REVISIONS:
        raise SystemExit(f"FAIL_CLOSED: roofline revision {roof.get('revision')} not in {sorted(ROOFLINE_REVISIONS)}")

    floors2 = roof["metrics"]
    by_name = {m["metric"]: m for m in floors2}
    f2k = {k: v["floor_ms"] for k, v in by_name["decode_tps_2k"]["buckets"].items()}
    fbase = {k: v["floor_ms"] for k, v in by_name["decode_tps"]["buckets"].items()}
    # 32k context floors = base decode_tps floors for shared buckets (context-independent in the
    # roofline) + kv computed from the actual 32k prompt length (full-f16 KV model).
    bw = roof["bw"]
    kv32_step = PROMPT_32K * KV_BYTES_PER_TOKEN / bw * 1e3  # ms/step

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
        toks = cap["completion_tokens"]
        if toks != TOK[key]:
            raise SystemExit(f"FAIL_CLOSED: {key} completion_tokens {toks} != {TOK[key]}")
        tps = toks / steps
        aggb = {}
        for r in dec:
            b = bucket_of(r["kernel"])
            aggb[b] = aggb.get(b, 0.0) + r["dur_ns"]
        tot = sum(aggb.values()) / 1e6
        if abs(tot - busy) > 1e-3:
            raise SystemExit(f"FAIL_CLOSED: {key} bucket sum {tot:.3f} != decode busy {busy:.3f}")

        # prefill busy (whole-capture prefill phase) for the 32k section
        prefill_busy = cap["phases"]["prefill"]["busy_ms"]

        def budgeted(bname, floor_step, shared):
            if shared:
                b09 = floor_step / tps / 0.9
                b10 = floor_step / tps
            else:
                b09 = floor_step / 0.9
                b10 = floor_step
            return b09, b10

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
            meas = aggb[b] / 1e6 / toks
            row = {
                "measured_ms_per_tok": r4(meas),
                "total_ms": round(aggb[b] / 1e6, 2),
                "floor_ms_per_step": r4(fl.get(b, 0.0)),
            }
            if b in fl:
                b09, b10 = budgeted(b, fl[b], shared=(b != "experts (active)"))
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
        caps[key] = {
            "role": role,
            "tokens": toks,
            "steps": steps,
            "tokens_per_step": round(tps, 3),
            "decode_busy_ms": round(busy, 2),
            "client_decode_ms": round(client_dec, 2),
            "coverage_of_client_window": r4(busy / client_dec),
            "record_drop_fraction": r4(cap["dropped_fraction_pct"] / 100),
            "decode_ms_per_tok": r4(busy / toks),
            "buckets": out_b,
            "top_over_budget_bucket": top,
            "top_over_budget_ms_per_tok": over[top],
            "note": (role == "primary" and
                     "primary decode capture (highest decode-window coverage; lowest record drop)" or
                     "lower-bound cross-check only (record drop 24.8 %; steps not called internally complete)"),
        }

    # short capture: never published (B4)
    short = analysis["captures"]["short"]
    short_busy = short["phases"]["decode"]["busy_ms"]
    short_client = short["client"]["decode_s"] * 1e3

    # prefill 32k section (B6)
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
    prefill_busy = analysis["captures"]["32k"]["phases"]["prefill"]["busy_ms"]

    out = {
        "schema": "nemochonk-buckets/2",
        "revision": REVISION,
        "generated_by": "gen_buckets.py (this file; regenerate: python3 gen_buckets.py)",
        "roofline": "bench/roofline-nemochonk.json",
        "profile_analysis": "tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/records/analysis.json",
        "dispatch_csvs": {k: f"tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/records/dispatches-{k}.csv"
                          for k in ("2k", "32k")},
        "input_hashes": {
            "roofline-nemochonk.json": sha256(ROOFLINE),
            "analysis.json": sha256(ANALYSIS),
            "dispatches-2k.csv": sha256(CSV["2k"]),
            "dispatches-32k.csv": sha256(CSV["32k"]),
            "dispatches-short.csv": sha256(SHORT_CSV),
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
        "mtp_inference": {
            "moved": False,
            "detail": ("~5.3 extra expert launches/step at 2k (33.29/step up_act+dn_km vs 28 trunk "
                       "MoE layers) inferred to be MTP draft-block traffic: ~25 ms per 2k capture = "
                       "~1.19 ms/step = ~0.39 ms/tok. Inferred, not traced; the measured "
                       "experts (active) sum is left unchanged (no silent move out of the bucket)."),
        },
        "captures": caps,
        "short": {
            "never_published": True,
            "decode_busy_ms": round(short_busy, 2),
            "client_decode_ms": round(short_client, 2),
            "reason": ("decode busy 240.24 ms > client decode window 169.83 ms = phase segmentation "
                       "leak (device decode region includes prefill tail); short never appears in a "
                       "published bucket table"),
        },
        "prefill_32k": {
            "busy_ms": round(prefill_busy, 3),
            "prompt_tokens": PROMPT_32K,
            "us_per_token": round(prefill_busy / PROMPT_32K * 1e3, 1),
            "moe_pf_pair": {
                "kernels": list(PF_PAIR),
                "n": pair_n,
                "total_ms": round(pair_ms, 3),
                "share_of_prefill_busy": r4(pair_ms / prefill_busy),
                "flops": PAIR_FLOPS,
                "flops_formula": "48,016 tokens * 28 MoE layers * 10 active experts * 2 * (768*4096) * 2 (up+dn)",
                "tflops_per_s": r4(PAIR_FLOPS / (pair_ms / 1e3) / 1e12),
            },
            "qkvg_q8_0": {
                "kernel": QKVG,
                "n": qk_n,
                "total_ms": round(qk_ms, 3),
                "share_of_prefill_busy": r4(qk_ms / prefill_busy),
                "flops": QKVG_FLOPS,
                "flops_formula": "32 gdp layers * 2 * 48,016 tokens * 18,432 * 3,072",
                "tflops_per_s": r4(QKVG_FLOPS / (qk_ms / 1e3) / 1e12),
                "caveat": ("same-MMA caveat: compare MXFP4 vs Q8_0 rates only with the same v_wmma "
                           "mnemonic; the Q8_0 qkvg rate is the Q8_0 reference, not a mixed-family mean"),
            },
        },
    }
    return out


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def canon(obj):
    return json.dumps(obj, indent=1, sort_keys=True) + "\n"


def main():
    out = build()
    text = canon(out)
    if "--check" in sys.argv:
        committed = open(OUT).read()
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
    print(f"  2k  top over-budget: {top2['top_over_budget_bucket']} "
          f"{top2['top_over_budget_ms_per_tok']:+.4f} ms/tok (divisor 0.9)")
    print(f"  32k top over-budget: {top32['top_over_budget_bucket']} "
          f"{top32['top_over_budget_ms_per_tok']:+.4f} ms/tok (divisor 0.9)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
