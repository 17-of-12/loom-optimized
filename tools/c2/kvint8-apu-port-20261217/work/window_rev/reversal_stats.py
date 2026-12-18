#!/usr/bin/env python3
"""reversal_stats.py — the pre-registered counterbalance verdict for window
kvint8so-rev-20261218 (work/window_rev).

Reads records/records.jsonl, takes the SAME pair set analyze.py's GATE.txt uses
(analyze.build_pairs over series S1 — same round_valid, same round_value, same
suspect exclusion), and computes:

  * per-pair A_ms / B_ms (A = production scale_out 7f5aefe6, B = old int8 5ade575f)
  * n, median A, median B, median of per-pair ratios B/A, median of per-pair gains 1-B/A
  * sign counts: a_wins (A_ms < B_ms), b_wins (A_ms > B_ms), ties
  * exact one-sided binomial p for a_wins under H0: p = 0.5 (math.comb)
  * the pre-registered verdict:
        REAL         if median(B_ms)/median(A_ms) > 1.04 AND a_wins >= 7
        ORDER-SUSPECT otherwise
    (plan.json prediction.verdict_rule; falsifier g_order_bias: ratio < 1.04 or
    <= 4/8 pairs with A_ms < B_ms => order/thermal bias suspected)

Writes records/REVERSAL-STATS.json and prints the same document. Stdlib only.
"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import analyze as AN  # byte-copy of the s52 analyzer — the same pair set as GATE.txt

BAR_RATIO = 1.04      # median(B)/median(A) must exceed this
MIN_A_WINS = 7        # ...and at least 7 of 8 pairs must have A_ms < B_ms


def binom_sf(k, n):
    """P(X >= k) for X ~ Binomial(n, 0.5), exact (math.comb). k<=0 -> 1.0."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return sum(math.comb(n, j) for j in range(k, n + 1)) / float(2 ** n)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--records", default=os.path.join(HERE, "records", "records.jsonl"))
    ap.add_argument("--plan", default=os.path.join(HERE, "plan.json"))
    ap.add_argument("--out", default=None, help="default: <records dir>/REVERSAL-STATS.json")
    args = ap.parse_args()

    plan = json.load(open(args.plan))
    records = [json.loads(l) for l in open(args.records) if l.strip()]
    pairs, per, suspects = AN.build_pairs(records, plan, "S1")

    med = AN.median
    rows, av, bv, ratios, gains = [], [], [], [], []
    for idx, a_rec, b_rec in pairs:
        a_ms, b_ms = AN.round_value(a_rec), AN.round_value(b_rec)
        rows.append({"pair": idx, "A_ms": a_ms, "B_ms": b_ms,
                     "A_program_sha256": a_rec.get("program_sha256"),
                     "B_program_sha256": b_rec.get("program_sha256"),
                     "A_lt_B": a_ms < b_ms})
        av.append(a_ms)
        bv.append(b_ms)
        if a_ms:
            ratios.append(b_ms / a_ms)
            gains.append(1.0 - b_ms / a_ms)
    a_med, b_med = med(av), med(bv)
    ratio_med = med(ratios)
    gain_med = med(gains)
    a_wins = sum(1 for r in rows if r["A_lt_B"])
    b_wins = sum(1 for r in rows if not r["A_lt_B"] and r["A_ms"] != r["B_ms"])
    ties = len(rows) - a_wins - b_wins
    n = len(rows)
    p_one = binom_sf(a_wins, n) if n else None
    verdict = ("REAL" if (ratio_med is not None and ratio_med > BAR_RATIO
                          and a_wins >= MIN_A_WINS) else "ORDER-SUSPECT")
    doc = {
        "record_type": "reversal-stats",
        "window": plan.get("window"),
        "series": "S1",
        "arm_mapping": {"A": {"program_sha256": plan["arms"]["A"]["program_sha256"],
                              "role": "production scale_out (served SECOND)"},
                        "B": {"program_sha256": plan["arms"]["B"]["program_sha256"],
                              "role": "old int8 (served FIRST)"}},
        "pair_order": (plan.get("arms_order") or {}).get("order"),
        "n": n,
        "pairs": rows,
        "median_A_ms": round(a_med, 3) if a_med is not None else None,
        "median_B_ms": round(b_med, 3) if b_med is not None else None,
        "median_ratio_B_over_A": round(ratio_med, 5) if ratio_med is not None else None,
        "median_gain_1_minus_B_over_A": round(gain_med, 5) if gain_med is not None else None,
        "a_wins": a_wins,
        "b_wins": b_wins,
        "ties": ties,
        "p_one_sided_a_wins_under_0.5": round(p_one, 6) if p_one is not None else None,
        "suspects_excluded": suspects,
        "pre_registered_rule": ("REAL if median(B_ms)/median(A_ms) > %s AND a_wins >= %d of %d; "
                                "else ORDER-SUSPECT" % (BAR_RATIO, MIN_A_WINS,
                                                        plan["measurement"]["series"]["S1"]
                                                        ["pairs_required"])),
        "verdict": verdict,
        "records_source": os.path.abspath(args.records),
        "records_source_sha256": _sha(args.records),
        "analyzer": "analyze.py (byte-copy s52 primitives: build_pairs/round_valid/round_value)",
    }
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.records)),
                                   "REVERSAL-STATS.json")
    with open(out, "w") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    print(json.dumps(doc, indent=1))
    return 0


def _sha(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


if __name__ == "__main__":
    sys.exit(main())