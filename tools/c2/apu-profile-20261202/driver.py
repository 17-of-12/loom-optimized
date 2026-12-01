#!/usr/bin/env python3
"""Decode-measurement driver for the APU profiling arms (balthasar).

Modes:
  --mode ping : N small requests (cold-start burn-in)
  --mode run  : --new N fresh-prompt requests + --cached N repeat same prompt/session (prefix-cached)
Prints one JSON line per request with usage tokens.
"""
import argparse, json, random, time, urllib.request

PING = "Count from 1 to 20 in words, one per line."

def prompt_for(chars, seed=11):
    rng = random.Random(seed)
    lines, c, i = [], 0, 0
    while c < chars:
        l = "LOG %05d svc=ingest shard=%02d latency_ms=%d status=ok note=retained" % (i, i % 64, rng.randint(3, 900))
        lines.append(l); c += len(l) + 1; i += 1
    return "\n".join(lines) + "\n\nIgnore the log. Count from 1 to 400 in words, one per line, nothing else."

def stream(url, model, prompt, max_tokens, sess):
    b = {"model": model, "messages": [{"role": "user", "content": prompt}],
         "max_tokens": max_tokens, "temperature": 0.0, "stream": True}
    r = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(b).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream", "X-Loom-Session": sess})
    t0 = time.time(); first = None; n = 0; usage = None
    for raw in urllib.request.urlopen(r, timeout=2400):
        s = raw.decode("utf-8", "replace").strip()
        if not s.startswith("data:"): continue
        pl = s[5:].strip()
        if pl == "[DONE]": break
        try: d = json.loads(pl)
        except Exception: continue
        dl = (d.get("choices") or [{}])[0].get("delta") or {}
        if dl.get("reasoning_content") or dl.get("content"):
            if first is None: first = time.time()
            n += 1
        u = d.get("usage")
        if u:
            usage = {"prompt": u.get("prompt_tokens"), "completion": u.get("completion_tokens"),
                     "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
    t1 = time.time()
    return dict(ttft=round((first or t1) - t0, 3), gen_s=round(t1 - (first or t1), 3),
                chunks=n, tok_s=round(n / max(t1 - (first or t1), 1e-9), 3), usage=usage)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8403")
    ap.add_argument("--model", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--mode", choices=["ping", "run"], default="run")
    ap.add_argument("--chars", type=int, default=30000)
    ap.add_argument("--new", type=int, default=1)
    ap.add_argument("--cached", type=int, default=1)
    ap.add_argument("--pings", type=int, default=2)
    ap.add_argument("--max-tokens", type=int, default=256)
    a = ap.parse_args()
    prompt = prompt_for(a.chars)
    seq = []
    if a.mode == "ping":
        seq = [("ping", PING, 48, f"ap{a.tag}-ping{i}") for i in range(a.pings)]
    else:
        seq = [("ping", PING, 48, f"ap{a.tag}-ping{i}") for i in range(2)]
        for i in range(a.new):
            seq.append(("new", prompt, a.max_tokens, f"ap{a.tag}-new{i}"))
        for i in range(a.cached):
            seq.append(("cached", prompt, a.max_tokens, f"ap{a.tag}-new0"))  # same session => prefix hit
    for k, (kind, p, mt, sess) in enumerate(seq):
        out = stream(a.url, a.model, p, mt, sess)
        out.update(tag=a.tag, req=k, kind=kind)
        print(json.dumps(out), flush=True)

if __name__ == "__main__":
    main()
