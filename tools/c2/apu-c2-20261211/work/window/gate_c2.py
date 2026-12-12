#!/usr/bin/env python3
"""gate_c2.py — the pre-registered gate for the apu-c2-20261211 measurement window.

Window: `tools/c2/apu-c2-20261211/work/window/` (copied to the box as
$HOME/apu-c2-20261211). Host strix-play (gfx1151), one service `loom-serve-apu.service` +
guard `loom-pool-guard-apu.service`, port 8402, `--memory_bytes=64gib`. Arm A = the
deployed production program `llm.loom c8ab834b…`; arm B = the C2 merged-route program
`llm.loom b3690433…` (the 96 live route pair sites merged into
`g_moe_route_bucket_split128i` + the 14 census dead defs removed), served from a scratch
package whose only difference is `program/llm.loom`.

The gates are the ones the pre-registration fixes
(`tools/c2/c2-register-20261211/APU-WINDOW-PREREG.md`, "Gates (pre-registered by
c2-route-20261210; carried over unchanged — no post-hoc adjustment)"):

  G1 content     two consecutive production-shape rounds after the arm-B measurement run,
                 4/4 served in both, cached content identical, the `391` probe present.
                 Any content divergence -> close, restore, report. The pre-committed
                 race falsifier: the dead `g_moe_route` (base program lines 64116-64117)
                 records a cross-WG readback that raced through the per-WGP cache and
                 varied prefill outputs run to run — if arm B's outputs vary run to run,
                 THAT is the answer, and this gate reports race=fired.
  G2 speed       (the falsifier) >= 16 paired decode ratios arm B vs arm A at the
                 production shape, median ratio <= 1.0. Median ratio > 1.0 -> the pair's
                 separation exists for a measured reason -> the lever closes on the APU.
                 n < 16 -> INSUFFICIENT. Also re-verifies every round record's validity
                 flag, read-back program sha and round value (the c1 G2 checks).
  G3 pool        pool committed bytes seen during the soak identical (+/- the plan's
                 0.05 GiB) between the arms — the merge must be pool-neutral.
  G4 program     the 14 dead defs named by tools/c2/c2-route-20261210/work/defs_census.json
                 gone from arm B's program, and the live pair's sites no longer launching
                 (a merge that leaves both the pair and the merged kernel is the failure
                 class) — recomputed here from the audit record the driver took off the
                 live served program, not taken from the build script.

Verdict vocabulary (the pre-registration's): PASS / FAIL (measured slower than arm A) /
INSUFFICIENT (n < 16) / DEPLOY-FAILED (arm B never produced a valid round).

Decides from plan.json + data/rounds.jsonl alone: no live service query, no
re-measurement, no hand arithmetic.

Usage
  gate_c2.py --selftest          synthetic windows, each mutating exactly one thing
  gate_c2.py <window-dir>        reads <window-dir>/plan.json + <window-dir>/data/rounds.jsonl
  gate_c2.py <window-dir> --out GATE.txt
"""
from __future__ import annotations

import argparse
import json
import os
import sys


GIB = 1024 ** 3


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def median(vals):
    vals = sorted(vals)
    n = len(vals)
    if n == 0:
        return None
    mid = n // 2
    return vals[mid] if n % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def load_jsonl(path):
    out = []
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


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


