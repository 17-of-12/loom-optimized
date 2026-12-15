#!/usr/bin/env python3
"""analyze_w2a.py — decision engine for the W2-A falsifier window (2026-12-15).

Pre-registered in PLAN.md (sha256 92e8b4b3ef91919ec4b6b2ec90f7a18ba05db046c85967fa6531801bb1e802fd,
written before the first measurement); this analyzer is FROZEN for the window and its output is
the decision — pasted verbatim into REPORT.md. Never a mean of means.

Structure: 17 rounds; round 1 is warm-up (excluded); rounds 2..17 are the 16 measured rounds.
Metric (as attnvar-window-20261213's analyze.py computes it):
    per session tok_s = (completion_tokens - 1) / (t_last - t_first)   [decode-only]
    run aggregate    = sum of the four sessions' tok_s
Baseline (NOT re-measured; committed evidence):
    attnvar arm A (program 113c95b7, undrafted deck, same workload shape, 16 measured
    rounds): median 164.36 tok/s (min 160.80, max 166.28).
    Evidence: tools/c2/attnvar-window-20261213/evidence/{ANALYZER-OUTPUT.txt,pins.json}.

Decision (frozen):
    ref_median = median(aggregate, measured rounds)
    ratio      = ref_median / 164.36
    ratio <  0.95  -> FALSIFIED-KEEP-OURS  (base choice flips to keep-ours)
    ratio >= 1.05  -> REBASE-STANDS        (rebase premise stands)
    otherwise      -> INCONCLUSIVE         (name the band)

Boundary comparisons use a 1e-9 epsilon to absorb float representation error
(a ratio of exactly 0.95 or 1.05 must not flip on representation); the epsilon
is nine orders of magnitude below the ~2.5% noise floor and changes no
measurable verdict.

Window falsifiers (applied before the decision):
    CARD_FAULT   any round with page_fault_delta > 0 -> window void (driver halts; flagged here)
    DRIFT        |median(last 4 measured)/median(first 4 measured) - 1| > 0.05 -> void
    UNDERPOWERED < 16 measured rounds -> rule applied literally to rounds on hand, flagged;
                 < 12 measured rounds -> additionally WEAK; REBASE-STANDS cannot stand < 12.

Fail-closed on the records: a rc==0 summary whose prompts_sha / shape gate / cache gate /
session count do not match the pre-registered shape raises AnalyzeError (the harness must
never have written it).

Usage:
    analyze_w2a.py <runs_dir> [--json <path>]
    analyze_w2a.py --selftest
"""
import json
import os
import sys

BASELINE = 164.36          # attnvar arm A median, tok/s (commit: evidence/ANALYZER-OUTPUT.txt)
BASELINE_N = 16
FALSIFY_LT = 0.95          # ratio < 0.95  -> FALSIFIED-KEEP-OURS
REBASE_GE = 1.05           # ratio >= 1.05 -> REBASE-STANDS
ROUNDS_TOTAL = 17
WARMUP = 1
FIRST_MEASURED = 2
N_MEASURED = 16
DRIFT_WINDOW = 0.05
DRIFT_EARLY_N = 4          # first 4 measured rounds
DRIFT_LATE_N = 4           # last 4 measured rounds
MIN_WEAK = 12              # < 12 measured rounds -> WEAK; REBASE-STANDS impossible
EPS = 1e-9                 # boundary epsilon (module doc: representation error only)
PROMPTS_SHA = "9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c"
P_MIN, P_MAX = 30000, 34000
NSSESS = 4
MAX_NEW = 256
TEMPERATURE = 0.0
SEED = 7


class AnalyzeError(Exception):
    """Fail-closed: the records do not describe the pre-registered window."""


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        raise AnalyzeError("median of empty set")
    mid = n // 2
    if n % 2:
        return xs[mid]
    return (xs[mid - 1] + xs[mid]) / 2.0


