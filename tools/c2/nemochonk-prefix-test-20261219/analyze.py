#!/usr/bin/env python3
"""Analyzer for the NemoChonk prefix-test window.

Reads a window directory laid out by window.sh:

  <run-dir>/run-<deck>/meta.json      deck, deck sha, prefix_cache_capacity, draft_depth, status,
                                      ready_seconds, model id, timestamps
  <run-dir>/run-<deck>/prefix.json    client.py --mode prefix  (per-request usage + timings)
  <run-dir>/run-<deck>/draft.json     client.py --mode draft   (warm-up + two measured requests)

and prints, per deck: the prefix-cache curve (chain phase) with its plateau point and
cached-token ratio, the fan and probe results, the paired /logz/stream prefix_cache counters, the
draft A/B decode/wall numbers; then one verdict per lever plus what would falsify it.

Every expectation is computed from recorded numbers, not from the client's character estimate:
the record a prompt of N tokens can produce is floor(N / prefill_capacity) * prefill_capacity -
the capture rule the server implements (docs/PREFIX-CACHE-1151.md; prefix_cache.c:135-140,
service.c:650-655 in the 0.3.1-dev source at /home/austinsr/prefix-src/hrx). A prompt at or below
one chunk has only its final epoch, which is never captured, and the analyzer says so instead of
reporting a miss as a failure.

Usage:
  analyze.py --run-dir /home/austinsr/nemochonk-prefix-test-20261219 [--json out.json]
  analyze.py --selftest
"""

import argparse
import glob
import json
import os
import shutil
import sys
import tempfile

PREFILL_CAPACITY = 4096          # every arm of this kit sets prefill_capacity 4096
TOLERANCE_PCT = 2.0              # below this the two arms are called "no difference"
PHASE_ORDER = {"chain": 0, "fan": 1, "probe": 2}


