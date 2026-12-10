#!/usr/bin/env python3
"""rescore_fp4v_calibrated.py -- L1 closure for the fp4 KV arm (format-changing draw).

Regenerates ../../records/rescore-fp4v-calibrated.json from the recorded device run
(work/l1/runs/chain3/fp4v-L7-identity) and the corrected oracle (rev-4, UNTOUCHED:
imported from the ts2-oracle lane, sha 5a533f44...), plus the per-format calibration
derivation this lane documents:

  The fp8 THRESH is calibrated on the fp8 draw (chain_metric.CALIBRATION_DRAW) and does
  NOT transfer to a format-changing arm by construction: the fp4v draw's e8m0 scale
  bytes put scores at ~1.8e4 (one f32 ulp ~2e-3) and the format's own quantization
  granularity is ~512 in the arena's value units, so the fp8 margins (measured at
  e4m3 granularity) bound a different device-rounding floor. Instead of retuning, the
  fp4v tolerance is DERIVED from the format's own quantization step, computed from the
  fixture arena's own e8m0 scale bytes and the certified e2m1 magnitude table
  (oracle.E2M1_VALUES, the Lean-certified widen table):

    step(plane) = 2^(b - 127) * delta( |v_obs| / 2^(b - 127) )

  where b is the e8m0 byte of the scale block that holds the plane's observed maximum
  magnitude |v_obs|, and delta(y) is the gap to the adjacent magnitude in the certified
  e2m1 table {0, 1/2, 1, 3/2, 2, 3, 4, 6}. One step, expressed in the units the oracle
  compares in: ts2.out and far.out are (sigmoid-gated) weighted (un)sums of V, so they
  are in V units and step_V is directly their unit; far_m is in score units and gets
  step_score = step_K * max|f16(q)| * SCALE32 (the score change caused by a one-K-step
  change at the largest fixture q element, at the ts2 kernel's own post-scale); far_l
  has NO format step in normalizer units (a sum of exp weights) and is checked against
  the f32 accumulation-order class of its own staged format (all elements <= 4096 f32
  ulps, the diagnostic's existing class, not a tuned number). far_end stays
  integral-exact and the writer stays byte-exact (the only leg where bit-equality IS
  the metric). Verdict per buffer: max_abs <= one derived step, NaN pattern clean both
  ways. Nothing is loosened: the gate script recomputes the step from the arena bytes
  itself and refuses on any mismatch.
"""
import argparse
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TS2 = "/home/austinsr/wt/fp4cal/tools/c2/apu-ts2-oracle-20261209/work/l1"
sys.path.insert(0, TS2)
import oracle as orcl        # noqa: E402  (rev-4, imported verbatim, unmodified)
import gen_inputs as gi      # noqa: E402
import chain_metric as cm    # noqa: E402
import rescore_fixed_oracle as rfo  # noqa: E402

ORACLE_SHA = "5a533f44f5036abf47e28c57a0b7d3282956da0c7408ec113f5fda4089317851"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def e2m1_step_at(y):
    """delta(y): the gap to the adjacent magnitude in the certified e2m1 table
    {0, 1/2, 1, 3/2, 2, 3, 4, 6} at normalized magnitude y = |v| / scale.
    y=0.5 -> 0.5 (to 1); y=1, 1.5 -> 0.5; y=2, 3 -> 1; y=4, 6 -> 2 (6's only
    neighbour is 4)."""
    if y <= 0:
        raise SystemExit("derive: REFUSE non-positive magnitude %r" % y)
    t = orcl.E2M1_VALUES[orcl.E2M1_VALUES > 0]
    if not bool(((t == y).any())):
        raise SystemExit("derive: REFUSE y=%r not on the certified e2m1 lattice" % y)
    gaps = [float(abs(x - y)) for x in t if x != y]
    return min(gaps)