def load_runs(runs_dir):
    runs = {}
    for fn in sorted(os.listdir(runs_dir)):
        if not fn.endswith(".context.json"):
            continue
        with open(os.path.join(runs_dir, fn)) as fh:
            ctx = json.load(fh)
        for key in ("round", "label", "rc"):
            if key not in ctx:
                raise AnalyzeError("%s: missing field %r" % (fn, key))
        rnd = int(ctx["round"])
        if not (1 <= rnd <= ROUNDS_TOTAL):
            raise AnalyzeError("%s: round %d outside 1..%d" % (fn, rnd, ROUNDS_TOTAL))
        if rnd in runs:
            raise AnalyzeError("%s: duplicate record for round %d" % (fn, rnd))
        runs[rnd] = ctx
    return runs


def check_summary_shape(label, summary):
    """Re-verify the pre-registered gates from the summary itself (fail-closed)."""
    if summary.get("prompts_sha") != PROMPTS_SHA:
        raise AnalyzeError("%s: summary prompts_sha %r != pinned %s"
                           % (label, summary.get("prompts_sha"), PROMPTS_SHA))
    if summary.get("nsess") != NSSESS:
        raise AnalyzeError("%s: nsess %r != %d" % (label, summary.get("nsess"), NSSESS))
    if summary.get("max_new") != MAX_NEW:
        raise AnalyzeError("%s: max_new %r != %d" % (label, summary.get("max_new"), MAX_NEW))
    samp = summary.get("sampler") or {}
    if float(samp.get("temperature", -1)) != TEMPERATURE or int(samp.get("seed", -1)) != SEED:
        raise AnalyzeError("%s: sampler %r != temperature %s seed %d"
                           % (label, samp, TEMPERATURE, SEED))
    if not summary.get("cached_tokens_all_zero"):
        raise AnalyzeError("%s: cached_tokens_all_zero not set" % label)
    rows = summary.get("rows") or []
    if len(rows) != NSSESS:
        raise AnalyzeError("%s: %d rows != %d sessions" % (label, len(rows), NSSESS))
    for r in rows:
        pt = r.get("prompt_tokens")
        if not isinstance(pt, int) or not (P_MIN <= pt <= P_MAX):
            raise AnalyzeError("%s: session %s prompt_tokens %r outside [%d, %d]"
                               % (label, r.get("session"), pt, P_MIN, P_MAX))
        if r.get("cached_tokens"):
            raise AnalyzeError("%s: session %s cached_tokens %r != 0"
                               % (label, r.get("session"), r.get("cached_tokens")))


def agg_of(ctx):
    """The measured metric for a round, or None for a refused/failed round."""
    if ctx.get("rc") != 0 or not ctx.get("summary"):
        return None
    check_summary_shape(ctx["label"], ctx["summary"])
    agg = ctx["summary"].get("aggregate_tok_s")
    if not isinstance(agg, (int, float)) or agg <= 0:
        raise AnalyzeError("%s: non-positive aggregate_tok_s %r" % (ctx["label"], agg))
    return float(agg)


def round_structure(ctx):
    """Per-round decode structure: staggered TTFT is reported, never refused (PLAN.md)."""
    s = ctx.get("summary")
    if not s:
        return None
    ttfts = [r.get("ttft") for r in s.get("rows", []) if r.get("ttft") is not None]
    tokss = [r.get("tok_s") for r in s.get("rows", []) if r.get("tok_s")]
    if not ttfts:
        return None
    spread = max(ttfts) - min(ttfts)
    return {"ttft_s": ttfts, "spread_s": round(spread, 3),
            "staggered": spread > 5.0,
            "late_sessions": [r["session"] for r in s.get("rows", [])
                              if r.get("ttft") is not None and r["ttft"] > min(ttfts) + 5.0],
            "per_stream_tok_s": tokss}


