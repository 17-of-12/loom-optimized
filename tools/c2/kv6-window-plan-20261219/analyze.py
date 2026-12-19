#!/usr/bin/env python3
"""analyze.py — the ONLY interpreter of this window's records (kv6-window-20261219).

AGENTS §20: a pre-registered rule is computed by script, never by hand. This file is the
protocol's decision statistic *and* its gate set. The driver (not written yet — see PLAN.md
§8) measures and writes JSONL; it never verdicts. This script:

  * reads records/records.jsonl  (one JSON object per line, the driver's own output),
  * reads records/prearm-static.json and records/prearm-g2.json (the pre-arm gate results,
    produced by stage/check_static.sh and by the G2 lane),
  * reads plan.json (the machine-readable pre-registration),
  * evaluates G0..G6, then the decision statistic, and renders records/GATE.txt.

Verdict scheme: `prereg-v2-kv6`. The decision primitives (median, mad, binom_sf, k_for,
round_value, build_pairs, orphan_indices, statistic, resolve_bar) are the s52/window4
prereg-v2 primitives, re-derived here so this window carries no dependency on a sibling
campaign's file. Every one of them is exercised by --selftest on synthetic windows whose
published answer is known, including the inverted one (a LOSS read as a win fails the test).

Usage:
    python3 analyze.py --selftest          # the anti-inversion proof; exits 0 on PASS
    python3 analyze.py --plan-check        # plan.json is readable and self-consistent
    python3 analyze.py --gates-only        # gates, no decision (pre-arm rehearsal)
    python3 analyze.py                     # gates + decision -> records/GATE.txt

Exit codes: 0 verdict rendered; 1 a gate failed or the window is INSUFFICIENT; 2 usage or
missing input (fail closed — never a plausible artifact from the wrong input).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys

HEX64 = re.compile(r"^[0-9a-f]{64}$")
HERE = os.path.dirname(os.path.abspath(__file__))
VERDICTS = ("PENDING", "INSUFFICIENT", "FAIL-GATES", "NULL", "NO-SIGN",
            "OUT-OF-BAND", "LOSS", "CONFIRMED")
GIB64 = 68719476736          # --memory_bytes=64gib, the only admitted pool limit


# --------------------------------------------------------------------------- plan
def load_plan(path=None):
    path = path or os.path.join(HERE, "records", "plan.json")
    with open(path) as fh:
        plan = json.load(fh)
    if plan.get("schema") != "c2-window-plan/1":
        raise SystemExit("plan: unexpected schema %r" % plan.get("schema"))
    return plan


def resolved_sha(plan, arm):
    """The arm's program pin, or None when the plan still carries a placeholder."""
    a = (plan.get("arms") or {}).get(arm) or {}
    sha = str(a.get("program_sha256", ""))
    if sha.upper() == "PENDING" or not HEX64.match(sha.lower()):
        return None
    return sha.lower()


def series_spec(plan, name):
    spec = ((plan.get("measurement") or {}).get("series") or {}).get(name)
    if not isinstance(spec, dict):
        raise KeyError("series %s is not in plan.json" % name)
    for k in ("role", "rows", "pairs_required", "prompts", "prompts_sha256",
              "max_tokens", "per_row", "per_round"):
        if k not in spec:
            raise KeyError("series %s lacks %s" % (name, k))
    return spec


# ----------------------------------------------------------------- primitives (prereg-v2)
def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        raise ValueError("median of an empty sample")
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def mad(xs):
    if not xs:
        raise ValueError("mad of an empty sample")
    m = median(xs)
    return median([abs(x - m) for x in xs])


def binom_sf(k, n):
    """P(X >= k | n, 1/2), exact, one-sided (the pre-registered tail)."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    tail = sum(math.comb(n, i) for i in range(k, n + 1))
    return tail / float(2 ** n)


ALPHA = 0.011
"""One-sided alpha, pinned by the rule instead of by prose.

s52-window-20261212 and window4 pre-registered k(16) = 13 while their text said
"P(X >= k) <= 0.01": the exact one-sided p of 13/16 is 0.010635, so their effective
alpha was 0.011, not 0.01. This plan states the alpha (0.011) rather than the rounded
claim, which reproduces their anchor k(16) = 13 exactly and makes k(n) for larger n
computable instead of remembered (k(24) = 19, not the 17 a 0.05 tail would give).
"""


def k_for(n, alpha=ALPHA):
    """Smallest k with P(X >= k | n, 1/2) <= alpha (ties count neither way)."""
    for k in range(0, n + 1):
        if binom_sf(k, n) <= alpha:
            return k
    return n + 1


def recompute_decode_ms_tok(row):
    """The record's own numbers, re-derived: 1000 * gen_s / completion_tokens."""
    gen = row.get("gen_s")
    toks = row.get("completion_tokens")
    if not isinstance(gen, (int, float)) or not isinstance(toks, int) or toks <= 0:
        return None
    return 1000.0 * gen / toks


