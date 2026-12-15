#!/usr/bin/env python3
"""analyze_pooled.py — pooled decision engine for lane W7-A (2026-12-15).

Pre-registered in w7a-gemv-rep/PLAN.md §3 BEFORE the window ran; this
analyzer is FROZEN for the decision and its output is the verdict — pasted
verbatim into REPORT.md. It recomputes every ratio from the RAW committed
records of both windows; nothing is transcribed.

Windows
  W6-A  tools/c2/refbase-20261215/w6a-gemv-window2/evidence/
        window name w6a-gemv-window2-20261215, pairs c02..c17 (16), verdict
        PASS on its own 16-pair rule (median 0.9858, 12/16 favour B).
  W7-A  tools/c2/refbase-20261215/w7a-gemv-rep/evidence/
        window name w7a-gemv-rep-20261215, pairs c02..c17 (16, fresh).

Metric (identical in both windows, W6-A PLAN §3 frozen definitions)
  per pair i:  rT_i = decode_time_sum(B_i) / decode_time_sum(A_i)  (decision)
               rS_i = agg_tok_s(B_i) / agg_tok_s(A_i)              (reported)
  "pair favours B"  <=>  rT_i < 1.

Decision statistic: the POOLED 32 pairs (W6-A c02..c17 + W7-A c02..c17).
  PASS_CONFIRMED iff pooled median(rT) <= 0.995 AND pooled count(rT<1) >= 24.
  Else FAIL, naming the unmet clause(s).

Bar provenance (W7-A PLAN §3): the 24/32 bar is the pooled rule FROZEN in
W6-A PLAN §3 before any pair data existed ("decide on the pooled 32: PASS
iff median(rT) <= 0.995 AND count(rT<1) >= 24/32 (the same 3/4 proportion)").
The W7-A dispatch's example bar (22/32) is LOWER and was written after
W6-A's 12/16 was known; adopting it would be post-hoc rule-weakening, so it
is reported as CONTEXT ONLY (the verdict it would have given) and never
decides.

Fail-closed rules (AnalyzeError — the records do not describe the windows):
  - window_meta missing / wrong window name / arm, deck, prompt or model pins
    differing between the two windows (the pooled statistic is only defined
    for identical arms+workload).
  - W6-A evidence not GATE_PASS, gate groups not re-checking from embedded
    summaries, any card fault, verdict not PASS, or the recomputed W6-A
    subset stats disagreeing with W6-A's committed ANALYZER-OUTPUT.json.
  - any timing record with rc!=0, missing summary, wrong arm pin, tokens!=256,
    cached_tokens!=0, prompt_tokens!=33390.
Window-level outcomes (not errors):
  INCONCLUSIVE-GATE / INCONCLUSIVE-CARD_FAULT / INCONCLUSIVE-DRIFT /
  UNDERPOWERED-NO-DECISION (W7-A < 16 complete pairs: no pooled decision).
Falsifiers applied to W7-A (its own window, same formulas as W6-A):
  CARD_FAULT  any W7-A run with page_fault_delta > 0.
  DRIFT       |median(A dsum c14..17)/median(A dsum c02..05) - 1| > 0.05.
NOT falsifiers (W6-A PLAN §1.5): 33k cross-arm text-sha differences — the
service is nondeterministic at 33k T=0 across restarts; forensics only.

Usage:
  analyze_pooled.py <w7a_evidence_root> <w6a_evidence_root>
  analyze_pooled.py --check-w6a <w6a_evidence_root>   # validation-only dry run
  analyze_pooled.py --selftest
"""
import json
import os
import sys
from math import comb

CYCLES_MEASURED = list(range(2, 18))
PASS_RATIO = 0.995
FAVOR_POOLED = 24            # W6-A PLAN §3 frozen pooled bar — THE BAR
FAVOR_CONTEXT = 22           # dispatch example — context only, never decides
DRIFT_WINDOW = 0.05
DRIFT_EARLY = (2, 3, 4, 5)
DRIFT_LATE = (14, 15, 16, 17)
N_PAIRS_PER_WINDOW = 16

ARM_A = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
ARM_B = "3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618"
PREPARE = "3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54"
DECK_D0 = "50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516"
DECK_PROD = "ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed"
DROPIN_PROD = "7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302"
PROMPTS_33K = "9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c"
PROMPTS_SHORT4 = "c61154254e9981ebb6c1e85e32691425f63cf9c65b8fb05d5933cedce69d12b5"
PROMPTS_SHORT2 = "bd5117b9331e5a63c54d6f760497c85e0cb9ed3cc1242018ba5f3821058e733e"
PROMPTS_T1 = "bba693e07006e3a9f75731f9237f33e057e3a4fed953ba6a3932a61df2c59b28"
MODEL_WINDOW = "inkling-fp8-4x192k"
MODEL_PROD = "inkling-4x192k-agent"
DEVICE = "amdgpu://GPU-df296ae94fa9916a"
GPU_BDF = "0000:64:00.0"
PROMPT_TOKENS_TIMING = 33390

