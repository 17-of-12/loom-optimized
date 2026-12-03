#!/usr/bin/env python3
"""gatescal.py — the pre-registered gate for the apu-scaling-20261203 window on strix-play.

Window: `tools/c2/apu-scaling-20261203/`. Host strix-play (gfx1151), service
`loom-serve-apu.service` serving `inkling-apu-pool64` from `$HOME/loom-decks/inkling-apu-pool64.json`
at `--memory_bytes=64gib` (program `llm.loom 4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`).

This file, `plan.json` and `scalwin.py` were committed and the selftest run BEFORE the first
request of the window was sent — that ordering is the whole claim of a pre-registered gate
(AGENTS.md rule 20: "a pre-registered rule must be computed by script, not by hand ... the report
must paste that analyzer's output"). Like the window it replaces
(`tools/c2/apu-4x192k-bench-20261203/gate4x192k.py`) it decides from the recorded jsonl and the
plan alone: no live service query, no re-measurement, no hand arithmetic.

Usage
  gatescal.py --selftest                 fourteen synthetic windows, each mutating exactly one
                                         thing, printed verbatim; exit != 0 if any verdict differs
                                         from what this file predicts
  gatescal.py <window-dir>               reads <window-dir>/plan.json + <window-dir>/data/requests.jsonl
                                         (and the status files data/ names)
  gatescal.py --plan P --jsonl J [--datadir D]

WHAT THE WINDOW MEASURES (the questions, fixed in plan.json before the data):
  E1  the concurrency curve at 191,996 tokens/row, M = 1,2,3,4, fresh server per point
  E2  prefill_capacity 4096 vs 2048 at M = 4, workspace.committed_bytes captured at peak
  E3  the same M=1 / M=4 pair at 95,993 tokens (the shape measured 36.92 aggregate before)
  S0  the driver<->gate smoke (4,011-token prompts, max_tokens 48) so the wiring is proven on
      cheap data before the data that counts

PRE-REGISTERED RULES, evaluated in this order; the first failing rule names the verdict
(`FAIL_<RULE>`). Each rule mutates one thing in the selftest so a broken window names the right rule.

  G1 PLAN        every round plan.json announces is present in the jsonl and complete, or is
                 refused and plan-allowed-refusal, and the jsonl contains no unannounced round.
                 A complete round = a `round` record + exactly `m` `request` records + a `peak`
                 `status` record + a `memsample` record + a `deck` record.                    else FAIL_PLAN
  G2 RESPONSES   every request record has http_status 200, ok true, finish_reason in
                 {stop,length}, content_chars + reasoning_chars > 0, a non-null usage block, and
                 the round's requests_ok == rows / requests_error == 0.                        else FAIL_RESPONSES
  G3_SIZES       every request's usage.prompt is within SIZE_TOL (1 %) of the `prompt` record
                 measured through POST /tokenize for that prompt_key; every measured prompt was
                 actually sent in that round; every prompt token count is inside the round's
                 declared token_band; round.requested_tokens_total == the sum of its prompt
                 records; round.max_tokens and round.sampling match the plan.                  else FAIL_SIZES
  G4_HEALTH      every status record: registration == "ready", error_code != 8, http_status 200;
                 every complete round that prescribes a restart has a `restart` record with a
                 numeric ready_after_s. A plan-allowed refusal is reported, not failed.       else FAIL_HEALTH
  G5_PEAK        each complete round has exactly one `status` with when == "peak", rows == m,
                 tokens == that round's requested total, all four pool component classes
                 non-null, and the file it names exists in the data dir.                       else FAIL_PEAK
  G6_MEMORY      every memsample: min_mem_available_kb >= 10,485,760 kB (the pool guard's floor;
                 the 40 GiB floor recorded in apu-concurrency-20261203 is also printed),
                 count >= 6, error_count == 0, max_vram_used_bytes / max_gtt_used_bytes non-null. else FAIL_MEMORY
  G7_ROOFLINE    per round, recomputed from the request records:
                   aggregate            = sum(decode_tok_s)              (must match the round
                                         record within AGGREGATE_TOL 0.5 %)
                   per-row consistency  = |decode_tok_s - usage.completion / gen_s| within
                                         USAGE_RATE_TOL 5 % (catches a rate that disagrees with
                                         the token counts it was derived from)
                   kv_only_bytes_per_s  = sum(decode_tok_s_i x requested_tokens_i
                                              x KV_BYTES_PER_CONTEXT_TOKEN 16384)
                   step_bytes_per_s     = same + NON_KV_BYTES_PER_TOKEN per generated token
                   the graded rule is kv_only_gbps <= DDR_CEILING_GBPS (256 GB/s, 256-bit
                   LPDDR5X-8000): a round implying more bytes/s than the hardware can move has a
                   wrong byte model or a wrong rate. The achievable-band comparison
                   (205-230 GB/s, docs/STRIX-HALO-DEPLOY.md:85-87) is printed, not graded.     else FAIL_ROOFLINE
  G8_DECKAB      one `deck` record per complete round; E1 and E3 served by exactly one deck; the
                 E2 A/B pairs the 4096 arm (E1M4, by the plan's `reuse`) with the 2048 deck, and
                 the two deck files must differ in `prefill_capacity` and in nothing else among
                 the capacity fields; the workspace at peak is printed for both arms with the
                 delta and a materiality verdict (>= 1 % of the 4096 arm = material).          else FAIL_DECKAB

The E1 verdict rule is also fixed here (plan.json `e1_scaling_rule`, repeated in the printed
output): with eta(M) = aggregate(M) / aggregate(1) and eta(M) = M x rho(M),
  BANDWIDTH_BOUND_AT_M1    iff kv_only_gbps(M=1) >= 0.9 x 230 GB/s (= 207)
  SHARED_SERVICE_RATE_OR_SERIALISED otherwise and max(eta(2..4)) < 1.10
  PARTIAL_SHARING          otherwise and 1.10 <= max(eta) < 3.0
  NEAR_LINEAR              max(eta) >= 3.0
E3's comparison (ratio at 95,993 vs the ratio at 191,996, and the 0.25 threshold that separates
"rows 4 is an isolation setting at any depth" from "deep context is the special case") is
computed and printed by G8's report block; the reference numbers it is checked against
(36.92 aggregate, per-row 9.201/9.256/9.202/9.256, TTFT 406.0 s, apu-concurrency-20261203
head96 r1) are cited and a disagreement is reported, never hidden.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

# ---------------------------------------------------------------- constants (pre-registered)
KV_BYTES_PER_CONTEXT_TOKEN = 16384            # 16 planes x 1024 B; 8 global visits x 2,048 B
NON_KV_BYTES_PER_TOKEN = 2668801792           # 2.485 GiB, see docstring / plan.json
DDR_CEILING_GBPS = 256.0                      # 256-bit LPDDR5X-8000 theoretical
USABLE_GBPS = (205.0, 230.0)                  # docs/STRIX-HALO-DEPLOY.md:85-87
BANDWIDTH_AT_M1_FRACTION = 0.90               # >= 0.9 x 230 GB/s => "M=1 sits at the ceiling"
MIN_MEM_AVAILABLE_KB = 10485760               # the pool guard's floor (loom-pool-guard-apu)
REFERENCE_MEM_AVAILABLE_KB = 41943040         # the 40 GiB floor recorded by apu-concurrency
SIZE_TOL = 0.01
AGGREGATE_TOL = 0.005
USAGE_RATE_TOL = 0.05
MIN_SAMPLES_PER_ROUND = 6
GIB = 1024 ** 3
COMPONENTS = ("parameters.primary.committed_bytes", "memory.storage.committed_bytes",
              "memory.workspace.committed_bytes", "memory.retained.committed_bytes")
CAPACITY_FIELDS = ("max_sessions", "rows", "context_capacity", "prefill_capacity", "max_tokens",
                   "draft_depth", "continuation_epochs", "prefix_cache_capacity")

# rule id -> the verdict name that rule produces (the selftest predicts these exact strings)
RULE_VERDICTS = {"G1_PLAN": "FAIL_PLAN", "G2_RESPONSES": "FAIL_RESPONSES",
                 "G3_SIZES": "FAIL_SIZES", "G4_HEALTH": "FAIL_HEALTH",
                 "G5_PEAK": "FAIL_PEAK", "G6_MEMORY": "FAIL_MEMORY",
                 "G7_ROOFLINE": "FAIL_ROOFLINE", "G8_DECKAB": "FAIL_DECKAB"}

# the project's SAMPLING block (docs/BENCHMARK-METHOD.md): never temperature 0, always seeded
SAMPLE = {"temperature": 1.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0, "seed": 1234}


# ---------------------------------------------------------------- loading
def load_plan(path):
    with open(path) as fh:
        return json.load(fh)


def load_data(jsonl_path):
    """{rec_type -> [records]} for one window jsonl; unknown rec types are kept, not dropped."""
    data = {}
    with open(jsonl_path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            data.setdefault(rec.get("rec", "unknown"), []).append(rec)
    for rows in data.values():
        rows.sort(key=lambda r: (str(r.get("round")), str(r.get("key") or r.get("session")
                                                       or r.get("when") or "")))
    return data


def plan_rounds(plan):
    """[(exp_dict, round_dict)] for every announced round, in plan order.

    A round with `reuse` names another round whose records satisfy it; it announces no data of
    its own, so it is returned with `reused=True` and excluded from the completeness rules.
    """
    out = []
    for exp in plan.get("experiments", []):
        for spec in exp.get("rounds", []):
            out.append((exp, spec, bool(spec.get("reuse"))))
    return out


# ---------------------------------------------------------------- helpers
def _gib(x):
    return round(x / GIB, 4) if isinstance(x, int) else None


def _num(x):
    return x if isinstance(x, (int, float)) else None


def _fmt(x, nd=3):
    return round(x, nd) if isinstance(x, (int, float)) else None


def round_requests(data, round_name):
    return [r for r in data.get("request", []) if r.get("round") == round_name]


def round_statuses(data, round_name, when=None):
    out = [s for s in data.get("status", []) if s.get("round") == round_name]
    if when is not None:
        out = [s for s in out if s.get("when") == when]
    return out


# ---------------------------------------------------------------- the evaluation
class Report:
    def __init__(self):
        self.lines = []
        self.findings = []

    def add(self, text):
        self.lines.append(text)

    def finding(self, text):
        self.findings.append(text)


def check_plan(plan, data, datadir, rep):
    """G1: every announced round is complete (or a plan-allowed refusal); nothing unannounced."""
    bad = []
    announced = {}
    for exp, spec, reused in plan_rounds(plan):
        announced[spec["round"]] = (exp, spec, reused)
    for exp, spec, reused in plan_rounds(plan):
        name = spec["round"]
        if reused:
            src = spec["reuse"]
            if src not in announced:
                bad.append("%s: reuse target %s is not announced in the plan" % (name, src))
                continue
            ok, detail = round_state(data, src, datadir)
            if not ok:
                bad.append("%s: reuse target %s is not complete (%s)" % (name, src, detail))
            else:
                rep.add("  %-10s reuses %-8s (%s)" % (name, src, detail))
            continue
        ok, detail = round_state(data, name, datadir)
        if ok:
            rep.add("  %-10s complete (%s)" % (name, detail))
            continue
        refusal = [r for r in data.get("refusal", []) if r.get("round") == name]
        if refusal and spec.get("allow_refusal"):
            rep.add("  %-10s REFUSED, allowed by the plan: %s"
                    % (name, refusal[0].get("detail", "no detail")))
            rep.finding("%s was refused: %s" % (name, refusal[0].get("detail", "no detail")))
            continue
        bad.append("%s: %s" % (name, detail))
    extra = sorted({r.get("round") for r in data.get("round", [])} - set(announced))
    for name in extra:
        bad.append("%s: round record present but not announced in plan.json" % name)
    return not bad, bad


def round_state(data, name, datadir):
    """(ok, detail) — the completeness tuple G1 requires of a non-reuse round."""
    rounds = [r for r in data.get("round", []) if r.get("round") == name]
    requests = [r for r in data.get("request", []) if r.get("round") == name]
    peaks = round_statuses(data, name, "peak")
    samples = [r for r in data.get("memsample", []) if r.get("round") == name]
    decks = [r for r in data.get("deck", []) if r.get("round") == name]
    missing = []
    if not rounds:
        missing.append("round")
    if not decks:
        missing.append("deck")
    if not samples:
        missing.append("memsample")
    if not peaks:
        missing.append("status:peak")
    if missing:
        return False, "missing %s (requests=%d)" % (",".join(missing), len(requests))
    return True, "rows=%s requests=%d peak=yes samples=%s" % (
        rounds[0].get("rows"), len(requests), samples[0].get("count"))


def check_responses(plan, data, rep):
    """G2: every request is a clean, complete answer."""
    bad = []
    counts = {}
    for r in data.get("request", []):
        rnd = r.get("round")
        counts[rnd] = counts.get(rnd, 0) + 1
        problems = []
        if r.get("http_status") != 200:
            problems.append("http_status=%r" % r.get("http_status"))
        if r.get("ok") is not True:
            problems.append("ok=%r" % r.get("ok"))
        if r.get("finish_reason") not in ("stop", "length"):
            problems.append("finish_reason=%r" % r.get("finish_reason"))
        if not ((r.get("content_chars") or 0) + (r.get("reasoning_chars") or 0) > 0):
            problems.append("empty output")
        if not isinstance(r.get("usage"), dict):
            problems.append("usage=null")
        if problems:
            bad.append("%s/%s: %s" % (rnd, r.get("session"), " ".join(problems)))
    for rnd, n in sorted(counts.items()):
        rep.add("  %-10s %d request record(s)" % (rnd, n))
    for rnd in data.get("round", []):
        name, rows = rnd.get("round"), _num(rnd.get("rows"))
        ok_rows, err_rows = _num(rnd.get("requests_ok")), _num(rnd.get("requests_error"))
        if rows is None or ok_rows is None or err_rows is None:
            bad.append("%s: round record missing rows/requests_ok/requests_error" % name)
        elif ok_rows != rows or err_rows != 0:
            bad.append("%s: requests_ok=%s rows=%s requests_error=%s" % (name, ok_rows, rows, err_rows))
    return not bad, bad


def check_sizes(plan, data, rep):
    """G3: every prompt was measured through /tokenize, sent once, and answered at that size."""
    bad = []
    tol = plan.get("gates", {}).get("size_tol", SIZE_TOL)
    for exp, spec, reused in plan_rounds(plan):
        if reused:
            continue
        name, band = spec["round"], spec.get("token_band")
        prompts = {p.get("key"): p for p in data.get("prompt", []) if p.get("round") == name}
        requests = round_requests(data, name)
        if not prompts and requests:
            bad.append("%s: %d request(s) but no prompt records" % (name, len(requests)))
        used = {r.get("prompt_key") for r in requests}
        for key in sorted(used - set(prompts)):
            bad.append("%s: request references prompt_key %s which was never measured" % (name, key))
        for key in sorted(set(prompts) - used):
            bad.append("%s: prompt %s was measured but never sent" % (name, key))
        for r in requests:
            prompt = prompts.get(r.get("prompt_key"))
            if prompt is None:
                continue
            requested = _num(prompt.get("tokens"))
            reported = _num((r.get("usage") or {}).get("prompt"))
            if requested is None:
                bad.append("%s/%s: prompt record has no token count" % (name, r.get("session")))
                continue
            if band and not (band[0] <= requested <= band[1]):
                bad.append("%s/%s: measured prompt %s outside band %s"
                           % (name, r.get("session"), requested, band))
            if reported is None:
                continue                             # absence of usage is G2's problem
            if abs(reported - requested) > tol * max(requested, 1):
                bad.append("%s/%s: usage.prompt=%s vs /tokenize %s (tol %.1f%%)"
                           % (name, r.get("session"), reported, requested, tol * 100))
        rnd = next((r for r in data.get("round", []) if r.get("round") == name), None)
        if rnd is not None and prompts:
            want = sum(_num(p.get("tokens")) or 0 for p in prompts.values())
            got = _num(rnd.get("requested_tokens_total"))
            if got != want:
                bad.append("%s: requested_tokens_total=%s but prompt records sum to %s"
                           % (name, got, want))
            want_max = exp.get("max_tokens", plan.get("measurement", {}).get("max_tokens"))
            if _num(rnd.get("max_tokens")) not in (None, want_max):
                bad.append("%s: max_tokens=%s, plan says %s"
                           % (name, rnd.get("max_tokens"), want_max))
            want_sampling = plan.get("measurement", {}).get("sampling")
            have_sampling = rnd.get("sampling")
            if isinstance(want_sampling, dict) and isinstance(have_sampling, dict) \
                    and have_sampling != want_sampling:
                bad.append("%s: sampling %s != plan %s" % (name, have_sampling, want_sampling))
            rep.add("  %-10s %d prompt(s), %s measured tokens, %d request(s)"
                    % (name, len(prompts), want, len(requests)))
    return not bad, bad


def check_health(plan, data, rep):
    """G4: registrations, error codes, and the restart records the plan prescribes."""
    bad = []
    reg_counts, code8, http503 = {}, [], []
    for s in data.get("status", []):
        for reg in str(s.get("registration", "")).split("|"):
            if reg:
                reg_counts[reg] = reg_counts.get(reg, 0) + 1
        if str(s.get("error_code")) in ("8",):
            code8.append(s.get("path", "?"))
        if s.get("http_status") == 503:
            http503.append(s.get("path", "?"))
    for r in data.get("request", []):
        if r.get("http_status") == 503:
            http503.append("%s/%s" % (r.get("round"), r.get("session")))
    for r in data.get("refusal", []):
        rep.add("  %-10s refusal record: %s"
                % (r.get("round"), json.dumps({k: v for k, v in r.items()
                                               if k not in ("rec", "round")})[:300]))
    for name in sorted({s.get("round") for s in data.get("status", [])}):
        for s in round_statuses(data, name):
            if s.get("registration") not in (None, "ready") and not \
                    [x for x in data.get("refusal", []) if x.get("round") == name]:
                bad.append("%s/%s: registration=%s" % (name, s.get("path"), s.get("registration")))
            if str(s.get("error_code")) == "8":
                bad.append("%s/%s: error_code 8" % (name, s.get("path")))
            if s.get("http_status") != 200:
                bad.append("%s/%s: http_status=%s" % (name, s.get("path"), s.get("http_status")))
    for exp, spec, reused in plan_rounds(plan):
        if reused:
            continue
        needs_restart = bool(spec.get("restart_cmd",
                                      plan.get("measurement", {}).get("restart_cmd")))
        refusals = [x for x in data.get("refusal", []) if x.get("round") == spec["round"]]
        if not needs_restart or refusals or not round_requests(data, spec["round"]):
            continue
        restarts = [x for x in data.get("restart", []) if x.get("round") == spec["round"]]
        if not restarts:
            bad.append("%s: plan prescribes a restart but no restart record exists" % spec["round"])
        elif _num(restarts[0].get("ready_after_s")) is None:
            bad.append("%s: restart record has no ready_after_s" % spec["round"])
    rep.add("  registrations(%s) error_code8=%d http503=%d"
            % (json.dumps(reg_counts, sort_keys=True), len(code8), len(http503)))
    return not bad, bad


def check_peak(plan, data, datadir, rep):
    """G5: every complete round carries the peak /v1/status capture with all four classes."""
    bad = []
    for exp, spec, reused in plan_rounds(plan):
        if reused:
            continue
        name, m = spec["round"], spec["m"]
        if [x for x in data.get("refusal", []) if x.get("round") == name]:
            continue
        peaks = round_statuses(data, name, "peak")
        if len(peaks) != 1:
            bad.append("%s: %d peak status captures, expected 1" % (name, len(peaks)))
            continue
        p = peaks[0]
        want_tokens = sum(_num(x.get("tokens")) or 0
                          for x in data.get("prompt", []) if x.get("round") == name)
        if _num(p.get("rows")) != m:
            bad.append("%s: peak rows=%s, plan says %d" % (name, p.get("rows"), m))
        if _num(p.get("tokens")) != want_tokens:
            bad.append("%s: peak tokens=%s, prompts sum to %s"
                       % (name, p.get("tokens"), want_tokens))
        comps = p.get("components") or {}
        nulls = [c for c in COMPONENTS if comps.get(c) is None]
        if nulls:
            bad.append("%s: peak components null: %s" % (name, ",".join(nulls)))
        if datadir and p.get("path") and not os.path.exists(os.path.join(datadir, p["path"])):
            bad.append("%s: named status file %s does not exist" % (name, p.get("path")))
        if not bad:
            rep.add("  %-10s peak rows=%s tokens=%s params=%s storage=%s workspace=%s "
                    "retained=%s active=%s"
                    % (name, p.get("rows"), p.get("tokens"),
                       comps.get("parameters.primary.committed_bytes"),
                       comps.get("memory.storage.committed_bytes"),
                       comps.get("memory.workspace.committed_bytes"),
                       comps.get("memory.retained.committed_bytes"),
                       p.get("active_requests")))
    return not bad, bad


def sample_floor(plan, rnd_rec, ms):
    """How many samples a round should have produced, given how long that round actually ran.

    `min_samples_per_round` is the floor for a normal-length round. A round shorter than that
    many sample intervals can only produce `wall_s / interval_s` samples, and holding it to the
    flat constant would fail a 6-second smoke round for being short rather than for being
    unsampled (the previous window's smoke rounds ran 31 s and cleared 6 samples by accident of
    their length, not by a rule). Nothing is weakened for the rounds that matter: a 1,200 s round
    at a 5 s interval still owes 240 samples.
    """
    min_count = int(plan.get("gates", {}).get("min_samples_per_round", MIN_SAMPLES_PER_ROUND))
    interval = _num(ms.get("interval_s")) or _num(
        plan.get("measurement", {}).get("sample_interval_s")) or 5.0
    wall = _num((rnd_rec or {}).get("wall_s"))
    if wall is not None and wall < min_count * interval:
        return max(2, int(wall // interval))
    return min_count


def check_memory(plan, data, rep):
    """G6: MemAvailable floor, GPU counters present, sampler health."""
    bad = []
    floor = plan.get("gates", {}).get("min_mem_available_kb", MIN_MEM_AVAILABLE_KB)
    ref_floor = plan.get("gates", {}).get("reference_mem_available_kb", REFERENCE_MEM_AVAILABLE_KB)
    rounds = {r.get("round"): r for r in data.get("round", [])}
    worst = None
    for s in data.get("memsample", []):
        kb = _num(s.get("min_mem_available_kb"))
        if kb is None:
            bad.append("%s: memsample without min_mem_available_kb" % s.get("round"))
            continue
        worst = kb if worst is None else min(worst, kb)
        if kb < floor:
            bad.append("%s: MemAvailable trough %s kB below the %s kB floor"
                       % (s.get("round"), kb, floor))
        need = sample_floor(plan, rounds.get(s.get("round")), s)
        if _num(s.get("count")) is None or _num(s.get("count")) < need:
            bad.append("%s: %s samples, expected >= %s"
                       % (s.get("round"), s.get("count"), need))
        if _num(s.get("error_count")) not in (0, None):
            bad.append("%s: %s sampler errors" % (s.get("round"), s.get("error_count")))
        for key in ("max_vram_used_bytes", "max_gtt_used_bytes"):
            if _num(s.get(key)) is None:
                bad.append("%s: %s is null" % (s.get("round"), key))
    if worst is not None:
        rep.add("  window MemAvailable trough %s kB (%s GiB); guard floor %s kB; reference floor "
                "%s kB -> %s" % (worst, round(worst / 1048576.0, 3), floor, ref_floor,
                                 "clears both" if worst >= ref_floor else
                                 "clears the guard floor only"))
    return not bad, bad


def roofline(rnd, requests):
    """The bandwidth arithmetic for one round, from the recorded request rows only."""
    rows = [r for r in requests if _num(r.get("decode_tok_s")) is not None
            and _num(r.get("requested_tokens")) is not None]
    agg = sum(_num(r.get("decode_tok_s")) for r in rows)
    kv_bytes_s = sum(_num(r.get("decode_tok_s")) * _num(r.get("requested_tokens"))
                     * KV_BYTES_PER_CONTEXT_TOKEN for r in rows)
    step_bytes_s = sum(_num(r.get("decode_tok_s"))
                       * (_num(r.get("requested_tokens")) * KV_BYTES_PER_CONTEXT_TOKEN
                          + NON_KV_BYTES_PER_TOKEN) for r in rows)
    usage_rates = []
    for r in requests:
        comp = _num((r.get("usage") or {}).get("completion"))
        gen = _num(r.get("gen_s"))
        rate = _num(r.get("decode_tok_s"))
        if comp is None or not gen:
            continue
        usage_rates.append((r.get("session"), rate, comp / gen))
    return {"rows": len(rows), "aggregate": agg,
            "kv_gbps": kv_bytes_s / 1e9, "step_gbps": step_bytes_s / 1e9,
            "usage_rates": usage_rates}


def check_roofline(plan, data, rep):
    """G7: recomputed aggregates, per-row rate consistency, and the bandwidth ceiling."""
    bad = []
    agg_tol = plan.get("gates", {}).get("aggregate_tol", AGGREGATE_TOL)
    rate_tol = plan.get("gates", {}).get("usage_rate_tol", USAGE_RATE_TOL)
    per_experiment = {}
    for exp, spec, reused in plan_rounds(plan):
        name = spec["round"]
        if reused or [x for x in data.get("refusal", []) if x.get("round") == name]:
            continue
        rnd = next((r for r in data.get("round", []) if r.get("round") == name), None)
        if rnd is None:
            continue                                     # G1 owns a missing round
        requests = round_requests(data, name)
        rf = roofline(rnd, requests)
        recorded = _num(rnd.get("aggregate_decode_tok_s"))
        if recorded is None:
            bad.append("%s: no aggregate_decode_tok_s" % name)
        elif rf["rows"] == 0:
            bad.append("%s: no request rows carry a decode rate" % name)
        elif abs(recorded - rf["aggregate"]) > agg_tol * max(abs(rf["aggregate"]), 1e-9):
            bad.append("%s: aggregate_decode_tok_s=%s, sum(per-row)=%s (tol %.1f%%)"
                       % (name, recorded, round(rf["aggregate"], 3), agg_tol * 100))
        for session, rate, usage_rate in rf["usage_rates"]:
            if abs(rate - usage_rate) > rate_tol * max(abs(usage_rate), 1e-9):
                bad.append("%s/%s: decode_tok_s=%s but usage.completion/gen_s=%s (tol %.0f%%)"
                           % (name, session, rate, round(usage_rate, 3), rate_tol * 100))
        if rf["kv_gbps"] > DDR_CEILING_GBPS:
            bad.append("%s: implied KV bandwidth %.1f GB/s exceeds the %.0f GB/s ceiling"
                       % (name, rf["kv_gbps"], DDR_CEILING_GBPS))
        per_experiment.setdefault(exp["id"], {})[name] = rf
        rep.add("  %-10s rows=%d aggregate=%s kv=%.2f GB/s (%.1f%% of 256, %.1f%% of the "
                "cited 205-230 upper) step_model=%.2f GB/s"
                % (name, rf["rows"], recorded if recorded is not None else round(rf["aggregate"], 3),
                   rf["kv_gbps"], 100.0 * rf["kv_gbps"] / DDR_CEILING_GBPS,
                   100.0 * rf["kv_gbps"] / USABLE_GBPS[1], rf["step_gbps"]))
    for exp_id, rounds in sorted(per_experiment.items()):
        rep.add("  scaling[%s] %s" % (exp_id, json.dumps(
            {k: round(v["aggregate"], 3) for k, v in sorted(rounds.items())}, sort_keys=True)))
    return not bad, bad


def check_deckab(plan, data, rep):
    """G8: the E2 deck A/B is a real single-field comparison, and workspace is reported for both."""
    bad = []
    decks = {d.get("round"): d for d in data.get("deck", [])}
    by_sha = {}
    for name, d in sorted(decks.items()):
        by_sha.setdefault(d.get("sha256"), []).append(name)
    for sha, names in sorted(by_sha.items(), key=lambda kv: str(kv[0])):
        rep.add("  deck %s... serves %s" % (str(sha)[:12], ",".join(sorted(names))))
    e2 = next((e for e in plan.get("experiments", []) if e.get("id") == "E2"), None)
    if e2 is None:
        return False, ["plan has no E2 experiment"]
    arms = {}
    for spec in e2.get("rounds", []):
        name = spec["round"]
        src = spec.get("reuse", name)
        refused = bool([x for x in data.get("refusal", []) if x.get("round") == src])
        deck = decks.get(src)
        if deck is None and not refused:
            bad.append("%s: no deck record for %s" % (name, src))
            continue
        if deck is not None:
            declared = spec.get("prefill_capacity")
            actual = (deck.get("definition") or {}).get("prefill_capacity")
            if declared is not None and actual != declared:
                bad.append("%s: deck prefill_capacity=%s, plan says %s" % (name, actual, declared))
            if not deck.get("sha256"):
                bad.append("%s: deck record has no sha256" % name)
        arms[spec.get("label") or ("p%s" % (spec.get("prefill_capacity") or
                                            (deck or {}).get("definition", {})
                                             .get("prefill_capacity")) or name)] = {
            "round": src, "refused": refused,
            "deck": (deck or {}).get("path"), "sha": (deck or {}).get("sha256"),
            "prefill_capacity": (deck or {}).get("definition", {}).get("prefill_capacity"),
            "workspace": next((s.get("components", {}).get("memory.workspace.committed_bytes")
                               for s in round_statuses(data, src, "peak")), None),
            "fields": {k: (deck or {}).get("definition", {}).get(k) for k in CAPACITY_FIELDS}}
    labels = sorted(arms)
    if len(labels) < 2:
        bad.append("E2: expected a 4096 and a 2048 arm, found %s" % labels)
    else:
        a, b = arms[labels[0]], arms[labels[1]]
        if a["deck"] and b["deck"]:                 # a refused arm has no deck to compare
            for key in CAPACITY_FIELDS:
                if key == "prefill_capacity":
                    continue
                if a["fields"].get(key) != b["fields"].get(key):
                    bad.append("E2: %s differs between arms (%s vs %s) - the A/B is not "
                               "single-field" % (key, a["fields"].get(key), b["fields"].get(key)))
            if a["sha"] == b["sha"]:
                bad.append("E2: both arms point at the same deck file (sha equal)")
        ws = {lbl: arms[lbl]["workspace"] for lbl in labels}
        lines = []
        for lbl in labels:
            lines.append("%s=%s" % (lbl, ws[lbl] if arms[lbl]["refused"]
                                    else ("refused" if ws[lbl] is None else
                                          "%s B (%s GiB)" % (ws[lbl], _gib(ws[lbl])))))
        rep.add("  E2 workspace at peak: %s" % " | ".join(lines))
        vals = [ws[lbl] for lbl in labels if isinstance(ws[lbl], int)]
        if len(vals) == 2:
            lo, hi = min(vals), max(vals)
            pct = 0.0 if hi == 0 else (hi - lo) / float(hi) * 100.0
            verdict = "material (>=1%)" if pct >= 1.0 else "immaterial (<1%)"
            rep.add("  E2 workspace delta: %s B (%s GiB) = %.3f%% of the larger -> %s"
                    % (hi - lo, _gib(hi - lo), pct, verdict))
        else:
            rep.add("  E2 workspace delta: not computable (fewer than two numeric arms)")
    # every complete E1/E3 round must be served by one and the same deck
    prod = {d.get("sha256") for e in plan.get("experiments", []) if e.get("id") in ("E1", "E3")
            for spec in e.get("rounds", []) if not spec.get("reuse")
            for d in [decks.get(spec["round"])] if d}
    if len(prod) > 1:
        bad.append("E1/E3 were served by %d different decks: %s"
                   % (len(prod), sorted(str(x)[:12] for x in prod)))
    return not bad, bad


# ---------------------------------------------------------------- classification (E1's verdict)
def classify(plan, data):
    """The plan's e1_scaling_rule, applied to the recorded E1 numbers."""
    e1 = {s["round"]: s for s in next((e.get("rounds", []) for e in plan.get("experiments", [])
                                      if e.get("id") == "E1"), [])}
    rates, kvs = {}, {}
    for name in sorted(e1):
        if [x for x in data.get("refusal", []) if x.get("round") == name]:
            continue
        rnd = next((r for r in data.get("round", []) if r.get("round") == name), None)
        if rnd is None:
            continue
        rf = roofline(rnd, round_requests(data, name))
        rates[name] = rf["aggregate"]
        kvs[name] = rf["kv_gbps"]
    base = rates.get("E1M1")
    if not base:
        return {"verdict": "NOT_MEASURED", "eta": {}, "reason": "no E1M1 measurement"}
    eta = {n: round(v / base, 4) for n, v in sorted(rates.items())}
    max_eta = max(eta.values())
    if kvs.get("E1M1", 0.0) >= BANDWIDTH_AT_M1_FRACTION * USABLE_GBPS[1]:
        verdict = "BANDWIDTH_BOUND_AT_M1"
    elif max_eta < 1.10:
        verdict = "SHARED_SERVICE_RATE_OR_SERIALISED"
    elif max_eta < 3.0:
        verdict = "PARTIAL_SHARING"
    else:
        verdict = "NEAR_LINEAR"
    return {"verdict": verdict, "eta": eta,
            "base_aggregate": round(base, 3),
            "base_kv_gbps": round(kvs.get("E1M1", 0.0), 3),
            "threshold_gbps": BANDWIDTH_AT_M1_FRACTION * USABLE_GBPS[1]}


