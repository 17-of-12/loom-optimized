#!/usr/bin/env python3
"""window.py — apu-refprofile-20261206 (strix-play): profile the official Inkling-2-Mini-Swift
reference package against the production program (BF 854354a3) on the same box, same shapes,
same profiler. One serve session per arm; per-kernel HAL statistics printed at SIGTERM; the
two tables are diffed by diff_tables.py after mirroring.

Arms:
  A  production deck inkling-apu-pool64 (draft_depth 0), program 854354a3, model id
     inkling-apu-pool64
  B  copy of the production deck pointed at /home/austinsr/models/Inkling-2-Mini-Swift-loom/
     model.json (name inkling-refprofile-swift; deck draft_depth 0 overrides the preset's 3,
     so both arms are undrafted)

Shapes (identical text for both arms; served prompt token targets from the arm-matched table
in docs/OFFICIAL-BENCH-COMPARISON-20261206.md):
  pf12   12,023 tokens, distinct prefix, max_tokens 1
  pf78   78,020 tokens, distinct prefix, max_tokens 1
  dec32  38,426 tokens, one prefix used by four requests: max_tokens 1 (cold), 1 (warm),
         8, 256 — decode rate from the 8-vs-256 wall delta (a cold measured request inverts
         it; that has bitten us twice)

Profiling flags (verified in 0.3.0): --device_profiling_mode=dispatch-events,executable-metadata
--device_profiling_flush_interval_ms=5 --print_device_statistics

Safety: one loom-serve per device (stop, serve, measure, restore, verify); the restore trap is
armed from stop-units; a GPU fault or a wedged serve is a hard stop with NO retry and NO
restore beyond stopping the serve (reboot-only case); every request and subprocess is bounded.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request

HOME = os.path.expanduser("~")
BASE = os.path.join(HOME, "apu-refprofile-20261206")
LOGS = os.path.join(BASE, "logs")
RESULTS = os.path.join(BASE, "results")
# The renderer/families are the EXACT frozen copy the 8K profile of OUR program used
# (tools/c2/apu-bf-profile-20261206, staged by its stage.sh), so this window's tables are
# directly comparable to that table. Shas verified below; a mismatch aborts before any serve.
KIT_SRC = os.path.join(HOME, "apu-bf-profile-20261206", "kit", "loom-benchmark", "scripts")
KIT = os.path.join(BASE, "kit")
DECKS = os.path.join(BASE, "decks")
PY = "/usr/bin/python3"
URL = "http://127.0.0.1:8402"
SERVE_CWD = "/home/austinsr/loom03"
SERVE_ENV_LD = "/home/austinsr/loom03/lib"
PROD_DECK = os.path.join(HOME, "loom-decks", "inkling-apu-pool64.json")
PROD_MODEL_ID = "inkling-apu-pool64"
PROD_PROG = os.path.join(HOME, "models", "Inkling-attnv2-pool64", "program", "llm.loom")
PROD_PROG_BF = os.path.join(HOME, "models", "Inkling-attnv2-pool64-bf", "program", "llm.loom")
BF_SHA = "854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360"
REF_PKG = os.path.join(HOME, "models", "Inkling-2-Mini-Swift-loom")
REF_PROG = os.path.join(REF_PKG, "program", "llm.loom")
REF_DECK = os.path.join(DECKS, "ref-swift.json")
REF_MODEL_ID = "inkling-refprofile-swift"
REF_PROG_SHA_EXPECTED = "a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5"
REF_PROG_SIZE_EXPECTED = 8009177
# frozen 8K renderer (the one that produced tools/c2/apu-bf-profile-20261206/)
RENDERER_SHA = "37b4ea706632788880e9d7c8b275526f2de8614c09143f11d8c92f02104e9f1a"
FAMILIES_SHA = "681ae210ed531de8577d904402c4653409a364e9cffeeb13d39c69eca999c9bb"
PROFS = ["--device_profiling_mode=dispatch-events,executable-metadata",
         "--device_profiling_flush_interval_ms=5",
         "--print_device_statistics"]
TARGETS = {"pf12": 12023, "pf78": 78020, "dec32": 38426}   # served prompt tokens
FOX = "The quick brown fox jumps over the lazy dog. "       # 12 tokens per repeat (prod tokenizer)
TAIL_OK = "\n\nReply with OK."
TAIL_FOX = "\n\nReply with a short sentence about foxes."
WARMUP_TEXT = "Reply with the single word: ok"
PROBE_TEXT = "What is 17 x 23? Reply with only the number."
FIT_TOL = 12          # served-token tolerance for the shape fits
DEADLINE_MIN = 150
RECORDS = os.path.join(RESULTS, "records.jsonl")
START = time.time()
_trap_armed = False


class HardwareFault(Exception):
    """GPU fault / wedged serve: the hard-stop path (no retry, no restore)."""


def log(msg):
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


def rec(d):
    d = dict(d, utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    os.makedirs(RESULTS, exist_ok=True)
    with open(RECORDS, "a") as fh:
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


def wait_ready(model_id, timeout=900, phase="ready"):
    """Ready = a non-empty /v1/models list (the journal says ready while data:[] for seconds)
    AND the target model's registration == "ready"."""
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
    rec({"rec": "not-ready", "phase": phase, "model_id": model_id, "last": last,
         "status": status_doc()})
    raise SystemExit("not ready after %ds (model %s, last=%s)" % (timeout, model_id, last))


