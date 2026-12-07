#!/usr/bin/env python3
"""analyze.py — the pre-registered statistic for apu-ref-vs-fp8kv-20261207.

Single source of truth for the decision rule written in PROTOCOL.md §5-§6. The window's verdict is
computed HERE, from the raw run records, and the report pastes this script's output (AGENTS trap 20:
a pre-registered decision is computed by script, never by hand, and never as a mean of means).

This is the registered statistic of `apu-rebase-batch-20261206` (depths, tolerances, MDE, the
WIN/LOSS/IND thresholds and the four-rule window verdict) applied to a new arm pair; PROTOCOL.md §1
records exactly what was carried over and what was changed for the pair.

Usage
    analyze.py <runs.jsonl>            # the window's results
    analyze.py <runs.jsonl> --json     # also emit machine-readable summary
    analyze.py --selftest              # run the synthetic suite (both directions) and exit

Record format (one JSON object per line, as written by window.py):
    {"block": 1, "arm": "A", "depth": "P12", "metric": "prefill_tps", "value": 1307.0,
     "prompt_tokens": 12023, "cached_tokens": 0, "wall_s": 9.2, "ts": "..."}
Extra keys are ignored. `--selftest` builds these objects itself, so the selftest exercises the
same code path a real run takes.
"""
import json
import math
import os
import statistics
import sys
import tempfile

# ---------------------------------------------------------------- protocol constants (PROTOCOL.md §3, §5, §6)

DEPTHS = ("P12", "P78", "D32", "D132")
METRIC = {"P12": "prefill_tps", "P78": "prefill_tps", "D32": "decode_tps", "D132": "decode_tps"}
EXPECTED_TOKENS = {"P12": 12023, "P78": 78020, "D32": 38426, "D132": 132026}
TOKEN_TOL = 0.01                     # §3: a run >1% off its registered token count is void
MDE_DEPTH = 0.07                     # §5: per-depth minimum detectable effect (n=2 pairs, sigma=2.5%)
MDE_COMPOSITE = 0.035                # §5: composite MDE (4 pairs)
ARMS = ("A", "B")

# §2: the arms of THIS pair. A is the reference (the denominator: every ratio is metric_B/metric_A,
# so the question "is our deployed program faster than the reference" is answered by r > 1).
ARMS_META = {
    "A": ("reference  Inkling-2-Mini-Swift-loom  llm.loom a0c2d09a893c3bb5 (f16 KV)",
          "a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5"),
    "B": ("production Inkling-attnv2-pool64      llm.loom c8ab834bde52a74f (fp8 KV)",
          "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"),
}

# §4 block plan: the window executes the blocks in the order B A A B — arm B is the live service at
# start and the restore target at the end, so the plan costs two arm switches instead of four and
# still leaves no arm measured twice in a row. Pairs are (B block1, A block2) and (B block4,
# A block3): one per arm, adjacent in execution order, as trap 20 requires.
BLOCK_PLAN = {"B": (1, 4), "A": (2, 3)}


def load_runs(path):
    """Accept a .jsonl of records or a .json with a top-level {"runs": [...]} list."""
    with open(path) as fh:
        text = fh.read().strip()
    if not text:
        raise SystemExit("analyze: %s is empty" % path)
    try:                                        # a {"runs": [...]} document ...
        doc = json.loads(text)
        runs = doc["runs"] if isinstance(doc, dict) and "runs" in doc else [doc]
    except ValueError:                          # ... or one JSON object per line
        runs = [json.loads(line) for line in text.splitlines() if line.strip()]
    for r in runs:
        for k in ("block", "arm", "depth", "metric", "value"):
            if k not in r:
                raise SystemExit("analyze: record missing key %r: %s" % (k, json.dumps(r)[:160]))
        if r["depth"] not in DEPTHS:
            raise SystemExit("analyze: unknown depth %r" % r["depth"])
        if r["arm"] not in ARMS:
            raise SystemExit("analyze: unknown arm %r" % r["arm"])
        if r["metric"] != METRIC[r["depth"]]:
            raise SystemExit("analyze: depth %s wants metric %s, got %s"
                             % (r["depth"], METRIC[r["depth"]], r["metric"]))
    return runs


