#!/usr/bin/env python3
"""analyze_w17a.py — decision engine for the W17-A deck-swap A/B window (2026-12-16).
Pre-registered in PLAN.md (w17a-draft-ab, frozen 2026-12-16T17:27:18Z); this
analyzer is FROZEN for the window and its output is the decision — pasted
verbatim into REPORT.md. Never a mean of means (lean-kernel AGENTS trap 20).

Derived from W9-A's analyze_w9a.py (sha 7e137ec0...) with exactly the changes
W17-A PLAN §3/§5 pre-registers:
  1. NO equivalence gate: both arms run the SAME program bytes (534f6e73...),
     sha-verified on disk at every slot; there is no build equivalence to gate
     (PLAN §5). The W9-A gate/FB-2/FB-3 machinery is removed, not weakened.
  2. Symmetric decision rule (PLAN §3):
       PASS_DRAFT0  iff median(rT) <= 0.995 AND count(rT<1) >= 12/16
       PASS_DRAFT2  iff median(rT) >= 1.005 AND count(rT>1) >= 12/16
       INCONCLUSIVE-BAND otherwise (unmet clause named)
     with rT_i = decode_time_sum(B_i)/decode_time_sum(A_i), B = draft0 deck,
     A = draft2 deck (production).
  3. Deck-identity clause (fail closed, PLAN §3): every measured B slot must
     show the drafter did not run (depth 0, acceptance null, measured proposed
     delta 0 or absent, generated == 1024); any violation => INCONCLUSIVE-DECK.
  4. Arm-C confirmation block: rows=1 33K draft2 acceptance -> CONFIRMED_ROWS1_
     ALIVE / REFUTED_ROWS1_AT_33K / NOT_EVALUABLE (report-only, no bar).
  5. c4_steady descriptive block: median/min/max per arm, spread clause
     (W4-A: spread > 5% of median -> UNDERPOWERED flag), directional statement,
     drift-control pass. Secondary, no PASS/FAIL bar.
  6. Arm-A acceptance sanity flag (report-only): A slots expected accepted == 0
     (W9-A: 0/2032 at rows=4); any accepted > 0 => A_NONZERO_ACCEPTANCE flag,
     a contradiction of W16-C §4 at rows=4, reported prominently (does not void
     the speed verdict — the window measures cost).
Falsifiers (window-voiding), unchanged in family from W9-A:
    CARD_FAULT     any run with gpu page_fault_delta > 0
    DRIFT          |median(A dsum, cycles 14..17)/median(A dsum, 2..5) - 1| > 0.05
    UNDERPOWERED   < 16 complete measured pairs
NOT falsifiers (PLAN §5): 33k cross-arm text-sha differences — reported as
service-noise forensics.

Usage: analyze_w17a.py <evidence_root>
  evidence_root: dir containing runs/*.context.json (+ runs/c4_*.jsonl etc.)
"""
import json
import os
import sys
from math import comb

CYCLES_MEASURED = list(range(2, 18))
PASS_RATIO = 0.995          # PLAN §3: dead-band (0.995, 1.005), symmetric
PASS_RATIO_HI = 1.005
FAVOR_16 = 12
DRIFT_WINDOW = 0.05
DRIFT_EARLY = (2, 3, 4, 5)
DRIFT_LATE = (14, 15, 16, 17)
MIN_PAIRS = 16
MODEL = "inkling-4x192k-agent"
C4_EXPECTED_PASSES = 5
C4_SPREAD_FLAG = 5.0        # % of median (W4-A clause)
C4_REFERENCE_D2 = 218.8     # W4-A draft2 baseline (context, not a bar)
C4_REFERENCE_D0 = 226.1     # W4-A draft0 median (context, not a bar)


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
        for key in ("arm", "label", "rc", "phase"):
            if key not in ctx:
                raise AnalyzeError("%s: missing field %r" % (fn, key))
        if ctx["label"] in ctxs:
            raise AnalyzeError("duplicate label %s" % ctx["label"])
        ctxs[ctx["label"]] = ctx
    return ctxs


