#!/usr/bin/env python3
"""Re-derive every number this package's REPORT.md prints, from the artifacts it cites.

Run: python3 tools/c2/nemochonk-lowhanging-20261219/verify.py
Exit 0 only if every check passes. No network, no card, read-only.

Two kinds of check:
  * arithmetic  - recompute the reported value from a committed record field
  * provenance  - assert the literal string the report quotes exists in the cited artifact
"""

import hashlib
import json
import os
import re
import sys

ROOT = "/home/user/projects/loom-optimized"
C2 = os.path.join(ROOT, "tools/c2")
SESS = os.path.join(C2, "nemochonk-agent-slow-20261219/records/session-analysis.json")
WIN = os.path.join(C2, "nemochonk-prefix-window-20261219/results-20261219")
ANALYSIS_TXT = os.path.join(WIN, "analysis.txt")
ANALYSIS_JSON = os.path.join(WIN, "analysis.json")
RATES = os.path.join(C2, "nemochonk-kernel-review-20261219/records/derived-rates.json")
PROF = os.path.join(C2, "nemochonk-profile-analysis-20261219/REPORT.md")
PROF32 = os.path.join(C2, "nemochonk-profile-20261219/result-32k.json")
KREV = os.path.join(C2, "nemochonk-kernel-review-20261219/REPORT.md")
MODELS = "/home/austinsr/.pi/agent/models.json"
SETTINGS = "/home/austinsr/.pi/agent/settings.json"
DECK = os.path.join(C2, "nemochonk-lowhanging-20261219/decks/nemochonk-p64-d7.json")
KIT_DECK = os.path.join(C2, "nemochonk-prefix-test-20261219/decks/nemochonk-p64-d7.json")
CARD = os.path.join(C2, "nemochonk-prefix-test-20261219/ref/card-preset-20261219.json")

fails = []
checks = 0


def check(label, got, want, tol=0.0):
    global checks
    checks += 1
    ok = (abs(got - want) <= tol) if isinstance(want, (int, float)) and isinstance(got, (int, float)) \
        else got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}: got {got!r} want {want!r}"
          + (f" (tol {tol})" if tol else ""))
    if not ok:
        fails.append(label)


def text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def contains(label, path, needle):
    global checks
    checks += 1
    ok = needle in text(path)
    print(f"{'ok  ' if ok else 'FAIL'} {label}: {'found' if ok else 'MISSING'} {needle!r} in "
          f"{os.path.basename(path)}")
    if not ok:
        fails.append(label)


def absent(label, path, needle):
    global checks
    checks += 1
    ok = needle not in text(path)
    print(f"{'ok  ' if ok else 'FAIL'} {label}: {'absent' if ok else 'PRESENT'} {needle!r} in "
          f"{os.path.basename(path)}")
    if not ok:
        fails.append(label)


# ---------------------------------------------------------------- deck identity
dh = hashlib.sha256(open(DECK, "rb").read()).hexdigest()
check("deck sha256", dh,
      "52e6546117117374b6fa1eb98c16696bbdb0ec6f8813f7a9f73dc57d594dea82")
check("deck byte-identical to kit deck", open(DECK, "rb").read() == open(KIT_DECK, "rb").read(), True)
check("deck sha equals the measured arm's recorded sha",
      json.load(open(os.path.join(WIN, "run-nemochonk-p64-d7/meta.json")))["deck_sha256"], dh)
deck = json.load(open(DECK))["definition"]
check("deck prefix_cache_capacity", deck["prefix_cache_capacity"], 64)
check("deck draft_depth", deck["draft_depth"], 7)
card_ex = json.load(open(CARD))["preset_chat_1m"]["execution"]
drift = {k: (card_ex.get(k), v) for k, v in deck.items()
         if k not in ("kind", "options", "max_sessions", "admission_overtakes") and card_ex.get(k) != v}
