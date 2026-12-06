#!/usr/bin/env python3
"""window.py — apu-bf-profile-20261206 (strix-play): profile the deployed BF program
(854354a3…) per-kernel with the upstream kit's --print_device_statistics route,
re-run the 4x192k served-context admission at cap 16, measure the 126k -> 261,144
TTFT scaling, then restore production.

One process, hard timeouts everywhere, a global deadline. From `stop-units` onward
the restore trap is armed: any failure path starts the serve unit, waits for ready,
starts the guard, and re-verifies. A failed restore is the first line of the report.

Phases (every step recorded to results/records.jsonl):
  preflight    units active, program sha, readyz, /v1/models, dmesg, df, RAM
  overhead     template-overhead probes (served - raw prompt tokens), production live
  fit          exact 261,129-raw-token fit (=> 261,144 served), production live
  c262deck     build the single-variable cap0 / context 262144 measurement deck
  stop-units   stop guard then serve (TRAP ARMED FROM HERE)
  probe        kit scenario probe   (production deck + --print_device_statistics)
  pf2k         kit scenario pf2k    (one serve session per scenario; the HAL prints
  pf8k         kit scenario pf8k    at shutdown, so each scenario gets its own start/stop)
  dec          kit scenario dec
  admission    4x192k warm + repeat round on a fresh production-deck session
  c262-126     126,011-token TTFT (fresh c262 session, fixture from apu-bf-deploy)
  c262-261     261,144-token TTFT (fresh c262 session, fitted prompt)
  restore      start serve unit, wait ready, start guard
  verify       readback sha, readyz, /v1/models, 391, units, /dev/kfd, dmesg
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import signal
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

# ----------------------------------------------------------------------------- constants
HOME = os.path.expanduser("~")
BASE = os.path.join(HOME, "apu-bf-profile-20261206")
LOGS = os.path.join(BASE, "logs")
RESULTS = os.path.join(BASE, "results")
KIT = os.path.join(BASE, "kit", "loom-benchmark", "scripts")
FAMILIES = os.path.join(BASE, "kit", "loom-benchmark", "scripts", "profile_families.json")
PY = "/usr/bin/python3"
URL = "http://127.0.0.1:8402"
MODEL = "inkling-apu-pool64"
SERVE_BIN = "/home/austinsr/loom03/bin/loom-serve"
SERVE_CWD = "/home/austinsr/loom03"
SERVE_ENV_LD = "/home/austinsr/loom03/lib"
DEVICE = "amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295"
PROD_DECK = os.path.join(HOME, "loom-decks", "inkling-apu-pool64.json")
C262_DECK = os.path.join(HOME, "loom-decks", "inkling-apu-bfprof-c262-cap0.json")
PROG = "/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom"
BF_SHA = "854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360"
SOAK = os.path.join(HOME, "apu-bfcache-20261205", "soakprompts.json")
P126 = os.path.join(HOME, "apu-bf-deploy-20261205", "prompt-126k.json")
P126_SHA = "2ae4032789066aaf6965b35293132d34a2b550eb51bb98d805d29ccdbe29a8b6"
TARGET_261_SERVED = 261144
DEADLINE_MIN = 130
RECORDS = os.path.join(RESULTS, "records.jsonl")
# The served model id of the CURRENT manual serve session: production (MODEL) before
# stop-units and after restore; the c262 deck's name while a c262 session is up.
CUR_MODEL = MODEL

START = time.time()
_trap_armed = False
_lock = threading.Lock()


def log(msg):
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


def rec(d):
    d = dict(d, utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    with _lock:
        os.makedirs(RESULTS, exist_ok=True)
        with open(RECORDS, "a") as fh:
            fh.write(json.dumps(d, sort_keys=True) + "\n")


def deadline_left():
    return (START + DEADLINE_MIN * 60) - time.time()


def deadline_check(phase):
    if deadline_left() < 0:
        raise SystemExit("DEADLINE: %s exceeds the %d min window; aborting" % (phase, DEADLINE_MIN))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------------- http
def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def http_post_json(url, body, timeout=60):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def tokenize(text, timeout=300):
    st, body = http_post_json(URL + "/tokenize", {"model": CUR_MODEL, "content": text}, timeout)
    return len(json.loads(body)["tokens"])


def registration(timeout=20):
    try:
        st, body = http_get(URL + "/v1/status", timeout)
        if st != 200:
            return None
        for m in json.loads(body).get("data", []):
            if m.get("id") == CUR_MODEL:
                return (m.get("loom") or {}).get("registration")
    except Exception:
        return None
    return None


def status_doc(timeout=30):
    st, body = http_get(URL + "/v1/status", timeout)
    return json.loads(body)


def pool_snapshot():
    """Pool components of the first model's pool from /v1/status (cap262.py layout)."""
    doc = status_doc()
    data = doc.get("data") or []
    model = data[0] if data else {}
    loom = model.get("loom") or {}
    pools = ((doc.get("server") or {}).get("resources") or {}).get("pools") or []
    pool = next((p for p in pools if p.get("key") == loom.get("pool")), pools[0] if pools else None)
    mem = (pool or {}).get("memory") or {}
    params = (loom.get("parameters") or model.get("parameters") or {}).get("primary") or {}
    state = (loom.get("status") or model.get("status") or {})
    out = {"active_requests": state.get("active_requests"),
           "queued_requests": state.get("queued_requests"),
           "registration": (loom.get("registration")),
           "parameters.primary.committed_bytes": params.get("committed_bytes")}
    for cls in ("storage", "workspace", "retained"):
        out["memory.%s.committed_bytes" % cls] = (mem.get(cls) or {}).get("committed_bytes")
    for field in ("limit_bytes", "reserved_bytes", "peak_bytes", "cached_bytes"):
        out["memory.retained.%s" % field] = (mem.get("retained") or {}).get(field)
    return out


