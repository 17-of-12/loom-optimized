#!/usr/bin/env python3
"""chain_metric.py -- the corrected L1 chain metric: error distributions against the
chain-contract oracle, and the thresholds that turn them into verdicts.

Promoted from the /tmp/q4-l1 prototype (chain-gate.py sha256 913fd366...; rescore.py
sha256 89d28176..., diag_de.py sha256 ca63ca00...) on 2026-12-07. The prototype and
this file carry the SAME thresholds and the SAME metric definitions; this one lives in
the harness tree, takes paths from its own location, and parameterises the layer.

Why a threshold gate and not `n_exact`
--------------------------------------
The harness records `n_exact` (bit-equality of the device buffer against an f64 host
oracle). That number is a rounding fingerprint, not a correctness verdict: a correct
kernel that rounds differently than the f64 reference scores ~1% (the deployed chain's
ts2.out: 3,768/393,216 exact), and the known-bad variant scores 100% when compared
against its OWN zero model (its readers view bytes the writer never wrote, and the
zero model says exactly that). Read as a match-rate, the metric is INVERTED for the
controls. The corrected metric compares the same device buffers against the
chain-contract oracle -- what the readers must output if they see the writer's stored
K/V -- and buckets the error (max_abs, tail counts, NaN pattern, ulp classes) against
thresholds calibrated on the controls (margins in THRESH's comments below).

The chain contract (rescore.py's words, kept): the expectations are what the readers
must output IF they see the writer's stored K/V (the writeback arena at fp8 geometry),
whatever arena was actually handed to them. An arm whose readers address elsewhere
(the f16 layout split) fails this by construction -- that is the discrimination the
gate exists for.

Scope: the chain shape this harness runs (tokens 128, context 1280, pool 1280);
layer is a parameter (the calibrated controls are layer 7).
"""
import hashlib
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_inputs as gi   # noqa: E402
import oracle as orcl     # noqa: E402

# The chain shape (chain3.py defaults; the gate refuses any other record).
T, CTX, POOL, BLOCKS = 128, 1280, 1280, 80
PB_FP8 = 1024

# The deployed writer's writeback arena at layer 7, fp8 geometry -- the reference
# instantiation of the chain contract. Provenance: runs/chain3/deployed-L7-identity/
# chain3_results.json stages.writer.score.sha256_writeback, and REPORT3 ("writeback
# sha256 == expected sha256", 20,971,520/20,971,520 bytes exact). The gate scores each
# arm against the arm's OWN writeback (the chain contract is internal to the arm) and
# reports whether it equals this reference; the writer leg pins the writeback to the
# host model independently.
DEPLOYED_WRITEBACK_SHA = "f9bc4af6221a581d220089d6182fef8fc573bff283a026aea095ef389551878a"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def rd(rundir, name, dtype):
    raw = open(os.path.join(rundir, name + ".raw"), "rb").read()
    return np.frombuffer(raw, dtype=dtype), raw


def load_inputs(rundir, full=False):
    q, _ = rd(rundir, "q", np.float32)
    info, _ = rd(rundir, "info", np.int32)
    info = info.reshape(T, 4)
    tiles, _ = rd(rundir, "tiles", np.int32)
    origins, _ = rd(rundir, "origins", np.int32)
    d = dict(q=q, info=info, tiles=tiles, origins=origins)
    if full:
        r, _ = rd(rundir, "r", np.float32)
        rb, _ = rd(rundir, "rel_bias", np.float32)
        rb = rb.reshape(1024, 16)
        sinks, _ = rd(rundir, "sinks", np.float32)
        gate, _ = rd(rundir, "gate", np.float32)
        d.update(r=r, rb=rb, sinks=sinks, gate=gate)
    return d


def chain_expectations(arena_for_oracle, inp, layer=7):
    """The chain-contract expectations: what the readers must output if they see the
    writer's stored K/V (the writeback arena at fp8 geometry), whatever arena was
    actually handed to them."""
    page_map = np.asarray(inp["origins"])[10:10 + BLOCKS]
    k, v = orcl.reader_planes(arena_for_oracle, POOL, layer, PB_FP8, "f8E4M3")
    far_end, covered = orcl.run_F_model(inp["info"], inp["tiles"], T)
    far_m, far_l, fo = orcl.far_reference(inp["q"], k, v, page_map, far_end, T)
    pos = gi.context_pos({"tokens": T, "context": CTX}).astype(np.int32)
    att = orcl.att_reference(inp["q"], inp["r"], inp["rb"], inp["sinks"],
                             inp["gate"], k, v, T, pos, page_map=page_map,
                             far_end=far_end)
    return {"far": {"out": fo.reshape(T, -1), "far_m": far_m.reshape(T, -1),
                    "far_l": far_l.reshape(T, -1), "far_end": far_end},
            "ts2": {"out": att.reshape(T, -1)},
            "_k": k, "_v": v, "_far_end": far_end, "_covered": covered}


