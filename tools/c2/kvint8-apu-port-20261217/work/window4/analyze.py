#!/usr/bin/env python3
"""analyze.py — s52-window-20261212: the ONLY interpreter of the window's records.

The driver measures and records; this file decides (and, per trap 20, no number in the
report is ever a ratio of per-arm means taken across a drifting session — that is exactly
how a void window once reported +3.3 %). Everything here is paired: pair i is one A round
and one B round, and the statistics are built from the per-pair differences.

The statistic functions (median, binom_sf, k_for, the round-value recomputation, the
suspect rule and the bar rule) are ported verbatim from
tools/c2/apu-spanl1-lds-20261203/gate_spanl1.py, the gate that produced the ledger row-15
number this window predicts against. That is not decoration:

    analyze.py --selftest

re-runs the whole pipeline on that window's own records and must reproduce its published
RESULT dict and its published verdict (PASS, ratio 0.24172, 16/16, p = 1.5e-05) plus the
synthetic windows covering every verdict this window's plan pre-registers (CONFIRMED, the
null / out-of-band / no-sign falsifiers, insufficient, and the two gate failures). That is
the proof that the analyzer is not inverted — an analyzer that reports the anchor window's
-24.2 % as a regression would fail the first expectation.

It also runs the G3_POOL cases added on 2026-12-18: synthetic 16-pair windows whose
pool_after carries the committed bytes in each of the two shapes the campaign records (the
flat {"committed": N} of the anchor schema, the nested {"retained": {"committed_bytes": N}}
of driver.py) must be read, must pass inside the pre-registered +/-5 % band and must FAIL
outside it — the s52 read of flat keys alone made G3 pass by absence on real records.

Usage:
  analyze.py --records PATH [--plan PATH] [--out PATH] [--quiet]
  analyze.py --selftest [--verbose]
  analyze.py --prior-window PATH           (that window's records + plan, prints its verdict)

Exit codes: 0 verdict produced, 1 gate/verdict failure or unreadable input, 2 usage.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- ported primitives
# (verbatim from tools/c2/apu-spanl1-lds-20261203/gate_spanl1.py — the anchor gate)

def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def median(vals):
    vals = sorted(vals)
    n = len(vals)
    if n == 0:
        return None
    mid = n // 2
    return vals[mid] if n % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def binom_sf(k, n):
    """P(X >= k) for X ~ Binomial(n, 0.5), exact."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return sum(math.comb(n, j) for j in range(k, n + 1)) / float(2 ** n)


def k_for(n):
    """k(16) = 13 (p = 0.0106); for n > 16 the smallest k with P(X >= k | n, 0.5) <= 0.01."""
    if n == 16:
        return 13
    k = n + 1
    while k > 0 and binom_sf(k, n) > 0.01:
        k -= 1
    return max(k, 1)


def recompute_round_value(rec):
    """Round value = median over the rows of 1000 * gen_s / completion_tokens. Recomputed
    from rows[], never trusted from the record."""
    vals = []
    for r in rec.get("rows") or []:
        comp = _num(r.get("completion"))
        gen = _num(r.get("gen_s"))
        if comp and gen and r.get("ok") is True:
            vals.append(1000.0 * gen / comp)
    return median(vals)


def round_value(rec):
    """The value used in the statistic: the record's stored decode_ms_tok if present (the
    anchor gate's convention — the stored number is validated against the recompute by G2),
    otherwise the recomputation. Medians must be built from one consistent source."""
    v = _num(rec.get("decode_ms_tok"))
    return v if v is not None else recompute_round_value(rec)


# ---------------------------------------------------------------- plan views
def load_plan(path):
    with open(path) as fh:
        return json.load(fh)


def scheme_of(plan):
    return (plan.get("statistic") or {}).get("verdict_scheme") or "classic"


def series_spec(plan, series):
    """The per-series spec under both plan schemas: rows, per_row rules, per_round rules,
    role, max_tokens, temperature."""
    meas = plan.get("measurement") or {}
    series_block = meas.get("series") or {}
    if series in series_block:
        s = dict(series_block[series])
        s.setdefault("rows", meas.get("rows", 4))
        return s
    if series == "S1" and meas.get("rows"):
        # the apu-spanl1-lds-20261203 schema
        fixed = (plan.get("protocol") or {}).get("validity_fixed") or {}
        return {"role": "decision", "rows": meas["rows"],
                "per_row": fixed.get("per_row", {}), "per_round": fixed.get("per_round", {}),
                "max_tokens": meas.get("max_tokens"), "temperature": meas.get("temperature")}
    return None


def plan_memory_bytes(plan):
    """Pool-size strings the plan declares, schema-agnostic. The s52 anchor plan declares
    them in `service.memory_bytes`; this campaign's prereg-v2 plans leave `service` null and
    declare `memory_bytes` per arm entry (both arms '64gib'). An empty set means the plan
    declares nothing, which the G3 rule accepts exactly as its own `[]` alternative did."""
    out = set()
    service = plan.get("service")
    if isinstance(service, dict) and service.get("memory_bytes") is not None:
        out.add(str(service["memory_bytes"]))
    for arm in (plan.get("arms") or {}).values():
        if isinstance(arm, dict) and arm.get("memory_bytes") is not None:
            out.add(str(arm["memory_bytes"]))
    return out


def bar_spec(plan):
    b = (plan.get("statistic") or {}).get("bar")
    if isinstance(b, dict):
        return _num(b.get("default")), b
    return _num(b), {"default": b} if b is not None else {}


def bar_decision_path(records_path):
    return os.path.join(os.path.dirname(os.path.abspath(records_path)), "bar-decision.json")


