#!/usr/bin/env python3
"""Analysis for apu-draft-recheck-20261203.

Reads results/requests.jsonl (main run) and, if present,
countsub/countsub.jsonl (acceptance-counter subrun), computes the
pre-registered paired verdicts (see NOTES.md section 5) and writes
results/analysis.json. Pairing is by (arm, label) — which arm ran first
in a pair is irrelevant to the comparison.

Verdict bar (pre-registered): per shape, delta = (B_ms - A_ms)/A_ms on
median ms/token (long) or per-run ms/token (short), across 4 pairs.
  GAIN   if median(delta) <= -5% and >= 3/4 pairs negative
  LOSS   if median(delta) >= +5% and >= 3/4 pairs positive
  NEUTRAL otherwise
"""
import json
import os
import statistics as st

HERE = os.path.dirname(os.path.abspath(__file__))

# --- write-safety (tools/writesafety.py): no driver writes committed evidence --
import os as _ws_os, sys as _ws_sys
_ws_d = _ws_os.path.dirname(_ws_os.path.abspath(__file__))
while _ws_d != _ws_os.path.dirname(_ws_d) and not _ws_os.path.exists(
        _ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    _ws_d = _ws_os.path.dirname(_ws_d)
if not _ws_os.path.exists(_ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    raise SystemExit("WRITESAFETY_MISSING: no tools/writesafety.py above %s" % _ws_d)
_ws_sys.path.insert(0, _ws_os.path.join(_ws_d, "tools"))
import writesafety
WS_WORK = writesafety.lane_work_for(__file__)
# -----------------------------------------------------------------------------
MAIN = os.path.join(HERE, "results", "requests.jsonl")
SUB = os.path.join(HERE, "countsub", "requests.jsonl")
D0LIVE = os.path.join(HERE, "results", "d0-live-observations.json")


def load(path):
    if not os.path.exists(path):
        return []
    with open(path) as fh:
        return [json.loads(l) for l in fh]


def verdict(deltas):
    med = st.median(deltas)
    neg = sum(1 for d in deltas if d < 0)
    pos = sum(1 for d in deltas if d > 0)
    if med <= -5.0 and neg >= 3:
        return "GAIN"
    if med >= 5.0 and pos >= 3:
        return "LOSS"
    return "NEUTRAL"


def main():
    recs = load(MAIN)
    reqs = [r for r in recs if r.get("rec") == "request"]
    runs = [r for r in recs if r.get("rec") == "run"]
    out = {}

    # ---------- short ----------
    short = {(r["arm"], r["label"]): r for r in reqs if r.get("shape") == "short"}
    pairs = []
    for p in ("p1", "p2", "p3", "p4"):
        a, b = short[("A", p)], short[("B", p)]
        d = (b["ms_tok"] - a["ms_tok"]) / a["ms_tok"] * 100.0
        pairs.append({
            "pair": p,
            "A": {"tok_s": a["decode_tok_s"], "ms_tok": a["ms_tok"], "ttft_s": a["ttft_s"],
                  "usage": a["usage"], "finish": a["finish_reason"]},
            "B": {"tok_s": b["decode_tok_s"], "ms_tok": b["ms_tok"], "ttft_s": b["ttft_s"],
                  "usage": b["usage"], "finish": b["finish_reason"]},
            "delta_pct": round(d, 3),
        })
    deltas = [p["delta_pct"] for p in pairs]
    out["short"] = {
        "pairs": pairs,
        "deltas_pct": [round(d, 3) for d in deltas],
        "median_delta_pct": round(st.median(deltas), 3),
        "neg_pairs": sum(1 for d in deltas if d < 0),
        "pos_pairs": sum(1 for d in deltas if d > 0),
        "A_tok_s_mean": round(st.mean(p["A"]["tok_s"] for p in pairs), 3),
        "B_tok_s_mean": round(st.mean(p["B"]["tok_s"] for p in pairs), 3),
        "verdict": verdict(deltas),
    }

    # ---------- long ----------
    L = {(r["arm"], r["label"]): r for r in runs
         if r.get("shape") == "long" and r.get("kind") == "scored"}
    lpairs = [("p1", "a1-r1", "b1-r1"), ("p2", "a1-r2", "b1-r2"),
              ("p3", "a2-r1", "b2-r1"), ("p4", "a2-r2", "b2-r2")]
    lp = []
    for p, la, lb in lpairs:
        a, b = L[("A", la)], L[("B", lb)]
        d = (b["median_ms_tok"] - a["median_ms_tok"]) / a["median_ms_tok"] * 100.0
        lp.append({
            "pair": p,
            "A": {"label": la, "per_row_tok_s": a["mean_per_row_tok_s"],
                  "agg_tok_s": a["aggregate_decode_tok_s"], "median_ms_tok": a["median_ms_tok"],
                  "ttft_p50_s": a["ttft_p50_s"], "cached": a["cached_tokens"],
                  "pool": a["pool_after"]},
            "B": {"label": lb, "per_row_tok_s": b["mean_per_row_tok_s"],
                  "agg_tok_s": b["aggregate_decode_tok_s"], "median_ms_tok": b["median_ms_tok"],
                  "ttft_p50_s": b["ttft_p50_s"], "cached": b["cached_tokens"],
                  "pool": b["pool_after"]},
            "delta_pct": round(d, 3),
        })
    ld = [p["delta_pct"] for p in lp]
    out["long"] = {
        "pairs": lp,
        "deltas_pct": [round(d, 3) for d in ld],
        "median_delta_pct": round(st.median(ld), 3),
        "pos_pairs": sum(1 for d in ld if d > 0),
        "neg_pairs": sum(1 for d in ld if d < 0),
        "A_agg_tok_s_mean": round(st.mean(p["A"]["agg_tok_s"] for p in lp), 3),
        "B_agg_tok_s_mean": round(st.mean(p["B"]["agg_tok_s"] for p in lp), 3),
        "A_pool_steady": L[("A", "a2-r2")]["pool_after"],
        "B_pool_steady": L[("B", "b2-r2")]["pool_after"],
        "verdict": verdict(ld),
    }

    # ---------- warm (cold 4x192k prefill, uncounted) ----------
    out["warm_cold"] = [
        {"arm": r["arm"], "label": r["label"], "wall_s": r["wall_s"],
         "ttft_p50_s": r["ttft_p50_s"], "agg_tok_s_tail8": r["aggregate_decode_tok_s"]}
        for r in runs if r.get("shape") == "long" and r.get("kind") == "warm"]

    # ---------- deploys / refusals ----------
    deploys = [r for r in recs if r.get("rec") == "deploy"]
    out["deploys"] = {"n": len(deploys), "all_ok": all(r.get("ok") for r in deploys),
                      "refusals_code3_or_8": None}
    bad = [r for r in reqs if not r.get("ok") or r.get("error")]
    out["failed_requests"] = len(bad)

    # ---------- acceptance (subrun) ----------
    sub = load(SUB)
    if sub:
        sreq = [r for r in sub if r.get("rec") == "request"]
        srun = [r for r in sub if r.get("rec") == "run"]
        acc = {}
        for r in srun:
            d = r.get("counters_delta") or {}
            prop, accp = d.get("draft_proposed_tokens"), d.get("draft_accepted_inputs")
            entry = {"counters_delta": d,
                     "acceptance": (round(accp / prop, 4) if prop else None)}
            acc["%s-%s" % (r.get("shape"), r.get("label"))] = entry
        out["acceptance_subrun"] = {
            "note": "main-run counters_delta were empty (parser bug, fixed after the "
                    "fact; d3 incarnations from the main run are gone) — subrun gives "
                    "per-round deltas on one B deploy; A's draft counters are 0 by "
                    "construction (no drafter at depth 0; live d0 incarnation read: "
                    "draft_proposed_tokens=0 after 391 probe)",
            "rounds": acc,
            "rates_reproduce": {
                "short": next((r.get("decode_tok_s") for r in sreq
                               if r.get("shape") == "short"), None),
            },
        }
        # d0 live baseline
        if os.path.exists(D0LIVE):
            out["acceptance_subrun"]["d0_live_observations"] = json.load(open(D0LIVE))

    _ap = writesafety.resolve_out(os.path.join(HERE, "results", "analysis.json"),
                                 what="draft-recheck analysis",
                                 argv=_ws_sys.argv[1:], lane_work=WS_WORK)
    with open(_ap, "w") as fh:
        json.dump(out, fh, indent=1)
    print(json.dumps({k: v for k, v in out.items() if k in ("short", "long")
                      and isinstance(v, dict) and "verdict" in v}, indent=1))
    print("wrote", _ap)


if __name__ == "__main__":
    main()
