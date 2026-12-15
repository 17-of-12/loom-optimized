#!/usr/bin/env python3
"""analyze_w9a.py — decision engine for the W9-A combined-candidate window under
the PRODUCTION deck (2026-12-15). Pre-registered in PLAN.md
(w9a-combined-proddeck); this analyzer is FROZEN for the window and its output
is the decision — pasted verbatim into REPORT.md. Never a mean of means
(lean-kernel AGENTS trap 20).

Derived from W8-A's analyze_w8a.py (sha a1dfc14f...) with exactly the changes
W9-A PLAN §3/§4 pre-registers:
  1. the acceptance clause: per-slot acceptance records (tools/c2/acceptance.py,
     measured schema-1 counters, draft_depth 2) are aggregated per arm and
     ACC_OK <=> acc_agg(B) >= acc_agg(A) - 0.02; PASS requires it, and a
     missing/derived record makes the clause not-evaluable, which caps the
     verdict at REPORT_ONLY (fail closed);
  2. the gate fallback mapping (PLAN §4 FB-3): a GATE_UNSTABLE draft2 suite can
     still proceed iff the FB-2 draft0 suite is GATE_PASS and every P-suite
     within-arm diff is text_sha256-only; the verdict then carries the
     GATE_PARTIAL caveat. The mapping is re-derived here from the embedded
     records (the driver implements the same frozen mapping).
Everything else (rT/rS metric family, PASS/REPORT_ONLY/FAIL structure,
falsifiers, G1b descriptive) is unchanged from W8-A.

Arms: A = pristine 113c95b7… (= production), B = combined candidate 534f6e73…
(gemv group fusion + FK1-lite + FK3-sound on the monolith).
Deck: production ab5de9d3… (draft_depth 2, model inkling-4x192k-agent).

Metrics per run: decode_time_sum = sum of per-session decode_s (decision metric
family) and agg_tok_s = sum of per-session tok_s (secondary). Per measured pair
i:  rT_i = decode_time_sum(B_i)/decode_time_sum(A_i)   (decision)
    rS_i = agg_tok_s(B_i)/agg_tok_s(A_i)               (reported)

Decision (W9-A PLAN §3, frozen pre-data):
    PASS        iff median(rT) <= 0.995 AND count(rT<1) >= 12/16 AND ACC_OK
    REPORT_ONLY iff median(rT) <= 0.995 AND (count(rT<1) < 12/16 OR NOT ACC_OK
                OR acceptance not evaluable) — the unmet clause is named
    FAIL        iff median(rT) > 0.995
    INCONCLUSIVE if < 16 complete pairs (UNDERPOWERED), a falsifier fires, or
                the gate mapping does not proceed.
A gate that does not proceed per the frozen mapping can never yield PASS.

Falsifiers (window-voiding):
    CARD_FAULT     any run with gpu page_fault_delta > 0
    DRIFT          |median(A dsum, cycles 14..17)/median(A dsum, 2..5) - 1| > 0.05
    UNDERPOWERED   < 16 complete measured pairs
NOT falsifiers (PLAN §4): 33k cross-arm text-sha differences — the service is
nondeterministic at 33k T=0 across restarts (W5-A/W6-B evidence); reported as
service-noise forensics.

Usage: analyze_w9a.py <evidence_root>
  evidence_root: dir containing runs/*.context.json, equivalence_gate.json
                 (and equivalence_gate_draft0.json iff the FB-2 branch ran).
"""
import json
import os
import sys
from math import comb

