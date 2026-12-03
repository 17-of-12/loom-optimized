#!/usr/bin/env python3
"""prof4x192k.py — the profiling-capture round for the IRPF bundle window (strix-play).

ONE round only (the harness's phase `four` would add r2/r3 and pollute the trace):
the exact r1 strings of the apu-4x192k-20261203 window (prompt_for(chars, seed) from
$HOME/apuprof/driver.py, seeds 11..14, same X-Loom-Session ids), each reconstructed
string verified against its recorded sha256 and RE-MEASURED through POST /tokenize
(band 191,000-192,000 enforced), fired as four concurrent non-streaming requests,
max_tokens 16, sampling per BENCHMARK-METHOD.md. Records per-request wall time and
usage. Writes requests.jsonl + summary.json to the outdir.

Usage (on strix-play, profiled instance listening on 127.0.0.1:8402):
  timeout 3600 python3 prof4x192k.py
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import threading
import time
import urllib.request

URL = "http://127.0.0.1:8402"
MODEL = "inkling-apu-pool64"
MAX_TOKENS = 16
BAND = (191000, 192000)
# BENCHMARK-METHOD.md SAMPLING — every measurement in the project uses these.
SAMPLING = {"temperature": 1.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0, "seed": 1234}
PROMPTS_JSON = "/home/austinsr/apu-4x192k-20261203/prompts.json"   # recorded r1 table
DRIVER = "/home/austinsr/apuprof/driver.py"                          # prompt_for source
OUTDIR = "/home/austinsr/apu-prof-20261203"
# prompt_for's argument is the SIZE-SEARCH target, and the generated string comes out longer
# (REPORT.md: "prompt_for(n, seed) ... returns more characters than n"), so prompts.json's
# `chars` field (the generated string's length) is NOT the builder argument. The exact inputs
# below were recovered by brute force against each recorded sha256 (sha-verified 2026-12-03):
RECOVERED_INPUTS = {"s1": 528908, "s2": 528879, "s3": 528856, "s4": 528904}


def load_prompt_for(path):
    spec = importlib.util.spec_from_file_location("harness_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prompt_for


def tokenize(url, model, text, timeout=300):
    """The server's own token count for this exact string (same call the harness makes)."""
    body = json.dumps({"model": model, "content": text}).encode()
    req = urllib.request.Request(url + "/tokenize", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return len(json.loads(resp.read().decode("utf-8", "replace"))["tokens"])


def main():
    prompt_for = load_prompt_for(DRIVER)
    table = json.load(open(PROMPTS_JSON))
    r1 = table["rounds"]["r1"]
    assert len(r1) == 4, "expected the four r1 rows"

    # ---- sizing: reconstruct the exact recorded strings, re-measure each ---------
    rows = []
    for i, rec in enumerate(r1):
        n_in = RECOVERED_INPUTS[rec["key"]]
        text = prompt_for(n_in, 11 + i)
        sha = hashlib.sha256(text.encode()).hexdigest()
        if sha != rec["sha256"] or len(text) != rec["chars"]:
            raise SystemExit("reconstructed %s sha %s (len %d) != recorded %s (len %d) — refusing to send"
                             % (rec["key"], sha, len(text), rec["sha256"], rec["chars"]))
        tokens = tokenize(URL, MODEL, text)
        if not (BAND[0] <= tokens <= BAND[1]):
            raise SystemExit("re-measured %s tokens %d outside band %s — refusing to send"
                             % (rec["key"], tokens, BAND))
        rows.append({"session": "4x192k-%s" % rec["key"], "key": rec["key"], "text": text,
                     "tokens": tokens, "sha256": sha, "chars": rec["chars"]})
        print("sized %-4s tokens=%d sha256=%s" % (rec["key"], tokens, sha), flush=True)

    # ---- one round: four concurrent non-streaming requests -----------------------
    lock = threading.Lock()
    results = []

    def fire(r):
        body = {"model": MODEL,
                "messages": [{"role": "user", "content": r["text"]}],
                "max_tokens": MAX_TOKENS, "stream": False}
        body.update(SAMPLING)
        req = urllib.request.Request(
            URL + "/v1/chat/completions", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-Loom-Session": r["session"]})
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=3600) as resp:
                d = json.loads(resp.read().decode("utf-8", "replace"))
            wall = time.monotonic() - t0
            msg = ((d.get("choices") or [{}])[0].get("message") or {})
            out = {"session": r["session"], "key": r["key"],
                   "prompt_tokens_measured": r["tokens"], "http": 200, "ok": True,
                   "wall_s": round(wall, 3),
                   "finish_reason": (d.get("choices") or [{}])[0].get("finish_reason"),
                   "usage": d.get("usage"),
                   "content_head": (msg.get("content") or "")[:200],
                   "reasoning_head": (msg.get("reasoning_content") or "")[:200]}
        except Exception as e:  # noqa: BLE001 — recorded, not swallowed
            out = {"session": r["session"], "key": r["key"], "http": None, "ok": False,
                   "wall_s": round(time.monotonic() - t0, 3), "error": repr(e)}
        with lock:
            results.append(out)
            print(json.dumps(out), flush=True)

    t_start = time.monotonic()
    threads = [threading.Thread(target=fire, args=(r,)) for r in rows]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    total = time.monotonic() - t_start

    results.sort(key=lambda x: x["session"])
    with open(OUTDIR + "/requests.jsonl", "w") as f:
        for r in results:
            f.write(json.dumps(r) + "\n")
    summary = {"url": URL, "model": MODEL, "band": list(BAND), "max_tokens": MAX_TOKENS,
               "sampling": SAMPLING, "round_wall_s": round(total, 3),
               "sizing": [{k: r[k] for k in ("key", "session", "chars", "tokens", "sha256")}
                          for r in rows],
               "requests": results,
               "all_ok": all(r["ok"] for r in results)}
    with open(OUTDIR + "/summary.json", "w") as f:
        json.dump(summary, f, indent=1)
    print("ROUND DONE ok=%s wall_s=%.1f" % (summary["all_ok"], total), flush=True)
    sys.exit(0 if summary["all_ok"] else 1)


if __name__ == "__main__":
    main()