def pair_stats(ctx):
    """(decode_time_sum, agg_tok_s, ttft median, row text-shas) or None."""
    if ctx.get("rc") != 0 or not ctx.get("summary"):
        return None
    s = ctx["summary"]
    d = s.get("decode_time_sum")
    a = s.get("aggregate_tok_s")
    if not isinstance(d, (int, float)) or d <= 0:
        raise AnalyzeError("%s: bad decode_time_sum %r" % (ctx["label"], d))
    if not isinstance(a, (int, float)) or a <= 0:
        raise AnalyzeError("%s: bad aggregate_tok_s %r" % (ctx["label"], a))
    toks = [r["tokens"] for r in s["rows"]]
    if any(t != 256 for t in toks):
        raise AnalyzeError("%s: token-count gate violated %r" % (ctx["label"], toks))
    ttfts = [r["ttft"] for r in s["rows"] if isinstance(r.get("ttft"), (int, float))]
    ttft_med = median(ttfts) if ttfts else None
    shas = [r["text_sha256"] for r in s["rows"]]
    return float(d), float(a), ttft_med, shas


def a_slot_acceptance(ctx):
    """Arm-A acceptance record validated against PLAN §3 (measured counters).
    Returns (record_or_None, problem_or_None)."""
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


def b_slot_undrafted(ctx):
    """Deck-identity clause (PLAN §3): the drafter did not run in this B slot.
    Returns (ok: bool, reason: str)."""
    rec = ctx.get("acceptance")
    if not isinstance(rec, dict):
        return False, "acceptance record absent"
    if rec.get("error"):
        return False, "acceptance.py error: %s" % rec["error"]
    if rec.get("depth") != 0:
        return False, "depth=%r (expected 0)" % rec.get("depth")
    if rec.get("acceptance") is not None:
        return False, "acceptance=%r (expected null: no drafter at depth 0)" % rec.get("acceptance")
    gen = rec.get("generated")
    if gen != 1024:
        return False, "generated=%r (expected 1024 = 4 sessions x 256 tokens)" % gen
    prop = rec.get("proposed")
    if prop not in (None, 0):
        return False, "measured proposed delta=%r (expected 0 or absent: drafter must not run)" % prop
    return True, "ok"


def arm_c_outcome(ctx):
    """PLAN §3 arm-C confirmation: rows=1, 33K prompt, draft2."""
    rec = ctx.get("acceptance")
    out = {"label": ctx.get("label"), "scope": "rows=1, first pinned 33K prompt, "
           "draft_depth 2, 256 tokens, T=0 seed 7"}
    if not isinstance(rec, dict) or rec.get("error"):
        out["outcome"] = "NOT_EVALUABLE"
        out["reason"] = (rec or {}).get("error", "record absent") if isinstance(rec, dict) else "record absent"
        return out
    acc = rec.get("accepted")
    prop = rec.get("proposed_measured")
    if prop is None:
        prop = rec.get("proposed")
    out["accepted"] = acc
    out["proposed_measured"] = rec.get("proposed_measured")
    out["proposed"] = prop
    out["generated"] = rec.get("generated")
    out["steps"] = rec.get("steps")
    out["tokens_per_step"] = rec.get("tokens_per_step")
    out["notes"] = rec.get("notes")
    if isinstance(acc, int) and isinstance(prop, int) and prop > 0 and acc > 0:
        out["outcome"] = "CONFIRMED_ROWS1_ALIVE"
        out["acceptance_rate"] = round(acc / float(prop), 6)
    elif isinstance(acc, int) and isinstance(prop, int) and prop > 0 and acc == 0:
        out["outcome"] = "REFUTED_ROWS1_AT_33K"
        out["acceptance_rate"] = 0.0
    else:
        out["outcome"] = "NOT_EVALUABLE"
        out["reason"] = "accepted=%r proposed=%r" % (acc, prop)
    return out


