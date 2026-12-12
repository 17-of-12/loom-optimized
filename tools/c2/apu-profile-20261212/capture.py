#!/usr/bin/env python3
"""capture.py — the workload the byte model models, fired at the profiled serve.

tools/c2/bytes-scan-20261212/REPORT.md §1 accounts the step at S = 4 sessions x d = 196,608
(4 rows at the deployed context). The committed round that produces exactly that shape is the
`r1` table of tools/c2/apu-4x192k-20261203 (four prompt strings, 191,971-191,996 tokens each,
each row's sha256 recorded). This driver

  1. rebuilds each of the four r1 strings from the recorded builder
     (/home/austinsr/apuprof/driver.py::prompt_for, the same inputs prof4x192k.py recovered by
     brute force), verifies each string's sha256 against the recorded table — so the workload
     cannot silently be a different workload, and a wrong string is a hard stop;
  2. re-measures each string's token count through the service's own POST /tokenize and refuses
     anything outside the 191,000-192,000 band;
  3. fires the four rows concurrently, one non-streaming request per row, X-Loom-Session ids so
     the four rows batch into one decode step (docs/APU-SCALING §9: "rows are already batched
     into one dispatch"), with the project sampling block;
  4. writes $OUTDIR/workload.jsonl + $OUTDIR/workload-summary.json and exits 0 iff all four 200.

max_tokens is deliberately NOT the recorded 512: the task asks for "a bounded number of steps",
and with the deck's draft_depth 3 a step commits up to 4 tokens/row, so 512 tokens/row would run
~130 steps while 16 would run ~4. 32 tokens/row -> ~8-11 device steps, ~2-6 s of decode against
a ~21 min prefill, which is the cheapest sample that still gives the trace a step population.

Ported from tools/c2/apu-prof-20261203/prof4x192k.py (frozen history) with the constants moved
to env so a different deck/model id can be driven without editing the file.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import threading
import time
import urllib.request

URL = os.environ.get("URL", "http://127.0.0.1:8402")
MODEL = os.environ.get("MODEL", "inkling-apu-pool64-d3-rebased")
MAX_TOKENS = int(os.environ.get("MAX_TOKENS", "32"))
BAND = (191000, 192000)
PROMPTS_JSON = os.environ.get("PROMPTS_JSON", "/home/austinsr/apu-4x192k-20261203/prompts.json")
DRIVER = os.environ.get("DRIVER", "/home/austinsr/apuprof/driver.py")
OUTDIR = os.environ.get("OUTDIR", os.path.expanduser("~/apu-profile-20261212"))
# BENCHMARK-METHOD.md SAMPLING — every measurement in the project uses these.
SAMPLING = {"temperature": 1.0, "top_p": 1.0, "top_k": 20, "min_p": 0.0, "seed": 1234}
# prompt_for's argument is the SIZE-SEARCH target and the generated string comes out longer, so
# the table's `chars` is not the builder argument. These four inputs were recovered by brute
# force against each recorded sha256 (apu-prof-20261203/prof4x192k.py).
RECOVERED_INPUTS = {"s1": 528908, "s2": 528879, "s3": 528856, "s4": 528904}


def load_prompt_for(path):
    spec = importlib.util.spec_from_file_location("harness_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prompt_for


def tokenize(url, model, text, timeout=300):
    body = json.dumps({"model": model, "content": text}).encode()
    req = urllib.request.Request(url + "/tokenize", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return len(json.loads(resp.read().decode("utf-8", "replace"))["tokens"])


def main():
    os.makedirs(OUTDIR, exist_ok=True)
    prompt_for = load_prompt_for(DRIVER)
    table = json.load(open(PROMPTS_JSON))
    r1 = table["rounds"]["r1"]
    assert len(r1) == 4, "expected the four r1 rows, got %d" % len(r1)

    rows = []
    for i, rec in enumerate(r1):
        n_in = RECOVERED_INPUTS[rec["key"]]
        text = prompt_for(n_in, 11 + i)
        sha = hashlib.sha256(text.encode()).hexdigest()
        if sha != rec["sha256"] or len(text) != rec["chars"]:
            raise SystemExit("reconstructed %s sha %s (len %d) != recorded %s (len %d) — refusing"
                             % (rec["key"], sha, len(text), rec["sha256"], rec["chars"]))
        tokens = tokenize(URL, MODEL, text)
        if not (BAND[0] <= tokens <= BAND[1]):
            raise SystemExit("re-measured %s tokens %d outside band %s — refusing"
                             % (rec["key"], tokens, BAND))
        rows.append({"session": "bench9-%s" % rec["key"], "key": rec["key"], "text": text,
                     "tokens": tokens, "sha256": sha, "chars": rec["chars"]})
        print("sized %-3s tokens=%d sha256=%s" % (rec["key"], tokens, sha), flush=True)

    lock = threading.Lock()
    results = []

    def fire(r):
        body = {"model": MODEL, "messages": [{"role": "user", "content": r["text"]}],
                "max_tokens": MAX_TOKENS, "stream": False}
        body.update(SAMPLING)
        req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "X-Loom-Session": r["session"]})
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=4000) as resp:
                d = json.loads(resp.read().decode("utf-8", "replace"))
            wall = time.monotonic() - t0
            ch = (d.get("choices") or [{}])[0]
            msg = ch.get("message") or {}
            out = {"session": r["session"], "key": r["key"],
                   "prompt_tokens_measured": r["tokens"], "http": 200, "ok": True,
                   "wall_s": round(wall, 3), "finish_reason": ch.get("finish_reason"),
                   "usage": d.get("usage"),
                   "content_head": (msg.get("content") or "")[:160],
                   "reasoning_head": (msg.get("reasoning_content") or "")[:160]}
        except Exception as exc:                                  # noqa: BLE001 — recorded, not swallowed
            out = {"session": r["session"], "key": r["key"], "http": None, "ok": False,
                   "wall_s": round(time.monotonic() - t0, 3), "error": repr(exc)}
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
    with open(os.path.join(OUTDIR, "workload.jsonl"), "w") as f:
        for r in results:
            f.write(json.dumps(r) + "\n")
    summary = {"url": URL, "model": MODEL, "band": list(BAND), "max_tokens": MAX_TOKENS,
               "sampling": SAMPLING, "round_wall_s": round(total, 3),
               "prompt_table": PROMPTS_JSON, "round": "r1",
               "sizing": [{k: r[k] for k in ("key", "session", "chars", "tokens", "sha256")}
                          for r in rows],
               "requests": results, "all_ok": all(r["ok"] for r in results)}
    with open(os.path.join(OUTDIR, "workload-summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    print("ROUND DONE ok=%s wall_s=%.1f" % (summary["all_ok"], total), flush=True)
    sys.exit(0 if summary["all_ok"] else 1)


if __name__ == "__main__":
    main()