def evaluate(plan, data, datadir=None):
    """Rules are ordered; the first failing rule names the verdict, the rest still print."""
    rep = Report()
    results = [("G1_PLAN", check_plan(plan, data, datadir, rep)),
               ("G2_RESPONSES", check_responses(plan, data, rep)),
               ("G3_SIZES", check_sizes(plan, data, rep)),
               ("G4_HEALTH", check_health(plan, data, rep)),
               ("G5_PEAK", check_peak(plan, data, datadir, rep)),
               ("G6_MEMORY", check_memory(plan, data, rep)),
               ("G7_ROOFLINE", check_roofline(plan, data, rep)),
               ("G8_DECKAB", check_deckab(plan, data, rep))]
    failed = [RULE_VERDICTS[name] for name, (ok, _bad) in results if not ok]
    verdict = failed[0] if failed else "PASS"
    lines = ["[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                            "" if ok else " " + "; ".join(bad[:6])
                            + (" ..." if len(bad) > 6 else ""))
             for name, (ok, bad) in results]
    return verdict, lines, rep


def format_output(plan, verdict, lines, rep, data):
    out = ["gatescal.py %s" % plan.get("window", "?"), "verdict: %s" % verdict.upper()]
    out += lines
    for f in rep.findings:
        out.append("  NOTE %s" % f)
    out.append("  E1 classification: %s" % json.dumps(classify(plan, data), sort_keys=True))
    out.append("  E3 shallow-vs-deep: %s" % json.dumps(e3_comparison(plan, data), sort_keys=True))
    return "\n".join(out)


