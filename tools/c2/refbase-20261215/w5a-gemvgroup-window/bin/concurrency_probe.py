#!/usr/bin/env python3
"""concurrency_probe.py — W5-A diagnostic (pre-window halt, 2026-12-15).

The admission probe found 5 concurrent completions under a deck whose
definition says max_sessions 4 — contradicting the PLAN §2 premise that
t>4 decode rows are unreachable. This script establishes what the service
actually does with N>4 concurrent requests:

  N rows truly concurrent  -> wall(N) ~ wall(4), every session decodes at
                              an amortized rate (tok/s >= 0.5x the N=4 mean)
  sessions queued to 4 rows -> wall(N) ~ wall(4) + wall(1) (the Nth session
                              runs after a row frees), i.e. >= 1.4x wall(4)

Protocol (one fresh service under the draft0 drop-in; program = pristine A):
  warm-up: 2 short requests (shape compile), discarded
  probes:  N = 1, 4, 5, 8, 4(repeat) — distinct short prompts per session
           (no cross-session prefix-cache hit), max_tokens 64, T=0, seed 7,
           streaming; record per-session wall/tok/s and the run wall.
Ends by restoring the production drop-in and verifying (model id + completion)
so the service is left in production state regardless of the outcome.

Writes <W>/concurrency_probe.json. Exit 0 = probe ran and restored;
exit 1 = a swap/verify failure (restore attempted).
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

W = "/home/austinsr/wt/w5a-gemvgroup/work"
PORT = 8402
SVC = "loom-serve-gfx12"
DROPIN = "/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf"
D0 = W + "/dropins/dropin_draft0.conf"
SHA_D0 = "bb3135a82ee024f865a06315febfb5a6744e826555bedf8d2181e9bfd510d163"
SHA_PROD = "7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302"
MODEL_D0 = "inkling-fp8-4x192k"
MODEL_PROD = "inkling-4x192k-agent"
MAX_NEW = 64


def sh(cmd, **kw):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True,
                          timeout=kw.pop("timeout", 300), **kw)


def sha(path):
    return sh("sha256sum %s | cut -d' ' -f1" % path).stdout.strip()


def say(msg):
    print("[conc-probe] %s" % msg, flush=True)


def swap(dropin_src, expect_sha):
    assert sha(dropin_src) == expect_sha, "staged drop-in sha mismatch"
    r = sh("sudo -n cp %s %s && sudo -n systemctl daemon-reload && sudo -n systemctl restart %s"
           % (dropin_src, DROPIN, SVC))
    assert r.returncode == 0, "swap failed: %s" % r.stderr
    for i in range(90):
        r = sh("curl -s -m 5 http://127.0.0.1:%d/v1/status" % PORT)
        try:
            d = json.loads(r.stdout)
            reg = ((d.get("data") or [{}])[0].get("loom") or {}).get("registration")
        except Exception:
            reg = "?"
        if reg == "ready":
            say("ready after %ds" % (i * 10))
            return
        time.sleep(10)
    raise RuntimeError("service not ready after 900s")


def model_id():
    d = json.loads(sh("curl -s -m 6 http://127.0.0.1:%d/v1/models" % PORT).stdout)
    return d["data"][0]["id"]


def completion(model):
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                       "max_tokens": 12, "temperature": 1.0, "seed": 7}).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % PORT,
                                 data=body, headers={"Content-Type": "application/json",
                                                     "X-Loom-Model": model})
    with urllib.request.urlopen(req, timeout=300) as r:
        ev = json.loads(r.read())
    m = ev["choices"][0]["message"]
    return (m.get("content") or m.get("reasoning_content") or "").strip()


def one(k, model):
    prompt = ("Report %d of eight. The maintenance log records routine inspection "
              "of the cooling loop. In one word, what was inspected?" % k)
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": MAX_NEW, "temperature": 0.0, "seed": 7,
                       "stream": True, "stream_options": {"include_usage": True}}).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % PORT,
                                 data=body,
                                 headers={"Content-Type": "application/json",
                                          "X-Loom-Model": model})
    rec = {"session": k, "t_start": None, "t_end": None, "tokens": None,
           "prompt_tokens": None, "cached_tokens": None, "ttft": None,
           "decode_s": None, "tok_s": None, "text_sha": None, "error": None}
    import hashlib
    content = ""
    try:
        rec["t_start"] = time.monotonic()
        first = None
        with urllib.request.urlopen(req, timeout=600) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    ev = json.loads(payload)
                except Exception:
                    continue
                if ev.get("usage"):
                    u = ev["usage"]
                    rec["tokens"] = u.get("completion_tokens")
                    rec["prompt_tokens"] = u.get("prompt_tokens")
                    rec["cached_tokens"] = ((u.get("prompt_tokens_details") or {})
                                            .get("cached_tokens", 0))
                for ch in ev.get("choices") or []:
                    dd = ch.get("delta") or {}
                    piece = dd.get("content") or dd.get("reasoning_content") or ""
                    if piece and first is None:
                        first = time.monotonic()
                        rec["ttft"] = round(first - rec["t_start"], 3)
                    if dd.get("content"):
                        content += dd["content"]
                    elif dd.get("reasoning_content"):
                        content += ""  # reasoning not needed for the probe
        rec["t_end"] = time.monotonic()
        rec["text_sha"] = hashlib.sha256(content.encode()).hexdigest()[:16]
        if rec["tokens"] and first and rec["t_end"] > first:
            rec["decode_s"] = round(rec["t_end"] - first, 3)
            rec["tok_s"] = round((rec["tokens"] - 1) / (rec["t_end"] - first), 3)
    except Exception as e:
        rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        rec["t_end"] = time.monotonic()
    return rec


def probe(n, model, tag):
    ths = [threading.Thread(target=lambda k=k: res.append(one(k, model)))
           for k in range(n)]
    res = []
    t0 = time.monotonic()
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    wall = time.monotonic() - t0
    ok = [r for r in res if not r["error"]]
    toks = [r["tok_s"] for r in ok if r["tok_s"]]
    doc = {"tag": tag, "n": n, "wall_s": round(wall, 2),
           "completed": len(ok), "errored": n - len(ok),
           "mean_tok_s": round(sum(toks) / len(toks), 2) if toks else None,
           "min_tok_s": round(min(toks), 2) if toks else None,
           "cached_all_zero": all(r["cached_tokens"] == 0 for r in ok),
           "sessions": res}
    say("probe %s (N=%d): wall=%.2fs completed=%d mean_tok_s=%s min_tok_s=%s" %
        (tag, n, wall, len(ok), doc["mean_tok_s"], doc["min_tok_s"]))
    for r in res:
        say("  sess %d: tok_s=%s decode_s=%s tokens=%s err=%s" %
            (r["session"], r["tok_s"], r["decode_s"], r["tokens"], r["error"]))
    return doc


def main():
    out = {"at_start": int(time.time())}
    restored = False
    try:
        assert sh("systemctl is-active %s" % SVC).stdout.strip() == "active"
        swap(D0, SHA_D0)
        assert model_id() == MODEL_D0, "model id wrong after draft0 swap"
        say("draft0 active; program sha %s" %
            sha("/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom")[:16])
        # warm-up: two short requests (shape compile), discarded
        for k in range(2):
            one(100 + k, MODEL_D0)
        say("warm-up done")
        out["probes"] = []
        for n, tag in ((1, "n1"), (4, "n4a"), (5, "n5"), (8, "n8"), (4, "n4b")):
            out["probes"].append(probe(n, MODEL_D0, tag))
    except Exception as e:
        out["error"] = "%s: %s" % (type(e).__name__, str(e))
        say("ERROR: %s" % out["error"])
    finally:
        # always end in production state
        try:
            sh("sudo -n cp %s/backup/10-variant.conf.prod %s" % (W, DROPIN))
            assert sha(DROPIN) == SHA_PROD, "prod drop-in sha mismatch after restore"
            sh("sudo -n systemctl daemon-reload && sudo -n systemctl restart %s" % SVC)
            for i in range(90):
                r = sh("curl -s -m 5 http://127.0.0.1:%d/v1/status" % PORT)
                try:
                    d = json.loads(r.stdout)
                    reg = ((d.get("data") or [{}])[0].get("loom") or {}).get("registration")
                except Exception:
                    reg = "?"
                if reg == "ready":
                    break
                time.sleep(10)
            else:
                raise RuntimeError("not ready after restore")
            mid = model_id()
            txt = completion(MODEL_PROD)
            assert mid == MODEL_PROD, "model id %s != %s" % (mid, MODEL_PROD)
            out["restore"] = {"model_id": mid, "completion": txt[:40],
                              "dropin_sha": sha(DROPIN)}
            restored = True
            say("RESTORED: model %s, completion %r" % (mid, txt[:40]))
        except Exception as e:
            out["restore_error"] = "%s: %s" % (type(e).__name__, str(e))
            say("RESTORE ERROR: %s — MANUAL INTERVENTION" % out["restore_error"])
    out["at_end"] = int(time.time())
    with open(W + "/concurrency_probe.json", "w") as fh:
        json.dump(out, fh, indent=1)
    say("wrote %s/concurrency_probe.json" % W)
    return 0 if (restored and "error" not in out) else 1


if __name__ == "__main__":
    sys.exit(main())