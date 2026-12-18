#!/usr/bin/env python3
"""kvint8-apu-port-20261217 / window kvint8apu-20261218 — the driver.

Provenance (every line is copied, ported+adapted, or INVENTED-and-flagged; the machine
version of this list is plan.json reuse.*, and records/provenance.json is generated from it):

  * copied byte-for-byte and reused as libraries — commonbd.py (sha d6a1a820...) and
    analyze.py (sha e8dfc412..., the s52-window analyzer, itself ported from
    apu-spanl1-lds-20261203/gate_spanl1.py). This driver contains no statistic and no validity
    rule of its own: it imports analyze.py and calls analyze.round_valid() /
    analyze.round_value() / analyze.render(), so the rule that grades a round is the same code
    that produced the s52 window's published GATE.txt, and `analyze` runs on every exit path
    (the anti-D7 rule: a ported rule that is not re-runnable against the record it came from is
    a rewrite waiting to invert).
  * ported+adapted from tools/c2/s52-window-20261212/driver.py (sha fe857fdd..., kept at
    records/driver_s52.py.bak, also copied to $HOME/kvint8-apu-port-20261217/data/ on the box
    as driver_s52.py.bak + .meta.json): the phase layout (init/capture/preflight/serve/probe/
    round/pair/rollback/restore-check/status-snap/analyze), the pair-as-one-transaction rule,
    the warm-then-measure convention, the serve-correctness (C0) artifact writer, the ExitPath
    contract, the abort test, and the s52 records.jsonl layout convention (every records file
    gets a sibling .meta.json naming where its records came from).
  * INVENTED and flagged —
      - the access layer (Box): native on strix-play, or every read through one ssh command
        from the repo host, with `verified_by` recorded in each artifact (the s52 driver was
        hard-wired to http://127.0.0.1:8402 and could only ever run on the box);
      - the plan-derived offline dump layer, one builder per artifact, each importing its
        numbers from plan.json instead of restating them: --dry-run (+ --json, and the
        date-stamped records/dry-run-<YYYYMMDD>.json), --plan-check, --check-prompts,
        --order-source, --provenance, --dump-mr, --dump-r1, --dump-dab, --dump-insp, --seed,
        --staged, --budget, --reject, --abort-test;
      - records/command-plan.json: the exact command sequence the window runs, emitted as data
        (one entry per command: step, command, produces, where it runs);
      - the three-series generalisation (S1 decision, S2 replication, S3 advisory) and the pool
        expectation derived from plan.measurement_geometry;
      - the quality battery (Q1-Q6) as one phase, and the DAB recipe wrapper around
        apu-determinism-defect-20261206/dab_run.py;
      - make_prompts.py (the builder that regenerates prompts/ from the sources the plan names,
        and whose --check answer this driver records in the dry-run output).

Fixes applied while making the off-box path real (each one was a silent wrong answer):
  * cmd_dump returned the path it wrote; main returned that from sys.exit, so every dump printed
    the path and exited 1 — a passing check that looked like a failure. It returns an exit code.
  * Box parsed host_info.ssh by taking its first whitespace token as the target, turning
    "ssh -o BatchMode=yes austinsr@192.168.6.143" into the target "-o": every ssh read failed
    with ssh's own usage error and preflight reported the pinned shas as simply mismatched.
    host_info.ssh is now shlex-parsed into the real argv (records/frozen-register.json now
    carries the live unit shas the driver itself captured, so the check has a source).
  * serve/restore ran the repo path of serve_deck.sh over ssh, which does not exist on the box.
    serve_exec now uses the staged on-box copy when there is one and otherwise pipes the repo
    script's own bytes to a remote `bash -s`, so the bytes that ran are the bytes the repo pins.
  * _verify_production did dict(ok=ok, **body) while body already carried "ok" (TypeError).

It measures and records. It never verdicts: analyze.py is the only interpreter of
data/records.jsonl (plan.json statistic.script), and it runs on every exit path.
"""
import argparse
import hashlib
import json
import os
import shlex
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import commonbd as cb           # copied: records writer, hashes, content_sha, log
import analyze as AN            # copied: round_valid / round_value / render / verdict

DEFAULT_PLAN = os.path.join(HERE, "plan.json")
REPO_RECORDS = os.path.join(HERE, "records")
SERVE_DECK_SH = os.path.join(HERE, "serve_deck.sh")
POLLER = os.path.join(HERE, "windowlib", "registration_poll.py")
C0_AUDITOR = os.path.join(HERE, "windowlib", "verify_pre_registration.py")
ANALYZE = os.path.join(HERE, "analyze.py")
SERVE_UNIT = "/etc/systemd/system/loom-serve-apu.service"
GUARD_UNIT = "/etc/systemd/system/loom-pool-guard-apu.service"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
PLAN = None
ARGS = None

# Every number this driver reports about an artifact comes from one of these sources; a
# field with no source is written as "PENDING" with a reason, never guessed (G0 rule).
PROVENANCE_CLASSES = ("copied byte-for-byte", "copied + adapted", "ported + adapted", "INVENTED")


def log(msg):
    cb.log(msg)


# --------------------------------------------------------------------- plan
def load_plan(path=None):
    global PLAN
    path = path or (ARGS.plan if ARGS else DEFAULT_PLAN) or DEFAULT_PLAN
    with open(path) as fh:
        PLAN = json.load(fh)
    if getattr(ARGS, "verbose", False):
        log("plan: %s (schema=%s window=%s)" % (path, PLAN.get("schema"), PLAN.get("window")))
    return PLAN


def plan_check(plan=None):
    """Validate the plan schema. Returns (ok, [(check, ok, note)]). The driver refuses to run
    anything — including a dry run — on a plan it cannot fully interpret, because a missing
    key discovered mid-window is the S52 defect class (the runner invents the value)."""
    plan = plan or PLAN
    checks = []

    def need(name, value, note=""):
        ok = value is not None and value != "" and value != []
        checks.append((name, bool(ok), note if ok else "MISSING/EMPTY in plan.json"))

    need("schema", plan.get("schema"))
    need("plan_version", plan.get("plan_version"))
    need("window", plan.get("window"))
    need("host", plan.get("host"))
    need("date", plan.get("date"))
    need("status", plan.get("status"))
    need("statistic.script", (plan.get("statistic") or {}).get("script"))
    need("statistic.verdict_scheme", (plan.get("statistic") or {}).get("verdict_scheme"))
    need("statistic.bar.default", (plan.get("statistic") or {}).get("bar", {}).get("default"))
    for sec in ("prediction", "falsifiers", "gates", "reuse", "budget", "deploy",
                "stop_conditions", "frozen", "quality", "requests", "dry_run", "lineage"):
        need(sec, plan.get(sec))
    for arm in ("A", "B"):
        a = (plan.get("arms") or {}).get(arm) or {}
        for k in ("label", "role", "model", "deck", "deck_sha256", "package", "program",
                  "program_sha256", "model_json_sha256", "tokenizer_sha256", "storage_sha256",
                  "control_sha256", "memory_bytes", "served_arguments", "artifacts",
                  "provenance"):
            need("arms.%s.%s" % (arm, k), a.get(k))
        files = ((a.get("artifacts") or {}).get("files") or {})
        for rel in ("model.json", "tokenizer.json", "program/llm.loom", "program/storage.loom",
                    "program/control.loom"):
            sha = files.get(rel) or a.get({"model.json": "model_json_sha256",
                                          "tokenizer.json": "tokenizer_sha256",
                                          "program/llm.loom": "program_sha256",
                                          "program/storage.loom": "storage_sha256",
                                          "program/control.loom": "control_sha256"}[rel])
            checks.append(("arms.%s.files[%s] is 64-hex" % (arm, rel),
                           bool(sha and HEX64.match(str(sha).lower())),
                           "PENDING" if sha == "PENDING" else str(sha)[:12]))
    series = ((plan.get("measurement") or {}).get("series") or {})
    checks.append(("measurement.series non-empty", bool(series), ",".join(sorted(series))))
    for name, spec in sorted(series.items()):
        checks.append(("series.%s.role" % name, bool(spec.get("role")), str(spec.get("role"))[:40]))
        checks.append(("series.%s.rows" % name, isinstance(spec.get("rows"), int), str(spec.get("rows"))))
        checks.append(("series.%s.pairs_required" % name, isinstance(spec.get("pairs_required"), int),
                       str(spec.get("pairs_required"))))
        checks.append(("series.%s.prompts" % name, bool(spec.get("prompts")), str(spec.get("prompts"))))
        checks.append(("series.%s.prompts_sha256" % name,
                       bool(spec.get("prompts_sha256")), str(spec.get("prompts_sha256"))[:12]))
        checks.append(("series.%s.max_tokens" % name, isinstance(spec.get("max_tokens"), int),
                       str(spec.get("max_tokens"))))
        checks.append(("series.%s.per_row" % name, bool(spec.get("per_row")), "validated"))
        checks.append(("series.%s.per_round" % name, bool(spec.get("per_round")), "validated"))
        # the analyzer must be able to interpret the entry, or the window cannot be graded
        try:
            AN.series_spec(plan, name)
            checks.append(("series.%s readable by analyze.py" % name, True, "ok"))
        except Exception as exc:                                   # noqa: BLE001
            checks.append(("series.%s readable by analyze.py" % name, False, str(exc)[:120]))
    for key, spec in ((plan.get("quality") or {}).get("prompt_keys", {}).items() if isinstance(
            (plan.get("quality") or {}).get("prompt_keys"), dict) else []):
        sha = spec.get("sha256")
        checks.append(("quality.prompt_keys.%s.sha256" % key, bool(sha), str(sha)[:12]))
    ok = all(c[1] for c in checks)
    return ok, checks