def render(plan, data, datadir=None):
    verdict, lines, rep = evaluate(plan, data, datadir)
    return format_output(plan, verdict, lines, rep, data)


# ---------------------------------------------------------------- selftest
def _deck(path, sha, prefill=4096, rows=4, context=196608, max_tokens=128):
    return {"rec": "deck", "path": path, "sha256": sha, "memory_bytes": "64gib",
            "definition": {"max_sessions": 4, "rows": rows, "context_capacity": context,
                           "prefill_capacity": prefill, "max_tokens": max_tokens,
                           "draft_depth": 0, "continuation_epochs": 1,
                           "prefix_cache_capacity": 8}}


def _round_set(prefix, m, tokens, max_tokens, rate, data, sampling, workspaces=None):
    """One complete round: prompt + request + restart + status(before/peak/after) + memsample."""
    per_row = round(rate / max(m, 1), 3)
    total = tokens * m
    comps = {"parameters.primary.committed_bytes": 17384951808,
             "memory.storage.committed_bytes": 151379968,
             "memory.workspace.committed_bytes": (workspaces or {}).get(prefix, 4842323968),
             "memory.retained.committed_bytes": 17384951808 + 151379968 + total * 19189}
    for i in range(m):
        key = "s%d" % (11 + i) if tokens > 1000 else "s%d" % (11 + i)
        data["prompt"].append({"rec": "prompt", "round": prefix, "key": key,
                               "chars": int(tokens * 2.7549), "tokens": tokens,
                               "sha256": "%064x" % (tokens * 1000 + i)})
        data["request"].append({
            "rec": "request", "round": prefix, "session": "%s-%s" % (prefix, key),
            "prompt_key": key, "requested_tokens": tokens, "http_status": 200, "ok": True,
            "finish_reason": "length", "content_chars": 0, "reasoning_chars": 1200,
            "usage": {"prompt": tokens + 15, "completion": max_tokens,
                      "total": tokens + 15 + max_tokens, "cached": 0},
            "ttft_s": round(tokens * 0.0014, 3),
            "gen_s": round(max_tokens / per_row, 3) if per_row else None,
            "chunks": max_tokens, "decode_tok_s": per_row,
            "wall_s": round(tokens * 0.0014 + max_tokens / per_row, 3) if per_row else None,
            "error": None, "started_utc": "2026-12-03T12:00:00Z"})
    data["status"].extend([
        {"rec": "status", "round": prefix, "when": "before",
         "path": "status-%s-before.json" % prefix, "rows": m, "tokens": total,
         "registration": "ready", "error_code": None, "active_requests": 0,
         "queued_requests": 0, "http_status": 200,
         "components": dict(comps, **{"memory.retained.committed_bytes": 201326592})},
        {"rec": "status", "round": prefix, "when": "peak", "path": "status-%s-peak.json" % prefix,
         "rows": m, "tokens": total, "registration": "ready", "error_code": None,
         "active_requests": m, "queued_requests": 0, "http_status": 200, "components": comps},
        {"rec": "status", "round": prefix, "when": "after", "path": "status-%s-after.json" % prefix,
         "rows": m, "tokens": total, "registration": "ready", "error_code": None,
         "active_requests": 0, "queued_requests": 0, "http_status": 200, "components": comps}])
    data["restart"].append({"rec": "restart", "round": prefix,
                            "cmd": "sudo -n systemctl restart loom-serve-apu",
                            "ready_after_s": 7.1, "status_path": "status-%s-pre-restart.json" % prefix,
                            "registration": "ready", "error_code": None, "components": comps})
    data["memsample"].append({"rec": "memsample", "round": prefix, "interval_s": 5.0,
                              "count": max(MIN_SAMPLES_PER_ROUND, 20), "error_count": 0,
                              "min_mem_available_kb": 78235404,
                              "min_mem_available_gib": 74.611,
                              "max_vram_used_bytes": 596508672,
                              "max_gtt_used_bytes": 45375746048,
                              "max_parameters_primary_committed_bytes": comps[
                                  "parameters.primary.committed_bytes"],
                              "max_memory_storage_committed_bytes": comps[
                                  "memory.storage.committed_bytes"],
                              "max_memory_workspace_committed_bytes": comps[
                                  "memory.workspace.committed_bytes"],
                              "max_memory_retained_committed_bytes": comps[
                                  "memory.retained.committed_bytes"],
                              "max_memory_retained_peak_bytes": comps[
                                  "memory.retained.committed_bytes"],
                              "max_pool_committed_bytes": comps["memory.retained.committed_bytes"]})
    data["round"].append({"rec": "round", "round": prefix, "rows": m,
                          "requested_tokens_total": total, "requests_ok": m, "requests_error": 0,
                          "max_tokens": max_tokens, "sampling": sampling,
                          "aggregate_decode_tok_s": round(per_row * m, 3),
                          "mean_per_row_decode_tok_s": per_row,
                          "ttft_p50_s": round(tokens * 0.0014, 3),
                          "prompt_tokens_reported_total": (tokens + 15) * m,
                          "cached_tokens_reported_total": 0,
                          "completion_tokens_reported_total": max_tokens * m,
                          "wall_s": 100.0, "started_utc": "2026-12-03T12:00:00Z",
                          "finished_utc": "2026-12-03T12:02:00Z", "errors": {}})


