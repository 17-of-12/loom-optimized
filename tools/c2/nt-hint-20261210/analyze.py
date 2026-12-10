#!/usr/bin/env python3
"""analyze.py — the pre-registered decision for nt-hint-20261210 (records/PREGISTER.md §6).

Reads results/rounds.jsonl (written by work/harness/run_block.py) and applies the rule
that was committed before the results existed:

  * pairs: block A1<->B1 and A2<->B2 by rep index (16 adjacent pairs);
  * pair validity: both rows ok, both sides produced completion_tokens > 0, and the two
    sides prompted within 12 tokens of each other (trap 20 — a pair whose inputs differ is
    not a pair);
  * metric: per-row ms/token (decode span / completion tokens), per run the median of the
    4 rows, per pair the ratio base/nt (>1 means NT is faster);
  * statistic: the MEDIAN of the pair ratios (plus per-block medians; means are printed as
    description only, never as the decision) and the exact one-sided sign test;
  * decision: KEEP iff pooled paired median ratio >= +2.0% AND the sign test agrees
    (more NT-faster pairs than NT-slower, one-sided p <= 0.05). Otherwise ROLL BACK.

It also runs the L1 equivalence gate (PREGISTER §5): the pinned g2a probe outputs for the
two arms must be byte-identical, otherwise every timing number in this file is void.

Usage: analyze.py [--results DIR] [--min-pairs 16] [--out records/VERDICT.json]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys

MIN_PAIRS = 16
KEEP_THRESHOLD = 0.02          # +2.0 %
P_LIMIT = 0.05


def median(xs):
    return statistics.median(xs) if xs else None


def sign_p_gt(k, n):
    """Exact one-sided binomial P(X >= k) under p = 1/2."""
    if k <= 0:
        return 1.0
    return sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n


def load_rows(path):
    rows = []
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def run_metric(row):
    """The pre-registered metric for one run: median per-row ms/token."""
    v = row.get("ms_per_token_median")
    if v is None:
        ms = [r.get("ms_per_token") for r in row.get("rows", []) if r.get("ms_per_token")]
        v = median(ms) if ms else None
    return v


def prompt_tokens(row):
    v = [r.get("prompt_tokens") for r in row.get("rows", []) if r.get("prompt_tokens")]
    return max(v) if v else None


def valid_pair(a, b):
    if not a.get("ok") or not b.get("ok"):
        return False, "row not ok (%s/%s)" % (a.get("exit_code_meaning"),
                                              b.get("exit_code_meaning"))
    if not a.get("rows") or not b.get("rows"):
        return False, "missing rows"
    if any(not r.get("completion_tokens") for r in a["rows"] + b["rows"]):
        return False, "zero completion_tokens on one or more rows"
    pa, pb = prompt_tokens(a), prompt_tokens(b)
    if pa is None or pb is None:
        return False, "missing prompt_tokens"
    if abs(pa - pb) > 12:
        return False, "prompt_tokens differ %s vs %s" % (pa, pb)
    if run_metric(a) is None or run_metric(b) is None:
        return False, "no ms/token on one side"
    return True, ""


def collect(rows):
    by = {}
    for r in rows:
        by.setdefault((r.get("block"), r.get("arm")), []).append(r)
    plan = [("A1", "base", "B1", "nt"), ("A2", "base", "B2", "nt")]
    pairs, invalid = [], []
    for ablock, aarm, bblock, barm in plan:
        a_rows = {r["rep"]: r for r in by.get((ablock, aarm), [])}
        b_rows = {r["rep"]: r for r in by.get((bblock, barm), [])}
        for rep in sorted(set(a_rows) & set(b_rows)):
            a, b = a_rows[rep], b_rows[rep]
            ok, why = valid_pair(a, b)
            if not ok:
                invalid.append({"pair": "%s%s/%s%s" % (ablock, rep, bblock, rep), "why": why})
                continue
            pairs.append({"pair": "%s%s/%s%s" % (ablock, rep, bblock, rep),
                          "block": ablock, "base_mspt": run_metric(a),
                          "nt_mspt": run_metric(b),
                          "ratio": round(run_metric(a) / run_metric(b), 6)})
    return pairs, invalid


def g2a_gate(results_dir):
    """L1 byte-identity (PREGISTER §5): compare the arms' pinned-probe outputs."""
    out = {}
    for arm in ("base", "nt"):
        p = os.path.join(results_dir, "g2a_%s.json" % arm)
        out[arm] = p if os.path.exists(p) else None
    if not all(out.values()):
        return {"status": "MISSING", "files": out,
                "detail": "g2a probe output absent for one or both arms"}
    base = json.load(open(out["base"]))
    nt = json.load(open(out["nt"]))
    # g2a_probe writes <out>/g2a/<arm>.json as a LIST of rep records; older captures used
    # a dict with a "reps" key. Both shapes are accepted so the gate never silently no-ops.
    def reps_of(doc):
        if isinstance(doc, list):
            return doc
        return doc.get("reps") or doc.get("outputs") or []
    def contents(doc):
        return [{k: r.get(k) for k in ("rep", "content", "reasoning", "finish_reason",
                                       "usage")} for r in reps_of(doc)]
    def prog_sha(doc):
        if isinstance(doc, dict):
            return doc.get("program_sha256") or doc.get("service_program_sha256")
        return (reps_of(doc) or [{}])[0].get("service_program_sha256")
    b_txt, n_txt = json.dumps(contents(base), sort_keys=True), json.dumps(contents(nt), sort_keys=True)
    b_sha, n_sha = prog_sha(base), prog_sha(nt)
    return {"status": "IDENTICAL" if b_txt == n_txt else "DIFFERENT",
            "programs_differ": bool(b_sha and n_sha and b_sha != n_sha),
            "base_program_sha256": b_sha, "nt_program_sha256": n_sha,
            "base_reps": len(reps_of(base)), "nt_reps": len(reps_of(nt))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--campaign", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--results")
    ap.add_argument("--min-pairs", type=int, default=MIN_PAIRS)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    results_dir = args.results or os.path.join(args.campaign, "results")
    rounds = os.path.join(results_dir, "rounds.jsonl")
    if not os.path.exists(rounds):
        sys.exit("REFUSE: %s does not exist — nothing was measured" % rounds)

    rows = load_rows(rounds)
    dry = [r for r in rows if r.get("dry_run")]
    rows = [r for r in rows if not r.get("dry_run")]
    pairs, invalid = collect(rows)
    ratios = [p["ratio"] for p in pairs]
    faster = sum(1 for p in pairs if p["ratio"] > 1.0)
    n = len(ratios)
    med = median(ratios)
    p_one = sign_p_gt(faster, n) if n else 1.0
    per_block = {}
    for blk in ("A1", "A2"):
        rb = [p["ratio"] for p in pairs if p["block"] == blk]
        per_block[blk] = {"n": len(rb), "median_ratio": median(rb),
                          "nt_faster": sum(1 for x in rb if x > 1.0)}

    short = n < args.min_pairs
    keep = (not short) and med is not None and (med - 1.0) >= KEEP_THRESHOLD and \
        faster > (n - faster) and p_one <= P_LIMIT
    verdict = "INSUFFICIENT_PAIRS" if short else ("KEEP" if keep else "ROLLBACK")

    out = {
        "protocol": "records/PREGISTER.md §6 (dec4x32@8k, 16 adjacent pairs, "
                    "paired median ratio, KEEP iff >= +2% and sign test agrees)",
        "rounds_file": rounds,
        "rounds_total": len(rows) + len(dry),
        "dry_run_rows_excluded": len(dry),
        "pairs_valid": n, "pairs_required": args.min_pairs, "pairs_invalid": invalid,
        "per_block": per_block,
        "pairs": [{"pair": p["pair"], "block": p["block"],
                   "base_ms_per_token": p["base_mspt"], "nt_ms_per_token": p["nt_mspt"],
                   "ratio": p["ratio"]} for p in pairs],
        "pooled_paired_median_ratio": med,
        "pooled_paired_median_gain_pct": None if med is None else round((med - 1) * 100, 3),
        "mean_ratio_reported_only": round(sum(ratios) / n, 6) if n else None,
        "sign_test": {"nt_faster": faster, "nt_slower": n - faster,
                      "p_one_sided": round(p_one, 8) if n else None},
        "noise_floor_pct": 2.5,
        "keep_threshold_pct": KEEP_THRESHOLD * 100.0,
        "l1_equivalence": g2a_gate(results_dir),
        "verdict": verdict,
    }
    text = render(out)
    print(text)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w") as fh:
            json.dump(out, fh, indent=1)
    if short:
        sys.exit(3)          # loud: fewer pairs than pre-registered never yields KEEP


