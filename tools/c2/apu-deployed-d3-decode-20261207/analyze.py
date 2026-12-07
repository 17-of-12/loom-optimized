#!/usr/bin/env python3
"""analyze.py — the pre-registered statistic for apu-deployed-d3-decode-20261207.

The decision rule of `../apu-ref-d0-decode-20261207/analyze.py` (itself the `apu-ref-vs-fp8kv-20261207`
and `apu-rebase-batch-20261206` file) with ONLY the arm identity, the block plan and the registered
context changed: the statistic, the MDE, the four verdict rules, the trap-44 token-count check and the
fail-closed partial-window rule are carried over verbatim so this window is judged on the same yardstick
as the two windows its numbers get compared against. Per AGENTS trap 20 the verdict is computed HERE and
the report pastes this script's output — no hand-averaging, never a mean of means.

The question: the deployed program (`c8ab834b…`, fp8 KV) at `draft_depth 0` versus the SAME program at
`draft_depth 3`. The -9 % everyone quotes for "drafting hurts us"
(`../apu-test-tiers-20261206/records/d2_fixed.json`, d0 29.45 / d2 26.79, 46.3 % acceptance) was measured
on the pre-rebase fork program `854354a3` with 16 drafter kernels; the deployed program inherits the
reference's 26 drafter kernels, so that figure may describe a program that no longer exists. `r > 1`
therefore answers "does drafting help the deployed program".

    analyze.py <runs.jsonl>            # the window's results
    analyze.py <runs.jsonl> --json     # also emit the machine-readable summary
    analyze.py --selftest              # the synthetic suite (both directions) and exit

Record format (one JSON object per line, as written by window.py — one record per depth per block):
    {"block": 1, "arm": "A", "depth": "D32", "metric": "decode_tps", "value": 35.96,
     "prompt_tokens": 38426, "cached_tokens": 36864, "wall_s": 4.63, "wall_8": 1.26,
     "new_tokens": 127, "leg_finish_reasons": ["stop","stop","stop","stop"], "ts": "...",
     "void_reason": null,
     "acceptance": {"proposed": 134, "accepted": 62},   # /metrics deltas; null on a d0 arm
     "pool": {"before_gib": 0.076, "after_gib": 0.105, "committed_after_gib": 22.779,
              "registration": "ready"}}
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
TOKEN_TOL = 0.01                     # §3 (trap 44): a run >1 % off its registered token count is void
MDE_DEPTH = 0.07                     # §5: per-depth MDE (sigma 2.5 % per trap 21, n=2 pairs)
MDE_COMPOSITE = 0.035                # §5: composite MDE — carried over, see the §5 caveat
ARMS = ("A", "B")

# §2 — ONE program, two decks. Both arms resolve to the same llm.loom; that identity is the window.
PROGRAM_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"
PACKAGE = "/home/austinsr/models/Inkling-attnv2-pool64"
SERVE_TOOL = "/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh"
SERVE_TOOL_SHA = "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10"
MEMORY_BYTES = "64gib"

ARMS_META = {
    "A": {"label": "deployed Inkling-attnv2-pool64 @ draft_depth 0  (live service at window start)",
          "short": "d0", "draft_depth": 0, "pkg": PACKAGE,
          "deck": "/home/austinsr/loom-decks/inkling-apu-pool64.json",
          "deck_sha": "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d",
          "model": "inkling-apu-pool64", "llm_sha": PROGRAM_SHA},
    "B": {"label": "deployed Inkling-attnv2-pool64 @ draft_depth 3  (this window's deck render)",
          "short": "d3", "draft_depth": 3, "pkg": PACKAGE,
          "deck": "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json",
          "deck_sha": "6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07",
          "model": "inkling-apu-pool64-d3-rebased", "llm_sha": PROGRAM_SHA},
}

# §4 block plan — the reused protocol's rule is "the arm that is live at window start is measured in
# blocks 1 and 4, block 4 being that arm's post-restore measurement; the other arm takes blocks 2 and 3".
# The live arm here is the d0 deck, which §2 names A, so the plan is executed A B B A.
BLOCK_PLAN = {"A": (1, 4), "B": (2, 3)}

# §6.3 stop rule: any pool `cached` read above this ends the window and restores (AGENTS trap 45:
# `draft_depth 2` on the 4x192K deck retained 21.4 GiB of cached pool state after one burst).
POOL_STOP_GIB = 10.0


def restore_pool_gate(pre, block1_after, post, tol=0.25):
    """§6.5 restore-pool rule, computed rather than eyeballed. `pool` state belongs to one loom-serve
    process (tools/c2/apu192k-20261203/snap192k.py:6-8), so the post-restore read cannot be *equal* to
    the pre-window read of a different process; and it legitimately grows with the KV of the work that
    process did. The check that answers "did the d3 arm's retention go away" is:

        post_restore.cached <= max(pre_window.cached, arm_A_block1_after.cached) + tol

    i.e. the restored d0 service may hold at most what a d0 service holding this window's own block-1
    workload holds — never what the d3 arm was holding.
    """
    if not pre or not block1_after or not post or pre.get("cached_gib") is None \
            or post.get("cached_gib") is None or block1_after.get("cached_gib") is None:
        return False, "missing pool reading (pre=%s block1=%s post=%s)" % (bool(pre),
                                                                            bool(block1_after),
                                                                            bool(post))
    ceiling = max(pre["cached_gib"], block1_after["cached_gib"]) + tol
    ok = post["cached_gib"] <= ceiling
    return ok, "post %.3f GiB vs ceiling %.3f GiB (pre %.3f, arm-A block-1 %.3f, tol %.2f) -> %s" % (
        post["cached_gib"], ceiling, pre["cached_gib"], block1_after["cached_gib"], tol,
        "OK" if ok else "STILL RETAINED")


# §5b registered context: every number the report quotes about OTHER windows lives here, so the report
# prints the script's output instead of typing figures (AGENTS §9b, trap 20).
PRIOR_RECORDS = {
    "deployed_d0": {
        "source": "apu-ref-vs-fp8kv-20261207 20261207T155547Z + apu-ref-d0-decode-20261207 20261207T162853Z",
        "D32": [35.84, 35.95, 35.96, 35.08], "D132": [25.09, 25.99, 25.92, 25.84],
        "note": "this exact program and deck at draft_depth 0, four independent measurements"},
    "old_fork_d2": {
        "source": "apu-test-tiers-20261206/records/d2_fixed.json (program 854354a3, 16 drafter kernels)",
        "d0": 29.45, "d2": 26.79, "restored": 30.05, "acceptance_pct": 46.3,
        "note": "the -9.0 % claim under test here, measured on the PRE-REBASE fork program"},
    "old_fork_d3": {
        "source": "apu-draft-recheck-20261203 (program 4632583b; short 2,911 tok, long 4x192K)",
        "short_ms_tok_d0": 25.15, "short_ms_tok_d3": 22.07, "short_delta_pct": -12.26,
        "long_tps_d0": 21.24, "long_tps_d3": 20.50, "long_delta_pct": 4.07,
        "note": "d3 bought the old program +12.26 % short-context and cost 3.9 % at 4x192K, +7.1 GiB pool"},
    "reference_d3": {
        "source": "apu-ref-d0-decode-20261207 §3 (reference a0c2d09a: 44.37/41.55 at d3 vs 34.65/35.33 at d0, D32)",
        "gain_pct": 27.0, "note": "what drafting buys the mainline reference"},
}
TS2_SIGNAL = ("not measurable in this window and not at risk: decode-only, and both arms ARE the same "
              "program, so the prefill verdicts carry over unchanged (apu-ref-vs-fp8kv-20261207: "
              "P12 1.0263 IND, P78 0.9928 IND -> 'no prefill regression visible'; the flash2_* family "
              "is prefill-only: scf.if %gemm, t>=64)")


def validate(r):
    """Schema gate shared by load_runs and analyze, so a record handed to analyze() directly is checked
    exactly as hard as one read from disk (a bad record must be refused by name, not crash later)."""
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
    return r


def load_runs(path):
    """Accept a .jsonl of records or a .json with a top-level {"runs": [...]} list; validate schema."""
    with open(path) as fh:
        text = fh.read().strip()
    if not text:
        raise SystemExit("analyze: %s is empty" % path)
    try:
        doc = json.loads(text)
        runs = doc["runs"] if isinstance(doc, dict) and "runs" in doc else [doc]
    except ValueError:
        runs = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(runs, dict):
        runs = [runs]
    return [validate(r) for r in runs]


def classify_token_count(rec):
    """§3 (trap 44): the depth is defined by the prompt's byte count, so the API-reported token count is
    checked against the registered expectation before the record is usable."""
    if "prompt_tokens" not in rec or rec["prompt_tokens"] is None:
        return "void", None
    exp, got = EXPECTED_TOKENS[rec["depth"]], rec["prompt_tokens"]
    dev = abs(got - exp) / exp if exp else 1.0
    return ("ok" if dev <= TOKEN_TOL else "void"), round(dev * 100, 3)


def collect(runs):
    """Index by (depth, block); void records are reported, not averaged, and a partial window errors."""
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


def acceptance_pct(acceptance):
    """accepted/proposed from the /metrics draft counters; None when the arm has no drafter (d0)."""
    if not acceptance:
        return None
    proposed, accepted = acceptance.get("proposed"), acceptance.get("accepted")
    if not proposed or accepted is None:
        return None
    return round(100.0 * accepted / proposed, 2)


def analyze(runs):
    """Per-depth rows, the composite, the verdict, the raw per-run table and the pool stop rule."""
    by, notes = collect([validate(r) for r in runs])
    rows = []
    for depth in DEPTHS:
        cells = {}
        for arm in ARMS:
            vals = []
            for blk in sorted(BLOCK_PLAN[arm]):
                if (depth, blk) not in by:
                    raise SystemExit("analyze: no usable record for depth %s block %s (arm %s) "
                                     "- the window is incomplete, not smaller" % (depth, blk, arm))
                vals.append(by[(depth, blk)]["value"])
            cells[arm] = vals
        if 0 in cells["A"]:
            raise SystemExit("analyze: zero metric for depth %s arm A" % depth)
        pair_ratios = [cells["B"][i] / cells["A"][i] for i in range(2)]      # (B2,A1), (B3,A4)
        ratio = statistics.median(pair_ratios)                                # n=2 -> mean, said plainly
        verdict = ("WIN" if ratio >= 1 + MDE_DEPTH else
                   "LOSS" if ratio <= 1 - MDE_DEPTH else "IND")
        spread = abs(pair_ratios[0] - pair_ratios[1]) / pair_ratios[1] * 100 if pair_ratios[1] else 0.0
        rows.append({"depth": depth, "metric": METRIC[depth], "verdict": verdict,
                     "ratio": round(ratio, 4), "delta_pct": round((ratio - 1) * 100, 2),
                     "pair_ratios": [round(x, 4) for x in pair_ratios],
                     "pair_spread_pct": round(spread, 3),
                     "A": cells["A"], "B": cells["B"],
                     "prior_d0_same_program": PRIOR_RECORDS["deployed_d0"][depth]})

    composite = math.exp(sum(math.log(r["ratio"]) for r in rows) / len(rows))
    losses = [r["depth"] for r in rows if r["verdict"] == "LOSS"]
    wins = [r["depth"] for r in rows if r["verdict"] == "WIN"]
    if losses:
        verdict, rule = "REGRESS", ("rule 1: depth(s) %s are a LOSS beyond the per-depth MDE "
                                    "-> drafting hurts, keep draft_depth 0" % ",".join(losses))
    elif composite >= 1 + MDE_COMPOSITE:
        verdict, rule = "SHIP", ("rule 2: composite %.4f >= %.3f and no depth LOSS -> drafting helps, "
                                 "adopt draft_depth 3" % (composite, 1 + MDE_COMPOSITE))
    elif composite <= 1 - MDE_COMPOSITE:
        verdict, rule = "REGRESS", "rule 3: composite %.4f <= %.3f" % (composite, 1 - MDE_COMPOSITE)
    else:
        verdict, rule = "HOLD", ("rule 4: composite %.4f is inside the +/-%.1f%% floor -> drafting neither "
                                 "helps nor hurts within the MDE" % (composite, MDE_COMPOSITE * 100))

    # the raw per-run table (this is what the report pastes instead of retyping numbers)
    per_run = []
    for arm in ARMS:
        for blk in sorted(BLOCK_PLAN[arm]):
            for depth in DEPTHS:
                r = by[(depth, blk)]
                pct = acceptance_pct(r.get("acceptance"))
                per_run.append({
                    "block": blk, "arm": arm, "depth": depth, "value": r["value"],
                    "prompt_tokens": r.get("prompt_tokens"), "cached_tokens": r.get("cached_tokens"),
                    "ct_8": r.get("ct_8"), "ct_256": r.get("ct_256"), "new_tokens": r.get("new_tokens"),
                    "wall_8": r.get("wall_8"), "wall_256": r.get("wall_256"),
                    "finish_reasons": r.get("leg_finish_reasons"),
                    "acceptance_pct": pct,
                    "acceptance": r.get("acceptance"),
                    "pool": r.get("pool"),
                    "void_reason": r.get("void_reason"), "ts": r.get("ts")})

    pool_readings = [{"block": p["block"], "depth": p["depth"], "arm": p["arm"],
                      "before_gib": (p["pool"] or {}).get("before_gib"),
                      "after_gib": (p["pool"] or {}).get("after_gib")}
                     for p in per_run if p.get("pool")]
    vals = [p["after_gib"] for p in pool_readings if p["after_gib"] is not None]
    return {
        "depths": rows, "composite_ratio": round(composite, 4),
        "mde": {"depth": MDE_DEPTH, "composite": MDE_COMPOSITE},
        "verdict": verdict, "rule": rule, "wins": wins, "losses": losses,
        "ts2_signal": TS2_SIGNAL, "prior_records": PRIOR_RECORDS,
        "per_run": per_run,
        "pool": {"stop_gib": POOL_STOP_GIB,
                 "max_after_gib": round(max(vals), 4) if vals else None,
                 "min_before_gib": round(min([p["before_gib"] for p in pool_readings
                                              if p["before_gib"] is not None]), 4)
                 if any(p["before_gib"] is not None for p in pool_readings) else None,
                 "breaches": [p for p in pool_readings
                              if p["after_gib"] is not None and p["after_gib"] > POOL_STOP_GIB]},
        "void_notes": notes}


def _columns():
    """Column labels derived FROM `BLOCK_PLAN`, so a rendering can never name a block the plan does not
    assign to that arm: value columns are each arm's blocks in `ARMS` order, pair i is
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