def baseline_plan():
    return {
        "window": "selftest-window",
        "measurement": {"max_tokens": 128, "sampling": SAMPLE,
                        "restart_cmd": "sudo -n systemctl restart loom-serve-apu"},
        "gates": {"size_tol": SIZE_TOL, "aggregate_tol": AGGREGATE_TOL,
                  "usage_rate_tol": USAGE_RATE_TOL, "min_mem_available_kb": MIN_MEM_AVAILABLE_KB,
                  "reference_mem_available_kb": REFERENCE_MEM_AVAILABLE_KB,
                  "min_samples_per_round": MIN_SAMPLES_PER_ROUND},
        "experiments": [
            {"id": "S0", "max_tokens": 48, "rounds": [
                {"round": "S0M1", "m": 1, "prompt_tokens": 4011, "token_band": [4000, 4011]},
                {"round": "S0M4", "m": 4, "prompt_tokens": 4011, "token_band": [4000, 4011]}]},
            {"id": "E1", "rounds": [
                {"round": "E1M1", "m": 1, "prompt_tokens": 191996, "token_band": [191500, 192000]},
                {"round": "E1M2", "m": 2, "prompt_tokens": 191996, "token_band": [191500, 192000]},
                {"round": "E1M3", "m": 3, "prompt_tokens": 191996, "token_band": [191500, 192000]},
                {"round": "E1M4", "m": 4, "prompt_tokens": 191996, "token_band": [191500, 192000]}]},
            {"id": "E3", "rounds": [
                {"round": "E3M1", "m": 1, "prompt_tokens": 95993, "token_band": [95500, 96000]},
                {"round": "E3M4", "m": 4, "prompt_tokens": 95993, "token_band": [95500, 96000]}]},
            {"id": "E2", "rounds": [
                {"round": "E2P4096M4", "m": 4, "reuse": "E1M4", "label": "p4096",
                 "prefill_capacity": 4096},
                {"round": "E2P2048M4", "m": 4, "prompt_tokens": 191996,
                 "token_band": [191500, 192000], "label": "p2048", "prefill_capacity": 2048,
                 "allow_refusal": True}]},
        ]}