check("deck fields vs card chat-1m (only prefix_cache_capacity)", sorted(drift), ["prefix_cache_capacity"])
check("card prefix_cache_capacity", card_ex["prefix_cache_capacity"], 16)

# ---------------------------------------------------------------- session fit
s = json.load(open(SESS))
f = s["fit_no_intercept"]
tot = s["totals"]
pl = s["cache_plateau"]
pp = s["post_plateau_attribution"]
ub = s["cache_simulation_unbounded"]
check("wall_s", s["wall_s"], 4069.0)
check("sum_model_duration_s", round(s["sum_model_duration_s"], 2), 4060.45, 0.01)
check("wall minus model (s)", round(s["wall_minus_model_s"], 1), 8.5, 0.05)
check("tool_wall_s", round(s["tool_wall_s"], 1), 7.3, 0.05)
check("wall-model share of wall (%)", round(100 * s["wall_minus_model_s"] / s["wall_s"], 2), 0.21, 0.005)
check("prefill tok/s", round(f["implied_prefill_tok_s"], 1), 1910, 0.5)
check("decode tok/s", round(f["implied_decode_tok_s"], 1), 43.6, 0.05)
check("prefill seconds", round(f["sum_prefill_s"], 1), 1984, 0.5)
check("prefill share (%)", round(100 * f["sum_prefill_s"] / s["sum_model_duration_s"], 1), 48.9, 0.05)
check("decode seconds", round(f["sum_decode_s"], 1), 2107, 0.5)
check("decode share (%)", round(100 * f["sum_decode_s"] / s["sum_model_duration_s"], 1), 51.9, 0.05)
check("fit r2", round(f["r2"], 4), 0.9927, 0.00005)
check("residual rms s", round(f["residual_rms_s"], 1), 5.7, 0.05)
check("1 output tok in input tok of wall",
      round(f["b_s_per_token"] / f["a_s_per_token"], 1), 43.8, 0.05)
check("plateau tokens", pl["value_tokens"], 151552)
check("plateau multiple of 4096", pl["multiple_of_4096"], 37)
check("plateau first turn", pl["first_turn_at_plateau"], 13)
check("plateau turns", pl["turns_at_plateau"], 52)
check("max prompt tokens", max(t["prompt_total"] for t in s["turns"]), 269138)
check("post-plateau uncached", pp["uncached_input_tokens"], 3608479)
check("post-plateau new tokens", pp["new_tokens_contributed"], 117072)
check("re-prefilled tokens", pp["reprefilled_tokens"], 3491407)
check("re-prefill seconds", round(pp["estimated_prefill_s_on_reprefill"], 1), 1828, 0.5)
check("re-prefill share of model time (%)", round(100 * pp["share_of_model_duration_estimated"], 1), 45.0, 0.05)
check("unbounded prefill tokens", ub["prefill_tokens_predicted"], 402234)
check("unbounded saving (s)",
      round((tot["uncached_input_tokens"] - ub["prefill_tokens_predicted"]) / f["implied_prefill_tok_s"], 1),
      1774, 0.5)
saved_s = (tot["uncached_input_tokens"] - ub["prefill_tokens_predicted"]) / f["implied_prefill_tok_s"]
check("unbounded saving (% of model time)", round(100 * saved_s / s["sum_model_duration_s"], 1), 43.7, 0.05)
check("unbounded saving (% of wall)", round(100 * saved_s / s["wall_s"], 1), 43.6, 0.05)
check("output tokens", tot["output_tokens"], 91896)
check("output seconds", round(tot["output_tokens"] * f["b_s_per_token"], 1), 2107, 0.5)
check("ms per output token", round(1000 * f["b_s_per_token"], 3), 22.929, 0.0005)
check("thinking chars", tot["thinking_chars"], 219710)
check("text chars", tot["text_chars"], 5581)
check("chars per token", round(tot["output_chars_per_token_ratio"], 2), 2.45, 0.005)
check("session thinking level", s["thinking_level"], "xhigh")
check("capacity-11 replay exact turns", s["cache_simulation_capacity_11"]["turns_predicted_exactly"], 64)
check("capacity-16 replay exact turns", s["cache_simulation_capacity_16"]["turns_predicted_exactly"], 16)
check("capacity-16 first mismatch turn", s["cache_simulation_capacity_16"]["first_mismatch_turn"], 17)
check("capacity-16 plateau_predicted field", s["cache_simulation_capacity_16"]["plateau_predicted"], 196608)
c16 = {r["turn"]: r for r in s["cache_simulation_capacity_16"]["per_turn"]}
check("capacity-16 turn-17 predicted served", c16[17]["predicted_served"], 159744)
check("capacity-16 turn-17 observed served", c16[17]["observed_cache_read"], 151552)

