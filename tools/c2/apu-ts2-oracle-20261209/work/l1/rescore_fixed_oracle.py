#!/usr/bin/env python3
"""rescore_fixed_oracle.py -- re-score the two recorded chain runs against the
FIXED (rev-4, staged-pipeline) oracle, on CPU, from the saved run raws.

Arms:
  fp8  rebase-fp8-honest-L7-identity-copy  -- the calibration draw (the unmodified
       fp8 program, the deployed writer's writeback). Proves the oracle fix did not
       move the draw THRESH was calibrated on.
  fp4v fp4v-L7-identity-copy               -- the fp4 value-path arm whose ts2.out
       the inherited rev-2 att_reference scored at 156.16 (the adjudicated
       reference artifact).

For each arm this recomputes, from the run's OWN raws (writer writeback arena +
stage inputs + stage outputs), the chain3 scoring path with the fixed oracle:
  k/v   reader_planes(arena, ...) -- the reader's own decode (fp8 e4m3 / fp4 record)
  exp   oracle.expectations(sh, ..., kinds=("far", "ts2"), chained=True)
        (rev-4 att_reference: the staged far part + ts2 leg, the kernel's arithmetic)
  score each buffer with oracle.compare (chain3's scorer)
and then:
  - the calibration-draw gate (chain_metric.draw_check): a verdict at THRESH is
    issued ONLY for the calibration draw; any other draw is refused by name
    (out of calibration -- no verdict either way),
  - the diagnostic rows (dist_rows) are always reported,
  - for the fp4v arm, the rev-2 all-keys oracle is also recomputed so the record
    shows the old quantity and the new one side by side.

Output: one JSON record per arm under --out (default ../../records/), plus a
summary on stdout. Nothing is retuned: THRESH is applied verbatim.
"""
import argparse
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_inputs as gi     # noqa: E402
import oracle as orcl       # noqa: E402
import chain_metric as cm   # noqa: E402

LAYER = 7


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load_arm(a, root, map_path):
    """One arm: the run record, its shape table, the fixture inputs from the run
    raws, the reader's K/V from the writer's writeback, and the stage output raws."""
    m = json.load(open(map_path))
    rec = json.load(open(os.path.join(root, "chain3_results.json")))
    if rec.get("program_sha256") != m["program_sha256"]:
        raise SystemExit("rescore: REFUSE run record program sha %s != map %s"
                         % (rec.get("program_sha256"), m["program_sha256"]))
    sh = gi.shape_table(m["program"], kernels=tuple(m["kernels"]), layer=LAYER,
                        page_map="identity", kernel_sym=m["kernels"],
                        expect_sha=m["program_sha256"],
                        layout_scope=m.get("layout_scope"))
    t, blocks = sh["tokens"], sh["blocks"]

    def stage_rundir(kind, suffix):
        p = os.path.join(root, "gfx1151", "%s_%s" % (kind, suffix))
        if not os.path.isdir(p):
            raise SystemExit("rescore: REFUSE missing stage rundir %s" % p)
        return p

    def rd(rundir, name, dtype):
        raw = open(os.path.join(rundir, name + ".raw"), "rb").read()
        return np.frombuffer(raw, dtype=dtype), raw

    ts2_dir = stage_rundir("ts2", "ts2")
    far_dir = stage_rundir("far", "far")
    w_dir = stage_rundir("kv_prep_store", "writer")

    q, _ = rd(ts2_dir, "q", np.float32)
    r, _ = rd(ts2_dir, "r", np.float32)
    rb, _ = rd(ts2_dir, "rel_bias", np.float32)
    sinks, _ = rd(ts2_dir, "sinks", np.float32)
    gate, _ = rd(ts2_dir, "gate", np.float32)
    info, _ = rd(ts2_dir, "info", np.int32)
    info = info.reshape(t, 4)
    tiles, _ = rd(ts2_dir, "tiles", np.int32)
    origins, _ = rd(ts2_dir, "origins", np.int32)

    _, arena_raw = rd(w_dir, "arena", np.uint8)
    ad = sh.get("addressing")
    if ad is not None and ad["model"] == "pair_record":
        # the fp4 value path: the reader decodes the record halves (deq16 + e8m0);
        # the element/width the reader loads is the carrier's, and the layout's own
        # decode is what the kernel sees (value_model says so)
        elem, pb = "i8", ad["pos_bytes"]
    else:
        elem, pb = "f8E4M3", sh["arena_plane_bytes"]
    k_view, v_view = orcl.reader_planes(arena_raw, sh["pool"], LAYER, pb, elem,
                                        addressing=ad,
                                        value_model=m.get("value_model"))

    arrays = {"q": q, "r": r, "rel_bias": rb.reshape(1024, 16), "sinks": sinks,
              "gate": gate,
              "info": info, "tiles": tiles, "origins": origins,
              "pos": info[:, 1].astype(np.int64),
              "k_plane": k_view, "v_plane": v_view}

    outs = {}
    for name in ("out", "far_m", "far_l", "far_end"):
        outs[("far", name)] = rd(far_dir, name,
                                 np.int32 if name == "far_end" else np.float32)[0]
    outs[("ts2", "out")] = rd(ts2_dir, "out", np.float32)[0]
    wscore = rec["stages"]["writer"]["score"]
    return m, rec, sh, arrays, outs, wscore