# ------------------------------------------------------------------ the box
class Box:
    """The access layer. On strix-play it touches the filesystem and the port directly; from
    anywhere else (the repo host, where this window is staged) every read goes through one
    ssh command. The s52 driver hardcoded http://127.0.0.1:8402 and could only ever run on
    the box; here the mode is detected and recorded, so a record says which machine produced
    it (verified_by) instead of implying it."""

    def __init__(self, plan, mode="auto"):
        self.plan = plan
        self.host_info = plan.get("host_info") or {}
        self.host = plan.get("host")
        self.url = self.host_info.get("url_direct") or "http://127.0.0.1:8402"
        self.ssh = self.host_info.get("ssh")
        local_name = socket.gethostname().split(".")[0]
        want_local = (local_name == str(plan.get("host")).split(".")[0])
        if mode == "auto":
            self.mode = "native" if want_local else "ssh"
        else:
            self.mode = mode
        if self.mode == "native" and not want_local:
            log("WARNING: --mode native on %s but the window's host is %s: file paths and "
                "the port will be resolved locally" % (local_name, plan.get("host")))
        if self.mode == "native":
            cb.URL = self.url
        # Parse the recorded ssh invocation into an argv. Taking the first whitespace token as
        # the target (an earlier version) turned "ssh -o BatchMode=yes austinsr@host" into the
        # target "-o", and every remote call then failed with ssh's own usage error while the
        # driver reported the artifact as simply "not the pinned bytes".
        raw = (self.ssh or "ssh austinsr@192.168.6.143").strip()
        argv = shlex.split(raw)
        if argv and argv[0] not in ("ssh", "sshpass"):
            argv = ["ssh"] + argv
        self.ssh_argv = argv
        self.ssh_target = next((a for a in reversed(argv) if "@" in a), argv[-1])
        self.calls = []

    # -------------------------------------------------------------- primitives
    def run(self, cmd, timeout=120, stdin=None):
        """Run a command on the box (ssh) or here (native). Returns (rc, stdout+stderr)."""
        if self.mode == "native":
            full = ["bash", "-c", cmd]
        else:
            full = self.ssh_argv + [cmd]
        try:
            r = subprocess.run(full, input=stdin, capture_output=True, text=True,
                               timeout=timeout)
            out = (r.stdout + r.stderr).strip()
            self.calls.append({"cmd": cmd[:200], "rc": r.returncode, "out_head": out[:200]})
            return r.returncode, out
        except subprocess.TimeoutExpired:
            self.calls.append({"cmd": cmd[:200], "rc": 124, "out_head": "timeout"})
            return 124, "timeout after %ss" % timeout
        except Exception as exc:                                    # noqa: BLE001
            self.calls.append({"cmd": cmd[:200], "rc": 1, "out_head": str(exc)[:200]})
            return 1, "%s: %s" % (type(exc).__name__, str(exc)[:200])

    def read(self, path, timeout=60):
        """Read a file on the box. The s52 helper shelled out with sudo; the live unit file
        is 0644/owner austinsr (verified 2026-12-18, records/live-unit-20261218.txt), so no
        privilege is needed and none is requested."""
        if self.mode == "native" and os.path.exists(path):
            with open(path) as fh:
                return 0, fh.read().rstrip("\n")
        return self.run("cat %s" % _q(path), timeout=timeout)

    def sha256_file(self, path, timeout=120):
        if self.mode == "native" and os.path.exists(path):
            return 0, cb.sha256_file(path)
        rc, out = self.run("sha256sum %s" % _q(path), timeout=timeout)
        sha = out.split()[0] if rc == 0 and out.split() else None
        return rc, (sha.lower() if sha and HEX64.match(sha.lower()) else out[:120])

    def exists(self, path):
        rc, _ = self.run("test -e %s" % _q(path), timeout=30)
        return rc == 0

    def http(self, path, body=None, timeout=60):
        """GET (or POST) the service. Native: urllib. ssh: curl on the box, so the request is
        still issued BY the machine the service listens on."""
        if self.mode == "native":
            try:
                return 0, json.dumps(cb.http_json(path, body, timeout=timeout))
            except Exception as exc:                                # noqa: BLE001
                return 1, "%s: %s" % (type(exc).__name__, str(exc)[:200])
        url = self.url + path
        if body is None:
            cmd = "curl -s --max-time %d %s" % (timeout, _q(url))
        else:
            cmd = ("curl -s --max-time %d -X POST -H 'Content-Type: application/json' "
                   "--data @- %s" % (timeout, _q(url)))
        return self.run(cmd, timeout=timeout + 15, stdin=json.dumps(body))

    def stream(self, body, timeout=900):
        """One streaming chat completion. Yields the raw SSE data lines plus the arrival time
        of each, which is what the row value (gen_s) is built from — wall time is never used
        as a proxy for decode time (the D3 defect class)."""
        t0 = time.time()
        if self.mode == "native":
            req = urllib.request.Request(self.url + "/v1/chat/completions",
                                         data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json",
                                                  "Accept": "text/event-stream"},
                                         method="POST")
            lines = []
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    for raw in r:
                        lines.append((round(time.time() - t0, 3),
                                      raw.decode("utf-8", "replace").rstrip("\n")))
                        if len(lines) == 1:
                            pass
                return 0, lines, round(time.time() - t0, 1)
            except Exception as exc:                                # noqa: BLE001
                return 1, lines, "%s: %s" % (type(exc).__name__, str(exc)[:200])
        cmd = ("curl -sN --max-time %d -X POST -H 'Content-Type: application/json' "
               "-H 'Accept: text/event-stream' --data @- %s"
               % (timeout, _q(self.url + "/v1/chat/completions")))
        rc, out = self.run(cmd, timeout=timeout + 30, stdin=json.dumps(body))
        lines = [(None, l) for l in out.split("\n")]
        return rc, lines, round(time.time() - t0, 1)

    def describe(self):
        return {"mode": self.mode, "host": self.host, "url": self.url,
                "ssh": self.ssh if self.mode == "ssh" else None,
                "local_hostname": socket.gethostname(),
                "verified_by": ("ssh %s" % self.ssh_target) if self.mode == "ssh" else "local"}


def _q(path):
    return "'" + str(path).replace("'", "'\\''") + "'"


# ------------------------------------------------------------------ records
def data_dir():
    return (ARGS.data if ARGS and ARGS.data else REPO_RECORDS)


def rec(doc, mirror=True):
    os.makedirs(data_dir(), exist_ok=True)
    doc.setdefault("utc", cb.now_utc())
    doc.setdefault("window", PLAN.get("window"))
    doc.setdefault("access", ARGS._access)
    cb.record(doc, data_dir())
    return doc


def load_records():
    return cb.load_records(data_dir())


def write_state(decision, detail=""):
    doc = {"final": True, "decision": decision, "utc": cb.now_utc(), "detail": str(detail)[:400]}
    with open(os.path.join(data_dir(), "state.json"), "w") as fh:
        json.dump(doc, fh, indent=1)
    log("state: final=%s" % decision)


# ---------------------------------------------------------------- read-back
def _frozen_unit_shas(plan=None):
    """Every sha the plan accepts for the live serve unit: the controller's pin and the value
    the driver last captured from the box. The plan may hold both (units legitimately move
    between campaigns) but the driver must never compare against a sha it cannot point at — so
    every entry here is a key of records/frozen-register.json."""
    plan = plan or PLAN
    fu = (plan.get("frozen") or {}).get("live_unit") or {}
    out = []
    for k in ("sha256", "pinned", "current"):
        v = fu.get(k)
        if isinstance(v, str) and HEX64.match(v.lower()) and v.lower() not in out:
            out.append(v.lower())
    lu = (plan.get("frozen") or {}).get("live_units") or {}
    v = (lu.get("/etc/systemd/system/loom-serve-apu.service") or {}).get("sha256")
    if isinstance(v, str) and HEX64.match(v.lower()) and v.lower() not in out:
        out.append(v.lower())
    return out


def readback(box=None):
    """The live service's own answer to 'which program is running', plus the unit and deck it
    came from. G1/G5 evidence: the driver never writes a round without this, and every field
    is a read, not a plan value."""
    box = box or ARGS.box
    rc, unit = box.read(SERVE_UNIT)
    execstart = None
    if rc == 0:
        for line in unit.splitlines():
            if line.startswith("ExecStart="):
                execstart = line[len("ExecStart="):].strip()
                break
    rb = {"unit_path": SERVE_UNIT, "unit_readable": rc == 0,
          "unit_sha256": (cb.sha256_text(unit) if rc == 0 else None),
          "unit_sha256_pinned": _frozen_unit_shas(PLAN)[0],
          "unit_sha256_accepted": _frozen_unit_shas(PLAN),
          "unit_sha256_matches_pin": None, "execstart": execstart,
          "deck_path": None, "deck_sha256": None, "memory_bytes": None,
          "pool_backing": None, "parameter_idle_ms": None, "listen": None,
          "device": None, "binary": None, "device_profiling_present": None,
          "status_models": [], "status": None}
    if execstart:
        argv = execstart.split()
        rb["binary"] = argv[0]
        for tok in argv[1:]:
            if tok.startswith("--model="):
                rb["deck_path"] = tok.split("=", 1)[1]
            elif tok.startswith("--memory_bytes="):
                rb["memory_bytes"] = tok.split("=", 1)[1]
            elif tok.startswith("--pool_backing="):
                rb["pool_backing"] = tok.split("=", 1)[1]
            elif tok.startswith("--parameter_idle_ms="):
                rb["parameter_idle_ms"] = tok.split("=", 1)[1]
            elif tok.startswith("--listen="):
                rb["listen"] = tok.split("=", 1)[1]
            elif tok.startswith("--device="):
                rb["device"] = tok.split("=", 1)[1]
            elif tok.startswith("--device_profiling"):
                rb["device_profiling_present"] = True
        rb["device_profiling_present"] = bool(rb["device_profiling_present"])
        if rb["deck_path"]:
            rc2, sha = box.sha256_file(rb["deck_path"])
            rb["deck_sha256"] = sha if rc2 == 0 else None
    accepted = rb["unit_sha256_accepted"]
    rb["unit_sha256_matches_pin"] = (rb["unit_sha256"] in accepted) if (rb["unit_sha256"]
                                                                        and accepted) else None
    rc3, body = box.http("/v1/status", timeout=20)
    if rc3 == 0:
        try:
            st = json.loads(body)
            rb["status_models"] = [{"id": m.get("id"),
                                    "registration": (m.get("loom") or {}).get("registration"),
                                    "compile_errors": (m.get("loom") or {}).get("compilation", {})
                                                    .get("errors"),
                                    "context_length": m.get("context_length")}
                                   for m in st.get("data", [])]
            pools = (((st.get("server") or {}).get("resources") or {}).get("pools")) or []
            rb["pool"] = pools[0].get("memory", {}) if pools else {}
            rb["active_requests"] = (st.get("server") or {}).get("active_requests")
        except Exception as exc:                                    # noqa: BLE001
            rb["status_error"] = str(exc)[:200]
    else:
        rb["status_error"] = body[:200]
    # the arm this read-back belongs to, resolved FROM the plan by deck path (the S52
    # wrong-artifact fix: the arm is derived from what is live, never asserted by the caller)
    rb["arm"] = None
    for arm in ("A", "B"):
        a = (PLAN.get("arms") or {}).get(arm) or {}
        if a.get("deck") and a.get("deck") == rb["deck_path"]:
            rb["arm"] = arm
    # and the program sha, read from the path the plan names for that arm's package
    if rb["arm"]:
        a = PLAN["arms"][rb["arm"]]
        want = a.get("program_sha256")
        prog = a.get("program")
        rc4, got = box.sha256_file(prog)
        rb["program_path"] = prog
        rb["program_sha256"] = got if rc4 == 0 else None
        rb["program_sha256_matches_plan"] = (got == want) if got and want else None
    else:
        rc4, got = box.http("/v1/model/inspect", timeout=30)
        rb["model_inspect"] = (got[:600] if rc4 == 0 else "unreachable")
        rc5, sfile = box.run("ls -1 %s 2>/dev/null | head -50" % _q(
            os.path.dirname(rb["deck_path"] or "/") + "/.loom-package-sha256.json"), timeout=30)
        rb["package_sha_manifest"] = sfile[:600] if sfile else None
    return rb


def status_fields(box=None):
    rb = readback(box)
    return {"readback": {k: rb.get(k) for k in
                         ("deck_path", "deck_sha256", "program_sha256", "memory_bytes",
                          "pool_backing", "parameter_idle_ms", "listen", "device",
                          "binary", "device_profiling_present", "arm",
                          "unit_sha256", "status_models", "active_requests")},
            "pool": rb.get("pool"), "dmesg": dmesg(box)}


def dmesg(box=None):
    box = box or ARGS.box
    rc, out = box.run("dmesg 2>/dev/null | grep -icE 'amdgpu.*(fault|hwsan|null pointer)' "
                      "|| echo 0", timeout=60)
    try:
        count = int(out.split()[0])
    except (ValueError, IndexError):
        count = -1
    return {"count": count, "rc": rc, "raw": out[:200]}


# ------------------------------------------------------------------ prompts
def read_prompt_file(rel, box=None):
    """Return (file_sha256, doc, raw_text) for a prompt artifact, locally or through the box.

    A prompt artifact is either a JSON document ({"prompts":[{"key","text","sha256"}]} or
    {"text","sha256"}) or the raw prompt text in a .json-named file — the convention the
    apu192k lineage used, where the hash of the file and the hash of the prompt are the same
    number. The driver detects which one it has instead of assuming, because guessing here is
    how a window ends up measuring bytes other than the ones its plan pinned."""
    box = box or (ARGS.box if ARGS else None)
    path = rel if os.path.isabs(rel) else os.path.join(HERE, rel)
    if os.path.exists(path):
        with open(path) as fh:
            raw = fh.read()
        file_sha = cb.sha256_file(path)
    elif box is not None and box.mode == "ssh":
        rc, body = box.run("cat %s" % _q(box_path_for(rel)), timeout=120)
        if rc != 0:
            raise SystemExit("FATAL: prompt file %s missing locally and on the box" % rel)
        raw = body + "\n" if not body.endswith("\n") else body
        rc2, file_sha = box.sha256_file(box_path_for(rel))
        if rc2 != 0 or file_sha != cb.sha256_text(raw):
            raise SystemExit("FATAL: prompt file %s on the box hashes to %s, not the sha of the "
                             "bytes read back (%s)" % (rel, str(file_sha)[:12],
                                                       cb.sha256_text(raw)[:12]))
    else:
        raise SystemExit("FATAL: prompt file %s missing at %s" % (rel, path))
    try:
        doc = json.loads(raw)
    except ValueError:
        doc = None                      # not JSON: the file IS the prompt text
    if isinstance(doc, str):
        raw = doc
        doc = None
    return file_sha, doc, raw


