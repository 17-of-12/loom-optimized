#!/usr/bin/env python3
"""w22b-rowdiff.py — EXP-2 row-difference instrument for kl-patch-seq logit captures (venus side).

Spec: W22-B REPORT §4.3.2 (tools/c2/refbase-20261215/w22b-logit-export/REPORT.md). For
position-matched rows of two kl_capture.py outputs:

  * max|Δv|   on the softcapped (stored) values
  * max|Δx|   after inverting the softcap exactly: the kernel stores v = 30·tanh(x/30)
              (llm.loom @g_logits_export/@g_logits_capture: 30·(1 − 2/(e^(2x/30)+1)),
              sc_k = 0.03333333333333333, sc_cap = 30.0), so x = 30·atanh(v/30) recovers
              the raw logit up to the f32 rounding of v. Near saturation the inverse is
              ill-conditioned (δx ≈ cosh²(x/30)·δv), so columns whose stored value is
              exactly ±30.0 (f32 tanh saturation) are EXCLUDED from max|Δx| and counted;
              a column saturated in one row and not the other is a "saturation crossing".
              A well-conditioned subset (|x| < 15 in both rows) is reported alongside.
  * columnwise ULP histogram of the stored f32 (offset-binary bit-distance buckets),
    with the ≤1-ULP vs >1-ULP split W22-B asks for
  * argmax index/value (capped and recovered-raw), top1−top2 margin, count of argmax
    changes, and the number of columns tied at the top (saturation creates ties; an
    argmax among tied columns is not a change)
  * the W22-B rule-4 instrument check, in its sound form (below).

RULE-4 CORRECTION (recorded deviation from the W22-B pre-registration, §4.5 rule 4):
W22-B wrote "max|Δx_raw| < top1 − top2 AND different argmax → impossible". The
sound version of that bound: with d = max|Δx| over the comparable columns and
m = max(margin_a, margin_b), a flip (δb1 − δa1 > gap ≥ margin, and |δ| ≤ d per
column) requires

    argmax_a ≠ argmax_b  ⟹  d > m / 2

(so d ≤ m/2 with a differing argmax is a contradiction — an instrument failure).
The literal W22-B threshold (d < m) is NOT a sound impossibility bound: any pair
with m/2 < d < m and a differing argmax is a legitimate, possible flip. This
tool therefore flags IMPOSSIBLE (instrument failure, stop) when

    argmax differs AND d ≤ m / 2

treats the literal zone m/2 < d < m as OK-with-note ("W22-B's literal rule would
have flagged this; deviation recorded"), and reserves WARN for the undefined
cases: differing argmax with non-finite/zero margins, or tied top-1 (n_tied > 1,
where "the argmax" is ill-defined; ties come from f32 saturation at ±30.0).
Margins: raw-recovered where both rows have a finite raw margin, else capped.
Because the sound bound is a theorem over comparable columns, an IMPOSSIBLE flag
can only fire on data that is not what it claims to be (e.g. a saturation
crossing hiding the real difference outside the comparable set) — which is
exactly what "stop and investigate before scoring anything" is for.

Usage (venus; numpy required — scoring side, not casper):
  w22b-rowdiff.py <prefixA> <prefixB> [prefixB2 ...] [--json out.json]
  w22b-rowdiff.py --selftest

<prefix> is the kl_capture.py out-prefix: <prefix>.bin (rows concatenated in
position order, 800256 B each) + <prefix>.meta.json ({"chunk", "positions",
"row_sha256"}). Rows are matched by position; positions present in only one
side are reported as unmatched (arms legitimately capture different position
sets). Exit: 0 ok; nonzero = named refusal (pad sentinel, length mismatch, no
shared positions, NaN body); 3 = selftest failure.

Claim class: `tested` on venus (synthetic selftest). The selftest proves the
inverse round-trips the W22-B-stated store formula and the decision logic; it
does NOT prove bit-exact agreement with the kernel's f32 instruction sequence —
that is the window-side tie-out (§4.3.4 argmax-vs-first-token).
"""
import hashlib
import json
import struct
import sys
import tempfile
import os

PADDED = 200064
VOCAB = 200058            # softcapped columns; the last 6 f32 are the pad sentinel
ROW_BYTES = PADDED * 4    # 800256
PAD_SENTINEL = (0x80644000,) * 6
CAP = 30.0
WELLCOND = 15.0           # |x| below this: inverse softcap is well-conditioned

