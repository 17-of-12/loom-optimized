#!/usr/bin/env python3
"""gate4x192k.py — the pre-registered gate for the definitive four-agent 192K window.

Window: `tools/c2/apu-4x192k-bench-20261203/` on strix-play (gfx1151, service
`inkling-apu-pool64`, deck `$HOME/loom-decks/inkling-apu-pool64.json`, `--memory_bytes=64gib`).
This file was written, run with `--selftest` and committed BEFORE the first request of the window
was sent — which is the whole point of a pre-registered gate (AGENTS.md rule 20: "a
pre-registered rule must be computed by script, not by hand ... the report must paste that
analyzer's output"). It decides PASS or FAIL **from the recorded jsonl only**: no live service
query, no re-measurement, no hand arithmetic.

Usage
  gate4x192k.py --selftest             thirteen synthetic windows, printed verbatim, exit != 0 if
                                       any case's verdict differs from what this file predicts
  gate4x192k.py <results-dir>          verdict + every number, from <results-dir>/requests.jsonl
  gate4x192k.py --jsonl <file>         same, with the jsonl path given explicitly

Recorded jsonl schema (one JSON object per line, written by `bench4x192k.py`; every field the
gate reads lives in this file, so no prose summary is trusted):

  {"rec":"request","round":"r1","session":"4x192k-r1-s1","prompt_key":"s1",
   "requested_tokens":191996,"http_status":200,"ok":true,"finish_reason":"length",
   "content_chars":1180,"reasoning_chars":1901,"usage":{"prompt":192011,"completion":512,
   "cached":0},"ttft_s":1191.4,"decode_tok_s":5.26,"wall_s":1288.1,"error":null}

  {"rec":"status","round":"r1","when":"peak","path":"status-r1-peak.json","rows":4,
   "tokens":768044,"registration":"ready","error_code":null,"active_requests":4,
   "components":{"parameters.primary.committed_bytes":17384951808,
                 "memory.storage.committed_bytes":151379968,
                 "memory.workspace.committed_bytes":2082586624,
                 "memory.retained.committed_bytes":44899586048}}

  {"rec":"memsample","round":"r1","interval_s":5,"count":229,"min_mem_available_kb":77824824,
   "max_vram_used_bytes":601374720,"max_gtt_used_bytes":49268068352,
   "max_pool_committed_bytes":44899586048}

  {"rec":"prompt","round":"r1","key":"s1","chars":528941,"tokens":191996,"sha256":"..."}
  {"rec":"round","round":"r1","wall_s":1288.6,"ok":4,"aggregate_decode_tok_s":21.0, ...}
  {"rec":"restart","round":"r1","cmd":"...","ready_after_s":7,"status_path":"status-pre-r1.json"}

Rounds (the window's shape, fixed here before any data existed):
  `single`  one 192K request on a freshly restarted server — the same-window denominator every
            per-row rate is divided by, and the cold TTFT the warm round is compared against.
  `r1`      four concurrent 191,500-192,000-token sessions on a freshly restarted server (cold).
  `r2`      the same four sessions with 2,000 tokens appended to each history (warm).
  `r3`      one additional fresh deep request while those four are still resident (probe).

GATED vs INFORMATIONAL. Rules (a)-(e) of the task grade the four-session measurement, i.e. the
`single`, `r1` and `r2` rounds. `r3` is by construction a capacity probe — "see what a fifth
arrival does at 41.8 GiB of a 64 GiB pool" — so its numbers are printed in full and folded into
the reported metrics, but a refusal there does not flip this verdict. The rule set, the
tolerances and the round lists are constants below, not arguments.

PRE-REGISTERED RULES, evaluated in this order; the first failing rule names the verdict
(`FAIL_<RULE>`). Rules are independent: a case can be broken in several ways at once and the
verdict names the first one, which is why each selftest case mutates exactly one thing.

  G1 RESPONSES   every gated round is complete and clean: `r1` and `r2` exactly
                 REQUIRED_ROWS(4) request records each, `single` >= 1, and every one of them with
                 http_status == 200, finish_reason in {stop, length}, non-empty output
                 (content_chars + reasoning_chars > 0) and a non-null usage block.  else FAIL_RESPONSES
  G2 HEALTH      zero `registration` values other than "ready" in the gated rounds' status
                 records, zero error_code 8, zero http_status 503 among gated requests.  else FAIL_HEALTH
  G3 SIZES       every request's usage.prompt is non-null and within SIZE_TOL (1 %) of the size
                 that was requested (the `prompt` record measured through POST /tokenize for the
                 same prompt_key), and every measured prompt was actually sent.      else FAIL_SIZES
  G4 MEMORY      every memsample record's min_mem_available_kb >= MIN_MEM_AVAILABLE_KB (10 GiB,
                 the pool guard's own floor).                                        else FAIL_MEMORY
  G5 WARMVSCOLD  the warm round's TTFT p50 and the single-session cold TTFT are both numeric and
                 the warm p50 is not slower than the cold it is compared against; both numbers and
                 their ratio are printed.                                            else FAIL_WARMVSCOLD
  G6 SNAPSHOT    r1 has a `status` capture with when == "peak", rows == 4 and tokens == the sum of
                 r1's requested tokens, all four component classes non-null, and the file it names
                 exists next to the jsonl.                                           else FAIL_SNAPSHOT

Reported without being graded (the task asks for the number, not a rule on it): per-round and
per-row decode rates, and the concurrency penalty
  ratio := mean(per-row decode rate of r1) / (single-session decode rate)
compared against PENALTY_REF (0.64 — the measured 4x96K ratio), with a plain sentence when the
four-session aggregate lands below 4 x 0.64 x single-session.
"""
from __future__ import annotations