# ---------------------------------------------------------------- window arms
a = json.load(open(ANALYSIS_JSON))


def arm(name):
    for d in a["decks"]:
        if d["deck"] == name:
            return d
    raise KeyError(name)


def tel(name):
    return arm(name)["prefix"]["telemetry"]["prefix_cache"]


for name, cap, eps in (("nemochonk-p16-d7", 16, 16), ("nemochonk-p16-d0", 16, 16),
                       ("nemochonk-p64-d7", 64, 21), ("nemochonk-p64-d0", 64, 22)):
    t = tel(name)
    check(f"{name} prefix_cache capacity", t["capacity"], cap)
    check(f"{name} prefix_cache endpoints", t["endpoints"], eps)
    check(f"{name} analyzer endpoint field", arm(name)["prefix"]["prefix_cache_endpoints"], eps)

expect_probe = {
    "nemochonk-p16-d7": ["evicted", "retained", "shallow (4096 < 12288)"],
    "nemochonk-p16-d0": ["evicted", "retained", "shallow (4096 < 12288)"],
    "nemochonk-p64-d7": ["retained", "retained", "retained"],
    "nemochonk-p64-d0": ["retained", "retained", "retained"],
}
for name, verdicts in expect_probe.items():
    check(f"{name} probe verdicts", [p["verdict"] for p in arm(name)["prefix"]["probes"]], verdicts)

contains("analysis verdict CONFIRMED", ANALYSIS_TXT, "prefix_cache_capacity: CONFIRMED")
contains("cap16 chain#1 evicted", ANALYSIS_TXT, "cached=0 expected_if_retained=4096 -> evicted")
contains("cap16 chain#2 shallow", ANALYSIS_TXT, "cached=4096 expected_if_retained=12288 -> shallow")
contains("cap64 chain#1 retained", ANALYSIS_TXT, "cached=4096 expected_if_retained=4096 -> retained")
contains("cap64 chain#2 full depth", ANALYSIS_TXT, "cached=12288 expected_if_retained=12288 -> retained")
contains("draft verdict", ANALYSIS_TXT, "draft_depth: DRAFT7_FASTER: d7 56.737 vs d0 37.995")
contains("draft +49.33 %", ANALYSIS_TXT, "+49.33%")
contains("draft n=2 caveat", ANALYSIS_TXT, "n=2/2 measured requests at max_tokens 64, temp 0")
contains("chain curve identical", ANALYSIS_TXT, "mean_cached_ratio=0.6667 plateau_index=None")