def render(o):
    L = []
    L.append("# nt-hint-20261210 — analyzer output (rule fixed in PREGISTER §6)\n")
    L.append("workload: dec4x32@8k | metric: per-row ms/token, per-run median of 4 rows")
    L.append("rows in the log: %d (%d dry-run excluded)"
             % (o["rounds_total"], o["dry_run_rows_excluded"]))
    L.append("pairs: %d valid / %d required | invalid pairs: %d"
             % (o["pairs_valid"], o["pairs_required"], len(o["pairs_invalid"])))
    if o["per_block"]:
        for blk, v in o["per_block"].items():
            L.append("block %s: n=%d median ratio=%s nt_faster=%d"
                     % (blk, v["n"], v["median_ratio"], v["nt_faster"]))
    L.append("pooled paired median ratio: %s (%s %%)"
             % (o["pooled_paired_median_ratio"], o["pooled_paired_median_gain_pct"]))
    L.append("mean ratio (description only, not the rule): %s" % o["mean_ratio_reported_only"])
    L.append("sign test: %d faster / %d slower, one-sided p=%s (noise floor %s%%)"
             % (o["sign_test"]["nt_faster"], o["sign_test"]["nt_slower"],
                o["sign_test"]["p_one_sided"], o["noise_floor_pct"]))
    L.append("L1 equivalence (g2a): %s" % json.dumps(o["l1_equivalence"], sort_keys=True))
    L.append("\nVERDICT: %s   (rule: KEEP iff pooled paired median ratio >= +%.1f%% and the "
             "sign test agrees)" % (o["verdict"], o["keep_threshold_pct"]))
    if o["pairs_invalid"]:
        L.append("\ninvalid pairs:")
        for p in o["pairs_invalid"]:
            L.append("- %s: %s" % (p["pair"], p["why"]))
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