def analyze(runs_dir, verbose=True):
    runs = load_runs(runs_dir)
    out = {"rounds": [], "falsifiers": {}, "decision": {}}

    missing = [r for r in range(1, ROUNDS_TOTAL + 1) if r not in runs]
    if missing:
        out["missing_rounds"] = missing

    meas_aggs = []
    for rnd in range(1, ROUNDS_TOTAL + 1):
        ctx = runs.get(rnd)
        row = {"round": rnd,
               "status": "warm-up" if rnd == WARMUP else "measured"}
        if ctx is None:
            row.update({"present": False, "rc": None, "agg": None})
        else:
            row.update({"present": True, "rc": ctx.get("rc"),
                        "agg": agg_of(ctx),
                        "page_fault_delta": ctx.get("page_fault_delta"),
                        "structure": round_structure(ctx)})
            if row["agg"] is not None and rnd >= FIRST_MEASURED:
                meas_aggs.append((rnd, row["agg"]))
        out["rounds"].append(row)

    # --- falsifiers ---------------------------------------------------------
    faults = [(r["round"], r["page_fault_delta"]) for r in out["rounds"]
              if r.get("present") and (r.get("page_fault_delta") or 0) > 0]
    card_fault = bool(faults)
    vals = [v for _, v in meas_aggs]
    drift = None
    early = [v for rnd, v in meas_aggs
             if FIRST_MEASURED <= rnd < FIRST_MEASURED + DRIFT_EARLY_N]
    late = [v for rnd, v in meas_aggs
            if ROUNDS_TOTAL - DRIFT_LATE_N + 1 <= rnd <= ROUNDS_TOTAL]
    if len(early) >= 2 and len(late) >= 2:
        drift = abs(median(late) / median(early) - 1.0)
    void = False
    void_reason = None
    if card_fault:
        void, void_reason = True, "CARD_FAULT (page-fault delta > 0 in round(s) %s)" % faults
    elif drift is not None and drift > DRIFT_WINDOW:
        void, void_reason = True, "DRIFT |late/early - 1| = %.4f > %.3f" % (drift, DRIFT_WINDOW)
    n = len(vals)
    underpowered = n < N_MEASURED
    weak = n < MIN_WEAK
    out["falsifiers"] = {
        "card_fault": card_fault, "card_fault_rounds": faults,
        "drift_early_median": median(early) if len(early) >= 2 else None,
        "drift_late_median": median(late) if len(late) >= 2 else None,
        "drift": drift, "void": void, "void_reason": void_reason,
        "n_measured": n, "n_measured_expected": N_MEASURED,
        "underpowered": underpowered, "weak": weak,
        "missing_rounds": out.get("missing_rounds", []),
    }

    # --- decision (frozen rule) ---------------------------------------------
    dec = {"baseline_median_tok_s": BASELINE, "baseline_n": BASELINE_N}
    if not vals:
        dec.update({"verdict": "INCONCLUSIVE", "detail": "no measured rounds"})
    else:
        ref_median = median(vals)
        ratio = ref_median / BASELINE
        dec.update({
            "ref_median_tok_s": ref_median,
            "ref_min_tok_s": min(vals),
            "ref_max_tok_s": max(vals),
            "ratio": ratio,
            "falsify_band_below_tok_s": FALSIFY_LT * BASELINE,
            "rebase_band_above_tok_s": REBASE_GE * BASELINE,
        })
        if void:
            verdict = "INCONCLUSIVE-WINDOW-VOID"
            detail = "window void: " + void_reason
        elif ratio < FALSIFY_LT - EPS:
            verdict = "FALSIFIED-KEEP-OURS"
            detail = ("ref median %.2f < %.2fx baseline %.2f = %.2f tok/s — falsifier "
                      "fires: base choice flips to keep-ours"
                      % (ref_median, FALSIFY_LT, BASELINE, FALSIFY_LT * BASELINE))
        elif ratio >= REBASE_GE - EPS:
            verdict = "REBASE-STANDS"
            detail = ("ref median %.2f >= %.2fx baseline %.2f = %.2f tok/s — rebase "
                      "premise stands" % (ref_median, REBASE_GE, BASELINE,
                                          REBASE_GE * BASELINE))
            if weak:
                detail += (" [WEAK: n=%d < %d measured rounds — REBASE-STANDS cannot "
                           "stand on < %d]" % (n, N_MEASURED, MIN_WEAK))
        else:
            verdict = "INCONCLUSIVE"
            detail = ("ratio %.4f inside [%.2f, %.2f): ref median %.2f vs baseline %.2f"
                      % (ratio, FALSIFY_LT, REBASE_GE, ref_median, BASELINE))
        if underpowered and not void:
            detail += " [UNDERPOWERED: n=%d < %d measured rounds]" % (n, N_MEASURED)
        dec.update({"verdict": verdict, "detail": detail})
    out["decision"] = dec

    # --- structure census ----------------------------------------------------
    st = [r["structure"] for r in out["rounds"]
          if r.get("structure") and r["status"] == "measured"]
    out["structure"] = {
        "measured_rounds_with_structure": len(st),
        "staggered_rounds": sum(1 for s in st if s["staggered"]),
        "staggered_details": [{"round": r["round"], "spread_s": r["structure"]["spread_s"],
                               "late_sessions": r["structure"]["late_sessions"]}
                              for r in out["rounds"]
                              if r.get("structure") and r["status"] == "measured"
                              and r["structure"]["staggered"]],
    }

    if verbose:
        print_report(out)
    return out