def wait_ready(timeout=600, phase="ready"):
    t0 = time.time()
    while time.time() - t0 < timeout:
        deadline_check(phase)
        reg = registration()
        readyz = None
        try:
            readyz = http_get(URL + "/readyz", timeout=10)[0]
        except Exception:
            readyz = None
        if reg == "ready" and readyz == 200:
            return round(time.time() - t0, 1)
        time.sleep(3)
    raise SystemExit("not ready after %ds (reg=%s)" % (timeout, reg))


def chat_stream(content, max_tokens, seed, session, timeout, extra=None):
    """One streaming chat completion. Returns a record (ttft_s, usage, finish, error)."""
    body = {"model": CUR_MODEL, "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens, "temperature": 0.0, "stream": True,
            "stream_options": {"include_usage": True}, "seed": seed}
    if extra:
        body.update(extra)
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": session})
    t0 = time.time()
    first, usage, finish, http_status = None, None, None, None
    err = None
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
                if first is None:
                    first = time.time()
                    if hasattr(chat_stream, "_on_first"):
                        chat_stream._on_first(session)
            finish = ch.get("finish_reason") or finish
        t1 = time.time()
        return {"ok": True, "http_status": http_status,
                "ttft_s": round((first or t1) - t0, 3), "wall_s": round(t1 - t0, 3),
                "usage": usage, "finish_reason": finish, "error": None}
    except urllib.error.HTTPError as exc:
        t1 = time.time()
        try:
            err_body = exc.read().decode("utf-8", "replace")[:1500]
        except Exception:
            err_body = ""
        return {"ok": False, "http_status": exc.code,
                "ttft_s": round(first - t0, 3) if first else None, "wall_s": round(t1 - t0, 3),
                "usage": usage, "finish_reason": finish,
                "error": "HTTPError %s: %s" % (exc.code, err_body)}
    except Exception as exc:
        t1 = time.time()
        return {"ok": False, "http_status": None,
                "ttft_s": round(first - t0, 3) if first else None, "wall_s": round(t1 - t0, 3),
                "usage": usage, "finish_reason": finish,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:500])}


# ----------------------------------------------------------------------------- serve control
def unit_active(name):
    r = subprocess.run(["sudo", "-n", "systemctl", "is-active", name],
                       capture_output=True, text=True)
    return r.stdout.strip()


def sudo(cmd):
    r = subprocess.run(["sudo", "-n"] + cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("sudo %s failed: %s %s" % (cmd, r.stdout.strip(), r.stderr.strip()))
    return r.stdout.strip()


def port_free(timeout=90):
    """Wait until nothing answers on :8402 (previous server fully down) before re-binding."""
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


def serve_start(tag, deck):
    global CUR_MODEL
    port_free()
    os.makedirs(LOGS, exist_ok=True)
    CUR_MODEL = json.load(open(deck)).get("name", MODEL)
    logf = open(os.path.join(LOGS, "serve-%s.log" % tag), "wb")
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = SERVE_ENV_LD
    cmd = [SERVE_BIN, "--device=%s" % DEVICE, "--model=%s" % deck,
           "--pool_backing=elastic", "--parameter_idle_ms=0",
           "--memory_bytes=64gib", "--listen=0.0.0.0:8402",
           "--device_profiling_mode=dispatch-events", "--print_device_statistics",
           "--device_profiling_flush_interval_ms=100"]
    p = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT, cwd=SERVE_CWD,
                         env=env, start_new_session=True)
    rec({"rec": "serve-start", "tag": tag, "deck": deck, "model": CUR_MODEL,
         "pid": p.pid, "cmd": cmd})
    return p


def serve_stop(p, tag, timeout=180):
    if p.poll() is not None:
        rec({"rec": "serve-stop", "tag": tag, "note": "already exited", "rc": p.returncode})
        return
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
    rec({"rec": "serve-stop", "tag": tag, "rc": p.returncode, "seconds": round(time.time() - t0, 1),
         "killed": killed})


def serve_log(tag):
    with open(os.path.join(LOGS, "serve-%s.log" % tag), errors="replace") as fh:
        return fh.read()