def c4_block(ctxs):
    """c4_steady descriptive block (PLAN §4): passes per arm from contexts."""
    out = {"reference_w4a": {"d2": C4_REFERENCE_D2, "d0": C4_REFERENCE_D0,
                             "note": "W4-A context (2026-12-15, program 113c95b7), "
                                     "not a bar; today's program is 534f6e73"}}
    rates = {}
    for arm in ("B", "A"):   # B = draft0, A = draft2
        prefix = "c4_d0_p" if arm == "B" else "c4_d2_p"
        vals, fails = [], 0
        for k in range(1, C4_EXPECTED_PASSES + 1):
            c = ctxs.get("%s%d" % (prefix, k))
            if c is None:
                fails += 1
                continue
            if c.get("rc") != 0 or not c.get("pass_line"):
                fails += 1
                continue
            v = c["pass_line"].get("agg_tps")
            if isinstance(v, (int, float)) and v > 0:
                vals.append(float(v))
            else:
                fails += 1
        rates[arm] = vals
        d = {"passes_ok": len(vals), "passes_failed": fails, "values": vals}
        if vals:
            med = median(vals)
            d["median"] = med
            d["min"] = min(vals)
            d["max"] = max(vals)
            d["spread_pct_of_median"] = round((max(vals) - min(vals)) / med * 100.0, 2)
        out["draft0" if arm == "B" else "draft2"] = d
    drift = ctxs.get("c4_d2_drift")
    if drift and drift.get("rc") == 0 and drift.get("pass_line"):
        v = drift["pass_line"].get("agg_tps")
        out["drift_control_d2"] = {"agg_tps": v,
                                   "delta_pct_vs_d2_median": (
                                       round((v / out["draft2"]["median"] - 1.0) * 100.0, 2)
                                       if isinstance(v, (int, float)) and "median" in out["draft2"] else None)}
    # directional statement + spread flag
    flags = []
    if len(rates["B"]) < C4_EXPECTED_PASSES or len(rates["A"]) < C4_EXPECTED_PASSES:
        flags.append("fewer than %d complete passes per arm" % C4_EXPECTED_PASSES)
    if "median" in out.get("draft0", {}) and out["draft0"]["spread_pct_of_median"] > C4_SPREAD_FLAG:
        flags.append("draft0 spread %.2f%% > %.1f%% of median" % (out["draft0"]["spread_pct_of_median"], C4_SPREAD_FLAG))
    if "median" in out.get("draft2", {}) and out["draft2"]["spread_pct_of_median"] > C4_SPREAD_FLAG:
        flags.append("draft2 spread %.2f%% > %.1f%% of median" % (out["draft2"]["spread_pct_of_median"], C4_SPREAD_FLAG))
    if rates["B"] and rates["A"]:
        ratio = median(rates["B"]) / median(rates["A"])
        out["median_ratio_d0_over_d2"] = round(ratio, 4)
        out["direction"] = ("draft0 >= draft2 (W4-A direction)" if ratio >= 1.0
                            else "draft2 >= draft0 (W4-A direction REVERSED)")
    else:
        out["median_ratio_d0_over_d2"] = None
        out["direction"] = "not evaluable"
    out["underpowered"] = bool(flags)
    out["flags"] = flags
    return out