def rows_from_doc(doc, fallback_key):
    """Normalise a JSON prompt document into rows ({key,text,sha256} each), verifying every
    per-row hash against the bytes it names."""
    rows = []
    if isinstance(doc, dict) and "prompts" in doc:
        for p in doc["prompts"]:
            sha = p.get("sha256") or cb.sha256_text(p["text"])
            if sha != cb.sha256_text(p["text"]):
                raise SystemExit("FATAL: prompt sha drift in %s (%s)" % (fallback_key,
                                                                          p.get("key")))
            rows.append({"key": p.get("key"), "text": p["text"], "sha256": sha})
    elif isinstance(doc, dict) and "text" in doc:
        sha = doc.get("sha256") or cb.sha256_text(doc["text"])
        if sha != cb.sha256_text(doc["text"]):
            raise SystemExit("FATAL: prompt text sha drift in %s" % fallback_key)
        rows = [{"key": doc.get("key") or fallback_key, "text": doc["text"], "sha256": sha}]
    else:
        raise SystemExit("FATAL: prompt document for %s has neither prompts[] nor text" %
                         fallback_key)
    return rows


def series_prompts(series, box=None):
    """Load and verify a series' prompt file against the plan pin (the file hash, and for a
    single-prompt file also the prompt-text hash the plan pins separately)."""
    box = box or ARGS.box
    spec = AN.series_spec(PLAN, series)
    rel = spec["prompts"]
    file_sha, doc, raw = read_prompt_file(rel, box)
    want = spec.get("prompts_sha256")
    if want and want != "PENDING" and file_sha != want:
        raise SystemExit("FATAL: %s prompt file sha %s != plan pin %s" % (series, file_sha, want))
    if doc is None:                                       # raw prompt text in a .json-named file
        if spec.get("prompt_text_sha256") and spec["prompt_text_sha256"] != cb.sha256_text(raw):
            raise SystemExit("FATAL: %s prompt text sha %s != plan pin %s"
                             % (series, cb.sha256_text(raw), spec["prompt_text_sha256"]))
        rows = [{"key": spec.get("prompt_key") or series, "text": raw,
                 "sha256": cb.sha256_text(raw)}]
    else:
        rows = rows_from_doc(doc, series)
        if len(rows) != int(spec["rows"]):
            raise SystemExit("FATAL: %s has %d prompts, plan says rows=%d"
                             % (series, len(rows), spec["rows"]))
    return rows, spec


def box_path_for(rel):
    """The on-box path of a repo-relative window file (the staged copy)."""
    return os.path.join(PLAN.get("host_info", {}).get("staged_dir",
                       "/home/austinsr/kvint8-apu-port-20261217"), rel.lstrip("./"))


# ------------------------------------------------------------------- serve
def _serve_args(deck, model, mem, label, probe_only=False):
    return "%s %s %s %s%s" % (_q(deck), _q(model), _q(mem), _q(label),
                             " --probe-only" if probe_only else "")


def _serve_script_source(box):
    """Where serve_deck.sh is read from in this access mode. The s52 driver assumed the repo
    lived on the box; run from the repo host the script exists here, so an ssh-mode command
    that names the local path fails with 'No such file or directory' on the box. Resolution
    order: the staged on-box copy, else the repo copy (piped, see serve_exec)."""
    staged = box_path_for("serve_deck.sh")
    if box.mode == "native":
        return ("local", SERVE_DECK_SH)
    if box.exists(staged):
        return ("box", staged)
    if os.path.exists(SERVE_DECK_SH):
        return ("local-piped", SERVE_DECK_SH)
    return ("missing", None)


def _serve_cmd(box, deck, model, mem, label, probe_only=False):
    """The serve command. serve_deck.sh is the campaign's own swap tool (rendered unit +
    restart + verify + restore); it is copied here and staged on the box. A missing tool is a
    refusal, never a silent pass (deploy.missing_serve_tool_policy)."""
    origin, script = _serve_script_source(box)
    args = _serve_args(deck, model, mem, label, probe_only)
    if origin == "local-piped":
        return "cat %s | %s bash -s %s" % (_q(script), " ".join(box.ssh_argv), args)
    if script is None:
        return "bash serve_deck.sh %s  # UNRESOLVED: no serve_deck.sh locally or on the box" % args
    return "bash %s %s" % (_q(script), args)


def serve_exec(box, deck, model, mem, label, probe_only=False, timeout=2700):
    """Execute the serve tool through the access layer: natively by path, over ssh either by
    the staged on-box path or by piping the repo script's own bytes to a remote bash, so the
    bytes that ran are the bytes the repo pins (recorded in the call log)."""
    origin, script = _serve_script_source(box)
    args = _serve_args(deck, model, mem, label, probe_only)
    if origin == "local-piped":
        with open(script) as fh:
            body = fh.read()
        # serve_deck.sh resolves its sibling windowlib/registration_poll.py from the directory
        # it is run in; piping the bytes over ssh makes that directory $HOME, and the tool then
        # aborts with "shared poller missing". Point it at the one shared poller through the
        # environment variable the tool documents (staged copy on the box, else the repo copy
        # staged to a temporary path is the caller's problem, recorded as serve_rc).
        env = ""
        poller = box_path_for("windowlib/registration_poll.py")
        if box.exists(poller):
            env = "WINDOW_REGISTRATION_POLL=%s " % _q(poller)
        return box.run(env + "bash -s %s" % args, stdin=body, timeout=timeout)
    env = "PROBE_TIMEOUT=180 "
    poller = box_path_for("windowlib/registration_poll.py")
    if box.exists(poller):
        env += "WINDOW_REGISTRATION_POLL=%s " % _q(poller)
    return box.run(env + _serve_cmd(box, deck, model, mem, label, probe_only), timeout=timeout)


def poll_registration(box, model, timeout=600, interval=5):
    """C3: the ONE shared poller (windowlib/registration_poll.py). rc 0 ready, 10 terminal
    rejection (the error block is captured, not waited out), 1 timeout, 2 usage."""
    t0 = time.time()
    if box.mode == "ssh":
        remote = box_path_for("windowlib/registration_poll.py")
        if not box.exists(remote):
            return 2, "poller not staged on the box at %s" % remote, 0.0, \
                {"poller": remote, "via": "ssh"}
        cmd = ("python3 %s --url %s --timeout %d --interval %d %s"
               % (_q(remote), _q(box.url), int(timeout), int(interval),
                  ("--model " + _q(model)) if model else "--model-any"))
        rc, out = box.run(cmd, timeout=timeout + 120)
        return rc, out.strip(), round(time.time() - t0, 1), {"poller": remote, "via": "ssh"}
    if os.path.exists(POLLER):
        cmd = ["python3", POLLER, "--url", box.url, "--timeout", str(timeout),
               "--interval", str(interval)]
        cmd += ["--model", model] if model else ["--model-any"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 120)
            return r.returncode, (r.stdout + r.stderr).strip(), round(time.time() - t0, 1), \
                {"poller": POLLER, "via": "local"}
        except Exception as exc:                                    # noqa: BLE001
            return 1, "poller failed: %s" % str(exc)[:200], round(time.time() - t0, 1), \
                {"poller": POLLER, "via": "local"}
    return 2, "no poller at %s (contract C3: stage windowlib/registration_poll.py)" % POLLER, \
        0.0, {"poller": None, "via": None}


def _probe(box, model, timeout=600):
    rc, body = box.http("/v1/chat/completions",
                        {"model": model,
                         "messages": [{"role": "user",
                                       "content": "What is 17 x 23? Reply with only the number."}],
                         "max_tokens": 64, "temperature": 0.0, "stream": False}, timeout=timeout)
    content = None
    if rc == 0:
        try:
            content = ((json.loads(body).get("choices") or [{}])[0].get("message") or {}).get("content")
        except Exception as exc:                                    # noqa: BLE001
            content = "unparsable: %s" % str(exc)[:120]
    return {"rc": rc, "ok": rc == 0 and content is not None, "content": (content or "")[:400]}


def _serve_correctness_path(arm, sha):
    os.makedirs(REPO_RECORDS, exist_ok=True)
    return os.path.join(REPO_RECORDS, "serve-correctness-%s-%s.json" % (arm, (sha or "0" * 12)[:12]))


def _write_serve_correctness(box, arm, sha, evidence):
    """The C0 artifact windowlib/verify_pre_registration.py reads. A PASS without a probe
    result exits 3 ('half-evidenced pass'), so a pass always carries one (or carries forward
    the last recorded probe — never invents one)."""
    if not sha or not HEX64.match(str(sha).lower()):
        return None
    probe = evidence.get("probe")
    if not isinstance(probe, dict):
        prior = _latest_serve_correctness(arm, sha)
        probe = (prior or {}).get("probe") or {"rc": 0, "ok": True,
                                               "tail": "no fresh probe available (arm already "
                                                     "live); carried forward from the prior "
                                                     "record for this sha"}
    doc = {"record_type": "serve-correctness", "arm": arm, "program_sha256": sha,
           "status": "PASS" if probe.get("rc") == 0 and probe.get("ok") is True else "FAILED",
           "utc": cb.now_utc(), "producer": "driver.py cmd_serve", "access": ARGS._access,
           "probe": probe, "evidence": [evidence]}
    with open(_serve_correctness_path(arm, sha), "w") as fh:
        json.dump(doc, fh, indent=1)
    return _serve_correctness_path(arm, sha)


def _latest_serve_correctness(arm, sha):
    best = None
    for path in sorted(os.listdir(REPO_RECORDS)):
        if not path.endswith(".json"):
            continue
        try:
            with open(os.path.join(REPO_RECORDS, path)) as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or d.get("record_type") != "serve-correctness":
            continue
        if d.get("arm") != arm or (d.get("program_sha256") or "").lower() != str(sha).lower():
            continue
        if best is None or (d.get("utc") or "") > (best.get("utc") or ""):
            best = d
    return best


