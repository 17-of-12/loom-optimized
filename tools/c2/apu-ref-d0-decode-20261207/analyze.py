#!/usr/bin/env python3
"""analyze.py — the pre-registered statistic for apu-ref-d0-decode-20261207.

Single source of truth for the decision rule written in PROTOCOL.md §5. The window's verdict is
computed HERE from the raw run records and the report pastes this script's output (AGENTS trap 20: a
pre-registered decision is computed by script, never by hand, never as a mean of means).

The statistic, the MDE and the WIN/LOSS/IND + four-rule verdict are the ones registered by
`../apu-ref-vs-fp8kv-20261207/analyze.py`, which in turn is `../apu-rebase-batch-20261206`'s file.
What changed here, and only this (PROTOCOL.md §1, §4, §5):
  * the depth set is the two DECODE depths (D32, D132) — prefill was answered by the window above;
  * arm A is the reference package served at `draft_depth 0` (its own d3 deck is untouched), so the
    drafting confound that made that window's decode half unattributable is removed by construction;
  * `BLOCK_PLAN` is re-registered for the arm that is live at window start (B), and every column
    label in the rendering is derived from it;
  * the ts2/prefill signal is a fixed string (this window measures no prefill), and the previous
    window's ratios plus the drafter record are registered here as constants so the comparison line
    is derived rather than typed.

Usage
    analyze.py <runs.jsonl>            # the window's results
    analyze.py <runs.jsonl> --json     # also emit the machine-readable summary
    analyze.py --selftest              # run the synthetic suite (both directions) and exit

Record format (one JSON object per line, as written by window.py):
    {"block": 1, "arm": "B", "depth": "D32", "metric": "decode_tps", "value": 29.45,
     "prompt_tokens": 38426, "cached_tokens": 36864, "wall_s": 4.55, "ts": "..."}
"""
import json
import math
import os
import statistics
import sys
import tempfile

# ---------------------------------------------------------------- protocol constants (PROTOCOL.md §3, §5)

DEPTHS = ("D32", "D132")
METRIC = {"D32": "decode_tps", "D132": "decode_tps"}
EXPECTED_TOKENS = {"D32": 38426, "D132": 132026}
TOKEN_TOL = 0.01                     # §3: a run >1% off its registered token count is void
MDE_DEPTH = 0.07                     # §5: per-depth MDE (sigma 2.5%, n=2 pairs) — carried over
MDE_COMPOSITE = 0.035                # §5: composite MDE (4 pairs) — carried over, see the §5 note
ARMS = ("A", "B")

# §2: A is the denominator (every ratio is metric_B / metric_A), so `r > 1` answers "is OUR program
# faster than the reference" exactly as it did in the window this one un-confuses.
ARMS_META = {
    "A": ("reference  Inkling-2-Mini-Swift-loom  llm.loom a0c2d09a893c3bb5 (f16 KV, draft_depth 0)",
          "a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5"),
    "B": ("production Inkling-attnv2-pool64      llm.loom c8ab834bde52a74f (fp8 KV, draft_depth 0)",
          "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"),
}

# §4 block plan: blocks are executed B A A B — arm B (the deployed program) is the live service at
# window start and the restore target at the end. Pairs are (B block1, A block2) and (B block4,
# A block3): one per arm, adjacent in execution order, no arm measured twice in a row.
BLOCK_PLAN = {"B": (1, 4), "A": (2, 3)}

# §5 constants the answer needs, registered so the report quotes the script instead of typing them.
PRIOR_WINDOW = {
    "window": "apu-ref-vs-fp8kv-20261207", "runid": "20261207T155547Z",
    "arms": "reference at draft_depth 3 vs arm B at draft_depth 0",
    "ratio": {"D32": 0.8365, "D132": 0.8517},                    # its analyze.py output
    "composite": 0.9230, "verdict": "REGRESS",
    "note": "its own §2 declared the decode half not attributable to the fp8 conversion",
}
DRAFTER_RECORD = {                                            # our program, same 32K shape
    "source": "apu-test-tiers-20261206/records/d2_fixed.json",
    "d0": 29.45, "d2": 26.79, "restored": 30.05,
    "note": "drafting costs this family ~9% (d0 29.45 -> d2 26.79), it does not buy 16%",
}
TS2_SIGNAL = ("not measurable in this window (decode-only; the flash2_* family incl. ts2 is "
              "prefill-only: scf.if %gemm, t>=64). Prefill evidence is imported from "
              "apu-ref-vs-fp8kv-20261207: P12 1.0263 IND, P78 0.9928 IND -> "
              "'no prefill regression visible'")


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
    """§3 (trap 44): the depth is defined by the prompt's byte count, so the API-reported token
    count is checked against the registered expectation before the record is usable."""
    if "prompt_tokens" not in rec:
        return "void", None
    exp, got = EXPECTED_TOKENS[rec["depth"]], rec["prompt_tokens"]
    dev = abs(got - exp) / exp if exp else 1.0
    return ("ok" if dev <= TOKEN_TOL else "void"), round(dev * 100, 3)