import json
import os
import statistics
import sys

GATED_ROUNDS = ["single", "r1", "r2"]              # rounds this verdict grades
PROBE_ROUNDS = ["r3"]                              # printed in full, never graded
REQUIRED_ROWS = {"single": 1, "r1": 4, "r2": 4}    # rows each gated round must show
SIZE_TOL = 0.01                                    # rule (c): usage.prompt within 1 % of requested
MIN_MEM_AVAILABLE_KB = 10 * 1024 * 1024            # rule (d): 10 GiB == the pool guard's floor
ACCEPTED_FINISH = {"stop", "length"}
PENALTY_REF = 0.64                                 # measured 4x96K per-row/single decode ratio
PEAK_CLASSES = ("parameters.primary.committed_bytes",
                "memory.storage.committed_bytes",
                "memory.workspace.committed_bytes",
                "memory.retained.committed_bytes")


def num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def p50(values):
    vals = [v for v in values if num(v)]
    return round(statistics.median(vals), 3) if vals else None


# ------------------------------------------------------------------ loading

class Records:
    """The parsed jsonl, bucketed by record type."""

    def __init__(self):
        self.requests = []
        self.status = []
        self.memsamples = []
        self.prompts = {}
        self.rounds = {}
        self.restarts = []
        self.other = []

    def add(self, rec):
        kind = rec.get("rec")
        if kind == "request":
            self.requests.append(rec)
        elif kind == "status":
            self.status.append(rec)
        elif kind == "memsample":
            self.memsamples.append(rec)
        elif kind == "prompt":
            self.prompts[(rec.get("round"), rec.get("key"))] = rec
        elif kind == "round":
            self.rounds[rec.get("round")] = rec
        elif kind == "restart":
            self.restarts.append(rec)
        else:
            self.other.append(rec)

    def reqs(self, rnd):
        return [r for r in self.requests if r.get("round") == rnd]


