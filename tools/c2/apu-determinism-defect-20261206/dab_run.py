#!/usr/bin/env python3
"""dab_run.py — apu-determinism-defect-20261206 / the D-A|D-B separator (the reference arm).

Executes DAB-PREREG-20261207.md, the pre-registration (read it first — this file decides nothing
that the pre-registration did not already fix). Shape, quoted there:

    lock -> ss-before -> serve the reference package (a0c2d09a…) with its own committed deck
    -> /tokenize -> 3 reps of the 32k graded prompt (the decision cell) -> 2 reps of the 2k pair
    -> ss-after -> restore arm B (c8ab834b…) -> verify -> summary with the D-A / D-B / D-void verdict

Usage (run from venus; the service is 192.168.6.143:8402):

    python3 dab_run.py                 # the whole window
    python3 dab_run.py --dry-run       # preflight + lock + ss-before + lock release, no serve, no request

Everything the pre-registration fixes is a constant below; the only CLI overrides are the pins, so a
wrong host or a wrong program sha cannot be smuggled in at call time.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULTS = {
    "url": "http://192.168.6.143:8402",
    "ssh": "austinsr@192.168.6.143",
    # the arm under test — the published reference package (DAB-PREREG §4a)
    "ref_model": "inkling-2-mini-swift-loom",
    "ref_package": "/home/austinsr/models/Inkling-2-Mini-Swift-loom",
    "expect_ref_llm_sha": "a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5",
    "ref_deck": "/home/austinsr/loom-decks/inkling-2-mini-swift-loom.json",
    "expect_ref_deck_sha": "6859f22595d135b1dbf9c53cbd7d2ee37cba9291ea0f789dc67781be502a7573",
    # what must be live again when the window ends (the deployed arm)
    "armb_package": "/home/austinsr/models/Inkling-attnv2-pool64",
    "expect_armb_llm_sha": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
    "armb_deck": "/home/austinsr/loom-decks/inkling-apu-pool64.json",
    "expect_armb_deck_sha": "890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d",
    # the sanctioned serve tool (DAB-PREREG §4a); the box copy equals this repo file at HEAD
    "serve_deck": "/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh",
    "expect_serve_deck_sha": "b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10",
    "memory_bytes": "64gib",
    "host": "strix-play",
}

PROMPTS_FIT = os.path.normpath(os.path.join(HERE, "..", "apu-determinism-20261203", "results",
                                            "prompts-fit.json"))
PROMPT_32K_SHA = "87a94251db5946e4b67c0dbec7a3fe5ab8cf681eaad8918ca147a418bcf16569"
PROMPT_2K_SHA = "e635c5f3808cce0e69b1386c12ed5b8c52c25fa9e460ce15bb664600997a281f"

MAX_TOKENS = 256            # DAB-PREREG §4c
TEMPERATURE = 0             # greedy
REQUEST_TIMEOUT_S = 900
SERVE_TIMEOUT_S = 1200      # serve_deck.sh polls PROBE_TIMEOUT=900 s, then restores on its own
PROBE_TIMEOUT = 900
LOCKFILE = "/home/austinsr/.loom-apu-window.lock"   # DAB-PREREG §6 L1
LOCK_HOLD_S = 7200

# The committed comparison set (DAB-PREREG §4b) — quoted into summary.json so the verdict
# document carries the numbers it compared against, not a reference to them.
COMMITTED = {
    "A32": {"arm": "A (4632583b…, apu-determinism-20261203)", "max_tokens": 256,
            "cell": "32k same prompt (cap0, H-cache)", "prompt_id": "P41",
            "hashes": ["f230b443ab406352a2e5bae70cf3acd8b93db3d623ed84ceac132d3a09c2a33d",
                       "91f1e90b77b0e94e28220ae05a4d3be33cbacaa49fd04de7cd7ef763eb4b063d",
                       "47c57fa0411b02d60c3a1120ef3c6f760c290d31f975a728db433e8f08afa958"],
            "n_reps": 3, "distinct": 3,
            "source": "tools/c2/apu-determinism-20261203/results/matrix.json"},
    "A2": {"arm": "A (4632583b…, apu-determinism-20261203)", "max_tokens": 256,
           "cells": ["2k same prompt (cap8, control)", "2k same prompt (cap0, control)"],
           "hashes": ["8f21054b81b1dd445131d24c1b53b7b1a48414c0cfee1dedd015e41d788a1609"],
           "n_reps": 2, "distinct": 1,
           "source": "tools/c2/apu-determinism-20261203/results/matrix.json"},
    "B32": {"arm": "B (c8ab834b…, M3-REPORT-20261207 run 20261207T113201Z)", "max_tokens": 256,
            "hashes": ["4450653d2cc7d33f"],
            "n_reps": 3, "distinct": 1,
            "note": "M3 stored 12-hex truncated h_a5 for 32768-byte rows; equal across all three reps "
                    "and equal to sha256(content+SEP+reasoning) because content was empty",
            "source": "tools/c2/apu-determinism-defect-20261206/M3-REPORT-20261207.md"},
}


def now_utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def log(msg):
    print("[%s] %s" % (now_utc(), msg), flush=True)


def hash_normalize(text):
    """M3 `algo` — strip markdown/whitespace, keep words; the only method that ever survived both
    endpoints. Rebuilt here so DAB-PREREG §5's `fingerprint_pair` is reproducible and
    cross-report comparable (M3 line 518 is the incomplete inline duplicate)."""
    import re

    def strip_md(s):
        s = re.sub(r"```[a-zA-Z0-9_+.-]*\n?", "\n", s)
        s = re.sub(r"(?<!\w)[*_]{1,3}(?=\w)", "", s)
        s = re.sub(r"(?<=\w)[*_]{1,3}(?!\w)", "", s)
        s = re.sub(r"(?m)^[ \t]*#{1,8}[ \t]*", "", s)
        return s

    words = re.findall(r"[0-9A-Za-z_']+(?:-[0-9A-Za-z_']+)*", strip_md(text))
    return sha256_text(" ".join(words))


def diff_sha():
    """sha256 of the working tree. `git_commit()` alone proves nothing about an edit that was never
    committed (a finding against M3's own provenance line), so the summary records both."""
    try:
        head = subprocess.run(["git", "-C", HERE, "rev-parse", "HEAD"], capture_output=True,
                              text=True, timeout=20).stdout.strip()
        diff = subprocess.run(["git", "-C", HERE, "diff", "HEAD", "--", "tools/c2"],
                              capture_output=True, text=True, timeout=60).stdout
        return "sha256:%s:%s" % (head[:12], hashlib.sha256(diff.encode()).hexdigest()[:16])
    except Exception as exc:
        return "unknown(%s)" % type(exc).__name__


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_commit():
    """The commit the driver ran from — DAB-PREREG is committed before the window, so this is the
    provenance line the report repeats (M3's summary carried it; a result without it is anonymous)."""
    try:
        r = subprocess.run(["git", "-C", HERE, "rev-parse", "HEAD"], capture_output=True,
                           text=True, timeout=20)
        return r.stdout.strip() or "unknown"
    except Exception as exc:  # a missing git is recorded, never fatal
        return "unknown (%s)" % type(exc).__name__


class Driver:
    def __init__(self, a):
        self.a = a
        self.runid = a.get("runid") or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        self.out = os.path.join(HERE, "results", self.runid)
        os.makedirs(self.out, exist_ok=True)
        self.rows = []
        self.texts = {}
        self.state = {}
        self.lock_proc = None
        self.lock_pids = []
        self.model = None            # set when the arm under test is served

    # ---------------------------------------------------------------- plumbing
    def ssh(self, cmd, timeout=60):
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                            self.a["ssh"], cmd], capture_output=True, text=True,
                           timeout=timeout + 15)
        if r.returncode != 0:
            raise RuntimeError("ssh rc=%d %s: %s" % (r.returncode, cmd, r.stderr.strip()[:400]))
        return r.stdout.strip()

    def http(self, path, body=None, timeout=60):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.a["url"] + path, data=data,
                                     headers={"Content-Type": "application/json"},
                                     method="POST" if data is not None else "GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    def save(self, name, obj):
        path = os.path.join(self.out, name)
        with open(path, "w") as fh:
            json.dump(obj, fh, indent=1, sort_keys=True)
        return path

    def save_text(self, name, text):
        path = os.path.join(self.out, name)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def add_row(self, row):
        self.rows.append(row)
        with open(os.path.join(self.out, "rows.jsonl"), "a") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")

    # ---------------------------------------------------------------- the lock (DAB-PREREG §6 L1)
    def lock_acquire(self):
        """flock -n on the box, held for the whole window; the holder pid is recorded and killed
        by pid on release.

        The first attempt (20261207T122647Z/…T122958Z) leaked the lock: `flock -c 'sleep N'` runs
        the sleep as a *child*, so killing the ssh client left pid 563220 (`sleep 7200`) holding
        the fd and every later `flock -n` returned 1. Two fixes: (a) the argv form
        `flock -n LOCK sleep N`, whose pids are all matchable, and (b) release kills the recorded
        pids, pkills the pattern, and then PROVES the lock is free with `flock -n LOCK -c true`.

        Advisory: it serialises clients that use the same lockfile (serve_deck.sh uses its own
        ~/.serve-deck-loom-serve-apu.lock, which this window also respects by calling serve_deck.sh).
        The ss snapshots are the evidence that nothing else talked to :8402 during the window.
        """
        remote = "flock -n %s sleep %d" % (LOCKFILE, LOCK_HOLD_S)
        p = subprocess.Popen(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                              self.a["ssh"], remote], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        time.sleep(2)
        if p.poll() is not None:
            err = (p.stderr.read() or "").strip() if p.stderr else ""
            raise RuntimeError("lock refused: %s (another client holds %s)"
                               % (err or "flock -n exited %s" % p.returncode, LOCKFILE))
        self.lock_proc = p
        pids = self._holder_pids(remote)
        self.lock_pids = pids
        self.save("lock.json", {"utc": now_utc(), "lockfile": LOCKFILE,
                                "local_ssh_pid": p.pid, "remote_holder_pids": pids,
                                "acquired": True, "state": "held"})
        log("lock held %s (local ssh %s, remote %s)" % (LOCKFILE, p.pid, ",".join(pids) or "?"))

    def _holder_pids(self, remote_cmd=""):
        """Every pid with the lockfile open. `pgrep -f` alone is not enough: `flock FILE -c CMD`
        forks a shell that execs CMD, so the fd holder is a *grandchild* whose cmdline is `sleep
        7200` (run 20261207T123516Z recorded 564786/564794 and left 564787 alive). fuser asks the
        kernel, so it cannot miss a holder."""
        pids = set()
        try:
            out = self.ssh("fuser %s 2>/dev/null" % LOCKFILE, timeout=30) or ""
            pids.update(x for x in out.split() if x.isdigit())
        except Exception:
            pass
        if remote_cmd:
            try:
                out = self.ssh("pgrep -f '%s' 2>/dev/null" % remote_cmd, timeout=30) or ""
                pids.update(x for x in out.split() if x.isdigit())
            except Exception:
                pass
        return sorted(pids)

    def lock_release(self):
        if self.lock_proc is None:
            return
        if self.lock_proc.poll() is None:
            self.lock_proc.terminate()
            try:
                self.lock_proc.wait(timeout=15)
            except Exception:
                self.lock_proc.kill()
        for pid in getattr(self, "lock_pids", []) or []:
            try:
                self.ssh("kill %s 2>/dev/null; true" % pid, timeout=30)
            except Exception:
                pass
        free = "unknown"
        for attempt in range(4):
            try:
                self.ssh("pkill -f 'flock -n %s' 2>/dev/null; true" % LOCKFILE, timeout=30)
            except Exception as exc:
                log("lock_release: pkill failed: %s" % str(exc)[:120])
            for pid in self._holder_pids():
                try:
                    self.ssh("kill %s 2>/dev/null; true" % pid, timeout=30)
                except Exception:
                    pass
            time.sleep(1)
            try:
                free = self.ssh("flock -n %s -c true && echo FREE || echo HELD" % LOCKFILE,
                                timeout=30) or "unknown"
            except Exception as exc:
                free = "check-failed(%s)" % str(exc)[:80]
            if free == "FREE":
                break
        prev = self.state.get("lock.json", {})
        out = dict(prev)
        out.update({"utc_release": now_utc(), "state": "released",
                    "release_attempts": attempt + 1,
                    "lock_verified_free_after_release": free})
        self.save("lock.json", out)
        self.state["lock.json"] = out
        log("lock released (verified %s)" % free)
        self.lock_proc = None

    # ---------------------------------------------------------------- ss snapshots (DAB-PREREG §6 L2)
    def snapshot(self, tag):
        snap = {"utc": now_utc(), "client_host": socket.gethostname()}
        snap["all_tcp"] = self.ssh("ss -tanp 2>/dev/null | head -200")
        snap["established"] = self.ssh("ss -tn state established 2>/dev/null | head -200")
        snap["established_to_8402"] = self.ssh("ss -tn state established dst :8402 2>/dev/null | head -50")
        snap["who"] = self.ssh("who 2>/dev/null | head -20")
        snap["pgrep_loom"] = self.ssh("pgrep -fa loom-serve 2>/dev/null | head -10") or ""
        snap["client_ip_venus"] = "192.168.6.148"   # the address M3 logged as a foreign connection
        self.save("ss-%s.json" % tag, snap)
        with open(os.path.join(self.out, "ss-%s.txt" % tag), "w") as fh:
            fh.write("== ss -tanp\n%s\n\n== ss -tn state established\n%s\n\n"
                     "== ss -tn state established dst :8402\n%s\n\n== who\n%s\n\n== pgrep -fa loom-serve\n%s\n"
                     % (snap["all_tcp"], snap["established"], snap["established_to_8402"],
                        snap["who"], snap["pgrep_loom"]))
        log("ss-%s: %d established, %d to :8402"
            % (tag, len([l for l in snap["established"].splitlines() if l.strip()][1:]),
               len([l for l in snap["established_to_8402"].splitlines() if l.strip()][1:])))
        return snap

    # ---------------------------------------------------------------- preflight (G0)
    def preflight(self):
        a = self.a
        pf = {"utc": now_utc(), "runid": self.runid, "url": a["url"], "ssh": a["ssh"],
              "client_host": socket.gethostname()}
        checks, pf_rows = {}, {}
        pf["hostname"] = self.ssh("hostname")
        checks["hostname_is_strix_play"] = pf["hostname"] == a["host"]

        # the two packages, every file the task names (DAB-PREREG §2a)
        files = {"llm.loom": ("program/llm.loom", a["expect_ref_llm_sha"]),
                 "storage.loom": ("program/storage.loom", None),
                 "prepare.loom": ("program/prepare.loom", None),
                 "control.loom": ("program/control.loom", None),
                 "tokenizer.json": ("tokenizer.json", None),
                 "llm_config.json": ("llm_config.json", None),
                 "weights.loom": ("weights.loom", None)}
        for pkg_key, base in (("reference", a["ref_package"]), ("armB", a["armb_package"])):
            got = {}
            for name, (rel, pin) in files.items():
                try:
                    got[name] = self.ssh("sha256sum %s/%s" % (base, rel)).split()[0]
                except RuntimeError as exc:
                    got[name] = "MISSING:%s" % str(exc)[:120]
            pf["%s_files" % pkg_key] = got
            if pin:
                checks["reference_llm_sha_matches_pin"] = \
                    checks.get("reference_llm_sha_matches_pin", True) and \
                    got["llm.loom"] == a["expect_ref_llm_sha"]

        # the two decks
        pf["ref_deck_sha_on_box"] = self.ssh("sha256sum %s" % a["ref_deck"]).split()[0]
        checks["ref_deck_sha_matches_pin"] = pf["ref_deck_sha_on_box"] == a["expect_ref_deck_sha"]
        pf["armb_deck_sha_on_box"] = self.ssh("sha256sum %s" % a["armb_deck"]).split()[0]
        checks["armb_deck_sha_matches_pin"] = pf["armb_deck_sha_on_box"] == a["expect_armb_deck_sha"]
        checks["reference_llm_sha_equals_docs_20_pin"] = \
            pf["reference_files"]["llm.loom"] == a["expect_ref_llm_sha"]
        checks["armB_llm_sha_equals_deployed_pin"] = \
            pf["armB_files"]["llm.loom"] == a["expect_armb_llm_sha"]
        # the weights/head/prepare the task asks the preflight to confirm are shared
        for name in ("prepare.loom", "control.loom", "tokenizer.json", "llm_config.json",
                     "weights.loom"):
            checks["%s_shared_by_both_packages" % name] = \
                pf["reference_files"][name] == pf["armB_files"][name] and \
                not str(pf["reference_files"][name]).startswith("MISSING")

        # the serve tool
        pf["serve_deck_sha_on_box"] = self.ssh("sha256sum %s" % a["serve_deck"]).split()[0]
        checks["serve_deck_sha_matches_pin"] = pf["serve_deck_sha_on_box"] == a["expect_serve_deck_sha"]

        # the prompts
        with open(PROMPTS_FIT) as fh:
            fit = json.load(fh)
        t32 = fit["depths"]["32k"]["text"]
        t2k = fit["depths"]["2k"]["text"]
        pf["prompt_32k_sha_local"] = sha256_text(t32)
        pf["prompt_32k_chars"] = len(t32)
        pf["prompt_32k_tokens_per_fit_file"] = fit["depths"]["32k"]["tokens"]
        pf["prompt_2k_sha_local"] = sha256_text(t2k)
        pf["prompt_2k_chars"] = len(t2k)
        checks["prompt_32k_sha_matches_pin"] = pf["prompt_32k_sha_local"] == PROMPT_32K_SHA
        checks["prompt_2k_sha_matches_pin"] = pf["prompt_2k_sha_local"] == PROMPT_2K_SHA

        # the live service (must be arm B before the swap) and the box memory
        st = self.http("/v1/status", timeout=30)
        models = st.get("data") or []
        pf["live_models"] = [m.get("id") for m in models]
        live = [m for m in models if m.get("id") == "inkling-apu-pool64"]
        pf["live_registration"] = (live[0].get("loom") or {}).get("registration") if live else None
        pf["live_mainpid"] = self.ssh("systemctl show loom-serve-apu.service -p MainPID --value")
        pf["units_active"] = self.ssh(
            "systemctl is-active loom-serve-apu.service loom-pool-guard-apu.service").split()
        checks["armB_service_live"] = bool(live) and pf["live_registration"] == "ready"
        checks["both_units_active"] = pf["units_active"] == ["active", "active"]
        mem = self.ssh("free -b | awk 'NR==2{print $7}'")
        pf["mem_available_bytes"] = int(mem)
        checks["mem_available_gt_40gib"] = int(mem) > 40 * 1024 ** 3

        pf["checks"] = checks
        pf["ok"] = all(checks.values())
        self.save("preflight.json", pf)
        if not pf["ok"]:
            raise RuntimeError("preflight refused: %s"
                               % json.dumps({k: v for k, v in checks.items() if not v}))
        log("preflight ok host=%s ref_llm=%s… armb_llm=%s… mainpid=%s memavail=%.1fGiB"
            % (pf["hostname"], pf["reference_files"]["llm.loom"][:8],
               pf["armB_files"]["llm.loom"][:8], pf["live_mainpid"], int(mem) / 1024 ** 3))
        return pf

    def live_llm_sha(self, which):
        """G1: the served program is re-read before EVERY request."""
        base = self.a["ref_package"] if which == "reference" else self.a["armb_package"]
        return self.ssh("sha256sum %s/program/llm.loom" % base).split()[0]

    def prompt_text(self, depth):
        if not hasattr(self, "_prompts"):
            with open(PROMPTS_FIT) as fh:
                self._prompts = json.load(fh)["depths"]
        want = PROMPT_32K_SHA if depth == "32k" else PROMPT_2K_SHA
        t = self._prompts[depth]["text"]
        if sha256_text(t) != want:
            raise RuntimeError("%s prompt sha != pin" % depth)
        return t

    # ---------------------------------------------------------------- the two serves
    def serve(self, deck, model, label, which):
        cmd = ("cd %s && PROBE_TIMEOUT=%d ./serve_deck.sh %s %s %s %s"
               % (os.path.dirname(self.a["serve_deck"]), PROBE_TIMEOUT, deck, model,
                  self.a["memory_bytes"], label))
        log("serve %s: %s" % (label, cmd))
        p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                            self.a["ssh"], cmd], capture_output=True, text=True,
                           timeout=SERVE_TIMEOUT_S)
        out = (p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
        path = self.save_text("serve-%s.txt" % which, out)
        log("serve %s rc=%d (%s)" % (label, p.returncode, os.path.basename(path)))
        st = self.http("/v1/status", timeout=30)
        models = st.get("data") or []
        me = [m for m in models if m.get("id") == model]
        verify = {"utc": now_utc(), "label": label, "rc": p.returncode, "model": model,
                  "model_in_status": bool(me),
                  "registration": (me[0].get("loom") or {}).get("registration") if me else None,
                  "compilation": (me[0].get("loom") or {}).get("compilation") if me else None,
                  "context_length": me[0].get("context_length") if me else None,
                  "models": [m.get("id") for m in models]}
        self.model = model if p.returncode == 0 else self.model
        return verify, out

    # ---------------------------------------------------------------- requests
    def stream_chat(self, content, session, max_tokens=MAX_TOKENS):
        """The request shape is PLAN §3.2 verbatim (streaming, temperature 0)."""
        # body + headers byte-equivalent to m3_dirty_arena.py:163-167 (DAB-PREREG §4c: the request
        # shape is PLAN §3.2 verbatim, and stream_options.include_usage is what carries the
        # cached_tokens that A.5 #3 requires)
        body = {"model": self.model, "messages": [{"role": "user", "content": content}],
                "max_tokens": max_tokens, "temperature": TEMPERATURE, "stream": True,
                "stream_options": {"include_usage": True}}
        req = urllib.request.Request(self.a["url"] + "/v1/chat/completions",
                                     data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Accept": "text/event-stream",
                                              "X-Loom-Session": session})
        t0 = time.time()
        content_parts, reasoning, finish, usage, n = [], [], None, None, 0
        first = None
        try:
            for raw in urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S):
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
                    usage = {"prompt": d["usage"].get("prompt_tokens"),
                             "completion": d["usage"].get("completion_tokens"),
                             "cached": (d["usage"].get("prompt_tokens_details") or {})
                             .get("cached_tokens")}
                for ch in (d.get("choices") or []):
                    delta = ch.get("delta") or {}
                    c, rc = delta.get("content"), delta.get("reasoning_content")
                    if isinstance(rc, dict):
                        rc = rc.get("text")
                    if isinstance(c, str) and c:
                        content_parts.append(c)
                    if isinstance(rc, str) and rc:
                        reasoning.append(rc)
                    if (isinstance(c, str) and c) or (isinstance(rc, str) and rc):
                        if first is None:
                            first = time.time()
                        n += 1
                    finish = ch.get("finish_reason") or finish
            t1 = time.time()
            ct, rt = "".join(content_parts), "".join(reasoning)
            if usage is None:
                usage = {"prompt": None, "completion": None, "cached": None}
            return {"ok": True, "session": session, "ttft_s": round((first or t1) - t0, 3),
                    "wall_s": round(t1 - t0, 3), "chunks": n, "finish": finish,
                    "usage": usage, "content": ct, "reasoning": rt}
        except Exception as exc:            # a refused request is a result, not a crash
            ct, rt = "".join(content_parts), "".join(reasoning)
            return {"ok": False, "session": session, "wall_s": round(time.time() - t0, 3),
                    "chunks": n, "finish": finish, "usage": None, "content": ct, "reasoning": rt,
                    "error": ("%s: %s" % (type(exc).__name__, exc))[:400]}

    def unary_chat(self, content, session, max_tokens=64):
        body = {"model": self.model, "messages": [{"role": "user", "content": content}],
                "max_tokens": max_tokens, "temperature": TEMPERATURE, "stream": False}
        try:
            d = self.http("/v1/chat/completions", body, timeout=600)
            u = d.get("usage") or {}
            ch = (d.get("choices") or [{}])[0]
            msg = ch.get("message") or {}
            return {"ok": True, "session": session,
                    "finish": ch.get("finish_reason"),
                    "usage": {"prompt": u.get("prompt_tokens"),
                              "completion": u.get("completion_tokens"),
                              "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")},
                    "content": msg.get("content") or "", "reasoning": msg.get("reasoning_content") or ""}
        except Exception as exc:
            return {"ok": False, "session": session,
                    "error": ("%s: %s" % (type(exc).__name__, exc))[:400]}

    def tokenize(self, text):
        """PLAN P4 — arm R's measured token count, best effort (the binding number is the
        in-band usage.prompt_tokens, as in M3)."""
        attempts = {}
        for path, body in (("/v1/tokenize", {"model": self.model, "prompt": text}),
                           ("/tokenize", {"model": self.model, "prompt": text})):
            try:
                d = self.http(path, body, timeout=120)
                toks = d.get("tokens")
                attempts[path] = {"ok": True, "n_tokens": len(toks) if isinstance(toks, list) else None,
                                  "keys": sorted(d.keys())[:8],
                                  "raw_head": json.dumps(d)[:300]}
            except Exception as exc:
                attempts[path] = {"ok": False, "error": ("%s: %s" % (type(exc).__name__, exc))[:200]}
        self.save("tokenize.json", attempts)
        log("tokenize: %s" % json.dumps({k: v.get("n_tokens", v.get("error"))
                                         for k, v in attempts.items()}))
        return attempts

    # ---------------------------------------------------------------- one row
    def row(self, cell, slot, res, prompt_sha):
        ct, rt = res.get("content", ""), res.get("reasoning", "")
        r = {"utc": now_utc(), "runid": self.runid, "cell": cell, "slot": slot,
             "session": res.get("session"), "prompt_sha256": prompt_sha,
             "arm": "R", "program_sha": self.state.get("served_llm_sha"),
             "h_a5": (sha256_text(rt + "\n===REASONING===\n" + ct) if res.get("ok") else None),
             "h_det20261203": (sha256_text(ct + "\n===REASONING===\n" + rt) if res.get("ok") else None),
             "sha_reasoning": sha256_text(rt), "sha_content": sha256_text(ct),
             "len_reasoning": len(rt), "len_content": len(ct),
             "completion_tokens": (res.get("usage") or {}).get("completion"),
             "prompt_tokens": (res.get("usage") or {}).get("prompt"),
             "cached_tokens": (res.get("usage") or {}).get("cached"),
             "finish_reason": res.get("finish"), "ok": res.get("ok")}
        r.update({k: v for k, v in res.items() if k in ("ttft_s", "wall_s", "chunks", "error")})
        self.add_row(r)
        self.texts["%s/%s" % (cell, slot)] = {"content": ct, "reasoning": rt}
        self.save("texts.json", self.texts)
        log("%-6s %-3s ok=%s finish=%-6s completion=%-4s cached=%-6s len(r)=%-5d len(c)=%-4d h=%s"
            % (cell, slot, r["ok"], r["finish_reason"], r["completion_tokens"],
               r["cached_tokens"], r["len_reasoning"], r["len_content"], (r["h_a5"] or "")[:16]))
        return r

    def graded(self, cell, depth, slots, min_prompt_tokens=8192):
        """Fire the reps of one cell, with G1 before every request and G2/G3/G4 after."""
        text = self.prompt_text(depth)
        sha = sha256_text(text)
        out = []
        for slot in slots:
            live = self.live_llm_sha("reference")
            if live != self.a["expect_ref_llm_sha"]:
                raise RuntimeError("G1 program sha drift before %s/%s: %s != %s"
                                   % (cell, slot, live, self.a["expect_ref_llm_sha"]))
            self.state["served_llm_sha"] = live
            out.append(self.row(cell, slot, self.stream_chat(text, "dab-R-%s-%s" % (depth, slot)),
                                sha))
        return out

    # ---------------------------------------------------------------- summary (the decision rule)
    def algorithmic(self, r32_rows, r2_rows):
        """The multi-algorithm layer M3 §4.4 used, so the two reports are comparable.

        A strict subset of the five: M1 `raw` (and its pair `c+r` for cross-report identity)
        and M3 `algo` (strip markdown/whitespace, keep words). The content-only M2 and the
        reasoning truncations M4/M5 are omitted — at the graded cell every rep has
        len(content)=0, so M2 duplicates M1, and M4/M5 are the empty content string.
        Rows already carry M1/M3 for the 32k cell (`h_a5`, `h_det20261203`); for the other cells
        the pair is recomputed here from texts.json.
        """
        algo = {}
        for lbl, txt in sorted(self.texts.items()):
            algo[lbl] = {"algo": hash_normalize(txt["reasoning"] + "\n" + txt["content"]),
                         "raw": sha256_text(txt["content"] + "\n===REASONING===\n" + txt["reasoning"])}
        for r in r32_rows + r2_rows:
            if r["cell"] == "32k/256" and "h_det20261203" in r:
                algo["32k/256"] = {"algo": r["h_a5"], "raw": r["h_det20261203"]}
        return algo

    def summarize(self, r32_rows, r2_rows, guards, server_side):
        h32 = [r["h_a5"] for r in r32_rows if r["h_a5"]]
        h2 = [r["h_a5"] for r in r2_rows if r["h_a5"]]
        s = {"utc": now_utc(), "runid": self.runid,
             "provenance": {"prereg": "DAB-PREREG-20261207.md",
                            "driver": "dab_run.py",
                            "run_commit": git_commit(),
                            "tree_diff_sha": diff_sha(),
                            "results_dir": "tools/c2/apu-determinism-defect-20261206/results/%s"
                            % self.runid},
             "arm": {"model": self.a["ref_model"], "llm_loom": self.a["expect_ref_llm_sha"],
                     "deck": self.a["ref_deck"], "deck_sha": self.a["expect_ref_deck_sha"],
                     "memory_bytes": self.a["memory_bytes"]},
             "request": {"max_tokens": MAX_TOKENS, "temperature": TEMPERATURE, "stream": True,
                         "prompt_32k_sha": PROMPT_32K_SHA, "prompt_2k_sha": PROMPT_2K_SHA},
             "R32_hashes": h32, "R2_hashes": h2,
             "R32": len(set(h32)), "R2": len(set(h2)),
             "R32_cell": {"prompt_sha": PROMPT_32K_SHA, "max_tokens": MAX_TOKENS,
                          "n_reps": len(r32_rows), "prompt_tokens": sorted(
                              {str(r["prompt_tokens"]) for r in r32_rows})},
             "R2_cell": {"prompt_sha": PROMPT_2K_SHA, "max_tokens": MAX_TOKENS,
                         "n_reps": len(r2_rows),
                         "prompt_tokens": sorted({str(r["prompt_tokens"]) for r in r2_rows})},
             "committed_comparison": COMMITTED,
             "algorithmic": self.algorithmic(r32_rows, r2_rows),
             "server_side_observables": server_side,
             "guards": guards}
        # ---- the rule, exactly as DAB-PREREG §6 numbers its guards
        need = ["G0_preflight", "G1_program_sha_before_every_request",
                "G2_reasoning_nonempty_every_rep", "G3_finish_length_every_rep",
                "G4_prompt_tokens_identical_and_ge_8192", "L1_lock_held", "L2_ss_snapshots"]
        missing = [k for k in need if k not in guards]
        if missing:
            s["verdict"] = "INCOMPLETE (%s never evaluated)" % ",".join(missing)
        elif not all(guards.values()):
            s["verdict"] = "D-void (%s)" % ",".join(k for k, v in guards.items() if not v)
        elif len(h32) != 3:
            s["verdict"] = "INCOMPLETE (R32 needs 3 reps, have %d)" % len(h32)
        elif len(set(h32)) == 1:
            s["verdict"] = ("D-A — the reference program a0c2d09a… is deterministic at the graded cell "
                            "(R32=1) while arm A is not (A32=3): program-level, not model-level. "
                            "Caveats per DAB-PREREG §3: D-C and D-null not evaluable; does not separate "
                            "our kernels from our fp8-KV path (PLAN §3.5)")
        else:
            s["verdict"] = ("D-B — the reference program a0c2d09a… also varies at the graded cell "
                            "(R32=%d): the instability is not specific to our program; shared engine or "
                            "model. D-C (speculation d3 vs d0) remains open (DAB-PREREG §3)" % len(set(h32)))
        self.save("summary.json", s)
        log("summary %s" % json.dumps({"R32": s["R32"], "R2": s["R2"], "verdict": s["verdict"][:80]}))
        return s

    # ---------------------------------------------------------------- restore (arm B)
    def restore(self, expect_mainpid_change=True):
        a = self.a
        r = {"utc": now_utc(), "runid": self.runid}
        ver, out = self.serve(a["armb_deck"], "inkling-apu-pool64", "dab-restore", "armB")
        r["serve"] = ver
        self.save_text("serve-armB.txt", out)
        probe = self.unary_chat("What is 17 x 23? Reply with only the number.", "dab-restore-probe")
        r["completion_probe"] = {"ok": probe.get("ok"),
                                 "text": (probe.get("content") or "")[:120].strip()}
        r["program_sha_on_box"] = self.ssh("sha256sum %s/program/llm.loom" % a["armb_package"]).split()[0]
        r["deck_sha_on_box"] = self.ssh("sha256sum %s" % a["armb_deck"]).split()[0]
        r["mainpid_after"] = self.ssh("systemctl show loom-serve-apu.service -p MainPID --value")
        r["mainpid_before_window"] = self.state.get("preflight.json", {}).get("live_mainpid")
        r["units_active"] = self.ssh(
            "systemctl is-active loom-serve-apu.service loom-pool-guard-apu.service").split()
        st = self.http("/v1/status", timeout=30)
        models = st.get("data") or []
        r["models"] = [m.get("id") for m in models]
        me = [m for m in models if m.get("id") == "inkling-apu-pool64"]
        r["registration"] = (me[0].get("loom") or {}).get("registration") if me else None
        r["compilation"] = (me[0].get("loom") or {}).get("compilation") if me else None
        r["checks"] = {
            "serve_rc_zero": ver["rc"] == 0,
            "program_is_arm_B": r["program_sha_on_box"] == a["expect_armb_llm_sha"],
            "deck_is_production_deck": r["deck_sha_on_box"] == a["expect_armb_deck_sha"],
            "registration_ready": r["registration"] == "ready",
            "compile_errors_zero": (r["compilation"] or {}).get("errors") == 0,
            "models_non_empty": bool(r["models"]),
            "both_units_active": r["units_active"] == ["active", "active"],
            "probe_says_391": "391" in (r["completion_probe"].get("text") or ""),
            "service_restarted_by_restore": (r["mainpid_after"] != r["mainpid_before_window"]),
        }
        r["mainpid_note"] = ("the restore restarts the unit, so MainPID necessarily differs from the "
                             "window's %s (now %s); unlike M3 this window cannot claim "
                             "service_never_restarted — DAB-PREREG §7.4"
                             % (r["mainpid_before_window"], r["mainpid_after"]))
        r["ok"] = all(r["checks"].values())
        self.save("restore.json", r)
        log("restore ok=%s program=%s… mainpid=%s->%s probe=%r"
            % (r["ok"], r["program_sha_on_box"][:8], r["mainpid_before_window"],
               r["mainpid_after"], r["completion_probe"]["text"]))
        return r

    # ---------------------------------------------------------------- the window
    def run(self, dry=False):
        self.state["preflight.json"] = self.preflight()
        if dry:
            log("dry-run: no lock, no serve, no request")
            return
        self.lock_acquire()
        served = False
        try:
            self.state["ss-before"] = self.snapshot("before")
            ver, out = self.serve(self.a["ref_deck"], self.a["ref_model"], "dab-ref", "reference")
            self.save("serve-reference.json", ver)
            if ver["rc"] != 0:
                # the task: "If the reference package cannot serve, that is the result - report it
                # and restore." serve_deck.sh already reverted; record and stop.
                self.save("serve-failure.json", {"rc": ver["rc"], "head": out[:4000]})
                self.restore()
                self.summarize([], [], self.guards_from_serve_failure(ver), {})
                return
            served = True
            self.tokenize(self.prompt_text("32k"))
            r32 = self.graded("R32", "32k", ["r1", "r2", "r3"])
            r2 = self.graded("R2", "2k", ["r1", "r2"])
            self.state["ss-after"] = self.snapshot("after")
            self.lock_release()
            server_side = self.server_side_observables(r32 + r2)
            self.restore()
            self.summarize(r32, r2, self.guards(r32, r2), server_side)
        finally:
            if not served:
                self.lock_release()

    def server_side_observables(self, rows):
        obs = {}
        try:
            st = self.http("/v1/status", timeout=30)
            me = [m for m in (st.get("data") or []) if m.get("id") == self.a["ref_model"]]
            obs["status_loom"] = (me[0].get("loom") or {}) if me else None
            obs["status_context_length"] = me[0].get("context_length") if me else None
        except Exception as exc:
            obs["status_error"] = ("%s: %s" % (type(exc).__name__, exc))[:200]
        try:
            with urllib.request.urlopen(self.a["url"] + "/metrics", timeout=30) as resp:
                text = resp.read().decode("utf-8", "replace")
            self.save_text("metrics-after.txt", text)
            obs["metrics_bytes"] = len(text)
            obs["metrics_gauges"] = [l for l in text.splitlines() if l.startswith("loom_")][:60]
        except Exception as exc:
            obs["metrics_error"] = ("%s: %s" % (type(exc).__name__, exc))[:200]
        self.save("server-side.json", obs)
        return obs

    def guards_from_serve_failure(self, ver):
        lock = self.state.get("lock.json", {})
        return {"G0_preflight": bool(self.state.get("preflight.json", {}).get("ok")),
                "G1_program_sha_before_every_request": False,
                "G2_reasoning_nonempty_every_rep": False,
                "G3_finish_length_every_rep": False,
                "G4_prompt_tokens_identical_and_ge_8192": False,
                "L1_lock_held": bool(lock.get("acquired")),
                "L2_ss_snapshots": bool(self.state.get("ss-before")),
                "serve_reference_rc_zero": ver["rc"] == 0}

    def guards(self, r32, r2):
        rows = r32 + r2
        lock = self.state.get("lock.json", {})
        g = {"G0_preflight": bool(self.state.get("preflight.json", {}).get("ok")),
             "G1_program_sha_before_every_request": all(r.get("program_sha")
                                                        == self.a["expect_ref_llm_sha"] for r in rows),
             "G2_reasoning_nonempty_every_rep": all(r["len_reasoning"] > 0 for r in rows),
             "G3_finish_length_every_rep": all(r["finish_reason"] == "length" for r in rows),
             # L1 is read from lock.json (the artifact), never from the live handle: the handle is
             # None by the time the summary runs, which made the first summary of
             # results/20261207T123516Z report "D-void (L1_lock_held)" for a lock that WAS held.
             "L1_lock_held": bool(lock.get("acquired",
                                          lock.get("state") in ("held", "released"))),
             "L2_ss_snapshots": bool(self.state.get("ss-before")) and bool(self.state.get("ss-after")),
             "serve_reference_rc_zero": (self.state.get("serve-reference.json", {}) or {}).get("rc") == 0
             if self.state.get("serve-reference.json") is not None else None,
             "every_request_ok": all(r["ok"] for r in rows)}
        p32 = [str(r["prompt_tokens"]) for r in r32]
        g["G4_prompt_tokens_identical_and_ge_8192"] = (len(set(p32)) == 1 and p32[0] != "None"
                                                       and int(p32[0]) >= 8192)
        return g

    def resummarize(self):
        """Rebuild summary.json from an existing run dir's artifacts, firing nothing.

        Exists because the first summary of results/20261207T123516Z was computed by a driver
        version whose L1 guard read the live lock handle (already released) instead of the
        lock.json artifact. The rule is unchanged; the script is rerun over the same rows.
        """
        rows = [json.loads(l) for l in open(os.path.join(self.out, "rows.jsonl")) if l.strip()]
        for name in ("preflight.json", "lock.json", "serve-reference.json", "restore.json",
                     "tokenize.json"):
            path = os.path.join(self.out, name)
            if os.path.exists(path):
                self.state[name] = json.load(open(path))
        if os.path.exists(os.path.join(self.out, "texts.json")):
            self.texts = json.load(open(os.path.join(self.out, "texts.json")))
        for tag in ("before", "after"):
            path = os.path.join(self.out, "ss-%s.json" % tag)
            if os.path.exists(path):
                self.state["ss-%s" % tag] = json.load(open(path))
        self.model = (self.state.get("preflight.json") or {}).get("ref_model") or self.a["ref_model"]
        r32 = [r for r in rows if r["cell"] == "R32"]
        r2 = [r for r in rows if r["cell"] == "R2"]
        server_side = self.state.get("server-side.json", {})
        if os.path.exists(os.path.join(self.out, "server-side.json")):
            server_side = json.load(open(os.path.join(self.out, "server-side.json")))
        return self.summarize(r32, r2, self.guards(r32, r2), server_side)


def main():
    ap = argparse.ArgumentParser()
    for key, val in DEFAULTS.items():
        ap.add_argument("--%s" % key.replace("_", "-"), dest=key, default=val)
    ap.add_argument("--dry-run", action="store_true", help="preflight only, no serve, no request")
    ap.add_argument("--runid", default=None, help="with --resummarize: the run dir to rebuild")
    ap.add_argument("--resummarize", action="store_true",
                    help="rebuild summary.json from --runid's artifacts; fires nothing")
    a = vars(ap.parse_args())
    d = Driver(a)
    try:
        if a["resummarize"]:
            d.resummarize()
        else:
            d.run(dry=a["dry_run"])
    except Exception as exc:
        log("ABORT %s: %s" % (type(exc).__name__, str(exc)[:500]))
        sys.exit(1)


if __name__ == "__main__":
    main()