def stats_present(tag):
    log = serve_log(tag)
    m = re.search(r"IREE HAL device statistics", log)
    n_rows = len(re.findall(r"^session=\d+ dispatch ", log, re.M))
    dft = re.search(r"dispatch_function_total=([\d.]+) (ns|us|ms|s)", log)
    rec({"rec": "stats-check", "tag": tag, "marker": bool(m), "rows": n_rows,
         "dispatch_function_total": (dft.group(1) + " " + dft.group(2)) if dft else None,
         "log_bytes": len(log)})
    return bool(m), n_rows


# ----------------------------------------------------------------------------- restore / verify
def restore(reason):
    """Start the production units back up and verify. Returns a verify record."""
    global CUR_MODEL
    CUR_MODEL = MODEL   # production is coming back; the unit serves the production model id
    log("RESTORE (%s): starting loom-serve-apu" % reason)
    out = {"reason": reason, "steps": {}}
    try:
        if unit_active("loom-serve-apu") != "active":
            sudo(["systemctl", "start", "loom-serve-apu"])
        t0 = time.time()
        ready_s = None
        while time.time() - t0 < 600:
            if registration() == "ready":
                try:
                    if http_get(URL + "/readyz", timeout=10)[0] == 200:
                        ready_s = round(time.time() - t0, 1)
                        break
                except Exception:
                    pass
            time.sleep(3)
        out["steps"]["serve_ready_s"] = ready_s
        if ready_s is None:
            raise SystemExit("serve not ready after 600 s")
        if unit_active("loom-pool-guard-apu") != "active":
            sudo(["systemctl", "start", "loom-pool-guard-apu"])
        time.sleep(5)
        out["steps"]["units"] = {"serve": unit_active("loom-serve-apu"),
                                 "guard": unit_active("loom-pool-guard-apu")}
        v = verify_live(out)
        out["verify"] = v
        rec({"rec": "restore", **{k: out[k] for k in ("reason", "steps")},
             "verify_ok": v["ok"]})
        log("RESTORE done: units=%s verify_ok=%s" % (out["steps"]["units"], v["ok"]))
        return out
    except Exception as exc:
        out["failed"] = "%s: %s" % (type(exc).__name__, str(exc)[:300])
        rec({"rec": "restore-failed", "reason": reason, "failed": out["failed"]})
        log("RESTORE FAILED: %s" % out["failed"])
        return out


def verify_live(out):
    """The production-readiness checks. Writes results/verify-live.json. Returns summary."""
    v = {"ok": True, "checks": {}}
    # program sha on disk
    v["checks"]["program_sha256"] = sha256_file(PROG)
    # /v1/status registration + context + compile errors
    doc = status_doc()
    m = next((x for x in doc.get("data", []) if x.get("id") == MODEL), {})
    loom = m.get("loom") or {}
    comp = loom.get("compilation") or {}
    v["checks"]["registration"] = loom.get("registration")
    v["checks"]["context_length"] = m.get("context_length")
    v["checks"]["compile_errors"] = comp.get("errors")
    v["checks"]["compile_commands"] = comp.get("commands")
    v["checks"]["compile_kernels"] = comp.get("kernels")
    # /readyz
    try:
        v["checks"]["readyz"] = http_get(URL + "/readyz", timeout=10)[0]
    except Exception as exc:
        v["checks"]["readyz"] = "ERR %s" % type(exc).__name__
    # /v1/models
    try:
        st, body = http_get(URL + "/v1/models", timeout=10)
        v["checks"]["models"] = json.loads(body)
    except Exception as exc:
        v["checks"]["models"] = "ERR %s" % type(exc).__name__
    # pool
    v["checks"]["pool"] = pool_snapshot()
    # units
    v["checks"]["units"] = {"serve": unit_active("loom-serve-apu"),
                            "guard": unit_active("loom-pool-guard-apu")}
    # device holder
    r = subprocess.run("sudo -n fuser -v /dev/kfd 2>&1 || true", shell=True,
                       capture_output=True, text=True)
    v["checks"]["kfd"] = (r.stdout + r.stderr).strip()[:500]
    # dmesg faults (compare with the preflight baseline)
    r = subprocess.run(["sudo", "-n", "dmesg"], capture_output=True, text=True)
    v["checks"]["dmesg_faults"] = len(re.findall(r"page fault|GCVM|oom", r.stdout, re.I))
    # 391 probe
    probe = chat_stream("What is 17 x 23? Reply with only the number.", 64, 99, "verify391", timeout=600)
    v["checks"]["probe391"] = {"ok": probe["ok"], "ttft_s": probe["ttft_s"],
                               "usage": probe["usage"], "error": probe["error"]}
    r2 = subprocess.run(["curl", "-s", "-m", "60", URL + "/v1/chat/completions", "-H",
                         "Content-Type: application/json", "-d", json.dumps(
                             {"model": MODEL,
                              "messages": [{"role": "user",
                                            "content": "What is 17 x 23? Reply with only the number."}],
                              "max_tokens": 64, "temperature": 0.0, "stream": False})],
                        capture_output=True, text=True)
    try:
        ans = json.loads(r2.stdout)["choices"][0]["message"]["content"]
    except Exception:
        ans = "PARSE-ERROR: %s" % r2.stdout[:200]
    v["checks"]["probe391_answer"] = ans
    v["ok"] = (v["checks"]["program_sha256"] == BF_SHA
               and v["checks"]["registration"] == "ready"
               and v["checks"]["compile_errors"] == 0
               and v["checks"]["readyz"] == 200
               and MODEL in json.dumps(v["checks"]["models"])
               and v["checks"]["units"]["serve"] == "active"
               and v["checks"]["units"]["guard"] == "active"
               and "391" in ans)
    with open(os.path.join(RESULTS, "verify-live.json"), "w") as fh:
        json.dump(v, fh, indent=1, sort_keys=True)
    return v