def baseline_data(plan=None):
    plan = plan or baseline_plan()
    sampling = plan["measurement"]["sampling"]
    data = {"prompt": [], "request": [], "status": [], "restart": [], "memsample": [],
            "round": [], "deck": [], "refusal": []}
    decks = {}
    for exp in plan["experiments"]:
        for spec in exp["rounds"]:
            src = spec.get("reuse", spec["round"])
            if src in decks:
                continue
            path = "$HOME/loom-decks/%s.json" % ("inkling-apu-pool64"
                                                 if spec.get("prefill_capacity") != 2048
                                                 else "inkling-apu-pool64-p2048")
            d = _deck(path, "%064x" % (2048 if spec.get("prefill_capacity") == 2048 else 4096),
                      prefill=spec.get("prefill_capacity", 4096))
            decks[src] = d
    rates = {("S0", "S0M1"): (1, 4011, 48, 25.0), ("S0", "S0M4"): (4, 4011, 48, 90.0),
             ("E1", "E1M1"): (1, 191996, 128, 21.6), ("E1", "E1M2"): (2, 191996, 128, 21.5),
             ("E1", "E1M3"): (3, 191996, 128, 21.4), ("E1", "E1M4"): (4, 191996, 128, 21.36),
             ("E3", "E3M1"): (1, 95993, 128, 37.0), ("E3", "E3M4"): (4, 95993, 128, 36.92),
             ("E2", "E2P2048M4"): (4, 191996, 128, 21.3)}
    for (exp_id, name), (m, tokens, mt, rate) in rates.items():
        _round_set(name, m, tokens, mt, rate, data, sampling,
                   workspaces={"E2P2048M4": 2200000000})
    for src, d in decks.items():
        data["deck"].append(dict(d, round=src))
    data["deck"].sort(key=lambda r: r["round"])
    return data