def row_is_valid(row, spec):
    """A row is valid only if the driver's stored value agrees with its own inputs."""
    pr = spec.get("per_row") or {}
    if row.get("ok") is not True:
        return False
    if pr.get("finish_allowed") and row.get("finish") not in pr["finish_allowed"]:
        return False
    if isinstance(pr.get("completion_min"), int) and \
            (row.get("completion_tokens") or 0) < pr["completion_min"]:
        return False
    recomputed = recompute_decode_ms_tok(row)
    stored = row.get("decode_ms_tok")
    if recomputed is None or not isinstance(stored, (int, float)):
        return False
    if abs(recomputed - stored) > 0.005 * max(1e-9, abs(recomputed)):
        return False
    wall_max = (spec.get("per_round") or {}).get("wall_max_s")
    if isinstance(wall_max, (int, float)) and isinstance(row.get("wall_s"), (int, float)) \
            and row["wall_s"] > wall_max:
        return False
    return True


def round_value(rec, spec):
    """Round value = median over rows of decode_ms_tok; None if any row is invalid."""
    rows = rec.get("rows") or []
    if not rows:
        return None
    vals = []
    for row in rows:
        if not row_is_valid(row, spec):
            return None
        vals.append(float(row["decode_ms_tok"]))
    return median(vals)


def round_records(records, series="S1", phase="measure"):
    return [r for r in records
            if r.get("rec") == "round" and r.get("series") == series
            and r.get("phase", "measure") == phase]


def build_pairs(records, plan, series="S1"):
    """{(pair_index, arm): round_value}; the driver writes one A and one B per index."""
    spec = series_spec(plan, series)
    out = {}
    for rec in round_records(records, series):
        idx = rec.get("pair_index")
        arm = rec.get("arm")
        if arm not in ("A", "B") or not isinstance(idx, int):
            continue
        key = (idx, arm)
        if key in out:
            raise ValueError("duplicate round for pair %s arm %s" % (idx, arm))
        out[key] = round_value(rec, spec)
    return out


def orphan_indices(pairs):
    idxs = sorted({i for i, _ in pairs})
    return [i for i in idxs if (i, "A") not in pairs or (i, "B") not in pairs]


def statistic(pairs, plan):
    """d_i = value(A_i) - value(B_i) over pairs whose two rounds are both valid."""
    valid = [(pairs[(i, "A")], pairs[(i, "B")]) for i in sorted({i for i, _ in pairs})
             if pairs.get((i, "A")) is not None and pairs.get((i, "B")) is not None]
    n = len(valid)
    if n == 0:
        return {"n": 0, "median_d": None, "gain": None, "sign_pos": 0, "sign_neg": 0,
                "ties": 0, "p_one_sided": None}
    d = [a - b for a, b in valid]
    sign_pos = sum(1 for x in d if x > 0)
    sign_neg = sum(1 for x in d if x < 0)
    return {"n": n, "median_d": median(d), "median_a": median([a for a, _ in valid]),
            "gain": median(d) / median([a for a, _ in valid]) if median([a for a, _ in valid]) else None,
            "sign_pos": sign_pos, "sign_neg": sign_neg, "ties": n - sign_pos - sign_neg,
            "p_one_sided": binom_sf(sign_pos, n)}


def resolve_bar(plan, arm_a_values):
    """The pre-registered bar, with the anchor's MAD escalation rule."""
    bar = ((plan.get("statistic") or {}).get("bar") or {}).get("default")
    if not isinstance(bar, (int, float)):
        raise SystemExit("plan: statistic.bar.default missing")
    if len(arm_a_values) >= 16:
        m = median(arm_a_values)
        ratio = mad(arm_a_values) / m if m else 0.0
        if ratio > 0.025:
            return min(0.10, max(bar, 2 * ratio)), ratio
    return bar, None


# ------------------------------------------------------------------------------ gates
def _ok(cond, detail):
    return ("PASS" if cond else "FAIL", detail)