def load(jsonl_path):
    recs = Records()
    with open(jsonl_path) as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                recs.add(json.loads(line))
            except ValueError as exc:
                raise SystemExit("gate4x192k: %s:%d is not JSON (%s)"
                                 % (jsonl_path, lineno, exc))
    return recs


# ------------------------------------------------------------------ rules

class Gate:
    def __init__(self):
        self.rules = []
        self.numbers = {}
        self.verdict = "PASS"

    def rule(self, name, ok, detail, numbers=None):
        self.rules.append({"rule": name, "ok": bool(ok), "detail": detail})
        if numbers:
            self.numbers.update(numbers)
        if not ok and self.verdict == "PASS":
            self.verdict = "FAIL_" + name.split("_", 1)[1]

    # -- G1 responses -----------------------------------------------------
    def g1(self, recs):
        counts, problems = {}, []
        for rnd in GATED_ROUNDS:
            rows = recs.reqs(rnd)
            counts[rnd] = len(rows)
            if len(rows) < REQUIRED_ROWS[rnd]:
                problems.append("%s has %d request records, need %d"
                                % (rnd, len(rows), REQUIRED_ROWS[rnd]))
            for r in rows:
                bad = []
                if r.get("http_status") != 200:
                    bad.append("http_status=%r" % (r.get("http_status"),))
                if r.get("finish_reason") not in ACCEPTED_FINISH:
                    bad.append("finish_reason=%r" % (r.get("finish_reason"),))
                out = (r.get("content_chars") or 0) + (r.get("reasoning_chars") or 0)
                if out <= 0:
                    bad.append("empty content(%r+%r)"
                               % (r.get("content_chars"), r.get("reasoning_chars")))
                if not isinstance(r.get("usage"), dict):
                    bad.append("usage=null")
                elif not num((r["usage"] or {}).get("prompt")):
                    bad.append("usage.prompt=null")
                if bad:
                    problems.append("%s/%s: %s%s"
                                    % (rnd, r.get("session"), ", ".join(bad),
                                       " err=%s" % r["error"] if r.get("error") else ""))
        probe = {rnd: len(recs.reqs(rnd)) for rnd in PROBE_ROUNDS}
        self.rule("G1_RESPONSES", not problems,
                  ("rows per gated round %s; probe rounds %s; every gated request HTTP 200 with "
                   "finish_reason in {stop,length}, non-empty content and a usage block"
                   % (json.dumps(counts, sort_keys=True), json.dumps(probe, sort_keys=True)))
                  if not problems else
                  "rows %s; problems: %s" % (json.dumps(counts, sort_keys=True),
                                             "; ".join(problems[:8])),
                  {"rows_per_round": counts, "rows_per_probe_round": probe})
        self.numbers["per_row"] = {
            "%s/%s" % (r.get("round"), r.get("session")): {
                "requested_tokens": r.get("requested_tokens"),
                "http_status": r.get("http_status"), "finish": r.get("finish_reason"),
                "content_chars": r.get("content_chars"),
                "reasoning_chars": r.get("reasoning_chars"),
                "usage_prompt": (r.get("usage") or {}).get("prompt"),
                "usage_completion": (r.get("usage") or {}).get("completion"),
                "usage_cached": (r.get("usage") or {}).get("cached"),
                "ttft_s": r.get("ttft_s"), "decode_tok_s": r.get("decode_tok_s"),
                "wall_s": r.get("wall_s"), "error": r.get("error"),
            } for r in recs.requests}

    # -- G2 health --------------------------------------------------------
    def g2(self, recs):
        regs, codes, e503 = {}, [], []
        for s in recs.status:
            if s.get("round") in GATED_ROUNDS:
                key = "%s/%s" % (s.get("round"), s.get("when"))
                regs.setdefault(str(s.get("registration")), []).append(key)
                if s.get("error_code") is not None:
                    codes.append("%s error_code=%s" % (key, s.get("error_code")))
        for rnd in GATED_ROUNDS:
            for r in recs.reqs(rnd):
                if r.get("http_status") == 503:
                    e503.append("%s/%s" % (rnd, r.get("session")))
        bad_reg = {k: v for k, v in regs.items() if k != "ready"}
        ok = not bad_reg and not codes and not e503
        self.rule("G2_HEALTH", ok,
                  ("registrations(counts) %s, error_code 8 hits %s, HTTP 503 hits %s"
                   % (json.dumps({k: len(v) for k, v in sorted(regs.items())}, sort_keys=True),
                      json.dumps(codes[:5]), json.dumps(e503[:5])))
                  if ok else
                  "registrations %s; code8 %s; 503 %s"
                  % (json.dumps({k: v[:4] for k, v in sorted(regs.items())}, sort_keys=True),
                     json.dumps(codes[:5]), json.dumps(e503[:5])),
                  {"registrations": {k: v[:6] for k, v in sorted(regs.items())},
                   "code8": codes[:6], "http503": e503[:6]})
        self.numbers["probe_health"] = {          # reported, never graded
            "%s/%s" % (s.get("round"), s.get("when")):
                {"registration": s.get("registration"), "error_code": s.get("error_code")}
            for s in recs.status if s.get("round") in PROBE_ROUNDS}

    # -- G3 sizes ---------------------------------------------------------
    def g3(self, recs):
        rows, bad = {}, []
        for rnd in GATED_ROUNDS + PROBE_ROUNDS:
            for r in recs.reqs(rnd):
                usage_prompt = (r.get("usage") or {}).get("prompt") if r.get("usage") else None
                requested = r.get("requested_tokens")
                if requested is None:
                    requested = (recs.prompts.get((r.get("round"), r.get("prompt_key")))
                                 or {}).get("tokens")
                if not num(usage_prompt) or not num(requested) or requested <= 0:
                    bad.append("%s/%s: usage.prompt=%r requested=%r"
                               % (rnd, r.get("session"), usage_prompt, requested))
                    continue
                rel = abs(usage_prompt - requested) / float(requested)
                rows["%s/%s" % (rnd, r.get("session"))] = {
                    "requested": requested, "usage_prompt": usage_prompt,
                    "delta_rel": round(rel, 6), "within_1pct": rel <= SIZE_TOL}
                if rel > SIZE_TOL:
                    bad.append("%s/%s: usage.prompt=%s vs requested=%s (%.3f%% > %.0f%%)"
                               % (rnd, r.get("session"), usage_prompt, requested,
                                  rel * 100, SIZE_TOL * 100))
        unrequested = [json.dumps([rd, k]) for (rd, k) in sorted(recs.prompts)
                       if rd in GATED_ROUNDS + PROBE_ROUNDS
                       and not any(r.get("prompt_key") == k for r in recs.reqs(rd))]
        self.rule("G3_SIZES", not bad and not unrequested,
                  ("%d request rows checked; every usage.prompt within %.0f%% of the "
                   "/tokenize-measured requested size; measured-but-never-sent prompts: %s"
                   % (len(rows), SIZE_TOL * 100, json.dumps(unrequested)))
                  if not bad and not unrequested else
                  "problems: %s; measured-but-never-sent: %s"
                  % ("; ".join(bad[:6]), json.dumps(unrequested[:6])),
                  {"size_check": rows})

    # -- G4 memory --------------------------------------------------------
    def g4(self, recs):
        if not recs.memsamples:
            self.rule("G4_MEMORY", False, "no memsample records in the jsonl")
            return
        rows, worst = {}, None
        for m in recs.memsamples:
            key = "%s@%ss" % (m.get("round"), m.get("interval_s"))
            rows[key] = {"min_mem_available_kb": m.get("min_mem_available_kb"),
                         "samples": m.get("count"),
                         "max_vram_used_bytes": m.get("max_vram_used_bytes"),
                         "max_gtt_used_bytes": m.get("max_gtt_used_bytes"),
                         "max_pool_committed_bytes": m.get("max_pool_committed_bytes")}
            if num(m.get("min_mem_available_kb")):
                worst = m["min_mem_available_kb"] if worst is None \
                    else min(worst, m["min_mem_available_kb"])
        ok = worst is not None and worst >= MIN_MEM_AVAILABLE_KB
        self.rule("G4_MEMORY", ok,
                  ("MemAvailable trough over %d sampler records: %s kB (%s GiB); floor %s kB "
                   "(%d GiB); per round %s"
                   % (len(recs.memsamples), worst, round(worst / 1048576.0, 3),
                      MIN_MEM_AVAILABLE_KB, MIN_MEM_AVAILABLE_KB // 1048576,
                      json.dumps(rows, sort_keys=True)))
                  if ok else
                  "MemAvailable trough %s kB is below the floor %s kB; per round %s"
                  % (worst, MIN_MEM_AVAILABLE_KB, json.dumps(rows, sort_keys=True)),
                  {"mem_trough_kb": worst, "mem_samples": rows})

    # -- G5 warm vs cold --------------------------------------------------
    def g5(self, recs):
        single = [r.get("ttft_s") for r in recs.reqs("single")
                  if num(r.get("ttft_s")) and r.get("http_status") == 200]
        single_ttft = min(single) if single else None
        warm = p50([r.get("ttft_s") for r in recs.reqs("r2")])
        cold = p50([r.get("ttft_s") for r in recs.reqs("r1")])
        ratio = round(warm / single_ttft, 4) if num(warm) and num(single_ttft) and single_ttft else None
        ok = num(warm) and num(single_ttft) and (not num(cold) or warm <= cold)
        self.rule("G5_WARMVSCOLD", ok,
                  ("warm(r2) TTFT p50=%s s vs single-session cold TTFT=%s s (ratio %s); "
                   "r1 four-session cold TTFT p50=%s s (ratio vs r1 %s)"
                   % (warm, single_ttft, ratio, cold,
                      round(warm / cold, 4) if num(warm) and num(cold) and cold else None))
                  if ok else "warm(r2) p50=%s, single-session cold=%s, r1 p50=%s"
                  % (warm, single_ttft, cold),
                  {"ttft_warm_p50_s": warm, "ttft_single_cold_s": single_ttft,
                   "ttft_r1_p50_s": cold, "ttft_warm_over_single": ratio})

    # -- G6 peak snapshot -------------------------------------------------
    def g6(self, recs, jsonl_path):
        peaks = [s for s in recs.status
                 if s.get("round") == "r1" and s.get("when") == "peak"]
        if not peaks:
            self.rule("G6_SNAPSHOT", False, 'no r1 `status` record with when=="peak"')
            return
        s = peaks[0]
        problems = []
        want_tokens = sum((r.get("requested_tokens") or 0) for r in recs.reqs("r1"))
        if s.get("rows") != 4:
            problems.append("rows=%r (want 4)" % (s.get("rows"),))
        if want_tokens and s.get("tokens") != want_tokens:
            problems.append("tokens=%r (want sum(r1 requested)=%d)" % (s.get("tokens"), want_tokens))
        comps = s.get("components") or {}
        missing = [c for c in PEAK_CLASSES if not num(comps.get(c))]
        if missing:
            problems.append("component classes missing/null: %s" % json.dumps(missing))
        resolved = None
        for cand in filter(None, [s.get("path"),
                                  os.path.join(os.path.dirname(os.path.abspath(jsonl_path)),
                                               os.path.basename(s.get("path") or ""))]):
            if os.path.exists(cand):
                resolved = cand
                break
        if resolved is None:
            problems.append("named file %r does not exist" % s.get("path"))
        self.rule("G6_SNAPSHOT", not problems,
                  ("r1 peak capture rows=%s tokens=%s (sum of r1 requested=%s) components %s "
                   "file %s" % (s.get("rows"), s.get("tokens"), want_tokens,
                                json.dumps(comps, sort_keys=True), resolved))
                  if not problems else "; ".join(problems),
                  {"peak_components": comps, "peak_file": resolved,
                   "peak_rows": s.get("rows"), "peak_tokens": s.get("tokens")})

    # -- reported metrics -------------------------------------------------
    def rates(self, recs):
        single = [r.get("decode_tok_s") for r in recs.reqs("single") if num(r.get("decode_tok_s"))]
        out = {}
        if single:
            out["single_session_decode_tok_s"] = round(sum(single) / len(single), 3)
        for rnd in ["r1", "r2", "r3"]:
            rows = [r.get("decode_tok_s") for r in recs.reqs(rnd) if num(r.get("decode_tok_s"))]
            if rows:
                out["%s_aggregate_decode_tok_s" % rnd] = round(sum(rows), 3)
                out["%s_mean_per_row_decode_tok_s" % rnd] = round(sum(rows) / len(rows), 3)
        if single and out.get("r1_mean_per_row_decode_tok_s"):
            ratio = out["r1_mean_per_row_decode_tok_s"] / out["single_session_decode_tok_s"]
            out["concurrency_penalty_ratio_r1_over_single"] = round(ratio, 4)
            out["penalty_reference_4x96k"] = PENALTY_REF
            out["below_reference_penalty"] = ratio < PENALTY_REF
            out["threshold_4x_0.64_x_single_aggregate"] = round(
                PENALTY_REF * out["single_session_decode_tok_s"] * 4, 3)
        self.numbers["rates"] = out


