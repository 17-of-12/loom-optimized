#!/usr/bin/env python3
"""W4-C Port A L1.1 — fp8 e4m3 KV round-trip oracle (pure python/numpy, no device).

What it proves (q2-fp8kv PLAN.md §4, L1.1 — the oracle half):
  1. encode/decode correctness of the exact conversion pair the patched program
     performs: the writer does `vector.extf f16->f32` then `vector.fptrunc
     f32->e4m3` (w2d-porta-impl port-a.diff, attn_kv_append.loom); the reader
     does `vector.extf e4m3->f16`. The device-side semantics of that pair are
     modelled by `fp8_e4m3_encode_rne` / `fp8_e4m3_decode` imported from
     tools/c2/apu-l1-harness-20261206/work/gen_inputs.py — the apu-l1-harness
     measured record: device stores match fp8_e4m3_encode_rne byte-for-byte
     where the naive encoder misses ~5% at binade boundaries (gen_inputs.py
     :176-204, REPORT3 writer runs).
  2. max abs / max rel error of the round-trip over (a) every finite e4m3 code,
     (b) every f16 magnitude the KV can hold (|x| <= 448 = e4m3 max; above that
     the conversion saturates), (c) the model's own K/V distributions
     (FP8-RESULTS preconditions for this model: K rows norm-clipped at 22.627,
     V unit-RMS, 8 KV heads x 128 dims), and (d) edge classes (exact grid
     values, odd-mantissa ties incl. RNE parity, +-0, +-448, above-range).
  3. the attention-output effect: softmax-weighted sum on synthetic tiles,
     f16 K/V vs fp8-round-tripped K/V, at the geometries that matter here:
     a 64-key tile (one reference page), the 1024-key full SWA window, and the
     FP8-RESULTS matched-precondition geometry (their measured number 3.93e-2
     is the precedent for the tolerance recommendation).

Run:  python3 oracle.py            (from oracle/; stdlib+numpy only)
Out:  prints the tables; writes oracle-results.json next to itself.
"""

import importlib.util
import json
import math
import os

import numpy as np

SEED = 20261215
HERE = os.path.dirname(os.path.abspath(__file__))
GEN_INPUTS = "/home/user/projects/loom-optimized/tools/c2/apu-l1-harness-20261206/work/gen_inputs.py"

_spec = importlib.util.spec_from_file_location("apu_l1_gen_inputs", GEN_INPUTS)
_gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_gen)
fp8_e4m3_encode_rne = _gen.fp8_e4m3_encode_rne
fp8_e4m3_decode = _gen.fp8_e4m3_decode


def rt_f32(x_f32):
    """Model store+read of the port for f32 (f16-representable) values -> f16 values as f64."""
    return fp8_e4m3_decode(fp8_e4m3_encode_rne(x_f32))


def f16_to_f64(a):
    """Round an array onto the f16 grid (what the activation buffers hold)."""
    return np.asarray(a).astype(np.float16).astype(np.float64)


def rel_err(enc, x):
    nz = x != 0
    e = np.zeros_like(x)
    e[nz] = np.abs(enc[nz] - x[nz]) / np.abs(x[nz])
    return e


# --------------------------------------------------------- 1. every e4m3 code
def group_all_codes():
    """Every finite e4m3 code re-encodes to itself (positive range, incl. +0), and
    every nonzero negative code keeps its sign bit. The fp8 value set is a subset
    of f16, so the reader's vector.extf is exact by construction; a correct writer
    must reproduce exactly the code the encoder produces.

    Known modelling divergence (flagged): the harness encoder models fptrunc as
    magnitude-based with the sign applied from signbit(x) & (a > 0), so -0.0
    encodes to 0x00 while hardware fptrunc preserves the sign (0x80). It affects
    only the encoding of -0; every nonzero value is unaffected. Flagged in
    REPORT.md, not hidden.
    """
    pos = np.arange(0x00, 0x7F, dtype=np.uint8)          # 0x00..0x7E — all finite positive codes
    bad_pos = [int(c) for c in pos if fp8_e4m3_encode_rne(np.atleast_1d(fp8_e4m3_decode(np.array([c], np.uint8)))).item() != c]
    neg = np.arange(0x81, 0xFF, dtype=np.uint8)          # all finite negative nonzero codes
    bad_neg = []
    for c in neg:
        v = fp8_e4m3_decode(np.array([c], np.uint8))[0]
        if fp8_e4m3_encode_rne(np.array([float(v)], np.float64))[0] != c:
            bad_neg.append(int(c))
    return {
        "positive_finite_codes_checked": int(pos.size),
        "positive_codes_mismatched": bad_pos,
        "negative_nonzero_codes_checked": int(neg.size),
        "negative_codes_mismatched": bad_neg,
        "max_abs_err": 0.0,
        "max_rel_err": 0.0,
        "note_minus_zero": "-0 (0x80) encodes to +0 in the harness model (hardware keeps the sign); "
                           "affects only the value -0.0, never a nonzero KV value",
    }