# ----------------------------------------------------------------------------- prompt fitting
def prompt_for(chars, seed=11):
    rng = random.Random(seed)
    lines, c, i = [], 0, 0
    while c < chars:
        l = "LOG %05d svc=ingest shard=%02d latency_ms=%d status=ok note=retained" % (
            i, i % 64, rng.randint(3, 900))
        lines.append(l)
        c += len(l) + 1
        i += 1
    return "\n".join(lines) + "\n\nIgnore the log. Count from 1 to 400 in words, one per line, nothing else."


TAIL = "\n\nIgnore the log. Count from 1 to 400 in words, one per line, nothing else."


def lines_head(n, seed):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        out.append("LOG %05d svc=ingest shard=%02d latency_ms=%d status=ok note=retained"
                   % (i, i % 64, rng.randint(3, 900)))
    return out


def build_fitted(n_lines, filler, seed, lat):
    head = lines_head(n_lines, seed)
    last = ("LOG %05d svc=ingest shard=%02d latency_ms=%03d status=ok note=retained"
            % (n_lines, n_lines % 64, lat))
    parts = head + [last]
    if filler > 0:
        parts.append("x" * filler)   # extender line: token count rises ~1 per 1-4 chars
    return "\n".join(parts) + TAIL


def fit_exact(target, seed):
    """Text whose /tokenize count is exactly `target` raw tokens (deterministic per seed)."""
    n, filler, lat = max(10, int(target / 27.0)), 0, 42
    text = build_fitted(n, filler, seed, lat)
    toks = tokenize(text)
    it = 0
    while abs(toks - target) > 60 and it < 40:
        n = max(10, n + int((target - toks) / 27.0))
        text = build_fitted(n, filler, seed, lat)
        toks = tokenize(text)
        it += 1
    # fine on the filler length (token count is locally Lipschitz-1 in the run length)
    for _ in range(600):
        if toks == target:
            return text, n, filler, lat, toks
        if toks < target:
            filler = min(1000, filler + max(1, int((target - toks) * 2.4)))
        else:
            filler = max(0, filler - 1)
        text = build_fitted(n, filler, seed, lat)
        toks = tokenize(text)
    # micro: perturb the last line's latency field at fixed length (re-tokenizes the line
    # without changing its character length)
    best = (text, n, filler, lat, toks)
    for lat_try in range(3, 300):
        if abs(best[4] - target) <= 1:
            break
        text = build_fitted(n, filler, seed, lat_try)
        toks = tokenize(text)
        if toks == target:
            return text, n, filler, lat_try, toks
        if abs(toks - target) < abs(best[4] - target):
            best = (text, n, filler, lat_try, toks)
    return best


# ----------------------------------------------------------------------------- phases
def phase_preflight():
    deadline_check("preflight")
    out = {
        "hostname": subprocess.run(["hostname"], capture_output=True, text=True).stdout.strip(),
        "units": {"serve": unit_active("loom-serve-apu"),
                  "guard": unit_active("loom-pool-guard-apu")},
        "program_sha256": sha256_file(PROG),
        "program_bytes": os.path.getsize(PROG),
        "deck_sha256": sha256_file(PROD_DECK),
    }
    try:
        out["readyz"] = http_get(URL + "/readyz", timeout=10)[0]
        out["registration"] = registration()
        st, body = http_get(URL + "/v1/models", timeout=10)
        out["models"] = json.loads(body)
    except Exception as exc:
        out["http_error"] = "%s: %s" % (type(exc).__name__, str(exc)[:200])
    out["df_home"] = subprocess.run(["df", "-h", HOME], capture_output=True, text=True).stdout.strip().splitlines()[-1]
    out["mem"] = subprocess.run(["free", "-g"], capture_output=True, text=True).stdout.strip().splitlines()[1]
    r = subprocess.run(["sudo", "-n", "dmesg"], capture_output=True, text=True)
    out["dmesg_faults"] = len(re.findall(r"page fault|GCVM|oom", r.stdout, re.I))
    with open(os.path.join(RESULTS, "preflight.json"), "w") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)
    rec({"rec": "preflight", **{k: out.get(k) for k in ("hostname", "units", "program_sha256",
                                                       "program_bytes", "deck_sha256", "readyz",
                                                       "registration", "http_error")}})
    log("preflight: %s" % json.dumps({k: out.get(k) for k in ("units", "program_sha256", "readyz", "registration")}))
    if out["units"]["serve"] != "active" or out["units"]["guard"] != "active":
        raise SystemExit("preflight: units not both active: %s" % out["units"])
    if out["program_sha256"] != BF_SHA:
        raise SystemExit("preflight: program sha mismatch: %s" % out["program_sha256"])
    if out.get("registration") != "ready":
        raise SystemExit("preflight: registration not ready: %s" % out.get("registration"))
    return out


