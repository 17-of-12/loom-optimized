#!/usr/bin/env python3
"""gate.py — the ONLY interpreter of measurements for the split128 card window.

Reads: work/ dumps (copied to the work/ root by the runner), data/records.jsonl,
       data/timing_native_{f}.jsonl
Writes: data/verdict.json

Gates (per PLAN.md, 2026-12-05 + window addendum 2026-12-06):
  E: token-space act_sorted comparison, arm B vs arm A.
     PASS = bit-exact; PASS-tol = max |delta| <= 2 ulp f32 over live elements; else FAIL.
  S: token-space s_rows comparison — bit-exact required; act16 (2 ulp f16) auxiliary.
     Plus: tile_info A == B bit-exact (graded in-module; re-verified here on dumps)
     and host invariants (pos/rowmap bijection, per-expert counts, vs host reference).
  P: median of paired relative differences (device mode primary, native mode parallel);
     exact two-sided sign test. PASS iff F1 >= 10% and F2 >= 5%.
Verdict: E AND P AND S  ->  PROMOTE-CANDIDATE (no deploy in this window)
         otherwise       ->  REJECT (with the numbers).
"""
from __future__ import annotations

import json
import math
import os
import statistics
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C   # noqa: E402
import npy as N      # noqa: E402

NFE = C.NFE
ROW_B = NFE * 4
ROW16_B = NFE * 2


def f32_monotonic(b4):
    i = struct.unpack("<i", b4)[0]
    return i + 0x80000000 if i >= 0 else i + 0x7FFFFFFF


def f16_monotonic(b2):
    b = struct.unpack("<H", b2)[0]
    return b + 0x8000 if (b & 0x8000) == 0 else 0x8000 - (b & 0x7FFF)


def load_npy(path, dtype):
    """Returns flat bytes payload; validates descr/shape size."""
    descr, shape, data = N.read_npy(path)
    sizes = {"f32": 4, "f16": 2, "i32": 4, "i8": 1}
    n = 1
    for s in shape:
        n *= s
    assert len(data) == n * sizes[dtype], "%s payload %d != %d" % (path, len(data), n * sizes[dtype])
    return data


