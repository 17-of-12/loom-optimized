#!/usr/bin/env python3
"""analyze.py — decision engine for the attnvar paired window 2026-12-13.

Pre-registered in PLAN.md (committed before the first measurement); this
analyzer is FROZEN for the window and its output is the decision — pasted
verbatim into the report. Never a mean of means (AGENTS.md trap 20).

Arms: A = stock, B = v1, C = v2.
Structure: 17 interleaved cycles (A_i, B_i, C_i); cycle 1 is warm-up and is
excluded from every decision input. Measured cycles 2..17 give 16 per-pair
ratios per arm:
    rB_i = agg(B_i) / agg(A_i)
    rC_i = agg(C_i) / agg(A_i)
where agg = aggregate decode tok/s = sum of per-session tok_s over the four
sessions (the only measured metric; decode-only).

Decision per arm on its 16 ratios (median + sign test):
    SHIP   if median(r) >= 1.025 and count(r > 1) >= 13
    REJECT if median(r) <= 0.975 and count(r < 1) >= 13
    otherwise INCONCLUSIVE, naming the unmet clause(s).
Bar rationale: ~2.5% within-session noise floor (AGENTS.md trap 21); a
1-3% kernel delta needs >=16 adjacent pairs, so the median must clear the
noise floor by 2.5% and the sign test at one-sided p <= 0.0106
(P(X>=13), X~Bin(16, 1/2) = 697/65536).

Window-level falsifiers (computed here, applied to all arms):
    DRIFT        |median(agg A, cycles 14..17) / median(agg A, cycles 2..5) - 1| > 0.05
                 -> window void, all arms INCONCLUSIVE-DRIFT
    CARD_FAULT   any measured run with gpu_page_fault_delta > 0 -> window void
    UNDERPOWERED < 16 complete measured pairs for an arm -> rule applied to
                 pairs on hand, flagged; < 12 pairs can never SHIP

Usage:
    analyze.py <runs_dir> [--plan-shape]     # runs_dir: one <label>.context.json per run
    analyze.py --selftest

Each context.json (written by run_window.sh) carries:
    {cycle, arm, label, rc, program_sha, model_id,
     gpu_before, gpu_after, page_fault_delta,
     summary: {aggregate_tok_s, wall_s, rows: [...]} | null}
A run with rc != 0 or summary == null is an INCOMPLETE slot (no summary is
ever written for a refused run, so null + rc=1 is the refused shape).
"""
import json
import math
import os
import sys
from math import comb

CYCLES_TOTAL = 17
WARMUP_CYCLES = (1,)
FIRST_MEASURED = 2
N_MEASURED = 16          # cycles 2..17
SHIP_MEDIAN = 1.025
REJECT_MEDIAN = 0.975
SIGN_N = 13              # count(r > 1) for SHIP, count(r < 1) for REJECT
DRIFT_WINDOW = 0.05
DRIFT_EARLY = (2, 3, 4, 5)
DRIFT_LATE = (14, 15, 16, 17)
MIN_PAIRS_SHIP = 12
ARMS = ("A", "B", "C")
ARM_NAMES = {"A": "stock", "B": "v1", "C": "v2"}
SHA256_PREFIX = {
    "A": "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224",
    "B": "eecaa2ddb47b4373dacb16e3abf05f1f96dcdaef893dd4c3277cc785fad4bae5",
    "C": "9f9f0426a1bd3ea4db69a9206e006b8e2fe399bf7199bb5a9948170bf3102343",
}


class AnalyzeError(Exception):
    """Fail-closed: the records do not describe the pre-registered window."""
    pass


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        raise AnalyzeError("median of empty set")
    mid = n // 2
    if n % 2:
        return xs[mid]
    return (xs[mid - 1] + xs[mid]) / 2.0


def binom_tail_ge(n, k):
    """P(X >= k) for X ~ Bin(n, 1/2), exact."""
    return sum(comb(n, j) for j in range(k, n + 1)) / (2.0 ** n)


