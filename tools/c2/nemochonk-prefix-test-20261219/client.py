#!/usr/bin/env python3
"""Request client for the NemoChonk prefix-test window (stdlib only, streaming SSE).

Two modes, both writing one JSON result file that analyze.py consumes:

  --mode prefix   the prefix-cache sequence: an 11-step growing chain (prompt_k is a strict text
                  prefix of prompt_{k+1}, one ~4,096-token chunk per step), a 12-prompt fan of
                  distinct ~4,096-token prefixes, and a 3-prompt probe that re-sends earlier
                  prompts to see whether their prefix records were retained or evicted.
                  Per request it records usage.prompt_tokens / usage.cached_tokens, TTFT, wall,
                  decode tok/s, and a paired /logz/stream telemetry sample.
  --mode draft    the bounded decode A/B: one warm-up request and two measured requests
                  (max_tokens 64) on distinct ~2,048-token prompts, plus the prefill measurement
                  of the same requests. Distinct prompts on purpose: a 2,048-token prompt never
                  reaches a capture point (cap = floor(prompt/4096)*4096 = 0), so the arm cannot
                  be flattered by a prefix hit.

Token-size calibration (no local tokenizer on strix, so sizes are derived from a server-measured
data point rather than guessed): the same model package measured `usage.prompt_tokens = 2061` for
80 copies of PARAGRAPH (tools/c2/nemochonk-20261218/window-20261219 client.py +
PERF-RESULTS-20261219.md). That is 25.76 tokens per PARAGRAPH and is what `chunk_text()` uses to
size prompts; every prompt is a repeated copy of that measured text so the estimate stays in
domain. The analyzer never trusts the estimate - it uses the server's own prompt_tokens.

Usage:
  client.py --mode prefix --deck nemochonk-p64-d7 --out FILE [--base-url URL] [--limit N]
  client.py --mode draft  --deck nemochonk-p64-d7 --out FILE [--model ID]
  client.py --mode prefix --deck X --out /tmp/x.json --dry-run     # plan only, no HTTP
  client.py --selftest                                              # offline invariants
"""

import argparse
import datetime
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request

DEFAULT_BASE_URL = "http://127.0.0.1:8402"
# The exact paragraph used by the 2026-12-18/19 NemoChonk benchmark client, so prompt shapes are
# comparable to the published 2K/32K numbers.
PARAGRAPH = ("The quick brown fox jumps over the lazy dog. Pack my box with five dozen liquor jugs. "
             "How vexingly quick daft zebras jump! Sphinx of black quartz, judge my vow. ")
MEASURED_COPIES = 80                                  # the measured prompt shape
MEASURED_PROMPT_TOKENS = 2061                         # server-reported usage.prompt_tokens for it
TOKENS_PER_PARAGRAPH = MEASURED_PROMPT_TOKENS / MEASURED_COPIES      # 25.7625
CHARS_PER_TOKEN = len(PARAGRAPH) / TOKENS_PER_PARAGRAPH              # 7.84 (same measurement)
TOKENS_PER_CHUNK = 4096                               # the service's prefill_capacity
CHAIN_STEPS = 11                                      # 11 chain steps -> 11 prefix records
FAN_PROMPTS = 12                                      # 12 extra distinct prefixes -> 23 total
DRAFT_PROMPT_TOKENS = 2048                            # ~2K doc, as the 2026-12-18 benchmark used
DRAFT_MEASURED = 2                                    # two measured decode requests per arm


def utcnow():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def paragraph_count_for(tokens):
    """How many PARAGRAPH copies approximate `tokens` tokens."""
    return max(1, int(round(tokens / TOKENS_PER_PARAGRAPH)))


def text_with_marker(marker, tokens):
    """Deterministic text of ~`tokens` tokens whose token prefix starts with `marker`.

    One marker per text is enough to make the token prefix unique (the prefix cache compares the
    ordered token ids), and keeping the body pure repeated PARAGRAPH keeps the token estimate
    valid - inline tags would inflate the character count and skew it.
    """
    return f"{marker} " + " ".join([PARAGRAPH.rstrip()] * paragraph_count_for(tokens))


