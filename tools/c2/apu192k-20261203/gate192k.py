#!/usr/bin/env python3
"""gate192k.py — the pre-registered gate for the 192K A/B on strix-play (window apu192k-20261203).

Work package B of docs/INKLING-APU-PROGRAM.md: stock fp8 KV (A) vs int8v3 KV (B) vs attnv2
attention (C), at context_capacity 196,608, three interleaved blocks per arm
(A1 B1 C1 | C2 B2 A2 | A3 B3 C3), fresh server per arm, 5 fresh 192K requests per arm with
max_tokens 512.

This file was written and selftested BEFORE the first measurement of the window (the whole
point of a pre-registered gate: AGENTS.md rule 20 — "a pre-registered rule must be computed by
script, not by hand ... the report must paste that analyzer's output").

Usage
  gate192k.py --selftest              four (plus two) synthetic verdicts, printed verbatim
  gate192k.py <results-dir>           verdict from the files the window produced

Results-dir layout (one set per block tag, tags A1 A2 A3 B1 B2 B3 C1 C2 C3):
  driver-<TAG>.jsonl    harness driver.py output (one JSON line per request)
  regime-<TAG>.log      harness regime.sh output (kfd_clients / sclk samples)
  metrics-<TAG>.txt, status-<TAG>.json, kern-<TAG>.json are recorded by the arm but are not
  inputs to the verdict — they are evidence reported alongside it.

PRE-REGISTERED RULES, evaluated in this order; the first failing rule names the verdict:

  R0 DATA        every one of the nine blocks must exist and carry >= 3 kept requests. A block's
                 kept requests are its `kind=="new"` records after discarding the first two fresh
                 requests of that block as cold-start (the cold-start transient is 4-5x,
                 INKLING-APU-PROGRAM work package B). `kind=="ping"` records are harness burn-in
                 and are never measured.                          else VOID_DATA
  R1 WARM        every kept request must report usage.prompt_tokens and usage.cached_tokens
                 non-null with   prompt_tokens - cached_tokens <= 8192.   else VOID_WARM
  R2 REGIME      every block's regime log must have >= 90% of its samples showing exactly
                 1 KFD client AND sclk >= 2760 MHz.                  else VOID_REGIME
  R3 HEAD2HEAD   the three per-block int8-vs-v2 ratios  r_i = mean(B_i) / mean(C_i)  must all be
                 on the same side of 1.0 AND |median(r_1,r_2,r_3) - 1| >= 0.05.
                                                                 else INCONCLUSIVE (head2head-low-effect)
                 winner := int8 if median(r) > 1 else v2
  R4 RESOLUTION  every effect the verdict rests on must exceed the within-arm spread it is
                 measured against.  spread(X) := (max-min)/min over X's three block means.
                 For winner-vs-stock and winner-vs-loser require
                     |m1/m2 - 1| >= max(spread(m1), spread(m2))
                 and also |median(r)-1| >= max(spread(int8), spread(v2)).   else INCONCLUSIVE (resolution)
  R5 BAR         the winner must clear its pre-registered bar against stock:
                 int8 >= +5%, v2 >= +20%.                                                        else INCONCLUSIVE (bar)
  R6             SHIP_INT8 / SHIP_V2
"""
import glob
import json
import os
import re
import sys

ARM_TAGS = {"stock": ["A1", "A2", "A3"], "int8": ["B1", "B2", "B3"], "v2": ["C1", "C2", "C3"]}
COLD_DISCARD = 2          # first two fresh requests per block are cold-start
MIN_KEEP = 3
WARM_MAX_UNCACHED = 8192  # prompt_tokens - cached_tokens on kept requests
REGIME_MIN_GOOD = 0.90    # fraction of samples with 1 KFD client and sclk >= 2760
REGIME_MIN_SCLK = 2760    # MHz
H2H_MIN = 0.05            # |median int8/v2 ratio - 1| must be at least this
BAR = {"int8": 0.05, "v2": 0.20, "stock": None}


# --------------------------------------------------------------------------- parsing

def parse_driver(path):
    """driver.py jsonl -> (kept tok/s list, kept (prompt_tokens, cached_tokens) pairs)."""
    recs = []
    for line in open(path):
        line = line.strip()
        if not line:
            continue
        try:
            recs.append(json.loads(line))
        except ValueError:
            continue
    fresh = [r for r in recs if r.get("kind") == "new"]
    kept = fresh[COLD_DISCARD:]
    rates = [r.get("tok_s") for r in kept]
    pairs = [((r.get("usage") or {}).get("prompt"), (r.get("usage") or {}).get("cached"))
             for r in kept]
    return rates, pairs


