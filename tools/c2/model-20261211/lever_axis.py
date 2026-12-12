#!/usr/bin/env python3
"""lever_axis.py — the wall-time model's cheapest invariant, executable.

docs/WALL-TIME-MODEL-20261211.md §1 states: an instruction cut reaches the wall only if it
changes bytes_k, or if the kernel already runs at its deliverable rate so the issue pole binds
(the E45 condition), or if it removes a dispatch. §4 ranks predictors: 1 bytes+tier, 2 device
time of the touched kernel, 3 occupancy, 4 dispatches, 5 instructions (guard only), 6 tick span
(refuted), 7 L2 hit rate (no instrument).

This script takes a lane's record (records/lever-claims-20261211.json, every number cited to a
committed record) and:

  1. verifies each cited number against the committed record it names — fail-closed, a mismatch
     is a named error, never a silently dropped number;
  2. reports whether the lever acts on bytes, dispatches, occupancy or instructions (or an axis
     the model does not price);
  3. REFUSES any claim that quotes an instruction delta as a wall prediction without an E45
     statement — the refused claim gets the model's expected outcome instead: no wall move
     beyond the noise floor;
  4. compares the model's expected outcome with the observed one and flags consistency.

    python3 lever_axis.py            # batch: all seven lanes, print flags
    python3 lever_axis.py --check-one LANE   # one lane; exit 1 = wall prediction REFUSED

The five closed lanes (GGM, M16, LCP, SPL, NTH) are joined in 2026-12-12 by SWA1P (the
measured rank-1 prediction: the LDS-staging window) and C2V2 (the load-gated fusion window:
v1 died at load, v2 passed the probe-only rehearsal, wall unmeasured). Two new flag classes:
a bytes-axis lane whose observed wall delta lands outside its pre-committed interval is
flagged PREDICTION REFUTED (the falsifier fired as pre-registered), and a lane that carries
a load_failure record is flagged on loadability, the axis the model does not price.

Exit codes: 0 all verified and flags as expected; 2 a cited number did not recompute.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
INKLING_RESULTS = Path("/home/user/projects/inkling/kernel-autotune/RESULTS.md")
RECORD = Path(__file__).resolve().parent / "records" / "lever-claims-20261211.json"

PRICED_AXES = ("bytes", "dispatches", "occupancy", "instructions")


def fail(msg: str) -> None:
    print(f"lever_axis: {msg}", file=sys.stderr)
    raise SystemExit(2)


def load(rel: str):
    p = ROOT / rel
    if not p.exists():
        fail(f"cited record missing: {rel}")
    return json.loads(p.read_text())


def close(a: float, b: float, tol: float, what: str) -> None:
    if abs(a - b) > tol:
        fail(f"{what}: record says {a}, claim says {b} (tol {tol})")


def verify(lane: dict) -> None:
    """Recompute every cited number from the committed record it names."""
    c = lane["citations"]
    if lane["lane"] == "GGM":
        d = load("tools/c2/apu-ggu-window-20261209/records/instr-mix.json")
        t = d["totals"]
        if t["base"] != 14459072:
            fail(f"GGM: instr-mix totals.base {t['base']} != 14459072")
        if t["n128_inline"] != 11845696:
            fail(f"GGM: instr-mix totals.n128_inline {t['n128_inline']} != 11845696")
        close(t["pct_vs_base"]["n128_inline"], -18.074, 0.001, "GGM instr pct")
        close(lane["instruction_delta_pct"], t["pct_vs_base"]["n128_inline"], 0.001,
              "GGM claim vs record instr pct")
        if d["mnemonics"]["base"]["global_load_b128"] != 165888:
            fail("GGM: global_load_b128 base != 165888")
        if d["mnemonics"]["n128_inline"]["global_load_b128"] != 82944:
            fail("GGM: global_load_b128 inline != 82944")
        res = (ROOT / "tools/c2/apu-ggu-window-20261209/RESULT.md").read_text()
        if "INCONCLUSIVE on every metric" not in res:
            fail("GGM: RESULT.md no longer carries the INCONCLUSIVE verdict")
        if "0.185" not in res or "3.3% prefill" not in res:
            fail("GGM: RESULT.md no longer carries the 0.185x / -3.3% pre-registered prediction")
    elif lane["lane"] == "M16":
        d = load("tools/c2/moe16-win-20261127/evidence/results.json")
        gu64 = [s["per_kernel"]["gu"]["delta_pct"] for s in d["slots"] if s["t"] == 64]
        gu256 = [s["per_kernel"]["gu"]["delta_pct"] for s in d["slots"] if s["t"] == 256]
        close(sum(gu64) / len(gu64), 0.26, 0.01, "M16 gu t64 mean")
        close(sum(gu256) / len(gu256), -0.48, 0.01, "M16 gu t256 mean")
        close(d["mean_rel_delta_pct"], -2.010, 0.001, "M16 chain mean")
        if d["verdict"] != "NEUTRAL":
            fail(f"M16: verdict {d['verdict']} != NEUTRAL")
        if d["all_controls_ok"]:
            fail("M16: all_controls_ok true — the null was control-gated, claim is stale")
        if not INKLING_RESULTS.exists():
            fail(f"M16: inkling RESULTS.md missing at {INKLING_RESULTS}")
        sec46 = INKLING_RESULTS.read_text()
        if "26% wave reduction" not in sec46 or "not wave-issue-bound" not in sec46:
            fail("M16: inkling §46 no longer carries the 26% wave-reduction / not-wave-issue-bound text")
    elif lane["lane"] == "LCP":
        d = load("tools/c2/apu-night-20261210/records/jobB-card-window.json")
        s = d["summary"]
        close(s["paired_median_time_improvement"], -0.00425, 1e-9, "LCP paired median")
        if s["verdict"] != "INCONCLUSIVE":
            fail(f"LCP: verdict {s['verdict']} != INCONCLUSIVE")
        if s["n_pairs"] != 16 or s["sign_wins"] != 6:
            fail(f"LCP: n_pairs/sign_wins {s['n_pairs']}/{s['sign_wins']} != 16/6")
        close(d["emulator_comparison"]["t_ge_4"], 0.761, 1e-9, "LCP instr ratio")
        cen = load("tools/c2/loop-ctrl-par-20261210/records/census.json")
        p = cen["per_token_per_plane"]
        if p["launches"]["base"] != 3 or p["launches"]["parallel"] != 2:
            fail("LCP: census launches != 3 -> 2")
        if p["bytes"]["base"] != 1263104 or p["bytes"]["parallel"] != 1226240:
            fail("LCP: census bytes != 1263104 -> 1226240")
    elif lane["lane"] == "SPL":
        d = load("tools/c2/apu-splitctx-20261210/records/emulator-table.json")
        sh = d["shapes"]["ctx196608"]
        if sh["base"]["wave_instructions"] != sh["variant"]["wave_instructions"]:
            fail("SPL: ctx196608 wave_instructions differ — the axis did move")
        if sh["base"]["wave_instructions"] != 3254564352:
            fail(f"SPL: ctx196608 wave_instructions {sh['base']['wave_instructions']} != 3254564352")
        if sh["base"]["workgroups"] != 8192 or sh["variant"]["workgroups"] != 8192:
            fail("SPL: ctx196608 workgroups != 8192 both arms")
        tk = load("tools/c2/apu-splitctx-20261210/records/tick-span.json")
        # dead-workgroup tick cost: (base_sum - live_wgs * live_ticks) / dead_wgs
        for ctx, live_wgs, expect in (("ctx256", 1024, 3.28), ("ctx1024", 4096, 25.0)):
            b, v = tk["shapes"][ctx]["base"], tk["shapes"][ctx]["variant"]
            if v["avg_ticks_per_wg"] != 2049.0:
                fail(f"SPL: {ctx} variant avg ticks {v['avg_ticks_per_wg']} != 2049")
            dead = (b["workgroups"] - live_wgs)
            cost = (b["sum_ticks"] - v["sum_ticks"]) / dead
            # FINDINGS.md quotes 3.28 / 25.0 (rounded); the record recomputes 3.2834 / 24.9766
            close(cost, expect, 0.05, f"SPL dead-wg ticks at {ctx}")
    elif lane["lane"] == "NTH":
        d = load("tools/c2/nt-hint-20261210/results/verdict.json")
        close(d["pooled_paired_median_gain_pct"], -5.783, 0.001, "NTH pooled gain")
        if d["pairs_valid"] != 16:
            fail(f"NTH: pairs_valid {d['pairs_valid']} != 16")
        if d["sign_test"]["nt_faster"] != 2:
            fail(f"NTH: nt_faster {d['sign_test']['nt_faster']} != 2")
        if d["verdict"] != "ROLLBACK":
            fail(f"NTH: verdict {d['verdict']} != ROLLBACK")
    elif lane["lane"] == "SWA1P":
        d = load("tools/c2/apu-swa1p-20261212/records/window-measured.json")
        s = d["statistic"]
        close(s["improvement_pct"], -0.2705, 0.0005, "SWA1P improvement_pct")
        close(s["ratio"], 1.002705, 0.00005, "SWA1P median ratio")
        if s["n_pairs"] != 16:
            fail(f"SWA1P: n_pairs {s['n_pairs']} != 16")
        if s["bar_max_ratio"] != 0.975:
            fail(f"SWA1P: bar {s['bar_max_ratio']} != 0.975")
        close(s["arm_a"]["median"], 100.93, 0.005, "SWA1P arm-A median")
        close(s["arm_b"]["median"], 101.203, 0.005, "SWA1P arm-B median")
        if d["verdict"] != "FAIL":
            fail(f"SWA1P: verdict {d['verdict']} != FAIL")
        f = d["falsifiers"]
        if not f["F1"].startswith("FIRED"):
            fail(f"SWA1P: F1 no longer FIRED: {f['F1']}")
        if not f["F3"].startswith("FIRED"):
            fail(f"SWA1P: F3 no longer FIRED: {f['F3']}")
        if lane["observed"].get("wall_pct") is not None:
            close(lane["observed"]["wall_pct"], s["improvement_pct"], 0.0005,
                  "SWA1P claim vs record improvement_pct")
        m = load("tools/c2/apu-swa1p-20261212/records/emulator-mix.json")
        db, dv = m["deep/base"], m["deep/variant"]
        if db["derived"]["global_load_total"] != 155136:
            fail(f"SWA1P: deep base loop loads {db['derived']['global_load_total']} != 155136")
        if dv["derived"]["global_load_total"] != 56832:
            fail(f"SWA1P: deep variant loop loads {dv['derived']['global_load_total']} != 56832")
        cut = (dv["derived"]["global_load_total"] - db["derived"]["global_load_total"]) \
              / db["derived"]["global_load_total"] * 100
        close(cut, -63.37, 0.01, "SWA1P deep load cut pct")
        if db["wave_instructions"] != 3059712 or dv["wave_instructions"] != 3117568:
            fail("SWA1P: deep wave-instructions moved off 3,059,712 -> 3,117,568")
        p = load("tools/c2/swa-lds-staging-20261211/records/emulator-mix.json")
        pv = p["deep/variant"]["global_load_mnemonics"]
        if pv["global_load_b128"] + pv["global_load_b64"] != 56832:
            fail("SWA1P: the 8-page sibling's load cut no longer equals the 1-page cut (56,832)")
        rep = (ROOT / "tools/c2/swa-lds-staging-20261211/REPORT.md").read_text()
        if "residency from 16 subgroups/SIMD to 3" not in rep:
            fail("SWA1P: parent REPORT no longer carries the 16 -> 3 residency cliff")
        pr = load("tools/c2/model-20261211/records/lds-staging-prediction-20261211.json")
        close(pr["arithmetic"]["point_127k_pct"], -3.11, 0.01, "SWA1P prediction point (127K)")
    elif lane["lane"] == "C2V2":
        c2 = (ROOT / "tools/c2/apu-c2-20261211/REPORT.md").read_text()
        if "rc 4, not ok, 921.7 s" not in c2:
            fail("C2V2: apu-c2 REPORT no longer carries the v1 serve failure (rc 4, 921.7 s)")
        if "not representable in a portable command schedule" not in c2:
            fail("C2V2: apu-c2 REPORT no longer carries the code-12 registration text")
        if "948 kernels" not in c2 or '"errors": 0' not in c2:
            fail("C2V2: apu-c2 REPORT no longer carries v1's 0-errors / 948-kernels compile block")
        v = load("tools/c2/c2-counter-20261212/records/verify-v2-20261212.json")
        if v["content_audit"]["alloca_init_ops"] != 0:
            fail(f"C2V2: v2 alloca.init ops {v['content_audit']['alloca_init_ops']} != 0")
        if not v["subject"]["sha256"].startswith("3e9165f7"):
            fail("C2V2: v2 program sha no longer 3e9165f7…")
        pre = (ROOT / "tools/c2/c2-register-20261211/APU-WINDOW-PREREG-v2.md").read_text()
        if "ready t=12s registration=ready" not in pre:
            fail("C2V2: PREREG-v2 no longer carries the 12 s rehearsal result")
        if "17 x 23" not in pre or "391" not in pre:
            fail("C2V2: PREREG-v2 no longer carries the completion probe 17x23 -> 391")
        rb = (ROOT / "tools/c2/c2-counter-20261212/records/box-rehearsal-readback-20261212.txt").read_text()
        if "3e9165f75fe23f0aa59e6163df7a2d80f5b66d0563bc93adb23bab2dd56002dc" not in rb:
            fail("C2V2: box readback no longer carries the v2 program sha")
    else:
        fail(f"{lane['lane']}: no verify leg written for this lane — add one or the claim is unbound")


def classify(lane: dict) -> str:
    """The axis the lever's wall prediction is keyed to."""
    keyed = lane.get("prediction_keyed_on")
    if keyed:
        return keyed
    axes = lane["axes_acting_on"]
    if lane["wall_prediction_quoted"] and "instructions" in axes and lane["instruction_delta_pct"]:
        return "instructions"
    if "cache_path" in axes:
        return "cache_path"
    for a in PRICED_AXES:
        if a in axes:
            return a
    return axes[0] if axes else "unclassified"