GATE_GROUPS = {
    "G1a": (["g1a_a1", "g1a_a2"], ["g1a_b1", "g1a_b2"]),
    "G1b": (["g1b_a1", "g1b_a2"], ["g1b_b1", "g1b_b2"]),
    "G2a": (["g2a_a1", "g2a_a2"], ["g2a_b1", "g2a_b2"]),
    "G2b": (["g2b_a_r1", "g2b_a_r2"], ["g2b_b_r1", "g2b_b_r2"]),
}
GATE_FIELDS = ("text_sha256", "tokens", "prompt_tokens")


class AnalyzeError(Exception):
    """Fail-closed: the records do not describe the pre-registered windows."""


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


def gate_sig(ctx):
    rows = ctx["summary"]["rows"]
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
                         "pass": bool(a_within and b_within and cross),
                         "session0_text_sha": rec[a_labs[0]][0]["text_sha256"]}
        except Exception as e:
            out[name] = {"error": "%s: %s" % (type(e).__name__, e), "pass": False}
    return out


def validate_meta(root, window_name):
    fn = os.path.join(root, "window_meta.json")
    if not os.path.exists(fn):
        raise AnalyzeError("%s: window_meta.json missing" % root)
    m = json.load(open(fn))
    if m.get("window") != window_name:
        raise AnalyzeError("%s: window_meta window=%r != %r"
                           % (root, m.get("window"), window_name))
    arms = m.get("arms") or {}
    if arms.get("A") != ARM_A or arms.get("B") != ARM_B:
        raise AnalyzeError("%s: window_meta arms %r != pinned A/B" % (root, arms))
    if m.get("deck") != DECK_D0:
        raise AnalyzeError("%s: window_meta deck %r != draft0 deck pin" % (root, m.get("deck")))
    pins = m.get("pins") or {}
    ps = pins.get("program_sha") or {}
    if ps.get("A") != ARM_A or ps.get("B") != ARM_B or ps.get("prepare") != PREPARE:
        raise AnalyzeError("%s: window_meta pins.program_sha %r" % (root, ps))
    ds = pins.get("deck_sha") or {}
    if ds.get("draft0") != DECK_D0 or ds.get("prod") != DECK_PROD:
        raise AnalyzeError("%s: window_meta pins.deck_sha %r" % (root, ds))
    dis = pins.get("dropin_sha") or {}
    if dis.get("PROD") != DROPIN_PROD:
        raise AnalyzeError("%s: window_meta pins.dropin_sha.PROD %r" % (root, dis))
    pr = pins.get("prompts_sha") or {}
    if (pr.get("tim33k") != PROMPTS_33K or pr.get("short4") != PROMPTS_SHORT4
            or pr.get("short2") != PROMPTS_SHORT2 or pr.get("t1") != PROMPTS_T1):
        raise AnalyzeError("%s: window_meta pins.prompts_sha %r" % (root, pr))
    if pins.get("model_id_window") != MODEL_WINDOW or pins.get("model_id_prod") != MODEL_PROD:
        raise AnalyzeError("%s: window_meta model ids %r" % (root,
                         (pins.get("model_id_window"), pins.get("model_id_prod"))))
    if pins.get("device") != DEVICE or pins.get("gpu_bdf") != GPU_BDF:
        raise AnalyzeError("%s: window_meta device/bdf %r" % (root,
                         (pins.get("device"), pins.get("gpu_bdf"))))
    return m


