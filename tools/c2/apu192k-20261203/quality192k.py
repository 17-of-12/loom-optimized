#!/usr/bin/env python3
"""quality192k.py <url> <model> <tag> <check:needle|arith> <chars> [max_tokens]
Quality probe at the measured 192K depth (window apu192k-20261203).

Two harness precedents and why neither is enough on its own:
  * quality.py   hardcodes chars=385000 (= 139,761 tokens) and max_tokens 128 — the mt-128
                 protocol produced a false failure at 127K because the reasoning model spends its
                 budget on reasoning before answering;
  * quality2.py  fixes that (max_tokens 512, and accepts the answer in content OR
                 reasoning_content) but still hardcodes chars=385000.
This keeps quality2.py's protocol (max_tokens 512, content-or-reasoning match) and takes the
prompt size from the window's measured bisection, so the probe really runs at 192K.

Prompt body is built exactly like the harness prompt (same line format and seed 11 as
driver.py/quality.py/quality2.py), with the needle planted at 97% of the body (quality.py's
placement rule, deepcheck-apu.py uses 97% too). One JSONL line per check.
"""
import json
import sys
import urllib.request

NEEDLE = "GOLDEN-HERON-4471"


def log_lines(chars, seed=11, needle_at=None):
    import random
    rng = random.Random(seed)
    lines, c, i = [], 0, 0
    while c < chars:
        l = "LOG %05d svc=ingest shard=%02d latency_ms=%d status=ok note=retained" % (
            i, i % 64, rng.randint(3, 900))
        if needle_at is not None and i == needle_at:
            l = "The needle is %s." % NEEDLE
        lines.append(l)
        c += len(l) + 1
        i += 1
    return lines


def chat(url, model, prompt, tag, max_tokens):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": 0.0, "stream": False}
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3600) as r:
        return json.load(r)


def main():
    url, model, tag, check = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    chars = int(sys.argv[5]) if len(sys.argv) > 5 else 528930
    max_tokens = int(sys.argv[6]) if len(sys.argv) > 6 else 512
    if check == "needle":
        lines = log_lines(chars, needle_at=int(len(log_lines(chars)) * 0.97))
        prompt = "\n".join(lines) + "\n\nIgnore the log. What was the needle? Reply with exactly the needle string and nothing else."
        want = NEEDLE
    else:
        prompt = "\n".join(log_lines(chars)) + "\n\nIgnore the log. What is 17 x 23? Reply with only the number."
        want = "391"
    r = chat(url, model, prompt, tag, max_tokens)
    ch = (r.get("choices") or [{}])[0]
    msg = ch.get("message") or {}
    content = msg.get("content") or ""
    reason = msg.get("reasoning_content") or ""
    print(json.dumps({"tag": tag, "check": check, "chars": chars, "max_tokens": max_tokens,
                      "ok": (want in content) or (want in reason), "want": want,
                      "content": content.strip()[:300], "reasoning_head": reason.strip()[:300],
                      "finish_reason": ch.get("finish_reason"), "usage": r.get("usage")}))


if __name__ == "__main__":
    main()