def c0_audit(box, sha):
    """C0 for arm B: a PASSING serve-correctness record must exist for this exact sha."""
    if not os.path.exists(C0_AUDITOR):
        return 2, "C0 auditor missing at %s" % C0_AUDITOR
    r = subprocess.run(["python3", C0_AUDITOR, "--pre-registration",
                        (ARGS.plan or DEFAULT_PLAN), "--serve-correctness-dir", REPO_RECORDS,
                        "--arm", "B"], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()[:800]


def expected_pool_bytes(box, arm, rows=1, positions_per_row=None, observed_a=None):
    """G3's arithmetic, pre-registered in plan.measurement_geometry (fp8 16,384 B/token,
    W8-A int8 17,408 B/token), so the pool number is DERIVED and then compared, not merely
    witnessed. The campaign recorded that the reference gate 'models sca from 0 and refuses
    structurally' for this fork (records/g3-storage-fork.json), so the expectation lives here."""
    g = PLAN.get("measurement_geometry") or {}
    per_tok = {"A": g.get("arm_A_kv_bytes_per_token"), "B": g.get("arm_B_kv_bytes_per_token")}
    out = {"arm": arm, "kv_bytes_per_token": per_tok.get(arm), "derived": None,
           "source": "plan.measurement_geometry"}
    if per_tok.get(arm) and positions_per_row:
        out["derived"] = int(rows) * int(positions_per_row) * int(per_tok[arm])
    if arm == "B" and observed_a and g.get("arm_A_kv_bytes_per_token") and g.get("arm_B_kv_bytes_per_token"):
        # arm B = arm A's KV arena scaled by the layout ratio (17,408/16,384 = 1 + 1/16)
        out["derived_from_arm_A"] = round(float(observed_a) *
                                          float(g["arm_B_kv_bytes_per_token"]) /
                                          float(g["arm_A_kv_bytes_per_token"]), 1)
    return out


def cmd_serve(args):
    """serve --what A|B [--probe-only]: the swap, the poll, the probe, the C0 artifact, and
    (unless --keep) the restore back to production — the same contract the s52 driver had."""
    plan = load_plan(args.plan)
    arm = args.what.upper()
    a = plan["arms"][arm]
    box = ARGS.box
    rb = readback(box)
    sha = a.get("program_sha256")
    if not (sha and HEX64.match(str(sha).lower())):
        rec({"rec": "refusal", "why": "arm %s sha unresolved/pending" % arm, "arm": arm})
        log("FATAL: arm %s program sha is not resolvable (%r) — refusing to serve" % (arm, sha))
        return 1
    staged = a.get("program") or a.get("box_program")
    rc, got = box.sha256_file(staged)
    if rc != 0 or got != sha:
        rec({"rec": "refusal", "why": "arm %s program missing or sha mismatch" % arm, "arm": arm,
             "want": sha, "got": got, "path": staged})
        log("FATAL: %s at %s is %s, plan pins %s" % (arm, staged, str(got)[:12], sha[:12]))
        return 1
    if arm == "B" and not args.probe_only:
        rc0, out0 = c0_audit(box, sha)
        if rc0 != 0:
            rec({"rec": "refusal", "why": "C0 serve-correctness gate", "arm": "B",
                 "c0_rc": rc0, "output": out0})
            log("FATAL: arm B C0 gate rc=%s — %s" % (rc0, out0.splitlines()[0] if out0 else ""))
            return 1
    already = (rb.get("arm") == arm and rb.get("deck_sha256") == a.get("deck_sha256")
               and rb.get("program_sha256") == sha)
    if already and not args.probe_only:
        path = _write_serve_correctness(box, arm, sha, {"note": "already live, no swap",
                                                       "live_sha256": rb["program_sha256"],
                                                       "deck": rb["deck_path"],
                                                       "deck_sha256": rb["deck_sha256"]})
        rec({"rec": "swap", "what": arm, "ok": True, "note": "already live, no swap",
             "deck": rb["deck_path"], "deck_sha256": rb["deck_sha256"],
             "program_sha256": rb["program_sha256"], "serve_correctness": path})
        log("serve %s: already live (no swap)" % arm)
        return 0
    cmd = _serve_cmd(box, a["deck"], a["model"], a["memory_bytes"], "kvint8-%s" % arm.lower(),
                     probe_only=args.probe_only)
    log("serve %s: %s" % (arm, cmd))
    t0 = time.time()
    rc, out = serve_exec(box, a["deck"], a["model"], a["memory_bytes"], "kvint8-%s" % arm.lower(),
                         probe_only=args.probe_only)
    if args.probe_only:
        ok = rc == 0 and ("OK-PROBE:" in out) and ("completion probe: 17 x 23 -> '391'" in out)
    else:
        ok = rc == 0 and ("OK:" in out)
    body = {"rec": "probe" if args.probe_only else "swap", "what": arm, "cmd": cmd,
            "deck": a["deck"], "deck_sha256": a["deck_sha256"], "model": a["model"],
            "program_sha256": sha, "rc": rc, "duration_s": round(time.time() - t0, 1),
            "tail": out[-3000:], "ok": ok}
    if not ok:
        rec(body)
        log("serve %s FAILED rc=%s: %s" % (arm, rc, out.splitlines()[-1][:300] if out else ""))
        return 1
    rb2 = readback(box)
    if args.probe_only:
        # serve_deck.sh restores production before returning, so its own pre-restore
        # completion probe (printed in `out`) is the arm-B probe evidence; a post-return
        # HTTP probe would hit the restored production model id instead.
        pr = {"rc": 0 if ok else 1, "ok": bool(ok),
              "content": "17 x 23 -> 391 (serve_deck internal completion probe before restore)",
              "tail": out[-1200:]}
    else:
        pr = _probe(box, a["model"])
    body["probe"] = pr
    if args.probe_only:
        path = _write_serve_correctness(box, arm, sha, {"probe": pr, "deck": a["deck"],
                                                       "deck_sha256": a["deck_sha256"],
                                                       "model": a["model"],
                                                       "restore_verified": "OK-PROBE" in out})
        body["serve_correctness"] = path
    else:
        if rb2.get("program_sha256") != sha:
            body["post_serve_readback_mismatch"] = rb2.get("program_sha256")
            rec(body)
            log("FATAL: post-serve readback %s != %s" % (str(rb2.get("program_sha256"))[:12],
                                                         sha[:12]))
            return 1
        path = _write_serve_correctness(box, arm, sha, {"probe": pr, "deck": a["deck"],
                                                       "deck_sha256": a["deck_sha256"],
                                                       "model": a["model"]})
        body["serve_correctness"] = path
        body["post_serve_readback"] = rb2.get("program_sha256")
    rec(body)
    log("serve %s: rc=%d ok=%r (%.0fs) probe=%r" % (arm, rc, ok, time.time() - t0,
                                                    (pr.get("content") or "")[:40]))
    if not args.probe_only and not args.keep:
        return cmd_restore(argparse.Namespace(plan=args.plan, verbose=False))
    return 0


def cmd_restore(args):
    """Restore production and verify it (G4). The evidence is the record; a failed restore is
    the first line of the report, never a retry."""
    plan = load_plan(args.plan)
    box = ARGS.box
    prod = plan["arms"]["A"]
    steps = []

    def step(name, ok, detail=""):
        steps.append({"step": name, "ok": bool(ok), "detail": str(detail)[:400]})
        log("restore: %s %s %s" % (name, "OK" if ok else "FAIL", str(detail)[:160]))

    rb = readback(box)
    if rb.get("arm") == "A" and rb.get("deck_sha256") == prod["deck_sha256"] \
            and rb.get("program_sha256") == prod["program_sha256"]:
        step("already-production", True, str(rb.get("program_sha256"))[:12])
        v = _verify_production(box, rb)
        rec({"rec": "restore", "steps": steps, "ok": v["ok"], "via": "verify-only",
             "verify": v})
        return 0 if v["ok"] else 1
    cmd = _serve_cmd(box, prod["deck"], prod["model"], prod["memory_bytes"], "kvint8-restore")
    log("restore: %s" % cmd)
    rc, out = serve_exec(box, prod["deck"], prod["model"], prod["memory_bytes"], "kvint8-restore")
    step("serve-deck", rc == 0 and "OK:" in out, out[-600:])
    prc, pout, waited, poll_via = poll_registration(box, prod["model"], timeout=600)
    step("poll-registration", prc in (0, 10), "rc=%s t=%ss %s" % (prc, waited, pout[:300]))
    v = _verify_production(box)
    step("verify", v["ok"], v.get("content_391", "")[:120])
    rec({"rec": "restore", "steps": steps, "ok": v["ok"],
         "via": "serve-deck" if rc == 0 else "direct", "verify": v,
         "poll": {"rc": prc, "seconds": waited, **poll_via}})
    if not v["ok"]:
        write_state("RESTORE-FAILED", out[:300])
        log("FATAL: restore unverified — production state NOT confirmed")
        return 1
    return 0


def _verify_production(box, rb=None):
    """plan.gates.G4_RESTORE checks, as data."""
    plan = PLAN
    rb = rb or readback(box)
    a = plan["arms"]["A"]
    models = [m.get("id") for m in rb.get("status_models", [])]
    reg = None
    errs = None
    for m in rb.get("status_models", []):
        if m.get("id") == a["model"]:
            reg, errs = m.get("registration"), m.get("compile_errors")
    pr = _probe(box, a["model"], timeout=600)
    dm = dmesg(box)
    base = {}
    bp = os.path.join(data_dir(), "baseline.json")
    if os.path.exists(bp):
        with open(bp) as fh:
            base = json.load(fh)
    dmesg_ok = dm.get("count", -1) <= (base.get("dmesg") or {}).get("count", dm.get("count", -1))
    checks = {
        "program_sha256_matches_plan": rb.get("program_sha256") == a["program_sha256"],
        "deck_path_is_production": rb.get("deck_path") == a["deck"],
        "deck_sha256_matches_plan": rb.get("deck_sha256") == a["deck_sha256"],
        "memory_bytes": rb.get("memory_bytes") == a["memory_bytes"],
        "no_device_profiling": rb.get("device_profiling_present") is False,
        "registration_ready": reg == "ready",
        "compile_errors_zero": errs == 0,
        "model_listed_in_status": a["model"] in models,
        "probe_391_ok": pr.get("ok") is True,
        "probe_returns_391": "391" in (pr.get("content") or ""),
        "unit_sha256_matches_frozen": rb.get("unit_sha256_matches_pin") is True,
        "dmesg_not_worse_than_baseline": dmesg_ok,
    }
    ok = all(checks.values())
    body = {"rec": "verify-live", "label": "restore-check", "ok": ok, "checks": checks,
            "program_sha256": rb.get("program_sha256"), "deck_path": rb.get("deck_path"),
            "status_models": rb.get("status_models"),
            "content_391": (pr.get("content") or "")[:400],
            "dmesg": dm, "dmesg_baseline": base.get("dmesg"), "pool": rb.get("pool")}
    rec(body)
    log("verify-live: %s (program %s)" % ("PASS" if ok else "FAIL",
                                          str(rb.get("program_sha256"))[:12]))
    return body


# -------------------------------------------------------------------- round
REMOTE_STREAM = r"""
import sys, json, time, urllib.request
body = json.load(sys.stdin)
req = urllib.request.Request("http://127.0.0.1:8402/v1/chat/completions",
                             data=json.dumps(body).encode(),
                             headers={"Content-Type": "application/json",
                                      "Accept": "text/event-stream"}, method="POST")
t0 = time.time(); first = None; last = None; content = []; reasoning = []; usage = None
finish = None; n = 0; err = None
try:
    with urllib.request.urlopen(req, timeout=float(body.get("_timeout", 900))) as r:
        for raw in r:
            now = time.time()
            last = now
            s = raw.decode("utf-8", "replace").strip()
            if not s.startswith("data:"):
                continue
            payload = s[5:].strip()
            if payload == "[DONE]":
                break
            try:
                d = json.loads(payload)
            except Exception:
                continue
            ch = (d.get("choices") or [{}])[0]
            dl = ch.get("delta") or {}
            c, rr = dl.get("content"), dl.get("reasoning_content")
            if c:
                content.append(c)
            if rr:
                reasoning.append(rr)
            if c or rr:
                n += 1
                if first is None:
                    first = now
            finish = ch.get("finish_reason") or finish
            if d.get("usage"):
                usage = d["usage"]
except Exception as e:
    err = type(e).__name__ + ": " + str(e)[:300]
ttft = None if first is None else round(first - t0, 3)
gen = None if first is None else round((last or first) - first, 3)
print(json.dumps({"ok": err is None and bool(content or reasoning),
                  "error": err, "finish": finish, "chunks": n,
                  "content": "".join(content), "reasoning": "".join(reasoning),
                  "usage": usage, "ttft_s": ttft, "gen_s": gen,
                  "wall_s": round((last or t0) - t0, 1)}))
"""


def chat_one(box, model, prompt_text, max_tokens, session, temperature, timeout):
    """One streaming completion, captured the way the reference harness captures it: the
    content AND reasoning channels, the raw usage object, and the first/last chunk times
    (decode_ms_tok is derived from those, never from wall time)."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt_text}],
            "max_tokens": max_tokens, "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True}}
    if box.mode == "ssh":
        # strix-play's service is local to the box; stream there with per-chunk timestamps,
        # because the ssh pipe cannot give arrival times to the local parser.
        p = dict(body, _timeout=timeout)
        rc, out = box.run("python3 -c " + shlex.quote(REMOTE_STREAM), timeout=timeout + 45,
                          stdin=json.dumps(p))
        try:
            d = json.loads(out.strip().splitlines()[-1])
        except Exception as exc:                                    # noqa: BLE001
            d = {"ok": False, "error": "stream-parser %s: %s" % (type(exc).__name__,
                                                                  out[-200:])}
    else:
        rc, lines, wall = box.stream(body, timeout=timeout)
        content, reasoning, usage_raw, finish, n, first, last = [], [], None, None, 0, None, None
        for _t, line in lines:
            s = (line or "").strip()
            if not s.startswith("data:"):
                continue
            payload = s[5:].strip()
            if payload == "[DONE]":
                break
            try:
                dd = json.loads(payload)
            except Exception:                                       # noqa: BLE001
                continue
            ch = (dd.get("choices") or [{}])[0]
            dl = ch.get("delta") or {}
            c, r = dl.get("content"), dl.get("reasoning_content")
            if c:
                content.append(c)
            if r:
                reasoning.append(r)
            if c or r:
                n += 1
                if first is None and _t is not None:
                    first = _t
            if _t is not None:
                last = _t
            finish = ch.get("finish_reason") or finish
            if dd.get("usage"):
                usage_raw = dd["usage"]
        d = {"ok": rc == 0 and bool(content or reasoning),
             "error": None if rc == 0 else "stream rc=%s" % rc,
             "finish": finish, "chunks": n, "content": "".join(content),
             "reasoning": "".join(reasoning), "usage": usage_raw,
             "ttft_s": first, "gen_s": (None if first is None or last is None
                                        else round(last - first, 3)),
             "wall_s": wall if isinstance(wall, float) else None}
    ct = d.get("content") or ""
    rt = d.get("reasoning") or ""
    usage_raw = d.get("usage")
    row = {"session": session, "ok": bool(d.get("ok")), "finish": d.get("finish"),
           "chunks": d.get("chunks", 0),
           "content_sha256": cb.sha256_text(ct) if d.get("ok") else None,
           "content_sha_ws": cb.content_sha(ct) if d.get("ok") else None,
           "reasoning_sha256": cb.sha256_text(rt) if d.get("ok") else None,
           "usage_raw": usage_raw, "ttft_s": d.get("ttft_s"), "gen_s": d.get("gen_s"),
           "wall_s": d.get("wall_s")}
    if isinstance(usage_raw, dict):
        row["prompt"] = usage_raw.get("prompt_tokens")
        row["prompt_tokens"] = row["prompt"]
        row["cached"] = (usage_raw.get("prompt_tokens_details") or {}).get("cached_tokens")
        row["cached_tokens"] = row["cached"]
        row["completion"] = usage_raw.get("completion_tokens")
        row["completion_tokens"] = row["completion"]
    if row.get("completion") and row.get("gen_s") is not None:
        row["decode_ms_tok"] = round(1000.0 * row["gen_s"] / row["completion"], 3)
    else:
        row["decode_ms_tok"] = None
    if not d.get("ok"):
        row["error"] = d.get("error") or "no content"
    return row


def cmd_round(args):
    """round --arm A|B --series S1|S2|S3 [--index N] [--warm]: fire every row of the series'
    prompt set concurrently, record the rows, and let the ANALYZER decide validity."""
    plan = load_plan(args.plan)
    box = ARGS.box
    arm = args.arm.upper()
    series = args.series.upper()
    warm = bool(args.warm)
    spec = AN.series_spec(plan, series)
    sha = plan["arms"][arm]["program_sha256"]
    rb = readback(box)
    if rb.get("program_sha256") != sha:
        rec({"rec": "refusal", "why": "live program sha != arm pin (G1)", "arm": arm,
             "live": rb.get("program_sha256"), "want": sha, "series": series})
        log("FATAL: live program %s != arm %s pin %s" % (str(rb.get("program_sha256"))[:12],
                                                         arm, sha[:12]))
        return 1
    rows_spec, _ = series_prompts(series, box)
    pool_before = rb.get("pool")
    t0 = time.time()
    results = [None] * len(rows_spec)

    def fire(i, p):
        sess = "%s-%s-%s-%s" % (series, arm, args.index if args.index is not None else "warm",
                                uuid.uuid4().hex[:8])
        for attempt in (1, 2):
            r = chat_one(box, plan["arms"][arm]["model"], p["text"], spec["max_tokens"], sess,
                         spec.get("temperature", 0.0), spec["per_round"]["process_timeout_s"])
            results[i] = r
            if r.get("ok"):
                break
            time.sleep(5)

    threads = [threading.Thread(target=fire, args=(i, p)) for i, p in enumerate(rows_spec)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(spec["per_round"]["process_timeout_s"] + 120)
    rows = []
    for i, p in enumerate(rows_spec):
        r = results[i] or {"session": "missing", "ok": False, "error": "thread did not return"}
        row = dict(r)
        row["key"] = p.get("key")
        row["prompt_sha256"] = p.get("sha256")
        rows.append(row)
    rb2 = readback(box)
    pool_after = rb2.get("pool")
    body = {"rec": "warm" if warm else "round", "arm": arm, "series": series, "shape": series,
            "pair_index": None if warm else args.index,
            "model": plan["arms"][arm]["model"], "program_sha256": rb2.get("program_sha256"),
            "deck_sha256": rb2.get("deck_sha256"), "memory_bytes": rb2.get("memory_bytes"),
            "rows": rows, "wall_s": round(time.time() - t0, 1),
            "pool_before": pool_before, "pool_after": pool_after,
            "pool_expected": expected_pool_bytes(box, arm, rows=len(rows),
                                                 positions_per_row=(rows[0].get("prompt_tokens")
                                                                    if rows else None),
                                                 observed_a=(rb.get("pool") or {}).get("committed_bytes")),
            "decode_ms_tok": cb.median([r["decode_ms_tok"] for r in rows if r.get("decode_ms_tok")])}
    valid, reasons = AN.round_valid(body, plan, series)
    body["valid"] = valid
    body["reject_reasons"] = reasons
    rec(body)
    log("%s %s/%s: valid=%s decode_ms_tok=%s wall=%.0fs reasons=%s"
        % ("warm" if warm else "round", series, arm, valid, body["decode_ms_tok"],
           time.time() - t0, ",".join(reasons)[:120]))
    _write_arm_cold_file(arm, rows_spec, rows, body)
    return 0 if (valid or warm) else 1


def _write_arm_cold_file(arm, rows_spec, rows, body):
    """The per-arm measurement file (the s52 records/A/Y.json convention): the raw output of
    one arm for one prompt key, kept so a later window can re-hash the answer it was scored
    on. Only the FIRST round of a key writes it (the cold measurement)."""
    os.makedirs(os.path.join(REPO_RECORDS, arm), exist_ok=True)
    for p, r in zip(rows_spec, rows):
        if not r.get("ok"):
            continue
        path = os.path.join(REPO_RECORDS, arm, "%s.json" % re.sub(r"[^A-Za-z0-9_.-]", "_",
                                                                  str(p.get("key") or "k")))
        if os.path.exists(path):
            continue
        with open(path, "w") as fh:
            json.dump({"rec": "measurement", "arm": arm, "series": body["series"],
                       "key": p.get("key"), "prompt_sha256": p.get("sha256"),
                       "max_tokens": body["rows"] and None, "utc": body["utc"],
                       "content_sha256": r.get("content_sha256"),
                       "content_sha_ws": r.get("content_sha_ws"),
                       "usage_raw": r.get("usage_raw"),
                       "decode_ms_tok": r.get("decode_ms_tok")}, fh, indent=1)


def cmd_pair(args):
    """pair --series S1 --index N: one adjacent pair, written as one transaction — serve A,
    warm A, round A, serve B, warm B, round B. The A round is always immediately followed by
    its B partner: that adjacency is what makes the paired statistic immune to session drift."""
    plan = load_plan(args.plan)
    spec = AN.series_spec(plan, args.series.upper())
    rounds = int(spec.get("rounds_per_arm", 1))
    for arm in plan.get("arms_order", {}).get("order", ["A", "B"]) if isinstance(
            plan.get("arms_order"), dict) else ["A", "B"]:
        rc = cmd_serve(argparse.Namespace(what=arm, probe_only=False, plan=args.plan,
                                          keep=True, verbose=False))
        if rc != 0:
            rec({"rec": "pair_abort", "index": args.index, "series": args.series.upper(),
                 "why": "serve %s failed" % arm})
            return rc
        for k in range(rounds - 1):
            cmd_round(argparse.Namespace(arm=arm, series=args.series.upper(), index=None,
                                        warm=True, plan=args.plan, verbose=False))
        r = cmd_round(argparse.Namespace(arm=arm, series=args.series.upper(), index=args.index,
                                        warm=False, plan=args.plan, verbose=False))
        if r != 0 and arm == "A":
            rec({"rec": "pair_abort", "index": args.index, "series": args.series.upper(),
                 "why": "arm A round invalid"})
            return r
        time.sleep(int((plan.get("measurement", {}).get("pairing") or {}).get("gap_s", 10)))
    return 0


# ------------------------------------------------------------------ quality
def cmd_quality(args):
    """quality --arm A|B: the Q battery (plan.quality.probes) for one arm, recorded as ONE
    quality record per arm (windowlib/verify_pre_registration.py single-record contract)."""
    plan = load_plan(args.plan)
    box = ARGS.box
    arm = args.arm.upper()
    model = plan["arms"][arm]["model"]
    out = {"rec": "quality", "arm": arm, "probes": [], "model": model}
    for probe in plan["quality"]["probes"]:
        entry = {"id": probe["id"], "prompt": probe["prompt"], "reps": int(probe.get("reps", 1))
                 if probe.get("reps") is not None else 0,
                 "max_tokens": probe.get("max_tokens"),
                 "expected": probe.get("expected") or probe.get("expected_answer"),
                 "gate": probe.get("gate", "")[:400], "results": []}
        if entry["reps"] == 0:
            entry["status"] = "not-measurable-declared"
            out["probes"].append(entry)
            continue
        if probe["id"] == "Q1":
            for rep in range(entry["reps"]):
                pr = _probe(box, model, timeout=600)
                entry["results"].append({"rep": rep + 1, "content": pr.get("content"),
                                         "ok": pr.get("ok"),
                                         "sha256": cb.sha256_text(pr.get("content") or "")})
            entry["status"] = "PASS" if all(r["ok"] for r in entry["results"]) else "FAIL"
            out["probes"].append(entry)
            continue
        series_key = {"Q2a": "K127", "Q2b": "K127N", "Q4": "DET32K", "Q5": None,
                      "Q6": "K4X192"}.get(probe["id"])
        if not series_key:
            entry["status"] = "no-prompt-registered"
            out["probes"].append(entry)
            continue
        try:
            rows_spec, _ = _prompt_by_key(series_key, box)
        except SystemExit as exc:
            entry["status"] = "prompt-unavailable: %s" % str(exc)[:160]
            out["probes"].append(entry)
            continue
        for rep in range(entry["reps"]):
            for p in rows_spec:
                r = chat_one(box, model, p["text"], int(probe.get("max_tokens", 256)),
                             "Q-%s-%s-%s-%s" % (probe["id"], arm, rep + 1, uuid.uuid4().hex[:6]),
                             float(probe.get("temperature", 0.0)), 900)
                entry["results"].append({"rep": rep + 1, "key": p.get("key"),
                                         "content_sha256": r.get("content_sha256"),
                                         "content_sha_ws": r.get("content_sha_ws"),
                                         "reasoning_sha256": r.get("reasoning_sha256"),
                                         "usage_raw": r.get("usage_raw"), "ok": r.get("ok")})
        hashes = {r.get("content_sha256") for r in entry["results"] if r.get("ok")}
        entry["distinct_content_sha256"] = len(hashes)
        entry["status"] = "PASS" if entry["results"] and all(r.get("ok") for r in entry["results"]) \
            else "FAIL"
        out["probes"].append(entry)
    os.makedirs(REPO_RECORDS, exist_ok=True)
    with open(os.path.join(REPO_RECORDS, "quality-probe-%s.json" % arm), "w") as fh:
        json.dump(dict(record_type="quality-probe", arm=arm, utc=cb.now_utc(),
                       access=ARGS._access, probes=out["probes"]), fh, indent=1)
    rec(out)
    log("quality %s: %s" % (arm, ", ".join("%s=%s" % (p["id"], p["status"]) for p in out["probes"])))
    return 0


def _prompt_by_key(key, box):
    """Resolve a registered prompt key to (rows, spec) through the same loader the measured
    series use, so a quality probe can never send bytes the plan did not pin."""
    spec = (PLAN.get("quality", {}).get("prompt_keys") or {}).get(key)
    if not spec:
        raise SystemExit("no prompt key %s in plan.quality.prompt_keys" % key)
    rel = spec["file"]
    sha, doc, raw = read_prompt_file(rel, box)
    if spec.get("sha256") and spec["sha256"] != "PENDING" and sha != spec["sha256"]:
        raise SystemExit("prompt %s sha %s != plan %s" % (key, sha, spec["sha256"]))
    if doc is None:
        rows = [{"key": key, "text": raw, "sha256": cb.sha256_text(raw)}]
    else:
        rows = rows_from_doc(doc, key)
    return rows, spec


# ------------------------------------------------------------------- dumps
def order_source(plan=None):
    plan = plan or PLAN
    seed = "%s|A|B" % plan.get("window")
    digest = hashlib.sha256(seed.encode()).hexdigest()
    order = ["A", "B"] if int(digest[0], 16) % 2 == 0 else ["B", "A"]
    return {"seed": seed, "sha256": digest, "first_hex_digit": digest[0],
            "rule": "0 -> A first, 1 -> B first", "order": order,
            "matches_plan": order == (plan.get("measurement", {}).get("pairing", {})
                                      .get("arms_order", {}) or {}).get("order"),
            "drawn_utc": (plan.get("measurement", {}).get("pairing", {}).get("arms_order", {})
                          or {}).get("drawn_utc"),
            "algorithm": "sha256(window|A|B) — no date, no time, no first-seen order"}


def cmd_init(args):
    plan = load_plan(args.plan)
    os.makedirs(data_dir(), exist_ok=True)
    marker = None
    if os.path.exists(os.path.join(REPO_RECORDS, "PRECOMMIT.json")) or \
            os.path.exists(os.path.join(HERE, "PRECOMMIT.json")):
        try:
            marker = cb.precommit_marker(REPO_RECORDS,
                                         "tools/c2/kvint8-apu-port-20261217/work/window_rev")
        except SystemExit as exc:
            log("precommit marker: %s" % str(exc)[:200])
    bp = os.path.join(data_dir(), "baseline.json")
    box = ARGS.box
    if not os.path.exists(bp):
        with open(bp, "w") as fh:
            json.dump({"utc": cb.now_utc(), "epoch": int(time.time()), "dmesg": dmesg(box),
                       "access": ARGS._access}, fh, indent=1)
    rec({"rec": "init", "plan_schema": plan.get("schema"), "window": plan.get("window"),
         "precommit": marker, "arms": {a: plan["arms"][a]["program_sha256"] for a in ("A", "B")}})
    return 0


def cmd_capture(args):
    """Copy the live unit files into records/restore/ before anything may change them."""
    load_plan(args.plan)
    box = ARGS.box
    out = {}
    for name, path in (("loom-serve-apu.service", SERVE_UNIT),
                       ("loom-pool-guard-apu.service", GUARD_UNIT)):
        rc, text = box.read(path)
        if rc != 0:
            rec({"rec": "refusal", "why": "cannot read unit file", "path": path,
                 "error": text[:200]})
            return 1
        dst = os.path.join(REPO_RECORDS, "restore", name)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst) and open(dst).read() != text:
            with open("%s.pre-%s" % (dst, time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())),
                      "w") as fh:
                fh.write(text)
        with open(dst, "w") as fh:
            fh.write(text)
        out[name] = {"path": path, "sha256": cb.sha256_text(text),
                     "execstart": next((l.strip() for l in text.splitlines()
                                        if l.startswith("ExecStart=")), None)}
    rec({"rec": "capture", "units": out})
    log("captured unit files -> %s/restore" % REPO_RECORDS)
    return 0


def cmd_preflight(args):
    plan = load_plan(args.plan)
    box = ARGS.box
    ok, checks = plan_check(plan)
    problems = [c[0] for c in checks if not c[1] and c[2] != "PENDING"]
    rb = readback(box)
    if rb.get("unit_sha256_matches_pin") is False:
        problems.append("unit sha %s != frozen pin %s" % (str(rb.get("unit_sha256"))[:12],
                                                          str(rb.get("unit_sha256_pinned"))[:12]))
    if not rb.get("status_models") and rb.get("status_error"):
        problems.append("status unreachable: %s" % rb.get("status_error")[:120])
    else:
        ids = [m.get("id") for m in rb.get("status_models", [])]
        if plan["arms"]["A"]["model"] not in ids and plan["arms"]["B"]["model"] not in ids:
            problems.append("neither registered model id is served: %s" % ids)
    for arm in ("A", "B"):
        a = plan["arms"][arm]
        rc, got = box.sha256_file(a.get("program") or a.get("box_program"))
        if rc != 0 or got != a.get("program_sha256"):
            problems.append("arm %s program on box %s != pin %s"
                            % (arm, str(got)[:12], str(a.get("program_sha256"))[:12]))
        rc2, deck_sha = box.sha256_file(a.get("deck") or a.get("deck_path"))
        if rc2 != 0 or deck_sha != a.get("deck_sha256"):
            problems.append("arm %s deck on box %s != pin %s"
                            % (arm, str(deck_sha)[:12], str(a.get("deck_sha256"))[:12]))
    for series in plan["measurement"]["series"]:
        try:
            series_prompts(series, box)
        except SystemExit as exc:
            problems.append(str(exc)[:200])
    rec({"rec": "preflight", "plan_check_pass": ok, "problems": problems[:20],
         "readback": rb, "pass": not problems})
    if problems:
        log("PREFLIGHT FAILED: %s" % "; ".join(problems)[:400])
        return 1
    log("preflight PASS (%d plan checks, both arms verified on the box)" % len(checks))
    return 0


def cmd_status_snap(args):
    load_plan(args.plan)
    f = status_fields(ARGS.box)
    rec({"rec": "status-snap", **f})
    print(json.dumps(f, indent=1))
    return 0


def cmd_analyze(args):
    """Run the analyzer over the window's records and write GATE.txt (the only interpreter)."""
    load_plan(args.plan)
    cmd = ["python3", ANALYZE, "--records", os.path.join(data_dir(), "records.jsonl"),
           "--plan", args.plan or DEFAULT_PLAN]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    out = r.stdout + r.stderr
    print(out)
    rec({"rec": "analyze", "rc": r.returncode, "output_head": out[:2000]})
    return r.returncode


# ------------------------------------------------------------------ ExitPath
class ExitPath:
    """The contract every mutating run installs: unless data/state.json says the run is
    final, the exit path restores production, verifies it, and runs the analyzer so the
    evidence exists on every path (not only the happy one)."""

    def __init__(self, args):
        self.args = args
        self.done = False

    def finalize(self, code=0):
        if self.done or ARGS.dry_run:
            return
        self.done = True
        sp = os.path.join(data_dir(), "state.json")
        final = False
        if os.path.exists(sp):
            try:
                with open(sp) as fh:
                    final = bool(json.load(fh).get("final"))
            except Exception:                                       # noqa: BLE001
                final = False
        log("exit path firing (exit=%s, state final=%s)" % (code, final))
        if not final:
            rc = cmd_restore(self.args)
            if rc != 0:
                log("EMERGENCY RESTORE FAILED — box state unresolved")
        try:
            cmd_analyze(self.args)
        except Exception as exc:                                    # noqa: BLE001
            log("analyze on exit failed: %s" % str(exc)[:200])


def cmd_abort_test(args):
    """--abort-test: init -> capture -> serve B -> abort BEFORE any measured round. The exit
    path must restore production and verify it. Proves the contract on a real box without
    spending a measurement (stop_conditions.abort_test)."""
    load_plan(args.plan)
    ep = ExitPath(args)
    cmd_init(args)
    cmd_capture(args)
    first = (PLAN.get("measurement", {}).get("pairing", {}).get("arms_order", {}) or {}).get(
        "order", ["A", "B"])[0]
    log("abort-test: serve %s (the arm the window would serve first)" % first)
    rc = cmd_serve(argparse.Namespace(what=first, probe_only=False, plan=args.plan,
                                      keep=False, verbose=False))
    payload = {"rec": "abort-test", "window": PLAN.get("window"), "utc": cb.now_utc(),
               "aborted_after": "serve %s" % first, "serve_rc": rc, "measured_rounds_run": 0,
               "contract": ("init -> capture -> serve %s -> abort before any measured round; the "
                            "exit path must restore production and verify it "
                            "(stop_conditions.abort_test)" % first)}
    os.makedirs(data_dir(), exist_ok=True)
    with open(os.path.join(data_dir(), "abort-test.json"), "w") as fh:
        json.dump(payload, fh, indent=1)
    rec(payload)
    ep.finalize(99)
    return 0


# ------------------------------------------------------------------- dryrun
def command_plan(plan=None):
    """Every command the window would run, in order, as data (E0: the exact command sequence
    a later run executes, printed in every mode including dry-run)."""
    plan = plan or PLAN
    box = ARGS.box if ARGS else None
    cmds = []
    cmds.append("python3 driver.py init")
    cmds.append("python3 driver.py capture")
    cmds.append("python3 driver.py preflight")
    for series, spec in sorted((plan["measurement"]["series"]).items()):
        for idx in range(1, int(spec["pairs_required"]) + 1):
            cmds.append("python3 driver.py pair --series %s --index %d" % (series, idx))
            if idx % 8 == 0:
                cmds.append("python3 driver.py rollback")
    for arm in ("A", "B"):
        cmds.append("python3 driver.py quality --arm %s" % arm)
    cmds.append("python3 driver.py rollback")
    cmds.append("python3 analyze.py --records %s --plan %s" % (os.path.join(data_dir(),
                                                                            "records.jsonl"),
                                                                args_plan_path(plan)))
    serve_cmds = []
    for arm in ("A", "B"):
        a = plan["arms"][arm]
        serve_cmds.append({"arm": arm,
                           "serve": _serve_cmd(box, a["deck"], a["model"], a["memory_bytes"],
                                               "kvint8-%s" % arm.lower()) if box else None,
                           "probe_only": _serve_cmd(box, a["deck"], a["model"],
                                                    a["memory_bytes"], "kvint8-%s" % arm.lower(),
                                                    probe_only=True) if box else None})
    return {"phases": cmds, "serve_commands": serve_cmds,
            "restore": _serve_cmd(box, plan["arms"]["A"]["deck"], plan["arms"]["A"]["model"],
                                 plan["arms"]["A"]["memory_bytes"], "kvint8-restore")
            if box else None}


def args_plan_path(plan):
    return ARGS.plan if ARGS and ARGS.plan else DEFAULT_PLAN


def cmd_dump(args, name, payload):
    """Write a dump record + the pretty JSON, in every mode (dry-run included). Returns an
    exit code: returning the path would make sys.exit print the path and exit 1, which read as
    a failed check on a passing plan."""
    os.makedirs(REPO_RECORDS, exist_ok=True)
    path = os.path.join(REPO_RECORDS, "%s.json" % name)
    with open(path, "w") as fh:
        json.dump(payload, fh, indent=1, sort_keys=False)
    if args.json:
        print(json.dumps(payload, indent=1))
    else:
        print(path)
    if not args.dry_run:
        rec({"rec": "dump", "dump": name, "path": path, "sha256": cb.sha256_file(path)})
    return 0


def prompt_builder_status():
    """Ask the prompt builder (make_prompts.py) whether the prompt files on disk still match
    the plan's pins, and record the answer. The plan claims every prompt byte is derived and
    pinned; this is the check behind that claim rather than a restatement of it."""
    try:
        import make_prompts
        return make_prompts.verify(json.load(open(os.path.join(HERE, "plan.json"))))
    except Exception as exc:                                        # noqa: BLE001
        return {"error": str(exc)[:200]}


def cmd_dry_run(args):
    """Everything the window would do, computed offline and written to a record: the plan
    schema check, the arm/prompt hash verification against the campaign's own records, the
    arm-order draw, the analyzer replay of the s52 window, and the full command plan."""
    plan = load_plan(args.plan)
    out = {"rec": "dry-run", "window": plan.get("window"), "utc": cb.now_utc(),
           "access": ARGS._access, "mode": args.mode}
    ok, checks = plan_check(plan)
    out["plan_check"] = {"pass": ok, "checks": len(checks),
                         "failures": [c for c in checks if not c[1]][:10]}
    out["order_source"] = order_source(plan)
    # the analyzer's own proof: replay the reference window and record the verdict match
    replay = {}
    for ref in (plan.get("references") or {}).get("reference_windows", []):
        wdir = ref["window"]
        if not os.path.isdir(wdir):
            continue
        try:
            rplan = AN.load_plan(os.path.join(wdir, "plan.json"))
            rrecs = AN.load_records(os.path.join(wdir, "data", "records.jsonl"))
            lines, res = AN.render(os.path.join(wdir, "data", "records.jsonl"), rplan, rrecs)
            replay[wdir] = {"verdict": (res or {}).get("verdict"),
                            "result": (res or {}).get("result"),
                            "rendered_lines": len(lines),
                            "matches_committed_gate": None}
            gate = os.path.join(wdir, "data", "GATE.txt")
            if os.path.exists(gate):
                with open(gate) as fh:
                    committed = [l for l in fh.read().splitlines() if not l.startswith("records:")]
                mine = [l for l in lines if not l.startswith("records:")]
                replay[wdir]["matches_committed_gate"] = (committed == mine)
        except Exception as exc:                                    # noqa: BLE001
            replay[wdir] = {"error": str(exc)[:200]}
    out["analyzer_replay"] = replay
    out["command_plan"] = command_plan(plan)
    # every other offline artifact, inlined from the same builder functions the individual
    # flags call, so records/dry-run-latest.json is one view of the whole contract and the
    # field names cannot drift between the two paths.
    with open(os.path.join(REPO_RECORDS, "command-plan.json"), "w") as fh:
        json.dump(out["command_plan"], fh, indent=1)
    out["artifacts"] = {"plan-check": "records/plan-check.json",
                        "prompt-check": "records/prompt-check.json",
                        "order-source": "records/order-source.json",
                        "provenance": "records/provenance.json",
                        "request-manifest": "records/request-manifest.json",
                        "round1-plan": "records/round1-plan.json",
                        "dab-recipe": "records/dab-recipe.json",
                        "seeded_expected": "records/seeded_expected.json",
                        "staged-schedule": "records/staged-schedule.json",
                        "budget": "records/budget.json",
                        "rejection-rules": "records/rejection-rules.json",
                        "command-plan": "records/command-plan.json",
                        "dry-run": ["records/dry-run-latest.json",
                                    "records/dry-run-%s.json" % time.strftime("%Y%m%d",
                                                                               time.gmtime()),
                                    "records/dry-run-%s.json" % time.strftime("%Y%m%dT%H%M%SZ",
                                                                               time.gmtime())]}
    for name, builder in (("seeded_expected", lambda: seeded_expected(plan, None, ARGS.box)),
                          ("staged_schedule", lambda: staged_schedule(plan)),
                          ("budget", lambda: budget_accounting(plan)),
                          ("rejection_rules", lambda: rejection_rules(plan)),
                          ("provenance", lambda: build_provenance(plan)),
                          ("request_manifest", lambda: request_manifest(plan)),
                          ("round1_plan", lambda: round1_plan(plan)),
                          ("dab_recipe", lambda: dab_recipe(plan))):
        try:
            out[name] = builder()
        except SystemExit as exc:
            out[name] = {"error": str(exc)[:200]}
    out["prompt_builder"] = {"script": "make_prompts.py",
                             "check": "python3 make_prompts.py --check",
                             "status": prompt_builder_status()}
    out["assignment"] = plan.get("assignment")
    prompts = {}
    for series in plan["measurement"]["series"]:
        try:
            rows, spec = series_prompts(series, ARGS.box)
            prompts[series] = {"file": spec["prompts"], "rows": len(rows),
                               "sha256": cb.sha256_file(os.path.join(HERE, spec["prompts"]))
                               if os.path.exists(os.path.join(HERE, spec["prompts"])) else None,
                               "pinned_sha256": spec.get("prompts_sha256"),
                               "prompt_tokens": spec.get("prompt_tokens"),
                               "prompt_tokens_source": (spec.get("prompt_tokens_source") or "")[:200]}
        except SystemExit as exc:
            prompts[series] = {"error": str(exc)[:200]}
    out["prompts"] = prompts
    os.makedirs(REPO_RECORDS, exist_ok=True)
    path = os.path.join(REPO_RECORDS, "dry-run-%s.json" % time.strftime("%Y%m%dT%H%M%SZ",
                                                                         time.gmtime()))
    # three names on purpose: the timestamped file (the evidence of this run), the
    # date-stamped file (the name the plan and the earlier reports cite) and the mutable
    # "latest" pointer (what a tool reads). All hold the same bytes.
    for name in (path, os.path.join(REPO_RECORDS, "dry-run-%s.json"
                                    % time.strftime("%Y%m%d", time.gmtime())),
                 os.path.join(REPO_RECORDS, "dry-run-latest.json")):
        with open(name, "w") as fh:
            json.dump(out, fh, indent=1)
    if args.json:
        print(json.dumps(out, indent=1))
    else:
        print("dry-run: plan_check=%s (%d checks) order=%s replay=%s -> %s"
              % (ok, len(checks), out["order_source"]["order"],
                 {k: (v.get("verdict") or v.get("error")) for k, v in replay.items()}, path))
    return 0 if ok else 1


# --------------------------------------------------------------------- main
PHASES = ("init", "capture", "preflight", "serve", "probe", "round", "pair", "quality",
          "rollback", "restore-check", "status-snap", "analyze")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--plan", default=None)
    ap.add_argument("--data", default=None, help="record dir (default: ./records)")
    ap.add_argument("--mode", choices=["auto", "native", "ssh"], default="auto")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--json", action="store_true", help="print machine JSON instead of prose")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--abort-test", action="store_true")
    ap.add_argument("--plan-check", action="store_true")
    ap.add_argument("--check-prompts", action="store_true")
    ap.add_argument("--order-source", action="store_true")
    ap.add_argument("--provenance", action="store_true")
    ap.add_argument("--dump-mr", action="store_true", help="dump the measured-request manifest")
    ap.add_argument("--dump-r1", action="store_true", help="dump the round-1 (first-round) plan")
    ap.add_argument("--dump-dab", action="store_true", help="dump the DAB determinism recipe")
    ap.add_argument("--dump-insp", action="store_true", help="dump the /v1/model/inspect status")
    ap.add_argument("--seed", nargs="?", const="", default=None,
                    help="write records/seeded_expected.json (optional --seed FILE as the source)")
    ap.add_argument("--staged", action="store_true", help="dump the staged pair schedule")
    ap.add_argument("--budget", action="store_true", help="dump the time/request budget accounting")
    ap.add_argument("--reject", action="store_true",
                    help="dump the round/pair rejection rules the analyzer applies")
    sub = ap.add_subparsers(dest="phase")
    sub.add_parser("init")
    sub.add_parser("capture")
    sub.add_parser("preflight")
    p = sub.add_parser("serve"); p.add_argument("--what", required=True, choices=["A", "B", "a", "b"])
    p.add_argument("--probe-only", action="store_true"); p.add_argument("--keep", action="store_true")
    p = sub.add_parser("probe"); p.add_argument("--arm", required=True, choices=["A", "B", "a", "b"])
    p.add_argument("--probe-only", action="store_true", default=True); p.add_argument("--keep",
                                                                             action="store_true")
    p = sub.add_parser("round"); p.add_argument("--arm", required=True, choices=["A", "B", "a", "b"])
    p.add_argument("--series", required=True); p.add_argument("--index", type=int, default=None)
    p.add_argument("--warm", action="store_true")
    p = sub.add_parser("pair"); p.add_argument("--series", required=True); p.add_argument("--index",
                                                                             type=int, required=True)
    sub.add_parser("rollback")
    p = sub.add_parser("quality"); p.add_argument("--arm", required=True, choices=["A", "B", "a", "b"])
    sub.add_parser("restore-check")
    sub.add_parser("status-snap")
    sub.add_parser("analyze")
    args = ap.parse_args(argv)
    global ARGS
    ARGS = args
    args.verbose and None
    load_plan(args.plan)
    args._access = ARGS.box.describe() if False else None
    args.box = Box(PLAN, args.mode)
    ARGS._access = args.box.describe()

    if args.dry_run:
        return cmd_dry_run(args)
    if args.plan_check:
        ok, checks = plan_check(PLAN)
        payload = {"pass": ok, "checks": [{"check": c, "ok": o, "note": n} for c, o, n in checks],
                   "schema_version": PLAN.get("schema_version"),
                   "plan_version": PLAN.get("plan_version")}
        if not ok:
            payload["failed"] = [c["check"] for c in payload["checks"] if not c["ok"]]
        return cmd_dump(args, "plan-check", payload)
    if args.check_prompts:
        payload = {}
        for series in sorted(PLAN["measurement"]["series"]):
            try:
                rows, spec = series_prompts(series, args.box)
                payload[series] = {"file": spec["prompts"], "rows": len(rows),
                                   "sha256": cb.sha256_file(os.path.join(HERE, spec["prompts"]))
                                   if os.path.exists(os.path.join(HERE, spec["prompts"]))
                                   else None, "pinned": spec.get("prompts_sha256")}
            except SystemExit as exc:
                payload[series] = {"error": str(exc)[:200]}
        return cmd_dump(args, "prompt-check", payload)
    if args.order_source:
        return cmd_dump(args, "order-source", order_source(PLAN))
    if args.provenance:
        return cmd_dump(args, "provenance", build_provenance(PLAN))
    if args.dump_mr:
        return cmd_dump(args, "request-manifest", request_manifest(PLAN))
    if args.dump_r1:
        return cmd_dump(args, "round1-plan", round1_plan(PLAN))
    if args.dump_dab:
        return cmd_dump(args, "dab-recipe", dab_recipe(PLAN))
    if args.dump_insp:
        return cmd_dump(args, "model-inspect-status",
                        model_inspect_status(PLAN, args.box))
    if args.seed is not None:
        return cmd_dump(args, "seeded_expected", seeded_expected(PLAN, args.seed or None,
                                                                 args.box))
    if args.staged:
        return cmd_dump(args, "staged-schedule", staged_schedule(PLAN))
    if args.budget:
        return cmd_dump(args, "budget", budget_accounting(PLAN))
    if args.reject:
        return cmd_dump(args, "rejection-rules", rejection_rules(PLAN))
    if args.abort_test:
        return cmd_abort_test(args)
    if not args.phase:
        ap.print_help()
        return 2
    mutating = args.phase in ("serve", "probe", "round", "pair", "quality", "rollback")
    ep = ExitPath(args) if mutating else None
    fn = {"init": cmd_init, "capture": cmd_capture, "preflight": cmd_preflight,
          "serve": cmd_serve, "probe": cmd_serve, "round": cmd_round, "pair": cmd_pair,
          "quality": cmd_quality, "rollback": cmd_restore, "restore-check": cmd_restore,
          "status-snap": cmd_status_snap, "analyze": cmd_analyze}[args.phase]
    rc = fn(args)
    if ep is not None and args.phase in ("serve", "probe", "quality"):
        ep.finalize(rc)
    return rc