def pair_row(cyc, ctxs):
    """Recompute one adjacent pair from raw records. Returns dict with rT/rS
    or status 'incomplete'. Fail-closed on any record inconsistency."""
    row = {"cycle": cyc, "A_dsum": None, "B_dsum": None, "A_agg": None,
           "B_agg": None, "rT": None, "rS": None, "status": "incomplete",
           "text_sha_diff": None}
    for arm, key_d, key_a, key_r in (("a", "A_dsum", "A_agg", "rT"),
                                     ("b", "B_dsum", "B_agg", "rS")):
        ctx = ctxs.get("c%02d_%s" % (cyc, arm))
        if ctx is None:
            continue
        if ctx.get("rc") != 0 or not ctx.get("summary"):
            continue  # incomplete pair, not an error (lenient phase)
        if ctx.get("phase") != "measure":
            raise AnalyzeError("c%02d_%s: phase %r != measure" % (cyc, arm, ctx.get("phase")))
        if ctx.get("model_id") != MODEL_WINDOW:
            raise AnalyzeError("c%02d_%s: model_id %r" % (cyc, arm, ctx.get("model_id")))
        exp = ARM_A if arm == "a" else ARM_B
        if ctx.get("program_sha_pinned") != exp or ctx.get("program_sha_onDisk") != exp:
            raise AnalyzeError("c%02d_%s: program sha pin/disk %r/%r != %s"
                               % (cyc, arm, ctx.get("program_sha_pinned"),
                                  ctx.get("program_sha_onDisk"), exp[:12]))
        s = ctx["summary"]
        d, a = s.get("decode_time_sum"), s.get("aggregate_tok_s")
        if not isinstance(d, (int, float)) or d <= 0:
            raise AnalyzeError("c%02d_%s: bad decode_time_sum %r" % (cyc, arm, d))
        if not isinstance(a, (int, float)) or a <= 0:
            raise AnalyzeError("c%02d_%s: bad aggregate_tok_s %r" % (cyc, arm, a))
        rows = s["rows"]
        if len(rows) != 4:
            raise AnalyzeError("c%02d_%s: %d rows != 4" % (cyc, arm, len(rows)))
        for r in rows:
            if r["tokens"] != 256:
                raise AnalyzeError("c%02d_%s: token-count gate violated %r"
                                   % (cyc, arm, r["tokens"]))
            if r.get("cached_tokens") != 0:
                raise AnalyzeError("c%02d_%s: cached_tokens %r" % (cyc, arm, r.get("cached_tokens")))
            if r.get("prompt_tokens") != PROMPT_TOKENS_TIMING:
                raise AnalyzeError("c%02d_%s: prompt_tokens %r != %d"
                                   % (cyc, arm, r.get("prompt_tokens"), PROMPT_TOKENS_TIMING))
        row[key_d] = float(d)
        row[key_a] = float(a)
        row["_sha_%s" % arm] = [r["text_sha256"] for r in rows]
    if row["A_dsum"] is not None and row["B_dsum"] is not None:
        row["rT"] = row["B_dsum"] / row["A_dsum"]
        row["rS"] = row["B_agg"] / row["A_agg"]
        row["status"] = "ok"
        row["text_sha_diff"] = row.pop("_sha_a") != row.pop("_sha_b")
    else:
        row.pop("_sha_a", None)
        row.pop("_sha_b", None)
    return row


def recompute_window(root, window_name, need_pass_verdict=False):
    """Validate + recompute one window. Returns a dict; raises AnalyzeError
    on any record inconsistency."""
    meta = validate_meta(root, window_name)
    runs_dir = os.path.join(root, "runs")
    if not os.path.isdir(runs_dir):
        raise AnalyzeError("%s: runs/ missing" % root)
    ctxs = load_contexts(runs_dir)
    out = {"root": root, "window": window_name}

    # gate
    eq_path = os.path.join(root, "equivalence_gate.json")
    if not os.path.exists(eq_path):
        raise AnalyzeError("%s: equivalence_gate.json missing" % root)
    eq = json.load(open(eq_path))
    recheck = recheck_gate(ctxs)
    bad = [k for k, v in recheck.items() if not v.get("pass")]
    out["gate"] = {"decision": eq.get("decision"),
                   "recheck": {k: v.get("pass") for k, v in recheck.items()},
                   "recheck_detail": recheck}
    if eq.get("decision") != "GATE_PASS":
        out["gate_ok"] = False
        return out
    if bad:
        out["gate_ok"] = False
        out["gate"]["recheck_fail"] = bad
        return out
    out["gate_ok"] = True

    # card faults over ALL runs of this window
    faults = sorted(lab for lab, c in ctxs.items()
                    if c.get("page_fault_delta", 0) > 0)
    out["card_fault_runs"] = faults

    # measured pairs
    pairs = [pair_row(c, ctxs) for c in CYCLES_MEASURED]
    out["pairs"] = pairs
    complete = [r for r in pairs if r["status"] == "ok"]
    out["complete_pairs"] = len(complete)
    out["underpowered"] = len(complete) < N_PAIRS_PER_WINDOW
    # warm-up present? (c01 both arms) — forensics only
    out["warmup_present"] = all(("c01_%s" % x) in ctxs for x in ("a", "b"))

    # drift (own window, W6-A formula)
    a_by_cyc = {r["cycle"]: r["A_dsum"] for r in pairs if r["A_dsum"] is not None}
    early = [a_by_cyc[c] for c in DRIFT_EARLY if c in a_by_cyc]
    late = [a_by_cyc[c] for c in DRIFT_LATE if c in a_by_cyc]
    out["drift"] = (abs(median(late) / median(early) - 1.0)
                    if len(early) >= 2 and len(late) >= 2 else None)
    out["drift_early_median"] = median(early) if early else None
    out["drift_late_median"] = median(late) if late else None

    # G1b descriptive (NOT blocking; W6-A PLAN §3)
    g1b = {"scope": "n=2/arm at ~102-tok context; descriptive only"}
    try:
        ds = {"A": [float(ctxs[l]["summary"]["rows"][0]["decode_s"])
                    for l in ("g1b_a1", "g1b_a2")],
              "B": [float(ctxs[l]["summary"]["rows"][0]["decode_s"])
                    for l in ("g1b_b1", "g1b_b2")]}
        g1b["median_decode_s_A"] = median(ds["A"])
        g1b["median_decode_s_B"] = median(ds["B"])
        g1b["ratio_B_over_A"] = g1b["median_decode_s_B"] / g1b["median_decode_s_A"]
    except Exception as e:
        g1b["error"] = str(e)
    out["g1b_descriptive"] = g1b

    # subset stats (median/fav over this window's complete pairs)
    rTs = [r["rT"] for r in complete]
    out["subset_stats"] = {"median_rT": median(rTs), "favor_B": sum(1 for r in rTs if r < 1.0),
                           "n_pairs": len(rTs)} if rTs else None

    if need_pass_verdict:
        # W6-A: bind to its committed analyzer output and verdict
        ao_path = os.path.join(root, "ANALYZER-OUTPUT.json")
        if not os.path.exists(ao_path):
            raise AnalyzeError("%s: W6-A ANALYZER-OUTPUT.json missing" % root)
        ao = json.load(open(ao_path))
        verdict = ao.get("verdict")
        if not isinstance(verdict, list) or verdict[0] != "PASS":
            raise AnalyzeError("%s: W6-A committed verdict %r != PASS — the "
                               "pooled framing presumes W6-A passed its rule"
                               % (root, verdict))
        ss = ao.get("summary_stats") or {}
        if out["subset_stats"] is None:
            raise AnalyzeError("%s: W6-A has no complete pairs to recompute" % root)
        mine = out["subset_stats"]
        if (abs(ss.get("median_rT", -1) - mine["median_rT"]) > 1e-9
                or ss.get("favor_B") != mine["favor_B"]
                or ss.get("n_pairs") != mine["n_pairs"]):
            raise AnalyzeError("%s: recomputed W6-A subset %r != committed "
                               "summary_stats %r" % (root, mine, ss))
        cf = (ao.get("falsifiers") or {}).get("card_fault_runs")
        if cf != [] or out["card_fault_runs"]:
            raise AnalyzeError("%s: W6-A card faults %r / recomputed %r"
                               % (root, cf, out["card_fault_runs"]))
    return out


