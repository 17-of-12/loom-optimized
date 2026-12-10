#!/usr/bin/env python3
"""gate_fp4v_calibrated.py -- the draw gate run against the fp4v calibrated record.

Passes the record BY NAME under the documented rule, in two directions:

  A. the UNCHANGED fp8 calibration-draw gate (chain_metric.draw_check, the one that
     refused rescore-fp4v.json) is applied to the same run record: it must REFUSE by
     name (the record is the fp4v draw, not the fp8 draw the fp8 THRESH is calibrated
     on). That refusal is correct behaviour, not a failure of this record.

  B. the documented fp4v rule (this lane): a record is IN DRAW for the fp4v draw iff
     its draw identity -- the same five fields draw_check uses: (program_sha256,
     writeback_sha256, layer, tokens, context, pool) -- equals the documented fp4v
     draw FP4V_DRAW below (by name 'fp4v' and by field), AND the thresholds applied
     to it are the per-format thresholds DERIVED by the documented formula from the
     run's own writeback arena (this gate recomputes them from the arena bytes itself
     and refuses any record whose thresholds do not reproduce), AND the record's
     raw numbers reproduce from the run raws against the corrected rev-4 oracle, AND
     the verdicts at those derived thresholds reproduce. A record that matches the
     draw but carries a loosened or retuned threshold is refused, exactly like an
     out-of-draw record. Nothing here is a tunable knob: every number is either a
     recorded fact (draw identity, oracle sha) or recomputed from the raws.
"""
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TS2 = "/home/austinsr/wt/fp4cal/tools/c2/apu-ts2-oracle-20261209/work/l1"
sys.path.insert(0, TS2)
import oracle as orcl        # noqa: E402
import chain_metric as cm    # noqa: E402

ORACLE_SHA = "5a533f44f5036abf47e28c57a0b7d3282956da0c7408ec113f5fda4089317851"

# The documented fp4v draw (the format-changing arm this rule calibrates). The fields
# are the recorded facts of the adjudicated run (tools/c2/apu-ts2-oracle-20261209/
# records/rescore-fp4v.json "draw" block; writer writeback pinned byte-exact there
# and reproduced by this lane's smoke run).
FP4V_DRAW = {
    "name": "fp4v",
    "program_sha256": "54d9c8366011fa5fb7d8ac8691222bb16f2466cf83eab8bf3b96aaab858b4ec3",
    "writeback_sha256": "31c746bdc5fe7816169989d8384f7441c7e9f36acfdd42efc50f643fe6340d9c",
    "layer": 7,
    "tokens": 128,
    "context": 1280,
    "pool": 1280,
}

