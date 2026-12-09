#!/usr/bin/env python3
"""analyze.py — the pre-registered decision for apu-ggu-decode-interleave-20261209.

Reads results/rounds.jsonl (written by window.py) and applies PREREGISTRATION.md §4:
12 adjacent pairs per shape ((A1_r, B1_r), (B2_r, A2_r)); rel_diff = (A-B)/A, positive =
variant faster; bar 0.025 base, raise-only after A1 (mad_ratio rule, cap 0.10); PASS/
REFUTED need the exact one-sided binomial sign count (>=9/12, pooled >=18/24, p<=0.0161);
else INCONCLUSIVE. Also: the bar-decision file is written here (before any hand reading of
B results it is computed from A1 rounds only — the rounds file carries both, the code reads
only A1 for the bar), the decode-text cross-check, and the pool report.

Usage: python3 analyze.py [--base DIR]   (DIR defaults to the window's own results/)
"""
from __future__ import annotations

import json
import math
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = sys.argv[sys.argv.index("--base") + 1] if "--base" in sys.argv else HERE
RESULTS = os.path.join(BASE, "results")
SHAPES = ["pf12", "pf78", "dec32", "dec132"]
BAR_BASE = 0.025
BAR_MAD_TRIGGER = 0.0125
BAR_CAP = 0.10


def med(xs):
    return statistics.median(xs) if xs else None


def sign_p_ge(k, n):
    """exact one-sided binomial P(X >= k), p=1/2"""
    return sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n


def sign_p_le(k, n):
    return sum(math.comb(n, i) for i in range(0, k + 1)) / 2 ** n


def load_rounds():
    rows = []
    with open(os.path.join(RESULTS, "rounds.jsonl")) as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def metric(row):
    if row["shape"].startswith("pf"):
        return row["wall_s"]
    u = row.get("usage") or {}
    ct = u.get("completion_tokens")
    if not ct:
        return None
    wall = row["wall_s"]
    ttft = row.get("ttft_s")
    gen = wall - (ttft if ttft is not None else wall)
    return 1000.0 * gen / ct


def valid_pair(ra, rb):
    if not ra["ok"] or not rb["ok"]:
        return False, "request failed"
    if ra.get("finish_reason") not in ("stop", "length") or \
       rb.get("finish_reason") not in ("stop", "length"):
        return False, "finish_reason %s/%s" % (ra.get("finish_reason"), rb.get("finish_reason"))
    pa = ((ra.get("usage") or {}).get("prompt_tokens"))
    pb = ((rb.get("usage") or {}).get("prompt_tokens"))
    if pa is None or pb is None or abs(pa - pb) > 12:
        return False, "prompt_tokens %s/%s" % (pa, pb)
    return True, ""