class Gate:
    """One window. Every gate keeps its OWN failure list so a failing gate can never be
    rendered by another gate's failures (the apu-c1-20261211 window's gate had that bug:
    G2 printed FAIL with zero G2 findings because it returned the shared list)."""

    def __init__(self, plan, records):
        self.plan = plan
        self.records = records
        self.lines = []
        self.all_failures = []
        self.g = {"G1_CONTENT": [], "G2_SPEED": [], "G3_POOL": [], "G4_PROGRAM": []}
        self.notes = []
        self.result = {}

    def add(self, text):
        self.lines.append(text)

    def fail(self, gate, text):
        self.g[gate].append(text)
        self.all_failures.append("%s: %s" % (gate, text))

    # ---------------------------------------------------------------- records
    def by_type(self, rec_type):
        return [r for r in self.records if r.get("rec") == rec_type]

    def rounds(self, arm=None):
        return [r for r in self.by_type("round")
                if arm is None or r.get("arm") == arm]

    # ---------------------------------------------------------------- G4 program
    def check_g4(self):
        audits = self.by_type("g4_audit")
        want_sha = self.plan["arms"]["B"]["program_sha256"]
        mine = self.g["G4_PROGRAM"]
        if not audits:
            self.fail("G4_PROGRAM", "no g4_audit record: the live arm-B program was never "
                                     "audited during the window")
            return False
        audit = audits[-1]
        if audit.get("arm") != "B":
            self.fail("G4_PROGRAM", "g4_audit was taken for arm %r, expected B"
                      % audit.get("arm"))
        if audit.get("expected_program_sha256") != want_sha:
            self.fail("G4_PROGRAM", "g4_audit audited against %r, plan arm B is %r"
                      % (audit.get("expected_program_sha256"), want_sha))
        if audit.get("program_sha256") != want_sha:
            self.fail("G4_PROGRAM", "audited program sha %r != plan arm B %r"
                      % (audit.get("program_sha256"), want_sha))
        if audit.get("counts_ok") is not True:
            bad = {k: v for k, v in (audit.get("counts") or {}).items()
                   if v.get("got") != v.get("want")}
            self.fail("G4_PROGRAM", "structural census mismatch: %s"
                      % json.dumps(bad, sort_keys=True)[:600])
        mk = audit.get("merged_kernel") or {}
        if mk.get("ok") is not True:
            self.fail("G4_PROGRAM", "merged kernel file sha %s != pinned %s"
                      % (str(mk.get("sha256"))[:12], str(mk.get("expected_sha256"))[:12]))
        if mk.get("embedded_verbatim") is not True:
            self.fail("G4_PROGRAM", "the merged kernel def is not embedded verbatim in the "
                                    "served program")
        dead = audit.get("counts") or {}
        n_dead = sum(1 for k in dead if k.startswith("dead def @"))
        self.add("  arm B program %s (%s lines): %d count checks, %d dead-def checks, "
                 "merged kernel embedded verbatim=%s"
                 % (str(audit.get("program_sha256"))[:12], audit.get("line_count"),
                    sum(1 for k in dead if k.startswith("launch @"))
                    + sum(1 for k in dead if k.startswith("def @")), n_dead,
                    mk.get("embedded_verbatim")))
        return not mine

    # ---------------------------------------------------------------- G2 validity + statistic
    def valid_rounds(self, arm):
        out = []
        for rec in self.rounds(arm):
            valid, _r = recompute_validity(rec, self.plan)
            if valid:
                out.append(rec)
        return out

    def check_g2(self):
        """Re-verify every round record, then the pairing and the pre-registered statistic."""
        mine = self.g["G2_SPEED"]
        arms = self.plan["arms"]
        for rec in self.rounds():
            name, arm = rec.get("round"), rec.get("arm")
            if arm not in arms:
                self.fail("G2_SPEED", "%s: arm %r is not in the plan" % (name, arm))
                continue
            valid, reasons = recompute_validity(rec, self.plan)
            if rec.get("valid") is not valid:
                self.fail("G2_SPEED", "%s claims valid=%r but recompute says %r (%s)"
                          % (name, rec.get("valid"), valid, "; ".join(reasons[:4])))
            if rec.get("program_sha256") != arms[arm]["program_sha256"]:
                self.fail("G2_SPEED", "%s program_sha256 %s... != arm %s declared %s..."
                          % (name, str(rec.get("program_sha256"))[:12], arm,
                             str(arms[arm]["program_sha256"])[:12]))
            if rec.get("model") != arms[arm]["model"]:
                self.fail("G2_SPEED", "%s model %r != arm %s model %r"
                          % (name, rec.get("model"), arm, arms[arm]["model"]))
            mv = recompute_round_value(rec)
            rv = _num(rec.get("decode_ms_tok"))
            if mv is None:
                self.fail("G2_SPEED", "%s has no computable round value" % name)
            elif rv is None or abs(rv - mv) > max(0.5, 0.001 * mv):
                self.fail("G2_SPEED", "%s decode_ms_tok %s != recomputed %.3f"
                          % (name, rv, mv))
        # pairing + suspect exclusion (the c1 rule the C2 pre-registration carries over)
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
                     % (arm, len(vals), ("%.3f" % med) if med else "n/a",
                        ",".join(sorted(suspect)) or "none"))
        pairs = []
        for i in range(1, 17):
            a, b = "A%02d" % i, "B%02d" % i
            if a in per["A"][0] and b in per["B"][0] and a not in per["A"][3] \
                    and b not in per["B"][3]:
                pairs.append((i, a, b))
        self.pairs = pairs
        self.per_arm = per
        self.add("  pairs after suspect exclusion: %d (rule needs 16)" % len(pairs))
        # the pre-registered statistic: median ratio <= bar (1.0), not the c1 2.5 % floor
        bar = _num(self.plan["statistic"]["bar"]["max_ratio"])
        if bar is None:
            self.fail("G2_SPEED", "plan.json statistic.bar.max_ratio is missing")
        self.bar_max = bar
        a_valid = self.valid_rounds("A")
        b_valid = self.valid_rounds("B")
        any_b = self.rounds("B")
        deploy_failed = self.by_type("deploy_failed")
        swap_b_failed = [r for r in self.by_type("swap")
                         if r.get("what") == "B" and r.get("ok") is False]
        self.n_pairs = len(pairs)
        if not a_valid:
            self.ratio = None
            self.pos = 0
            self.sub_verdict = "FAIL"
            if not self.by_type("swap"):
                self.fail("G2_SPEED", "no swap records at all: the window never served an arm")
            self.add("  statistic: not computable (arm A produced no valid rounds)")
        elif not b_valid:
            self.ratio = None
            self.pos = 0
            if deploy_failed or not any_b or swap_b_failed:
                self.sub_verdict = "DEPLOY-FAILED"
                self.add("  statistic: not computable (arm B produced no valid rounds; "
                         "deploy_failed=%s swap_B_failed=%s)"
                         % (bool(deploy_failed), bool(swap_b_failed)))
            else:
                self.sub_verdict = "INSUFFICIENT"
        elif len(pairs) < 16:
            self.sub_verdict = "INSUFFICIENT"
            self.ratio = None
            self.pos = 0
        else:
            a = self.per_arm["A"]
            b = self.per_arm["B"]
            ratios = [b[1][bn] / a[1][an] for _i, an, bn in pairs]
            self.ratio = median(ratios)
            self.pos = sum(1 for r in ratios if r < 1.0)
            a_med = median([a[1][an] for _i, an, _bn in pairs])
            b_med = median([b[1][bn] for _i, _an, bn in pairs])
            self.add("  statistic: n=%d median(A)=%.3f median(B)=%.3f median(ratio B/A)=%.5f "
                     "bar<=%.2f -> %s; %d/%d pairs faster on B"
                     % (len(pairs), a_med, b_med, self.ratio, bar,
                        "meets" if self.ratio <= bar else "MISSES",
                        self.pos, len(pairs)))
            self.result_stat = {"n": len(pairs), "a_median_ms": round(a_med, 3),
                                "b_median_ms": round(b_med, 3),
                                "median_ratio": round(self.ratio, 6), "bar_max": bar,
                                "pairs_faster_on_B": self.pos}
            if self.ratio <= bar:
                self.sub_verdict = "PASS"
            else:
                self.sub_verdict = "FAIL"
                self.add("  G2 verdict: arm B is SLOWER than arm A (median ratio %.5f > %.2f) "
                         "-> the pair's separation exists for a measured reason; the lever "
                         "closes on the APU (the pre-registration's stated consequence)"
                         % (self.ratio, bar))
        return not mine

    # ---------------------------------------------------------------- G3 pool
    def check_g3(self):
        mine = self.g["G3_POOL"]
        tol = float(self.plan["g3_pool"]["tolerance_gib"])
        per = {}
        for arm in ("A", "B"):
            vals = []
            for r in self.rounds(arm):
                for key in ("pool_before", "pool_after"):
                    v = _num((r.get(key) or {}).get("committed"))
                    if v is not None:
                        vals.append(v)
                v = _num(r.get("pool_max_committed_during_run"))
                if v is not None:
                    vals.append(v)
            per[arm] = vals
        if not per["A"] or not per["B"]:
            self.fail("G3_POOL", "missing pool data (arm A samples %d, arm B samples %d)"
                      % (len(per["A"]), len(per["B"])))
            return False
        a_gib = max(per["A"]) / GIB
        b_gib = max(per["B"]) / GIB
        delta = abs(a_gib - b_gib)
        self.add("  pool committed GiB: arm A max %.4f (n=%d samples), arm B max %.4f "
                 "(n=%d), |delta| %.4f GiB (tolerance %.2f)"
                 % (a_gib, len(per["A"]), b_gib, len(per["B"]), delta, tol))
        if delta > tol:
            self.fail("G3_POOL", "pool committed differs by %.4f GiB > %.2f GiB: the merge "
                                 "is not pool-neutral (arm A %.6f vs arm B %.6f GiB)"
                      % (delta, tol, a_gib, b_gib))
        self.pool = {"arm_a_gib": round(a_gib, 6), "arm_b_gib": round(b_gib, 6),
                     "delta_gib": round(delta, 6), "tolerance_gib": tol}
        return not mine

    # ---------------------------------------------------------------- G1 content
    def check_g1(self):
        """The pre-registered content pair (arm B, plan.g1_content.temperature) plus the
        supplementary greedy pair.

        The plan fixes two consecutive rounds at the production shape. The window also records
        a greedy pair, which attributes a divergence at temperature 1.0: identical greedy
        output means the divergence is sampling variance, not the g_moe_route cross-WG race.
        Every content record is self-checked, not only the pre-registered one — a record that
        contradicts its own counts is a defect wherever it came from (the apu-c1-20261211
        gate lesson, investigation f9652af8: each gate keeps its own findings)."""
        mine = self.g["G1_CONTENT"]
        g1 = self.plan["g1_content"]
        want_temp = float(g1["temperature"])
        want_rounds = int(g1["rounds"])
        rows_expected = int(self.plan["measurement"]["rows"])
        contents = self.by_type("content")
        for c in contents:
            arm = c.get("arm")
            if arm not in self.plan["arms"]:
                self.fail("G1_CONTENT", "content record arm %r is not in the plan" % arm)
                continue
            label = "%s/%s" % (arm, c.get("label", "?"))
            for rd in c.get("rounds") or []:
                rows = rd.get("rows") or []
                ok_n = sum(1 for r in rows if r.get("ok") is True)
                if len(rows) != rows_expected or ok_n != rows_expected:
                    self.fail("G1_CONTENT", "%s round %s: %d/%d rows served (the plan shape "
                                              "is %d)" % (label, rd.get("index"), ok_n,
                                                          len(rows), rows_expected))
            if c.get("all_rows_identical") is not True:
                self.fail("G1_CONTENT", "%s: the rounds served different bytes for prompts %s"
                          % (label, [p.get("prompt_key") for p in c.get("per_row") or []
                                     if p.get("identical") is not True]))
            if c.get("all_cached_identical") is not True:
                self.fail("G1_CONTENT", "%s: cached_tokens differ between the rounds: %s"
                          % (label, json.dumps([p.get("cached")
                                                for p in c.get("per_row") or []])[:300]))
            if c.get("program_sha256") != self.plan["arms"][arm]["program_sha256"]:
                self.fail("G1_CONTENT", "%s: program_sha256 %s != arm %s declared %s"
                          % (label, str(c.get("program_sha256"))[:12], arm,
                             str(self.plan["arms"][arm]["program_sha256"])[:12]))
            if c.get("probe_391") is not True:
                self.fail("G1_CONTENT", "%s: the 17x23 -> 391 probe did not answer 391 (%r)"
                          % (label, c.get("probe_17x23")))
        prereg = [c for c in contents if c.get("arm") == "B"
                  and float(c.get("temperature", -1)) == want_temp]
        if not prereg:
            self.fail("G1_CONTENT", "no arm-B content record at the pre-registered temperature "
                                    "%s: the content pair was never taken" % want_temp)
            return False
        if len(prereg) > 1:
            self.fail("G1_CONTENT", "%d arm-B content records at temperature %s; the plan "
                                    "registers exactly one set of %d rounds"
                      % (len(prereg), want_temp, want_rounds))
        rec = sorted(prereg, key=lambda c: c.get("utc", ""))[-1]
        if int(rec.get("n_rounds", 0)) != want_rounds:
            self.fail("G1_CONTENT", "the pre-registered record has %s rounds, plan requires %d"
                      % (rec.get("n_rounds"), want_rounds))
        if len(rec.get("rounds") or []) != want_rounds:
            self.fail("G1_CONTENT", "the pre-registered record carries %d rounds but claims %s"
                      % (len(rec.get("rounds") or []), rec.get("n_rounds")))
        greedy = [c for c in contents if c.get("arm") == "B"
                  and float(c.get("temperature", -1)) == 0.0 and c not in prereg]
        if len(greedy) > 1:
            self.fail("G1_CONTENT", "%d supplementary greedy arm-B records; the plan registers "
                                    "one" % len(greedy))
        rows = rec.get("per_row") or []
        # a row whose sha is None was never served (the per-round served N/M check above owns
        # that failure); it is not a content divergence, so the race stays silent.
        unserved = [p for p in rows if not p.get("text_shas")
                    or any(s is None for s in p["text_shas"])]
        diverging = [p for p in rows if p.get("identical") is not True and p not in unserved]
        race = "fired" if diverging else "silent"
        detail = {"race_falsifier": race,
                  "diverging_prompt_keys": [p.get("prompt_key") for p in diverging],
                  "n_unserved_rows": len(unserved)}
        # the supplementary greedy pair attributes a divergence to sampling or to the race
        if greedy:
            g = sorted(greedy, key=lambda c: c.get("utc", ""))[0]
            g_rows = g.get("per_row") or []
            g_unserved = [p for p in g_rows if not p.get("text_shas")
                          or any(s is None for s in p["text_shas"])]
            g_div = [p for p in g_rows if p.get("identical") is not True
                     and p not in g_unserved]
            detail["greedy_pair_diverged"] = bool(g_div)
            detail["greedy_race"] = "fired" if g_div else "silent"
            if diverging and not g_div:
                self.add("  note: the temperature-%s pair diverged but the greedy pair is "
                         "identical -> the divergence is sampling variance at temperature %s, "
                         "not the g_moe_route cross-WG race" % (want_temp, want_temp))
            elif g_div:
                self.add("  note: the greedy pair also diverges -> the served bytes depend on "
                         "the run, which is the pre-registration's pre-committed falsifier")
        else:
            self.add("  note: no supplementary greedy pair was recorded")
        self.g1_detail = detail
        self.add("  G1 content pair (arm B, temperature %s, %d rounds x %d rows): "
                 "cached identical=%s, 391 probe=%s, race_falsifier=%s"
                 % (rec.get("temperature"), rec.get("n_rounds"), rows_expected,
                    rec.get("all_cached_identical"), rec.get("probe_391"), race))
        return not mine

    # ---------------------------------------------------------------- verdict
    def verdict(self):
        g4 = self.check_g4()
        g1 = self.check_g1()
        g2 = self.check_g2()
        g3 = self.check_g3()
        sub = self.sub_verdict
        if sub in ("DEPLOY-FAILED", "INSUFFICIENT"):
            v = sub
        elif not (g1 and g2 and g3 and g4):
            v = "FAIL"
        else:
            v = sub  # PASS
        self.result = {"verdict": v,
                       "g2": sub,
                       "gates": {k: ("PASS" if not self.g[k] else "FAIL")
                                 for k in ("G1_CONTENT", "G2_SPEED", "G3_POOL", "G4_PROGRAM")}}
        if hasattr(self, "result_stat"):
            self.result.update(self.result_stat)
        if hasattr(self, "pool"):
            self.result["pool"] = self.pool
        if hasattr(self, "g1_detail"):
            self.result["g1_content"] = self.g1_detail
        return v


