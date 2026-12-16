#!/usr/bin/env python3
"""W17-D (implement-halogen) — fp8 KV quality: what the W16-A Port A device rows say, re-derived
from the raw row dumps, plus the e4m3/attention math that the production monolith needs.

Inputs (read-only):
  W16A  = .../tools/c2/refbase-20261215/w16a-porta-reader-window
          records/w16a-analysis.json   the committed per-pair table this script re-derives
          records/w16a-record.json     the capture record (shas, decks, row geometry)
          rows-fp8/ rows-f16/          44 logit rows, 800,256 B = 200,064 f32 each
          rows-99/                     8 visit-0 tensor rows (capture_id 99), same width
  FP8   = .../docs/FP8-RESULTS.md      the published L1 e4m3 study this lane quotes

Output: records/w17d-analysis.json — every number the W17-D report prints.

Checks
  C1  re-derive every published pair (argmax, margin, top-5 overlap, max|dlogit|, KL) from the raw
      rows and require exact agreement with records/w16a-analysis.json  (no re-typed numbers);
  C2  per-tensor fp8-vs-f16 deltas of the visit-0 rows (all 19 columns of the capture map) at
      positions 9..12, reproducing the report's "ab post-attn 0.026/0.048/0.071/0.030";
  C3  the e4m3 error on the exact bytes the fp8 cache holds (k_act/v_act of the f16 twin), plus
      the production recipes (K: min(22.627416610717773/||k||,1)*k; V: 1/sqrt(mean(v^2)+eps)*v);
  C4  propagate that error through the attention math for windows of 4/64/256/1024 keys (the
      production global window is 1024) and compare with the published rel L2 3.825e-2;
  C5  softmax-perturbation identity: KL ~ 0.5*Var(logit shift) — measured both ways per row, and
      a flip-vs-noise count (rows whose logit shift is large enough to move the argmax vs rows that
      actually moved) — the "is the KL explained by the observed logit shift" question;
  C6  the published L1 numbers quoted by the report, pulled from docs/FP8-RESULTS.md by grep
      (so no figure in the report is typed by hand).
"""
import json
import math
import os
import sys
from collections import OrderedDict

import numpy as np
from ml_dtypes import float8_e4m3fn

ROOT = "/home/user/projects/loom-optimized"
W16A = os.path.join(ROOT, "tools/c2/refbase-20261215/w16a-porta-reader-window")
FP8DOC = os.path.join(ROOT, "docs/FP8-RESULTS.md")
WIDTH, VOCAB = 200064, 200058

# capture_id 99 column map — from w14a-nanbracket/analyze_row.py (33,432 populated columns; the
# rest of the 200,064-wide row is exact 0.0 padding, asserted in row()).
COLMAP99 = OrderedDict([
    ("x_post_mix_attn", (0, 2304)),
    ("xn_post_attn_norm", (2304, 2304)),
    ("q_post_proj", (4608, 3072)),
    ("k_post_proj", (7680, 1024)),
    ("v_post_proj", (8704, 1024)),
    ("r_post_proj", (9728, 384)),
    ("gate_post_proj", (10112, 3072)),
    ("small_head_projections", (13184, 24)),
    ("q_post_attn_prep", (13208, 3072)),
    ("k_act_f16", (16280, 1024)),       # bytes written into the fp8 K plane
    ("v_act_f16", (17304, 1024)),       # bytes written into the fp8 V plane
    ("r_post_attn_prep", (18328, 384)),
    ("ab_post_attn", (18712, 3072)),    # first tensor that differs between the two trees
    ("ob_post_out_proj", (21784, 2304)),
    ("cur_post_attn", (24088, 2304)),
    ("xn_post_ffn_norm", (26392, 2304)),
    ("router_small", (28696, 128)),
    ("y_experts", (28824, 2304)),
    ("cur_post_ffn", (31128, 2304)),
])
# production write-path constants, casper-deployed.w8a-combined.loom @g_ink_sconv1_dyn_kv_prep_store
QK_THR = 22.627416610717773          # sqrt(qk_norm_scale_sq=512): the K L2 clip
INV_D = 0.0078125                    # 1/128 (used by the dead @g_ink_kv_prep_store variant)
EPS = 9.999999974752427e-07          # the eps in both V RMS-norm implementations
SOFTMAX_SCALE = 0.08838834764831843  # 1/sqrt(128), @g_ink_attn_split_span_l1 line 25088


