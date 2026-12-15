#!/usr/bin/env python3
"""diag_equiv.py — W5-A post-halt diagnostic (2026-12-15).

Context: the window's pre-registered equivalence gate fired EQUIV_UNSTABLE —
E0 vs E1 (SAME program, pinned prompts, T=0, seed 7, fresh restart) differed
on sessions 1 (reason char 9: a first-token flip) and 3 (char 249:
mid-stream). Cross-arm E0 vs E2 showed the same flip pattern, so at 33k
context the end-to-end text instrument cannot attribute a divergence to the
fused kernel. This diagnostic answers the follow-up questions, bounded:

  D1. flip-rate characterization: one more arm-A 33k replicate (x3_a) via the
      gated harness; compare text shas with e0_a/e1_a (3 replicates total).
  D2. short-context determinism: 4-session runs with SHORT (~130-token)
      prompts, arm A twice (s0_a, s1_a): must be byte-identical for the
      instrument to be enforceable at any depth. Fresh restart per run.
  D3. short-context arm equivalence: same short run on arm B (s2_b):
      compare with s0_a. This exercises the SAME decode path the patch
      touches (t=4 batched decode, fused kernel live) at a context depth
      where the instrument may work.

Every run: cached_tokens must be 0 (refusal otherwise); prompts sha-pinned
and recorded; per-session text sidecars saved. The script ALWAYS ends by
restoring the production drop-in and verifying (model id + completion).

Writes <W>/diag_equiv.json. Exit 0 = diagnostic ran and restored.
"""
import hashlib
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
PKG = "/opt/loom/Inkling-2-Mini-fp8kv"
DROPIN = "/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf"
D0 = W + "/dropins/dropin_draft0.conf"
SHA_D0 = "bb3135a82ee024f865a06315febfb5a6744e826555bedf8d2181e9bfd510d163"
SHA_PROD = "7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302"
SHA_PROG_A = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
SHA_PROG_B = "3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618"
MODEL_D0 = "inkling-fp8-4x192k"
MODEL_PROD = "inkling-4x192k-agent"
PROMPTS_33K_SHA = "9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c"

FILLER_S = ("The maintenance log records routine inspection of the cooling "
            "loop, the pump duty cycle and the pressure differential across "
            "the filter bank. ")
PROMPTS_SHORT = ["Report %d of four. " % k + FILLER_S * 3 +
                 "In one word, what was inspected?" for k in range(4)]


def sh(cmd, timeout=300):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True,
                          timeout=timeout)


def sha(path):
    return sh("sha256sum %s | cut -d' ' -f1" % path).stdout.strip()


def say(msg):
    print("[diag] %s" % msg, flush=True)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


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
    raise RuntimeError("service not ready after 900s (%s)" % tag)


def model_id():
    d = json.loads(sh("curl -s -m 6 http://127.0.0.1:%d/v1/models" % PORT).stdout)
    return d["data"][0]["id"]


def completion(model):
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": "Reply with the single word: ok"}],
                       "max_tokens": 12, "temperature": 1.0, "seed": 7}).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % PORT,
                                 data=body,
                                 headers={"Content-Type": "application/json",
                                          "X-Loom-Model": model})
    with urllib.request.urlopen(req, timeout=300) as r:
        ev = json.loads(r.read())
    m = ev["choices"][0]["message"]
    return (m.get("content") or m.get("reasoning_content") or "").strip()


def install_program(arm):
    src = W + ("/prog_A.loom" if arm == "A" else "/prog_B.loom")
    exp = SHA_PROG_A if arm == "A" else SHA_PROG_B
    assert sha(src) == exp, "staged prog_%s sha mismatch" % arm
    sh("cp %s %s/program/llm.loom.new" % (src, PKG))
    assert sha(PKG + "/program/llm.loom.new") == exp, ".new sha mismatch"
    sh("mv %s/program/llm.loom.new %s/program/llm.loom" % (PKG, PKG))
    assert sha(PKG + "/program/llm.loom") == exp, "installed sha mismatch"
    say("program %s installed: %s" % (arm, exp[:16]))


def swap_dropin(src, expect):
    assert sha(src) == expect, "drop-in source sha mismatch"
    r = sh("sudo -n cp %s %s && sudo -n systemctl daemon-reload && sudo -n systemctl restart %s"
           % (src, DROPIN, SVC))
    assert r.returncode == 0, "drop-in swap failed"


def one_short(k, prompt, model, max_new=256):
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": max_new, "temperature": 0.0, "seed": 7,
                       "stream": True, "stream_options": {"include_usage": True}}).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % PORT,
                                 data=body,
                                 headers={"Content-Type": "application/json",
                                          "X-Loom-Model": model})
    rec = {"session": k, "prompt_tokens": None, "cached_tokens": None,
           "tokens": None, "reason": "", "content": "", "error": None}
    try:
        first = None
        t_end = None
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
                    d = ch.get("delta") or {}
                    if d.get("content"):
                        rec["content"] += d["content"]
                    elif d.get("reasoning_content"):
                        rec["reason"] += d["reasoning_content"]
        if rec["cached_tokens"] != 0:
            rec["error"] = "PREFIX_CACHE_REFUSED cached=%s" % rec["cached_tokens"]
        if not rec["reason"] and not rec["content"]:
            rec["error"] = rec["error"] or "EMPTY_RESPONSE"
    except Exception as e:
        rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    rec["text_sha256"] = sha256_bytes((rec["content"] + "\x00" + rec["reason"]).encode())
    return rec


