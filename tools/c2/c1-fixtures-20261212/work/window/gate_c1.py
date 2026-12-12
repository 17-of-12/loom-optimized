#!/usr/bin/env python3
"""gate_c1.py — the pre-registered gate for the apu-c1-relbias-20261210 measurement window.

Window: `tools/c2/c1-relbias-20261210/work/window/` (copied to the box as
$HOME/apu-c1-relbias-20261210). Host strix-play (gfx1151), one service
`loom-serve-apu.service` + guard `loom-pool-guard-apu.service`, port 8402,
`--memory_bytes=64gib`. Arm A = the deployed production program `llm.loom c8ab834b…`;
arm B = the C1 rel-bias-hoist program `llm.loom bbdd8e01…` (same package, one swapped
program file: the relative-bias dot precomputed into a per-block slab by a producer
launch).

Protocol (plan.json, written 2026-12-11 with no arm-B data in existence): decode-only
rounds, four 192K prompts fitted once per arm, the same four byte-identical prompts
re-sent (max_tokens 256, 4 rows concurrent). A round counts only if every row has
cached_tokens >= 180000, ttft <= 120 s, ok, finish in {stop,length}, and the round wall
<= 300 s. Block A: 16 valid adjacent A rounds; swap; Block B: 16 valid adjacent B
rounds; pair i = (A_i, B_i), 16 adjacent pairs. The statistic is the per-round decode
ms/token (median of the four rows); d_i = A_i - B_i; PASS iff n >= 16 (after suspect
exclusion), median(d) > 0, median(d)/median(A) >= 0.025 (the 2.5 % floor pre-registered
in the task; FIXED - not raisable from arm-A variance), and count(d_i > 0) >= k(n) with
k(16) = 13 (p = 0.0106).

Decides from plan.json + data/rounds.jsonl alone: no live service query, no re-measurement,
no hand arithmetic. Every validity claim in the jsonl is recomputed from the raw row
data, and every round's read-back program sha256 must match its arm's declared sha.

Usage
  gate_c1.py --selftest          synthetic windows, each mutating exactly one thing
  gate_c1.py <window-dir>        reads <window-dir>/plan.json + <window-dir>/data/rounds.jsonl
  gate_c1.py <window-dir> --out GATE.txt
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys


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
    """The plan's sign-test threshold: k(16) = 13 (p = 0.0106, the original plan's value);
    for n > 16 the smallest k with P(X >= k | n, 0.5) <= 0.01."""
    if n == 16:
        return 13
    k = n + 1
    while k > 0 and binom_sf(k, n) > 0.01:
        k -= 1
    return max(k, 1)


# ---------------------------------------------------------------- loading
def load_jsonl(path):
    out = []
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


# ---------------------------------------------------------------- validity (recomputed, never trusted)
def recompute_validity(rec, plan):
    """(valid, reasons) from the raw row data, applying plan.json protocol.validity_fixed."""
    vr = plan["protocol"]["validity_fixed"]
    cached_min = int(vr["per_row"]["cached_min"])
    ttft_max = float(vr["per_row"]["ttft_max_s"])
    wall_max = float(vr["per_round"]["wall_max_s"])
    finishes = tuple(vr["per_row"]["finish"])
    reasons = []
    rows = rec.get("rows") or []
    if len(rows) != int(plan["measurement"]["rows"]):
        reasons.append("rows=%d, expected %d" % (len(rows), plan["measurement"]["rows"]))
    for r in rows:
        sess = r.get("session", "?")
        if r.get("ok") is not True:
            reasons.append("%s: ok=%r" % (sess, r.get("ok")))
            continue
        if r.get("finish") not in finishes:
            reasons.append("%s: finish=%r" % (sess, r.get("finish")))
        cached = _num(r.get("cached"))
        if cached is None or cached < cached_min:
            reasons.append("%s: cached=%s < %d" % (sess, cached, cached_min))
        ttft = _num(r.get("ttft_s"))
        if ttft is None or ttft > ttft_max:
            reasons.append("%s: ttft=%s > %s s" % (sess, ttft, ttft_max))
        comp = _num(r.get("completion"))
        gen = _num(r.get("gen_s"))
        if comp is None or comp <= 0 or gen is None:
            reasons.append("%s: no completion/gen_s (comp=%s gen_s=%s)" % (sess, comp, gen))
    wall = _num(rec.get("wall_s"))
    if wall is None or wall > wall_max:
        reasons.append("wall=%s > %s s" % (wall, wall_max))
    return (len(reasons) == 0), reasons


def recompute_round_value(rec):
    """The round decode ms/token: median of the per-row 1000*gen_s/completion."""
    vals = []
    for r in rec.get("rows") or []:
        comp = _num(r.get("completion"))
        gen = _num(r.get("gen_s"))
        if comp and gen and r.get("ok") is True:
            vals.append(1000.0 * gen / comp)
    return median(vals)


# ---------------------------------------------------------------- the gate
class Gate:
    def __init__(self, plan, records, datadir):
        self.plan = plan
        self.records = records
        self.datadir = datadir
        self.lines = []
        self.failures = []
        self.findings = []

    def add(self, text):
        self.lines.append(text)

    def fail(self, text):
        self.failures.append(text)

    def note(self, text):
        self.findings.append(text)

    def rounds(self, rec_type="round"):
        return [r for r in self.records if r.get("rec") == rec_type]

    def announced_names(self):
        return {"%s%02d" % (a, i) for a in "AB" for i in range(1, 17)}

    def check_g1_plan(self):
        """Every announced round index is present (as a round, or refused); nothing unannounced,
        no duplicate round records. Tracks its own failure list so its PASS/FAIL header
        reflects G1 alone (a later check must not be able to flip it)."""
        failures = []
        for name in sorted(self.announced_names()):
            rounds = [r for r in self.rounds() if r.get("round") == name]
            refusals = [r for r in self.records if r.get("rec") == "refusal"
                        and r.get("round") == name]
            if len(rounds) > 1:
                failures.append("G1: %d round records for %s" % (len(rounds), name))
            if not rounds and not refusals:
                failures.append("G1: round %s absent (no record at all)" % name)
            elif len(rounds) == 1:
                self.add("  %-6s %s complete%s" % (rounds[0].get("arm"), name,
                                                   " after %d refusal(s)" % len(refusals)
                                                   if refusals else ""))
        extra = sorted({r.get("round") for r in self.rounds()} - self.announced_names())
        for name in extra:
            failures.append("G1: unannounced round %s" % name)
        self.failures.extend(failures)
        return not failures

    def check_g2_validity(self):
        """Every round record recomputes valid exactly as flagged; the read-back program sha and
        model match the arm; the recorded round value recomputes."""
        # Own failure list: the shared self.failures already holds G1's failures by the
        # time this runs, so `not self.failures` would render G2 as FAIL with zero G2
        # failure lines (observed in the apu-c1-20261211 window: 16 G1 failures, all 16
        # arm-A rounds recomputed clean, G2 header printed FAIL).
        failures = []
        arms = self.plan["arms"]
        for rec in self.rounds():
            name, arm = rec.get("round"), rec.get("arm")
            valid, reasons = recompute_validity(rec, self.plan)
            if rec.get("valid") is not valid:
                failures.append("G2: %s claims valid=%r but recompute says %r (%s)"
                                % (name, rec.get("valid"), valid, "; ".join(reasons[:4])))
            sha = rec.get("program_sha256")
            want = arms.get(arm, {}).get("program_sha256")
            if sha != want:
                failures.append("G2: %s program_sha256 %s... != arm %s declared %s..."
                                % (name, str(sha)[:12], arm, str(want)[:12]))
            if rec.get("model") != arms.get(arm, {}).get("model"):
                failures.append("G2: %s model %r != arm %s model %r"
                                % (name, rec.get("model"), arm, arms.get(arm, {}).get("model")))
            mv = recompute_round_value(rec)
            rv = _num(rec.get("decode_ms_tok"))
            if mv is None:
                failures.append("G2: %s has no computable round value" % name)
            elif rv is None or abs(rv - mv) > max(0.5, 0.001 * mv):
                failures.append("G2: %s decode_ms_tok %s != recomputed %.3f" % (name, rv, mv))
            elif valid:
                self.add("  %-6s %s valid (recomputed ok)" % (arm, name))
        self.failures.extend(failures)
        return not failures

    def valid_rounds(self, arm):
        out = []
        for rec in self.rounds():
            if rec.get("arm") != arm:
                continue
            valid, _r = recompute_validity(rec, self.plan)
            if valid:
                out.append(rec)
        return out

    def check_g3_pairing(self):
        """Pair by index; apply the suspect rule (> 25 % from the arm's own median over its
        valid rounds -> excluded from both medians, still reported); n = pairs remaining."""
        self.suspects = []
        per = {}
        for arm in ("A", "B"):
            recs = {r["round"]: r for r in self.valid_rounds(arm)}
            vals = {k: _num(r.get("decode_ms_tok")) for k, r in recs.items()}
            med = median([v for v in vals.values() if v is not None])
            suspect = set()
            for k, v in vals.items():
                if med and v is not None and abs(v - med) > 0.25 * med:
                    suspect.add(k)
                    self.suspects.append(k)
            per[arm] = (recs, vals, med, suspect)
            self.add("  arm %s: %d valid rounds, median decode %s ms/tok, suspect %s"
                     % (arm, len(vals), ("%.2f" % med) if med else "n/a",
                        ",".join(sorted(suspect)) or "none"))
        pairs = []
        for i in range(1, 17):
            a, b = "A%02d" % i, "B%02d" % i
            if a in per["A"][0] and b in per["B"][0] and a not in per["A"][3] \
                    and b not in per["B"][3]:
                pairs.append((i, a, b))
        self.pairs = pairs
        self.per_arm = per
        self.add("  pairs after suspect exclusion: %d" % len(pairs))
        return True  # pairing is not itself a failure; n < 16 is the INSUFFICIENT verdict

    def check_g4_bar(self):
        """The bar is FIXED at the plan's pre-registered 2.5 % floor (plan.json
        statistic.bar.fixed = true). G4 verifies the plan says so and reports arm A's
        own variance for information only - nothing here can move the bar."""
        failures = []
        rule = self.plan["statistic"]["bar"]
        self.bar = _num(rule["default"])
        if rule.get("fixed") is not True or self.bar != 0.025:
            failures.append("G4: plan.json bar is not the pre-registered fixed 0.025 (got %r, fixed=%r)"
                            % (self.bar, rule.get("fixed")))
        avals = [v for v in (_num(r.get("decode_ms_tok")) for r in self.valid_rounds("A"))
                 if v is not None]
        if len(avals) >= 16:
            med = median(avals)
            mad = median([abs(v - med) for v in avals])
            self.add("  bar: fixed %s (arm-A variance, information only: median %.2f ms, "
                     "mad_ratio %.4f)" % (self.bar, med, (mad / med if med else 0.0)))
        else:
            self.add("  bar: fixed %s (arm A has %d valid rounds; variance not reported)"
                     % (self.bar, len(avals)))
        self.failures.extend(failures)
        return not failures

    def _serve_b_failed_shape(self):
        """The serve-B-failed-before-block-B data shape: the ONLY failures are G1's
        'round B## absent (no record at all)' for every B01..B16 (no A-side failures,
        no other G2/G4 failures), a deploy_failed record is present as deployment
        evidence, and therefore no per-index B records exist at all. Pre-fix
        spanwin_c1.py recorded only rec=deploy_failed on a serve-B failure and never
        backfilled per-index refusals, so real recorded data has exactly this shape
        (apu-c1-20261211 window) - and the plan's DEPLOY-FAILED verdict must describe
        it, not FAIL. A record-deletion tamper (no deploy_failed evidence) still FAILs."""
        if not self.failures:
            return False
        if not any(r.get("rec") == "deploy_failed" for r in self.records):
            return False
        missing = {"B%02d" % i for i in range(1, 17)}
        for f in self.failures:
            if not (f.startswith("G1: round ") and f.endswith(" absent (no record at all)")):
                return False
            name = f.split()[2]
            if name not in missing:
                return False
            missing.discard(name)
        return not missing  # every B index exactly once; implies zero B records

    def verdict(self):
        if self.failures:
            if self._serve_b_failed_shape():
                self.result = {"verdict": "DEPLOY-FAILED",
                               "reason": "arm B produced no valid rounds; serve B failed "
                                         "before block B (no per-index B records, "
                                         "deploy_failed record present)"}
                return "DEPLOY-FAILED"
            self.result = {"verdict": "FAIL",
                           "reason": "; ".join(self.failures[:4])}
            return "FAIL"
        n = len(self.pairs)
        b_rounds = self.valid_rounds("B")
        b_any_round_records = [r for r in self.rounds() if r.get("arm") == "B"]
        deploy_failed_rec = [r for r in self.records if r.get("rec") == "deploy_failed"]
        if not b_rounds:
            # a historical deploy_failed record does not decide the verdict if a LATER
            # attempt succeeded and B produced valid rounds; and if B produced no valid
            # rounds, DEPLOY-FAILED requires the deployment evidence (a deploy_failed
            # record, or B rounds never having run at all) - a B block that ran and
            # rejected every round is an INSUFFICIENT data outcome, not a deployment one.
            if deploy_failed_rec or not b_any_round_records:
                self.result = {"verdict": "DEPLOY-FAILED",
                               "reason": "arm B produced no valid rounds"
                                         + ("; deploy_failed record present"
                                            if deploy_failed_rec else "")}
                v = "DEPLOY-FAILED"
            else:
                v = "INSUFFICIENT"
        elif n < 16:
            v = "INSUFFICIENT"
        else:
            a, b = self.per_arm["A"], self.per_arm["B"]
            ds, a_vals, b_vals = [], [], []
            for _i, a_name, b_name in self.pairs:
                av, bv = a[1][a_name], b[1][b_name]
                ds.append(av - bv)
                a_vals.append(av)
                b_vals.append(bv)
            d_med = median(ds)
            a_med = median(a_vals)
            b_med = median(b_vals)
            ratio = d_med / a_med if a_med else None
            pos = sum(1 for d in ds if d > 0)
            ties = sum(1 for d in ds if d == 0)
            k = k_for(n)
            p = binom_sf(pos, n)
            p1 = d_med is not None and d_med > 0 and ratio is not None and ratio >= self.bar
            p2 = pos >= k
            self.result = {"n": n, "d_median_ms": round(d_med, 3) if d_med is not None else None,
                           "a_median_ms": round(a_med, 3) if a_med is not None else None,
                           "b_median_ms": round(b_med, 3) if b_med is not None else None,
                           "ratio": round(ratio, 5) if ratio is not None else None,
                           "bar": self.bar, "P1": p1, "P2": p2,
                           "sign_pos": pos, "sign_ties": ties, "k": k,
                           "p_one_sided": round(p, 6)}
            v = "PASS" if (p1 and p2) else "FAIL"
        return v


# ---------------------------------------------------------------- rendering
def render_gate_text(plan, records, datadir):
    g = Gate(plan, records, datadir)
    g1 = g.check_g1_plan()
    g2 = g.check_g2_validity()
    g3 = g.check_g3_pairing()
    g4 = g.check_g4_bar()
    v = g.verdict()
    out = ["gate_c1.py %s (plan_version %s)" % (plan.get("window"), plan.get("plan_version")),
           "verdict: %s" % v,
           "[%s] G1_PLAN" % ("PASS" if g1 else "FAIL"),
           "[%s] G2_VALIDITY" % ("PASS" if g2 else "FAIL"),
           "[%s] G3_PAIRING" % ("PASS" if g3 else "FAIL"),
           "[%s] G4_BAR" % ("PASS" if g4 else "FAIL")]
    out += ["  %s" % ln for ln in g.lines]
    for f in g.failures:
        out.append("  FAIL %s" % f)
    for f in g.findings:
        out.append("  NOTE %s" % f)
    if hasattr(g, "result"):
        r = g.result
        if "n" in r:
            out.append("  statistic: n=%d median(d)=%s ms  median(A)=%s ms  median(B)=%s ms  "
                       "ratio=%s  bar=%s" % (r["n"], r["d_median_ms"], r["a_median_ms"],
                                             r["b_median_ms"], r["ratio"], r["bar"]))
            out.append("  P1 size: median(d)>0 and ratio>=bar -> %s" % r["P1"])
            out.append("  P2 sign: %d/%d positive (ties %d) >= k=%d -> %s "
                       "(exact one-sided p=%s)"
                       % (r["sign_pos"], r["n"], r["sign_ties"], r["k"], r["P2"],
                          r["p_one_sided"]))
        else:
            out.append("  FAIL %s" % r.get("reason", "gate rule violated"))
        out.append("  RESULT %s" % json.dumps(r, sort_keys=True))
    else:
        out.append("  RESULT %s" % json.dumps({"verdict": v}, sort_keys=True))
    return v, "\n".join(out)


# ---------------------------------------------------------------- selftest
SHA = {"A": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
       "B": "bbdd8e01a19758937ef5c3e0a7997913032a347f2bea40c97b17ae4a0f9e09ab"}
MODEL = {"A": "inkling-apu-pool64", "B": "inkling-apu-pool64-c1relbias"}


def synth_plan():
    return {
        "window": "selftest", "plan_version": 2,
        "arms": {a: {"program_sha256": SHA[a], "model": MODEL[a]} for a in "AB"},
        "measurement": {"rows": 4, "max_tokens": 256},
        "protocol": {"validity_fixed": {
            "per_row": {"ok": True, "finish": ["stop", "length"],
                        "cached_min": 180000, "ttft_max_s": 120},
            "per_round": {"wall_max_s": 300}}},
        "statistic": {"bar": {"default": 0.025, "fixed": True}},
    }


def synth_arm(arm, base=200.0, n=16, jitter=0.0, drop=(), suspect_idx=None):
    """Round records for one arm. base = decode ms/tok; jitter alternates ±jitter*base."""
    recs = []
    for i in range(1, n + 1):
        name = "%s%02d" % (arm, i)
        if i in drop:
            recs.append({"rec": "refusal", "round": name, "arm": arm, "pair_index": i,
                         "utc": "2026-12-03T20:00:00Z", "reason": "synthetic refusal",
                         "valid": False, "reject_reasons": ["synthetic"]})
            continue
        v = base * (1 + jitter if i % 2 else 1 - jitter) if jitter else base
        if suspect_idx is not None and i == suspect_idx:
            v = base * 1.30
        rows = []
        for s in range(1, 5):
            gen = v * 0.256  # 256 tokens
            rows.append({"session": "%s%02d-s%d" % (arm, i, s), "ok": True, "finish": "length",
                         "ttft_s": 30.0, "gen_s": round(gen, 3), "chunks": 256, "prompt": 192011,
                         "completion": 256, "cached": 188416,
                         "decode_ms_tok": round(1000.0 * gen / 256, 3)})
        # arm A rounds at 19:0x, the (synthetic) bar decision at 19:30, arm B at 21:0x:
        # the ordering the real window guarantees and G4 checks.
        hour = "19" if arm == "A" else "21"
        recs.append({"rec": "round", "round": name, "arm": arm, "pair_index": i,
                     "utc": "2026-12-03T%s:%02d:00Z" % (hour, i), "tag": "lds%s%02d" % (arm, i),
                     "program_sha256": SHA[arm], "deck_sha256": "0" * 64,
                     "model": MODEL[arm], "rows": rows,
                     "decode_ms_tok": round(v, 3), "wall_s": round(30.0 + v * 0.256, 2),
                     "registration": "ready", "valid": True, "reject_reasons": []})
    return recs


def _set_round_value(recs, arm, i, v):
    r = [x for x in recs if x.get("round") == "%s%02d" % (arm, i)][0]
    for row in r["rows"]:
        row["gen_s"] = round(v * 0.256, 3)
        row["decode_ms_tok"] = round(v, 3)
    r["decode_ms_tok"] = round(v, 3)
    r["wall_s"] = round(30.0 + v * 0.256, 2)


def synth_window(case):
    """(records, files) for one selftest case; arm A = 200 ms/tok, arm B = 6% faster by default.
    The bar is the fixed 2.5 % floor."""
    files = {}
    a = synth_arm("A", base=200.0)
    b = synth_arm("B", base=188.0)
    recs = a + b
    if case == "baseline_pass":
        pass
    elif case == "fail_p1_size":
        b = synth_arm("B", base=196.0)      # 2% faster -> below the 2.5% floor
        recs = a + b
    elif case == "fail_p2_sign":
        for i in (2, 6, 10, 14):            # 12/16 in direction
            _set_round_value(b, "B", i, 210.0)
        recs = a + b
    elif case == "boundary_pass":
        b = synth_arm("B", base=195.0)      # exactly 2.5% faster
        for i in (3, 9, 15):                # 13/16 in direction (3 exact ties)
            _set_round_value(b, "B", i, 200.0)
        recs = a + b
    elif case == "insufficient_n":
        b = synth_arm("B", base=188.0, drop=(16,))
        recs = a + b
    elif case == "suspect_drops_below_16":
        a = synth_arm("A", base=200.0, suspect_idx=1)   # +30 % -> suspect -> n = 15
        recs = a + b
    elif case == "deploy_failed":
        recs = a + [{"rec": "refusal", "round": "B%02d" % i, "arm": "B", "pair_index": i,
                     "utc": "2026-12-03T20:00:00Z", "reason": "registration never ready",
                     "valid": False, "reject_reasons": ["synthetic"]} for i in range(1, 17)]
        recs.append({"rec": "deploy_failed", "utc": "2026-12-03T20:10:00Z",
                     "detail": "synthetic: arm B never came up ready"})
    elif case == "deploy_failed_no_b_records":
        # serve B failed before block B and (pre-fix spanwin) NO per-index B record
        # was ever written: the 16 G1 missing-B failures must not mask the plan's
        # DEPLOY-FAILED verdict, and the G2/G4 headers must not leak the G1 failures
        recs = a + [{"rec": "deploy_failed", "utc": "2026-12-03T20:10:00Z",
                     "detail": "synthetic: serve B failed, no per-index B records"}]
    elif case == "tie_not_counted":
        for i in (4, 8, 12):                # exact ties count for neither side
            _set_round_value(b, "B", i, 200.0)
        recs = a + b
    elif case == "bad_sha_readback":
        [x for x in a if x.get("round") == "A02"][0]["program_sha256"] = SHA["B"]
        recs = a + b
    elif case == "n17_k15_fail":
        a = synth_arm("A", base=200.0, n=17)
        b = synth_arm("B", base=188.0, n=17)
        for i in (2, 7, 12):                # 14/17 positive < k(17) = 15
            _set_round_value(b, "B", i, 206.0)
        recs = a + b
    elif case == "invalid_flagged":
        [x for x in a if x.get("round") == "A05"][0]["rows"][0]["ttft_s"] = 150.0
        recs = a + b
    elif case == "deploy_failed_then_success":
        # an earlier arm-B deployment failed (recorded), a later attempt succeeded:
        # the historical record must not sink an otherwise complete, valid window
        recs = a + b + [{"rec": "deploy_failed", "utc": "2026-12-03T20:21:52Z",
                         "detail": "synthetic: earlier arm-B deployment failed"}]
    else:
        raise SystemExit("unknown selftest case %r" % case)
    return recs, files


CASES = [
    ("baseline_pass", "PASS"),
    ("fail_p1_size", "FAIL"),
    ("fail_p2_sign", "FAIL"),
    ("boundary_pass", "PASS"),
    ("insufficient_n", "INSUFFICIENT"),
    ("suspect_drops_below_16", "INSUFFICIENT"),
    ("deploy_failed", "DEPLOY-FAILED"),
    ("deploy_failed_no_b_records", "DEPLOY-FAILED"),
    ("tie_not_counted", "PASS"),
    ("bad_sha_readback", "FAIL"),
    ("n17_k15_fail", "FAIL"),
    ("invalid_flagged", "FAIL"),
    ("deploy_failed_then_success", "PASS"),
]

# rendered-text markers each case's gate text must contain (per-check header hygiene:
# a G1-only failure set must not flip the G2/G4 headers to FAIL)
HEADER_MARKERS = {
    "deploy_failed_no_b_records": ("[PASS] G2_VALIDITY", "[PASS] G4_BAR"),
    "deploy_failed": ("[PASS] G1_PLAN", "[PASS] G2_VALIDITY"),
}


def selftest(verbose=True):
    import tempfile
    plan = synth_plan()
    ok_all = True
    for case, expected in CASES:
        recs, files = synth_window(case)
        tmp = tempfile.mkdtemp(prefix="gate-c1-")
        with open(os.path.join(tmp, "rounds.jsonl"), "w") as fh:
            for r in recs:
                fh.write(json.dumps(r) + "\n")
        for name, content in files.items():
            with open(os.path.join(tmp, name), "w") as fh:
                json.dump(content, fh)
        v, text = render_gate_text(plan, recs, tmp)
        ok = (v == expected)
        for marker in HEADER_MARKERS.get(case, ()):
            if marker not in text:
                ok = False
                if verbose:
                    print("   missing header marker: %s" % marker)
        ok_all = ok_all and ok
        if verbose:
            print("== case %-24s expected %-14s got %-14s %s"
                  % (case, expected, v, "ok" if ok else "MISMATCH"))
            if case == "baseline_pass" or not ok:
                for ln in text.splitlines():
                    print("   " + ln)
    print("selftest: %s (%d cases)"
          % ("ALL EXPECTATIONS MET" if ok_all else "EXPECTATION MISMATCH", len(CASES)))
    return 0 if ok_all else 1


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("window_dir", nargs="?", help="window dir with plan.json + data/rounds.jsonl")
    ap.add_argument("--out", help="write the gate text to this file")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.window_dir:
        ap.error("window_dir or --selftest required")
    with open(os.path.join(args.window_dir, "plan.json")) as fh:
        plan = json.load(fh)
    datadir = os.path.join(args.window_dir, "data")
    records = load_jsonl(os.path.join(datadir, "rounds.jsonl"))
    v, text = render_gate_text(plan, records, datadir)
    print(text)
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text + "\n")
    return 0 if v in ("PASS", "FAIL") else 1


if __name__ == "__main__":
    sys.exit(main())