def chat_stream(content, max_tokens, seed, session, model_id, timeout):
    """One streaming chat completion, temperature 1.0 (the official protocol), fixed seed.
    ttft_s is None when no visible token arrives (e.g. max_tokens 1 against the model's two
    hidden thinking preamble tokens)."""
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
            finish = ch.get("finish_reason") or finish
        t1 = time.time()
        return {"ok": True, "http_status": http_status,
                "ttft_s": round(first - t0, 3) if first else None,
                "wall_s": round(t1 - t0, 3), "usage": usage, "chunks": chunks,
                "finish_reason": finish, "error": None}
    except urllib.error.HTTPError as exc:
        t1 = time.time()
        try:
            err_body = exc.read().decode("utf-8", "replace")[:2000]
        except Exception:
            err_body = ""
        return {"ok": False, "http_status": exc.code,
                "ttft_s": round(first - t0, 3) if first else None, "wall_s": round(t1 - t0, 3),
                "usage": usage, "chunks": chunks, "finish_reason": finish,
                "error": "HTTPError %s: %s" % (exc.code, err_body)}
    except Exception as exc:
        t1 = time.time()
        return {"ok": False, "http_status": None,
                "ttft_s": round(first - t0, 3) if first else None, "wall_s": round(t1 - t0, 3),
                "usage": usage, "chunks": chunks, "finish_reason": finish,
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
    # word-boundary on fault/error: a boot line ending in "(default)" contains "fault" and
    # would false-positive the baseline diff
    return [l for l in r.stdout.splitlines()
            if re.search(r"page fault|GCVM|\boom\b|amdgpu.*(\berror\b|\bfault\b)", l, re.I)]


def dmesg_check(baseline, tag):
    """New fault lines beyond the preflight baseline are the hard-stop signal."""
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
    return out + PROFS


def port_free(timeout=120):
    import socket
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
    """One loom-serve per device: a second instance on a still-held /dev/kfd exits 1 silently.
    Wait until no process holds the device before the next serve starts."""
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
    while p.poll() is None:
        if time.time() - t0 > timeout:
            p.kill()
            killed = True
            break
        time.sleep(1)
    p.wait()
    rec({"rec": "serve-stop", "tag": tag, "rc": p.returncode,
         "seconds": round(time.time() - t0, 1), "killed": killed})
    return p.returncode


def serve_log(tag):
    with open(os.path.join(LOGS, "serve-%s.log" % tag), errors="replace") as fh:
        return fh.read()


def stats_check(tag):
    log = serve_log(tag)
    marker = bool(re.search(r"IREE HAL device statistics", log))

    def g(key):
        m = re.search(r"%s=([\d.]+)(?: (\w+))?" % key, log)
        return (m.group(1) + ((" " + m.group(2)) if m.group(2) else "")) if m else None

    rec({"rec": "stats-check", "tag": tag, "marker": marker,
         "kernel_rows": len(re.findall(r"session=\d+ dispatch ", log)),
         "aggregate_rows": g("aggregate_rows"), "dropped_records": g("dropped_records"),
         "dispatch_function_total": g("dispatch_function_total"), "log_bytes": len(log)})
    return marker, len(re.findall(r"session=\d+ dispatch ", log))


def render_table(tag):
    md = os.path.join(RESULTS, "table-%s.md" % tag)
    j = os.path.join(RESULTS, "table-%s.json" % tag)
    reqs = os.path.join(RESULTS, "req-%s.json" % tag)
    cmd = [PY, os.path.join(KIT, "profile_stats.py"), os.path.join(LOGS, "serve-%s.log" % tag),
           reqs, "--families", os.path.join(KIT, "profile_families.json"),
           "--md", md, "--json", j]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    with open(os.path.join(RESULTS, "table-%s.stdout" % tag), "w") as fh:
        fh.write(r.stdout + "\n--- stderr ---\n" + r.stderr)
    if r.returncode != 0:
        rec({"rec": "render-fail", "tag": tag, "rc": r.returncode, "stderr": r.stderr[-500:]})
        return None
    rec({"rec": "render-ok", "tag": tag, "md": md, "json": j})
    return json.load(open(j))


# ----------------------------------------------------------------------------- phases
def phase_preflight():
    deadline_check("preflight")
    out = {
        "hostname": subprocess.run(["hostname"], capture_output=True, text=True,
                                   timeout=30).stdout.strip(),
        "date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "units": {"serve": unit_active("loom-serve-apu"),
                  "guard": unit_active("loom-pool-guard-apu")},
        "exec_start": unit_exec_argv(),
        "program_sha256": sha256_file(PROD_PROG),
        "program_sha256_bf_dir": sha256_file(PROD_PROG_BF),
        "ref_program_sha256": sha256_file(REF_PROG),
        "ref_program_bytes": os.path.getsize(REF_PROG),
        "deck_sha256": sha256_file(PROD_DECK),
        "tokenizer_sha_prod": sha256_file(os.path.join(HOME, "models",
                                                       "Inkling-attnv2-pool64",
                                                       "tokenizer.json")),
        "tokenizer_sha_ref": sha256_file(os.path.join(REF_PKG, "tokenizer.json")),
    }
    try:
        out["models_live"] = models_list()[1]
    except Exception as exc:
        out["models_live_error"] = "%s: %s" % (type(exc).__name__, str(exc)[:200])
    out["registration_live"] = registration(PROD_MODEL_ID)
    out["dmesg_fault_lines_baseline"] = dmesg_fault_lines()
    out["kfd"] = sudo(["fuser", "-v", "/dev/kfd"], timeout=60).stdout.strip()
    out["probe391_live"] = probe391(PROD_MODEL_ID, timeout=600)
    with open(os.path.join(RESULTS, "preflight.json"), "w") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)
    rec({"rec": "preflight", **{k: out.get(k) for k in
                                ("hostname", "units", "program_sha256", "ref_program_sha256",
                                 "ref_program_bytes", "registration_live", "probe391_live")}})
    log("preflight: units=%s reg=%s sha=%s ref_sha=%s probe=%s"
        % (out["units"], out["registration_live"], out["program_sha256"][:8],
           out["ref_program_sha256"][:8], out["probe391_live"]["ok"]))
    if out["units"] != {"serve": "active", "guard": "active"}:
        raise SystemExit("preflight: units not both active: %s" % out["units"])
    if out["program_sha256"] != BF_SHA or out["program_sha256_bf_dir"] != BF_SHA:
        raise SystemExit("preflight: production program sha mismatch")
    if out["registration_live"] != "ready" or not out.get("models_live"):
        raise SystemExit("preflight: production not ready")
    if not out["probe391_live"]["ok"]:
        raise SystemExit("preflight: live 391 probe failed: %s" % out["probe391_live"])
    if out["ref_program_sha256"] != REF_PROG_SHA_EXPECTED or \
       out["ref_program_bytes"] != REF_PROG_SIZE_EXPECTED:
        raise SystemExit("preflight: reference program mismatch: %s / %s"
                         % (out["ref_program_sha256"], out["ref_program_bytes"]))
    return out