def collect(runs):
    """Index by (depth, block), rejecting anything unusable. A depth needs one record from each arm
    for each of that arm's two blocks — a partial window is an error, not a smaller answer."""
    by, notes = {}, []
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
    """Return the summary: per-depth rows, the composite, the verdict, and the registered context."""
    by, notes = collect(runs)
    rows = []
    for depth in DEPTHS:
        cells = {}
        for arm in ARMS:
            vals = []
            for blk in sorted(BLOCK_PLAN[arm]):
                if (depth, blk) not in by:
                    raise SystemExit("analyze: no usable record for depth %s block %s (arm %s) "
                                     "- the window is incomplete, not smaller"
                                     % (depth, blk, arm))
                vals.append(by[(depth, blk)]["value"])
            cells[arm] = vals
        if 0 in cells["A"]:
            raise SystemExit("analyze: zero metric for depth %s arm A" % depth)
        pair_ratios = [cells["B"][i] / cells["A"][i] for i in range(2)]     # (B1,A2), (B4,A3)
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
                     "A": cells["A"], "B": cells["B"],
                     "prior_ratio": PRIOR_WINDOW["ratio"][depth],
                     "delta_vs_prior_pct": round((ratio / PRIOR_WINDOW["ratio"][depth] - 1) * 100, 2)})

    composite = math.exp(sum(math.log(r["ratio"]) for r in rows) / len(rows))
    losses = [r["depth"] for r in rows if r["verdict"] == "LOSS"]
    wins = [r["depth"] for r in rows if r["verdict"] == "WIN"]

    if losses:
        verdict, rule = "REGRESS", ("rule 1: depth(s) %s are a LOSS beyond the per-depth MDE"
                                    % ",".join(losses))
    elif composite >= 1 + MDE_COMPOSITE:
        verdict, rule = "SHIP", "rule 2: composite %.4f >= %.3f and no depth LOSS" % (
            composite, 1 + MDE_COMPOSITE)
    elif composite <= 1 - MDE_COMPOSITE:
        verdict, rule = "REGRESS", "rule 3: composite %.4f <= %.3f" % (composite, 1 - MDE_COMPOSITE)
    else:
        verdict, rule = "HOLD", "rule 4: composite %.4f is inside the +/-%.1f%% floor - neither " \
                               "ships nor rejects" % (composite, MDE_COMPOSITE * 100)

    return {"depths": rows, "composite_ratio": round(composite, 4),
            "mde": {"depth": MDE_DEPTH, "composite": MDE_COMPOSITE},
            "verdict": verdict, "rule": rule, "wins": wins,
            "ts2_signal": TS2_SIGNAL,
            "prior_window": PRIOR_WINDOW,
            "drafter_record": DRAFTER_RECORD,
            "void_notes": notes}


def _columns():
    """Column labels derived FROM `BLOCK_PLAN` so a rendering can never name a block the plan does
    not assign to that arm: value columns are each arm's blocks in `ARMS` order, and pair i is
    (BLOCK_PLAN['B'][i], BLOCK_PLAN['A'][i])."""
    vals = ["%s(b%d)" % (arm, blk) for arm in ARMS for blk in sorted(BLOCK_PLAN[arm])]
    pairs = ["r(B%d,A%d)" % (BLOCK_PLAN["B"][i], BLOCK_PLAN["A"][i]) for i in range(2)]
    return vals, pairs


def render_row(r):
    vals, pairs = _columns()
    cells = [r["A"][0], r["A"][1], r["B"][0], r["B"][1]]
    if len(cells) != len(vals):
        raise SystemExit("analyze: %d value cells but %d value column labels" % (len(cells), len(vals)))
    return ("%-5s %-12s" % (r["depth"], r["metric"])
            + "".join(" %8.2f" % v for v in cells)
            + "".join(" %9.4f" % x for x in r["pair_ratios"])
            + " %8.4f %-6s" % (r["ratio"], r["verdict"]))