def render(gate):
    lines = ["verdict: %s" % gate.verdict]
    for r in gate.rules:
        lines.append("  [%s] %s: %s" % ("PASS" if r["ok"] else "FAIL", r["rule"], r["detail"]))
    return "\n".join(lines)


def evaluate(jsonl_path):
    recs = load(jsonl_path)
    g = Gate()
    g.g1(recs)          # order is the pre-registered one; the first failure names the verdict
    g.g2(recs)
    g.g3(recs)
    g.g4(recs)
    g.g5(recs)
    g.g6(recs, jsonl_path)
    g.rates(recs)
    return g


# ------------------------------------------------------------------ selftest

BASE_ROWS = [
    # round, key, /tokenize-measured requested, usage.prompt, ttft_s, decode_tok_s
    ("single", "s99", 191990, 192005, 300.0, 22.05),
    ("r1", "s1", 191996, 192011, 1191.4, 5.26),
    ("r1", "s2", 191996, 192011, 1191.6, 5.26),
    ("r1", "s3", 191996, 192011, 1191.8, 5.267),
    ("r1", "s4", 191996, 192011, 1191.4, 5.259),
    ("r2", "s1", 193996, 194011, 57.0, 5.22),
    ("r2", "s2", 193996, 194011, 56.8, 5.216),
    ("r2", "s3", 193996, 194011, 57.0, 5.22),
    ("r2", "s4", 193996, 194011, 56.8, 5.216),
    ("r3", "s5", 191988, 192003, 305.0, 12.0),
]
BASE_COMPS = {"parameters.primary.committed_bytes": 17384951808,
              "memory.storage.committed_bytes": 151379968,
              "memory.workspace.committed_bytes": 2082586624,
              "memory.retained.committed_bytes": 44899586048}