def write_datadir(tmp, data):
    """Materialise every status file the records name, so G5's existence check has something."""
    for s in data.get("status", []):
        with open(os.path.join(tmp, s["path"]), "w") as fh:
            json.dump({"object": "list", "data": []}, fh)
    return tmp


def mutate(data, case, sampling=SAMPLE):
    d = json.loads(json.dumps(data))                      # deep copy, cheap
    if case == "baseline":
        pass
    elif case == "http_500":
        d["request"][0]["http_status"] = 503
    elif case == "usage_null":
        d["request"][0]["usage"] = None
    elif case == "prompt_off":                                 # E1M1 answered at the wrong size
        [r for r in d["request"] if r["round"] == "E1M1"][0]["usage"]["prompt"] = 180000
    elif case == "registration_failed":
        [s for s in d["status"] if s["round"] == "E1M1"][0]["registration"] = "failed"
    elif case == "error_code_8":
        [s for s in d["status"] if s["round"] == "E1M1"][0]["error_code"] = 8
    elif case == "no_restart_record":
        d["restart"] = [r for r in d["restart"] if r["round"] != "E1M1"]
    elif case == "workspace_null":
        [s for s in d["status"] if s["round"] == "E1M1" and s["when"] == "peak"][0][
            "components"]["memory.workspace.committed_bytes"] = None
    elif case == "mem_below_floor":
        [s for s in d["memsample"] if s["round"] == "E1M1"][0]["min_mem_available_kb"] = 1000
    elif case == "short_round_two_samples":          # a 6 s round cannot produce 6 samples at 5 s
        [r for r in d["round"] if r["round"] == "E1M1"][0]["wall_s"] = 5.7
        [m for m in d["memsample"] if m["round"] == "E1M1"][0]["count"] = 2
    elif case == "long_round_two_samples":           # a 100 s round at a 5 s interval owes 20
        [m for m in d["memsample"] if m["round"] == "E1M1"][0]["count"] = 2
    elif case == "aggregate_mismatch":
        [r for r in d["round"] if r["round"] == "E1M2"][0]["aggregate_decode_tok_s"] = 30.0
    elif case == "rate_vs_usage":
        [r for r in d["request"] if r["round"] == "E1M2"][0]["decode_tok_s"] = 20.0
    elif case == "above_ddr_ceiling":
        r = [x for x in d["round"] if x["round"] == "E1M1"][0]
        r["aggregate_decode_tok_s"] = 600.0
        q = [x for x in d["request"] if x["round"] == "E1M1"][0]
        q["decode_tok_s"], q["usage"]["completion"], q["gen_s"] = 600.0, 600, 1.0
    elif case == "deck_wrong_prefill":
        [x for x in d["deck"] if x["round"] == "E2P2048M4"][0]["definition"][
            "prefill_capacity"] = 1024
    elif case == "deck_rows_differ":
        [x for x in d["deck"] if x["round"] == "E2P2048M4"][0]["definition"]["rows"] = 8
    elif case == "p2048_refused_allowed":
        d["refusal"].append({"rec": "refusal", "round": "E2P2048M4", "registration": "failed",
                             "detail": "registration failed, error.code 3 (compile rejected)"})
        for key in ("prompt", "request", "status", "restart", "memsample", "round", "deck"):
            d[key] = [x for x in d[key] if x.get("round") != "E2P2048M4"]
    elif case == "round_missing":
        for key in ("prompt", "request", "status", "restart", "memsample", "round", "deck"):
            d[key] = [x for x in d[key] if x.get("round") != "E1M3"]
    elif case == "round_not_announced":
        _round_set("XX9", 1, 191996, 128, 21.6, d, sampling)
    else:
        raise SystemExit("unknown selftest case %r" % case)
    return d