CALIB_RULE = {
    "formula": ("step(plane) = 2^(b-127) * delta(|v_obs| / 2^(b-127)); b = the e8m0 "
                "byte of the block holding the plane's observed max |v_obs| (read from "
                "the run's writeback arena); delta = the gap to the adjacent magnitude "
                "in the certified e2m1 table (oracle.E2M1_VALUES)."),
    "thresholds": {
        ("ts2", "out"): "max_abs <= 1 * step_V (V units: sigmoid-gated weighted avg of V)",
        ("far", "out"): "max_abs <= 1 * step_V (V units: unnormalized weighted sum of V)",
        ("far", "far_m"): "max_abs <= 1 * step_score, step_score = step_K * max|f16(q)| * ts2_SCALE32",
        ("far", "far_l"): "all elements <= 4096 f32 ulps (its staged f32 accumulation-order class; no format step in normalizer units)",
        ("far", "far_end"): "integral-exact (integral key domain)",
        "writer": "byte-exact (the leg where bit-equality IS the metric)",
    },
    "nan": "NaN pattern clean both ways on every float buffer",
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def refuse(code, msg):
    sys.stderr.write("gate: REFUSE %s: %s\n" % (code, msg))
    sys.exit(1)


def e2m1_step_at(y):
    if y <= 0:
        refuse("STEP_DOMAIN", "non-positive magnitude %r" % y)
    t = orcl.E2M1_VALUES[orcl.E2M1_VALUES > 0]
    if not bool((t == y).any()):
        refuse("STEP_LATTICE", "y=%r not on the certified e2m1 lattice" % y)
    return min(float(abs(x - y)) for x in t if x != y)


def derive(arena_raw, ad, pool, layer):
    out = {}
    for name, plane in (("k", 2 * layer), ("v", 2 * layer + 1)):
        h = orcl.plane_of(ad, plane)
        vmax = 0.0
        max_block = None
        for slot in range(pool):
            base = orcl.plane_addr(ad, plane, slot)
            row = np.frombuffer(arena_raw[base:base + h["bytes"]], np.uint8)
            sb = row[h["payload"]:h["payload"] + h["scale"]]
            dec = np.abs(orcl.fp4_decode_row(row[:h["payload"]], sb, h["group"]))
            if dec.size:
                g = int(np.argmax(dec))
                if float(dec.max()) > vmax:
                    vmax = float(dec.max())
                    max_block = (slot, g // h["group"], int(sb[g // h["group"]]))
        if max_block is None:
            refuse("STEP_NO_OBS", "plane %d: no observed magnitude in the arena" % plane)
        sc = orcl.e8m0_to_float(max_block[2])
        out[name] = {"max_abs_value": vmax, "scale_byte": max_block[2],
                     "scale": sc, "delta": e2m1_step_at(vmax / sc),
                     "step": float(sc * e2m1_step_at(vmax / sc))}
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", default=os.path.join(HERE, "..", "records",
                                                     "rescore-fp4v-calibrated.json"))
    ap.add_argument("--run", default=os.path.join(HERE, "l1", "runs", "chain3",
                                                  "fp4v-L7-identity"))
    a = ap.parse_args()

    doc = json.load(open(a.record))
    rec = json.load(open(os.path.join(a.run, "chain3_results.json")))
    if sha(open(os.path.join(a.run, "chain3_results.json"), "rb").read()) \
            != doc.get("run_record_sha256"):
        refuse("RUN_RECORD_SHA", "record's run_record_sha256 != the run record on disk")

    # oracle must be the corrected one, verbatim
    if sha(open(os.path.join(TS2, "oracle.py"), "rb").read()) != ORACLE_SHA:
        refuse("ORACLE_SHA", "oracle.py is not rev-4 %s" % ORACLE_SHA)

    # ------------------------------------------------ A. the unchanged fp8 gate
    gate_fp8 = cm.draw_check(rec)
    if gate_fp8 is None:
        refuse("FP8_GATE_EXPECTED_REFUSAL",
               "the fp8 calibration gate ACCEPTED an fp4v record -- the gate moved")
    if "CALIBRATION_DRAW_MISMATCH" not in gate_fp8:
        refuse("FP8_GATE_SHAPE", "fp8 gate refused under an unexpected code")

    # ------------------------------------------------ B.1 in draw BY NAME
    d = cm.draw_identity(rec)
    for k, v in FP4V_DRAW.items():
        if d.get(k) != v:
            refuse("FP4V_DRAW_MISMATCH",
                   "record is draw %r with %s=%r, the documented fp4v draw has %s=%r"
                   % (d.get("name"), k, d.get(k), k, v))
    if d["name"] != "fp4v":
        refuse("FP4V_DRAW_NAME", "draw identity name %r is not 'fp4v'" % d["name"])

    # writer leg: byte-exact, re-checked against the raw arena
    w = rec["stages"]["writer"]["score"]
    arena_raw = open(os.path.join(a.run, "gfx1151", "kv_prep_store_writer",
                                  "arena.raw"), "rb").read()
    if sha(arena_raw) != FP4V_DRAW["writeback_sha256"]:
        refuse("WRITEBACK_SHA", "arena raw is not the documented writeback %s"
               % FP4V_DRAW["writeback_sha256"])
    if w.get("n_diff") != 0 or w.get("n_exact") != w.get("n"):
        refuse("WRITER_NOT_BYTE_EXACT", "writer %s" % w)
    if doc.get("writer_verdict") != "BYTE-EXACT":
        refuse("WRITER_VERDICT_MISMATCH", "record claims %r" % doc.get("writer_verdict"))

    # ------------------------------------------------ B.2 thresholds reproduce
    ad = rec["shape"]["addressing"]
    steps = derive(arena_raw, ad, rec["shape"]["pool"], rec["layer"])
    q16max = float(np.abs(np.frombuffer(
        open(os.path.join(a.run, "gfx1151", "ts2_ts2", "q.raw"), "rb").read(),
        np.float32).astype(np.float16)).max())
    step_score = steps["k"]["step"] * q16max * float(orcl.SCALE32)
    expect_th = {
        "ts2.out": {"max_abs": steps["v"]["step"]},
        "far.out": {"max_abs": steps["v"]["step"]},
        "far.far_m": {"max_abs": step_score},
        "far.far_l": {"ulp_class": 4096},
        "far.far_end": {"exact": True},
    }
    got_th = doc.get("thresholds_derived", {})
    for k, v in expect_th.items():
        g = got_th.get(k)
        if g is None:
            refuse("THRESHOLD_MISSING", "record has no derived threshold for %s" % k)
        for f, fv in v.items():
            if g.get(f) is None or not (abs(float(g[f]) - float(fv))
                                        <= 1e-12 * max(1.0, abs(float(fv)))):
                refuse("THRESHOLD_NOT_DERIVED",
                       "%s.%s recorded %r != the documented formula's %r "
                       "(a threshold that does not reproduce from the arena bytes is "
                       "a retuned threshold)" % (k, f, g.get(f), fv))

    # ------------------------------------------------ B.3 raw numbers reproduce
    m = json.load(open(doc["kernel_map"]))
    ts2d = os.path.join(a.run, "gfx1151", "ts2_ts2")
    fard = os.path.join(a.run, "gfx1151", "far_far")

    def rd(d_, n, dt):
        return np.frombuffer(open(os.path.join(d_, n + ".raw"), "rb").read(), dt)

    t = rec["shape"]["tokens"]
    q, r, rb, sinks, gate = rd(ts2d, "q", np.float32), rd(ts2d, "r", np.float32), \
        rd(ts2d, "rel_bias", np.float32), rd(ts2d, "sinks", np.float32), rd(ts2d, "gate", np.float32)
    info, tiles, origins = rd(ts2d, "info", np.int32).reshape(t, 4), \
        rd(ts2d, "tiles", np.int32), rd(ts2d, "origins", np.int32)
    pool = rec["shape"]["pool"]
    layer = rec["layer"]
    k, v = orcl.reader_planes(arena_raw, pool, layer, ad["pos_bytes"], "i8",
                              addressing=ad, value_model=m.get("value_model"))
    # the shape table the oracle needs, built the way rescore does
    import gen_inputs as gi
    sh = gi.shape_table(m["program"], kernels=tuple(m["kernels"]), layer=layer,
                        page_map="identity", kernel_sym=m["kernels"],
                        expect_sha=m["program_sha256"],
                        layout_scope=m.get("layout_scope"))
    arrays = {"q": q, "r": r, "rel_bias": rb.reshape(1024, 16), "sinks": sinks,
              "gate": gate, "info": info, "tiles": tiles, "origins": origins,
              "pos": info[:, 1].astype(np.int64), "k_plane": k, "v_plane": v}
    exp = orcl.expectations(sh, arrays, kinds=("far", "ts2"), chained=True)
    outs = {("far", n): rd(fard, n, np.int32 if n == "far_end" else np.float32)
            for n in ("out", "far_m", "far_l", "far_end")}
    outs[("ts2", "out")] = rd(ts2d, "out", np.float32)

    dists = {}
    for key, got in outs.items():
        e = np.asarray(exp[key])
        g = np.frombuffer(got.tobytes(), dtype=np.dtype(e.dtype), count=e.size)
        dists[("%s.%s" % key)] = cm.dist_rows(g, e)

    for k, row in doc.get("raw_numbers", {}).items():
        mine = dists.get(k)
        if mine is None:
            refuse("RAW_MISSING", "recompute has no buffer %s" % k)
        for f in ("n", "n_exact", "n_expected_nan", "n_got_nan_where_expected_number",
                  "n_got_number_where_expected_nan", "n_over_1e-3", "n_over_1e-2"):
            if row.get(f) != mine.get(f):
                refuse("RAW_MISMATCH", "%s.%s recorded %r != recompute %r"
                       % (k, f, row.get(f), mine.get(f)))
        for f in ("max_abs", "mean_abs"):
            r_, m_ = row.get(f), mine.get(f)
            if r_ is None or m_ is None:
                continue
            if abs(float(r_) - float(m_)) > 1e-12 * max(1.0, abs(float(r_))):
                refuse("RAW_MISMATCH", "%s.%s recorded %r != recompute %r"
                       % (k, f, r_, m_))

    # ------------------------------------------------ B.4 verdicts reproduce
    expect_verd = {}
    for k, row in dists.items():
        stage, name = k.split(".")
        th = expect_th[k]
        ws = []
        if "exact" in th:
            if row["n_exact"] != row["n"]:
                ws.append("far_end not integral-exact")
        elif "ulp_class" in th:
            if row["n_le_4096_f32ulp"] != row["n"]:
                ws.append("outside the 4096-f32-ulp class")
        else:
            if row["max_abs"] > th["max_abs"]:
                ws.append("max_abs %.6g > %.6g" % (row["max_abs"], th["max_abs"]))
        if row["n_got_nan_where_expected_number"] or row["n_got_number_where_expected_nan"]:
            ws.append("NaN pattern mismatch")
        expect_verd[k] = "ACCEPT" if not ws else "REFUSE: " + "; ".join(ws)
    for k, v in expect_verd.items():
        if doc.get("verdicts_at_derived_thresh", {}).get(k) != v:
            refuse("VERDICT_MISMATCH", "%s recorded %r != recompute %r"
                   % (k, doc.get("verdicts_at_derived_thresh", {}).get(k), v))
    if any(v != "ACCEPT" for v in expect_verd.values()):
        refuse("ARM_REFUSED_AT_DERIVED_THRESH",
               "the arm fails its own derived calibration: %s"
               % {k: v for k, v in expect_verd.items() if v != "ACCEPT"})

    out = {
        "gate": "gate_fp4v_calibrated/1",
        "record": os.path.abspath(a.record),
        "record_sha256": sha(open(a.record, "rb").read()),
        "fp8_calib_gate_on_same_record": gate_fp8,
        "fp4v_draw": FP4V_DRAW,
        "draw_identity_of_record": d,
        "in_draw_by_name": True,
        "derived_thresholds_recomputed": {"step_K": steps["k"]["step"],
                                          "step_V": steps["v"]["step"],
                                          "step_score": step_score},
        "step_fractions": {
            "ts2.out": dists["ts2.out"]["max_abs"] / steps["v"]["step"],
            "far.out": dists["far.out"]["max_abs"] / steps["v"]["step"],
            "far.far_m": dists["far.far_m"]["max_abs"] / step_score,
        },
        "verdicts": {"writer": "BYTE-EXACT", **expect_verd},
        "PASS": ("record is draw fp4v (name + program_sha256 + writeback_sha256 + "
                 "layer/tokens/context/pool all equal the documented fp4v draw); "
                 "thresholds reproduce from the arena bytes under the documented "
                 "formula (not retuned); raw numbers and verdicts reproduce from the "
                 "run raws against oracle.py rev-4. Verdicts at the derived "
                 "thresholds: writer BYTE-EXACT, far PASS, ts2 ACCEPT."),
    }
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