def render_gate_text(plan, records):
    g = Gate(plan, records)
    v = g.verdict()
    out = ["gate_c2.py %s (plan_version %s)" % (plan.get("window"), plan.get("plan_version")),
           "verdict: %s" % v,
           "[%s] G1_CONTENT" % ("PASS" if not g.g["G1_CONTENT"] else "FAIL"),
           "[%s] G2_SPEED" % ("PASS" if not g.g["G2_SPEED"] else "FAIL"),
           "[%s] G3_POOL" % ("PASS" if not g.g["G3_POOL"] else "FAIL"),
           "[%s] G4_PROGRAM" % ("PASS" if not g.g["G4_PROGRAM"] else "FAIL")]
    out += ["  %s" % ln for ln in g.lines]
    for f in g.all_failures:
        out.append("  FAIL %s" % f)
    out.append("  RESULT %s" % json.dumps(g.result, sort_keys=True))
    return v, "\n".join(out)


# ---------------------------------------------------------------- selftest
SHA = {"A": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
       "B": "b3690433fabb6219f15bac49d9c5a23e708588d0b18aa95183a4d93359591f36"}
MODEL = {"A": "inkling-apu-pool64-d3-rebased", "B": "inkling-apu-pool64-c2route"}
DECK = {"A": "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json",
        "B": "/home/austinsr/loom-decks/inkling-apu-pool64-c2route.json"}
