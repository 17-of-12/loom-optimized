#!/usr/bin/env python3
"""w16a_analyze.py — W16-A window analysis: per-row metrics + fp8-vs-f16 comparison.

Usage: w16a_analyze.py <manifest-fp8.jsonl> <rowsdir-fp8> <manifest-f16.jsonl> <rowsdir-f16> <out.json>

Reads the capture manifests, recomputes per-row metrics from the .bin rows, and
applies the acceptance rules pre-registered in w15c-porta-fixed/PLAN.md:
  1. REJECT: any NaN or non-pad +/-inf in any fixed-fp8 row.
  2. REJECT (window invalid): battery A fp8 sha != 167124a8...
  3. reader-works: all rows finite AND top-1 agreement with f16 at every
     cache-read position (>=1 in B/BTOK/CTOK; B rows 8..12; CCHUNK rows
     127/191/255). Flip bands (interpretation aids): f16 margin >= 0.5 ->
     defect evidence; f16 margin < 0.05 -> inconclusive; else recorded.
  4. determinism: D sha-identical to B.
  5. finite-but-divergent: recorded, no invented threshold.
"""
import json, sys
import numpy as np

ROW = 200064
VOCAB = 200058
ANCHOR_SHA = "167124a8b6adbfb47ae7b2d887315e455374c42972ef39fe8ef2c6ce39bc93aa"
PAD = np.full(6, -np.inf, dtype=np.float32)

CACHE_READ_POSITIONS = {
    "B": set(range(8, 13)),          # cross-span appends; row@7 is last of first span
    "BTOK": set(range(1, 8)),        # every position 1..7 is its own span
    "CCHUNK": {127, 191, 255},       # 63 is last position of the first span
    "CTOK": set(range(1, 256)),
    "D": set(range(8, 13)),
    "A": set(),
}


def load_manifest(path):
    caps, meta = {}, {}
    for line in open(path):
        r = json.loads(line)
        if "sha256" in r:
            caps[(r["battery"], r["pos"])] = r
        elif "C_IDS" in r:
            meta = r
    return caps, meta


def row_metrics(path):
    b = open(path, "rb").read()
    assert len(b) == ROW * 4, (path, len(b))
    row = np.frombuffer(b, dtype="<f4")
    body = row[:VOCAB].astype(np.float64)
    pad = row[VOCAB:]
    nan = int(np.isnan(body).sum())
    posinf = int(np.isposinf(body).sum())
    neginf = int(np.isneginf(body).sum())
    fin = np.isfinite(body)
    if fin.sum() == 0:
        argmax_id, logit, top2, top5 = -1, None, [], []
    else:
        bodyf = np.where(fin, body, -np.inf)
        idx = np.argsort(bodyf)[::-1][:5]
        top5 = [int(i) for i in idx]
        argmax_id = top5[0]
        logit = float(bodyf[argmax_id])
        top2 = [float(bodyf[i]) for i in idx[:2]]
    margin = (top2[0] - top2[1]) if len(top2) == 2 else None
    return {"nan": nan, "posinf": posinf, "neginf": neginf,
            "pad_is_neginf6": bool(np.array_equal(pad, PAD)),
            "pad": [None if np.isneginf(x) else float(x) for x in pad],
            "argmax": argmax_id, "logit": logit, "margin": margin, "top5": top5,
            "finite_body": int(fin.sum())}


def kl_fp8_f16(l8, lf):
    """KL(fp8||f16) over softmax of both rows (body, finite-masked)."""
    fin = np.isfinite(l8) & np.isfinite(lf)
    a = np.where(fin, l8, -np.inf).astype(np.float64)
    b = np.where(fin, lf, -np.inf).astype(np.float64)
    la = a - a.max()
    pa = np.exp(la); pa /= pa.sum()
    lb = b - b.max()
    lse = np.log(np.exp(lb).sum())
    log_pb = lb - lse
    pb = np.exp(log_pb)
    mask = pa > 0
    return float(np.sum(pa[mask] * (np.log(pa[mask]) - log_pb[mask])))