def apply_rule(lane: dict) -> dict:
    """The model's rule, applied. Returns the verdict on the lane's wall prediction."""
    axes = lane["axes_acting_on"]
    keyed = lane.get("prediction_keyed_on")
    if keyed is not None:
        quotes_instr = keyed == "instructions" and bool(lane["wall_prediction_quoted"]) \
            and lane["instruction_delta_pct"] not in (None, 0.0)
    else:
        quotes_instr = bool(lane["wall_prediction_quoted"]) \
            and lane["instruction_delta_pct"] not in (None, 0.0)
    e45 = lane["e45_statement"] is not None
    out = {"axes": axes, "primary": classify(lane), "refused": False, "expected": None,
           "flag": None}
    if quotes_instr and not e45:
        out["refused"] = True
        out["expected"] = ("no wall move beyond the noise floor: the instruction axis is rank-5 "
                           "(guard, never a target) and the E45 deliverable-rate condition is not "
                           "claimed, so the issue pole does not bind")
    elif lane["lane"] == "SPL" and lane["instruction_delta_pct"] == 0.0:
        out["expected"] = ("no wall effect possible: the axis moved 0 at the deployed shape "
                           "(identical workgroups, instructions and ticks at ctx 196,608)")
    elif "cache_path" in axes:
        out["expected"] = ("unpriced by the model: the cache path is rank 7 — no usable instrument "
                           "on this part, one datum, and that datum is negative")
    elif "bytes" in axes:
        out["expected"] = ("wall prediction allowed: bytes+tier is rank 1; capped by the serving "
                           "tier's deliverable rate, not by the 228 GB/s ceiling")
    elif "dispatches" in axes:
        out["expected"] = ("wall prediction allowed but bounded: dispatches are rank 4, priced at "
                           "approx 5-11% (AT §5) and never measured in isolation by any closure")
    elif "occupancy" in axes:
        out["expected"] = ("wall prediction allowed but capped in effect: occupancy is rank 3 and "
                           "LCP measured a 37%->75% doubling worth -0.43%")
    return out


