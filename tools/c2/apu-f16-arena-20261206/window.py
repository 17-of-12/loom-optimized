#!/usr/bin/env python3
"""window.py — apu-f16-arena-20261206 serve window (strix-play, APU gfx1151).

Executes the registered protocol (PLAN.md, Stage 0-4) for the f16 arena variant
(`ours_f16.llm`, sha256 8b470204886afd5f…, built in the window's work/):

  Stage 0  refutation gate: stage the candidate package (production package +
           ours_f16.llm + the reference package's f16 storage.loom, which
           declares kv_position_bytes 2048), serve at --memory_bytes=64gib,
           read the pool back and assert  pool x 32,768 B == memory_bytes
           (expected pool 2,097,152; a 4,194,304 readback bills a 128 GiB pool
           and the arm is invalid -> stop before anything graded).
  Quality  three answerable keys (2k arith / 32k needle / 180k arith), fitted
           to exact served token counts, pinned once against the incumbent
           (production package, cap0), then 2 reps each against the candidate:
           budget 1024, finish == stop only, asserted non-empty content,
           content hash == pin. The reasoning channel is hashed separately and
           reported, never gated (expected to differ; the incumbent is
           documented non-deterministic in reasoning past one prefill epoch).
  Measure  261k single-row TTFT vs BF 289.002 s (c262 deck, per-kernel table);
           126k TTFT vs BF 106.013 s; 4x192K cold+repeat rounds (bfcache rule:
           4/4 cached >= 180,000, round wall, pool committed <= 58 GiB);
           pf8k + dec statistics pair for the far share (dispatch-events route,
           flush 100 ms; dropped_records read back and the busy total marked a
           lower bound whenever it is > 0, per docs/45-PROFILING-STACK.md).
  Gate     DEPLOY only if Stage 0 held, quality is 6/6, the 261k TTFT beats
           BF by the pre-registered 5 % margin (<= 274.552 s), 126k <= 0.98x,
           the 4x192K repeat round is within the bfcache bars. Otherwise KEEP-BF.

One process, hard timeouts, a global 150-min deadline. From stop-units onward
the restore path runs on every failure: production units up, ready, guard up,
verified. A failed restore is the first line of the report.

Pre-registered margin (plan_commit.json, written before the first graded
request): 261k TTFT ratio candidate/BF <= 0.95 (i.e. <= 274.552 s vs
289.002 s). Stated here at commit time, before any candidate measurement.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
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
BASE = os.path.join(HOME, "apu-f16-arena-20261206")
FIX = os.path.join(BASE, "fixtures")
DATA = os.path.join(BASE, "data")
LOGS = os.path.join(BASE, "logs")
RESULTS = os.path.join(BASE, "results")
KIT = "/home/austinsr/apu-bf-profile-20261206/kit/loom-benchmark/scripts"
FAMILIES = os.path.join(KIT, "profile_families.json")
PY = "/usr/bin/python3"
URL = "http://127.0.0.1:8402"
PROD_MODEL = "inkling-apu-pool64"
SERVE_BIN = "/home/austinsr/loom03/bin/loom-serve"
SERVE_CWD = "/home/austinsr/loom03"
SERVE_ENV_LD = "/home/austinsr/loom03/lib"
DEVICE = "amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295"

PROD_PKG = os.path.join(HOME, "models", "Inkling-attnv2-pool64")
PROD_PROG = os.path.join(PROD_PKG, "program", "llm.loom")
PROD_DECK = os.path.join(HOME, "loom-decks", "inkling-apu-pool64.json")
C262_REF_DECK = os.path.join(HOME, "loom-decks", "inkling-apu-bfprof-c262-cap0.json")
REF_PKG = os.path.join(HOME, "models", "Inkling-2-Mini-Swift-loom")
REF_STORAGE = os.path.join(REF_PKG, "program", "storage.loom")

CAND_PKG = os.path.join(HOME, "models", "Inkling-attnv2-f16arena-pool64")
DECK_DIR = os.path.join(HOME, "loom-decks")

BF_SHA = "854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360"
F16_PROG_SHA = "8b470204886afd5f8513fb21015372a161f8d88427897eb696bd5b2ea27fb39b"
REF_STORAGE_SHA = "d1b75d6420b892c6b297ed3f73331faa349f0f0f4f514e7a450d8f9327ebc666"
KIT_SHAS = {  # the bf-profile staged kit (byte-identical + the 2 documented deviations)
    "profile_requests.py": "2edf01f402619a26351a58bcc70dad690b6f04616845f0bdad1d9c1ae183991b",
    "profile_stats.py": "37b4ea706632788880e9d7c8b275526f2de8614c09143f11d8c92f02104e9f1a",
    "profile_families.json": "681ae210ed531de8577d904402c4653409a364e9cffeeb13d39c69eca999c9bb",
    "bench_common.py": "1c3f49f708e00a94b5c4aecd041f082b5987b5fd6b72a9a0d3728941c16648ff",
    "shell_command.py": "56d89ffa5e8b39e06b303811f52f1d42da748bc12ab350ae835babfbee7ac653",
}

MEMORY_BYTES = 68_719_476_736        # --memory_bytes=64gib
KV_POSITION_BYTES_EXPECTED = 2048    # f16 storage.loom declares
PLANE_COUNT_EXPECTED = 16
B_PER_POS = KV_POSITION_BYTES_EXPECTED * PLANE_COUNT_EXPECTED   # 32,768
POOL_EXPECTED = MEMORY_BYTES // B_PER_POS                        # 2,097,152
POOL_WRONG = MEMORY_BYTES // 16384                               # 4,194,304 (fp8-derived; 128 GiB billing)
POOL_GATE_GIB = 58 * 1024 ** 3                                   # 62,277,025,792 B

# BF baselines (apu-bf-profile-20261206, program 854354a3, this box)
BF_261_TTFT = 289.002
BF_126_TTFT = 106.013
BF_REPEAT_WALL = 58.96
BF_WARM_WALL = 960.87
MARGIN_261 = 0.95
MARGIN_126 = 0.98
T261_BAR = round(MARGIN_261 * BF_261_TTFT, 3)   # 274.552
T126_BAR = round(MARGIN_126 * BF_126_TTFT, 3)   # 103.893
REPEAT_WALL_BAR = 59.0
REPEAT_CACHED_BAR = 180_000

# quality keys: (tag, check, served-token target). 180,045 fits the cap0 deck's
# 196,608 context with the 1024 budget; the 262,144-ctx deck is for 261k only.
KEYS = [("2k", "arith", 2005), ("32k", "needle", 32780), ("180k", "arith", 180045)]
QUALITY_MT = 1024

NEEDLE = "GOLDEN-HERON-4471"
ARITH_TAIL = "\n\nIgnore the log. What is 17 x 23? Reply with only the number."
NEEDLE_TAIL = ("\n\nIgnore the log. What was the needle? Reply with exactly the "
               "needle string and nothing else.")

DEADLINE_MIN = 150
RECORDS = os.path.join(RESULTS, "records.jsonl")
PLAN_COMMIT = os.path.join(DATA, "plan_commit.json")
QUALITY_KEYS = os.path.join(DATA, "quality_keys.json")
PINS = os.path.join(DATA, "pins.json")
DECISION = os.path.join(DATA, "decision.json")

START = time.time()
_lock = threading.Lock()


def log(msg):
    print("%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg), flush=True)


def rec(d):
    d = dict(d, utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    with _lock:
        os.makedirs(RESULTS, exist_ok=True)
        with open(RECORDS, "a") as fh:
            fh.write(json.dumps(d, sort_keys=True) + "\n")


def deadline_check(phase):
    left = (START + DEADLINE_MIN * 60) - time.time()
    if left < 0:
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
class Serve(object):
    """The current manual serve: base url + model id (the deck's name field)."""
    def __init__(self, url, model):
        self.url = url
        self.model = model


CUR = None  # Serve; None while the production unit is up


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def http_post_json(url, body, timeout=600):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


def tokenize(text, timeout=300):
    st, body = http_post_json(CUR.url + "/tokenize",
                              {"model": CUR.model, "content": text}, timeout)
    return len(json.loads(body)["tokens"])


def status_doc(timeout=30):
    st, body = http_get(CUR.url + "/v1/status", timeout)
    return json.loads(body)


def registration(timeout=20):
    try:
        doc = status_doc(timeout)
    except Exception:
        return None
    for m in doc.get("data", []):
        if m.get("id") == CUR.model:
            return (m.get("loom") or {}).get("registration")
    return None


def compile_errors(timeout=20):
    try:
        doc = status_doc(timeout)
    except Exception:
        return None
    for m in doc.get("data", []):
        if m.get("id") == CUR.model:
            return ((m.get("loom") or {}).get("compilation") or {}).get("errors")
    return None


def pool_snapshot():
    doc = status_doc()
    data = doc.get("data") or []
    model = next((m for m in data if m.get("id") == CUR.model), data[0] if data else {})
    loom = model.get("loom") or {}
    pools = ((doc.get("server") or {}).get("resources") or {}).get("pools") or []
    pool = next((p for p in pools if p.get("key") == loom.get("pool")), pools[0] if pools else None)
    mem = (pool or {}).get("memory") or {}
    params = (loom.get("parameters") or model.get("parameters") or {}).get("primary") or {}
    state = (loom.get("status") or model.get("status") or {})
    out = {"active_requests": state.get("active_requests"),
           "queued_requests": state.get("queued_requests"),
           "registration": loom.get("registration"),
           "parameters.primary.committed_bytes": params.get("committed_bytes")}
    for cls in ("storage", "workspace", "retained"):
        out["memory.%s.committed_bytes" % cls] = (mem.get(cls) or {}).get("committed_bytes")
    for field in ("limit_bytes", "reserved_bytes", "peak_bytes", "cached_bytes"):
        out["memory.retained.%s" % field] = (mem.get("retained") or {}).get(field)
    return out


def wait_ready(timeout=900, phase="ready"):
    t0 = time.time()
    while time.time() - t0 < timeout:
        deadline_check(phase)
        reg = None
        readyz = None
        try:
            reg = registration()
            readyz = http_get(CUR.url + "/readyz", timeout=10)[0]
        except Exception:
            pass
        if reg == "ready" and readyz == 200:
            return round(time.time() - t0, 1)
        time.sleep(3)
    raise SystemExit("not ready after %ds (reg=%s)" % (timeout, reg))


def chat_full(content, max_tokens, seed, session, timeout, stream=True):
    """One chat completion. Returns (record, content_text, reasoning_text)."""
    body = {"model": CUR.model, "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens, "temperature": 0.0, "seed": seed}
    if stream:
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}
    req = urllib.request.Request(CUR.url + "/v1/chat/completions",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": session})
    t0 = time.time()
    first, usage, finish, content_s, reasoning_s, http_status = None, None, None, "", "", None
    err = None
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        http_status = resp.status
        if stream:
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
                if delta.get("content"):
                    if first is None:
                        first = time.time()
                    content_s += delta["content"]
                if delta.get("reasoning_content"):
                    if first is None:
                        first = time.time()
                    reasoning_s += delta["reasoning_content"]
                finish = ch.get("finish_reason") or finish
        else:
            d = json.loads(resp.read().decode("utf-8", "replace"))
            first = time.time()
            usage = {"prompt_tokens": (d.get("usage") or {}).get("prompt_tokens"),
                     "completion_tokens": (d.get("usage") or {}).get("completion_tokens"),
                     "cached_tokens": ((d.get("usage") or {}).get("prompt_tokens_details") or {})
                     .get("cached_tokens")}
            msg = ((d.get("choices") or [{}])[0]).get("message") or {}
            content_s = msg.get("content") or ""
            reasoning_s = msg.get("reasoning_content") or ""
            finish = ((d.get("choices") or [{}])[0]).get("finish_reason")
        t1 = time.time()
        r = {"ok": True, "http_status": http_status,
             "ttft_s": round((first or t1) - t0, 3), "wall_s": round(t1 - t0, 3),
             "usage": usage, "finish_reason": finish, "error": None,
             "content_len": len(content_s), "reasoning_len": len(reasoning_s)}
        return r, content_s, reasoning_s
    except urllib.error.HTTPError as exc:
        t1 = time.time()
        try:
            err_body = exc.read().decode("utf-8", "replace")[:1500]
        except Exception:
            err_body = ""
        r = {"ok": False, "http_status": exc.code,
             "ttft_s": round(first - t0, 3) if first else None, "wall_s": round(t1 - t0, 3),
             "usage": usage, "finish_reason": finish,
             "error": "HTTPError %s: %s" % (exc.code, err_body),
             "content_len": len(content_s), "reasoning_len": len(reasoning_s)}
        return r, content_s, reasoning_s
    except Exception as exc:
        t1 = time.time()
        r = {"ok": False, "http_status": None,
             "ttft_s": round(first - t0, 3) if first else None, "wall_s": round(t1 - t0, 3),
             "usage": usage, "finish_reason": finish,
             "error": "%s: %s" % (type(exc).__name__, str(exc)[:500]),
             "content_len": len(content_s), "reasoning_len": len(reasoning_s)}
        return r, content_s, reasoning_s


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


def dmesg_faults():
    r = subprocess.run(["sudo", "-n", "dmesg"], capture_output=True, text=True)
    return len(re.findall(r"page fault|GCVM|oom", r.stdout, re.I))


def serve_start(tag, deck, stats):
    """Manual loom-serve session. stats=True adds the three profiling flags."""
    global CUR
    port_free()
    os.makedirs(LOGS, exist_ok=True)
    CUR = Serve(URL, json.load(open(deck)).get("name"))
    logf = open(os.path.join(LOGS, "serve-%s.log" % tag), "wb")
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = SERVE_ENV_LD
    cmd = [SERVE_BIN, "--device=%s" % DEVICE, "--model=%s" % deck,
           "--pool_backing=elastic", "--parameter_idle_ms=0",
           "--memory_bytes=64gib", "--listen=0.0.0.0:8402"]
    if stats:
        cmd += ["--device_profiling_mode=dispatch-events", "--print_device_statistics",
                "--device_profiling_flush_interval_ms=100"]
    p = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT, cwd=SERVE_CWD,
                         env=env, start_new_session=True)
    rec({"rec": "serve-start", "tag": tag, "deck": deck, "model": CUR.model,
         "pid": p.pid, "cmd": cmd})
    return p


def serve_stop(p, tag, timeout=240):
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
    rec({"rec": "serve-stop", "tag": tag, "rc": p.returncode,
         "seconds": round(time.time() - t0, 1), "killed": killed})


def serve_log(tag):
    with open(os.path.join(LOGS, "serve-%s.log" % tag), errors="replace") as fh:
        return fh.read()


def stats_summary(tag):
    """Parse the HAL statistics header: rows, dropped_records, busy total."""
    text = serve_log(tag)
    m = re.search(r"IREE HAL device statistics:", text)
    hdr = {}
    for key in ("aggregate_rows", "dropped_records", "dispatch_function_total"):
        mm = re.search(r"%s=([\d.]+)(?: (\w+))?" % key, text)
        if mm:
            hdr[key] = (mm.group(1) + " " + mm.group(2)) if mm.group(2) else int(mm.group(1))
    rows = len(re.findall(r"^session=\d+ dispatch ", text, re.M))
    rec({"rec": "stats-check", "tag": tag, "marker": bool(m), "rows": rows, **hdr})
    return {"marker": bool(m), "rows": rows, **hdr}


# ----------------------------------------------------------------------------- restore / verify
def restore(reason):
    global CUR
    CUR = Serve(URL, PROD_MODEL)
    log("RESTORE (%s): starting loom-serve-apu" % reason)
    out = {"reason": reason, "steps": {}}
    try:
        if unit_active("loom-serve-apu") != "active":
            sudo(["systemctl", "start", "loom-serve-apu"])
        t0 = time.time()
        ready_s = None
        while time.time() - t0 < 900:
            reg = None
            try:
                reg = registration()
                readyz = http_get(CUR.url + "/readyz", timeout=10)[0]
            except Exception:
                pass
            if reg == "ready" and readyz == 200:
                ready_s = round(time.time() - t0, 1)
                break
            time.sleep(3)
        out["steps"]["serve_ready_s"] = ready_s
        if ready_s is None:
            raise SystemExit("serve not ready after 900 s")
        if unit_active("loom-pool-guard-apu") != "active":
            sudo(["systemctl", "start", "loom-pool-guard-apu"])
        time.sleep(5)
        out["steps"]["units"] = {"serve": unit_active("loom-serve-apu"),
                                 "guard": unit_active("loom-pool-guard-apu")}
        v = verify_live(out)
        out["verify"] = v
        rec({"rec": "restore", "reason": reason, "steps": out["steps"],
             "verify_ok": v["ok"]})
        log("RESTORE done: units=%s verify_ok=%s" % (out["steps"]["units"], v["ok"]))
        return out
    except Exception as exc:
        out["failed"] = "%s: %s" % (type(exc).__name__, str(exc)[:300])
        rec({"rec": "restore-failed", "reason": reason, "failed": out["failed"]})
        log("RESTORE FAILED: %s" % out["failed"])
        return out


def verify_live(out):
    v = {"ok": True, "checks": {}}
    v["checks"]["program_sha256"] = sha256_file(PROD_PROG)
    doc = status_doc()
    m = next((x for x in doc.get("data", []) if x.get("id") == PROD_MODEL), {})
    loom = m.get("loom") or {}
    comp = loom.get("compilation") or {}
    v["checks"]["registration"] = loom.get("registration")
    v["checks"]["context_length"] = m.get("context_length")
    v["checks"]["compile_errors"] = comp.get("errors")
    v["checks"]["compile_kernels"] = comp.get("kernels")
    try:
        v["checks"]["readyz"] = http_get(CUR.url + "/readyz", timeout=10)[0]
    except Exception as exc:
        v["checks"]["readyz"] = "ERR %s" % type(exc).__name__
    try:
        st, body = http_get(CUR.url + "/v1/models", timeout=10)
        v["checks"]["models"] = json.loads(body)
    except Exception as exc:
        v["checks"]["models"] = "ERR %s" % type(exc).__name__
    v["checks"]["pool"] = pool_snapshot()
    v["checks"]["units"] = {"serve": unit_active("loom-serve-apu"),
                            "guard": unit_active("loom-pool-guard-apu")}
    r = subprocess.run("sudo -n fuser -v /dev/kfd 2>&1 || true", shell=True,
                       capture_output=True, text=True)
    v["checks"]["kfd"] = (r.stdout + r.stderr).strip()[:500]
    v["checks"]["dmesg_faults"] = dmesg_faults()
    probe = chat_full("What is 17 x 23? Reply with only the number.", 64, 99,
                      "verify391", timeout=600, stream=False)
    v["checks"]["probe391"] = {"ok": probe[0]["ok"], "ttft_s": probe[0]["ttft_s"],
                               "usage": probe[0]["usage"], "error": probe[0]["error"]}
    v["checks"]["probe391_answer"] = probe[1]
    v["ok"] = (v["checks"]["program_sha256"] == BF_SHA
               and v["checks"]["registration"] == "ready"
               and v["checks"]["compile_errors"] == 0
               and v["checks"]["readyz"] == 200
               and PROD_MODEL in json.dumps(v["checks"]["models"])
               and v["checks"]["units"]["serve"] == "active"
               and v["checks"]["units"]["guard"] == "active"
               and "391" in probe[1])
    with open(os.path.join(RESULTS, "verify-live.json"), "w") as fh:
        json.dump(v, fh, indent=1, sort_keys=True)
    return v


# ----------------------------------------------------------------------------- prompt building
def log_lines(chars, seed=11, needle_at=None):
    rng = random.Random(seed)
    lines, c, i = [], 0, 0
    while c < chars:
        l = "LOG %05d svc=ingest shard=%02d latency_ms=%d status=ok note=retained" % (
            i, i % 64, rng.randint(3, 900))
        if needle_at is not None and i == needle_at:
            l = "The needle is %s." % NEEDLE
        lines.append(l)
        c += len(l) + 1
        i += 1
    return lines


def quality_prompt(check, chars, seed=11):
    if check == "needle":
        lines = log_lines(chars, seed=seed)
        n = int(len(lines) * 0.97)
        lines[n] = "The needle is %s." % NEEDLE
        return "\n".join(lines) + NEEDLE_TAIL
    return "\n".join(log_lines(chars, seed=seed)) + ARITH_TAIL


def log_lines_exact(L, seed=11):
    """Exactly L deterministic log lines (token count depends only on L, seed)."""
    rng = random.Random(seed)
    return ["LOG %05d svc=ingest shard=%02d latency_ms=%d status=ok note=retained" % (
        i, i % 64, rng.randint(3, 900)) for i in range(L)]


def fit_key(tag, check, target_served, overhead, seed):
    """Text whose served prompt_tokens is exactly target_served.

    Structure: L deterministic log lines, an optional line of N " pad" tokens,
    then the question tail. The char-budget builder is a step function with
    ~20-token jumps (line granularity), so it cannot hit an arbitrary target;
    the pad line tokenizes one token per " pad" (calibrated below), making
    tokens = base(L) + N exactly solvable in (L, N)."""
    target_raw = target_served - overhead
    tail = NEEDLE_TAIL if check == "needle" else ARITH_TAIL

    def build(L, N):
        lines = log_lines_exact(L, seed=seed)
        if check == "needle":
            lines[int(L * 0.97)] = "The needle is %s." % NEEDLE
        text = "\n".join(lines)
        if N:
            text += "\n" + " pad" * N
        return text + tail

    # calibrate the per-line cost (a log line is ~25 tokens, not a round
    # number; the BPE cost also varies a little line to line)
    b10 = tokenize(build(10, 0))
    b20 = tokenize(build(20, 0))
    line_cost = (b20 - b10) / 10.0
    rec({"rec": "fit-calibrate", "tag": tag, "b10": b10, "b20": b20,
         "line_cost": line_cost, "f50_L10": tokenize(build(10, 50))})
    # aim for a mid-range pad run so line-cost estimation error is absorbed
    L = max(10, int((target_raw - 3100) / line_cost))

    def solve(Li):
        # two non-zero points: the per-pad increment (both include the pad
        # line's newline) and the per-L intercept
        f50 = tokenize(build(Li, 50))
        f100 = tokenize(build(Li, 100))
        slope = (f100 - f50) / 50.0
        intercept = f50 - 50 * slope
        Nf = (target_raw - intercept) / slope
        N = int(round(Nf))
        if 0 <= N <= 6000 and abs(N - Nf) < 0.51 and tokenize(build(Li, N)) == target_raw:
            return N
        return None

    found = None
    for span in (20, 80, 200):
        for dl in range(-span, span + 1):
            Li = L + dl
            if Li < 10:
                continue
            N = solve(Li)
            if N is not None:
                found = (Li, N)
                break
        if found:
            break
    if found is None:
        raise SystemExit("fit %s failed: no (L, N) hits raw %d (line_cost %s)"
                         % (tag, target_raw, line_cost))
    Li, N = found
    text = build(Li, N)
    toks = tokenize(text)
    if toks != target_raw:
        raise SystemExit("fit %s final check failed: %d != %d" % (tag, toks, target_raw))
    return {"tag": tag, "check": check, "target_served": target_served, "seed": seed,
            "lines": Li, "pad_tokens": N, "chars": len(text), "raw_tokens": toks,
            "sha256": sha256_text(text), "text": text}


# ----------------------------------------------------------------------------- phases
def phase_preflight():
    global CUR
    deadline_check("preflight")
    out = {
        "hostname": subprocess.run(["hostname"], capture_output=True, text=True).stdout.strip(),
        "units": {"serve": unit_active("loom-serve-apu"),
                  "guard": unit_active("loom-pool-guard-apu")},
        "program_sha256": sha256_file(PROD_PROG),
        "program_bytes": os.path.getsize(PROD_PROG),
        "prod_storage_sha256": sha256_file(os.path.join(PROD_PKG, "program", "storage.loom")),
        "ref_storage_sha256": sha256_file(REF_STORAGE),
        "deck_sha256": sha256_file(PROD_DECK),
        "c262ref_deck_sha256": sha256_file(C262_REF_DECK),
    }
    try:
        CUR = Serve(URL, PROD_MODEL)
        out["readyz"] = http_get(URL + "/readyz", timeout=10)[0]
        out["registration"] = registration()
        st, body = http_get(URL + "/v1/models", timeout=10)
        out["models"] = json.loads(body)
        out["pool"] = pool_snapshot()
    except Exception as exc:
        out["http_error"] = "%s: %s" % (type(exc).__name__, str(exc)[:200])
    out["df_home"] = subprocess.run(["df", "-h", HOME], capture_output=True,
                                    text=True).stdout.strip().splitlines()[-1]
    out["mem"] = subprocess.run(["free", "-g"], capture_output=True,
                                text=True).stdout.strip().splitlines()[1]
    out["dmesg_faults"] = dmesg_faults()
    out["kit_shas"] = {k: sha256_file(os.path.join(KIT, k)) for k in KIT_SHAS}
    out["fixtures"] = {os.path.basename(f): sha256_file(os.path.join(FIX, f))
                       for f in sorted(os.listdir(FIX))}
    with open(os.path.join(RESULTS, "preflight.json"), "w") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)
    rec({"rec": "preflight", "units": out["units"], "program_sha256": out["program_sha256"],
         "readyz": out.get("readyz"), "registration": out.get("registration")})
    log("preflight: %s" % json.dumps({k: out.get(k) for k in
                                      ("units", "program_sha256", "readyz", "registration")}))
    if out["units"]["serve"] != "active" or out["units"]["guard"] != "active":
        raise SystemExit("preflight: units not both active: %s" % out["units"])
    if out["program_sha256"] != BF_SHA:
        raise SystemExit("preflight: program sha mismatch: %s" % out["program_sha256"])
    if out["ref_storage_sha256"] != REF_STORAGE_SHA:
        raise SystemExit("preflight: reference storage.loom sha drift: %s"
                         % out["ref_storage_sha256"])
    for k, want in KIT_SHAS.items():
        if out["kit_shas"].get(k) != want:
            raise SystemExit("preflight: kit %s sha drift: %s" % (k, out["kit_shas"].get(k)))
    if sha256_file(os.path.join(FIX, "ours_f16.llm")) != F16_PROG_SHA:
        raise SystemExit("preflight: ours_f16.llm fixture sha drift")
    if out.get("registration") != "ready":
        raise SystemExit("preflight: registration not ready: %s" % out.get("registration"))
    return out


