#!/usr/bin/env python3
"""analyze_w5a.py — decision engine for the W5-A gemv-group fusion window
(2026-12-15). Pre-registered in PLAN.md (w5a-gemvgroup-window); this analyzer
is FROZEN for the window and its output is the decision — pasted verbatim
into REPORT.md. Never a mean of means (AGENTS.md trap 20).

Arms: A = pristine 113c95b7…, B = W4-B fused variant 3c56d474….
Structure: equivalence gate (E0/E1/E2) -> t=1 probes -> 17 cycles (cycle 1
warm-up, excluded; cycles 2..17 = 16 measured adjacent pairs, AB/BA
alternating) -> optional extension cycles 18..33 when the pre-registered
trigger fired (16 complete pairs, median rT <= 0.995, count(rT<1) in {10,11}).

Metrics per run: decode_time_sum = sum of per-session decode_s (decode-only
time; decision metric family) and agg_tok_s = sum of per-session tok_s
(attnvar formula; secondary). Per measured pair i:
    rT_i = decode_time_sum(B_i) / decode_time_sum(A_i)   (decision)
    rS_i = agg_tok_s(B_i) / agg_tok_s(A_i)               (reported)

Decision (PREREG/task, time direction):
    PASS      iff median(rT) <= 0.995 AND count(rT<1) >= 12/16
              (pooled 32: count >= 24/32)
    EXTEND    iff median(rT) <= 0.995 AND count(rT<1) in {10, 11} and no
              extension data — "extend to 32 before any decision"
    FAIL      iff median(rT) > 0.995 OR count(rT<1) < 10
              (or the t=1 probe blocks: median decode_s B/A > 1.005)
    otherwise INCONCLUSIVE, naming the unmet clause(s).
A t=1 gate that is missing or breached can never yield PASS (fail closed).

Falsifiers (window-voiding):
    CARD_FAULT   any run with gpu page_fault_delta > 0
    DRIFT        |median(A dsum, cycles 14..17)/median(A dsum, 2..5) - 1|>0.05
    EQUIV_BREACH equivalence gate not EQUIV_PASS, t=1 text mismatch, or a
                 text-sha mismatch between arms on any measured pair
    UNDERPOWERED < 16 complete measured pairs (rule applied to pairs on
                 hand; < 12 pairs can never PASS)

Usage: analyze_w5a.py <evidence_root>
  evidence_root: dir containing runs/*.context.json, equivalence_gate.json,
  t1_probe.json (admission_probe.json / window_meta.json optional).
"""
import json
import os
import sys
from math import comb

CYCLES_MEASURED = range(2, 18)
CYCLES_EXTENSION = range(18, 34)
WARMUP_CYCLE = 1
PASS_RATIO = 0.995
FAVOR_16 = 12
FAVOR_10_11 = (10, 11)
FAVOR_32 = 24
DRIFT_WINDOW = 0.05
DRIFT_EARLY = (2, 3, 4, 5)
DRIFT_LATE = (14, 15, 16, 17)
MIN_PAIRS_PASS = 12
T1_BLOCK_RATIO = 1.005
T1_LABELS = ["t1_a1", "t1_b1", "t1_a2", "t1_b2", "t1_a3", "t1_b3"]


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
    if k > n:
        return 0.0
    return sum(comb(n, j) for j in range(k, n + 1)) / (2.0 ** n)


def load_contexts(runs_dir):
    ctxs = {}
    for fn in sorted(os.listdir(runs_dir)):
        if not fn.endswith(".context.json"):
            continue
        ctx = json.load(open(os.path.join(runs_dir, fn)))
        for key in ("cycle", "arm", "label", "rc", "phase"):
            if key not in ctx:
                raise AnalyzeError("%s: missing field %r" % (fn, key))
        if ctx["label"] in ctxs:
            raise AnalyzeError("duplicate label %s" % ctx["label"])
        ctxs[ctx["label"]] = ctx
    return ctxs


def pair_stats(ctx):
    """(decode_time_sum, agg_tok_s, row text-shas) or None for incomplete."""
    if ctx.get("rc") != 0 or not ctx.get("summary"):
        return None
    s = ctx["summary"]
    d = s.get("decode_time_sum")
    a = s.get("aggregate_tok_s")
    if not isinstance(d, (int, float)) or d <= 0:
        raise AnalyzeError("%s: bad decode_time_sum %r" % (ctx["label"], d))
    if not isinstance(a, (int, float)) or a <= 0:
        raise AnalyzeError("%s: bad aggregate_tok_s %r" % (ctx["label"], a))
    shas = [r["text_sha256"] for r in s["rows"]]
    return float(d), float(a), shas