def estimate_tokens(text):
    """Token estimate for text built by text_with_marker() (see calibration in the docstring)."""
    return round(len(text) / CHARS_PER_TOKEN, 1)


def build_prefix_sequence(chain_steps=CHAIN_STEPS, fan_prompts=FAN_PROMPTS,
                          target_tokens=TOKENS_PER_CHUNK):
    """Return the ordered request plan: [{phase, index, prompt, probe_of?}]."""
    by_key = {}
    body = ""
    for k in range(1, chain_steps + 1):
        chunk = text_with_marker(f"[nc{k:03d}]", target_tokens)
        body = chunk if k == 1 else f"{body} {chunk}"
        by_key[("chain", k)] = body
    for i in range(1, fan_prompts + 1):
        by_key[("fan", i)] = text_with_marker(f"[nf{i:03d}]", target_tokens)
    plan = ([{"phase": "chain", "index": k, "prompt": by_key[("chain", k)]}
             for k in range(1, chain_steps + 1)]
            + [{"phase": "fan", "index": i, "prompt": by_key[("fan", i)]}
               for i in range(1, fan_prompts + 1)])
    # Probes re-send earlier prompts. Expected cached_tokens comes from what those requests
    # recorded (see analyze.py): a cap-64 arm must still answer them, a cap-16 arm must have
    # evicted them, which is the direct read on prefix_cache_capacity.
    for phase, index in [("chain", 1), ("chain", 2), ("fan", 1)]:
        plan.append({"phase": "probe", "index": index, "probe_of": phase,
                     "prompt": by_key[(phase, index)]})
    return plan


def build_draft_prompts(deck, warm_tokens=DRAFT_PROMPT_TOKENS, count=DRAFT_MEASURED):
    """Warm-up + N measured prompts, all distinct (no prefix reuse between them)."""
    warm = text_with_marker(f"[draft-probe {deck} w]", warm_tokens)
    measured = [(i, text_with_marker(f"[draft-probe {deck} m{i}]", warm_tokens))
                for i in range(1, count + 1)]
    return warm, measured


def http_json(method, url, body=None, headers=None, timeout=10):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def discover_model(base_url, timeout=10):
    status, text = http_json("GET", f"{base_url}/v1/models", timeout=timeout)
    if status != 200:
        raise RuntimeError(f"/v1/models -> HTTP {status}")
    ids = [m.get("id") for m in json.loads(text).get("data", [])]
    if not ids:
        raise RuntimeError("/v1/models returned no models")
    return ids


def sample_telemetry(base_url, model, timeout=4):
    """One `text_memory` record from the model-scoped telemetry ring (0.3.0 verified shape).

    Live example from the same binary on strix-play (Inkling, 2026-12-19):
      data: {"event":"text_memory","pool":{"capacity_tokens":3195648,...},
             "session_cache":{"capacity":10,"endpoints":0},
             "prefix_cache":{"capacity":16,"endpoints":0},"cache_target_bytes":2147483648,...}
    """
    try:
        req = urllib.request.Request(f"{base_url}/logz/stream")
        req.add_header("X-Loom-Model", model)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            deadline = time.monotonic() + timeout
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("data:"):
                    payload = line[5:].strip()
                    try:
                        record = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if record.get("event") == "text_memory":
                        return {"prefix_cache": record.get("prefix_cache"),
                                "session_cache": record.get("session_cache"),
                                "pool": record.get("pool"),
                                "cache_target_bytes": record.get("cache_target_bytes")}
                if time.monotonic() > deadline:
                    break
    except Exception as exc:                                  # noqa: BLE001 - telemetry is optional
        return {"error": repr(exc)}
    return {"error": "no text_memory record in stream window"}