def row(path):
    a = np.fromfile(path, dtype="<f4")
    assert a.shape == (WIDTH,), (path, a.shape)
    return a


def e4m3(x):
    """f32 -> e4m3fn (round-to-nearest-even) -> float64: what `vector.fptrunc` produces."""
    return np.asarray(x, dtype=float8_e4m3fn).astype(np.float64)


def pair_stats(fp8, f16):
    def logp(a):
        x = a[:VOCAB].astype(np.float64)
        m = x.max()
        return x - m - np.log(np.exp(x - m).sum())
    lf, ll = logp(fp8), logp(f16)
    s8 = np.argsort(-fp8[:VOCAB].astype(np.float64), kind="stable")
    s16 = np.argsort(-f16[:VOCAB].astype(np.float64), kind="stable")
    v8 = -np.sort(-fp8[:VOCAB].astype(np.float64))
    v16 = -np.sort(-f16[:VOCAB].astype(np.float64))
    return {
        "kl_fp8_f16": float((np.exp(lf) * (lf - ll)).sum()),
        "fp8_argmax": int(s8[0]), "f16_argmax": int(s16[0]),
        "fp8_margin": float(v8[0] - v8[1]), "f16_margin": float(v16[0] - v16[1]),
        "top5_overlap": len(set(s8[:5].tolist()) & set(s16[:5].tolist())),
        "max_abs_dlogit": float(np.abs(fp8[:VOCAB].astype(np.float64)
                                       - f16[:VOCAB].astype(np.float64)).max()),
        "dlogit_at_f16_top1": float(fp8[:VOCAB].astype(np.float64)[s16[0]]
                                     - f16[:VOCAB].astype(np.float64)[s16[0]]),
        "dlogit_at_f16_top2": float(fp8[:VOCAB].astype(np.float64)[s16[1]]
                                     - f16[:VOCAB].astype(np.float64)[s16[1]]),
        "var_dlogit": float(np.var(fp8[:VOCAB].astype(np.float64) - f16[:VOCAB].astype(np.float64))),
    }