def decide(w7a_root, w6a_root):
    out = {}
    # --- W6-A: committed fact, fail closed on any inconsistency --------------
    w6a = recompute_window(w6a_root, "w6a-gemv-window2-20261215",
                           need_pass_verdict=True)
    out["w6a"] = {k: v for k, v in w6a.items() if k != "gate"}
    out["w6a"]["gate_decision"] = w6a["gate"]["decision"]

    # --- W7-A: the fresh window ----------------------------------------------
    w7a = recompute_window(w7a_root, "w7a-gemv-rep-20261215")
    out["w7a"] = {k: v for k, v in w7a.items() if k != "gate"}
    out["w7a"]["gate_decision"] = w7a["gate"]["decision"]

    # --- cross-window gate text-sha forensics (reported, NOT blocking) -------
    xw = {}
    for name in GATE_GROUPS:
        s6 = (w6a["gate"]["recheck_detail"].get(name) or {}).get("session0_text_sha")
        s7 = (w7a["gate"]["recheck_detail"].get(name) or {}).get("session0_text_sha")
        xw[name] = {"w6a_session0_sha": s6, "w7a_session0_sha": s7,
                    "match": s6 == s7 and s6 is not None}
    out["cross_window_gate_shas"] = xw

    # --- W7-A window-level outcomes ------------------------------------------
    if not w7a["gate_ok"]:
        out["verdict"] = ("INCONCLUSIVE-GATE",
                          "W7-A equivalence gate decision=%s recheck=%s"
                          % (w7a["gate"]["decision"], w7a["gate"]["recheck"]))
        return out
    if w7a["card_fault_runs"]:
        out["verdict"] = ("INCONCLUSIVE-CARD_FAULT",
                          "GPU-1 page-fault delta > 0 in %s"
                          % ", ".join(w7a["card_fault_runs"]))
        return out
    if w7a["underpowered"]:
        out["verdict"] = ("UNDERPOWERED-NO-DECISION",
                          "W7-A complete pairs=%d < 16 — the pooled statistic "
                          "is not defined on the pairs on hand; no decision "
                          "(W7-A subset: %r)" % (w7a["complete_pairs"],
                                                 w7a["subset_stats"]))
        return out
    if w7a["drift"] is not None and w7a["drift"] > DRIFT_WINDOW:
        out["verdict"] = ("INCONCLUSIVE-DRIFT",
                          "|median(A dsum late/early) - 1| = %.4f > %.3f "
                          "(W7-A internal)" % (w7a["drift"], DRIFT_WINDOW))
        return out

    # --- pooled decision ------------------------------------------------------
    pooled = [r["rT"] for r in w6a["pairs"] if r["status"] == "ok"] \
           + [r["rT"] for r in w7a["pairs"] if r["status"] == "ok"]
    assert len(pooled) == 32, len(pooled)
    med = median(pooled)
    fav = sum(1 for r in pooled if r < 1.0)
    p24 = binom_tail_ge(32, FAVOR_POOLED)
    p22 = binom_tail_ge(32, FAVOR_CONTEXT)
    out["pooled"] = {
        "n_pairs": len(pooled), "median_rT": med, "favor_B": fav,
        "min_rT": min(pooled), "max_rT": max(pooled),
        "p_ge_24": p24, "p_ge_22_context": p22,
        "bar": "PASS_CONFIRMED iff median(rT)<=0.995 AND count(rT<1)>=24/32 "
               "(W6-A PLAN §3 frozen pooled bar)",
        "context_bar_22": "dispatch example 22/32 — context only: under it the "
                          "verdict would be %s" % (
                              "PASS_CONFIRMED" if (med <= PASS_RATIO and fav >= FAVOR_CONTEXT)
                              else "FAIL"),
        "w6a_favor": w6a["subset_stats"]["favor_B"],
        "w7a_favor": w7a["subset_stats"]["favor_B"],
    }
    unmet = []
    if med > PASS_RATIO:
        unmet.append("median(rT)=%.4f > %.3f" % (med, PASS_RATIO))
    if fav < FAVOR_POOLED:
        unmet.append("count(rT<1)=%d < %d/32" % (fav, FAVOR_POOLED))
    if not unmet:
        out["verdict"] = ("PASS_CONFIRMED",
                          "pooled median(rT)=%.4f, count(rT<1)=%d/32 "
                          "(W6-A %d/16 + W7-A %d/16; P(X>=%d|Bin(32,1/2))=%.4f) "
                          "— bar met: median<=0.995 and >=24/32 favour B"
                          % (med, fav, w6a["subset_stats"]["favor_B"],
                             w7a["subset_stats"]["favor_B"], FAVOR_POOLED, p24))
    else:
        out["verdict"] = ("FAIL",
                          "pooled median(rT)=%.4f, count(rT<1)=%d/32 "
                          "(W6-A %d/16 + W7-A %d/16) — bar failed: %s"
                          % (med, fav, w6a["subset_stats"]["favor_B"],
                             w7a["subset_stats"]["favor_B"], "; ".join(unmet)))
    return out


