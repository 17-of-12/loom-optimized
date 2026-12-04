#!/usr/bin/env python3
"""det.py — deciding-experiments driver for the >=32k greedy non-reproducibility (window
apu-determinism-20261203 on strix-play).

Protocol: PLAN.md (pre-registered before any graded request). This file EXECUTES that plan;
it decides nothing beyond the pre-registered rules R1-R5:

  baseline          record the dmesg/journal fault baseline (data/baseline.json)
  preflight --cap N refuse unless the box is in the expected state (host, both units, live
                    program sha read back from unit deck -> package -> program/llm.loom,
                    the deck's definition.prefix_cache_capacity == N, 64gib, no
                    device_profiling, readyz 200, registration ready, 0 compile errors,
                    ctx 196608, model listed, /dev/kfd held only by the unit, MemAvailable)
  makecap0          render $HOME/loom-decks/inkling-apu-pool64-cap0.json from the production
                    deck changing ONLY definition.prefix_cache_capacity to 0; verify the two
                    decks differ in exactly that one field; record both deck shas
  fit               fit the F45 family (seed 45) at 2k/8k/16k/32k via the server's own
                    POST /tokenize (PLAN.md bands); assert log-body prefix stability across
                    depths; data/prompts-fit.json
  smoke             S0 warmup (not graded): the 391 probe + one 2k greedy 64-token request
  metrics --label   snapshot /metrics to data/metrics-<label>.json (raw in .raw)
  run --set NAME    fire one pre-registered set (S-depth / S-cache8 / S-cache0 / S-replay /
                    S-order-alone / S-order-aside); greedy t=0, max_tokens 256, streaming
                    with usage; the live program sha is re-read before every request; every
                    row lands in data/requests.jsonl
  diff              recompute the determinism matrix + R1-R5 verdicts from
                    data/requests.jsonl only -> data/matrix.{json,txt}
  cost              compute the per-condition TTFT / throughput cost from requests.jsonl +
                    the bracketing metrics snapshots -> data/cost.json
  verify --expect A the final evidence block: program sha read-back, registration ready,
                    0 compile errors, readyz 200, a real 391 completion, both units active,
                    device held only by the unit's MainPID, pool state

Paths are relative to this file's directory (on the box: $HOME/apu-determinism-20261203).
The window runs on the box; this file is executed there, never elsewhere.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import copy
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
URL = "http://127.0.0.1:8402"
SERVE_UNIT = "/etc/systemd/system/loom-serve-apu.service"
GUARD_UNIT = "/etc/systemd/system/loom-pool-guard-apu.service"
DRIVER_DEFAULT = "/home/austinsr/apuprof/driver.py"
L2_PROMPTS = os.path.join(DATA, "prompts-A.json")   # the L2 window's fitted set (P31..P44)

SHA_A = "4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef"
MODEL = "inkling-apu-pool64"
PROD_DECK = "$HOME/loom-decks/inkling-apu-pool64.json"
CAP0_DECK = "$HOME/loom-decks/inkling-apu-pool64-cap0.json"
MEM = "64gib"
CONTEXT = 196608
MAX_TOKENS = 256
TEMP = 0.0
REQUEST_TIMEOUT_S = 600
CPTS_PRIOR = 2.7549  # chars/token on this box+model (apu192k bisection); fit probes refine it

# L2-window prompts reused byte-exact (key -> (l2 key, sha256 prefix checked in PLAN.md))
L2MAP = {"P41": ("m32k-s41", "43257ec0b6bb7521e3ff871ddff449d85954c487054fba84cb3025a058be61d1"),
         "P42": ("m32k-s42", "93c9955af6539dba"),
         "P43": ("m32k-s43", "76f45662d0b2dee3"),
         "P44": ("m32k-s44", "5cbed558a56c71ed"),
         "P31": ("m2k-s31", "4a5c194e84aecfa6"),
         "P32": ("m2k-s32", "928a57dcbc97132b"),
         "P33": ("m2k-s33", "0392c249c4a265e7"),
         "P34": ("m2k-s34", "d70fd245ec3063e2")}

# F45 family (seed 45): depth -> (target, band)
F45_DEPTH = [("2k", 2000, (1900, 2100)),
             ("8k", 8000, (7500, 8500)),
             ("16k", 16000, (15500, 16500)),
             ("32k", 32000, (31500, 32500))]
F45_SEED = 45
QUESTION = "\n\nIgnore the log. Count from 1 to 400 in words, one per line, nothing else."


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


def http_text(path, timeout=60):
    req = urllib.request.Request(URL + path)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def tokenize(text, timeout=1800):
    return len(http_json("/tokenize", {"model": MODEL, "content": text}, timeout=timeout)["tokens"])


def load_prompt_for(path):
    spec = importlib.util.spec_from_file_location("harness_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prompt_for


def fit(prompt_for, key, target, band, probes):
    """Size prompt_for(chars) so the MEASURED token count lands inside `band` (PLAN.md).
    Same spirit as the L2 window's fit: 64-char step floor, one-line quantization-gap early
    stop, visited-set guard. Every probe is recorded."""
    cap = CONTEXT - MAX_TOKENS
    chars = min(int(round(target * CPTS_PRIOR)), int(cap * CPTS_PRIOR))
    best, best_text, seen, best_over = None, None, set(), None
    for _ in range(14):
        text = prompt_for(chars)
        rec = {"key": key, "chars": chars, "tokens": tokenize(text), "sha256": sha256_text(text)}
        probes.append(rec)
        seen.add(chars)
        if rec["tokens"] <= min(target, cap):
            if best is None or rec["tokens"] > best["tokens"]:
                best, best_text = rec, text
            if band[1] >= rec["tokens"] and target - rec["tokens"] <= max(4, int(target * 0.0005)):
                break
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
    if not (band[0] <= best["tokens"] <= band[1]):
        raise SystemExit("fit for %s landed at %d, outside band %s"
                         % (key, best["tokens"], band))
    return best, best_text


# ---------------------------------------------------------------- one request
def chat_text(prompt, max_tokens, sess, temperature=TEMP):
    """One streaming chat completion with FULL text capture (content + reasoning channels)."""
    body = {"model": MODEL, "messages": [{"role": "user", "content": prompt}],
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
                "output_sha256": sha256_text(ct + "\n===REASONING===\n" + rt),
                "sha_content": sha256_text(ct), "sha_reasoning": sha256_text(rt)}
    except Exception as exc:  # noqa: BLE001 - a refused request is a result, not a crash
        t1 = time.time()
        body_txt = ""
        if hasattr(exc, "read"):
            try:
                body_txt = exc.read().decode("utf-8", "replace")[:600]
            except Exception:  # noqa: BLE001
                body_txt = ""
        ct, rt = "".join(content), "".join(reasoning)
        return {"ok": False, "session": sess, "ttft": None, "gen_s": None, "chunks": n,
                "finish": finish, "usage": None, "wall": round(t1 - t0, 3), "content": ct,
                "reasoning": rt, "output_sha256": None, "sha_content": sha256_text(ct),
                "sha_reasoning": sha256_text(rt),
                "error": "%s: %s%s" % (type(exc).__name__, str(exc)[:400],
                                       " body=" + body_txt if body_txt else "")}


def probe_391(timeout=600):
    body = {"model": MODEL,
            "messages": [{"role": "user",
                          "content": "What is 17 x 23? Reply with only the number."}],
            "max_tokens": 64, "temperature": 0.0, "stream": False}
    d = http_json("/v1/chat/completions", body, timeout=timeout)
    return ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


# ---------------------------------------------------------------- box state
def unit_execstart(unit_path=SERVE_UNIT):
    with open(unit_path) as fh:
        for line in fh:
            if line.startswith("ExecStart="):
                return line.rstrip("\n")
    raise SystemExit("no ExecStart in %s" % unit_path)


def readback():
    """What the live unit actually serves: deck, its prefix_cache_capacity, package, and the
    sha256 of program/llm.loom."""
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
            "prefix_cache_capacity": deck.get("definition", {}).get("prefix_cache_capacity"),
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
        models = [(m.get("id"), (m.get("loom") or {}).get("registration"),
                   (m.get("loom") or {}).get("compilation", {}).get("errors"),
                   m.get("context_length")) for m in doc.get("data", [])]
        pools = (((doc.get("server") or {}).get("resources") or {}).get("pools")) or []
        r = pools[0].get("memory", {}).get("retained", {}) if pools else {}
        return {"models": models,
                "pool": {k: r.get(k) for k in ("limit_bytes", "committed_bytes",
                                               "cached_bytes", "peak_bytes", "reserved_bytes")}}
    except Exception as exc:  # noqa: BLE001
        return {"error": repr(exc)[:200]}


def record(rec):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "records.jsonl"), "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


# ---------------------------------------------------------------- phases
def phase_baseline(args):
    p = os.path.join(DATA, "baseline.json")
    if os.path.exists(p):
        log("baseline already recorded: %s" % p)
        return 0
    b = {"utc": now_utc(), "epoch": int(time.time()), "dmesg": dmesg_faults(),
         "journal_since_00": journal_errors(int(time.time()))}
    json.dump(b, open(p, "w"))
    log("baseline recorded: dmesg faults %s, journal errors since 00:00 %d"
        % (b["dmesg"]["count"], b["journal_since_00"]["count"]))
    return 0


def _metrics_gauge(label_field, raw, field):
    for line in raw.splitlines():
        if line.startswith("loom_serve_model_observation{") and 'field="%s"' % field in line \
                and 'model="%s"' % MODEL in line:
            try:
                return float(line.rsplit(" ", 1)[1])
            except Exception:  # noqa: BLE001
                return None
    return None


def phase_preflight(args):
    want = SHA_A
    checks = {"phase": "preflight", "expect": "A", "cap": args.cap, "utc": now_utc()}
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
    mrow = next((m for m in st.get("models", []) if m[0] == MODEL), None)
    checks["model_listed"] = mrow is not None
    checks["registration"] = mrow[1] if mrow else None
    checks["compile_errors"] = mrow[2] if mrow else None
    checks["context_length"] = mrow[3] if mrow else None
    try:
        raw = http_text("/metrics", timeout=20)
        checks["prefix_cache_endpoints"] = _metrics_gauge("gauge", raw, "prefix_cache_endpoints")
        checks["incarnation"] = None
        m2 = re.search(r'loom_serve_model_observation\{[^}]*incarnation="(\d+)"', raw)
        checks["incarnation"] = m2.group(1) if m2 else None
    except Exception as exc:  # noqa: BLE001
        checks["prefix_cache_endpoints"] = repr(exc)[:120]
    ok = (checks["hostname"] == "strix-play"
          and checks["units_active"] == ["active", "active"]
          and not checks["serve_has_device_profiling"]
          and rb["program_sha256"] == want
          and rb["memory_bytes"] == MEM
          and rb["prefix_cache_capacity"] == args.cap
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
    log("preflight[cap=%s]: %s (program %s, deckcap=%s, reg=%s, readyz=%s, pce=%s)"
        % (args.cap, "PASS" if ok else "FAIL", rb["program_sha256"][:16],
           rb["prefix_cache_capacity"], checks["registration"], checks["readyz"],
           checks.get("prefix_cache_endpoints")))
    return 0 if ok else 1


def phase_makecap0(args):
    prod = expand(PROD_DECK)
    cap0 = expand(CAP0_DECK)
    deck = json.load(open(prod))
    deck0 = copy.deepcopy(deck)
    deck0["definition"]["prefix_cache_capacity"] = 0
    # the two decks must differ in exactly that one field
    masked = (copy.deepcopy(deck), copy.deepcopy(deck0))
    for d in masked:
        d["definition"]["prefix_cache_capacity"] = None
    if masked[0] != masked[1]:
        record({"phase": "makecap0", "ok": False, "error": "decks differ in more than "
                "prefix_cache_capacity"})
        log("makecap0: FAIL — decks differ in more than prefix_cache_capacity")
        return 1
    with open(cap0 + ".new", "w") as fh:
        json.dump(deck0, fh, indent=1)
        fh.write("\n")
    if os.path.exists(cap0) and sha256_file(cap0) != sha256_file(cap0 + ".new"):
        os.remove(cap0 + ".new")
        record({"phase": "makecap0", "ok": False,
                "error": "existing cap0 deck %s differs from the rendered one; not overwriting" % cap0})
        log("makecap0: FAIL — existing cap0 deck differs; not overwriting")
        return 1
    os.replace(cap0 + ".new", cap0)
    rec = {"phase": "makecap0", "utc": now_utc(), "ok": True,
           "prod_deck": prod, "prod_deck_sha256": sha256_file(prod),
           "cap0_deck": cap0, "cap0_deck_sha256": sha256_file(cap0),
           "changed_field": "definition.prefix_cache_capacity: 8 -> 0"}
    record(rec)
    log("makecap0: %s (prod %s, cap0 %s)" % (cap0, rec["prod_deck_sha256"][:16],
                                              rec["cap0_deck_sha256"][:16]))
    return 0


def phase_fit(args):
    prompt_for = load_prompt_for(DRIVER_DEFAULT)
    os.makedirs(DATA, exist_ok=True)
    probes, depths = [], {}
    for name, target, band in F45_DEPTH:
        rec, text = fit(prompt_for, "F45-%s" % name, target, band, probes)
        depths[name] = {"target": target, "band": list(band), "tokens": rec["tokens"],
                        "chars": rec["chars"], "sha256": rec["sha256"], "text": text}
        log("fit F45-%s: %d tokens (band %s) chars=%d" % (name, rec["tokens"], band, rec["chars"]))
    # prefix-stability: the log body (text before the fixed question) must be an exact
    # prefix chain across depths (PLAN.md)
    bodies = {n: depths[n]["text"] for n in ("2k", "8k", "16k", "32k")}
    for small, big in (("2k", "8k"), ("8k", "16k"), ("16k", "32k")):
        bs, bb = bodies[small], bodies[big]
        if not (bs.endswith(QUESTION) and bb.endswith(QUESTION)):
            raise SystemExit("F45 %s/%s: question suffix missing" % (small, big))
        ls, lb = bs[:-len(QUESTION)], bb[:-len(QUESTION)]
        if not lb.startswith(ls):
            raise SystemExit("F45 prefix-stability FAILED between %s and %s" % (small, big))
    doc = {"phase": "fit", "utc": now_utc(), "seed": F45_SEED, "driver": DRIVER_DEFAULT,
           "prefix_stable": True, "depths": depths, "probes": probes}
    with open(os.path.join(DATA, "prompts-fit.json"), "w") as fh:
        json.dump(doc, fh)
    log("fit: prompts-fit.json written (4 depths, prefix-stable)")
    return 0


def phase_smoke(args):
    """S0 warmup (not graded): 391 probe + one 2k greedy 64-token request (P31 text)."""
    rb = readback()
    if rb["program_sha256"] != SHA_A:
        log("smoke: live program %s != %s — refusing" % (rb["program_sha256"][:16], SHA_A[:16]))
        return 1
    prompts = _l2_prompts()
    checks = {"phase": "smoke", "utc": now_utc(), "program": rb["program_sha256"],
              "model": MODEL}
    a = probe_391()
    checks["probe_391"] = {"answer": a[:120], "ok": "391" in a}
    r = chat_text(prompts["P31"]["text"], 64, "det-smoke-s0")
    checks["greedy_capture"] = {"ok": r["ok"], "finish": r["finish"],
                                "content_len": len(r["content"]),
                                "reasoning_len": len(r["reasoning"]), "chunks": r["chunks"],
                                "error": r.get("error")}
    ok = checks["probe_391"]["ok"] and checks["greedy_capture"]["ok"]
    checks["pass"] = ok
    record(checks)
    log("smoke: %s 391=%s greedy_ok=%s" % ("PASS" if ok else "FAIL",
                                            checks["probe_391"]["ok"], r["ok"]))
    return 0 if ok else 1


def _l2_prompts():
    """The L2 window's fitted prompts (P31..P44), sha-verified."""
    if not os.path.exists(L2_PROMPTS):
        raise SystemExit("missing %s" % L2_PROMPTS)
    d = json.load(open(L2_PROMPTS))
    specs = {s["key"]: s for s in d["specs"] if "text" in s}
    out = {}
    for pid, (l2key, sha_prefix) in L2MAP.items():
        sp = specs.get(l2key)
        if not sp:
            raise SystemExit("L2 prompt %s missing" % l2key)
        full = sha256_text(sp["text"])
        if not full.startswith(sha_prefix):
            raise SystemExit("L2 prompt %s sha %s does not match PLAN %s"
                             % (l2key, full[:16], sha_prefix))
        out[pid] = {"text": sp["text"], "sha256": full, "tokens": sp.get("tokens") or sp.get("measured_tokens"),
                    "depth": sp["depth"]}
    return out