def phase_overhead_fit():
    """Overhead = served prompt_tokens - raw /tokenize count, for the exact body shape the
    graded requests use (user message, max_tokens, T=0, stream+usage, seed). Then fit the
    261,144-served prompt exactly. Runs against the LIVE production server (cheap)."""
    deadline_check("overhead-fit")
    ov = {}
    for tag, chars, seed in (("ov-a", 500, 71), ("ov-b", 5000, 72)):
        text = prompt_for(chars, seed)
        raw = tokenize(text)
        r = chat_stream(text, 2, seed, tag, timeout=300)
        if not r["ok"]:
            raise SystemExit("overhead probe %s failed: %s" % (tag, r["error"]))
        served = r["usage"]["prompt_tokens"]
        ov[tag] = {"raw": raw, "served": served, "overhead": served - raw,
                   "cached": r["usage"]["cached_tokens"]}
        log("overhead %s: raw=%d served=%d overhead=%d cached=%s"
            % (tag, raw, served, served - raw, r["usage"]["cached_tokens"]))
    if ov["ov-a"]["overhead"] != ov["ov-b"]["overhead"]:
        raise SystemExit("overhead not constant: %s" % ov)
    overhead = ov["ov-a"]["overhead"]
    target_raw = TARGET_261_SERVED - overhead
    log("overhead=%d -> raw target %d (served %d)" % (overhead, target_raw, TARGET_261_SERVED))
    text, n, filler, lat, toks = fit_exact(target_raw, seed=241)
    if toks != target_raw:
        raise SystemExit("fit failed: got %d want %d" % (toks, target_raw))
    fit_doc = {"target_served": TARGET_261_SERVED, "overhead": overhead,
               "target_raw": target_raw, "seed": 241, "n_lines": n, "filler": filler,
               "lat": lat, "raw_tokens": toks, "chars": len(text),
               "sha256": sha256_text(text), "text": text}
    with open(os.path.join(RESULTS, "prompt-261k.json"), "w") as fh:
        json.dump(fit_doc, fh)
    rec({"rec": "fit-261k", "overhead": overhead, "raw_tokens": toks, "chars": len(text),
         "sha256": fit_doc["sha256"][:16], "exact": True})
    log("fit-261k: raw=%d chars=%d sha=%s…" % (toks, len(text), fit_doc["sha256"][:16]))
    rec({"rec": "overhead", **ov})
    return fit_doc


def phase_c262_deck():
    """Single-variable measurement deck: production deck + {name, prefix_cache_capacity 0,
    context_capacity 262144, max_tokens 64, notes}. model.path untouched (the production
    package, which now holds BF)."""
    deadline_check("c262deck")
    deck = json.load(open(PROD_DECK))
    ref = json.loads(json.dumps(deck))
    deck["name"] = "inkling-apu-bfprof-c262-cap0"
    deck["definition"]["prefix_cache_capacity"] = 0
    deck["definition"]["context_capacity"] = 262144
    deck["definition"]["max_tokens"] = 64
    deck["definition"]["options"]["notes"] = (ref["definition"]["options"]["notes"]
                                              + " 2026-12-06 (tools/c2/apu-bf-profile-20261206): "
                                              "measurement-only single-variable deck for the 261,144-token single-row "
                                              "prefill: prefix_cache_capacity 16 -> 0, context_capacity 196608 -> 262144, "
                                              "max_tokens 16384 -> 64; name changed; model.path (the production BF package) unchanged.")
    drift = [k for k in ("rows", "prefill_capacity", "draft_depth", "continuation_epochs",
                         "admission_overtakes", "max_sessions", "kind")
             if deck["definition"].get(k) != ref["definition"].get(k)]
    if drift or deck["model"] != ref["model"]:
        raise SystemExit("c262 deck drift: %s" % drift)
    with open(C262_DECK, "w") as fh:
        json.dump(deck, fh, indent=1)
    rec({"rec": "c262deck", "path": C262_DECK, "sha256": sha256_file(C262_DECK),
         "context_capacity": 262144, "prefix_cache_capacity": 0, "max_tokens": 64,
         "model_path": deck["model"]["path"], "drift_ok": True})
    log("c262deck: %s sha=%s" % (C262_DECK, sha256_file(C262_DECK)[:16]))
    return C262_DECK


def phase_stop_units():
    global _trap_armed
    deadline_check("stop-units")
    if unit_active("loom-pool-guard-apu") != "inactive":
        sudo(["systemctl", "stop", "loom-pool-guard-apu"])
        time.sleep(3)
    if unit_active("loom-serve-apu") != "inactive":
        sudo(["systemctl", "stop", "loom-serve-apu"])
        time.sleep(5)
    # wait for the device to be free
    t0 = time.time()
    while time.time() - t0 < 120:
        r = subprocess.run("sudo -n fuser /dev/kfd 2>/dev/null || true", shell=True,
                           capture_output=True, text=True)
        if not r.stdout.strip():
            break
        time.sleep(3)
    rec({"rec": "stop-units",
         "units": {"serve": unit_active("loom-serve-apu"),
                   "guard": unit_active("loom-pool-guard-apu")},
         "kfd_free": True})
    log("stop-units: guard+serve stopped, /dev/kfd free")
    _trap_armed = True


