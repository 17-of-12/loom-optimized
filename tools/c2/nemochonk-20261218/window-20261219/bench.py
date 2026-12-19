#!/usr/bin/env python3
"""Bounded NemoChonk client benchmark against a local loom-serve. System python (requests available)."""
import argparse, json, os, sys, threading, time, concurrent.futures
import requests

BASE = "http://127.0.0.1:8402"
MODEL = None

def get_json(path, timeout=10):
    r = requests.get(BASE + path, timeout=timeout)
    return r.status_code, r.json()

def model_ids():
    st, d = get_json("/v1/models")
    ids = [m.get("id") for m in d.get("data", []) if m.get("id")]
    return st, d, ids

def wait_ready(max_s=600):
    t0 = time.time()
    last = None
    while time.time() - t0 < max_s:
        try:
            st, d = get_json("/v1/models", timeout=5)
            ids = [m.get("id") for m in d.get("data", []) if m.get("id")]
            last = (st, ids, d)
            if st == 200 and ids and "ready" in json.dumps(d):
                return d, ids
        except Exception as e:
            last = ("exception", str(e))
        time.sleep(2)
    raise RuntimeError("model not ready within %ss: %r" % (max_s, last))

def chat(prompt, max_tokens=128, temperature=0.0, reasoning_effort="low", stream=True, timeout=900):
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "reasoning_effort": reasoning_effort,
    }
    t0 = time.time()
    if not stream:
        body["stream"] = False
        r = requests.post(BASE + "/v1/chat/completions", json=body, timeout=(10, timeout))
        wall = time.time() - t0
        out = {"ok": r.status_code == 200, "status": r.status_code, "wall_s": wall}
        try:
            j = r.json()
        except Exception:
            out["error"] = r.text[:500]; return out
        if r.status_code != 200:
            out["error"] = json.dumps(j)[:500]; return out
        u = j.get("usage") or {}
        msg = ((j.get("choices") or [{}])[0].get("message") or {})
        content = msg.get("content") or ""
        reasoning = msg.get("reasoning_content") or ""
        out.update({"prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                    "total_tokens": u.get("total_tokens"), "content_preview": content[:200],
                    "reasoning_chars": len(reasoning), "content_chars": len(content),
                    "keys": sorted(j.keys()), "usage": u})
        if u.get("completion_tokens"):
            out["decode_tok_s_wall"] = u.get("completion_tokens") / wall if wall else None
        return out
    body["stream"] = True
    body["stream_options"] = {"include_usage": True}
    try:
        r = requests.post(BASE + "/v1/chat/completions", json=body, stream=True, timeout=(10, timeout))
    except Exception as e:
        return {"ok": False, "error": "post:" + repr(e)}
    if r.status_code != 200:
        try: err = r.text[:500]
        except Exception: err = ""
        return {"ok": False, "status": r.status_code, "error": err}
    first = None
    last = None
    first_ts = None
    last_ts = None
    chunks = 0
    content = []
    reasoning = []
    usage = None
    mid = None
    try:
        for line in r.iter_lines(decode_unicode=True):
            if not line:
                continue
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    j = json.loads(payload)
                except Exception:
                    continue
                if j.get("usage"):
                    usage = j["usage"]
                choices = j.get("choices") or []
                if choices:
                    d = choices[0].get("delta") or {}
                    c = d.get("content") or ""
                    rc = d.get("reasoning_content") or ""
                    if c or rc:
                        now = time.time()
                        if first is None:
                            first = now
                            first_ts = now
                        last = now
                        last_ts = now
                        chunks += 1
                        if c: content.append(c)
                        if rc: reasoning.append(rc)
    except Exception as e:
        return {"ok": False, "error": "stream:" + repr(e), "wall_s": time.time() - t0}
    wall = time.time() - t0
    ttft = (first - t0) if first else None
    decode_s = (last - first) if (first and last) else None
    # count tokens: usage is authoritative; else chunk count
    ct = (usage or {}).get("completion_tokens") or (chunks if chunks else None)
    pt = (usage or {}).get("prompt_tokens")
    out = {"ok": True, "status": 200, "wall_s": wall, "ttft_s": ttft, "decode_s": decode_s,
           "start_ts": t0, "first_ts": first_ts, "last_ts": last_ts,
           "chunks": chunks, "prompt_tokens": pt, "completion_tokens": ct,
           "usage": usage, "content_chars": sum(len(x) for x in content),
           "reasoning_chars": sum(len(x) for x in reasoning),
           "content_preview": "".join(content)[:200]}
    if ttft and pt: out["prefill_tok_s"] = pt / ttft
    if decode_s and ct and ct > 1: out["decode_tok_s"] = (ct - 1) / decode_s
    elif wall and ct: out["decode_tok_s_wall"] = ct / wall
    return out

def make_doc(chars, seed=0):
    para = ("The ocean covers most of the Earth's surface and stores a vast amount of heat. "
            "Currents move water across the planet, carrying nutrients and shaping climate. "
            "Scientists study these systems with ships, buoys, satellites, and numerical models. ")
    s = []
    n = 0
    while n < chars:
        s.append(para)
        n += len(para)
    text = "".join(s)[:chars]
    return "Document %d:\n%s\n" % (seed, text)

