#!/usr/bin/env python3
"""t1_diag.py — W5-A post-halt diagnostic: t=1 wrapper transparency.

The window halted at the equivalence gate before its t=1 probes could run.
This diagnostic checks the one remaining out-of-band equivalence claim that
is measurable: at t=1 (single session) the fused kernel is inert (its launch
sits in the else of scf.if %single) and the sink/conv wrappers run the
original launches under w4sep = ¬(2≤t≤4) — so the response text must be
byte-identical between arms A and B. Short (~102-token) prompts, where the
service is deterministic (diag_equiv.py D2); single session, 256 tokens,
T=0, seed 7, fresh restart per run, cached_tokens must be 0.

ALWAYS ends by restoring the production drop-in + program and verifying.
Writes <W>/t1_diag.json.
"""
import hashlib
import json
import subprocess
import sys
import time
import urllib.request

W = "/home/austinsr/wt/w5a-gemvgroup/work"
PORT = 8402
SVC = "loom-serve-gfx12"
PKG = "/opt/loom/Inkling-2-Mini-fp8kv"
DROPIN = "/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf"
D0 = W + "/dropins/dropin_draft0.conf"
SHA_D0 = "bb3135a82ee024f865a06315febfb5a6744e826555bedf8d2181e9bfd510d163"
SHA_PROD = "7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302"
SHA_PROG_A = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
SHA_PROG_B = "3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618"
MODEL_D0 = "inkling-fp8-4x192k"
MODEL_PROD = "inkling-4x192k-agent"
FILLER_S = ("The maintenance log records routine inspection of the cooling "
            "loop, the pump duty cycle and the pressure differential across "
            "the filter bank. ")
PROMPT = ("Report 0 of four. " + FILLER_S * 3 +
          "In one word, what was inspected?")


def sh(cmd, timeout=300):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)


def sha(path):
    return sh("sha256sum %s | cut -d' ' -f1" % path).stdout.strip()


def say(msg):
    print("[t1diag] %s" % msg, flush=True)


def wait_ready(tag):
    for i in range(90):
        r = sh("curl -s -m 5 http://127.0.0.1:%d/v1/status" % PORT)
        try:
            d = json.loads(r.stdout)
            reg = ((d.get("data") or [{}])[0].get("loom") or {}).get("registration")
        except Exception:
            reg = "?"
        if reg == "ready":
            say("ready after %ds (%s)" % (i * 10, tag))
            return
        time.sleep(10)
    raise RuntimeError("not ready after 900s (%s)" % tag)


def model_id():
    return json.loads(sh("curl -s -m 6 http://127.0.0.1:%d/v1/models" % PORT).stdout)["data"][0]["id"]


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


def install_program(arm):
    src = W + ("/prog_A.loom" if arm == "A" else "/prog_B.loom")
    exp = SHA_PROG_A if arm == "A" else SHA_PROG_B
    assert sha(src) == exp
    sh("cp %s %s/program/llm.loom.new" % (src, PKG))
    assert sha(PKG + "/program/llm.loom.new") == exp
    sh("mv %s/program/llm.loom.new %s/program/llm.loom" % (PKG, PKG))
    assert sha(PKG + "/program/llm.loom") == exp


def swap_dropin(src, expect):
    assert sha(src) == expect
    r = sh("sudo -n cp %s %s && sudo -n systemctl daemon-reload && sudo -n systemctl restart %s"
           % (src, DROPIN, SVC))
    assert r.returncode == 0


def single_run(label, arm):
    install_program(arm)
    swap_dropin(D0, SHA_D0)
    wait_ready(label)
    assert model_id() == MODEL_D0
    body = json.dumps({"model": MODEL_D0,
                       "messages": [{"role": "user", "content": PROMPT}],
                       "max_tokens": 256, "temperature": 0.0, "seed": 7,
                       "stream": True, "stream_options": {"include_usage": True}}).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % PORT,
                                 data=body, headers={"Content-Type": "application/json",
                                                     "X-Loom-Model": MODEL_D0})
    content = reason = ""
    tokens = prompt_tokens = cached = None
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
                tokens = u.get("completion_tokens")
                prompt_tokens = u.get("prompt_tokens")
                cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
            for ch in ev.get("choices") or []:
                d = ch.get("delta") or {}
                if d.get("content"):
                    content += d["content"]
                elif d.get("reasoning_content"):
                    reason += d["reasoning_content"]
    text_sha = hashlib.sha256((content + "\x00" + reason).encode()).hexdigest()
    rec = {"label": label, "arm": arm,
           "program_sha": sha(PKG + "/program/llm.loom"),
           "prompt_tokens": prompt_tokens, "cached_tokens": cached,
           "tokens": tokens, "text_sha256": text_sha,
           "reason_len": len(reason)}
    say("%s: %s" % (label, {k: (v[:12] if isinstance(v, str) else v) for k, v in rec.items()}))
    with open(W + "/runs/text/%s.reason.txt" % label, "w") as fh:
        fh.write(reason)
    if cached != 0:
        raise RuntimeError("PREFIX_CACHE_REFUSED cached=%s at %s" % (cached, label))
    return rec


def main():
    out = {"at_start": int(time.time()), "prompt_sha": hashlib.sha256(PROMPT.encode()).hexdigest()}
    restored = False
    try:
        assert sh("systemctl is-active %s" % SVC).stdout.strip() == "active"
        ra = single_run("t1d_a", "A")
        rb = single_run("t1d_b", "B")
        out["runs"] = [ra, rb]
        out["match"] = ra["text_sha256"] == rb["text_sha256"] and ra["tokens"] == rb["tokens"]
        say("t=1 text match A vs B: %s" % out["match"])
    except Exception as e:
        out["error"] = "%s: %s" % (type(e).__name__, str(e))
        say("ERROR: %s" % out["error"])
    finally:
        try:
            install_program("A")
            swap_dropin(W + "/backup/10-variant.conf.prod", SHA_PROD)
            wait_ready("restore")
            mid = model_id()
            txt = completion(MODEL_PROD)
            assert mid == MODEL_PROD
            assert sha(PKG + "/program/llm.loom") == SHA_PROG_A
            out["restore"] = {"model_id": mid, "completion": txt[:40],
                              "program_sha": sha(PKG + "/program/llm.loom")}
            restored = True
            say("RESTORED: %s" % mid)
        except Exception as e:
            out["restore_error"] = "%s: %s" % (type(e).__name__, str(e))
            say("RESTORE ERROR: %s — MANUAL INTERVENTION" % out["restore_error"])
    out["at_end"] = int(time.time())
    with open(W + "/t1_diag.json", "w") as fh:
        json.dump(out, fh, indent=1)
    return 0 if (restored and "error" not in out) else 1


if __name__ == "__main__":
    sys.exit(main())