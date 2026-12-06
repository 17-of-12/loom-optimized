#!/usr/bin/env python3
"""The 32k single-row / four-row decode rounds of apu-decode-idle-20261206 (runs on strix-play).

usage: rows32k.py TAG ROWS OUTJSON

Prompt per row i:  "[decodeidle-TAG-i] " + data/doc_32000.txt + the counting tail.
The fresh nonce keeps the prefix cache cold per row (four 32k prefills at ROWS=4).
ROWS non-streaming requests fire concurrently; max_tokens 136 = 128 counting tokens + margin
for the model's hidden thinking preamble; T=0.0. The round wall is the attribution clock:
the device timeline of the same session comes from the serve's IRPF bundle.
"""
import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

BASE = Path.home() / "apu-decode-idle-20261206"
URL = "http://127.0.0.1:8402"
MODEL = "inkling-apu-pool64"
TAIL = "\n\nIgnore the documentation above. Count from 1 to 128 in words, one per line, nothing else."
MAX_TOKENS = 136
TOK_MARGIN = 400


def post(path, body, timeout):
    t0 = time.perf_counter()
    req = urllib.request.Request(URL + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return dict(http=r.status, wall=round(time.perf_counter() - t0, 4),
                        **json.loads(r.read().decode("utf-8", "replace")))
    except Exception as e:
        return dict(http=0, wall=round(time.perf_counter() - t0, 4), error=str(e)[:300])


def tokenize(content):
    d = post("/tokenize", {"model": MODEL, "content": content}, 300)
    toks = d.get("tokens")
    return len(toks) if isinstance(toks, list) else None


def main():
    tag, rows, outjson = sys.argv[1], int(sys.argv[2]), Path(sys.argv[3])
    doc32 = (BASE / "data" / "doc_32000.txt").read_text()
    base_tok = tokenize(doc32)
    if base_tok is None:
        raise SystemExit("tokenize of the bare document failed")
    out = [None] * rows
    errs = []

    def work(i):
        content = "[decodeidle-%s-%d] " % (tag, i) + doc32 + TAIL
        ntok = tokenize(content)
        row = dict(row=i, tokens=ntok)
        if ntok is None or not (base_tok <= ntok <= base_tok + TOK_MARGIN):
            row["fail"] = "token count out of band"
            errs.append(row["fail"])
            out[i] = row
            return
        d = post("/v1/chat/completions",
                 {"model": MODEL, "messages": [{"role": "user", "content": content}],
                  "max_tokens": MAX_TOKENS, "temperature": 0.0, "stream": False}, 900)
        row.update(http=d.get("http"), wall_s=d.get("wall"), ok=(d.get("http") == 200),
                   usage=d.get("usage"),
                   finish=((d.get("choices") or [{}])[0].get("finish_reason")),
                   error=d.get("error"))
        if row["http"] != 200:
            errs.append("row %d http %s" % (i, row["http"]))
        out[i] = row

    t0 = time.perf_counter()
    ths = [threading.Thread(target=work, args=(i,)) for i in range(rows)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    round_wall = time.perf_counter() - t0
    res = dict(tag=tag, rows=rows, base_doc_tokens=base_tok,
               round_wall_s=round(round_wall, 4),
               all_ok=not errs,
               sum_completion=sum((r.get("usage") or {}).get("completion_tokens", 0) for r in out if r),
               max_prompt=max(r.get("tokens") or 0 for r in out),
               min_prompt=min(r.get("tokens") or 0 for r in out),
               errors=errs,
               rows_detail=out)
    outjson.parent.mkdir(parents=True, exist_ok=True)
    outjson.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("tag", "rows", "round_wall_s", "all_ok",
                                          "sum_completion", "max_prompt", "min_prompt", "errors")}))
    if errs:
        sys.exit(2)


if __name__ == "__main__":
    main()