def _fit_prompts():
    p = os.path.join(DATA, "prompts-fit.json")
    if not os.path.exists(p):
        raise SystemExit("missing %s (run --phase fit first)" % p)
    return json.load(open(p))


def _resolve(prompt_id):
    """prompt_id P31..P44 (L2 window) or F45-<depth> -> (text, sha256, tokens, depth)."""
    if prompt_id in L2MAP:
        p = _l2_prompts()[prompt_id]
        return p["text"], p["sha256"], p["tokens"], "32k" if prompt_id.startswith("P4") else "2k"
    m = re.match(r"F45-(2k|8k|16k|32k)$", prompt_id)
    if m:
        d = _fit_prompts()["depths"][m.group(1)]
        return d["text"], d["sha256"], d["tokens"], m.group(1)
    raise SystemExit("unknown prompt_id %s" % prompt_id)


def _set_requests(name):
    """The pre-registered sets (PLAN.md §2). Returns (set_label, entries, mode) where each
    entry is (prompt_id, rep, batch, graded)."""
    if name == "depth":
        return ("S-depth", [("F45-%s" % d, r, None, True)
                            for d in ("2k", "8k", "16k", "32k") for r in (1, 2, 3)], "seq")
    if name == "cache8":
        return ("S-cache8", [("P41", r, None, True) for r in (1, 2, 3)]
                        + [("P31", r, None, True) for r in (1, 2)], "seq")
    if name == "cache0":
        return ("S-cache0", [("P41", r, None, True) for r in (1, 2, 3)]
                        + [("P31", r, None, True) for r in (1, 2)], "seq")
    if name == "replay":
        return ("S-replay", [(pid, pass_, None, True)
                             for pass_ in (1, 2) for pid in ("P42", "P43", "P44")], "seq")
    if name == "order-alone":
        return ("S-order-alone", [("P41", r, None, True) for r in (1, 2, 3)], "seq")
    if name == "order-aside":
        return ("S-order-aside", [(pid, b, b, True)
                                  for b in (1, 2) for pid in ("P41", "P32", "P33", "P34")],
                "batch")
    raise SystemExit("unknown set %s" % name)