def phase_protocol_commit():
    """Pre-register the margin + protocol (before the first graded request), then
    measure the template overhead and fit the three quality keys. Live on the
    production unit; the overhead probes and /tokenize calls are unmeasured."""
    deadline_check("protocol-commit")
    commit = {
        "window": "apu-f16-arena-20261206",
        "committed_before": "first graded request",
        "stage0": {
            "memory_bytes": MEMORY_BYTES,
            "kv_position_bytes_declared": KV_POSITION_BYTES_EXPECTED,
            "plane_count_declared": PLANE_COUNT_EXPECTED,
            "bytes_per_position": B_PER_POS,
            "expected_pool": POOL_EXPECTED,
            "invalid_pool": POOL_WRONG,
            "assert": "pool x 32768 == memory_bytes (68,719,476,736); a 4,194,304 readback "
                      "bills a 128 GiB pool -> stop, variant not servable",
        },
        "quality": {
            "keys": [{"tag": t, "check": c, "served_tokens": n} for t, c, n in KEYS],
            "max_tokens": QUALITY_MT,
            "rule": "per key x 2 reps against the candidate: ok, finish_reason == 'stop', "
                    "cached_tokens == 0, len(content) > 0, sha256(content) == pinned sha "
                    "(pinned from the incumbent, production package, cap0). Reasoning "
                    "channel hashed separately and reported, never gated (expected to "
                    "differ; documented incumbent non-determinism past one prefill epoch).",
        },
        "margins": {
            "bf_261_ttft_s": BF_261_TTFT,
            "bf_126_ttft_s": BF_126_TTFT,
            "bf_repeat_wall_s": BF_REPEAT_WALL,
            "bf_warm_wall_s": BF_WARM_WALL,
            "margin_261": MARGIN_261,
            "t261_bar_s": T261_BAR,
            "margin_126": MARGIN_126,
            "t126_bar_s": T126_BAR,
            "repeat_wall_bar_s": REPEAT_WALL_BAR,
            "repeat_cached_bar": REPEAT_CACHED_BAR,
            "pool_gate_bytes": POOL_GATE_GIB,
            "rule": "DEPLOY only if stage0 ok AND quality 6/6 AND 261k TTFT <= "
                    "%.3f s AND 126k TTFT <= %.3f s AND 4/4 admitted, warm all cached 0, "
                    "repeat 4/4 cached >= 180000, repeat wall <= %.1f s, peak retained "
                    "committed <= %d B. Otherwise KEEP-BF." % (T261_BAR, T126_BAR,
                                                               REPEAT_WALL_BAR, POOL_GATE_GIB),
        },
        "fixtures": {
            "ours_f16.llm": F16_PROG_SHA,
            "prompt-261k.json": sha256_file(os.path.join(FIX, "prompt-261k.json")),
            "prompt-126k.json": sha256_file(os.path.join(FIX, "prompt-126k.json")),
            "soakprompts.json": sha256_file(os.path.join(FIX, "soakprompts.json")),
            "ref_storage.loom": REF_STORAGE_SHA,
        },
    }
    os.makedirs(DATA, exist_ok=True)
    with open(PLAN_COMMIT, "w") as fh:
        json.dump(commit, fh, indent=1, sort_keys=True)
    rec({"rec": "plan-commit", "path": PLAN_COMMIT,
         "t261_bar_s": T261_BAR, "t126_bar_s": T126_BAR,
         "expected_pool": POOL_EXPECTED})
    log("plan-commit: margin 261k ratio<=%.2f (<= %.3f s); pool expected %d"
        % (MARGIN_261, T261_BAR, POOL_EXPECTED))

    # template overhead, same request shape as the graded requests (stream, mt 1024)
    ov = {}
    for tag, chars, seed in (("ov-a", 500, 71), ("ov-b", 5000, 72)):
        text = quality_prompt("arith", chars, seed=seed)
        raw = tokenize(text)
        r, _, _ = chat_full(text, QUALITY_MT, seed, "ov-%s" % tag, timeout=300)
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
    rec({"rec": "overhead", "value": overhead, **ov})

    keys = []
    for i, (tag, check, target) in enumerate(KEYS):
        k = fit_key(tag, check, target, overhead, seed=101 + i)
        keys.append(k)
        log("fit %s (%s): served target %d -> raw %d, chars %d, sha %s…"
            % (tag, check, target, k["raw_tokens"], k["chars"], k["sha256"][:16]))
    with open(QUALITY_KEYS, "w") as fh:
        json.dump({"overhead": overhead, "keys": keys}, fh)
    rec({"rec": "quality-keys", "overhead": overhead,
         "keys": [{k2: k.get(k2) for k2 in ("tag", "check", "target_served", "raw_tokens",
                                            "chars", "sha256")} for k in keys]})
    return keys