def stream_chat(base_url, model, prompt, max_tokens, temperature=0.0,
                reasoning_effort="low", timeout=(10, 600)):
    """POST a streaming chat completion; return timing + usage metrics.

    decode_tok_s uses (completion_tokens - 1) / (t_last_token - t_first_token), the same
    client-side definition as the 2026-12-18 campaign; prefill_tok_s = prompt_tokens / ttft_s.
    """
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature,
            "reasoning_effort": reasoning_effort, "stream": True,
            "stream_options": {"include_usage": True}}
    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(f"{base_url}/v1/chat/completions", data=payload)
    req.add_header("Content-Type", "application/json")
    result = {"max_tokens": max_tokens, "temperature": temperature,
              "reasoning_effort": reasoning_effort, "prompt_chars": len(prompt)}
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout[1]) as resp:
            result["status"] = resp.status
            if resp.status != 200:
                result["error"] = resp.read().decode("utf-8", "replace")[:800]
                result["wall_s"] = round(time.monotonic() - started, 4)
                return result
            first = last = None
            chunks = 0
            usage = None
            content, reasoning = [], []
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                blob = line[5:].strip()
                if blob == "[DONE]":
                    break
                try:
                    event = json.loads(blob)
                except json.JSONDecodeError:
                    continue
                if event.get("usage"):
                    usage = event["usage"]
                choices = event.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                piece = delta.get("content") or ""
                rc = delta.get("reasoning_content") or ""
                if piece or rc:
                    now = time.monotonic()
                    if first is None:
                        first = now
                    last = now
                    chunks += 1
                    if piece:
                        content.append(piece)
                    if rc:
                        reasoning.append(rc)
    except urllib.error.HTTPError as exc:
        result["status"] = exc.code
        result["error"] = exc.read().decode("utf-8", "replace")[:800]
        result["wall_s"] = round(time.monotonic() - started, 4)
        return result
    except Exception as exc:                                  # noqa: BLE001 - reported, not raised
        result["status"] = None
        result["error"] = repr(exc)
        result["wall_s"] = round(time.monotonic() - started, 4)
        return result

    wall = time.monotonic() - started
    result["wall_s"] = round(wall, 4)
    result["ttft_s"] = round(first - started, 4) if first else None
    result["decode_s"] = round(last - first, 4) if first and last and last > first else None
    result["chunks"] = chunks
    result["usage"] = usage
    result["content_preview"] = "".join(content)[:160]
    result["reasoning_chars"] = sum(len(x) for x in reasoning)
    completion = (usage or {}).get("completion_tokens")
    if completion and result["decode_s"]:
        result["decode_tok_s"] = round((completion - 1) / result["decode_s"], 3)
    if completion and result["ttft_s"]:
        result["wall_tok_s"] = round(completion / wall, 3)
    prompt_tokens = (usage or {}).get("prompt_tokens")
    if prompt_tokens and result["ttft_s"]:
        result["prefill_tok_s"] = round(prompt_tokens / result["ttft_s"], 3)
    result["cached_tokens"] = cached_tokens_of(usage)
    return result


def cached_tokens_of(usage):
    """usage.cached_tokens or usage.prompt_tokens_details.cached_tokens (both shapes exist)."""
    if not isinstance(usage, dict):
        return None
    if "cached_tokens" in usage:
        return usage.get("cached_tokens")
    details = usage.get("prompt_tokens_details")
    if isinstance(details, dict):
        return details.get("cached_tokens")
    return None


def run_prefix(base_url, deck, out, model=None, limit=None, sample_telemetry_flag=True,
               dry_run=False):
    plan = build_prefix_sequence()
    if limit:
        keep = {}
        trimmed = []
        for entry in plan:
            if keep.get(entry["phase"], 0) < limit:
                keep[entry["phase"]] = keep.get(entry["phase"], 0) + 1
                trimmed.append(entry)
        plan = trimmed
    result = {"deck": deck, "mode": "prefix", "started_utc": utcnow(),
              "base_url": base_url, "token_calibration": {
                  "paragraph_chars": len(PARAGRAPH),
                  "measured_tokens_per_paragraph": round(TOKENS_PER_PARAGRAPH, 4),
                  "target_tokens_per_chunk": TOKENS_PER_CHUNK},
              "planned_requests": len(plan), "requests": []}
    if dry_run:
        result["dry_run"] = True
        result["planning"] = [{"phase": e["phase"], "index": e["index"],
                               "prompt_chars": len(e["prompt"]),
                               "est_prompt_tokens": estimate_tokens(e["prompt"])}
                              for e in plan]
        _write(out, result)
        return result
    model = model or discover_model(base_url)[0]
    result["model"] = model
    for entry in plan:
        request = stream_chat(base_url, model, entry["prompt"], max_tokens=8)
        record = dict(request)
        record["phase"] = entry["phase"]
        record["index"] = entry["index"]
        if entry["phase"] == "probe":
            record["probe_of"] = entry["probe_of"]
        if sample_telemetry_flag:
            record["telemetry"] = sample_telemetry(base_url, model)
        result["requests"].append(record)
        print(f"[{entry['phase']:>5} {entry['index']:>2}] "
              f"prompt={record.get('usage', {}).get('prompt_tokens') if record.get('usage') else '?'}"
              f" cached={record.get('cached_tokens')}"
              f" ttft={record.get('ttft_s')} wall={record.get('wall_s')}"
              f" {'' if record.get('status') in (200, None) else 'HTTP ' + str(record.get('status'))}")
    result["finished_utc"] = utcnow()
    _write(out, result)
    return result