d7, d0 = arm("nemochonk-p16-d7")["draft"], arm("nemochonk-p16-d0")["draft"]
c7, c0 = arm("nemochonk-p64-d7")["draft"], arm("nemochonk-p64-d0")["draft"]
check("p16 d7 decode", round(d7["decode_tok_s_mean"], 3), 56.737, 0.0005)
check("p16 d0 decode", round(d0["decode_tok_s_mean"], 3), 37.995, 0.0005)
check("p16 delta %", round(100 * (d7["decode_tok_s_mean"] / d0["decode_tok_s_mean"] - 1), 2), 49.33, 0.005)
check("p64 d7 decode", round(c7["decode_tok_s_mean"], 3), 55.084, 0.0005)
check("p64 d0 decode", round(c0["decode_tok_s_mean"], 3), 39.197, 0.0005)
check("p64 delta %", round(100 * (c7["decode_tok_s_mean"] / c0["decode_tok_s_mean"] - 1), 1), 40.5, 0.05)
check("p16 d7 wall", round(d7["wall_tok_s_mean"], 3), 26.957, 0.0005)
check("p16 d0 wall", round(d0["wall_tok_s_mean"], 3), 21.934, 0.0005)
check("wall delta %", round(100 * (d7["wall_tok_s_mean"] / d0["wall_tok_s_mean"] - 1), 0), 23, 0.5)
for name in ("nemochonk-p16-d7", "nemochonk-p16-d0", "nemochonk-p64-d7", "nemochonk-p64-d0"):
    check(f"{name} measured draft requests", arm(name)["draft"]["measured_requests"], 2)

# restore evidence: five retained restore.txt, all probe ok 391
import glob
restores = sorted(glob.glob(os.path.join(WIN, "run-*/restore.txt")))
check("retained restore.txt count", len(restores), 5)
for path in restores:
    body = text(path)
    global_ok = "units: active active" in body and "probe_verdict: ok 391" in body
    checks += 1
    print(f"{'ok  ' if global_ok else 'FAIL'} {os.path.basename(os.path.dirname(path))}: units active + probe 391")
    if not global_ok:
        fails.append(path)

# ---------------------------------------------------------------- kernel rates
r = json.load(open(RATES))["prefill_32k"]
check("qkvg TFLOP/s", round(r["nc_linear_q8_0_wmma_128x256_f16x_gdp_qkvg_f16_panelA_k64"]["tflops"], 1), 41.0, 0.05)
check("qkvg GB/s", round(r["nc_linear_q8_0_wmma_128x256_f16x_gdp_qkvg_f16_panelA_k64"]["gbs"], 1), 170.3, 0.05)
check("relu2 TFLOP/s", round(r["nc_linear_q8_0_wmma_128x256_f16x_relu2_f16_pad128_to_panel_k64"]["tflops"], 1), 40.9, 0.05)
check("relu2 GB/s", round(r["nc_linear_q8_0_wmma_128x256_f16x_relu2_f16_pad128_to_panel_k64"]["gbs"], 1), 169.6, 0.05)
check("shdn_latup TFLOP/s", round(r["nc_linear_q8_0_wmma_128x256_f16x_shdn_latup_panelA_k64_f16out"]["tflops"], 1), 40.4, 0.05)
check("shdn_latup GB/s", round(r["nc_linear_q8_0_wmma_128x256_f16x_shdn_latup_panelA_k64_f16out"]["gbs"], 1), 167.8, 0.05)
check("moe up TFLOP/s", round(r["nc_moe_pf_up_tm128"]["tflops"], 1), 31.0, 0.05)
check("moe dn TFLOP/s", round(r["nc_moe_pf_dn_tm128_f16ys"]["tflops"], 1), 32.6, 0.05)
check("moe pair weighted TFLOP/s", round(173.2 / 5.447, 1), 31.8, 0.05)
check("moe up GB/s", round(r["nc_moe_pf_up_tm128"]["gbs"], 1), 102.9, 0.05)
check("moe dn GB/s", round(r["nc_moe_pf_dn_tm128_f16ys"]["gbs"], 1), 108.4, 0.05)
check("wide-residual norm GB/s", round(r["nc_hc_write_read_norm_f16_pad128_u16"]["gbs"], 1), 207.0, 0.05)
q8 = (4341.1 + 1210.5 + 1017.0) / 18489.6 * 100
check("q8 family share of 32K prefill (%)", round(q8, 1), 35.5, 0.05)
check("wide-residual kernel share (%)", round(654 / 18489.6 * 100, 1), 3.5, 0.05)

