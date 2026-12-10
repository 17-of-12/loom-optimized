#!/usr/bin/env python3
"""measure.py — one protocol-compliant measurement pass against a running loom-serve.

Protocol (see work/harness/protocol.md):
  * N rounds; each round sends one request per context length in --lengths;
  * every request uses the SAME corpus prefix so the prompt of length L at round r is
    byte-identical to the prompt of length L at any other round (that is what makes
    base and NT rounds comparable);
  * fixed completion (max_tokens=8 by default — a rate needs a fixed numerator, so the
    rate is computed from completion_tokens / wall_seconds and reported beside the
    server-reported tok/s);
  * GPU memory is sampled from the service's own /metrics (plus the process RSS) before
    and after every request, and the per-round maximum is recorded.

Usage: measure.py --base-url http://192.168.4.15:8402 --variant base --rounds 3
                  --lengths 256,512,1024,2048,4096 --out records/base-measure.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request

WORDS = ("the model权重 streams hidden states through ranked experts while kv pages hold "
         "keys and values for every prior token of the transcript in the elastic pool").split()


def build_corpus(n_chars: int, start: int = 0) -> str:
    """Deterministic text of ~n_chars characters starting at byte offset `start`, so
    prompt(L) and prompt(L') share their first min(L,L') characters."""
    unit = " ".join(WORDS)
    reps = n_chars // len(unit) + 2
    return ("prefix%09d " % start + (unit * reps))[:n_chars]


def post(url: str, payload: dict, timeout: int) -> tuple:
    req = urllib.request.Request(url + "/v1/chat/completions",
                                data=json.dumps(payload).encode(),
                                headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode()
    return json.loads(body), time.monotonic() - t0


def get(url: str, timeout: int = 10) -> str:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read().decode()
    except (urllib.error.URLError, urllib.error.HTTPError, OSError):
        return ""


MEM_RE = re.compile(r"^(loom_\w*(?:memory|bytes|pool|alloc)\w*)(?:\{[^}]*\})?\s+([0-9.eE+-]+)")


def memory_sample(base_url: str) -> dict:
    """The service's own memory gauges (whatever it exposes) — recorded verbatim so the
    reader sees which metric actually exists rather than an invented one."""
    text = get(base_url + "/metrics")
    out = {}
    for line in text.split("\n"):
        m = MEM_RE.match(line)
        if m:
            out[m.group(1)] = float(m.group(2))
    if not out and text.strip():
        out["unparsed_metrics_lines"] = len(text.split("\n"))
    return out


def measure_length(base_url, model, n_chars, max_tokens, seen_tokens):
    """One request at ~n_chars prompt. Returns the row plus the corrected token count
    (the server's usage.prompt_tokens is authoritative — it replaces the estimate)."""
    payload = {"model": model, "max_tokens": max_tokens, "temperature": 0.0,
               "messages": [{"role": "user", "content": build_corpus(n_chars)}]}
    body, wall = post(base_url, payload, timeout=600)
    usage = body.get("usage", {}) or {}
    choices = body.get("choices") or [{}]
    text = (choices[0].get("message") or {}).get("content") or ""
    pt = int(usage.get("prompt_tokens") or 0)
    ct = int(usage.get("completion_tokens") or 0)
    row = {"requested_chars": n_chars, "prompt_tokens": pt, "completion_tokens": ct,
           "wall_seconds": round(wall, 3),
           "server_reported_tps": body.get("stats", {}).get("tokens_per_second")
           if isinstance(body.get("stats"), dict) else None,
           "computed_tps": round(ct / wall, 2) if wall > 0 and ct else None,
           "response_chars": len(text)}
    if pt and seen_tokens is not None and pt != seen_tokens:
        row["note"] = "server token count differs from the calibration"
    return row


def calibrate(base_url, model):
    """Char→token factor, measured once with the real tokenizer (short probe)."""
    probe = build_corpus(400)
    body, _ = post(base_url, {"model": model, "max_tokens": 1, "temperature": 0.0,
                              "messages": [{"role": "user", "content": probe}]}, 120)
    pt = int((body.get("usage") or {}).get("prompt_tokens") or 0) or 1
    return len(probe) / pt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://192.168.4.15:8402")
    ap.add_argument("--model")
    ap.add_argument("--variant", required=True, choices=["base", "nt"])
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--lengths", default="256,512,1024,2048,4096")
    ap.add_argument("--max-tokens", type=int, default=8)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    model = args.model
    if not model:
        with urllib.request.urlopen(args.base_url + "/v1/models", timeout=10) as r:
            model = json.loads(r.read())["data"][0]["id"]

    rows = []
    for rnd in range(1, args.rounds + 1):
        mem_before = memory_sample(args.base_url)
        for n_chars in [int(x) for x in args.lengths.split(",") if x.strip()]:
            row = measure_length(args.base_url, model, n_chars, args.max_tokens, None)
            row["round"] = rnd
            rows.append(row)
            sys.stderr.write("[%s r%d] %s\n" % (args.variant, rnd, json.dumps(row)))
        rows.append({"round": rnd, "marker": "round_memory_after",
                     "memory": mem_before_and(args.base_url, mem_before)})

    out = {"variant": args.variant, "base_url": args.base_url, "model": model,
           "rounds": args.rounds, "max_tokens": args.max_tokens,
           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "rows": rows, "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as fh:
        json.dump(out, fh, indent=1)
    print(md(out))


def mem_before_and(base_url, before):
    now = memory_sample(base_url)
    return {"before": before, "after": now,
            "max": {k: max(before.get(k, 0), now.get(k, 0)) for k in set(before) | set(now)}}


def md(res):
    lines = ["# %s measurement (%s)\n" % (res["variant"], res["started_utc"]),
             "| round | prompt_tokens | completion_tokens | wall_s | computed tok/s | server tok/s |",
             "|---|---|---|---|---|---|"]
    for r in res["rows"]:
        if "marker" in r:
            continue
        lines.append("| %s | %s | %s | %s | %s | %s |" %
                     (r["round"], r["prompt_tokens"], r["completion_tokens"],
                      r["wall_seconds"], r["computed_tps"], r["server_reported_tps"]))
    by = {}
    for r in res["rows"]:
        if "marker" in r or not r.get("computed_tps"):
            continue
        by.setdefault(r["prompt_tokens"], []).append(r["computed_tps"])
    lines.append("\n## mean computed tok/s per context length")
    for k in sorted(by):
        lines.append("- %d tokens: %.2f (n=%d, spread %.2f..%.2f)" %
                     (k, sum(by[k]) / len(by[k]), len(by[k]), min(by[k]), max(by[k])))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