POOL_BYTES = 21511946240  # 20.034 GiB, the pre-registration's idle retained-committed


def synth_plan():
    return {
        "window": "selftest", "plan_version": 1, "tag": "c2",
        "arms": {a: {"program_sha256": SHA[a], "model": MODEL[a], "deck": DECK[a],
                     "expected_launch_counts": {"g_moe_route_bucket_split128i": 96,
                                                "g_moe_bucket_split128i": 0},
                     "expected_def_counts": {"g_moe_route_bucket_split128i": 1},
                     "dead_defs": ["g_moe_route"],
                     "merged_kernel_sha256": "8b9a7cbaaa1e129183783d880a07cf8305e4a56e04"
                                             "72d0b1c92bad96237262c2"}
                 for a in "AB"},
        "measurement": {"rows": 4, "max_tokens": 256},
        "protocol": {"validity_fixed": {
            "per_row": {"ok": True, "finish": ["stop", "length"],
                        "cached_min": 180000, "ttft_max_s": 120},
            "per_round": {"wall_max_s": 300}}},
        "statistic": {"bar": {"max_ratio": 1.0, "fixed": True}},
        "g1_content": {"temperature": 1.0, "rounds": 2},
        "g3_pool": {"tolerance_gib": 0.05},
    }


def synth_round(arm, i, ms):
    rows = [{"session": "%s%s-r%s-s%d" % (arm, "%02d" % i, "c2", k), "ok": True,
             "finish": "length", "ttft_s": 5.0, "gen_s": round(ms * 256 / 1000.0, 3),
             "completion": 256, "cached": 191996, "chunks": 256,
             "prompt": 191996,
             "decode_ms_tok": round(ms, 3)}
            for k in range(1, 5)]
    val = median([r["decode_ms_tok"] for r in rows])
    return {"rec": "round", "round": "%s%02d" % (arm, i), "arm": arm, "pair_index": i,
            "utc": "2026-12-11T00:00:00Z", "model": MODEL[arm],
            "program_sha256": SHA[arm], "deck_sha256": DECK[arm], "memory_bytes": "64gib",
            "rows": rows, "decode_ms_tok": round(val, 3), "wall_s": 58.0,
            "registration": "ready",
            "pool_before": {"committed": POOL_BYTES},
            "pool_after": {"committed": POOL_BYTES},
            "pool_max_committed_during_run": POOL_BYTES,
            "valid": True, "reject_reasons": []}