def tokenize_raw(model_id, text, timeout=300):
    return http_json(URL + "/tokenize", {"model": model_id, "content": text},
                     timeout=timeout)[1]["tokens"]


def measure_overhead(model_id, n=60):
    """served - raw for the two tail shapes (template overhead, constant per message shape)."""
    out = {}
    for key, tail, seed in (("ok", TAIL_OK, 71), ("fox", TAIL_FOX, 72)):
        text = FOX * n + tail
        raw = len(tokenize_raw(model_id, text))
        r = chat_stream(text, 1, seed, "ovh-%s" % key, model_id, timeout=1800)
        if not r["ok"]:
            raise SystemExit("overhead probe %s failed: %s" % (key, r["error"]))
        out[key] = {"raw": raw, "served": r["usage"]["prompt_tokens"],
                    "overhead": r["usage"]["prompt_tokens"] - raw,
                    "cached": r["usage"]["cached_tokens"]}
        log("overhead %s: raw=%d served=%d overhead=%d cached=%s"
            % (key, raw, r["usage"]["prompt_tokens"], out[key]["overhead"],
               r["usage"]["cached_tokens"]))
    rec({"rec": "overhead", **out})
    return out


def build_text(tag, n, tail):
    base = FOX if not tag else FOX.replace("quick", tag)
    return base * n + tail