def main() -> int:
    data = json.loads(RECORD.read_text())
    only = None
    if "--check-one" in sys.argv:
        only = sys.argv[sys.argv.index("--check-one") + 1]
    lanes = data["lanes"]
    if only:
        lanes = [l for l in lanes if l["lane"] == only]
        if not lanes:
            fail(f"--check-one {only}: no such lane in the claim record")
    flags = 0
    for lane in lanes:
        verify(lane)
        r = apply_rule(lane)
        print(f"== {lane['lane']} ({lane['device']}) — {lane['lever']}")
        print(f"   axes acting on : {', '.join(r['axes'])}")
        print(f"   primary axis   : {r['primary']}")
        if r["refused"]:
            print(f"   WALL PREDICTION REFUSED: quotes an instruction delta "
                  f"({lane['instruction_delta_pct']}%) as a wall prediction "
                  f"(\"{lane['wall_prediction_quoted']}\") with no E45 statement.")
            print(f"   model expects : {r['expected']}")
        else:
            print(f"   model expects : {r['expected']}")
        obs = lane["observed"]
        print(f"   observed       : {obs['wall_stat']}")
        print(f"   observed verdict: {obs['verdict']}")
        if r["refused"] and obs["null"]:
            print(f"   FLAG: would have been flagged — instruction-axis lever, no E45 statement, "
                  f"wall prediction refused; the lane came back null, exactly as refused.")
            flags += 1
        elif lane["lane"] == "SPL" and obs["null"]:
            print("   FLAG: would have been flagged — axis moved 0 at the deployed shape; a wall "
                  "prediction was never possible, and none was quoted.")
            flags += 1
        elif "cache_path" in r["axes"]:
            print("   FLAG: axis the model does not price (rank 7). The lever moved the wall in "
                  "the wrong direction; the model had no instrument that could have seen it coming.")
            flags += 1
        elif r["refused"] and not obs["null"]:
            print("   FLAG: refused prediction but the wall moved — the E45 rule would have been "
                  "wrong here; investigate before trusting the ranking.")
            flags += 1
        iv = lane.get("predicted_interval_pct")
        obs_pct = obs.get("wall_pct")
        if iv and obs_pct is not None and not (iv[0] <= obs_pct <= iv[1]):
            print(f"   FLAG: PREDICTION REFUTED at the measured shape — observed {obs_pct:+.4f}% "
                  f"is outside the pre-committed interval [{iv[0]}%, {iv[1]}%]; the falsifier fired "
                  f"as pre-registered (F1 + F3 for this lane). The interval that misses stays a miss.")
            flags += 1
        if lane.get("load_failure"):
            print("   FLAG: loadability — the axis the model does not price. The model prices a "
                  "kernel's cost, not whether the program can be loaded at all: v1 died at "
                  "registration (code 12, buffer.alloca.init unrepresentable) 921.7 s into serve, "
                  "after 0 compile errors; v2 passed the probe-only rehearsal (12 s, probe 391). "
                  "The wall is still unmeasured, and no model quantity predicted either death.")
            flags += 1
        print()
    print(f"summary: {len(lanes)} lanes verified against committed records; {flags} flagged.")
    if only and apply_rule(lanes[0])["refused"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())