def load_runs(runs_dir):
    runs = {}
    for fn in sorted(os.listdir(runs_dir)):
        if not fn.endswith(".context.json"):
            continue
        with open(os.path.join(runs_dir, fn)) as fh:
            ctx = json.load(fh)
        for key in ("cycle", "arm", "label", "rc"):
            if key not in ctx:
                raise AnalyzeError("%s: missing field %r" % (fn, key))
        if ctx["arm"] not in ARMS:
            raise AnalyzeError("%s: unknown arm %r" % (fn, ctx["arm"]))
        key = (int(ctx["cycle"]), ctx["arm"])
        if key in runs:
            raise AnalyzeError("%s: duplicate record for cycle %d arm %s" %
                               (fn, key[0], key[1]))
        runs[key] = ctx
    return runs


def agg_of(ctx):
    """The measured metric for a run, or None for an incomplete slot."""
    if ctx.get("rc") != 0 or not ctx.get("summary"):
        return None
    agg = ctx["summary"].get("aggregate_tok_s")
    if not isinstance(agg, (int, float)) or agg <= 0:
        raise AnalyzeError("%s: non-positive aggregate_tok_s %r" %
                           (ctx["label"], agg))
    return float(agg)


def decide_arm(name, ratios):
    """Pre-registered per-arm decision. Returns (verdict, detail)."""
    n = len(ratios)
    med = median(ratios)
    n_gt = sum(1 for r in ratios if r > 1.0)
    n_lt = sum(1 for r in ratios if r < 1.0)
    p_gt = binom_tail_ge(n, SIGN_N) if n >= SIGN_N else 1.0
    ship_ok = (med >= SHIP_MEDIAN) and (n_gt >= SIGN_N)
    reject_ok = (med <= REJECT_MEDIAN) and (n_lt >= SIGN_N)
    if n < N_MEASURED:
        flag = "UNDERPOWERED (n=%d<%d) " % (n, N_MEASURED)
        if n < MIN_PAIRS_SHIP:
            return ("INCONCLUSIVE",
                    "%smedian=%.4f < n=%d < %d pairs; rule applied to pairs "
                    "on hand but SHIP impossible with < %d pairs"
                    % (flag, med, n, N_MEASURED, MIN_PAIRS_SHIP))
    else:
        flag = ""
    detail = ("median(r)=%.4f, count(r>1)=%d/%d, count(r<1)=%d/%d, "
              "one-sided binom P(X>=%d)=%.4f" %
              (med, n_gt, n, n_lt, n, SIGN_N, p_gt))
    if ship_ok:
        return ("SHIP", flag + detail)
    if reject_ok:
        return ("REJECT", flag + detail)
    # name the unmet clause(s)
    unmet = []
    if med < SHIP_MEDIAN:
        unmet.append("median(r)=%.4f < %.3f" % (med, SHIP_MEDIAN))
    if med > REJECT_MEDIAN:
        unmet.append("median(r)=%.4f > %.3f" % (med, REJECT_MEDIAN))
    if n_gt < SIGN_N:
        unmet.append("count(r>1)=%d < %d" % (n_gt, SIGN_N))
    if n_lt < SIGN_N:
        unmet.append("count(r<1)=%d < %d" % (n_lt, SIGN_N))
    return ("INCONCLUSIVE", flag + detail + " — bar failed: " +
            "; ".join(unmet))


