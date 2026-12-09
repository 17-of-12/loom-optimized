#!/usr/bin/env python3
"""window.py — apu-ggu-decode-interleave-20261209 card window (strix-play, gfx1151).

Base (arm A, live program c8ab834b) vs variant (arm B, gu decode-interleave, 83cbbdbe)
on the live Inkling service: prefill at 12K/78K, decode rate at 32K/132K, four forced
blocks A B B A, 6 rounds per shape per block. The decision is computed afterwards by
analyze.py; this script only measures and restores.

Mechanism copied from the committed apu-refprofile-20261206/window.py (direct serve with
the unit's argv, --model replaced; units stopped per block; trap-armed restore) and the
apu-d3-distinct-20261208 pool-number source (/v1/status retained committed_bytes).

Run on strix-play:  nohup python3 window.py > window.log 2>&1 &
Phases: preflight (live state + staging + fitting), blocks, final-verify.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request

HOME = os.path.expanduser("~")
BASE = os.path.join(HOME, "apu-ggu-decode-interleave-20261209")
LOGS = os.path.join(BASE, "logs")
RESULTS = os.path.join(BASE, "results")
PY = "/usr/bin/python3"
URL = "http://127.0.0.1:8402"
SERVE_CWD = "/home/austinsr/loom03"
SERVE_ENV_LD = "/home/austinsr/loom03/lib"

LIVE_DECK = os.path.join(HOME, "loom-decks", "inkling-apu-pool64-d3-rebased.json")
LIVE_MODEL_ID = "inkling-apu-pool64-d3-rebased"
LIVE_PKG = os.path.join(HOME, "models", "Inkling-attnv2-pool64")
BASE_PROG_SHA = "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3"

VAR_PKG = os.path.join(HOME, "models", "Inkling-attnv2-pool64-gguil")
VAR_DECK = os.path.join(HOME, "loom-decks", "inkling-apu-pool64-gguil.json")
VAR_MODEL_ID = "inkling-apu-pool64-gguil"
VAR_PROG_SHA = "83cbbdbe2ad7adedbd7bc04a4260ee4c19d8ca055c6e10fbed147533afab4fe2"
VAR_PROG_SRC = os.path.join(HOME, "apu-ggu-decode-interleave-20261209", "llm.variant.loom")

PROBE_TEXT = "What is 17 x 23? Reply with only the number."
WARMUP_TEXT = "Reply with the single word: ok"
FOX = "The quick brown fox jumps over the lazy dog. "   # 12 tokens per repeat (measured)
TAIL = "\n\nReply with a short sentence about the content above."
FIT_TOL = 12
SHAPES = [                      # (name, target served tokens, max_tokens)
    ("pf12", 12000, 1),
    ("pf78", 78000, 1),
    ("dec32", 32000, 256),
    ("dec132", 132000, 256),
]
BLOCKS = ["A1", "B1", "B2", "A2"]
ROUNDS = 6
POOL_ABORT_GIB = 60.0         # v3: measured cold growth 23-26 KB/token; 44 guaranteed an
                              # abort inside round 4 (PREREGISTRATION §3b)
CACHE_ABORT_TOKENS = 1024     # a scored round with more cached than this is not cold (v2)
DEADLINE_MIN = 200
START = time.time()
_trap_armed = False
UNITS_RESTORED = False


class HardwareFault(Exception):
    """GPU fault / wedged serve: hard stop, no retry (reboot-only case)."""


def log(msg):
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


def rec(d):
    d = dict(d, utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    os.makedirs(RESULTS, exist_ok=True)
    with open(os.path.join(RESULTS, "records.jsonl"), "a") as fh:
        fh.write(json.dumps(d, sort_keys=True) + "\n")


def rec_round(d):
    os.makedirs(RESULTS, exist_ok=True)
    with open(os.path.join(RESULTS, "rounds.jsonl"), "a") as fh:
        fh.write(json.dumps(d, sort_keys=True) + "\n")


def deadline_check(phase):
    left = (START + DEADLINE_MIN * 60) - time.time()
    if left < 0:
        raise SystemExit("DEADLINE: %s exceeds the %d min window" % (phase, DEADLINE_MIN))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sudo(args, timeout=120):
    return subprocess.run(["sudo", "-n"] + args, capture_output=True, text=True, timeout=timeout)


# ----------------------------------------------------------------------------- http
def http_json(url, body=None, timeout=30):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json",
                                          "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8", "replace"))


def models_list(timeout=15):
    st, doc = http_json(URL + "/v1/models", timeout=timeout)
    return st, doc.get("data") or []


def status_doc(timeout=20):
    try:
        return http_json(URL + "/v1/status", timeout=timeout)[1]
    except Exception:
        return None


def model_summary(model_id, doc=None):
    doc = doc if doc is not None else status_doc()
    for m in (doc or {}).get("data", []):
        if m.get("id") == model_id:
            return m
    return None


def registration(model_id, timeout=20):
    m = model_summary(model_id, status_doc(timeout=timeout))
    if not m:
        return None
    return (m.get("loom") or {}).get("registration")


def pool_gib(doc):
    """(committed, cached, limit) GiB from /v1/status — the d3-distinct source."""
    try:
        ret = doc["server"]["resources"]["pools"][0]["memory"]["retained"]
        g = lambda k: ret[k] / 2 ** 30
        return g("committed_bytes"), g("cached_bytes"), g("limit_bytes")
    except Exception:
        return None, None, None


def wait_ready(model_id, timeout=900, phase="ready"):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        deadline_check(phase)
        try:
            st, data = models_list()
            if data:
                last = {"models": [m.get("id") for m in data],
                        "registration": registration(model_id)}
                if last["registration"] == "ready":
                    return round(time.time() - t0, 1), last
        except Exception as exc:
            last = {"error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
        time.sleep(2)
    rec({"rec": "not-ready", "phase": phase, "model_id": model_id, "last": last})
    raise SystemExit("not ready after %ds (model %s, last=%s)" % (timeout, model_id, last))


def chat_stream(content, max_tokens, seed, session, model_id, timeout, want_text=False):
    body = {"model": model_id, "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens, "temperature": 1.0, "stream": True,
            "stream_options": {"include_usage": True}, "seed": seed}
    req = urllib.request.Request(URL + "/v1/chat/completions",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": session})
    t0 = time.time()
    first, usage, finish, chunks, http_status = None, None, None, 0, None
    text_parts = []
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        http_status = resp.status
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                d = json.loads(payload)
            except ValueError:
                continue
            if d.get("usage"):
                u = d["usage"]
                usage = {"prompt_tokens": u.get("prompt_tokens"),
                         "completion_tokens": u.get("completion_tokens"),
                         "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
            ch = ((d.get("choices") or [{}])[0])
            delta = ch.get("delta") or {}
            if delta.get("content") or delta.get("reasoning_content"):
                chunks += 1
                if first is None:
                    first = time.time()
                if want_text:
                    text_parts.append(delta.get("content") or "")
            finish = ch.get("finish_reason") or finish
        t1 = time.time()
        text = "".join(text_parts)
        return {"ok": True, "http_status": http_status,
                "ttft_s": round(first - t0, 3) if first else None,
                "wall_s": round(t1 - t0, 3), "usage": usage, "chunks": chunks,
                "finish_reason": finish, "error": None,
                "text_sha256": sha256_text(text) if want_text else None}
    except urllib.error.HTTPError as exc:
        t1 = time.time()
        try:
            err_body = exc.read().decode("utf-8", "replace")[:2000]
        except Exception:
            err_body = ""
        return {"ok": False, "http_status": exc.code,
                "ttft_s": round(first - t0, 3) if first else None,
                "wall_s": round(t1 - t0, 3), "usage": usage, "chunks": chunks,
                "finish_reason": finish, "text_sha256": None,
                "error": "HTTPError %s: %s" % (exc.code, err_body)}
    except Exception as exc:
        t1 = time.time()
        return {"ok": False, "http_status": None,
                "ttft_s": round(first - t0, 3) if first else None,
                "wall_s": round(t1 - t0, 3), "usage": usage, "chunks": chunks,
                "finish_reason": finish, "text_sha256": None,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:500])}


def probe391(model_id, timeout=600):
    body = {"model": model_id, "messages": [{"role": "user", "content": PROBE_TEXT}],
            "max_tokens": 64, "temperature": 0.0, "stream": False}
    st, doc = http_json(URL + "/v1/chat/completions", body, timeout=timeout)
    try:
        ans = doc["choices"][0]["message"]["content"]
    except Exception:
        ans = "PARSE-ERROR: %s" % json.dumps(doc)[:300]
    return {"http": st, "answer": ans, "ok": st == 200 and "391" in ans}


# ----------------------------------------------------------------------------- dmesg
def dmesg_fault_lines():
    r = sudo(["dmesg"], timeout=60)
    return [l for l in r.stdout.splitlines()
            if re.search(r"page fault|GCVM|\boom\b|amdgpu.*(\berror\b|\bfault\b)", l, re.I)]


def dmesg_check(baseline, tag):
    lines = dmesg_fault_lines()
    new = lines[len(baseline):] if len(lines) > len(baseline) else []
    if new:
        rec({"rec": "dmesg-fault", "tag": tag, "new": new[:20]})
    return len(lines), new


# ----------------------------------------------------------------------------- serve control
def unit_active(name):
    return sudo(["systemctl", "is-active", name], timeout=60).stdout.strip()


def unit_exec_argv():
    r = sudo(["systemctl", "cat", "loom-serve-apu"], timeout=60)
    if r.returncode != 0:
        raise SystemExit("systemctl cat failed: %s" % r.stderr[:300])
    argv = None
    for line in r.stdout.splitlines():
        if line.startswith("ExecStart="):
            argv = shlex.split(line[len("ExecStart="):])
    if not argv:
        raise SystemExit("no ExecStart found in loom-serve-apu")
    return argv


def serve_argv_for(deck):
    out = [a if not a.startswith("--model=") else "--model=%s" % deck
           for a in unit_exec_argv()]
    if not any(a.startswith("--model=") for a in out):
        out.append("--model=%s" % deck)
    return out


def port_free(timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = socket.socket()
        s.settimeout(1)
        try:
            s.connect(("127.0.0.1", 8402))
            s.close()
            time.sleep(1)
        except OSError:
            return True
        finally:
            s.close()
    raise SystemExit("port 8402 still busy after %ds" % timeout)


def kfd_free(timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = sudo(["fuser", "/dev/kfd"], timeout=60)
        if not (r.stdout + r.stderr).strip():
            return True
        time.sleep(3)
    raise SystemExit("/dev/kfd still held after %ds" % timeout)


def serve_start(tag, deck):
    port_free()
    kfd_free()
    os.makedirs(LOGS, exist_ok=True)
    argv = serve_argv_for(deck)
    logf = open(os.path.join(LOGS, "serve-%s.log" % tag), "wb")
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = SERVE_ENV_LD
    p = subprocess.Popen(argv, stdout=logf, stderr=subprocess.STDOUT, cwd=SERVE_CWD,
                         env=env, start_new_session=True)
    rec({"rec": "serve-start", "tag": tag, "deck": deck, "argv": argv, "pid": p.pid})
    return p


def serve_stop(p, tag, timeout=180):
    if p.poll() is not None:
        rec({"rec": "serve-stop", "tag": tag, "note": "already exited", "rc": p.returncode})
        return p.returncode
    p.terminate()
    t0 = time.time()
    killed = False
    while p.poll() is not None and not killed:
        if time.time() - t0 > timeout:
            p.kill()
            killed = True
            break
        time.sleep(1)
    p.wait()
    rec({"rec": "serve-stop", "tag": tag, "rc": p.returncode,
         "seconds": round(time.time() - t0, 1), "killed": killed})
    return p.returncode


# ----------------------------------------------------------------------------- units / restore
def stop_units():
    global _trap_armed
    for u in ("loom-pool-guard-apu", "loom-serve-apu"):
        sudo(["systemctl", "stop", u], timeout=120)
    _trap_armed = True
    t0 = time.time()
    while time.time() - t0 < 120:
        if not sudo(["fuser", "/dev/kfd"], timeout=60).stdout.strip():
            break
        time.sleep(3)
    rec({"rec": "stop-units",
         "units": {"serve": unit_active("loom-serve-apu"),
                   "guard": unit_active("loom-pool-guard-apu")}})


def restore_units():
    global UNITS_RESTORED
    for u in ("loom-serve-apu", "loom-pool-guard-apu"):
        sudo(["systemctl", "start", u], timeout=300)
    t0 = time.time()
    ok = True
    while time.time() - t0 < 300:
        s = unit_active("loom-serve-apu")
        g = unit_active("loom-pool-guard-apu")
        if s == "active" and g == "active":
            break
        ok = False
        time.sleep(5)
    UNITS_RESTORED = ok
    rec({"rec": "restore-units", "serve": s, "guard": g, "ok": ok})
    log("restore-units: serve=%s guard=%s" % (s, g))
    return ok


def on_exit(signum, frame):
    log("signal %s — restoring units" % signum)
    try:
        restore_units()
    except Exception:
        log("restore on signal failed:\n" + traceback.format_exc())
    sys.exit(128 + signum)


# ----------------------------------------------------------------------------- staging
def stage_variant():
    """Full copy of the live package with the variant program; deck rendered from the live one.
    Idempotent across restarts: staged artifacts are REUSED only if their shas equal the pins
    (a re-rendered deck must hash identically); anything else aborts."""
    if os.path.exists(VAR_PKG):
        got = sha256_file(os.path.join(VAR_PKG, "program", "llm.loom"))
        tok = sha256_file(os.path.join(VAR_PKG, "tokenizer.json"))
        tok_live = sha256_file(os.path.join(LIVE_PKG, "tokenizer.json"))
        if got == VAR_PROG_SHA and tok == tok_live:
            log("stage-variant: reusing staged package (shas verified)")
            rec({"rec": "stage-reuse", "pkg": VAR_PKG, "prog_sha": got})
        else:
            raise SystemExit("preflight: %s exists with unexpected shas (prog=%s tok=%s); "
                             "the window does not overwrite staged state" % (VAR_PKG, got, tok))
    else:
        t0 = time.time()
        shutil.copytree(LIVE_PKG, VAR_PKG, symlinks=False)   # cp -r semantics (trap 38: not -a)
        rec({"rec": "stage-copy", "seconds": round(time.time() - t0, 1)})
        dst = os.path.join(VAR_PKG, "program", "llm.loom")
        got = sha256_file(VAR_PROG_SRC)
        if got != VAR_PROG_SHA:
            raise SystemExit("preflight: staged variant source sha %s != %s" % (got, VAR_PROG_SHA))
        shutil.copyfile(VAR_PROG_SRC, dst)
        after = sha256_file(dst)
        if after != VAR_PROG_SHA:
            raise SystemExit("preflight: variant program sha mismatch after copy: %s" % after)
        tok_live = sha256_file(os.path.join(LIVE_PKG, "tokenizer.json"))
        tok_var = sha256_file(os.path.join(VAR_PKG, "tokenizer.json"))
        if tok_live != tok_var:
            raise SystemExit("preflight: tokenizer mismatch live=%s var=%s" % (tok_live, tok_var))
    deck = json.load(open(LIVE_DECK))
    if deck.get("name") != LIVE_MODEL_ID:
        raise SystemExit("preflight: live deck name %r unexpected" % deck.get("name"))
    deck["name"] = VAR_MODEL_ID
    if isinstance(deck.get("model"), dict):
        deck["model"]["path"] = os.path.join(VAR_PKG, "model.json")
    else:
        raise SystemExit("preflight: live deck has no model.path object")
    rendered = json.dumps(deck, indent=1, sort_keys=True)
    if os.path.exists(VAR_DECK):
        existing = open(VAR_DECK).read()
        if existing != rendered:
            raise SystemExit("preflight: %s exists and differs from the rendered deck; "
                             "the window does not overwrite staged state" % VAR_DECK)
        log("stage-variant: reusing staged deck (content verified)")
    else:
        with open(VAR_DECK, "w") as fh:
            fh.write(rendered)
    out = {"pkg": VAR_PKG, "prog_sha": VAR_PROG_SHA, "deck": VAR_DECK,
           "deck_sha": sha256_file(VAR_DECK),
           "tokenizer_sha": sha256_file(os.path.join(LIVE_PKG, "tokenizer.json")),
           "deck_fields_changed": ["name", "model.path"]}
    rec({"rec": "stage-variant", **out})
    log("stage-variant: %s" % json.dumps(out))
    return out


# ----------------------------------------------------------------------------- prompt fitting
def tokenize_raw(model_id, text, timeout=300):
    return http_json(URL + "/tokenize", {"model": model_id, "content": text},
                     timeout=timeout)[1]["tokens"]


def build_text(block, shape, rnd, n):
    # AMENDMENT v2: the salt leads the content. Attempt 1 put it at the tail and the
    # session-shared prefix cache reused the FOX block across rounds and shapes
    # (pf78 r2: cached_tokens=77824, wall 0.402 s vs r1 38.757 s) — see PREREGISTRATION
    # §3a. With the salt first, the longest common prefix of any two prompts is the
    # chat template (~15 tokens) plus the salt diverging at the block/shape/round
    # token, so no scored round can cache-hit.
    salt = "Reference marker %s %s %d qz7x4m. " % (block, shape, rnd)
    return salt + FOX * n + TAIL


def fit_shape(model_id, block, shape, rnd, target):
    """n fox repeats so the SERVED prompt_tokens lands on target (±FIT_TOL), refprofile method."""
    tail_tokens = len(tokenize_raw(model_id, TAIL))
    salt = "Reference marker %s %s %d qz7x4m. " % (block, shape, rnd)
    salt_tokens = len(tokenize_raw(model_id, salt))
    r1 = len(tokenize_raw(model_id, build_text(block, shape, rnd, 1)))
    per = r1 - tail_tokens - salt_tokens          # tokens per FOX repeat (approx; refined below)
    if per <= 0:
        raise SystemExit("fit: degenerate per-repeat count %d" % per)
    n = max(1, int(round((target - tail_tokens - salt_tokens) / per)))
    for _ in range(4):
        text = build_text(block, shape, rnd, n)
        raw = len(tokenize_raw(model_id, text))
        # served ≈ raw + template overhead; overhead measured once per arm (measure_overhead)
        served_est = raw + OVERHEAD.get("overhead", 15)
        if abs(served_est - target) <= FIT_TOL:
            return text, {"n": n, "raw": raw, "served_est": served_est}
        adj = int(round((target - served_est) / per))
        if adj == 0:
            break
        n += adj
    text = build_text(block, shape, rnd, n)
    return text, {"n": n, "raw": len(tokenize_raw(model_id, text)), "served_est": None}


OVERHEAD = {}


def measure_overhead(model_id):
    """served - raw for the tail shape (template overhead, constant per message)."""
    text = FOX * 20 + TAIL
    raw = len(tokenize_raw(model_id, text))
    r = chat_stream(text, 1, 71, "ovh", model_id, timeout=1800)
    if not r["ok"]:
        raise SystemExit("overhead probe failed: %s" % r["error"])
    OVERHEAD["raw"] = raw
    OVERHEAD["served"] = r["usage"]["prompt_tokens"]
    OVERHEAD["overhead"] = r["usage"]["prompt_tokens"] - raw
    OVERHEAD["cached"] = r["usage"]["cached_tokens"]
    rec({"rec": "overhead", **OVERHEAD})
    log("overhead: %s" % OVERHEAD)


# ----------------------------------------------------------------------------- one block
def run_block(block, arm, deck_path, model_id, pkg_prog_sha, prompts, dmesg_baseline):
    """One serve session for one block. Returns {'block':..., 'aborted': reason|None}."""
    deadline_check(block)
    log("%s: stopping units, serving arm %s" % (block, arm))
    stop_units()
    p = None
    outcome = {"block": block, "arm": arm, "aborted": None, "requests": []}
    try:
        p = serve_start(block, deck_path)
        ready_s, last = wait_ready(model_id, timeout=900, phase=block)
        log("%s: ready in %ss" % (block, ready_s))
        doc = status_doc()
        m = model_summary(model_id, doc) or {}
        comp = ((m.get("loom") or {}).get("compilation")) or {}
        with open(os.path.join(RESULTS, "status-%s.json" % block), "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)
        prog_sha_box = sha256_file(os.path.join(
            VAR_PKG if arm == "B" else LIVE_PKG, "program", "llm.loom"))
        if prog_sha_box != pkg_prog_sha:
            raise SystemExit("%s: program sha on box %s != pinned %s"
                             % (block, prog_sha_box, pkg_prog_sha))
        outcome["ready_s"] = ready_s
        outcome["program_sha"] = prog_sha_box
        outcome["deck_sha"] = sha256_file(deck_path)
        outcome["compile_errors"] = comp.get("errors")
        rec({"rec": "block-ready", "block": block, "arm": arm, "ready_s": ready_s,
             "program_sha": prog_sha_box, "deck_sha": outcome["deck_sha"],
             "compile_errors": comp.get("errors"), "compile_kernels": comp.get("kernels"),
             "compile_commands": comp.get("commands")})
        c0, ca0, lim = pool_gib(doc)
        rec({"rec": "pool-baseline", "block": block, "committed_gib": c0,
             "cached_gib": ca0, "limit_gib": lim})
        # warm-ups (uncounted)
        for i in range(2):
            w = chat_stream(WARMUP_TEXT, 16, 100 + i, "%s-warm%d" % (block, i),
                            model_id, timeout=1800)
            if not w["ok"]:
                raise SystemExit("%s warmup %d failed: %s" % (block, i, w["error"]))
            rec({"rec": "warmup", "block": block, "i": i, "ttft_s": w["ttft_s"],
                 "wall_s": w["wall_s"], "usage": w["usage"]})
        _, fl = dmesg_check(dmesg_baseline, block + "-warm")
        if fl:
            raise HardwareFault("GPU fault after %s warm-ups" % block)
        for rnd in range(1, ROUNDS + 1):
            for si, (shape, target, max_tok) in enumerate(SHAPES):
                deadline_check("%s-r%d" % (block, rnd))
                text, fitinfo = prompts[(block, shape, rnd)]
                seed = 1000 * int(block[1]) + 100 * si + rnd
                r = chat_stream(text, max_tok, seed, "%s-%s%d" % (block, shape, rnd),
                                model_id, timeout=1800, want_text=(max_tok > 1))
                st_doc = status_doc()
                cg, ca, _ = pool_gib(st_doc) if st_doc else (None, None, None)
                row = {"block": block, "arm": arm, "shape": shape, "round": rnd,
                       "seed": seed, "max_tokens": max_tok,
                       "prompt_sha256": sha256_text(text), "fit": fitinfo,
                       "text_sha256": r.get("text_sha256"),
                       "ok": r["ok"], "http_status": r.get("http_status"),
                       "ttft_s": r.get("ttft_s"), "wall_s": r.get("wall_s"),
                       "usage": r.get("usage"), "finish_reason": r.get("finish_reason"),
                       "error": r.get("error"),
                       "committed_gib": cg, "cached_gib": ca,
                       "program_sha": prog_sha_box, "deck_sha": outcome["deck_sha"]}
                outcome["requests"].append(row)
                rec_round(row)
                log("%s %s r%d: ok=%s wall=%s ttft=%s usage=%s finish=%s committed=%s%s"
                    % (block, shape, rnd, r["ok"], r.get("wall_s"), r.get("ttft_s"),
                       r.get("usage"), r.get("finish_reason"),
                       ("%.2f" % cg) if cg else None,
                       (" ERROR=" + (r["error"] or "")[:200]) if r.get("error") else ""))
                if cg is not None and cg > POOL_ABORT_GIB:
                    outcome["aborted"] = "pool committed %.2f GiB > %.1f after %s r%d" % (
                        cg, POOL_ABORT_GIB, shape, rnd)
                    rec({"rec": "pool-abort", **outcome, "requests": len(outcome["requests"])})
                    log("%s: POOL ABORT — %s" % (block, outcome["aborted"]))
                    break
                cached = ((r.get("usage") or {}).get("cached_tokens")) or 0
                if cached > CACHE_ABORT_TOKENS:
                    outcome["aborted"] = ("cache defect: %s r%d cached_tokens=%d > %d "
                                          "(prompt not cold)" % (shape, rnd, cached,
                                                                 CACHE_ABORT_TOKENS))
                    rec({"rec": "cache-abort", **outcome,
                         "requests": len(outcome["requests"])})
                    log("%s: CACHE ABORT — %s" % (block, outcome["aborted"]))
                    break
            if outcome["aborted"]:
                break
        if not outcome["aborted"] and not outcome["requests"]:
            raise SystemExit("%s: no requests recorded" % block)
    except HardwareFault:
        outcome["aborted"] = "hardware-fault"
        raise
    finally:
        if p is not None:
            serve_stop(p, block)
        restore_units()
    with open(os.path.join(RESULTS, "block-%s.json" % block), "w") as fh:
        json.dump(outcome, fh, indent=1, sort_keys=True, default=str)
    return outcome


# ----------------------------------------------------------------------------- main
def main():
    os.makedirs(RESULTS, exist_ok=True)
    signal.signal(signal.SIGTERM, on_exit)
    signal.signal(signal.SIGINT, on_exit)
    pins = {"window.py": sha256_file(os.path.abspath(__file__)),
            "analyze.py": sha256_file(os.path.join(BASE, "analyze.py")),
            "PREREGISTRATION.md": sha256_file(os.path.join(BASE, "PREREGISTRATION.md")),
            "base_prog": BASE_PROG_SHA, "var_prog": VAR_PROG_SHA}
    with open(os.path.join(RESULTS, "pins.json"), "w") as fh:
        json.dump(pins, fh, indent=1, sort_keys=True)

    # ---- preflight against the live service
    log("preflight: live state")
    pre = {}
    pre["units"] = {u: unit_active(u) for u in ("loom-serve-apu", "loom-pool-guard-apu")}
    if pre["units"]["loom-serve-apu"] != "active":
        raise SystemExit("preflight: live serve not active: %s" % pre["units"])
    pre["live_deck_sha"] = sha256_file(LIVE_DECK)
    pre["live_prog_sha"] = sha256_file(os.path.join(LIVE_PKG, "program", "llm.loom"))
    if pre["live_prog_sha"] != BASE_PROG_SHA:
        raise SystemExit("preflight: live program sha %s != pin %s"
                         % (pre["live_prog_sha"], BASE_PROG_SHA))
    st, models = models_list()
    pre["models"] = [m.get("id") for m in models]
    if LIVE_MODEL_ID not in pre["models"]:
        raise SystemExit("preflight: live model id not served: %s" % pre["models"])
    doc = status_doc()
    c0, ca0, lim = pool_gib(doc)
    pre["pool"] = {"committed_gib": c0, "cached_gib": ca0, "limit_gib": lim}
    probe = probe391(LIVE_MODEL_ID)
    pre["probe391"] = probe
    if not probe["ok"]:
        raise SystemExit("preflight: probe391 failed: %s" % probe)
    pre["dmesg_fault_lines"] = len(dmesg_fault_lines())
    rec({"rec": "preflight", **pre})
    log("preflight: %s" % json.dumps({k: v for k, v in pre.items() if k != "probe391"}))
    dmesg_baseline = dmesg_fault_lines()

    # ---- staging (variant package + deck)
    stage = stage_variant()

    # ---- prompt fitting (against the live arm's tokenizer; both arms share it, verified)
    measure_overhead(LIVE_MODEL_ID)
    prompts = {}
    for block in BLOCKS:
        arm = "A" if block.startswith("A") else "B"
        for shape, target, _ in SHAPES:
            for rnd in range(1, ROUNDS + 1):
                text, fitinfo = fit_shape(LIVE_MODEL_ID, block, shape, rnd, target)
                prompts[(block, shape, rnd)] = (text, fitinfo)
        rec({"rec": "prompts-fitted", "block": block,
             "fits": {"%s%d" % (s, r): prompts[(block, s, r)][1]
                      for s, _, _ in SHAPES for r in range(1, ROUNDS + 1)}})
    log("preflight: prompts fitted for 4 blocks")

    # ---- bar decision uses A1 only, fixed before the first B round (analyze.py computes it;
    #      we simply run the blocks — the analyzer reads A1's rounds from rounds.jsonl)

    # ---- blocks
    aborts = 0
    for block in BLOCKS:
        arm = "A" if block.startswith("A") else "B"
        deck_path = LIVE_DECK if arm == "A" else VAR_DECK
        model_id = LIVE_MODEL_ID if arm == "A" else VAR_MODEL_ID
        pkg_prog = BASE_PROG_SHA if arm == "A" else VAR_PROG_SHA
        try:
            outcome = run_block(block, arm, deck_path, model_id, pkg_prog,
                                prompts, dmesg_baseline)
            if outcome.get("aborted"):
                aborts += 1
        except HardwareFault as hf:
            log("HARDWARE FAULT in %s: %s — stopping, no retry" % (block, hf))
            aborts += 1
            with open(os.path.join(RESULTS, "block-%s.json" % block), "w") as fh:
                json.dump({"block": block, "aborted": "hardware-fault", "error": str(hf)}, fh)
            break
    rec({"rec": "blocks-done", "aborts": aborts,
         "elapsed_s": round(time.time() - START, 1)})

    # ---- final verify
    log("final verify")
    fv = {}
    fv["units"] = {u: unit_active(u) for u in ("loom-serve-apu", "loom-pool-guard-apu")}
    # wait for the restored live service to come back
    t0 = time.time()
    while time.time() - t0 < 900:
        try:
            st, models = models_list()
            if models:
                break
        except Exception:
            pass
        time.sleep(5)
    fv["models"] = [m.get("id") for m in models] if models else []
    fv["live_deck_sha"] = sha256_file(LIVE_DECK)
    fv["live_prog_sha"] = sha256_file(os.path.join(LIVE_PKG, "program", "llm.loom"))
    try:
        fv["probe391"] = probe391(LIVE_MODEL_ID)
    except Exception as exc:
        fv["probe391"] = {"ok": False, "error": str(exc)[:300]}
    n_lines, fl = dmesg_check(dmesg_baseline, "final")
    fv["dmesg_new_faults"] = len(fl)
    ok = (fv["units"]["loom-serve-apu"] == "active"
          and fv["units"]["loom-pool-guard-apu"] == "active"
          and LIVE_MODEL_ID in fv["models"]
          and fv["live_prog_sha"] == BASE_PROG_SHA
          and fv["probe391"].get("ok")
          and len(fl) == 0)
    fv["ok"] = ok
    rec({"rec": "final-verify", **fv})
    log("final verify: ok=%s" % json.dumps({k: v for k, v in fv.items()
                                            if k not in ("probe391", "models")}))
    if not ok:
        log("FINAL VERIFY FAILED — see results/records.jsonl final-verify row")


if __name__ == "__main__":
    main()
