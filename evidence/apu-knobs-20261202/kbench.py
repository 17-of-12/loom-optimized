#!/usr/bin/env python3
import json, time, urllib.request, urllib.error, random, threading, sys, re

BASE = "http://127.0.0.1:8402"

def metric_field(field, retries=4):
    for _ in range(retries):
        try:
            t = urllib.request.urlopen(BASE + "/metrics", timeout=10).read().decode()
        except Exception:
            time.sleep(0.5)
            continue
        m = re.search(r'field="%s"[^}]*\}\s+([0-9.eE+]+)' % field, t)
        if not m:
            m = re.search(r'loom_serve_model_%s\{[^}]*\}\s+([0-9.eE+]+)' % field, t)
        if m:
            return float(m.group(1))
        time.sleep(0.5)
    return None

def snap():
    return {f: metric_field(f) for f in ("elastic_state_committed_bytes", "pool_resident", "decode_rows", "prefill_rows", "session_capacity")}

def gib(d):
    return {k: (round(v / 1024**3, 3) if k == "elastic_state_committed_bytes" and v is not None else v) for k, v in d.items()}

def prompt_for(chars, seed, fmt="short"):
    random.seed(seed)
    lines = []; c = 0; i = 0
    if fmt == "known":
        while c < chars:
            l = "LOG %05d service=ingest shard=%02d latency_ms=%d status=ok note=retained" % (i, i % 64, random.randint(3, 900))
            lines.append(l); c += len(l) + 1; i += 1
        return "\n".join(lines) + "\n\nIgnore the log. Count from 1 to 400 in words, one per line, nothing else."
    while c < chars:
        l = "LOG %05d svc=ingest shard=%02d latency_ms=%d status=ok" % (i, i % 64, random.randint(3, 900))
        lines.append(l); c += len(l) + 1; i += 1
    return "\n".join(lines) + "\n\nIgnore the log. Count from 1 to 300 in words, one per line, nothing else."

def call(model, p, mt, sess, out):
    body = {"model": model, "messages": [{"role": "user", "content": p}], "max_tokens": mt, "temperature": 0.0, "stream": True}
    req = urllib.request.Request(BASE + "/v1/chat/completions", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream", "X-Loom-Session": sess})
    t0 = time.time(); first = None; n = 0; pt = 0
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
            except Exception:
                continue
            dl = d.get("choices", [{}])[0].get("delta", {})
            if dl.get("reasoning_content") or dl.get("content"):
                if first is None:
                    first = time.time()
                n += 1
            if d.get("usage"):
                pt = d["usage"].get("prompt_tokens", 0)
        t1 = time.time()
        out.update(prompt_tokens=pt, ttft=round(first - t0, 2) if first else None,
                   tokens=n, gen_s=round(t1 - first, 2) if first else None,
                   tok_s=round(n / (t1 - first), 2) if first and n else None)
    except Exception as e:
        body = ""
        if isinstance(e, urllib.error.HTTPError):
            try:
                body = e.read().decode("utf-8", "replace")[:500]
            except Exception:
                pass
        out.update(error=type(e).__name__, msg=str(e)[:200], body=body)

def wait_ready(model):
    for i in range(240):
        try:
            t = urllib.request.urlopen(BASE + "/v1/models", timeout=5).read().decode()
            if model in t and '"registration":"ready"' in t:
                return True
        except Exception:
            pass
        time.sleep(5)
    return False

def warmup(model, tag):
    for i in range(2):
        r = {}
        call(model, prompt_for(3000, 70000 + i), 64, "warm-%s-%d" % (tag, i), r)
        print(json.dumps(dict(tag="WARMUP-%s-%d" % (tag, i), **r)), flush=True)

def arm(model, streams, chars, mt, tag, seedbase, fmt="short"):
    m0 = snap()
    wall0 = time.time()
    res = {i: {} for i in range(streams)}
    stop = threading.Event()
    peaks = {"pool_resident": 0, "decode_rows": 0, "prefill_rows": 0, "queued": 0, "committed": 0.0}
    def sampler():
        while not stop.is_set():
            s = snap()
            for k in ("pool_resident", "decode_rows", "prefill_rows"):
                if s.get(k) is not None:
                    peaks[k] = max(peaks[k], int(s[k]))
            q = metric_field("queued_requests")
            if q is not None:
                peaks["queued"] = max(peaks["queued"], int(q))
            if s.get("elastic_state_committed_bytes") is not None:
                peaks["committed"] = max(peaks["committed"], s["elastic_state_committed_bytes"])
            stop.wait(1.5)
    th = threading.Thread(target=sampler, daemon=True)
    th.start()
    ts = [threading.Thread(target=call, args=(model, prompt_for(chars, seedbase + i, fmt), mt, "kb-%s-%d" % (tag, i), res[i])) for i in range(streams)]
    [t.start() for t in ts]; [t.join() for t in ts]
    stop.set(); th.join()
    wall = time.time() - wall0
    m1 = snap()
    per = [res[i] for i in range(streams)]
    ok = [r for r in per if r.get("tok_s")]
    c0 = m0["elastic_state_committed_bytes"] or peaks["committed"]
    c1 = m1["elastic_state_committed_bytes"] or peaks["committed"]
    print(json.dumps(dict(tag=tag, model=model, streams=streams, chars=chars, max_tokens=mt,
        per=per, per_tok_s=[r.get("tok_s") for r in per],
        aggregate=round(sum(r["tok_s"] for r in ok), 2),
        wall_s=round(wall, 1),
        committed0_gib=round(c0 / 1024**3, 3),
        committed1_gib=round(c1 / 1024**3, 3),
        committed_peak_gib=round(peaks["committed"] / 1024**3, 3),
        resident0=m0["pool_resident"], resident1=m1["pool_resident"], resident_peak=peaks["pool_resident"],
        rows_seen_decode=peaks["decode_rows"], rows_seen_prefill=peaks["prefill_rows"],
        queued_peak=peaks["queued"], session_capacity=m0["session_capacity"])), flush=True)

if __name__ == "__main__":
    spec = json.load(open(sys.argv[1]))
    model = spec["model"]
    if not wait_ready(model):
        print(json.dumps(dict(tag="FATAL", error="model never became ready", model=model)), flush=True)
        sys.exit(1)
    print(json.dumps(dict(tag="PREWARM", model=model, **gib(snap()))), flush=True)
    warmup(model, model)
    print(json.dumps(dict(tag="POSTWARM", model=model, **gib(snap()))), flush=True)
    for item in spec["arms"]:
        streams, chars, mt, tag, seedbase = item[0], item[1], item[2], item[3], item[4]
        fmt = item[5] if len(item) > 5 else "short"
        try:
            arm(model, streams, chars, mt, tag, seedbase, fmt)
        except Exception as e:
            print(json.dumps(dict(tag=tag, model=model, streams=streams, chars=chars, error=type(e).__name__, msg=str(e)[:200])), flush=True)
    print(json.dumps(dict(tag="PHASE-END", model=model)), flush=True)