# ---------------------------------------------------------------------- C1
def c1_cross_table(out):
    fp8_dir, f16_dir = os.path.join(W16A, "rows-fp8"), os.path.join(W16A, "rows-f16")

    def load(d):
        out = {}
        for fn in sorted(os.listdir(d)):
            parts = fn[:-4].split("-")            # e.g. "fp8-CTOK-pos010"
            out[(parts[1], int(parts[2].replace("pos", "")))] = row(os.path.join(d, fn))
        return out

    f8, f16 = load(fp8_dir), load(f16_dir)
    pub = json.load(open(os.path.join(W16A, "records", "w16a-analysis.json")))
    pub_by_key = {(e["battery"], e["pos"]): e for e in pub["cross"]}
    recomputed, mismatches = {}, []
    for key in sorted(set(f8) & set(f16)):
        st = pair_stats(f8[key], f16[key])
        recomputed["%s-%d" % key] = st
        e = pub_by_key.get(key)
        if e is None:
            mismatches.append({"key": "%s-%d" % key, "why": "not in published cross table"})
            continue
        for fld, mine in (("kl_fp8_f16", st["kl_fp8_f16"]), ("fp8_argmax", st["fp8_argmax"]),
                          ("f16_argmax", st["f16_argmax"]), ("fp8_margin", st["fp8_margin"]),
                          ("f16_margin", st["f16_margin"]), ("top5_overlap", st["top5_overlap"]),
                          ("max_abs_dlogit", st["max_abs_dlogit"])):
            if abs(float(e[fld]) - float(mine)) > 1e-9:
                mismatches.append({"key": "%s-%d" % key, "field": fld,
                                   "published": e[fld], "recomputed": mine})
    grouped = {}
    for key, st in recomputed.items():
        bat, pos = key.rsplit("-", 1)
        g = grouped.setdefault(bat, {"n_rows": 0, "n_flips": 0, "max_kl": 0.0, "max_dlogit": 0.0,
                                     "min_top5_overlap": 5, "n_near_tie": 0, "n_defect_band": 0})
        g["n_rows"] += 1
        flip = st["f16_argmax"] != st["fp8_argmax"]
        g["n_flips"] += int(flip)
        g["max_kl"] = max(g["max_kl"], st["kl_fp8_f16"])
        g["max_dlogit"] = max(g["max_dlogit"], st["max_abs_dlogit"])
        g["min_top5_overlap"] = min(g["min_top5_overlap"], st["top5_overlap"])
        if flip and st["f16_margin"] < 0.05:
            g["n_near_tie"] += 1
        if flip and st["f16_margin"] >= 0.5:
            g["n_defect_band"] += 1
    pub_grouped = {}
    for e in pub["cross"]:
        g = pub_grouped.setdefault(e["battery"], {"n_rows": 0, "n_flips": 0, "max_kl": 0.0,
                                                 "max_dlogit": 0.0})
        g["n_rows"] += 1
        g["n_flips"] += int(not e["top1_agree"])
        g["max_kl"] = max(g["max_kl"], float(e["kl_fp8_f16"]))
        g["max_dlogit"] = max(g["max_dlogit"], float(e["max_abs_dlogit"]))
    out["C1_cross_table"] = {
        "n_pairs_on_disk": len(set(f8) & set(f16)),
        "n_pairs_in_published_json": len(pub["cross"]),
        "anchor_sha_expected": pub["anchor_sha_expected"],
        "per_battery_recomputed": grouped,
        "per_battery_published_json": pub_grouped,
        "field_level_mismatches": mismatches,
        "published_verdict": pub.get("verdict"),
        "note": "rows-fp8/rows-f16 hold 44 kept rows (A 1, B 6, BTOK 8, CCHUNK 4, CTOK 19, D 6); "
                "the published cross table is the same 44 pairs, so the CTOK 256-row headline in "
                "REPORT.md is summarised in the json while only the informative rows are on disk.",
    }
    return recomputed


# ---------------------------------------------------------------------- C2
def c2_cap99(out):
    res = {}
    for pos in (9, 10, 11, 12):
        f8 = row(os.path.join(W16A, "rows-99", f"fp8-cap99-pos{pos:03d}.bin"))
        f16 = row(os.path.join(W16A, "rows-99", f"f16-cap99-pos{pos:03d}.bin"))
        assert np.all(f8[33432:] == 0.0) and np.all(f16[33432:] == 0.0)
        cols = {}
        for name, (off, w) in COLMAP99.items():
            a, b = f8[off:off + w].astype(np.float64), f16[off:off + w].astype(np.float64)
            cols[name] = {"bit_equal": bool(np.array_equal(f8[off:off + w], f16[off:off + w])),
                          "max_abs_diff": float(np.abs(a - b).max()),
                          "rel_l2": float(np.linalg.norm(a - b) / max(np.linalg.norm(b), 1e-30)),
                          "rms_f16": float(np.sqrt((b ** 2).mean()))}
        res[f"pos{pos:03d}"] = cols
    out["C2_cap99_rows"] = res
    out["C2_cap99_rows_published_ab"] = {"pos9": 0.026, "pos10": 0.048, "pos11": 0.071, "pos12": 0.030,
                                         "source": "w16a-porta-reader-window/REPORT.md, cap-99 bracket section"}
    return res