def analyze(runs_dir, verbose=True):
    runs = load_runs(runs_dir)
    out = {"per_pair": [], "arms": {}, "falsifiers": {}, "verdicts": {}}

    # --- completeness census over all 17 cycles ----------------------------
    present = set(runs.keys())
    expected = {(c, a) for c in range(1, CYCLES_TOTAL + 1) for a in ARMS}
    missing = sorted(expected - present)
    if missing:
        # warm-up slots are not decision inputs; a missing warm-up slot is
        # recorded, not fatal. Measured-cycle gaps feed UNDERPOWERED.
        meas_missing = [m for m in missing if m[0] >= FIRST_MEASURED]
        warm_missing = [m for m in missing if m[0] < FIRST_MEASURED]
        for c, a in warm_missing:
            out["per_pair"].append(
                {"cycle": c, "arm": a, "status": "missing-warmup"})
    # duplicate check already in load_runs

    # --- per-pair table + ratios -------------------------------------------
    ratios = {"B": [], "C": []}
    a_by_cyc = {}
    a_aggs = []
    for c in range(FIRST_MEASURED, CYCLES_TOTAL + 1):
        a = runs.get((c, "A"))
        b = runs.get((c, "B"))
        cv = runs.get((c, "C"))
        a_agg = agg_of(a) if a else None
        a_by_cyc[c] = a_agg
        if a_agg is not None:
            a_aggs.append((c, a_agg))
        for v, vctx in (("B", b), ("C", cv)):
            row = {"cycle": c, "arm": v,
                   "A": a_agg,
                   "V": agg_of(vctx) if vctx else None}
            if a_agg is None or row["V"] is None:
                row["status"] = "incomplete"
                row["ratio"] = None
            else:
                row["ratio"] = row["V"] / a_agg
                ratios[v].append(row["ratio"])
                row["status"] = "ok"
            out["per_pair"].append(row)

    out["a_by_cyc"] = a_by_cyc

    # --- falsifiers ---------------------------------------------------------
    faults = [k for k in sorted(runs) if runs[k].get("page_fault_delta", 0) > 0
              and k[0] >= FIRST_MEASURED]
    card_fault = bool(faults)
    drift = None
    early = [v for c, v in a_aggs if c in DRIFT_EARLY]
    late = [v for c, v in a_aggs if c in DRIFT_LATE]
    if len(early) >= 2 and len(late) >= 2:
        drift = abs(median(late) / median(early) - 1.0)
    void = False
    void_reason = None
    if card_fault:
        void, void_reason = True, "CARD_FAULT (page-fault delta > 0 in %s)" % \
            ", ".join("cycle %d %s" % k for k in faults)
    elif drift is not None and drift > DRIFT_WINDOW:
        void, void_reason = True, "DRIFT |late/early - 1| = %.4f > %.3f" % \
            (drift, DRIFT_WINDOW)
    out["falsifiers"] = {
        "card_fault": card_fault,
        "card_fault_runs": faults,
        "drift_early_median": median(early) if early else None,
        "drift_late_median": median(late) if late else None,
        "drift": drift,
        "void": void,
        "void_reason": void_reason,
        "pairs": {v: (len(ratios[v]), N_MEASURED) for v in ("B", "C")},
    }

    # --- per-arm decisions ---------------------------------------------------
    for v in ("B", "C"):
        verdict, detail = decide_arm(v, ratios[v])
        if void:
            verdict = "INCONCLUSIVE-DRIFT" if "DRIFT" in (void_reason or "") \
                else "INCONCLUSIVE-CARD_FAULT"
            detail = "window void: " + void_reason
        out["verdicts"][v] = {"verdict": verdict, "detail": detail,
                              "n_pairs": len(ratios[v]),
                              "median": median(ratios[v]) if ratios[v] else None}

    # --- medians per arm across measured cycles (for the report) ------------
    for arm in ARMS:
        vals = [agg_of(runs[(c, arm)])
                for c in range(FIRST_MEASURED, CYCLES_TOTAL + 1)
                if (c, arm) in runs and agg_of(runs[(c, arm)]) is not None]
        out["arms"][arm] = {
            "n": len(vals),
            "median_tok_s": median(vals) if vals else None,
            "min_tok_s": min(vals) if vals else None,
            "max_tok_s": max(vals) if vals else None,
        }
    # warm-up values, for the record only
    out["warmup"] = {
        arm: (agg_of(runs[(1, arm)]) if (1, arm) in runs else None)
        for arm in ARMS
    }
    if verbose:
        print_report(out)
    return out