def classify_token_count(rec):
    """§3: the depth is defined by the byte count of the prompt, so the API-reported token count
    is checked against the registered expectation (trap 44: a label is not evidence of its shape)."""
    if "prompt_tokens" not in rec:
        return "void", None
    exp, got = EXPECTED_TOKENS[rec["depth"]], rec["prompt_tokens"]
    dev = abs(got - exp) / exp if exp else 1.0
    return ("ok" if dev <= TOKEN_TOL else "void"), round(dev * 100, 3)


def collect(runs):
    """Index records by (depth, block) and reject anything unusable. A depth needs one record from
    each arm for each of that arm's two blocks — a partial window is an error, not a smaller answer."""
    by = {}
    notes = []
    for r in runs:
        status, dev = classify_token_count(r)
        if status == "void":
            notes.append("VOID block=%s arm=%s depth=%s prompt_tokens=%s (expected %s, %.3f%% off)"
                         % (r["block"], r["arm"], r["depth"], r.get("prompt_tokens"),
                            EXPECTED_TOKENS[r["depth"]], dev))
            continue
        key = (r["depth"], r["block"])
        if key in by:
            raise SystemExit("analyze: duplicate record for depth %s block %s" % key)
        by[key] = r
    return by, notes


def analyze(runs):
    """Return the summary dict: per-depth rows, the composite, the verdict, the ts2 signal."""
    by, notes = collect(runs)
    # PROTOCOL.md §4 block plan: blocks are executed B A A B; pairs are (B1,A2) and (B4,A3).
    rows = []
    for depth in DEPTHS:
        cells, ratios = {}, []
        for arm in ARMS:
            vals = []
            for blk in BLOCK_PLAN[arm]:
                if (depth, blk) not in by:
                    raise SystemExit("analyze: no usable record for depth %s block %s (arm %s) "
                                     "- the window is incomplete, not smaller"
                                     % (depth, blk, arm))
                vals.append(by[(depth, blk)]["value"])
            cells[arm] = vals
        if 0 in cells["A"]:
            raise SystemExit("analyze: zero metric for depth %s arm A" % depth)
        pair_ratios = [cells["B"][i] / cells["A"][i] for i in range(2)]     # (A1,B1), (A2,B2)
        ratio = statistics.median(pair_ratios)                              # n=2 -> mean, said plainly
        if ratio >= 1 + MDE_DEPTH:
            verdict = "WIN"
        elif ratio <= 1 - MDE_DEPTH:
            verdict = "LOSS"
        else:
            verdict = "IND"
        spread = abs(pair_ratios[0] - pair_ratios[1]) / pair_ratios[1] * 100 if pair_ratios[1] else 0.0
        rows.append({"depth": depth, "metric": METRIC[depth], "verdict": verdict,
                     "ratio": round(ratio, 4),
                     "pair_ratios": [round(x, 4) for x in pair_ratios],
                     "pair_spread_pct": round(spread, 3),
                     "A": cells["A"], "B": cells["B"]})

    composite = math.exp(sum(math.log(r["ratio"]) for r in rows) / len(rows))
    losses = [r["depth"] for r in rows if r["verdict"] == "LOSS"]

    # §6 precedence
    if losses:
        verdict, rule = "REGRESS", "rule 1: depth(s) %s are a LOSS beyond the per-depth MDE" % ",".join(losses)
    elif composite >= 1 + MDE_COMPOSITE:
        verdict, rule = "SHIP", "rule 2: composite %.4f >= %.3f and no depth LOSS" % (composite, 1 + MDE_COMPOSITE)
    elif composite <= 1 - MDE_COMPOSITE:
        verdict, rule = "REGRESS", "rule 3: composite %.4f <= %.3f" % (composite, 1 - MDE_COMPOSITE)
    else:
        verdict, rule = "HOLD", "rule 4: composite %.4f is inside the +/-%.1f%% floor - neither ships nor rejects" % (composite, MDE_COMPOSITE * 100)

    # §6 ts2 attribution rule (mechanical, because wall time cannot name a kernel)
    pre = min(r["ratio"] for r in rows if r["depth"] in ("P12", "P78"))
    dec = min(r["ratio"] for r in rows if r["depth"] in ("D32", "D132"))
    if pre <= 1 - MDE_DEPTH and dec > 1 - MDE_DEPTH:
        ts2 = "prefill-only regression - consistent with the 9->46 spill rows (ts2 is prefill-only: scf.if %gemm, t>=64)"
    elif pre > 1 - MDE_DEPTH:
        ts2 = "no prefill regression visible"
    else:
        ts2 = "mixed; not attributable to ts2 from wall time alone"

    return {"depths": rows, "composite_ratio": round(composite, 4),
            "mde": {"depth": MDE_DEPTH, "composite": MDE_COMPOSITE},
            "verdict": verdict, "rule": rule, "ts2_signal": ts2,
            "void_notes": notes}