def record_depth(prompt_tokens, chunk=PREFILL_CAPACITY):
    """Deepest prefix record a prompt of `prompt_tokens` can produce (0 if it has no non-final
    epoch, i.e. it is never captured)."""
    if prompt_tokens is None or prompt_tokens <= chunk:
        return 0
    return (int(prompt_tokens) // chunk) * chunk


def _load(path):
    with open(path) as fh:
        return json.load(fh)


def load_runs(run_dir):
    """Collect every run-<deck>/ directory, plus any loose prefix-<deck>.json / draft-<deck>.json."""
    runs = []
    for directory in sorted(glob.glob(os.path.join(run_dir, "run-*"))):
        if not os.path.isdir(directory):
            continue
        meta_path = os.path.join(directory, "meta.json")
        meta = _load(meta_path) if os.path.exists(meta_path) else {}
        deck = meta.get("deck") or os.path.basename(directory)[len("run-"):]
        run = {"deck": deck, "dir": directory, "meta": meta, "prefix": None, "draft": None}
        for key, name in (("prefix", "prefix.json"), ("draft", "draft.json")):
            path = os.path.join(directory, name)
            if os.path.exists(path):
                run[key] = _load(path)
        runs.append(run)
    for pattern, key in (("prefix-*.json", "prefix"), ("draft-*.json", "draft")):
        prefix_len = len(pattern.split("*")[0])
        for path in sorted(glob.glob(os.path.join(run_dir, pattern))):
            deck = os.path.basename(path)[prefix_len:-len(".json")]
            target = next((r for r in runs if r["deck"] == deck), None)
            if target is None:
                target = {"deck": deck, "dir": run_dir, "meta": {"deck": deck},
                          "prefix": None, "draft": None}
                runs.append(target)
            if target[key] is None:
                target[key] = _load(path)
    return sorted(runs, key=lambda r: r["deck"])


def analyze_prefix(prefix, meta=None):
    """Prefix tables, plateau reading, probe verdicts and the telemetry counters for one arm."""
    meta = meta or {}
    requests = prefix.get("requests", []) if isinstance(prefix, dict) else []
    order = sorted(requests, key=lambda e: (PHASE_ORDER.get(e.get("phase"), 9),
                                            e.get("index") if e.get("index") is not None else -1))
    rows, by_phase, records = [], {"chain": [], "fan": [], "probe": []}, {}
    for entry in order:
        phase = entry.get("phase", "?")
        index = entry.get("index")
        usage = entry.get("usage") or {}
        prompt_tokens = usage.get("prompt_tokens", entry.get("prompt_tokens"))
        cached = entry.get("cached_tokens", usage.get("cached_tokens"))
        row = {"phase": phase, "index": index, "prompt_tokens": prompt_tokens,
               "cached_tokens": cached,
               "cached_ratio": round(cached / prompt_tokens, 4)
                               if cached and prompt_tokens else 0.0,
               "ttft_s": entry.get("ttft_s"), "wall_s": entry.get("wall_s"),
               "status": entry.get("status")}
        if phase in ("chain", "fan"):
            row["record_if_captured"] = record_depth(prompt_tokens)
            if prompt_tokens and not row["record_if_captured"]:
                row["note"] = ("prompt <= prefill_capacity: single final epoch, "
                               "never captured")
            if phase == "chain":
                prior = [records[("chain", i)] for (ph, i) in records
                         if ph == "chain" and i is not None and i < (index or 0)]
                row["expected_cached"] = max(prior) if prior else 0
                row["expectation_match"] = row["expected_cached"] == (cached or 0)
            if row["record_if_captured"]:
                key = (phase, index)
                records[key] = max(records.get(key, 0), row["record_if_captured"])
        if phase == "probe":
            row["probe_of"] = entry.get("probe_of")
            source = records.get((entry.get("probe_of"), index))
            row["expected_if_retained"] = source
            if cached in (None, 0):
                row["verdict"] = "evicted" if source else "unverifiable (no prior record)"
            elif source is None:
                row["verdict"] = f"unexpected (no prior record, cached={cached})"
            elif cached == source:
                row["verdict"] = "retained"
            elif cached < source:
                row["verdict"] = f"shallow ({cached} < {source})"
            else:
                row["verdict"] = f"unexpected ({cached} > {source})"
        rows.append(row)
        by_phase.setdefault(phase, []).append(row)

    chain = by_phase["chain"]
    series = [r["cached_tokens"] for r in chain if r["cached_tokens"] is not None]
    plateau_index = plateau_cached = None
    for i in range(1, len(series)):
        if series[i] <= series[i - 1]:
            plateau_index, plateau_cached = chain[i]["index"], series[i - 1]
            break
    telemetry = prefix.get("telemetry") if isinstance(prefix.get("telemetry"), dict) else None
    if telemetry is None:
        for entry in reversed(order):
            sample = entry.get("telemetry")
            if isinstance(sample, dict) and "error" not in sample:
                telemetry = sample
                break
    telemetry = telemetry or {}
    prefix_cache = telemetry.get("prefix_cache") if isinstance(telemetry, dict) else None
    return {
        "deck": prefix.get("deck"), "model": prefix.get("model"),
        "started_utc": prefix.get("started_utc"), "finished_utc": prefix.get("finished_utc"),
        "planned_requests": prefix.get("planned_requests", len(requests)),
        "request_count": len(requests),
        "counts": {k: len(v) for k, v in sorted(by_phase.items())},
        "chain_cached_series": series,
        "chain_max_cached": max(series) if series else None,
        "chain_max_record_expected": max([r.get("record_if_captured", 0) for r in chain] or [0])
                                     or None,
        "chain_expectation_matches": sum(1 for r in chain if r.get("expectation_match")),
        "chain_mean_cached_ratio": round(sum(r["cached_ratio"] for r in chain) / len(chain), 4)
                                   if chain else None,
        "plateau_index": plateau_index,
        "plateau_cached": plateau_cached,
        "extension_complete": bool(series) and plateau_index is None,
        "fan_cached": [{"index": r["index"], "cached": r["cached_tokens"],
                        "record": r.get("record_if_captured")} for r in by_phase["fan"]],
        "probes": by_phase["probe"],
        "telemetry": telemetry,
        "prefix_cache_capacity": (prefix_cache or {}).get("capacity",
                                                          meta.get("prefix_cache_capacity")),
        "prefix_cache_endpoints": (prefix_cache or {}).get("endpoints"),
        "rows": rows,
    }


def analyze_draft(draft):
    """The arm's decode / wall / prefill numbers, excluding the warm-up request."""
    measured = draft.get("measured", []) if isinstance(draft, dict) else []

    def mean(values):
        values = [v for v in values if v]
        return round(sum(values) / len(values), 3) if values else None

    return {
        "deck": draft.get("deck"), "model": draft.get("model"),
        "measured_requests": len(measured),
        "decode_tok_s_mean": mean([m.get("decode_tok_s") for m in measured]),
        "wall_tok_s_mean": mean([m.get("wall_tok_s") for m in measured]),
        "prefill_tok_s_mean": mean([m.get("prefill_tok_s") for m in measured]),
        "per_request": [{"slot": m.get("slot"),
                         "prompt_tokens": (m.get("usage") or {}).get("prompt_tokens"),
                         "completion_tokens": (m.get("usage") or {}).get("completion_tokens"),
                         "decode_tok_s": m.get("decode_tok_s"), "wall_tok_s": m.get("wall_tok_s"),
                         "prefill_tok_s": m.get("prefill_tok_s"), "ttft_s": m.get("ttft_s"),
                         "status": m.get("status")} for m in measured],
        "warmup_status": (draft.get("warmup") or {}).get("status"),
        "warmup_decode_tok_s": (draft.get("warmup") or {}).get("decode_tok_s"),
        "telemetry": draft.get("telemetry"),
    }


def compare(runs):
    """One verdict per lever, derived from every run in the window."""
    prefix_runs = [(r, analyze_prefix(r["prefix"], r.get("meta", {})))
                   for r in runs if r.get("prefix")]
    draft_runs = [(r, analyze_draft(r["draft"])) for r in runs if r.get("draft")]

    by_capacity, by_depth = {}, {}
    for run, result in prefix_runs:
        capacity = str((run.get("meta") or {}).get("prefix_cache_capacity",
                                                   result.get("prefix_cache_capacity")))
        by_capacity.setdefault(capacity, []).append((run, result))
    for run, result in draft_runs:
        by_depth.setdefault(str((run.get("meta") or {}).get("draft_depth")), []).append(
            (run, result))

    verdicts = {}
    if by_capacity.get("16") and by_capacity.get("64"):
        base_run, base = by_capacity["16"][0]
        wide_run, wide = by_capacity["64"][0]
        evidence = []
        if base["chain_max_cached"] and wide["chain_max_cached"] and \
                wide["chain_max_cached"] > base["chain_max_cached"]:
            evidence.append(f"deeper cached prefix on cap 64 ({wide['chain_max_cached']} vs "
                            f"{base['chain_max_cached']})")
        if None not in (base["prefix_cache_endpoints"], wide["prefix_cache_endpoints"]) and \
                wide["prefix_cache_endpoints"] > base["prefix_cache_endpoints"]:
            evidence.append(f"more retained records ({wide['prefix_cache_endpoints']} vs "
                            f"{base['prefix_cache_endpoints']})")
        evicted = [p for p in base["probes"] if p["verdict"] == "evicted"]
        retained = [p for p in wide["probes"] if p["verdict"] == "retained"]
        if evicted and retained:
            evidence.append(f"cap-16 probes evicted ({len(evicted)}) while cap-64 retained "
                            f"({len(retained)})")
        ratio_delta = abs((base["chain_mean_cached_ratio"] or 0) -
                          (wide["chain_mean_cached_ratio"] or 0)) * 100
        if evidence:
            verdict = "CONFIRMED: prefix_cache_capacity 16 was the binding constraint"
        elif ratio_delta <= TOLERANCE_PCT:
            verdict = ("NO_EFFECT: cap 64 cached the same depth as cap 16 for the same prompt "
                       "sequence - the plateau is the epoch/capture rule here, not the table size")
        else:
            verdict = "INCONCLUSIVE: the arms differ, but not in a capacity-attributable way"
        verdicts["prefix_cache_capacity"] = {
            "verdict": verdict,
            "evidence": evidence or [f"chain cached ratio {base['chain_mean_cached_ratio']} "
                                     f"(cap 16) vs {wide['chain_mean_cached_ratio']} (cap 64)"],
            "arms": {"cap16": base_run["deck"], "cap64": wide_run["deck"]},
            "falsified_if": "cap 64 plateaus at the same depth on the same prompts (then the "
                            "table size is not what capped the earlier session)",
        }
    else:
        verdicts["prefix_cache_capacity"] = {
            "verdict": "UNTESTED",
            "evidence": [f"need prefix results on a cap-16 and a cap-64 arm; have "
                         f"{sorted(by_capacity) or 'none'}"],
            "falsified_if": "n/a"}

    if by_depth.get("7") and by_depth.get("0"):
        d7 = by_depth["7"][0][1]
        d0 = by_depth["0"][0][1]
        if d7["decode_tok_s_mean"] and d0["decode_tok_s_mean"]:
            delta = (d7["decode_tok_s_mean"] - d0["decode_tok_s_mean"]) / \
                d0["decode_tok_s_mean"] * 100
            label = ("NO_SIGNAL" if abs(delta) <= TOLERANCE_PCT else
                     "DRAFT7_FASTER" if delta > 0 else "DRAFT0_FASTER")
            verdicts["draft_depth"] = {
                "verdict": f"{label}: d7 {d7['decode_tok_s_mean']} vs d0 "
                           f"{d0['decode_tok_s_mean']} decode tok/s ({delta:+.2f}%)",
                "evidence": [
                    f"d7 arm {by_depth['7'][0][0]['deck']}: decode {d7['decode_tok_s_mean']}, "
                    f"wall {d7['wall_tok_s_mean']}, prefill {d7['prefill_tok_s_mean']} over "
                    f"{d7['measured_requests']} measured request(s)",
                    f"d0 arm {by_depth['0'][0][0]['deck']}: decode {d0['decode_tok_s_mean']}, "
                    f"wall {d0['wall_tok_s_mean']}, prefill {d0['prefill_tok_s_mean']} over "
                    f"{d0['measured_requests']} measured request(s)"],
                "caveat": "n=%d/%d measured requests at max_tokens 64, temp 0: a bounded "
                          "screening number, not a decode benchmark" %
                          (d7["measured_requests"], d0["measured_requests"])}
        else:
            verdicts["draft_depth"] = {"verdict": "UNTESTED",
                                       "evidence": ["draft arms present but without decode "
                                                    "numbers"], "caveat": "n/a"}
    else:
        verdicts["draft_depth"] = {
            "verdict": "UNTESTED",
            "evidence": [f"need draft results on a d7 and a d0 arm; have "
                         f"{sorted(by_depth) or 'none'}"], "caveat": "n/a"}
    return verdicts


def _table(rows):
    lines = [f"{'phase':>6} {'#':>3} {'prompt':>7} {'cached':>7} {'ratio':>7} {'ttft_s':>8} "
             f"{'wall_s':>8}  {'expected':>8} {'match':>5}"]
    for row in rows:
        lines.append(f"{row['phase']:>6} {str(row['index']):>3} {str(row['prompt_tokens']):>7} "
                     f"{str(row['cached_tokens']):>7} {str(row['cached_ratio']):>7} "
                     f"{str(row['ttft_s']):>8} {str(row['wall_s']):>8}  "
                     f"{str(row.get('expected_cached', '')):>8} "
                     f"{str(row.get('expectation_match', '')):>5}")
    return "\n".join(lines)


def render(runs, verdicts, run_dir):
    lines = [f"# NemoChonk prefix/draft test - analysis of {run_dir}", ""]
    for run in runs:
        meta = run.get("meta", {}) or {}
        tags = []
        for key, label in (("prefix_cache_capacity", "prefix_cache_capacity"),
                           ("draft_depth", "draft_depth"), ("status", "status"),
                           ("ready_seconds", "ready_seconds")):
            if meta.get(key) is not None:
                tags.append(f"{label}={meta[key]}")
        if meta.get("deck_sha256"):
            tags.append(f"deck_sha={str(meta['deck_sha256'])[:12]}")
        lines.append(f"## deck {run['deck']}" + (f" ({', '.join(tags)})" if tags else ""))
        if run.get("prefix"):
            result = analyze_prefix(run["prefix"], meta)
            lines.append(f"  prefix: {result['request_count']}/{result['planned_requests']} "
                         f"requests ({', '.join(f'{k}={v}' for k, v in result['counts'].items())})"
                         f" model={result['model']}")
            if result["chain_cached_series"]:
                lines.append("  chain cached_tokens: " +
                             " ".join(str(x) for x in result["chain_cached_series"]))
                lines.append(f"  chain: max_cached={result['chain_max_cached']} "
                             f"max_expected_record={result['chain_max_record_expected']} "
                             f"expected_matches={result['chain_expectation_matches']}/{result['counts']['chain']}"
                             f" mean_cached_ratio={result['chain_mean_cached_ratio']} "
                             f"plateau_index={result['plateau_index']} "
                             f"complete={result['extension_complete']}")
            for probe in result["probes"]:
                lines.append(f"  probe {probe['probe_of']}#{probe['index']}: "
                             f"cached={probe['cached_tokens']} "
                             f"expected_if_retained={probe['expected_if_retained']} "
                             f"-> {probe['verdict']}")
            lines.append(f"  telemetry: {json.dumps(result['telemetry']) if result['telemetry'] else 'no sample'}")
            lines.append("  " + _table(result["rows"]).replace("\n", "\n  "))
        if run.get("draft"):
            draft = analyze_draft(run["draft"])
            lines.append(f"  draft: decode={draft['decode_tok_s_mean']} "
                         f"wall={draft['wall_tok_s_mean']} prefill={draft['prefill_tok_s_mean']} "
                         f"over {draft['measured_requests']} measured request(s); warmup "
                         f"status={draft['warmup_status']} decode={draft['warmup_decode_tok_s']}")
            for row in draft["per_request"]:
                lines.append(f"    {row['slot']}: prompt={row['prompt_tokens']} "
                             f"completion={row['completion_tokens']} decode={row['decode_tok_s']} "
                             f"wall={row['wall_tok_s']} prefill={row['prefill_tok_s']} "
                             f"ttft={row['ttft_s']} status={row['status']}")
        if not run.get("prefix") and not run.get("draft"):
            lines.append("  no client results (see meta.json; the launch may have failed)")
        lines.append("")
    lines.append("## Lever verdicts")
    for lever in ("prefix_cache_capacity", "draft_depth"):
        entry = verdicts.get(lever, {})
        lines.append(f"- {lever}: {entry.get('verdict', 'UNTESTED')}")
        for item in entry.get("evidence", []):
            lines.append(f"    {item}")
        for key in ("falsified_if", "caveat"):
            if entry.get(key):
                lines.append(f"    {key}: {entry[key]}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------- selftest

def _prefix_payload(deck, chain, fan, probes, capacity=None, endpoints=None):
    """chain/fan: [(index, prompt_tokens, cached_tokens)]
       probes:    [(probe_of, index, prompt_tokens, cached_tokens)]"""
    def entry(phase, index, prompt_tokens, cached, ttft, wall, extra=None):
        row = {"phase": phase, "index": index,
               "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": 8},
               "cached_tokens": cached, "ttft_s": ttft, "wall_s": wall, "status": 200}
        if extra:
            row.update(extra)
        return row
    requests = [entry("chain", i, p, c, 1.5, 1.9) for i, p, c in chain]
    requests += [entry("fan", i, p, c, 1.6, 2.0) for i, p, c in fan]
    requests += [entry("probe", i, p, c, 0.2, 0.5, {"probe_of": ph})
                 for ph, i, p, c in probes]
    payload = {"deck": deck, "mode": "prefix", "model": f"model-{deck}",
               "planned_requests": len(requests), "requests": requests}
    if capacity is not None:
        payload["telemetry"] = {"prefix_cache": {
            "capacity": capacity,
            "endpoints": len(chain) + len(fan) if endpoints is None else endpoints},
            "session_cache": {"capacity": 5, "endpoints": 0},
            "pool": {"capacity_tokens": 1048576}}
    return payload


def _chain(steps=11, chunk=4096, pad=64):
    """Healthy chain: prompt_k = chunk*k + pad tokens, cached = chunk*(k-1)."""
    return [(k, chunk * k + pad, 0 if k == 1 else chunk * (k - 1)) for k in range(1, steps + 1)]


def _fan(count=12, tokens=4128):
    """Distinct single-chunk prompts: each is a miss the first time it is sent."""
    return [(i, tokens, 0) for i in range(1, count + 1)]


def _draft_payload(deck, decode, wall=58.0, prefill=2100.0):
    measured = [{"slot": f"measured_{i}", "usage": {"prompt_tokens": 2061,
                                                    "completion_tokens": 64},
                 "decode_tok_s": decode, "wall_tok_s": wall, "prefill_tok_s": prefill,
                 "ttft_s": 0.98, "status": 200} for i in (1, 2)]
    return {"deck": deck, "model": f"model-{deck}",
            "warmup": {"slot": "warmup", "status": 200, "decode_tok_s": decode - 1.0},
            "measured": measured, "decode_tok_s_mean": round(decode, 3)}


def _fixture_run(root, deck, meta, prefix=None, draft=None):
    directory = os.path.join(root, f"run-{deck}")
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "meta.json"), "w") as fh:
        json.dump(meta, fh)
    for name, payload in (("prefix.json", prefix), ("draft.json", draft)):
        if payload is not None:
            with open(os.path.join(directory, name), "w") as fh:
                json.dump(payload, fh)
    return directory