def decide(evidence):
    root = evidence
    runs_dir = os.path.join(root, "runs")
    ctxs = load_contexts(runs_dir)
    out = {"per_pair": [], "falsifiers": {}, "verdict": None,
           "t1_probe": {}, "counts": {}, "decision_detail": None}

    # ---- equivalence gate (precondition) -----------------------------------
    eq_path = os.path.join(root, "equivalence_gate.json")
    if not os.path.exists(eq_path):
        raise AnalyzeError("equivalence_gate.json missing — window not gated")
    eq = json.load(open(eq_path))
    # independent re-check from the embedded run summaries (defense in depth)
    recheck = None
    try:
        def rows(lab):
            return ctxs[lab]["summary"]["rows"]
        r0, r1, r2 = rows("e0_a"), rows("e1_a"), rows("e2_b")
        def same(a, b):
            return (len(a) == len(b) and
                    all(x["text_sha256"] == y["text_sha256"] and
                        x["tokens"] == y["tokens"] for x, y in zip(a, b)))
        recheck = {"e0_eq_e1": same(r0, r1), "e0_eq_e2": same(r0, r2)}
    except Exception as e:
        recheck = {"error": str(e)}
    out["equivalence_gate"] = {"decision": eq.get("decision"), "recheck": recheck}
    if eq.get("decision") != "EQUIV_PASS":
        out["verdict"] = ("INCONCLUSIVE-EQUIV",
                          "equivalence gate decision=%s (not EQUIV_PASS): %r"
                          % (eq.get("decision"), eq.get("e0_vs_e1", {}) or eq.get("detail")))
        return out
    if recheck and (recheck.get("e0_eq_e1") is not True or recheck.get("e0_eq_e2") is not True):
        out["verdict"] = ("INCONCLUSIVE-EQUIV",
                          "equivalence_gate.json says EQUIV_PASS but the "
                          "summaries do not re-check: %r" % (recheck,))
        return out

    # ---- CARD_FAULT over ALL runs ------------------------------------------
    faults = sorted(lab for lab, c in ctxs.items() if c.get("page_fault_delta", 0) > 0)
    out["falsifiers"]["card_fault_runs"] = faults

    # ---- t=1 probe -----------------------------------------------------------
    t1 = {"verdict": "T1_INCOMPLETE"}
    t1_path = os.path.join(root, "t1_probe.json")
    if os.path.exists(t1_path):
        t1rec = json.load(open(t1_path))
        t1["text_decision"] = t1rec.get("decision")
        try:
            ds = {"A": [], "B": []}
            for lab in T1_LABELS:
                r = ctxs[lab]["summary"]["rows"][0]
                ds["A" if "_a" in lab else "B"].append(float(r["decode_s"]))
            t1["median_decode_s_A"] = median(ds["A"]) if len(ds["A"]) == 3 else None
            t1["median_decode_s_B"] = median(ds["B"]) if len(ds["B"]) == 3 else None
            if t1["median_decode_s_A"] and t1["median_decode_s_B"]:
                t1["ratio_B_over_A"] = t1["median_decode_s_B"] / t1["median_decode_s_A"]
                t1["block"] = t1["ratio_B_over_A"] > T1_BLOCK_RATIO
            t1["n_A"], t1["n_B"] = len(ds["A"]), len(ds["B"])
        except Exception as e:
            t1["error"] = str(e)
    out["t1_probe"] = t1

    # ---- measured pairs -------------------------------------------------------
    ratios = []       # (cycle, rT, rS, status, breach)
    a_dsum_by_cyc = {}
    breach_pairs = []
    for cyc in list(CYCLES_MEASURED) + list(CYCLES_EXTENSION):
        la = "c%02d_a" % cyc
        lb = "c%02d_b" % cyc
        ca, cb = ctxs.get(la), ctxs.get(lb)
        sa = pair_stats(ca) if ca else None
        sb = pair_stats(cb) if cb else None
        row = {"cycle": cyc,
               "phase": (ca or cb or {}).get("phase", "missing"),
               "A_dsum": sa[0] if sa else None, "B_dsum": sb[0] if sb else None,
               "A_agg": sa[1] if sa else None, "B_agg": sb[1] if sb else None,
               "rT": None, "rS": None, "status": "incomplete"}
        if sa:
            a_dsum_by_cyc[cyc] = sa[0]
        if sa and sb:
            row["rT"] = sb[0] / sa[0]
            row["rS"] = sb[1] / sa[1]
            row["status"] = "ok"
            # EQUIV_BREACH re-check: per-session text sha A == B
            if sa[2] != sb[2]:
                row["status"] = "ok-textsha-breach"
                breach_pairs.append(cyc)
        ratios.append(row)
    measured = [r for r in ratios if r["cycle"] in CYCLES_MEASURED]
    extension = [r for r in ratios if r["cycle"] in CYCLES_EXTENSION]
    complete = [r for r in ratios if r["status"].startswith("ok")]
    out["per_pair"] = ratios
    out["counts"] = {"measured_complete": sum(1 for r in measured if r["status"].startswith("ok")),
                     "extension_present": len(extension),
                     "extension_complete": sum(1 for r in extension if r["status"].startswith("ok"))}

    # ---- falsifiers ------------------------------------------------------------
    drift = None
    early = [a_dsum_by_cyc[c] for c in DRIFT_EARLY if c in a_dsum_by_cyc]
    late = [a_dsum_by_cyc[c] for c in DRIFT_LATE if c in a_dsum_by_cyc]
    if len(early) >= 2 and len(late) >= 2:
        drift = abs(median(late) / median(early) - 1.0)
    out["falsifiers"]["drift"] = drift
    out["falsifiers"]["drift_early_median"] = median(early) if early else None
    out["falsifiers"]["drift_late_median"] = median(late) if late else None
    out["falsifiers"]["equiv_breach_pairs"] = breach_pairs

    void = None
    if faults:
        void = ("INCONCLUSIVE-CARD_FAULT",
                "GPU-1 page-fault delta > 0 in %s" % ", ".join(faults))
    elif breach_pairs:
        void = ("INCONCLUSIVE-EQUIV_BREACH",
                "text-sha mismatch between arms on measured pairs %s" % breach_pairs)
    elif drift is not None and drift > DRIFT_WINDOW:
        void = ("INCONCLUSIVE-DRIFT",
                "|median(A dsum late/early) - 1| = %.4f > %.3f" % (drift, DRIFT_WINDOW))
    if void:
        out["verdict"] = void
        return out

    # ---- t=1 gate --------------------------------------------------------------
    t1_blocks = False
    t1_usable = False
    if t1.get("text_decision") == "T1_TEXT_PASS" and not t1.get("block") is None \
            and t1.get("median_decode_s_A") and t1.get("median_decode_s_B"):
        t1_usable = True
        t1_blocks = bool(t1.get("block"))
    elif t1.get("text_decision") == "EQUIV_BREACH":
        out["verdict"] = ("INCONCLUSIVE-EQUIV_BREACH",
                          "t=1 probe text mismatch across arms: %r" % (t1,))
        return out

    # ---- decision ----------------------------------------------------------------
    n = len(complete)
    rTs = [r["rT"] for r in complete]
    med = median(rTs)
    fav = sum(1 for r in rTs if r < 1.0)
    detail = ("median(rT)=%.4f, count(rT<1)=%d/%d" % (med, fav, n))
    pooled32 = (out["counts"]["extension_complete"] == 16 and n == 32)
    if pooled32:
        detail += " (pooled 32-pair extension rule: PASS iff median<=0.995 & count>=24; P(X>=%d|Bin(32,1/2))=%.4f)" % (
            FAVOR_32, binom_tail_ge(32, FAVOR_32))
        if med <= PASS_RATIO and fav >= FAVOR_32:
            verdict = "PASS"
        else:
            unmet = []
            if med > PASS_RATIO:
                unmet.append("median(rT)=%.4f > %.3f" % (med, PASS_RATIO))
            if fav < FAVOR_32:
                unmet.append("count(rT<1)=%d < %d" % (fav, FAVOR_32))
            verdict = "FAIL"
            detail += " — bar failed: " + "; ".join(unmet)
    elif n < 16:
        flag = "UNDERPOWERED (n=%d<16) " % n
        if n < MIN_PAIRS_PASS:
            verdict = "INCONCLUSIVE"
            detail = flag + detail + "; n < %d — PASS impossible" % MIN_PAIRS_PASS
        else:
            verdict = "INCONCLUSIVE"
            detail = flag + detail + "; fewer than 16 complete pairs — no decision"
    elif med <= PASS_RATIO and fav in FAVOR_10_11:
        verdict = "EXTEND_REQUIRED"
        detail += (" — median clears the bar but favour count in {10,11}: "
                   "extend to 32 pairs before any decision (no extension data on hand)")
    else:
        p16 = binom_tail_ge(16, FAVOR_16)
        detail += " (P(X>=%d|Bin(16,1/2))=%.4f)" % (FAVOR_16, p16)
        if med > PASS_RATIO:
            verdict = "FAIL"
            detail += " — median(rT)=%.4f > %.3f (improvement < 0.5%% or regression)" % (med, PASS_RATIO)
        elif fav < FAVOR_10_11[0]:
            verdict = "FAIL"
            detail += " — count(rT<1)=%d < %d" % (fav, FAVOR_10_11[0])
        elif fav >= FAVOR_16:
            verdict = "PASS"
            detail += " — bar met: median<=%.3f and %d/16 favour B" % (PASS_RATIO, fav)
        else:
            verdict = "INCONCLUSIVE"
            detail += " — unmet clause(s) named"
    if t1_usable and t1_blocks:
        verdict = "FAIL"
        detail += ("; BLOCKED by t=1 probe: median decode_s B/A = %.4f > %.3f "
                   "(no-regression gate)" % (t1["ratio_B_over_A"], T1_BLOCK_RATIO))
    elif not t1_usable:
        if verdict == "PASS":
            verdict = "INCONCLUSIVE"
            detail += ("; t=1 gate not evaluated (%r) — PASS withheld, fail closed"
                       % (t1.get("text_decision") or t1.get("error"),))
    out["decision_detail"] = detail
    out["summary_stats"] = {
        "median_rT": med, "favor_B": fav, "n_pairs": n,
        "median_rT_A_vs_B_time": med,
    }
    out["verdict"] = (verdict, detail)
    return out