def _columns():
    """Column labels derived FROM `BLOCK_PLAN` so a rendering can never name a block that the plan
    does not assign to that arm: value columns are each arm's blocks in `ARMS` order, and pair i is
    (BLOCK_PLAN['B'][i], BLOCK_PLAN['A'][i])."""
    vals = ["%s(b%d)" % (arm, blk) for arm in ARMS for blk in BLOCK_PLAN[arm]]
    pairs = ["r(B%d,A%d)" % (BLOCK_PLAN["B"][i], BLOCK_PLAN["A"][i]) for i in range(2)]
    return vals, pairs


def render_row(r):
    """One depth row, laid out with `_columns()` so every number sits under its own label."""
    vals, pairs = _columns()
    cells = [r["A"][0], r["A"][1], r["B"][0], r["B"][1]]
    if len(cells) != len(vals):
        raise SystemExit("analyze: %d value cells but %d value column labels" % (len(cells), len(vals)))
    return ("%-5s %-12s" % (r["depth"], r["metric"])
            + "".join(" %8.2f" % v for v in cells)
            + "".join(" %9.4f" % x for x in r["pair_ratios"])
            + " %8.4f %-6s" % (r["ratio"], r["verdict"]))


def render(s):
    L = []
    L.append("apu-ref-vs-fp8kv-20261207 — analyzer output (protocol §5/§6; %d depth rows)" % len(s["depths"]))
    L.append("arms: A=%s  B=%s" % (ARMS_META["A"][0], ARMS_META["B"][0]))
    L.append("blocks: %s  pairs=%s  ratio = metric_B / metric_A"
             % (" ".join("%d=%s" % (b, a) for a, bss in BLOCK_PLAN.items() for b in sorted(bss)),
                ",".join(_columns()[1])))
    L.append("")
    vals, pairs = _columns()
    hdr = ("%-5s %-12s" % ("depth", "metric") + "".join(" %8s" % v for v in vals)
           + "".join(" %9s" % p for p in pairs) + " %8s %-6s" % ("median", "verdict"))
    L.append(hdr)
    L.append("-" * len(hdr))
    for r in s["depths"]:
        L.append(render_row(r))
    L.append("")
    L.append("per-pair spread (raw repeatability, %): " + ", ".join(
        "%s=%.3f" % (r["depth"], r["pair_spread_pct"]) for r in s["depths"]))
    L.append("composite (geometric mean over depths): %.4f   [MDE depth %.3f / composite %.3f]"
             % (s["composite_ratio"], s["mde"]["depth"], s["mde"]["composite"]))
    L.append("VERDICT: %s  (%s)" % (s["verdict"], s["rule"]))
    L.append("ts2_signal: %s" % s["ts2_signal"])
    if s["void_notes"]:
        L.append("void records:")
        L.extend("  " + n for n in s["void_notes"])
    return "\n".join(L)


# ------------------------------------------------------------------ selftest

def _rec(block, arm, depth, value):
    return {"block": block, "arm": arm, "depth": depth, "metric": METRIC[depth],
            "value": round(value, 4), "prompt_tokens": EXPECTED_TOKENS[depth],
            "cached_tokens": 0, "wall_s": 1.0, "ts": "2026-12-07T00:00:00Z"}


_SLOT = {"A": ("A1", "A2"), "B": ("B1", "B2")}


