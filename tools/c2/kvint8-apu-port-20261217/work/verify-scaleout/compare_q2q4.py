#!/usr/bin/env python3
"""Comparator for the q2 (length=2) and q4 (length=4) replay runs — verify lane only.

Why a second comparator: work/l1-reader/compare_q1.py is the campaign's q1 comparator but it is
single-row by construction (load() reshapes pm/pl to (1,24,64) and po to (1,24,64,16,8), its
geometry() hardcodes q1's start=1040 / s_eff / pg0-pg1 rule, and its oracle is q1's). q2 and q4
have no oracle at all, so this script does the two checks that ARE sound for them:

  A. structural (per row, all 24 head-dims x 64 splits, every buffer):
       - no 0x5a5a5a5a init sentinel survives anywhere in pm/pl/po (the kernel wrote the row);
       - every pm/pl value is finite or exactly f32(-3.40282347e38) (the kernel's %neg_inf) —
         a NaN or any other value means the online-softmax accumulator was not built the way the
         IR says it is built.

  B. cross-kernel / cross-oracle on row 0. The q1, q2 and q4 kernels share the launch config, the
     arena recipe and the per-row online softmax (separate %rnm/%rlsc/%rosc accumulators per query
     row), and my q2/q4 fixtures copy row 0's q_in/r_in and the whole arena from the q1 int8
     fixture, so row 0 of a q2 or q4 run must reproduce work/opt2/runs/q1/base/expected.npz row 0.
     Reportable per-buffer deltas (vs the q1 oracle, and q2 row0 vs q4 row0), with the q1
     comparator's tolerances (pm abs 1e-3; pl/po abs 1e-2 + rel 1e-3) plus bit-identity for the
     q2-vs-q4 row comparison. A non-zero q2-vs-q4 delta is a finding about the two kernels, not a
     tooling error, and is printed as a measurement rather than hidden.

Usage: compare_q2q4.py <q2_rundir> <q4_rundir> [--expected PATH] [--json-out DIR]
"""
import argparse
import json
import os
import sys

import numpy as np

NEG_INF = np.float32(-3.40282347e+38)   # the kernel's %neg_inf literal
TOL = {"pm": (1e-3, 0.0), "pl": (1e-2, 1e-3), "po": (1e-2, 1e-3)}


def load(d, tokens):
    """-> dict buffer -> (tokens, 24, 64[, 16, 8]) f32 arrays."""
    out = {}
    for name, shape in (("pm", (tokens, 24, 64)), ("pl", (tokens, 24, 64)),
                        ("po", (tokens, 24, 64, 16, 8))):
        p = os.path.join(d, f"{name}.raw")
        a = np.fromfile(p, dtype="<f4")
        if a.size != int(np.prod(shape)):
            raise SystemExit(f"{p}: {a.size} f32 values, expected {int(np.prod(shape))} "
                             f"(spec geometry mismatch)")
        out[name] = a.reshape(shape)
    return out


def structural(rundir, arts):
    """(sentinel_ok, finite_ok, per-buffer detail) for one arm, read back from the .raw files."""
    det, sent_ok, fin_ok = {}, True, True
    for name, arr in arts.items():
        raw = open(os.path.join(rundir, f"{name}.raw"), "rb").read()
        if b"\x5a\x5a\x5a\x5a" in raw:
            sent_ok = False
            det[name] = "0x5a5a5a5a init sentinel still present"
        vals = np.asarray(arr).reshape(-1)
        n_bad = int((~(np.isfinite(vals) | (vals == NEG_INF))).sum())
        if n_bad:
            fin_ok = False
            det[name] = det.get(name, "") + f"{n_bad} non-finite / non-neg-inf values"
    return sent_ok, fin_ok, det