def main():
    rows = load_rounds()
    by = {(r["block"], r["shape"], r["round"]): r for r in rows}
    out = {"shapes": {}, "verdict": None, "bar_decision": {}, "cross_checks": {},
           "pool": {}, "invalid_pairs": []}

    # ---- bar decision from A1 rounds only (raise-only, cap)
    bar_decision = {}
    for shape in SHAPES:
        a1 = [by[("A1", shape, r)]["wall_s"] for r in range(1, 7)
              if ("A1", shape, r) in by]
        if shape.startswith("dec"):
            a1 = [metric(by[("A1", shape, r)]) for r in range(1, 7)
                  if ("A1", shape, r) in by and metric(by[("A1", shape, r)])]
        if len(a1) < 4:
            bar_decision[shape] = {"bar": BAR_BASE, "note": "A1 rounds insufficient, base bar"}
            continue
        m = med(a1)
        mad_ratio = med([abs(x - m) for x in a1]) / m
        if mad_ratio > BAR_MAD_TRIGGER:
            bar = min(BAR_CAP, 2 * mad_ratio)
            note = "raised: A1 mad_ratio %.4f" % mad_ratio
        else:
            bar = BAR_BASE
            note = "base: A1 mad_ratio %.4f" % mad_ratio
        bar_decision[shape] = {"bar": round(bar, 4), "mad_ratio": round(mad_ratio, 4),
                               "a1_n": len(a1), "note": note}
    out["bar_decision"] = bar_decision
    with open(os.path.join(RESULTS, "bar-decision.json"), "w") as fh:
        json.dump(bar_decision, fh, indent=1, sort_keys=True)

    # ---- pairs and verdicts
    def pair_stats(pairs):
        diffs, invalid = [], []
        for (ra, rb), why in pairs:
            ok, why2 = valid_pair(ra, rb)
            if not ok:
                invalid.append({"A": [ra["block"], ra["round"]],
                                "B": [rb["block"], rb["round"]], "why": why2})
                continue
            ma, mb = metric(ra), metric(rb)
            if ma is None or mb is None:
                invalid.append({"A": [ra["block"], ra["round"]],
                                "B": [rb["block"], rb["round"]], "why": "metric None"})
                continue
            diffs.append({"A": ra["block"] + "r%d" % ra["round"],
                          "B": rb["block"] + "r%d" % rb["round"],
                          "a": round(ma, 3), "b": round(mb, 3),
                          "rel": round((ma - mb) / ma, 4),
                          "cached_a": (ra.get("usage") or {}).get("cached_tokens"),
                          "cached_b": (rb.get("usage") or {}).get("cached_tokens")})
        return diffs, invalid

    all_pairs = []
    for shape in SHAPES:
        pairs = []
        for r in range(1, 7):
            # pair order is (base, variant) for the rel math; temporal adjacency is kept by
            # the ABBA design: (A1_r then B1_r) and (B2_r then A2_r) — the two pair types
            # have opposite temporal order, so monotonic session drift cancels between them.
            # A missing side (pool-aborted block) is a skipped pair, not a crash.
            a1, b1 = by.get(("A1", shape, r)), by.get(("B1", shape, r))
            a2, b2 = by.get(("A2", shape, r)), by.get(("B2", shape, r))
            if a1 and b1:
                pairs.append(((a1, b1), ""))
            if a2 and b2:
                pairs.append(((a2, b2), ""))
        diffs, invalid = pair_stats(pairs)
        out["invalid_pairs"].extend(invalid)
        rel = [d["rel"] for d in diffs]
        bar = bar_decision[shape]["bar"]
        n = len(rel)
        pos = sum(1 for x in rel if x > 0)
        neg = sum(1 for x in rel if x < 0)
        entry = {"n": n, "bar": bar, "median_rel": med(rel),
                 "sign_pos": pos, "sign_neg": neg, "pairs": diffs}
        if n:
            m = med(rel)
            if n < 12:
                entry["verdict"] = "INCONCLUSIVE_SHORT"   # pre-registered 9-of-12 unreachable
            else:
                k_pass = 9
                if m >= bar and pos >= k_pass and sign_p_ge(pos, n) <= 0.0161:
                    entry["verdict"] = "PASS"
                elif m <= -bar and neg >= k_pass and sign_p_le(pos, n) <= 0.0161:
                    entry["verdict"] = "REFUTED"
                else:
                    entry["verdict"] = "INCONCLUSIVE"
            entry["p_faster"] = round(sign_p_ge(pos, n), 4) if pos else None
            entry["p_slower"] = round(sign_p_le(pos, n), 4)
        else:
            entry["verdict"] = "INCONCLUSIVE"
        out["shapes"][shape] = entry
        if shape.startswith("pf"):
            for r in range(1, 7):
                a1, b1 = by.get(("A1", shape, r)), by.get(("B1", shape, r))
                a2, b2 = by.get(("A2", shape, r)), by.get(("B2", shape, r))
                if a1 and b1:
                    all_pairs.append((a1, b1))
                if a2 and b2:
                    all_pairs.append((a2, b2))

    # ---- pooled prefill
    pdiffs, pinvalid = pair_stats([((a, b), "") for a, b in all_pairs])
    out["invalid_pairs"].extend(pinvalid)
    prel = [d["rel"] for d in pdiffs]
    n = len(prel)
    pos = sum(1 for x in prel if x > 0)
    neg = sum(1 for x in prel if x < 0)
    bars = [bar_decision[s]["bar"] for s in ("pf12", "pf78")]
    pentry = {"n": n, "median_rel": med(prel), "sign_pos": pos, "sign_neg": neg,
              "bars_pf": bars, "pairs": pdiffs}
    if n and pos + neg:
        m = med(prel)
        if n < 24:
            pentry["verdict"] = "INCONCLUSIVE_SHORT"
        else:
            k_pass = 18
            if m >= max(bars) and pos >= k_pass and sign_p_ge(pos, n) <= 0.0161:
                pentry["verdict"] = "PASS"
            elif m <= -max(bars) and neg >= k_pass and sign_p_le(pos, n) <= 0.0161:
                pentry["verdict"] = "REFUTED"
            else:
                pentry["verdict"] = "INCONCLUSIVE"
        pentry["p_faster"] = round(sign_p_ge(pos, n), 4) if pos else None
        pentry["p_slower"] = round(sign_p_le(pos, n), 4)
    else:
        pentry["verdict"] = "INCONCLUSIVE"
    out["prefill_pooled"] = pentry

    # ---- decode text cross-check (bit-transparency on the card)
    for shape in ("dec32", "dec132"):
        match = mismatch = 0
        details = []
        for r in range(1, 7):
            for (ba, bb) in (("A1", "B1"), ("A2", "B2")):
                ra, rb = by.get((ba, shape, r)), by.get((bb, shape, r))
                if not ra or not rb or not ra["ok"] or not rb["ok"]:
                    continue
                ta, tb = ra.get("text_sha256"), rb.get("text_sha256")
                if ta and tb:
                    if ta == tb:
                        match += 1
                    else:
                        mismatch += 1
                        details.append([ba + "r%d" % r, bb + "r%d" % r])
        out["cross_checks"][shape] = {"text_match": match, "text_mismatch": mismatch,
                                      "mismatches": details}

    # ---- pool report
    pool = {}
    for r in rows:
        pool.setdefault(r["block"], []).append(
            (r["shape"], r["round"], r.get("committed_gib")))
    out["pool"] = {b: v for b, v in sorted(pool.items())}

    verdicts = {s: out["shapes"][s]["verdict"] for s in SHAPES}
    verdicts["prefill_pooled"] = pentry["verdict"]
    out["verdict"] = verdicts

    with open(os.path.join(RESULTS, "decision.json"), "w") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)

    # ---- human table
    print("%-10s %3s %8s %8s %6s %6s %s" % ("shape", "n", "median", "bar", "pos", "neg",
                                             "verdict"))
    for s in SHAPES:
        e = out["shapes"][s]
        print("%-10s %3d %8s %8s %6s %6s %s" % (
            s, e["n"], ("%.4f" % e["median_rel"]) if e["median_rel"] is not None else "-",
            e["bar"], e["sign_pos"], e["sign_neg"], e["verdict"]))
    print("%-10s %3d %8s %8s %6s %6s %s" % (
        "pf-pooled", pentry["n"],
        ("%.4f" % pentry["median_rel"]) if pentry["median_rel"] is not None else "-",
        max(bars), pentry["sign_pos"], pentry["sign_neg"], pentry["verdict"]))
    print("cross-checks: %s" % json.dumps(out["cross_checks"]))
    print("invalid pairs: %d" % len(out["invalid_pairs"]))
    for ip in out["invalid_pairs"][:10]:
        print("  %s" % json.dumps(ip))
    print("VERDICTS: %s" % json.dumps(verdicts))


if __name__ == "__main__":
    main()