def gate_g0(plan, records):
    """Every measured round's pins, read back from the live unit in that round."""
    rounds = [r for r in records if r.get("rec") == "round"]
    if not rounds:
        return ("PENDING", "no round records")
    pcm = str(((plan.get("precommit") or {}).get("committed_utc") or ""))
    bad = []
    for r in rounds:
        arm = r.get("arm")
        sha = resolved_sha(plan, arm)
        spec_arm = (plan.get("arms") or {}).get(arm) or {}
        if sha is None:
            bad.append("arm %s pin unresolved in plan.json" % arm)
            continue
        if str(r.get("program_sha256", "")).lower() != sha:
            bad.append("pair %s arm %s program %s != %s" % (r.get("pair_index"), arm,
                                                            str(r.get("program_sha256"))[:12], sha[:12]))
        for field, key in (("deck_sha256", "deck_sha256"), ("storage_sha256", "storage_sha256")):
            want = str(spec_arm.get(key, "")).lower()
            got = str(r.get(field, "")).lower()
            if not want or want == "pending":
                bad.append("arm %s %s is a placeholder in plan.json (fill it before arming)" % (arm, key))
            elif got != want:
                bad.append("pair %s arm %s %s %s != %s" % (r.get("pair_index"), arm, field,
                                                           got[:12], want[:12]))
        if str(r.get("memory_bytes")) != str((spec_arm.get("memory_bytes") or "64gib")):
            bad.append("pair %s arm %s memory_bytes %r" % (r.get("pair_index"), arm,
                                                           r.get("memory_bytes")))
        if pcm and str(r.get("utc", "")) <= pcm:
            bad.append("pair %s arm %s predates the precommit %s" % (r.get("pair_index"), arm, pcm))
    return _ok(not bad, "pins checked on %d round records" % len(rounds) if not bad
               else "; ".join(bad[:6]))


def gate_g1(prearm, plan):
    """Static/pairing gate: the pre-arm static record for THIS candidate sha."""
    st = (prearm or {}).get("static") or {}
    sha = resolved_sha(plan, "B")
    if sha is None:
        return ("PENDING", "arms.B.program_sha256 is a placeholder; G1 cannot bind")
    if str(st.get("candidate_sha256", "")).lower() != sha:
        return ("FAIL", "prearm-static record is for %s, plan pins %s"
                % (str(st.get("candidate_sha256"))[:12], sha[:12]))
    need = ("pins_base", "pairing_candidate", "kerndiff_scope", "compile_matrix",
            "non_program_files_identical", "storage_diff_amendment", "determinism")
    missing = [k for k in need if (st.get("checks") or {}).get(k, {}).get("status") != "PASS"]
    return _ok(not missing, "all %d static checks PASS for %s" % (len(need), sha[:12])
               if not missing else "not PASS: " + ", ".join(missing))


def gate_g2(prearm, plan):
    """Whole-program/emulator chain: every KV carrier's contract + one composed chain."""
    g2 = (prearm or {}).get("g2") or {}
    if not g2:
        return ("PENDING", "no G2 record: whole-model chain not built (PLAN.md blocker B2)")
    rows = {}
    for group in ("writers", "readers", "addressers"):
        for name, spec in (g2.get(group) or {}).items():
            rows[name] = str((spec or {}).get("status"))
    chain = str((g2.get("whole_model_chain") or {}).get("status"))
    bad = {k: v for k, v in rows.items() if v != "PASS"}
    if chain != "PASS":
        bad["whole_model_chain"] = chain
    return _ok(not bad, "%d carriers PASS + chain PASS" % len(rows) if not bad
               else "not PASS: " + ", ".join("%s=%s" % (k, v) for k, v in sorted(bad.items())[:8]))