def resolve_bar(plan, records, records_path):
    """The anchor window's rule: default 0.05, or — when a bar-decision.json exists next to
    the records — re-derived from arm A's own data and checked against the file. A bar file
    whose utc does not precede the first arm-B round is refused (the bar cannot be chosen
    after the treatment arm has been measured)."""
    default, _ = bar_spec(plan)
    bar = default if default is not None else 0.05
    path = bar_decision_path(records_path)
    if not os.path.exists(path):
        return bar, "bar: %s (no bar-decision.json; the default stands)" % bar
    try:
        with open(path) as fh:
            dec = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        return bar, "bar: %s (bar-decision.json unreadable: %s)" % (bar, str(exc)[:120])
    a_vals = [round_value(r) for r in records
              if r.get("rec") == "round" and r.get("arm") == "A"]
    a_vals = [v for v in a_vals if v is not None]
    first_b = min([r.get("utc", "") for r in records if r.get("rec") == "round"
                   and r.get("arm") == "B"] or [""])
    utc = dec.get("utc")
    if first_b and (not utc or utc >= first_b):
        return bar, "bar: %s (bar-decision.json utc %r does not precede the first B round %r)" % (
            bar, utc, first_b)
    if len(a_vals) >= 16:
        med = median(a_vals)
        mad = median([abs(v - med) for v in a_vals])
        mad_ratio = mad / med if med else 0.0
        derived = 0.05
        if mad_ratio > 0.025:
            derived = min(0.10, max(0.05, 2.0 * mad_ratio))
        file_bar = _num(dec.get("bar"))
        if file_bar is not None and abs(derived - file_bar) <= 1e-9:
            return derived, ("bar re-derived from arm A: mad_ratio=%.4f -> bar=%.4f "
                             "(file says %s)" % (mad_ratio, derived, file_bar))
        return bar, ("bar: file says %s, rule derives %s — MISMATCH, the default %s stands"
                     % (file_bar, derived, bar))
    return bar, "bar: arm A has %d rounds (< 16); the default %s stands (file says %s)" % (
        len(a_vals), bar, dec.get("bar"))


# ---------------------------------------------------------------- records
def load_records(path):
    out = []
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def round_index(rec):
    """Pair identity, schema-agnostic: the explicit pair_index, else the digit suffix of the
    round name (A01 -> 1)."""
    i = rec.get("pair_index")
    if isinstance(i, int):
        return i
    name = str(rec.get("round") or "")
    digits = "".join(ch for ch in name if ch.isdigit())
    return int(digits) if digits else None


def round_series(rec):
    return (rec.get("shape") or "S1").upper()


def pool_committed(rec, key="pool_after"):
    """Committed pool bytes of a round record, schema-agnostic.

    Two pool schemas exist in this campaign's records:
      * driver.py (windows 2 and 3) records the /v1/status snapshot nested:
        {"backing": ..., "retained": {"limit_bytes", "reserved_bytes", "committed_bytes",
        "cached_bytes", "peak_bytes", ...}, "storage": {...}, "workspace": {...}}
      * the s52/apu-spanl1 anchor schema wrote it flat: {"committed": N} (or a bare number).
    Reading only the flat keys made every real round of windows 2 and 3 return None, so
    G3_POOL passed by absence while the bytes were in the records all along (fixed
    2026-12-18; recorded as an amendment in each plan). The nested value is preferred when
    both forms are present, then `committed`, then `committed_bytes`, then a bare number."""
    p = rec.get(key)
    if isinstance(p, dict):
        retained = p.get("retained")
        if isinstance(retained, dict):
            nested = _num(retained.get("committed_bytes"))
            if nested is not None:
                return nested
        if _num(p.get("committed")) is not None:
            return _num(p.get("committed"))
        return _num(p.get("committed_bytes"))
    return _num(p)


def round_valid(rec, plan, series):
    """Validity recomputed from the record (trap 20 discipline: never trust the flag), and a
    record that marks itself invalid is invalid."""
    spec = series_spec(plan, series)
    if spec is None:
        return False, ["no plan spec for series %s" % series]
    pr = spec.get("per_row") or {}
    rows = rec.get("rows") or []
    reasons = []
    want = int(spec.get("rows", len(rows) or 1))
    if len(rows) != want:
        reasons.append("rows=%d, expected %d" % (len(rows), want))
    for r in rows:
        tag = r.get("session") or r.get("key") or "?"
        if r.get("ok") is not True:
            reasons.append("%s: ok=%r %s" % (tag, r.get("ok"), str(r.get("error"))[:80]))
            continue
        allowed = pr.get("finish_allowed") or pr.get("finish")
        if allowed and r.get("finish") not in allowed:
            reasons.append("%s: finish=%r" % (tag, r.get("finish")))
        comp = _num(r.get("completion"))
        if comp is None or comp < int(pr.get("completion_min", 1)):
            reasons.append("%s: completion=%s" % (tag, comp))
        if _num(r.get("gen_s")) is None:
            reasons.append("%s: gen_s missing" % tag)
        if pr.get("cached_min") is not None and (_num(r.get("cached")) or 0) < int(pr["cached_min"]):
            reasons.append("%s: cached=%s < %s" % (tag, r.get("cached"), pr["cached_min"]))
        if pr.get("ttft_max_s") is not None and (_num(r.get("ttft_s")) or 1e18) > float(pr["ttft_max_s"]):
            reasons.append("%s: ttft=%s > %s" % (tag, r.get("ttft_s"), pr["ttft_max_s"]))
    wall_max = (spec.get("per_round") or {}).get("wall_max_s")
    wall = _num(rec.get("wall_s"))
    if wall_max is not None and (wall is None or wall > float(wall_max)):
        reasons.append("wall=%s > %s s" % (wall, wall_max))
    if rec.get("valid") is False:
        reasons.append("recorded invalid: %s" % ",".join(rec.get("reject_reasons") or [])[:120])
    return (not reasons), reasons