contains("32K prefill us/token", PROF, "18,489.6 / 48,016 = 385.1")
contains("32K prefill tok/s", PROF, "2,597 tok/s")
contains("prefill 99.9 % busy", PROF, "99.9 % device-busy")
contains("command records max", PROF, "0.37")
check("client-side 32K prefill tok/s",
      round(json.load(open(PROF32))["prefill_tok_s"], 0), 1856, 0.5)
contains("32K cold activation span", PROF, "7.193")

contains("kernel-review retraction of i8 peak", KREV, "43.8 TFLOP/s i8-WMMA peak")
contains("kernel-review mma count", KREV, "1,322/1,322")
contains("kernel-review no integer mma", KREV, "zero integer mma")
contains("kernel-review C1 ceiling", KREV, "0.66 s of 18.49 s prefill (3.6 %)")
contains("kernel-review no L1 fixture", KREV, "no L1 fixture harness exists for any `nc_*` kernel")

# ---------------------------------------------------------------- card facts
contains("card recommended sampling", os.path.join(C2, "nemochonk-20261218/FACTS.md"),
         "Recommended sampling temp 1.0, top_p 1.0, min_p 0.005")
models = json.load(open(MODELS))
prov = models["providers"]["strix-nemochonk"]["models"][0]
check("pi provider temperature", prov["samplingParams"]["temperature"], 1.0)
check("pi provider top_p", prov["samplingParams"]["top_p"], 1.0)
check("pi provider top_k", prov["samplingParams"]["top_k"], 0)
check("pi provider maxTokens", prov["maxTokens"], 65536)
check("pi provider thinkingLevelMap xhigh", prov["thinkingLevelMap"]["xhigh"], "max")
check("pi provider thinkingLevelMap high", prov["thinkingLevelMap"]["high"], "high")
check("pi provider thinkingLevelMap low", prov["thinkingLevelMap"]["low"], "low")
check("pi provider thinkingLevelMap off", prov["thinkingLevelMap"]["off"], "none")
check("pi provider model id", prov["id"], "mistralai/NemoChonk-Nano-95B-A7B-Preview")
settings = json.load(open(SETTINGS))
check("pi defaultThinkingLevel", settings["defaultThinkingLevel"], "xhigh")
check("pi reserveTokens for this model",
      settings["compaction"]["modelOverrides"]["strix-nemochonk/mistralai/NemoChonk-Nano-95B-A7B-Preview"]["reserveTokens"],
      73728)
check("compaction trigger", 1048576 - 73728, 974848)
served = json.load(open(os.path.join(WIN, "run-nemochonk-p64-d7/models.json")))["data"][0]
check("served model id is the deck name", served["id"], "nemochonk-p64-d7")
check("served reasoning levels", served["supported_reasoning_levels"], ["none", "low", "high", "max"])
check("served default reasoning level", served["default_reasoning_level"], "high")

card_id = json.load(open(os.path.join(C2, "nemochonk-profile-20261219/status-32k.json")))["data"][0]["id"]
check("card-mode served id (profile window)", card_id, "mistralai/NemoChonk-Nano-95B-A7B-Preview")

# ---------------------------------------------------------------- recommendation record
rec = json.load(open(os.path.join(C2, "nemochonk-lowhanging-20261219/records/recommendation.json")))
check("record deck sha", rec["recommended_deck"]["sha256"], dh)
check("record lever count", len(rec["levers_ranked"]), 7)
check("record levers ranked 1..7", [l["rank"] for l in rec["levers_ranked"]], list(range(1, 8)))

print(f"\n{checks - len(fails)}/{checks} checks pass; {len(fails)} failure(s)")
if fails:
    for f_ in fails:
        print(f"  FAILED: {f_}")
sys.exit(1 if fails else 0)