def pos_array(payload):
    return struct.unpack("<%di" % (len(payload) // 4), payload)


def ulp_hist_update(hist, u):
    key = u if u <= 4 else 5
    hist[key] = hist.get(key, 0) + 1


def compare_token_space(f):
    """Gate E: token-space act comparison. Returns dict."""
    fxa = load_npy(os.path.join(C.WORK, "act_a_%s_y.npy" % f), "f32")
    fxb = load_npy(os.path.join(C.WORK, "act_b_%s_y.npy" % f), "f32")
    posa = pos_array(load_npy(os.path.join(C.WORK, "mat_a_%s_pos.npy" % f), "i32"))
    posb = pos_array(load_npy(os.path.join(C.WORK, "mat_b_%s_pos.npy" % f), "i32"))
    total = exact = 0
    hist = {}
    max_ulp = 0
    max_abs = 0.0
    bad_rows = 0
    nan = 0
    for a in range(C.TA):
        ra, rb = posa[a], posb[a]
        if ra < 0 or rb < 0 or ra >= C.MAX_ROWS or rb >= C.MAX_ROWS:
            bad_rows += 1
            continue
        sa = fxa[ra * ROW_B:(ra + 1) * ROW_B]
        sb = fxb[rb * ROW_B:(rb + 1) * ROW_B]
        total += NFE
        if sa == sb:
            exact += NFE
            continue
        # element-wise ulp over the differing row only
        for i in range(0, ROW_B, 4):
            if sa[i:i + 4] != sb[i:i + 4]:
                va = struct.unpack("<f", sa[i:i + 4])[0]
                vb = struct.unpack("<f", sb[i:i + 4])[0]
                if math.isnan(va) or math.isnan(vb):
                    nan += 1
                    ulp_hist_update(hist, 5)
                    continue
                u = abs(f32_monotonic(sa[i:i + 4]) - f32_monotonic(sb[i:i + 4]))
                ulp_hist_update(hist, u)
                max_ulp = max(max_ulp, u)
                max_abs = max(max_abs, abs(va - vb))
    exact_frac = exact / total if total else 0.0
    return {"fixture": f, "elements": total, "bit_exact_elements": exact,
            "bit_exact_frac": exact_frac, "diff_elements": total - exact,
            "ulp_hist": {str(k): v for k, v in sorted(hist.items())},
            "max_ulp": max_ulp, "max_abs_delta": max_abs, "nan_elements": nan,
            "bad_rows": bad_rows,
            "pass": (nan == 0 and (exact == total or max_ulp <= 2)),
            "pass_mode": "bit-exact" if exact == total else
                         ("tolerance-2ulp" if max_ulp <= 2 else "FAIL")}


def compare_srows(f):
    sa = load_npy(os.path.join(C.WORK, "rs_a_%s_srows.npy" % f), "f32")
    sb = load_npy(os.path.join(C.WORK, "rs_b_%s_srows.npy" % f), "f32")
    posa = pos_array(load_npy(os.path.join(C.WORK, "mat_a_%s_pos.npy" % f), "i32"))
    posb = pos_array(load_npy(os.path.join(C.WORK, "mat_b_%s_pos.npy" % f), "i32"))
    total = exact = 0
    max_ulp = 0
    for a in range(C.TA):
        ra, rb = posa[a], posb[a]
        if ra < 0 or rb < 0 or ra >= C.MAX_ROWS or rb >= C.MAX_ROWS:
            continue
        xa = sa[ra * 8:(ra + 1) * 8]
        xb = sb[rb * 8:(rb + 1) * 8]
        total += 2
        if xa == xb:
            exact += 2
            continue
        for i in range(0, 8, 4):
            if xa[i:i + 4] != xb[i:i + 4]:
                max_ulp = max(max_ulp,
                              abs(f32_monotonic(xa[i:i + 4]) - f32_monotonic(xb[i:i + 4])))
    return {"fixture": f, "elements": total, "bit_exact_frac": exact / total if total else 0,
            "max_ulp": max_ulp, "pass": exact == total}


def compare_act16(f):
    """Auxiliary: act16 token space, 2-ulp f16 tolerance (not graded)."""
    sa = load_npy(os.path.join(C.WORK, "rs_a_%s_act16.npy" % f), "f16")
    sb = load_npy(os.path.join(C.WORK, "rs_b_%s_act16.npy" % f), "f16")
    posa = pos_array(load_npy(os.path.join(C.WORK, "mat_a_%s_pos.npy" % f), "i32"))
    posb = pos_array(load_npy(os.path.join(C.WORK, "mat_b_%s_pos.npy" % f), "i32"))
    exact = total = 0
    max_ulp = 0
    for a in range(C.TA):
        ra, rb = posa[a], posb[a]
        if ra < 0 or rb < 0 or ra >= C.MAX_ROWS or rb >= C.MAX_ROWS:
            continue
        xa = sa[ra * ROW16_B:(ra + 1) * ROW16_B]
        xb = sb[rb * ROW16_B:(rb + 1) * ROW16_B]
        total += NFE
        if xa == xb:
            exact += NFE
            continue
        for i in range(0, ROW16_B, 2):
            if xa[i:i + 2] != xb[i:i + 2]:
                max_ulp = max(max_ulp,
                              abs(f16_monotonic(xa[i:i + 2]) - f16_monotonic(xb[i:i + 2])))
    return {"fixture": f, "bit_exact_frac": exact / total if total else 0,
            "max_ulp": max_ulp, "pass_2ulp": max_ulp <= 2}


def host_invariants(f, counts):
    """pos bijection, rowmap == inverse(pos), per-expert region/slot consistency,
    tile_info vs host reference, posA==posB agreement fraction (auxiliary).

    Kernel semantics (gu base, patched.llm): the expert per tile row comes from
    tile_info; rowmap[prow] holds the token-SLOT id a (token = a // 8 indexes x
    and scales). So rowmap is the inverse of pos: rowmap[pos[a]] == a for all
    slots, -1 for padding rows. (An earlier draft misread rowmap values as
    expert ids and failed S spuriously — fixed 2026-12-06.)"""
    out = {"fixture": f}
    posa = pos_array(load_npy(os.path.join(C.WORK, "mat_a_%s_pos.npy" % f), "i32"))
    posb = pos_array(load_npy(os.path.join(C.WORK, "mat_b_%s_pos.npy" % f), "i32"))
    ids = pos_array(load_npy(
        os.path.join(C.WORK, "fixtures", f, "ids_i32.npy"), "i32"))
    rms = [pos_array(load_npy(os.path.join(C.WORK, "mat_%s_%s_rowmap.npy" % (a, f)), "i32"))
           for a in ("a", "b")]
    tias = [load_npy(os.path.join(C.WORK, "mat_%s_%s_tile_info.npy" % (a, f)), "i32")
            for a in ("a", "b")]
    tiref = load_npy(os.path.join(C.WORK, "fixtures", f, "ref_tile_info_i32.npy"), "i32")
    ti128ref = load_npy(os.path.join(C.WORK, "fixtures", f, "ref_tile_info128_i32.npy"), "i32")
    ti64ref = load_npy(os.path.join(C.WORK, "fixtures", f, "ref_tile_info64s_i32.npy"), "i32")
    ti128 = load_npy(os.path.join(C.WORK, "mat_b_%s_tile_info128.npy" % f), "i32")
    ti64 = load_npy(os.path.join(C.WORK, "mat_b_%s_tile_info64s.npy" % f), "i32")
    cnt128 = struct.unpack("<i", load_npy(os.path.join(C.WORK, "mat_b_%s_cnt128.npy" % f), "i32"))[0]
    cnt64 = struct.unpack("<i", load_npy(os.path.join(C.WORK, "mat_b_%s_cnt64.npy" % f), "i32"))[0]
    # reference counts
    tiles32 = [(c + 63) // 64 for c in counts]
    cnt128_ref = sum(t // 2 for t in tiles32)
    cnt64_ref = sum(t % 2 for t in tiles32)

    ok = True
    for name, pos, rm in (("a", posa, rms[0]), ("b", posb, rms[1])):
        # pos: bijection slot -> row
        seen = set()
        good = True
        for a in range(C.TA):
            r = pos[a]
            if r < 0 or r >= C.MAX_ROWS or r in seen:
                good = False
                break
            seen.add(r)
        out["%s_pos_bijection" % name] = good
        if not good:
            ok = False
            continue
        # rowmap == inverse(pos): rowmap[pos[a]] == a; padding rows == -1
        inv_ok = all(rm[pos[a]] == a for a in range(C.TA)) \
            and all(rm[r] == -1 for r in range(C.MAX_ROWS) if r not in seen)
        out["%s_rowmap_inverse_of_pos" % name] = inv_ok
        ok = ok and inv_ok
        # expert-region consistency: the slots rowmapped into expert e's tile
        # region are exactly {a : ids[a] == e}
        base = []
        acc = 0
        for e in range(C.E):
            base.append(acc)
            acc += tiles32[e]
        region_expert = {}
        for e in range(C.E):
            lo = base[e] * 64
            for r in range(lo, lo + tiles32[e] * 64):
                region_expert[r] = e
        per_exp = [0] * C.E
        region_ok = True
        for a in range(C.TA):
            e = region_expert.get(pos[a])
            if e is None:
                region_ok = False
                break
            if ids[a] != e:
                region_ok = False
            else:
                per_exp[e] += 1
        out["%s_region_expert_match" % name] = region_ok
        out["%s_per_expert_counts_match" % name] = per_exp == counts
        ok = ok and region_ok and (per_exp == counts)
    out["tile_info_a_eq_b"] = tias[0] == tias[1]
    out["tile_info_a_eq_ref"] = tias[0] == tiref
    out["tile_info_b_eq_ref"] = tias[1] == tiref
    out["tile_info128_eq_ref"] = ti128 == ti128ref
    out["tile_info64s_eq_ref"] = ti64 == ti64ref
    out["cnt128_eq_ref"] = cnt128 == cnt128_ref
    out["cnt64_eq_ref"] = cnt64 == cnt64_ref
    same = sum(1 for a in range(C.TA) if posa[a] == posb[a])
    out["pos_agreement_frac"] = same / C.TA
    out["ok"] = ok and out["tile_info_a_eq_b"] and out["tile_info_a_eq_ref"] \
        and out["tile_info_b_eq_ref"] and out["tile_info128_eq_ref"] \
        and out["tile_info64s_eq_ref"] and out["cnt128_eq_ref"] and out["cnt64_eq_ref"]
    return out


def dist_p50(dt):
    """Per-invocation device-time sample from a dispatch_timing block.

    Tool shape (verified against the loom-benchmark binary docs + measure_span.py):
      dispatch_timing.dispatch_distribution = {complete, comparable, [heterogeneous],
      duration_ns: {count, p50, ...}}
    Rules (recorded per sample):
      count==32  -> p50            (single kernel, 32-replay batch)
      count==64  -> p50 x 2 ONLY if comparable and not heterogeneous (the 2-launch
                    pair case pooled); else None (caller falls back to split mode)
      count==1   -> p50            (isolated single dispatch)
    """
    dd = (dt or {}).get("dispatch_distribution") or {}
    d = dd.get("duration_ns") or {}
    p50 = d.get("p50")
    count = d.get("count")
    if not isinstance(p50, (int, float)) or p50 <= 0:
        return None, "no-duration_ns"
    if count in (1, 32):
        return p50, "count%d-p50" % count
    if count == 64:
        if dd.get("comparable") is False or dd.get("heterogeneous") is True:
            return None, "pooled64-not-comparable"
        return p50 * 2, "pooled64x2"
    return p50, "count%-s-p50" % count


def timing_stats(recs):
    """From records: native + device paired stats per fixture."""
    out = {}
    for f in ("f1", "f2"):
        # device pairs
        pairs = [r for r in recs if r.get("phase") == "timing_pair" and r.get("fixture") == f]
        dev = []
        for p in pairs:
            a, ra = dist_p50(p.get("gu", {}).get("dispatch_timing"))
            if p.get("mode") == "split":
                m, rm = dist_p50(p.get("m128", {}).get("dispatch_timing"))
                s, rs = dist_p50(p.get("s64", {}).get("dispatch_timing"))
                if a and m and s:
                    b = m + s
                    rb = ("split-m128+s64", rm, rs)
                else:
                    continue
            else:
                b, rb = dist_p50(p.get("pair", {}).get("dispatch_timing"))
                if not (a and b):
                    continue
            dev.append({"i": p["i"], "a_ns": a, "b_ns": b,
                        "rel": (a - b) / a, "rule": (ra, str(rb))})
        # native pairs: benchmark.repetition rows (ABABA interleave), in order_index
        nat = []
        held = None
        pj = os.path.join(C.DATA, "timing_native_%s.jsonl" % f)
        reps = []
        if os.path.exists(pj):
            for line in open(pj):
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("row") != "benchmark.repetition":
                    continue
                cid = row.get("candidate_id") or ""
                p50 = (((row.get("benchmark_result") or {}).get("measurement") or {})
                       .get("operation_timing_ns") or {}).get("p50")
                if p50 is None:
                    continue
                token = "A" if cid.endswith("moe128bm_gu_%s" % f) else (
                    "B" if cid.endswith("moe128bm_pair_%s" % f) else None)
                if token:
                    reps.append((row.get("order_index", 0), token, p50))
        reps.sort()
        for _, token, p50 in reps:
            if token == "A":
                if held is not None:
                    nat.append(held)
                held = {"a_ns": p50}
            elif token == "B" and held is not None:
                held["b_ns"] = p50
                held["rel"] = (held["a_ns"] - p50) / held["a_ns"]
                nat.append(held)
                held = None
        if held:
            nat.append(held)
        nat = [x for x in nat if "b_ns" in x]
        for mode, arr in (("device", dev), ("native", nat)):
            rels = [x["rel"] for x in arr]
            if not rels:
                out[f + "_" + mode] = {"n": 0}
                continue
            k_pos = sum(1 for x in rels if x > 0)
            k_neg = sum(1 for x in rels if x < 0)
            n = k_pos + k_neg  # zeros excluded from the sign test
            out[f + "_" + mode] = {
                "n": len(rels), "median_rel": statistics.median(rels),
                "mean_rel": statistics.mean(rels),
                "stdev_rel": statistics.pstdev(rels) if len(rels) > 1 else 0.0,
                "sigma_rel_frac_of_mean": (statistics.pstdev(rels) / abs(statistics.mean(rels))
                                           if statistics.mean(rels) else None),
                "sign_test": {"n_nonzero": n, "k_pos": k_pos,
                              "p_two_sided": C.exact_sign_test_two_sided(k_pos, n)},
                "a_ns_p50": statistics.median([x["a_ns"] for x in arr]),
                "b_ns_p50": statistics.median([x["b_ns"] for x in arr]),
                "rules": sorted({str(x.get("rule")) for x in arr if "rule" in x}),
            }
    return out


def perkernel_stats(recs):
    """Device p50 per kernel (median over invocations)."""
    out = {}
    for f in ("f1", "f2"):
        out[f] = {}
        for case in ("gu", "pair"):
            arr = [r for r in recs if r.get("phase") == "timing_pair"
                   and r.get("fixture") == f and case in r]
            vals = []
            for r in arr:
                v, _ = dist_p50(r.get(case, {}).get("dispatch_timing"))
                if v:
                    vals.append(v)
            if vals:
                out[f][case] = {"p50_ns": statistics.median(vals), "n": len(vals)}
        for r in recs:
            if r.get("phase") != "perkernel" or r.get("fixture") != f or "case" not in r:
                continue
            vals = []
            for run in r.get("runs", []):
                v, _ = dist_p50(run.get("dispatch_timing"))
                if v:
                    vals.append(v)
            if vals:
                out[f][r["case"]] = {"p50_ns": statistics.median(vals), "n": len(vals)}
            if r["case"] in ("m128", "s64"):
                # also pool the split-mode device-pair invocations (same invocations)
                extra = [r2 for r2 in recs if r2.get("phase") == "timing_pair"
                         and r2.get("fixture") == f and r2.get("mode") == "split"
                         and r["case"] in r2]
                for r2 in extra:
                    v, _ = dist_p50(r2.get(r["case"], {}).get("dispatch_timing"))
                    if v:
                        vals.append(v)
                if vals:
                    out[f][r["case"]] = {"p50_ns": statistics.median(vals), "n": len(vals)}
    return out


def main():
    recs = C.load_records()
    fixtures = [r for r in recs if r.get("phase") == "fixtures"]
    counts = {}
    for f in ("f1", "f2"):
        counts[f] = json.load(open(os.path.join(C.WORK, "fixture_%s_counts.json" % f)))[
            "counts"]

    result = {"gates": {}, "verdict": None}

    # ---- Gate E -------------------------------------------------------------
    for f in ("f1", "f2"):
        try:
            result["gates"]["E_" + f] = compare_token_space(f)
        except Exception as exc:  # noqa: BLE001
            result["gates"]["E_" + f] = {"pass": False, "error": repr(exc)[:300]}
    result["gates"]["E"] = all(result["gates"].get("E_" + f, {}).get("pass")
                               for f in ("f1", "f2"))

    # ---- Gate S -------------------------------------------------------------
    s_ok = True
    for f in ("f1", "f2"):
        try:
            inv = host_invariants(f, counts[f])
            sr = compare_srows(f)
            a16 = compare_act16(f)
            result["gates"]["S_" + f] = {"invariants": inv, "srows": sr,
                                         "act16_aux": a16,
                                         "pass": inv["ok"] and sr["pass"]}
        except Exception as exc:  # noqa: BLE001
            result["gates"]["S_" + f] = {"pass": False, "error": repr(exc)[:300]}
        s_ok = s_ok and result["gates"]["S_" + f]["pass"]
    result["gates"]["S"] = s_ok

    # ---- Gate P -------------------------------------------------------------
    ts = timing_stats(recs)
    result["gates"]["P_stats"] = ts
    bars = {"f1": 0.10, "f2": 0.05}
    p_ok = True
    for f in ("f1", "f2"):
        d = ts.get(f + "_device", {})
        med = d.get("median_rel")
        ok = med is not None and med >= bars[f]
        result["gates"]["P_" + f] = {"median_rel": med, "bar": bars[f], "pass": ok,
                                     "sign_test": d.get("sign_test")}
        p_ok = p_ok and ok
    result["gates"]["P"] = p_ok

    # ---- whole-round implication -------------------------------------------
    pk = perkernel_stats(recs)
    result["perkernel"] = pk
    imp = {}
    for f in ("f1", "f2"):
        t = pk.get(f, {})
        tgu = t.get("gu", {}).get("p50_ns")
        tpair = t.get("pair", {}).get("p50_ns")
        tm128 = t.get("m128", {}).get("p50_ns")
        ts64 = t.get("s64", {}).get("p50_ns")
        tbka = t.get("bkta", {}).get("p50_ns")
        tskb = t.get("bktb", {}).get("p50_ns")
        if None in (tgu, tbka, tskb) or None in (tpair, tm128, ts64):
            imp[f] = {"note": "incomplete per-kernel data", "t": t}
            continue
        base = tgu + tbka
        # Arm B act metric must match the P gate's split metric (m128+s64 per-dispatch
        # p50s). The 'pair' case is the two-launch chain's POOLED 64-dispatch median
        # (m128 ~10.5 ms + s64 ~1.4 ms mixed) — not a span — and must not be used here.
        # (2026-12-06 fix: the previous fallback picked 'pair' whenever it existed,)
        # understating the new arm by ~9 ms.)
        new = (tm128 + ts64) + tskb
        cut = (base - new) / base
        imp[f] = {
            "gu_ns": tgu, "pair_ns": tpair,
            "m128_ns": tm128, "s64_ns": ts64,
            "bucketA_ns": tbka, "bucketB_ns": tskb,
            "base_op_ns": base, "new_op_ns": new,
            "gu_plus_bucket_cut_frac": cut,
            "end_to_end_prefill_dispatch_cut_frac": 0.40 * cut,
            "note": "0.40 = the task's MoE share of a 192K round's dispatch time; "
                    "dn/combine excluded (unchanged); pair measured as the serialized "
                    "upper bound of the production concurrent span",
        }
    result["whole_round"] = imp

    result["verdict"] = ("PROMOTE-CANDIDATE"
                         if (result["gates"]["E"] and result["gates"]["P"]
                             and result["gates"]["S"]) else "REJECT")
    os.makedirs(C.DATA, exist_ok=True)
    json.dump(result, open(os.path.join(C.DATA, "verdict.json"), "w"), indent=1)
    print(json.dumps({"verdict": result["verdict"],
                      "E": result["gates"]["E"], "P": result["gates"]["P"],
                      "S": result["gates"]["S"],
                      "P_medians": {f: result["gates"].get("P_" + f, {}).get("median_rel")
                                    for f in ("f1", "f2")}}, indent=1))


if __name__ == "__main__":
    main()