def print_report(out):
    print("== W7-A gemv-fusion replication 2026-12-15 — POOLED analyzer output "
          "(pre-registered rule) ==")
    w6a, w7a = out["w6a"], out["w7a"]
    print("W6-A window: gate=%s complete=%d subset median(rT)=%.4f fav=%d/16 "
          "verdict-of-record=PASS card_faults=%s drift=%s"
          % (w6a["gate_decision"], w6a["complete_pairs"],
             w6a["subset_stats"]["median_rT"], w6a["subset_stats"]["favor_B"],
             w6a["card_fault_runs"],
             ("%.4f" % w6a["drift"]) if w6a["drift"] is not None else "n/a"))
    print("W7-A window: gate=%s complete=%d subset median(rT)=%s fav=%s card_faults=%s drift=%s"
          % (w7a["gate_decision"], w7a["complete_pairs"],
             ("%.4f" % w7a["subset_stats"]["median_rT"]) if w7a["subset_stats"] else "n/a",
             ("%d/16" % w7a["subset_stats"]["favor_B"]) if w7a["subset_stats"] else "n/a",
             w7a["card_fault_runs"],
             ("%.4f" % w7a["drift"]) if w7a["drift"] is not None else "n/a"))
    g1b = w7a["g1b_descriptive"]
    if "ratio_B_over_A" in g1b:
        print("W7-A G1b descriptive (NOT blocking): median decode_s A=%.3f B=%.3f "
              "ratio=%.4f" % (g1b["median_decode_s_A"], g1b["median_decode_s_B"],
                              g1b["ratio_B_over_A"]))
    xw = out.get("cross_window_gate_shas") or {}
    if xw:
        print("cross-window gate session0 text shas: %s"
              % {k: v["match"] for k, v in xw.items()})
    for tag in ("w6a", "w7a"):
        print("\n%s pairs (rT = decode_time_sum(B)/decode_time_sum(A); "
              "text_sha_diff = 33k forensics, NOT a gate):" % tag.upper())
        print("  cyc  A_dsum_s  B_dsum_s    rT      A_agg   B_agg     rS    status  text_diff")
        for r in out[tag]["pairs"]:
            def f(v, fmt="%.2f"):
                return (fmt % v) if isinstance(v, (int, float)) else "  --  "
            print("  %3d %9s %10s %7s %7s %7s %7s  %-9s %s" % (
                r["cycle"], f(r["A_dsum"]), f(r["B_dsum"]),
                f(r["rT"], "%.4f"), f(r["A_agg"]), f(r["B_agg"]),
                f(r["rS"], "%.4f"), r["status"], r["text_sha_diff"]))
    if "pooled" in out:
        p = out["pooled"]
        print("\nPOOLED 32: median(rT)=%.4f  count(rT<1)=%d/32  range %.4f..%.4f"
              % (p["median_rT"], p["favor_B"], p["min_rT"], p["max_rT"]))
        print("  P(X>=%d|Bin(32,1/2))=%.4f (the bar);  P(X>=%d|Bin(32,1/2))=%.4f "
              "(dispatch example, context only)"
              % (FAVOR_POOLED, p["p_ge_24"], FAVOR_CONTEXT, p["p_ge_22_context"]))
        print("  %s" % p["context_bar_22"])
    verdict, detail = out["verdict"]
    print("\nFINAL VERDICT: %s — %s" % (verdict, detail))
    print("[bar: PASS_CONFIRMED iff pooled median(rT)<=0.995 AND pooled "
          "count(rT<1)>=24/32 — W6-A PLAN §3 frozen pooled rule; 33k text "
          "equality is NOT a gate]")


