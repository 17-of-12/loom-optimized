#!/usr/bin/env python3
"""`apu-kv-fp4-deck-20261209` — the window driver (runs ON strix-play in --live mode).

Arms A (deployed fp8, live deck) / B (fp4 pair, staged deck), blocks A B B A, one 4x192K fill
per block: four sequential ~192K sessions, salt-leading prompts, per-round /v1/status checkpoints,
pool abort at the registered 60 GiB, cache abort on any nonzero cached_tokens, and a restore
trap that cannot leave the bench stopped:

    python3 driver.py                    the registered plan, nothing executed
    python3 driver.py --selftest         parsers, builders, argument refusals, write path
    python3 driver.py --fake-run --fake-dir DIR
        [--inject pool-abort BLOCK ROUND | --inject-signal-after-session N | --inject-lease]
                                         the FULL lifecycle against a fake service (no real
                                         stop); the injections prove the abort paths and the trap
    python3 driver.py --live             the real window (refused off the bench, named)

Every threshold, the prompt builder, the admissibility rules, the MDE rule and the verdict order
come from analyze.py, which parses PREREGISTRATION.md — this file carries no second copy of any
of them (the d3-accounting discipline).
"""
from __future__ import annotations

import argparse
import atexit
import datetime as dt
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze  # noqa: E402  — the ONE home of the rule set

HERE = os.path.dirname(os.path.abspath(__file__))
PY = "/usr/bin/python3"
SERVE_CWD = "/home/austinsr/loom03"
SERVE_ENV_LD = "/home/austinsr/loom03/lib"
UNITS = ("loom-pool-guard-apu", "loom-serve-apu")  # stop order: guard first, serve second
UNITS_START = ("loom-serve-apu", "loom-pool-guard-apu")
PROBE_TEXT = "What is 17 x 23? Reply with only the number."
WARMUP_TEXT = "Reply with the single word: ok"
SLEEP_SCALE = 1.0  # fake mode shrinks wall sleeps only; the registered intervals are unchanged


