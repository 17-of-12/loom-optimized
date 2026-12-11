#!/usr/bin/env python3
"""preregister.py — Part B pre-registration for row 64 (W=64 padding), computed not typed.

Trap 20 (loom-optimized AGENTS): a pre-registered rule that is not computed by a script is
a suggestion, not a pre-registration. This script is the only place the Part B decision rule
lives; it reads the variant shas out of work/variants/shas.json (so the registration cannot
disagree with the artefacts), prints the registration, and writes
work/partB/preregistration.json. window.sh refuses to start a window whose
preregistration.json is missing or older than this file; analyze.py reads the rule out of
the same json instead of carrying its own copy.

Everything below is fixed before any Part B measurement exists.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.dirname(HERE)
OUT = os.path.join(HERE, "preregistration.json")

# The deck the production unit serves (rows/draft depth are deck properties, not ours).
DECK = "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json"
DECK_FACTS = {"rows": 4, "context_capacity": 196608, "max_tokens": 16384, "draft_depth": 3,
              "max_sessions": 4, "prefill_capacity": 4096, "prefix_cache_capacity": 16}

# The two variants under test. Shas are read from work/variants/shas.json, which itself is
# pinned to the source program c8ab834b and to apu-ggu-addr-20261210's recorded variant.
VARIANTS = {
    "gemm": {"kernel": "g_gemm_bf16_store_m128_n64",
             "from_W": 72, "to_W": 64,
             "edit": "x_stage 128x72 (18,432 B) -> 128x64 (16,384 B); w_stage 64x72 (9,216 B) -> 64x64 (8,192 B); the two other gemm kernels keep W=72",
             "static": {"lds_before": 27680, "lds_after": 24608,
                        "tier_before": 8, "tier_after": 10,
                        "bank_conflicts_w64": 8.00, "bank_conflicts_w72": 1.00,
                        "emulator_mix_pct": -1.98, "outputs": "byte-identical"}},
    "gdn": {"kernel": "g_moe_gdn_nvfp4_sc_f16o_k1152_m128i",
            "from_W": 72, "to_W": 64,
            "edit": "x and w staging 128x72 (18,432 B) -> 128x64 (16,384 B) at both sites",
            "static": {"lds_before": 36864, "lds_after": 32768,
                       "tier_before": 8, "tier_after": "10 (32,768 B is one byte above the tier-8 cliff)",
                       "bank_conflicts_w64": 8.00, "bank_conflicts_w72": 1.00,
                       "emulator_mix_pct": 5.70, "outputs": "byte-identical"}},
}

REG = {
    "campaign": "tools/c2/apu-bench-20261210",
    "part": "B — row 64 (W=64 padding) settled on the card",
    "date_utc": None,          # filled below
    "device": "strix-play 192.168.6.143 gfx1151, unit loom-serve-apu, SDK 0.3.0",
    "baseline": {"package": "/home/austinsr/models/Inkling-attnv2-pool64",
                 "program_sha": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
                 "storage_sha": "5133094f (paired, unmodified — the variants are program-only edits of c8ab834b, so the pair cannot go mismatched under trap 46)",
                 "deck": DECK, "deck_facts": DECK_FACTS},
    "variants": VARIANTS,
    "workload": {
        "kind": "decode only",
        "rows_served": DECK_FACTS["rows"],
        "in_flight_sessions_per_probe": 1,
        "decode_depth_tokens": 128,
        "prompt_sha256": None,   # filled from probe-spec.json by main()
        "temperature": 0.0,
        "seed": 64,
        "streaming": True,
        "why": "row 64 is a gemm/gdn staging-size question: it can only move decode. The deck "
               "fixes rows=4 and draft_depth=3; the probe holds the prompt, the seed and the "
               "decode length constant across the pair so the only difference in a round is the "
               "program file the unit booted.",
    },
    "protocol": {
        "pairs_per_variant": 16,
        "pairing": "adjacent: in round i the baseline probe and the variant probe run back to back "
                   "(<25 s apart), and the arms alternate base,variant,base,variant — no block of "
                   "baseline runs followed by a block of variant runs (trap 21: within-session "
                   "repeatability is ~2.5 %, so a 1-3 % claim needs >= 16 adjacent pairs).",
        "per_measurement": "stop loom-serve-apu -> rm + cp the arm's program (never write through "
                           "a hardlink) -> start unit -> wait /health -> one streaming probe -> "
                           "record sha read back from the package + unit state",
        "window_end": "restore c8ab834b, restart, verify (/v1/models + one real completion + "
                      "dmesg/journal gpu lines)",
        "abort_test": "SIGTERM the window mid-round; the EXIT/TERM trap must restore the program "
                      "and the harness must show the sha read back (trap 29).",
        "timeout": "every ssh-driven phase runs under `timeout`; the probe itself is 180 s capped.",
    },
    "metric": {
        "definition": "ms_per_1k_decode_tokens = 1000 x (wall_s - ttft_s) / completion_tokens",
        "pair_statistic": "rel_diff_i = (metric_base_i - metric_variant_i) / metric_base_i; "
                          "positive = the variant decodes faster",
        "summary": "median over the valid pairs (per-round table printed in full)",
        "why_not_throughput_only": "(wall - ttft) removes the prefill/prompt-eval term and the "
                                   "streaming-establishment term, which the padding change does not "
                                   "touch and which dominate a 128-token probe's raw wall time.",
    },
    "validity": {
        "both_arms": "http ok, finish_reason in {stop, length}, usage.completion_tokens present",
        "completion_token_tolerance": 2,
        "prompt_token_tolerance": 12,
        "rule": "an invalid pair is dropped and listed; it is never replaced silently (the count "
                "of valid pairs is printed with the verdict)",
    },
    "decision_rule": {
        "floor": 0.025,
        "floor_source": "trap 21: within-session repeatability ~2.5 %; the task fixes the floor at 2.5 %",
        "raise_only_cap": 0.10,
        "raise_only": "if the baseline arm's own median absolute deviation / median exceeds 0.0125, "
                      "the bar becomes min(0.10, 2 x mad_ratio) — computed by analyze.py bar from the "
                      "baseline rounds only and frozen in bar-decision.json before verdict reads "
                      "the pairs (the apu-ggu-lds-20261209 rule)",
        "min_valid_pairs": 8,
        "sign_consistency_min": 12,
        "claim": "|median rel_diff| > bar AND sign consistency >= 12/16 (exact one-sided binomial "
                 "p = 0.00387) -> PASS in that direction",
        "else": "INCONCLUSIVE (reported as such; a null is a result, not a re-run)",
        "per_variant": "the rule is applied separately to gemm and to gdn — one verdict each, no pooling",
    },
    "budget": {"card_time_limit_min": 45, "plan": "16 pairs x 2 arms x 2 variants ~= 64 serve cycles "
               "at ~20 s = ~21 min, plus the abort test (~1 cycle) and the final verify"},
}


def main() -> int:
    import datetime
    shas_path = os.path.join(WORK, "variants", "shas.json")
    shas = json.load(open(shas_path))
    REG["date_utc"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for k, v in VARIANTS.items():
        if k not in shas:
            raise SystemExit("preregister: %s not in work/variants/shas.json" % k)
        v["program"] = shas[k]["path"]                        # e.g. variants/llm.gemm.loom
        v["program_sha"] = shas[k]["sha256"]
        v["derived_from"] = f"{shas[k]['source']} (sha {shas[k]['source_sha']})"
    spec_path = os.path.join(HERE, "probe-spec.json")
    if not os.path.exists(spec_path):
        raise SystemExit("preregister: work/partB/probe-spec.json missing — the probe is part "
                         "of the registration, not something to decide after the window")
    REG["workload"]["prompt_sha256"] = hashlib.sha256(open(spec_path, "rb").read()).hexdigest()
    REG["workload"]["spec_file"] = "work/partB/probe-spec.json"
    text = json.dumps(REG, indent=1, sort_keys=True) + "\n"
    with open(OUT, "w") as fh:
        fh.write(text)
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