def make_deck(name, model_path, cap0, ctx, mt, base, notes):
    deck = json.load(open(base))
    ref = json.loads(json.dumps(deck))
    deck["name"] = name
    deck["model"]["path"] = model_path
    if cap0 is not None:
        deck["definition"]["prefix_cache_capacity"] = cap0
    if ctx is not None:
        deck["definition"]["context_capacity"] = ctx
    if mt is not None:
        deck["definition"]["max_tokens"] = mt
    deck["definition"]["options"]["notes"] = ref["definition"]["options"]["notes"] + " " + notes
    return deck, ref


def phase_stage_candidate():
    """Staging is pure disk: copy the production package, swap the two program
    files (llm.loom -> ours_f16.llm, storage.loom -> the reference f16 one),
    build the four single-variable decks. No builds on the box."""
    deadline_check("stage-candidate")
    if os.path.exists(CAND_PKG):
        raise SystemExit("stage: candidate package already exists; refusing to overwrite")
    subprocess.run(["cp", "-a", PROD_PKG, CAND_PKG], check=True)
    shutil_copy_programs()
    # verify: every file identical to production except the two swapped
    swapped = {"llm.loom", "storage.loom"}
    drift = []
    for root, dirs, files in os.walk(os.path.join(PROD_PKG, "program")):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), os.path.join(PROD_PKG, "program"))
            prod = os.path.join(PROD_PKG, "program", rel)
            cand = os.path.join(CAND_PKG, "program", rel)
            if rel in swapped:
                continue
            if os.path.islink(prod) or not os.path.isfile(prod):
                continue
            if sha256_file(prod) != sha256_file(cand):
                drift.append(rel)
    if drift:
        raise SystemExit("stage: unexpected program drift: %s" % drift)
    cand_llm = os.path.join(CAND_PKG, "program", "llm.loom")
    cand_storage = os.path.join(CAND_PKG, "program", "storage.loom")
    if sha256_file(cand_llm) != F16_PROG_SHA:
        raise SystemExit("stage: candidate llm.loom sha drift")
    if sha256_file(cand_storage) != REF_STORAGE_SHA:
        raise SystemExit("stage: candidate storage.loom sha drift")
    rec({"rec": "stage-package", "path": CAND_PKG, "llm_loom": F16_PROG_SHA[:16],
         "storage": REF_STORAGE_SHA[:16], "drift": None})
    log("stage-package: %s (llm.loom 8b470204…, storage.loom d1b75d64…)" % CAND_PKG)

    notes = ("2026-12-06 (tools/c2/apu-f16-arena-20261206): f16 arena serve window; "
             "model.path -> candidate package (ours_f16.llm + f16 storage.loom).")
    decks = {}
    # pin deck: production package, cap0 (pinned from the incumbent on a held path)
    d, ref = make_deck("inkling-apu-f16arena-pin",
                       os.path.join(PROD_PKG, "model.json"), 0, None, None, PROD_DECK, notes)
    _write_deck("f16arena-pin", d, ref)
    decks["pin"] = os.path.join(DECK_DIR, "inkling-apu-f16arena-pin.json")
    # quality/cap0 deck: candidate package, cap0, production ctx + max_tokens
    d, ref = make_deck("inkling-apu-f16arena-cap0",
                       os.path.join(CAND_PKG, "model.json"), 0, None, None, PROD_DECK, notes)
    _write_deck("f16arena-cap0", d, ref)
    decks["cap0"] = os.path.join(DECK_DIR, "inkling-apu-f16arena-cap0.json")
    # c262 deck: candidate package, cap0, ctx 262144, mt 64 (TTFT legs, bf-profile shape)
    d, ref = make_deck("inkling-apu-f16arena-c262",
                       os.path.join(CAND_PKG, "model.json"), 0, 262144, 64, C262_REF_DECK, notes)
    _write_deck("f16arena-c262", d, ref)
    decks["c262"] = os.path.join(DECK_DIR, "inkling-apu-f16arena-c262.json")
    # admission deck: candidate package, production shape (cap16, ctx 196608)
    d, ref = make_deck("inkling-apu-f16arena-192",
                       os.path.join(CAND_PKG, "model.json"), None, None, None, PROD_DECK, notes)
    _write_deck("f16arena-192", d, ref)
    decks["adm"] = os.path.join(DECK_DIR, "inkling-apu-f16arena-192.json")
    rec({"rec": "stage-decks", **decks})
    log("stage-decks: %s" % json.dumps(decks))
    return decks