def main():
    mf8, rf8, mf16, rf16, out = sys.argv[1:6]
    caps8, meta8 = load_manifest(mf8)
    caps16, meta16 = load_manifest(mf16)
    res = {"anchor_sha_expected": ANCHOR_SHA, "trees": {}, "cross": [], "verdict": {}}

    # per-tree metrics
    for label, caps, rowsdir in (("fp8", caps8, rf8), ("f16", caps16, rf16)):
        metrics = {}
        bad = []
        for (bat, pos), r in sorted(caps.items()):
            import os
            p = os.path.join(rowsdir, "%s-%s-pos%03d.bin" % (label, bat, pos))
            m = row_metrics(p)
            m["sha256"] = r["sha256"]
            metrics["%s@%d" % (bat, pos)] = m
            if m["nan"] or m["posinf"] or m["neginf"] or not m["pad_is_neginf6"]:
                bad.append("%s@%d nan=%d +inf=%d -inf=%d pad_ok=%s" %
                           (bat, pos, m["nan"], m["posinf"], m["neginf"], m["pad_is_neginf6"]))
        res["trees"][label] = {"captures": len(caps), "nonfinite_or_badpad": bad}

    # A anchor
    a8 = caps8.get(("A", 0)); a16 = caps16.get(("A", 0))
    res["verdict"]["A_fp8_sha"] = a8["sha256"] if a8 else None
    res["verdict"]["A_fp8_matches_anchor"] = bool(a8 and a8["sha256"] == ANCHOR_SHA)
    res["verdict"]["A_f16_sha"] = a16["sha256"] if a16 else None
    res["verdict"]["A_f16_matches_anchor"] = bool(a16 and a16["sha256"] == ANCHOR_SHA)

    # determinism D vs B (fp8)
    det = []
    for pos in sorted(set(range(8, 13)) | {7}):
        b = caps8.get(("B", pos)); d = caps8.get(("D", pos))
        det.append({"pos": pos, "B_sha": b["sha256"] if b else None,
                    "D_sha": d["sha256"] if d else None,
                    "identical": bool(b and d and b["sha256"] == d["sha256"])})
    res["verdict"]["determinism_fp8"] = det
    res["verdict"]["determinism_fp8_all"] = all(x["identical"] for x in det) and len(det) > 0

    # cross-tree comparison at every position present in both
    flips = []
    maxkl = 0.0; maxdlogit = 0.0; maxdlogit_pos = None
    cache_read_mismatch = []
    for (bat, pos), r8 in sorted(caps8.items()):
        r16 = caps16.get((bat, pos))
        if r16 is None:
            continue
        import os
        p8 = os.path.join(rf8, "fp8-%s-pos%03d.bin" % (bat, pos))
        p16 = os.path.join(rf16, "f16-%s-pos%03d.bin" % (bat, pos))
        l8 = np.frombuffer(open(p8, "rb").read(), dtype="<f4")[:VOCAB].astype(np.float64)
        lf = np.frombuffer(open(p16, "rb").read(), dtype="<f4")[:VOCAB].astype(np.float64)
        m8 = row_metrics(p8)
        m16 = row_metrics(p16)
        agree = m8["argmax"] == m16["argmax"]
        t5ov = len(set(m8["top5"]) & set(m16["top5"]))
        fin = np.isfinite(l8) & np.isfinite(lf)
        dmax = float(np.max(np.abs(np.where(fin, l8 - lf, 0.0))))
        kl = kl_fp8_f16(l8, lf)
        rec = {"battery": bat, "pos": pos, "top1_agree": agree,
               "fp8_argmax": m8["argmax"], "f16_argmax": m16["argmax"],
               "fp8_margin": m8["margin"], "f16_margin": m16["margin"],
               "top5_overlap": t5ov, "max_abs_dlogit": dmax, "kl_fp8_f16": kl,
               "cache_read": pos in CACHE_READ_POSITIONS.get(bat, set())}
        if dmax > maxdlogit:
            maxdlogit, maxdlogit_pos = dmax, (bat, pos)
        maxkl = max(maxkl, kl)
        if not agree:
            band = ("defect-evidence" if (m16["margin"] or 0) >= 0.5
                    else "inconclusive-near-tie" if (m16["margin"] or 0) < 0.05
                    else "flip-recorded")
            rec["flip_band"] = band
            flips.append(rec)
            if rec["cache_read"]:
                cache_read_mismatch.append(rec)
        res["cross"].append(rec)

    res["verdict"]["max_kl_fp8_f16"] = maxkl
    res["verdict"]["max_abs_dlogit"] = maxdlogit
    res["verdict"]["max_abs_dlogit_pos"] = maxdlogit_pos
    res["verdict"]["flips"] = flips
    res["verdict"]["cache_read_top1_mismatches"] = cache_read_mismatch

    # acceptance
    fp8_bad = res["trees"]["fp8"]["nonfinite_or_badpad"]
    res["verdict"]["reject_nonfinite"] = bool(fp8_bad)
    res["verdict"]["window_invalid_A"] = not res["verdict"]["A_fp8_matches_anchor"]
    all_finite = not fp8_bad and not res["trees"]["f16"]["nonfinite_or_badpad"]
    res["verdict"]["reader_works"] = bool(all_finite and not cache_read_mismatch
                                          and res["verdict"]["A_fp8_matches_anchor"])
    with open(out, "w") as f:
        json.dump(res, f, indent=1)
    # summary to stdout
    print("captures fp8=%d f16=%d" % (res["trees"]["fp8"]["captures"], res["trees"]["f16"]["captures"]))
    print("A fp8 sha:", res["verdict"]["A_fp8_sha"], "== anchor:", res["verdict"]["A_fp8_matches_anchor"])
    print("A f16 sha:", res["verdict"]["A_f16_sha"], "== anchor:", res["verdict"]["A_f16_matches_anchor"])
    print("fp8 nonfinite/badpad rows:", len(fp8_bad), fp8_bad[:5])
    print("f16 nonfinite/badpad rows:", len(res["trees"]["f16"]["nonfinite_or_badpad"]),
          res["trees"]["f16"]["nonfinite_or_badpad"][:5])
    print("determinism fp8 all:", res["verdict"]["determinism_fp8_all"])
    print("max KL(fp8||f16):", maxkl, " max|dlogit|:", maxdlogit, "at", maxdlogit_pos)
    print("top-1 flips:", len(flips))
    for f_ in flips[:20]:
        print("  FLIP", f_["battery"], "@", f_["pos"], "band:", f_.get("flip_band"),
              "f16_margin:", f_["f16_margin"], "fp8_argmax:", f_["fp8_argmax"], "f16_argmax:", f_["f16_argmax"])
    print("cache-read top-1 mismatches:", len(cache_read_mismatch))
    print("VERDICT reader_works:", res["verdict"]["reader_works"],
          "| reject_nonfinite:", res["verdict"]["reject_nonfinite"],
          "| window_invalid_A:", res["verdict"]["window_invalid_A"])


if __name__ == "__main__":
    main()