def score_arm(a, arm):
    m, rec, sh, arrays, outs, wscore = arm
    exp = orcl.expectations(sh, arrays, kinds=("far", "ts2"), chained=True)
    rows, dists = {}, {}
    for key, got in outs.items():
        kind, name = key
        e = np.asarray(exp[key])
        dt = np.dtype(e.dtype)
        g = np.frombuffer(got.tobytes(), dtype=dt, count=e.size)
        rows[key] = dict({"buffer": name, "dtype": dt.name}, **orcl.compare(g, e))
        dists[key] = cm.dist_rows(g, e)
    # the rev-2 all-keys quantity, for the side-by-side (delta reporting only)
    pos = arrays["pos"]
    page_map = np.asarray(arrays["origins"])[10:10 + sh["blocks"]]
    rev2 = orcl.att_reference_rev2_allkeys(
        arrays["q"], arrays["r"], arrays["rel_bias"], arrays["sinks"],
        arrays["gate"], arrays["k_plane"], arrays["v_plane"], sh["tokens"], pos,
        page_map=page_map)
    rev2_row = cm.dist_rows(outs[("ts2", "out")], rev2.reshape(-1))

    draw = cm.draw_identity(rec)
    draw_gate = cm.draw_check(rec)
    verdicts = {}
    if draw_gate is None:
        for (kind, name), th in cm.THRESH.items():
            verdicts["%s.%s" % (kind, name)] = cm.verdict_one(kind, name, dists[(kind, name)])
    writer_verdict = ("BYTE-EXACT" if wscore.get("n_exact") == wscore.get("n")
                      else "REFUSE: writer %d/%d exact" % (wscore.get("n_exact", 0),
                                                           wscore.get("n", 0)))
    return {"rows": {("%s.%s" % k): v for k, v in rows.items()},
            "dist": {("%s.%s" % k): v for k, v in dists.items()},
            "rev2_ts2_out": rev2_row,
            "draw": draw,
            "draw_gate": draw_gate,
            "verdicts": verdicts,
            "writer_verdict": writer_verdict,
            "expected_arena_sha_check": None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=os.path.join(HERE, "..", "..", "records"))
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    arms = [
        ("fp8", os.path.join(HERE, "runs", "chain3", "rebase-fp8-honest-L7-identity-copy"),
         os.path.join(HERE, "kernel-map.ref-local.json")),
        ("fp4v", os.path.join(HERE, "runs", "chain3", "fp4v-L7-identity-copy"),
         os.path.join(HERE, "kernel-map.fp4v-own.json")),
    ]
    summary = []
    for tag, root, map_path in arms:
        print("== %s: %s" % (tag, os.path.basename(root)), file=sys.stderr)
        arm = load_arm(a, root, map_path)
        out = score_arm(a, arm)
        m, rec, sh, arrays, outs, wscore = arm
        doc = {
            "schema": "ts2-oracle-rescore/1",
            "lane": "apu-ts2-oracle-20261209",
            "arm": tag,
            "run_dir": os.path.abspath(root),
            "run_record": os.path.join(root, "chain3_results.json"),
            "run_record_sha256": sha(open(os.path.join(root, "chain3_results.json"),
                                          "rb").read()),
            "kernel_map": os.path.abspath(map_path),
            "program_sha256": m["program_sha256"],
            "writeback_sha256": wscore.get("sha256_writeback"),
            "oracle": "oracle.py rev-4 att_reference (staged pipeline): far leg = the "
                      "far kernel's own staged f32 outputs; ts2 leg = f16(q) f32-accum "
                      "dot, f32 post-scale, f16 r/rel_bias bias add in f32; exact "
                      "staged merge (mi = max(far_m, sink, ts2 max)); f64 over the "
                      "documented not-emulated f32 wmma order / afn roundings",
            "rows_fixed_oracle": out["rows"],
            "dist_fixed_oracle": out["dist"],
            "rows_rev2_allkeys_ts2_out": out["rev2_ts2_out"],
            "draw": out["draw"],
            "draw_gate": out["draw_gate"],
            "verdicts_at_thresh": out["verdicts"],
            "writer_verdict": out["writer_verdict"],
        }
        p = os.path.join(a.out_dir, "rescore-%s.json" % tag)
        with open(p, "w") as f:
            json.dump(doc, f, indent=1)
            f.write("\n")
        print("  wrote %s" % p, file=sys.stderr)
        d = out["dist"]
        line = {"arm": tag,
                "ts2.out_fixed": d["ts2.out"]["max_abs"],
                "ts2.out_rev2": out["rev2_ts2_out"]["max_abs"],
                "far.out": d["far.out"]["max_abs"],
                "far_m": d["far.far_m"]["max_abs"],
                "far_l": d["far.far_l"]["max_abs"],
                "far_end_exact": d["far.far_end"]["n_exact"] == d["far.far_end"]["n"],
                "draw_gate": out["draw_gate"],
                "verdicts": out["verdicts"],
                "writer": out["writer_verdict"]}
        summary.append(line)
        print(json.dumps(line, indent=1))
    th = {("%s.%s" % k): v for k, v in cm.THRESH.items()}
    print(json.dumps({"calibration_draw": cm.CALIBRATION_DRAW, "thresholds": th},
                     indent=1))


if __name__ == "__main__":
    main()