def base_records():
    """The canonical passing window, as the record dicts the driver would have written."""
    recs = []
    for rnd, key, req, got, ttft, rate in BASE_ROWS:
        cached = 190000 if rnd == "r2" else 0
        recs.append({"rec": "request", "round": rnd, "session": "4x192k-%s-%s" % (rnd, key),
                     "prompt_key": key, "requested_tokens": req, "http_status": 200, "ok": True,
                     "finish_reason": "length", "content_chars": 1180, "reasoning_chars": 1901,
                     "usage": {"prompt": got, "completion": 512, "cached": cached},
                     "ttft_s": ttft, "decode_tok_s": rate, "wall_s": round(ttft + 97.0, 2),
                     "error": None})
        recs.append({"rec": "prompt", "round": rnd, "key": key, "chars": 528941,
                     "tokens": req, "sha256": "0" * 64})
    for rnd, when, rows, tokens, comps in [
        ("single", "peak", 1, 192005, dict(BASE_COMPS, **{"memory.retained.committed_bytes":
                                                          41234567890})),
        ("single", "after", 1, 192005, dict(BASE_COMPS, **{"memory.retained.committed_bytes":
                                                           41234567890})),
        ("r1", "before", 0, 0, BASE_COMPS),
        ("r1", "peak", 4, 4 * 191996, BASE_COMPS),
        ("r1", "after", 4, 4 * 192011, BASE_COMPS),
        ("r2", "peak", 4, 4 * 193996, dict(BASE_COMPS, **{"memory.retained.committed_bytes":
                                                           48590573568})),
        ("r2", "after", 4, 4 * 194011, dict(BASE_COMPS, **{"memory.retained.committed_bytes":
                                                            48590573568})),
        ("r3", "peak", 5, 5 * 191996, dict(BASE_COMPS, **{"memory.retained.committed_bytes":
                                                           51000000000})),
    ]:
        recs.append({"rec": "status", "round": rnd, "when": when,
                     "path": "status-%s-%s.json" % (rnd, when), "rows": rows, "tokens": tokens,
                     "registration": "ready", "error_code": None,
                     "active_requests": 0 if when == "after" else rows,
                     "components": comps})
    for rnd, count, kb, pool in [("single", 60, 77824824, 41234567890),
                                 ("r1", 258, 76422624, 44899586048),
                                 ("r2", 31, 74684304, 48590573568),
                                 ("r3", 60, 74600000, 51000000000)]:
        recs.append({"rec": "memsample", "round": rnd, "interval_s": 5, "count": count,
                     "min_mem_available_kb": kb, "max_vram_used_bytes": 601374720,
                     "max_gtt_used_bytes": 49268068352, "max_pool_committed_bytes": pool})
    return recs