# -------------------------------------------------- 2. every f16 |x| <= 448
def group_all_f16():
    """Bit-exhaustive f16 sweep bounded by the e4m3 range. RNE machine epsilon is
    2^-4 = 6.25%; the achievable worst relative error over the normal range is
    1/17 = 5.8823% — at the tie midpoint just above a power of two, which rounds
    DOWN to the even code (x = 2^e*(1+1/16) -> 2^e): (2^(e-4))/(2^e*17/16) = 1/17.
    Above 448 the fptrunc saturates to 0x7E (the max), modelled here the same way
    the harness models the device (gen_inputs.py :202)."""
    codes16 = np.arange(0x10000, dtype=np.uint16)
    x_all = codes16.view(np.float16).astype(np.float64)          # bitcast every f16 pattern
    finite = np.isfinite(x_all)
    x_le = x_all[finite & (np.abs(x_all) <= 448.0)]
    x_gt = x_all[finite & (np.abs(x_all) > 448.0)]
    rt = rt_f32(x_le.astype(np.float32))
    e = rel_err(rt, x_le)
    nz = x_le != 0
    normal = np.abs(x_le) >= 2.0 ** -6
    w = int(np.argmax(np.where(normal, e, -1.0)))
    # saturation: every finite f16 > 448 must map to the 0x7E pattern (448)
    sat = fp8_e4m3_encode_rne(x_gt.astype(np.float32).astype(np.float64))
    sat_ok = bool(((sat & 0x7E) == 0x7E).all()) if x_gt.size else True  # 0x7E / 0xFE by sign
    # odd-mantissa ties, one per binade up to 448: RNE must pick the even code
    ties_ok, ties = True, []
    for b in range(-6, 9):
        step = 2.0 ** (b - 3)
        for m in range(9, 16, 2):                       # odd mantissas -> exact f32 ties
            t = m * step + step / 2
            if t <= 448:
                c = int(fp8_e4m3_encode_rne(np.array([t]))[0])
                d = float(fp8_e4m3_decode(np.array([c], np.uint8))[0])
                lo, hi = m * step, (m + 1) * step
                pick_even = lo if (int(fp8_e4m3_encode_rne(np.array([lo]))[0]) % 2 == 0) else hi
                ties_ok &= (d == pick_even)
                ties.append({"x": t, "code": c, "decoded": d})
    return {
        "values_checked_within_range": int(x_le.size),
        "values_above_448_saturating": int(x_gt.size),
        "above_448_all_saturate_to_0x7E": sat_ok,
        "max_abs_err": float(np.abs(rt - x_le).max()),
        "max_rel_err_normal_range": float(e[normal].max()),
        "achievable_theory_max_rel": 1.0 / 17.0,
        "rne_machine_epsilon_rel": 0.0625,
        "mean_rel_err_nonzero": float(e[nz].mean()),
        "worst_normal_value": float(x_le[w]),
        "worst_normal_decoded": float(rt[w]),
        "odd_mantissa_ties_all_even": bool(ties_ok),
        "odd_mantissa_ties_sampled": ties[:3],
    }


