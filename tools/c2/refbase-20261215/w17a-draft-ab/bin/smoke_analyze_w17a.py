#!/usr/bin/env python3
"""smoke_analyze_w17a.py — synthetic smoke test for the frozen W17-A decision
engine (W9-A precedent: the analyzer is verified BEFORE any casper slot runs).
Builds synthetic evidence directories for ten branches and asserts the verdict.
pair_ratios[0] is the warm-up cycle 1 (discarded by the analyzer, which reads
cycles 2..17); pair_ratios[1:] are the measured pairs:
  1. PASS_DRAFT0             (16 measured pairs, rT = 0.985)
  2. PASS_DRAFT2             (16 measured pairs, rT = 1.015)
  3. INCONCLUSIVE-BAND       (median inside (0.995, 1.005))
  4. INCONCLUSIVE-CARD_FAULT (page_fault_delta > 0 in one slot)
  5. INCONCLUSIVE-DECK       (a B slot shows the drafter ran: proposed delta > 0)
  6. INCONCLUSIVE-UNDERPOWERED (12 complete measured pairs)
  7. B slot with proposed=None (counter absent) satisfies the deck-identity clause
  8. arm-C REFUTED branch (verdict unaffected)
  9. A_NONZERO_ACCEPTANCE flag (report-only, verdict unchanged)
 10. split signs: median <= 0.995 but 11/16 favour -> BAND, clause named
Plus: c4 block parsing and the drift-control pass.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ANALYZER = os.path.join(HERE, "analyze_w17a.py")
PROG = "5" * 64


def mk_summary(label, dsum, agg, nsess=4, ttft=10.0):
    return {
        "label": label, "model": "inkling-4x192k-agent", "nsess": nsess,
        "max_new": 256, "prompts_sha": "x", "aggregate_tok_s": agg,
        "decode_time_sum": dsum, "wall_s": 37.0, "cached_tokens_all_zero": True,
        "rows": [{"session": k, "ttft": ttft, "decode_s": dsum / nsess,
                  "tokens": 256, "prompt_tokens": 33390, "cached_tokens": 0,
                  "text_sha256": "%s_s%d" % (label, k), "tok_s": agg / nsess}
                 for k in range(nsess)],
    }


def mk_acc_a(label, accepted=0, proposed=2032, generated=1024):
    return {"model": "inkling-4x192k-agent", "depth": 2, "width": 3,
            "generated": generated, "accepted": accepted, "proposed": proposed,
            "proposed_source": "measured", "acceptance": round(accepted / proposed, 6),
            "tokens_per_step": generated / (generated - accepted), "notes": [],
            "error": None}


def mk_acc_b(label, generated=1024, proposed=0):
    return {"model": "inkling-4x192k-agent", "depth": 0, "width": 1,
            "generated": generated, "accepted": 0, "proposed": proposed,
            "proposed_source": "measured" if proposed is not None else "absent",
            "acceptance": None, "tokens_per_step": 1.0,
            "notes": ["depth 0: the drafter does not run"], "error": None}


def mk_ctx(label, cycle, phase, arm, rc, dsum, agg, acc, pf_delta=0, nsess=4, ttft=10.0):
    return {
        "label": label, "cycle": cycle, "phase": phase, "arm": arm, "mode": "lenient",
        "restart": "yes", "rc": rc, "program_sha_pinned": PROG, "program_sha_onDisk": PROG,
        "model_id": "inkling-4x192k-agent", "acc_depth": 2 if arm == "A" else 0,
        "deck": "x", "t0_epoch": 0, "t1_epoch": 37,
        "gpu_before": {"gpu_page_faults_cum": 85}, "gpu_after": {"gpu_page_faults_cum": 85 + pf_delta},
        "page_fault_delta": pf_delta,
        "summary": mk_summary(label, dsum, agg, nsess=nsess, ttft=ttft) if rc == 0 else None,
        "acceptance": acc if rc == 0 else None,
    }


def build_case(tmp, pair_ratios, card_fault_slot=None,
               b_violation=False, b_proposed_none=False, armc="confirmed",
               c4=True):
    """pair_ratios[0] = warm-up cycle 1; pair_ratios[1:] = measured cycles."""
    runs = os.path.join(tmp, "runs")
    os.makedirs(runs, exist_ok=True)
    for cyc, r in enumerate(pair_ratios, start=1):
        dsum_a = 25.3
        dsum_b = dsum_a * r
        for arm, dsum in (("A", dsum_a), ("B", dsum_b)):
            label = "c%02d_%s" % (cyc, arm.lower())
            if card_fault_slot == label:
                ctx = mk_ctx(label, cyc, "measure", arm, 0, dsum, 162.0,
                             mk_acc_a(label) if arm == "A" else mk_acc_b(label),
                             pf_delta=1)
            elif arm == "B" and b_violation:
                ctx = mk_ctx(label, cyc, "measure", arm, 0, dsum, 162.0,
                             mk_acc_b(label, proposed=677))
            elif arm == "B" and b_proposed_none:
                ctx = mk_ctx(label, cyc, "measure", arm, 0, dsum, 162.0,
                             mk_acc_b(label, proposed=None))
            else:
                ctx = mk_ctx(label, cyc, "measure", arm, 0, dsum, 162.0,
                             mk_acc_a(label) if arm == "A" else mk_acc_b(label))
            json.dump(ctx, open(os.path.join(runs, label + ".context.json"), "w"))
    # arm C
    armc_ctx = {
        "label": "armc_d2", "cycle": 0, "phase": "armc", "arm": "A", "mode": "strict",
        "restart": "yes", "rc": 0, "program_sha_pinned": PROG, "program_sha_onDisk": PROG,
        "model_id": "inkling-4x192k-agent", "acc_depth": 2, "deck": "x",
        "t0_epoch": 0, "t1_epoch": 60,
        "gpu_before": {"gpu_page_faults_cum": 85}, "gpu_after": {"gpu_page_faults_cum": 85},
        "page_fault_delta": 0, "summary": mk_summary("armc_d2", 6.0, 42.0, nsess=1, ttft=12.0),
        "acceptance": (mk_acc_a("armc_d2", accepted=180, proposed=220, generated=256)
                       if armc == "confirmed" else
                       mk_acc_a("armc_d2", accepted=0, proposed=220, generated=256)),
    }
    json.dump(armc_ctx, open(os.path.join(runs, "armc_d2.context.json"), "w"))
    # c4 passes: d0 median 226.5, d2 median 219.3 (k%3 pattern), drift 218.3
    if c4:
        for arm, prefix, base in (("B", "c4_d0_p", 226.0), ("A", "c4_d2_p", 218.8)):
            for k in range(1, 6):
                ctx = {"label": "%s%d" % (prefix, k), "phase": "c4", "arm": arm,
                       "rc": 0, "t0_epoch": 0, "t1_epoch": 40,
                       "gpu_before": {"gpu_page_faults_cum": 85},
                       "gpu_after": {"gpu_page_faults_cum": 85},
                       "page_fault_delta": 0,
                       "pass_line": {"agg_tps": base + (k % 3) * 0.5, "window_s": 7.0}}
                json.dump(ctx, open(os.path.join(runs, ctx["label"] + ".context.json"), "w"))
                json.dump(ctx["pass_line"], open(os.path.join(runs, ctx["label"] + ".jsonl"), "w"))
        ctx = {"label": "c4_d2_drift", "phase": "c4", "arm": "A", "rc": 0,
               "t0_epoch": 0, "t1_epoch": 40,
               "gpu_before": {"gpu_page_faults_cum": 85},
               "gpu_after": {"gpu_page_faults_cum": 85}, "page_fault_delta": 0,
               "pass_line": {"agg_tps": 218.3, "window_s": 7.2}}
        json.dump(ctx, open(os.path.join(runs, "c4_d2_drift.context.json"), "w"))
    return tmp


def run_analyzer(tmp):
    p = subprocess.run([sys.executable, ANALYZER, tmp], capture_output=True, text=True)
    assert p.returncode == 0, "analyzer crashed:\n" + p.stdout + p.stderr
    out = json.load(open(os.path.join(tmp, "ANALYZER-OUTPUT.json")))
    return out, p.stdout


def main():
    tmp = tempfile.mkdtemp(prefix="w17a-smoke-")
    failures = []

    def check(name, cond, detail=""):
        status = "PASS" if cond else "FAIL"
        print("[%s] %s %s" % (status, name, detail))
        if not cond:
            failures.append(name)

    # 1. PASS_DRAFT0
    d = os.path.join(tmp, "case1"); os.makedirs(d)
    build_case(d, [1.0] + [0.985] * 16)
    out, txt = run_analyzer(d)
    check("1 PASS_DRAFT0", out["verdict"][0] == "PASS_DRAFT0", out["verdict"][1])
    check("1b 16 measured pairs", out["counts"]["measured_complete"] == 16)
    check("1c arm C confirmed", out["arm_c"]["outcome"] == "CONFIRMED_ROWS1_ALIVE")
    check("1d c4 ratio 226.5/219.3", abs(out["c4"]["median_ratio_d0_over_d2"] - 226.5 / 219.3) < 1e-3,
          str(out["c4"].get("median_ratio_d0_over_d2")))
    check("1e c4 drift recorded", out["c4"].get("drift_control_d2", {}).get("agg_tps") == 218.3)

    # 2. PASS_DRAFT2
    d = os.path.join(tmp, "case2"); os.makedirs(d)
    build_case(d, [1.0] + [1.015] * 16)
    out, txt = run_analyzer(d)
    check("2 PASS_DRAFT2", out["verdict"][0] == "PASS_DRAFT2", out["verdict"][1])

    # 3. INCONCLUSIVE-BAND (median inside dead-band)
    d = os.path.join(tmp, "case3"); os.makedirs(d)
    build_case(d, [1.0] + [1.0] * 16)
    out, txt = run_analyzer(d)
    check("3 INCONCLUSIVE-BAND", out["verdict"][0] == "INCONCLUSIVE-BAND", out["verdict"][1])
    check("3c names dead-band", "dead-band" in out["verdict"][1])

    # 4. CARD_FAULT
    d = os.path.join(tmp, "case4"); os.makedirs(d)
    build_case(d, [1.0] + [0.985] * 16, card_fault_slot="c05_b")
    out, txt = run_analyzer(d)
    check("4 CARD_FAULT", out["verdict"][0] == "INCONCLUSIVE-CARD_FAULT", out["verdict"][1])
    check("4c lists fault slot", "c05_b" in out["falsifiers"]["card_fault_runs"])

    # 5. INCONCLUSIVE-DECK (B slot drafter ran)
    d = os.path.join(tmp, "case5"); os.makedirs(d)
    build_case(d, [1.0] + [0.985] * 16, b_violation=True)
    out, txt = run_analyzer(d)
    check("5 INCONCLUSIVE-DECK", out["verdict"][0] == "INCONCLUSIVE-DECK", out["verdict"][1])

    # 6. UNDERPOWERED (12 measured pairs)
    d = os.path.join(tmp, "case6"); os.makedirs(d)
    build_case(d, [1.0] + [0.985] * 12)
    out, txt = run_analyzer(d)
    check("6 UNDERPOWERED", out["verdict"][0] == "INCONCLUSIVE-UNDERPOWERED", out["verdict"][1])
    check("6c 12 measured", out["counts"]["measured_complete"] == 12)

    # 7. B slot with proposed=None (counter absent) must satisfy the clause
    d = os.path.join(tmp, "case7"); os.makedirs(d)
    build_case(d, [1.0] + [0.985] * 16, b_proposed_none=True)
    out, txt = run_analyzer(d)
    check("7 proposed=None accepted", out["verdict"][0] == "PASS_DRAFT0", out["verdict"][1])

    # 8. arm C refuted branch
    d = os.path.join(tmp, "case8"); os.makedirs(d)
    build_case(d, [1.0] + [0.985] * 16, armc="refuted")
    out, txt = run_analyzer(d)
    check("8 arm C refuted", out["arm_c"]["outcome"] == "REFUTED_ROWS1_AT_33K")
    check("8c verdict unaffected by arm C", out["verdict"][0] == "PASS_DRAFT0")

    # 9. A_NONZERO_ACCEPTANCE flag (report-only, does not change verdict)
    d = os.path.join(tmp, "case9"); os.makedirs(d)
    build_case(d, [1.0] + [0.985] * 16)
    p = os.path.join(d, "runs", "c03_a.context.json")
    ctx = json.load(open(p))
    ctx["acceptance"] = mk_acc_a("c03_a", accepted=5, proposed=2032)
    json.dump(ctx, open(p, "w"))
    out, txt = run_analyzer(d)
    check("9 A_NONZERO_ACCEPTANCE flag", out["acceptance"].get("A_NONZERO_ACCEPTANCE") is True)
    check("9c verdict still PASS_DRAFT0", out["verdict"][0] == "PASS_DRAFT0")

    # 10. split signs: median <= 0.995 but 11/16 favour -> BAND, clause named
    d = os.path.join(tmp, "case10"); os.makedirs(d)
    build_case(d, [1.0] + [0.98] * 11 + [1.02] * 5)
    out, txt = run_analyzer(d)
    check("10 median<=0.995 count<12 -> BAND", out["verdict"][0] == "INCONCLUSIVE-BAND",
          out["verdict"][1])
    check("10c clause names sign count", "count(rT<1)=11 < 12" in out["verdict"][1])

    shutil.rmtree(tmp)
    print()
    if failures:
        print("SMOKE TEST: FAIL — %s" % failures)
        return 1
    print("smoke_analyze_w17a.py: PASS (10 check groups)")
    return 0


if __name__ == "__main__":
    sys.exit(main())