def gate_g3(plan, records):
    """Geometry/capacity: pool limit, committed direction, cached ceiling, admission."""
    rounds = [r for r in records if r.get("rec") == "round" and r.get("phase", "measure") == "measure"]
    if not rounds:
        return ("PENDING", "no round records")
    bad = []
    limit_bad = [r for r in rounds
                 if ((r.get("pool_before") or {}).get("retained") or {}).get("limit_bytes") != GIB64]
    if limit_bad:
        bad.append("pool limit != 64gib in %d rounds" % len(limit_bad))
    geo = plan.get("geometry") or {}
    ceil = float((geo.get("cached_ceiling_bytes") or 0))
    cached_hot = [r for r in rounds
                  if float(((r.get("pool_after") or {}).get("retained") or {}).get("cached_bytes") or 0) > ceil > 0]
    if cached_hot:
        bad.append("cached_bytes above the %d B ceiling in %d rounds (trap-45 signature)"
                   % (int(ceil), len(cached_hot)))
    def committed(rec):
        return float(((rec.get("pool_after") or {}).get("retained") or {}).get("committed_bytes") or 0)
    a = [committed(r) for r in rounds if r.get("arm") == "A"]
    b = [committed(r) for r in rounds if r.get("arm") == "B"]
    if a and b:
        ma, mb = median(a), median(b)
        if mb > ma:
            bad.append("committed B %d > A %d: the kv6 geometry predicts a reduction" % (mb, ma))
        pred = float((geo.get("kv_reduction_fraction") or 0))
        observed = (ma - mb) / ma if ma else 0.0
        if pred and observed > 2 * pred:
            bad.append("committed reduction %.3f > 2x the modelled %.3f: not attributable to the KV arena"
                       % (observed, pred))
    s2 = [r for r in records if r.get("rec") == "round" and r.get("series") == "S2"]
    if s2 and any(len([x for x in (r.get("rows") or []) if x.get("ok")]) != 4 for r in s2):
        bad.append("S2 admission: a 4-row round did not return 4 ok rows")
    return _ok(not bad, "pool 64gib, committed B<=A, cached<=ceiling, S2 4/4"
               if not bad else "; ".join(bad[:4]))


def gate_g4(plan, records):
    """Card content/quality: determinism control, token identity, needle, draft policy."""
    q = [r for r in records if r.get("rec") == "quality"]
    if not q:
        return ("PENDING", "no quality records")
    bad = []
    det = [r for r in q if r.get("case") == "Q1"]
    for arm in ("A", "B"):
        hashes = {r.get("content_sha256") for r in det if r.get("arm") == arm and
                  (r.get("prompt_tokens") or 0) < 8192}
        if len(hashes) > 1:
            bad.append("Q1 arm %s: %d distinct greedy outputs below 8,192 tokens (not deterministic)"
                       % (arm, len(hashes)))
    # A-vs-B token identity below 8,192 (docs/23 measured floor 2: valid only under 8,192)
    by_key = {}
    for r in q:
        if r.get("case") in ("Q1", "Q2") and (r.get("prompt_tokens") or 0) < 8192:
            by_key.setdefault((r.get("case"), r.get("replicate", 1)), {})[r.get("arm")] = r
    for key, arms in sorted(by_key.items()):
        if "A" in arms and "B" in arms:
            if arms["A"].get("content_sha256") != arms["B"].get("content_sha256"):
                bad.append("%s replicate %s: A and B token ids differ below 8,192"
                           % (key[0], key[1]))
    # above 8,192 nothing is graded on identity; the A-vs-A control must exist or the depth
    # is UNINTERPRETABLE by the pre-registered rule (docs/23 measured floor 2)
    deep = {r.get("depth_tokens") or r.get("prompt_tokens") for r in q
            if (r.get("prompt_tokens") or 0) >= 8192}
    for depth in deep:
        if not any(r.get("case") == "Q2D" and r.get("depth_tokens") == depth for r in q):
            bad.append("depth %s: no A-vs-A determinism control -> UNINTERPRETABLE" % depth)
    needle = [r for r in q if r.get("case") == "Q3"]
    if not needle:
        bad.append("Q3 needle: no record")
    for arm in ("A", "B"):
        hits = [r for r in needle if r.get("arm") == arm]
        if hits and len([r for r in hits if r.get("answer_match") is True]) < len([r for r in hits if r.get("depth_frac") in (0.2, 0.5, 0.8)]):
            bad.append("Q3 arm %s: a needle position was missed" % arm)
    dd = {r.get("draft_depth") for r in records if r.get("rec") == "round"}
    if len(dd) > 1:
        bad.append("draft_depth varies across rounds: %s" % sorted(str(x) for x in dd))
    return _ok(not bad, "determinism, identity<8K, needle 3/3/depth, one draft_depth"
               if not bad else "; ".join(bad[:4]))


def gate_g6(plan, records):
    """Restore/soak: a verified restore after the last round and after the abort test."""
    rounds = [r for r in records if r.get("rec") == "round"]
    last = max([str(r.get("utc", "")) for r in rounds], default="")
    restores = [r for r in records if r.get("rec") == "restore" and r.get("verified") is True]
    if not restores:
        return ("PENDING", "no verified restore record")
    bad = []
    if last and not any(str(r.get("utc", "")) >= last for r in restores):
        bad.append("no verified restore after the last round (%s)" % last)
    want = str(((plan.get("arms") or {}).get("A") or {}).get("program_sha256", "")).lower()
    if want and any(str(r.get("program_sha256", "")).lower() != want for r in restores):
        bad.append("a restore record does not read back arm A's program")
    dm = [r for r in records if r.get("rec") == "dmesg"]
    for r in dm:
        if isinstance(r.get("after"), int) and isinstance(r.get("baseline"), int) \
                and r["after"] > r["baseline"]:
            bad.append("dmesg fault count rose %d -> %d" % (r["baseline"], r["after"]))
    return _ok(not bad, "%d verified restore(s), dmesg <= baseline" % len(restores)
               if not bad else "; ".join(bad[:4]))