# ---------------------------------------------------------------- pairing + statistic
def series_rounds(records, series):
    return [r for r in records if r.get("rec") == "round" and round_series(r) == series]


def build_pairs(records, plan, series):
    """(pairs, per_arm, suspects): pairs = [(index, a_rec, b_rec)] for indices whose two
    rounds are both valid and neither is a suspect (the anchor's > 25 % rule). The value used
    is round_value() — the same source the gates validate."""
    per = {}
    for arm in ("A", "B"):
        recs, vals, suspect = {}, {}, set()
        for r in series_rounds(records, series):
            if r.get("arm") != arm:
                continue
            idx = round_index(r)
            valid, _ = round_valid(r, plan, series)
            val = round_value(r)
            if idx is None or val is None or not valid:
                continue
            if idx in recs:            # duplicate round for the same arm+index: keep the first
                continue
            recs[idx], vals[idx] = r, val
        med = median(list(vals.values())) if vals else None
        for idx, v in vals.items():
            if med and abs(v - med) > 0.25 * med:
                suspect.add(idx)
        per[arm] = {"recs": recs, "vals": vals, "median": med, "suspect": suspect}
    pairs = []
    for idx in sorted(set(per["A"]["recs"]) & set(per["B"]["recs"])):
        if idx in per["A"]["suspect"] or idx in per["B"]["suspect"]:
            continue
        pairs.append((idx, per["A"]["recs"][idx], per["B"]["recs"][idx]))
    return pairs, per, sorted(per["A"]["suspect"] | per["B"]["suspect"])


def orphan_indices(records, plan, series):
    """Pair indices that exist for one arm but not the other — a torn pair (the classic
    failure mode of a window that died mid-transaction)."""
    idx = {}
    for r in series_rounds(records, series):
        i = round_index(r)
        if i is not None:
            idx.setdefault(i, set()).add(r.get("arm"))
    return sorted(i for i, arms in idx.items() if arms != {"A", "B"})


def statistic(pairs, per=None, bar=0.05):
    """The pre-registered statistic: d_i = A_i - B_i, ratio = median(d)/median(A) (the
    anchor's form) plus the per-pair ratio distribution and the exact sign test."""
    if not pairs:
        return None
    ds = [round_value(a) - round_value(b) for _, a, b in pairs]
    av = [round_value(a) for _, a, _ in pairs]
    bv = [round_value(b) for _, _, b in pairs]
    d_med, a_med, b_med = median(ds), median(av), median(bv)
    pair_ratios = [d / a for d, a in zip(ds, av) if a]
    pos = sum(1 for d in ds if d > 0)
    neg = sum(1 for d in ds if d < 0)
    ties = sum(1 for d in ds if d == 0)
    n = len(pairs)
    k = k_for(n)
    p = binom_sf(pos, n)
    ratio = d_med / a_med if a_med else None
    p1 = bool(d_med is not None and d_med > 0 and ratio is not None and ratio >= bar)
    p2 = pos >= k
    first = n // 2
    drift = {"A_first_half": median(av[:first]) if first else None,
             "A_second_half": median(av[first:]) if first else None,
             "B_first_half": median(bv[:first]) if first else None,
             "B_second_half": median(bv[first:]) if first else None}
    return {"n": n, "a_median_ms": round(a_med, 3), "b_median_ms": round(b_med, 3),
            "d_median_ms": round(d_med, 3), "ratio": round(ratio, 5),
            "median_pair_ratio": round(median(pair_ratios), 5) if pair_ratios else None,
            "gain_pct": round(100.0 * ratio, 3),
            "sign_pos": pos, "sign_neg": neg, "sign_ties": ties, "k": k,
            "p_one_sided": round(p, 6), "bar": bar, "P1": p1, "P2": p2,
            "drift": {kk: (round(vv, 3) if vv is not None else None) for kk, vv in drift.items()}}