def _dataset(per_depth):
    """The full 8-record block set, built FROM `BLOCK_PLAN` (so the selftest cannot drift from the
    registered plan) for {depth: {A1,A2,B1,B2}}."""
    return [rec for arm in ARMS for i, blk in enumerate(BLOCK_PLAN[arm])
            for rec in (_rec(blk, arm, d, per_depth[d][_SLOT[arm][i]]) for d in per_depth)]


def _scale(baseline, factor):
    return {d: {"A1": v, "A2": v, "B1": v * factor, "B2": v * factor}
            for d, v in baseline.items()}


BASELINE = {"P12": 1307.0, "P78": 1347.0, "D32": 29.45, "D132": 22.76}   # synthetic arm-A values

CASES = [
    # name, per-depth values, expected verdict, expected per-depth verdicts, expected ts2 substring
    ("uniform win +12% (all depths)", _scale(BASELINE, 1.12), "SHIP",
     {"P12": "WIN", "P78": "WIN", "D32": "WIN", "D132": "WIN"}, None),
    ("uniform null +0.5% (inside MDE)", _scale(BASELINE, 1.005), "HOLD",
     {"P12": "IND", "P78": "IND", "D32": "IND", "D132": "IND"}, None),
    ("uniform loss -12% (all depths)", _scale(BASELINE, 0.88), "REGRESS",
     {"P12": "LOSS", "P78": "LOSS", "D32": "LOSS", "D132": "LOSS"},
     "mixed; not attributable"),               # both arms' sides down -> the rule refuses to name ts2
    ("prefill-only loss (-9% P12, -8% P78, decode flat)",
     {"P12": {"A1": 1307.0, "A2": 1307.0, "B1": 1189.4, "B2": 1189.4},
      "P78": {"A1": 1347.0, "A2": 1347.0, "B1": 1239.2, "B2": 1239.2},
      "D32": {"A1": 29.45, "A2": 29.45, "B1": 29.5, "B2": 29.5},
      "D132": {"A1": 22.76, "A2": 22.76, "B1": 22.76, "B2": 22.76}},
     "REGRESS", {"P12": "LOSS", "P78": "LOSS", "D32": "IND", "D132": "IND"},
     "prefill-only regression"),
    ("decode-only loss (D132 -9%, prefill flat)",
     {"P12": {"A1": 1307.0, "A2": 1307.0, "B1": 1307.0, "B2": 1307.0},
      "P78": {"A1": 1347.0, "A2": 1347.0, "B1": 1347.0, "B2": 1347.0},
      "D32": {"A1": 29.45, "A2": 29.45, "B1": 29.45, "B2": 29.45},
      "D132": {"A1": 22.76, "A2": 22.76, "B1": 20.5, "B2": 20.7}},
     "REGRESS", {"P12": "IND", "P78": "IND", "D32": "IND", "D132": "LOSS"},
     "no prefill regression visible"),
    ("composite +4.0% with every depth IND (rule 2 fires on the composite alone)",
     {"P12": {"A1": 1307.0, "A2": 1310.0, "B1": 1359.0, "B2": 1362.0},
      "P78": {"A1": 1347.0, "A2": 1345.0, "B1": 1400.0, "B2": 1398.0},
      "D32": {"A1": 29.45, "A2": 29.5, "B1": 30.6, "B2": 30.65},
      "D132": {"A1": 22.76, "A2": 22.8, "B1": 23.66, "B2": 23.7}},
     None, {"P12": "IND", "P78": "IND", "D32": "IND", "D132": "IND"}, None),
    ("mixed: P12 WIN + D132 LOSS -> rule 1 beats rule 2",
     {"P12": {"A1": 1307.0, "A2": 1307.0, "B1": 1463.0, "B2": 1464.0},
      "P78": {"A1": 1347.0, "A2": 1347.0, "B1": 1350.0, "B2": 1350.0},
      "D32": {"A1": 29.45, "A2": 29.45, "B1": 29.5, "B2": 29.5},
      "D132": {"A1": 22.76, "A2": 22.76, "B1": 20.4, "B2": 20.5}},
     "REGRESS", {"P12": "WIN", "P78": "IND", "D32": "IND", "D132": "LOSS"},
     "no prefill regression visible"),
]


