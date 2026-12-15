#!/usr/bin/env python3
"""analyze_w3a.py — decision engine for the W3-A fair-pool reference window (2026-12-15).

Pre-registered in PLAN.md (sha256 acbb8eecd74bae2171d4c0676f2c1ae2f999b6ebac8f0d804e9dc6795dddbe96,
written before the first measurement); this analyzer is FROZEN for the window and its output is
the decision — pasted verbatim into REPORT.md. Never a mean of means.

Structure: 17 rounds; round 1 is warm-up (excluded); rounds 2..17 are the 16 measured rounds.
Metric (as attnvar-window-20261213's analyze.py computes it):
    per session tok_s = (completion_tokens - 1) / (t_last - t_first)   [decode-only]
    run aggregate    = sum of the four sessions' tok_s

Concurrency gate (PLAN.md): a measured round is CONCURRENT iff all four TTFTs lie within
CONC_GATE_S = 1.0 s of each other (spread = max - min <= 1.0). Serialized rounds are reported
and EXCLUDED from the decision median — never silently counted as 4-concurrent measurements.
Threshold basis: the observed structure is bimodal (baseline truly-concurrent spread 0.003 s;
W2-A serialized 16.1-16.4 s), so any threshold in [0.1, 10] s classifies both identically.

Baseline (NOT re-measured; committed evidence):
    attnvar arm A (program 113c95b7, undrafted deck, same workload shape, 16 measured
    rounds): median 164.36 tok/s (min 160.80, max 166.28).
    Evidence: tools/c2/attnvar-window-20261213/evidence/{ANALYZER-OUTPUT.txt,pins.json}.

Decision (frozen):
    conc       = measured rounds with TTFT spread <= 1.0 s   (decision set)
    ref_median = median(aggregate, conc)
    ratio      = ref_median / 164.36
    ratio <  0.95  -> FALSIFIED-KEEP-OURS  (fair-pool reference does not beat ours)
    ratio >= 1.05  -> REBASE-STANDS        (reference beats ours with a fair pool)
    otherwise      -> INCONCLUSIVE         (name the band)
    n_conc == 0    -> INCONCLUSIVE-NO-CONCURRENT-ROUNDS (question not answerable from data;
                      serialized structure reported; mixture median for reference only)

Boundary comparisons use a 1e-9 epsilon to absorb float representation error (W2-A lesson).

Window falsifiers (applied before the decision):
    CARD_FAULT   any round with page_fault_delta > 0 -> window void (driver halts; flagged here)
    DRIFT        |median(last 4 concurrent)/median(first 4 concurrent) - 1| > 0.05 -> void
                 (needs >= 2 points per side; computed on the concurrent subset)
    UNDERPOWERED n_conc < 16 -> rule applied literally to concurrent rounds on hand, flagged
    WEAK         n_conc < 12 -> additionally WEAK; REBASE-STANDS cannot stand

Fail-closed on the records: a rc==0 summary whose prompts_sha / shape gate / cache gate /
session count do not match the pre-registered shape raises AnalyzeError (the harness must
never have written it). A round whose rows lack ttft cannot be certified concurrent and is
reported UNCLASSIFIABLE, excluded from the decision set.

Usage:
    analyze_w3a.py <runs_dir> [--json <path>]
    analyze_w3a.py --selftest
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
CONC_GATE_S = 1.0          # TTFT spread <= 1.0 s -> concurrent (PLAN.md)
DRIFT_WINDOW = 0.05
DRIFT_EARLY_N = 4          # first 4 concurrent rounds (round order)
DRIFT_LATE_N = 4           # last 4 concurrent rounds (round order)
MIN_WEAK = 12              # n_conc < 12 -> WEAK; REBASE-STANDS impossible
EPS = 1e-9                 # boundary epsilon (representation error only)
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


def classify(ctx):
    """Concurrency classification of a round (PLAN.md concurrency gate).

    Returns (class, spread) where class in
      concurrent   spread <= CONC_GATE_S
      serialized   spread >  CONC_GATE_S
      unclassifiable  ttft missing for any session (cannot certify concurrent)
      none         no summary (refused/failed/warm-up-without-summary)
    """
    s = ctx.get("summary")
    if not s:
        return "none", None
    ttfts = [r.get("ttft") for r in s.get("rows", [])]
    if len(ttfts) != NSSESS or any(t is None for t in ttfts):
        return "unclassifiable", None
    spread = max(ttfts) - min(ttfts)
    if spread <= CONC_GATE_S:
        return "concurrent", round(spread, 3)
    return "serialized", round(spread, 3)


def round_detail(ctx):
    s = ctx.get("summary")
    if not s:
        return {}
    rows = s.get("rows", [])
    return {"ttft_s": [r.get("ttft") for r in rows],
            "per_stream_tok_s": [r.get("tok_s") for r in rows]}


def analyze(runs_dir, verbose=True):
    runs = load_runs(runs_dir)
    out = {"rounds": [], "falsifiers": {}, "decision": {}}

    missing = [r for r in range(1, ROUNDS_TOTAL + 1) if r not in runs]
    if missing:
        out["missing_rounds"] = missing

    meas_conc = []     # (round, agg) concurrent measured rounds — the decision set
    meas_all = []      # (round, agg) every measured round (census only)
    ser_detail = []
    for rnd in range(1, ROUNDS_TOTAL + 1):
        ctx = runs.get(rnd)
        status = "warm-up" if rnd == WARMUP else "measured"
        row = {"round": rnd, "status": status}
        if ctx is None:
            row.update({"present": False, "rc": None, "agg": None, "cls": "missing"})
        else:
            cls, spread = classify(ctx)
            agg = agg_of(ctx)
            row.update({"present": True, "rc": ctx.get("rc"), "agg": agg,
                        "cls": cls, "ttft_spread_s": spread,
                        "page_fault_delta": ctx.get("page_fault_delta"),
                        "detail": round_detail(ctx)})
            if status == "measured" and agg is not None:
                meas_all.append((rnd, agg))
                if cls == "concurrent":
                    meas_conc.append((rnd, agg))
                elif cls == "serialized":
                    ser_detail.append({"round": rnd, "agg": agg, "spread_s": spread,
                                       "ttft_s": row["detail"].get("ttft_s"),
                                       "per_stream_tok_s": row["detail"].get("per_stream_tok_s")})
        out["rounds"].append(row)

    # --- falsifiers ---------------------------------------------------------
    faults = [(r["round"], r["page_fault_delta"]) for r in out["rounds"]
              if r.get("present") and (r.get("page_fault_delta") or 0) > 0]
    card_fault = bool(faults)
    early = [v for rnd, v in meas_conc
             if FIRST_MEASURED <= rnd < FIRST_MEASURED + DRIFT_EARLY_N]
    late = [v for rnd, v in meas_conc
            if ROUNDS_TOTAL - DRIFT_LATE_N + 1 <= rnd <= ROUNDS_TOTAL]
    drift = None
    if len(early) >= 2 and len(late) >= 2:
        drift = abs(median(late) / median(early) - 1.0)
    void = False
    void_reason = None
    if card_fault:
        void, void_reason = True, "CARD_FAULT (page-fault delta > 0 in round(s) %s)" % faults
    elif drift is not None and drift > DRIFT_WINDOW:
        void, void_reason = True, "DRIFT |late/early - 1| = %.4f > %.3f" % (drift, DRIFT_WINDOW)
    n_all = len(meas_all)
    n_conc = len(meas_conc)
    underpowered = n_conc < N_MEASURED
    weak = n_conc < MIN_WEAK
    out["falsifiers"] = {
        "card_fault": card_fault, "card_fault_rounds": faults,
        "drift_early_median": median(early) if len(early) >= 2 else None,
        "drift_late_median": median(late) if len(late) >= 2 else None,
        "drift": drift, "void": void, "void_reason": void_reason,
        "n_measured": n_all, "n_measured_expected": N_MEASURED,
        "n_concurrent": n_conc,
        "n_serialized": sum(1 for r in out["rounds"]
                            if r.get("present") and r.get("status") == "measured"
                            and r.get("cls") == "serialized"),
        "n_unclassifiable": sum(1 for r in out["rounds"]
                                if r.get("present") and r.get("status") == "measured"
                                and r.get("cls") == "unclassifiable"),
        "underpowered": underpowered, "weak": weak,
        "missing_rounds": out.get("missing_rounds", []),
    }

    # --- decision (frozen rule) ---------------------------------------------
    dec = {"baseline_median_tok_s": BASELINE, "baseline_n": BASELINE_N,
           "concurrency_gate_s": CONC_GATE_S}
    vals = [v for _, v in meas_conc]
    if not meas_all:
        dec.update({"verdict": "INCONCLUSIVE", "detail": "no measured rounds"})
    elif not vals:
        mix = median([v for _, v in meas_all])
        dec.update({"n_concurrent": 0, "mixture_median_reference_only": mix})
        dec.update({"verdict": "INCONCLUSIVE-NO-CONCURRENT-ROUNDS",
                    "detail": ("no measured round passed the concurrency gate "
                               "(TTFT spread <= %.1f s); the fair-pool 4-concurrent question "
                               "is not answerable from the data; serialized structure reported; "
                               "mixture median %.2f tok/s is reference-only, not the verdict "
                               "input" % (CONC_GATE_S, mix))})
    else:
        ref_median = median(vals)
        ratio = ref_median / BASELINE
        dec.update({
            "n_concurrent": n_conc,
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
            detail = ("fair-pool ref median %.2f < %.2fx baseline %.2f = %.2f tok/s — "
                      "falsifier fires: base choice stays keep-ours"
                      % (ref_median, FALSIFY_LT, BASELINE, FALSIFY_LT * BASELINE))
        elif ratio >= REBASE_GE - EPS:
            verdict = "REBASE-STANDS"
            detail = ("fair-pool ref median %.2f >= %.2fx baseline %.2f = %.2f tok/s — "
                      "rebase premise stands" % (ref_median, REBASE_GE, BASELINE,
                                                 REBASE_GE * BASELINE))
            if weak:
                detail += (" [WEAK: n_conc=%d < %d — REBASE-STANDS cannot stand on < %d]"
                           % (n_conc, N_MEASURED, MIN_WEAK))
        else:
            verdict = "INCONCLUSIVE"
            detail = ("ratio %.4f inside [%.2f, %.2f): ref median %.2f vs baseline %.2f"
                      % (ratio, FALSIFY_LT, REBASE_GE, ref_median, BASELINE))
        if underpowered and not void:
            detail += (" [UNDERPOWERED: n_conc=%d < %d measured concurrent rounds; "
                       "n_serialized=%d excluded]" % (n_conc, N_MEASURED,
                                                      out["falsifiers"]["n_serialized"]))
        dec.update({"verdict": verdict, "detail": detail})
    out["decision"] = dec

    # --- structure census ----------------------------------------------------
    out["structure"] = {
        "concurrent_rounds": [{"round": rnd, "agg": agg,
                               "ttft_spread_s": next((r.get("ttft_spread_s")
                                                      for r in out["rounds"]
                                                      if r.get("round") == rnd), None)}
                              for rnd, agg in meas_conc],
        "serialized_rounds": ser_detail,
        "unclassifiable_rounds": [r["round"] for r in out["rounds"]
                                  if r.get("present") and r.get("cls") == "unclassifiable"],
    }

    if verbose:
        print_report(out)
    return out


def print_report(out):
    d = out["decision"]
    f = out["falsifiers"]
    print("== W3-A fair-pool reference window 2026-12-15 — analyzer output (frozen rule) ==")
    print("arm REF-FAIR: reference package 540ca170... on Mainline checkpoint e6427665...")
    print("pool policy: --pool_backing=elastic --memory_bytes=32256mib (baseline-identical)")
    print("baseline: attnvar arm A 113c95b7... median %.2f tok/s (n=%d), not re-measured"
          % (d["baseline_median_tok_s"], d["baseline_n"]))
    print("metric: aggregate decode tok/s = sum of per-session tok_s (attnvar definition)")
    print("concurrency gate: TTFT spread <= %.1f s; serialized rounds excluded from the decision"
          % CONC_GATE_S)
    print()
    print("rounds:")
    print("  rnd  status     rc      cls              agg_tok_s  ttft_spread_s  pf_delta")
    for r in out["rounds"]:
        if not r.get("present"):
            print("  %3d  %-9s  %-6s  MISSING" % (r["round"], r["status"], "-"))
            continue
        print("  %3d  %-9s  %-6s  %-16s  %-10s  %-13s  %s" % (
            r["round"], r["status"], r["rc"], r.get("cls"),
            ("%.2f" % r["agg"]) if r["agg"] is not None else "refused",
            r.get("ttft_spread_s", "-"), r.get("page_fault_delta")))
    print()
    print("falsifiers: CARD_FAULT=%s rounds=%s  DRIFT=%s (conc early med %s, conc late med %s)  "
          "n_measured=%d/%d  n_concurrent=%d  n_serialized=%d  UNDERPOWERED=%s WEAK=%s" % (
              f["card_fault"], f["card_fault_rounds"],
              ("%.4f" % f["drift"]) if f["drift"] is not None else "n/a",
              ("%.2f" % f["drift_early_median"]) if f["drift_early_median"] else "n/a",
              ("%.2f" % f["drift_late_median"]) if f["drift_early_median"] else "n/a",
              f["n_measured"], f["n_measured_expected"],
              f["n_concurrent"], f["n_serialized"],
              f["underpowered"], f["weak"]))
    if f["void"]:
        print("WINDOW: VOID — " + f["void_reason"])
    else:
        print("WINDOW: CLEAN (no window falsifier fired)")
    print()
    st = out["structure"]
    print("census: %d concurrent, %d serialized, %d unclassifiable"
          % (len(st["concurrent_rounds"]), len(st["serialized_rounds"]),
             len(st["unclassifiable_rounds"])))
    for s in st["serialized_rounds"]:
        print("  serialized round %d: agg %.2f, spread %.3f s, ttfts %s"
              % (s["round"], s["agg"], s["spread_s"],
                 [round(t, 3) if t is not None else None for t in (s["ttft_s"] or [])]))
    print()
    if d.get("ref_median_tok_s") is not None:
        print("conc: median %.2f tok/s (min %.2f, max %.2f) over %d concurrent rounds"
              % (d["ref_median_tok_s"], d["ref_min_tok_s"], d["ref_max_tok_s"],
                 d["n_concurrent"]))
        print("ratio = %.2f / %.2f = %.4f   (falsifier < %.2f = %.2f tok/s; "
              "rebase >= %.2f = %.2f tok/s)"
              % (d["ref_median_tok_s"], d["baseline_median_tok_s"], d["ratio"],
                 FALSIFY_LT, d["falsify_band_below_tok_s"],
                 REBASE_GE, d["rebase_band_above_tok_s"]))
    if d.get("mixture_median_reference_only") is not None:
        print("mixture median (reference only): %.2f tok/s" % d["mixture_median_reference_only"])
    print("FINAL VERDICT: %s — %s" % (d["verdict"], d["detail"]))


def selftest():
    import tempfile
    tmp = tempfile.mkdtemp(prefix="w3a-selftest-")
    d = 0

    def ctx(rnd, agg, pf=0, rc=0, ttft_stagger=0.0):
        # ttft_stagger=0.0 -> all four TTFTs equal (concurrent); >0 -> session 2 late
        rows = [{"session": k, "tok_s": (agg or 0) / 4.0,
                 "ttft": 30.0 + (ttft_stagger if k == 2 else 0.0),
                 "prompt_tokens": 33390, "cached_tokens": 0} for k in range(4)]
        return {"round": rnd, "label": "w3a_r%02d" % rnd, "arm": "REF-FAIR", "rc": rc,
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

    def full(agg, stagger=0.0, **kw):
        return [ctx(1, agg, ttft_stagger=stagger)] + [ctx(r, agg, ttft_stagger=stagger, **kw)
                                                      for r in range(2, 18)]

    # 1. flat at baseline, all concurrent -> ratio 1.0 -> INCONCLUSIVE
    out = analyze(write(tmp + "/t1", full(164.36)), verbose=False)
    assert out["decision"]["verdict"] == "INCONCLUSIVE", out["decision"]
    assert abs(out["decision"]["ratio"] - 1.0) < 1e-9
    assert out["falsifiers"]["n_concurrent"] == 16
    print("[selftest] ok: flat at baseline -> INCONCLUSIVE (ratio %.4f, n_conc 16)"
          % out["decision"]["ratio"])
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

    # 6. concurrency gate: serialized rounds excluded from the decision set
    #    16 measured: rounds 2..17; rounds 5..8 serialized with INFLATED aggregates
    #    (W2-A-style mixture). Decision must use only the 12 concurrent rounds (flat 164.36)
    #    -> INCONCLUSIVE (not REBASE-STANDS from the inflated mixture), UNDERPOWERED flag.
    ctxs = [ctx(1, 164.36)]
    for r in range(2, 18):
        if 5 <= r <= 8:
            ctxs.append(ctx(r, 240.0, ttft_stagger=16.0))   # serialized, inflated
        else:
            ctxs.append(ctx(r, 164.36))
    out = analyze(write(tmp + "/t8", ctxs), verbose=False)
    assert out["falsifiers"]["n_concurrent"] == 12, out["falsifiers"]
    assert out["falsifiers"]["n_serialized"] == 4
    assert abs(out["decision"]["ref_median_tok_s"] - 164.36) < 1e-9, out["decision"]
    assert out["decision"]["verdict"] == "INCONCLUSIVE", out["decision"]
    assert "UNDERPOWERED" in out["decision"]["detail"]
    assert not out["falsifiers"]["weak"]          # 12 concurrent -> not WEAK
    assert len(out["structure"]["serialized_rounds"]) == 4
    print("[selftest] ok: 4 serialized inflated rounds excluded -> median stays %.2f, "
          "n_conc 12 UNDERPOWERED" % out["decision"]["ref_median_tok_s"])
    d += 1

    # 7. spread boundary: exactly CONC_GATE_S -> concurrent; just over -> serialized
    c_conc = ctx(2, 164.36)
    c_conc["summary"]["rows"][2]["ttft"] = c_conc["summary"]["rows"][0]["ttft"] + CONC_GATE_S
    assert classify(c_conc)[0] == "concurrent"
    c_ser = ctx(2, 164.36)
    c_ser["summary"]["rows"][2]["ttft"] = c_ser["summary"]["rows"][0]["ttft"] + CONC_GATE_S + 1e-3
    assert classify(c_ser)[0] == "serialized"
    print("[selftest] ok: spread gate boundary (==%.1f concurrent, >%.1f serialized)"
          % (CONC_GATE_S, CONC_GATE_S))
    d += 1

    # 8. n_conc == 0 -> INCONCLUSIVE-NO-CONCURRENT-ROUNDS, mixture printed reference-only
    ctxs = [ctx(1, 200.0, ttft_stagger=16.0)]
    for r in range(2, 18):
        ctxs.append(ctx(r, 200.0, ttft_stagger=16.0))
    out = analyze(write(tmp + "/t9", ctxs), verbose=False)
    assert out["decision"]["verdict"] == "INCONCLUSIVE-NO-CONCURRENT-ROUNDS", out["decision"]
    assert out["falsifiers"]["n_concurrent"] == 0 and out["falsifiers"]["n_serialized"] == 16
    assert abs(out["decision"]["mixture_median_reference_only"] - 200.0) < 1e-9
    print("[selftest] ok: all-serialized -> INCONCLUSIVE-NO-CONCURRENT-ROUNDS "
          "(mixture 200.0 reference-only)")
    d += 1

    # 9. UNDERPOWERED / WEAK on concurrent count
    ctxs = [ctx(1, 200.0)] + [ctx(r, 200.0 * 1.1) for r in range(2, 16)]
    out = analyze(write(tmp + "/t10", ctxs), verbose=False)
    assert out["decision"]["verdict"] == "REBASE-STANDS"
    assert "UNDERPOWERED" in out["decision"]["detail"]
    assert out["falsifiers"]["underpowered"] and not out["falsifiers"]["weak"]
    ctxs = [ctx(1, 200.0)] + [ctx(r, 200.0 * 1.1) for r in range(2, 13)]
    out = analyze(write(tmp + "/t11", ctxs), verbose=False)
    assert out["falsifiers"]["weak"] and "cannot stand" in out["decision"]["detail"]
    print("[selftest] ok: UNDERPOWERED / WEAK flags")
    d += 1

    # 10. refused round (rc=1, no summary) -> does not count
    ctxs = full(164.36)
    ctxs[5]["rc"] = 1          # round 5 refused
    ctxs[5]["summary"] = None
    out = analyze(write(tmp + "/t12", ctxs), verbose=False)
    assert out["falsifiers"]["n_measured"] == 15
    assert out["falsifiers"]["n_concurrent"] == 15
    assert out["falsifiers"]["underpowered"]
    print("[selftest] ok: refused round excluded -> n=%d UNDERPOWERED"
          % out["falsifiers"]["n_measured"])
    d += 1

    # 11. fail-closed: summary with wrong prompts_sha / bad shape / cached>0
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

    # 12. warm-up excluded from the decision
    ctxs = full(164.36)
    ctxs[0]["summary"]["aggregate_tok_s"] = 1.0    # garbage warm-up
    out = analyze(write(tmp + "/t13", ctxs), verbose=False)
    assert abs(out["decision"]["ratio"] - 1.0) < 1e-9
    print("[selftest] ok: warm-up round excluded from every decision input")
    d += 1

    # 13. unclassifiable round (missing ttft) -> excluded from decision set
    ctxs = full(164.36)
    ctxs[4]["summary"]["rows"][1]["ttft"] = None
    out = analyze(write(tmp + "/t14", ctxs), verbose=False)
    assert out["falsifiers"]["n_concurrent"] == 15
    assert out["falsifiers"]["n_unclassifiable"] == 1
    print("[selftest] ok: missing-ttft round UNCLASSIFIABLE, excluded")
    d += 1

    print("analyze_w3a.py --selftest: PASS (%d checks)" % d)
    return 0


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--selftest":
        return selftest()
    if len(sys.argv) < 2 or not os.path.isdir(sys.argv[1]):
        print(__doc__.strip().splitlines()[1], file=sys.stderr)
        print("usage: analyze_w3a.py <runs_dir> [--json path] | --selftest", file=sys.stderr)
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