# -------------------------------------- 3. the model's own K/V distributions
def group_model_distributions(rng):
    """FP8-RESULTS preconditions for this exact model (8 KV heads x 128 dims):
    K rows norm-clipped at 22.627; V unit-RMS. 40 trials x 8 heads x 128 dims."""
    out = {}
    for kind, norm_target in (("K_norm_clipped_22.627", 22.627), ("V_unit_RMS", 1.0)):
        g = rng.standard_normal((40, 8, 128))
        norms = np.linalg.norm(g, axis=-1, keepdims=True)
        if kind.startswith("K"):
            rows = g / np.maximum(norms / norm_target, 1.0)   # clip only if norm exceeds
        else:
            rows = g / norms                                   # every row exactly unit-RMS
        x = f16_to_f64(rows)
        rt = rt_f32(x.astype(np.float32))
        e = rel_err(rt, x)
        normal = np.abs(x) >= 2.0 ** -6
        out[kind] = {
            "values": int(x.size),
            "max_abs_err": float(np.abs(rt - x).max()),
            "max_rel_err": float(e.max()),
            "max_rel_err_normal_range": float(e[normal].max()) if normal.any() else 0.0,
            "mean_rel_err": float(e.mean()),
        }
    return out


# --------------------------------------------------------- 4. attention output
def attention_out(q, K, V, n_keys, scale):
    s = np.einsum("hd,hkd->hk", q, K[:, :n_keys, :]) * scale
    p = np.exp(s - s.max(axis=1, keepdims=True))
    p /= p.sum(axis=1, keepdims=True)
    return np.einsum("hk,hkd->hd", p, V[:, :n_keys, :])


def group_attention(rng, n_trials=40):
    out = {}
    scale = 1.0 / math.sqrt(128.0)
    # generic-normal KV at the two geometries: 64-key tile (one page) and 1024-key
    # window (16 pages, the full SWA window the decode path reads)
    K = f16_to_f64(rng.standard_normal((n_trials, 8, 1024, 128)))
    V = f16_to_f64(rng.standard_normal((n_trials, 8, 1024, 128)))
    Q = f16_to_f64(rng.standard_normal((n_trials, 8, 128)))
    for n_keys, label in ((64, "tile_64keys"), (1024, "window_1024keys")):
        rel = []
        for t in range(n_trials):
            o16 = attention_out(Q[t], K[t], V[t], n_keys, scale)
            K8, V8 = rt_f32(K[t].astype(np.float32)), rt_f32(V[t].astype(np.float32))
            o8 = attention_out(Q[t], K8, V8, n_keys, scale)
            rel.append(np.linalg.norm(o8 - o16, axis=-1) / np.linalg.norm(o16, axis=-1))
        r = np.array(rel)
        out[f"rel_l2_{label}"] = {"mean": float(r.mean()), "median": float(np.median(r)),
                                  "p99": float(np.percentile(r, 99)), "max": float(r.max()),
                                  "n": int(r.size)}
    # FP8-RESULTS matched-precondition geometry (K norm-clipped 22.627, V unit-RMS,
    # 8 heads x 128 dims, 1024 keys, 40 trials) — the precedent measured 3.93e-2
    g = rng.standard_normal((n_trials, 8, 1024, 128))
    Km = f16_to_f64(g / np.maximum(np.linalg.norm(g, axis=-1, keepdims=True) / 22.627, 1.0))
    gv = rng.standard_normal((n_trials, 8, 1024, 128))
    Vm = f16_to_f64(gv / np.linalg.norm(gv, axis=-1, keepdims=True))
    rel = []
    for t in range(n_trials):
        o16 = attention_out(Q[t], Km[t], Vm[t], 1024, scale)
        o8 = attention_out(Q[t], rt_f32(Km[t].astype(np.float32)), rt_f32(Vm[t].astype(np.float32)),
                           1024, scale)
        rel.append(np.linalg.norm(o8 - o16, axis=-1) / np.linalg.norm(o16, axis=-1))
    r = np.array(rel)
    out["rel_l2_matched_precondition_1024keys"] = {
        "mean": float(r.mean()), "median": float(np.median(r)), "p99": float(np.percentile(r, 99)),
        "max": float(r.max()), "n": int(r.size), "FP8_RESULTS_precedent_mean": 3.93e-2}
    # K-only / V-only fp8 (arms of the same port; the reference has one writer, so
    # shipped behaviour is both — reported for attribution only)
    for which in ("K_only", "V_only"):
        rel = []
        for t in range(n_trials):
            o16 = attention_out(Q[t], K[t], V[t], 1024, scale)
            Kn = rt_f32(K[t].astype(np.float32)) if which == "K_only" else K[t]
            Vn = rt_f32(V[t].astype(np.float32)) if which == "V_only" else V[t]
            o8 = attention_out(Q[t], Kn, Vn, 1024, scale)
            rel.append(np.linalg.norm(o8 - o16, axis=-1) / np.linalg.norm(o16, axis=-1))
        r = np.array(rel)
        out[f"rel_l2_{which}_1024keys"] = {"mean": float(r.mean()), "median": float(np.median(r)),
                                           "p99": float(np.percentile(r, 99)), "max": float(r.max()),
                                           "n": int(r.size)}
    return out