SCLK_RE = re.compile(r"(\d{3,5})\s*Mhz", re.IGNORECASE)
KFD_RE = re.compile(r"kfd_clients:\s*(\d+)")


def parse_regime(path):
    """regime.sh log -> [(kfd_clients, max_sclk_mhz), ...] for the '--- <ts>' samples."""
    samples, cur = [], None
    for line in open(path):
        if line.startswith("--- "):
            if cur is not None:
                samples.append(cur)
            cur = [None, None]
            continue
        m = KFD_RE.search(line)
        if m and cur is not None:
            cur[0] = int(m.group(1))
            continue
        m = SCLK_RE.search(line)
        if m and cur is not None:
            cur[1] = max(cur[1] or 0, int(m.group(1)))
    if cur is not None:
        samples.append(cur)
    return samples


def load_results_dir(d):
    """blocks[tag] = {'rates': [...], 'pairs': [...], 'regime': [...]}"""
    blocks = {}
    for arm, tags in ARM_TAGS.items():
        for tag in tags:
            dj, rg = os.path.join(d, "driver-%s.jsonl" % tag), os.path.join(d, "regime-%s.log" % tag)
            if not (os.path.exists(dj) and os.path.exists(rg)):
                continue
            rates, pairs = parse_driver(dj)
            blocks[tag] = {"rates": rates, "pairs": pairs, "regime": parse_regime(rg), "arm": arm}
    return blocks


# --------------------------------------------------------------------------- rules

def mean(xs):
    return sum(xs) / float(len(xs))


def median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def spread(rates):
    """relative within-block-set spread: (max-min)/min, i.e. the worst-case relative wobble."""
    if len(rates) < 2:
        return 0.0
    hi, lo = max(rates), min(rates)
    return 0.0 if lo <= 0 else (hi - lo) / float(lo)


def regime_frac(samples):
    if not samples:
        return 0.0
    good = sum(1 for kfd, sclk in samples if kfd == 1 and sclk is not None and sclk >= REGIME_MIN_SCLK)
    return good / float(len(samples))