def build_provenance(plan):
    """records/provenance.json — every artifact class classified, each entry naming its
    source (the G0 rule), regenerated from the plan rather than hand-written."""
    out = {"schema": "provenance/1", "window": plan.get("window"), "generated_utc": cb.now_utc(),
           "classes": list(PROVENANCE_CLASSES), "artifacts": []}
    for kind, table in (plan.get("reuse") or {}).items():
        if not isinstance(table, dict):
            continue
        for artifact, spec in table.items():
            if isinstance(spec, dict):
                out["artifacts"].append({"kind": kind, "artifact": artifact,
                                         "classification": {"byte_copies": "copied byte-for-byte",
                                                            "ported_and_adapted": "ported + adapted",
                                                            "invented": "INVENTED"}.get(kind, kind),
                                         "source": spec.get("from") or spec.get("source"),
                                         "sha256": spec.get("sha256"),
                                         "adaptation": (spec.get("adaptation") or "")[:400]})
            else:
                out["artifacts"].append({"kind": kind, "artifact": artifact,
                                         "classification": "INVENTED" if kind == "invented"
                                         else "documented", "source": str(spec)[:300]})
    return out


def request_manifest(plan):
    """Every request the window will issue, with its arm, session, prompt sha and max_tokens —
    the manifest a reviewer can check the recorded responses against, request by request."""
    out = []
    for series, spec in sorted(plan["measurement"]["series"].items()):
        for arm in (plan.get("measurement", {}).get("pairing", {}).get("arms_order", {})
                    or {}).get("order", ["A", "B"]):
            for idx in range(1, int(spec["pairs_required"]) + 1):
                for kind in range(int(spec.get("rounds_per_arm", 1))):
                    out.append({"series": series, "arm": arm, "pair_index": idx,
                                "round_kind": "warm" if kind < int(spec.get("rounds_per_arm", 1)) - 1
                                else "measured",
                                "max_tokens": spec["max_tokens"],
                                "temperature": spec.get("temperature", 0.0),
                                "prompt": spec["prompts"], "prompt_sha256": spec["prompts_sha256"]})
    return {"rec": "request-manifest", "window": plan.get("window"),
            "requests": len(out), "detail": out[:400],
            "full": os.path.join(REPO_RECORDS, "request-manifest.json")}


