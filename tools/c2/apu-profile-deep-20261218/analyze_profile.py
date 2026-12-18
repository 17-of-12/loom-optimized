#!/usr/bin/env python3
"""Regenerate the steady-state step table for the 2026-12-18 current-program profile
(7f5aefe6 d3) from analysis/decode_dispatches.csv (dump of the q1-anchored decode window)."""
import csv, collections, json, statistics, pathlib
HERE = pathlib.Path(__file__).resolve().parent
rows = list(csv.DictReader(open(HERE / "analysis" / "decode_dispatches.csv")))
rows.sort(key=lambda r: float(r["start_ns"]))
q1 = [r for r in rows if r["kernel"] == "g_ink_attn_split_span_q1"]
starts = [float(q1[i * 8]["start_ns"]) for i in range(len(q1) // 8)]
bounds = starts + [max(float(r["end_ns"]) for r in rows)]
steps = []
for i in range(len(starts)):
    lo, hi = starts[i], bounds[i + 1]
    sr = [r for r in rows if lo <= float(r["start_ns"]) < hi]
    per = collections.defaultdict(float)
    for r in sr:
        per[r["kernel"]] += float(r["duration_ns"]) / 1e6
    steps.append((i + 1, hi - lo, len(sr), per))
# steady = first 17 steps: 8 q1 launches, q4 effectively empty, 1281 dispatches
steady = [s for s in steps if s[2] == 1281 and s[3].get("g_ink_attn_split_span_q1", 0) > 50]
agg = collections.defaultdict(list)
for _, _, _, per in steady:
    for k, v in per.items():
        agg[k].append(v)
total_mean = statistics.mean(sum(per.values()) for _, _, _, per in steady)
out = {"steady_steps": len(steady), "total_mean_ms": round(total_mean, 3),
       "step_totals_ms": [round(sum(p.values()), 3) for _, _, _, p in steady],
       "kernels": [{"kernel": k, "mean_ms": round(statistics.mean(v), 3),
                    "share_pct": round(100 * statistics.mean(v) / total_mean, 3)}
                   for k, v in sorted(agg.items(), key=lambda kv: -statistics.mean(kv[1]))]}
json.dump(out, open(HERE / "analysis" / "steady_report.json", "w"), indent=1)
with open(HERE / "analysis" / "steady_step_table.csv", "w", newline="") as fh:
    w = csv.writer(fh); w.writerow(["kernel", "mean_ms", "share_pct"])
    for x in out["kernels"]:
        w.writerow([x["kernel"], x["mean_ms"], x["share_pct"]])
print("steady_steps", len(steady), "mean_ms", round(total_mean, 3), "kernels", len(agg))