def short_run(label, arm):
    install_program(arm)
    swap_dropin(D0, SHA_D0)
    wait_ready(label)
    assert model_id() == MODEL_D0, "model id wrong"
    res = []
    ths = []
    for k, p in enumerate(PROMPTS_SHORT):
        th = threading.Thread(target=lambda k=k, p=p: res.append(one_short(k, p, MODEL_D0)))
        ths.append(th)
        th.start()
    for th in ths:
        th.join()
    recs = {"label": label, "arm": arm, "program_sha": sha(PKG + "/program/llm.loom"),
            "sessions": sorted(res, key=lambda r: r["session"]),
            "prompts_sha": sha256_bytes(json.dumps(PROMPTS_SHORT).encode())}
    for r in recs["sessions"]:
        say("  %s sess%d: prompt_tok=%s cached=%s tokens=%s sha=%s err=%s" %
            (label, r["session"], r["prompt_tokens"], r["cached_tokens"],
             r["tokens"], r["text_sha256"][:12], r["error"]))
        with open(W + "/runs/text/%s.sess%d.reason.txt" % (label, r["session"]), "w") as fh:
            fh.write(r["reason"])
    return recs


def first_diff(a, b):
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]:
            return i
    return n if len(a) != len(b) else None


def main():
    out = {"at_start": int(time.time()), "short_prompts": PROMPTS_SHORT,
           "short_prompts_sha": sha256_bytes(json.dumps(PROMPTS_SHORT).encode())}
    restored = False
    try:
        assert sh("systemctl is-active %s" % SVC).stdout.strip() == "active"
        # --- D1: third 33k replicate on arm A via the gated harness ---
        install_program("A")
        swap_dropin(D0, SHA_D0)
        wait_ready("x3_a swap")
        assert model_id() == MODEL_D0
        r = sh("cd %s && timeout 900 python3 bin/w5a_workload.py x3_a --model %s "
               "--prompts prompts.json --expect-sha %s --max-new 256 "
               "--temperature 0.0 --seed 7 --text-dir runs/text --out runs/x3_a.summary.json"
               % (W, MODEL_D0, PROMPTS_33K_SHA), timeout=960)
        assert r.returncode == 0, "x3_a harness rc=%d: %s" % (r.returncode, r.stderr[-300:])
        x3 = json.load(open(W + "/runs/x3_a.summary.json"))
        say("x3_a done: agg=%.1f shas=%s" % (x3["aggregate_tok_s"],
                                             [row["text_sha256"][:8] for row in x3["rows"]]))
        out["d1_x3a_shas"] = [row["text_sha256"] for row in x3["rows"]]
        # --- D2/D3: short-context runs ---
        out["short_runs"] = []
        out["short_runs"].append(short_run("s0_a", "A"))
        out["short_runs"].append(short_run("s1_a", "A"))
        out["short_runs"].append(short_run("s2_b", "B"))
        # --- comparisons ---
        def shas(lab):
            for rr in out["short_runs"]:
                if rr["label"] == lab:
                    return [s["text_sha256"] for s in rr["sessions"]]
            raise KeyError(lab)
        s0, s1, s2 = shas("s0_a"), shas("s1_a"), shas("s2_b")
        out["short_determinism"] = {"s0_eq_s1": s0 == s1, "s0": s0, "s1": s1}
        out["short_arm_equiv"] = {"s0_eq_s2": s0 == s2, "s0": s0, "s2": s2}
        # per-session first-diff detail where they differ
        def texts(lab):
            for rr in out["short_runs"]:
                if rr["label"] == lab:
                    return [(s["reason"], s["content"]) for s in rr["sessions"]]
        detail = {}
        for (la, ra, lb, rb) in (("s0_a", s0, "s1_a", s1), ("s0_a", s0, "s2_b", s2)):
            ta, tb = texts(la), texts(lb)
            for k in range(4):
                if ra[k] != rb[k]:
                    d = first_diff(ta[k][1], tb[k][1])
                    detail["%s_vs_%s_sess%d" % (la, lb, k)] = {"first_diff_char": d}
        out["short_diff_detail"] = detail
        # 33k flip-rate context: e0/e1 shas from the window records
        e0 = [r["text_sha256"] for r in json.load(open(W + "/runs/e0_a.summary.json"))["rows"]]
        e1 = [r["text_sha256"] for r in json.load(open(W + "/runs/e1_a.summary.json"))["rows"]]
        out["d1_33k_shas"] = {"e0_a": e0, "e1_a": e1, "x3_a": out["d1_x3a_shas"]}
    except Exception as e:
        out["error"] = "%s: %s" % (type(e).__name__, str(e))
        say("ERROR: %s" % out["error"])
    finally:
        try:
            install_program("A")   # program restore first (production sha)
            swap_dropin(W + "/backup/10-variant.conf.prod", SHA_PROD)
            wait_ready("restore")
            mid = model_id()
            txt = completion(MODEL_PROD)
            assert mid == MODEL_PROD, "model id %s != %s" % (mid, MODEL_PROD)
            assert sha(PKG + "/program/llm.loom") == SHA_PROG_A
            out["restore"] = {"model_id": mid, "completion": txt[:40],
                              "program_sha": sha(PKG + "/program/llm.loom"),
                              "dropin_sha": sha(DROPIN)}
            restored = True
            say("RESTORED: model %s program %s" % (mid, SHA_PROG_A[:16]))
        except Exception as e:
            out["restore_error"] = "%s: %s" % (type(e).__name__, str(e))
            say("RESTORE ERROR: %s — MANUAL INTERVENTION" % out["restore_error"])
    out["at_end"] = int(time.time())
    with open(W + "/diag_equiv.json", "w") as fh:
        json.dump(out, fh, indent=1)
    say("wrote %s/diag_equiv.json" % W)
    return 0 if (restored and "error" not in out) else 1


if __name__ == "__main__":
    sys.exit(main())