try:
    import numpy as np
except ImportError:  # pragma: no cover
    sys.stderr.write("w22b-rowdiff.py: numpy is required (venus scoring side)\n")
    sys.exit(2)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def load_capture(prefix):
    """Read <prefix>.bin + <prefix>.meta.json -> ({position: row_bytes}, meta)."""
    meta = json.load(open(prefix + ".meta.json"))
    raw = open(prefix + ".bin", "rb").read()
    positions = meta["positions"]
    if len(raw) != len(positions) * ROW_BYTES:
        raise SystemExit("REFUSED: %s bin/meta length mismatch (%d B vs %d positions)"
                         % (prefix, len(raw), len(positions)))
    if len(set(positions)) != len(positions):
        raise SystemExit("REFUSED: duplicate positions in %s.meta.json" % prefix)
    return {p: raw[i * ROW_BYTES:(i + 1) * ROW_BYTES] for i, p in enumerate(sorted(positions))}, meta


def gate_pad(row, label):
    pad = struct.unpack("<6I", row[-24:])
    if pad != PAD_SENTINEL:
        raise SystemExit("REFUSED: %s row pad %s != 0x80644000 x6" % (label, [hex(x) for x in pad]))


def row_to_f32(row, label):
    """-> (body as float64 for arithmetic, body as f32 dtype). Pad-gated."""
    gate_pad(row, label)
    arr = np.frombuffer(row, dtype="<f4")
    body32 = np.ascontiguousarray(arr[:VOCAB])
    body = body32.astype(np.float64)
    if np.isnan(body).any():
        raise SystemExit("REFUSED: %s body has NaN" % label)
    return body, body32


def f32_mono(b32):
    """IEEE-754 f32 bit patterns (uint32) -> monotonic int64 (ULP ruler).

    +0.0 and -0.0 map to the same value (they compare equal); adjacent representable
    floats differ by exactly 1 in this ordering, so |mono(a) - mono(b)| is the ULP
    distance between a and b.
    """
    b = b32.view(np.uint32).astype(np.uint64)
    neg = (b & np.uint64(0x80000000)) != 0
    mono = np.where(neg,
                    np.uint64(0xFFFFFFFF) - b + np.uint64(1),
                    b + np.uint64(0x80000000))
    return mono.astype(np.int64)


ULP_BUCKETS = [("=0", 0, 0), ("=1", 1, 1), ("2-4", 2, 4), ("5-16", 5, 16),
               ("17-64", 17, 64), ("65-256", 65, 256), (">256", 257, None)]


def ulp_hist(ulp):
    hist = {}
    for name, lo, hi in ULP_BUCKETS:
        if hi is None:
            hist[name] = int((ulp >= lo).sum())
        else:
            hist[name] = int(((ulp >= lo) & (ulp <= hi)).sum())
    le1 = int((ulp <= 1).sum())
    return {"hist": hist, "le_1_ulp": le1, "gt_1_ulp": int(len(ulp) - le1),
            "max_ulp": int(ulp.max()) if len(ulp) else 0}


def softcap_inverse(v):
    """x = 30·atanh(v/30) in f64; saturated columns (|v| >= 30.0) -> ±inf."""
    r = v / CAP
    out = np.full_like(v, np.nan)
    ok = np.abs(r) < 1.0
    out[ok] = CAP * np.arctanh(r[ok])
    sat = ~ok
    out[sat & (v > 0)] = np.inf
    out[sat & (v < 0)] = -np.inf
    return out, sat


def top1_top2(body):
    """(argmax idx, top1, top2, n_tied_top1) on the given values."""
    i1 = int(np.argmax(body))
    t1 = body[i1]
    n_tied = int((body == t1).sum())
    mask = np.arange(len(body)) != i1
    t2 = body[mask].max()
    return i1, float(t1), float(t2), n_tied