def shutil_copy_programs():
    subprocess.run(["cp", os.path.join(FIX, "ours_f16.llm"),
                    os.path.join(CAND_PKG, "program", "llm.loom")], check=True)
    subprocess.run(["cp", REF_STORAGE,
                    os.path.join(CAND_PKG, "program", "storage.loom")], check=True)


def _write_deck(tag, deck, ref):
    path = os.path.join(DECK_DIR, deck["name"] + ".json")
    if os.path.exists(path):
        raise SystemExit("stage: deck already exists: %s" % path)
    drift = [k for k in ("rows", "prefill_capacity", "draft_depth", "continuation_epochs",
                         "admission_overtakes", "max_sessions", "kind", "context_capacity",
                         "max_tokens")
             if k not in ("context_capacity", "max_tokens")
             and deck["definition"].get(k) != ref["definition"].get(k)]
    drift += [k for k in ("context_capacity", "max_tokens")
              if deck["definition"].get(k) != ref["definition"].get(k)
              and deck["name"] != "inkling-apu-f16arena-c262"]
    model_drift = [k for k in ref["model"] if k != "path" and deck["model"].get(k) != ref["model"].get(k)]
    if drift or model_drift or deck["definition"]["prefix_cache_capacity"] not in (
            ref["definition"]["prefix_cache_capacity"], 0):
        raise SystemExit("stage: deck %s drift: %s %s" % (tag, drift, model_drift))
    with open(path, "w") as fh:
        json.dump(deck, fh, indent=1)
    rec({"rec": "deck", "tag": tag, "path": path, "sha256": sha256_file(path),
         "name": deck["name"], "model_path": deck["model"]["path"],
         "cap": deck["definition"]["prefix_cache_capacity"],
         "ctx": deck["definition"]["context_capacity"],
         "mt": deck["definition"]["max_tokens"]})