# --------------------------------------------------------------------------
# selftest: synthetic windows covering every branch
# --------------------------------------------------------------------------
def _synth_window(root, name, rt_list, a_dsum_base=24.8,
                  gate_shas=("037660081999", "83f7e599c130", "5fdf2293a6a1",
                             "f3e57db63777"),
                  card_fault_at=None, drift_late_mult=1.0,
                  drop_pair=None, tamper_gate_label=None):
    os.makedirs(os.path.join(root, "runs"), exist_ok=True)
    pins = {"program_sha": {"A": ARM_A, "B": ARM_B, "prepare": PREPARE},
            "dropin_sha": {"PROD": DROPIN_PROD, "D0": "x" * 64},
            "deck_sha": {"draft0": DECK_D0, "prod": DECK_PROD},
            "prompts_sha": {"tim33k": PROMPTS_33K, "short4": PROMPTS_SHORT4,
                            "short2": PROMPTS_SHORT2, "t1": PROMPTS_T1},
            "model_id_window": MODEL_WINDOW, "model_id_prod": MODEL_PROD,
            "device": DEVICE, "gpu_bdf": GPU_BDF,
            "page_faults_baseline_cum": 87, "at": "synthetic"}
    meta = {"window": name, "arms": {"A": ARM_A, "B": ARM_B}, "deck": DECK_D0,
            "hard_cap_s": 14400, "stop_buffer_s": 900, "pins": pins}
    json.dump(meta, open(os.path.join(root, "window_meta.json"), "w"), indent=1)

    # gate runs: all four labels of a group identical per session
    nsess = {"G1a": 4, "G1b": 1, "G2a": 2, "G2b": 4}
    groups = {"G1a": ["g1a_a1", "g1a_a2", "g1a_b1", "g1a_b2"],
              "G1b": ["g1b_a1", "g1b_a2", "g1b_b1", "g1b_b2"],
              "G2a": ["g2a_a1", "g2a_a2", "g2a_b1", "g2a_b2"],
              "G2b": ["g2b_a_r1", "g2b_a_r2", "g2b_b_r1", "g2b_b_r2"]}
    eq_groups = {}
    for gi, (gname, labs) in enumerate(groups.items()):
        sig = [{"text_sha256": "%s_s%d" % (gate_shas[gi], k), "tokens": 256,
                "prompt_tokens": 102} for k in range(nsess[gname])]
        for lab in labs:
            arm = "a" if "_a" in lab else "b"
            ctx = {"label": lab, "cycle": 0, "phase": "gate", "arm": arm.upper(),
                   "rc": 0, "restart": "yes",
                   "program_sha_pinned": ARM_A if arm == "a" else ARM_B,
                   "program_sha_onDisk": ARM_A if arm == "a" else ARM_B,
                   "model_id": MODEL_WINDOW, "page_fault_delta": 0,
                   "summary": {"rows": [dict(r, session=k, decode_s=2.7,
                                             cached_tokens=0)
                                        for k, r in enumerate(sig)]}}
            if tamper_gate_label == lab:
                ctx["summary"]["rows"][0]["text_sha256"] = "TAMPERED"
            json.dump(ctx, open(os.path.join(root, "runs", "%s.context.json" % lab), "w"))
        eq_groups[gname] = {"decision": "GATE_PASS",
                            "text_sha256": {lab: [r["text_sha256"] for r in sig]
                                            for lab in labs}}
    json.dump({"decision": "GATE_PASS", "groups": eq_groups},
              open(os.path.join(root, "equivalence_gate.json"), "w"), indent=1)

    # timing runs: warm-up c01 + measured c02..c17
    for cyc in [1] + CYCLES_MEASURED:
        rt = rt_list[cyc - 2] if cyc >= 2 else 1.0
        for arm, mult in (("a", 1.0), ("b", rt)):
            lab = "c%02d_%s" % (cyc, arm)
            if drop_pair == lab:
                continue
            dsum = a_dsum_base * mult
            if arm == "a" and cyc in DRIFT_LATE:
                dsum *= drift_late_mult
            rows = []
            for k in range(4):
                ds = dsum / 4.0
                rows.append({"session": k, "ttft": 31.1, "decode_s": round(ds, 3),
                             "tokens": 256, "prompt_tokens": PROMPT_TOKENS_TIMING,
                             "cached_tokens": 0, "text_sha256": "%s_c%02d_%s_s%d"
                             % (name, cyc, arm, k), "tok_s": round(255 / ds, 4)})
            summary = {"label": lab, "model": MODEL_WINDOW, "nsess": 4,
                       "max_new": 256, "prompts_sha": PROMPTS_33K,
                       "aggregate_tok_s": round(4 * 255 / (dsum / 4), 4),
                       "decode_time_sum": round(dsum, 3), "wall_s": 100.0,
                       "cached_tokens_all_zero": True, "rows": rows}
            ctx = {"label": lab, "cycle": cyc, "phase": "measure",
                   "arm": arm.upper(), "rc": 0, "restart": "yes",
                   "program_sha_pinned": ARM_A if arm == "a" else ARM_B,
                   "program_sha_onDisk": ARM_A if arm == "a" else ARM_B,
                   "model_id": MODEL_WINDOW,
                   "page_fault_delta": 1 if card_fault_at == lab else 0,
                   "summary": summary}
            json.dump(ctx, open(os.path.join(root, "runs", "%s.context.json" % lab), "w"))
    return root