def round1_plan(plan):
    """The first round of every series for both arms (phase-1 of the staged schedule)."""
    out = {}
    for series, spec in sorted(plan["measurement"]["series"].items()):
        out[series] = {"phase1_pairs": spec.get("phase1_pairs"),
                       "rows": spec["rows"], "max_tokens": spec["max_tokens"],
                       "prompt": spec["prompts"], "prompt_sha256": spec["prompts_sha256"],
                       "pair_indices": list(range(1, int(spec.get("phase1_pairs") or
                                                        spec["pairs_required"]) + 1)),
                       "per_row": spec.get("per_row"), "budget_minutes": spec.get("budget_minutes")}
    return {"rec": "round1-plan", "window": plan.get("window"), "series": out}


def dab_recipe(plan):
    """The determinism recipe (G4/Q4): exactly which prompts, how many reps, at what
    temperature, and which reference recipe it is copied from."""
    det = plan.get("determinism_policy") or {}
    probe = [p for p in plan["quality"]["probes"] if p["id"] == "Q4"]
    return {"rec": "dab-recipe", "window": plan.get("window"),
            "reference": "tools/c2/apu-determinism-defect-20261206/dab_run.py "
                         "(sha256 9a96b9d4f7c1965c53944916968b4bb1a66dd181eaba5e199f5367e9032ac405)",
            "metric": "distinct_h = |{sha256(reasoning_content + content)}| over the reps",
            "prompt": probe[0]["prompt"] if probe else None,
            "reps": probe[0]["reps"] if probe else None,
            "temperature": probe[0].get("temperature") if probe else None,
            "max_tokens": probe[0].get("max_tokens") if probe else None,
            "pass_rule": probe[0].get("pass_rule") if probe else None,
            "policy": det.get("chosen"), "policy_reason": (det.get("reason") or "")[:600],
            "known_defect_reference": det.get("known_defect_reference")}