CYCLES_MEASURED = range(2, 18)
WARMUP_CYCLE = 1
PASS_RATIO = 0.995
FAVOR_16 = 12
DRIFT_WINDOW = 0.05
DRIFT_EARLY = (2, 3, 4, 5)
DRIFT_LATE = (14, 15, 16, 17)
MIN_PAIRS_PASS = 12
ACC_TOLERANCE = 0.02          # PLAN §3: acc_agg(B) >= acc_agg(A) - 0.02
MODEL_PROD_DECK = "inkling-4x192k-agent"
MODEL_D0_DECK = "inkling-fp8-4x192k"
GATE_GROUPS = {
    "G1a": (["g1a_a1", "g1a_a2"], ["g1a_b1", "g1a_b2"]),
    "G1b": (["g1b_a1", "g1b_a2"], ["g1b_b1", "g1b_b2"]),
    "G2a": (["g2a_a1", "g2a_a2"], ["g2a_b1", "g2a_b2"]),
    "G2b": (["g2b_a_r1", "g2b_a_r2"], ["g2b_b_r1", "g2b_b_r2"]),
}
GATE_GROUPS_D0 = {
    "G1a": (["g1a_d0_a1", "g1a_d0_a2"], ["g1a_d0_b1", "g1a_d0_b2"]),
    "G1b": (["g1b_d0_a1", "g1b_d0_a2"], ["g1b_d0_b1", "g1b_d0_b2"]),
    "G2a": (["g2a_d0_a1", "g2a_d0_a2"], ["g2a_d0_b1", "g2a_d0_b2"]),
    "G2b": (["g2b_d0_a_r1", "g2b_d0_a_r2"], ["g2b_d0_b_r1", "g2b_d0_b_r2"]),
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


def recheck_gate(ctxs, groups, expect_model):
    """Independent re-derivation of each group's identity from embedded
    summaries (defense in depth against a bad comparator record)."""
    out = {}
    for name, (a_labs, b_labs) in groups.items():
        try:
            rec = {}
            for lab in a_labs + b_labs:
                c = ctxs[lab]
                if c.get("rc") != 0 or not c.get("summary"):
                    raise AnalyzeError("%s: gate run rc=%s summary=%s"
                                       % (lab, c.get("rc"), bool(c.get("summary"))))
                if c.get("model_id") != expect_model:
                    raise AnalyzeError("%s: gate ran under model %r, expected %r"
                                       % (lab, c.get("model_id"), expect_model))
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


def gate_proceed_mapping(eq, eq_d0):
    """The frozen FB-3 mapping (PLAN §4), re-derived from the comparator records.
    Returns (proceed: bool, mode: 'full'|'partial'|None, reason: str)."""
    dec = eq.get("decision")
    if dec == "GATE_PASS":
        return True, "full", "P suite GATE_PASS at draft_depth 2"
    if dec == "GATE_UNSTABLE":
        if eq_d0 is None:
            return False, None, ("P suite GATE_UNSTABLE but no FB-2 draft0 record — "
                                 "driver halted before the fallback suite")
        if eq_d0.get("decision") != "GATE_PASS":
            return False, None, ("FB-2 draft0 suite %s — instrument unstable in both "
                                 "regimes" % eq_d0.get("decision"))
        text_only = True
        for name, g in (eq.get("groups") or {}).items():
            for key in ("diffs_within_A", "diffs_within_B"):
                for d in g.get(key, []):
                    if d.get("field") != "text_sha256":
                        text_only = False
        if not text_only:
            return False, None, ("FB-2 GATE_PASS but P-suite within-arm diffs include "
                                 "non-text fields (tokens/prompt_tokens)")
        return True, "partial", ("P suite GATE_UNSTABLE (text_sha256-only within-arm "
                                 "diffs); FB-2 draft0 suite GATE_PASS — equivalence "
                                 "claim in the deterministic regime (GATE_PARTIAL)")
    return False, None, "P suite %s — no proceed path" % dec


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


def acceptance_evaluable(ctx):
    """The per-slot acceptance record, validated against PLAN §3. Returns
    (record_or_None, problem_or_None)."""
    rec = ctx.get("acceptance")
    if not isinstance(rec, dict):
        return None, "record absent"
    if rec.get("error"):
        return None, "acceptance.py error: %s" % rec["error"]
    if rec.get("proposed_source") != "measured":
        return None, "proposed_source=%r (measured required)" % rec.get("proposed_source")
    acc, prop = rec.get("accepted"), rec.get("proposed")
    if not isinstance(acc, int) or not isinstance(prop, int) or prop <= 0:
        return None, "accepted=%r proposed=%r" % (acc, prop)
    return rec, None


def decide(evidence):
    root = evidence
    runs_dir = os.path.join(root, "runs")
    ctxs = load_contexts(runs_dir)
    out = {"per_pair": [], "falsifiers": {}, "verdict": None,
           "counts": {}, "decision_detail": None, "gate": {},
           "acceptance": {},
           "g1b_descriptive": {"error": "not evaluated — window aborted before timing"}}

    # ---- equivalence gate (precondition) + frozen FB-3 mapping ---------------
    eq_path = os.path.join(root, "equivalence_gate.json")
    if not os.path.exists(eq_path):
        raise AnalyzeError("equivalence_gate.json missing — window not gated")
    eq = json.load(open(eq_path))
    recheck = recheck_gate(ctxs, GATE_GROUPS, MODEL_PROD_DECK)
    eq_d0 = None
    d0_path = os.path.join(root, "equivalence_gate_draft0.json")
    if os.path.exists(d0_path):
        eq_d0 = json.load(open(d0_path))
    proceed, mode, reason = gate_proceed_mapping(eq, eq_d0)
    out["gate"] = {"decision": eq.get("decision"), "recheck": recheck,
                   "fb2_decision": (eq_d0 or {}).get("decision"),
                   "proceed": proceed, "mode": mode, "mapping_reason": reason}
    if not proceed:
        out["verdict"] = ("INCONCLUSIVE-GATE",
                          "equivalence gate decision=%s; mapping: %s" % (eq.get("decision"), reason))
        return out
    if mode == "full":
        bad = [k for k, v in recheck.items() if not v.get("pass")]
        if bad:
            out["verdict"] = ("INCONCLUSIVE-GATE",
                              "equivalence_gate.json says GATE_PASS but the summaries "
                              "do not re-check: %s" % {k: recheck[k] for k in bad})
            return out
    else:  # partial — the P-suite is EXPECTED to be within-arm unstable; the
           # records must be CONSISTENT (re-derived booleans == comparator
           # booleans) and the FB-2 suite must re-check fully identical.
        inconsistent = []
        for name, g in (eq.get("groups") or {}).items():
            r = recheck.get(name, {})
            if (r.get("a_within") != g.get("within_arm_A_match") or
                    r.get("b_within") != g.get("within_arm_B_match") or
                    r.get("cross") != g.get("cross_arm_match")):
                inconsistent.append(name)
        d0_recheck = recheck_gate(ctxs, GATE_GROUPS_D0, MODEL_D0_DECK)
        bad_d0 = [k for k, v in d0_recheck.items() if not v.get("pass")]
        out["gate"]["fb2_recheck"] = d0_recheck
        if inconsistent or bad_d0:
            out["verdict"] = ("INCONCLUSIVE-GATE",
                              "GATE_PARTIAL path but records do not re-check: "
                              "P_inconsistent=%s FB2=%s"
                              % (inconsistent,
                                 {k: d0_recheck[k] for k in bad_d0}))
            return out

    # ---- CARD_FAULT over ALL runs ------------------------------------------
    faults = sorted(lab for lab, c in ctxs.items() if c.get("page_fault_delta", 0) > 0)
    out["falsifiers"]["card_fault_runs"] = faults

    # ---- G1b descriptive no-regression signal (NOT blocking; PLAN §3) -------
    g1b = {"scope": "n=2/arm at ~102-tok context under draft_depth 2; descriptive "
                    "only, not a blocking gate (no noise-floor estimate for "
                    "this instrument)"}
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
    ratios = []       # (cycle, rT, rS, acceptance, status, text-forensics)
    a_dsum_by_cyc = {}
    text_diff_pairs = []
    acc_recs = {"A": {}, "B": {}}
    acc_problems = []
    for cyc in list(CYCLES_MEASURED):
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
               "text_sha_diff": None,
               "A_acc": None, "B_acc": None,
               "A_acc_rate": None, "B_acc_rate": None}
        if sa:
            a_dsum_by_cyc[cyc] = sa[0]
        for arm, c in (("A", ca), ("B", cb)):
            if c is None:
                acc_problems.append("%s: slot absent" % arm)
                continue
            if c.get("model_id") != MODEL_PROD_DECK:
                raise AnalyzeError("%s: measured slot ran under model %r, expected "
                                   "%r (production deck required)"
                                   % (c["label"], c.get("model_id"), MODEL_PROD_DECK))
            rec, problem = acceptance_evaluable(c)
            if problem:
                acc_problems.append("%s: %s" % (c["label"], problem))
            else:
                acc_recs[arm][c["label"]] = rec
                row["%s_acc" % arm] = [rec["accepted"], rec["proposed"]]
                row["%s_acc_rate" % arm] = round(rec["accepted"] / float(rec["proposed"]), 6)
        if sa and sb:
            row["rT"] = sb[0] / sa[0]
            row["rS"] = sb[1] / sa[1]
            row["status"] = "ok"
            # 33k text forensics (PLAN §4): recorded, NOT a falsifier
            row["text_sha_diff"] = sa[2] != sb[2]
            if row["text_sha_diff"]:
                text_diff_pairs.append(cyc)
        ratios.append(row)
    measured = [r for r in ratios if r["cycle"] in CYCLES_MEASURED]
    complete = [r for r in ratios if r["status"].startswith("ok")]
    out["per_pair"] = ratios
    out["falsifiers"]["x33k_text_diff_pairs"] = text_diff_pairs
    out["falsifiers"]["x33k_text_diff_note"] = (
        "33k T=0 is nondeterministic across restarts (W5-A/W6-B evidence); A/B "
        "text differences here are service noise, not patch signal — forensics "
        "only")
    out["counts"] = {"measured_complete": sum(1 for r in measured if r["status"].startswith("ok"))}

    # ---- acceptance aggregation (PLAN §3, measured counters only) ------------
    acc_block = {"tolerance": ACC_TOLERANCE, "problems": acc_problems,
                 "evaluable": not acc_problems}
    for arm in ("A", "B"):
        recs = acc_recs[arm]
        if recs and not acc_problems:
            sa_ = sum(r["accepted"] for r in recs.values())
            sp = sum(r["proposed"] for r in recs.values())
            acc_block["acc_agg_%s" % arm] = round(sa_ / float(sp), 6) if sp else None
            acc_block["accepted_%s" % arm] = sa_
            acc_block["proposed_%s" % arm] = sp
    if acc_block["evaluable"] and "acc_agg_A" in acc_block and "acc_agg_B" in acc_block:
        acc_block["ACC_OK"] = bool(acc_block["acc_agg_B"] >=
                                   acc_block["acc_agg_A"] - ACC_TOLERANCE)
    else:
        acc_block["ACC_OK"] = None
    out["acceptance"] = acc_block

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
    caveat = " [GATE_PARTIAL: %s]" % out["gate"]["mapping_reason"] if mode == "partial" else ""
    if n < 16:
        verdict = "INCONCLUSIVE"
        detail = ("UNDERPOWERED (n=%d<16) " % n + detail +
                  "; fewer than 16 complete pairs — no decision (fail closed)")
    else:
        p16 = binom_tail_ge(16, FAVOR_16)
        detail += " (P(X>=%d|Bin(16,1/2))=%.4f)" % (FAVOR_16, p16)
        if med > PASS_RATIO:
            verdict = "FAIL"
            detail += (" — median(rT)=%.4f > %.3f (improvement < 0.5%% or "
                       "regression)" % (med, PASS_RATIO))
        elif fav >= FAVOR_16 and acc_block.get("ACC_OK") is True:
            verdict = "PASS"
            detail += (" — bar met: median<=%.3f and %d/16 favour B and ACC_OK "
                       "(acc_agg B %.4f >= A %.4f - %.2f)"
                       % (PASS_RATIO, fav, acc_block["acc_agg_B"],
                          acc_block["acc_agg_A"], ACC_TOLERANCE))
        else:
            unmet = []
            if fav < FAVOR_16:
                unmet.append("count(rT<1)=%d < %d" % (fav, FAVOR_16))
            if acc_block.get("ACC_OK") is False:
                unmet.append("ACC regression (acc_agg B %.4f < A %.4f - %.2f)"
                             % (acc_block.get("acc_agg_B") or float("nan"),
                                acc_block.get("acc_agg_A") or float("nan"),
                                ACC_TOLERANCE))
            if acc_block.get("ACC_OK") is None:
                unmet.append("acceptance not evaluable (%s)"
                             % "; ".join(acc_problems[:3]))
            verdict = "REPORT_ONLY"
            detail += (" — median clears the bar but unmet: %s -> REPORT-ONLY per "
                       "W9-A PLAN §3 (no PASS/FAIL verdict, no extension "
                       "pre-registered; decision deferred to controller)"
                       % "; ".join(unmet))
    out["decision_detail"] = detail
    out["summary_stats"] = {"median_rT": med, "favor_B": fav, "n_pairs": n,
                            "gate_mode": mode}
    out["verdict"] = (verdict, detail + caveat)
    return out