def derive_steps(arena_raw, ad, pool, layer):
    """(derivation dict) from the fixture arena's own e8m0 scale bytes + decoded
    magnitudes, per plane (K=2L, V=2L+1)."""
    out = {}
    for name, plane in (("k", 2 * layer), ("v", 2 * layer + 1)):
        h = orcl.plane_of(ad, plane)
        bytes_, vals = [], []
        for slot in range(pool):
            base = orcl.plane_addr(ad, plane, slot)
            row = np.frombuffer(arena_raw[base:base + h["bytes"]], np.uint8)
            sb = row[h["payload"]:h["payload"] + h["scale"]]
            dec = orcl.fp4_decode_row(row[:h["payload"]], sb, h["group"])
            if not bool((np.abs(dec) > 0).any()):
                continue
            bytes_.append(sb)
            vals.append(dec)
        if not vals:
            raise SystemExit("derive: REFUSE plane %d entirely zero -- no observed "
                             "magnitude, no step" % plane)
        vals = np.concatenate(vals)
        sb_all = np.concatenate(bytes_)
        a = np.abs(vals)
        vmax = float(a.max())
        # the scale block that holds the max (first occurrence)
        vflat = vals.reshape(-1)
        slot_of_max = None
        for slot in range(pool):
            base = orcl.plane_addr(ad, plane, slot)
            row = np.frombuffer(arena_raw[base:base + h["bytes"]], np.uint8)
            sb = row[h["payload"]:h["payload"] + h["scale"]]
            dec = np.abs(orcl.fp4_decode_row(row[:h["payload"]], sb, h["group"]))
            if dec.size and float(dec.max()) == vmax:
                g = int(np.argmax(dec) // h["group"])
                slot_of_max = {"slot": slot, "group": g, "scale_byte": int(sb[g])}
                break
        sc = orcl.e8m0_to_float(slot_of_max["scale_byte"])
        y = vmax / sc
        step = sc * e2m1_step_at(y)
        ub, uc = np.unique(sb_all, return_counts=True)
        hist = {int(b): int(c) for b, c in zip(ub, uc)}
        out[name] = {
            "rows_decoded": int(np.asarray(vals).shape[0] // (8 * 128)),
            "scale_byte_hist": hist,
            "scale_byte_max": int(sb_all.max()),
            "scale_max": float(orcl.e8m0_to_float(int(sb_all.max()))),
            "max_abs_value": vmax,
            "max_abs_value_at": slot_of_max,
            "normalized_y": y,
            "e2m1_delta_at_y": e2m1_step_at(y),
            "step": float(step),
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default=os.path.join(HERE, "l1", "runs", "chain3",
                                                  "fp4v-L7-identity"))
    ap.add_argument("--map", default=os.path.join(HERE, "kernel-map.fp4v-own.json"))
    ap.add_argument("--out", default=os.path.join(HERE, "..", "records",
                                                  "rescore-fp4v-calibrated.json"))
    a = ap.parse_args()

    m = json.load(open(a.map))
    # the oracle must be the corrected one, verbatim
    osha = sha(open(os.path.join(TS2, "oracle.py"), "rb").read())
    if osha != ORACLE_SHA:
        raise SystemExit("rescore: REFUSE oracle.py sha %s != rev-4 %s" % (osha, ORACLE_SHA))

    root = a.run
    arm = rfo.load_arm(None, root, a.map)
    mrec, rec, sh, arrays, outs, wscore = arm
    exp = orcl.expectations(sh, arrays, kinds=("far", "ts2"), chained=True)

    rows, dists = {}, {}
    for key, got in outs.items():
        kind, name = key
        e = np.asarray(exp[key])
        dt = np.dtype(e.dtype)
        g = np.frombuffer(got.tobytes(), dtype=dt, count=e.size)
        rows[key] = dict({"buffer": name, "dtype": dt.name}, **orcl.compare(g, e))
        dists[key] = cm.dist_rows(g, e)

    # -------------------------------------------------- the derivation (this lane)
    arena_raw = open(os.path.join(root, "gfx1151", "kv_prep_store_writer",
                                  "arena.raw"), "rb").read()
    if sha(arena_raw) != wscore.get("sha256_writeback"):
        raise SystemExit("rescore: REFUSE arena raw sha != recorded writeback sha")
    ad = sh["addressing"]
    steps = derive_steps(arena_raw, ad, sh["pool"], sh["layer"])

    # the score-unit step for far_m: one K step * the largest fixture f16(q) element,
    # at the ts2 kernel's own f32 post-scale (oracle.py SCALE32)
    q16max = float(np.abs(np.asarray(arrays["q"], np.float16)).max())
    step_score = steps["k"]["step"] * q16max * float(orcl.SCALE32)
    # the far leg's own pre-scaled q' magnitude, for the record (same order; the ts2
    # expression is used because it is the leg whose merge dominates the output)
    qp16max = float(np.abs(
        (arrays["q"].astype(np.float32) * np.float32(orcl.LOG2E_OVER_SQRT128))
        .astype(np.float16)).max())

    # observed staged magnitudes (the f32 ulp context for far_l's class check)
    far_m_obs = float(np.nanmax(np.asarray(outs[("far", "far_m")], np.float64)))
    far_l_obs = float(np.nanmax(np.asarray(outs[("far", "far_l")], np.float64)))
    ts2_maxabs = float(np.abs(np.asarray(outs[("ts2", "out")], np.float64)).max())

    derivation = {
        "rule": ("per-format tolerance = ONE quantization step of the format at the "
                 "observed magnitude, in the units the oracle compares in. The fp8 "
                 "THRESH does not transfer to a format-changing arm (its margins were "
                 "measured on the fp8 draw at e4m3 granularity; this draw's e8m0 "
                 "scales put scores at ~1.8e4 and the format granularity is ~512 in "
                 "arena value units)."),
        "formula": ("step(plane) = 2^(b-127) * delta(|v_obs| / 2^(b-127)); b = the "
                    "e8m0 byte of the block holding the plane's observed max |v_obs| "
                    "(read from the run's own writeback arena); delta = the gap to the "
                    "adjacent magnitude in the certified e2m1 table "
                    "{0, 1/2, 1, 3/2, 2, 3, 4, 6} (oracle.E2M1_VALUES, the "
                    "Lean-certified widen table)."),
        "inputs": {
            "arena_raw_sha256": sha(arena_raw),
            "writeback_sha256": wscore.get("sha256_writeback"),
            "addressing": ad,
            "planes": {"k": 2 * sh["layer"], "v": 2 * sh["layer"] + 1},
            "e2m1_table": orcl.E2M1_VALUES[orcl.E2M1_VALUES > 0].tolist(),
            "f16_q_max_abs": q16max,
            "f16_q_pre_scaled_far_max_abs": qp16max,
            "ts2_SCALE32": float(orcl.SCALE32),
        },
        "per_plane": steps,
        "step_score_units": {
            "far_m": step_score,
            "derivation": ("step_K * max|f16(q)| * ts2_SCALE32 -- the score change "
                           "caused by a one-K-step change at the largest fixture q "
                           "element, at the ts2 kernel's own post-scale"),
        },
        "units_note": ("ts2.out = (sigmoid-gated) weighted average of V -> V units, "
                       "so step_V is directly its comparison unit (observed max|out| "
                       "%.6g <= max|V| %.6g). far.out = unnormalized weighted sum of "
                       "V -> V units. far_m -> score units (step_score above). far_l "
                       "-> normalizer units: NO format step is defined there (a sum "
                       "of exp weights); it is checked against the f32 "
                       "accumulation-order class of its staged format instead (all "
                       "elements <= 4096 f32 ulps -- the diagnostic's existing class, "
                       "not a tuned number; observed max %.6g = %.0f f32 ulps at the "
                       "observed magnitude %.6g). far_end -> integral key domain, "
                       "exact. writer -> bytes, byte-exact (the one leg where "
                       "bit-equality IS the metric)."
                       % (ts2_maxabs, steps["v"]["max_abs_value"],
                          dists[("far", "far_l")]["max_abs"],
                          dists[("far", "far_l")]["max_abs"] /
                          float(np.spacing(np.float32(far_l_obs))) if far_l_obs > 0 else 0.0,
                          far_l_obs)),
        "observed": {
            "max_abs_out": ts2_maxabs,
            "far_m_max_abs_observed": far_m_obs,
            "far_l_max_abs_observed": far_l_obs,
        },
    }

    # -------------------------------------------------- derived thresholds + verdicts
    th = {
        ("ts2", "out"):    {"max_abs": steps["v"]["step"]},
        ("far", "out"):    {"max_abs": steps["v"]["step"]},
        ("far", "far_m"):  {"max_abs": step_score},
        ("far", "far_l"):  {"ulp_class": 4096},
        ("far", "far_end"): {"exact": True},
    }
    verdicts, why = {}, {}
    for (kind, name), t_ in th.items():
        row = dists[(kind, name)]
        ws = []
        if "exact" in t_:
            if row["n_exact"] != row["n"]:
                ws.append("far_end not integral-exact (%d/%d)" % (row["n_exact"], row["n"]))
        elif "ulp_class" in t_:
            if row["n_le_4096_f32ulp"] != row["n"]:
                ws.append("%d/%d elements outside the 4096-f32-ulp accumulation class"
                          % (row["n"] - row["n_le_4096_f32ulp"], row["n"]))
        else:
            if row["max_abs"] > t_["max_abs"]:
                ws.append("max_abs %.6g > %.6g" % (row["max_abs"], t_["max_abs"]))
        if row["n_got_nan_where_expected_number"] or row["n_got_number_where_expected_nan"]:
            ws.append("NaN pattern mismatch (%d, %d)"
                      % (row["n_got_nan_where_expected_number"],
                         row["n_got_number_where_expected_nan"]))
        verdicts["%s.%s" % (kind, name)] = ("ACCEPT" if not ws else "REFUSE: " + "; ".join(ws))
    writer_verdict = ("BYTE-EXACT" if wscore.get("n_exact") == wscore.get("n")
                      else "REFUSE: writer %d/%d exact"
                      % (wscore.get("n_exact", 0), wscore.get("n", 0)))

    leg = {
        "writer": writer_verdict,
        "far": ("PASS" if all(v == "ACCEPT" for k, v in verdicts.items()
                              if k.startswith("far."))
                else "REFUSE: " + "; ".join("%s %s" % (k, v) for k, v in verdicts.items()
                                            if k.startswith("far.") and v != "ACCEPT")),
        "ts2": verdicts["ts2.out"],
    }
    step_fraction_ts2 = dists[("ts2", "out")]["max_abs"] / steps["v"]["step"]

    # the fp8 draw gate, for the side-by-side: it must STILL refuse this record
    draw_gate_fp8 = cm.draw_check(rec)

    doc = {
        "schema": "fp4v-calibrated-rescore/1",
        "lane": "apu-kv-fp4v-cal-20261210",
        "arm": "fp4v",
        "supersedes": "tools/c2/apu-ts2-oracle-20261209/records/rescore-fp4v.json "
                     "(draw_gate REFUSE, verdicts_at_thresh {}) -- the fp8 THRESH does "
                     "not cover a format-changing arm; this record calibrates the "
                     "fp4v draw by the derived rule below",
        "run_dir": os.path.abspath(root),
        "run_record": os.path.join(root, "chain3_results.json"),
        "run_record_sha256": sha(open(os.path.join(root, "chain3_results.json"),
                                      "rb").read()),
        "kernel_map": os.path.abspath(a.map),
        "program_sha256": m["program_sha256"],
        "writeback_sha256": wscore.get("sha256_writeback"),
        "oracle": ("oracle.py rev-4 att_reference (staged pipeline), imported verbatim "
                   "from %s, sha256 %s (unmodified)" % (TS2, ORACLE_SHA)),
        "derivation": derivation,
        "thresholds_derived": {("%s.%s" % k): v for k, v in th.items()},
        "raw_numbers": {("%s.%s" % k): {f: dists[k][f] for f in
                                        ("max_abs", "mean_abs", "n_over_1e-3",
                                         "n_over_1e-2", "n_exact", "n",
                                         "n_expected_nan",
                                         "n_got_nan_where_expected_number",
                                         "n_got_number_where_expected_nan",
                                         "n_le_4096_f32ulp", "n_gt_1e-2",
                                         "n_gt_1e-1", "n_gt_1")}
                          for k in dists},
        "step_fractions": {
            "ts2.out_max_abs_over_step_V": step_fraction_ts2,
            "far.out_max_abs_over_step_V": dists[("far", "out")]["max_abs"] / steps["v"]["step"],
            "far.far_m_max_abs_over_step_score": dists[("far", "far_m")]["max_abs"] / step_score,
        },
        "verdicts_at_derived_thresh": verdicts,
        "leg_verdicts": leg,
        "writer_verdict": writer_verdict,
        "draw": cm.draw_identity(rec),
        "draw_gate_fp8_calib": draw_gate_fp8,
        "note": "draw_gate_fp8_calib is the UNCHANGED fp8 calibration-draw gate "
                "(chain_metric.draw_check): it must refuse this record by name (the "
                "record is the fp4v draw, not the fp8 draw) -- that refusal is "
                "correct and is why this record carries its own derived "
                "calibration instead of an fp8-THRESH verdict.",
    }
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    print("wrote %s" % a.out)
    print(json.dumps({
        "step_K": steps["k"]["step"], "step_V": steps["v"]["step"],
        "step_score": step_score,
        "ts2.out max_abs": dists[("ts2", "out")]["max_abs"],
        "ts2.out / step_V": step_fraction_ts2,
        "leg_verdicts": leg,
        "draw_gate_fp8": draw_gate_fp8,
    }, indent=1))
    return 0 if leg["writer"] == "BYTE-EXACT" and leg["far"] == "PASS" and leg["ts2"] == "ACCEPT" else 1


if __name__ == "__main__":
    sys.exit(main())