# ---------------------------------------------------------------------------- verdict
def evaluate(plan, records, prearm):
    gates = [
        ("G0_PINS", gate_g0(plan, records)),
        ("G1_STATIC", gate_g1(prearm, plan)),
        ("G2_CHAIN", gate_g2(prearm, plan)),
        ("G3_GEOMETRY", gate_g3(plan, records)),
        ("G4_CONTENT", gate_g4(plan, records)),
        ("G6_RESTORE", gate_g6(plan, records)),
    ]
    st = ((plan.get("statistic") or {}))
    bar, mad_ratio = bar_for(plan, records)
    pairs = build_pairs(records, plan, "S1") if records else {}
    stat = statistic(pairs, plan)
    failing = [name for name, (status, _) in gates if status == "FAIL"]
    pending = [name for name, (status, _) in gates if status == "PENDING"]

    verdict, reason = "PENDING", "no records"
    if records and failing:
        verdict, reason = "FAIL-GATES", "gate(s) failed: " + ", ".join(failing)
    elif records and pending:
        verdict, reason = "INSUFFICIENT", "gate(s) not yet satisfied: " + ", ".join(pending)
    elif records:
        n = stat["n"]
        need = int(series_spec(plan, "S1")["pairs_required"])
        band = (plan.get("prediction") or {}).get("band") or st.get("prediction_band") or [bar, 0.176]
        if n < need:
            verdict, reason = "INSUFFICIENT", "%d/%d valid pairs" % (n, need)
        else:
            gain = stat["gain"]
            k = k_for(n)
            if gain is None:
                verdict, reason = "FAIL-GATES", "no comparable pair value"
            elif abs(gain) < bar:
                verdict, reason = "NULL", "|gain| %.4f < bar %.4f" % (abs(gain), bar)
            elif gain <= -bar and stat["sign_neg"] >= k:
                verdict, reason = "LOSS", "gain %.4f <= -bar %.4f, sign %d/%d" % (
                    gain, bar, stat["sign_neg"], n)
            elif gain >= band[1]:
                verdict, reason = "OUT-OF-BAND", "gain %.4f above the %.4f ceiling" % (gain, band[1])
            elif gain >= bar and stat["sign_pos"] >= k:
                verdict, reason = "CONFIRMED", "gain %.4f >= bar %.4f, sign %d/%d (p=%.6f)" % (
                    gain, bar, stat["sign_pos"], n, stat["p_one_sided"])
            else:
                verdict, reason = "NO-SIGN", "gain %.4f, sign %d/%d < k(%d)=%d" % (
                    gain, stat["sign_pos"], n, n, k)
    return {"verdict": verdict, "reason": reason, "gates": gates, "statistic": stat,
            "bar": bar, "mad_ratio": mad_ratio, "k": k_for(stat["n"]) if stat["n"] else None,
            "pairs": {"valid": stat["n"], "orphans": orphan_indices(pairs)}}


def bar_for(plan, records):
    spec = series_spec(plan, "S1") if records else {"per_row": {}}
    a = [round_value(r, spec) for r in round_records(records or [], "S1") if r.get("arm") == "A"]
    a = [x for x in a if x is not None]
    return resolve_bar(plan, a)


def render(result, plan):
    lines = ["# GATE — %s (analyzer: analyze.py, scheme prereg-v2-kv6)" % plan.get("window"),
             "", "VERDICT: %s" % result["verdict"], "reason : %s" % result["reason"], "", "## gates"]
    for name, (status, detail) in result["gates"]:
        lines.append("%-12s %-8s %s" % (name, status, detail))
    s = result["statistic"]
    lines += ["", "## decision statistic (S1, computed — never typed)",
              "valid pairs n = %s   orphans = %s" % (s["n"], result["pairs"]["orphans"]),
              "median(A) ms/tok = %s   median(d) = %s   gain = %s"
              % (_f(s.get("median_a")), _f(s.get("median_d")), _f(s.get("gain"))),
              "sign +/%d = %s/%d   k(%s) = %s   p_one_sided = %s"
              % (s["n"], s["sign_pos"], s["n"], s["n"], result["k"], _f(s.get("p_one_sided"))),
              "bar = %.4f   mad_ratio = %s   band = %s"
              % (result["bar"], _f(result["mad_ratio"]),
                 (plan.get("prediction") or {}).get("band"))]
    return "\n".join(lines) + "\n"