def rule4_decide(differs, d, m_a, m_b, ambiguous=False):
    """The shipped instrument check. Returns (status, note).

    status OK | WARN | IMPOSSIBLE. d = max|Δx| over comparable columns (None if
    none comparable); m_a/m_b = margins (None = not finite; the caller passes the
    capped fallback in that case). Sound bound: differs ⟹ d > max(m)/2, so
    d <= max(m)/2 + differs is a contradiction. The literal-W22-B zone
    (max(m)/2 < d < max(m)) is a possible flip: OK with a recorded-deviation note.
    """
    if not differs:
        return "OK", "argmax unchanged"
    ms = [m for m in (m_a, m_b) if m is not None]
    m_max = max(ms) if ms else 0.0
    if d is None or m_max <= 0:
        return "WARN", "argmax differs; raw margins not finite or zero — inspect"
    if d <= m_max / 2.0:
        if ambiguous:
            return "WARN", ("d=%.6g <= max(margin)/2=%.6g with tied top-1 "
                            "(ambiguous argmax) — inspect" % (d, m_max / 2.0))
        return "IMPOSSIBLE", ("d=%.6g <= max(margin)/2=%.6g with different argmax: "
                              "instrument failure — stop and investigate" % (d, m_max / 2.0))
    if d < m_max:
        return "OK", ("argmax differs; literal-W22-B zone d=%.6g < max(margin)=%.6g "
                      "but sound bound d > max/2=%.6g says possible — deviation recorded"
                      % (d, m_max, m_max / 2.0))
    return "OK", "argmax differs with sufficient margin"


def compare_rows(row_a, row_b, pos):
    """Full comparison of one position-matched row pair. row_*: 800256 B."""
    va, ba = row_to_f32(row_a, "A@%d" % pos)
    vb, bb = row_to_f32(row_b, "B@%d" % pos)

    # capped (stored) comparison
    dv = np.abs(va - vb)
    max_dv = float(dv.max())
    ia, t1a, t2a, tie_a = top1_top2(va)
    ib, t1b, t2b, tie_b = top1_top2(vb)
    margin_a_cap, margin_b_cap = t1a - t2a, t1b - t2b

    # ULP distance on the stored f32 bits
    ulp = np.abs(f32_mono(ba) - f32_mono(bb))
    ulp_out = ulp_hist(ulp)

    # softcap-exact inverse
    xa, sat_a = softcap_inverse(va)
    xb, sat_b = softcap_inverse(vb)
    n_sat_a, n_sat_b = int(sat_a.sum()), int(sat_b.sum())
    n_cross = int((sat_a ^ sat_b).sum())
    both_fin = np.isfinite(xa) & np.isfinite(xb)
    n_comp = int(both_fin.sum())
    cols = np.arange(len(xa))
    if n_comp:
        dx = np.abs(xa[both_fin] - xb[both_fin])
        max_dx = float(dx.max())
        wc = both_fin & (np.abs(xa) < WELLCOND) & (np.abs(xb) < WELLCOND)
        max_dx_wc = float(np.abs(xa[wc] - xb[wc]).max()) if wc.any() else None
    else:
        max_dx, max_dx_wc = None, None

    ia_r = int(np.argmax(np.where(both_fin, xa, -np.inf))) if n_comp else -1
    ib_r = int(np.argmax(np.where(both_fin, xb, -np.inf))) if n_comp else -1
    t1ar = float(xa[ia_r]) if (n_comp and np.isfinite(xa[ia_r])) else None
    t1br = float(xb[ib_r]) if (n_comp and np.isfinite(xb[ib_r])) else None
    margin_a_raw = margin_b_raw = None
    if t1ar is not None:
        m2a = np.where(both_fin & (cols != ia_r), xa, -np.inf).max()
        margin_a_raw = t1ar - float(m2a) if np.isfinite(m2a) else None
    if t1br is not None:
        m2b = np.where(both_fin & (cols != ib_r), xb, -np.inf).max()
        margin_b_raw = t1br - float(m2b) if np.isfinite(m2b) else None

    argmax_changed_cap = ia != ib
    argmax_changed_raw = n_comp > 0 and ia_r != ib_r

    m_as = margin_a_raw if margin_a_raw is not None else margin_a_cap
    m_bs = margin_b_raw if margin_b_raw is not None else margin_b_cap
    differs = argmax_changed_raw or argmax_changed_cap
    ambiguous = (tie_a > 1) or (tie_b > 1)
    status, note = rule4_decide(differs, max_dx, m_as, m_bs, ambiguous)

    return {
        "position": pos,
        "row_sha256_a": sha256_bytes(row_a),
        "row_sha256_b": sha256_bytes(row_b),
        "capped": {"max_abs_dv": max_dv,
                   "argmax_a": {"idx": ia, "value": t1a, "n_tied_top1": tie_a},
                   "argmax_b": {"idx": ib, "value": t1b, "n_tied_top1": tie_b},
                   "margin_a": margin_a_cap, "margin_b": margin_b_cap,
                   "argmax_changed": argmax_changed_cap},
        "raw": {"n_saturated_a": n_sat_a, "n_saturated_b": n_sat_b,
                "n_saturation_crossing": n_cross, "n_comparable": n_comp,
                "max_abs_dx": max_dx, "max_abs_dx_wellcond": max_dx_wc,
                "argmax_a": {"idx": ia_r, "value": t1ar},
                "argmax_b": {"idx": ib_r, "value": t1br},
                "margin_a": margin_a_raw, "margin_b": margin_b_raw,
                "argmax_changed": argmax_changed_raw},
        "ulp": ulp_out,
        "rule4": {"status": status, "note": note, "d_max_abs_dx": max_dx,
                  "max_margin_used": max(m_as, m_bs), "argmax_differs": differs,
                  "ambiguous_top1": ambiguous},
    }


