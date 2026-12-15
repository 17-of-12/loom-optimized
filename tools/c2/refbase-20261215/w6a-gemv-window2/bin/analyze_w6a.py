#!/usr/bin/env python3
"""analyze_w6a.py — decision engine for the W6-A gemv-fusion window v2
(2026-12-15). Pre-registered in PLAN.md (w6a-gemv-window2); this analyzer is
FROZEN for the window and its output is the decision — pasted verbatim into
REPORT.md. Never a mean of means (lean-kernel AGENTS trap 20).

Arms: A = pristine 113c95b7…, B = W4-B fused variant 3c56d474….
Structure: equivalence gate (G1a t=4 / G1b t=1 / G2a t=2 / G2b same-restart;
all at ~102-token deterministic depth; 33k full-text equality is NOT a gate —
W5-A evidence) -> 17 timing cycles (cycle 1 warm-up, excluded; cycles 2..17 =
16 measured adjacent pairs, AB/BA alternating, fresh restart per slot) ->
optional extension cycles 18..33 when the pre-registered trigger fired
(16 complete pairs, median rT <= 0.995, count(rT<1) in {10, 11}).

Metrics per run: decode_time_sum = sum of per-session decode_s (decode-only
time; decision metric family) and agg_tok_s = sum of per-session tok_s
(attnvar analyze formula; secondary). Per measured pair i:
    rT_i = decode_time_sum(B_i) / decode_time_sum(A_i)   (decision)
    rS_i = agg_tok_s(B_i) / agg_tok_s(A_i)               (reported)

Decision (dispatch/task, time direction — "median(B)/median(A) <= 0.995" is a
time ratio; W5-A PLAN §4 / W4-B PREREG reading of the identical rule text):
    PASS      iff median(rT) <= 0.995 AND count(rT<1) >= 12/16
              (pooled 32: count >= 24/32)
    EXTEND    iff median(rT) <= 0.995 AND count(rT<1) in {10, 11} and no
              extension data — "extend to 32 before any decision"
    FAIL      iff median(rT) > 0.995 OR count(rT<1) < 10
    otherwise INCONCLUSIVE, naming the unmet clause(s).
A gate that is missing or not GATE_PASS can never yield PASS (fail closed).

Falsifiers (window-voiding):
    CARD_FAULT     any run with gpu page_fault_delta > 0
    DRIFT          |median(A dsum, cycles 14..17)/median(A dsum, 2..5) - 1|>0.05
    UNDERPOWERED   < 16 complete measured pairs (rule applied to pairs on
                   hand; < 12 pairs can never PASS)
NOT falsifiers (PLAN.md §1.5): 33k cross-arm text-sha differences — the
service is nondeterministic at 33k T=0 across restarts (W5-A evidence); the
count of pairs whose A/B text differs is reported as service-noise forensics.

Usage: analyze_w6a.py <evidence_root>
  evidence_root: dir containing runs/*.context.json, equivalence_gate.json.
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
GATE_GROUPS = {
    "G1a": (["g1a_a1", "g1a_a2"], ["g1a_b1", "g1a_b2"]),
    "G1b": (["g1b_a1", "g1b_a2"], ["g1b_b1", "g1b_b2"]),
    "G2a": (["g2a_a1", "g2a_a2"], ["g2a_b1", "g2a_b2"]),
    "G2b": (["g2b_a_r1", "g2b_a_r2"], ["g2b_b_r1", "g2b_b_r2"]),
}
GATE_FIELDS = ("text_sha256", "tokens", "prompt_tokens")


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


def gate_sig(ctx, session=None):
    rows = ctx["summary"]["rows"]
    if session is not None:
        rows = [rows[session]]
    return [{f: r[f] for f in GATE_FIELDS} for r in rows]


def recheck_gate(ctxs):
    """Independent re-derivation of each group's identity from embedded
    summaries (defense in depth against a bad comparator record)."""
    out = {}
    for name, (a_labs, b_labs) in GATE_GROUPS.items():
        try:
            rec = {}
            for lab in a_labs + b_labs:
                c = ctxs[lab]
                if c.get("rc") != 0 or not c.get("summary"):
                    raise AnalyzeError("%s: gate run rc=%s summary=%s"
                                       % (lab, c.get("rc"), bool(c.get("summary"))))
                rec[lab] = gate_sig(c)
            a_within = rec[a_labs[0]] == rec[a_labs[1]]
            b_within = rec[b_labs[0]] == rec[b_labs[1]]
            cross = rec[a_labs[0]] == rec[b_labs[0]]
            out[name] = {"a_within": a_within, "b_within": b_within,
                         "cross": cross,
                         "pass": bool(a_within and b_within and cross)}
        except Exception as e:
            out[name] = {"error": "%s: %s" % (type(e).__name__, e), "pass": False}
    return out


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
    toks = [r["tokens"] for r in s["rows"]]
    if any(t != 256 for t in toks):
        raise AnalyzeError("%s: token-count gate violated %r" % (ctx["label"], toks))
    return float(d), float(a), shas


def decide(evidence):
    root = evidence
    runs_dir = os.path.join(root, "runs")
    ctxs = load_contexts(runs_dir)
    out = {"per_pair": [], "falsifiers": {}, "verdict": None,
           "counts": {}, "decision_detail": None,
           "g1b_descriptive": {"error": "not evaluated — window aborted before timing"}}

    # ---- equivalence gate (precondition) -----------------------------------
    eq_path = os.path.join(root, "equivalence_gate.json")
    if not os.path.exists(eq_path):
        raise AnalyzeError("equivalence_gate.json missing — window not gated")
    eq = json.load(open(eq_path))
    recheck = recheck_gate(ctxs)
    out["equivalence_gate"] = {"decision": eq.get("decision"), "recheck": recheck}
    if eq.get("decision") != "GATE_PASS":
        out["verdict"] = ("INCONCLUSIVE-GATE",
                          "equivalence gate decision=%s (not GATE_PASS): groups=%s"
                          % (eq.get("decision"),
                             {k: v.get("decision") for k, v in
                              (eq.get("groups") or {}).items()}))
        return out
    bad = [k for k, v in recheck.items() if not v.get("pass")]
    if bad:
        out["verdict"] = ("INCONCLUSIVE-GATE",
                          "equivalence_gate.json says GATE_PASS but the summaries "
                          "do not re-check: %s" % {k: recheck[k] for k in bad})
        return out

    # ---- CARD_FAULT over ALL runs ------------------------------------------
    faults = sorted(lab for lab, c in ctxs.items() if c.get("page_fault_delta", 0) > 0)
    out["falsifiers"]["card_fault_runs"] = faults

    # ---- G1b descriptive no-regression signal (NOT blocking; PLAN §3) -------
    g1b = {"scope": "n=2/arm at ~102-tok context; descriptive only, not a "
                    "blocking gate (no noise-floor estimate for this instrument)"}
    try:
        ds = {"A": [], "B": []}
        for lab in ("g1b_a1", "g1b_a2"):
            ds["A"].append(float(ctxs[lab]["summary"]["rows"][0]["decode_s"]))
        for lab in ("g1b_b1", "g1b_b2"):
            ds["B"].append(float(ctxs[lab]["summary"]["rows"][0]["decode_s"]))
        g1b["median_decode_s_A"] = median(ds["A"])
        g1b["median_decode_s_B"] = median(ds["B"])
        g1b["ratio_B_over_A"] = g1b["median_decode_s_B"] / g1b["median_decode_s_A"]
    except Exception as e:
        g1b["error"] = str(e)
    out["g1b_descriptive"] = g1b

    # ---- measured pairs -------------------------------------------------------
    ratios = []       # (cycle, rT, rS, status, text-forensics)
    a_dsum_by_cyc = {}
    text_diff_pairs = []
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
               "rT": None, "rS": None, "status": "incomplete",
               "text_sha_diff": None}
        if sa:
            a_dsum_by_cyc[cyc] = sa[0]
        if sa and sb:
            row["rT"] = sb[0] / sa[0]
            row["rS"] = sb[1] / sa[1]
            row["status"] = "ok"
            # 33k text forensics (PLAN §1.5): recorded, NOT a falsifier
            row["text_sha_diff"] = sa[2] != sb[2]
            if row["text_sha_diff"]:
                text_diff_pairs.append(cyc)
        ratios.append(row)
    measured = [r for r in ratios if r["cycle"] in CYCLES_MEASURED]
    extension = [r for r in ratios if r["cycle"] in CYCLES_EXTENSION]
    complete = [r for r in ratios if r["status"].startswith("ok")]
    out["per_pair"] = ratios
    out["falsifiers"]["x33k_text_diff_pairs"] = text_diff_pairs
    out["falsifiers"]["x33k_text_diff_note"] = (
        "33k T=0 is nondeterministic across restarts (W5-A evidence); A/B text "
        "differences here are service noise, not patch signal — forensics only")
    out["counts"] = {"measured_complete": sum(1 for r in measured if r["status"].startswith("ok")),
                     "extension_present": sum(1 for r in extension
                                              if (ctxs.get("c%02d_a" % r["cycle"]) or
                                                  ctxs.get("c%02d_b" % r["cycle"]))),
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

    void = None
    if faults:
        void = ("INCONCLUSIVE-CARD_FAULT",
                "GPU-1 page-fault delta > 0 in %s" % ", ".join(faults))
    elif drift is not None and drift > DRIFT_WINDOW:
        void = ("INCONCLUSIVE-DRIFT",
                "|median(A dsum late/early) - 1| = %.4f > %.3f" % (drift, DRIFT_WINDOW))
    if void:
        out["verdict"] = void
        return out

    # ---- decision ----------------------------------------------------------------
    n = len(complete)
    rTs = [r["rT"] for r in complete]
    med = median(rTs)
    fav = sum(1 for r in rTs if r < 1.0)
    detail = ("median(rT)=%.4f, count(rT<1)=%d/%d" % (med, fav, n))
    pooled32 = (out["counts"]["extension_complete"] == 16 and n == 32)
    if pooled32:
        p32 = binom_tail_ge(32, FAVOR_32)
        detail += (" (pooled 32-pair extension rule: PASS iff median<=0.995 & "
                   "count>=24; P(X>=%d|Bin(32,1/2))=%.4f)" % (FAVOR_32, p32))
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
    out["decision_detail"] = detail
    out["summary_stats"] = {"median_rT": med, "favor_B": fav, "n_pairs": n}
    out["verdict"] = (verdict, detail)
    return out


def print_report(out):
    print("== W6-A gemv-fusion window v2 2026-12-15 — analyzer output (pre-registered rule) ==")
    eq = out["equivalence_gate"]
    print("equivalence gate: %s  recheck=%s" % (eq["decision"],
          {k: v.get("pass", v.get("error")) for k, v in eq["recheck"].items()}))
    g1b = out["g1b_descriptive"]
    if "ratio_B_over_A" in g1b:
        print("G1b descriptive (NOT blocking): median decode_s A=%.3f B=%.3f ratio=%.4f  [%s]"
              % (g1b["median_decode_s_A"], g1b["median_decode_s_B"],
                 g1b["ratio_B_over_A"], g1b["scope"]))
    else:
        print("G1b descriptive: unavailable (%s)" % g1b.get("error"))
    print()
    print("pairs table (decision metric rT = decode_time_sum(B)/decode_time_sum(A);")
    print("secondary rS = agg_tok_s(B)/agg_tok_s(A); text_sha_diff = 33k forensics, NOT a gate):")
    print("  cyc  phase       A_dsum_s  B_dsum_s    rT      A_agg   B_agg     rS    status  text_diff")
    for r in out["per_pair"]:
        def f(v, fmt="%.2f"):
            return (fmt % v) if isinstance(v, (int, float)) else "  --  "
        print("  %3d  %-11s %8s %9s %7s %7s %7s %7s  %-9s %s" % (
            r["cycle"], r["phase"], f(r["A_dsum"]), f(r["B_dsum"]),
            f(r["rT"], "%.4f"), f(r["A_agg"]), f(r["B_agg"]),
            f(r["rS"], "%.4f"), r["status"], r["text_sha_diff"]))
    print()
    fs = out["falsifiers"]
    print("falsifiers: card_fault_runs=%s  drift=%s (early med %s, late med %s)  "
          "x33k_text_diff_pairs=%s  counts=%s" % (
              fs.get("card_fault_runs", []),
              ("%.4f" % fs["drift"]) if fs.get("drift") is not None else "n/a",
              ("%.2f" % fs["drift_early_median"]) if fs.get("drift_early_median") else "n/a",
              ("%.2f" % fs["drift_late_median"]) if fs.get("drift_late_median") else "n/a",
              fs.get("x33k_text_diff_pairs", []), out.get("counts")))
    verdict, detail = out["verdict"]
    print()
    print("FINAL VERDICT: %s — %s" % (verdict, detail))
    print("[bar: PASS iff median(rT)<=0.995 & count(rT<1)>=12/16 (pooled 32: >=24/32);")
    print("      10-11/16 with median pass -> extend to 32; 33k text equality is NOT a gate]")


def main():
    if len(sys.argv) != 2 or not os.path.isdir(sys.argv[1]):
        print("usage: analyze_w6a.py <evidence_root>", file=sys.stderr)
        return 2
    out = decide(sys.argv[1])
    print_report(out)
    with open(os.path.join(sys.argv[1], "ANALYZER-OUTPUT.json"), "w") as fh:
        json.dump(out, fh, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())