def synth_content(arm, temp, round_texts, cached=None, probe=True, ok=True):
    """One content record: round_texts is a list of rounds, each the per-row served texts.

    cached is either one per-row token list reused for every round, or one list per round
    (a cached_tokens value that changes between rounds means the prefill content changed).
    """
    spec = synth_plan()["arms"][arm]
    n = int(synth_plan()["measurement"]["rows"])
    if cached is None:
        cached = [[191996] * n for _ in round_texts]
    elif not isinstance(cached[0], list):
        cached = [list(cached) for _ in round_texts]
    if len(cached) != len(round_texts):
        raise SystemExit("cached rounds %d != round_texts %d" % (len(cached), len(round_texts)))
    rounds, per_row = [], []
    for i, texts in enumerate(round_texts, 1):
        rows = [{"session": "s%d" % (k + 1),
                 "ok": ok, "finish": "length" if ok else None,
                 "prompt": 191996 if ok else None,
                 "completion": 256 if ok else None,
                 "cached": cached[i - 1][k] if ok else None,
                 "text_sha256": t if ok else None,
                 "text_preview": "x" if ok else "", "text_len": 10 if ok else 0,
                 "wall_s": 40.0}
                for k, t in enumerate(texts)]
        rounds.append({"index": i, "utc": "2026-12-11T00:00:00Z", "rows": rows})
    for k in range(n):
        shas = [rd["rows"][k]["text_sha256"] for rd in rounds]
        cachs = [rd["rows"][k]["cached"] for rd in rounds]
        per_row.append({"prompt_key": "s%d" % (k + 1),
                        "prompt_tokens": 191996 if ok else None,
                        "prompt_sha256": "p%d" % (k + 1), "text_shas": shas,
                        "identical": len(set(shas)) == 1 and None not in shas,
                        "cached": cachs,
                        "cached_identical": len(set(cachs)) == 1})
    return {"rec": "content", "arm": arm,
            "label": "temp-greedy" if temp == 0.0 else "temp-1",
            "utc": "2026-12-11T00:00:00Z", "temperature": temp,
            "n_rounds": len(round_texts), "model": spec["model"],
            "program_sha256": spec["program_sha256"], "deck_sha256": spec["deck"],
            "rounds": rounds, "per_row": per_row,
            "all_rows_identical": all(p["identical"] for p in per_row),
            "all_cached_identical": all(p["cached_identical"] for p in per_row),
            "probe_17x23": "391" if probe else "404", "probe_391": probe}