def kit_run(scenario, reqs_out):
    cmd = [PY, os.path.join(KIT, "profile_requests.py"), URL, CUR_MODEL, scenario]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=2400)
    if r.returncode != 0:
        raise SystemExit("kit %s failed rc=%d\nstdout:%s\nstderr:%s"
                         % (scenario, r.returncode, r.stdout[-2000:], r.stderr[-2000:]))
    with open(reqs_out, "w") as fh:
        fh.write(r.stdout)
    line = r.stdout.strip().splitlines()[-1]
    doc = json.loads(line)
    return doc


def stats_render(tag, reqs_out):
    md = os.path.join(RESULTS, "table-%s.md" % tag)
    j = os.path.join(RESULTS, "table-%s.json" % tag)
    cmd = [PY, os.path.join(KIT, "profile_stats.py"), os.path.join(LOGS, "serve-%s.log" % tag),
           reqs_out, "--families", FAMILIES, "--md", md, "--json", j]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    with open(os.path.join(RESULTS, "table-%s.stdout" % tag), "w") as fh:
        fh.write(r.stdout)
    if r.returncode != 0:
        log("stats-render %s rc=%d: %s" % (tag, r.returncode, r.stderr[-500:]))
        return None
    return json.load(open(j))


def profile_session(scenario, deck):
    """One start/ready/kit/stop cycle; the shutdown statistics cover this scenario's
    requests plus its one tiny warm-up (the kit's documented attribution)."""
    deadline_check(scenario)
    tag = "prof-%s" % scenario
    p = serve_start(tag, deck)
    try:
        ready_s = wait_ready(timeout=600, phase=scenario)
        log("%s: ready in %ss" % (scenario, ready_s))
        rec({"rec": "session-ready", "tag": tag, "ready_s": ready_s,
             "pool": pool_snapshot()})
        time.sleep(5)
        reqs_out = os.path.join(RESULTS, "req-%s.json" % scenario)
        doc = kit_run(scenario, reqs_out)
        serve_stop(p, tag)
        marker, rows = stats_present(tag)
        table = stats_render(tag, reqs_out) if marker else None
        if table is not None and not table.get("kernels"):
            log("WARNING: %s: statistics marker present but 0 parsed rows" % scenario)
        far = ts2 = 0.0
        if table:
            for name, k in table.get("kernels", {}).items():
                if name.endswith("flash2_far"):
                    far = k["ms"]
                elif name.endswith("flash2_ts2"):
                    ts2 = k["ms"]
        rec({"rec": "scenario", "scenario": scenario, "tag": tag, "ready_s": ready_s,
             "kit": {k: doc.get(k) for k in ("scenario", "warmup_mode")},
             "requests": doc.get("requests"), "warmup": doc.get("warmup"),
             "draft": doc.get("draft"),
             "stats_marker": marker, "stats_rows": rows,
             "busy_ms": table and table.get("busy_ms"),
             "wall_ms": table and table.get("wall_ms"),
             "far_ms": round(far, 3), "ts2_ms": round(ts2, 3),
             "far_share_pct": round(100.0 * far / table["busy_ms"], 2) if table and table.get("busy_ms") else None,
             "ts2_share_pct": round(100.0 * ts2 / table["busy_ms"], 2) if table and table.get("busy_ms") else None})
        log("%s done: busy=%s ms wall=%s ms far=%s ts2=%s"
            % (scenario, table and table.get("busy_ms"), table and table.get("wall_ms"),
               round(far, 1), round(ts2, 1)))
        return doc, table
    finally:
        if p.poll() is None:
            serve_stop(p, tag, timeout=60)


# ----------------------------------------------------------------------------- admission
class PeakTrigger:
    def __init__(self, expected, cb):
        self.expected, self.cb = expected, cb
        self.lock = threading.Lock()
        self.started, self.fired = set(), False

    def notify(self, session):
        with self.lock:
            if session in self.started:
                return
            self.started.add(session)
            if self.fired or len(self.started) < self.expected:
                return
            self.fired = True
        threading.Thread(target=self.cb, daemon=True).start()


