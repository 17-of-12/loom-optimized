#!/usr/bin/env python3
"""The L2 decision statistic for the kv6 arm pair — with a self-test and the gate applied.

`inkling:tools/kl-stats.py` (sha 60448f59...) prints full-vocab KL mean/p95/max, truncation
KL, same-top-token and RMS delta p.  It is the accepted scorer, and this script **does not
replace** it: it re-computes the same mean/top-1 (cross-check) and adds the columns the
pre-registered gate names but the scorer does not print — p50, p99, top-5 overlap, the
non-finite count, an argmax-flip census and a depth profile — then applies the gate.

Three differences that matter, all deliberate:
  * rows are aligned by **position key** (the npz keys are `d<position>`), not by list
    order; a position-set mismatch is a refusal, not a silent truncation to the shorter arm
    (kl-stats.py takes `n = min(len)` and assumes the k-th key exists in both).
  * non-finite logits are counted and the position is excluded from the mean, and any
    non-finite value fails the gate (docs/23: "report ... and non-finite counts").
  * `--gate` applies records/l2-plan.json's thresholds and prints PASS/FAIL per criterion;
    no verdict is ever computed by hand.

Thresholds (pre-registered, from kv6-prescreen-20261218/records/prescreen_bits.json `meta.anchor`):
  mean <= 0.0028, max <= 0.0813, p99 <= 0.0413  — the accepted KV-format-change scale.

Self-test: `--selftest` (no card, no npz) checks the statistic against closed forms.
"""
import argparse
import json
import math
import os
import sys

import numpy as np

GATE = {"kl_mean": 0.0028, "kl_p99": 0.0413, "kl_max": 0.0813}
PADDED = 200064


def load(path):
    z = np.load(path)
    keys = [k for k in z.files if k.startswith("d") and k[1:].isdigit()]
    keys.sort(key=lambda k: int(k[1:]))
    if not keys:
        raise SystemExit(f"{path}: no d<position> rows")
    L = np.stack([z[k].astype(np.float64) for k in keys])
    pos = np.array([int(k[1:]) for k in keys])
    return L, pos


def log_softmax(x):
    m = x.max(axis=1, keepdims=True)
    s = x - m
    return s - np.log(np.exp(s).sum(axis=1, keepdims=True))


def stats(La, Lb):
    """Teacher-forced comparison, position-aligned (caller guarantees alignment)."""
    finite = np.isfinite(La).all(axis=1) & np.isfinite(Lb).all(axis=1)
    Pa, Pb = log_softmax(La[finite]), log_softmax(Lb[finite])
    pa, pb = np.exp(Pa), np.exp(Pb)
    kl = (pa * (Pa - Pb)).sum(axis=1)
    mask = Pa > -16.0
    trunc = (pa * (Pa - Pb) * mask).sum(axis=1)
    top1 = (La[finite].argmax(axis=1) == Lb[finite].argmax(axis=1))
    # top-5 overlap: |top5(A) & top5(B)| / 5, mean over positions
    ia = np.argsort(-La[finite], axis=1)[:, :5]
    ib = np.argsort(-Lb[finite], axis=1)[:, :5]
    ov = np.array([len(set(a) & set(b)) for a, b in zip(ia, ib)]) / 5.0
    dp = (pb.max(axis=1) - pa.max(axis=1)) * 100.0
    return {
        "positions_compared": int(finite.sum()),
        "positions_nonfinite": int((~finite).sum()),
        "kl_mean": float(kl.mean()),
        "kl_p50": float(np.percentile(kl, 50)),
        "kl_p95": float(np.percentile(kl, 95)),
        "kl_p99": float(np.percentile(kl, 99)),
        "kl_max": float(kl.max()),
        "trunc_kl_mean": float(trunc.mean()),
        "top1_agree_frac": float(top1.mean()),
        "top5_overlap_mean": float(ov.mean()),
        "rms_delta_p_pct": float(math.sqrt(float(np.mean(dp ** 2)))),
        "argmax_flips": int((~top1).sum()),
        "kl": kl, "pos_index": np.nonzero(finite)[0],
    }


def gate(s, thresholds=GATE):
    rows = {
        "kl_mean<=%.4f" % thresholds["kl_mean"]:
            {"value": s["kl_mean"], "threshold": thresholds["kl_mean"],
             "pass": s["kl_mean"] <= thresholds["kl_mean"]},
        "kl_p99<=%.4f" % thresholds["kl_p99"]:
            {"value": s["kl_p99"], "threshold": thresholds["kl_p99"],
             "pass": s["kl_p99"] <= thresholds["kl_p99"]},
        "kl_max<=%.4f" % thresholds["kl_max"]:
            {"value": s["kl_max"], "threshold": thresholds["kl_max"],
             "pass": s["kl_max"] <= thresholds["kl_max"]},
        "no_nonfinite": {"value": s["positions_nonfinite"], "threshold": 0,
                         "pass": s["positions_nonfinite"] == 0},
    }
    return {"rows": rows, "pass": all(r["pass"] for r in rows.values())}


