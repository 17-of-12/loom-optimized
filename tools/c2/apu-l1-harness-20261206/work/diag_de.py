#!/usr/bin/env python3
"""diag_de.py -- (D) f16-P-oracle diagnostic and (E) device-vs-device deltas.

Promoted from the /tmp/q4-l1 prototype (sha256 ca63ca00...) on 2026-12-07; same
computations, paths from chain_metric, run directories overridable.

D: rescore a reader's output against att_reference WITH the documented device
   rounding (P -> f16 before the PV mma) as well as against the plain f64 host
   oracle. If the residual is that term, the error sits in the f16-P rounding class
   (relative error <= 2^-10) -- the class the ts2 threshold's margin was calibrated
   against. This is the evidence that `n_exact` ~1% is a rounding fingerprint, not a
   defect (REPORT3/REPORT4 addenda).
E: max |arm_A_buffer - arm_B_buffer| per stage -- whether one arm's device outputs
   moved against another's, and by how much relative to the gate's rounding class.

Usage:
  python3 diag_de.py                        # the prototype's defaults (deployed vs rebase)
  python3 diag_de.py --arm-a DIR --arm-b DIR [--stage far|ts2]
"""
import argparse
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import chain_metric as cm   # noqa: E402
import gen_inputs as gi     # noqa: E402
import oracle as orcl       # noqa: E402

RUNS = os.path.join(HERE, "runs", "chain3")


def stage_dirs(arm_dir):
    far = os.path.join(arm_dir, "gfx1151", "far_far")
    ts2 = os.path.join(arm_dir, "gfx1151", "ts2_ts2")
    return far, ts2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm-a", default=os.path.join(RUNS, "deployed-L7-identity"))
    ap.add_argument("--arm-b", default=os.path.join(RUNS, "rebase-fp8-L7-identity"))
    ap.add_argument("--stage", default=None, choices=["far", "ts2"])
    a = ap.parse_args()

    far_a, ts2_a = stage_dirs(a.arm_a)
    arena_wb = open(os.path.join(ts2_a, "arena.raw"), "rb").read() \
        if os.path.isfile(os.path.join(ts2_a, "arena.raw")) else None
    if arena_wb is None:  # the writer's writeback lives in the writer rundir
        arena_wb = open(os.path.join(a.arm_a, "gfx1151", "kv_prep_store_writer",
                                     "arena.raw"), "rb").read()
    print("oracle arena sha256:", cm.sha(arena_wb))

    # ---- D: the rounding class of the reference arm's ts2 residual ----------------
    inp = cm.load_inputs(ts2_a, full=True)
    page_map = np.asarray(inp["origins"])[10:10 + cm.BLOCKS]
    k, v = orcl.reader_planes(arena_wb, cm.POOL, 7, cm.PB_FP8, "f8E4M3")
    pos = gi.context_pos({"tokens": cm.T, "context": cm.CTX}).astype(np.int32)
    got, _ = cm.rd(ts2_a, "out", np.float32)
    base = orcl.att_reference(inp["q"], inp["r"], inp["rb"], inp["sinks"], inp["gate"],
                              k, v, cm.T, pos, page_map=page_map).reshape(cm.T, -1)
    f16p = cm.att_reference_f16P(inp["q"], inp["r"], inp["rb"], inp["sinks"],
                                 inp["gate"], k, v, cm.T, pos,
                                 page_map).reshape(cm.T, -1)
    print("D: %s ts2 out vs oracles (n=%d)" % (os.path.basename(a.arm_a), got.size))
    for name, exp in (("host f64 oracle (as recorded)", base),
                      ("oracle + f16-P truncation", f16p)):
        row = cm.dist_rows(got, exp)
        print("  %-32s exact=%6d <=1ulp=%6d <=1e-3=%6d >1e-2=%d max_abs=%.4g "
              "med_rel=%.2e <=2^-10=%6d" % (name, row["n_exact"], row["n_le_1_f32ulp"],
                                            row["n_le_1e-3"], row["n_over_1e-2"],
                                            row["max_abs"], row["med_rel"],
                                            row["n_rel_le_2m10"]))
    e64 = np.asarray(base, np.float64).ravel()
    g64 = np.asarray(got, np.float64).ravel()
    rel = np.abs(g64 - e64) / np.maximum(np.abs(e64), 1e-30)
    edges = [0, 2 ** -12, 2 ** -11, 2 ** -10, 2 ** -9, 2 ** -8, 2 ** -6, 1e9]
    print("  rel-err histogram (denominator max(|e|,1e-30)):")
    for lo, hi in zip(edges[:-1], edges[1:]):
        print("    [%8.1e, %8.1e): %7d" % (lo, hi, int(((rel >= lo) & (rel < hi)).sum())))

    # ---- E: arm A vs arm B, device-vs-device --------------------------------------
    far_b, ts2_b = stage_dirs(a.arm_b)
    stages = (("far", far_a, far_b), ("ts2", ts2_a, ts2_b))
    if a.stage:
        stages = tuple(s for s in stages if s[0] == a.stage)
    print("\nE: %s vs %s, device-vs-device" % (os.path.basename(a.arm_a),
                                               os.path.basename(a.arm_b)))
    for stage, d1, d2 in stages:
        for name in (("out", "far_m", "far_l", "far_end") if stage == "far" else ("out",)):
            dt = np.int32 if name == "far_end" else np.float32
            x, rx = cm.rd(d1, name, dt)
            y, ry = cm.rd(d2, name, dt)
            d = np.abs(x.astype(np.float64) - y.astype(np.float64))
            print("  %s %-8s sha_a=%s sha_b=%s identical=%s max_abs_delta=%.4g "
                  "mean=%.3g n_gt_1e-3=%d n_gt_1e-2=%d"
                  % (stage, name, cm.sha(rx)[:12], cm.sha(ry)[:12],
                     cm.sha(rx) == cm.sha(ry), d.max(), d.mean(),
                     int((d > 1e-3).sum()), int((d > 1e-2).sum())))


if __name__ == "__main__":
    main()