def _selftest():
    failures, checks = [], 0

    def check(name, condition, detail=""):
        nonlocal checks
        checks += 1
        print(f"{'ok  ' if condition else 'FAIL'} {name} {'' if condition else detail}")
        if not condition:
            failures.append(name)

    kit_dir = os.path.dirname(os.path.abspath(__file__))
    root = os.environ.get("TMPDIR", os.path.join(kit_dir, "tmp"))
    os.makedirs(root, exist_ok=True)

    def tmp(name):
        path = tempfile.mkdtemp(prefix=name, dir=root)
        return path

    # The cap-16 arm mirrors the recorded 12-19 session: 38 chained prompts whose prompts grow by
    # one 4096-token chunk each, cached climbing to 151,552 = 37 x 4096 and then evicting the
    # early records; the cap-64 arm sees the same prompts but retains every record.
    p64 = _prefix_payload("nemochonk-p64-d7", _chain(38), _fan(12),
                          [("chain", 1, 4160, 4096), ("chain", 2, 8256, 8192),
                           ("fan", 1, 4128, 4096)], capacity=64, endpoints=50)
    p16 = _prefix_payload("nemochonk-p16-d7", _chain(38), _fan(12),
                          [("chain", 1, 4160, 0), ("chain", 2, 8256, 0),
                           ("fan", 1, 4128, 0)], capacity=16, endpoints=16)
    r64, r16 = (analyze_prefix(p64, {"prefix_cache_capacity": 64, "draft_depth": 7}),
                analyze_prefix(p16, {"prefix_cache_capacity": 16, "draft_depth": 7}))
    check("cap-64 chain: max cached 151552, deepest record 155648",
          r64["chain_max_cached"] == 151552 and r64["chain_max_record_expected"] == 155648,
          json.dumps({k: r64[k] for k in ("chain_max_cached", "chain_max_record_expected")}))
    check("cap-64 chain: all 38 rows match their expectation",
          r64["chain_expectation_matches"] == 38, str(r64["chain_expectation_matches"]))
    check("cap-64 chain: no plateau, extension complete",
          r64["plateau_index"] is None and r64["extension_complete"])
    check("cap-64 probes: all retained",
          [p["verdict"] for p in r64["probes"]] == ["retained"] * 3, json.dumps(r64["probes"]))
    check("cap-64 telemetry: capacity 64 / endpoints 50 read back",
          r64["prefix_cache_capacity"] == 64 and r64["prefix_cache_endpoints"] == 50,
          json.dumps(r64["telemetry"]))
    check("cap-16 chain: max cached 151552 (same prompts, so the curve itself is identical)",
          r16["chain_max_cached"] == 151552 and r16["plateau_index"] is None)
    check("cap-16 probes: all evicted", [p["verdict"] for p in r16["probes"]] == ["evicted"] * 3,
          json.dumps(r16["probes"]))
    check("cap-16 telemetry: capacity 16 / endpoints 16 read back",
          r16["prefix_cache_capacity"] == 16 and r16["prefix_cache_endpoints"] == 16,
          json.dumps(r16["telemetry"]))

    stalled = [(i, p, min(c, 16384)) for i, p, c in _chain(8)]
    stalled_result = analyze_prefix(_prefix_payload("stalled", stalled, [], [], capacity=16),
                                    {"prefix_cache_capacity": 16})
    check("stalled chain: plateau at the step where cached stopped growing",
          stalled_result["plateau_index"] == 6 and stalled_result["plateau_cached"] == 16384,
          f"{stalled_result['plateau_index']}/{stalled_result['plateau_cached']}")

    tiny = analyze_prefix(_prefix_payload("tiny", [(1, 4096, 0), (2, 8192, 4096)], [], [],
                                          capacity=16), {"prefix_cache_capacity": 16})
    check("prompt == prefill_capacity is reported as never capturable",
          tiny["rows"][0].get("note", "").startswith("prompt <= prefill_capacity"),
          json.dumps(tiny["rows"][0])[:160])
    check("a sub-chunk prompt is judged against an expected 0, not hidden",
          tiny["rows"][0]["expected_cached"] == 0 and tiny["rows"][0]["expectation_match"])
    empty = analyze_prefix({"deck": "empty", "requests": []}, {})
    check("empty payload analyses without error",
          empty["request_count"] == 0 and empty["counts"] == {"chain": 0, "fan": 0, "probe": 0})

    tree = tmp("analyze-full.")
    try:
        _fixture_run(tree, "nemochonk-p16-d7",
                     {"deck": "nemochonk-p16-d7", "prefix_cache_capacity": 16, "draft_depth": 7,
                      "status": "ok", "ready_seconds": 12, "deck_sha256": "a" * 64},
                     p16, _draft_payload("nemochonk-p16-d7", 66.0))
        _fixture_run(tree, "nemochonk-p64-d7",
                     {"deck": "nemochonk-p64-d7", "prefix_cache_capacity": 64, "draft_depth": 7,
                      "status": "ok", "ready_seconds": 13}, p64)
        _fixture_run(tree, "nemochonk-p16-d0",
                     {"deck": "nemochonk-p16-d0", "prefix_cache_capacity": 16, "draft_depth": 0,
                      "status": "ok", "ready_seconds": 11}, None, _draft_payload("p16-d0", 60.0))
        runs = load_runs(tree)
        check("discovers all three decks",
              [r["deck"] for r in runs] == ["nemochonk-p16-d0", "nemochonk-p16-d7",
                                            "nemochonk-p64-d7"], str([r["deck"] for r in runs]))
        verdicts = compare(runs)
        check("prefix verdict CONFIRMED",
              verdicts["prefix_cache_capacity"]["verdict"].startswith("CONFIRMED"),
              json.dumps(verdicts["prefix_cache_capacity"])[:220])
        check("prefix evidence cites 50 vs 16 retained records and the probe contrast",
              any("50 vs 16" in e for e in verdicts["prefix_cache_capacity"]["evidence"]) and
              any("evicted (3)" in e for e in verdicts["prefix_cache_capacity"]["evidence"]),
              json.dumps(verdicts["prefix_cache_capacity"]["evidence"]))
        check("draft verdict DRAFT7_FASTER +10.00%",
              verdicts["draft_depth"]["verdict"].startswith("DRAFT7_FASTER") and
              "+10.00%" in verdicts["draft_depth"]["verdict"],
              verdicts["draft_depth"]["verdict"])
        text = render(runs, verdicts, tree)
        check("render includes lever section, chain table and draft rows",
              "## Lever verdicts" in text and "chain cached_tokens:" in text and
              "draft: decode=66.0" in text)
        out = os.path.join(tree, "analysis.json")
        rc = main(["--run-dir", tree, "--json", out])
        written = _load(out) if os.path.exists(out) else {}
        check("main --run-dir --json writes a summary with both levers",
              rc == 0 and set(written.get("verdicts", {})) == {"prefix_cache_capacity",
                                                               "draft_depth"}, f"rc={rc}")
    finally:
        shutil.rmtree(tree, ignore_errors=True)

    tree = tmp("analyze-null.")
    try:
        same = _chain(8)
        a = _prefix_payload("nemochonk-p16-d7", same, [], [("chain", 1, 4160, 0)], capacity=16)
        b = _prefix_payload("nemochonk-p64-d7", same, [], [("chain", 1, 4160, 0)], capacity=64)
        _fixture_run(tree, "nemochonk-p16-d7",
                     {"deck": "nemochonk-p16-d7", "prefix_cache_capacity": 16, "draft_depth": 7,
                      "status": "ok"}, a, _draft_payload("a", 64.0))
        _fixture_run(tree, "nemochonk-p64-d7",
                     {"deck": "nemochonk-p64-d7", "prefix_cache_capacity": 64, "draft_depth": 7,
                      "status": "ok"}, b)
        _fixture_run(tree, "nemochonk-p16-d0",
                     {"deck": "nemochonk-p16-d0", "prefix_cache_capacity": 16, "draft_depth": 0,
                      "status": "ok"}, None, _draft_payload("b", 64.0))
        verdicts = compare(load_runs(tree))
        check("equal prefix arms -> NO_EFFECT",
              verdicts["prefix_cache_capacity"]["verdict"].startswith("NO_EFFECT"),
              json.dumps(verdicts["prefix_cache_capacity"])[:200])
        check("equal decode -> NO_SIGNAL",
              verdicts["draft_depth"]["verdict"].startswith("NO_SIGNAL"),
              verdicts["draft_depth"]["verdict"])
    finally:
        shutil.rmtree(tree, ignore_errors=True)

    tree = tmp("analyze-fail.")
    try:
        _fixture_run(tree, "nemochonk-p128-d7",
                     {"deck": "nemochonk-p128-d7", "prefix_cache_capacity": 128,
                      "draft_depth": 7, "status": "not_ready", "ready_seconds": 301})
        runs = load_runs(tree)
        verdicts = compare(runs)
        check("failed launch -> prefix UNTESTED",
              verdicts["prefix_cache_capacity"]["verdict"] == "UNTESTED",
              json.dumps(verdicts["prefix_cache_capacity"])[:160])
        check("render of a resultless deck says so",
              "no client results" in render(runs, verdicts, tree))
    finally:
        shutil.rmtree(tree, ignore_errors=True)

    print(f"analyze selftest: {'PASS' if not failures else 'FAIL'} ({checks} checks, "
          f"{len(failures)} failure(s))")
    return not failures


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-dir", default=None, help="window directory produced by window.sh")
    ap.add_argument("--json", default=None, help="also write the machine-readable summary here")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    if args.selftest:
        return 0 if _selftest() else 1
    if not args.run_dir:
        ap.error("--run-dir is required unless --selftest is given")
    if not os.path.isdir(args.run_dir):
        print(f"error: no such run dir {args.run_dir}", file=sys.stderr)
        return 2
    runs = load_runs(args.run_dir)
    if not runs:
        print(f"error: {args.run_dir} contains no run-<deck> directories", file=sys.stderr)
        return 2
    verdicts = compare(runs)
    print(render(runs, verdicts, args.run_dir), end="")
    if args.json:
        with open(args.json, "w") as fh:
            json.dump({"run_dir": args.run_dir, "verdicts": verdicts,
                       "decks": [{"deck": r["deck"], "meta": r.get("meta", {}),
                                  "prefix": analyze_prefix(r["prefix"], r.get("meta", {}))
                                          if r.get("prefix") else None,
                                  "draft": analyze_draft(r["draft"]) if r.get("draft") else None}
                                 for r in runs]}, fh, indent=1)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