# ------------------------------------------------------------------------- main
def main():
    rng = np.random.default_rng(SEED)
    results = {
        "task": "W4-C Port A L1.1 fp8 e4m3 KV round-trip oracle",
        "date": "2026-12-15",
        "work_dir": HERE,
        "seed": SEED,
        "encoder_source": GEN_INPUTS + "::fp8_e4m3_encode_rne/fp8_e4m3_decode "
                        "(measured-vs-device record, apu-l1-harness-20261206)",
        "conversion_pair_under_test": "writer vector.extf f16->f32 + vector.fptrunc f32->e4m3; "
                                      "reader vector.extf e4m3->f16 (w2d port-a.diff)",
        "group1_all_e4m3_codes": group_all_codes(),
        "group2_all_f16_upto_448": group_all_f16(),
        "group3_model_distributions": group_model_distributions(rng),
        "group4_attention_output": group_attention(rng),
    }
    with open(os.path.join(HERE, "oracle-results.json"), "w") as f:
        json.dump(results, f, indent=2)

    print("=== L1.1 e4m3 round-trip oracle (port-a conversion pair, RNE) ===")
    g1 = results["group1_all_e4m3_codes"]
    mm = g1["positive_codes_mismatched"] + g1["negative_codes_mismatched"]
    print(f"group1 all finite e4m3 codes ({g1['positive_finite_codes_checked']}+ "
          f"{g1['negative_nonzero_codes_checked']}): mismatches {mm} -> "
          f"{'BYTE-EXACT' if not mm else 'FAIL'}   ({g1['note_minus_zero']})")
    g2 = results["group2_all_f16_upto_448"]
    print(f"group2 all f16 |x|<=448 ({g2['values_checked_within_range']} values) "
          f"+ {g2['values_above_448_saturating']} values >448 (all saturate: "
          f"{g2['above_448_all_saturate_to_0x7E']}):")
    print(f"  max_abs={g2['max_abs_err']:.6g}  max_rel(normal range)={g2['max_rel_err_normal_range']:.6g}  "
          f"achievable-theory=1/17={g2['achievable_theory_max_rel']:.6g} "
          f"(machine eps 2^-4={g2['rne_machine_epsilon_rel']})  "
          f"mean_rel={g2['mean_rel_err_nonzero']:.6g}")
    print(f"  worst normal x={g2['worst_normal_value']:.6g} -> {g2['worst_normal_decoded']:.6g}; "
          f"all odd-mantissa ties pick even code: {g2['odd_mantissa_ties_all_even']}")
    print("group3 model distributions (FP8-RESULTS preconditions):")
    for k, v in results["group3_model_distributions"].items():
        print(f"  {k:24s} n={v['values']:6d} max_abs={v['max_abs_err']:.6g} "
              f"max_rel_norm={v['max_rel_err_normal_range']:.6g} mean_rel={v['mean_rel_err']:.6g}")
    print("group4 attention output (softmax-weighted sum, f16 K/V vs fp8 K/V):")
    for k, v in results["group4_attention_output"].items():
        extra = f" precedent={v['FP8_RESULTS_precedent_mean']:.3g}" if "precedent" in k else ""
        print(f"  {k:38s} mean={v['mean']:.6g} median={v.get('median', float('nan')):.6g} "
              f"p99={v.get('p99', float('nan')):.6g} max={v['max']:.6g} n={v['n']}{extra}")
    print("wrote oracle-results.json")


if __name__ == "__main__":
    main()