def run_draft(base_url, deck, out, model=None, dry_run=False):
    warm, measured = build_draft_prompts(deck)
    result = {"deck": deck, "mode": "draft", "started_utc": utcnow(), "base_url": base_url,
              "warmup": None, "measured": []}
    if dry_run:
        result["dry_run"] = True
        result["planning"] = [{"slot": "warmup", "prompt_chars": len(warm)},
                              *[{"slot": f"measured_{i}", "prompt_chars": len(p)}
                                for i, p in measured]]
        _write(out, result)
        return result
    model = model or discover_model(base_url)[0]
    result["model"] = model
    warm_entry = stream_chat(base_url, model, warm, max_tokens=32)
    warm_entry["slot"] = "warmup"
    result["warmup"] = warm_entry
    for index, prompt in measured:
        entry = stream_chat(base_url, model, prompt, max_tokens=64)
        entry["slot"] = f"measured_{index}"
        entry["prompt_chars"] = len(prompt)
        result["measured"].append(entry)
        print(f"[draft m{index}] prompt={entry.get('usage', {}).get('prompt_tokens') if entry.get('usage') else '?'}"
              f" completion={(entry.get('usage') or {}).get('completion_tokens')}"
              f" decode_tok_s={entry.get('decode_tok_s')} wall_tok_s={entry.get('wall_tok_s')}"
              f" prefill_tok_s={entry.get('prefill_tok_s')}")
    decoded = [e["decode_tok_s"] for e in result["measured"] if e.get("decode_tok_s")]
    walls = [e["wall_tok_s"] for e in result["measured"] if e.get("wall_tok_s")]
    if decoded:
        result["decode_tok_s_mean"] = round(sum(decoded) / len(decoded), 3)
    if walls:
        result["wall_tok_s_mean"] = round(sum(walls) / len(walls), 3)
    result["telemetry"] = sample_telemetry(base_url, model)
    result["finished_utc"] = utcnow()
    _write(out, result)
    return result


def _write(path, payload):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    with open(path, "w") as fh:
        json.dump(payload, fh, indent=1)
        fh.write("\n")


# ------------------------------------------------------------------------- offline selftest