def _num(v):
    return "—" if v is None else ("%.2f" % v if isinstance(v, float) else str(v))


def _fmt_acc(p):
    if not p:
        return "n/a"
    acc = p.get("acceptance")
    if acc is None:
        return "n/a(no drafter)"
    if p.get("acceptance_pct") is not None:
        return "%.2f%% %s/%s" % (p["acceptance_pct"], acc["accepted"], acc["proposed"])
    if acc.get("accepted") is not None and acc.get("proposed") is None:
        return "%s accepted, proposed counter absent" % acc["accepted"]
    return "n/a"


def _fmt_pool(p):
    pool = (p or {}).get("pool")
    if not pool:
        return "—"
    # records carry the pair (registration_before/after); a plain `registration` is accepted too
    reg = pool.get("registration") or pool.get("registration_after") or "?"
    return "%.3f->%.3f %s" % (pool.get("before_gib", float("nan")), pool.get("after_gib", float("nan")),
                              reg[:6])


def render(s):
    L = ["apu-deployed-d3-decode-20261207 — analyzer output (protocol §5; %d depth rows, decode only)"
         % len(s["depths"])]
    L.append("arms: A=%s" % ARMS_META["A"]["label"])
    L.append("      B=%s" % ARMS_META["B"]["label"])
    L.append("      one program, both arms: llm.loom %s  (%s)" % (PROGRAM_SHA[:16], PACKAGE))
    L.append("blocks: %s  pairs=%s  ratio = metric_B / metric_A (r>1 => d3 faster than d0)"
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
    L.append("per-pair spread (raw repeatability, %): "
             + ", ".join("%s=%.3f" % (r["depth"], r["pair_spread_pct"]) for r in s["depths"]))
    L.append("composite (geometric mean over depths): %.4f   [MDE depth %.3f / composite %.3f]"
             % (s["composite_ratio"], s["mde"]["depth"], s["mde"]["composite"]))
    L.append("VERDICT: %s  (%s)" % (s["verdict"], s["rule"]))
    L.append("ts2_signal: %s" % s["ts2_signal"])
    L.append("")
    L.append("raw per-run records (block arm depth value prompt_tokens ct8 ct256 wall8 wall256 "
             "finish_reasons acceptance pool_before->after GiB reg)")
    for p in s["per_run"]:
        L.append("  b%s %s %-4s value=%8.2f pt=%s cached=%s ct8=%s ct256=%s new=%s w8=%s w256=%s "
                 "fr=%s acc=%s pool=%s"
                 % (p["block"], p["arm"], p["depth"], p["value"],
                    _num(p["prompt_tokens"]), _num(p["cached_tokens"]), _num(p["ct_8"]),
                    _num(p["ct_256"]), _num(p["new_tokens"]), _num(p["wall_8"]), _num(p["wall_256"]),
                    ",".join(x or "-" for x in (p["finish_reasons"] or [])) or "-",
                    _fmt_acc(p), _fmt_pool(p)))
    L.append("pool stop rule (§6.3, %.1f GiB): max after-probe reading %s, breaches %d%s"
             % (s["pool"]["stop_gib"],
                ("%.3f" % s["pool"]["max_after_gib"]) if s["pool"]["max_after_gib"] is not None else "none",
                len(s["pool"]["breaches"]),
                "" if not s["pool"]["breaches"] else " -> %s" % json.dumps(s["pool"]["breaches"][:2])))
    L.append("")
    L.append("registered context (all figures from §5b constants, not typed into the report):")
    L.append("  deployed program at d0, four earlier measurements (%s): D32 %s D132 %s"
             % (PRIOR_RECORDS["deployed_d0"]["source"], PRIOR_RECORDS["deployed_d0"]["D32"],
                PRIOR_RECORDS["deployed_d0"]["D132"]))
    L.append("  the figure under test (%s): d0 %.2f d2 %.2f (%+.1f %%) acceptance %.1f %% — %s"
             % (PRIOR_RECORDS["old_fork_d2"]["source"], PRIOR_RECORDS["old_fork_d2"]["d0"],
                PRIOR_RECORDS["old_fork_d2"]["d2"],
                (PRIOR_RECORDS["old_fork_d2"]["d2"] / PRIOR_RECORDS["old_fork_d2"]["d0"] - 1) * 100,
                PRIOR_RECORDS["old_fork_d2"]["acceptance_pct"], PRIOR_RECORDS["old_fork_d2"]["note"]))
    L.append("  same package at d0 vs d3 pre-rebase (%s): short %+.2f %% ms/tok, long %+.2f %% tok/s — %s"
             % (PRIOR_RECORDS["old_fork_d3"]["source"], PRIOR_RECORDS["old_fork_d3"]["short_delta_pct"],
                PRIOR_RECORDS["old_fork_d3"]["long_delta_pct"], PRIOR_RECORDS["old_fork_d3"]["note"]))
    L.append("  what drafting buys the mainline reference: ~+%.0f %% (%s)"
             % (PRIOR_RECORDS["reference_d3"]["gain_pct"], PRIOR_RECORDS["reference_d3"]["source"]))
    for r in s["depths"]:
        L.append("  depth %s: this window r=%.4f (%+.2f %%) vs the four d0 measurements above"
                 % (r["depth"], r["ratio"], r["delta_pct"]))
    if s["void_notes"]:
        L.append("void records:")
        L.extend("  " + n for n in s["void_notes"])
    return "\n".join(L)


# ------------------------------------------------------------------ selftest

def _rec(block, arm, depth, value, acc=None, pool=None):
    r = {"block": block, "arm": arm, "depth": depth, "metric": METRIC[depth], "value": round(value, 4),
         "prompt_tokens": EXPECTED_TOKENS[depth], "cached_tokens": 36864,
         "ct_8": 8, "ct_256": 128, "new_tokens": 120, "wall_8": 1.2, "wall_256": 5.2,
         "leg_finish_reasons": ["stop", "stop", "stop", "stop"],
         "ts": "2026-12-07T00:00:00Z", "void_reason": None,
         "acceptance": acc, "pool": pool}
    return r


_SLOT = {"A": ((1, "A1"), (4, "A4")), "B": ((2, "B2"), (3, "B3"))}
_ACC = {"A1": None, "A4": None, "B2": {"proposed": 134, "accepted": 62}, "B3": {"proposed": 200,
                                                                                "accepted": 100}}
_POOL = {"A1": {"before_gib": 0.076, "after_gib": 0.105, "committed_after_gib": 22.779,
                "registration": "ready"},
         "A4": {"before_gib": 0.105, "after_gib": 0.131, "committed_after_gib": 22.779,
                "registration": "ready"},
         "B2": {"before_gib": 0.020, "after_gib": 0.310, "committed_after_gib": 23.100,
                "registration": "ready"},
         "B3": {"before_gib": 0.310, "after_gib": 0.610, "committed_after_gib": 23.100,
                "registration": "ready"}}


def _dataset(per_depth):
    """The full 4-record set, built FROM `BLOCK_PLAN` so the selftest cannot drift from the plan."""
    out = []
    for arm in ARMS:
        for blk, slot in _SLOT[arm]:
            assert blk in BLOCK_PLAN[arm], "%s does not own block %s" % (arm, blk)
            for d in per_depth:
                out.append(_rec(blk, arm, d, per_depth[d][slot], _ACC.get(slot), _POOL.get(slot)))
    return out


def _scale(baseline, factor):
    return {d: {"A1": v, "A4": v, "B2": v * factor, "B3": v * factor} for d, v in baseline.items()}


BASELINE = {"D32": 35.5, "D132": 25.9}          # the magnitude of the real arm-A values for this program

CASES = [
    ("uniform win +12% (both depths)", _scale(BASELINE, 1.12), "SHIP", {"D32": "WIN", "D132": "WIN"}),
    ("uniform null +0.5% (inside MDE)", _scale(BASELINE, 1.005), "HOLD", {"D32": "IND", "D132": "IND"}),
    ("uniform loss -12% (both depths)", _scale(BASELINE, 0.88), "REGRESS",
     {"D32": "LOSS", "D132": "LOSS"}),
    ("D32 WIN + D132 LOSS -> rule 1 beats rule 2",
     {"D32": {"A1": 35.5, "A4": 35.5, "B2": 39.8, "B3": 39.8},
      "D132": {"A1": 25.9, "A4": 25.9, "B2": 23.1, "B3": 23.1}}, "REGRESS",
     {"D32": "WIN", "D132": "LOSS"}),
    ("D32 IND + D132 LOSS -> still REGRESS (one loss is enough)",
     {"D32": {"A1": 35.5, "A4": 35.5, "B2": 35.6, "B3": 35.6},
      "D132": {"A1": 25.9, "A4": 25.9, "B2": 23.3, "B3": 23.3}}, "REGRESS",
     {"D32": "IND", "D132": "LOSS"}),
]


def selftest():
    ok = True
    for name, per_depth, want_verdict, want_depths in CASES:
        s = analyze(_dataset(per_depth))
        got = {r["depth"]: r["verdict"] for r in s["depths"]}
        good = ((s["verdict"] == want_verdict) if want_verdict else True) and got == want_depths
        ok &= good
        print("%-4s %-50s verdict=%-7s %s"
              % ("PASS" if good else "FAIL", name, s["verdict"],
                 " ".join("%s:%s" % (d, got[d]) for d in DEPTHS)))
        if not good:
            print("     wanted verdict=%s depths=%s got %s" % (want_verdict, want_depths, got))

    win = analyze(_dataset(_scale(BASELINE, 1.12)))["verdict"]
    nul = analyze(_dataset(_scale(BASELINE, 1.0)))["verdict"]
    los = analyze(_dataset(_scale(BASELINE, 0.88)))["verdict"]
    dir_ok = (win, nul, los) == ("SHIP", "HOLD", "REGRESS")
    ok &= dir_ok
    print("%-4s two-sided: +12%%=%s  0%%=%s  -12%%=%s" % ("PASS" if dir_ok else "FAIL", win, nul, los))

    # the window's core invariant: ONE program; the only thing that differs is draft_depth
    core = (ARMS_META["A"]["llm_sha"] == ARMS_META["B"]["llm_sha"] == PROGRAM_SHA
            and (ARMS_META["A"]["draft_depth"], ARMS_META["B"]["draft_depth"]) == (0, 3)
            and ARMS_META["A"]["deck"] != ARMS_META["B"]["deck"]
            and ARMS_META["A"]["deck_sha"] != ARMS_META["B"]["deck_sha"])
    ok &= core
    print("%-4s both arms are the SAME llm.loom and differ only in draft_depth (0 vs 3)"
          % ("PASS" if core else "FAIL"))

    vals, pairs = _columns()
    cols_ok = vals == ["A(b1)", "A(b4)", "B(b2)", "B(b3)"] and pairs == ["r(B2,A1)", "r(B3,A4)"]
    ok &= cols_ok
    print("%-4s block columns derive from BLOCK_PLAN  %s | %s"
          % ("PASS" if cols_ok else "FAIL", " ".join(vals), " ".join(pairs)))

    carried = (MDE_DEPTH, MDE_COMPOSITE) == (0.07, 0.035) and BLOCK_PLAN == {"A": (1, 4), "B": (2, 3)} \
        and PROGRAM_SHA == ARMS_META["A"]["llm_sha"]
    ok &= carried
    print("%-4s MDE 7.0%%/depth + 3.5%% composite and the two-blocks-per-arm plan carried over verbatim"
          % ("PASS" if carried else "FAIL"))

    s = analyze(_dataset(_scale(BASELINE, 1.12)))
    by_key = {(p["arm"], p["block"], p["depth"]): p for p in s["per_run"]}
    acc_ok = (acceptance_pct({"proposed": 134, "accepted": 62}) == 46.27          # d2_fixed prints 46.3
              and round(acceptance_pct({"proposed": 134, "accepted": 62}), 1) == 46.3
              and by_key[("A", 1, "D32")]["acceptance_pct"] is None                # arm A: d0, no drafter
              and by_key[("A", 4, "D132")]["acceptance_pct"] is None
              and by_key[("B", 2, "D32")]["acceptance_pct"] == 46.27               # arm B: 62/134
              and by_key[("B", 3, "D32")]["acceptance_pct"] == 50.0)               # arm B: 100/200
    ok &= acc_ok
    print("%-4s acceptance = accepted/proposed (62/134 -> 46.27%%, 1dp 46.3%% as d2_fixed prints); d0: n/a"
          % ("PASS" if acc_ok else "FAIL"))

    hi = [dict(r, pool=dict(r["pool"], after_gib=12.5)) if r["block"] == 2
          else r for r in _dataset(_scale(BASELINE, 1.12))]
    s_hi = analyze(hi)
    br_ok = (len(s_hi["pool"]["breaches"]) == 2 and all(b["block"] == 2 for b in s_hi["pool"]["breaches"])
             and s_hi["pool"]["max_after_gib"] == 12.5)
    ok &= br_ok and not s["pool"]["breaches"]
    print("%-4s a 12.5 GiB pool-cached read on block 2 breaches the %.1f GiB rule on both its records "
          "(max %.3f)"
          % ("PASS" if br_ok else "FAIL", POOL_STOP_GIB,
             s_hi["pool"]["max_after_gib"] if s_hi["pool"]["max_after_gib"] is not None else -1))

    runs = [dict(r, prompt_tokens=20000) if (r["depth"] == "D132" and r["block"] == 1) else r
            for r in _dataset(_scale(BASELINE, 1.12))]
    try:
        void_ok = any("VOID" in n for n in analyze(runs)["void_notes"])
    except SystemExit:                             # the depth lost a pair -> refused, not halved
        void_ok = True
    ok &= void_ok
    print("%-4s a 20,000-token run at depth D132 (registered 132,026) is voided, not averaged in"
          % ("PASS" if void_ok else "FAIL"))

    try:
        analyze([_rec(1, "A", "D32", 35.5)])
        partial_ok = False
    except SystemExit:
        partial_ok = True
    ok &= partial_ok
    print("%-4s a partial window (1 of 4 records) is refused rather than reported"
          % ("PASS" if partial_ok else "FAIL"))

    try:
        analyze([{"block": 1, "arm": "A", "depth": "P12", "metric": "prefill_tps", "value": 2300.0,
                  "prompt_tokens": 12023, "cached_tokens": 0, "wall_s": 5.0, "ts": "x"}])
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

    fd, tmp = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w") as fh:
        json.dump({"runs": _dataset(_scale(BASELINE, 1.12))}, fh)
    doc_ok = analyze(load_runs(tmp))["verdict"] == "SHIP"
    ok &= doc_ok
    print("%-4s a {'runs': [...]} document is accepted too (window.py-compatible)"
          % ("PASS" if doc_ok else "FAIL"))
    os.unlink(tmp)

    rendered = render(s).splitlines()
    hdr_line = [l for l in rendered if l.startswith("depth metric")][0]
    head_ok = all(c in hdr_line for c in ["A(b1)", "A(b4)", "B(b2)", "B(b3)", "r(B2,A1)", "r(B3,A4)"])
    ok &= head_ok
    print("%-4s the table header labels each cell with the block BLOCK_PLAN assigns to it"
          % ("PASS" if head_ok else "FAIL"))
    n_rows = len([l for l in rendered if l.startswith("  b")])
    rows_ok = n_rows == len(s["per_run"]) == 8            # 2 arms x 2 blocks x 2 depths
    ok &= rows_ok
    print("%-4s the raw per-run table prints one row per record (%d rows, 2 arms x 2 blocks x 2 depths)"
          % ("PASS" if rows_ok else "FAIL", n_rows))

    # the restore-pool rule (§6.5): the restored d0 service must not still hold what the d3 arm held
    g1 = restore_pool_gate({"cached_gib": 0.076}, {"cached_gib": 0.105}, {"cached_gib": 0.120})
    g2 = restore_pool_gate({"cached_gib": 0.076}, {"cached_gib": 0.105}, {"cached_gib": 7.900})
    g3 = restore_pool_gate({"cached_gib": 0.076}, None, {"cached_gib": 0.1})
    gate_ok = g1[0] and not g2[0] and not g3[0]
    ok &= gate_ok
    print("%-4s restore pool gate: 0.120 GiB passes, 7.900 GiB (the d3 arm's retention) fails, "
          "missing reading fails\n     %s\n     %s"
          % ("PASS" if gate_ok else "FAIL", g1[1], g2[1]))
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