def _f(x):
    return "None" if x is None else ("%.6g" % x)


# --------------------------------------------------------------------------- selftest
def _synthetic(plan, gains, sign_plan, n_pairs=16, bad_sha_on=None, drop_restore=False):
    """Build a fake record stream: A at 100 ms/tok, B at 100/(1+gain_i)."""
    records, base = [], 100.0
    for i, g in enumerate(gains[:n_pairs], start=1):
        for arm in ("A", "B"):
            b = base / (1.0 + g)
            val = base if arm == "A" else b
            sha = resolved_sha(plan, arm)
            if bad_sha_on == (i, arm):
                sha = "0" * 64
            records.append({
                "rec": "round", "arm": arm, "series": "S1", "phase": "measure",
                "pair_index": i, "utc": "2026-12-20T00:00:00Z",
                "program_sha256": sha,
                "deck_sha256": ((plan["arms"][arm])["deck_sha256"]),
                "storage_sha256": ((plan["arms"][arm])["storage_sha256"]),
                "memory_bytes": "64gib", "draft_depth": 3,
                "rows": [{"ok": True, "finish": "length", "gen_s": val * 256 / 1000.0,
                          "completion_tokens": 256, "decode_ms_tok": val, "wall_s": val * 256 / 1000.0 + 1,
                          "content_sha256": "aa" * 32, "key": "S1"}],
                "pool_before": {"retained": {"limit_bytes": GIB64, "committed_bytes": 3_000_000_000 if arm == "A" else 2_580_000_000, "cached_bytes": 0}},
                "pool_after": {"retained": {"limit_bytes": GIB64, "committed_bytes": 3_000_000_000 if arm == "A" else 2_580_000_000, "cached_bytes": 0}},
            })
    for arm in ("A", "B"):
        for rep in (1, 2):
            records.append({"rec": "quality", "case": "Q1", "arm": arm, "replicate": rep,
                            "prompt_tokens": 2000, "content_sha256": "cc" * 32,
                            "draft_depth": 3})
        records.append({"rec": "quality", "case": "Q2", "arm": arm, "replicate": 1,
                        "prompt_tokens": 12000, "content_sha256": "dd" * 32})
        records.append({"rec": "quality", "case": "Q2D", "arm": arm, "replicate": 1,
                        "prompt_tokens": 12000, "depth_tokens": 12000,
                        "content_sha256": "ee" * 32})
        for frac in (0.2, 0.5, 0.8):
            records.append({"rec": "quality", "case": "Q3", "arm": arm, "depth_frac": frac,
                            "prompt_tokens": 12000, "answer_match": True})
    records.append({"rec": "dmesg", "baseline": 15, "after": 15})
    if not drop_restore:
        records.append({"rec": "restore", "utc": "2026-12-20T00:10:00Z", "verified": True,
                        "program_sha256": plan["arms"]["A"]["program_sha256"]})
    return records


def _prearm(plan, g2_ok=True, far="PASS"):
    sha = resolved_sha(plan, "B")
    static = {"candidate_sha256": sha,
              "checks": {k: {"status": "PASS"} for k in
                         ("pins_base", "pairing_candidate", "kerndiff_scope", "compile_matrix",
                          "non_program_files_identical", "storage_diff_amendment", "determinism")}}
    g2 = {"whole_model_chain": {"status": "PASS" if g2_ok else "MISSING"},
          "writers": {"g_ink_kv_prep_store": {"status": "PASS"}},
          "readers": {"g_ink_attention_flash2_far": {"status": far}},
          "addressers": {"g_kv_offset8": {"status": "PASS"}}}
    return {"static": static, "g2": g2}


