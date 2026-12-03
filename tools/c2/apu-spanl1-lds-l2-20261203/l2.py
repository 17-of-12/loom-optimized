#!/usr/bin/env python3
"""l2.py — L2 (deterministic token-identity) driver + soak for the spanl1-lds arm-B deploy on strix-play.

Window: `tools/c2/apu-spanl1-lds-l2-20261203/`, protocol: PLAN.md (pre-registered before any
graded request). This file EXECUTES that plan; it decides nothing:

  baseline           record the dmesg/journal fault baseline once (data/baseline.json)
  preflight --expect A|B
                     refuse unless the box is exactly in the expected state (host, units, live
                     program sha read back from the unit's deck -> package -> program/llm.loom,
                     64gib, no device_profiling, readyz 200, registration ready, 0 compile
                     errors, model listed, /v1/models non-empty, device held only by the
                     unit's own process, MemAvailable > 40 GiB)
  smoke              cheap end-to-end plumbing check on the CURRENT arm: one /tokenize timing,
                     the 391 probe, one 512-token greedy request with full text capture
  run --arm A|B      build + fire the 21-prompt L2 set (12 main + 6 standing probes + 3
                     A-vs-A controls), GREEDY (temperature 0), max_tokens 256, one request at
                     a time; every prompt sized by the server's own /tokenize; the live
                     program sha is re-read before every request. data/l2-<arm>.jsonl
  diff               compare arm A vs arm B per prompt: prompt identity (sha), then output
                     identity (content, reasoning, combined sha). For a mismatch: the first
                     divergent position in each channel, both continuations, and the token
                     position via /tokenize on the common prefix. data/L2-DIFF.{json,txt}
  soak               the project-standard workload after deploy: two consecutive four-session
                     192K rounds (round 1 cold, round 2 the same four byte-identical prompts
                     -> prefix-cache hit), temp 1.0, max_tokens 512, 5 s sampler, /v1/status
                     snapshots, dmesg/journal fault deltas, final 391 probe. data/soak.json
  verify --expect A|B
                     the post-swap/post-deploy evidence block: program sha read-back, /v1/models
                     non-empty + registration ready + ctx 196608, readyz 200, 0 compile
                     errors, a real 391 completion, both units active, device held only by the
                     unit's MainPID, pool state. data/verify-<expect>-<ts>.json

The L2 check and its honest place on the docs/23 ladder are stated in PLAN.md: greedy
token identity at 2K/32K/180K plus the standing needle + 17x23 probes at each depth is a
NECESSARY condition for the doc-23 L2 rung (full-vocab KL) but is not that rung; a mismatch
is proof of divergence, a match is not proof of KL=0.

All paths are relative to this file's directory (on the box: $HOME/apu-spanl1-lds-l2-20261203).
Nothing here re-measures except the phases that exist to do exactly that.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
URL = "http://127.0.0.1:8402"
SERVE_UNIT = "/etc/systemd/system/loom-serve-apu.service"
GUARD_UNIT = "/etc/systemd/system/loom-pool-guard-apu.service"
DRIVER_DEFAULT = "/home/austinsr/apuprof/driver.py"
SPANWIN_PROMPTS = "/home/austinsr/apu-spanl1-lds-20261203/data/prompts-A.json"

SHA_A = "4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef"
SHA_B = "bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426"
SIZE_B = 5855563
EXPECT = {"A": SHA_A, "B": SHA_B}
MODELS = {"A": "inkling-apu-pool64", "B": "inkling-apu-pool64-spanl1lds"}
DECKS = {"A": "$HOME/loom-decks/inkling-apu-pool64.json",
         "B": "$HOME/loom-decks/inkling-apu-pool64-spanl1lds.json"}
MEM = "64gib"

# --- pre-registered measurement spec (PLAN.md is the prose version of these) -----------
CONTEXT = 196608
L2_MAX_TOKENS = 256
L2_TEMP = 0.0
DEPTHS = [
    ("2k", 2000, (1900, 2100), [31, 32, 33, 34]),
    ("32k", 32000, (31500, 32500), [41, 42, 43, 44]),
    ("180k", 180000, (179500, 180500), [51, 52, 53, 54]),
]
NEEDLE_SENT = "The needle is GOLDEN-HERON-4471.\n"
NEEDLE_Q = "\nWhat was the needle? Reply with exactly the needle string and nothing else."
NEEDLE_WANT = "GOLDEN-HERON-4471"
ARITH_Q = "\nIgnore the log. What is 17 x 23? Reply with only the number."
ARITH_WANT = "391"
SOAK_MAX_TOKENS = 512
SOAK_TEMP = 1.0
SOAK_TARGET = 191996
SOAK_SEEDS = [11, 12, 13, 14]
REQUEST_TIMEOUT_S = 1800
CPTS_PRIOR = 2.7549  # chars/token on this box+model (apu192k bisection); fit probes refine it


def now_utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def log(msg):
    print("[%s] %s" % (now_utc(), msg), flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def expand(p):
    return p.replace("$HOME", os.path.expanduser("~"))


def http_json(path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def tokenize(text, model):
    return len(http_json("/tokenize", {"model": model, "content": text}, timeout=1800)["tokens"])


# ---------------------------------------------------------------- prompt building
def load_prompt_for(path):
    spec = importlib.util.spec_from_file_location("harness_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prompt_for


def fit(model, builder, key, target, max_tokens, context, probes, band=None):
    """Size builder(chars) so the MEASURED token count is the largest value <= target the
    builder can produce. Same spirit as burstn.py's Measurer; every probe is recorded.

    The pool64 builder is LINE-granular (~57-char lines, ~25-token jumps: dropping 2 chars
    from the budget can drop a whole line), so the step size is floored at 64 chars and the
    loop stops as soon as the best under-value and best over-value are one line apart
    (no builder value exists between them). Acceptance: if `band=(lo,hi)` is given (the
    pre-registered L2 criterion, PLAN.md) the landing must be inside the band; otherwise
    within max(16, 0.2% of target) below target (the soak criterion)."""
    cap = context - max_tokens
    chars = min(int(round(target * CPTS_PRIOR)), int(cap * CPTS_PRIOR))
    tol = max(4, int(target * 0.0005))
    best, best_text, seen, best_over = None, None, set(), None
    for _ in range(14):
        text = builder(chars)
        rec = {"key": key, "chars": chars, "tokens": tokenize(text, model),
               "sha256": sha256_text(text)}
        probes.append(rec)
        seen.add(chars)
        if rec["tokens"] <= min(target, cap):
            if best is None or rec["tokens"] > best["tokens"]:
                best, best_text = rec, text
            if target - rec["tokens"] <= tol:
                break
            # quantization gap: an over-value within one line of ours -> nothing between
            if best_over is not None and best_over["tokens"] - rec["tokens"] <= 32:
                break
            nxt = min(int(cap * CPTS_PRIOR),
                      chars + max(64, int((target - rec["tokens"]) * CPTS_PRIOR)))
        else:
            if best_over is None or rec["tokens"] < best_over["tokens"]:
                best_over = rec
            if best is not None and rec["tokens"] - best["tokens"] <= 32:
                break
            cpts = chars / float(rec["tokens"])
            nxt = max(1, chars - max(64, int((rec["tokens"] - min(target, cap)) * cpts)))
        if nxt in seen:
            break
        chars = nxt
    if best is None:
        raise SystemExit("cannot fit %s: target %d under cap %d (probes %s)"
                         % (key, target, cap, json.dumps(probes)))
    if band is not None:
        ok = band[0] <= best["tokens"] <= band[1]
    else:
        ok = target - best["tokens"] <= max(16, int(target * 0.002))
    if not ok:
        raise SystemExit("fit for %s landed at %d (target %d, band %s)"
                         % (key, best["tokens"], target, band))
    return best, best_text


def build_l2_set(arm, driver_path=DRIVER_DEFAULT):
    """The 21-prompt set, pre-registered in PLAN.md. Returns (specs, probes) where specs is an
    ordered list of dicts: key, depth, kind, seed, builder (chars -> text), target."""
    prompt_for = load_prompt_for(driver_path)
    model = MODELS[arm]
    specs, probes = [], []
    for name, target, (lo, hi), seeds in DEPTHS:
        for i, seed in enumerate(seeds):
            specs.append({"key": "m%s-s%d" % (name, seed), "depth": name, "kind": "main",
                          "seed": seed, "target": target, "band": (lo, hi),
                          "builder": (lambda chars, s=seed: prompt_for(chars, s))})
        specs.append({"key": "n%s" % name, "depth": name, "kind": "needle", "seed": None,
                      "target": target, "band": (lo, hi),
                      "builder": (lambda chars: NEEDLE_SENT + prompt_for(chars, 61) + NEEDLE_Q)})
        specs.append({"key": "a%s" % name, "depth": name, "kind": "arith", "seed": None,
                      "target": target, "band": (lo, hi),
                      "builder": (lambda chars: prompt_for(chars, 71) + ARITH_Q)})
        # A-vs-A control: a second request with the FIRST main prompt's exact text
        specs.append({"key": "c%s" % name, "depth": name, "kind": "control",
                      "seed": seeds[0], "target": target, "band": (lo, hi),
                      "builder": (lambda chars, s=seeds[0]: prompt_for(chars, s)),
                      "reuse_key": "m%s-s%d" % (name, seeds[0])})
    # fit each distinct prompt (controls reuse their twin's text)
    texts, fitted = {}, []
    for sp in specs:
        if sp["kind"] == "control":
            continue
        rec, text = fit(model, sp["builder"], sp["key"], sp["target"], L2_MAX_TOKENS,
                        CONTEXT, probes, band=sp["band"])
        lo, hi = sp["band"]
        if not (lo <= rec["tokens"] <= hi):
            raise SystemExit("prompt %s measured %d tokens, outside band (%d,%d)"
                             % (sp["key"], rec["tokens"], lo, hi))
        texts[sp["key"]] = text
        fitted.append({"key": sp["key"], "depth": sp["depth"], "kind": sp["kind"],
                       "seed": sp["seed"], "target": sp["target"], "chars": rec["chars"],
                       "tokens": rec["tokens"], "sha256": rec["sha256"],
                       "measured_tokens": rec["tokens"]})
    for sp in specs:
        if sp["kind"] == "control":
            rk = sp["reuse_key"]
            sp["text"] = texts[rk]
            sp["text_sha256"] = sha256_text(sp["text"])
            sp["tokens"] = next(f["tokens"] for f in fitted if f["key"] == rk)
        else:
            sp["text"] = texts[sp["key"]]
            sp["text_sha256"] = sha256_text(sp["text"])
            sp["tokens"] = next(f["tokens"] for f in fitted if f["key"] == sp["key"])
    return specs, fitted, probes


# ---------------------------------------------------------------- one request
def chat_text(model, prompt, max_tokens, sess, temperature=L2_TEMP):
    """One streaming chat completion with FULL text capture (content + reasoning channels)."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True}}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": sess})
    t0 = time.time()
    first, n, usage, finish = None, 0, None, None
    content, reasoning = [], []
    try:
        for raw in urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S):
            s = raw.decode("utf-8", "replace").strip()
            if not s.startswith("data:"):
                continue
            pl = s[5:].strip()
            if pl == "[DONE]":
                break
            try:
                d = json.loads(pl)
            except Exception:  # noqa: BLE001 - a partial line is not a result
                continue
            ch = (d.get("choices") or [{}])[0]
            dl = ch.get("delta") or {}
            c, r = dl.get("content"), dl.get("reasoning_content")
            if c:
                content.append(c)
            if r:
                reasoning.append(r)
            if c or r:
                if first is None:
                    first = time.time()
                n += 1
            finish = ch.get("finish_reason") or finish
            if d.get("usage"):
                u = d["usage"]
                usage = {"prompt": u.get("prompt_tokens"),
                         "completion": u.get("completion_tokens"),
                         "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
        t1 = time.time()
        ct, rt = "".join(content), "".join(reasoning)
        return {"ok": True, "session": sess, "ttft": round((first or t1) - t0, 3),
                "gen_s": round(t1 - (first or t1), 3), "chunks": n, "finish": finish,
                "usage": usage, "wall": round(t1 - t0, 3), "content": ct, "reasoning": rt,
                "output_sha256": sha256_text(ct + "\n===REASONING===\n" + rt)}
    except Exception as exc:  # noqa: BLE001 - a refused request is a result, not a crash
        t1 = time.time()
        body_txt = ""
        if hasattr(exc, "read"):
            try:
                body_txt = exc.read().decode("utf-8", "replace")[:600]
            except Exception:  # noqa: BLE001
                body_txt = ""
        return {"ok": False, "session": sess, "ttft": None, "gen_s": None, "chunks": n,
                "finish": finish, "usage": None, "wall": round(t1 - t0, 3),
                "content": "".join(content), "reasoning": "".join(reasoning),
                "output_sha256": None,
                "error": "%s: %s%s" % (type(exc).__name__, str(exc)[:400],
                                       " body=" + body_txt if body_txt else "")}


def probe_391(model):
    body = {"model": model,
            "messages": [{"role": "user",
                          "content": "What is 17 x 23? Reply with only the number."}],
            "max_tokens": 64, "temperature": 0.0, "stream": False}
    d = http_json("/v1/chat/completions", body, timeout=600)
    return ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


# ---------------------------------------------------------------- box state
def unit_execstart(unit_path=SERVE_UNIT):
    with open(unit_path) as fh:
        for line in fh:
            if line.startswith("ExecStart="):
                return line.rstrip("\n")
    raise SystemExit("no ExecStart in %s" % unit_path)


def readback():
    """What the live unit actually serves: deck, package, and the sha256 of program/llm.loom."""
    ex = unit_execstart()
    m = re.search(r"--model=(\S+)", ex)
    mem = re.search(r"--memory_bytes=(\S+)", ex)
    if not m:
        raise SystemExit("no --model in the serve unit ExecStart: %s" % ex)
    deck_path = m.group(1)
    deck = json.load(open(deck_path))
    model_path = expand(deck["model"]["path"])
    pkg = os.path.dirname(model_path)
    prog = os.path.join(pkg, "program", "llm.loom")
    return {"deck_path": deck_path, "deck_sha256": sha256_file(deck_path),
            "model_json": model_path, "package": pkg,
            "program_sha256": sha256_file(prog),
            "program_size": os.path.getsize(prog),
            "memory_bytes": mem.group(1) if mem else None,
            "execstart_has_device_profiling": "--device_profiling" in ex}


def device_holders():
    out = subprocess.run(["fuser", "-v", "/dev/kfd"], capture_output=True, text=True)
    pids, seen = [], set()
    for tok in (out.stdout or "").split():
        if tok.strip().isdigit() and int(tok) not in seen:
            seen.add(int(tok))
            pids.append(int(tok))
    holders = []
    for pid in pids:
        cmd = None
        try:
            with open("/proc/%d/comm" % pid) as fh:
                cmd = fh.read().strip()
        except OSError:
            pass
        holders.append({"pid": pid, "cmd": cmd})
    main_pid = subprocess.run(["systemctl", "show", "-p", "MainPID", "--value", "loom-serve-apu"],
                              capture_output=True, text=True).stdout.strip()
    return holders, main_pid


def units_active():
    return subprocess.run(["systemctl", "is-active", "loom-serve-apu", "loom-pool-guard-apu"],
                          capture_output=True, text=True).stdout.split()


def dmesg_faults():
    out = subprocess.run(["sudo", "-n", "dmesg"], capture_output=True, text=True)
    lines = [l for l in out.stdout.splitlines()
             if re.search(r"page fault|GCVM|oom", l, re.IGNORECASE)]
    return {"count": len(lines), "last": lines[-1][:300] if lines else None}


def journal_errors(since_epoch):
    out = subprocess.run(["sudo", "-n", "journalctl", "-u", "loom-serve-apu",
                          "--since", "@%d" % since_epoch, "--no-pager", "-q"],
                         capture_output=True, text=True)
    lines = [l for l in out.stdout.splitlines()
             if re.search(r"fault|error|fail|cannot|panic|gcvm", l, re.IGNORECASE)]
    return {"count": len(lines), "samples": [l[:300] for l in lines[:5]]}


def pool_status():
    try:
        doc = http_json("/v1/status", timeout=20)
        models = doc.get("data", [])
        reg = [(m.get("id"), (m.get("loom") or {}).get("registration"),
                (m.get("loom") or {}).get("compilation", {}).get("errors"),
                m.get("context_length")) for m in models]
        pools = (((doc.get("server") or {}).get("resources") or {}).get("pools")) or []
        r = pools[0].get("memory", {}).get("retained", {}) if pools else {}
        srv = (doc.get("server") or {})
        act = None
        for k in ("active_requests",):
            act = srv.get(k)
        return {"models": reg,
                "pool": {k: r.get(k) for k in ("limit_bytes", "committed_bytes",
                                               "cached_bytes", "peak_bytes", "reserved_bytes")},
                "active_requests": act}
    except Exception as exc:  # noqa: BLE001
        return {"error": repr(exc)[:200]}


def record(rec, path=None):
    os.makedirs(DATA, exist_ok=True)
    with open(path or os.path.join(DATA, "records.jsonl"), "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


def baseline():
    p = os.path.join(DATA, "baseline.json")
    if os.path.exists(p):
        return json.load(open(p))
    b = {"utc": now_utc(), "epoch": int(time.time()), "dmesg": dmesg_faults(),
         "journal_since_00": journal_errors(int(time.time()))}
    json.dump(b, open(p, "w"))
    log("baseline recorded: dmesg faults %s, journal errors since 00:00 %d"
        % (b["dmesg"]["count"], b["journal_since_00"]["count"]))
    return b


# ---------------------------------------------------------------- phases
def phase_baseline(args):
    baseline()
    return 0


def phase_preflight(args):
    expect, want = args.expect, EXPECT[args.expect]
    checks = {"phase": "preflight", "expect": expect, "utc": now_utc()}
    checks["hostname"] = subprocess.run(["hostname"], capture_output=True,
                                        text=True).stdout.strip()
    checks["units_active"] = units_active()
    ex = unit_execstart()
    checks["serve_has_device_profiling"] = "--device_profiling" in ex
    rb = readback()
    checks["readback"] = rb
    holders, main_pid = device_holders()
    checks["device_holders"] = holders
    checks["serve_main_pid"] = main_pid
    try:
        checks["readyz"] = urllib.request.urlopen(URL + "/readyz", timeout=10).status
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = repr(exc)[:120]
    st = pool_status()
    checks["pool_status"] = st
    try:
        checks["models_list"] = len(http_json("/v1/models", timeout=20).get("data", []))
    except Exception as exc:  # noqa: BLE001
        checks["models_list"] = repr(exc)[:120]
    mi = {}
    with open("/proc/meminfo") as fh:
        for line in fh:
            k, v = line.split(":", 1)
            if k in ("MemTotal", "MemAvailable"):
                mi[k] = int(v.strip().split()[0])
    checks["meminfo_kb"] = mi
    mrow = next((m for m in st.get("models", []) if m[0] == MODELS[expect]), None)
    checks["model_listed"] = mrow is not None
    checks["registration"] = mrow[1] if mrow else None
    checks["compile_errors"] = mrow[2] if mrow else None
    checks["context_length"] = mrow[3] if mrow else None
    ok = (checks["hostname"] == "strix-play"
          and checks["units_active"] == ["active", "active"]
          and not checks["serve_has_device_profiling"]
          and rb["program_sha256"] == want
          and rb["memory_bytes"] == MEM
          and checks.get("readyz") == 200
          and checks["registration"] == "ready"
          and checks["compile_errors"] == 0
          and checks["context_length"] == CONTEXT
          and checks["models_list"] >= 1
          and len(holders) == 1 and holders[0]["cmd"] == "loom-serve"
          and str(holders[0]["pid"]) == str(main_pid)
          and mi.get("MemAvailable", 0) > 40 * 1024 ** 2)
    checks["pass"] = ok
    record(checks)
    log("preflight[%s]: %s (program %s, reg=%s, readyz=%s)"
        % (expect, "PASS" if ok else "FAIL", rb["program_sha256"][:16],
           checks["registration"], checks["readyz"]))
    return 0 if ok else 1


def phase_smoke(args):
    """Plumbing check on the CURRENT arm (no arm assumption: uses the live read-back)."""
    rb = readback()
    model = next((m for m in (pool_status().get("models") or []) if m[1] == "ready"), None)
    if not model:
        log("smoke: no ready model")
        return 1
    model_id = model[0]
    checks = {"phase": "smoke", "utc": now_utc(), "program": rb["program_sha256"],
              "model": model_id}
    t0 = time.time()
    n100k = tokenize("x " * 50000, model_id)  # ~100k tokens of junk, timing only
    checks["tokenize_100k"] = {"tokens": n100k, "wall_s": round(time.time() - t0, 2)}
    a = probe_391(model_id)
    checks["probe_391"] = {"answer": a[:120], "ok": "391" in a}
    prompt_for = load_prompt_for(DRIVER_DEFAULT)
    p = prompt_for(4000, 901)
    r = chat_text(model_id, p, 64, "l2smoke", L2_TEMP)
    checks["greedy_capture"] = {"ok": r["ok"], "finish": r["finish"],
                                "content_len": len(r["content"]),
                                "reasoning_len": len(r["reasoning"]),
                                "chunks": r["chunks"], "error": r.get("error")}
    ok = (checks["probe_391"]["ok"] and checks["greedy_capture"]["ok"]
          and (checks["greedy_capture"]["content_len"]
               + checks["greedy_capture"]["reasoning_len"]) > 0)
    checks["pass"] = ok
    record(checks)
    log("smoke: %s %s" % ("PASS" if ok else "FAIL", json.dumps(checks, default=str)[:400]))
    return 0 if ok else 1


def phase_run(args):
    arm = args.arm
    model = MODELS[arm]
    want = EXPECT[arm]
    specs, fitted, probes = build_l2_set(arm)
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "prompts-%s.json" % arm), "w") as fh:
        json.dump({"arm": arm, "model": model, "fitted_utc": now_utc(),
                   "max_tokens": L2_MAX_TOKENS, "temperature": L2_TEMP,
                   "context_capacity": CONTEXT, "driver": DRIVER_DEFAULT,
                   "specs": [{k: v for k, v in s.items() if k != "builder"} for s in specs],
                   "fitted": fitted, "all_measurements": probes}, fh)
    out_path = os.path.join(DATA, "l2-%s.jsonl" % arm)
    done_keys = set()
    if os.path.exists(out_path):
        for line in open(out_path):
            r = json.loads(line)
            if r.get("ok"):
                done_keys.add(r["key"])
    n = 0
    for i, sp in enumerate(specs):
        if sp["key"] in done_keys:
            log("%s: %s already done, skipping" % (arm, sp["key"]))
            continue
        live = sha256_file(os.path.join(readback()["package"], "program", "llm.loom"))
        if live != want:
            record({"rec": "run", "arm": arm, "key": sp["key"], "ok": False,
                    "error": "live program sha %s != expected %s before request" % (live[:16], want[:16])})
            log("%s: FATAL live sha drift before %s (%s)" % (arm, sp["key"], live[:16]))
            return 1
        sess = "l2%s-%s" % (arm, sp["key"])
        log("%s [%d/%d]: %s depth=%s kind=%s tokens=%d"
            % (arm, i + 1, len(specs), sp["key"], sp["depth"], sp["kind"], sp["tokens"]))
        t0 = time.time()
        r = chat_text(model, sp["text"], L2_MAX_TOKENS, sess, L2_TEMP)
        rec = {"rec": "run", "arm": arm, "key": sp["key"], "depth": sp["depth"],
               "kind": sp["kind"], "seed": sp["seed"], "model": model, "utc": now_utc(),
               "program_sha256_live": live, "text_sha256": sp["text_sha256"],
               "text_tokens": sp["tokens"], "max_tokens": L2_MAX_TOKENS,
               "temperature": L2_TEMP,
               **{k: r[k] for k in ("ok", "ttft", "gen_s", "chunks", "finish", "usage",
                                    "wall", "output_sha256")},
               "content": r["content"], "reasoning": r["reasoning"],
               "error": r.get("error")}
        # standing-probe correctness, evaluated per arm
        if r["ok"]:
            if sp["kind"] == "needle":
                rec["probe"] = {"want": NEEDLE_WANT,
                                "in_content": NEEDLE_WANT in r["content"],
                                "in_reasoning": NEEDLE_WANT in r["reasoning"],
                                "content_head": r["content"][:200]}
                rec["probe_ok"] = rec["probe"]["in_content"] or rec["probe"]["in_reasoning"]
            elif sp["kind"] == "arith":
                in_c = re.search(r"(?<!\d)391(?!\d)", r["content"]) is not None
                in_r = re.search(r"(?<!\d)391(?!\d)", r["reasoning"]) is not None
                rec["probe"] = {"want": ARITH_WANT, "in_content": in_c,
                                "in_reasoning": in_r, "content_head": r["content"][:200]}
                rec["probe_ok"] = in_c or in_r
        with open(out_path, "a") as fh:
            fh.write(json.dumps(rec) + "\n")
        if not r["ok"]:
            log("%s: %s FAILED: %s" % (arm, sp["key"], (r.get("error") or "")[:200]))
            return 1
        log("%s: %s ok finish=%s ttft=%.1f gen=%.1f chunks=%d cached=%s outlen=%d"
            % (arm, sp["key"], r["finish"], r["ttft"] or -1, r["gen_s"] or -1, r["chunks"],
               (r["usage"] or {}).get("cached"), len(r["content"]) + len(r["reasoning"])))
        n += 1
    log("%s: %d new requests sent" % (arm, n))
    return 0


