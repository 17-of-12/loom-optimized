#!/usr/bin/env python3
"""analyze_ts2_ref.py -- decompose the fp4v ts2.out gate failure into device rounding
vs reference-model artifact.

For the fp4v-L7-identity chain run, this rebuilds (in float64, exactly as the two
kernels do their arithmetic, per their program IR):

  far part  far_reference's contract: log2-domain scores s2 = f16(q*log2e/sqrt(128)) @ k,
            lazy ratchet m (TAU = 8.0 in log2 units, 32-key tiles), far_m = m*ln2,
            far_l = sum(exp2(s2-m)), o_far = f16(exp2(s2-m)) @ v.
  ts2 part  f16(q) @ f16(k) accumulated as f32 (proxied here as an f32-rounded dot),
            post-scaled by f32 0.08838834764831843, plus the rel_bias add.
  merge     exactly as the ts2 kernel merges the staged far part:
            mi = max(far_m, sink, ts2 running max)
            l  = far_l*exp(far_m-mi) + sum(exp(s_t-mi))
            o  = o_far*exp(far_m-mi) + sum(exp(s_t-mi)*v)
            out = (o/l) * sigmoid(gate)

and compares that pipeline-exact model against
  (a) the device's ts2.out buffer, and
  (b) the inherited chain-contract oracle oracle.att_reference (one f64
      natural-domain softmax over the whole key set, every key scored
      f16(q) @ f16(k) * (1/sqrt(128)) in f64).

If (a) is device-rounding-sized and (b) is not, the gate failure is a
reference-model artifact, not a kernel defect. Output: a JSON record written
to --out (default: ../../records/ts2-ref-degeneracy.json).
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_inputs as gi   # noqa: E402
import oracle as orcl     # noqa: E402

F = 128          # far key count (far_end on this fixture)
TAU = 8.0        # far_reference's lazy-ratchet threshold, log2 units
SCALE32 = np.float32(0.08838834764831843)   # ts2's %scale (1/sqrt(128) in f32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", default=os.path.join(HERE, "runs", "chain3",
                                                      "fp4v-L7-identity"))
    ap.add_argument("--kernel-map", default=os.path.join(HERE,
                                                         "kernel-map.fp4v-own.json"))
    ap.add_argument("--out", default=os.path.join(HERE, "..", "..", "records",
                                                  "ts2-ref-degeneracy.json"))
    a = ap.parse_args()

    m = json.load(open(a.kernel_map))
    rec = json.load(open(os.path.join(a.run_dir, "chain3_results.json")))
    if rec.get("program_sha256") != m["program_sha256"]:
        raise SystemExit("run record program sha %s != kernel map %s"
                         % (rec.get("program_sha256"), m["program_sha256"]))
    sh = gi.shape_table(m["program"], kernels=("kv_prep_store", "far", "ts2"),
                        layer=7, page_map="identity", kernel_sym=m["kernels"],
                        expect_sha=m["program_sha256"],
                        layout_scope=m.get("layout_scope"))
    arrays = gi.make_arrays(sh)

    ts2_rundir = rec["stages"]["ts2"]["rundir"]
    far_rundir = rec["stages"]["far"]["rundir"]
    arena = np.frombuffer(open(os.path.join(ts2_rundir, "arena.raw"), "rb").read(),
                          np.uint8)
    k_view, v_view = orcl.reader_planes(arena, sh["pool"], 7, 1104, "i8",
                                        addressing=sh.get("addressing"),
                                        value_model=m.get("value_model"))
    t, D, QH, KVH = sh["tokens"], orcl.D, orcl.QH, orcl.KVH
    kk = k_view.reshape(k_view.shape[0], KVH, D).astype(np.float64)
    vv = v_view.reshape(k_view.shape[0], KVH, D).astype(np.float64)

    q32 = arrays["q"].reshape(t, QH, D)
    rd_ = arrays["r"].reshape(t, QH, 16).astype(np.float64)
    rb = arrays["rel_bias"].reshape(1024, 16)
    sk_ = arrays["sinks"].reshape(t, QH)
    gd_ = arrays["gate"].reshape(t, QH, D)
    pos = np.asarray((arrays.get("pos") if "pos" in arrays
                      else gi.context_pos(sh))).astype(int)

    # ---- far part: log2-domain, f16 pre-scale, lazy ratchet --------------------
    qd_far = (q32 * orcl.LOG2E_OVER_SQRT128).astype(np.float16).astype(np.float64)
    s2 = np.zeros((t, QH, F))
    for kvh in range(KVH):
        for j in range(3):
            s2[:, kvh * 3 + j, :] = qd_far[:, kvh * 3 + j, :] @ kk[:F, kvh].T
    m_lazy = np.full((t, QH), orcl.NEG_BIG)
    for kt in range(0, F, 32):
        tmax = s2[:, :, kt:kt + 32].max(axis=2)
        m_lazy = np.where(tmax > m_lazy + TAU, np.maximum(m_lazy, tmax), m_lazy)
    far_m_all = m_lazy * orcl.LN2
    e2 = np.exp2(s2 - m_lazy[:, :, None])
    far_l_all = e2.sum(axis=2)
    pf = e2.astype(np.float16).astype(np.float64)
    far_o_all = np.zeros((t, QH, D))
    for kvh in range(KVH):
        for j in range(3):
            far_o_all[:, kvh * 3 + j, :] = pf[:, kvh * 3 + j, :] @ vv[:F, kvh]

    # ---- far_m: device buffer vs the f64 model ---------------------------------
    fmr = np.fromfile(os.path.join(far_rundir, "far_m.raw"), np.float32) \
        .astype(np.float64).reshape(t, QH)
    dm = np.abs(fmr - far_m_all)
    ulps = np.array([float(np.spacing(np.float32(x))) for x in m_lazy.reshape(-1)])
    ix = np.unravel_index(dm.argmax(), dm.shape)
    far_m = {
        "max_abs_model": float(dm.max()),
        "worst_at": {"t": int(ix[0]), "qh": int(ix[1]), "m_lazy": float(m_lazy[ix])},
        "dev_over_f32_ulp_of_m_lazy": {"max": float((dm.reshape(-1) / ulps).max()),
                                       "n_gt_1_5": int((dm.reshape(-1) / ulps > 1.5).sum()),
                                       "n_nonzero": int((dm > 0).sum())},
    }

    # ---- ts2 part + merge: the pipeline-exact f64 model -------------------------
    qd_t = q32.astype(np.float16).astype(np.float64)
    got = np.fromfile(os.path.join(ts2_rundir, "out.raw"), np.float32) \
        .astype(np.float64).reshape(t, QH, D)
    model = np.zeros_like(got)
    for tt in range(t):
        p = int(pos[tt])
        for hh in range(QH):
            kv = hh // 3
            jc = np.arange(F, p)
            dot = kk[jc, kv] @ qd_t[tt, hh]
            st = (dot.astype(np.float32) * SCALE32).astype(np.float64)
            dist = p - jc
            sel = (dist >= 0) & (dist < 1024)
            rbi = np.where(sel, dist, 0)
            st = st + np.where(sel,
                               np.einsum("d,kd->k", rd_[tt, hh], rb[rbi]), 0.0)
            mi = max(far_m_all[tt, hh], float(sk_[tt, hh]), float(st.max()))
            wt = np.exp(st - mi)
            l = far_l_all[tt, hh] * np.exp(far_m_all[tt, hh] - mi) + wt.sum()
            o = far_o_all[tt, hh] * np.exp(far_m_all[tt, hh] - mi) + wt @ vv[jc, kv]
            gf = 1.0 / (1.0 + np.exp(-gd_[tt, hh]))
            model[tt, hh] = (o / l) * gf

    r_arrays = dict(arrays)
    r_arrays["k_plane"] = k_view
    r_arrays["v_plane"] = v_view
    expall = orcl.expectations(sh, r_arrays, kinds=("ts2",), chained=True)
    ref = np.asarray(expall[("ts2", "out")], np.float64).reshape(t, QH, D)

    d_model = np.abs(model - got)
    d_ref = np.abs(ref - got)
    ixd = np.unravel_index(d_ref.argmax(), d_ref.shape)

    # ---- per-(t,qh) table: every pair whose ref error exceeds 1e-3 --------------
    er = d_ref.max(axis=2)
    em = d_model.max(axis=2)
    pairs = []
    for (tt, hh) in np.argwhere(er > 1e-3):
        tt, hh = int(tt), int(hh)
        kv = hh // 3
        p = int(pos[tt])
        jc = np.arange(F, p)
        dot = kk[jc, kv] @ qd_t[tt, hh]
        st = (dot.astype(np.float32) * SCALE32).astype(np.float64)
        dist = p - jc
        sel = (dist >= 0) & (dist < 1024)
        rbi = np.where(sel, dist, 0)
        st = st + np.where(sel, np.einsum("d,kd->k", rd_[tt, hh], rb[rbi]), 0.0)
        ref_far = (qd_t[tt, hh] @ kk[:F, kv].T) * np.float64(1.0 / np.sqrt(128))
        fm = float(far_m_all[tt, hh])
        tsm = float(st.max())
        pairs.append({
            "t": tt, "qh": hh, "err_ref": float(er[tt, hh]),
            "err_model": float(em[tt, hh]),
            "gap_far_ts2": abs(fm - tsm),
            "far_m_model": fm, "ts2max_model": tsm,
            "ref_far_max": float(ref_far.max()),
            "far_rounding_shift": fm - float(ref_far.max()),
        })
    pairs.sort(key=lambda r: -r["err_ref"])

    out = {
        "schema": "fp4v-ts2-ref-degeneracy/1",
        "generated_by": "analyze_ts2_ref.py",
        "run_dir": os.path.abspath(a.run_dir),
        "run_record": os.path.join(a.run_dir, "chain3_results.json"),
        "program_sha256": m["program_sha256"],
        "hsaco_sha256": {k: rec["stages"][k]["hsaco_sha256"]
                         for k in ("kv_prep_store", "far", "ts2")
                         if k in rec["stages"]},
        "arena_sha256": rec["stages"]["writer"]["score"]["sha256_writeback"],
        "model": {
            "far": "log2-domain, f16(q*log2e/sqrt128) pre-scale, lazy ratchet TAU=8.0, "
                   "32-key tiles (far_reference contract; IR: far prologue/tail)",
            "ts2": "f16(q)@f16(k) as f32 dot, post-scale f32 0.08838834764831843, "
                   "rel_bias add (IR: ts2 %scale, wmma)",
            "merge": "mi = max(far_m, sink, ts2 running max); l/o rescale at "
                     "exp(far_m - mi) (IR: ts2 staged far merge)",
            "far_m_f32_ulp_check": far_m,
        },
        "ts2_out": {
            "n": int(got.size),
            "max_abs_model_vs_device": float(d_model.max()),
            "max_abs_ref_vs_device": float(d_ref.max()),
            "ref_worst_at": {"t": int(ixd[0]), "qh": int(ixd[1]), "d": int(ixd[2])},
            "n_model_gt_1e-2": int((d_model > 1e-2).sum()),
            "n_ref_gt_1e-2": int((d_ref > 1e-2).sum()),
            "inherited_gate": "max_abs <= 5.0e-3 and n_gt_1e-2 == 0 (chain_metric.THRESH)",
        },
        "degenerate_pairs": pairs,
    }
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(out, open(a.out, "w"), indent=1)
    print("wrote %s" % a.out)
    print("max|model-device|=%.4f  max|ref-device|=%.4f  pairs=%d"
          % (d_model.max(), d_ref.max(), len(pairs)))
    for p in pairs:
        print("  t=%3d qh=%2d  err_ref=%9.4f  err_model=%8.4f  gap=%8.3f  "
              "shift=%+8.3f" % (p["t"], p["qh"], p["err_ref"], p["err_model"],
                                p["gap_far_ts2"], p["far_rounding_shift"]))


if __name__ == "__main__":
    main()