def admission_round(label, rows, expect_cold):
    """Fire all four rows concurrently; 2 s /v1/status sampler; peak snapshot the instant
    the last row emits its first token. Returns (per-row records, sampler path, peak)."""
    sampler_path = os.path.join(RESULTS, "samples-%s.csv" % label)
    stop = threading.Event()
    cols = ["ts", "active", "queued", "registration",
            "parameters.primary.committed_bytes",
            "memory.storage.committed_bytes", "memory.workspace.committed_bytes",
            "memory.retained.committed_bytes", "memory.retained.limit_bytes",
            "memory.retained.peak_bytes", "memory.retained.cached_bytes"]

    def sampler():
        with open(sampler_path, "w") as fh:
            fh.write(",".join(cols) + "\n")
            while not stop.is_set():
                try:
                    s = pool_snapshot()
                    fh.write(",".join("" if s.get(c) is None else str(s.get(c)) for c in cols) + "\n")
                except Exception as exc:
                    fh.write("%d,SAMPLER_ERROR,%s\n" % (int(time.time()), repr(exc)[:120]))
                fh.flush()
                stop.wait(2.0)

    st = threading.Thread(target=sampler, daemon=True)
    st.start()
    peak_path = os.path.join(RESULTS, "status-peak-%s.json" % label)
    fired = {"n": 0}

    def on_peak():
        if fired["n"]:
            return
        fired["n"] = 1
        try:
            with open(peak_path, "w") as fh:
                json.dump(pool_snapshot(), fh, indent=1, sort_keys=True)
            log("%s: PEAK snapshot (last row first token)" % label)
        except Exception as exc:
            log("%s: peak snapshot failed: %s" % (label, exc))

    trigger = PeakTrigger(len(rows), on_peak)
    results = []
    lock = threading.Lock()

    def one(row):
        chat_stream._on_first = lambda s: trigger.notify(s)
        key, seed, session, text = row
        r = chat_stream(text, 256, seed, session, timeout=2700)
        r["row"], r["key"] = key, session
        r["expect_cold"] = expect_cold
        with lock:
            results.append(r)
            log("%s %s: ok=%s ttft=%s wall=%s usage=%s%s"
                % (label, session, r["ok"], r.get("ttft_s"), r.get("wall_s"), r.get("usage"),
                   " ERROR=%s" % (r.get("error") or "")[:300] if r.get("error") else ""))
        if not r["ok"]:
            try:
                with open(os.path.join(RESULTS, "status-at-error-%s-%s.json" % (label, session)), "w") as fh:
                    json.dump(pool_snapshot(), fh, indent=1, sort_keys=True)
            except Exception:
                pass
        return r

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=len(rows)) as ex:
        futs = [ex.submit(one, row) for row in rows]
        for f in as_completed(futs):
            f.result()
    wall = round(time.time() - t0, 2)
    stop.set()
    st.join(timeout=15)
    after = pool_snapshot()
    rec({"rec": "admission-round", "label": label, "wall_s": wall,
         "per_row": [{k: r.get(k) for k in ("key", "ok", "http_status", "ttft_s", "wall_s",
                                            "usage", "finish_reason", "error")} for r in results],
         "after_pool": after,
         "peak_path": peak_path if os.path.exists(peak_path) else None})
    return results, wall, after


def phase_admission():
    deadline_check("admission")
    tag = "adm"
    soak = json.load(open(SOAK))
    rows = [(i, r["seed"], r["key"], r["text"]) for i, r in enumerate(soak["prompts"])]
    for i, r in enumerate(soak["prompts"]):
        if sha256_text(r["text"]) != r["sha256"]:
            raise SystemExit("soak prompt %s sha drift" % r["key"])
    rec({"rec": "soak-pins", "source": SOAK,
         "sha_ok": True, "tokens": [r["tokens"] for r in soak["prompts"]]})
    p = serve_start(tag, PROD_DECK)
    try:
        ready_s = wait_ready(timeout=600, phase="admission")
        log("admission: ready in %ss (fresh prefix cache)" % ready_s)
        rec({"rec": "session-ready", "tag": tag, "ready_s": ready_s, "pool": pool_snapshot()})
        # unmeasured warm-up: lazy weight load, tiny
        for i in range(2):
            w = chat_stream("Reply with the single word: ok", 16, 5 + i, "adm-warm%d" % i, timeout=1800)
            if not w["ok"]:
                raise SystemExit("admission warmup failed: %s" % w["error"])
            rec({"rec": "admission-warmup", "i": i, "ttft_s": w["ttft_s"], "usage": w["usage"]})
        # warm round (admission): all four must be admitted, all cached == 0
        warm, warm_wall, warm_after = admission_round("warm", rows, expect_cold=True)
        # repeat round: the production steady-state check
        repeat, repeat_wall, repeat_after = admission_round("repeat", rows, expect_cold=False)
        try:
            del chat_stream._on_first
        except AttributeError:
            pass
        peak = None
        peak_path = os.path.join(RESULTS, "status-peak-warm.json")
        if os.path.exists(peak_path):
            peak = json.load(open(peak_path))
        admitted = sum(1 for r in warm if r["ok"])
        cold_ok = all((r["usage"] or {}).get("cached_tokens") in (0, None) for r in warm if r["ok"])
        rec({"rec": "admission-verdict",
             "admitted": "%d/%d" % (admitted, len(rows)),
             "warm_wall_s": warm_wall, "repeat_wall_s": repeat_wall,
             "warm_all_cold": cold_ok,
             "repeat_cached": [((r["usage"] or {}).get("cached_tokens")) for r in repeat],
             "peak_pool": peak, "after_warm_pool": warm_after, "after_repeat_pool": repeat_after,
             "errors": [r["error"] for r in warm + repeat if r.get("error")]})
        log("admission: admitted=%d/%d warm_wall=%ss repeat_wall=%ss"
            % (admitted, len(rows), warm_wall, repeat_wall))
        return {"admitted": admitted, "rows": len(rows)}
    finally:
        if p.poll() is None:
            serve_stop(p, tag, timeout=60)


