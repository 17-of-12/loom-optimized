#!/usr/bin/env python3
"""burst4.py <url> <model> <tag> <burst-id> <seed-offset> <chars>
Four concurrent fresh sessions at ~chars/2.755 tokens depth. Prints one JSON line
per request (thread order may vary) plus a SUMMARY line with ok/total."""
import json, random, sys, threading, time, urllib.request, urllib.error

def prompt_for(chars, seed):
    rng = random.Random(seed)
    lines, c, i = [], 0, 0
    while c < chars:
        l = "LOG %05d svc=ingest shard=%02d latency_ms=%d status=ok note=retained" % (i, i % 64, rng.randint(3, 900))
        lines.append(l); c += len(l) + 1; i += 1
    return "\n".join(lines) + "\n\nIgnore the log. Count from 1 to 400 in words, one per line, nothing else."

def one(url, model, tag, bid, i, chars, out, lock):
    sess = "ds261202-%s-b%s-s%d" % (tag, bid, i)
    b = {"model": model, "messages": [{"role": "user", "content": prompt_for(chars, 100 + i)}],
         "max_tokens": 256, "temperature": 0.0, "stream": True}
    r = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(b).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream", "X-Loom-Session": sess})
    t0 = time.time(); first = None; n = 0; usage = None
    res = {"tag": tag, "burst": bid, "req": i, "sess": sess}
    try:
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
        res.update(ok=True, status=200, ttft=round((first or t1) - t0, 2),
                   gen_s=round(t1 - (first or t1), 2), chunks=n,
                   tok_s=round(n / max(t1 - (first or t1), 1e-9), 3), usage=usage)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:600]
        res.update(ok=False, status=e.code, error_body=body)
    except Exception as e:
        res.update(ok=False, status=None, error="%r" % e)
    with lock:
        print(json.dumps(res), flush=True)

def main():
    url, model, tag, bid, soff, chars = sys.argv[1:7]
    chars = int(chars)
    out, lock = sys.stdout, threading.Lock()
    ts = [threading.Thread(target=one, args=(url, model, tag, bid, i, chars, out, lock)) for i in range(4)]
    t0 = time.time()
    for t in ts: t.start()
    for t in ts: t.join()
    # summary: count oks from what was printed
    print(json.dumps({"SUMMARY": True, "tag": tag, "burst": bid, "wall_s": round(time.time() - t0, 1)}), flush=True)

if __name__ == "__main__":
    main()