def mutate(records, case):
    """Apply exactly one defect to the canonical window (the case under test)."""
    recs = [json.loads(json.dumps(r)) for r in records]   # deep copy

    def reqs(rnd):
        return [r for r in recs if r.get("rec") == "request" and r.get("round") == rnd]

    def status(rnd, when):
        return [s for s in recs if s.get("rec") == "status"
                and s.get("round") == rnd and s.get("when") == when]

    if case == "baseline":
        pass
    elif case == "drop_r1_row":                       # G1: r1 shows 3 rows, not 4
        recs.remove(reqs("r1")[3])
    elif case == "row_500_empty":                     # G1: a row returned 500 with no content
        r = reqs("r1")[1]
        r.update(http_status=500, ok=False, finish_reason=None, content_chars=0,
                 reasoning_chars=0, usage=None, error="HTTPError 500")
    elif case == "row_no_usage":                      # G1: 200 + finish but usage is null
        r = reqs("r2")[0]
        r.update(usage=None)
    elif case == "registration_failed":               # G2: registration failed with code 8
        s = status("r1", "after")[0]
        s.update(registration="failed", error_code=8)
    elif case == "http503":                           # G1 first, then also G2: a 503 row
        reqs("r1")[0].update(http_status=503, ok=False, finish_reason=None,
                             content_chars=0, reasoning_chars=0, usage=None,
                             error="HTTPError 503 model residency is waiting for capacity")
    elif case == "size_off_3pct":                     # G3: server counted 3 % fewer than asked
        r = reqs("r1")[2]
        r["usage"] = dict(r["usage"], prompt=int(r["requested_tokens"] * 0.97))
    elif case == "prompt_never_sent":                 # G3: a prompt was measured but never sent
        recs.append({"rec": "prompt", "round": "single", "key": "s98", "chars": 100,
                     "tokens": 999, "sha256": "1" * 64})
    elif case == "mem_trough_8gib":                   # G4: MemAvailable fell to 8 GiB
        for m in [m for m in recs if m.get("rec") == "memsample" and m.get("round") == "r1"]:
            m["min_mem_available_kb"] = 8 * 1024 * 1024
    elif case == "no_single_ttft":                    # G5: the single-session reference has no TTFT
        for r in reqs("single"):
            r["ttft_s"] = None
    elif case == "warm_slower_than_cold":             # G5: the warm round is slower than cold
        for r in reqs("r2"):
            r["ttft_s"] = 1400.0
    elif case == "peak_missing":                      # G6: no r1 peak capture
        recs.remove(status("r1", "peak")[0])
    elif case == "peak_token_mismatch":               # G6: the annotation disagrees with the rows
        status("r1", "peak")[0]["tokens"] = 1
    else:
        raise SystemExit("unknown selftest case %r" % case)
    return recs


