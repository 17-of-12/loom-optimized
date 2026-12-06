#!/usr/bin/env python3
"""diff_tables.py — apu-refprofile-20261206: diff the two per-kernel tables.

arm A = ours (production program BF 854354a3, deck inkling-apu-pool64)
arm B = theirs (reference Inkling-2-Mini-Swift a0c2d09a, deck copy draft_depth 0)

Both arms ran the identical request sequence (pf12 12,023 / pf78 78,020 / dec32 38,426 with
two warm-ups, then 8-vs-256; temperature 1.0), so the aggregate per-kernel totals are
directly comparable. Writes results/diff.md:

  1. common kernels: ours vs theirs total (ms) and avg (us), sorted by |Δ total| desc
     (Δ = ours − theirs; positive: we hold more device time)
  2. kernels present in only one arm, sorted by total
  3. the cumulative concentration curve of the positive difference (share of the total
     positive Δ by rank) — the verdict's "spread across N kernels" fallback
"""
import json
import os

BASE = os.path.dirname(os.path.abspath(__file__))
R = os.path.join(BASE, "results")
MAX_COMMON_ROWS = 200


def load(tag):
    return json.load(open(os.path.join(R, "table-%s.json" % tag)))


def avg_us(k, name):
    c, t = k[name]["count"], k[name]["ms"]
    return 1e3 * t / c if c else 0.0