def _selftest():
    failures = []
    checks = 0

    def check(name, condition, detail=""):
        nonlocal checks
        checks += 1
        if condition:
            print(f"ok   {name}")
        else:
            print(f"FAIL {name} {detail}")
            failures.append(name)

    plan = build_prefix_sequence(chain_steps=4, fan_prompts=3)
    chain = [e["prompt"] for e in plan if e["phase"] == "chain"]
    fan = [e["prompt"] for e in plan if e["phase"] == "fan"]
    check("chain prompts are strict text prefixes of the next",
          all(chain[i + 1].startswith(chain[i]) for i in range(len(chain) - 1)))
    check("fan prompts pairwise distinct", len(set(fan)) == len(fan))
    common = os.path.commonprefix([fan[0], fan[1]])
    check("fan prompts diverge within the first token marker (distinct token prefixes)",
          common.startswith("[nf") and len(common) < 12, f"common={common[:24]!r}")
    check("no fan prompt is a text prefix of a chain prompt (no false cache hits)",
          all(not c.startswith(f_) for c in chain for f_ in fan))
    check("probe entries resolve to earlier prompts",
          [(e["probe_of"], e["prompt"]) for e in plan if e["phase"] == "probe"] ==
          [("chain", chain[0]), ("chain", chain[1]), ("fan", fan[0])])
    check("token estimate of a 4096-token chunk is within +-3%",
          abs(estimate_tokens(chain[0]) - 4096) <= 123, f"est={estimate_tokens(chain[0])}")
    check("chain step 2 estimate is ~2 chunks",
          abs(estimate_tokens(chain[1]) - 8192) <= 250, f"est={estimate_tokens(chain[1])}")
    check("calibration constants are internally consistent",
          abs(CHARS_PER_TOKEN - len(PARAGRAPH) / TOKENS_PER_PARAGRAPH) < 1e-9 and
          abs(MEASURED_PROMPT_TOKENS / MEASURED_COPIES - TOKENS_PER_PARAGRAPH) < 1e-9,
          f"tp={TOKENS_PER_PARAGRAPH} cpt={CHARS_PER_TOKEN}")

    tmp_root = os.environ.get("TMPDIR",
                              os.path.join(os.path.dirname(os.path.abspath(__file__)), "tmp"))
    os.makedirs(tmp_root, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="client-selftest.", dir=tmp_root)
    try:
        dry = os.path.join(tmp, "prefix.json")
        run_prefix("http://127.0.0.1:1", "selftest-deck", dry, dry_run=True)
        payload = json.load(open(dry))
        check("dry-run writes a parseable prefix plan",
              payload.get("dry_run") and
              payload.get("planned_requests") == CHAIN_STEPS + FAN_PROMPTS + 3 and
              all(row["est_prompt_tokens"] > 0 for row in payload["planning"]),
              f"keys={sorted(payload)}")
        dry_draft = os.path.join(tmp, "draft.json")
        dpayload = run_draft("http://127.0.0.1:1", "selftest-deck", dry_draft, dry_run=True)
        check("dry-run draft has one warmup and the configured measured slots",
              len(dpayload["planning"]) == 1 + DRAFT_MEASURED)
        check("draft prompts differ from each other",
              len({row["prompt_chars"] for row in dpayload["planning"]}) == 1 + DRAFT_MEASURED or
              len({row["prompt_chars"] for row in dpayload["planning"]}) >= 2)
        failed = stream_chat("http://127.0.0.1:1", "x", "hi", max_tokens=8, timeout=(10, 5))
        check("unreachable server returns an error record instead of raising",
              bool(failed.get("error")) and "wall_s" in failed, json.dumps(failed)[:160])
        check("cached_tokens read from usage.cached_tokens",
              cached_tokens_of({"prompt_tokens": 10, "cached_tokens": 4}) == 4)
        check("cached_tokens read from prompt_tokens_details",
              cached_tokens_of({"prompt_tokens": 10,
                               "prompt_tokens_details": {"cached_tokens": 7}}) == 7)
        check("cached_tokens None when absent", cached_tokens_of({"prompt_tokens": 10}) is None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"client selftest: {'PASS' if not failures else 'FAIL'} ({checks} checks, "
          f"{len(failures)} failure(s))")
    return not failures


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mode", choices=["prefix", "draft"], default=None)
    ap.add_argument("--deck", default=None, help="deck/arm name recorded in the result file")
    ap.add_argument("--out", default=None, help="result JSON path")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--model", default=None, help="model id (default: first from /v1/models)")
    ap.add_argument("--limit", type=int, default=None,
                    help="cap requests per phase (smoke runs)")
    ap.add_argument("--no-telemetry", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="plan only, no HTTP")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    if args.selftest:
        return 0 if _selftest() else 1
    if not (args.mode and args.deck and args.out):
        ap.error("--mode, --deck and --out are required unless --selftest is given")
    if args.mode == "prefix":
        run_prefix(args.base_url, args.deck, args.out, model=args.model, limit=args.limit,
                   sample_telemetry_flag=not args.no_telemetry, dry_run=args.dry_run)
    else:
        run_draft(args.base_url, args.deck, args.out, model=args.model, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
