#!/usr/bin/env python3
"""common.py — shared box machinery for the apu-moe-split128 window (2026-12-06) on strix-play.

Cloned (window-specific logic removed) from apu-bfcache-20261205/commonbd.py. Runs ON THE
BOX. Nothing in this module times a graded measurement or decides anything; the runner
sequences phases and gate.py is the only interpreter.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOW = os.path.dirname(HERE)                      # $HOME/apu-moe-split128-20261205
WORK = os.path.join(WINDOW, "work")                 # fixtures, module, dumps, timing
DATA = os.path.join(WINDOW, "data")

URL = "http://127.0.0.1:8402"
SERVE_UNIT = "/etc/systemd/system/loom-serve-apu.service"
GUARD_UNIT = "/etc/systemd/system/loom-pool-guard-apu.service"
DEV_URI = "amdgpu://id/000000e200000080ae8bb2b429a187f4"
LOOM_BENCH = "/home/austinsr/loom03/bin/loom-benchmark"
PY = "/usr/bin/python3"

PRODUCTION_PROGRAM_SHA = "854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360"
PRODUCTION_PROGRAM_SIZE = 5909119
PATCHED_PROGRAM_SHA = "2c8338842f9f2ca708b5fcf9facc199754538e3f40f246648935ab516a35254d"
OURS_PROGRAM_SHA = "4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef"

T = 4096          # prefill chunk tokens
TA = 32768        # assignment slots (t * 8)
K = 8             # top-k
E = 128           # experts
MAX_TILES = 640   # (TA/64 + 128)
MAX_ROWS = 40960  # MAX_TILES * 64
NFE = 1152        # feed-forward output dim (gu out rows per matrix)
NH = 2304         # hidden / gu input dim k
WG_BYTES = 382205952  # 128 experts * 2304 rows * 1296 B


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def log(msg):
    print("[%s] %s" % (now_iso(), msg), flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def http_json(path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def unit_execstart(unit_path=SERVE_UNIT):
    with open(unit_path) as fh:
        for line in fh:
            if line.startswith("ExecStart="):
                return line.rstrip("\n")
    raise SystemExit("no ExecStart in %s" % unit_path)


def readback():
    """What the live serve unit serves: deck, model.json, program sha/size (from the box)."""
    ex = unit_execstart()
    m = re.search(r"--model=(\S+)", ex)
    mem = re.search(r"--memory_bytes=(\S+)", ex)
    if not m:
        raise SystemExit("no --model in the serve unit ExecStart: %s" % ex)
    deck_path = m.group(1)
    deck = json.load(open(deck_path))
    model_path = deck["model"]["path"]
    pkg = os.path.dirname(model_path)
    prog = os.path.join(pkg, "program", "llm.loom")
    return {"deck_path": deck_path, "deck_sha256": sha256_file(deck_path),
            "model_json": model_path, "package": pkg,
            "program_sha256": sha256_file(prog),
            "program_size": os.path.getsize(prog),
            "memory_bytes": mem.group(1) if mem else None}


def units_active():
    out = subprocess.run(["systemctl", "is-active", "loom-serve-apu", "loom-pool-guard-apu"],
                         capture_output=True, text=True).stdout.split()
    return out


def unit_pids(unit="loom-serve-apu"):
    """MainPID + all descendants (the serve's process tree)."""
    main_pid = subprocess.run(
        ["systemctl", "show", "-p", "MainPID", "--value", unit],
        capture_output=True, text=True).stdout.strip()
    pids = set()
    if main_pid.isdigit():
        pids.add(int(main_pid))
        out = subprocess.run(["ps", "--ppid", main_pid, "-o", "pid="],
                             capture_output=True, text=True).stdout.split()
        children = [int(x) for x in out if x.isdigit()]
        while children:
            nxt = []
            for p in children:
                pids.add(p)
                o = subprocess.run(["ps", "--ppid", str(p), "-o", "pid="],
                                   capture_output=True, text=True).stdout.split()
                nxt.extend(int(x) for x in o if x.isdigit())
            children = nxt
    return pids, (int(main_pid) if main_pid.isdigit() else None)


def device_holders():
    """Who holds /dev/kfd; and the serve unit's process tree + MainPID."""
    out = subprocess.run(["fuser", "-v", "/dev/kfd"], capture_output=True, text=True)
    pids, seen = [], set()
    for tok in (out.stdout or "").split():
        if tok.strip().isdigit() and int(tok) not in seen:
            seen.add(int(tok))
            pids.append(int(tok))
    tree, main_pid = unit_pids()
    return pids, main_pid, tree


def dmesg_faults():
    out = subprocess.run(["sudo", "-n", "dmesg"], capture_output=True, text=True)
    lines = [l for l in out.stdout.splitlines()
             if re.search(r"page fault|GCVM|oom|amdgpu", l, re.IGNORECASE)]
    return {"count": len(lines), "last": lines[-1][:300] if lines else None}


def gpu_clocks():
    d = {}
    base = "/sys/class/drm/card0/device"
    for name in ("power_dpm_force_performance_level", "power_dpm_state",
                 "pp_dpm_sclk", "pp_dpm_mclk", "gpu_busy_percent"):
        p = os.path.join(base, name)
        try:
            d[name] = open(p).read().strip()
        except OSError:
            d[name] = None
    return d


def readyz():
    try:
        with urllib.request.urlopen(URL + "/readyz", timeout=5) as r:
            return r.status
    except Exception as exc:  # noqa: BLE001
        return str(exc)


def status_fields():
    try:
        st = http_json("/v1/status", timeout=20)
    except Exception as exc:  # noqa: BLE001
        return {"error": repr(exc)[:200]}
    reg = errs = None
    model = None
    for m in st.get("data", []):
        mm = m.get("loom") or {}
        reg = mm.get("registration")
        errs = (mm.get("compilation") or {}).get("errors")
        model = m.get("id")
    pools = (((st.get("server") or {}).get("resources") or {}).get("pools")) or []
    r = pools[0].get("memory", {}).get("retained", {}) if pools else {}
    return {"model": model, "registration": reg, "compile_errors": errs,
            "pool": {k: r.get(k) for k in ("limit_bytes", "committed_bytes", "cached_bytes",
                                           "peak_bytes")},
            "active_requests": (st.get("server") or {}).get("active_requests"),
            "readyz": readyz()}


def stop_guard():
    r = subprocess.run(["sudo", "-n", "systemctl", "stop", "loom-pool-guard-apu"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("cannot stop the guard: %s" % r.stderr.strip())
    log("guard stopped")


def start_guard():
    r = subprocess.run(["sudo", "-n", "systemctl", "start", "loom-pool-guard-apu"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("cannot start the guard: %s" % r.stderr.strip())
    log("guard started")


def stop_serve():
    r = subprocess.run(["sudo", "-n", "systemctl", "stop", "loom-serve-apu"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("cannot stop the serve: %s" % r.stderr.strip())
    log("serve stopped")


def start_serve():
    r = subprocess.run(["sudo", "-n", "systemctl", "start", "loom-serve-apu"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("cannot start the serve: %s" % r.stderr.strip())
    log("serve started")


def wait_ready(timeout_s=600):
    t0 = time.time()
    reg = ""
    while time.time() - t0 < timeout_s:
        time.sleep(3)
        try:
            st = http_json("/v1/status", timeout=10)
        except Exception:  # noqa: BLE001
            continue
        for m in st.get("data", []):
            mm = m.get("loom") or {}
            reg = mm.get("registration", "")
            errs = (mm.get("compilation") or {}).get("errors")
            if reg == "ready" and errs == 0:
                return True, round(time.time() - t0, 1)
    return False, round(time.time() - t0, 1)


def probe_391(model, timeout=600):
    body = {"model": model,
            "messages": [{"role": "user",
                          "content": "What is 17 x 23? Reply with only the number."}],
            "max_tokens": 64, "temperature": 0.0, "stream": False}
    d = http_json("/v1/chat/completions", body, timeout=timeout)
    return ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


def record(rec, path=None):
    os.makedirs(DATA, exist_ok=True)
    rec = dict(rec)
    rec["ts"] = now_iso()
    with open(path or os.path.join(DATA, "records.jsonl"), "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


def load_records():
    p = os.path.join(DATA, "records.jsonl")
    if not os.path.exists(p):
        return []
    with open(p) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def median(vals):
    vals = sorted(vals)
    n = len(vals)
    if n == 0:
        return None
    mid = n // 2
    return vals[mid] if n % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def exact_sign_test_two_sided(k, n):
    """Exact two-sided sign-test p-value: k = number of + differences out of n
    (zeros excluded by the caller). p = 2 * P(Bin(n, 0.5) <= min(k, n-k)), capped at 1."""
    if n == 0:
        return 1.0
    from math import comb
    lo = min(k, n - k)
    p = sum(comb(n, i) for i in range(lo + 1)) / (2 ** n)
    return min(1.0, 2 * p)