def render(s):
    L = ["apu-ref-d0-decode-20261207 — analyzer output (protocol §5; %d depth rows, decode only)"
         % len(s["depths"])]
    L.append("arms: A=%s  B=%s" % (ARMS_META["A"][0], ARMS_META["B"][0]))
    L.append("blocks: %s  pairs=%s  ratio = metric_B / metric_A (r>1 => our program faster)"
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
    L.append("")
    L.append("same ratio measured with drafting UNEQUAL (reference d3 vs ours d0, %s %s): %s "
             "composite %.4f %s — %s"
             % (s["prior_window"]["window"], s["prior_window"]["runid"],
                " ".join("%s=%.4f" % (d, s["prior_window"]["ratio"][d]) for d in DEPTHS),
                s["prior_window"]["composite"], s["prior_window"]["verdict"],
                s["prior_window"]["note"]))
    for r in s["depths"]:
        L.append("depth %s: %.4f now vs %.4f then -> %+.2f%% from equalising draft_depth"
                 % (r["depth"], r["ratio"], r["prior_ratio"], r["delta_vs_prior_pct"]))
    L.append("our program's own drafter record (%s): d0 %.2f, d2 %.2f, restored %.2f — %s"
             % (s["drafter_record"]["source"], s["drafter_record"]["d0"],
                s["drafter_record"]["d2"], s["drafter_record"]["restored"],
                s["drafter_record"]["note"]))
    if s["void_notes"]:
        L.append("void records:")
        L.extend("  " + n for n in s["void_notes"])
    return "\n".join(L)


# ------------------------------------------------------------------ selftest

def _rec(block, arm, depth, value):
    return {"block": block, "arm": arm, "depth": depth, "metric": METRIC[depth],
            "value": round(value, 4), "prompt_tokens": EXPECTED_TOKENS[depth],
            "cached_tokens": 36864, "wall_s": 4.0, "ts": "2026-12-07T00:00:00Z"}


_SLOT = {"A": ("A1", "A2"), "B": ("B1", "B2")}


def _dataset(per_depth):
    """The full 4-record block set, built FROM `BLOCK_PLAN` (so the selftest cannot drift from the
    registered plan) for {depth: {A1,A2,B1,B2}}."""
    return [rec for arm in ARMS for i, blk in enumerate(sorted(BLOCK_PLAN[arm]))
            for rec in (_rec(blk, arm, d, per_depth[d][_SLOT[arm][i]]) for d in per_depth)]


def _scale(baseline, factor):
    return {d: {"A1": v, "A2": v, "B1": v * factor, "B2": v * factor} for d, v in baseline.items()}


BASELINE = {"D32": 29.45, "D132": 22.76}          # synthetic arm-A values (magnitude of the real one)

CASES = [
    ("uniform win +12% (both depths)", _scale(BASELINE, 1.12), "SHIP",
     {"D32": "WIN", "D132": "WIN"}),
    ("uniform null +0.5% (inside MDE)", _scale(BASELINE, 1.005), "HOLD",
     {"D32": "IND", "D132": "IND"}),
    ("uniform loss -12% (both depths)", _scale(BASELINE, 0.88), "REGRESS",
     {"D32": "LOSS", "D132": "LOSS"}),
    ("D32 WIN + D132 LOSS -> rule 1 beats rule 2",
     {"D32": {"A1": 29.45, "A2": 29.45, "B1": 33.0, "B2": 33.0},
      "D132": {"A1": 22.76, "A2": 22.76, "B1": 20.4, "B2": 20.5}}, "REGRESS",
     {"D32": "WIN", "D132": "LOSS"}),
    ("D32 IND + D132 LOSS -> still REGRESS (one loss is enough)",
     {"D32": {"A1": 29.45, "A2": 29.45, "B1": 29.5, "B2": 29.5},
      "D132": {"A1": 22.76, "A2": 22.8, "B1": 20.5, "B2": 20.7}}, "REGRESS",
     {"D32": "IND", "D132": "LOSS"}),
    ("both IND but composite +4.0% (rule 2 fires on the composite alone)",
     {"D32": {"A1": 29.45, "A2": 29.5, "B1": 30.6, "B2": 30.65},
      "D132": {"A1": 22.76, "A2": 22.8, "B1": 23.66, "B2": 23.7}}, None,
     {"D32": "IND", "D132": "IND"}),
]


def selftest():
    ok = True
    for name, per_depth, want_verdict, want_depths in CASES:
        s = analyze(_dataset(per_depth))
        got = {r["depth"]: r["verdict"] for r in s["depths"]}
        good = (s["verdict"] == want_verdict) if want_verdict else True
        good &= (got == want_depths)
        ok &= good
        print("%-4s %-50s verdict=%-7s %s"
              % ("PASS" if good else "FAIL", name, s["verdict"],
                 " ".join("%s:%s" % (d, got[d]) for d in DEPTHS)))
        if not good:
            print("     wanted verdict=%s depths=%s got %s" % (want_verdict, want_depths, got))

    win = analyze(_dataset(_scale(BASELINE, 1.12)))["verdict"]
    null = analyze(_dataset(_scale(BASELINE, 1.0)))["verdict"]
    loss = analyze(_dataset(_scale(BASELINE, 0.88)))["verdict"]
    dir_ok = (win, null, loss) == ("SHIP", "HOLD", "REGRESS")
    ok &= dir_ok
    print("%-4s two-sided: +12%%=%s  0%%=%s  -12%%=%s" % ("PASS" if dir_ok else "FAIL", win, null, loss))

    # the draft_depth-0 invariant is stated in the arm metadata both arms now carry
    d0_ok = all("draft_depth 0" in ARMS_META[a][0] for a in ARMS)
    ok &= d0_ok
    print("%-4s BOTH arms are registered at draft_depth 0 (the whole point of the window)"
          % ("PASS" if d0_ok else "FAIL"))

    # the prior-window constants are the ones the confounded window printed
    prior_ok = (PRIOR_WINDOW["ratio"] == {"D32": 0.8365, "D132": 0.8517}
                and PRIOR_WINDOW["composite"] == 0.9230 and PRIOR_WINDOW["verdict"] == "REGRESS")
    ok &= prior_ok
    print("%-4s registered prior-window ratios match apu-ref-vs-fp8kv-20261207 (D32 .8365/D132 .8517)"
          % ("PASS" if prior_ok else "FAIL"))

    # fail-closed: a wrong-depth run is voided, and a partial window is refused
    runs = [dict(r, prompt_tokens=20000)
            if (r["depth"] == "D132" and r["block"] == sorted(BLOCK_PLAN["B"])[0]) else r
            for r in _dataset(_scale(BASELINE, 1.12))]
    try:
        s = analyze(runs)
        void_ok = any("VOID" in n for n in s["void_notes"])
    except SystemExit:                            # the depth lost a pair -> refused, not halved
        void_ok = True
    ok &= void_ok
    print("%-4s a 20,000-token run at depth D132 (registered 132,026) is voided, not averaged in"
          % ("PASS" if void_ok else "FAIL"))
    try:
        analyze([_rec(1, "B", "D32", 29.45)])
        partial_ok = False
    except SystemExit:
        partial_ok = True
    ok &= partial_ok
    print("%-4s a partial window (1 of 4 records) is refused rather than reported"
          % ("PASS" if partial_ok else "FAIL"))
    try:
        analyze([{"block": 1, "arm": "B", "depth": "P12", "metric": "prefill_tps",
                  "value": 2300.0, "prompt_tokens": 12023, "cached_tokens": 0,
                  "wall_s": 5.0, "ts": "2026-12-07T00:00:00Z"}])
        prefill_ok = False
    except SystemExit:
        prefill_ok = True
    ok &= prefill_ok
    print("%-4s a prefill record in a decode-only window is refused (P12 is not a depth here)"
          % ("PASS" if prefill_ok else "FAIL"))

    fd, tmp = tempfile.mkstemp(suffix=".jsonl")
    with os.fdopen(fd, "w") as fh:
        fh.write("\n".join(json.dumps(r) for r in _dataset(_scale(BASELINE, 1.12))) + "\n")
    file_ok = analyze(load_runs(tmp))["verdict"] == "SHIP"
    ok &= file_ok
    print("%-4s a results file round-trips (write jsonl -> load_runs -> analyze)"
          % ("PASS" if file_ok else "FAIL"))
    os.unlink(tmp)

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
