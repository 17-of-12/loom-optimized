#!/usr/bin/env python3
"""commonbd.py — shared machinery for the apu-bd-deploy-20261204 windows on strix-play.

Cloned (minus window-specific logic) from apu-spanl1-lds-20261203/spanwin.py and
apu-spanl1-lds-l2-20261203/l2.py, which established every helper here on this box.
Nothing in this module sends a graded request or decides anything.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import time
import urllib.request

URL = "http://127.0.0.1:8402"
SERVE_UNIT = "/etc/systemd/system/loom-serve-apu.service"
GUARD_UNIT = "/etc/systemd/system/loom-pool-guard-apu.service"
DRIVER_DEFAULT = "/home/austinsr/apuprof/driver.py"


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


def content_sha(text):
    """The content-only channel hash (determinism window 2026-12-03): sha256 of the
    output with whitespace removed and lowercased. The usable equivalence instrument at
    depth — stable where full-output hashes are not."""
    return hashlib.sha256("".join(ch.lower() for ch in text if not ch.isspace()).encode()).hexdigest()


def expand(p):
    return p.replace("$HOME", os.path.expanduser("~"))


def http_json(path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def median(vals):
    vals = sorted(vals)
    n = len(vals)
    if n == 0:
        return None
    mid = n // 2
    return vals[mid] if n % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def unit_execstart(unit_path=SERVE_UNIT):
    with open(unit_path) as fh:
        for line in fh:
            if line.startswith("ExecStart="):
                return line.rstrip("\n")
    raise SystemExit("no ExecStart in %s" % unit_path)


def readback():
    """What the live unit actually serves: deck path + sha, the model.json the deck points
    at, and the sha256 of the program/llm.loom that file compiles. Read from the box."""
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
    """Who holds /dev/kfd, and whether that process is the serve unit's MainPID."""
    out = subprocess.run(["fuser", "-v", "/dev/kfd"], capture_output=True, text=True)
    pids, seen = [], set()
    for tok in (out.stdout or "").split():
        if tok.strip().isdigit() and int(tok) not in seen:
            seen.add(int(tok))
            pids.append(int(tok))
    holders = []
    for pid in pids:
        cmd = uid = None
        try:
            with open("/proc/%d/comm" % pid) as fh:
                cmd = fh.read().strip()
            uid = os.stat("/proc/%d" % pid).st_uid
        except OSError:
            pass
        holders.append({"pid": pid, "cmd": cmd, "uid": uid})
    main_pid = subprocess.run(
        ["systemctl", "show", "-p", "MainPID", "--value", "loom-serve-apu"],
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
        return {"models": reg,
                "pool": {k: r.get(k) for k in ("limit_bytes", "committed_bytes",
                                               "cached_bytes", "peak_bytes", "reserved_bytes")},
                "active_requests": srv.get("active_requests")}
    except Exception as exc:  # noqa: BLE001
        return {"error": repr(exc)[:200]}


def record(rec, data_dir, path=None):
    os.makedirs(data_dir, exist_ok=True)
    with open(path or os.path.join(data_dir, "records.jsonl"), "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


def load_records(data_dir, name="records.jsonl"):
    p = os.path.join(data_dir, name)
    if not os.path.exists(p):
        return []
    with open(p) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_prompt_for(path):
    spec = importlib.util.spec_from_file_location("harness_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prompt_for


def load_burstn(where):
    spec = importlib.util.spec_from_file_location("burstn", os.path.join(where, "burstn.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stop_guard():
    r = subprocess.run(["sudo", "-n", "systemctl", "stop", "loom-pool-guard-apu"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("cannot stop the guard: %s" % r.stderr.strip())
    log("guard stopped")


def probe_391(model, timeout=600):
    body = {"model": model,
            "messages": [{"role": "user",
                          "content": "What is 17 x 23? Reply with only the number."}],
            "max_tokens": 64, "temperature": 0.0, "stream": False}
    d = http_json("/v1/chat/completions", body, timeout=timeout)
    return ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


def precommit_marker(data_dir, repo_rel_path):
    """data/plan_commit.json — the pre-registration anchor. PRECOMMIT.json (committed in
    the pre-registration itself, two steps: protocol commit, then the marker commit)
    records the protocol commit's sha + committer timestamp; the gate checks that every
    graded record postdates it."""
    p = os.path.join(data_dir, "plan_commit.json")
    os.makedirs(data_dir, exist_ok=True)
    if os.path.exists(p):
        return json.load(open(p))
    marker_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PRECOMMIT.json")
    marker = json.load(open(marker_path))
    doc = {"precommit": marker["precommit"],
           "precommit_committed_utc": marker["precommit_committed_utc"],
           "repo_rel_path": repo_rel_path,
           "recorded_utc": now_utc()}
    json.dump(doc, open(p, "w"), indent=1)
    log("pre-commit marker recorded: %s (%s)" % (marker["precommit"][:12],
                                                 marker["precommit_committed_utc"]))
    return doc