CASES = [
    ("baseline", "PASS"),
    ("drop_r1_row", "FAIL_RESPONSES"),
    ("row_500_empty", "FAIL_RESPONSES"),
    ("row_no_usage", "FAIL_RESPONSES"),
    ("registration_failed", "FAIL_HEALTH"),
    ("http503", "FAIL_RESPONSES"),          # a 503 row breaks G1 and G2; G1 is graded first
    ("size_off_3pct", "FAIL_SIZES"),
    ("prompt_never_sent", "FAIL_SIZES"),
    ("mem_trough_8gib", "FAIL_MEMORY"),
    ("no_single_ttft", "FAIL_WARMVSCOLD"),
    ("warm_slower_than_cold", "FAIL_WARMVSCOLD"),
    ("peak_missing", "FAIL_SNAPSHOT"),
    ("peak_token_mismatch", "FAIL_SNAPSHOT"),
]


def selftest():
    import tempfile
    base = base_records()
    ok_all = True
    for case, expected in CASES:
        recs = mutate(base, case)
        with tempfile.TemporaryDirectory() as td:
            for s in [r for r in recs if r.get("rec") == "status"]:
                with open(os.path.join(td, os.path.basename(s["path"])), "w") as fh:
                    json.dump({"stub_for": s["path"]}, fh)
            path = os.path.join(td, "requests.jsonl")
            with open(path, "w") as fh:
                for r in recs:
                    fh.write(json.dumps(r) + "\n")
            g = evaluate(path)
            match = g.verdict == expected
            ok_all = ok_all and match
            print("SELFTEST %-24s expected %-18s got %-18s %s"
                  % (case, expected, g.verdict, "OK" if match else "MISMATCH"))
            print(render(g))
            print("  rates: %s" % json.dumps(g.numbers.get("rates", {}), sort_keys=True))
    print("selftest: %s" % ("ALL EXPECTATIONS MET" if ok_all else "EXPECTATION MISMATCH"))
    return 0 if ok_all else 1


# ------------------------------------------------------------------ main

def main(argv):
    args = list(argv[1:])
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "--selftest":
        return selftest()
    if args[0] == "--jsonl":
        if len(args) < 2:
            raise SystemExit("usage: gate4x192k.py --jsonl <file>")
        jsonl_path = args[1]
    else:
        jsonl_path = os.path.join(args[0], "requests.jsonl")
    if not os.path.exists(jsonl_path):
        raise SystemExit("gate4x192k: no such file %s" % jsonl_path)
    g = evaluate(jsonl_path)
    print("gate4x192k %s" % jsonl_path)
    print(render(g))
    print("numbers:")
    print(json.dumps(g.numbers, indent=1, sort_keys=True))
    return 0 if g.verdict == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