def _first_divergence(a, b):
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    if i >= n and len(a) == len(b):
        return None
    return {"char_index": i,
            "a_cont": a[i:i + 200], "b_cont": b[i:i + 200],
            "a_len": len(a), "b_len": len(b)}


def phase_diff(args):
    a_path, b_path = (os.path.join(DATA, "l2-%s.jsonl" % a) for a in "AB")
    rows_a = [json.loads(l) for l in open(a_path)]
    rows_b = [json.loads(l) for l in open(b_path)]
    a = {r["key"]: r for r in rows_a if r.get("rec") == "run"}
    b = {r["key"]: r for r in rows_b if r.get("rec") == "run"}
    keys = [s for s in a.keys()]  # insertion order = plan order
    missing = [k for k in keys if k not in b]
    # token positions use the LIVE service's tokenizer (the window proved both arms' tokenizers
    # identical via prompt sha identity); the diff can run while either arm is live
    model_for_tok = None
    try:
        for m in pool_status().get("models", []):
            if m[1] == "ready":
                model_for_tok = m[0]
                break
    except Exception:  # noqa: BLE001
        pass
    if model_for_tok is None:
        model_for_tok = MODELS["A"]
    out = []
    all_match, prompt_identity = True, True
    for k in keys:
        ra, rb_ = a[k], b.get(k)
        row = {"key": k, "depth": ra["depth"], "kind": ra["kind"],
               "prompt_sha_A": ra["text_sha256"], "prompt_sha_B": rb_["text_sha256"] if rb_ else None,
               "prompt_identity": bool(rb_) and ra["text_sha256"] == rb_["text_sha256"]}
        if not row["prompt_identity"]:
            prompt_identity = False
        if not rb_:
            row.update({"match": False, "reason": "missing on arm B"})
            all_match = False
            out.append(row)
            continue
        same_c = ra["content"] == rb_["content"]
        same_r = ra["reasoning"] == rb_["reasoning"]
        same = same_c and same_r and ra["output_sha256"] == rb_["output_sha256"]
        row.update({"out_sha_A": ra["output_sha256"], "out_sha_B": rb_["output_sha256"],
                    "content_match": same_c, "reasoning_match": same_r, "match": same,
                    "a_tokens": (ra["usage"] or {}).get("completion"),
                    "b_tokens": (rb_["usage"] or {}).get("completion")})
        if not same:
            all_match = False
            row["divergence"] = {}
            for ch in ("content", "reasoning"):
                if not (ra[ch] == rb_[ch]):
                    d = _first_divergence(ra[ch], rb_[ch])
                    # token position of the first divergence: the server's own tokenizer
                    # counts the common prefix (both arms' tokenizers are identical - the
                    # window verified prompt sha identity across arms)
                    d["common_prefix_tokens"] = (tokenize(ra[ch][:d["char_index"]], model_for_tok)
                                                 if d else None)
                    row["divergence"][ch] = d
        if ra.get("probe_ok") is not None:
            row["probe_A"] = ra.get("probe_ok")
            row["probe_B"] = rb_.get("probe_ok")
        out.append(row)
    doc = {"utc": now_utc(), "prompts": len(keys), "all_match": all_match,
           "prompt_identity": prompt_identity, "missing_on_B": missing,
           "exact_match_count": sum(1 for r in out if r.get("match")),
           "main_rows": [r for r in out if r["kind"] in ("main", "needle", "arith")],
           "control_rows": [r for r in out if r["kind"] == "control"],
           "verdict": "CLEAN" if (all_match and prompt_identity and not missing) else "NOT-CLEAN"}
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "L2-DIFF.json"), "w") as fh:
        json.dump(doc, fh, indent=1)
    lines = ["L2 token-identity diff (greedy, max_tokens %d, temp %.1f)" % (L2_MAX_TOKENS, L2_TEMP),
             "prompts=%d exact_match=%d/%d prompt_identity=%s verdict=%s"
             % (doc["prompts"], doc["exact_match_count"], len(keys), prompt_identity, doc["verdict"]),
             "", "%-12s %-5s %-8s %-40s %-40s %s" % ("key", "depth", "kind",
                                                     "A out sha256", "B out sha256", "match"),
             "-" * 112]
    for r in out:
        lines.append("%-12s %-5s %-8s %-40s %-40s %s%s" % (
            r["key"], r["depth"], r["kind"],
            (r.get("out_sha_A") or "-")[:40], (r.get("out_sha_B") or "-")[:40],
            "MATCH" if r.get("match") else "MISMATCH",
            "" if r["kind"] != "control" else "  [A-vs-A control]"))
        for ch, d in (r.get("divergence") or {}).items():
            lines.append("    %s: first divergence at char %d (~token %s)"
                         % (ch, d["char_index"], d.get("common_prefix_tokens")))
            lines.append("      A: %r" % d["a_cont"][:200])
            lines.append("      B: %r" % d["b_cont"][:200])
    with open(os.path.join(DATA, "L2-DIFF.txt"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if doc["verdict"] == "CLEAN" else 1


class Sampler(threading.Thread):
    def __init__(self, model, path, interval=5.0):
        super().__init__(daemon=True)
        self.model, self.path, self.interval = model, path, interval
        self.stop = threading.Event()
        self.min_mem_kb = None
        self.max_committed = self.max_cached = self.max_peak = None
        self.regs = set()
        self.n = 0

    def run(self):
        with open(self.path, "w") as fh:
            fh.write("ts,mem_available_kb,pool_committed,pool_cached,pool_peak,registrations\n")
            while not self.stop.is_set():
                try:
                    mi = {}
                    with open("/proc/meminfo") as f2:
                        for line in f2:
                            k, v = line.split(":", 1)
                            if k == "MemAvailable":
                                mi[k] = int(v.strip().split()[0])
                    p = pool_status()
                    self.n += 1
                    if mi:
                        self.min_mem_kb = min(self.min_mem_kb, mi["MemAvailable"]) \
                            if self.min_mem_kb is not None else mi["MemAvailable"]
                    for key, attr in (("committed_bytes", "max_committed"),
                                      ("cached_bytes", "max_cached"),
                                      ("peak_bytes", "max_peak")):
                        v = ((p.get("pool") or {}).get(key))
                        if v is not None:
                            cur = getattr(self, attr)
                            setattr(self, attr, v if cur is None else max(cur, v))
                    for m in p.get("models", []):
                        self.regs.add(str(m[1]))
                    fh.write("%d,%s,%s,%s,%s,%s\n" % (
                        int(time.time()), mi.get("MemAvailable"),
                        (p.get("pool") or {}).get("committed_bytes"),
                        (p.get("pool") or {}).get("cached_bytes"),
                        (p.get("pool") or {}).get("peak_bytes"),
                        "|".join(sorted(str(m[1]) for m in p.get("models", [])))))
                    fh.flush()
                except Exception:  # noqa: BLE001 - sampling must never kill the run
                    pass
                self.stop.wait(self.interval)

    def finish(self):
        self.stop.set()
        self.join(timeout=self.interval + 15)
        return {"samples": self.n, "min_mem_available_kb": self.min_mem_kb,
                "max_pool_committed": self.max_committed, "max_pool_cached": self.max_cached,
                "max_pool_peak": self.max_peak, "registrations_seen": sorted(self.regs)}


def _soak_prompts(model):
    """The four 191,996-token pool64 prompts (seeds 11..14): reuse the spanl1 window's fitted
    set when it is present and sha-verified, otherwise fit fresh."""
    if os.path.exists(SPANWIN_PROMPTS):
        d = json.load(open(SPANWIN_PROMPTS))
        ok = all(sha256_text(s["text"]) == s["sha256"] and s["seed"] in SOAK_SEEDS
                 for s in d["sessions"]) and len(d["sessions"]) == 4
        if ok:
            return [(s["text"], s["sha256"], s["tokens"], s["seed"], "spanl1-window")
                    for s in d["sessions"]]
    prompt_for = load_prompt_for(DRIVER_DEFAULT)
    probes = []
    out = []
    for seed in SOAK_SEEDS:
        rec, text = fit(model, (lambda chars, s=seed: prompt_for(chars, s)),
                        "soak-s%d" % seed, SOAK_TARGET, SOAK_MAX_TOKENS, CONTEXT, probes)
        out.append((text, rec["sha256"], rec["tokens"], seed, "fitted-fresh"))
    return out


def phase_soak(args):
    if args.expect not in EXPECT:
        raise SystemExit("--expect required")
    rb = readback()
    if rb["program_sha256"] != EXPECT[args.expect]:
        log("soak: live program %s is not arm %s — refusing" % (rb["program_sha256"][:16], args.expect))
        return 1
    model = MODELS[args.expect]
    start_epoch = int(time.time())
    base = dmesg_faults()
    os.makedirs(DATA, exist_ok=True)
    prompts = _soak_prompts(model)
    log("soak: %d prompts %s (source %s)" % (len(prompts), [p[2] for p in prompts], prompts[0][4]))
    doc = {"phase": "soak", "arm": args.expect, "program": rb["program_sha256"],
           "start_utc": now_utc(), "start_epoch": start_epoch, "model": model,
           "max_tokens": SOAK_MAX_TOKENS, "temperature": SOAK_TEMP,
           "prompts": [{"sha256": p[1], "tokens": p[2], "seed": p[3], "source": p[4]} for p in prompts]}
    rounds = []
    for ri in (1, 2):
        rows = []
        sampler = Sampler(model, os.path.join(DATA, "soak-samples-r%d.csv" % ri))
        before = pool_status()
        t0 = time.time()
        sampler.start()
        with cf.ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(chat_text, model, p[0], SOAK_MAX_TOKENS,
                              "soak%s-r%d-s%d" % (args.expect, ri, p[3]), SOAK_TEMP): p[3]
                    for p in prompts}
            for fut in cf.as_completed(futs):
                r = fut.result()
                r.pop("content", None)
                r.pop("reasoning", None)
                r["seed"] = futs[fut]
                rows.append(r)
        wall = time.time() - t0
        sampler.finish()
        after = pool_status()
        rows.sort(key=lambda r: r["seed"])
        ok = all(r["ok"] and r["finish"] in ("stop", "length")
                 and len(r.get("content", "") + r.get("reasoning", "")) > 0 for r in rows)
        rd = {"round": ri, "wall_s": round(wall, 2), "ok": ok,
              "requests_ok": sum(1 for r in rows if r["ok"]),
              "requests": [{k: r.get(k) for k in ("session", "ok", "ttft", "gen_s", "chunks",
                                                  "finish", "usage", "wall", "error")}
                           for r in rows],
              "pool_before": before, "pool_after": after,
              "sampler": sampler.finish()}
        rounds.append(rd)
        record({"rec": "soak-round", "round": ri, "arm": args.expect, "utc": now_utc(), **rd})
        log("soak round %d: %s wall=%.1fs pool committed before/after %s/%s GiB"
            % (ri, "OK" if ok else "FAIL", wall,
               round(before["pool"]["committed_bytes"] / 2 ** 30, 3),
               round(after["pool"]["committed_bytes"] / 2 ** 30, 3)))
    doc["rounds"] = rounds
    # fault deltas since soak start
    dmesg_now = dmesg_faults()
    doc["dmesg"] = {"baseline_count": base["count"], "now_count": dmesg_now["count"],
                    "new": dmesg_now["count"] - base["count"], "last": dmesg_now["last"]}
    doc["journal_since_soak_start"] = journal_errors(start_epoch)
    a = probe_391(model)
    doc["probe_391_after"] = {"answer": a[:120], "ok": "391" in a}
    units = units_active()
    doc["units_active"] = units
    doc["registration_all"] = sorted(set(str(m[1]) for rd in rounds
                                         for m in (rd["pool_before"]["models"] + rd["pool_after"]["models"])))
    # verdict against the pre-registered soak criteria (PLAN.md S1-S6)
    c = []
    c.append(("S1", all(rd["requests_ok"] == 4 for rd in rounds)))
    c.append(("S2", all("ready" in str(m) for rd in rounds for m in
                        (rd["pool_before"]["models"] + rd["pool_after"]["models"]))
              and all(m[2] == 0 for rd in rounds for m in
                      (rd["pool_before"]["models"] + rd["pool_after"]["models"]))))
    c.append(("S3", doc["dmesg"]["new"] == 0 and doc["journal_since_soak_start"]["count"] == 0))
    peaks = [rd["sampler"]["max_pool_committed"] or rd["pool_after"]["pool"]["committed_bytes"]
             for rd in rounds]
    peak_gib = max(peaks) / 2 ** 30
    c.append(("S4", 36.0 <= peak_gib <= 38.12))
    c.append(("S5", doc["probe_391_after"]["ok"]))
    c.append(("S6", rounds[1]["requests"][0]["ttft"] is not None
              and all(r["ttft"] <= 120 for r in rounds[1]["requests"] if r["ok"])
              and units == ["active", "active"]))
    doc["criteria"] = {"%s" % n: v for n, v in c}
    doc["pool_peak_gib"] = round(peak_gib, 3)
    doc["pass"] = all(v for _, v in c)
    with open(os.path.join(DATA, "soak.json"), "w") as fh:
        json.dump(doc, fh, indent=1)
    record(doc)
    log("soak: %s peak_pool=%.3f GiB dmesg_new=%d journal_errors=%d"
        % ("PASS" if doc["pass"] else "FAIL", peak_gib, doc["dmesg"]["new"],
           doc["journal_since_soak_start"]["count"]))
    return 0 if doc["pass"] else 1


def phase_verify(args):
    expect, want = args.expect, EXPECT[args.expect]
    checks = {"phase": "verify", "expect": expect, "utc": now_utc()}
    rb = readback()
    checks["program_sha256"] = rb["program_sha256"]
    checks["program_size"] = rb["program_size"]
    checks["deck_sha256"] = rb["deck_sha256"]
    checks["memory_bytes"] = rb["memory_bytes"]
    checks["units_active"] = units_active()
    try:
        checks["readyz"] = urllib.request.urlopen(URL + "/readyz", timeout=10).status
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = repr(exc)[:120]
    st = pool_status()
    checks["pool"] = st.get("pool")
    mrow = next((m for m in st.get("models", []) if m[0] == MODELS[expect]), None)
    checks["model_listed"] = mrow is not None
    checks["registration"] = mrow[1] if mrow else None
    checks["compile_errors"] = mrow[2] if mrow else None
    checks["context_length"] = mrow[3] if mrow else None
    try:
        checks["models_list"] = len(http_json("/v1/models", timeout=20).get("data", []))
    except Exception as exc:  # noqa: BLE001
        checks["models_list"] = repr(exc)[:120]
    try:
        answer = probe_391(MODELS[expect])
        checks["probe_17x23"] = answer[:120]
        checks["probe_391"] = "391" in answer
    except Exception as exc:  # noqa: BLE001
        checks["probe_17x23"] = repr(exc)[:200]
        checks["probe_391"] = False
    holders, main_pid = device_holders()
    checks["device_holders"] = holders
    checks["serve_main_pid"] = main_pid
    checks["device_held_only_by_unit"] = (len(holders) == 1
                                          and holders[0]["cmd"] == "loom-serve"
                                          and str(holders[0]["pid"]) == str(main_pid))
    ok = (checks["program_sha256"] == want
          and (expect != "B" or checks["program_size"] == SIZE_B)
          and checks["registration"] == "ready"
          and checks["compile_errors"] == 0
          and checks["model_listed"] is True
          and checks["readyz"] == 200
          and checks["probe_391"] is True
          and checks["units_active"] == ["active", "active"]
          and checks["device_held_only_by_unit"] is True
          and checks["memory_bytes"] == MEM)
    checks["pass"] = ok
    record(checks)
    log("verify[%s]: %s\n  program=%s size=%s reg=%s 391=%s readyz=%s holders=%s main_pid=%s"
        % (expect, "PASS" if ok else "FAIL", checks["program_sha256"], checks["program_size"],
           checks["registration"], checks["probe_391"], checks["readyz"],
           checks["device_holders"], checks["serve_main_pid"]))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--phase", required=True,
                    choices=["baseline", "preflight", "smoke", "run", "diff", "soak", "verify"])
    ap.add_argument("--arm", choices=["A", "B"])
    ap.add_argument("--expect", choices=["A", "B"])
    args = ap.parse_args()
    if args.phase in ("preflight", "soak", "verify") and not args.expect:
        raise SystemExit("--expect required for %s" % args.phase)
    if args.phase == "run" and not args.arm:
        raise SystemExit("--arm required for run")
    fn = {"baseline": phase_baseline, "preflight": phase_preflight, "smoke": phase_smoke,
          "run": phase_run, "diff": phase_diff, "soak": phase_soak,
          "verify": phase_verify}[args.phase]
    return fn(args)


if __name__ == "__main__":
    sys.exit(main())