# ---------------------------------------------------------------- gates
def gates_prereg(records, plan, records_path):
    """The G1-G4 list pre-registered in PLAN.md for this window."""
    g = []
    # G1 — program sha read-back per round (plus the pre-registration anchor)
    bad, seen = [], 0
    pins = {a: (plan.get("arms", {}).get(a) or {}).get("program_sha256") for a in ("A", "B")}
    for r in records:
        if r.get("rec") != "round":
            continue
        seen += 1
        arm = r.get("arm")
        want = pins.get(arm)
        got = r.get("program_sha256")
        if not want:
            bad.append("%s/%s: arm %s sha unresolved in plan (fail closed)"
                       % (r.get("shape"), r.get("round") or r.get("pair_index"), arm))
        elif got != want:
            bad.append("%s/%s: read-back %s != arm pin %s"
                       % (r.get("shape"), r.get("round") or r.get("pair_index"),
                          str(got)[:12], str(want)[:12]))
    pre = os.path.join(os.path.dirname(os.path.abspath(records_path)), "plan_commit.json")
    pre_txt = "pre-registration: n/a (no plan_commit.json)"
    pre_ok = True
    if os.path.exists(pre):
        try:
            doc = json.load(open(pre))
            anchor = doc.get("precommit_committed_utc")
            late = [r for r in records if r.get("rec") == "round" and r.get("utc", "") < anchor]
            pre_ok = not late
            pre_txt = ("pre-registration %s (%s): %d round records, %d predate it"
                       % (str(doc.get("precommit"))[:12], anchor, seen, len(late)))
        except Exception as exc:  # noqa: BLE001
            pre_ok, pre_txt = False, "plan_commit.json unreadable: %s" % str(exc)[:120]
    if seen:
        g.append(("G1_SHA", not bad and pre_ok,
                  "%d round records checked; %s%s"
                  % (seen, pre_txt, "" if not bad else "; " + "; ".join(bad[:3]))))
    else:
        g.append(("G1_SHA", pre_ok, "no measured rounds yet (%s)" % pre_txt))
    # G2 — pairing integrity (completeness is a verdict condition, not a gate condition)
    s1p, _per, _susp = build_pairs(records, plan, "S1")
    required = ((plan.get("measurement", {}).get("series", {}).get("S1", {}) or {}).get(
        "pairs_required", 16))
    orphans = orphan_indices(records, plan, "S1")
    g.append(("G2_PAIRING", not orphans,
              "%d complete valid pairs (%d required); %d orphan pair index/indices %s"
              % (len(s1p), required, len(orphans),
                 ",".join(str(x) for x in orphans[:5]) if orphans else "none")))
    # G3 — pool neutrality (arm B within +/- 5 % of arm A) + the 64 GiB limit
    a_pools = [pool_committed(r) for r in series_rounds(records, "S1")
               if r.get("arm") == "A" and pool_committed(r)]
    b_pools = [pool_committed(r) for r in series_rounds(records, "S1")
               if r.get("arm") == "B" and pool_committed(r)]
    if not a_pools or not b_pools:
        g.append(("G3_POOL", True, "pool data absent in the records available so far — "
                                   "evaluated when both arms have rounds"))
    else:
        ref = median(a_pools)
        out = [v for v in b_pools if ref and abs(v - ref) > 0.05 * ref]
        limits = sorted({(r.get("memory_bytes") or "") for r in series_rounds(records, "S1")})
        declared = plan_memory_bytes(plan)
        limits_ok = (not limits) or (not declared) or set(limits) <= declared
        g.append(("G3_POOL", bool(not out and limits_ok),
                  "arm A committed median %s B committed median %s, %d B values outside +/-5%%; "
                  "memory_bytes seen: %s" % (ref, median(b_pools), len(out), ",".join(limits))))
    # G4 — restore evidence after the last measured round
    last_round = max([r.get("utc", "") for r in records if r.get("rec") == "round"] or [""])
    restores = [r for r in records if r.get("rec") in ("restore", "verify-live")
                and r.get("utc", "") >= last_round] if last_round else []
    verified = [r for r in restores if r.get("ok") is True or (r.get("verify") or {}).get("ok") is True]
    if not last_round:
        g.append(("G4_RESTORE", any(r.get("rec") in ("restore", "verify-live") for r in records),
                  "no measured round yet — any restore evidence present is reported"))
    else:
        g.append(("G4_RESTORE", bool(verified),
                  "%d restore/verify-live record(s) at or after the last round %s; %d verified"
                  % (len(restores), last_round, len(verified))))
    return g


def gates_classic(records, plan, records_path):
    """The apu-spanl1-lds-20261203 gate set (G1_PLAN/G2_VALIDITY/G3_PAIRING/G4_BAR) — kept so
    this analyzer reproduces that window's published GATE.txt verbatim-ish, which is the
    anti-inversion proof."""
    g = []
    n_expected = 16
    names = {"%s%02d" % (a, i) for a in "AB" for i in range(1, n_expected + 1)}
    have = {r.get("round") for r in records if r.get("rec") == "round"}
    refused = {r.get("round") for r in records if r.get("rec") in ("refusal", "deploy_failed")}
    missing = sorted(names - have - refused)
    extra = sorted(have - names)
    dups = len([r for r in records if r.get("rec") == "round"]) != len(have)
    g.append(("G1_PLAN", not missing and not extra and not dups,
              "%d round records; absent %s; unannounced %s"
              % (len([r for r in records if r.get("rec") == 'round']),
                 ",".join(missing) or "none", ",".join(extra) or "none")))
    bad = []
    for r in records:
        if r.get("rec") != "round":
            continue
        arm = r.get("arm")
        want = (plan.get("arms", {}).get(arm) or {}).get("program_sha256")
        if r.get("program_sha256") != want:
            bad.append("%s sha %s != %s" % (r.get("round"), str(r.get("program_sha256"))[:8],
                                            str(want)[:8]))
        if r.get("model") != (plan.get("arms", {}).get(arm) or {}).get("model"):
            bad.append("%s model %r != plan" % (r.get("round"), r.get("model")))
        mv = recompute_round_value(r)
        rv = _num(r.get("decode_ms_tok"))
        if mv is None or rv is None or abs(rv - mv) > max(0.5, 0.001 * mv):
            bad.append("%s decode_ms_tok %s != recomputed %s" % (r.get("round"), rv, mv))
    g.append(("G2_VALIDITY", not bad, "%d round records recomputed; %s"
              % (len([r for r in records if r.get("rec") == "round"]),
                 "; ".join(bad[:3]) or "all recompute ok")))
    pairs, per, suspects = build_pairs(records, plan, "S1")
    g.append(("G3_PAIRING", True,
              "arm A: %d valid rounds, median decode %s ms/tok, suspect %s | arm B: %d valid "
              "rounds, median decode %s ms/tok, suspect %s | pairs after suspect exclusion: %d"
              % (len(per["A"]["recs"]), per["A"]["median"] and round(per["A"]["median"], 2),
                 ",".join(str(x) for x in sorted(per["A"]["suspect"])) or "none",
                 len(per["B"]["recs"]), per["B"]["median"] and round(per["B"]["median"], 2),
                 ",".join(str(x) for x in sorted(per["B"]["suspect"])) or "none", len(pairs))))
    bar, bar_note = resolve_bar(plan, records, records_path)
    g.append(("G4_BAR", True, bar_note))
    return g, pairs, bar