def phase_run(args):
    set_label, entries, mode = _set_requests(args.set)
    cap = args.cap
    want = SHA_A
    os.makedirs(DATA, exist_ok=True)
    out_path = os.path.join(DATA, "requests.jsonl")
    done = set()
    if os.path.exists(out_path):
        for line in open(out_path):
            r = json.loads(line)
            if r.get("ok") and r.get("set") == set_label:
                done.add((r["prompt_id"], r["rep"], r.get("batch")))
    rows = []
    for (pid, rep, batch, graded) in entries:
        key = (pid, rep, batch)
        if key in done:
            log("%s: %s r%s b%s already done, skipping" % (set_label, pid, rep, batch))
            continue
        live = sha256_file(os.path.join(readback()["package"], "program", "llm.loom"))
        if live != want:
            record({"rec": "run", "set": set_label, "prompt_id": pid, "rep": rep, "ok": False,
                    "error": "live program sha %s != expected before request" % live[:16]})
            log("%s: FATAL live sha drift before %s r%s (%s)" % (set_label, pid, rep, live[:16]))
            return 1
        text, tsha, tokens, depth = _resolve(pid)
        rows.append((pid, rep, batch, graded, live, text, tsha, tokens, depth))
    if mode == "batch":
        # one 4-way concurrent batch at a time (PLAN.md: S-order-aside = two batches)
        for b in (1, 2):
            batch_rows = [r for r in rows if r[2] == b]
            with cf.ThreadPoolExecutor(max_workers=4) as ex:
                futs = {ex.submit(chat_text, r[5], MAX_TOKENS,
                                  "det-%s-%s-r%s-b%d" % (args.set, r[0], r[1], b)): r
                        for r in batch_rows}
                for fut in cf.as_completed(futs):
                    spec = futs[fut]
                    rr = fut.result()
                    _append_row(out_path, set_label, cap, spec, rr, graded=spec[3])
                    log("%s: %s b%d ok=%s finish=%s ttft=%s cached=%s (%s)"
                        % (set_label, spec[0], b, rr["ok"], rr["finish"], rr["ttft"],
                           (rr.get("usage") or {}).get("cached"), rr.get("error") or ""))
    else:
        for (pid, rep, batch, graded, live, text, tsha, tokens, depth) in rows:
            sess = "det-%s-%s-r%s" % (args.set, pid, rep)
            log("%s [%d/%d]: %s r%s tokens=%d cond=cap%s"
                % (set_label, len(rows), len(entries), pid, rep, tokens, cap))
            t0 = time.time()
            r = chat_text(text, MAX_TOKENS, sess)
            _append_row(out_path, set_label, cap, (pid, rep, batch, graded, live, text, tsha,
                                                   tokens, depth), r, graded=graded)
            log("%s: %s ok=%s finish=%s ttft=%s gen=%s cached=%s outlen=%d (%.0fs)"
                % (set_label, pid, r["ok"], r["finish"], r["ttft"], r["gen_s"],
                   (r["usage"] or {}).get("cached"),
                   len(r["content"]) + len(r["reasoning"]), time.time() - t0))
            if not r["ok"]:
                return 1
    log("%s: set complete" % set_label)
    return 0