def evaluate(blocks):
    """blocks: {tag: {'arm','rates','pairs','regime'}} -> verdict dict."""
    out = {"rules": [], "verdict": None, "numbers": {}}

    def note(rule, ok, msg):
        out["rules"].append({"rule": rule, "ok": bool(ok), "detail": msg})

    # R0 DATA
    missing = [t for arm, tags in ARM_TAGS.items() for t in tags if t not in blocks]
    thin = {t: len(blocks[t]["rates"]) for t in blocks if len(blocks[t]["rates"]) < MIN_KEEP}
    if missing or thin:
        note("R0_DATA", False, "missing=%s thin=%s need>=%d kept per block"
             % (missing, thin, MIN_KEEP))
        out["verdict"] = "VOID_DATA"
        return out
    note("R0_DATA", True, "9 blocks, %s kept requests per block"
         % {t: len(blocks[t]["rates"]) for t in sorted(blocks)})

    arm_rates = {arm: [r for t in tags for r in blocks[t]["rates"]] for arm, tags in ARM_TAGS.items()}
    block_mean = {t: mean(blocks[t]["rates"]) for arm, tags in ARM_TAGS.items() for t in tags}
    arm_mean = {arm: mean(v) for arm, v in arm_rates.items()}
    out["numbers"] = {
        "block_mean_tok_s": {t: round(block_mean[t], 4) for t in sorted(block_mean)},
        "arm_mean_tok_s": {a: round(v, 4) for a, v in sorted(arm_mean.items())},
        "arm_spread_rel": {a: round(spread(arm_rates[a]), 6) for a in sorted(arm_rates)},
        "kept_per_block": {t: len(blocks[t]["rates"]) for t in sorted(blocks)},
    }

    # R1 WARM
    bad = []
    for t, b in blocks.items():
        for pt, ct in b["pairs"]:
            if pt is None or ct is None or (pt - ct) > WARM_MAX_UNCACHED:
                bad.append([t, pt, ct])
    if bad:
        note("R1_WARM", False, "prompt_tokens-cached_tokens>%d on kept requests: %s"
             % (WARM_MAX_UNCACHED, bad))
        out["verdict"] = "VOID_WARM"
        return out
    note("R1_WARM", True, "every kept request has prompt_tokens-cached_tokens<=%d"
         % WARM_MAX_UNCACHED)

    # R2 REGIME
    fracs = {t: regime_frac(blocks[t]["regime"]) for t in sorted(blocks)}
    out["numbers"]["regime_good_frac"] = {t: round(v, 4) for t, v in fracs.items()}
    bad = {t: round(v, 4) for t, v in fracs.items() if v < REGIME_MIN_GOOD}
    if bad:
        note("R2_REGIME", False, "blocks under %.0f%% good samples (1 KFD client and sclk>=%d): %s"
             % (REGIME_MIN_GOOD * 100, REGIME_MIN_SCLK, bad))
        out["verdict"] = "VOID_REGIME"
        return out
    note("R2_REGIME", True, "all 9 blocks >= %.0f%% samples with 1 KFD client and sclk>=%d MHz"
         % (REGIME_MIN_GOOD * 100, REGIME_MIN_SCLK))

    # R3 HEAD2HEAD
    a1, b1, c1 = block_mean["B1"], block_mean["C1"], None
    ratios = [block_mean["B%d" % i] / block_mean["C%d" % i] for i in (1, 2, 3)]
    out["numbers"]["int8_vs_v2_block_ratios"] = [round(r, 6) for r in ratios]
    med = median(ratios)
    out["numbers"]["int8_vs_v2_median_ratio"] = round(med, 6)
    same_side = all(r > 1.0 for r in ratios) or all(r < 1.0 for r in ratios)
    if not same_side:
        note("R3_HEAD2HEAD", False, "per-block int8/v2 ratios %s straddle 1.0" % [round(r, 6) for r in ratios])
        out["verdict"] = "INCONCLUSIVE"
        out["reason"] = "head2head-unsided"
        return out
    if abs(med - 1.0) < H2H_MIN:
        note("R3_HEAD2HEAD", False, "|median(ratio)-1|=%.4f < %.2f (ratios %s)"
             % (abs(med - 1.0), H2H_MIN, [round(r, 6) for r in ratios]))
        out["verdict"] = "INCONCLUSIVE"
        out["reason"] = "head2head-low-effect"
        return out
    note("R3_HEAD2HEAD", True, "ratios %s all %s of 1.0, |median-1|=%.4f >= %.2f"
         % ([round(r, 6) for r in ratios], "above" if med > 1 else "below", abs(med - 1.0), H2H_MIN))
    winner = "int8" if med > 1.0 else "v2"
    loser = "v2" if winner == "int8" else "int8"
    out["numbers"]["winner"] = winner

    # R4 RESOLUTION
    checks = []
    for (x, y) in [(winner, "stock"), (winner, loser)]:
        eff = abs(arm_mean[x] / arm_mean[y] - 1.0)
        floor = max(spread(arm_rates[x]), spread(arm_rates[y]))
        checks.append({"pair": "%s/%s" % (x, y), "effect": round(eff, 6), "spread_floor": round(floor, 6),
                       "ok": eff >= floor})
    h2h_eff = abs(med - 1.0)
    h2h_floor = max(spread(arm_rates["int8"]), spread(arm_rates["v2"]))
    checks.append({"pair": "head2head_median", "effect": round(h2h_eff, 6),
                   "spread_floor": round(h2h_floor, 6), "ok": h2h_eff >= h2h_floor})
    bad = [c for c in checks if not c["ok"]]
    out["numbers"]["resolution_checks"] = checks
    if bad:
        note("R4_RESOLUTION", False, "effect smaller than within-arm spread: %s" % bad)
        out["verdict"] = "INCONCLUSIVE"
        out["reason"] = "resolution"
        return out
    note("R4_RESOLUTION", True, "every effect >= the within-arm spread it is measured against: %s" % checks)

    # R5 BAR
    eff = arm_mean[winner] / arm_mean["stock"] - 1.0
    need = BAR[winner]
    if eff < need:
        note("R5_BAR", False, "%s vs stock = %.2f%% < required %.0f%%" % (winner, eff * 100, need * 100))
        out["verdict"] = "INCONCLUSIVE"
        out["reason"] = "bar"
        return out
    note("R5_BAR", True, "%s vs stock = %.2f%% >= %.0f%%" % (winner, eff * 100, need * 100))

    out["verdict"] = "SHIP_INT8" if winner == "int8" else "SHIP_V2"
    return out


def render(v):
    lines = ["verdict: %s%s" % (v["verdict"], (" (reason: %s)" % v["reason"]) if v.get("reason") else "")]
    for r in v["rules"]:
        lines.append("  [%s] %s: %s" % ("PASS" if r["ok"] else "FAIL", r["rule"], r["detail"]))
    return "\n".join(lines)


# --------------------------------------------------------------------------- selftest

def synth(rates_by_tag, pairs=None, regime=None):
    """build a blocks dict; every block gets `pairs` (defaults to a warm 192512/188416 pair)
    and a regime log with 10 good samples."""
    pairs = pairs if pairs is not None else [(192512, 188416), (192512, 188416), (192512, 188416)]
    regime = regime if regime is not None else [(1, 2800)] * 10
    out = {}
    for tag, rates in rates_by_tag.items():
        arm = "stock" if tag.startswith("A") else ("int8" if tag.startswith("B") else "v2")
        out[tag] = {"arm": arm, "rates": rates, "pairs": pairs, "regime": regime}
    return out


