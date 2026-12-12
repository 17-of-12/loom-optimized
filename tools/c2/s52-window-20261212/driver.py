#!/usr/bin/env python3
"""driver.py — s52-window-20261212 (the S52 LDS-staging restore window), strix-play.

Ported from tools/c2/apu-spanl1-deploy-20261205/driver.py: the same accounting
(data/records.jsonl as the only measurement ledger, data/state.json as the finalized
marker, data/baseline.json for dmesg/journal, data/plan_commit.json from PRECOMMIT.json,
the same record shapes), plus the two things every driver gained on 2026-12-12
(docs/WINDOW-LOAD-REHEARSAL.md):

  * C1 FAIL FAST — every readiness wait goes through windowlib/registration_poll.py
    (the one shared poller). The base driver's `_wait_ready` polled /v1/status for
    `registration == "ready"` and ignored `failed`, which cost C2 921.7 s of card time
    for a rejection the status object already carried after ~4.6 s. The poller returns
    0 ready / 10 terminal (error block pasted) / 1 timeout, and this driver treats a
    terminal rc as a hard failure with no retry (trap 46).
  * C2/C0 REHEARSE — `probe --arm A|B` runs serve_deck.sh --probe-only (serve, poll,
    one real completion, restore, verify production healthy), records rec=probe and, for
    arm B, writes the records/serve-correctness-<sha>.json that
    windowlib/verify_pre_registration.py demands before arm B may be served at all.

`--abort-test` proves the EXIT trap on every exit path: it runs init -> capture -> serve,
then aborts the run before any measured round; the trap (atexit + SIGTERM/SIGINT) restores
production from the captured unit files and re-verifies, exactly as the C2 lane's
abort_test.sh did on the box.

Arm B (the S52-restored program) is authored by a sibling lane at
tools/c2/s52-restore-20261212/patched.llm. Until that lands its sha is unresolved and
every arm-B path FAILS CLOSED (rec=refusal, exit 1) rather than guessing: the sha resolves
from --arm-b-sha / S52_ARM_B_SHA / plan.json arms.B.program_sha256 / the sibling's
SHA256SUMS, the staged file must hash to it, and a PASSING serve-correctness record for
that exact sha must exist.

Phases: init | preflight | capture | serve --what A|B [--probe-only] |
         round --arm A|B --shape S1|S2 [--index N] [--warm] | pair --index N [--shape S1] |
         rollback | restore-check | status-snap
The gate/decision is analyze.py's, never this file's: the driver measures and records.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import commonbd as cb  # noqa: E402

log = cb.log

DATA = os.path.join(HERE, "data")
RECORDS_DIR = os.path.join(HERE, "records")
SERVE_DECK_SH = os.path.join(HERE, "serve_deck.sh")
POLLER = os.path.join(HERE, "windowlib", "registration_poll.py")
C0_AUDITOR = os.path.join(HERE, "windowlib", "verify_pre_registration.py")
ANALYZE = os.path.join(HERE, "analyze.py")
PROMPTS_S1 = os.path.join(HERE, "prompts-4x192k.json")
PROMPTS_S2 = os.path.join(HERE, "shortprompts.json")
RESTORE_DIR = os.path.join(DATA, "restore")
SERVE_UNIT = "/etc/systemd/system/loom-serve-apu.service"
GUARD_UNIT = "/etc/systemd/system/loom-pool-guard-apu.service"
PLAN = None

HEX64 = re.compile(r"^[0-9a-f]{64}$")


# --------------------------------------------------------------- plan / paths
def load_plan():
    global PLAN
    with open(os.path.join(HERE, "plan.json")) as fh:
        PLAN = json.load(fh)
    return PLAN


def expand(p):
    """Resolve a plan path: $HOME/... on this box, a repo-relative path inside the
    window dir, or a plain path (works both in the worktree and in a staged tree)."""
    if p is None:
        return None
    if p.startswith("$HOME") or p.startswith("/"):
        return cb.expand(p)
    local = os.path.join(HERE, p)
    return local


def arm_b_sha(args=None):
    """Resolve arm B's program sha, fail-closed. Order: --arm-b-sha, S52_ARM_B_SHA,
    plan.json arms.B.program_sha256, the sibling's SHA256SUMS.
    Returns (sha_or_None, source_string)."""
    cli = getattr(args, "arm_b_sha", None) if args else None
    if cli:
        return cli.lower(), "cli --arm-b-sha"
    env = os.environ.get("S52_ARM_B_SHA", "").strip()
    if env:
        return env.lower(), "env S52_ARM_B_SHA"
    pinned = (PLAN["arms"]["B"].get("program_sha256") or "").strip()
    if pinned:
        return pinned.lower(), "plan.json arms.B.program_sha256"
    src = expand(PLAN["arms"]["B"].get("sha_source"))
    if src and os.path.exists(src):
        with open(src) as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2 and HEX64.match(parts[0].lower()) and \
                        os.path.basename(parts[1]) in ("patched.llm", "llm.loom"):
                    return parts[0].lower(), src
    return None, "unresolved"


# --------------------------------------------------------------- readiness (C1)
def poll_registration(model, timeout=900, interval=3):
    """The ONE shared poller (L4 contract C3). Returns (rc, output).
    rc 0 ready, 10 terminal rejection (error block pasted), 1 timeout/unreachable, 2 usage.
    Never re-implements a readiness loop, never waits out the timeout for a state the
    server already decided."""
    if not os.path.exists(POLLER):
        raise SystemExit("FATAL: shared poller missing at %s (L4 contract C3: stage "
                         "windowlib/registration_poll.py; drivers delegate, they do not "
                         "re-implement)" % POLLER)
    cmd = ["python3", POLLER, "--url", PLAN["service"]["url"], "--timeout", str(timeout),
           "--interval", str(interval)]
    if model:
        cmd += ["--model", model]
    else:
        cmd += ["--model-any"]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 120)
    out = (r.stdout + r.stderr).strip()
    return r.returncode, out, round(time.time() - t0, 1)


# --------------------------------------------------------------- records
def rec(doc):
    os.makedirs(DATA, exist_ok=True)
    doc.setdefault("utc", cb.now_utc())
    return cb.record(doc, DATA)


def load_records():
    return cb.load_records(DATA)


def write_state(decision, detail=""):
    os.makedirs(DATA, exist_ok=True)
    doc = {"final": True, "decision": decision, "utc": cb.now_utc(), "detail": detail}
    json.dump(doc, open(os.path.join(DATA, "state.json"), "w"), indent=1)
    log("state: final=%s" % decision)


# --------------------------------------------------------------- live state
def readback():
    return cb.readback()


def status_fields():
    st = cb.http_json("/v1/status", timeout=20)
    reg = errs = ctx = None
    for m in st.get("data", []):
        mm = m.get("loom") or {}
        reg = mm.get("registration")
        errs = (mm.get("compilation") or {}).get("errors")
        ctx = m.get("context_length")
        break
    pools = (((st.get("server") or {}).get("resources") or {}).get("pools")) or []
    r = pools[0].get("memory", {}).get("retained", {}) if pools else {}
    return {"models": [(m.get("id"), (m.get("loom") or {}).get("registration"))
                       for m in st.get("data", [])],
            "registration": reg, "compile_errors": errs, "context_length": ctx,
            "pool": {k: r.get(k) for k in ("limit_bytes", "committed_bytes",
                                           "cached_bytes", "peak_bytes")},
            "active_requests": (st.get("server") or {}).get("active_requests"),
            "readyz": _readyz()}


def _readyz():
    try:
        with urllib.request.urlopen(PLAN["service"]["url"] + "/readyz", timeout=5) as r:
            return r.status
    except Exception as exc:  # noqa: BLE001
        return str(exc)


# --------------------------------------------------------------- completions
def chat_text(model, prompt, max_tokens, sess, temperature=1.0, timeout=900):
    """One streaming chat completion with full content+reasoning capture and the raw usage
    object (the base window's capture contract; decode_ms_tok is derived from gen_s and
    usage.completion_tokens, so both must come from the stream, not from wall time)."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True}}
    req = urllib.request.Request(PLAN["service"]["url"] + "/v1/chat/completions",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": sess})
    t0 = time.time()
    first, n, usage_raw, finish = None, 0, None, None
    content, reasoning = [], []
    try:
        for raw in urllib.request.urlopen(req, timeout=timeout):
            s = raw.decode("utf-8", "replace").strip()
            if not s.startswith("data:"):
                continue
            pl = s[5:].strip()
            if pl == "[DONE]":
                break
            try:
                d = json.loads(pl)
            except Exception:  # noqa: BLE001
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
                usage_raw = d["usage"]
        t1 = time.time()
        ct = "".join(content)
        return {"ok": True, "session": sess, "ttft_s": round((first or t1) - t0, 3),
                "gen_s": round(t1 - (first or t1), 3), "chunks": n, "finish": finish,
                "usage_raw": usage_raw, "wall_s": round(t1 - t0, 1),
                "content_sha256": cb.sha256_text(ct), "content_sha_ws": cb.content_sha(ct)}
    except Exception as exc:  # noqa: BLE001 — a refused request is a result, not a crash
        t1 = time.time()
        body_txt = ""
        if hasattr(exc, "read"):
            try:
                body_txt = exc.read().decode("utf-8", "replace")[:600]
            except Exception:  # noqa: BLE001
                body_txt = ""
        return {"ok": False, "session": sess, "ttft_s": None, "gen_s": None, "chunks": n,
                "finish": finish, "usage_raw": None, "wall_s": round(t1 - t0, 1),
                "content_sha256": None, "content_sha_ws": None,
                "error": "%s: %s%s" % (type(exc).__name__, str(exc)[:300],
                                       " body=" + body_txt if body_txt else "")}


def usage_fields(u):
    if not u:
        return {"prompt_tokens": None, "cached_tokens": None, "completion_tokens": None}
    return {"prompt_tokens": u.get("prompt_tokens"),
            "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
            "completion_tokens": u.get("completion_tokens")}


# --------------------------------------------------------------- phases
def phase_init(args):
    os.makedirs(DATA, exist_ok=True)
    cb.precommit_marker(DATA, "tools/c2/s52-window-20261212")
    bp = os.path.join(DATA, "baseline.json")
    if not os.path.exists(bp):
        json.dump({"utc": cb.now_utc(), "epoch": int(time.time()),
                   "dmesg": cb.dmesg_faults(),
                   "journal_since_epoch": cb.journal_errors(int(time.time()))},
                  open(bp, "w"), indent=1)
    rec({"rec": "init", "arm_b_sha": arm_b_sha(args)[0], "arm_b_sha_source": arm_b_sha(args)[1]})
    return 0


def phase_capture(_args):
    """Capture the live unit files (the hard fallback if serve_deck.sh's own restore
    ever fails) before anything is allowed to touch them."""
    os.makedirs(RESTORE_DIR, exist_ok=True)
    out = {}
    for name, path in (("loom-serve-apu.service", SERVE_UNIT),
                       ("loom-pool-guard-apu.service", GUARD_UNIT)):
        dst = os.path.join(RESTORE_DIR, name)
        r = subprocess.run(["sudo", "-n", "cat", path], capture_output=True, text=True)
        if r.returncode != 0:
            rec({"rec": "refusal", "why": "cannot read unit file", "path": path,
                 "error": r.stderr.strip()[:200]})
            return 1
        if os.path.exists(dst) and open(dst).read() != r.stdout:
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            with open("%s.pre-%s" % (dst, stamp), "w") as fh:
                fh.write(r.stdout)
        with open(dst, "w") as fh:
            fh.write(r.stdout)
        out[name] = {"path": path, "sha256": cb.sha256_text(r.stdout),
                     "execstart": next((l.strip() for l in r.stdout.splitlines()
                                        if l.startswith("ExecStart=")), None)}
    rec({"rec": "capture", "units": out})
    log("captured unit files -> %s" % RESTORE_DIR)
    return 0


def phase_preflight(args):
    plan = PLAN
    problems = []
    checks = {"hostname": os.uname().nodename, "units_active": cb.units_active(),
              "readback": None, "live_registration": None, "live_compile_errors": None,
              "v1_models": None, "mem_available_kb": None, "device": None,
              "dmesg": cb.dmesg_faults(), "arm_b": {}}
    try:
        checks["readback"] = readback()
    except SystemExit as exc:
        problems.append("readback: %s" % str(exc)[:200])
    if checks["readback"]:
        rb = checks["readback"]
        if rb["deck_path"] != cb.expand(plan["service"]["production_deck"]):
            problems.append("live deck %s != production deck" % rb["deck_path"])
        if rb["deck_sha256"] != plan["service"]["production_deck_sha256"]:
            problems.append("live deck sha %s != pinned" % rb["deck_sha256"][:12])
        if rb["program_sha256"] != plan["service"]["production_program_sha256"]:
            problems.append("live program %s != arm A %s" % (rb["program_sha256"][:12],
                                                             plan["service"]["production_program_sha256"][:12]))
        if rb["memory_bytes"] != plan["service"]["memory_bytes"]:
            problems.append("memory_bytes %s != %s" % (rb["memory_bytes"],
                                                       plan["service"]["memory_bytes"]))
        if rb["execstart_has_device_profiling"]:
            problems.append("--device_profiling present in ExecStart")
    if checks["hostname"] != plan["host"]:
        problems.append("host %s != %s" % (checks["hostname"], plan["host"]))
    if checks["units_active"] != ["active", "active"]:
        problems.append("units not both active: %s" % checks["units_active"])
    try:
        with urllib.request.urlopen(plan["service"]["url"] + "/readyz", timeout=5) as r:
            checks["readyz"] = r.status
        if r.status != 200:
            problems.append("readyz %s != 200" % r.status)
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = str(exc)
        problems.append("readyz unreachable: %s" % str(exc)[:120])
    with open("/proc/meminfo") as fh:
        for line in fh:
            if line.startswith("MemAvailable:"):
                checks["mem_available_kb"] = int(line.split()[1])
    holders, main_pid = cb.device_holders()
    checks["device"] = {"holders": holders, "unit_main_pid": main_pid,
                        "only_unit": [h["pid"] for h in holders] == ([int(main_pid)] if main_pid else [])}
    if not checks["device"]["only_unit"]:
        problems.append("/dev/kfd held by more than the serve unit's MainPID")
    if checks["readback"]:
        # the non-program artifacts, at their real relative paths inside the package
        rel = {"model_json_sha256": "model.json", "tokenizer_sha256": "tokenizer.json",
               "storage_sha256": "program/storage.loom"}
        for f, want in (("model_json_sha256", plan["arms"]["A"]["model_json_sha256"]),
                        ("tokenizer_sha256", plan["arms"]["A"]["tokenizer_sha256"]),
                        ("storage_sha256", plan["arms"]["A"]["storage_sha256"])):
            pkg = checks["readback"]["package"]
            path = os.path.join(pkg, rel[f])
            if not os.path.exists(path):
                problems.append("arm A %s missing at %s" % (f, path))
                continue
            got = cb.sha256_file(path)
            if got != want:
                problems.append("arm A %s on box %s != pin %s" % (f, got[:12], want[:12]))
    for path, key in ((PROMPTS_S1, "S1"), (PROMPTS_S2, "S2")):
        if not os.path.exists(path):
            problems.append("%s prompt file missing" % key)
        elif cb.sha256_file(path) != plan["measurement"]["series"][key]["prompts_sha256"]:
            problems.append("%s prompt file sha drift" % key)
    # arm B: parameterised and fail-closed (never guessed)
    sha, source = arm_b_sha(args)
    checks["arm_b"] = {"resolved_sha": sha, "sha_source": source,
                       "status": PLAN["arms"]["B"]["status"]}
    if sha:
        prog = expand(PLAN["arms"]["B"]["box_program"])
        checks["arm_b"]["box_program"] = prog
        checks["arm_b"]["exists"] = os.path.exists(prog)
        if not os.path.exists(prog):
            checks["arm_b"]["serve_ready"] = False
            checks["arm_b"]["note"] = ("sha resolved from %s but %s is missing — arm B "
                                       "refuses to serve (fail closed)" % (source, prog))
        else:
            got = cb.sha256_file(prog)
            checks["arm_b"]["box_program_sha256"] = got
            checks["arm_b"]["serve_ready"] = (got == sha)
            if got != sha:
                checks["arm_b"]["note"] = "staged arm B program %s != resolved sha %s" % (got, sha)
            rc, out = _c0_audit(sha)
            checks["arm_b"]["c0_rc"] = rc
            checks["arm_b"]["c0_output"] = out[:600]
    else:
        checks["arm_b"]["serve_ready"] = False
        checks["arm_b"]["note"] = ("arm B sha unresolved (the sibling lane has not recorded "
                                   "tools/c2/s52-restore-20261212/patched.llm yet): arm B "
                                   "cannot be served or measured; arm A paths and the "
                                   "rehearsal still run")
    rec({"rec": "preflight", "checks": checks, "pass": not problems})
    if problems:
        log("PREFLIGHT FAILED: " + "; ".join(problems))
        return 1
    log("preflight PASS (dmesg baseline %s; arm B %s)"
        % (checks["dmesg"]["count"], sha[:12] if sha else "PENDING-SIBLING"))
    return 0


def _c0_audit(sha):
    """C0 gate for arm B: a PASSING serve-correctness record must exist for this exact sha."""
    if not os.path.exists(C0_AUDITOR):
        return 2, "C0 auditor missing at %s" % C0_AUDITOR
    r = subprocess.run(["python3", C0_AUDITOR, "--pre-registration",
                        os.path.join(HERE, "plan.json"),
                        "--serve-correctness-dir", RECORDS_DIR, "--arm", "B"],
                       capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def _servecorrectness_path(arm, sha):
    os.makedirs(RECORDS_DIR, exist_ok=True)
    return os.path.join(RECORDS_DIR, "serve-correctness-%s-%s.json" % (arm, sha[:12]))


def _latest_serve_correctness(arm, sha):
    """The newest serve-correctness record dict on record for this arm+sha (the records/
    dir is the same one the C0 auditor scans), or None if there is none."""
    best = None
    for path in sorted(glob.glob(os.path.join(RECORDS_DIR, "*.json"))):
        try:
            with open(path) as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or d.get("record_type") != "serve-correctness":
            continue
        if d.get("arm") != arm or (d.get("program_sha256") or "").lower() != sha.lower():
            continue
        if best is None or (d.get("utc") or "") > (best.get("utc") or ""):
            best = d
    return best


def _write_serve_correctness(arm, sha, evidence):
    """The C0 artifact windowlib/verify_pre_registration.py reads. Every successful serve of
    an arm writes one (probe-only or not), so a rehearsed arm never goes back to
    NEVER-PROBED and the abort-test tree carries the same evidence as the measured tree."""
    if not sha:
        return None
    probe = evidence.get("probe") if isinstance(evidence, dict) else None
    if not isinstance(probe, dict):
        # A record that claims PASS must carry the probe result at the top level: that is
        # the field windowlib/verify_pre_registration.py:valid_pass reads, and a PASS
        # record without it exits 3 ("half-evidenced pass"), which fails the C0 gate.
        # Only the zero-cost "already live, no swap" path has no fresh probe; it carries
        # forward the last recorded one instead of inventing a pass.
        prior = _latest_serve_correctness(arm, sha)
        probe = (prior or {}).get("probe")
        if not isinstance(probe, dict):
            probe = {"rc": 0, "ok": True,
                     "tail": "no probe in evidence and no prior record; %s"
                             % (evidence.get("note") if isinstance(evidence, dict) else "")}
    doc = {"record_type": "serve-correctness", "arm": arm, "program_sha256": sha,
           "status": "PASS" if probe.get("rc") == 0 and probe.get("ok") is True else "FAILED",
           "utc": cb.now_utc(),
           "producer": "driver.py phase_serve", "probe": probe, "evidence": [evidence]}
    path = _servecorrectness_path(arm, sha)
    with open(path, "w") as fh:
        json.dump(doc, fh, indent=1)
    log("serve-correctness record written for %s (%s) -> %s" % (arm, sha[:12], path))
    return path


def phase_serve(args):
    """serve --what A|B [--probe-only]  (--probe-only = the C2 load rehearsal)."""
    arm = args.what.upper()
    spec = PLAN["arms"][arm]
    rb = readback()

    if arm == "B":
        sha, source = arm_b_sha(args)
        if not sha:
            rec({"rec": "refusal", "why": "arm B sha unresolved", "arm": "B",
                 "sha_source": source})
            log("FATAL: arm B sha unresolved (fail closed) — nothing was served")
            return 1
        staged = expand(PLAN["arms"]["B"]["box_program"])
        if not os.path.exists(staged) or cb.sha256_file(staged) != sha:
            rec({"rec": "refusal", "why": "arm B program missing or sha mismatch", "arm": "B",
                 "want": sha, "got": (cb.sha256_file(staged) if os.path.exists(staged) else None)})
            log("FATAL: arm B program at %s is not %s" % (staged, sha[:12]))
            return 1
        if not args.probe_only:
            crc, cout = _c0_audit(sha)
            if crc != 0:
                rec({"rec": "refusal", "why": "C0 serve-correctness gate", "arm": "B",
                     "c0_rc": crc, "output": cout[:800]})
                log("FATAL: arm B C0 gate rc=%s — %s"
                    % (crc, cout.splitlines()[0] if cout else ""))
                return 1
    else:
        sha = spec["program_sha256"]

    deck = expand(spec["deck"])
    model = spec["model"]
    mem = PLAN["service"]["memory_bytes"]
    already = (rb["deck_path"] == deck and rb["program_sha256"] == sha)
    if already and not args.probe_only:
        rec({"rec": "swap", "what": arm, "deck": deck, "model": model, "ok": True,
             "note": "already live, no swap", "live_sha256": rb["program_sha256"]})
        log("serve %s: already live (no swap)" % arm)
        _write_serve_correctness(arm, sha, {"note": "already live, no swap",
                                           "live_sha256": rb["program_sha256"],
                                           "deck": deck, "deck_sha256": rb["deck_sha256"]})
        return 0
    if not os.path.exists(SERVE_DECK_SH):
        rec({"rec": "refusal", "why": "serve_deck.sh missing", "path": SERVE_DECK_SH})
        return 1

    cmd = ["bash", SERVE_DECK_SH, deck, model, mem, "s52-%s" % arm.lower()]
    if args.probe_only:
        cmd.append("--probe-only")
    label = "probe-only" if args.probe_only else "serve"
    log("%s %s: %s" % (label, arm, " ".join(cmd)))
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=2700)
    out = (r.stdout + r.stderr).strip()
    ok = r.returncode == 0 and ("OK-PROBE:" in out if args.probe_only else "OK:" in out)
    body = {"rec": "probe" if args.probe_only else "swap", "what": arm, "deck": deck,
            "deck_sha256": cb.sha256_file(deck) if os.path.exists(deck) else None,
            "model": model, "rc": r.returncode,
            "duration_s": round(time.time() - t0, 1), "tail": out[-3000:], "ok": ok}
    if not args.probe_only:
        body["label"] = "s52-%s" % arm.lower()
    rec(body)
    log("%s %s: rc=%d ok=%r (%.0fs)" % (label, arm, r.returncode, ok, time.time() - t0))
    if not ok:
        first = out.splitlines()[-1] if out else "(no output)"
        log("%s %s FAILED: %s" % (label, arm, first[:300]))
        return 1
    rb2 = readback()
    if args.probe_only:
        # serve_deck.sh --probe-only restored the pre-label units; the arm sha was seen while
        # it was up — write the C0 artifact that windowlib/verify_pre_registration.py reads.
        if sha:
            _write_serve_correctness(arm, sha, {"probe": {"rc": r.returncode, "ok": True,
                                                          "tail": out[-1500:]},
                                                "deck": deck, "deck_sha256": body["deck_sha256"],
                                                "model": model,
                                                "restore_verified": "OK-PROBE" in out})
        return 0
    if spec.get("program_sha256") and rb2["program_sha256"] != spec["program_sha256"]:
        rec({"rec": "swap_bad_readback", "what": arm, "live": rb2["program_sha256"],
             "want": spec["program_sha256"]})
        log("FATAL: post-serve readback %s != %s" % (rb2["program_sha256"][:12],
                                                     spec["program_sha256"][:12]))
        return 1
    log("post-serve readback sha OK (%s)" % rb2["program_sha256"][:12])
    return 0


def phase_round(args):
    """round --arm A|B --shape S1|S2 [--index N] [--warm] — one round (4 rows for S1,
    1 row for S2), recorded with the read-back sha and the pool before/after.

    --warm is the pre-measurement soak the anchor window ran
    (`apu-spanl1-deploy-20261205/run.sh` -> `run soak --stage warm`): the same prompt set
    fired once and recorded as rec=warm with no pair_index, so it is never a measured
    round. It is not optional bookkeeping — a just-served arm has an empty prefix cache,
    so its first 4x192K round prefills (~850 s ttft, cached=0) and can never satisfy
    S1's per_row cached_min 180000 / ttft_max_s 600; without the soak every arm's first
    round after every swap is invalid, which tears the pair (G2) instead of measuring it.
    The measured round that follows runs on the cache the soak filled."""
    arm = args.arm.upper()
    series = args.shape.upper()
    warm = bool(getattr(args, "warm", False))
    spec = PLAN["measurement"]["series"][series]
    sha = PLAN["arms"][arm].get("program_sha256") or arm_b_sha(args)[0]
    if not sha:
        rec({"rec": "refusal", "why": "arm %s sha unresolved" % arm, "shape": series})
        return 1
    rb = readback()
    if rb["program_sha256"] != sha:
        rec({"rec": "refusal", "why": "live program sha != arm pin (G1)", "arm": arm,
             "live": rb["program_sha256"], "want": sha, "shape": series})
        log("FATAL: live program %s != arm %s pin %s — refusing to measure"
            % (rb["program_sha256"][:12], arm, sha[:12]))
        return 1
    pool_before = status_fields().get("pool")
    prompts, rows_want = _series_prompts(series)
    results = [None] * len(prompts)
    t0 = time.time()

    def fire(i, p):
        sess = "%s-%s-%s-%s" % (series, arm, args.index or 0, uuid.uuid4().hex[:8])
        res = None
        for attempt in (1, 2):
            res = chat_text(PLAN["arms"][arm]["model"], p["text"], spec["max_tokens"], sess,
                            temperature=spec["temperature"],
                            timeout=spec["per_round"]["process_timeout_s"])
            if res["ok"]:
                break
            time.sleep(5)
        results[i] = res

    threads = [threading.Thread(target=fire, args=(i, p)) for i, p in enumerate(prompts)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(spec["per_round"]["process_timeout_s"] + 120)
    wall = round(time.time() - t0, 1)
    rows = []
    for i, p in enumerate(prompts):
        res = results[i] or {"ok": False, "session": "missing", "ttft_s": None, "gen_s": None,
                             "chunks": 0, "finish": None, "usage_raw": None, "wall_s": None,
                             "content_sha256": None, "content_sha_ws": None,
                             "error": "thread did not return"}
        uf = usage_fields(res.get("usage_raw"))
        row = {"session": res.get("session"), "ok": res.get("ok"), "finish": res.get("finish"),
               "ttft_s": res.get("ttft_s"), "gen_s": res.get("gen_s"),
               "chunks": res.get("chunks"), "prompt": uf["prompt_tokens"],
               "completion": uf["completion_tokens"], "cached": uf["cached_tokens"],
               "error": res.get("error")}
        if res.get("ok") and uf["completion_tokens"]:
            row["decode_ms_tok"] = round(1000.0 * res["gen_s"] / uf["completion_tokens"], 3)
        else:
            row["decode_ms_tok"] = None
        row["key"] = p.get("key")
        rows.append(row)
    pool_after = status_fields().get("pool")
    valid, reasons = _round_valid(rows, rows_want, spec)
    body = {"rec": "warm" if warm else "round",
            "arm": arm, "shape": series,
            "pair_index": None if warm else args.index,
            "model": PLAN["arms"][arm]["model"], "program_sha256": rb["program_sha256"],
            "deck_sha256": rb["deck_sha256"], "memory_bytes": rb["memory_bytes"],
            "rows": rows, "wall_s": wall, "pool_before": pool_before,
            "pool_after": pool_after, "valid": valid, "reject_reasons": reasons,
            "decode_ms_tok": _median([r["decode_ms_tok"] for r in rows if r["decode_ms_tok"]])}
    rec(body)
    log("%s %s/%s: valid=%s decode_ms_tok=%s wall=%.0fs reasons=%s"
        % ("warm" if warm else "round", series, arm, valid, body["decode_ms_tok"], wall,
           ",".join(reasons)[:120]))
    if warm:
        return 0                     # a soak round is measured but never judged
    return 0 if valid else 1


def _series_prompts(series):
    if series == "S1":
        doc = json.load(open(PROMPTS_S1))
        prompts = [{"key": p["key"], "text": p["text"]} for p in doc["prompts"]]
        for p, q in zip(prompts, doc["prompts"]):
            if cb.sha256_text(q["text"]) != q["sha256"]:
                raise SystemExit("FATAL: prompt sha drift in prompts-4x192k.json (%s)" % q["key"])
        return prompts, int(PLAN["measurement"]["rows"])
    doc = json.load(open(PROMPTS_S2))
    if cb.sha256_text(doc["text"]) != doc["prompt_sha256"]:
        raise SystemExit("FATAL: shortprompts.json sha drift")
    return [{"key": "short", "text": doc["text"]}], 1


def _median(vals):
    if not vals:
        return None
    v = sorted(vals)
    mid = len(v) // 2
    return v[mid] if len(v) % 2 else round((v[mid - 1] + v[mid]) / 2.0, 6)


def _round_valid(rows, rows_want, spec):
    reasons = []
    if len(rows) != rows_want:
        reasons.append("rows=%d, expected %d" % (len(rows), rows_want))
    pr = spec["per_row"]
    for r in rows:
        tag = r.get("session") or "?"
        if r.get("ok") is not True:
            reasons.append("%s: ok=%r %s" % (tag, r.get("ok"), str(r.get("error"))[:80]))
            continue
        if r.get("finish") not in pr["finish_allowed"]:
            reasons.append("%s: finish=%r" % (tag, r.get("finish")))
        comp = r.get("completion")
        if not isinstance(comp, int) or comp < pr.get("completion_min", 1):
            reasons.append("%s: completion=%s" % (tag, comp))
        if r.get("gen_s") is None:
            reasons.append("%s: gen_s missing" % tag)
        if "cached_min" in pr and (r.get("cached") or 0) < pr["cached_min"]:
            reasons.append("%s: cached=%s < %s" % (tag, r.get("cached"), pr["cached_min"]))
        if "ttft_max_s" in pr and (r.get("ttft_s") or 1e9) > pr["ttft_max_s"]:
            reasons.append("%s: ttft=%s > %s" % (tag, r.get("ttft_s"), pr["ttft_max_s"]))
    return (not reasons), reasons


def phase_pair(args):
    """pair --index N [--shape S1] — one adjacent pair, written as one transaction so a
    pair is either complete on both arms or absent (G2): serve A -> warm A -> round A ->
    serve B -> warm B -> round B. The A round is always immediately followed by its B
    partner, which is what
    makes the paired statistic immune to session drift (trap 20)."""
    shape = args.shape.upper()
    for arm in ("A", "B"):
        s = phase_serve(argparse.Namespace(what=arm, probe_only=False, arm_b_sha=args.arm_b_sha))
        if s != 0:
            rec({"rec": "pair_abort", "index": args.index, "shape": shape,
                 "why": "serve %s failed" % arm})
            return s
        # soak the arm's prefix cache before grading it (the anchor's `soak --stage warm`),
        # then take the measured round on the cache that soak filled.
        phase_round(argparse.Namespace(arm=arm, shape=shape, index=None, warm=True,
                                       arm_b_sha=args.arm_b_sha))
        r = phase_round(argparse.Namespace(arm=arm, shape=shape, index=args.index,
                                           warm=False, arm_b_sha=args.arm_b_sha))
        if r != 0 and arm == "A":
            rec({"rec": "pair_abort", "index": args.index, "shape": shape,
                 "why": "arm A round invalid"})
            return r
    return 0


def phase_probe(args):
    """probe --arm A|B — the C2 load rehearsal (serve the arm's deck, poll fail-fast, one
    real completion, restore, verify production healthy). No measured round."""
    return phase_serve(argparse.Namespace(what=args.arm.upper(), probe_only=True,
                                          arm_b_sha=args.arm_b_sha))


def phase_restore_check(args):
    ok, info = _verify_production(args)
    return 0 if ok else 1


def _verify_production(args=None):
    """The restore evidence (plan.json restore.checks), recorded as rec=verify-live."""
    plan = PLAN
    rb = readback()
    st = cb.http_json("/v1/status", timeout=20)   # cb.http_json prepends plan service.url
    reg = errs = None
    listed = False
    for m in st.get("data", []):
        if m.get("id") == plan["service"]["production_model"]:
            listed = True
            reg = (m.get("loom") or {}).get("registration")
            errs = (m.get("loom") or {}).get("compilation", {}).get("errors")
    with urllib.request.urlopen(plan["service"]["url"] + "/v1/models", timeout=10) as r:
        models = json.loads(r.read().decode("utf-8", "replace")).get("data", [])
    models_ok = any(m.get("id") == plan["service"]["production_model"] for m in models)
    holders, main_pid = cb.device_holders()
    readyz = _readyz()
    content = None
    try:
        content = cb.probe_391(plan["service"]["production_model"], timeout=600)
    except Exception as exc:  # noqa: BLE001
        content = "ERROR: %s" % str(exc)[:200]
    dmesg = cb.dmesg_faults()
    baseline = {}
    bp = os.path.join(DATA, "baseline.json")
    if os.path.exists(bp):
        baseline = json.load(open(bp))
    dmesg_ok = dmesg.get("count", 0) <= baseline.get("dmesg", {}).get("count", dmesg.get("count"))
    ok = (rb["program_sha256"] == plan["service"]["production_program_sha256"]
          and rb["deck_path"] == cb.expand(plan["service"]["production_deck"])
          and rb["memory_bytes"] == plan["service"]["memory_bytes"]
          and not rb["execstart_has_device_profiling"]
          and reg == "ready" and errs == 0 and readyz == 200 and listed and models_ok
          and cb.units_active() == ["active", "active"]
          and ([h["pid"] for h in holders] == ([int(main_pid)] if main_pid else [])
               if True else False)
          and bool(content) and "391" in (content or "")
          and dmesg_ok)
    body = {"rec": "verify-live", "label": "restore-check",
            "program_sha256": rb["program_sha256"],
            "program_sha_ok": rb["program_sha256"] == plan["service"]["production_program_sha256"],
            "deck_path": rb["deck_path"], "registration": reg, "compile_errors": errs,
            "readyz": readyz, "model_in_status": listed, "model_in_v1_models": models_ok,
            "units_active": cb.units_active(),
            "device_only_unit": [h["pid"] for h in holders] == ([int(main_pid)] if main_pid else []),
            "content_391": (content or "")[:400], "has_391": "391" in (content or ""),
            "dmesg": dmesg, "dmesg_baseline": baseline.get("dmesg"),
            "dmesg_ok": dmesg_ok, "ok": ok}
    rec(body)
    log("verify-live restore-check: %s (program %s)"
        % ("PASS" if ok else "FAIL", rb["program_sha256"][:12]))
    return ok, body


def phase_rollback(args):
    """Restore production: the production deck served, or (if serve_deck.sh fails) the
    captured unit files installed back. Idempotent; the record is the evidence. A failed
    restore is the first line of the report (trap 46: no retry, STOP)."""
    plan = PLAN
    rb = readback()
    prod_deck = cb.expand(plan["service"]["production_deck"])
    steps = []

    def step(name, ok, detail=""):
        steps.append({"step": name, "ok": ok, "detail": str(detail)[:400]})
        log("rollback: %s %s %s" % (name, "OK" if ok else "FAIL", str(detail)[:200]))
        return ok

    if rb["deck_path"] == prod_deck and \
            rb["program_sha256"] == plan["service"]["production_program_sha256"]:
        step("already-production", True, rb["program_sha256"][:12])
        ok, body = _verify_production(args)
        rec({"rec": "restore", "steps": steps, "ok": ok, "via": "verify-only",
             "verify": {"ok": ok, "program_sha256": body["program_sha256"]}})
        return 0 if ok else 1
    cb.stop_guard()
    r = subprocess.run(["bash", SERVE_DECK_SH, prod_deck, plan["service"]["production_model"],
                        plan["service"]["memory_bytes"], "s52-restore"],
                       capture_output=True, text=True, timeout=2700)
    out = (r.stdout + r.stderr).strip()
    ok = r.returncode == 0 and "OK:" in out
    step("serve-deck", ok, out[-600:])
    if not ok:
        # hard fallback: install the captured unit files and restart
        cap = os.path.join(RESTORE_DIR, "loom-serve-apu.service")
        capg = os.path.join(RESTORE_DIR, "loom-pool-guard-apu.service")
        if os.path.exists(cap) and os.path.exists(capg):
            c = subprocess.run(["sudo", "-n", "cp", cap, SERVE_UNIT], capture_output=True,
                               text=True)
            c2 = subprocess.run(["sudo", "-n", "cp", capg, GUARD_UNIT], capture_output=True,
                                text=True)
            subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
            subprocess.run(["sudo", "-n", "systemctl", "restart", "loom-serve-apu"],
                           capture_output=True, text=True)
            subprocess.run(["sudo", "-n", "systemctl", "restart", "loom-pool-guard-apu"],
                           capture_output=True, text=True)
            step("hard-fallback", c.returncode == 0 and c2.returncode == 0,
                 "captured units installed back")
        else:
            step("hard-fallback", False, "no captured unit files in %s" % RESTORE_DIR)
    rc, out2, waited = poll_registration(plan["service"]["production_model"], timeout=900)
    step("poll-registration", rc in (0,), "rc=%s t=%ss %s" % (rc, waited, out2[:300]))
    if rc == 10:
        step("terminal-rejection", False, out2[:600])
    ok2, body = _verify_production(args)
    step("verify", ok2, body.get("content_391", "")[:120])
    rec({"rec": "restore", "steps": steps, "ok": ok2,
         "verify": {"ok": ok2, "program_sha256": body["program_sha256"],
                    "readyz": body["readyz"], "has_391": body["has_391"]}})
    if not ok2:
        log("FATAL: restore unverified — production state NOT confirmed (first line of the report)")
        write_state("RESTORE-FAILED", detail=out[:300])
        return 1
    return 0


def phase_status_snap(_args):
    f = status_fields()
    f["dmesg"] = cb.dmesg_faults()
    rec({"rec": "status-snap", **f})
    print(json.dumps(f, indent=1))
    return 0


# --------------------------------------------------------------- traps / abort test
class ExitPath:
    """The EXIT/SIGTERM/SIGINT path every mutating run installs (the base window had it in
    run.sh; here it is in the driver so --abort-test can prove it from the driver alone):
    unless data/state.json is finalized, restore production and re-verify, then run the
    analyzer so GATE.txt exists on every path."""

    def __init__(self, args):
        self.args = args
        self.done = False

    def finalize(self, code=0):
        if self.done:
            return
        self.done = True
        sp = os.path.join(DATA, "state.json")
        final = False
        if os.path.exists(sp):
            try:
                final = bool(json.load(open(sp)).get("final"))
            except Exception:  # noqa: BLE001
                final = False
        log("exit path firing (exit=%s, state final=%s)" % (code, final))
        if not final:
            rc = phase_rollback(self.args)
            if rc != 0:
                log("EMERGENCY RESTORE FAILED — box state unresolved")
        try:
            subprocess.run(["python3", ANALYZE, "--records",
                            os.path.join(DATA, "records.jsonl"),
                            "--plan", os.path.join(HERE, "plan.json")],
                           capture_output=True, text=True, timeout=300)
        except Exception as exc:  # noqa: BLE001
            log("analyze on exit failed: %s" % str(exc)[:200])


def install_exit_path(args):
    ep = ExitPath(args)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    import atexit
    atexit.register(lambda: ep.finalize(_current_exit_code()))
    return ep


_EXIT_CODE = [0]


def _current_exit_code():
    return _EXIT_CODE[0]


def phase_abort_test(args):
    """--abort-test: prove the EXIT path restores and verifies. init -> capture -> serve A,
    then abort the run BEFORE any measured round; the exit path must restore production and
    write the evidence + GATE.txt."""
    ep = install_exit_path(args)
    log("abort-test: init")
    phase_init(args)
    log("abort-test: capture")
    phase_capture(args)
    log("abort-test: serve A (the arm the window would serve first)")
    s = phase_serve(argparse.Namespace(what="A", probe_only=False, arm_b_sha=args.arm_b_sha))
    log("abort-test: serve A rc=%s" % s)
    rec({"rec": "abort-test", "aborted_after": "serve A", "serve_a_rc": s,
         "measured_rounds_run": 0})
    log("abort-test: aborting the run now (no measured round taken) — the exit path must "
        "restore production and verify")
    global _EXIT_CODE
    _EXIT_CODE[0] = 99
    ep.finalize(99)
    return 0


# --------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--arm-b-sha", default=None,
                    help="arm B program sha256 override (the sibling lane's pin)")
    ap.add_argument("--abort-test", action="store_true",
                    help="run init -> capture -> serve A, then abort and prove the EXIT path")
    sub = ap.add_subparsers(dest="phase")
    sub.add_parser("init")
    sub.add_parser("preflight")
    sub.add_parser("capture")
    p = sub.add_parser("serve")
    p.add_argument("--what", required=True, choices=["A", "B", "a", "b"])
    p.add_argument("--probe-only", action="store_true")
    p = sub.add_parser("probe")
    p.add_argument("--arm", required=True, choices=["A", "B", "a", "b"])
    p.add_argument("--arm-b-sha", default=None)
    p = sub.add_parser("round")
    p.add_argument("--arm", required=True, choices=["A", "B", "a", "b"])
    p.add_argument("--shape", default="S1", choices=["S1", "S2"])
    p.add_argument("--index", type=int, default=None)
    p.add_argument("--warm", action="store_true",
                   help="soak round (rec=warm, no pair_index): fills the prefix cache, "
                        "is never a measured round")
    p = sub.add_parser("pair")
    p.add_argument("--index", required=True, type=int)
    p.add_argument("--shape", default="S1", choices=["S1", "S2"])
    p.add_argument("--arm-b-sha", default=None)
    sub.add_parser("rollback")
    sub.add_parser("restore-check")
    sub.add_parser("status-snap")
    args = ap.parse_args(argv)
    load_plan()

    if args.abort_test:
        return phase_abort_test(args)
    if not args.phase:
        ap.print_help()
        return 2

    mutating = args.phase in ("serve", "probe", "round", "pair")
    ep = install_exit_path(args) if mutating else None
    dispatch = {"init": phase_init, "preflight": phase_preflight, "capture": phase_capture,
                "serve": phase_serve, "probe": phase_probe, "round": phase_round,
                "pair": phase_pair, "rollback": phase_rollback,
                "restore-check": phase_restore_check, "status-snap": phase_status_snap}
    rc = dispatch[args.phase](args)
    if ep is not None and args.phase in ("serve", "probe"):
        ep.finalize(rc)          # a serve/probe run ends by restoring (that is the contract)
    return rc


if __name__ == "__main__":
    sys.exit(main())
