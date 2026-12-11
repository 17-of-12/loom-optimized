#!/usr/bin/env python3
"""attnsib emulator check: oracle + cross-arm verification for
stock / v2p8 / v2p16 (positive) and v2badp8 / v2badp16 (negative
controls) of g_ink_attn_split_swa.

PRE-REGISTERED TOLERANCES (fixed before the first run; identical to the
attnvar L1 registration so all numbers are comparable):
  vs fp64 oracle (f32 kernel vs fp64 monoid recompute):
    pm : |pm - m64|  <= 1e-4 + 5e-5 * |m64|
    pl : |pl - l64|  <= 5e-5 * |l64|
    po : |po - a64|  <= 1e-5 + 5e-5 * D, elementwise, where
         D = sum over keys of exp(s_k - m_final)*|v_k| (safe denominator;
         the naive |a64| denominator is invalid for cancelling sums)
  stock vs v2p8 / stock vs v2p16 (f32 vs f32, reassociation allowed):
    pm : |dpm|       <= 1e-4
    pl : |dpl|/|pl|  <= 1e-4
    po : |dpo|       <= 1e-6 + 1e-4 * D
  case C (all active spans on the unchanged else path): stock vs v2p8
    and stock vs v2p16 must be EXACTLY bit-identical (cross worst == 0.0).
  negative controls v2badp8 / v2badp16 (V read from the K plane): MUST
    FAIL (oracle or cross tolerance) on cases A and B.  If a control is
    within tolerance on A or B the whole check is INVALID
    (control_invalid) and the verdict is FAIL.  Case C is expected to
    PASS for the controls (else path only) and is not part of the
    control assertion.
  inactive spans (sp >= s_eff): pm/pl/po exactly zero, all arms;
  pm/pl slots sp >= 32 (never launched): exactly zero, all arms
  arena: bit-identical before/after the reader, all arms

The oracle recomputes the split-K online softmax per (sp, head) in fp64
in kernel key order, mirroring the stock per-token combination
(K dot + rel-bias dot, then online max/sum/acc update).  v2's LDS page
staging is the same monoid.
"""
import json
import os
import sys