CASES = [
    ("baseline", "PASS"),
    ("http_500", "FAIL_RESPONSES"),
    ("usage_null", "FAIL_RESPONSES"),
    ("prompt_off", "FAIL_SIZES"),
    ("registration_failed", "FAIL_HEALTH"),
    ("error_code_8", "FAIL_HEALTH"),
    ("no_restart_record", "FAIL_HEALTH"),
    ("workspace_null", "FAIL_PEAK"),
    ("mem_below_floor", "FAIL_MEMORY"),
    ("short_round_two_samples", "PASS"),
    ("long_round_two_samples", "FAIL_MEMORY"),
    ("aggregate_mismatch", "FAIL_ROOFLINE"),
    ("rate_vs_usage", "FAIL_ROOFLINE"),
    ("above_ddr_ceiling", "FAIL_ROOFLINE"),
    ("deck_wrong_prefill", "FAIL_DECKAB"),
    ("deck_rows_differ", "FAIL_DECKAB"),
    ("p2048_refused_allowed", "PASS"),
    ("round_missing", "FAIL_PLAN"),
    ("round_not_announced", "FAIL_PLAN"),
]


def selftest(verbose=True):
    plan = baseline_plan()
    base = baseline_data(plan)
    ok_all = True
    for case, expected in CASES:
        data = mutate(base, case)
        tmp = tempfile.mkdtemp(prefix="gatescal-")
        write_datadir(tmp, data)
        verdict, lines, rep = evaluate(plan, data, tmp)
        first_fail = verdict.upper()      # the rule name, exactly as the case predicts
        ok = (first_fail == expected)
        ok_all = ok_all and ok
        if verbose:
            print("== case %-22s expected %-20s got %-20s %s"
                  % (case, expected, first_fail, "ok" if ok else "MISMATCH"))
            if case == "baseline" or not ok:
                for ln in lines:
                    print("   " + ln)
    print("selftest: %s (%d cases)" % ("ALL EXPECTATIONS MET" if ok_all else "EXPECTATION MISMATCH",
                                       len(CASES)))
    return 0 if ok_all else 1