def print_report(out):
    print("== W5-A gemv-group fusion window 2026-12-15 — analyzer output (pre-registered rule) ==")
    eq = out["equivalence_gate"]
    print("equivalence gate: %s  recheck=%s" % (eq["decision"], eq["recheck"]))
    t1 = out["t1_probe"]
    print("t=1 probe: text=%s  medians A=%s B=%s ratio=%s block=%s" % (
        t1.get("text_decision"),
        ("%.3f" % t1["median_decode_s_A"]) if t1.get("median_decode_s_A") else "n/a",
        ("%.3f" % t1["median_decode_s_B"]) if t1.get("median_decode_s_B") else "n/a",
        ("%.4f" % t1["ratio_B_over_A"]) if t1.get("ratio_B_over_A") else "n/a",
        t1.get("block")))
    print()
    print("pairs table (decision metric rT = decode_time_sum(B)/decode_time_sum(A);")
    print("secondary rS = agg_tok_s(B)/agg_tok_s(A)):")
    print("  cyc  phase       A_dsum_s  B_dsum_s    rT      A_agg   B_agg     rS    status")
    for r in out["per_pair"]:
        def f(v, fmt="%.2f"):
            return (fmt % v) if isinstance(v, (int, float)) else "  --  "
        print("  %3d  %-11s %8s %9s %7s %7s %7s %7s  %s" % (
            r["cycle"], r["phase"], f(r["A_dsum"]), f(r["B_dsum"]),
            f(r["rT"], "%.4f"), f(r["A_agg"]), f(r["B_agg"]),
            f(r["rS"], "%.4f"), r["status"]))
    print()
    fs = out["falsifiers"]
    print("falsifiers: card_fault_runs=%s  drift=%s (early med %s, late med %s)  "
          "equiv_breach_pairs=%s  counts=%s" % (
              fs.get("card_fault_runs", []),
              ("%.4f" % fs["drift"]) if fs.get("drift") is not None else "n/a",
              ("%.2f" % fs["drift_early_median"]) if fs.get("drift_early_median") else "n/a",
              ("%.2f" % fs["drift_late_median"]) if fs.get("drift_late_median") else "n/a",
              fs.get("equiv_breach_pairs", []), out.get("counts")))
    verdict, detail = out["verdict"]
    print()
    print("FINAL VERDICT: %s — %s" % (verdict, detail))
    print("[bar: PASS iff median(rT)<=0.995 & count(rT<1)>=12/16 (pooled 32: >=24/32);")
    print("      10-11/16 with median pass -> extend to 32; t=1 probe median B/A>1.005 blocks PASS]")


def main():
    if len(sys.argv) != 2 or not os.path.isdir(sys.argv[1]):
        print("usage: analyze_w5a.py <evidence_root>", file=sys.stderr)
        return 2
    out = decide(sys.argv[1])
    print_report(out)
    with open(os.path.join(sys.argv[1], "ANALYZER-OUTPUT.json"), "w") as fh:
        json.dump(out, fh, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())