# --- write-safety (tools/writesafety.py): no driver writes committed evidence --
import os as _ws_os, sys as _ws_sys
_ws_d = _ws_os.path.dirname(_ws_os.path.abspath(__file__))
while _ws_d != _ws_os.path.dirname(_ws_d) and not _ws_os.path.exists(
        _ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    _ws_d = _ws_os.path.dirname(_ws_d)
if not _ws_os.path.exists(_ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    raise SystemExit("WRITESAFETY_MISSING: no tools/writesafety.py above %s" % _ws_d)
_ws_sys.path.insert(0, _ws_os.path.join(_ws_d, "tools"))
import writesafety
WS_WORK = writesafety.lane_work_for(__file__)
# -----------------------------------------------------------------------------

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work-check")

# Early guard: the refusal must cost nothing, so it fires before the run,
# not at the write site at the end of it.
writesafety.refuse_if_tracked(os.path.join(HERE, "check_result.json"), what='swa check-of-check', force="--force" in sys.argv)

from gen_swa_check import (ARMS, ARENA_BYTES, CASES, CONTROL_FAIL_CASES,
                           RINGSZ, SPANS)  # noqa: E402

SCALE_Q = np.float32(0.08838834764831843)

PM_ABS = 1e-4
PM_REL = 5e-5
PL_REL = 5e-5
PO_ABS = 1e-5
PO_REL = 5e-5
X_PM_ABS = 1e-4
X_PL_REL = 1e-4
X_PO_ABS = 1e-6
X_PO_REL = 1e-4

POSITIVE = ("v2p8", "v2p16")
CONTROLS = ("v2badp8", "v2badp16")


def load_ring(arena):
    K = arena[:RINGSZ * 2048].reshape(RINGSZ, 8, 32, 4, 2) \
        .view(np.float16).astype(np.float64)
    V = arena[RINGSZ * 2048:2 * RINGSZ * 2048].reshape(RINGSZ, 8, 32, 4, 2) \
        .view(np.float16).astype(np.float64)
    return K, V


def oracle_case(case):
    pos = CASES[case]["pos"]
    w_low = max(0, pos - 1023)
    n_keys = pos - w_low + 1
    s_need = (n_keys + 31) // 32
    s_eff = min(256, s_need)
    chunk = (n_keys + s_eff - 1) // s_eff

    q = np.fromfile(os.path.join(WORK, f"case{case}-shared", "q_in.raw"),
                    dtype=np.float32).reshape(1, 24, 32, 4)
    r = np.fromfile(os.path.join(WORK, f"case{case}-shared", "r_in.raw"),
                    dtype=np.float32).reshape(1, 24, 16)
    rb = np.fromfile(os.path.join(WORK, f"case{case}-shared",
                                  "rel_bias.raw"),
                     dtype=np.float32).reshape(1024, 16)
    arena = np.fromfile(os.path.join(WORK, f"case{case}-shared",
                                     "arena.raw"), dtype=np.uint8)
    assert len(arena) == ARENA_BYTES
    K, V = load_ring(arena)
    q4 = (q[0] * SCALE_Q).astype(np.float64)
    r64 = r[0].astype(np.float64)
    rb64 = rb.astype(np.float64)

    res = {}
    for sp in range(SPANS):
        if sp >= s_eff:
            continue
        st = min(sp * chunk, n_keys)
        en = min(st + chunk, n_keys)
        if st >= en:
            continue
        for hd in range(24):
            kh = hd // 3
            m = -np.inf
            l = 0.0
            accs = np.zeros((32, 4), dtype=np.float64)
            terms = []
            for kp in range(w_low + st, w_low + en):
                rp = kp % RINGSZ
                k128 = K[rp, kh].reshape(-1)
                s_qk = float(np.sum(q4[hd].reshape(-1) * k128))
                dist = pos - kp
                assert 0 <= dist < 1024
                s = s_qk + float(np.sum(r64[hd] * rb64[dist]))
                nm = max(m, s)
                al = np.exp(m - nm) if np.isfinite(m) else 0.0
                pv = np.exp(s - nm)
                l = l * al + pv
                accs = accs * al + pv * V[rp, kh].reshape(32, 4)
                m = nm
                terms.append((s, rp))
            D = np.zeros((32, 4), dtype=np.float64)
            for s, rp in terms:
                D += np.exp(s - m) * np.abs(V[rp, kh].reshape(32, 4))
            res[(sp, hd)] = (m, l, accs, D)
    return {"pos": pos, "w_low": w_low, "n_keys": n_keys,
            "s_eff": s_eff, "chunk": chunk, "res": res}


def check_arm(arm, case):
    d = os.path.join(WORK, f"case{case}-{arm}")
    info = np.fromfile(os.path.join(d, "info.raw"), dtype=np.int32)
    pos = int(info[1])
    assert pos == CASES[case]["pos"]
    pm = np.fromfile(os.path.join(d, "pm.raw"),
                     dtype=np.float32).reshape(24, 256)
    pl = np.fromfile(os.path.join(d, "pl.raw"),
                     dtype=np.float32).reshape(24, 256)
    po = np.fromfile(os.path.join(d, "po.raw"),
                     dtype=np.float32).reshape(24, 256, 32, 4)
    arena_out = np.fromfile(os.path.join(d, "arena.raw"), dtype=np.uint8)
    arena_in = np.fromfile(os.path.join(d, "arena.raw.in"), dtype=np.uint8)

    failures = []
    if not np.array_equal(arena_out, arena_in):
        failures.append(f"reader modified arena: "
                        f"{int(np.count_nonzero(arena_out != arena_in))} bytes")
    o = ORACLE[case]
    s_eff = o["s_eff"]
    worst = {"pm_abs": 0.0, "pl_rel": 0.0, "po_safe": 0.0}
    for (sp, hd), (m64, l64, a64, D) in o["res"].items():
        pm_e = float(pm[hd, sp])
        pl_e = float(pl[hd, sp])
        po_e = po[hd, sp].reshape(32, 4).astype(np.float64)
        m32 = float(np.float32(m64))
        l32 = float(np.float32(l64))
        dpm = abs(pm_e - m32)
        worst["pm_abs"] = max(worst["pm_abs"], dpm)
        dl = abs(pl_e - l32) / max(1e-30, abs(l32))
        worst["pl_rel"] = max(worst["pl_rel"], dl)
        dpo = np.abs(po_e - a64)
        dpo_safe = dpo / np.maximum(1e-30, D)
        worst["po_safe"] = max(worst["po_safe"], float(np.max(dpo_safe)))
        if dpm > PM_ABS + PM_REL * abs(m32):
            failures.append(f"pm hd={hd} sp={sp}: got {pm_e:.6g} "
                            f"exp {m32:.6g} (d {dpm:.2e})")
        if dl > PL_REL:
            failures.append(f"pl hd={hd} sp={sp}: rel {dl:.2e}")
        bad = np.nonzero(dpo > PO_ABS + PO_REL * D)
        for le in list(zip(*bad))[:4]:
            failures.append(f"po hd={hd} sp={sp} le={int(le[0]*4+le[1])}: "
                            f"got {float(po_e[le]):.6g} exp "
                            f"{float(a64[le]):.6g} (d {float(dpo[le]):.2e})")
    for sp in range(s_eff, SPANS):
        for hd in range(24):
            if pm[hd, sp] != 0 or pl[hd, sp] != 0 or (po[hd, sp] != 0).any():
                failures.append(f"inactive span sp={sp} hd={hd} not zero")
    for sp in range(SPANS, 256):
        for hd in range(24):
            if pm[hd, sp] != 0 or pl[hd, sp] != 0 or (po[hd, sp] != 0).any():
                failures.append(f"unlaunched slot sp={sp} hd={hd} not zero")
    return {"arm": arm, "case": case, "worst_vs_oracle": worst,
            "verdict": "PASS" if not failures else "FAIL",
            "failures": failures[:16],
            "pm": pm[:, :SPANS], "pl": pl[:, :SPANS], "po": po[:, :SPANS]}


def cross_check(a, b, o):
    failures = []
    worst = {"pm_abs": 0.0, "pl_rel": 0.0, "po_safe": 0.0, "po_abs": 0.0}
    dpm = np.abs(a["pm"] - b["pm"])
    worst["pm_abs"] = float(np.max(dpm))
    dpl = np.abs(a["pl"] - b["pl"]) / np.maximum(1e-30, np.abs(a["pl"]))
    worst["pl_rel"] = float(np.max(dpl))
    Dmax = np.zeros((24, SPANS, 32, 4), dtype=np.float64)
    for (sp, hd), (_, _, _, D) in o["res"].items():
        Dmax[hd, sp] = D
    dpo = np.abs(a["po"] - b["po"])
    worst["po_abs"] = float(np.max(dpo))
    dpo_safe = dpo / np.maximum(1e-30, Dmax)
    worst["po_safe"] = float(np.max(dpo_safe))
    bad = np.nonzero(dpm > X_PM_ABS)
    for hd, sp in list(zip(*bad))[:8]:
        failures.append(f"pm hd={int(hd)} sp={int(sp)}: "
                        f"{float(a['pm'][hd, sp]):.6g} vs "
                        f"{float(b['pm'][hd, sp]):.6g}")
    bad = np.nonzero(dpl > X_PL_REL)
    for hd, sp in list(zip(*bad))[:8]:
        failures.append(f"pl hd={int(hd)} sp={int(sp)}: rel "
                        f"{float(dpl[hd, sp]):.2e}")
    bad = np.nonzero(dpo > X_PO_ABS + X_PO_REL * Dmax)
    for le in list(zip(*bad))[:8]:
        hd, sp, ln, e = (int(x) for x in le)
        failures.append(f"po hd={hd} sp={sp} le={ln*4+e}: "
                        f"{float(a['po'][hd, sp, ln, e]):.6g} vs "
                        f"{float(b['po'][hd, sp, ln, e]):.6g}")
    return {"worst": worst, "verdict": "PASS" if not failures else "FAIL",
            "failures": failures}


ORACLE = {}


def main():
    cases = sys.argv[1:] or sorted(CASES)
    out = {}
    control_problems = []
    for case in cases:
        ORACLE[case] = oracle_case(case)
        arms = {}
        for arm, _, _ in ARMS:
            arms[arm] = check_arm(arm, case)
        stock = arms["stock"]
        out[case] = {
            "case": CASES[case],
            "oracle": {k: ORACLE[case][k] for k in
                       ("w_low", "n_keys", "s_eff", "chunk")},
        }
        for arm, _, _ in ARMS:
            out[case][arm] = {k: arms[arm][k] for k in
                              ("worst_vs_oracle", "verdict", "failures")}
        for arm in POSITIVE + CONTROLS:
            out[case][f"cross_stock_{arm}"] = cross_check(arms[arm], stock,
                                                          ORACLE[case])
        for arm in CONTROLS:
            if case in CONTROL_FAIL_CASES:
                if arms[arm]["verdict"] == "PASS" and \
                        out[case][f"cross_stock_{arm}"]["verdict"] == "PASS":
                    control_problems.append(
                        f"{arm} case {case}: control PASSED (fast path not "
                        f"executed or corruption ineffective)")
        # case C: variants must be bit-identical to stock (else path only)
        if case == "C":
            for arm in POSITIVE:
                w = out[case][f"cross_stock_{arm}"]["worst"]
                if w["pm_abs"] != 0.0 or w["pl_rel"] != 0.0 or \
                        w["po_abs"] != 0.0:
                    control_problems.append(
                        f"case C {arm}: expected bit-identical else path, "
                        f"worst {w}")
        ok = all(arms[a]["verdict"] == "PASS" for a, _, r in ARMS
                 if r == "positive")
        ok = ok and all(out[case][f"cross_stock_{a}"]["verdict"] == "PASS"
                        for a in POSITIVE)
        out[case]["verdict"] = "PASS" if ok else "FAIL"
    verdict = "PASS" if all(out[c]["verdict"] == "PASS" for c in out) \
        and not control_problems else "FAIL"
    out["verdict"] = verdict
    out["control_problems"] = control_problems
    writesafety.safe_write(os.path.join(HERE, "check_result.json"),
              json.dumps(out, indent=1),
              what="swa check-of-check", force="--force" in sys.argv)
    for c in out:
        if c in ("verdict", "control_problems"):
            continue
        o = out[c]
        print(f"case {c} (pos={CASES[c]['pos']}, s_eff="
              f"{o['oracle']['s_eff']}, chunk={o['oracle']['chunk']}): "
              f"verdict {o['verdict']}")
        for arm, _, _ in ARMS:
            print(f"  {arm:<9} vs oracle: {o[arm]['verdict']:<4} "
                  f"worst {o[arm]['worst_vs_oracle']}")
            k = f"cross_stock_{arm}"
            if arm != "stock":
                print(f"  cross stock<->{arm:<7} {o[k]['verdict']:<4} "
                      f"worst {o[k]['worst']}")
        for arm in POSITIVE + CONTROLS:
            for f in o[arm]["failures"][:3]:
                print(f"    {arm} vs oracle: {f}")
            for f in o[f"cross_stock_{arm}"]["failures"][:3]:
                print(f"    cross stock<->{arm}: {f}")
    if control_problems:
        print("CONTROL PROBLEMS (check INVALID):")
        for p in control_problems:
            print("  -", p)
    print("VERDICT:", verdict)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