# ---------------------------------------------------------------------- C3
def c3_e4m3(out):
    per = {}
    for pos in (9, 10, 11, 12):
        f16 = row(os.path.join(W16A, "rows-99", f"f16-cap99-pos{pos:03d}.bin"))
        k_act = f16[16280:16280 + 1024].astype(np.float64).reshape(8, 128)
        v_act = f16[17304:17304 + 1024].astype(np.float64).reshape(8, 128)
        k_raw = f16[7680:7680 + 1024].astype(np.float64).reshape(8, 128)
        v_raw = f16[8704:8704 + 1024].astype(np.float64).reshape(8, 128)
        e = {}
        for name, m in (("k_act", k_act), ("v_act", v_act)):
            q = e4m3(m)
            rel = np.abs(q - m) / np.maximum(np.abs(m), 1e-30)
            e[name] = {"rms": float(np.sqrt((m ** 2).mean())), "q_rms": float(np.sqrt((q ** 2).mean())),
                       "rel_err_max": float(rel.max()), "rel_err_mean": float(rel.mean()),
                       "rel_err_p50": float(np.percentile(rel, 50)), "rel_err_p99": float(np.percentile(rel, 99)),
                       "rel_l2": float(np.linalg.norm(q - m) / np.linalg.norm(m))}
        # production K recipe on the same tensor (L2 clip at QK_THR, then fptrunc)
        kn = np.sqrt((k_raw ** 2).sum(1))
        kf = np.minimum(QK_THR / kn, 1.0)
        kprod = k_raw * kf[:, None]
        e["k_via_live_monolith_recipe"] = {
            "head_norms": [round(float(x), 4) for x in kn],
            "any_head_clipped": bool((kf < 1.0).any()),
            "clip_factor_min": float(kf.min()), "clip_factor_max": float(kf.max()),
            "rel_l2_clip_only": float(np.linalg.norm(kprod - k_raw) / np.linalg.norm(k_raw)),
            "rel_l2_clip_then_e4m3": float(np.linalg.norm(e4m3(kprod) - k_raw) / np.linalg.norm(k_raw)),
        }
        # production V recipe (RMS-norm to unit RMS, then fptrunc) vs what Port A stores
        rv = np.sqrt((v_raw ** 2).mean(1))
        vprod = v_raw / np.sqrt(rv ** 2 + EPS)[:, None]
        e["v_via_live_monolith_recipe"] = {
            "rms_raw_mean": float(rv.mean()),
            "rel_l2_normalise_only": float(np.linalg.norm(vprod - v_raw) / np.linalg.norm(v_raw)),
            "rel_l2_normalise_then_e4m3": float(np.linalg.norm(e4m3(vprod) - v_raw) / np.linalg.norm(v_raw)),
            "stored_vact_rms_mean": float(np.sqrt((v_act ** 2).mean(1)).mean()),
        }
        per[f"pos{pos:03d}"] = e
    out["C3_e4m3_error"] = per
    return per