def print_report(out):
    print("== attnvar window 2026-12-13 — analyzer output (pre-registered rule) ==")
    print("structure: 17 interleaved cycles (A,B,C); cycle 1 warm-up "
          "(excluded); cycles 2..17 measured")
    print("metric: aggregate decode tok/s = sum of per-session tok_s, 4 sessions")
    print("warm-up cycle 1: A=%s B=%s C=%s" % tuple(
        ("%.2f" % v) if v is not None else "missing" for v in
        (out["warmup"]["A"], out["warmup"]["B"], out["warmup"]["C"])))
    print()
    print("per-pair table (16 measured cycles):")
    print("  cyc   A_tok_s    B_tok_s     rB    C_tok_s     rC    status")
    by_cyc = {}
    for row in out["per_pair"]:
        if row.get("status") == "missing-warmup":
            continue
        by_cyc.setdefault(row["cycle"], {})[row["arm"]] = row
    a_by_cyc = out.get("a_by_cyc", {})
    for c in sorted(by_cyc):
        b = by_cyc[c].get("B", {})
        cv = by_cyc[c].get("C", {})
        a_agg = a_by_cyc.get(c)
        def fmt(r, key="ratio"):
            return ("%.4f" % r[key]) if r.get(key) is not None else "  --  "
        print("  %3d   %8.2f   %8.2f   %s   %8.2f   %s   B:%s C:%s" % (
            c,
            a_agg if a_agg is not None else float("nan"),
            b.get("V") if b.get("V") is not None else float("nan"),
            fmt(b),
            cv.get("V") if cv.get("V") is not None else float("nan"),
            fmt(cv),
            b.get("status", "missing"),
            cv.get("status", "missing"),
        ))
    print()
    f = out["falsifiers"]
    print("falsifiers: CARD_FAULT=%s%s  DRIFT=%s (early med %s, late med %s)  "
          "pairs B=%s C=%s" % (
              f["card_fault"],
              (" runs=%s" % f["card_fault_runs"]) if f["card_fault_runs"] else "",
              ("%.4f" % f["drift"]) if f["drift"] is not None else "n/a",
              ("%.2f" % f["drift_early_median"])
              if f["drift_early_median"] else "n/a",
              ("%.2f" % f["drift_late_median"])
              if f["drift_late_median"] else "n/a",
              str(f["pairs"]["B"]), str(f["pairs"]["C"])))
    if f["void"]:
        print("WINDOW: VOID — " + f["void_reason"])
    else:
        print("WINDOW: CLEAN (no falsifier fired)")
    print()
    for arm, nm in (("A", "stock"), ("B", "v1"), ("C", "v2")):
        a = out["arms"][arm]
        print("arm %s (%s): median tok/s = %s over %d measured cycles "
              "(min %s, max %s)" % (
                  arm, nm,
                  ("%.2f" % a["median_tok_s"]) if a["median_tok_s"] else "n/a",
                  a["n"],
                  ("%.2f" % a["min_tok_s"]) if a["min_tok_s"] else "n/a",
                  ("%.2f" % a["max_tok_s"]) if a["max_tok_s"] else "n/a"))
    print()
    for v in ("B", "C"):
        res = out["verdicts"][v]
        print("FINAL VERDICT %s (%s, %s...): %s — %s "
              "[bar: SHIP median>=%.3f & count(r>1)>=%d ; REJECT median<=%.3f "
              "& count(r<1)>=%d ; else INCONCLUSIVE]" % (
                  v, ARM_NAMES[v], SHA256_PREFIX[v][:8], res["verdict"],
                  res["detail"], SHIP_MEDIAN, SIGN_N, REJECT_MEDIAN, SIGN_N))


# ---------------------------------------------------------------------------
# selftest: synthetic record sets with known verdicts. No network, no card.
# ---------------------------------------------------------------------------

def _ctx(cycle, arm, agg, pf=0, rc=0):
    return {
        "cycle": cycle, "arm": arm, "label": "c%02d_%s" % (cycle, arm.lower()),
        "rc": rc, "program_sha": SHA256_PREFIX[arm] * 2,
        "model_id": "inkling-fp8-4x192k", "page_fault_delta": pf,
        "gpu_before": {}, "gpu_after": {},
        "summary": None if agg is None else {
            "aggregate_tok_s": agg, "wall_s": 100.0,
            "rows": [{"session": k, "tok_s": agg / 4.0} for k in range(4)],
        },
    }


def _write(tmpdir, ctxs):
    os.makedirs(tmpdir, exist_ok=True)
    for ctx in ctxs:
        fn = "%s/%s.context.json" % (tmpdir, ctx["label"])
        with open(fn, "w") as fh:
            json.dump(ctx, fh)
    return tmpdir


def _full_cycle_set(agg_a, rB, rC, cycles=range(2, 18)):
    """16 measured cycles + warm-up; rB/rC: scalar or per-cycle list."""
    ctxs = [_ctx(1, a, agg_a) for a in ARMS]
    for i, c in enumerate(cycles):
        b = rB[i] if isinstance(rB, list) else rB
        cv = rC[i] if isinstance(rC, list) else rC
        ctxs.append(_ctx(c, "A", agg_a))
        ctxs.append(_ctx(c, "B", agg_a * b))
        ctxs.append(_ctx(c, "C", agg_a * cv))
    return ctxs


