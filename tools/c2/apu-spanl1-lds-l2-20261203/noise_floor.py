#!/usr/bin/env python3
"""noise_floor.py — DIAGNOSTIC (not a re-grade of the L2 run).

The L2 run's A-vs-A controls showed same-program, same-prompt outputs diverging at 32k/180k
(2k was bit-identical). This script measures the within-arm greedy noise floor directly on
the CURRENT arm (production = arm A after the window's restore):

  32k: 3 fresh replicates of the exact m32k-s41 prompt bytes
  180k: 2 fresh replicates of the exact m180k-s51 prompt bytes

greedy (temperature 0, max_tokens 256), one at a time, distinct sessions; the per-request
usage.cached is recorded so a prefix-cache hit cannot masquerade as "fresh". Pairs are
compared for first divergence (channel + char index). data/noise-floor.json

Nothing here touches the L2 verdict: the verdict stands on the pre-registered run. This only
characterizes the instrument's noise floor for the report and the filed investigation.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
URL = "http://127.0.0.1:8402"
PROMPTS = os.path.join(DATA, "prompts-A.json")
MODEL = "inkling-apu-pool64"  # production arm A after the window's restore
MAX_TOKENS = 256
REPLICAS = {"m32k-s41": 3, "m180k-s51": 2}


def now_utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def chat_text(model, prompt, max_tokens, sess):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": 0.0, "stream": True,
            "stream_options": {"include_usage": True}}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": sess})
    t0 = time.time()
    first, n, usage, finish = None, 0, None, None
    content, reasoning = [], []
    try:
        for raw in urllib.request.urlopen(req, timeout=1800):
            s = raw.decode("utf-8", "replace").strip()
            if not s.startswith("data:"):
                continue
            pl = s[5:].strip()
            if pl == "[DONE]":
                break
            try:
                d = json.loads(pl)
            except Exception:  # noqa: BLE001
                continue
            ch = (d.get("choices") or [{}])[0]
            dl = ch.get("delta") or {}
            c, r = dl.get("content"), dl.get("reasoning_content")
            if c:
                content.append(c)
            if r:
                reasoning.append(r)
            if c or r:
                if first is None:
                    first = time.time()
                n += 1
            finish = ch.get("finish_reason") or finish
            if d.get("usage"):
                u = d["usage"]
                usage = {"prompt": u.get("prompt_tokens"),
                         "completion": u.get("completion_tokens"),
                         "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
        t1 = time.time()
        return {"ok": True, "ttft": round((first or t1) - t0, 3), "gen_s": round(t1 - (first or t1), 3),
                "chunks": n, "finish": finish, "usage": usage,
                "content": "".join(content), "reasoning": "".join(reasoning)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:300]),
                "content": "".join(content), "reasoning": "".join(reasoning)}


def first_div(a, b):
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return None if (i >= n and len(a) == len(b)) else i


def main():
    specs = {s["key"]: s for s in json.load(open(PROMPTS))["specs"]
             if "text" in s}
    doc = {"kind": "diagnostic-noise-floor", "utc": now_utc(), "model": MODEL,
           "temperature": 0.0, "max_tokens": MAX_TOKENS, "replicates": {}}
    for key, reps in REPLICAS.items():
        text = specs[key]["text"]
        import hashlib
        sha = hashlib.sha256(text.encode()).hexdigest()
        assert sha == specs[key]["text_sha256"], "prompt text drifted in prompts-A.json"
        rows = []
        for i in range(reps):
            sess = "noise-%s-r%d" % (key, i)
            print("[%s] %s replicate %d/%d" % (now_utc(), key, i + 1, reps), flush=True)
            r = chat_text(MODEL, text, MAX_TOKENS, sess)
            r["sha256"] = hashlib.sha256(
                (r["content"] + "\n===REASONING===\n" + r["reasoning"]).encode()).hexdigest()
            rows.append(r)
            print("  ok=%s cached=%s outsha=%s" % (r["ok"],
                  (r.get("usage") or {}).get("cached"), (r.get("sha256") or "-")[:16]),
                  flush=True)
        pairs = []
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                d = {ch: first_div(rows[i][ch], rows[j][ch]) for ch in ("content", "reasoning")}
                d = {ch: v for ch, v in d.items() if v is not None}
                pairs.append({"i": i, "j": j, "identical": not d, "divergence": d,
                              "sha_i": rows[i].get("sha256"), "sha_j": rows[j].get("sha256"),
                              "cached_i": (rows[i].get("usage") or {}).get("cached"),
                              "cached_j": (rows[j].get("usage") or {}).get("cached")})
        doc["replicates"][key] = {
            "text_sha256": sha,
            "requests": [{k: r.get(k) for k in ("ok", "ttft", "gen_s", "chunks", "finish",
                                                "usage", "sha256", "error")} for r in rows],
            "pairwise": pairs}
    doc["summary"] = {
        "all_pairs_identical": all(p["identical"] for g in doc["replicates"].values()
                                   for p in g["pairwise"]),
        "per_depth": {k: {p["i"]: p for p in g["pairwise"]} for k, g in doc["replicates"].items()}}
    with open(os.path.join(DATA, "noise-floor.json"), "w") as fh:
        json.dump(doc, fh, indent=1)
    for key, g in doc["replicates"].items():
        for p in g["pairwise"]:
            if p["identical"]:
                print("PAIR %s (%d,%d): IDENTICAL (cached %s/%s)" %
                      (key, p["i"], p["j"], p["cached_i"], p["cached_j"]))
            else:
                print("PAIR %s (%d,%d): DIVERGES %s (cached %s/%s)" %
                      (key, p["i"], p["j"], p["divergence"], p["cached_i"], p["cached_j"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