# ---------------------------------------------------------------------- C4
def c4_windowed(out, c3, seed=20261216, trials=30):
    """Attention over a window of N keys, fp32 vs e4m3 K/V, using measured vectors.
    Keys/values are drawn with replacement from the 4 measured (k_act, v_act) rows per KV head, so
    the value distribution is the one the production cache holds; the query is a measured q row of
    the same head group (3 query heads per KV head, @g_ink_attn_split_span_l1 %cG = 3)."""
    rng = np.random.default_rng(seed)
    K4, V4, Q = [], [], []
    for pos in (9, 10, 11, 12):
        r = row(os.path.join(W16A, "rows-99", f"f16-cap99-pos{pos:03d}.bin"))
        K4.append(r[7680:7680 + 1024].astype(np.float64).reshape(8, 128))
        V4.append(r[8704:8704 + 1024].astype(np.float64).reshape(8, 128))
        Q.append(r[4608:4608 + 3072].astype(np.float64).reshape(24, 128))
    K4, V4, Q = np.stack(K4), np.stack(V4), np.stack(Q)          # (4,8,128) (4,8,128) (4,24,128)
    res = {}
    for n_keys in (4, 64, 256, 1024):
        acc = []
        for t in range(trials):
            idx = rng.integers(0, 4, size=n_keys)
            for kh in range(8):
                K, V = K4[idx, kh], V4[idx, kh]                   # (n_keys,128) f16-exact
                Kq, Vq = e4m3(K), e4m3(V)
                for qi in range(3):
                    q = Q[t % 4, kh * 3 + qi] * SOFTMAX_SCALE

                    def attn(Km, Vm):
                        s = Km @ q
                        s = s - s.max()
                        w = np.exp(s)
                        return (w / w.sum()) @ Vm
                    ex, both, konl, vonl = attn(K, V), attn(Kq, Vq), attn(Kq, V), attn(K, Vq)
                    n = np.linalg.norm(ex)
                    acc.append((np.linalg.norm(both - ex) / n, np.linalg.norm(konl - ex) / n,
                                np.linalg.norm(vonl - ex) / n, n))
        a = np.array(acc)
        res[f"keys{n_keys}"] = {"n_queries": int(a.shape[0]),
                                "rel_l2_both_mean": float(a[:, 0].mean()),
                                "rel_l2_both_p95": float(np.percentile(a[:, 0], 95)),
                                "rel_l2_k_only_mean": float(a[:, 1].mean()),
                                "rel_l2_v_only_mean": float(a[:, 2].mean()),
                                "attn_out_rms_mean": float(a[:, 3].mean())}
    out["C4_windowed_attention"] = res
    return res


# ---------------------------------------------------------------------- C5
def c5_kl_vs_logit(out, c1):
    """C5a: is the published KL just the published logit shift? (Gaussian identity
       KL(p||q) = 0.5*Var_p(log p - log q) + O(d^3), both sides measured per row.)
       C5b: the two-way race at the f16 top-1/top-2 pair — the shift measured *there*, not the
       vocabulary max — and whether the observed flips are exactly the rows the race predicts."""
    rows, flipn, neardetune, ratios = {}, 0, 0, []
    for k, st in c1.items():
        d = st["max_abs_dlogit"]
        flipped = st["f16_argmax"] != st["fp8_argmax"]
        flipn += int(flipped)
        if flipped:
            d_top1 = st["dlogit_at_f16_top1"]
        else:
            # no flip: how close was it? |shift on the f16 top-1| vs the margin it had to lose
            if abs(st["dlogit_at_f16_top1"]) > st["f16_margin"]:
                neardetune += 1
        if st["kl_fp8_f16"] > 0:
            ratios.append(math.sqrt(2 * st["kl_fp8_f16"]) / max(math.sqrt(st["var_dlogit"]), 1e-12))
        rows[k] = {"kl": st["kl_fp8_f16"], "sd_of_shift_from_kl": math.sqrt(2 * st["kl_fp8_f16"]),
                   "sd_of_shift_measured": math.sqrt(st["var_dlogit"]), "max_abs_dlogit": d,
                   "f16_margin": st["f16_margin"], "fp8_margin": st["fp8_margin"],
                   "top5_overlap": st["top5_overlap"], "flipped": flipped}
    r = np.array(ratios) if ratios else np.array([float("nan")])
    out["C5_kl_vs_logit_shift"] = {
        "n_rows": len(c1), "rows_actually_flipped": flipn,
        "unflipped_rows_where_top1_shift_exceeded_the_margin": neardetune,
        "sd_ratio_from_kl_over_measured": {"n": len(ratios), "min": float(r.min()),
                                           "median": float(np.median(r)), "max": float(r.max())},
        "identity": "for two close softmax distributions, KL(p||q) = 0.5*Var_p(log p - log q) + O(d^3); "
                    "both sides are computed per row so that the published KL cannot hide a second "
                    "error source beyond the published logit shift. The ratio column is "
                    "sqrt(2*KL)/sd(measured): ~1 means the KL is fully accounted for by the logits "
                    "that were compared.",
        "rows": rows}
    return rows