def fit_shape(model_id, target, tag, tail, ovh):
    """Text whose served prompt_tokens == target (within FIT_TOL). Per-repeat raw count from
    two tokenizations; n set near-exact; a space pad on the tail closes the residual."""
    tail_tokens = len(tokenize_raw(model_id, tail))
    r1 = len(tokenize_raw(model_id, build_text(tag, 1, tail)))
    r2 = len(tokenize_raw(model_id, build_text(tag, 2, tail)))
    per = r2 - r1
    if per <= 0 or per > 40:
        raise SystemExit("fit: per-repeat count implausible: %d" % per)
    n_est = max(1, int((target - ovh - tail_tokens) / per))
    best = None
    for pad in (0, 1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 32, 40, 48, 64, 80, 100):
        for nn in range(max(1, n_est - 2), n_est + 3):
            text = build_text(tag, nn, tail) + " " * pad
            raw = len(tokenize_raw(model_id, text))
            off = raw + ovh - target
            if off == 0:
                return {"tag": tag, "n": nn, "pad": pad, "per_repeat": per, "overhead": ovh,
                        "raw_tokens": raw, "served_target": target, "off": 0, "exact": True,
                        "sha256": sha256_text(text), "text": text}
            if best is None or abs(off) < abs(best["off"]):
                best = {"tag": tag, "n": nn, "pad": pad, "per_repeat": per, "overhead": ovh,
                        "raw_tokens": raw, "served_target": target, "off": off, "exact": False,
                        "sha256": sha256_text(text), "text": text}
    if abs(best["off"]) > FIT_TOL:
        raise SystemExit("fit: best off by %d tokens (tolerance %d)" % (best["off"], FIT_TOL))
    return best


def phase_prompts():
    deadline_check("prompts")
    ovh = measure_overhead(PROD_MODEL_ID)
    shapes = {
        "pf12": fit_shape(PROD_MODEL_ID, TARGETS["pf12"], "delta0", TAIL_OK,
                          ovh["ok"]["overhead"]),
        "pf78": fit_shape(PROD_MODEL_ID, TARGETS["pf78"], "echo1", TAIL_OK,
                          ovh["ok"]["overhead"]),
        "dec32": fit_shape(PROD_MODEL_ID, TARGETS["dec32"], "", TAIL_FOX,
                           ovh["fox"]["overhead"]),
    }
    for k, s in shapes.items():
        rec({"rec": "fit", "shape": k, "n": s["n"], "pad": s["pad"],
             "raw_tokens": s["raw_tokens"], "overhead": s["overhead"], "off": s["off"],
             "exact": s["exact"], "sha256": s["sha256"][:16], "chars": len(s["text"])})
        log("fit %s: n=%d pad=%d raw=%d off=%d exact=%s"
            % (k, s["n"], s["pad"], s["raw_tokens"], s["off"], s["exact"]))
    with open(os.path.join(RESULTS, "prompts.json"), "w") as fh:
        json.dump({"overhead": ovh, "targets": TARGETS, "shapes": shapes}, fh)
    return shapes