# ---------------------------------------------------------------- verdict
def verdict_prereg(plan, stat, gates, s2_stat, prior_gates_ok=True):
    if not prior_gates_ok:
        return "FAIL-GATES"
    if stat is None:
        return "INSUFFICIENT"                 # 0 valid pairs: nothing was measured
    band = (plan.get("prediction") or {}).get("band_pct") or [0, 100]
    if stat["n"] < ((plan.get("measurement", {}).get("series", {}).get("S1") or {})
                    .get("pairs_required", 16)):
        return "INSUFFICIENT"
    if abs(stat["gain_pct"]) < 2.5:
        return "NULL"                        # falsifier a
    if stat["sign_pos"] < stat["k"]:
        return "NO-SIGN"                     # falsifier c
    if not (band[0] <= abs(stat["gain_pct"]) <= band[1]):
        return "OUT-OF-BAND"                 # falsifier b
    if s2_stat is not None and stat["sign_pos"] and \
            ((s2_stat["sign_pos"] > 0) != (stat["sign_pos"] > 0)):
        return "SIGN-DIVERGENCE"             # falsifier e
    return "CONFIRMED"


def verdict_classic(plan, stat, bar):
    if stat is None:
        return "INSUFFICIENT"
    if stat["n"] < 16:
        return "INSUFFICIENT"
    return "PASS" if (stat["P1"] and stat["P2"]) else "FAIL"


# ---------------------------------------------------------------- rendering
def render(records_path, plan, records):
    scheme = scheme_of(plan)
    lines = ["analyze.py %s" % plan.get("window", "?"),
             "records: %s (%d records)" % (records_path, len(records)),
             "scheme: %s" % scheme, ""]
    s1 = series_rounds(records, "S1")
    s2 = series_rounds(records, "S2")
    lines.append("round records: S1=%d  S2=%d" % (len(s1), len(s2)))
    lines.append("")
    out = {}
    if scheme == "classic":
        g, pairs, bar = gates_classic(records, plan, records_path)
        lines.append("GATES")
        for name, ok, note in g:
            lines.append("[%s] %s%s" % (name, "PASS" if ok else "FAIL",
                                        (" — %s" % note) if note else ""))
            if not ok:
                out.setdefault("gate_failures", []).append(name)
        lines.append("")
        stat = statistic(pairs, None, bar) if pairs else None
        if stat:
            lines.append("SERIES S1 (decision) — paired rounds")
            lines.append("  pair  A ms/tok   B ms/tok      d ms      ratio 1-B/A")
            for idx, a, b in pairs:
                av, bv = recompute_round_value(a), recompute_round_value(b)
                lines.append("  %4d %10.3f %11.3f %10.3f %12.5f"
                             % (idx, av, bv, av - bv, (av - bv) / av if av else float("nan")))
            v = verdict_classic(plan, stat, bar)
            lines.append("")
            lines.append("  %s" % json.dumps(_classic_result(plan, stat, bar), sort_keys=True))
            lines.append("  verdict: %s" % v)
            out["verdict"] = v
            out["result"] = _classic_result(plan, stat, bar)
        else:
            lines.append("SERIES S1: no pairs yet — verdict: INSUFFICIENT")
            out["verdict"] = "INSUFFICIENT"
    else:
        g = gates_prereg(records, plan, records_path)
        lines.append("GATES")
        for name, ok, note in g:
            lines.append("[%s] %s%s" % (name, "PASS" if ok else "FAIL", (" — %s" % note) if note else ""))
        gate_ok = all(ok for _n, ok, _x in g)
        lines.append("")
        pairs, per, susp = build_pairs(records, plan, "S1")
        bar, bar_note = resolve_bar(plan, records, records_path)
        stat = statistic(pairs, per, bar)
        s2p, s2per, _ = build_pairs(records, plan, "S2")
        s2stat = statistic(s2p, s2per, bar) if s2p else None
        if stat:
            lines.append("SERIES S1 (decision) — %s" % (plan["measurement"]["series"]["S1"]["shape"]))
            lines.append("  pair  A ms/tok   B ms/tok      d ms      ratio 1-B/A")
            for idx, a, b in pairs:
                av, bv = recompute_round_value(a), recompute_round_value(b)
                lines.append("  %4d %10.3f %11.3f %10.3f %12.5f"
                             % (idx, av, bv, av - bv, (av - bv) / av if av else float("nan")))
            lines.append("  %s" % json.dumps(stat, sort_keys=True))
            lines.append("  bar note: %s" % bar_note)
            if susp:
                lines.append("  suspects excluded: %s" % ",".join(str(x) for x in susp))
        else:
            lines.append("SERIES S1: no valid pairs yet (0 measured rounds is the expected "
                         "state for a pre-registration/rehearsal-only tree)")
        if s2stat:
            lines.append("")
            lines.append("SERIES S2 (sign-agreement, advisory)")
            lines.append("  %s" % json.dumps(s2stat, sort_keys=True))
        v = verdict_prereg(plan, stat, g, s2stat, prior_gates_ok=gate_ok)
        lines.append("")
        lines.append("VERDICT: %s" % v)
        out["verdict"] = v
        out["S1"] = stat
        out["S2"] = s2stat
        out["gates"] = {n: ("PASS" if ok else "FAIL") for n, ok, _x in g}
        if stat:
            out["prediction_band_pct"] = (plan.get("prediction") or {}).get("band_pct")
    return lines, out