def run_diff(pairs, json_out=None):
    """pairs: list of (pos, row_a_bytes, row_b_bytes)."""
    results = [compare_rows(ra, rb, pos) for pos, ra, rb in pairs]
    out = {"n_positions": len(results),
           "n_argmax_changed": sum(1 for r in results if r["capped"]["argmax_changed"]),
           "rule4": {s: sum(1 for r in results if r["rule4"]["status"] == s)
                     for s in ("OK", "WARN", "IMPOSSIBLE")},
           "positions": results}
    if json_out:
        with open(json_out, "w") as fh:
            json.dump(out, fh, indent=1)
    for r in results:
        c, x = r["capped"], r["raw"]
        print("pos %d: max|Δv|=%.6g max|Δx|=%s (wc %s) argmax %s->%s changed=%s rule4=%s"
              % (r["position"], c["max_abs_dv"],
                 ("%.6g" % x["max_abs_dx"]) if x["max_abs_dx"] is not None else "n/a",
                 ("%.6g" % x["max_abs_dx_wellcond"]) if x["max_abs_dx_wellcond"] is not None else "n/a",
                 c["argmax_a"]["idx"], c["argmax_b"]["idx"],
                 c["argmax_changed"], r["rule4"]["status"]))
        print("    ulp: %s" % r["ulp"]["hist"])
    return out


def main_diff(argv):
    json_out = None
    if "--json" in argv:
        i = argv.index("--json")
        json_out = argv[i + 1]
        del argv[i:i + 2]
    if len(argv) < 2:
        raise SystemExit(__doc__)
    prefixes = argv
    caps = [load_capture(p) for p in prefixes]
    base = caps[0][0]
    pairs = []
    for other in caps[1:]:
        shared = sorted(set(base) & set(other[0]))
        if not shared:
            raise SystemExit("REFUSED: no position-matched rows between %s and others"
                             % prefixes[0])
        for p in shared:
            pairs.append((p, base[p], other[0][p]))
    unmatched = []
    if len(caps) > 1:
        unmatched = sorted(set(base) - set().union(*[set(o[0]) for o in caps[1:]]))
    out = run_diff(pairs, json_out)
    out["unmatched_positions_in_A"] = unmatched
    if json_out:
        with open(json_out, "w") as fh:
            json.dump(out, fh, indent=1)
    print("compared %d position(s); unmatched in A: %s" % (len(pairs), unmatched or "none"))


# --------------------------------------------------------------------- selftest
def _synth_row(values_f32, pad_ok=True):
    """Build a synthetic 800256 B row: body f32 + pad sentinel (or bad pad)."""
    body = np.ascontiguousarray(np.asarray(values_f32, dtype="<f4"))
    row = body.tobytes()
    row += np.asarray(list(PAD_SENTINEL) if pad_ok else [0x7F800000] * 6,
                      dtype="<u4").tobytes()
    assert len(row) == ROW_BYTES, len(row)
    return row


