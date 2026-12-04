#!/usr/bin/env python3
"""prefill_cold.py — cold-prefill add-on for the five-workload window.

five.py's prefill reps reuse one prompt text; the deck's prefix cache
(prefix_cache_capacity 8) then serves later reps from the cache (measured:
the 11.5k prompt cached 8,192 tokens, collapsing TTFT 4.88s -> 1.50s on the
reference server). The reference card's prefill numbers (2,059 / 2,114 tok/s)
are on the cold-prefill scale, so this add-on re-measures both prefill rows
with THREE UNIQUE prompt texts per size (unique seeds -> no prefix reuse),
one request each, and records the median as the cold-prefill figure.

Writes <tag>-prefill-cold.json and adds `prefill29k_cold` /
`prefill115k_cold` to <tag>-summary.json.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import statistics
import time
import urllib.request

SAMPLING = {"temperature": 1.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0}
CPTS_PRIOR = 2.7549


def log(msg):
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


def tokenize(url, model, text, timeout=300):
    body = json.dumps({"model": model, "content": text}).encode()
    req = urllib.request.Request(url + "/tokenize", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return len(json.loads(resp.read().decode("utf-8", "replace"))["tokens"])


def fit(url, model, prompt_for, seed, target, max_tokens, context, floor):
    cap = context - max_tokens
    cpts = CPTS_PRIOR
    chars = int(round(target * cpts))
    best, last = None, None
    for _ in range(9):
        text = prompt_for(chars, seed)
        toks = tokenize(url, model, text)
        if toks <= min(target, cap):
            if best is None or toks > best[1]:
                best = (text, toks, chars, hashlib.sha256(text.encode()).hexdigest())
            if target - toks <= max(4, int(target * 0.0005)):
                break
            chars = min(int(cap * cpts), chars + max(1, int((target - toks) * cpts)))
        else:
            cpts = chars / float(toks)
            chars = max(1, chars - max(1, int((toks - min(target, cap)) * cpts)))
        if chars == last:
            break
        last = chars
    if best is None or best[1] < floor:
        raise SystemExit("cannot fit %d tokens for seed %d (floor %d)" % (target, seed, floor))
    return best


def chat_prefill(url, model, text, session, seed, timeout=1800):
    body = {"model": model, "messages": [{"role": "user", "content": text}],
            "max_tokens": 8, "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": SAMPLING["temperature"], "top_p": SAMPLING["top_p"],
            "top_k": SAMPLING["top_k"], "min_p": SAMPLING["min_p"], "seed": seed}
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": session})
    t0 = time.time()
    first, usage = None, None
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                d = json.loads(payload)
            except ValueError:
                continue
            if d.get("usage"):
                u = d["usage"]
                usage = {"prompt_tokens": u.get("prompt_tokens"),
                         "completion_tokens": u.get("completion_tokens"),
                         "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
            ch = ((d.get("choices") or [{}])[0])
            delta = ch.get("delta") or {}
            if (delta.get("content") or delta.get("reasoning_content")) and first is None:
                first = time.time()
    t1 = time.time()
    ttft = (first or t1) - t0
    pt = (usage or {}).get("prompt_tokens")
    return {"ok": True, "ttft_s": round(ttft, 3), "usage": usage,
            "prefill_tps": round(pt / ttft, 1) if pt and ttft > 0 else None,
            "cached_tokens": (usage or {}).get("cached_tokens")}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8402")
    ap.add_argument("--model", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--driver", default=os.path.expanduser("~/apuprof/driver.py"))
    ap.add_argument("--context", type=int, required=True)
    args = ap.parse_args()

    spec = importlib.util.spec_from_file_location("harness_driver", args.driver)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    prompt_for = mod.prompt_for

    doc = {"model": args.model, "tag": args.tag, "max_tokens": 8,
           "sampling": SAMPLING, "note": "one request per UNIQUE prompt text "
           "(unique seeds) so the prefix cache cannot serve the measurement; "
           "the cold-prefill scale of the reference card", "rows": {}}
    for name, target, seeds in (("prefill29k_cold", 2900, [201, 202, 203]),
                                ("prefill115k_cold", 11500, [211, 212, 213])):
        runs = []
        for seed in seeds:
            text, toks, chars, sha = fit(args.url, args.model, prompt_for, seed, target,
                                         8, args.context, floor=int(target * 0.99))
            log("%s seed %d: %d tokens, %d chars" % (name, seed, toks, chars))
            r = chat_prefill(args.url, args.model, text, "cold-%s-%d" % (name, seed), seed)
            r.update({"seed": seed, "prompt_tokens_measured": toks,
                      "prompt_tokens_reported": (r.get("usage") or {}).get("prompt_tokens"),
                      "chars": chars, "sha256": sha})
            runs.append(r)
            log("   ttft=%s prefill_tps=%s cached=%s" % (r["ttft_s"], r["prefill_tps"],
                                                         r["cached_tokens"]))
            time.sleep(1.0)
        ttfts = [r["ttft_s"] for r in runs if r["ok"]]
        tpss = [r["prefill_tps"] for r in runs if r.get("prefill_tps") is not None]
        doc["rows"][name] = {"target_tokens": target, "runs": runs,
                             "ttft_median_s": round(statistics.median(ttfts), 3) if ttfts else None,
                             "prefill_tps_median": round(statistics.median(tpss), 1) if tpss else None,
                             "all_cold": all((r.get("cached_tokens") or 0) == 0 for r in runs)}
    path = os.path.join(args.outdir, "%s-prefill-cold.json" % args.tag)
    with open(path, "w") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
    sumpath = os.path.join(args.outdir, "%s-summary.json" % args.tag)
    if os.path.exists(sumpath):
        with open(sumpath) as fh:
            summ = json.load(fh)
        for name in ("prefill29k_cold", "prefill115k_cold"):
            row = doc["rows"][name]
            summ["workloads"][name] = {"prefill_tps_median": row["prefill_tps_median"],
                                       "ttft_median_s": row["ttft_median_s"],
                                       "all_cold": row["all_cold"]}
        with open(sumpath, "w") as fh:
            json.dump(summ, fh, indent=1, sort_keys=True)
    log("DONE prefill-cold: 29k %s tok/s, 11.5k %s tok/s"
        % (doc["rows"]["prefill29k_cold"]["prefill_tps_median"],
           doc["rows"]["prefill115k_cold"]["prefill_tps_median"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