def _rt_pattern(fav, lo=0.98, hi=1.02):
    """16 rT values: `fav` at lo, the rest at hi."""
    return [lo] * fav + [hi] * (16 - fav)


def selftest():
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="w7a-pooled-selftest-")
    try:
        def build(tag, rt6, rt7, **kw7):
            r6 = _synth_window(os.path.join(tmp, tag, "w6a"),
                               "w6a-gemv-window2-20261215", rt6)
            r7 = _synth_window(os.path.join(tmp, tag, "w7a"),
                               "w7a-gemv-rep-20261215", rt7, **kw7)
            # W6-A committed analyzer output consistent with its synthetic data
            rTs = _rt_from(rt6)
            ao = {"verdict": ["PASS", "synthetic"],
                  "summary_stats": {"median_rT": median(rTs),
                                    "favor_B": sum(1 for r in rTs if r < 1.0),
                                    "n_pairs": 16},
                  "falsifiers": {"card_fault_runs": []}}
            json.dump(ao, open(os.path.join(tmp, tag, "w6a", "ANALYZER-OUTPUT.json"), "w"))
            return os.path.join(tmp, tag, "w7a"), r6
        def _rt_from(rt6):
            return list(rt6)
        def run(tag, rt6, rt7, expect, **kw7):
            r7, _ = build(tag, rt6, rt7, **kw7)
            r6 = os.path.join(tmp, tag, "w6a")
            try:
                out = decide(r7, r6)
                got = out["verdict"][0]
            except AnalyzeError as e:
                got = "AnalyzeError: %s" % e
            assert got == expect, "%s: got %r expected %r" % (tag, got, expect)
            print("[selftest] ok: %-22s -> %s" % (tag, got))

        # 1. pooled 24/32, median 0.98 -> PASS_CONFIRMED
        run("pass32", _rt_pattern(12), _rt_pattern(12), "PASS_CONFIRMED")
        # 2. pooled 23/32 -> FAIL (count)
        run("fail23", _rt_pattern(12), _rt_pattern(11), "FAIL")
        # 3. pooled median > 0.995 (16/32 fav at 0.98/1.02) -> FAIL (median)
        run("failmed", _rt_pattern(8), _rt_pattern(8), "FAIL")
        # 4. card fault -> INCONCLUSIVE-CARD_FAULT
        run("cardfault", _rt_pattern(12), _rt_pattern(12),
            "INCONCLUSIVE-CARD_FAULT", card_fault_at="c05_b")
        # 5. drift 10% -> INCONCLUSIVE-DRIFT
        run("drift", _rt_pattern(12), _rt_pattern(12),
            "INCONCLUSIVE-DRIFT", drift_late_mult=1.10)
        # 6. W7-A incomplete (15 pairs) -> UNDERPOWERED-NO-DECISION
        run("underpowered", _rt_pattern(12), _rt_pattern(12),
            "UNDERPOWERED-NO-DECISION", drop_pair="c17_b")
        # 7. W7-A gate tampered (recheck fails) -> INCONCLUSIVE-GATE
        run("gatetamper", _rt_pattern(12), _rt_pattern(12),
            "INCONCLUSIVE-GATE", tamper_gate_label="g1a_b2")
        # 8. W6-A subset mismatch -> AnalyzeError
        r7, _ = build("subsetmismatch", _rt_pattern(12), _rt_pattern(12))
        r6 = os.path.join(tmp, "subsetmismatch", "w6a")
        ao = json.load(open(os.path.join(r6, "ANALYZER-OUTPUT.json")))
        ao["summary_stats"]["favor_B"] = 11
        json.dump(ao, open(os.path.join(r6, "ANALYZER-OUTPUT.json"), "w"))
        try:
            decide(r7, r6)
            raise AssertionError("subset mismatch accepted")
        except AnalyzeError as e:
            assert "subset" in str(e)
            print("[selftest] ok: subset-mismatch      -> AnalyzeError")
        # 9. W6-A verdict not PASS -> AnalyzeError
        r7, _ = build("w6afail", _rt_pattern(12), _rt_pattern(12))
        r6 = os.path.join(tmp, "w6afail", "w6a")
        ao = json.load(open(os.path.join(r6, "ANALYZER-OUTPUT.json")))
        ao["verdict"] = ["FAIL", "synthetic"]
        json.dump(ao, open(os.path.join(r6, "ANALYZER-OUTPUT.json"), "w"))
        try:
            decide(r7, r6)
            raise AssertionError("non-PASS W6-A accepted")
        except AnalyzeError as e:
            assert "PASS" in str(e)
            print("[selftest] ok: w6a-not-pass         -> AnalyzeError")
        # 10. wrong window name -> AnalyzeError
        r7, _ = build("wrongname", _rt_pattern(12), _rt_pattern(12))
        r6 = os.path.join(tmp, "wrongname", "w6a")
        m = json.load(open(os.path.join(r6, "window_meta.json")))
        m["window"] = "w6a-gemv-window2-20261216"
        json.dump(m, open(os.path.join(r6, "window_meta.json"), "w"))
        try:
            decide(r7, r6)
            raise AssertionError("wrong window name accepted")
        except AnalyzeError as e:
            assert "window" in str(e)
            print("[selftest] ok: wrong-window-name    -> AnalyzeError")
        # 11. pooled PASS case also checks the 22-context string is present
        r7, _ = build("ctx22", _rt_pattern(12), _rt_pattern(10))
        r6 = os.path.join(tmp, "ctx22", "w6a")
        out = decide(r7, r6)
        # pooled fav 22 -> FAIL at 24, PASS_CONFIRMED under the 22 context bar
        assert out["verdict"][0] == "FAIL"
        assert "PASS_CONFIRMED" in out["pooled"]["context_bar_22"]
        print("[selftest] ok: ctx-22-divergence    -> FAIL(24) with 22-context PASS_CONFIRMED noted")
        print("analyze_pooled.py --selftest: PASS (11 cases)")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_w6a(root):
    """Validation-only dry run: prove the subset machinery reproduces W6-A's
    committed numbers from its raw records."""
    w = recompute_window(root, "w6a-gemv-window2-20261215", need_pass_verdict=True)
    print("W6-A validation-only recompute: gate=%s complete=%d "
          "subset median(rT)=%.10f favor_B=%d card_faults=%s drift=%.6f"
          % (w["gate"]["decision"], w["complete_pairs"],
             w["subset_stats"]["median_rT"], w["subset_stats"]["favor_B"],
             w["card_fault_runs"], w["drift"]))
    print("matches committed ANALYZER-OUTPUT.json summary_stats (fail-closed check passed)")
    return 0


def main():
    args = sys.argv[1:]
    if args and args[0] == "--selftest":
        return selftest()
    if len(args) == 2 and args[0] == "--check-w6a":
        return check_w6a(args[1])
    if len(args) != 2 or not all(os.path.isdir(a) for a in args):
        print("usage: analyze_pooled.py <w7a_evidence_root> <w6a_evidence_root>"
              " | --check-w6a <root> | --selftest", file=sys.stderr)
        return 2
    out = decide(args[0], args[1])
    print_report(out)
    with open(os.path.join(args[0], "ANALYZER-POOLED-OUTPUT.json"), "w") as fh:
        json.dump(out, fh, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())