ROW_TEXTS = ["h1", "h2", "h3", "h4"]              # the four production prompts, one text each
ROW_TEXTS_ALT = ["h1", "h2b", "h3", "h4"]         # prompt s2 answered differently
CLEAN = [ROW_TEXTS, ROW_TEXTS]                    # a clean pair: both rounds identical
DIVERGING = [ROW_TEXTS, ROW_TEXTS_ALT]            # a diverging pair: s2 differs between rounds


def synth_audit(arm="B", ok=True, sha=None):
    spec = synth_plan()["arms"][arm]
    counts = {}
    for name, want in sorted(spec["expected_launch_counts"].items()):
        counts["launch @%s" % name] = {"got": want, "want": want}
    for name, want in sorted(spec["expected_def_counts"].items()):
        counts["def @%s" % name] = {"got": want, "want": want}
    for name in spec["dead_defs"]:
        counts["dead def @%s" % name] = {"got": 0, "want": 0}
        counts["live refs @%s" % name] = {"got": 0, "want": 0}
    if not ok:
        counts["launch @g_moe_bucket_split128i"] = {"got": 48, "want": 0}
    return {"rec": "g4_audit", "arm": arm, "utc": "2026-12-11T00:00:00Z",
            "program_path": "/home/austinsr/models/Inkling-attnv2-pool64-c2route/program/llm.loom",
            "program_sha256": sha or SHA[arm], "expected_program_sha256": SHA[arm],
            "deck_sha256": DECK[arm], "line_count": 107461, "counts": counts,
            "counts_ok": ok,
            "merged_kernel": {"path": "g_moe_route_bucket_split128i.loom",
                              "sha256": spec["merged_kernel_sha256"],
                              "expected_sha256": spec["merged_kernel_sha256"], "ok": True,
                              "embedded_verbatim": True},
            "pass": ok}


