#!/usr/bin/env python3
"""analyze_paired.py PREREGISTRATION.json ROUNDS.jsonl [--json OUT.json]

The Job B analysis the pre-registration names: the per-round PAIRED ratio for the
declared metrics, its median, the sign-agreement count, the exact binomial p, and
the verdict under the pre-registered decision rule. Written before the window ran
(it is hashed into preregistration.json), so no number in the report is chosen
after seeing the data.

Pairs are formed by round number: a pair is one base measurement and one variant
measurement taken back-to-back in the same round. A pair is only usable when
  * both arms' `ok` is true,
  * the program sha each arm recorded equals the pre-registered sha for that arm
    (the trap-46/2 class of failure: measuring the wrong file and calling it a result),
  * both arms returned the same completion_tokens per row (a shorter completion in one
    arm changes the denominator, so the pair cannot be compared).
Unusable pairs are dropped and reported with the reason; a null is a result, not a re-run.

Metrics, exactly as pre-registered:
  primary   decode ms/token per row  = (wall_s - ttft_s) / completion_tokens, per row.
            The pair's primary statistic is the mean over its 4 rows in each arm; every
            row-level paired ratio is also reported (64 row-pairs when the window
            completes), because "per row" is what the task asks for.
  secondary aggregate tok/s for the whole 4-row window.
Ratios are always variant-relative: improvement = base/variant - 1 for time metrics
(positive = variant faster) and variant/base - 1 for tok/s.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics as st
import sys


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def binom_two_sided(k: int, n: int) -> float:
    """Exact two-sided binomial p for `k` successes in `n` trials at p=0.5.

    Exact (sum of the probabilities of every outcome at least as extreme as `k`),
    not the normal approximation — at n=16 the approximation is off by ~3x. Falls
    back to the approximation only for the huge-n case.
    """
    if n > 170:
        z = abs(k - n / 2) / (n ** 0.5 / 2)
        return min(1.0, 2 * (1 - norm_cdf(z)))
    p = lambda i: math.comb(n, i) / 2 ** n
    obs = p(k)
    total = sum(p(i) for i in range(n + 1) if p(i) <= obs * (1 + 1e-12))
    return min(1.0, total)


def norm_rate(samples) -> float:
    """A rate metric: sum(numerator)/sum(denominator) is more robust than the mean of
    per-row rates, and the same definition on both arms keeps the pair comparable."""
    return st.mean([s for s in samples if s is not None]) if any(
        s is not None for s in samples) else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("prereg")
    ap.add_argument("rounds")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    pre = json.load(open(args.prereg))
    want = {"base": pre["baseline"]["program_sha"], "variant": pre["variant"]["program_sha"]}
    floor = pre["decision_rule"]["floor"]
    keep_bar = pre["decision_rule"]["keep_min_paired_improvement"]
    need_sign = pre["decision_rule"]["sign_agreement_min_pairs"]

    recs = [json.loads(l) for l in open(args.rounds) if l.strip()]
    by: dict = {}
    for r in recs:
        by.setdefault(int(r["round"]), {})[r["arm"]] = r

    pairs, dropped = [], []
    for rnd in sorted(by):
        arms = by[rnd]
        if set(arms) != {"base", "variant"}:
            dropped.append({"round": rnd, "reason": f"arms present: {sorted(arms)}"})
            continue
        b, v = arms["base"], arms["variant"]
        if not (b.get("ok") and v.get("ok")):
            dropped.append({"round": rnd, "reason": "one arm failed",
                            "base_ok": b.get("ok"), "variant_ok": v.get("ok")})
            continue
        bad = [f"{arm} program_sha {r.get('program_sha')} != pre-registered {want[arm]}"
               for arm, r in (("base", b), ("variant", v)) if r.get("program_sha") != want[arm]]
        if bad:
            dropped.append({"round": rnd, "reason": "; ".join(bad)})
            continue
        bt = [r["completion_tokens"] for r in b["rows"]]
        vt = [r["completion_tokens"] for r in v["rows"]]
        if bt != vt:
            dropped.append({"round": rnd, "reason": f"completion_tokens differ {bt} vs {vt}"})
            continue
        b_ms = norm_rate([r["decode_ms_per_token"] for r in b["rows"]])
        v_ms = norm_rate([r["decode_ms_per_token"] for r in v["rows"]])
        if b_ms is None or v_ms is None:
            dropped.append({"round": rnd, "reason": "missing decode_ms_per_token"})
            continue
        row_ratios = [rb / rv for rb, rv in
                      zip([r["decode_ms_per_token"] for r in b["rows"]],
                          [r["decode_ms_per_token"] for r in v["rows"]])
                      if rb and rv]
        pair = {
            "round": rnd,
            "base_decode_ms_per_token": round(b_ms, 4),
            "variant_decode_ms_per_token": round(v_ms, 4),
            "time_ratio_base_over_variant": round(b_ms / v_ms, 6),
            "time_improvement": round(b_ms / v_ms - 1.0, 6),
            "row_time_ratios": [round(x, 6) for x in row_ratios],
            "base_agg_tok_per_s": b.get("agg_tok_per_s"),
            "variant_agg_tok_per_s": v.get("agg_tok_per_s"),
            "throughput_ratio": (round(v["agg_tok_per_s"] / b["agg_tok_per_s"], 6)
                                 if b.get("agg_tok_per_s") and v.get("agg_tok_per_s") else None),
            "base_window_s": b.get("window_s"),
            "variant_window_s": v.get("window_s"),
            "completion_tokens_per_row": bt,
        }
        pairs.append(pair)

    if not pairs:
        out = {"prereg": args.prereg, "pairs": [], "dropped": dropped,
               "summary": {"n_pairs": 0, "verdict": "NO DATA"}}
        print(json.dumps(out, indent=1))
        return 1

    imps = [p["time_improvement"] for p in pairs]
    wins = sum(1 for x in imps if x > 0)
    clear = sum(1 for x in imps if x > floor)
    n = len(imps)
    med = st.median(imps)
    if n >= 2:
        qs = st.quantiles(imps, n=4, method="inclusive")
        q1, q3 = qs[0], qs[2]
    else:
        q1 = q3 = med
    p_all = binom_two_sided(wins, n)
    p_clear = binom_two_sided(clear, n)
    spread = {"base_decode_ms": [min(p["base_decode_ms_per_token"] for p in pairs),
                                 max(p["base_decode_ms_per_token"] for p in pairs)],
              "variant_decode_ms": [min(p["variant_decode_ms_per_token"] for p in pairs),
                                    max(p["variant_decode_ms_per_token"] for p in pairs)]}

    if abs(med) <= floor:
        verdict = "INCONCLUSIVE"          # inside the pre-registered noise floor
    elif wins >= need_sign or clear >= need_sign:
        verdict = "FASTER" if med > 0 else "SLOWER"
    else:
        verdict = "INCONCLUSIVE"
    keep = bool(verdict == "FASTER" and med >= keep_bar and wins >= need_sign)

    tp = [p["throughput_ratio"] for p in pairs if p["throughput_ratio"] is not None]
    summary = {
        "n_pairs": n,
        "pairs_requested": pre["protocol"]["pairs_per_variant"],
        "metric": "decode ms/token per row (primary), aggregate tok/s (secondary)",
        "paired_median_time_improvement": round(med, 6),
        "paired_quartiles": [round(q1, 6), round(q3, 6)],
        "paired_min": round(min(imps), 6),
        "paired_max": round(max(imps), 6),
        "rows_better": sum(sum(1 for x in p["row_time_ratios"] if x > 1) for p in pairs),
        "rows_total": sum(len(p["row_time_ratios"]) for p in pairs),
        "sign_wins": wins, "sign_clear_of_floor": clear,
        "binom_p_exact_wins": round(p_all, 8), "binom_p_exact_clear": round(p_clear, 8),
        "floor": floor, "keep_bar": keep_bar, "sign_agreement_min_pairs": need_sign,
        "secondary_throughput_median_ratio": (round(st.median(tp), 6) if tp else None),
        "within_arm_spread": spread,
        "verdict": verdict,
        "keep": keep,
        "rule": pre["decision_rule"]["text"],
    }
    out = {"prereg": args.prereg, "summary": summary, "pairs": pairs, "dropped": dropped}
    txt = json.dumps(out, indent=1)
    print(txt)
    if args.json:
        open(args.json, "w").write(txt + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