def _softcap_f32(x):
    """Mirror the W22-B-stated kernel store in f32: v = 30·(1 − 2/(e^(2x/30)+1))."""
    x = np.asarray(x, dtype=np.float64)
    v = CAP * (1.0 - 2.0 / (np.exp(2.0 * x / CAP) + 1.0))
    return np.clip(v, -CAP, CAP).astype(np.float32)


def selftest():
    fails = []

    def check(name, cond, detail=""):
        print("%-62s %s %s" % (name, "PASS" if cond else "FAIL", detail))
        if not cond:
            fails.append(name)

    rng = np.random.default_rng(20261217)

    # 1. softcap round-trip in the well-conditioned region: ULP error small
    x = rng.uniform(-12.0, 12.0, size=5000)
    v = _softcap_f32(x)
    x_rec, sat = softcap_inverse(v.astype(np.float64))
    check("roundtrip: no false saturation in |x|<=12", not sat.any())
    ulp_rt = np.abs(f32_mono(x_rec.astype(np.float32)) - f32_mono(x.astype(np.float32)))
    check("roundtrip: max ULP error <= 8 (got %d)" % ulp_rt.max(), ulp_rt.max() <= 8)

    # 2. saturation handling: |x| large -> stored exactly +-30 -> inverse +-inf, counted
    xs = np.array([1000.0, -1000.0])
    vs = _softcap_f32(xs)
    check("saturation: |x|=1000 stores +-30.0 exactly",
          float(vs[0]) == 30.0 and float(vs[1]) == -30.0)
    inv, sat2 = softcap_inverse(vs.astype(np.float64))
    check("saturation: inverse +-inf, sat counted (got %d)" % sat2.sum(),
          int(sat2.sum()) == 2 and np.isinf(inv[0]) and inv[0] > 0
          and np.isinf(inv[1]) and inv[1] < 0)

    # 3. ULP ruler: adjacent floats = 1 ULP; +-0 same; sign ordering monotonic
    a = np.array([0.0, 1.0, -1.0, 0.0, 3.4e38, -3.4e38], dtype=np.float32)
    b = np.nextafter(a, np.float32(np.inf))
    m = f32_mono(a)
    check("ulp ruler: nextafter = 1 ULP (max %d)" % int(np.abs(f32_mono(b) - m).max()),
          int(np.abs(f32_mono(b) - m).max()) == 1)
    check("ulp ruler: +-0 map equal",
          f32_mono(np.array([0.0], np.float32))[0] == f32_mono(np.array([-0.0], np.float32))[0])
    check("ulp ruler: monotonic across sign",
          f32_mono(np.array([-3.4e38], np.float32))[0] < f32_mono(np.array([3.4e38], np.float32))[0])

    # 4. identical rows: zero diff, all ULP 0, argmax unchanged, rule4 OK
    body = rng.normal(0.0, 3.0, size=VOCAB).astype(np.float32)
    row = _synth_row(body)
    r = compare_rows(row, row, 7)
    check("identical rows: max|Δv|==0, max|Δx|==0",
          r["capped"]["max_abs_dv"] == 0.0 and r["raw"]["max_abs_dx"] == 0.0)
    check("identical rows: ulp all 0", r["ulp"]["hist"]["=0"] == VOCAB)
    check("identical rows: rule4 OK", r["rule4"]["status"] == "OK")

    # 5. known small perturbation on a deterministic body: no flip, rule4 OK
    body2 = np.zeros(VOCAB, dtype=np.float32)
    body2[0] = 12.0; body2[100] = 1.0
    body2p = body2.copy(); body2p[100] = np.float32(1.25)
    r = compare_rows(_synth_row(body2), _synth_row(body2p), 8)
    check("perturbation: max|Δv| > 0", r["capped"]["max_abs_dv"] > 0.0)
    check("perturbation: argmax unchanged", not r["capped"]["argmax_changed"])
    check("perturbation: rule4 OK", r["rule4"]["status"] == "OK")

    # 6. argmax flip WITH sufficient margin (deterministic): rule4 OK
    body3 = np.zeros(VOCAB, dtype=np.float32)
    body3[0] = 12.0; body3[1] = 6.0            # margin 6
    body3f = body3.copy()
    body3f[VOCAB - 1] = 26.0                   # flip; d >= 14 > 6 = max(m)/2? max(m)=14 -> /2=7; 14>7 OK
    r = compare_rows(_synth_row(body3), _synth_row(body3f), 9)
    check("flip w/ margin: argmax changed", r["capped"]["argmax_changed"])
    check("flip w/ margin: rule4 OK (d > max/2)", r["rule4"]["status"] == "OK",
          "d=%.4g maxmargin=%.4g" % (r["rule4"]["d_max_abs_dx"], r["rule4"]["max_margin_used"]))

    # 7. rule-4 decision table on the SHIPPED function (not a copy).
    #    Sound bound: differs ⟹ d > max(m)/2; d <= max(m)/2 + differs = contradiction.
    check("rule4: (d=4, m=10, differs) -> IMPOSSIBLE",
          rule4_decide(True, 4.0, 10.0, 10.0)[0] == "IMPOSSIBLE")
    check("rule4: (d=5=m/2, m=10, differs) -> IMPOSSIBLE (boundary is sound)",
          rule4_decide(True, 5.0, 10.0, 10.0)[0] == "IMPOSSIBLE")
    check("rule4: (d=5.0001, m=10, differs) -> OK + literal-zone note",
          rule4_decide(True, 5.0001, 10.0, 10.0)[0] == "OK"
          and "literal" in rule4_decide(True, 5.0001, 10.0, 10.0)[1])
    check("rule4: (d=4, m=6, differs) -> OK + literal-zone note (4 > 3)",
          rule4_decide(True, 4.0, 6.0, 6.0)[0] == "OK"
          and "literal" in rule4_decide(True, 4.0, 6.0, 6.0)[1])
    check("rule4: (d=11, m=10, differs) -> OK (d >= m)",
          rule4_decide(True, 11.0, 10.0, 10.0)[0] == "OK"
          and "literal" not in rule4_decide(True, 11.0, 10.0, 10.0)[1])
    check("rule4: (d=4, m=10, same argmax) -> OK",
          rule4_decide(False, 4.0, 10.0, 10.0)[0] == "OK")
    check("rule4: (d=1, m=10, differs, ambiguous top-1) -> WARN",
          rule4_decide(True, 1.0, 10.0, 10.0, True)[0] == "WARN")

    # 8. end-to-end refusal paths: bad pad, NaN body
    try:
        compare_rows(_synth_row(body2, pad_ok=False), row, 11)
        check("refusal: bad pad rejected", False)
    except SystemExit as e:
        check("refusal: bad pad rejected", "pad" in str(e))
    body_nan = body2.copy(); body_nan[5] = np.nan
    try:
        compare_rows(_synth_row(body_nan), row, 12)
        check("refusal: NaN body rejected", False)
    except SystemExit as e:
        check("refusal: NaN body rejected", "NaN" in str(e))

    # 9. file-level: no shared positions, length mismatch, happy path + json
    with tempfile.TemporaryDirectory() as td:
        pa = os.path.join(td, "A")
        pb = os.path.join(td, "B")
        json.dump({"chunk": 1, "positions": [5], "row_sha256": {}}, open(pa + ".meta.json", "w"))
        open(pa + ".bin", "wb").write(row)
        json.dump({"chunk": 1, "positions": [6], "row_sha256": {}}, open(pb + ".meta.json", "w"))
        open(pb + ".bin", "wb").write(row)
        try:
            main_diff([pa, pb])
            check("refusal: no shared positions", False)
        except SystemExit as e:
            check("refusal: no shared positions", "no position" in str(e))
        open(pb + ".bin", "wb").write(row[:-4])
        try:
            load_capture(pb)
            check("refusal: bin/meta length mismatch", False)
        except SystemExit as e:
            check("refusal: bin/meta length mismatch", "length mismatch" in str(e))
        json.dump({"chunk": 1, "positions": [5], "row_sha256": {}}, open(pb + ".meta.json", "w"))
        open(pb + ".bin", "wb").write(row)
        outj = os.path.join(td, "out.json")
        main_diff([pa, pb, "--json", outj])
        d = json.load(open(outj))
        check("e2e main_diff writes json with 1 position", d["n_positions"] == 1)

    print()
    if fails:
        print("SELFTEST FAIL (%d): %s" % (len(fails), fails))
        sys.exit(3)
    print("SELFTEST PASS: all w22b-rowdiff checks green")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--selftest":
        selftest()
    else:
        main_diff(sys.argv[1:])