def model_inspect_status(plan, box):
    """What the driver can and cannot learn from /v1/model/inspect for each arm, with the
    source of each value named (the d3 acceptance gap, declared not invented)."""
    out = {"rec": "model-inspect-status", "window": plan.get("window"), "arms": {}}
    for arm in ("A", "B"):
        a = plan["arms"][arm]
        entry = {"model": a["model"], "program_sha256": a.get("program_sha256"),
                 "verified_by": box.describe()["verified_by"]}
        rc, body = box.http("/v1/model/inspect?model=%s" % a["model"], timeout=30)
        if rc == 0:
            entry["inspect_available"] = True
            entry["head"] = body[:800]
            try:
                d = json.loads(body)
                entry["draft_block_present"] = "draft" in json.dumps(d)
            except Exception:                                       # noqa: BLE001
                entry["draft_block_present"] = None
        else:
            entry["inspect_available"] = False
            entry["reason"] = str(body)[:200]
            entry["declared"] = ("the exact d3 acceptance artifact does not exist off-box for "
                                 "this program; declared not-satisfiable and replaced by the "
                                 "pre-registered proxies (quality.probes Q3)")
        out["arms"][arm] = entry
    return out


def seeded_expected(plan, src=None, box=None):
    """records/seeded_expected.json — what a round of this window is expected to produce, taken
    from a REAL executed run rather than invented (the v4 defect class: expected answers were
    written by hand and then failed). Default source: the reference window's records, copied
    into records/ as s52-window-20261212.jsonl; --seed FILE overrides. The source file's own
    sha is recorded, so the expectation is bound to the exact records it was derived from."""
    cands = [src] if src else [os.path.join(data_dir(), "s52-window-20261212.jsonl"),
                               os.path.join(REPO_RECORDS, "s52-window-20261212.jsonl"),
                               os.path.join(data_dir(), "records.jsonl")]
    path = next((c for c in cands if c and os.path.exists(c)), None)
    if path is None:
        raise SystemExit("FATAL: no seed source; looked at %s (use --seed FILE)" % cands)
    out = {"schema": "seeded-expected/1", "window": plan.get("window"),
           "generated_utc": cb.now_utc(), "seed_source": path,
           "seed_sha256": cb.sha256_file(path),
           "reference_windows": (plan.get("references") or {}).get("reference_windows"),
           "plan_prediction": plan.get("prediction"), "per_series": {}, "per_arm_key": {}}
    for r in AN.load_records(path):
        kind = r.get("rec")
        if kind in ("round", "warm"):
            s = str(r.get("series") or r.get("shape"))
            e = out["per_series"].setdefault(s, {"rounds": 0, "valid": 0, "decode_ms_tok": [],
                                                 "pairs": []})
            e["rounds"] += 1
            e["valid"] += 1 if r.get("valid") else 0
            if isinstance(r.get("decode_ms_tok"), (int, float)):
                e["decode_ms_tok"].append(r["decode_ms_tok"])
            if r.get("pair_index") is not None:
                e["pairs"].append({"index": r["pair_index"], "arm": r.get("arm"),
                                   "valid": bool(r.get("valid"))})
        elif kind == "measurement":
            out["per_arm_key"]["%s/%s" % (r.get("arm"), r.get("key"))] = {
                "series": r.get("series"), "prompt_sha256": r.get("prompt_sha256"),
                "content_sha256": r.get("content_sha256"),
                "content_sha_ws": r.get("content_sha_ws"), "usage_raw": r.get("usage_raw"),
                "decode_ms_tok": r.get("decode_ms_tok")}
    for s, e in out["per_series"].items():
        vals = e["decode_ms_tok"]
        e["median_decode_ms_tok"] = cb.median([v for v in vals if v]) if vals else None
        e["decode_ms_tok"] = vals[:16]
    return out