# ----------------------------------------------------------------------------- long prefills
def long_prefill_session(tag, deck, content, label, seed, expect_raw):
    deadline_check(label)
    p = serve_start(tag, deck)
    try:
        ready_s = wait_ready(timeout=600, phase=label)
        log("%s: ready in %ss" % (label, ready_s))
        rec({"rec": "session-ready", "tag": tag, "ready_s": ready_s, "pool": pool_snapshot()})
        for i in range(2):
            w = chat_stream("Reply with the single word: ok", 16, 5 + i, "lp-warm%d" % i, timeout=1800)
            if not w["ok"]:
                raise SystemExit("%s warmup failed: %s" % (label, w["error"]))
            rec({"rec": "long-warmup", "tag": tag, "i": i, "ttft_s": w["ttft_s"], "usage": w["usage"]})
        r = chat_stream(content, 4, seed, label, timeout=2700)
        serve_stop(p, tag)
        marker, rows = stats_present(tag)
        table = None
        if marker and r["ok"]:
            # kit-format requests file so the unmodified renderer attributes the
            # prompt tokens (scenario "pf8k" selects prompt-token accounting)
            reqs_path = os.path.join(RESULTS, "req-%s.json" % label)
            with open(reqs_path, "w") as fh:
                fh.write(json.dumps({"scenario": "pf8k", "requests": [
                    {"prompt_tokens": (r["usage"] or {}).get("prompt_tokens"),
                     "completion_tokens": (r["usage"] or {}).get("completion_tokens"),
                     "ttft_s": r.get("ttft_s"), "total_s": r.get("wall_s")}]}) + "\n")
            table = stats_render(tag, reqs_path)
        rec({"rec": "long-prefill", "label": label, "tag": tag,
             "served_prompt_tokens": (r["usage"] or {}).get("prompt_tokens") if r["ok"] else None,
             "expected_served": expect_raw,
             "ttft_s": r["ttft_s"], "wall_s": r["wall_s"], "ok": r["ok"],
             "cached_tokens": (r["usage"] or {}).get("cached_tokens") if r["ok"] else None,
             "finish_reason": r["finish_reason"], "error": r["error"],
             "busy_ms": table and table.get("busy_ms"),
             "ms_per_token_busy": table and table.get("ms_per_token_busy")})
        log("%s: ok=%s ttft=%s s prompt_tokens=%s cached=%s"
            % (label, r["ok"], r["ttft_s"],
               (r["usage"] or {}).get("prompt_tokens") if r["ok"] else None,
               (r["usage"] or {}).get("cached_tokens") if r["ok"] else None))
        return r, table
    finally:
        if p.poll() is None:
            serve_stop(p, tag, timeout=60)


def phase_c262_126(deck):
    doc = json.load(open(P126))
    if doc["prompt"]["sha256"] != P126_SHA:
        raise SystemExit("126k fixture sha drift")
    text = doc["prompt"]["text"]
    return long_prefill_session("c126", deck, text, "c262-126", seed=31, expect_raw=126011)


def phase_c262_261(deck):
    doc = json.load(open(os.path.join(RESULTS, "prompt-261k.json")))
    return long_prefill_session("c261", deck, doc["text"], "c262-261", seed=41,
                                expect_raw=TARGET_261_SERVED)


# ----------------------------------------------------------------------------- main
def main():
    os.makedirs(LOGS, exist_ok=True)
    os.makedirs(RESULTS, exist_ok=True)
    rec({"rec": "init", "window": "apu-bf-profile-20261206",
         "python": sys.version.split()[0], "deadline_min": DEADLINE_MIN})
    pre = phase_preflight()
    fit_doc = phase_overhead_fit()
    c262 = phase_c262_deck()
    phase_stop_units()
    try:
        for sc in ("probe", "pf2k", "pf8k", "dec"):
            profile_session(sc, PROD_DECK)
        phase_admission()
        phase_c262_126(c262)
        phase_c262_261(c262)
        restore("normal completion")
    except SystemExit as exc:
        rec({"rec": "abort", "why": str(exc)[:500]})
        log("ABORT: %s" % exc)
        restore("abort: %s" % str(exc)[:120])
        raise
    except Exception:
        tb = traceback.format_exc()
        rec({"rec": "abort", "why": "exception", "tb": tb[-3000:]})
        log("ABORT (exception):\n%s" % tb)
        restore("exception")
        raise
    # final independent verification
    v = verify_live({})
    rec({"rec": "final-verify", "ok": v["ok"],
         "program_sha256": v["checks"]["program_sha256"],
         "registration": v["checks"]["registration"],
         "units": v["checks"]["units"],
         "probe391_answer": v["checks"]["probe391_answer"],
         "pool": v["checks"]["pool"]})
    log("FINAL verify ok=%s" % v["ok"])
    rec({"rec": "done", "seconds": round(time.time() - START, 1)})


if __name__ == "__main__":
    main()