def print_report(out):
    d = out["decision"]
    f = out["falsifiers"]
    print("== W2-A falsifier window 2026-12-15 — analyzer output (frozen rule) ==")
    print("arm REF: reference package 540ca170... on Mainline checkpoint e6427665...")
    print("baseline: attnvar arm A 113c95b7... median %.2f tok/s (n=%d), not re-measured"
          % (d["baseline_median_tok_s"], d["baseline_n"]))
    print("metric: aggregate decode tok/s = sum of per-session tok_s (attnvar definition)")
    print()
    print("rounds:")
    print("  rnd  status     rc      agg_tok_s  ttft_spread_s  staggered  pf_delta")
    for r in out["rounds"]:
        if not r.get("present"):
            print("  %3d  %-9s  %-6s  %-10s  MISSING" % (r["round"], r["status"], "-"))
            continue
        st = r.get("structure") or {}
        print("  %3d  %-9s  %-6s  %-10s  %-13s  %-10s  %s" % (
            r["round"], r["status"], r["rc"],
            ("%.2f" % r["agg"]) if r["agg"] is not None else "refused",
            st.get("spread_s", "-"), st.get("staggered", "-"),
            r.get("page_fault_delta")))
    print()
    print("falsifiers: CARD_FAULT=%s rounds=%s  DRIFT=%s (early med %s, late med %s)  "
          "n_measured=%d/%d UNDERPOWERED=%s WEAK=%s" % (
              f["card_fault"], f["card_fault_rounds"],
              ("%.4f" % f["drift"]) if f["drift"] is not None else "n/a",
              ("%.2f" % f["drift_early_median"]) if f["drift_early_median"] else "n/a",
              ("%.2f" % f["drift_late_median"]) if f["drift_early_median"] else "n/a",
              f["n_measured"], f["n_measured_expected"],
              f["underpowered"], f["weak"]))
    if f["void"]:
        print("WINDOW: VOID — " + f["void_reason"])
    else:
        print("WINDOW: CLEAN (no window falsifier fired)")
    print()
    st = out["structure"]
    print("structure: %d measured rounds with structure; %d staggered (TTFT spread > 5s): %s"
          % (st["measured_rounds_with_structure"], st["staggered_rounds"],
             json.dumps(st["staggered_details"])))
    print()
    if d.get("ref_median_tok_s") is not None:
        print("ref: median %.2f tok/s (min %.2f, max %.2f) over %d measured rounds"
              % (d["ref_median_tok_s"], d["ref_min_tok_s"], d["ref_max_tok_s"],
                 f["n_measured"]))
        print("ratio = %.2f / %.2f = %.4f   (falsifier < %.2f = %.2f tok/s; "
              "rebase >= %.2f = %.2f tok/s)"
              % (d["ref_median_tok_s"], d["baseline_median_tok_s"], d["ratio"],
                 FALSIFY_LT, d["falsify_band_below_tok_s"],
                 REBASE_GE, d["rebase_band_above_tok_s"]))
    print("FINAL VERDICT: %s — %s" % (d["verdict"], d["detail"]))


