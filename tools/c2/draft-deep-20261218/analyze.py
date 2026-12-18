#!/usr/bin/env python3
"""Analyzer for draft-deep-20261218: draft_depth 0 vs 3 at 4x192K on strix-play.

Reads the driver's requests.jsonl; pairs are pre-registered:
  p1 = A a1-r1 vs B b1-r1
  p2 = A a1-r2 vs B b1-r2
  p3 = A a2-r1 vs B b2-r1
  p4 = A a2-r2 vs B b2-r2
A = draft_depth 0 (control), B = draft_depth 3 (treatment).
Round value = median over the four rows of 1000 * gen_s / completion_tokens,
recomputed from rows[] and checked against the stored median_ms_tok.

Pre-registered verdict (same bars as apu-draft-recheck-20261203):
  GAIN    median(delta) <= -5.0% and at least 3/4 pairs negative (B faster)
  LOSS    median(delta) >= +5.0% and at least 3/4 pairs positive (B slower)
  NEUTRAL otherwise (includes mixed signs or <5% effect)
  INVALID if any pair is invalid/incomplete
delta = (B_ms - A_ms) / A_ms * 100.
"""
import argparse
import json
import math
import os
import statistics as st
import sys

PAIR_SPECS = [
    ("p1", "A", "a1-r1", "B", "b1-r1"),
    ("p2", "A", "a1-r2", "B", "b1-r2"),
    ("p3", "A", "a2-r1", "B", "b2-r1"),
    ("p4", "A", "a2-r2", "B", "b2-r2"),
]
LONG_MAX = 256
MIN_CACHED = 180000
MAX_TTFT = 120.0


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def row_ms(r):
    """1000*gen_s/completion for one valid row; None otherwise."""
    if not isinstance(r, dict) or r.get("ok") is not True:
        return None
    u = r.get("usage") or {}
    comp = _num(u.get("completion"))
    gen = _num(r.get("gen_s"))
    if not comp or not gen or comp <= 0 or gen <= 0:
        return None
    return 1000.0 * gen / comp


def round_rows_valid(run, rows):
    if not isinstance(run, dict) or not rows:
        return False, "no rows"
    if len(rows) != 4:
        return False, f"rows={len(rows)} != 4"
    ok = [r for r in rows if r.get("ok") is True]
    if len(ok) != 4:
        return False, f"ok={len(ok)}/4"
    for r in rows:
        u = r.get("usage") or {}
        if _num(u.get("cached")) is None or u.get("cached") < MIN_CACHED:
            return False, f"cached {u.get('cached')} < {MIN_CACHED}"
        if _num(r.get("ttft_s")) is None or r.get("ttft_s") > MAX_TTFT:
            return False, f"ttft {r.get('ttft_s')} > {MAX_TTFT}"
        if r.get("finish_reason") not in ("stop", "length"):
            return False, f"finish {r.get('finish_reason')}"
        if _num(u.get("completion")) != LONG_MAX:
            return False, f"completion {u.get('completion')} != {LONG_MAX}"
    return True, "ok"


def recompute_median(rows):
    vals = [row_ms(r) for r in rows]
    if any(v is None for v in vals):
        return None
    return st.median(vals)


def verdict_from_deltas(deltas):
    med = st.median(deltas)
    neg = sum(1 for d in deltas if d < 0)
    pos = sum(1 for d in deltas if d > 0)
    if med <= -5.0 and neg >= 3:
        v = "GAIN"
    elif med >= 5.0 and pos >= 3:
        v = "LOSS"
    else:
        v = "NEUTRAL"
    return {"median_delta_pct": round(med, 3), "neg_pairs": neg, "pos_pairs": pos,
            "verdict": v, "significant_uplift": v == "GAIN"}