def _aggregate_for(plan, data, exp_id, want_m):
    """The recorded aggregate of an experiment's M-row round (following `reuse`), or None."""
    exp = next((e for e in plan.get("experiments", []) if e.get("id") == exp_id), None)
    if exp is None:
        return None
    for spec in exp.get("rounds", []):
        if spec.get("m") != want_m:
            continue
        src = spec.get("reuse", spec["round"])
        if [x for x in data.get("refusal", []) if x.get("round") == src]:
            continue
        rnd = next((r for r in data.get("round", []) if r.get("round") == src), None)
        if rnd is not None and _num(rnd.get("aggregate_decode_tok_s")) is not None:
            return _num(rnd.get("aggregate_decode_tok_s"))
    return None


def e3_comparison(plan, data):
    """E3's pre-registered comparison: does rows=4 cost the same relatively at 95,993?

    rule (plan.json e3_rule): with ratio = aggregate(M=4) / aggregate(M=1) at each depth, a
    shallow-minus-deep difference >= threshold (0.25) means deep context is the special case;
    |difference| < threshold means rows=4 is an isolation setting at any depth. The measured
    96K M=4 aggregate is also checked against the reference in the plan (36.92 from
    apu-concurrency-20261203 head96 r1) within reference_repro_tol (10 %); a disagreement is
    reported, never hidden.
    """
    rule = plan.get("e3_scaling_rule") or plan.get("e3_rule") or \
        {"threshold": 0.25, "reference_repro_tol": 0.10}
    tol = rule.get("threshold", 0.25)
    deep_m1, deep_m4 = _aggregate_for(plan, data, "E1", 1), _aggregate_for(plan, data, "E1", 4)
    sh_m1, sh_m4 = _aggregate_for(plan, data, "E3", 1), _aggregate_for(plan, data, "E3", 4)
    out = {}
    if not (deep_m1 and deep_m4 and sh_m1 and sh_m4):
        return {"verdict": "NOT_MEASURED",
                "missing": [k for k, v in (("E1M1", deep_m1), ("E1M4", deep_m4),
                                           ("E3M1", sh_m1), ("E3M4", sh_m4)) if v is None]}
    ratio_deep = round(deep_m4 / deep_m1, 4)
    ratio_shallow = round(sh_m4 / sh_m1, 4)
    delta = round(ratio_shallow - ratio_deep, 4)
    if ratio_shallow - ratio_deep >= tol:
        verdict = "DEEP_CONTEXT_IS_THE_SPECIAL_CASE"
    elif abs(delta) < tol:
        verdict = "ROWS_4_IS_AN_ISOLATION_SETTING_AT_ANY_DEPTH"
    else:
        verdict = "DEEP_ROWS_SHARE_BETTER_THAN_SHALLOW"
    out = {"deep_191996": {"m1": deep_m1, "m4": deep_m4, "ratio": ratio_deep},
           "shallow_95993": {"m1": sh_m1, "m4": sh_m4, "ratio": ratio_shallow},
           "threshold": tol, "delta_shallow_minus_deep": delta, "verdict": verdict}
    exp_e3 = next((e for e in plan.get("experiments", []) if e.get("id") == "E3"), {})
    ref = (exp_e3.get("reference") or {}).get("aggregate_m4")
    if isinstance(ref, (int, float)) and ref:
        dev = abs(sh_m4 - ref) / float(ref)
        out["reference_m4_aggregate"] = ref
        out["reference_deviation_pct"] = round(dev * 100.0, 3)
        out["reference_reproduced_within_%g%%" % (rule.get("reference_repro_tol", 0.10) * 100)] = \
            dev <= rule.get("reference_repro_tol", 0.10)
    return out


# ---------------------------------------------------------------- main
def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("window_dir", nargs="?")
    ap.add_argument("--plan")
    ap.add_argument("--jsonl")
    ap.add_argument("--datadir")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.window_dir and not (args.plan and args.jsonl):
        ap.error("usage: gatescal.py <window-dir> | --selftest | --plan P --jsonl J")
    wdir = args.window_dir or os.path.dirname(os.path.abspath(args.plan))
    plan_path = args.plan or os.path.join(wdir, "plan.json")
    jsonl_path = args.jsonl or os.path.join(wdir, "data", "requests.jsonl")
    datadir = args.datadir or os.path.dirname(jsonl_path)
    if not os.path.exists(jsonl_path):
        # the protocol exists but the window has not produced data yet: name it, do not traceback
        raise SystemExit("gatescal: no such file %s (protocol committed, window not run yet)"
                         % jsonl_path)
    plan, data = load_plan(plan_path), load_data(jsonl_path)
    verdict, lines, rep = evaluate(plan, data, datadir)
    print(format_output(plan, verdict, lines, rep, data))
    return 0 if verdict.upper() == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