def utcnow():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg):
    print("%s %s" % (utcnow(), msg), flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class BenchError(Exception):
    """A named refusal. The driver exits 2 on these with NO state change (fail closed)."""


class LeaseHeld(BenchError):
    pass


class HardwareFault(Exception):
    """GPU fault: hard stop, no retry (the reboot-only case)."""


# --------------------------------------------------------------------- run state + the trap

class RunState(object):
    """The accumulating summary + the restore contract. post_restore is written PENDING before
    the first stop_units and upgraded at every transition; the signal handlers and atexit run
    the same restore the normal path runs (idempotent). A driver that can leave the bench
    stopped is a defect — this class is the defence."""

    def __init__(self, bench, reg, sha, fake_dir=None, inject=None):
        self.bench = bench
        self.reg = reg
        self.sha = sha
        self.fake_dir = fake_dir
        self.inject = inject or {}
        self.runid = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.results = os.path.join(bench.home(reg["artifact_paths"]["host_dir"]), "results",
                                    self.runid)
        self.doc = {"schema": "fp4deck-window/1", "window": reg["window"], "prereg_sha256": sha,
                    "runid": self.runid, "mode": bench.name, "started_utc": utcnow(),
                    "deadline_utc": None, "blocks": [], "mde_decision": None,
                    "deadline_exceeded": False, "lease_held": None,
                    "post_restore": {"action": "pending",
                                     "reason": "run started, end state not yet captured"}}
        self.trap_armed = False       # set BEFORE the first stop_units
        self.handle = None            # the live serve handle, if any
        self.restored = False
        self.finalized = False
        self.sessions_done = 0
        self.start_t = time.time()
        self.deadline_s = int(reg["run"]["wall_budget"]["deadline_min"]) * 60
        os.makedirs(self.results, exist_ok=True)
        analyze.write_summary(self.results, "summary.json", self.doc)
        self.flush_post_restore()   # the canary exists BEFORE the first stop_units (pending)

    # -- the registered deadline / per-block ceiling
    def deadline_left(self):
        return self.start_t + self.deadline_s - time.time()

    def check_deadline(self, phase):
        if self.deadline_left() < 0:
            self.doc["deadline_exceeded"] = True
            self.save()
            raise BenchError("DEADLINE: %s exceeds the registered %d min window"
                             % (phase, self.deadline_s // 60))

    def check_block_ceiling(self, block, phase):
        if block.get("_t0") and time.time() - block["_t0"] > int(
                self.reg["run"]["wall_budget"]["per_block_ceiling_s"]):
            block["aborted"] = "ceiling"
            return False
        return True

    def save(self):
        analyze.write_summary(self.results, "summary.json", self.doc)
        self.flush_post_restore()

    def flush_post_restore(self):
        """The registered canary: results/<run>/post_restore.json, written before the first
        touch (pending) and upgraded at every transition. Mirrors doc['post_restore'] so the two
        never diverge; a hard crash leaves the last-flushed value, which is the point."""
        path = os.path.join(self.results, "post_restore.json")
        with open(path + ".tmp", "w") as fh:
            json.dump(self.doc["post_restore"], fh, indent=1, sort_keys=True, default=str)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(path + ".tmp", path)

    def rec(self, name, doc):
        path = os.path.join(self.results, name)
        with open(path + ".tmp", "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True, default=str)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(path + ".tmp", path)

    # -- the trap
    def install_handlers(self):
        def handler(signum, _frame):
            log("signal %s — emergency restore" % signum)
            try:
                self.emergency_restore(signum)
            except Exception:
                log("restore on signal failed:\n" + traceback.format_exc())
            sys.exit(128 + signum)

        signal.signal(signal.SIGINT, handler)
        signal.signal(signal.SIGTERM, handler)
        atexit.register(self.atexit_restore)

    def emergency_restore(self, signum=None):
        """The restore the normal path runs, on ANY exit path: stop the arm serve if one is up,
        start both units, verify the live arm, record the end state. Idempotent."""
        if self.restored:
            return
        self.restored = True
        if self.handle is not None:
            try:
                self.bench.serve_stop(self.handle, "trap")
            except Exception:
                log("trap serve_stop failed:\n" + traceback.format_exc())
            self.handle = None
        if self.trap_armed:
            ok = self.bench.start_units()
            end = self.verify_live(end="trap")
            self.doc["post_restore"] = {"action": "live-verified" if ok and end.get("ok")
                                        else "restore-failed",
                                        "reason": "emergency restore (signal %s)" % signum,
                                        "verify": end}
        else:
            self.doc["post_restore"] = {"action": "live-verified",
                                        "reason": "no state was touched (trap not armed); "
                                                  "units were never stopped",
                                        "verify": self.verify_live(end="trap")}
        self.doc["signal"] = str(signum) if signum else None
        self.save()

    def atexit_restore(self):
        if not self.finalized and not self.restored:
            try:
                self.emergency_restore(None)
            except Exception:
                log("atexit restore failed:\n" + traceback.format_exc())

    # -- the end-state verification (never HTTP 200 alone — trap 25b)
    def verify_live(self, end="normal"):
        reg = self.reg
        live = reg["subject"]["arm_a"]
        out = {"end": end, "ts": utcnow(), "ok": False}
        try:
            out["units"] = self.bench.units_active()
            out["models"] = self.bench.model_ids()
            out["probe391"] = self.bench.probe391(live["model_id"])
            out["program_sha"] = self.bench.file_sha(live["program"])
            out["deck_sha"] = self.bench.file_sha(live["deck"])
            out["program_sha_ok"] = out["program_sha"] == live["program_sha256"]
            out["deck_sha_ok"] = out["deck_sha"] == live["deck_sha256"]
            out["ok"] = (out["units"].get("loom-serve-apu") == "active"
                         and out["units"].get("loom-pool-guard-apu") == "active"
                         and live["model_id"] in out["models"]
                         and out["probe391"].get("ok")
                         and out["program_sha_ok"] and out["deck_sha_ok"])
        except Exception as exc:
            out["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:300])
        return out


# --------------------------------------------------------------------- the lease check

def parse_ss_peers(raw):
    """The established peers on :8402 from `ss -tn state established '( sport = :8402 )'`.
    Returns the list of PEER address:port strings (the column that names the other host)."""
    peers = []
    for line in (raw or "").splitlines():
        cols = line.split()
        if len(cols) >= 4 and cols[0] != "Recv-Q":
            peers.append(cols[3])
    return peers


def peer_ip(peer):
    """The address part of an `addr:port` peer (ss prints [addr]:port for v6)."""
    peer = peer.strip()
    if peer.startswith("["):
        return peer[1:peer.index("]")]
    return peer.rsplit(":", 1)[0] if ":" in peer else peer


def lease_violation(peers, allowed):
    """The peers that are NOT the loopback / the host's own addresses. Any non-empty list is a
    refusal: another host holds a connection to :8402 and the window must not start."""
    allowed_ips = set(allowed)
    bad = []
    for p in peers:
        ip = peer_ip(p)
        if ip not in allowed_ips:
            bad.append(p)
    return bad


# --------------------------------------------------------------------- the real bench (on strix-play)

class BenchReal(object):
    name = "live"

    def __init__(self, reg):
        self.reg = reg
        self.url = reg["host"]["url"]

    # -- paths on the box are absolute and used as-is
    def home(self, p):
        return p

    # -- probes
    def _run(self, argv, timeout=120, sudo=False):
        if sudo:
            argv = ["sudo", "-n"] + argv
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def is_bench(self):
        rc, out, _ = self._run(["systemctl", "is-active", "loom-serve-apu"], timeout=30)
        return out.strip() == "active"

    def lease_peers(self):
        rc, out, err = self._run(["ss", "-tn", "state", "established",
                                  "( sport = :8402 )"], timeout=60, sudo=True)
        if rc != 0:
            raise BenchError("lease probe failed (rc %d): %s" % (rc, (err or out)[:200]))
        return parse_ss_peers(out)

    def units_active(self):
        out = {}
        for u in UNITS:
            rc, o, _ = self._run(["systemctl", "is-active", u], timeout=30, sudo=True)
            out[u] = o.strip()
        return out

    def stop_units(self):
        for u in UNITS:  # guard first, serve second
            self._run(["systemctl", "stop", u], timeout=120, sudo=True)
        t0 = time.time()
        while time.time() - t0 < 120:
            rc, o, _ = self._run(["fuser", "/dev/kfd"], timeout=60, sudo=True)
            if not (o + "").strip() and not rc:
                break
            time.sleep(3)

    def start_units(self):
        for u in UNITS_START:
            self._run(["systemctl", "start", u], timeout=300, sudo=True)
        t0 = time.time()
        while time.time() - t0 < 300:
            st = self.units_active()
            if st.get("loom-serve-apu") == "active" and st.get("loom-pool-guard-apu") == "active":
                return True
            time.sleep(5)
        return False

    # -- serve control (the unit's own argv with --model replaced; the ggu mechanism)
    def serve_argv(self, deck_path):
        rc, out, err = self._run(["systemctl", "cat", "loom-serve-apu"], timeout=60, sudo=True)
        if rc != 0:
            raise BenchError("systemctl cat failed: %s" % err[:300])
        argv = None
        for line in out.splitlines():
            if line.startswith("ExecStart="):
                argv = shlex.split(line[len("ExecStart="):])
        if not argv:
            raise BenchError("no ExecStart found in loom-serve-apu")
        out = [a if not a.startswith("--model=") else "--model=%s" % deck_path for a in argv]
        if not any(a.startswith("--model=") for a in out):
            out.append("--model=%s" % deck_path)
        return out

    def port_free(self, timeout=120):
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
        raise BenchError("port 8402 still busy after %ds" % timeout)

    def kfd_free(self, timeout=180):
        t0 = time.time()
        while time.time() - t0 < timeout:
            rc, o, _ = self._run(["fuser", "/dev/kfd"], timeout=60, sudo=True)
            if not (o or "").strip():
                return True
            time.sleep(3)
        raise BenchError("/dev/kfd still held after %ds" % timeout)

    def serve_start(self, tag, deck_path):
        self.port_free()
        self.kfd_free()
        logs = os.path.join(self.home(self.reg["artifact_paths"]["host_dir"]), "logs")
        os.makedirs(logs, exist_ok=True)
        argv = self.serve_argv(deck_path)
        logf = open(os.path.join(logs, "serve-%s.log" % tag), "wb")
        env = dict(os.environ)
        env["LD_LIBRARY_PATH"] = SERVE_ENV_LD
        p = subprocess.Popen(argv, stdout=logf, stderr=subprocess.STDOUT, cwd=SERVE_CWD,
                             env=env, start_new_session=True)
        return {"proc": p, "tag": tag, "deck": deck_path, "pid": p.pid,
                "argv": argv, "log": os.path.join(logs, "serve-%s.log" % tag)}

    def serve_stop(self, handle, tag=""):
        p = handle["proc"]
        if p.poll() is not None:
            return p.returncode
        p.terminate()
        t0 = time.time()
        killed = False
        while p.poll() is None and not killed:
            if time.time() - t0 > 180:
                p.kill()
                killed = True
                break
            time.sleep(1)
        p.wait()
        return p.returncode

    # -- http
    def _http(self, url, body=None, timeout=30):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data,
                                     headers={"Content-Type": "application/json",
                                              "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8", "replace"))

    def status_doc(self, timeout=20):
        try:
            return self._http(self.url + "/v1/status", timeout=timeout)[1]
        except Exception:
            return None

    def model_ids(self, timeout=15):
        try:
            _, doc = self._http(self.url + "/v1/models", timeout=timeout)
            return [m.get("id") for m in (doc.get("data") or [])]
        except Exception:
            return []

    def active_requests(self):
        """(status endpoint, metrics) — the settle condition reads BOTH (the d3 definition)."""
        st_active = None
        doc = self.status_doc(timeout=10)
        if doc:
            m = analyze.parse_status(doc)
            st_active = m.get("status_active_requests")
        mt_active = None
        try:
            _, txt = self._http(self.url + "/metrics", timeout=10)
        except Exception:
            txt = None
        if txt is None:
            try:
                rc, out, _ = self._run(["curl", "-sS", "-m", "10", self.url + "/metrics"],
                                       timeout=30)
                txt = out
            except Exception:
                txt = None
        if txt:
            total, found = 0.0, False
            for line in txt.splitlines():
                if line.startswith("loom_serve_model_active_requests{"):
                    try:
                        total += float(line.split()[-1])
                        found = True
                    except ValueError:
                        continue
            mt_active = total if found else None
        return st_active, mt_active

    def wait_ready(self, model_id, timeout=900):
        t0 = time.time()
        last = None
        while time.time() - t0 < timeout:
            try:
                ids = self.model_ids()
                if ids:
                    last = {"models": ids}
                    doc = self.status_doc()
                    m = analyze.parse_status(doc or {})
                    last["registration"] = m.get("registration")
                    if ids and model_id in ids and last["registration"] == "ready":
                        return round(time.time() - t0, 1), last
            except Exception as exc:
                last = {"error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
            time.sleep(2)
        raise BenchError("not ready after %ds (model %s, last=%s)" % (timeout, model_id, last))

    def probe391(self, model_id, timeout=600):
        body = {"model": model_id, "messages": [{"role": "user", "content": PROBE_TEXT}],
                "max_tokens": 64, "temperature": 0.0, "stream": False}
        try:
            st, doc = self._http(self.url + "/v1/chat/completions", body, timeout=timeout)
            ans = doc["choices"][0]["message"]["content"]
        except Exception as exc:
            return {"http": None, "answer": "", "ok": False,
                    "error": "%s: %s" % (type(exc).__name__, str(exc)[:300])}
        return {"http": st, "answer": ans[:200], "ok": st == 200 and "391" in ans}

    def tokenize(self, model_id, text, timeout=300):
        return self._http(self.url + "/tokenize", {"model": model_id, "content": text},
                          timeout=timeout)[1]["tokens"]

    def chat(self, content, max_tokens, seed, session, model_id, timeout, want_text=False):
        body = {"model": model_id, "messages": [{"role": "user", "content": content}],
                "max_tokens": max_tokens, "temperature": 1.0, "stream": True,
                "stream_options": {"include_usage": True}, "seed": seed}
        req = urllib.request.Request(self.url + "/v1/chat/completions",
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
                             "cached_tokens": (u.get("prompt_tokens_details") or {})
                             .get("cached_tokens")}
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
                    "text_sha256": hashlib.sha256(text.encode()).hexdigest() if want_text
                    else None}
        except urllib.error.HTTPError as exc:
            try:
                err_body = exc.read().decode("utf-8", "replace")[:2000]
            except Exception:
                err_body = ""
            return {"ok": False, "http_status": exc.code, "ttft_s": None, "wall_s": None,
                    "usage": usage, "chunks": chunks, "finish_reason": finish,
                    "text_sha256": None, "error": "HTTPError %s: %s" % (exc.code, err_body)}
        except Exception as exc:
            return {"ok": False, "http_status": None, "ttft_s": None, "wall_s": None,
                    "usage": usage, "chunks": chunks, "finish_reason": finish,
                    "text_sha256": None,
                    "error": "%s: %s" % (type(exc).__name__, str(exc)[:500])}

    # -- files
    def file_sha(self, path):
        return sha256_file(path)

    def dmesg_fault_lines(self):
        rc, out, _ = self._run(["dmesg"], timeout=60, sudo=True)
        return [l for l in out.splitlines()
                if re.search(r"page fault|GCVM|gpu reset", l, re.I)]

    def guard_journal_actions(self, since):
        rc, out, _ = self._run(["journalctl", "-u", "loom-pool-guard-apu", "--since", since,
                                "--no-pager", "-o", "short-iso"], timeout=60, sudo=True)
        acts = re.findall(r"action=(trim|pin|restart)", out or "")
        return acts


# --------------------------------------------------------------------- the fake bench (dry runs)
#
# The dry run exercises the CONTROL FLOW — lease, stop, serve, rounds, aborts, trap, restore —
# against this stub. No real stop ever happens: stop_units/start_units/serve_start/serve_stop
# are logged no-ops. Two deliberate simplifications, both printed in the dry-run banner:
#   * wall sleeps are scaled by SLEEP_SCALE (the registered intervals are unchanged, only the
#     fake's own waiting is shortened);
#   * file shas under the fake home are DECLARED by the fake (the pinned program/storage/tokenizer
#     shas), because the fake home holds stub files; the real sha256_file is exercised against the
#     real repo files in --selftest instead.

class BenchFake(object):
    name = "fake"
    OVERHEAD = 15          # template overhead tokens, as measured per arm on the real service
    TOK_DIV = 4            # fake bytes-per-token for the fixture text

    def __init__(self, reg, fake_dir, inject=None):
        self.reg = reg
        self.dir = os.path.abspath(fake_dir)
        self.inject = inject or {}
        os.makedirs(self.dir, exist_ok=True)
        self.calls = []
        self.units = {"loom-serve-apu": "active", "loom-pool-guard-apu": "active"}
        self.serving = None            # {"tag","deck","model_id"}
        self.committed = int(19.7 * 2 ** 30)
        self.init_committed = self.committed   # the fresh-session baseline (pool model: 19.5-19.7 GiB)
        self.cached = int(0.0376 * 2 ** 30)
        self.rounds_into_block = 0
        self.block_committed_start = self.committed
        self.sessions = 0
        self.peers = list(self.inject.get("lease_peers", []))
        self.rate_a = 24044.0          # B/token, docs/52 cold fit — the fake's growth model
        # the fp4 fixture rate: the registered DERIVED prediction on the 24,044 cold-fit basis
        # (24,044 - 16,384 + 8,832 = 16,492 B/token). A fixture, not a measurement.
        self.rate_b = self.inject.get("rate_b", 16492.0)
        self.abort_gib = float(reg["run"]["pool_abort_gib"])
        self._call("init", dir=self.dir, inject=self.inject)

    # -- logging
    def _call(self, name, **kw):
        self.calls.append(dict(utc=utcnow(), call=name, **kw))
        with open(os.path.join(self.dir, "calls.jsonl"), "a") as fh:
            fh.write(json.dumps(dict(utc=utcnow(), call=name, **kw), sort_keys=True,
                                default=str) + "\n")

    # -- paths: every box path is mapped under the fake dir
    def home(self, p):
        if p.startswith("/home/austinsr/"):
            p = p[len("/home/austinsr/"):]
        return os.path.join(self.dir, p.lstrip("/"))

    # -- probes
    def is_bench(self):
        return True

    def lease_peers(self):
        self._call("lease_peers", peers=self.peers)
        return list(self.peers)

    def units_active(self):
        self._call("units_active", units=dict(self.units))
        return dict(self.units)

    def stop_units(self):
        self._call("stop_units", units_before=dict(self.units))
        self.units = {"loom-serve-apu": "inactive", "loom-pool-guard-apu": "inactive"}

    def start_units(self):
        self._call("start_units")
        self.units = {"loom-serve-apu": "active", "loom-pool-guard-apu": "active"}
        return True

    # -- serve control
    def serve_argv(self, deck_path):
        return ["loom-serve", "--model=%s" % deck_path, "--listen=0.0.0.0:8402"]

    def port_free(self, timeout=120):
        self._call("port_free")
        return True

    def kfd_free(self, timeout=180):
        self._call("kfd_free")
        return True

    def serve_start(self, tag, deck_path):
        model_id = self.reg["subject"]["arm_a"]["model_id"] if \
            deck_path == self.home(self.reg["subject"]["arm_a"]["deck"]) else \
            self.reg["subject"]["arm_b"]["model_id"]
        self.serving = {"tag": tag, "deck": deck_path, "model_id": model_id}
        self.rounds_into_block = 0
        # a fresh serve session means a fresh pool: committed returns to the fresh-session
        # baseline (the registered pool model's 19.5-19.7 GiB). Growth is measured per block
        # as (final - baseline), so this reset is what makes the per-block statistic the
        # block's own accumulation.
        self.committed = self.init_committed
        self.block_committed_start = self.committed
        self._call("serve_start", tag=tag, deck=deck_path, model_id=model_id,
                   committed_gib=round(self.committed / 2 ** 30, 4))
        return {"tag": tag, "deck": deck_path, "model_id": model_id, "pid": -1}

    def serve_stop(self, handle, tag=""):
        self._call("serve_stop", tag=handle.get("tag"), rc=0)
        self.serving = None
        return 0

    # -- http stubs
    def status_doc(self, timeout=20):
        mid = (self.serving or {}).get("model_id") or \
            self.reg["subject"]["arm_a"]["model_id"]
        tag = (self.serving or {}).get("tag")
        if self.inject.get("serve_fail") and self.inject["serve_fail"] == tag:
            # injected serve failure: the program did not compile / did not register. run_block's
            # ready-check reads this and raises -> serve_fail -> FAILURE (the run is withdrawn).
            return {"data": [{"id": mid, "loom": {"registration": "compile_failed",
                                                  "compilation": {"errors": 1},
                                                  "status": {"active_requests": 0}}}],
                    "server": {"resources": {
                        "pools": [{"memory": {
                            "retained": {"limit_bytes": int(
                                self.reg["run"]["abort_margins"]["limit_gib"] * 2 ** 30),
                                "reserved_bytes": int(89.0 * 2 ** 30),
                                "committed_bytes": self.committed, "cached_bytes": self.cached},
                            "workspace": {"committed_bytes": 0, "slab_count": 0}}}],
                            "listeners": [{"address": "0.0.0.0:8402",
                                           "waiting_for_capacity": False}]}}}
        return {"data": [{"id": mid, "loom": {"registration": "ready",
                                              "compilation": {"errors": 0},
                                              "status": {"active_requests": 0}}}],
                "server": {"resources": {
                    "pools": [{"memory": {
                        "retained": {"limit_bytes": int(
                            self.reg["run"]["abort_margins"]["limit_gib"] * 2 ** 30),
                            "reserved_bytes": int(89.0 * 2 ** 30),
                            "committed_bytes": self.committed,
                            "cached_bytes": self.cached},
                        "workspace": {"committed_bytes": int(2.19 * 2 ** 30),
                                      "slab_count": 10}}}],
                    "listeners": [{"address": "0.0.0.0:8402", "waiting_for_capacity": False}]}}}

    def model_ids(self, timeout=15):
        ids = [self.reg["subject"]["arm_a"]["model_id"]]
        if self.serving and self.serving["model_id"] != ids[0]:
            ids.append(self.serving["model_id"])
        return ids

    def active_requests(self):
        return 0, 0

    def wait_ready(self, model_id, timeout=900):
        self._call("wait_ready", model_id=model_id)
        return 0.1, {"models": self.model_ids(), "registration": "ready"}

    def probe391(self, model_id, timeout=600):
        self._call("probe391", model_id=model_id)
        return {"http": 200, "answer": "391", "ok": True}

    def tokenize(self, model_id, text, timeout=300):
        return max(1, len(text) // self.TOK_DIV)

    def chat(self, content, max_tokens, seed, session, model_id, timeout, want_text=False):
        self.sessions += 1
        self.sessions_done = self.sessions
        served = max(1, len(content) // self.TOK_DIV) + self.OVERHEAD
        cached = int(self.inject.get("cached_tokens", 0))
        usage = {"prompt_tokens": served, "completion_tokens": max_tokens,
                 "prompt_tokens_details": {"cached_tokens": cached}}
        self._call("chat", session=session, model_id=model_id, served=served,
                   cached=cached, sessions=self.sessions)
        # growth model: the fill's rounds add committed at the arm's rate
        if self.serving and served > 1000:  # a scored fill round, not a warm-up
            self.rounds_into_block += 1
            rate = self.rate_b if self.serving["model_id"] == \
                self.reg["subject"]["arm_b"]["model_id"] else self.rate_a
            self.committed += int(rate * served)
            inj = self.inject.get("pool_abort")
            if inj and inj[0] == self.serving["tag"] and \
                    self.rounds_into_block >= int(inj[1]):
                self.committed = int((self.abort_gib + 1.0) * 2 ** 30)
                self._call("inject-pool-abort", tag=self.serving["tag"],
                           committed_gib=round(self.committed / 2 ** 30, 2))
        return {"ok": True, "http_status": 200, "ttft_s": 0.2, "wall_s": 0.3,
                "usage": usage, "chunks": max_tokens, "finish_reason": "length",
                "error": None, "text_sha256": "fake"}

    # -- files
    def file_sha(self, path):
        """Declared shas for the fake home (see the class banner); real files hash for real."""
        declared = {
            self.home(os.path.join(self.reg["artifact_paths"]["host_dir"], "staging",
                                   "llm.fp4v-own.loom")):
                self.reg["subject"]["arm_b"]["program_sha256"],
            self.home(os.path.join(self.reg["artifact_paths"]["host_dir"], "staging",
                                   "storage.f4e2m1-pair.loom")):
                self.reg["subject"]["arm_b"]["storage_sha256"],
            self.home(self.reg["subject"]["arm_b"]["staged_package"] + "/program/llm.loom"):
                self.reg["subject"]["arm_b"]["program_sha256"],
            self.home(self.reg["subject"]["arm_b"]["staged_package"] + "/program/storage.loom"):
                self.reg["subject"]["arm_b"]["storage_sha256"],
            self.home(self.reg["subject"]["arm_b"]["staged_package"] + "/tokenizer.json"):
                self.reg["subject"]["arm_a"]["tokenizer_sha256"],
            self.home(self.reg["subject"]["arm_b"]["staged_deck"]):
                self.inject.get("staged_deck_sha", "f" * 64),
            self.home(self.reg["subject"]["arm_a"]["program"]):
                self.reg["subject"]["arm_a"]["program_sha256"],
            self.home(self.reg["subject"]["arm_a"]["storage"]):
                self.reg["subject"]["arm_a"]["storage_sha256"],
            self.home(self.reg["subject"]["arm_a"]["deck"]):
                self.reg["subject"]["arm_a"]["deck_sha256"],
            self.home(self.reg["subject"]["arm_a"]["tokenizer"]):
                self.reg["subject"]["arm_a"]["tokenizer_sha256"],
        }
        for key in (path, self.home(path)):
            if key in declared:
                self._call("file_sha_declared", path=path, sha=declared[key])
                return declared[key]
        for key in (path, self.home(path)):
            if os.path.exists(key):
                return sha256_file(key)
        return None

    def dmesg_fault_lines(self):
        inj = self.inject.get("gpu_fault")
        if inj and inj[0] == (self.serving or {}).get("tag") and \
                self.rounds_into_block >= int(inj[1]):
            # injected gpu fault: the fault count rises over the preflight baseline (0), so
            # check_gpu_fault raises HardwareFault (hard stop) on the round after the injection.
            return ["amdgpu: GPU reset begin (pid 4242)", "amdgpu: page fault at 0xdeadbeef"]
        return []

    def guard_journal_actions(self, since):
        return []


# --------------------------------------------------------------------- the window

def lease_check(bench, run, where):
    """The registered lease rule: refuse to start (exit 2, NO state change) if a peer outside
    allowed_peers holds an established connection to :8402."""
    peers = bench.lease_peers()
    bad = lease_violation(peers, run.reg["host"]["allowed_peers"])
    if bad:
        run.doc["lease_held"] = {"where": where, "peers": peers, "foreign": bad, "ts": utcnow()}
        run.save()
        raise LeaseHeld("foreign peer(s) on :8402 at %s: %s — refusing to start (no state "
                        "changed)" % (where, bad))
    return peers


def check_gate_receipts(bench, run):
    """The Step-0 smoke receipts must be present beside the driver and hash to the registered
    values — the window will not stage a pair the gate did not pass."""
    out = {}
    for name, key in (("gate-fp4v-own-vs-pair-storage.json", "explicit_pair_run"),
                      ("gate-pairs-20261209.txt", "pairs_run")):
        path = os.path.join(HERE, "records", name)
        want = run.reg["lineage"]["gate_receipts"][key]["sha256"]
        have = sha256_file(path) if os.path.exists(path) else None
        out[name] = {"registered": want, "found": have, "match": have == want}
        if have != want:
            raise BenchError("gate receipt %s missing or moved (%s != %s) — refusing to stage"
                             % (name, have, want))
    run.doc["gate_receipts"] = out
    run.save()
    return out


def preflight(bench, run):
    """Read-only: lease, units, live pins, gate receipts, probe391, dmesg baseline."""
    reg = run.reg
    lease_check(bench, run, "preflight")
    units = bench.units_active()
    if units.get("loom-serve-apu") != "active" or units.get("loom-pool-guard-apu") != "active":
        raise BenchError("preflight: units not both active: %s" % units)
    pins = {}
    for arm in ("arm_a",):
        for what, path_key, sha_key in (("program", "program", "program_sha256"),
                                        ("storage", "storage", "storage_sha256"),
                                        ("deck", "deck", "deck_sha256"),
                                        ("tokenizer", "tokenizer", "tokenizer_sha256")):
            p = reg["subject"][arm][path_key]
            sha = bench.file_sha(p)
            pins["%s_%s" % (arm, what)] = sha
            if sha != reg["subject"][arm][sha_key]:
                raise BenchError("preflight: live %s sha %s != pin %s" % (what, sha,
                                                                          reg["subject"][arm][sha_key]))
    check_gate_receipts(bench, run)
    probe = bench.probe391(reg["subject"]["arm_a"]["model_id"])
    if not probe.get("ok"):
        raise BenchError("preflight: probe391 failed: %s" % json.dumps(probe)[:300])
    run.doc["preflight"] = {"units": units, "pins": pins, "probe391": probe,
                            "dmesg_fault_lines": len(bench.dmesg_fault_lines()),
                            "peers": bench.lease_peers(), "ts": utcnow()}
    run.save()
    log("preflight ok: %s" % json.dumps({k: v for k, v in run.doc["preflight"].items()
                                         if k != "probe391"}))
    return run.doc["preflight"]


def stage_arm_b(bench, run):
    """Stage the arm-B package + deck. Idempotent: staged artifacts are reused only if their
    shas equal the pins; anything else aborts (the ggu pattern). Fake mode builds stubs under
    the fake home and declares the pinned shas (see the BenchFake banner)."""
    reg = run.reg
    b = reg["subject"]["arm_b"]
    a = reg["subject"]["arm_a"]
    staged_pkg = bench.home(b["staged_package"])
    staged_deck = bench.home(b["staged_deck"])
    src_prog = bench.home(os.path.join(reg["artifact_paths"]["host_dir"], "staging",
                                       "llm.fp4v-own.loom"))
    src_stor = bench.home(os.path.join(reg["artifact_paths"]["host_dir"], "staging",
                                       "storage.f4e2m1-pair.loom"))
    if bench.name == "fake":
        os.makedirs(os.path.join(staged_pkg, "program"), exist_ok=True)
        for rel in ("program/llm.loom", "program/storage.loom", "tokenizer.json", "model.json"):
            p = os.path.join(staged_pkg, rel)
            if not os.path.exists(p):
                with open(p, "w") as fh:
                    fh.write("fake-stub %s\n" % rel)
        for p in (src_prog, src_stor):
            if not os.path.exists(p):
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w") as fh:
                    fh.write("fake-staging-source\n")
        live_deck_path = bench.home(a["deck"])
        if not os.path.exists(live_deck_path):
            os.makedirs(os.path.dirname(live_deck_path), exist_ok=True)
            with open(live_deck_path, "w") as fh:
                json.dump({"name": a["model_id"],
                           "model": {"path": os.path.join(a["program"].rsplit("/program/", 1)[0],
                                                          "model.json")},
                           "context_length": 196608}, fh, indent=1, sort_keys=True)
    else:
        if os.path.exists(staged_pkg):
            got = bench.file_sha(os.path.join(staged_pkg, "program", "llm.loom"))
            if got != b["program_sha256"]:
                raise BenchError("staging: %s exists with unexpected program sha %s — the window "
                                 "does not overwrite staged state" % (staged_pkg, got))
        else:
            shutil.copytree(bench.home(a["program"].rsplit("/program/", 1)[0]), staged_pkg,
                            symlinks=False)  # cp -r semantics (trap 38: not -a)
            shutil.copyfile(src_prog, os.path.join(staged_pkg, "program", "llm.loom"))
            shutil.copyfile(src_stor, os.path.join(staged_pkg, "program", "storage.loom"))
        if bench.file_sha(os.path.join(staged_pkg, "program", "llm.loom")) != b["program_sha256"]:
            raise BenchError("staging: staged program sha != pin")
        if bench.file_sha(os.path.join(staged_pkg, "program", "storage.loom")) != b["storage_sha256"]:
            raise BenchError("staging: staged storage sha != pin")
        if bench.file_sha(os.path.join(staged_pkg, "tokenizer.json")) != \
                bench.file_sha(a["tokenizer"]):
            raise BenchError("staging: tokenizer mismatch between staged and live package")
    live_deck = json.load(open(bench.home(a["deck"])))
    if live_deck.get("name") != a["model_id"]:
        raise BenchError("staging: live deck name %r unexpected" % live_deck.get("name"))
    deck = dict(live_deck)
    deck["name"] = b["model_id"]
    if isinstance(deck.get("model"), dict):
        deck["model"] = dict(deck["model"])
        deck["model"]["path"] = os.path.join(staged_pkg, "model.json")
    else:
        raise BenchError("staging: live deck has no model.path object")
    rendered = json.dumps(deck, indent=1, sort_keys=True)
    if os.path.exists(staged_deck):
        if open(staged_deck).read() != rendered:
            raise BenchError("staging: %s exists and differs from the rendered deck — the window "
                             "does not overwrite staged state" % staged_deck)
    else:
        with open(staged_deck, "w") as fh:
            fh.write(rendered)
    out = {"pkg": staged_pkg, "prog_sha": b["program_sha256"], "storage_sha": b["storage_sha256"],
           "deck": staged_deck, "deck_sha": bench.file_sha(staged_deck),
           "deck_fields_changed": ["name", "model.path"]}
    run.doc["staging"] = out
    run.save()
    log("staging: %s" % json.dumps(out))
    return out


def measure_overhead(bench, run, model_id):
    text = analyze.FOX * 20 + analyze.TAIL
    raw = bench.tokenize(model_id, text)
    r = bench.chat(text, 1, 71, "ovh-%s" % model_id, model_id, 180)
    if not r["ok"]:
        raise BenchError("overhead probe failed: %s" % r["error"])
    overhead = r["usage"]["prompt_tokens"] - raw
    details = r["usage"].get("prompt_tokens_details") or {}
    run.doc.setdefault("overhead", {})[model_id] = {"raw": raw, "served": r["usage"]["prompt_tokens"],
                                                    "overhead": overhead,
                                                    "cached": details.get("cached_tokens")}
    run.save()
    return overhead


def fit_prompt(bench, run, model_id, block_id, rnd, overhead, fill):
    """The ggu fit_shape method against the arm's own tokenizer; the SERVED count is what the
    admissibility band reads, the fit only aims it. Fail closed: a fit that cannot reach the
    band aborts the block BEFORE any scored session runs."""
    target, tol = int(fill["target_tokens"]), int(fill["fit_tol"])
    salt = analyze.salt_for(block_id, rnd)
    salt_tokens = bench.tokenize(model_id, salt)
    tail_tokens = bench.tokenize(model_id, analyze.TAIL)
    per = bench.tokenize(model_id, analyze.prompt_for(block_id, rnd, 1)) - tail_tokens - salt_tokens
    n = analyze.fit_repeats(target, salt_tokens, tail_tokens, per, overhead)
    served_est = None
    for _ in range(4):
        text = analyze.prompt_for(block_id, rnd, n)
        served_est = bench.tokenize(model_id, text) + overhead
        if abs(served_est - target) <= tol:
            break
        adj = analyze.refit(target, served_est, per, tol, n)
        if adj == 0:
            break
        n += adj
    if served_est is None or abs(served_est - target) > tol:
        raise BenchError("fit failed for %s r%d: served_est %s outside [%d, %d] after refinement "
                         "(per-repeat %d tokens) — refusing to run a session that cannot be "
                         "admissible" % (block_id, rnd, served_est, target - tol, target + tol, per))
    return analyze.prompt_for(block_id, rnd, n), {"n": n, "served_est": served_est}


def fit_all(bench, run):
    """REMOVED from the flow (kept as a named refusal so a stray call cannot silently fit
    against a model that is not served). Prompts are fitted INSIDE run_block, after that block's
    serve is ready: an arm's model_id is only served during that arm's block, so fitting arm B's
    prompts against the live service before any B block would hit a model the service does not
    know. Both arms share the tokenizer (registered; staging verifies 440cd8cf… equal), which is
    why the ggu single-overhead pattern is sound — but the per-block fit measures each arm's own
    overhead anyway and costs only tokenizes plus one small chat."""
    raise BenchError("fit_all is not part of the registered flow — fitting happens per block")


def settle(bench, run):
    """The registered settle: poll BOTH active sources to 0, hold the grace. Returns settled?"""
    s = run.reg["run"]["settle"]
    interval = max(0.01, float(s["poll_interval_s"]) * SLEEP_SCALE)
    polls = max(1, int(s["poll_max_s"]) // max(1, int(s["poll_interval_s"])))
    settled = False
    for _ in range(polls):
        st, mt = bench.active_requests()
        if st == 0 and mt == 0:
            settled = True
            break
        time.sleep(interval)
    time.sleep(float(s["grace_s"]) * SLEEP_SCALE)
    return settled


def check_gpu_fault(bench, run, phase):
    """The registered gpu failure signature: the dmesg 'page fault|GCVM|gpu reset' count rising
    above the preflight baseline is a hard stop, no retry (the reboot-only case). A failed dmesg
    read is logged and NOT fatal — the serve/session/guard signatures still apply, and failing the
    window because dmesg is unreadable would be over-reach; a RISE in the count is what faults."""
    baseline = (run.doc.get("preflight") or {}).get("dmesg_fault_lines")
    try:
        current = len(bench.dmesg_fault_lines())
    except Exception as exc:
        log("%s: dmesg read failed (%s) — gpu-fault check blind for this read" % (phase, exc))
        return
    if baseline is not None and current > baseline:
        raise HardwareFault("%s: dmesg fault lines rose %s -> baseline %s — hard stop, no retry"
                            % (phase, current, baseline))


def run_block(bench, run, block_id):
    """One serve session for one block: lease re-check, stop, serve, fit this block's prompts
    against the served model, warm-up + baseline, four scored rounds with per-round /v1/status
    checkpoints and the registered aborts, restore."""
    reg = run.reg
    fill = reg["run"]["fill"]
    arm = "A" if block_id.startswith("A") else "B"
    subj = reg["subject"]["arm_%s" % arm.lower()]
    deck = bench.home(subj["deck"] if arm == "A" else subj["staged_deck"])
    model_id = subj["model_id"]
    pkg_prog = (bench.home(subj["program"]) if arm == "A"
                else os.path.join(bench.home(subj["staged_package"]), "program", "llm.loom"))
    lease_check(bench, run, "before-%s" % block_id)
    block = {"block": block_id, "arm": arm, "aborted": None, "rounds": [],
             "started_utc": utcnow(), "_t0": time.time(), "guard_restarts": 0}
    run.doc["blocks"].append(block)
    run.trap_armed = True          # armed BEFORE the first stop_units
    bench.stop_units()
    handle = None
    try:
        run.check_deadline(block_id)
        handle = bench.serve_start(block_id, deck)
        run.handle = handle
        ready_s, last = bench.wait_ready(model_id, int(reg["run"]["wall_budget"]
                                                    .get("ready_timeout_s", 900)))
        prog_sha = bench.file_sha(pkg_prog)
        if prog_sha != subj["program_sha256"]:
            block["program_sha_mismatch"] = {"box": prog_sha,
                                             "pin": subj["program_sha256"]}
            raise BenchError("%s: program sha on box %s != pin %s"
                             % (block_id, prog_sha, subj["program_sha256"]))
        doc = bench.status_doc()
        m = analyze.parse_status(doc or {})
        block["ready_s"] = ready_s
        block["program_sha"] = prog_sha
        block["deck_sha"] = bench.file_sha(deck)
        block["registration"] = m.get("registration")
        block["compile_errors"] = m.get("compile_errors")
        if m.get("registration") != "ready" or m.get("compile_errors"):
            block["serve_fail"] = "registration=%s compile_errors=%s" % (m.get("registration"),
                                                                         m.get("compile_errors"))
            raise BenchError("%s: %s" % (block_id, block["serve_fail"]))
        run.rec("status-%s.json" % block_id, doc)
        # fit this block's prompts against the model that is being served RIGHT NOW (ggu
        # fit_shape; per-arm overhead measured here — an arm's model_id is only served during
        # that arm's block). The overhead probe is uncounted and lands inside the baseline.
        overhead = measure_overhead(bench, run, model_id)
        block_prompts = {}
        for rnd in range(1, int(fill["rounds"]) + 1):
            text, info = fit_prompt(bench, run, model_id, block_id, rnd, overhead, fill)
            block_prompts[rnd] = (text, info)
        run.doc.setdefault("prompts", {}).update(
            {"%s-r%d" % (block_id, rnd): info for rnd, (_, info) in block_prompts.items()})
        run.save()
        log("%s: prompts fitted against %s (overhead %d)" % (block_id, model_id, overhead))
        # warm-up (uncounted), then the baseline after its settle
        w = bench.chat(WARMUP_TEXT, 16, 7, "%s-warm" % block_id, model_id, 180)
        if not w["ok"]:
            block["serve_fail"] = "warm-up failed: %s" % w["error"]
            raise BenchError("%s: %s" % (block_id, block["serve_fail"]))
        settle(bench, run)
        base_doc = bench.status_doc()
        base = analyze.parse_status(base_doc or {})
        block["baseline_committed_bytes"] = base.get("retained_committed_bytes")
        block["baseline_cached_bytes"] = base.get("retained_cached_bytes")
        prev_committed = block["baseline_committed_bytes"]
        # the four scored rounds
        for rnd in range(1, int(fill["rounds"]) + 1):
            run.check_deadline("%s-r%d" % (block_id, rnd))
            if not run.check_block_ceiling(block, "r%d" % rnd):
                block["aborted"] = "ceiling"
                break
            text, info = block_prompts[rnd]
            seed = 1000 * int(block_id[1]) + rnd
            r = bench.chat(text, int(fill["max_tokens"]), seed,
                           "%s-r%d" % (block_id, rnd), model_id,
                           int(reg["run"]["wall_budget"]["session_timeout_s"]),
                           want_text=True)
            run.scored_sessions = getattr(run, "scored_sessions", 0) + 1
            inj_n = run.inject.get("signal_after_session")
            if inj_n and run.scored_sessions >= int(inj_n):
                log("injected SIGTERM after scored session %d — the trap must fire"
                    % run.scored_sessions)
                os.kill(os.getpid(), signal.SIGTERM)
            during = bench.status_doc()          # /v1/status checkpoint while the request landed
            settled = settle(bench, run)
            after = bench.status_doc()
            ma = analyze.parse_status(after or {})
            rec = {"block": block_id, "arm": arm, "round": rnd, "seed": seed,
                   "prompt_sha256": analyze.prompt_sha256(block_id, rnd, info["n"]),
                   "fit": info, "ok": r["ok"], "http_status": r["http_status"],
                   "ttft_s": r["ttft_s"], "wall_s": r["wall_s"], "usage": r["usage"],
                   "finish_reason": r["finish_reason"], "error": r["error"],
                   "text_sha256": r["text_sha256"], "settled": settled,
                   "committed_after_bytes": ma.get("retained_committed_bytes"),
                   "committed_cached_bytes": ma.get("retained_cached_bytes"),
                   "committed_during_bytes": analyze.parse_status(during or {})
                   .get("retained_committed_bytes"),
                   "workspace_slab_count": ma.get("workspace_slab_count"),
                   "program_sha": prog_sha, "deck_sha": block["deck_sha"]}
            block["rounds"].append(rec)
            with open(os.path.join(run.results, "rounds.jsonl"), "a") as fh:
                fh.write(json.dumps(rec, sort_keys=True, default=str) + "\n")
            run.save()
            # the registered aborts, fail closed, in the registered order. The gpu check goes
            # first: a hardware fault is a FAILURE (hard stop) and outranks a pool/cache abort.
            check_gpu_fault(bench, run, "%s-r%d" % (block_id, rnd))
            cg = ma.get("retained_committed_bytes")
            if cg is not None and cg > int(run.reg["run"]["pool_abort_gib"] * 2 ** 30):
                block["aborted"] = "pool"
                log("%s: POOL ABORT — committed %.2f GiB > %.1f after r%d"
                    % (block_id, cg / 2 ** 30, reg["run"]["pool_abort_gib"], rnd))
                break
            usage = r["usage"] or {}
            details = usage.get("prompt_tokens_details")
            cached = details.get("cached_tokens") if isinstance(details, dict) \
                else usage.get("cached_tokens")
            if cached != 0:
                block["aborted"] = "cache"
                log("%s: CACHE ABORT — round %d cached_tokens=%r (must be 0)"
                    % (block_id, rnd, cached))
                break
            if prev_committed is not None and cg is not None and \
                    cg < prev_committed - int(0.25 * 2 ** 30):
                block.setdefault("pool_release_events", []).append(
                    {"round": rnd, "from_bytes": prev_committed, "to_bytes": cg,
                     "note": "committed dropped > 0.25 GiB with the guard stopped"})
            prev_committed = cg
            acts = bench.guard_journal_actions(block["started_utc"])
            block["guard_restarts"] = sum(1 for a in acts if a == "restart")
            if block["guard_restarts"]:
                raise BenchError("%s: guard restarted during the block" % block_id)
        else:
            block["final_committed_bytes"] = prev_committed
        block["finished_utc"] = utcnow()
    except HardwareFault as hf:
        # a hardware fault is a registered FAILURE signature: record it, let the finally restore,
        # and let run_window halt + decide (FAILURE). Not re-raised, so the verdict is still
        # computed and recorded — consistent with serve_fail. run_window's own HardwareFault
        # handler stays as a safety net for any fault raised outside a block.
        block["hardware_fault"] = str(hf)
        log("%s: HARDWARE FAULT — %s" % (block_id, hf))
    except BenchError as exc:
        if not block.get("serve_fail"):
            block["serve_fail"] = str(exc)
        log("%s: %s" % (block_id, exc))
    finally:
        run.handle = None
        if handle is not None:
            bench.serve_stop(handle, block_id)
        bench.start_units()
        st = bench.units_active()
        block["units_after_restore"] = st
        if st.get("loom-serve-apu") != "active" or st.get("loom-pool-guard-apu") != "active":
            run.doc["post_restore"] = {"action": "restore-failed",
                                       "reason": "units not active after %s restore" % block_id,
                                       "verify": {"units": st}}
            run.save()
    run.save()
    return block


# --------------------------------------------------------------------- the window runner

def write_text_run(run, name, text):
    path = os.path.join(run.results, name)
    with open(path + ".tmp", "w") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(path + ".tmp", path)


def run_window(bench, reg, sha):
    run = RunState(bench, reg, sha, inject=getattr(bench, "inject", {}))
    run.install_handlers()
    rc = 0
    try:
        preflight(bench, run)
        stage_arm_b(bench, run)
        halted_after = None
        for block_id in reg["run"]["blocks"]:
            block = run_block(bench, run, block_id)
            if block_id == "A1":
                dec = analyze.mde_decision(run.doc, reg)
                run.doc["mde_decision"] = dec
                run.rec("mde-decision.json", dec)
                run.save()
            if block.get("serve_fail") or block.get("hardware_fault"):
                log("halting the window after %s (registered: a serve/hardware failure halts; "
                    "the trap already restored)" % block_id)
                halted_after = block_id
                break
        verdict = analyze.decide(run.doc, reg)
        run.doc["verdict"] = verdict
        text = analyze.render(run.doc, reg)
        write_text_run(run, "analysis.txt", text)
        end = run.verify_live(end="final")
        reason = ("window halted after %s (serve/hardware failure); bench restored and "
                  "verified" % halted_after) if halted_after else (
                      "normal end of window: all %d registered blocks ran" % len(reg["run"]["blocks"]))
        run.doc["post_restore"] = {"action": "live-verified" if end.get("ok") else "restore-failed",
                                   "reason": reason, "verify": end}
        run.finalized = True
        run.doc["finished_utc"] = utcnow()
        run.save()
        print(text)
    except LeaseHeld as exc:
        log("REFUSED: %s" % exc)
        rc = 2
    except HardwareFault as exc:
        log("HARDWARE FAULT: %s — hard stop, no retry" % exc)
        rc = 1
    except BenchError as exc:
        log("REFUSED: %s" % exc)
        rc = 2
    except Exception:
        log("unexpected driver error:\n" + traceback.format_exc())
        rc = 1
    finally:
        if not run.finalized and not run.restored:
            run.emergency_restore(None)
    return rc


# --------------------------------------------------------------------- the plan (no execution)

def print_plan(reg, sha):
    lines = ["apu-kv-fp4-deck-20261209 — registered plan (nothing executed)",
             "registration sha256 %s" % sha,
             "window          %s" % reg["window"],
             "blocks          %s (one serve session per block, guard stopped for the block)"
             % " ".join(reg["run"]["blocks"]),
             "fill            %d sequential sessions/block, target %d served prompt tokens "
             "(band [%d, %d], max_tokens %d), floor %d tokens"
             % (reg["run"]["fill"]["rounds"], reg["run"]["fill"]["target_tokens"],
                reg["run"]["fill"]["band_lo"], reg["run"]["fill"]["band_hi"],
                reg["run"]["fill"]["max_tokens"], reg["run"]["fill"]["fill_floor_tokens"]),
             "arm A           %s program %s" % (reg["subject"]["arm_a"]["name"],
                                                reg["subject"]["arm_a"]["program_sha256"][:16]),
             "arm B           %s program %s storage %s"
             % (reg["subject"]["arm_b"]["name"],
                reg["subject"]["arm_b"]["program_sha256"][:16],
                reg["subject"]["arm_b"]["storage_sha256"][:16]),
             "statistic       %s" % reg["run"]["per_round_statistic"]["definition"],
             "pool abort      %.1f GiB (headroom to limit %.1f GiB)"
             % (reg["run"]["pool_abort_gib"],
                reg["run"]["abort_margins"]["headroom_to_limit_gib"]),
             "MDE             base %.3f, raise-only after A1 (trigger %.3f, cap %.3f)"
             % (reg["decision_rule"]["mde_base"], reg["decision_rule"]["mde_raise_trigger"],
                reg["decision_rule"]["mde_cap"]),
             "verdicts        %s" % " / ".join(reg["decision_rule"]["verdicts"]),
             "deadline        %d min, per-block ceiling %d s, session timeout %d s"
             % (reg["run"]["wall_budget"]["deadline_min"],
                reg["run"]["wall_budget"]["per_block_ceiling_s"],
                reg["run"]["wall_budget"]["session_timeout_s"]),
             "",
             "the 16 salts (deterministic; analyze.py prints them too):"]
    for bid in reg["run"]["blocks"]:
        for r in range(1, int(reg["run"]["fill"]["rounds"]) + 1):
            lines.append("  %s r%d: %r" % (bid, r, analyze.salt_for(bid, r)))
    print("\n".join(lines))


# --------------------------------------------------------------------- selftest

def driver_selftest():
    """Argument parsing, parsers, builders, the write path and the fixture verdicts — exercised,
    not asserted. The fake-run LIFECYCLE (lease/stop/serve/abort/trap/restore) is proven by the
    --fake-run invocations, which are the dry run itself."""
    import tempfile
    reg, sha = analyze.load_registration()
    checks, fails = [], []

    def check(name, ok, detail=""):
        checks.append(name)
        if not ok:
            fails.append("%s: %s" % (name, detail))

    check("driver imports analyze from its own directory",
          analyze.__file__.startswith(HERE), analyze.__file__)
    # -- argument parsing refusals (every one exits 2 with a named error, no execution)
    with open(os.devnull, "w") as dn:
        old = sys.stdout
        sys.stdout = dn
        try:
            r_plan = main([])
            r_bogus = main(["--bogus"])
            r_nodir = main(["--fake-run"])
            r_both = main(["--live", "--fake-run", "--fake-dir", "/tmp/x"])
            r_inject_live = main(["--live", "--inject-signal-after-session", "1"])
            r_inject_partial = main(["--fake-run", "--fake-dir", "/tmp/x", "--inject", "pool-abort"])
        finally:
            sys.stdout = old
    check("no args prints the plan, exit 0", r_plan == 0, str(r_plan))
    check("unknown argument exits 2", r_bogus == 2, str(r_bogus))
    check("--fake-run without --fake-dir exits 2 (named)", r_nodir == 2, str(r_nodir))
    check("--live and --fake-run together exit 2", r_both == 2, str(r_both))
    check("test hooks on the live path exit 2 (no injections ever run live)",
          r_inject_live == 2, str(r_inject_live))
    check("--inject pool-abort without BLOCK ROUND exits 2", r_inject_partial == 2,
          str(r_inject_partial))
    # -- the analyzer's own selftest (fixtures, prompt builder, statistic, MDE)
    rc_an = analyze.selftest()
    check("analyze --selftest passes", rc_an == 0, "see the analyze lines above")
    # -- the gate receipts hash to the registered values (the real sha path, real files)
    for name, key in (("gate-fp4v-own-vs-pair-storage.json", "explicit_pair_run"),
                      ("gate-pairs-20261209.txt", "pairs_run")):
        p = os.path.join(HERE, "records", name)
        have = sha256_file(p) if os.path.exists(p) else None
        check("receipt %s matches the registration" % name,
              have == reg["lineage"]["gate_receipts"][key]["sha256"], str(have))
    # -- the lease parser
    clean = "Recv-Q Send-Q Local Address:Port Peer Address:Port\n"
    loop = clean + "0 0 127.0.0.1:8402 127.0.0.1:52000\n"
    foreign = clean + "0 0 192.168.6.143:8402 10.0.0.9:51234\n"
    v6 = clean + "0 0 [::1]:8402 [::1]:40000\n"
    check("ss parser: clean header has no peers", parse_ss_peers(clean) == [], repr(clean))
    check("ss parser: loopback peer parsed",
          parse_ss_peers(loop) == ["127.0.0.1:52000"], repr(loop))
    check("lease: loopback is allowed", lease_violation(parse_ss_peers(loop),
                                                        reg["host"]["allowed_peers"]) == [])
    check("lease: a foreign peer is a violation",
          lease_violation(parse_ss_peers(foreign), reg["host"]["allowed_peers"])
          == ["10.0.0.9:51234"], repr(foreign))
    check("lease: v6 loopback is allowed", lease_violation(parse_ss_peers(v6),
                                                           reg["host"]["allowed_peers"]) == [])
    check("lease: the host's own address is allowed",
          lease_violation(["192.168.6.143:55555"], reg["host"]["allowed_peers"]) == [])
    # -- the write path round-trips through .tmp + rename
    with tempfile.TemporaryDirectory() as td:
        analyze.write_summary(td, "summary.json", {"x": 1})
        back = json.load(open(os.path.join(td, "summary.json")))
        check("write path round-trips", back == {"x": 1}, str(back))
        check("no .tmp left behind", not os.path.exists(os.path.join(td, "summary.json.tmp")))
    # -- the registered numbers the driver reads are the registered numbers
    check("pool abort threshold is 60.0 GiB", reg["run"]["pool_abort_gib"] == 60.0)
    f = reg["run"]["fill"]
    check("fit band is target±tol capped at context-max_tokens",
          f["band_lo"] == f["target_tokens"] - f["fit_tol"]
          and f["band_hi"] == min(f["target_tokens"] + f["fit_tol"], 196608 - f["max_tokens"]),
          json.dumps({k: f[k] for k in ("target_tokens", "fit_tol", "band_lo", "band_hi",
                                        "max_tokens")}))
    check("the statistic definition is the registered difference-of-readings",
          "committed_bytes_after_settle" in reg["run"]["per_round_statistic"]["definition"])
    print("driver selftest: %d checks, %d failures" % (len(checks), len(fails)))
    for x in fails:
        print("FAIL", x)
    return 1 if fails else 0


# --------------------------------------------------------------------- CLI

def main(argv=None):
    global SLEEP_SCALE
    argv = list(sys.argv[1:] if argv is None else argv)
    import argparse
    p = argparse.ArgumentParser(prog="driver.py", description="apu-kv-fp4-deck-20261209 window driver")
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--live", action="store_true", help="the real window (on strix-play only)")
    p.add_argument("--fake-run", action="store_true",
                   help="the full lifecycle against a fake service (no real stop)")
    p.add_argument("--fake-dir", help="the fake bench's home (required with --fake-run)")
    p.add_argument("--inject", choices=["pool-abort", "lease", "serve-fail", "gpu-fault"],
                   help="fake-only injection: pool-abort BLOCK ROUND, serve-fail BLOCK (the "
                        "program does not compile/register), gpu-fault BLOCK ROUND (dmesg fault "
                        "count rises after that round), or lease (a foreign peer)")
    p.add_argument("--inject-block")
    p.add_argument("--inject-round")
    p.add_argument("--inject-signal-after-session", type=int,
                   help="fake-only: send the driver SIGTERM after N scored sessions (trap proof)")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return exc.code if exc.code is not None else 2
    reg, sha = analyze.load_registration()
    if args.selftest:
        if args.live or args.fake_run:
            print("--selftest takes no run flags", file=sys.stderr)
            return 2
        return driver_selftest()
    if args.live and args.fake_run:
        print("--live and --fake-run are mutually exclusive", file=sys.stderr)
        return 2
    inject = {}
    if args.live and (args.inject or args.inject_signal_after_session or args.fake_dir):
        print("test hooks never run on the live path", file=sys.stderr)
        return 2
    if args.inject == "pool-abort" and not (args.inject_block and args.inject_round):
        print("--inject pool-abort requires --inject-block BLOCK --inject-round ROUND",
              file=sys.stderr)
        return 2
    if args.inject == "serve-fail" and not args.inject_block:
        print("--inject serve-fail requires --inject-block BLOCK", file=sys.stderr)
        return 2
    if args.inject == "gpu-fault" and not (args.inject_block and args.inject_round):
        print("--inject gpu-fault requires --inject-block BLOCK --inject-round ROUND",
              file=sys.stderr)
        return 2
    if not args.live and not args.fake_run:
        print_plan(reg, sha)
        return 0
    if args.fake_run:
        if not args.fake_dir:
            print("--fake-run requires --fake-dir DIR", file=sys.stderr)
            return 2
        if args.inject == "pool-abort":
            inject["pool_abort"] = (args.inject_block, int(args.inject_round))
        if args.inject == "serve-fail":
            inject["serve_fail"] = args.inject_block
        if args.inject == "gpu-fault":
            inject["gpu_fault"] = (args.inject_block, int(args.inject_round))
        if args.inject == "lease":
            inject["lease_peers"] = ["10.0.0.9:51234"]
        if args.inject_signal_after_session:
            inject["signal_after_session"] = args.inject_signal_after_session
        SLEEP_SCALE = 0.02   # wall sleeps only; the registered intervals are unchanged
        bench = BenchFake(reg, args.fake_dir, inject)
        print("fake bench: %s (shas declared by the fake; sleeps scaled; no real stop)"
              % args.fake_dir)
        return run_window(bench, reg, sha)
    # --live
    bench = BenchReal(reg)
    if not bench.is_bench():
        print("refused: loom-serve-apu is not active on this host — this driver runs on "
              "strix-play, not here", file=sys.stderr)
        return 2
    SLEEP_SCALE = 1.0
    return run_window(bench, reg, sha)


if __name__ == "__main__":
    sys.exit(main())