def decide(evidence):
    root = evidence
    runs_dir = os.path.join(root, "runs")
    ctxs = load_contexts(runs_dir)
    out = {"per_pair": [], "falsifiers": {}, "verdict": None, "counts": {},
           "acceptance": {}, "arm_c": None, "c4": None}

    # ---- CARD_FAULT over ALL runs (timing, arm C, c4) ------------------------
    faults = sorted(lab for lab, c in ctxs.items() if c.get("page_fault_delta", 0) > 0)
    out["falsifiers"]["card_fault_runs"] = faults

    # ---- arm C (confirmation record; runs before timing) ----------------------
    armc = ctxs.get("armc_d2")
    if armc is None:
        out["arm_c"] = {"outcome": "NOT_EVALUABLE", "reason": "armc_d2 context absent"}
    else:
        out["arm_c"] = arm_c_outcome(armc)

    # ---- c4_steady (descriptive) ------------------------------------------------
    out["c4"] = c4_block(ctxs)

    # ---- measured pairs ----------------------------------------------------------
    ratios = []
    a_dsum_by_cyc = {}
    text_diff_pairs = []
    a_acc_slots = []          # (label, accepted, proposed) for evaluable A slots
    a_acc_problems = []
    b_identity = []           # (label, ok, reason)
    for cyc in CYCLES_MEASURED:
        la = "c%02d_a" % cyc
        lb = "c%02d_b" % cyc
        ca, cb = ctxs.get(la), ctxs.get(lb)
        sa = pair_stats(ca) if ca else None
        sb = pair_stats(cb) if cb else None
        row = {"cycle": cyc, "A_dsum": sa[0] if sa else None, "B_dsum": sb[0] if sb else None,
               "A_agg": sa[1] if sa else None, "B_agg": sb[1] if sb else None,
               "A_ttft": sa[2] if sa else None, "B_ttft": sb[2] if sb else None,
               "rT": None, "rS": None, "rTTFT": None, "status": "incomplete",
               "text_sha_diff": None, "A_acc": None, "B_acc": None}
        if sa:
            a_dsum_by_cyc[cyc] = sa[0]
        for arm, c in (("A", ca), ("B", cb)):
            if c is None:
                continue
            if c.get("model_id") != MODEL:
                raise AnalyzeError("%s: measured slot ran under model %r, expected %r"
                                   % (c["label"], c.get("model_id"), MODEL))
            if arm == "A":
                rec, problem = a_slot_acceptance(c)
                if problem:
                    a_acc_problems.append("%s: %s" % (c["label"], problem))
                else:
                    a_acc_slots.append((c["label"], rec["accepted"], rec["proposed"]))
                    row["A_acc"] = [rec["accepted"], rec["proposed"]]
            else:
                ok, reason = b_slot_undrafted(c)
                b_identity.append((c["label"], ok, reason))
                rec = c.get("acceptance") or {}
                row["B_acc"] = [rec.get("accepted"), rec.get("generated")]
        if sa and sb:
            row["rT"] = sb[0] / sa[0]
            row["rS"] = sb[1] / sa[1]
            if sa[2] and sb[2]:
                row["rTTFT"] = sb[2] / sa[2]
            row["status"] = "ok"
            # 33k text forensics (PLAN §5): recorded, NOT a falsifier
            row["text_sha_diff"] = sa[3] != sb[3]
            if row["text_sha_diff"]:
                text_diff_pairs.append(cyc)
        ratios.append(row)
    complete = [r for r in ratios if r["status"] == "ok"]
    out["per_pair"] = ratios
    out["falsifiers"]["x33k_text_diff_pairs"] = text_diff_pairs
    out["falsifiers"]["x33k_text_diff_note"] = (
        "33k T=0 is nondeterministic across restarts (W5-A/W6-B evidence); A/B "
        "text differences here are service noise, not signal — forensics only")
    out["counts"] = {"measured_complete": len(complete)}

    # ---- acceptance aggregation (PLAN §3) --------------------------------------
    acc_block = {"a_slot_problems": a_acc_problems,
                 "a_slots_evaluable": len(a_acc_slots)}
    if a_acc_slots and not a_acc_problems:
        sa_ = sum(x[1] for x in a_acc_slots)
        sp = sum(x[2] for x in a_acc_slots)
        acc_block["accepted_A"] = sa_
        acc_block["proposed_A"] = sp
        acc_block["acc_agg_A"] = round(sa_ / float(sp), 6) if sp else None
        nonzero = [x for x in a_acc_slots if x[1] > 0]
        acc_block["A_NONZERO_ACCEPTANCE"] = bool(nonzero)
        acc_block["a_nonzero_slots"] = nonzero
    b_ok = all(ok for _, ok, _ in b_identity)
    acc_block["b_identity_ok"] = b_ok
    acc_block["b_identity_violations"] = [(l, r) for l, ok, r in b_identity if not ok]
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

    n = len(complete)
    if faults:
        out["verdict"] = ("INCONCLUSIVE-CARD_FAULT",
                          "GPU-1 page-fault delta > 0 in %s" % ", ".join(faults))
        return out
    if not b_identity:
        out["verdict"] = ("INCONCLUSIVE-DECK", "no measured B slots at all")
        return out
    if not b_ok:
        out["verdict"] = ("INCONCLUSIVE-DECK",
                          "deck-identity clause violated (drafter ran, or record "
                          "malformed, in measured B slots): %s"
                          % acc_block["b_identity_violations"][:4])
        return out
    if drift is not None and drift > DRIFT_WINDOW:
        out["verdict"] = ("INCONCLUSIVE-DRIFT",
                          "|median(A dsum late/early) - 1| = %.4f > %.3f" % (drift, DRIFT_WINDOW))
        return out
    if n < MIN_PAIRS:
        detail = "UNDERPOWERED (n=%d<%d)" % (n, MIN_PAIRS)
        if complete:
            rTs = [r["rT"] for r in complete]
            detail += ": median(rT)=%.4f, count(rT<1)=%d — descriptive only, no decision (fail closed)" % (
                median(rTs), sum(1 for x in rTs if x < 1.0))
        out["verdict"] = ("INCONCLUSIVE-UNDERPOWERED", detail)
        return out

    # ---- decision (PLAN §3, symmetric) -------------------------------------------
    rTs = [r["rT"] for r in complete]
    med = median(rTs)
    fav0 = sum(1 for x in rTs if x < 1.0)
    fav2 = sum(1 for x in rTs if x > 1.0)
    detail = ("median(rT)=%.4f, count(rT<1)=%d/%d, count(rT>1)=%d/%d"
              % (med, fav0, n, fav2, n))
    if med <= PASS_RATIO and fav0 >= FAVOR_16:
        verdict = "PASS_DRAFT0"
        detail += (" — bar met: median(rT)<=%.3f and %d/16 pairs favour draft0 "
                   "(P(X>=%d|Bin(16,1/2))=%.4f)" % (PASS_RATIO, fav0, FAVOR_16,
                   binom_tail_ge(16, FAVOR_16)))
    elif med >= PASS_RATIO_HI and fav2 >= FAVOR_16:
        verdict = "PASS_DRAFT2"
        detail += (" — bar met: median(rT)>=%.3f and %d/16 pairs favour draft2 "
                   "(production deck)" % (PASS_RATIO_HI, fav2))
    else:
        verdict = "INCONCLUSIVE-BAND"
        unmet = []
        if PASS_RATIO < med < PASS_RATIO_HI:
            unmet.append("median(rT)=%.4f inside the (%.3f, %.3f) dead-band"
                         % (med, PASS_RATIO, PASS_RATIO_HI))
        if med <= PASS_RATIO and fav0 < FAVOR_16:
            unmet.append("count(rT<1)=%d < %d" % (fav0, FAVOR_16))
        if med >= PASS_RATIO_HI and fav2 < FAVOR_16:
            unmet.append("count(rT>1)=%d < %d" % (fav2, FAVOR_16))
        if med > PASS_RATIO_HI and fav2 < FAVOR_16 and fav0 >= FAVOR_16:
            unmet.append("signs split against the median direction")
        detail += (" — unmet: %s (no verdict upgrade; no extension phase "
                   "pre-registered; deployment decision is the controller's)"
                   % "; ".join(unmet))
    out["decision_detail"] = detail
    out["summary_stats"] = {"median_rT": med, "favor_draft0": fav0,
                            "favor_draft2": fav2, "n_pairs": n}
    out["verdict"] = (verdict, detail)
    return out