def phase_ref_deck():
    """Copy of the production deck: name + model.path changed, notes appended. draft_depth is
    0 in the production deck and stays 0 (the reference preset's chat.execution.draft_depth
    is 3; the deck value wins, so both arms are undrafted)."""
    deadline_check("refdeck")
    deck = json.load(open(PROD_DECK))
    ref = json.loads(json.dumps(deck))
    deck["name"] = REF_MODEL_ID
    deck["model"]["path"] = os.path.join(REF_PKG, "model.json")
    deck["definition"]["options"]["notes"] = (
        ref["definition"]["options"]["notes"]
        + " 2026-12-06 (tools/c2/apu-refprofile-20261206): measurement copy of the production "
          "deck for the reference package Inkling-2-Mini-Swift-loom (program a0c2d09a, "
          "8009177 B, f16 KV): name -> inkling-refprofile-swift, model.path -> its model.json, "
          "nothing else. deck draft_depth stays 0 (the reference preset's "
          "presets.chat.execution.draft_depth is 3; the deck value wins, both arms undrafted).")
    drift = {k: (ref.get(k), deck.get(k)) for k in deck if k not in ("name", "model",
             "definition") and ref.get(k) != deck.get(k)}
    model_drift = {k: (ref["model"].get(k), deck["model"].get(k)) for k in deck["model"]
                   if k != "path" and ref["model"].get(k) != deck["model"].get(k)}
    def_drift = {k: (ref["definition"].get(k), deck["definition"].get(k))
                 for k in ref["definition"] if k != "options"
                 and ref["definition"].get(k) != deck["definition"].get(k)}
    if drift or model_drift or def_drift:
        raise SystemExit("ref deck drift beyond name/model.path/notes: %s %s %s"
                         % (drift, model_drift, def_drift))
    if deck["definition"].get("draft_depth") != 0:
        raise SystemExit("ref deck draft_depth is not 0")
    os.makedirs(DECKS, exist_ok=True)
    with open(REF_DECK, "w") as fh:
        json.dump(deck, fh, indent=1)
    rec({"rec": "refdeck", "path": REF_DECK, "sha256": sha256_file(REF_DECK),
         "model_path": deck["model"]["path"],
         "draft_depth": deck["definition"]["draft_depth"],
         "context_capacity": deck["definition"]["context_capacity"],
         "prefix_cache_capacity": deck["definition"]["prefix_cache_capacity"],
         "rows": deck["definition"]["rows"]})
    log("refdeck: %s sha=%s" % (REF_DECK, sha256_file(REF_DECK)[:16]))
    return REF_DECK


def phase_stage_kit():
    os.makedirs(KIT, exist_ok=True)
    for name, want in (("profile_stats.py", RENDERER_SHA),
                       ("profile_families.json", FAMILIES_SHA)):
        src = os.path.join(KIT_SRC, name)
        dst = os.path.join(KIT, name)
        got = sha256_file(src)
        if got != want:
            raise SystemExit("kit %s on the APU is not the skill kit copy: %s" % (name, got))
        with open(src, "rb") as fh:
            data = fh.read()
        with open(dst, "wb") as fh:
            fh.write(data)
    rec({"rec": "stage-kit", "from": KIT_SRC,
         "shas": {"profile_stats.py": RENDERER_SHA, "profile_families.json": FAMILIES_SHA}})
    log("stage-kit: renderer + families verified (sha) and staged")