def phase_stop_units():
    deadline_check("stop-units")
    if unit_active("loom-pool-guard-apu") != "inactive":
        sudo(["systemctl", "stop", "loom-pool-guard-apu"])
        time.sleep(3)
    if unit_active("loom-serve-apu") != "inactive":
        sudo(["systemctl", "stop", "loom-serve-apu"])
        time.sleep(5)
    t0 = time.time()
    while time.time() - t0 < 120:
        r = subprocess.run("sudo -n fuser /dev/kfd 2>/dev/null || true", shell=True,
                           capture_output=True, text=True)
        if not r.stdout.strip():
            break
        time.sleep(3)
    rec({"rec": "stop-units",
         "units": {"serve": unit_active("loom-serve-apu"),
                   "guard": unit_active("loom-pool-guard-apu")}, "kfd_free": True})
    log("stop-units: guard+serve stopped, /dev/kfd free (TRAP ARMED)")


def parse_storage_geometry(path):
    """The constants storage.loom declares in @llm_storage body."""
    text = open(path, errors="replace").read()
    out = {}
    for name in ("kv_position_bytes", "plane_count", "block_bytes"):
        m = re.search(r"%s = scalar.constant (\d+) : i64" % name, text)
        if not m:
            raise SystemExit("stage0: cannot parse %s from %s" % (name, path))
        out[name] = int(m.group(1))
    return out