def _classic_result(plan, stat, bar):
    """The apu-spanl1-lds-20261203 RESULT dict (key-compatible with gate_spanl1.py's)."""
    return {"P1": stat["P1"], "P2": stat["P2"], "a_median_ms": stat["a_median_ms"],
            "b_median_ms": stat["b_median_ms"], "bar": bar, "n": stat["n"],
            "d_median_ms": stat["d_median_ms"], "k": stat["k"],
            "p_one_sided": stat["p_one_sided"], "ratio": stat["ratio"],
            "sign_pos": stat["sign_pos"], "sign_ties": stat["sign_ties"]}


# ---------------------------------------------------------------- self-test (anti-inversion)
# The documented default is the s52 layout (the anchor window next to this window's dir). In
# this campaign's tree the anchor lives at tools/c2/apu-spanl1-lds-20261203 — three levels up
# from work/<window>/ — so the value pointed at nothing and `analyze.py --selftest` died in
# part (1) with FileNotFoundError before any check ran (fixed 2026-12-18 by resolving the
# known layouts; an explicit --prior-window that exists is still used verbatim).
PRIOR_WINDOW_DEFAULT = os.path.normpath(os.path.join(HERE, "..", "apu-spanl1-lds-20261203"))
PRIOR_WINDOW_CANDIDATES = (
    os.path.join(HERE, "..", "apu-spanl1-lds-20261203"),            # s52 layout (the default)
    os.path.join(HERE, "..", "..", "apu-spanl1-lds-20261203"),      # work/<window>/ layout
    os.path.join(HERE, "..", "..", "..", "apu-spanl1-lds-20261203"),  # tools/c2/<campaign>/work/x
)


def resolve_prior_window(path):
    """The anchor window's tree: `path` if it exists, else the first existing known layout."""
    if os.path.isdir(path):
        return os.path.normpath(path)
    for candidate in PRIOR_WINDOW_CANDIDATES:
        if os.path.isdir(candidate):
            return os.path.normpath(candidate)
    return os.path.normpath(path)

PUBLISHED_PRIOR = {
    "source": "tools/c2/apu-spanl1-lds-20261203/data/GATE.txt (and REPORT.md §1 Verdict)",
    "verdict": "PASS",
    "result": {"P1": True, "P2": True, "a_median_ms": 189.294, "b_median_ms": 143.398,
               "bar": 0.05, "d_median_ms": 45.757, "k": 13, "n": 16, "p_one_sided": 1.5e-05,
               "ratio": 0.24172, "sign_pos": 16, "sign_ties": 0},
}


def _nested_pool(committed, limit=68719476736, reserved=97776619520, cached=47177728,
                 released=1376256):
    """The pool_before/pool_after shape driver.py writes (byte-verified against the committed
    records.jsonl of windows 2 and 3): the committed figure lives under `retained`, not at the
    top level. The numbers default to the values both windows actually recorded."""
    return {"backing": "elastic",
            "retained": {"limit_bytes": limit, "reserved_bytes": reserved,
                         "committed_bytes": committed, "abandoned_bytes": 0,
                         "cached_bytes": cached, "pending_bytes": 0, "releasing_bytes": 0,
                         "peak_bytes": committed, "released_bytes": released},
            "storage": {"reserved_bytes": 412647424, "committed_bytes": 412647424,
                        "abandoned_bytes": 0}}


def _pool_field(pool):
    """pool_after for a synthetic round: an int is the flat anchor form {"committed": N}, a
    dict is taken verbatim (the driver's nested form from _nested_pool)."""
    if pool is None:
        return None
    if isinstance(pool, dict):
        return dict(pool)
    return {"committed": pool}


def _production_sha(plan):
    """The program sha a restore/verify-live record reads back. The anchor plan declares it as
    service.production_program_sha256; the prereg-v2 plans have no service section and their
    control arm IS live production, so arm A's pin is the same value (the s52 copy raised
    KeyError 'service' on this campaign's plans — fixed 2026-12-18)."""
    service = plan.get("service")
    if isinstance(service, dict) and service.get("production_program_sha256"):
        return service["production_program_sha256"]
    return (plan.get("arms") or {}).get("A", {}).get("program_sha256") or ""


def _synth_round(arm, idx, value, rows=4, shape="S1", sha=None, pool=None, utc=None,
                 valid=None, completion=256):
    """A round record in the window schema: n rows whose median is `value` ms/token."""
    rows_out = []
    for r in range(rows):
        gen_s = value * completion / 1000.0
        rows_out.append({"session": "%s%02d-s%d" % (arm, idx, r + 1), "ok": True,
                         "finish": "length", "ttft_s": 35.0, "gen_s": round(gen_s, 6),
                         "chunks": completion, "prompt": 192011, "completion": completion,
                         "cached": 188416, "error": None})
    return {"rec": "round", "arm": arm, "shape": shape, "pair_index": idx,
            "round": "%s%02d" % (arm, idx),
            "model": (shape == "S1" and "x" or "x"), "rows": rows_out,
            "wall_s": 83.8, "valid": True if valid is None else valid,
            "program_sha256": sha or "", "deck_sha256": "",
            "memory_bytes": "64gib",
            "pool_after": _pool_field(pool),
            "utc": utc or "2026-12-12T00:00:00Z"}