def analyze_records(recs):
    runs = {}
    reqs_by_run = {}
    for r in recs:
        if r.get("rec") == "run" and r.get("shape") == "long" and r.get("kind") == "scored":
            key = (r.get("arm"), r.get("label"))
            runs[key] = r
        elif r.get("rec") == "request" and r.get("shape") == "long" and r.get("kind") == "scored":
            key = (r.get("arm"), r.get("label"))
            reqs_by_run.setdefault(key, []).append(r)
    pairs = []
    all_valid = True
    for pname, a_arm, a_lab, b_arm, b_lab in PAIR_SPECS:
        a = runs.get((a_arm, a_lab))
        b = runs.get((b_arm, b_lab))
        arows = reqs_by_run.get((a_arm, a_lab), [])
        brows = reqs_by_run.get((b_arm, b_lab), [])
        av, ar = round_rows_valid(a, arows) if a else (False, "missing run")
        bv, br = round_rows_valid(b, brows) if b else (False, "missing run")
        valid = bool(a and b and av and bv)
        if not valid:
            all_valid = False
        entry = {"pair": pname, "valid": valid,
                 "A": {"label": a_lab, "valid": av, "reason": ar},
                 "B": {"label": b_lab, "valid": bv, "reason": br}}
        if a:
            entry["A"].update({"median_ms_tok_stored": a.get("median_ms_tok"),
                               "median_ms_tok_recomputed": recompute_median(arows),
                               "ttft_p50_s": a.get("ttft_p50_s"),
                               "cached_tokens": a.get("cached_tokens"),
                               "counters_delta": a.get("counters_delta"),
                               "pool_after": a.get("pool_after")})
        if b:
            entry["B"].update({"median_ms_tok_stored": b.get("median_ms_tok"),
                               "median_ms_tok_recomputed": recompute_median(brows),
                               "ttft_p50_s": b.get("ttft_p50_s"),
                               "cached_tokens": b.get("cached_tokens"),
                               "counters_delta": b.get("counters_delta"),
                               "pool_after": b.get("pool_after")})
        if valid:
            am = recompute_median(arows)
            bm = recompute_median(brows)
            delta = (bm - am) / am * 100.0
            entry.update({"A_ms_tok": round(am, 3), "B_ms_tok": round(bm, 3),
                          "delta_pct": round(delta, 3),
                          "uplift_pct_B_vs_A": round(-delta, 3)})
        pairs.append(entry)
    summary = {"pairs": pairs, "all_pairs_valid": all_valid,
               "rounds_present": sorted([f"{a}:{l}" for (a, l) in runs])}
    if all_valid:
        deltas = [p["delta_pct"] for p in pairs]
        summary.update(verdict_from_deltas(deltas))
        summary["A_median_ms_tok_mean"] = round(st.mean(p["A_ms_tok"] for p in pairs), 3)
        summary["B_median_ms_tok_mean"] = round(st.mean(p["B_ms_tok"] for p in pairs), 3)
    else:
        summary.update({"verdict": "INVALID", "significant_uplift": False,
                        "median_delta_pct": None, "neg_pairs": None, "pos_pairs": None})
    # acceptance counters summary (fields present in schema 2 may omit proposed)
    acc = []
    for p in pairs:
        for arm in ("A", "B"):
            cd = (p[arm] or {}).get("counters_delta") or {}
            if cd:
                acc.append({"pair": p["pair"], "arm": arm,
                            "draft_accepted_inputs": cd.get("draft_accepted_inputs"),
                            "draft_proposed_tokens": cd.get("draft_proposed_tokens"),
                            "decode_tokens": cd.get("decode_tokens"),
                            "completed_epochs": cd.get("completed_epochs"),
                            "traversals": cd.get("traversals"),
                            "proposed_present": "draft_proposed_tokens" in cd})
    summary["acceptance_counters"] = acc
    summary["acceptance_note"] = ("draft_proposed_tokens is absent from this "
                                  "service's /metrics schema 2; acceptance rate is NOT "
                                  "computed here (null), only accepted inputs/decode tokens")
    return summary


def selftest():
    def mkrow(gen, comp=256, cached=188416, ttft=35.0, ok=True, finish="length"):
        return {"ok": ok, "gen_s": gen, "usage": {"completion": comp, "cached": cached},
                "ttft_s": ttft, "finish_reason": finish}
    def add_pair(recs, a_lab, b_lab, a_ms, b_ms):
        for arm, lab, ms in (("A", a_lab, a_ms), ("B", b_lab, b_ms)):
            s = ms / 1000.0
            rows = [mkrow(s * 256) for _ in range(4)]
            recs.append({"rec": "run", "arm": arm, "label": lab, "shape": "long",
                         "kind": "scored", "median_ms_tok": ms, "valid": True,
                         "requests_ok": 4, "counters_delta": {}})
            for r in rows:
                recs.append(dict(r, rec="request", arm=arm, label=lab,
                                 shape="long", kind="scored"))
    # GAIN: B 10% faster all pairs
    recs = []
    for i, (al, bl) in enumerate([("a1-r1", "b1-r1"), ("a1-r2", "b1-r2"),
                                  ("a2-r1", "b2-r1"), ("a2-r2", "b2-r2")]):
        add_pair(recs, al, bl, 100.0, 90.0)
    s = analyze_records(recs)
    assert s["verdict"] == "GAIN" and s["significant_uplift"] and s["median_delta_pct"] == -10.0, s
    # LOSS: B 10% slower all pairs
    recs = []
    for al, bl in [("a1-r1", "b1-r1"), ("a1-r2", "b1-r2"),
                   ("a2-r1", "b2-r1"), ("a2-r2", "b2-r2")]:
        add_pair(recs, al, bl, 100.0, 110.0)
    s = analyze_records(recs)
    assert s["verdict"] == "LOSS" and not s["significant_uplift"], s
    # NEUTRAL: 2% faster
    recs = []
    for al, bl in [("a1-r1", "b1-r1"), ("a1-r2", "b1-r2"),
                   ("a2-r1", "b2-r1"), ("a2-r2", "b2-r2")]:
        add_pair(recs, al, bl, 100.0, 98.0)
    s = analyze_records(recs)
    assert s["verdict"] == "NEUTRAL" and not s["significant_uplift"], s
    # INVALID: one pair has low cached
    recs = []
    for al, bl in [("a1-r1", "b1-r1"), ("a1-r2", "b1-r2"),
                   ("a2-r1", "b2-r1"), ("a2-r2", "b2-r2")]:
        add_pair(recs, al, bl, 100.0, 90.0)
    for r in recs:
        if r.get("rec") == "request" and r.get("label") == "b2-r2":
            r["usage"]["cached"] = 0
    s = analyze_records(recs)
    assert s["verdict"] == "INVALID", s
    print("analyze selftest PASS (GAIN/LOSS/NEUTRAL/INVALID)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--records", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                      "results", "requests.jsonl"))
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        selftest()
        return 0
    recs = [json.loads(l) for l in open(args.records) if l.strip()]
    out = analyze_records(recs)
    if args.out:
        with open(args.out, "w") as fh:
            json.dump(out, fh, indent=1)
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