def phase_stage0_quality(decks, keys):
    """Stage 0 readback + assert on the first candidate serve, then the quality
    gate in the same session (cap0 deck, so every graded request is a held path)."""
    deadline_check("stage0-quality")
    tag = "q0"
    p = serve_start(tag, decks["cap0"], stats=False)
    try:
        ready_s = wait_ready(timeout=900, phase="stage0")
        log("stage0: ready in %ss (first candidate serve; cold compile included)" % ready_s)
        snap = pool_snapshot()
        rec({"rec": "session-ready", "tag": tag, "ready_s": ready_s, "pool": snap})

        # ---- Stage 0 readback (the serve cmd with --memory_bytes=64gib was
        # recorded at serve-start; memory_bytes_cmd below is that flag's value)
        st = status_doc()
        mem_limit = None
        pools = ((st.get("server") or {}).get("resources") or {}).get("pools") or []
        model0 = (st.get("data") or [{}])[0]
        loom0 = model0.get("loom") or {}
        pool0 = next((p for p in pools if p.get("key") == loom0.get("pool")),
                     pools[0] if pools else None)
        mem = (pool0 or {}).get("memory") or {}
        mem_limit = (mem.get("retained") or {}).get("limit_bytes")
        geom = parse_storage_geometry(os.path.join(CAND_PKG, "program", "storage.loom"))
        b_per_pos = geom["kv_position_bytes"] * geom["plane_count"]
        derived_pool = None if not mem_limit else mem_limit // b_per_pos
        assert_holds = (mem_limit == MEMORY_BYTES
                        and geom["kv_position_bytes"] == KV_POSITION_BYTES_EXPECTED
                        and geom["plane_count"] == PLANE_COUNT_EXPECTED
                        and derived_pool is not None
                        and derived_pool == POOL_EXPECTED
                        and derived_pool * b_per_pos == MEMORY_BYTES)
        dmesg_before = dmesg_faults()
        probe = chat_full("What is 17 x 23? Reply with only the number.", 64, 77,
                          "stage0-probe", timeout=900, stream=False)
        dmesg_after = dmesg_faults()
        stage0 = {
            "memory_bytes_cmd": MEMORY_BYTES,
            "memory_bytes_status": mem_limit,
            "storage_sha256": sha256_file(os.path.join(CAND_PKG, "program", "storage.loom")),
            "kv_position_bytes": geom["kv_position_bytes"],
            "plane_count": geom["plane_count"],
            "block_bytes_declared": geom["block_bytes"],
            "bytes_per_position": b_per_pos,
            "derived_pool": derived_pool,
            "expected_pool": POOL_EXPECTED,
            "wrong_pool_fp8_derived": POOL_WRONG,
            "assert_pool_x_32768_eq_memory_bytes": (derived_pool * b_per_pos) if derived_pool else None,
            "holds": assert_holds,
            "registration": snap.get("registration"),
            "compile_errors": compile_errors(),
            "readyz": 200,
            "probe_ok": probe[0]["ok"],
            "probe_answer": probe[1],
            "probe_ttft_s": probe[0]["ttft_s"],
            "dmesg_faults_before": dmesg_before,
            "dmesg_faults_after": dmesg_after,
        }
        rec({"rec": "stage0", **{k: stage0[k] for k in stage0 if k != "probe_answer"}})
        with open(os.path.join(DATA, "stage0.json"), "w") as fh:
            json.dump(stage0, fh, indent=1, sort_keys=True)
        log("stage0: mem=%s geom=(%d x %d) B/pos=%d derived_pool=%s expected=%d -> %s"
            % (mem_limit, geom["kv_position_bytes"], geom["plane_count"], b_per_pos,
               derived_pool, POOL_EXPECTED, "HOLDS" if assert_holds else "FAILS"))
        if not assert_holds:
            raise SystemExit("stage0 FAILED: variant not servable (see stage0.json); "
                             "stopping before any graded traffic")

        # ---- quality gate
        pins = json.load(open(PINS))
        rows = []
        for k in keys:
            tag2, check = k["tag"], k["check"]
            pin = pins[tag2]
            for rep in (1, 2):
                session = "q-%s-r%d" % (tag2, rep)
                r, content, reasoning = chat_full(k["text"], QUALITY_MT, 200 + rep, session,
                                                  timeout=2700)
                cached = (r["usage"] or {}).get("cached_tokens")
                content_sha = sha256_text(content)
                reasoning_sha = sha256_text(reasoning)
                ok = (r["ok"]
                      and r["finish_reason"] == "stop"
                      and len(content) > 0
                      and cached in (0, None)   # cap0 deck: no prefix records exist
                      and content_sha == pin["content_sha256"])
                row = {"tag": tag2, "rep": rep, "check": check, "ok": bool(ok),
                       "finish": r["finish_reason"], "cached": cached,
                       "content_len": len(content), "content": content[:400],
                       "content_sha256": content_sha, "pin_sha256": pin["content_sha256"],
                       "reasoning_sha256": reasoning_sha, "pin_reasoning_sha256": pin["reasoning_sha256"],
                       "usage": r["usage"], "ttft_s": r["ttft_s"], "wall_s": r["wall_s"],
                       "error": r["error"]}
                rows.append(row)
                rec({"rec": "quality-row", **row})
                log("quality %s r%d: ok=%s finish=%s cached=%s content_len=%d match=%s"
                    % (tag2, rep, ok, r["finish_reason"], cached, len(content),
                       content_sha == pin["content_sha256"]))
        quality = {"rows": rows, "clean": all(r["ok"] for r in rows),
                   "passed": sum(1 for r in rows if r["ok"]), "n": len(rows)}
        with open(os.path.join(RESULTS, "quality.json"), "w") as fh:
            json.dump(quality, fh, indent=1, sort_keys=True)
        rec({"rec": "quality", "clean": quality["clean"],
             "passed": "%d/%d" % (quality["passed"], quality["n"])})
        log("quality: %d/%d clean=%s" % (quality["passed"], quality["n"], quality["clean"]))
        return {"stage0": stage0, "quality": quality}
    finally:
        if p.poll() is None:
            serve_stop(p, tag, timeout=60)


def warmups(n=2, tag="w"):
    for i in range(n):
        r, _, _ = chat_full("Reply with the single word: ok", 16, 5 + i, "%s-warm%d" % (tag, i),
                            timeout=1800, stream=False)
        if not r["ok"]:
            raise SystemExit("%s warmup %d failed: %s" % (tag, i, r["error"]))
        rec({"rec": "warmup", "tag": tag, "i": i, "ttft_s": r["ttft_s"], "usage": r["usage"]})


def stats_table(tag, reqs_out):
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


def kernel_ms(table, suffix):
    if not table:
        return None
    for name, k in table.get("kernels", {}).items():
        if name.endswith(suffix):
            return k.get("ms")
    return None


def long_prefill(tag, deck, content, label, seed, expect_served, stats=True):
    deadline_check(label)
    p = serve_start(tag, deck, stats=stats)
    try:
        ready_s = wait_ready(timeout=900, phase=label)
        log("%s: ready in %ss" % (label, ready_s))
        rec({"rec": "session-ready", "tag": tag, "ready_s": ready_s, "pool": pool_snapshot()})
        warmups(2, tag)
        r, content_out, _ = chat_full(content, 4, seed, label, timeout=3000)
        serve_stop(p, tag)
        hdr = stats_summary(tag)
        table = None
        if hdr.get("marker") and r["ok"]:
            reqs_path = os.path.join(RESULTS, "req-%s.json" % label)
            with open(reqs_path, "w") as fh:
                fh.write(json.dumps({"scenario": "pf8k", "requests": [
                    {"prompt_tokens": (r["usage"] or {}).get("prompt_tokens"),
                     "completion_tokens": (r["usage"] or {}).get("completion_tokens"),
                     "ttft_s": r.get("ttft_s"), "total_s": r.get("wall_s")}]}) + "\n")
            table = stats_table(tag, reqs_path)
        far = kernel_ms(table, "flash2_far")
        ts2 = kernel_ms(table, "flash2_ts2")
        busy = table.get("busy_ms") if table else None
        rec({"rec": "long-prefill", "label": label, "tag": tag, "stats": hdr,
             "served_prompt_tokens": (r["usage"] or {}).get("prompt_tokens") if r["ok"] else None,
             "expected_served": expect_served,
             "ttft_s": r["ttft_s"], "wall_s": r["wall_s"], "ok": r["ok"],
             "cached_tokens": (r["usage"] or {}).get("cached_tokens") if r["ok"] else None,
             "finish_reason": r["finish_reason"], "error": r["error"],
             "busy_ms": busy, "far_ms": far, "ts2_ms": ts2,
             "far_share_pct": round(100.0 * far / busy, 2) if busy and far is not None else None,
             "ts2_share_pct": round(100.0 * ts2 / busy, 2) if busy and ts2 is not None else None})
        log("%s: ok=%s ttft=%s s tokens=%s far=%s (%s%%) busy=%s dropped=%s"
            % (label, r["ok"], r["ttft_s"],
               (r["usage"] or {}).get("prompt_tokens") if r["ok"] else None,
               far, ("%.1f" % (100.0 * far / busy)) if busy and far is not None else "?",
               busy, hdr.get("dropped_records")))
        return {"label": label, "ttft_s": r["ttft_s"], "ok": r["ok"],
                "served_prompt_tokens": (r["usage"] or {}).get("prompt_tokens"),
                "far_ms": far, "ts2_ms": ts2, "busy_ms": busy,
                "far_share_pct": (round(100.0 * far / busy, 2) if busy and far is not None else None),
                "dropped_records": hdr.get("dropped_records"), "table": table}
    finally:
        if p.poll() is None:
            serve_stop(p, tag, timeout=60)