def selftest():
    import tempfile
    tmp = tempfile.mkdtemp(prefix="attnwin-selftest-")
    d = 0

    # 0. exact binomial tail
    p = binom_tail_ge(16, 13)
    assert abs(p - 697 / 65536.0) < 1e-12, p
    assert abs(binom_tail_ge(16, 16) - 1 / 65536.0) < 1e-12
    print("[selftest] ok: binom tail P(X>=13|Bin(16,1/2)) = 697/65536 = %.6f" % p)
    d += 1

    # 1. flat +3% -> SHIP; flat 0% -> INCONCLUSIVE (named clauses)
    out = analyze(_write(tmp + "/t1", _full_cycle_set(200.0, 1.03, 1.00)),
                  verbose=False)
    assert out["verdicts"]["B"]["verdict"] == "SHIP", out["verdicts"]["B"]
    assert out["verdicts"]["C"]["verdict"] == "INCONCLUSIVE"
    assert "median" in out["verdicts"]["C"]["detail"]
    assert not out["falsifiers"]["void"]
    print("[selftest] ok: flat +3% -> SHIP; flat 0% -> INCONCLUSIVE")
    d += 1

    # 2. flat -4% -> REJECT
    out = analyze(_write(tmp + "/t2", _full_cycle_set(200.0, 0.96, 0.96)),
                  verbose=False)
    assert out["verdicts"]["B"]["verdict"] == "REJECT"
    assert out["verdicts"]["C"]["verdict"] == "REJECT"
    print("[selftest] ok: flat -4% -> REJECT")
    d += 1

    # 3. median clears bar but sign test fails: 12 up / 4 down
    up = [1.04] * 12 + [0.98] * 4
    out = analyze(_write(tmp + "/t3", _full_cycle_set(200.0, up, 1.00)),
                  verbose=False)
    assert out["verdicts"]["B"]["verdict"] == "INCONCLUSIVE"
    assert "count(r>1)=12 < 13" in out["verdicts"]["B"]["detail"]
    assert abs(out["verdicts"]["B"]["median"] - 1.04) < 1e-9
    print("[selftest] ok: median clears bar, sign test fails -> INCONCLUSIVE (clause named)")
    d += 1

    # 4. DRIFT falsifier: ratios flat +3% but A drifts +6% late vs early
    ctxs = []
    for i, c in enumerate(range(2, 18)):
        a = 200.0 if c <= 10 else 212.0          # +6% drift late
        ctxs.append(_ctx(c, "A", a))
        ctxs.append(_ctx(c, "B", a * 1.03))
        ctxs.append(_ctx(c, "C", a * 1.03))
    ctxs += [_ctx(1, x, 200.0) for x in ARMS]
    out = analyze(_write(tmp + "/t4", ctxs), verbose=False)
    assert out["falsifiers"]["void"] and "DRIFT" in out["falsifiers"]["void_reason"]
    assert out["verdicts"]["B"]["verdict"] == "INCONCLUSIVE-DRIFT"
    print("[selftest] ok: A drift +6% late -> window VOID, INCONCLUSIVE-DRIFT")
    d += 1

    # 5. CARD_FAULT falsifier: one page fault in a measured run
    ctxs = _full_cycle_set(200.0, 1.03, 1.03)
    for ctx in ctxs:
        if ctx["cycle"] == 7 and ctx["arm"] == "B":
            ctx["page_fault_delta"] = 1
    out = analyze(_write(tmp + "/t5", ctxs), verbose=False)
    assert out["falsifiers"]["void"] and "CARD_FAULT" in out["falsifiers"]["void_reason"]
    assert out["verdicts"]["B"]["verdict"] == "INCONCLUSIVE-CARD_FAULT"
    print("[selftest] ok: page-fault delta in measured run -> window VOID (no retry)")
    d += 1

    # 6. UNDERPOWERED: 14 pairs, all +5% -> SHIP (>=12 pairs) but flagged
    out = analyze(_write(tmp + "/t6",
                         _full_cycle_set(200.0, 1.05, 1.05,
                                         cycles=range(2, 16))), verbose=False)
    assert out["verdicts"]["B"]["verdict"] == "SHIP"
    assert out["verdicts"]["B"]["detail"].startswith("UNDERPOWERED")
    # 11 pairs, all +5% -> never SHIP
    out = analyze(_write(tmp + "/t7",
                         _full_cycle_set(200.0, 1.05, 1.05,
                                         cycles=range(2, 13))), verbose=False)
    assert out["verdicts"]["B"]["verdict"] == "INCONCLUSIVE"
    assert "SHIP impossible" in out["verdicts"]["B"]["detail"]
    print("[selftest] ok: UNDERPOWERED 14 pairs -> flagged SHIP; 11 pairs -> SHIP impossible")
    d += 1

    # 7. warm-up excluded: garbage warm-up values never enter the decision
    ctxs = _full_cycle_set(200.0, 1.03, 1.03)
    for ctx in ctxs:
        if ctx["cycle"] == 1:
            ctx["summary"] = {"aggregate_tok_s": 1.0, "wall_s": 999.0,
                              "rows": []}
    out = analyze(_write(tmp + "/t8", ctxs), verbose=False)
    assert out["verdicts"]["B"]["verdict"] == "SHIP"
    assert out["warmup"]["A"] == 1.0
    assert out["arms"]["A"]["n"] == 16
    print("[selftest] ok: warm-up cycle excluded from every decision input")
    d += 1

    # 8. refused/incomplete runs (rc=1, no summary) -> incomplete pair
    ctxs = _full_cycle_set(200.0, 1.03, 1.03)
    ctxs = [c for c in ctxs if not (c["cycle"] == 3 and c["arm"] == "B")]
    ctxs.append(_ctx(3, "B", None, rc=1))
    out = analyze(_write(tmp + "/t9", ctxs), verbose=False)
    assert out["falsifiers"]["pairs"]["B"] == (15, 16)
    assert out["verdicts"]["B"]["verdict"] == "SHIP"
    assert out["verdicts"]["B"]["detail"].startswith("UNDERPOWERED")
    print("[selftest] ok: refused run -> incomplete pair -> UNDERPOWERED flag")
    d += 1

    # 9. fail-closed: unknown arm / non-positive agg / duplicate records
    bad = _full_cycle_set(200.0, 1.03, 1.03)
    bad.append({"cycle": 2, "arm": "Z", "label": "zz", "rc": 0})
    t = tmp + "/t10"
    os.makedirs(t)
    for ctx in bad:
        with open("%s/%s.context.json" % (t, ctx["label"]), "w") as fh:
            json.dump(ctx, fh)
    try:
        analyze(t, verbose=False)
        raise AssertionError("unknown arm accepted")
    except AnalyzeError:
        pass
    bad2 = _full_cycle_set(200.0, 1.03, 1.03)
    bad2[-1]["summary"]["aggregate_tok_s"] = -5.0
    t = tmp + "/t11"
    os.makedirs(t)
    for ctx in bad2:
        with open("%s/%s.context.json" % (t, ctx["label"]), "w") as fh:
            json.dump(ctx, fh)
    try:
        analyze(t, verbose=False)
        raise AssertionError("non-positive aggregate accepted")
    except AnalyzeError:
        pass
    t = tmp + "/t12"
    os.makedirs(t)
    with open("%s/c02_a.context.json" % t, "w") as fh:
        json.dump(_ctx(2, "A", 200.0), fh)
    with open("%s/dup02a.context.json" % t, "w") as fh:
        json.dump(_ctx(2, "A", 250.0), fh)   # second record, same (cycle,arm)
    try:
        analyze(t, verbose=False)
        raise AssertionError("duplicate (cycle,arm) accepted")
    except AnalyzeError:
        pass
    print("[selftest] ok: fail-closed on unknown arm, non-positive agg, duplicate (cycle,arm)")
    d += 1

    # 10. median of even n is the mean of the two middle order statistics
    assert median([1.0, 2.0, 3.0, 100.0]) == 2.5
    assert median([5.0]) == 5.0
    print("[selftest] ok: median even/odd n")
    d += 1

    print("analyze.py --selftest: PASS (%d checks)" % d)
    return 0


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--selftest":
        return selftest()
    if len(sys.argv) < 2 or not os.path.isdir(sys.argv[1]):
        print(__doc__.strip().splitlines()[1], file=sys.stderr)
        print("usage: analyze.py <runs_dir> | analyze.py --selftest",
              file=sys.stderr)
        return 2
    analyze(sys.argv[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