def suite_quick():
    results = {"base": BASE, "model": MODEL, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tests": {}}
    results["tests"]["smoke_factual"] = chat("What is 17 x 23? Reply with only the number.", max_tokens=128, stream=False)
    results["tests"]["short_stream"] = chat("Write a short paragraph about the ocean.", max_tokens=256, stream=True)
    # 2k context
    p2 = make_doc(8000, 2) + "\nQuestion: What is the main topic of this document? Answer in one sentence."
    results["tests"]["ctx2k"] = chat(p2, max_tokens=64, stream=True)
    # 32k context
    p32 = make_doc(128000, 32) + "\nQuestion: What is the main topic of this document? Answer in one sentence."
    results["tests"]["ctx32k"] = chat(p32, max_tokens=64, stream=True)
    # four streams ~8k each
    prompts = [make_doc(32000, i) + "\nQuestion: Summarize this document in one sentence." for i in range(4)]
    def one(i):
        t0 = time.time(); r = chat(prompts[i], max_tokens=128, temperature=1.0, stream=True); r["stream_index"] = i; r["client_wall_s"] = time.time() - t0; return r
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        rs = list(ex.map(one, range(4)))
    wall = time.time() - t0
    tot_comp = sum((r.get("completion_tokens") or 0) for r in rs)
    results["tests"]["four_stream_8k"] = {"wall_s": wall, "sum_completion_tokens": tot_comp,
        "aggregate_completion_tok_s_wall": (tot_comp / wall if wall else None),
        "streams": rs}
    results["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return results

def suite_extended():
    results = {"base": BASE, "model": MODEL, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tests": {}}
    def add(name, v):
        results["tests"][name] = v
        print("TEST %s done: ok=%s pt=%s ct=%s ttft=%s dec=%s pre=%s" % (
            name, v.get("ok"), v.get("prompt_tokens"), v.get("completion_tokens"),
            round(v.get("ttft_s") or 0, 2) if v.get("ttft_s") else None,
            round(v.get("decode_tok_s") or 0, 2) if v.get("decode_tok_s") else None,
            round(v.get("prefill_tok_s") or 0, 1) if v.get("prefill_tok_s") else None), flush=True)
    # warm weights / prefix path
    add("warmup", chat("Write one sentence about the ocean.", max_tokens=64, stream=False))
    add("short_stream", chat("Write a short paragraph about the ocean.", max_tokens=256, stream=True))
    for name, target, chars in [("ctx2k", 2000, 10000), ("ctx32k", 32000, 158000)]:
        p = make_doc(chars, 2) + "\nQuestion: What is the main topic of this document? Answer in one sentence."
        add(name, chat(p, max_tokens=64, stream=True))
    for name, target, chars in [("ctx128k", 128000, 630000), ("ctx256k", 256000, 1260000)]:
        p = make_doc(chars, target) + "\nQuestion: What is the main topic of this document? Answer in one sentence."
        add(name, chat(p, max_tokens=64, timeout=1200, stream=True))
    # warm four-stream ~8k-token prompts
    for round_idx in (1, 2):
        prompts = [make_doc(39000, i + 10 * round_idx) + "\nQuestion: Summarize this document in one sentence." for i in range(4)]
        def one(i):
            t0 = time.time(); r = chat(prompts[i], max_tokens=128, temperature=1.0, timeout=900, stream=True); r["stream_index"] = i; r["client_wall_s"] = time.time() - t0; return r
        t0 = time.time()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            rs = list(ex.map(one, range(4)))
        wall = time.time() - t0
        tot = sum((r.get("completion_tokens") or 0) for r in rs)
        firsts = [r.get("first_ts") for r in rs if r.get("first_ts")]
        lasts = [r.get("last_ts") for r in rs if r.get("last_ts")]
        steady = (sum((r.get("completion_tokens") or 1) - 1 for r in rs) / (max(lasts) - min(firsts))) if firsts and lasts and max(lasts) > min(firsts) else None
        v = {"wall_s": wall, "sum_completion_tokens": tot,
             "aggregate_completion_tok_s_wall": (tot / wall if wall else None),
             "aggregate_decode_tok_s_steady": steady, "streams": rs}
        add("four_stream_8k_r%d" % round_idx, v)
    # four concurrent 160k-token sessions (the upstream-unverified shape)
    prompts = [make_doc(790000, 100 + i) + "\nQuestion: Summarize this document in one sentence." for i in range(4)]
    def one160(i):
        t0 = time.time(); r = chat(prompts[i], max_tokens=16, temperature=1.0, timeout=1800, stream=True); r["stream_index"] = i; r["client_wall_s"] = time.time() - t0; return r
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        rs = list(ex.map(one160, range(4)))
    wall = time.time() - t0
    tot = sum((r.get("completion_tokens") or 0) for r in rs)
    firsts = [r.get("first_ts") for r in rs if r.get("first_ts")]
    lasts = [r.get("last_ts") for r in rs if r.get("last_ts")]
    steady = (sum((r.get("completion_tokens") or 1) - 1 for r in rs) / (max(lasts) - min(firsts))) if firsts and lasts and max(lasts) > min(firsts) else None
    add("four_160k", {"wall_s": wall, "sum_completion_tokens": tot,
        "aggregate_completion_tok_s_wall": (tot / wall if wall else None),
        "aggregate_decode_tok_s_steady": steady, "streams": rs})
    results["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return results

def main():
    global BASE, MODEL
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--out", default="/home/austinsr/nemochonk-perf-20261219/quick.json")
    ap.add_argument("--suite", default="quick")
    args = ap.parse_args()
    BASE = args.base
    d, ids = wait_ready()
    MODEL = ids[0]
    meta = {"models": d, "model_id": MODEL}
    print("READY model_ids=%r" % (ids,))
    if args.suite == "quick":
        res = suite_quick()
    elif args.suite == "extended":
        res = suite_extended()
    else:
        raise SystemExit("unknown suite")
    res["meta"] = meta
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res["tests"], indent=1)[:12000])
    print("WROTE", args.out)

if __name__ == "__main__":
    main()