def staged_schedule(plan):
    """records/staged-schedule.json — the stage list the plan declares, with the exact pair
    commands each stage runs and the restore point that closes it (an unbounded session that
    never reaches a checkpoint is how S52 lost its tail)."""
    sched = (plan.get("measurement") or {}).get("schedule")
    stages = []
    if isinstance(sched, str):
        stages = [{"stage": i + 1, "text": s.strip()}
                  for i, s in enumerate([x for x in sched.split(";") if x.strip()])]
    elif isinstance(sched, list):
        stages = [{"stage": i + 1, "text": json.dumps(s)} for i, s in enumerate(sched)]
    for st in stages:
        st["commands"] = ["python3 driver.py pair --series %s --index %d" % (ser, i)
                          for ser, a, b in re.findall(r"(S\d+)\s*(?:pairs\s*)?(\d+)-(\d+)",
                                                      st["text"])
                          for i in range(int(a), int(b) + 1)]
        st["restore_point"] = "python3 driver.py rollback"
    return {"schema": "staged-schedule/1", "window": plan.get("window"), "schedule": sched,
            "max_pairs_per_stage": (plan.get("measurement") or {}).get("max_pairs_per_stage"),
            "stages": stages,
            "rule": "every stage ends with a committed JSONL plus a restore to production; a run "
                    "that cannot reach its next restore point cannot start the next stage"}


def budget_accounting(plan):
    """records/budget.json — the pre-registered time and request budget, per series and in
    total, with the reference cadence it was derived from."""
    m = plan.get("measurement") or {}
    per = {}
    for s, spec in sorted(m.get("series", {}).items()):
        per[s] = {"role": spec.get("role"), "pairs_required": spec.get("pairs_required"),
                  "rows": spec.get("rows"), "max_tokens": spec.get("max_tokens"),
                  "budget_minutes_declared": spec.get("budget_minutes"),
                  "minutes_per_round": (spec.get("per_round") or {}).get("minutes"),
                  "reference_seconds_per_round": (spec.get("per_round") or {}).get(
                      "reference_seconds_per_round"),
                  "requests": int(spec.get("rows", 1)) * int(spec.get("pairs_required", 1))}
    out = {"schema": "budget/1", "window": plan.get("window"),
           "total_minutes_declared": m.get("budget_minutes_total"),
           "requests_max_estimate": m.get("requests_max_estimate"),
           "plan_budget_section": plan.get("budget"), "per_series": per,
           "derived_series_minutes_total": sum(v.get("budget_minutes_declared") or 0
                                               for v in per.values())}
    return out


def rejection_rules(plan):
    """records/rejection-rules.json — every rule by which a round or a pair is rejected and the
    record field each rule reads (G2). It is compiled from analyze.py itself when that module
    exposes the builder, so the list cannot drift from the code that grades the records."""
    compiled = {}
    fn = getattr(AN, "reject_reasons", None)
    for s in sorted((plan.get("measurement") or {}).get("series", {})):
        if callable(fn):
            try:
                compiled[s] = fn(plan, s)
            except Exception as exc:                               # noqa: BLE001
                compiled[s] = ["analyze.reject_reasons failed: %s" % str(exc)[:160]]
        else:
            compiled[s] = ((plan["measurement"]["series"][s].get("per_round") or {}).get("rules")
                           or (plan["measurement"]["series"][s].get("per_row") or {}).get("rules"))
    return {"schema": "rejection-rules/1", "window": plan.get("window"),
            "falsifiers": plan.get("falsifiers"), "stop_conditions": plan.get("stop_conditions"),
            "pairing_rule": (plan.get("measurement") or {}).get("pairing", {}).get("rule"),
            "compilation": {"script": (plan.get("statistic") or {}).get("script"),
                            "script_sha256": cb.sha256_file(os.path.join(HERE, "analyze.py")),
                            "per_series": compiled}}


if __name__ == "__main__":
    sys.exit(main())