def main():
    a = load("armA")    # ours
    b = load("armB")    # theirs
    ka, kb = a.get("kernels", {}), b.get("kernels", {})
    common = sorted(set(ka) & set(kb))
    ours_only = sorted(set(ka) - set(kb), key=lambda n: -ka[n]["ms"])
    theirs_only = sorted(set(kb) - set(ka), key=lambda n: -kb[n]["ms"])

    rows = []
    for n in common:
        ta, tb = ka[n]["ms"], kb[n]["ms"]
        ua, ub = avg_us(ka, n), avg_us(kb, n)
        rows.append((n, ta, tb, ta - tb, ua, ub, ka[n]["count"], kb[n]["count"]))
    rows.sort(key=lambda r: -abs(r[3]))

    pos = sorted((r[3] for r in rows if r[3] > 0), reverse=True)
    neg = sorted((r[3] for r in rows if r[3] < 0), reverse=True)
    sum_pos, sum_neg = sum(pos), sum(neg)

    L = []
    L.append("# Per-kernel diff — arm A (ours) vs arm B (reference)")
    L.append("")
    L.append("arm A: production program `854354a3` (Inkling-attnv2-pool64, f8/bf KV), deck `inkling-apu-pool64` (rows 4, ctx 196,608, prefix cache 16, draft_depth 0).")
    L.append("arm B: reference program `a0c2d09a` (Inkling-2-Mini-Swift, NVFP4+Q8_0, f16 KV, 248 kernel defs), copy of the production deck (name + model.path changed, draft_depth 0).")
    L.append("Same box (strix-play, gfx1151), same request sequence per arm (two warm-ups, pf12 12,023, pf78 78,020, dec32 38,426 x{1,1,8,256}), same profiling flags, temperature 1.0, one serve session per arm, HAL statistics at SIGTERM.")
    L.append("")
    L.append("## Session totals (renderer accounting: tokens = sum of served prompt tokens of the successful shape requests; warm-up requests' dispatches stay in busy, excluded from tokens)")
    L.append("")
    L.append("| arm | tokens | device busy ms | wall ms | ms/token | kernels |")
    L.append("|---|---|---|---|---|---|")
    for tag, d in (("A (ours)", a), ("B (reference)", b)):
        L.append("| %s | %s | %s | %s | %s | %d |" % (tag, d.get("tokens"), d.get("busy_ms"),
                                                 d.get("wall_ms"), d.get("ms_per_token_busy"),
                                                 len(d.get("kernels", {}))))
    L.append("")
    L.append("`dropped_records` / `dispatch_function_total` per arm are in `records.jsonl` (the `stats-check` rows); with a non-zero drop the busy totals are lower bounds on both sides (the lean-kernel rule).")
    L.append("")
    L.append("## Common kernels: %d (sorted by |Δ total|; Δ = ours − theirs, positive = we hold more time)" % len(rows))
    L.append("")
    L.append("| kernel | ours total ms | theirs total ms | Δ total ms | ours count | theirs count | ours avg us | theirs avg us | Δ avg us |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for n, ta, tb, d, ua, ub, ca, cb in rows[:MAX_COMMON_ROWS]:
        L.append("| %s | %.2f | %.2f | %+.2f | %d | %d | %.1f | %.1f | %+.1f |"
                 % (n, ta, tb, d, ca, cb, ua, ub, ua - ub))
    if len(rows) > MAX_COMMON_ROWS:
        L.append("| … %d more common kernels | | | | | | | | |" % (len(rows) - MAX_COMMON_ROWS))
    L.append("")
    L.append("## Kernels only in arm A (ours): %d (sorted by total)" % len(ours_only))
    L.append("")
    L.append("| kernel | count | total ms | avg us | ms/token |")
    L.append("|---|---|---|---|---|")
    toks_a = a.get("tokens") or 1
    for n in ours_only:
        L.append("| %s | %d | %.2f | %.1f | %.5f |"
                 % (n, ka[n]["count"], ka[n]["ms"], avg_us(ka, n), ka[n]["ms"] / toks_a))
    L.append("")
    L.append("## Kernels only in arm B (reference): %d (sorted by total)" % len(theirs_only))
    L.append("")
    L.append("| kernel | count | total ms | avg us | ms/token |")
    L.append("|---|---|---|---|---|")
    toks_b = b.get("tokens") or 1
    for n in theirs_only:
        L.append("| %s | %d | %.2f | %.1f | %.5f |"
                 % (n, kb[n]["count"], kb[n]["ms"], avg_us(kb, n), kb[n]["ms"] / toks_b))
    L.append("")
    L.append("## Concentration of the difference (common kernels only)")
    L.append("")
    L.append("Σ positive Δ (we hold more, common kernels): **%.2f ms** · Σ negative Δ (they hold more): **%.2f ms** · net: **%+.2f ms**"
             % (sum_pos, sum_neg, sum_pos + sum_neg))
    L.append("")
    L.append("| top-N kernels | share of Σ positive Δ |")
    L.append("|---|---|")
    cum = 0.0
    for i, v in enumerate(pos, 1):
        cum += v
        if i in (1, 2, 3, 5, 10, 20, 50, 100, len(pos)):
            L.append("| %d | %.1f%% |" % (i, 100.0 * cum / sum_pos if sum_pos else 0.0))
    for mark in (50, 80, 90):
        cum = 0.0
        for i, v in enumerate(pos, 1):
            cum += v
            if sum_pos and 100.0 * cum / sum_pos >= mark:
                L.append("")
                L.append("%d kernels carry ≥%d%% of the positive difference." % (i, mark))
                break
    L.append("")
    L.append("## Where each arm's time sits (context)")
    L.append("")
    L.append("| ours (arm A) top-20 by total | ms | | theirs (arm B) top-20 by total | ms |")
    L.append("|---|---|---|---|---|")
    ta20 = sorted(ka.items(), key=lambda kv: -kv[1]["ms"])[:20]
    tb20 = sorted(kb.items(), key=lambda kv: -kv[1]["ms"])[:20]
    for i in range(20):
        la = ta20[i][0].replace("|", "\\|") if i < len(ta20) else ""
        la_ms = ("%.1f" % ta20[i][1]["ms"]) if i < len(ta20) else ""
        lb = tb20[i][0].replace("|", "\\|") if i < len(tb20) else ""
        lb_ms = ("%.1f" % tb20[i][1]["ms"]) if i < len(tb20) else ""
        L.append("| %s | %s | | %s | %s |" % (la, la_ms, lb, lb_ms))
    out = os.path.join(R, "diff.md")
    open(out, "w").write("\n".join(L) + "\n")
    print(out)


if __name__ == "__main__":
    main()