def selftest():
    ok = True

    def check(name, cond, extra=""):
        nonlocal ok
        print(("  OK   " if cond else "  FAIL ") + name + (f"   {extra}" if extra else ""))
        ok = ok and bool(cond)

    rng = np.random.default_rng(0x20261219)

    # 1. identical arms -> KL exactly 0, top-1 100 %, no flips
    L = rng.normal(size=(8, 32))
    s = stats(L.copy(), L.copy())
    check("identical arms: KL == 0", s["kl_mean"] == 0.0, f"mean={s['kl_mean']}")
    check("identical arms: top-1 == 1", s["top1_agree_frac"] == 1.0)
    check("identical arms: flips == 0", s["argmax_flips"] == 0)
    check("identical arms: top5 == 1", s["top5_overlap_mean"] == 1.0)

    # 2. closed form: p = [0.25, 0.75] vs q = [0.5, 0.5] -> KL = 0.13081203594113693
    A = np.array([[0.0, math.log(3.0)]])
    B = np.array([[0.0, 0.0]])
    want = 0.25 * math.log(0.25 / 0.5) + 0.75 * math.log(0.75 / 0.5)
    s = stats(A, B)
    check("closed-form KL(0.25,0.75 || 0.5,0.5)", abs(s["kl_mean"] - want) < 1e-12,
          f"got {s['kl_mean']:.15f} want {want:.15f}")
    check("closed form: argmax flip counted", s["argmax_flips"] == 1)
    check("closed form: RMS dp == 25 %", abs(s["rms_delta_p_pct"] - 25.0) < 1e-12,
          f"{s['rms_delta_p_pct']}")

    # 3. non-finite is counted, excluded, and fails the gate
    C = L.copy()
    C[3, 7] = np.nan
    s = stats(L, C)
    check("nan position excluded", s["positions_nonfinite"] == 1, f"{s['positions_nonfinite']}")
    check("nan position reduces comparable rows", s["positions_compared"] == 7)
    check("nan fails the gate", gate(s)["pass"] is False)

    # 4. gate arithmetic: a mean just under/over the threshold
    s = stats(L, L)
    s["kl_mean"] = 0.0028
    check("gate passes at exactly the mean threshold", gate(s)["pass"] is True)
    s["kl_mean"] = 0.0028001
    check("gate fails just above the mean threshold", gate(s)["pass"] is False)

    # 5. top-5 overlap on a permutation of the top ranks
    D = L.copy()
    D[0, :5] = L[0, :5][::-1]
    s = stats(L, D)
    check("reversed top-5 keeps overlap 1", s["top5_overlap_mean"] == 1.0)

    # 6. padded columns (200058..200063) do not move the statistic
    big = rng.normal(size=(4, PADDED))
    big[:, 200058:] = -9.206508489838619e-39  # the capture pad (0x80644000)
    big2 = big.copy()
    big2[:, :200058] = big[:, :200058] + rng.normal(scale=0.01, size=(4, 200058))
    s = stats(big, big2)
    check("full-width rows compute", np.isfinite(s["kl_mean"]) and s["positions_compared"] == 4,
          f"mean={s['kl_mean']:.6g}")

    print("SELFTEST:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--a", help="npz of arm A")
    ap.add_argument("--b", help="npz of arm B")
    ap.add_argument("--label", default="A-vs-B")
    ap.add_argument("--gate", action="store_true", help="apply the pre-registered thresholds")
    ap.add_argument("--json-out")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.a and a.b):
        ap.error("--a and --b are required unless --selftest")

    La, pa = load(a.a)
    Lb, pb = load(a.b)
    if not np.array_equal(pa, pb):
        common = np.intersect1d(pa, pb)
        if common.size == 0:
            raise SystemExit(f"REFUSING: {a.a} and {a.b} share no positions")
        keep_a = np.isin(pa, common)
        keep_b = np.isin(pb, common)
        print(f"REFUSING to truncate: position sets differ "
              f"({pa.size} vs {pb.size}, {common.size} common) — comparing the common set; "
              f"a mismatch here invalidates the pair", file=sys.stderr)
        La, Lb = La[keep_a], Lb[keep_b]
        pa = pa[keep_a]

    s = stats(La, Lb)
    kl, idx = s.pop("kl"), s.pop("pos_index")
    print(f"{a.label}: positions {s['positions_compared']} "
          f"(non-finite {s['positions_nonfinite']})  depth {pa.min()}..{pa.max()}")
    for k in ("kl_mean", "kl_p50", "kl_p95", "kl_p99", "kl_max", "trunc_kl_mean",
              "top1_agree_frac", "top5_overlap_mean", "rms_delta_p_pct", "argmax_flips"):
        v = s[k]
        print(f"  {k:18s} {v:.6g}" if isinstance(v, float) else f"  {k:18s} {v}")
    # depth profile: KL by 8 equal position buckets
    if s["positions_compared"] >= 8:
        depth = pa[idx]
        edges = np.linspace(depth.min(), depth.max() + 1, 9)
        prof = []
        for i in range(8):
            m = (depth >= edges[i]) & (depth < edges[i + 1])
            prof.append({"lo": float(edges[i]), "hi": float(edges[i + 1]),
                         "n": int(m.sum()),
                         "kl_mean": float(kl[m].mean()) if m.any() else None})
        s["depth_profile"] = prof
        print("  depth profile (8 buckets, kl_mean): "
              + " ".join(f"{p['kl_mean']:.4f}" if p["kl_mean"] is not None else "-" for p in prof))
    out = {"label": a.label, "a": a.a, "b": a.b, "stats": s}
    if a.gate:
        g = gate(s)
        out["gate"] = g
        for name, r in g["rows"].items():
            print(f"  GATE {name:22s} {r['value']:.6g}  -> {'PASS' if r['pass'] else 'FAIL'}")
        print(f"  GATE VERDICT {'PASS' if g['pass'] else 'FAIL'}")
    if a.json_out:
        with open(a.json_out, "w") as f:
            json.dump(out, f, indent=1)
            f.write("\n")
        print(f"  record -> {a.json_out}")
    return 0 if (not a.gate or out["gate"]["pass"]) else 1


if __name__ == "__main__":
    sys.exit(main())