def print_report(out):
    print("== W17-A deck-swap A/B window 2026-12-16 — analyzer output "
          "(pre-registered rule; program 534f6e73 constant, deck is the treatment) ==")
    acc = out["acceptance"]
    if "acc_agg_A" in acc:
        print("arm A acceptance (measured schema-1 counters, draft_depth 2, rows=4): "
              "accepted %d / proposed %d over %d evaluable slots (acc_agg %.4f); "
              "A_NONZERO_ACCEPTANCE=%s" % (
                  acc["accepted_A"], acc["proposed_A"], acc["a_slots_evaluable"],
                  acc["acc_agg_A"], acc.get("A_NONZERO_ACCEPTANCE")))
        if acc.get("a_nonzero_slots"):
            print("  !! A slots with accepted > 0 (contradiction of W16-C §4 at "
                  "rows=4 — report first): %s" % acc["a_nonzero_slots"])
    else:
        print("arm A acceptance: NOT EVALUABLE — problems: %s" % acc.get("a_slot_problems"))
    print("arm B deck-identity clause (drafter did not run): ok=%s violations=%s"
          % (acc.get("b_identity_ok"), acc.get("b_identity_violations")))
    ac = out.get("arm_c") or {}
    print("arm C (rows=1, 33K prompt, draft2): outcome=%s accepted=%s proposed=%s "
          "tokens_per_step=%s rate=%s [%s]" % (
              ac.get("outcome"), ac.get("accepted"), ac.get("proposed_measured"),
              ac.get("tokens_per_step"), ac.get("acceptance_rate"), ac.get("reason", "")))
    print()
    print("pairs table (decision metric rT = decode_time_sum(draft0)/decode_time_sum(draft2);")
    print("secondary rS = agg_tok_s ratio; rTTFT = median TTFT ratio; acc = accepted/generated;")
    print("text_sha_diff = 33k forensics, NOT a gate):")
    print("  cyc   A_dsum_s  B_dsum_s    rT      A_agg   B_agg     rS    A_ttft  B_ttft  rTTFT  "
          "status  text_diff  A_acc      B_acc")
    for r in out["per_pair"]:
        def f(v, fmt="%.2f"):
            return (fmt % v) if isinstance(v, (int, float)) else "  --  "

        def facc(r_, arm):
            v = r_["%s_acc" % arm]
            return ("%d/%d" % (v[0], v[1])) if v and v[0] is not None else "  --  "
        print("  %3d %9s %10s %7s %7s %7s %7s %8s %8s %7s  %-9s %-9s  %-10s %-10s" % (
            r["cycle"], f(r["A_dsum"]), f(r["B_dsum"]), f(r["rT"], "%.4f"),
            f(r["A_agg"]), f(r["B_agg"]), f(r["rS"], "%.4f"),
            f(r["A_ttft"]), f(r["B_ttft"]), f(r["rTTFT"], "%.3f"),
            r["status"], r["text_sha_diff"], facc(r, "A"), facc(r, "B")))
    print()
    c4 = out.get("c4") or {}
    for arm in ("draft0", "draft2"):
        d = c4.get(arm, {})
        if "median" in d:
            print("c4_steady %s: median %.1f tok/s (min %.1f, max %.1f, n=%d, spread %.2f%%)"
                  % (arm, d["median"], d["min"], d["max"], d["passes_ok"],
                     d.get("spread_pct_of_median", float("nan"))))
        else:
            print("c4_steady %s: no complete passes (%s)" % (arm, d))
    if c4.get("median_ratio_d0_over_d2") is not None:
        print("c4_steady directional: median(d0)/median(d2) = %.4f — %s; underpowered=%s flags=%s"
              % (c4["median_ratio_d0_over_d2"], c4.get("direction"),
                 c4.get("underpowered"), c4.get("flags")))
    if "drift_control_d2" in c4:
        print("c4 drift control (post-restore draft2): %s" % c4["drift_control_d2"])
    print("c4 W4-A reference (context, not a bar): d2 %.1f, d0 %.1f (2026-12-15, program 113c95b7)"
          % (C4_REFERENCE_D2, C4_REFERENCE_D0))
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
    print("[bar: PASS_DRAFT0 iff median(rT)<=0.995 & count(rT<1)>=12/16; PASS_DRAFT2 iff "
          "median(rT)>=1.005 & count(rT>1)>=12/16; else INCONCLUSIVE-BAND with the unmet "
          "clause named; deck-identity clause on every B slot (fail closed -> "
          "INCONCLUSIVE-DECK); 33k text equality is NOT a gate]")


def main():
    if len(sys.argv) != 2 or not os.path.isdir(sys.argv[1]):
        print("usage: analyze_w17a.py <evidence_root>", file=sys.stderr)
        return 2
    out = decide(sys.argv[1])
    print_report(out)
    with open(os.path.join(sys.argv[1], "ANALYZER-OUTPUT.json"), "w") as fh:
        json.dump(out, fh, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())