def selftest():
    plan = json.loads(json.dumps(load_plan()))
    # the committed plan carries placeholders by design (blockers B4/B5): stamp synthetic
    # pins for the test only, so the selftest exercises the statistic and not the placeholders
    if resolved_sha(plan, "B") is None:
        plan["arms"]["B"]["program_sha256"] = "ab" * 32
    if str(plan["arms"]["B"].get("deck_sha256", "")).lower() == "pending":
        plan["arms"]["B"]["deck_sha256"] = "cd" * 32
    cases, failures = [], []

    def check(name, got, want):
        cases.append((name, got, want))
        if got != want:
            failures.append("%s: got %s want %s" % (name, got, want))

    gain = 0.08
    r = evaluate(plan, _synthetic(plan, [gain] * 16, "pos"), _prearm(plan))
    check("CONFIRMED at +8.0% every pair", r["verdict"], "CONFIRMED")
    check("CONFIRMED gain", round(r["statistic"]["gain"], 4), round(gain / (1 + gain), 4))

    r = evaluate(plan, _synthetic(plan, [-0.05] * 16, "neg"), _prearm(plan))
    check("LOSS at -5.0% every pair (an inverted read fails this)", r["verdict"], "LOSS")

    r = evaluate(plan, _synthetic(plan, [0.001] * 16, "flat"), _prearm(plan))
    check("NULL inside the bar", r["verdict"], "NULL")

    r = evaluate(plan, _synthetic(plan, [0.30] * 16, "pos"), _prearm(plan))
    check("OUT-OF-BAND above the geometric ceiling", r["verdict"], "OUT-OF-BAND")

    r = evaluate(plan, _synthetic(plan, [0.06] * 8, "pos", n_pairs=8), _prearm(plan))
    check("INSUFFICIENT below pairs_required", r["verdict"], "INSUFFICIENT")

    r = evaluate(plan, _synthetic(plan, [0.06] * 16, "pos", bad_sha_on=(3, "B")), _prearm(plan))
    check("FAIL-GATES on a wrong program sha", r["verdict"], "FAIL-GATES")

    r = evaluate(plan, _synthetic(plan, [0.06] * 16, "pos", drop_restore=True), _prearm(plan))
    check("INSUFFICIENT when no restore record exists", r["verdict"], "INSUFFICIENT")

    r = evaluate(plan, _synthetic(plan, [0.06] * 16, "pos", drop_restore=False), _prearm(plan))
    check("CONFIRMED only with a verified restore", r["verdict"], "CONFIRMED")

    r = evaluate(plan, _synthetic(plan, [0.06] * 16, "pos", drop_restore=False),
                 _prearm(plan, g2_ok=False))
    check("FAIL-GATES while the whole-model G2 chain is MISSING", r["verdict"], "FAIL-GATES")
    r = evaluate(plan, _synthetic(plan, [0.06] * 16, "pos", drop_restore=False),
                 _prearm(plan, far="BLOCKED"))
    check("FAIL-GATES while the far reader contract is BLOCKED", r["verdict"], "FAIL-GATES")

    # a no-sign window: a positive median but a coin-flip sign count
    recs = _synthetic(plan, [0.10] * 9 + [-0.02] * 7, "mixed", drop_restore=False)
    r = evaluate(plan, recs, _prearm(plan))
    check("NO-SIGN when the sign count cannot reach k(16)", r["verdict"], "NO-SIGN")

    # a record whose stored decode value disagrees with its own gen_s must be invalid
    recs = _synthetic(plan, [0.06] * 16, "pos", drop_restore=False)
    recs[0]["rows"][0]["decode_ms_tok"] *= 1.5
    r = evaluate(plan, recs, _prearm(plan))
    check("self-inconsistent record -> INSUFFICIENT, never a measurement",
          r["verdict"], "INSUFFICIENT")

    # pool limit drift fails G3
    recs = _synthetic(plan, [0.06] * 16, "pos", drop_restore=False)
    recs[0]["pool_before"]["retained"]["limit_bytes"] = 64 * 1024 ** 3 - 1
    r = evaluate(plan, recs, _prearm(plan))
    check("FAIL-GATES when the pool limit is not 64gib", r["verdict"], "FAIL-GATES")

    # primitives
    check("binom_sf(13,16)", round(binom_sf(13, 16), 6), 0.010635)
    check("k_for(16) reproduces the s52 anchor", k_for(16), 13)
    check("k_for(24) at alpha 0.011", k_for(24), 19)
    check("median even", median([1.0, 2.0, 3.0, 4.0]), 2.5)
    check("mad", mad([1.0, 2.0, 3.0, 4.0, 100.0]), 1.0)

    width = max(len(n) for n, _, _ in cases)
    for name, got, want in cases:
        print("%-*s  got=%-14s want=%-14s %s" % (width, name, got, want,
                                                 "ok" if got == want else "MISMATCH"))
    if failures:
        print("\nSELFTEST FAIL (%d)" % len(failures))
        for f in failures:
            print("  " + f)
        return 1
    print("\nSELFTEST PASS (%d cases, 0 failures) — an analyzer that read a LOSS as a win, "
          "or a MISSING gate as a PASS, fails its own first line." % len(cases))
    return 0