def print_report(out):
    print("== W9-A combined-candidate window under the PRODUCTION deck 2026-12-15 "
          "— analyzer output (pre-registered rule) ==")
    g = out["gate"]
    print("equivalence gate: %s  recheck=%s  proceed=%s mode=%s" % (
        g["decision"],
        {k: v.get("pass", v.get("error")) for k, v in g["recheck"].items()},
        g["proceed"], g["mode"]))
    if g.get("fb2_decision") is not None:
        print("FB-2 draft0 suite: %s  recheck=%s" % (
            g["fb2_decision"],
            {k: v.get("pass", v.get("error"))
             for k, v in (g.get("fb2_recheck") or {}).items()}))
    print("mapping: %s" % g["mapping_reason"])
    g1b = out["g1b_descriptive"]
    if "ratio_B_over_A" in g1b:
        print("G1b descriptive (NOT blocking): median decode_s A=%.3f B=%.3f ratio=%.4f  [%s]"
              % (g1b["median_decode_s_A"], g1b["median_decode_s_B"],
                 g1b["ratio_B_over_A"], g1b["scope"]))
    else:
        print("G1b descriptive: unavailable (%s)" % g1b.get("error"))
    acc = out["acceptance"]
    if acc.get("acc_agg_A") is not None:
        print("acceptance (measured schema-1 counters, draft_depth 2): acc_agg A=%.4f "
              "(%d/%d)  B=%.4f (%d/%d)  ACC_OK=%s (tolerance %.2f)" % (
                  acc["acc_agg_A"], acc["accepted_A"], acc["proposed_A"],
                  acc["acc_agg_B"], acc["accepted_B"], acc["proposed_B"],
                  acc["ACC_OK"], acc["tolerance"]))
    else:
        print("acceptance: NOT EVALUABLE — problems: %s" % acc.get("problems"))
    print()
    print("pairs table (decision metric rT = decode_time_sum(B)/decode_time_sum(A);")
    print("secondary rS = agg_tok_s(B)/agg_tok_s(A); acc = accepted/proposed per slot;")
    print("text_sha_diff = 33k forensics, NOT a gate):")
    print("  cyc  phase       A_dsum_s  B_dsum_s    rT      A_agg   B_agg     rS    status  "
          "text_diff  A_acc        B_acc")
    for r in out["per_pair"]:
        def f(v, fmt="%.2f"):
            return (fmt % v) if isinstance(v, (int, float)) else "  --  "

        def facc(r_, arm):
            v = r_["%s_acc" % arm]
            return ("%d/%d" % (v[0], v[1])) if v else "  --  "
        print("  %3d  %-11s %8s %9s %7s %7s %7s %7s  %-9s %-9s  %-12s %-12s" % (
            r["cycle"], r["phase"], f(r["A_dsum"]), f(r["B_dsum"]),
            f(r["rT"], "%.4f"), f(r["A_agg"]), f(r["B_agg"]),
            f(r["rS"], "%.4f"), r["status"], r["text_sha_diff"],
            facc(r, "A"), facc(r, "B")))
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
    print("[bar: PASS iff median(rT)<=0.995 & count(rT<1)>=12/16 & ACC_OK "
          "(acc_agg B >= A - 0.02);")
    print("      median pass but any clause unmet -> REPORT-ONLY (PLAN §3); "
          "median>0.995 -> FAIL;")
    print("      gate proceeds per frozen FB-3 mapping (mode %s); 33k text "
          "equality is NOT a gate]" % out["gate"]["mode"])


def main():
    if len(sys.argv) != 2 or not os.path.isdir(sys.argv[1]):
        print("usage: analyze_w9a.py <evidence_root>", file=sys.stderr)
        return 2
    out = decide(sys.argv[1])
    print_report(out)
    with open(os.path.join(sys.argv[1], "ANALYZER-OUTPUT.json"), "w") as fh:
        json.dump(out, fh, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())