def synth_window(a_ms=143.8, b_ms=143.0, a_n=16, b_n=16, pool_delta_bytes=0,
                 a_content=(1.0, CLEAN), extra_content=None, with_greedy=True,
                 audit_ok=True, audit_sha=None, swap_b_ok=True, content_probe=True,
                 extra_a=None, extra_b=None):
    """Synthesise a whole window. One knob per case: exactly one thing differs from clean.

    a_content is the (temperature, round_texts) pair the driver recorded; extra_content adds
    further content records; a_n/b_n truncate the blocks (a refused round is a missing record
    in c1's model: the driver records a refusal instead); extra_a/extra_b add extra rounds.
    """
    recs = [{"rec": "preflight", "utc": "2026-12-11T00:00:00Z", "checks": {"pass": True}},
            {"rec": "swap", "what": "A", "utc": "2026-12-11T00:00:00Z", "deck": DECK["A"],
             "deck_sha256": DECK["A"], "model": MODEL["A"], "label": "c2-A", "rc": 0,
             "duration_s": 14.5, "tail": "OK:", "ok": True}]
    if b_n or not swap_b_ok:
        recs.append({"rec": "swap", "what": "B", "utc": "2026-12-11T00:00:00Z",
                     "deck": DECK["B"], "deck_sha256": DECK["B"], "model": MODEL["B"],
                     "label": "c2-B", "rc": 0 if swap_b_ok else 4, "duration_s": 30.0,
                     "tail": "OK:" if swap_b_ok else "FAILED", "ok": swap_b_ok})
    if not swap_b_ok:
        recs.append({"rec": "deploy_failed", "utc": "2026-12-11T00:00:00Z",
                     "detail": "serve B failed: verify_live did not pass; block B never ran"})
        for i in range(1, 17):
            recs.append({"rec": "refusal", "round": "B%02d" % i, "arm": "B", "pair_index": i,
                         "utc": "2026-12-11T00:00:00Z",
                         "reason": "not run: arm B serve/deploy failed before block B",
                         "valid": False, "reject_reasons": ["not run"]})
    for i in range(1, a_n + 1):
        recs.append(synth_round("A", i, a_ms))
    for i in range(1, b_n + 1):
        recs.append(synth_round("B", i, b_ms))
    for r in (extra_a or []) + (extra_b or []):
        recs.append(dict(r, arm="A" if r["round"].startswith("A") else "B"))
    if a_content:
        recs.append(synth_content("B", a_content[0], a_content[1],
                                  cached=a_content[2] if len(a_content) > 2 else None,
                                  probe=content_probe))
    for temp, texts in (extra_content or []):
        recs.append(synth_content("B", temp, texts))
    if with_greedy and not any(float(c.get("temperature", -1)) == 0.0
                              for c in recs if c.get("rec") == "content"):
        recs.append(synth_content("B", 0.0, CLEAN))
    recs.append(synth_audit("B", ok=audit_ok, sha=audit_sha))
    if pool_delta_bytes:
        for r in recs:
            if r.get("rec") == "round" and r.get("arm") == "B":
                r["pool_before"] = {"committed": POOL_BYTES + pool_delta_bytes}
                r["pool_after"] = {"committed": POOL_BYTES + pool_delta_bytes}
                r["pool_max_committed_during_run"] = POOL_BYTES + pool_delta_bytes
    recs.append({"rec": "restore", "utc": "2026-12-11T00:00:00Z",
                 "checks": {"pass": True, "program_sha256": SHA["A"], "registration": "ready",
                            "probe_391": True, "readyz": 200,
                            "units_active": ["active", "active"]}})
    return recs


def _window_with_bad_round(arm="A", index=16, field="cached", value=10):
    """A window whose %s%02d record claims valid=True while the cached field says otherwise."""
    recs = synth_window()
    for r in recs:
        if r.get("rec") == "round" and r.get("round") == "%s%02d" % (arm, index):
            r["rows"][0][field] = value
    return recs


def _window_unserved_content():
    """A window whose arm-B content pair exists but served nothing (the arm died mid-pair)."""
    recs = [r for r in synth_window() if r.get("rec") != "content"]
    recs.insert(1, synth_content("B", 1.0, CLEAN, ok=False))
    recs.insert(2, synth_content("B", 0.0, CLEAN, ok=False))
    return recs


def _mutated_round(arm, index, field, value):
    """A round record with a top-level field replaced (e.g. program_sha256)."""
    r = synth_round(arm, index, 143.8 if arm == "A" else 143.0)
    r[field] = value
    return r


def _bad_row_round(arm, index, field="cached", value=10):
    """A round record that claims valid=True while one row's field breaks the validity rule."""
    r = synth_round(arm, index, 143.8 if arm == "A" else 143.0)
    r["rows"][0][field] = value
    return r