def blockset(stock, int8, v2):
    b = {}
    for i, r in enumerate(stock, 1):
        b["A%d" % i] = {"arm": "stock", "rates": r, "pairs": [(192512, 188416)] * len(r),
                        "regime": [(1, 2800)] * 10}
    for i, r in enumerate(int8, 1):
        b["B%d" % i] = {"arm": "int8", "rates": r, "pairs": [(192512, 188416)] * len(r),
                        "regime": [(1, 2800)] * 10}
    for i, r in enumerate(v2, 1):
        b["C%d" % i] = {"arm": "v2", "rates": r, "pairs": [(192512, 188416)] * len(r),
                        "regime": [(1, 2800)] * 10}
    return b


SELFTESTS = [
    ("SHIP_INT8", blockset([[18.00, 18.05, 18.10], [17.95, 18.00, 18.05], [18.05, 18.10, 18.15]],
                           [[24.60, 24.65, 24.70], [24.40, 24.45, 24.50], [24.80, 24.85, 24.90]],
                           [[20.10, 20.15, 20.20], [20.00, 20.05, 20.10], [20.30, 20.35, 20.40]])),
    ("SHIP_V2", blockset([[18.00, 18.05, 18.10], [17.95, 18.00, 18.05], [18.05, 18.10, 18.15]],
                         [[20.10, 20.15, 20.20], [20.00, 20.05, 20.10], [20.30, 20.35, 20.40]],
                         [[24.60, 24.65, 24.70], [24.40, 24.45, 24.50], [24.80, 24.85, 24.90]])),
    ("INCONCLUSIVE-low-effect", blockset([[18.00, 18.05, 18.10], [17.95, 18.00, 18.05], [18.05, 18.10, 18.15]],
                                         [[20.10, 20.15, 20.20], [20.00, 20.05, 20.10], [20.30, 20.35, 20.40]],
                                         [[19.70, 19.75, 19.80], [19.65, 19.70, 19.75], [19.80, 19.85, 19.90]])),
    ("VOID-regime", blockset([[18.00, 18.05, 18.10], [17.95, 18.00, 18.05], [18.05, 18.10, 18.15]],
                             [[20.10, 20.15, 20.20], [20.00, 20.05, 20.10], [20.30, 20.35, 20.40]],
                             [[24.60, 24.65, 24.70], [24.40, 24.45, 24.50], [24.80, 24.85, 24.90]],
                             ) | {"A1": {"arm": "stock", "rates": [18.00, 18.05, 18.10],
                                         "pairs": [(192512, 188416)] * 3,
                                         "regime": [(1, 2800)] * 2 + [(0, 704)] * 8}}),
    ("VOID-warm(extra)", blockset([[18.00, 18.05, 18.10], [17.95, 18.00, 18.05], [18.05, 18.10, 18.15]],
                                  [[20.10, 20.15, 20.20], [20.00, 20.05, 20.10], [20.30, 20.35, 20.40]],
                                  [[24.60, 24.65, 24.70], [24.40, 24.45, 24.50], [24.80, 24.85, 24.90]],
                                  ) | {"A1": {"arm": "stock", "rates": [18.00, 18.05, 18.10],
                                              "pairs": [(192512, 0)] * 3,
                                              "regime": [(1, 2800)] * 10}}),
    ("VOID-data(extra)", {t: b for t, b in blockset([[18.0, 18.05, 18.1]], [[20.1] * 3], [[24.6] * 3]).items()
                          if t != "A3"}),
]


def selftest():
    for name, blocks in SELFTESTS:
        v = evaluate(blocks)
        head = "SELFTEST %-20s -> %s" % (name, v["verdict"])
        if v.get("reason"):
            head += " (%s)" % v["reason"]
        print(head)
        for r in v["rules"]:
            print("    [%s] %s: %s" % ("PASS" if r["ok"] else "FAIL", r["rule"], r["detail"]))


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return
    if args[0] == "--selftest":
        selftest()
        return
    d = args[0]
    blocks = load_results_dir(d)
    v = evaluate(blocks)
    print("gate192k %s" % d)
    print(render(v))
    print("numbers: %s" % json.dumps(v["numbers"], sort_keys=True))
    missing = [t for arm, tags in ARM_TAGS.items() for t in tags if t not in blocks]
    if missing:
        print("missing blocks: %s" % missing)


if __name__ == "__main__":
    main()