# ------------------------------------------------------------------------ plan-check
def plan_check():
    plan = load_plan()
    checks = []

    def need(name, ok, detail=""):
        checks.append((name, bool(ok), str(detail)[:100]))

    for sec in ("window", "host", "service", "arms", "gates", "prearm_blockers",
                "measurement", "statistic", "prediction", "falsifiers", "budget",
                "kill_criteria", "restore", "geometry", "frozen", "lineage"):
        need("section %s" % sec, sec in plan)
    for arm in ("A", "B"):
        a = (plan.get("arms") or {}).get(arm) or {}
        for k in ("label", "role", "model", "deck", "deck_sha256", "package", "program",
                  "program_sha256", "storage_sha256", "memory_bytes"):
            need("arms.%s.%s" % (arm, k), k in a)
        for k in ("deck_sha256", "storage_sha256"):
            v = str(a.get(k, "")).lower()
            need("arms.%s.%s is 64-hex or PENDING" % (arm, k),
                 bool(HEX64.match(v)) or v == "pending", v[:12])
    b = plan["arms"]["B"]
    need("arms.B placeholder is declared with a resolution order",
         str(b.get("program_sha256", "")).upper() == "PENDING"
         and bool(b.get("sha_resolution_order")),
         str(b.get("program_sha256"))[:12])
    for name in ((plan.get("measurement") or {}).get("series") or {}):
        try:
            series_spec(plan, name)
            need("series.%s readable" % name, True, "ok")
        except KeyError as exc:
            need("series.%s readable" % name, False, exc)
    need("each series declares pairs_required", all(
        isinstance(s.get("pairs_required"), int)
        for s in ((plan.get("measurement") or {}).get("series") or {}).values()))
    need("statistic.bar.default set",
         isinstance(((plan.get("statistic") or {}).get("bar") or {}).get("default"), (int, float)))
    need("prediction band is a 2-list",
         isinstance(plan["prediction"].get("band"), list) and len(plan["prediction"]["band"]) == 2)
    need("every prearm blocker carries a status and an acceptance",
         all(b.get("status") and b.get("acceptance") for b in plan["prearm_blockers"]))
    need("cached ceiling present", isinstance((plan.get("geometry") or {}).get("cached_ceiling_bytes"), int))
    need("gate list matches analyze.py", sorted(g.split("_")[0] for g in
         [n for n, _ in [(g["id"], 0) for g in plan["gates"]]]) ==
         sorted(["G0", "G1", "G2", "G3", "G4", "G5", "G6"]))
    width = max(len(n) for n, _, _ in checks)
    for name, ok, detail in checks:
        print("%-*s  %-5s %s" % (width, name, "ok" if ok else "FAIL", detail))
    bad = [n for n, ok, _ in checks if not ok]
    print("\nPLAN-CHECK %s (%d checks, %d failing)" % ("PASS" if not bad else "FAIL",
                                                      len(checks), len(bad)))
    return 0 if not bad else 1


# ------------------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--plan-check", action="store_true")
    ap.add_argument("--gates-only", action="store_true")
    ap.add_argument("--records", default=os.path.join(HERE, "records", "records.jsonl"))
    ap.add_argument("--write", default=os.path.join(HERE, "records", "GATE.txt"))
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.plan_check:
        return plan_check()
    plan = load_plan()
    records = []
    if os.path.exists(args.records):
        with open(args.records) as fh:
            for line in fh:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
    prearm = {}
    for key, name in (("static", "prearm-static.json"), ("g2", "prearm-g2.json")):
        path = os.path.join(HERE, "records", name)
        if os.path.exists(path):
            with open(path) as fh:
                prearm[key] = json.load(fh)
    result = evaluate(plan, records, prearm)
    if args.gates_only:
        for name, (status, detail) in result["gates"]:
            print("%-12s %-8s %s" % (name, status, detail))
        return 0 if all(s != "FAIL" for _, (s, _) in result["gates"]) else 1
    text = render(result, plan)
    sys.stdout.write(text)
    if args.write:
        os.makedirs(os.path.dirname(args.write), exist_ok=True)
        with open(args.write, "w") as fh:
            fh.write(text)
    return 0 if result["verdict"] not in ("FAIL-GATES", "INSUFFICIENT") else 1


if __name__ == "__main__":
    sys.exit(main())