CASES = [
    # name, window records, expected verdict
    ("clean (arm B 0.56 % faster than arm A)", synth_window(), "PASS"),
    ("arm B slower than arm A (median ratio > 1.0)", synth_window(b_ms=150.0), "FAIL"),
    ("one arm-B round refused (n=15)", synth_window(b_n=15), "INSUFFICIENT"),
    ("one arm-A round refused (n=15)", synth_window(a_n=15), "INSUFFICIENT"),
    ("serve B failed, no arm-B rounds at all",
     synth_window(b_n=0, swap_b_ok=False), "DEPLOY-FAILED"),
    ("both content pairs diverge (the race fires)",
     synth_window(a_content=(1.0, DIVERGING), extra_content=[(0.0, DIVERGING)],
                  with_greedy=False), "FAIL"),
    ("temperature pair diverges, greedy pair identical (sampling, not the race)",
     synth_window(a_content=(1.0, DIVERGING)), "FAIL"),
    ("temperature pair clean, greedy pair diverges",
     synth_window(a_content=(1.0, CLEAN), extra_content=[(0.0, DIVERGING)],
                  with_greedy=False), "FAIL"),
    ("G1 content pair missing entirely", synth_window(a_content=None), "FAIL"),
    ("duplicate content records at the pre-registered temperature",
     synth_window(a_content=(1.0, CLEAN), extra_content=[(1.0, CLEAN)]), "FAIL"),
    ("391 probe did not answer 391",
     synth_window(content_probe=False), "FAIL"),
    ("cached_tokens differ between the two content rounds",
     synth_window(a_content=(1.0, CLEAN,
                             [[191996, 191996, 191996, 191996],
                              [191996, 191997, 191996, 191996]])), "FAIL"),
    ("pool committed differs by 0.4 GiB between the arms",
     synth_window(pool_delta_bytes=int(0.4 * GIB)), "FAIL"),
    ("G4 census mismatch (the replaced pair still launches)",
     synth_window(audit_ok=False), "FAIL"),
    ("G4 audited a program that is not arm B's",
     synth_window(audit_sha="0" * 64), "FAIL"),
    ("no g4_audit record (arm B program never audited)",
     [r for r in synth_window() if r.get("rec") != "g4_audit"], "FAIL"),
    ("arm-B round recorded with the wrong program sha",
     synth_window(extra_b=[_mutated_round("B", 16, "program_sha256", "0" * 64)]), "FAIL"),
    ("arm-A round recorded valid but recomputes invalid (pairs stay 16)",
     synth_window(extra_a=[_bad_row_round("A", 17)]), "FAIL"),
    ("arm-B round recorded valid but recomputes invalid (pair 16 lost, n=15)",
     _window_with_bad_round("B", 16), "INSUFFICIENT"),
    ("arm-A round whose value disagrees with its rows",
     synth_window(extra_a=[_mutated_round("A", 17, "decode_ms_tok", 999.0)]), "FAIL"),
    ("arm-B content rows refused (0/4 served): a failure, and the race stays silent",
     _window_unserved_content(), "FAIL"),
]


def run_selftest():
    plan = synth_plan()
    failures = []
    for name, recs, expect in CASES:
        v, _txt = render_gate_text(plan, recs)
        if v != expect:
            failures.append(name)
        print("%-4s %-60s expect=%-13s got=%s"
              % ("OK" if v == expect else "FAIL", name, expect, v))
    # The serve-B-failure shape must carry G4 evidence, not "never audited":
    # with the plan-deck audit recorded (spanwin_c2 phase_serve, serve-FAILURE path)
    # G4 is evaluated on the installed program; with no audit record at all (record
    # deletion) G4 still FAILs, concretely, and the verdict stays DEPLOY-FAILED.
    v, txt = render_gate_text(plan, synth_window(b_n=0, swap_b_ok=False))
    if v != "DEPLOY-FAILED" or "[PASS] G4_PROGRAM" not in txt:
        failures.append("serve-B-failure shape: DEPLOY-FAILED + G4 PASS (plan-deck audit)")
    recs_noaudit = [r for r in synth_window(b_n=0, swap_b_ok=False)
                    if r.get("rec") != "g4_audit"]
    v, txt = render_gate_text(plan, recs_noaudit)
    if v != "DEPLOY-FAILED" or "[FAIL] G4_PROGRAM" not in txt:
        failures.append("serve-B-failure shape without audit: DEPLOY-FAILED + G4 FAIL")
    for f in failures:
        print("  missing expectation: %s" % f)
    print("ALL EXPECTATIONS MET (%d cases)" % len(CASES) if not failures
          else "SELFTEST FAILED (%d/%d)" % (len(CASES) - len(failures), len(CASES)))
    return 0 if not failures else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("window_dir", nargs="?", help="window dir (contains plan.json + data/)")
    ap.add_argument("--out", help="write the gate text here")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return run_selftest()
    if not args.window_dir:
        raise SystemExit("window_dir required (or --selftest)")
    with open(os.path.join(args.window_dir, "plan.json")) as fh:
        plan = json.load(fh)
    records = load_jsonl(os.path.join(args.window_dir, "data", "rounds.jsonl"))
    _v, text = render_gate_text(plan, records)
    print(text)
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