def selftest():
    import tempfile
    tmp = tempfile.mkdtemp(prefix="w2a-selftest-")
    d = 0

    def ctx(rnd, agg, pf=0, rc=0):
        rows = [{"session": k, "tok_s": (agg or 0) / 4.0, "ttft": 30.0 + (10.0 if k == 2 else 0.0),
                 "prompt_tokens": 33390, "cached_tokens": 0} for k in range(4)]
        return {"round": rnd, "label": "w2a_r%02d" % rnd, "arm": "REF", "rc": rc,
                "page_fault_delta": pf,
                "summary": None if agg is None else {
                    "aggregate_tok_s": agg, "nsess": 4, "max_new": 256,
                    "prompts_sha": PROMPTS_SHA,
                    "sampler": {"temperature": 0.0, "seed": 7},
                    "cached_tokens_all_zero": True, "rows": rows}}

    def write(dirname, ctxs):
        os.makedirs(dirname, exist_ok=True)
        for c in ctxs:
            with open("%s/%s.context.json" % (dirname, c["label"]), "w") as fh:
                json.dump(c, fh)
        return dirname

    def full(agg, **kw):
        return [ctx(1, agg)] + [ctx(r, agg, **kw) for r in range(2, 18)]

    # 1. flat at baseline -> ratio 1.0 -> INCONCLUSIVE
    out = analyze(write(tmp + "/t1", full(164.36)), verbose=False)
    assert out["decision"]["verdict"] == "INCONCLUSIVE", out["decision"]
    assert abs(out["decision"]["ratio"] - 1.0) < 1e-9
    print("[selftest] ok: flat at baseline -> INCONCLUSIVE (ratio %.4f)" % out["decision"]["ratio"])
    d += 1

    # 2. flat at 0.94x -> FALSIFIED-KEEP-OURS ; 1.06x -> REBASE-STANDS
    out = analyze(write(tmp + "/t2", full(164.36 * 0.94)), verbose=False)
    assert out["decision"]["verdict"] == "FALSIFIED-KEEP-OURS", out["decision"]
    out = analyze(write(tmp + "/t3", full(164.36 * 1.06)), verbose=False)
    assert out["decision"]["verdict"] == "REBASE-STANDS", out["decision"]
    print("[selftest] ok: 0.94x -> FALSIFIED-KEEP-OURS; 1.06x -> REBASE-STANDS")
    d += 1

    # 3. boundary: exactly 0.95 -> INCONCLUSIVE ; exactly 1.05 -> REBASE-STANDS
    out = analyze(write(tmp + "/t4", full(164.36 * 0.95)), verbose=False)
    assert out["decision"]["verdict"] == "INCONCLUSIVE", out["decision"]
    out = analyze(write(tmp + "/t5", full(164.36 * 1.05)), verbose=False)
    assert out["decision"]["verdict"] == "REBASE-STANDS", out["decision"]
    print("[selftest] ok: boundaries 0.95 -> INCONCLUSIVE, 1.05 -> REBASE-STANDS")
    d += 1

    # 4. DRIFT falsifier: flat ratio but +8% drift late -> void
    ctxs = [ctx(1, 200.0)]
    for r in range(2, 18):
        ctxs.append(ctx(r, 200.0 if r <= 9 else 216.0))
    out = analyze(write(tmp + "/t6", ctxs), verbose=False)
    assert out["falsifiers"]["void"] and "DRIFT" in out["falsifiers"]["void_reason"]
    assert out["decision"]["verdict"] == "INCONCLUSIVE-WINDOW-VOID"
    print("[selftest] ok: +8% drift -> window void, INCONCLUSIVE-WINDOW-VOID")
    d += 1

    # 5. CARD_FAULT flagged from records
    ctxs = full(164.36)
    for c in ctxs:
        if c["round"] == 7:
            c["page_fault_delta"] = 1
    out = analyze(write(tmp + "/t7", ctxs), verbose=False)
    assert out["falsifiers"]["card_fault"] and out["falsifiers"]["void"]
    assert out["decision"]["verdict"] == "INCONCLUSIVE-WINDOW-VOID"
    print("[selftest] ok: page-fault delta -> CARD_FAULT void")
    d += 1

    # 6. UNDERPOWERED: 14 measured rounds, all 1.1x -> REBASE-STANDS flagged UNDERPOWERED
    ctxs = [ctx(1, 200.0)] + [ctx(r, 200.0 * 1.1) for r in range(2, 16)]
    out = analyze(write(tmp + "/t8", ctxs), verbose=False)
    assert out["decision"]["verdict"] == "REBASE-STANDS"
    assert "UNDERPOWERED" in out["decision"]["detail"]
    assert out["falsifiers"]["underpowered"] and not out["falsifiers"]["weak"]
    # 11 measured rounds -> WEAK + REBASE cannot stand
    ctxs = [ctx(1, 200.0)] + [ctx(r, 200.0 * 1.1) for r in range(2, 13)]
    out = analyze(write(tmp + "/t9", ctxs), verbose=False)
    assert out["falsifiers"]["weak"] and "cannot stand" in out["decision"]["detail"]
    print("[selftest] ok: UNDERPOWERED / WEAK flags")
    d += 1

    # 7. refused round (rc=1, no summary) -> does not count
    ctxs = full(164.36)
    ctxs[5]["rc"] = 1          # round 5 refused
    ctxs[5]["summary"] = None
    out = analyze(write(tmp + "/t10", ctxs), verbose=False)
    assert out["falsifiers"]["n_measured"] == 15
    assert out["falsifiers"]["underpowered"]
    print("[selftest] ok: refused round excluded -> n=%d UNDERPOWERED"
          % out["falsifiers"]["n_measured"])
    d += 1

    # 8. fail-closed: summary with wrong prompts_sha / bad shape / cached>0
    for mutate, frag in (
            (lambda s: s.update(prompts_sha="0" * 64), "prompts_sha"),
            (lambda s: s["rows"][0].update(prompt_tokens=29999), "prompt_tokens"),
            (lambda s: s["rows"][1].update(cached_tokens=5), "cached_tokens")):
        ctxs = full(164.36)
        mutate(ctxs[3]["summary"])
        try:
            analyze(write(tmp + "/tf", ctxs), verbose=False)
            raise AssertionError("bad summary accepted (%s)" % frag)
        except AnalyzeError:
            pass
    print("[selftest] ok: fail-closed on prompts_sha / shape / cache violations in summaries")
    d += 1

    # 9. warm-up excluded from the decision
    ctxs = full(164.36)
    ctxs[0]["summary"]["aggregate_tok_s"] = 1.0    # garbage warm-up
    out = analyze(write(tmp + "/t11", ctxs), verbose=False)
    assert abs(out["decision"]["ratio"] - 1.0) < 1e-9
    print("[selftest] ok: warm-up round excluded from every decision input")
    d += 1

    # 10. staggered structure reported, never refused
    out = analyze(write(tmp + "/t12", full(164.36)), verbose=False)
    assert out["structure"]["staggered_rounds"] == 16
    assert out["decision"]["verdict"] == "INCONCLUSIVE"
    print("[selftest] ok: staggered TTFT structure reported (16/16 synthetic rounds)")
    d += 1

    print("analyze_w2a.py --selftest: PASS (%d checks)" % d)
    return 0


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--selftest":
        return selftest()
    if len(sys.argv) < 2 or not os.path.isdir(sys.argv[1]):
        print(__doc__.strip().splitlines()[1], file=sys.stderr)
        print("usage: analyze_w2a.py <runs_dir> [--json path] | --selftest", file=sys.stderr)
        return 2
    runs_dir = sys.argv[1]
    json_path = None
    if "--json" in sys.argv:
        json_path = sys.argv[sys.argv.index("--json") + 1]
    out = analyze(runs_dir)
    if json_path:
        with open(json_path, "w") as fh:
            json.dump(out, fh, indent=1)
        print("written: %s" % json_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())