def phase_stop_units():
    global _trap_armed
    deadline_check("stop-units")
    for unit in ("loom-pool-guard-apu", "loom-serve-apu"):
        if unit_active(unit) != "inactive":
            sudo(["systemctl", "stop", unit], timeout=300)
            time.sleep(3)
    t0 = time.time()
    free = False
    while time.time() - t0 < 120:
        r = sudo(["fuser", "/dev/kfd"], timeout=60)
        if not (r.stdout + r.stderr).strip():
            free = True
            break
        time.sleep(3)
    rec({"rec": "stop-units",
         "units": {"serve": unit_active("loom-serve-apu"),
                   "guard": unit_active("loom-pool-guard-apu")},
         "kfd_free": free})
    log("stop-units: guard+serve stopped, kfd free=%s" % free)
    _trap_armed = True


# ----------------------------------------------------------------------------- arm session
def run_arm(tag, deck, model_id, shapes, baseline_faults):
    """One serve session: two unmeasured warm-ups, then the three shapes. The HAL statistics
    cover the whole session (printed at SIGTERM)."""
    deadline_check(tag)
    p = serve_start(tag, deck)
    outcome = {"requests": [], "table": None, "refusals": [], "refusal_shapes": [],
               "crashed": False, "hard": None}
    try:
        ready_s, last = wait_ready(model_id, timeout=900, phase=tag)
        log("%s: ready in %ss" % (tag, ready_s))
        doc = status_doc()
        m = model_summary(model_id, doc) or {}
        comp = ((m.get("loom") or {}).get("compilation")) or {}
        with open(os.path.join(RESULTS, "status-%s.json" % tag), "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)
        rec({"rec": "session-ready", "tag": tag, "ready_s": ready_s,
             "context_length": m.get("context_length"),
             "registration": (m.get("loom") or {}).get("registration"),
             "compile_errors": comp.get("errors"), "compile_kernels": comp.get("kernels"),
             "compile_commands": comp.get("commands")})
        # unmeasured warm-ups: lazy weight load + first-use kernels (documented attribution
        # caveat: their dispatches stay in the busy total, excluded from the token count)
        for i in range(2):
            w = chat_stream(WARMUP_TEXT, 16, 100 + i, "%s-warm%d" % (tag, i), model_id,
                            timeout=1800)
            if not w["ok"]:
                raise SystemExit("%s warmup %d failed: %s" % (tag, i, w["error"]))
            rec({"rec": "warmup", "tag": tag, "i": i, "ttft_s": w["ttft_s"],
                 "wall_s": w["wall_s"], "usage": w["usage"]})
        _, fl = dmesg_check(baseline_faults, tag + "-warm")
        if fl:
            raise HardwareFault("GPU fault after %s warm-ups" % tag)

        def one(shape, content, max_tokens, seed, timeout, note=""):
            r = chat_stream(content, max_tokens, seed, "%s-%s" % (tag, shape), model_id, timeout)
            r["shape"] = shape
            r["note"] = note
            outcome["requests"].append(r)
            log("%s %s: ok=%s ttft=%s wall=%s usage=%s finish=%s%s"
                % (tag, shape, r["ok"], r.get("ttft_s"), r.get("wall_s"), r.get("usage"),
                   r.get("finish_reason"),
                   (" ERROR=" + (r["error"] or "")[:300]) if r.get("error") else ""))
            rec({"rec": "request", "tag": tag, "shape": shape, "max_tokens": max_tokens, **{
                k: r.get(k) for k in ("ok", "http_status", "ttft_s", "wall_s", "usage",
                                      "finish_reason", "chunks", "error")}})
            if not r["ok"]:
                outcome["refusals"].append({"shape": shape, "http_status": r["http_status"],
                                            "error": r["error"]})
                outcome["refusal_shapes"].append(shape)
            _, fl = dmesg_check(baseline_faults, "%s-%s" % (tag, shape))
            if fl:
                raise HardwareFault("GPU fault during %s %s" % (tag, shape))
            if p.poll() is not None:
                outcome["crashed"] = True
                raise HardwareFault("serve exited during %s %s (rc=%s)"
                                    % (tag, shape, p.poll()))
            return r

        # shape order: the two fresh prefill shapes first; the decode shape last (its first
        # request pays the cold 38K prefill and warms the prefix cache for the rest)
        one("pf12", shapes["pf12"]["text"], 1, 200, 1800)
        one("pf78", shapes["pf78"]["text"], 1, 300, 1800)
        d1 = one("dec1", shapes["dec32"]["text"], 1, 400, 300, note="cold prefix")
        d2 = one("dec2", shapes["dec32"]["text"], 1, 401, 300, note="warm prefix")
        d8 = one("dec8", shapes["dec32"]["text"], 8, 402, 300)
        d256 = one("dec256", shapes["dec32"]["text"], 256, 403, 300)
        if d8["ok"] and d256["ok"] and d8["usage"] and d256["usage"]:
            u8, u256 = d8["usage"], d256["usage"]
            dt = round(d256["wall_s"] - d8["wall_s"], 3)
            dn = (u256.get("completion_tokens") or 0) - (u8.get("completion_tokens") or 0)
            rate = round(dn / dt, 2) if dt > 0 and dn > 0 else None
            rec({"rec": "decode-rate", "tag": tag, "wall_8": d8["wall_s"],
                 "wall_256": d256["wall_s"], "dt_s": dt, "new_tokens": dn,
                 "decode_tps": rate,
                 "cached": [((r["usage"]) or {}).get("cached_tokens")
                            for r in (d1, d2, d8, d256)]})
            log("%s decode rate: %s tok/s (dt=%s new=%s cached=%s)"
                % (tag, rate, dt, dn,
                   [((r["usage"]) or {}).get("cached_tokens") for r in (d1, d2, d8, d256)]))
    except HardwareFault as exc:
        outcome["hard"] = str(exc)
        log("%s HARD: %s" % (tag, exc))
        serve_stop(p, tag, timeout=120)
        raise
    except (SystemExit, Exception):
        serve_stop(p, tag, timeout=120)
        raise
    else:
        rc = serve_stop(p, tag)
        marker, _rows = stats_check(tag)
        reqs = [r for r in outcome["requests"]
                if r["ok"] and (r["usage"] or {}).get("prompt_tokens") is not None]
        with open(os.path.join(RESULTS, "req-%s.json" % tag), "w") as fh:
            fh.write(json.dumps({"scenario": "pf8k", "warmup_mode": "tiny",
                                 "requests": [{
                                     "prompt_tokens": r["usage"]["prompt_tokens"],
                                     "completion_tokens": r["usage"]["completion_tokens"],
                                     "ttft_s": r.get("ttft_s") if r.get("ttft_s") is not None
                                     else r.get("wall_s"),
                                     "total_s": r.get("wall_s")} for r in reqs],
                                 "refused_shapes": outcome["refusal_shapes"],
                                 "arm_note": "mixed session pf12+pf78+dec32 (one serve per arm); "
                                             "warm-up requests excluded from the token count, "
                                             "their dispatches stay in the busy total"}))
        outcome["table"] = render_table(tag) if marker else None
        rec({"rec": "arm-end", "tag": tag, "rc": rc, "stats_marker": marker,
             "refused": outcome["refusal_shapes"], "crashed": outcome["crashed"]})
    finally:
        with open(os.path.join(RESULTS, "arm-%s.json" % tag), "w") as fh:
            json.dump(outcome, fh, indent=1, sort_keys=True)
    return outcome


# ----------------------------------------------------------------------------- restore / verify
def restore():
    log("RESTORE: starting loom-serve-apu + loom-pool-guard-apu")
    if unit_active("loom-serve-apu") != "active":
        sudo(["systemctl", "start", "loom-serve-apu"], timeout=300)
    ready_s, _last = wait_ready(PROD_MODEL_ID, timeout=900, phase="restore")
    log("RESTORE: production ready in %ss" % ready_s)
    if unit_active("loom-pool-guard-apu") != "active":
        sudo(["systemctl", "start", "loom-pool-guard-apu"], timeout=120)
    time.sleep(5)


def verify_live():
    v = {"ok": True, "checks": {}}
    v["checks"]["program_sha256"] = sha256_file(PROD_PROG)
    v["checks"]["program_sha256_bf_dir"] = sha256_file(PROD_PROG_BF)
    doc = status_doc()
    m = model_summary(PROD_MODEL_ID, doc) or {}
    loom = m.get("loom") or {}
    comp = loom.get("compilation") or {}
    v["checks"]["registration"] = loom.get("registration")
    v["checks"]["context_length"] = m.get("context_length")
    v["checks"]["compile_errors"] = comp.get("errors")
    v["checks"]["compile_kernels"] = comp.get("kernels")
    try:
        v["checks"]["models"] = models_list()[1]
    except Exception as exc:
        v["checks"]["models"] = "ERR %s" % type(exc).__name__
    v["checks"]["units"] = {"serve": unit_active("loom-serve-apu"),
                            "guard": unit_active("loom-pool-guard-apu")}
    v["checks"]["kfd"] = sudo(["fuser", "-v", "/dev/kfd"], timeout=60).stdout.strip()
    v["checks"]["dmesg_fault_lines"] = dmesg_fault_lines()
    v["checks"]["probe391"] = probe391(PROD_MODEL_ID, timeout=600)
    v["ok"] = (v["checks"]["program_sha256"] == BF_SHA
               and v["checks"]["registration"] == "ready"
               and v["checks"]["compile_errors"] == 0
               and isinstance(v["checks"]["models"], list) and len(v["checks"]["models"]) > 0
               and v["checks"]["units"] == {"serve": "active", "guard": "active"}
               and v["checks"]["probe391"]["ok"])
    with open(os.path.join(RESULTS, "verify-live.json"), "w") as fh:
        json.dump(v, fh, indent=1, sort_keys=True)
    rec({"rec": "verify", "ok": v["ok"],
         "program_sha256": v["checks"]["program_sha256"],
         "registration": v["checks"]["registration"],
         "units": v["checks"]["units"], "probe391": v["checks"]["probe391"]})
    log("VERIFY ok=%s" % v["ok"])
    return v


# ----------------------------------------------------------------------------- main
def main():
    os.makedirs(LOGS, exist_ok=True)
    os.makedirs(RESULTS, exist_ok=True)
    rec({"rec": "init", "window": "apu-refprofile-20261206",
         "python": sys.version.split()[0], "deadline_min": DEADLINE_MIN})
    pre = phase_preflight()
    baseline_faults = pre["dmesg_fault_lines_baseline"]
    shapes = phase_prompts()
    ref_deck = phase_ref_deck()
    phase_stage_kit()
    phase_stop_units()
    armA = armB = None
    try:
        armA = run_arm("armA", PROD_DECK, PROD_MODEL_ID, shapes, baseline_faults)
        armB = run_arm("armB", ref_deck, REF_MODEL_ID, shapes, baseline_faults)
    except HardwareFault as exc:
        # the boundary clause: stop, do not retry, no recovery beyond stopping the unit
        # (run_arm already stopped the serve). Production is NOT restarted (reboot-only case);
        # the exact error is recorded verbatim below.
        rec({"rec": "hard-stop", "why": str(exc), "dmesg_tail": dmesg_fault_lines()[-20:]})
        raise SystemExit("HARD STOP (no restore, reboot-only case): %s" % exc)
    except BaseException:
        rec({"rec": "abort", "why": "exception", "tb": traceback.format_exc()[-3000:]})
        if _trap_armed:
            try:
                restore()
                verify_live()
            except BaseException:
                rec({"rec": "restore-failed",
                     "tb": traceback.format_exc()[-2000:]})
        raise
    restore()
    v = verify_live()
    if not v["ok"]:
        raise SystemExit("VERIFY FAILED: %s" % json.dumps(v["checks"])[:500])
    rec({"rec": "done", "seconds": round(time.time() - START, 1),
         "armA_stats": armA.get("table") is not None,
         "armB_stats": armB.get("table") is not None,
         "armA_refused": armA.get("refusal_shapes"),
         "armB_refused": armB.get("refusal_shapes")})
    log("DONE in %ds" % round(time.time() - START))


if __name__ == "__main__":
    main()