def _synth_window(a_vals, b_vals, plan, rows=None, sha_a=None, sha_b=None, pool_a=None,
                  pool_b=None, with_restore=True, shape="S1"):
    """A whole synthetic window for `plan`. rows defaults to the plan's own per-series row
    count — validity is recomputed from the plan by round_valid(), so a window built with the
    s52 default of 4 rows is simply invalid against a 1-row prereg-v2 plan and every pair is
    dropped (measured 2026-12-18: with the KeyError fixed, all of the s52 copy's part-(2)
    cases read INSUFFICIENT on this campaign's plans)."""
    if rows is None:
        rows = int((series_spec(plan, shape) or {}).get("rows", 1) or 1)
    recs = []
    for i, v in enumerate(a_vals, 1):
        recs.append(_synth_round("A", i, v, rows=rows, shape=shape,
                                 sha=sha_a if sha_a is not None else plan["arms"]["A"]["program_sha256"],
                                 pool=pool_a, utc="2026-12-12T%02d:00:00Z" % (i % 24)))
    for i, v in enumerate(b_vals, 1):
        recs.append(_synth_round("B", i, v, rows=rows, shape=shape,
                                 sha=sha_b if sha_b is not None else plan["arms"]["B"]["program_sha256"],
                                 pool=pool_b, utc="2026-12-12T%02d:30:00Z" % (i % 24)))
    if with_restore:
        recs.append({"rec": "verify-live", "label": "restore-check", "ok": True,
                     "program_sha256": _production_sha(plan),
                     "utc": "2026-12-12T23:59:59Z"})
    return recs


G3_PROBE_COMMITTED = 27081981952   # the committed_bytes both arms of window2 recorded in 2026-12


def _selftest_g3(plan):
    """G3_POOL expectations against a prereg-v2 plan (the s52 copy could not evaluate them at
    all: it read only flat pool keys, while driver.py writes them nested under `retained`, so
    every real round returned None and the gate passed by absence — fixed 2026-12-18). Every
    case is a full 16-pair synthetic window carrying the pool in one of the two recorded
    shapes, so it also proves the fix moved no other gate and no verdict."""
    base = G3_PROBE_COMMITTED
    cases = [
        ("flat equal", base, base, "PASS"),
        ("flat +4 % inside band", base, int(base * 1.04), "PASS"),
        ("flat +6 % outside band", base, int(base * 1.06), "FAIL"),
        ("flat -6 % outside band", base, int(base * 0.94), "FAIL"),
        ("nested equal", _nested_pool(base), _nested_pool(base), "PASS"),
        ("nested +4 % inside band", _nested_pool(base), _nested_pool(int(base * 1.04)), "PASS"),
        ("nested +6 % outside band", _nested_pool(base), _nested_pool(int(base * 1.06)), "FAIL"),
        ("nested -6 % outside band", _nested_pool(base), _nested_pool(int(base * 0.94)), "FAIL"),
        ("nested preferred over flat", dict(_nested_pool(base), committed=1),
         dict(_nested_pool(int(base * 1.06)), committed=1), "FAIL"),
        ("no pool data (pass-by-absence)", None, None, "PASS"),
    ]
    checks = [("g3.%s" % label,
               render("<synthetic>", plan, _synth_window([200.0] * 16, [160.0] * 16, plan,
                                                          pool_a=pool_a, pool_b=pool_b))[1]
               ["gates"]["G3_POOL"], want)
              for label, pool_a, pool_b, want in cases]
    for label, rec, want in (
            ("reader.nested retained", {"pool_after": _nested_pool(base)}, base),
            ("reader.flat committed", {"pool_after": {"committed": base}}, base),
            ("reader.flat committed_bytes", {"pool_after": {"committed_bytes": base}}, base),
            ("reader.nested wins", {"pool_after": dict(_nested_pool(base), committed=1)}, base),
            ("reader.bare number", {"pool_after": base}, base),
            ("reader.unparsable dict", {"pool_after": {"backing": "elastic"}}, None),
            ("reader.absent", {}, None),
            ("reader.pool_before nested", {"pool_before": _nested_pool(base)}, None)):
        checks.append(("g3.%s" % label, pool_committed(rec), want))
    checks.append(("g3.reader.pool_before key",
                   pool_committed({"pool_before": _nested_pool(base)}, key="pool_before"), base))
    return checks


def _pair_values(a_val, gain_pct, n, ties=0):
    """(a_vals, b_vals) for n pairs: every B is `gain_pct` below A, and `ties` of the pairs are
    replaced by B == A (d = 0), which is how the sign-poor case is built."""
    pos = max(n - ties, 0)
    return ([a_val] * n,
            [round(a_val * (1.0 - gain_pct / 100.0), 6)] * pos + [a_val] * ties)