class PeakTrigger(object):
    def __init__(self, expected, cb):
        self.expected, self.cb = expected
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
                    fh.write(",".join("" if s.get(c) is None else str(s.get(c))
                                      for c in cols) + "\n")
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
        key, seed, session, text = row
        trigger.notify(session)
        r, _, _ = chat_full(text, 256, seed, session, timeout=2700)
        r["row"], r["key"] = key, session
        r["expect_cold"] = expect_cold
        with lock:
            results.append(r)
            log("%s %s: ok=%s ttft=%s wall=%s usage=%s%s"
                % (label, session, r["ok"], r.get("ttft_s"), r.get("wall_s"), r.get("usage"),
                   " ERROR=%s" % (r.get("error") or "")[:300] if r.get("error") else ""))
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


def phase_admission(decks):
    deadline_check("admission")
    tag = "adm"
    soak = json.load(open(os.path.join(FIX, "soakprompts.json")))
    rows = [(i, r["seed"], r["key"], r["text"]) for i, r in enumerate(soak["prompts"])]
    for i, r in enumerate(soak["prompts"]):
        if sha256_text(r["text"]) != r["sha256"]:
            raise SystemExit("soak prompt %s sha drift" % r["key"])
    rec({"rec": "soak-pins", "sha_ok": True, "tokens": [r["tokens"] for r in soak["prompts"]]})
    p = serve_start(tag, decks["adm"], stats=False)
    try:
        ready_s = wait_ready(timeout=900, phase="admission")
        log("admission: ready in %ss (fresh prefix cache)" % ready_s)
        rec({"rec": "session-ready", "tag": tag, "ready_s": ready_s, "pool": pool_snapshot()})
        warmups(2, "adm")
        warm, warm_wall, warm_after = admission_round("warm", rows, expect_cold=True)
        repeat, repeat_wall, repeat_after = admission_round("repeat", rows, expect_cold=False)
        peak = None
        peak_path = os.path.join(RESULTS, "status-peak-warm.json")
        if os.path.exists(peak_path):
            peak = json.load(open(peak_path))
        # sampler peak (2 s resolution) as a second readback
        sampler_peak = 0
        with open(os.path.join(RESULTS, "samples-warm.csv")) as fh:
            for line in fh:
                parts = line.rsplit(",", 11)
                if len(parts) >= 2:
                    try:
                        sampler_peak = max(sampler_peak, int(parts[7]))
                    except (ValueError, IndexError):
                        pass
        admitted = sum(1 for r in warm if r["ok"])
        cold_ok = all((r["usage"] or {}).get("cached_tokens") in (0, None) for r in warm if r["ok"])
        peak_committed = max([x for x in (
            (peak or {}).get("memory.retained.committed_bytes"),
            warm_after.get("memory.retained.committed_bytes"),
            sampler_peak) if x is not None] or [None])
        rec({"rec": "admission-verdict",
             "admitted": "%d/%d" % (admitted, len(rows)),
             "warm_wall_s": warm_wall, "repeat_wall_s": repeat_wall,
             "warm_all_cold": cold_ok,
             "repeat_cached": [((r["usage"] or {}).get("cached_tokens")) for r in repeat],
             "peak_pool": peak, "sampler_peak_committed": sampler_peak,
             "peak_retained_committed": peak_committed,
             "pool_gate_bytes": POOL_GATE_GIB,
             "after_warm_pool": warm_after, "after_repeat_pool": repeat_after,
             "errors": [r["error"] for r in warm + repeat if r.get("error")]})
        log("admission: admitted=%d/%d warm_wall=%ss repeat_wall=%ss peak_committed=%s"
            % (admitted, len(rows), warm_wall, repeat_wall, peak_committed))
        return {"admitted": admitted, "rows": len(rows), "warm_wall_s": warm_wall,
                "repeat_wall_s": repeat_wall, "warm_all_cold": cold_ok,
                "repeat_cached": [((r["usage"] or {}).get("cached_tokens")) for r in repeat],
                "peak_retained_committed": peak_committed,
                "errors": [r["error"] for r in warm + repeat if r.get("error")]}
    finally:
        if p.poll() is None:
            serve_stop(p, tag, timeout=60)


def kit_scenario(scenario, deck):
    deadline_check(scenario)
    tag = "prof-%s" % scenario
    p = serve_start(tag, deck, stats=True)
    try:
        ready_s = wait_ready(timeout=900, phase=scenario)
        log("%s: ready in %ss" % (scenario, ready_s))
        rec({"rec": "session-ready", "tag": tag, "ready_s": ready_s, "pool": pool_snapshot()})
        time.sleep(5)
        reqs_out = os.path.join(RESULTS, "req-%s.json" % scenario)
        cmd = [PY, os.path.join(KIT, "profile_requests.py"), CUR.url, CUR.model, scenario]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=2400)
        if r.returncode != 0:
            raise SystemExit("kit %s failed rc=%d\nstdout:%s\nstderr:%s"
                             % (scenario, r.returncode, r.stdout[-2000:], r.stderr[-2000:]))
        with open(reqs_out, "w") as fh:
            fh.write(r.stdout)
        doc = json.loads(r.stdout.strip().splitlines()[-1])
        serve_stop(p, tag)
        hdr = stats_summary(tag)
        table = stats_table(tag, reqs_out) if hdr.get("marker") else None
        far = kernel_ms(table, "flash2_far")
        ts2 = kernel_ms(table, "flash2_ts2")
        busy = table.get("busy_ms") if table else None
        rec({"rec": "scenario", "scenario": scenario, "tag": tag, "stats": hdr,
             "requests": doc.get("requests"), "warmup": doc.get("warmup"),
             "busy_ms": busy, "wall_ms": table.get("wall_ms") if table else None,
             "far_ms": far, "ts2_ms": ts2,
             "far_share_pct": round(100.0 * far / busy, 2) if busy and far is not None else None,
             "ts2_share_pct": round(100.0 * ts2 / busy, 2) if busy and ts2 is not None else None})
        log("%s done: busy=%s ms far=%s (%s%%) dropped=%s"
            % (scenario, busy, far,
               ("%.1f" % (100.0 * far / busy)) if busy and far is not None else "?",
               hdr.get("dropped_records")))
        return {"scenario": scenario, "busy_ms": busy, "far_ms": far, "ts2_ms": ts2,
                "far_share_pct": (round(100.0 * far / busy, 2) if busy and far is not None else None),
                "dropped_records": hdr.get("dropped_records"), "table": table}
    finally:
        if p.poll() is None:
            serve_stop(p, tag, timeout=60)