def cmp_row(got, exp, name, head_slice=slice(None), sp_slice=slice(None)):
    """Deltas + tolerance verdict for one (24,64) or (24,64,16,8) slice pair."""
    g = np.asarray(got, dtype=np.float64)
    e = np.asarray(exp, dtype=np.float64)
    delta = np.abs(g - e)
    abs_tol, rel_tol = TOL[name]
    tol = abs_tol + rel_tol * np.abs(e)
    over = delta > tol
    return {"n": int(delta.size), "max_abs_delta": float(delta.max()),
            "mean_abs_delta": float(delta.mean()), "n_over": int(over.sum()),
            "bit_identical": bool(np.array_equal(np.asarray(got), np.asarray(exp))),
            "first_over": [[int(i), int(j), float(delta[i, j]), float(tol[i, j])]
                           for i, j in zip(*np.where(over))][:5]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("q2_rundir")
    ap.add_argument("q4_rundir")
    ap.add_argument("--expected",
                    default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                         "opt2", "runs", "q1", "base", "expected.npz"))
    ap.add_argument("--json-out", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()

    q2 = load(a.q2_rundir, 2)
    q4 = load(a.q4_rundir, 4)
    exp = np.load(a.expected)                       # q1 oracle: (1,24,64) / (1,24,64,16,8)
    for name in ("pm", "pl", "po"):
        assert exp[name].shape[0] == 1, exp[name].shape

    rep = {"q2_rundir": os.path.abspath(a.q2_rundir), "q4_rundir": os.path.abspath(a.q4_rundir),
           "q1_expected": os.path.abspath(a.expected)}
    lines = ["q2/q4 comparator — work/verify-scaleout/compare_q2q4.py",
             "q2 rundir  : %s" % rep["q2_rundir"],
             "q4 rundir  : %s" % rep["q4_rundir"],
             "q1 expected: %s" % rep["q1_expected"], ""]

    for tag, rundir, arts, tokens in (("q2", a.q2_rundir, q2, 2), ("q4", a.q4_rundir, q4, 4)):
        sent_ok, fin_ok, det = structural(rundir, arts)
        rep[tag] = {"tokens": tokens, "sentinel_ok": sent_ok, "finite_ok": fin_ok,
                    "detail": det, "row0_vs_q1_oracle": {}}
        lines.append("%s (tokens=%d) structural" % (tag.upper(), tokens))
        lines.append("  no 0x5a sentinel residue in pm/pl/po : %s %s"
                     % ("OK" if sent_ok else "FAIL",
                        "; ".join("%s: %s" % kv for kv in det.items()) or "all buffers clean"))
        lines.append("  all values finite or exact %s        : %s"
                     % ("f32(-3.40282347e38)", "OK" if fin_ok else "FAIL"))
        for name, shape in (("pm", (24, 64)), ("pl", (24, 64)), ("po", (24, 64, 16, 8))):
            got = np.asarray(arts[name])[0].reshape(shape)
            expv = np.asarray(exp[name])[0].reshape(shape)
            r = cmp_row(got, expv, name)
            rep[tag]["row0_vs_q1_oracle"][name] = r
            lines.append("  row0 %s vs q1 oracle: max|d|=%.6e mean|d|=%.6e n_over_tol=%d/%d "
                         "bit_identical=%s"
                         % (name, r["max_abs_delta"], r["mean_abs_delta"], r["n_over"], r["n"],
                            r["bit_identical"]))
        lines.append("")

    rep["q2_row0_vs_q4_row0"] = {}
    lines.append("CROSS-KERNEL row 0 (q2 kernel vs q4 kernel, identical q/r row and context)")
    for name, shape in (("pm", (24, 64)), ("pl", (24, 64)), ("po", (24, 64, 16, 8))):
        g2 = np.asarray(q2[name])[0].reshape(shape)
        g4 = np.asarray(q4[name])[0].reshape(shape)
        d = np.abs(g2.astype(np.float64) - g4.astype(np.float64))
        rep["q2_row0_vs_q4_row0"][name] = {
            "max_abs_delta": float(d.max()), "n_diff": int((g2 != g4).sum()), "n": int(g2.size),
            "sha_q2": __import__("hashlib").sha256(g2.tobytes()).hexdigest(),
            "sha_q4": __import__("hashlib").sha256(g4.tobytes()).hexdigest()}
        lines.append("  %-3s max|d|=%.6e  differing=%d/%d  sha(q2)=%s sha(q4)=%s"
                     % (name, d.max(), int((g2 != g4).sum()), g2.size,
                        rep["q2_row0_vs_q4_row0"][name]["sha_q2"][:16],
                        rep["q2_row0_vs_q4_row0"][name]["sha_q4"][:16]))
    lines.append("")
    lines.append("rows 1..N of q2/q4 have no oracle in this campaign (see docstring); they are")
    lines.append("checked structurally only.")

    text = "\n".join(lines) + "\n"
    os.makedirs(a.json_out, exist_ok=True)
    with open(os.path.join(a.json_out, "compare_q2q4.json"), "w") as fh:
        json.dump(rep, fh, indent=1, sort_keys=True)
    with open(os.path.join(a.json_out, "COMPARE-q2q4.txt"), "w") as fh:
        fh.write(text)
    print(text)


if __name__ == "__main__":
    main()