def selftest(verbose=False):
    """The three proofs: (1) the anchor window's real records reproduce its published verdict;
    (2) the synthetic windows trigger exactly the verdicts the pre-registration assigns;
    (3) G3_POOL parses both pool schemas (flat and nested) and can fail the +/-5 % rule."""
    here_plan = load_plan(os.path.join(HERE, "plan.json"))
    checks = []

    # (1) the anchor window — the anti-inversion proof proper
    prior_plan = load_plan(os.path.join(PRIOR_WINDOW_DEFAULT, "plan.json"))
    prior_recs = load_records(os.path.join(PRIOR_WINDOW_DEFAULT, "data", "rounds.jsonl"))
    lines, out = render(os.path.join(PRIOR_WINDOW_DEFAULT, "data", "rounds.jsonl"),
                        prior_plan, prior_recs)
    checks.append(("prior.verdict", out.get("verdict"), PUBLISHED_PRIOR["verdict"]))
    for k, want in PUBLISHED_PRIOR["result"].items():
        checks.append(("prior.result.%s" % k, (out.get("result") or {}).get(k), want))
    if verbose:
        print("\n".join(lines))

    # (2) synthetic cases against this window's plan (prereg-v2 grammar). The arm values come
    # from the plan, not from the s52 hardcoding ([200]/[160]/[198]/[120], 16 pairs): those
    # numbers fit only the s52 prediction band — measured 2026-12-18 (the second defect the
    # part-(2) crash had been hiding): on window2's band [-15, +50] its
    # "out-of-band (too big)" 40 % case reads CONFIRMED, and on window3's band [-10, +30] its
    # "confirmed" 20 % case would read OUT-OF-BAND. The expectations stay hardcoded: they are
    # the plan's own verdict set (CONFIRMED, the a_null / b_out_of_band / c_no_sign falsifiers,
    # INSUFFICIENT, FAIL-GATES) — only the values move, so the rule under test is unchanged.
    plan = json.loads(json.dumps(here_plan))
    plan["arms"]["B"]["program_sha256"] = "b" * 64
    band = [float(x) for x in (plan.get("prediction") or {}).get("band_pct") or [0.0, 100.0]]
    n_req = int(((plan.get("measurement") or {}).get("series") or {}).get("S1", {})
                .get("pairs_required", 16))
    g_conf = min(max(band[1] - 0.5, 2.6), 20.0)      # a gain inside the band, above the floor
    n_short = max(n_req - 8, 1)
    n_ties = max(n_req - k_for(n_req) + 1, 0)
    cases = [
        #  (label,                          gain %,      pairs,   ties,             expected)
        ("confirmed (in band)", g_conf, n_req, 0, "CONFIRMED"),
        ("inverted (B slower)", -5.0, n_req, 0, "NO-SIGN"),
        ("null (below the floor)", 0.4, n_req, 0, "NULL"),
        ("out-of-band (above hi)", band[1] + 5.0, n_req, 0, "OUT-OF-BAND"),
        ("insufficient (%d pairs)" % n_short, g_conf, n_short, 0, "INSUFFICIENT"),
        ("sign-poor (%d/%d, %d ties)" % (k_for(n_req) - 1, n_req, n_ties),
         g_conf, n_req, n_ties, "NO-SIGN"),
    ]
    for name, gain, n_pairs, ties, expect in cases:
        av, bv = _pair_values(200.0, gain, n_pairs, ties)
        _l, o = render("<synthetic>", plan, _synth_window(av, bv, plan))
        checks.append(("synth.%s" % name, o.get("verdict"), expect))

    # gate failure: arm B round sha does not match the pin -> FAIL-GATES
    av, bv = _pair_values(200.0, g_conf, n_req)
    _l, o = render("<synthetic>", plan, _synth_window(av, bv, plan, sha_b="f" * 64))
    checks.append(("synth.bad arm-B sha", o.get("verdict"), "FAIL-GATES"))

    # no restore record after the rounds -> FAIL-GATES (G4)
    _l, o = render("<synthetic>", plan, _synth_window(av, bv, plan, with_restore=False))
    checks.append(("synth.no restore", o.get("verdict"), "FAIL-GATES"))

    # (3) the G3 pool reader and its +/-5 % rule, on both recorded pool schemas
    checks.extend(_selftest_g3(plan))

    ok = True
    print("analyze.py --selftest")
    for label, got, want in checks:
        good = got == want
        ok = ok and good
        print("  %-34s %-14s %s (expected %s)" % (label, json.dumps(got),
                                                  "OK" if good else "MISMATCH", json.dumps(want)))
    print("SELFTEST: %s" % ("ALL EXPECTATIONS MET" if ok else "FAILED"))
    return 0 if ok else 1


# ---------------------------------------------------------------- main
def main():
    global PRIOR_WINDOW_DEFAULT
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--records", help="path to data/records.jsonl (or rounds.jsonl)")
    ap.add_argument("--plan", help="plan.json for those records (default: this window's)")
    ap.add_argument("--out", help="where to write the report (default: <records dir>/GATE.txt)")
    ap.add_argument("--force", action="store_true",
                    help="write the report even when the path is tracked (it is a committed record)")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--prior-window", default=PRIOR_WINDOW_DEFAULT,
                    help="window dir to self-test against (default: apu-spanl1-lds-20261203)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    PRIOR_WINDOW_DEFAULT = resolve_prior_window(args.prior_window)

    if args.selftest:
        return selftest(args.verbose)
    if not args.records:
        ap.print_help()
        return 2
    plan_path = args.plan or os.path.join(HERE, "plan.json")
    plan = load_plan(plan_path)
    records = load_records(args.records)
    lines, out = render(args.records, plan, records)
    if not args.quiet:
        print("\n".join(lines))
    out_path = args.out or os.path.join(os.path.dirname(os.path.abspath(args.records)),
                                        "GATE.txt")
    # A committed GATE.txt is a record, and this analyzer used to overwrite it in place: running it
    # on the committed records re-rendered the file with a relative "records:" path, which is a
    # diff in a file nobody meant to edit (measured 2026-12-13 by the orchestrator, restored with
    # git checkout). The house guard refuses rather than rewriting a tracked path; --out or
    # --force says where it may write instead.
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))))
        from tools.writesafety import refuse_if_tracked
        refuse_if_tracked(out_path, what="the gate report", force=bool(args.force))
    except ImportError:
        pass
    except SystemExit:
        raise
    with open(out_path, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    v = out.get("verdict")
    return 0 if v not in (None, "FAIL-GATES") else 1


if __name__ == "__main__":
    sys.exit(main())