# ----------------------------------------------------------------------------- gate
def phase_gate(stage0q, c261, c126, adm, pf8k, dec):
    deadline_check("gate")
    if any(x is None for x in (c261, c126, adm, pf8k, dec)):
        # a leg did not run (aborted earlier); the decision is keep-BF with evidence
        decision = {"verdict": "KEEP-BF", "final": True,
                    "reason": "measurement leg(s) missing; gates cannot be verified",
                    "checks": {"legs_missing": True},
                    "values": {"stage0": stage0q["stage0"]}}
        with open(DECISION, "w") as fh:
            json.dump(decision, fh, indent=1, sort_keys=True)
        rec({"rec": "gate", "verdict": "KEEP-BF", "legs_missing": True})
        log("GATE: KEEP-BF (legs missing)")
        return decision
    q = stage0q["quality"]
    checks = {
        "stage0_ok": bool(stage0q["stage0"]["holds"]),
        "quality_clean": bool(q["clean"]),
        "t261": c261["ok"] and c261["ttft_s"] is not None and c261["ttft_s"] <= T261_BAR,
        "t126": c126["ok"] and c126["ttft_s"] is not None and c126["ttft_s"] <= T126_BAR,
        "admission": (adm["admitted"] == 4 and adm["warm_all_cold"]
                      and len(adm["repeat_cached"]) == 4
                      and all(c is not None and c >= REPEAT_CACHED_BAR for c in adm["repeat_cached"])
                      and adm["repeat_wall_s"] <= REPEAT_WALL_BAR
                      and adm["peak_retained_committed"] is not None
                      and adm["peak_retained_committed"] <= POOL_GATE_GIB
                      and not adm["errors"]),
        "far_table_present": (c261["far_ms"] is not None),
    }
    decision = {
        "checks": checks,
        "values": {
            "stage0": {k: stage0q["stage0"][k] for k in
                       ("memory_bytes_cmd", "memory_bytes_status", "kv_position_bytes",
                        "plane_count", "bytes_per_position", "derived_pool", "expected_pool")},
            "quality": {"passed": q["passed"], "n": q["n"],
                        "rows": [{k: r[k] for k in ("tag", "rep", "ok", "finish", "cached",
                                                     "content_len", "content_sha256",
                                                     "pin_sha256", "reasoning_sha256")}
                                 for r in q["rows"]]},
            "t261": {"ttft_s": c261["ttft_s"], "bar_s": T261_BAR, "bf_s": BF_261_TTFT,
                     "far_ms": c261["far_ms"], "far_share_pct": c261["far_share_pct"],
                     "dropped_records": c261["dropped_records"]},
            "t126": {"ttft_s": c126["ttft_s"], "bar_s": T126_BAR, "bf_s": BF_126_TTFT,
                     "far_ms": c126["far_ms"], "far_share_pct": c126["far_share_pct"],
                     "dropped_records": c126["dropped_records"]},
            "admission": adm,
            "pf8k": {k: pf8k[k] for k in ("busy_ms", "far_ms", "ts2_ms", "far_share_pct",
                                          "dropped_records")},
            "dec": {k: dec[k] for k in ("busy_ms", "far_ms", "ts2_ms", "far_share_pct",
                                        "dropped_records")},
        },
        "final": True,
    }
    if not checks["stage0_ok"]:
        decision["verdict"] = "NOT-SERVABLE"
        decision["reason"] = "Stage 0 refutation: pool x 32,768 != memory_bytes; the variant " \
                             "is not servable. That is the window's finding."
    elif all(checks.values()):
        decision["verdict"] = "DEPLOY"
        decision["reason"] = "all gates passed"
    else:
        decision["verdict"] = "KEEP-BF"
        failed = [k for k, v in checks.items() if not v]
        decision["reason"] = "gate(s) failed: %s" % ", ".join(failed)
    with open(DECISION, "w") as fh:
        json.dump(decision, fh, indent=1, sort_keys=True)
    rec({"rec": "gate", "verdict": decision["verdict"], "checks": checks,
         "reason": decision["reason"]})
    log("GATE: %s — %s" % (decision["verdict"], decision["reason"]))
    return decision


def phase_deploy(decision):
    """Only on DEPLOY: atomic program swap into the production package, unit
    restart, verify. Backups kept next to the files."""
    global CUR
    deadline_check("deploy")
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    for name in ("llm.loom", "storage.loom"):
        src = os.path.join(CAND_PKG, "program", name)
        dst = os.path.join(PROD_PKG, "program", name)
        subprocess.run(["cp", dst, dst + ".pre-f16arena." + ts], check=True)
        tmp = dst + ".new"
        subprocess.run(["cp", src, tmp], check=True)
        os.replace(tmp, dst)
        rec({"rec": "deploy-swap", "file": name, "sha256": sha256_file(dst),
             "backup": dst + ".pre-f16arena." + ts})
    sudo(["systemctl", "restart", "loom-serve-apu"])
    if unit_active("loom-pool-guard-apu") != "active":
        sudo(["systemctl", "start", "loom-pool-guard-apu"])
    CUR = Serve(URL, PROD_MODEL)  # the unit serves the production deck's name
    v = verify_live({"reason": "deploy"})
    rec({"rec": "deploy-verify", "ok": v["ok"]})
    return v


# ----------------------------------------------------------------------------- main
def main():
    global CUR
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(LOGS, exist_ok=True)
    os.makedirs(RESULTS, exist_ok=True)
    rec({"rec": "init", "window": "apu-f16-arena-20261206",
         "python": sys.version.split()[0], "deadline_min": DEADLINE_MIN,
         "f16_prog_sha": F16_PROG_SHA[:16]})
    phase_preflight()
    phase_protocol_commit()
    phase_stop_units()
    stage0q = None
    c261 = c126 = adm = pf8k = dec = None
    try:
        decks = phase_stage_candidate()
        # pins: incumbent (production package) on the cap0 pin deck, held path
        CUR = None
        p = serve_start("pin", decks["pin"], stats=False)
        try:
            ready_s = wait_ready(timeout=900, phase="pin")
            log("pin: ready in %ss (production package, cap0)" % ready_s)
            warmups(1, "pin")
            pins = {}
            keys = json.load(open(QUALITY_KEYS))["keys"]
            for k in keys:
                session = "pin-%s" % k["tag"]
                r, content, reasoning = chat_full(k["text"], QUALITY_MT, 300, session,
                                                  timeout=2700)
                cached = (r["usage"] or {}).get("cached_tokens")
                valid = (r["ok"] and r["finish_reason"] == "stop"
                         and len(content) > 0 and cached in (0, None))
                pins[k["tag"]] = {"valid": bool(valid), "check": k["check"],
                                  "served_prompt_tokens": (r["usage"] or {}).get("prompt_tokens"),
                                  "finish": r["finish_reason"], "cached": cached,
                                  "content": content, "content_sha256": sha256_text(content),
                                  "reasoning_sha256": sha256_text(reasoning),
                                  "ttft_s": r["ttft_s"], "wall_s": r["wall_s"],
                                  "error": r["error"]}
                rec({"rec": "pin", "tag": k["tag"], "valid": valid, "finish": r["finish_reason"],
                     "cached": cached, "content": content[:200],
                     "content_sha256": pins[k["tag"]]["content_sha256"][:16]})
                log("pin %s: valid=%s content=%r finish=%s"
                    % (k["tag"], valid, content[:60], r["finish_reason"]))
                if not valid:
                    raise SystemExit("pin %s invalid (finish=%s content_len=%d cached=%s err=%s); "
                                     "the key is not answerable on a held path"
                                     % (k["tag"], r["finish_reason"], len(content), cached,
                                        r["error"]))
            with open(PINS, "w") as fh:
                json.dump(pins, fh, indent=1, sort_keys=True)
        finally:
            if p.poll() is None:
                serve_stop(p, "pin", timeout=60)

        stage0q = phase_stage0_quality(decks, keys)
        # measurements run regardless of the quality outcome: they are registered
        # measurements of the candidate arm and the report carries the numbers
        # either way (the deploy gate still requires quality clean).
        doc261 = json.load(open(os.path.join(FIX, "prompt-261k.json")))
        c261 = long_prefill("c261", decks["c262"], doc261["text"], "c262-261",
                            seed=41, expect_served=261144, stats=True)
        doc126 = json.load(open(os.path.join(FIX, "prompt-126k.json")))
        c126 = long_prefill("c126", decks["c262"], doc126["prompt"]["text"], "c262-126",
                            seed=31, expect_served=126011, stats=True)
        adm = phase_admission(decks)
        pf8k = kit_scenario("pf8k", decks["adm"])
        dec = kit_scenario("dec", decks["adm"])
        decision = phase_gate(stage0q, c261, c126, adm, pf8k, dec)
        if decision["verdict"] == "DEPLOY":
            phase_deploy(decision)
        else:
            restore("gate: %s" % decision["verdict"])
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
    # final independent verification (production back either way; the model id is
    # the production deck's name, not the last manual session's)
    CUR = Serve(URL, PROD_MODEL)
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