def _append_row(out_path, set_label, cap, spec, r, graded):
    pid, rep, batch, _g, live, _text, tsha, tokens, depth = spec
    rec = {"rec": "run", "set": set_label, "prompt_id": pid, "rep": rep, "batch": batch,
           "graded": graded, "cond": "cap%s" % cap, "depth": depth, "model": MODEL,
           "utc": now_utc(), "program_sha256_live": live, "text_sha256": tsha,
           "text_tokens": tokens, "max_tokens": MAX_TOKENS, "temperature": TEMP,
           **{k: r.get(k) for k in ("ok", "session", "ttft", "gen_s", "chunks", "finish",
                                    "usage", "wall", "output_sha256", "sha_content",
                                    "sha_reasoning", "error")},
           "content": r.get("content", ""), "reasoning": r.get("reasoning", "")}
    with open(out_path, "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


def _first_divergence(a, b):
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    if i >= n and len(a) == len(b):
        return None
    return {"char_index": i, "a_cont": a[i:i + 200], "b_cont": b[i:i + 200],
            "a_len": len(a), "b_len": len(b)}


def _group(rows):
    rows = [r for r in rows if r.get("ok")]
    hashes = [r["output_sha256"] for r in rows]
    distinct = sorted(set(hashes))
    pairs = []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            a, b = rows[i], rows[j]
            same_c = a["content"] == b["content"]
            same_r = a["reasoning"] == b["reasoning"]
            row = {"i": i, "j": j, "prompt_i": a["prompt_id"], "prompt_j": b["prompt_id"],
                   "rep_i": a["rep"], "rep_j": b["rep"], "batch_i": a.get("batch"),
                   "batch_j": b.get("batch"),
                   "cached_i": (a.get("usage") or {}).get("cached"),
                   "cached_j": (b.get("usage") or {}).get("cached"),
                   "sha_i": a["output_sha256"], "sha_j": b["output_sha256"],
                   "content_match": same_c, "reasoning_match": same_r,
                   "identical": same_c and same_r}
            if not row["identical"]:
                row["divergence"] = {}
                for ch in ("content", "reasoning"):
                    if not (a[ch] == b[ch]):
                        row["divergence"][ch] = _first_divergence(a[ch], b[ch])
            pairs.append(row)
    return {"n_reps": len(rows), "distinct_output_hashes": len(distinct),
            "distinct_hash_list": distinct,
            "deterministic": len(rows) >= 2 and len(distinct) == 1,
            "requests": [{"prompt_id": r["prompt_id"], "rep": r["rep"], "batch": r.get("batch"),
                          "cached": (r.get("usage") or {}).get("cached"),
                          "ttft": r.get("ttft"), "gen_s": r.get("gen_s"),
                          "finish": r.get("finish"), "sha": r["output_sha256"]}
                         for r in rows],
            "pairwise": pairs}


def phase_diff(args):
    p = os.path.join(DATA, "requests.jsonl")
    if not os.path.exists(p):
        raise SystemExit("missing %s" % p)
    allrows = [json.loads(l) for l in open(p) if l.strip()]
    run = [r for r in allrows if r.get("rec") == "run"]
    by_set = {}
    for r in run:
        by_set.setdefault(r["set"], []).append(r)

    def sub(rows, pred):
        return [r for r in rows if pred(r)]

    groups = {}
    d = by_set.get("S-depth", [])
    for depth in ("2k", "8k", "16k", "32k"):
        groups["depth-%s (cap8, H-depth)" % depth] = _group(sub(d, lambda r, x=depth: r["depth"] == x))
    c8 = by_set.get("S-cache8", [])
    groups["32k same prompt (cap8, H-cache)"] = _group(sub(c8, lambda r: r["prompt_id"] == "P41"))
    groups["2k same prompt (cap8, control)"] = _group(sub(c8, lambda r: r["prompt_id"] == "P31"))
    c0 = by_set.get("S-cache0", [])
    g0 = _group(sub(c0, lambda r: r["prompt_id"] == "P41"))
    g0_2k = _group(sub(c0, lambda r: r["prompt_id"] == "P31"))
    # cap0 condition self-check (PLAN.md): every request must have cached == 0
    bad0 = [r for r in sub(c0, lambda r: True)
            if (r.get("usage") or {}).get("cached") not in (0, None)]
    g0["cap0_condition_valid"] = not bad0
    groups["32k same prompt (cap0, H-cache)"] = g0
    groups["2k same prompt (cap0, control)"] = g0_2k
    rep_ = by_set.get("S-replay", [])
    for pid in ("P42", "P43", "P44"):
        g = _group(sub(rep_, lambda r, x=pid: r["prompt_id"] == x))
        # keep only the a-vs-b pair (p1 vs p2); drops any accidental same-pass pairs
        g["pairwise"] = [pr for pr in g["pairwise"] if pr["rep_i"] != pr["rep_j"]]
        groups["32k diff prompt %s (cap8, H-replay)" % pid] = g
    oa = by_set.get("S-order-alone", [])
    groups["32k same prompt ALONE (cap8, H-order control)"] = _group(sub(oa, lambda r: True))
    os_ = by_set.get("S-order-aside", [])
    groups["32k same prompt ASIDE 3 concurrent (cap8, H-order)"] = _group(
        sub(os_, lambda r: r["prompt_id"] == "P41"))

    # content-channel stability (task item 5): per group, content identical across all reps
    # while reasoning is not => a content-only output-hash equivalence test is usable as-is
    content_stability = {}
    for name, g in groups.items():
        if g["n_reps"] < 2:
            continue
        content_stability[name] = {
            "n": g["n_reps"],
            "content_stable": all(pr["content_match"] for pr in g["pairwise"]),
            "reasoning_stable": all(pr["reasoning_match"] for pr in g["pairwise"]),
            "all_pairs_identical": all(pr["identical"] for pr in g["pairwise"])}
    # per-depth rollup over the groups at that depth
    depth_rollup = {}
    for depth in ("2k", "8k", "16k", "32k"):
        rows = [r for r in run if r.get("ok") and r["depth"] == depth]
        if not rows:
            continue
        depth_rollup[depth] = {"n_rows": len(rows),
                               "content_distinct": len(set(r["sha_content"] for r in rows
                                                           if r["set"] == "S-depth")),
                               "reasoning_distinct": len(set(r["sha_reasoning"] for r in rows
                                                             if r["set"] == "S-depth"))}

    # pre-registered verdicts (PLAN.md §5)
    def det(name):
        g = groups.get(name)
        return bool(g and g["deterministic"])

    def distinct(name):
        g = groups.get(name)
        return g["distinct_output_hashes"] if g else None

    v = {}
    d8, d0 = distinct("32k same prompt (cap8, H-cache)"), distinct("32k same prompt (cap0, H-cache)")
    if d0 == 1 and d8 is not None and d8 >= 2:
        v["R1"] = ("prefix-cache state is the enabling mechanism; the deterministic "
                   "condition is prefix_cache_capacity 0 (cap0 distinct=1, cap8 distinct=%d)" % d8)
    elif d0 is not None and d0 >= 2:
        v["R1"] = ("cache state is NOT the mechanism: cap0 still gives %d distinct "
                   "(FINDINGS E1 informative outcome); no cache-off determinism at 32k" % d0)
    else:
        v["R1"] = "inconclusive (cap8 distinct=%s, cap0 distinct=%s)" % (d8, d0)
    depths_ok = [depth for depth in ("2k", "8k", "16k", "32k")
                 if det("depth-%s (cap8, H-depth)" % depth)]
    v["R2"] = ("clean depths: %s; break at/below %s"
               % (", ".join(depths_ok) or "none",
                  next((x for x in ("2k", "8k", "16k", "32k")
                        if not det("depth-%s (cap8, H-depth)" % x)), "below 2k")))
    rp = [groups["32k diff prompt %s (cap8, H-replay)" % pid] for pid in ("P42", "P43", "P44")]
    all_div = all(g and g["pairwise"] and not g["pairwise"][0]["identical"] for g in rp)
    all_id = all(g and g["pairwise"] and g["pairwise"][0]["identical"] for g in rp)
    v["R3"] = ("any 32k prompt (all 3 different-prompt pairs diverge like H-cache)" if all_div
               else "same-prompt re-send specific (all 3 different-prompt pairs identical)"
               if all_id else "mixed: " + json.dumps(
                   [bool(g and g["pairwise"] and not g["pairwise"][0]["identical"]) for g in rp]))
    alone, aside = det("32k same prompt ALONE (cap8, H-order control)"), \
        det("32k same prompt ASIDE 3 concurrent (cap8, H-order)")
    v["R4"] = ("batch composition changes it (alone deterministic, aside not)" if (alone and not aside)
               else "batch composition does not change it (alone=%s, aside=%s)" % (alone, aside))
    v["R5"] = ("per group (content stable / reasoning stable): " +
               "; ".join("%s: %s/%s" % (k, x["content_stable"], x["reasoning_stable"])
                         for k, x in content_stability.items()))

    doc = {"utc": now_utc(), "protocol": "PLAN.md (apu-determinism-20261203)",
           "groups": groups, "content_stability": content_stability,
           "depth_rollup": depth_rollup, "verdicts": v}
    with open(os.path.join(DATA, "matrix.json"), "w") as fh:
        json.dump(doc, fh, indent=1)
    lines = ["Determinism matrix — apu-determinism-20261203 (greedy t=0, max_tokens %d)" % MAX_TOKENS,
             "",
             "%-52s %-4s %-10s %s" % ("group (shape x condition)", "n", "distinct", "deterministic")]
    for name, g in groups.items():
        lines.append("%-52s %-4s %-10s %s" % (name, g["n_reps"], g["distinct_output_hashes"],
                                              "YES" if g["deterministic"]
                                              else "no (%d)" % g["distinct_output_hashes"]
                                              if g["n_reps"] >= 2 else "n/a (n=%d)" % g["n_reps"]))
        for pr in g["pairwise"]:
            if pr.get("identical"):
                lines.append("    pair r%s x r%s%s: IDENTICAL (cached %s/%s)"
                             % (pr["rep_i"], pr["rep_j"],
                                (" b%s" % pr["batch_i"]) if pr.get("batch_i") else "",
                                pr["cached_i"], pr["cached_j"]))
            else:
                dv = pr.get("divergence", {})
                lines.append("    pair r%s x r%s%s: DIVERGES (cached %s/%s) %s"
                             % (pr["rep_i"], pr["rep_j"],
                                (" b%s" % pr["batch_i"]) if pr.get("batch_i") else "",
                                pr["cached_i"], pr["cached_j"],
                                ", ".join("%s@%s" % (ch, d["char_index"])
                                          for ch, d in dv.items())))
    lines += ["", "Content-channel stability (per group: content-stable / reasoning-stable across reps):"]
    for k, x in content_stability.items():
        lines.append("  %-52s n=%-2d content=%s reasoning=%s" % (k, x["n"],
                                                                  x["content_stable"],
                                                                  x["reasoning_stable"]))
    lines.append("  per-depth distinct hashes (S-depth rows only): " +
                 "; ".join("%s: content=%d reasoning=%d" % (k, x["content_distinct"],
                                                            x["reasoning_distinct"])
                           for k, x in depth_rollup.items()))
    lines += ["", "Verdicts (pre-registered, PLAN.md §5):"]
    for k in ("R1", "R2", "R3", "R4", "R5"):
        lines.append("  %s: %s" % (k, v[k]))
    txt = "\n".join(lines)
    with open(os.path.join(DATA, "matrix.txt"), "w") as fh:
        fh.write(txt + "\n")
    print(txt)
    return 0


def _metrics_delta(doc, fields):  # retained for re-derivation of older runs
    a, b = doc[0], doc[1]
    out = {}
    for f in fields:
        va = (a.get("totals") or {}).get(f)
        vb = (b.get("totals") or {}).get(f)
        if va is None or vb is None:
            out[f] = None
            continue
        n = (b.get("counters") or {}).get("loom_serve_model_requests_total", 0) or 0
        out[f] = {"delta": vb - va, "per_request": round((vb - va) / n, 6) if n else None}
    return out


def phase_cost(args):
    """Cost of each deck condition (PLAN.md §3): per-request TTFT/decode from
    requests.jsonl (headline numbers from the S-cache8/S-cache0 P41 rows — the same prompt
    under the two conditions), plus first_output_seconds / model_duration metric deltas
    between the bracketing snapshots."""
    req_path = os.path.join(DATA, "requests.jsonl")
    allrows = [json.loads(l) for l in open(req_path) if l.strip()]
    run = [r for r in allrows if r.get("rec") == "run" and r.get("ok")]

    def load_metric(label):
        p = os.path.join(DATA, "metrics-%s.json" % label)
        return json.load(open(p)) if os.path.exists(p) else None

    doc = {"utc": now_utc(), "conditions": {}}
    pairs = (("cap8", "pre-depth", "cap8-restored"), ("cap0", "cap0-start", "cap0-end"))
    for cond, lab_a, lab_b in pairs:
        ma, mb = load_metric(lab_a), load_metric(lab_b)
        cache_rows = [r for r in run if r["cond"] == cond and r["set"] in ("S-cache8", "S-cache0")
                      and r["prompt_id"] == "P41"]
        fresh = [r for r in cache_rows if (r.get("usage") or {}).get("cached") == 0]
        cached = [r for r in cache_rows if (r.get("usage") or {}).get("cached")]
        def stats(sub):
            if not sub:
                return None
            return {"n": len(sub),
                    "ttft_s": [r["ttft"] for r in sub],
                    "ttft_mean": round(sum(r["ttft"] for r in sub) / len(sub), 3),
                    "gen_s_mean": round(sum(r["gen_s"] for r in sub) / len(sub), 3),
                    "decode_tok_s_mean": round(sum(MAX_TOKENS / r["gen_s"] for r in sub) / len(sub), 2)}
        entry = {"fresh_32k": stats(fresh), "cached_32k": stats(cached),
                 "n_requests": len(cache_rows)}
        if ma and mb:
            ra = (ma.get("counters") or {}).get("loom_serve_model_requests_total") or 0
            rb_ = (mb.get("counters") or {}).get("loom_serve_model_requests_total") or 0
            n = rb_ - ra
            entry["requests_between_snapshots"] = n
            entry["metrics_delta"] = {}
            for f in ("model_duration", "prefill_tokens", "decode_tokens", "completed_epochs",
                      "draft_proposed_tokens", "draft_accepted_inputs"):
                va = (ma.get("totals") or {}).get(f)
                vb = (mb.get("totals") or {}).get(f)
                if va is None or vb is None:
                    continue
                entry["metrics_delta"][f] = {"delta": vb - va,
                                             "per_request": round((vb - va) / n, 6) if n else None}
            fa = (ma.get("hist") or {}).get("first_output_seconds") or {}
            fb = (mb.get("hist") or {}).get("first_output_seconds") or {}
            da = (ma.get("hist") or {}).get("request_duration_seconds") or {}
            db = (mb.get("hist") or {}).get("request_duration_seconds") or {}
            entry["ttft_hist"] = {"delta_sum_s": round(fb.get("sum", 0) - fa.get("sum", 0), 3),
                                  "delta_count": fb.get("count", 0) - fa.get("count", 0)}
            entry["req_duration_hist"] = {
                "delta_sum_s": round(db.get("sum", 0) - da.get("sum", 0), 3),
                "delta_count": db.get("count", 0) - da.get("count", 0)}
        doc["conditions"][cond] = entry
    with open(os.path.join(DATA, "cost.json"), "w") as fh:
        json.dump(doc, fh, indent=1)
    print(json.dumps(doc, indent=1))
    return 0


def phase_verify(args):
    if args.expect != "A":
        raise SystemExit("--expect A only in this window")
    checks = {"phase": "verify", "expect": "A", "utc": now_utc()}
    rb = readback()
    checks["program_sha256"] = rb["program_sha256"]
    checks["program_size"] = rb["program_size"]
    checks["deck_sha256"] = rb["deck_sha256"]
    checks["deck_prefix_cache_capacity"] = rb["prefix_cache_capacity"]
    checks["memory_bytes"] = rb["memory_bytes"]
    checks["units_active"] = units_active()
    try:
        checks["readyz"] = urllib.request.urlopen(URL + "/readyz", timeout=10).status
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = repr(exc)[:120]
    st = pool_status()
    checks["pool"] = st.get("pool")
    mrow = next((m for m in st.get("models", []) if m[0] == MODEL), None)
    checks["model_listed"] = mrow is not None
    checks["registration"] = mrow[1] if mrow else None
    checks["compile_errors"] = mrow[2] if mrow else None
    checks["context_length"] = mrow[3] if mrow else None
    try:
        answer = probe_391()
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
    ok = (checks["program_sha256"] == SHA_A
          and checks["registration"] == "ready"
          and checks["compile_errors"] == 0
          and checks["model_listed"] is True
          and checks["readyz"] == 200
          and checks["probe_391"] is True
          and checks["units_active"] == ["active", "active"]
          and checks["device_held_only_by_unit"] is True
          and checks["memory_bytes"] == MEM
          and checks["deck_prefix_cache_capacity"] == 8)
    checks["pass"] = ok
    record(checks)
    log("verify[A]: %s\n  program=%s size=%s reg=%s 391=%s readyz=%s holders=%s main_pid=%s deckcap=%s"
        % ("PASS" if ok else "FAIL", checks["program_sha256"], checks["program_size"],
           checks["registration"], checks["probe_391"], checks["readyz"],
           checks["device_holders"], checks["serve_main_pid"],
           checks["deck_prefix_cache_capacity"]))
    return 0 if ok else 1


def phase_metrics(args):
    raw = http_text("/metrics", timeout=60)
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "metrics-%s.raw" % args.label), "w") as fh:
        fh.write(raw)
    fields, totals, hist, counters, incarnation = {}, {}, {}, {}, None
    for line in raw.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        try:
            val = float(line.rsplit(" ", 1)[1])
        except Exception:  # noqa: BLE001
            continue
        name = line.split("{", 1)[0].strip()
        labels = dict(re.findall(r'(\w+)="([^"]*)"', line))
        if labels.get("model") != MODEL:
            continue
        if "incarnation" in labels and incarnation is None:
            incarnation = labels["incarnation"]
        if name == "loom_serve_model_observation":
            fields[labels.get("field")] = val
        elif name == "loom_serve_model_observation_total":
            totals[labels.get("field")] = val
        elif name in ("loom_serve_model_first_output_seconds_sum",
                      "loom_serve_model_first_output_seconds_count"):
            hist.setdefault("first_output_seconds", {})[name.rsplit("_", 1)[1]] = val
        elif name in ("loom_serve_model_request_duration_seconds_sum",
                      "loom_serve_model_request_duration_seconds_count"):
            hist.setdefault("request_duration_seconds", {})[name.rsplit("_", 1)[1]] = val
        elif name in ("loom_serve_model_requests_total", "loom_serve_model_input_tokens_total",
                      "loom_serve_model_output_tokens_total"):
            counters[name] = val
    doc = {"label": args.label, "utc": now_utc(), "incarnation": incarnation,
           "gauge": fields, "totals": totals, "hist": hist, "counters": counters}
    with open(os.path.join(DATA, "metrics-%s.json" % args.label), "w") as fh:
        json.dump(doc, fh, indent=1)
    log("metrics[%s]: incarnation=%s pce=%s draft_proposed=%s draft_accepted=%s requests=%s"
        % (args.label, incarnation, fields.get("prefix_cache_endpoints"),
           totals.get("draft_proposed_tokens"), totals.get("draft_accepted_inputs"),
           counters.get("loom_serve_model_requests_total")))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--phase", required=True,
                    choices=["baseline", "preflight", "makecap0", "fit", "smoke",
                             "metrics", "run", "diff", "cost", "verify"])
    ap.add_argument("--set", choices=["depth", "cache8", "cache0", "replay",
                                      "order-alone", "order-aside"])
    ap.add_argument("--cap", type=int, choices=[0, 8])
    ap.add_argument("--expect", choices=["A"])
    ap.add_argument("--label")
    args = ap.parse_args()
    if args.phase == "preflight" and args.cap is None:
        raise SystemExit("--cap required for preflight")
    if args.phase == "run" and not args.set:
        raise SystemExit("--set required for run")
    if args.phase == "verify" and not args.expect:
        raise SystemExit("--expect required for verify")
    if args.phase == "metrics" and not args.label:
        raise SystemExit("--label required for metrics")
    fn = {"baseline": phase_baseline, "preflight": phase_preflight,
          "makecap0": phase_makecap0, "fit": phase_fit, "smoke": phase_smoke,
          "metrics": phase_metrics, "run": phase_run, "diff": phase_diff,
          "cost": phase_cost, "verify": phase_verify}[args.phase]
    return fn(args)


if __name__ == "__main__":
    sys.exit(main())