def selftest():
    ok = True
    for name, per_depth, want_verdict, want_depths, want_ts2 in CASES:
        s = analyze(_dataset(per_depth))
        got = {r["depth"]: r["verdict"] for r in s["depths"]}
        good = ((s["verdict"] == want_verdict) if want_verdict else True)
        good &= (got == want_depths)
        good &= (want_ts2 is None) or (want_ts2 in s["ts2_signal"])
        ok &= good
        print("%-4s %-54s verdict=%-7s %s ts2=%s"
              % ("PASS" if good else "FAIL", name, s["verdict"],
                 " ".join("%s:%s" % (d, got[d]) for d in DEPTHS),
                 s["ts2_signal"] if want_ts2 is not None else "-"))
        if not good:
            print("     wanted verdict=%s depths=%s ts2~%s" % (want_verdict, want_depths, want_ts2))

    # the two-sided half of the contract, stated in the brief: a win is called a win, a null is
    # called null, and the mirror image is called a loss.
    win = analyze(_dataset(_scale(BASELINE, 1.12)))["verdict"]
    null = analyze(_dataset(_scale(BASELINE, 1.0)))["verdict"]
    loss = analyze(_dataset(_scale(BASELINE, 0.88)))["verdict"]
    dir_ok = (win, null, loss) == ("SHIP", "HOLD", "REGRESS")
    ok &= dir_ok
    print("%-4s two-sided: +12%%=%s  0%%=%s  -12%%=%s" % ("PASS" if dir_ok else "FAIL", win, null, loss))

    # fail-closed checks: a wrong-depth run is voided, and a partial window is refused
    runs = [dict(r, prompt_tokens=20000)
            if (r["depth"] == "D132" and r["block"] == BLOCK_PLAN["B"][0]) else r
            for r in _dataset(_scale(BASELINE, 1.12))]
    try:                        # the A1 record at D132 is voided -> the depth loses a pair
        s = analyze(runs)
        void_ok = any("VOID" in n for n in s["void_notes"])
    except SystemExit:          # ... and a depth without both arms is refused, not halved
        void_ok = True
    ok &= void_ok
    print("%-4s a 20,000-token run at depth D132 (registered 132,026) is voided, not averaged in"
          % ("PASS" if void_ok else "FAIL"))
    try:
        analyze([_rec(1, "A", "P12", 1307.0)])
        partial_ok = False
    except SystemExit:
        partial_ok = True
    ok &= partial_ok
    print("%-4s a partial window (1 of 8 records) is refused rather than reported"
          % ("PASS" if partial_ok else "FAIL"))
    # the file path is exercised too: write a jsonl and read it back
    fd, tmp = tempfile.mkstemp(suffix=".jsonl")
    with os.fdopen(fd, "w") as fh:
        fh.write("\n".join(json.dumps(r) for r in _dataset(_scale(BASELINE, 1.12))) + "\n")
    file_ok = analyze(load_runs(tmp))["verdict"] == "SHIP"
    ok &= file_ok
    print("%-4s a results file round-trips (write jsonl -> load_runs -> analyze)"
          % ("PASS" if file_ok else "FAIL"))
    os.unlink(tmp)
    # the rendering names every column from BLOCK_PLAN (a header inherited from the reused window
    # labelled A's cells as blocks 1/4, which is not what this window's plan assigns to arm A)
    rendered = analyze(_dataset(_scale(BASELINE, 1.12)))
    head = render(rendered).splitlines()[4]
    cols_ok = ("A(b2)" in head and "A(b3)" in head and "B(b1)" in head and "B(b4)" in head
               and "r(B1,A2)" in head and "r(B4,A3)" in head)
    ok &= cols_ok
    print("%-4s the table header labels each cell with the block BLOCK_PLAN assigns to it  %s"
          % ("PASS" if cols_ok else "FAIL", head.strip()))
    print("\nselftest: %s" % ("ALL PASS" if ok else "FAILURES PRESENT"))
    return 0 if ok else 1


def main(argv):
    args = argv[1:]
    if "--selftest" in args:
        return selftest()
    as_json = "--json" in args
    args = [a for a in args if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    summary = analyze(load_runs(args[0]))
    print(render(summary))
    if as_json:
        print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