def att_reference_f16P(q, r, rb, sinks, gate, k_f16, v_f16, t, pos, page_map):
    """att_reference but with the documented device rounding applied: P truncated to
    f16 before the PV product (oracle.py docstring: 'P->f16 truncation before the PV
    mma'). Diagnostic only -- tells us whether the residual is that term."""
    ctx = k_f16.shape[0]
    D_, QH = 128, 24
    SCALE = 1.0 / np.sqrt(D_)
    NEG_BIG = -3.0e38
    qd = q.reshape(t, QH, D_).astype(np.float16).astype(np.float64)
    rd_ = r.reshape(t, QH, 16).astype(np.float64)
    sk = sinks.reshape(t, QH).astype(np.float64)
    gd = gate.reshape(t, QH, D_).astype(np.float64)
    kk = k_f16.reshape(ctx, 8, D_).astype(np.float64)
    vv = v_f16.reshape(ctx, 8, D_).astype(np.float64)
    rows_of = lambda kp: int(page_map[kp // 16]) * 16 + kp % 16  # noqa: E731
    out = np.zeros((t, QH, D_), np.float64)
    p = np.asarray(pos).reshape(t, 1).astype(np.int64)
    for h in range(QH):
        kv = h // 3
        m = sk[:, h].copy()[:, None]
        l = np.ones((t, 1))
        o = np.zeros((t, D_))
        je = ctx
        jc = np.arange(0, je)
        krows = np.array([rows_of(int(x)) for x in jc])
        sc = (qd[:, h] @ kk[krows, kv].T) * SCALE
        dist = p - jc
        sel = (dist >= 0) & (dist < 1024)
        if sel.any():
            rbi = np.where(sel, dist, 0)
            sc = sc + np.where(sel, np.einsum("cd,ckd->ck", rd_[:, h], rb[rbi]), 0.0)
        sc = np.where(jc[None, :] <= p, sc, NEG_BIG)
        m_new = np.maximum(m, sc.max(axis=1, keepdims=True))
        alpha = np.exp(m - m_new)
        ec = np.exp(sc - m_new)
        l = l * alpha + ec.sum(axis=1, keepdims=True)
        o = o * alpha + ec.astype(np.float16).astype(np.float64) @ vv[krows, kv]
        m = m_new
        out[:, h] = (o / l) * (1.0 / (1.0 + np.exp(-gd[:, h])))
    return out.astype(np.float32)


def dist_rows(a, e):
    """Error distribution of device array `a` against oracle `e` (both f32 buffers)."""
    a64 = np.asarray(a, np.float64).ravel()
    e64 = np.asarray(e, np.float64).ravel()
    assert a64.shape == e64.shape, (a64.shape, e64.shape)
    nan_e, nan_a = np.isnan(e64), np.isnan(a64)
    m = ~nan_e & ~nan_a
    d = np.abs(a64[m] - e64[m])
    ae = np.abs(e64[m])
    # f32-granularity ulp (the device buffers are f32): spacing OF the f32 value,
    # computed in f32 and only then widened (spacing(f64(x)) would be the f64 ulp)
    sp = np.spacing(ae.astype(np.float32)).astype(np.float64)
    rel = d / np.maximum(ae, 1e-30)
    row = {
        "n": int(a64.size),
        "n_exact": int((a64 == e64).sum()),                    # reproduces compare()
        "n_expected_nan": int(nan_e.sum()),
        "n_got_nan_where_expected_number": int((nan_a & ~nan_e).sum()),
        "n_got_number_where_expected_nan": int((~nan_a & nan_e).sum()),
        "max_abs": float(d.max()) if d.size else 0.0,
        "mean_abs": float(d.mean()) if d.size else 0.0,
        "max_rel": float((d / np.maximum(ae, 1e-6)).max()) if d.size else 0.0,
        "n_over_1e-3": int((d > 1e-3).sum()),
        "n_over_1e-2": int((d > 1e-2).sum()),
        "n_le_1_f32ulp": int((d <= sp).sum()),
        "n_le_2_f32ulp": int((d <= 2 * sp).sum()),
        "n_le_8_f32ulp": int((d <= 8 * sp).sum()),
        "n_le_4096_f32ulp": int((d <= 4096 * sp).sum()),
        "n_le_1e-3": int((d <= 1e-3).sum()),
        "n_le_1e-2": int((d <= 1e-2).sum()),
        "n_gt_1e-2": int((d > 1e-2).sum()),
        "n_gt_1e-1": int((d > 1e-1).sum()),
        "n_gt_1": int((d > 1.0).sum()),
        "n_rel_gt_half": int(((d > 0.5 * ae) & (ae > 1e-4)).sum()),
        "med_rel": float(np.median(rel)) if rel.size else 0.0,
        "p99_rel": float(np.percentile(rel, 99)) if rel.size else 0.0,
        "n_rel_le_2m10": int((rel <= 2.0 ** -10).sum()),       # f16-P truncation class
        "n_rel_le_2m9": int((rel <= 2.0 ** -9).sum()),
    }
    return row


def per_head_maxabs(a, e, qh=24, d=128):
    """Max abs error per output head -- a misalignment would concentrate in heads/dims."""
    a64 = np.asarray(a, np.float64).ravel()[: T * qh * d].reshape(T, qh, d)
    e64 = np.asarray(e, np.float64).ravel()[: T * qh * d].reshape(T, qh, d)
    dd = np.abs(a64 - e64).max(axis=(0, 2))
    return dd


# ------------------------------------------------------------------ thresholds
# Calibrated on the two controls (prototype 913fd366, margins as measured there):
#   ts2.out  <= 5.0e-3 : good arms 8.12e-4 / 8.43e-4 (5.9-6.2x margin); known-bad
#                        layout split 3.079 (616x over). n_gt_1e-2 == 0: good arms
#                        have 0 elements over 1e-2; the split has 374,100.
#   far.out  <= 5.0e-2 : good 1.466e-2 (3.4x); known-bad 508.1 (10,000x over).
#   far_m    <= 1.0e-3 : good 3.815e-6 (262x); known-bad 15.96.
#   far_l    <= 1.0e-2 : good 5.493e-4 (18x); known-bad 695.1.
#   far_end  integral-exact (an integer key-domain result; no rounding class).
#   NaN pattern clean both ways (a number where NaN is expected, NaN where a number
#   is expected, are both verdict failures regardless of magnitude).
#   writer byte-exact (n_exact == n against the host model's expected arena) -- the
#   writer leg is the one place bit-equality IS the right metric (bytes of e4m3).
# Do NOT retune these to make an arm pass; a failing arm is a finding.
#
# AND THE CALIBRATION IS A DRAW, NOT A PIPELINE (ts2-oracle lane, 2026-12-09):
# the margins above were measured on the FP8 DRAW only (CALIBRATION_DRAW below),
# where the arena's e4m3 values cap the scores at ~500 and one f32 ulp is ~6e-5.
# The fp4v draw's e8m0 scale bytes make scores ~1e4, where one f32 ulp is 1-2e-3,
# and its device-rounding floor sits above these margins even against the
# pipeline-exact oracle -- so these thresholds must not be applied to a record
# that is not this draw: draw_check() refuses that by name instead of producing
# an out-of-calibration verdict. The fp4v ts2.out "156.16 failure" was exactly
# this situation plus a reference that scored the wrong quantity
# (tools/c2/apu-kv-fp4v-20261209/records/ts2-ref-degeneracy.json).
THRESH = {
    ("far", "out"):     {"max_abs": 5.0e-2},
    ("far", "far_m"):   {"max_abs": 1.0e-3},
    ("far", "far_l"):   {"max_abs": 1.0e-2},
    ("far", "far_end"): {"exact": True},
    ("ts2", "out"):     {"max_abs": 5.0e-3, "n_gt_1e-2": 0},
}

# The draw THRESH was calibrated on, named. The two fp8 controls (ts2.out 8.12e-4 /
# 8.43e-4) are two runs of this one draw: the unmodified fp8 program
# (rebase-fp8-honest, layer 7, identity page map, tokens 128 / context 1280 / pool
# 1280) with the deployed writer's writeback (DEPLOYED_WRITEBACK_SHA). A draw is
# identified by (program, writer writeback, chain shape) -- the arena base (the
# random context rows the far leg reads) is fixture-seeded, so the same program +
# fixture IS the same draw.
CALIBRATION_DRAW = {
    "name": "rebase-fp8-honest-L7-identity (fp8 draw)",
    "program_sha256": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
    "writeback_sha256": DEPLOYED_WRITEBACK_SHA,
    "layer": 7,
    "tokens": T, "context": CTX, "pool": POOL,
}


def draw_identity(record):
    """The draw a chain3 run record belongs to: the program it ran, the arena its
    writer left, and the chain shape. This is what 'which draw' means for a record
    -- the scored raws are a function of exactly these."""
    w = record.get("stages", {}).get("writer", {}).get("score", {})
    shp = record.get("shape", {})
    return {
        "name": record.get("target") or "deployed",
        "program_sha256": record.get("program_sha256"),
        "writeback_sha256": w.get("sha256_writeback"),
        "layer": record.get("layer"),
        "tokens": shp.get("tokens"), "context": shp.get("context"),
        "pool": shp.get("pool"),
    }


def draw_check(record):
    """The calibration-draw gate. None when the record IS the calibration draw
    (scoring it at THRESH is in calibration); otherwise a named refusal string.
    An out-of-draw record is refused, not verdicted: a THRESH verdict on it would
    be a number outside the calibration's scope (see THRESH's draw note), and
    'does the arm pass' is not answerable at these thresholds either way."""
    d = draw_identity(record)
    mismatches = []
    for k in ("program_sha256", "writeback_sha256", "layer", "tokens", "context", "pool"):
        if d.get(k) != CALIBRATION_DRAW.get(k):
            mismatches.append("%s=%r (calibration: %r)"
                              % (k, d.get(k), CALIBRATION_DRAW.get(k)))
    if not mismatches:
        return None
    return ("REFUSE: CALIBRATION_DRAW_MISMATCH: record is draw %s but THRESH is "
            "calibrated on %s; out of calibration, no verdict at THRESH. Mismatched: %s"
            % (d.get("name"), CALIBRATION_DRAW["name"], "; ".join(mismatches)))


def verdict_one(stage, name, row):
    th = THRESH[(stage, name)]
    why = []
    if th.get("exact"):
        if row["n_exact"] != row["n"]:
            why.append("far_end not integral-exact (%d/%d)" % (row["n_exact"], row["n"]))
    else:
        if row["max_abs"] > th["max_abs"]:
            why.append("max_abs %.6g > %.6g" % (row["max_abs"], th["max_abs"]))
        if th.get("n_gt_1e-2") is not None and row["n_gt_1e-2"] > th["n_gt_1e-2"]:
            why.append("n_gt_1e-2 %d > %d" % (row["n_gt_1e-2"], th["n_gt_1e-2"]))
        if row["n_got_nan_where_expected_number"] or row["n_got_number_where_expected_nan"]:
            why.append("NaN pattern mismatch (%d, %d)"
                       % (row["n_got_nan_where_expected_number"],
                          row["n_got_number_where_expected_nan"]))
    return ("ACCEPT" if not why else "REFUSE: " + "; ".join(why))


def fidelity(recorded_rows, my_rows):
    """Compare recomputed rows against the recorded chain3 scores, field by field.
    Used by the gate as a record-consistency check: the record and a recompute from
    the same .raw buffers must agree, or the record is not trustworthy."""
    bad = []
    for rec in recorded_rows:
        name = rec.get("buffer")
        mine = my_rows.get(name)
        if mine is None:
            bad.append("%s: missing in recompute" % name)
            continue
        for f in ("n", "n_exact", "n_expected_nan", "n_got_nan_where_expected_number",
                  "n_got_number_where_expected_nan"):
            if rec.get(f) != mine.get(f):
                bad.append("%s.%s recorded=%r mine=%r" % (name, f, rec.get(f), mine.get(f)))
        for f in ("max_abs", "mean_abs", "max_rel", "n_over_1e-3", "n_over_1e-2"):
            r, m = rec.get(f), mine.get(f)
            if r is None or m is None:
                continue
            if f.startswith("n_"):
                if int(r) != int(m):
                    bad.append("%s.%s recorded=%r mine=%r" % (name, f, r, m))
            elif np.isfinite(r) and np.isfinite(m):
                if abs(float(r) - float(m)) > 1e-12 * max(1.0, abs(float(r))):
                    bad.append("%s.%s recorded=%r mine=%r" % (name, f, r, m))
    return bad