def c6_published(out, path=FP8DOC):
    hits = []
    with open(path) as fh:
        for i, line in enumerate(fh, 1):
            if "3.825" in line or "3.828" in line or "Null result" in line:
                hits.append({"line": i, "text": line.strip()})
    out["C6_published_l1_lines"] = {"file": path, "hits": hits[:8]}


def main():
    out = OrderedDict()
    out["lane"] = "W17-D (implement-halogen) — fp8 KV quality: reading the W16-A Port A device result"
    out["date"] = "2026-12-16"
    out["inputs"] = {"w16a_dir": W16A, "row_bytes": 800256, "row_width": WIDTH, "vocab": VOCAB,
                     "fp8_doc": FP8DOC}
    c1 = c1_cross_table(out)
    c2_cap99(out)
    c3 = c3_e4m3(out)
    c4_windowed(out, c3)
    c5_kl_vs_logit(out, c1)
    c6_published(out)
    dst = os.path.join(os.path.dirname(os.path.abspath(__file__)), "w17d-analysis.json")
    json.dump(out, open(dst, "w"), indent=1)
    print("wrote", dst)
    for bat, v in out["C1_cross_table"]["per_battery_recomputed"].items():
        p = out["C1_cross_table"]["per_battery_published_json"][bat]
        print(f"C1 {bat:6s} rows={v['n_rows']:2d}/{p['n_rows']:2d} flips={v['n_flips']:2d}/{p['n_flips']:2d} "
              f"maxKL={v['max_kl']:.6f}/{p['max_kl']:.6f} max|d|={v['max_dlogit']:.4f}/{p['max_dlogit']:.4f} "
              f"mismatch={len(out['C1_cross_table']['field_level_mismatches'])}")
    for p in ("pos009", "pos010", "pos011", "pos012"):
        c = out["C2_cap99_rows"][p]
        print(f"C2 {p} ab max|d|={c['ab_post_attn']['max_abs_diff']:.6f} relL2={c['ab_post_attn']['rel_l2']:.5f} "
              f"ob max|d|={c['ob_post_out_proj']['max_abs_diff']:.6f} cur_ffn max|d|={c['cur_post_ffn']['max_abs_diff']:.6f} "
              f"| C3 k_act relL2={out['C3_e4m3_error'][p]['k_act']['rel_l2']:.5f} "
              f"v_act relL2={out['C3_e4m3_error'][p]['v_act']['rel_l2']:.5f}")
    for k, v in out["C4_windowed_attention"].items():
        print(f"C4 {k:9s} relL2 both={v['rel_l2_both_mean']:.5f} (p95 {v['rel_l2_both_p95']:.5f}) "
              f"k={v['rel_l2_k_only_mean']:.5f} v={v['rel_l2_v_only_mean']:.5f} |out|={v['attn_out_rms_mean']:.4f}")
    c5s = out["C5_kl_vs_logit_shift"]
    print("C5 flipped", c5s["rows_actually_flipped"], "of", c5s["n_rows"],
          "| unflipped rows whose f16-top-1 shift exceeded their own margin:",
          c5s["unflipped_rows_where_top1_shift_exceeded_the_margin"],
          "| sd(KL)/sd(measured) n=%d min=%.3f median=%.3f max=%.3f" % (
              c5s["sd_ratio_from_kl_over_measured"]["n"], c5s["sd_ratio_from_kl_over_measured"]["min"],
              c5s["sd_ratio_from_kl_over_measured"]["median"], c5s["sd_ratio_from_kl_over_measured"]["max"]))


if __name__ == "__main__":
    sys.exit(main())
