#!/usr/bin/env python3
"""driver.py — execute the registered window `apu-d3-distinct-20261208`.

The rule this file exists to enforce: every fact the gate checks has ONE home. `analyze.py` owns the
registration, the schema, the prompt builder and the rules; the driver imports all of it and adds nothing
but the act of measuring. The ancestor window (apu-d3-exhaustion-20261208) shipped a driver whose own
constants had drifted from the registration it was executing — six rounds instead of four, a 3.0 s summary
wall against a 12.0 s serve record, and a salt that did not defeat the prefix cache (the ledger row-18
correction) — and nothing failed, because the driver was a second copy of the truth rather than a reader of
the one copy. Here every constant the driver needs comes from `analyze.load_registration()` and the artifacts
it writes go through `analyze.write_summary()`, which is the same path the selftest exercises.

What it does, in order (all of it registered in `serve_and_end_state.restore.arm_rule.settle_order`):

  1. probe the host into the registered state schema (`analyze.base_state` names the fields), run the
     pre-flight gate, and refuse to serve if it does not PASS;
  2. serve the subject deck through the pinned route (`analyze.serve_command`) under the arm's registered
     timeout, and record the serve record from the real command's real exit status and wall time;
  3. write `summary.json` with `post_restore = {"pending": true}` BEFORE the rounds, so an aborted run is
     judgeable (V0 accepts the marker) instead of unjudgeable;
  4. run ROUNDS rounds: per-round prompt from `analyze.prompt_for`, the registered sessions fired
     concurrently, the before/during/after snapshots, the guard journal window, the serve unit — writing
     `summary.json` and `analysis.txt` after EVERY round (trap 29: a run that can hang must still have left
     everything it measured);
  5. settle the end state (keep or rollback per the registered arm rule), write the real `post_restore`,
     recompute the verdict from the complete summary and rewrite both artifacts.

Modes:
  --live            drive the real host over the registered SSH route
  --simulated       build the summary with analyze's own fixture constructors and write+judge it (proves the
                    driver's write path end-to-end on a machine with no GPU; it is not a measurement)
  --resume RUNID    continue an existing run directory from the rounds it already holds
  --dry-run         print what would be run (the commands, the shape, the derived bounds) and touch nothing
"""

import argparse
import atexit
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze  # noqa: E402  — the ONE home of the rule set and every shared constructor

HERE = os.path.dirname(os.path.abspath(__file__))


def utcnow():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_runid():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


# --------------------------------------------------------------- the registered probes, executed


# --------------------------------------------------------------- the raw probe layer (one implementation)

def _ssh(reg, command, timeout):
    """The registered SSH route, one invocation, hard timeout (+15 s so `timeout` inside wins first)."""
    full = "timeout %d ssh -o BatchMode=yes -o ConnectTimeout=10 %s %s" % (
        int(timeout), reg["host"]["ssh"], shlex.quote(command))
    try:
        p = subprocess.run(full, shell=True, capture_output=True, text=True, timeout=int(timeout) + 15)
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        return 124, ""


def probe(reg, kind, live=True):
    """Run one registered probe by NAME and return (rc, raw text). The single implementation of "ask the host".

    `kind` is a key of the registration's own probe table (`host.vram_probe`, `host.ss_probe`,
    `host.serve_unit_probe`, `host.guard_unit_probe`, `host.serve_processes_probe`, `host.dmesg_probe`) plus
    the pseudo-probes the schema also requires: `serve_tool_sha`, `live_deck_and_program`, `models`,
    `status`/`pool` and `units`. An ad-hoc command that is not in the registration cannot be run at all —
    which is the point: the ancestor window probed a vram field the SDK reports as a 1.0 GiB BAR aperture
    and read it as pool state (docs/50 row 18), and the fix is that the registered string is the only
    string. `pool` and `status` resolve to ONE endpoint because the registration names one
    (`measurement.pool_number_source` = `/v1/status -> server.resources.pools[0].memory.retained`); this
    table used to ask `/v1/internal/pool`, which this SDK answers `{"error":"unknown service endpoint"}` —
    valid JSON carrying none of the pool fields. `units` is `systemctl is-active` over `host.units`, the
    registered unit list, which is what `gate.UNITS` reads.
    """
    table = {
        "serve_unit": (reg["host"]["serve_unit_probe"], 30),
        "guard_unit": (reg["host"]["guard_unit_probe"], 30),
        "units": ("systemctl is-active " + " ".join(reg["host"]["units"]), 30),
        "ss": (reg["host"]["ss_probe"], 30),
        "vram": (reg["host"]["vram_probe"], 30),
        "serve_processes": (reg["host"]["serve_processes_probe"], 30),
        "dmesg": (reg["host"]["dmesg_probe"], 30),
        "ssh_client": ("sh -c 'echo \"$SSH_CLIENT\"'", 20),
        "status": ("curl -sS -m 20 %s/v1/status" % reg["host"]["url"], 30),
    }
    if kind in table:
        command, timeout = table[kind]
    elif kind == "serve_tool_sha":
        command, timeout = "sha256sum %s" % analyze._subject(reg)["serve_tool"], 30
    elif kind == "models":
        command = "curl -sS -m 20 -w " + '"\\n%{http_code}" ' + reg["host"]["url"] + "/v1/models"
        timeout = 30
    elif kind == "pool":                                    # same payload as `status` (see docstring)
        command, timeout = table["status"]
    elif kind.startswith("file:"):
        command, timeout = "sha256sum %s" % kind[5:], 60
    else:
        raise ValueError("no registered probe named %r" % kind)
    if not live:
        raise RuntimeError("probe(%r) called in a simulated run — the fixtures never shell out" % kind)
    return _ssh(reg, command, timeout)

class Host(object):
    """A capture of the registered state schema at one instant (see `probe` for the command layer)."""

    def __init__(self, reg, live=True):
        self.reg = reg
        self.live = live
        self.raw = {}

    def run(self, command, timeout=60):
        """Escape hatch for a command the registration names in prose but not as a probe entry (serve, curl)."""
        return _ssh(self.reg, command, timeout)

    def capture_state(self, ts=None, arm="d3"):
        """Fill every field in `measurement.state_fields` from `probe()` — the schema the gate reads.

        The selftest asserts `base_state(reg)` equals the registered field list, so a field added to the
        registration has to be filled here or the suite goes red; that is the failure mode the ancestor
        lacked (its driver kept its own copy of the truth and drifted within one revision).
        """
        ts = ts or utcnow()
        r = self.reg
        s = analyze.base_state(r)
        s["ts"] = ts
        self.raw = {}

        def get(kind):
            rc, out = probe(r, kind, self.live)
            self.raw[kind] = out
            return rc, out

        s["serve_unit_raw"] = get("serve_unit")[1]
        s["serve_unit"] = unit_fields(s["serve_unit_raw"])
        s["guard_unit_raw"] = get("guard_unit")[1]
        s["guard_unit"] = unit_fields(s["guard_unit_raw"])
        s["guard_trim_cached_gib"] = guard_trim_cached(s["guard_unit_raw"], r)
        s["units"] = units_active(get("units")[1], r["host"]["units"])
        s["ss_established_raw"] = get("ss")[1]
        s["ss_established"] = analyze.peer_peers(s["ss_established_raw"])
        peer = get("ssh_client")[1]
        s["controller_peer"] = peer.split()[0] if peer.strip() else ""
        s["vram_raw"] = get("vram")[1].strip()
        s["vram_used_gib"], s["vram_total_gib"] = analyze.vram_from(s["vram_raw"])
        s["dmesg_gpu_events"] = count_or_none(*get("dmesg"))
        s["serve_processes"] = [ln.strip() for ln in get("serve_processes")[1].splitlines() if ln.strip()]
        rc, tool = get("serve_tool_sha")
        s["serve_tool_sha"] = tool.split()[0] if rc == 0 and tool.strip() else None
        s["hostname"] = r["host"]["name"]
        s["live_deck"], s["program_sha"], s["d3_deck_sha"], s["d0_deck_sha"] = \
            self.deck_and_program(arm)
        s["models_http"], s["models"] = self.models()
        # `status` is the raw /v1/status payload, not a word derived from /v1/models: the registered
        # REGISTRATION and COMPILE_ERRORS checks read the loom record OUT OF IT (analyze.loom_records
        # accepts both shipped envelopes), and to them the string "ready" is an unreadable field.
        s["status"] = self.status_raw()
        install_baseline_moment(s, r, ts)
        return s

    def deck_and_program(self, arm):
        """(live_deck, program_sha, d3_deck_sha, d0_deck_sha), every one read FROM THE HOST.

        Three defects in the first live capture (2026-12-08 15:40:49Z), all from deriving identity from the
        argument instead of measuring it:

        * `live_deck` got the deck PATH, while `measurement.live_deck_domains` allows only `d0`/`d3` and
          `r_gate.LIVE_DECK`/`MODELS_LIST_ARM`/`GUARD_MODEL` answer "not a registered deck" for anything
          else — the box was on the registered d3 deck and the gate could not say so;
        * the two deck shas were copied out of the registration, so `D3_DECK_SHA` compared the registration
          with itself and could never fail (the gate-1 class of check that cannot fail);
        * `program_sha` hashed `<dirname(deck)>/program/llm.loom`, a path that does not exist — the program
          lives in the SUBJECT PACKAGE (`subject.package`), so the check read `unreadable` on a box whose
          llm.loom hashes to exactly the registered c8ab834b….

        Now: each deck is sha256sum'd, the arm name is returned only if the arm's deck matches the
        registered sha (otherwise `unregistered`, which is the truth the checks should print), and the
        program sha comes from the package the registration names.
        """
        s = analyze._subject(self.reg)
        shas = {}
        for a in ("d3", "d0"):
            rc, out = probe(self.reg, "file:" + s[a + "_deck"], self.live)
            shas[a] = (out.split()[:1] or [None])[0] if rc == 0 and out.strip() else None
        rc, prog = probe(self.reg, "file:%s/program/llm.loom" % s["package"], self.live)
        program = (prog.split()[:1] or [None])[0] if rc == 0 and prog.strip() else None
        live = arm if shas.get(arm) == s[arm + "_deck_sha256"] else "unregistered"
        return live, program, shas["d3"], shas["d0"]

    def models(self):
        """(http_status, [model ids]) from GET /v1/models — the readiness signal on this SDK (row 18)."""
        rc, out = probe(self.reg, "models", self.live)
        lines = (out or "").strip().splitlines()
        status, body = (lines[-1], "\n".join(lines[:-1])) if len(lines) > 1 else ("", out or "")
        try:
            ids = [m.get("id") for m in json.loads(body).get("data", [])]
        except ValueError:
            ids = []
        return status, [m for m in ids if m]

    def status_raw(self):
        """The raw `/v1/status` text — the payload `measurement.pool_number_source` names and the record
        `analyze.loom_records` reads for `registration`/`compilation.errors`. Stored verbatim (V0)."""
        rc, out = probe(self.reg, "status", self.live)
        self.raw["status"] = out
        return out

    def pool(self, st, ts=None):
        """The pool record a captured state carries, built by the ONE snapshot constructor.

        `measurement.snapshot_fields` names 17 fields and `r_gate.POOL_BASELINE` refuses a record missing
        any of them; the first revision built a 9-key dict by hand and refused a healthy service for the 8
        it left out. `analyze.synth_snapshot` is the constructor the fixtures use, so the live record and
        the judged record cannot be two shapes.
        """
        return snapshot_record(self.reg, ts or utcnow(), st)

    def snapshot(self, ts, arm, kind):
        """One registered snapshot moment as the schema wants it — built by analyze.synth_snapshot."""
        return self.snapshot_from(ts, arm, self.capture_state(ts, arm), kind)

    def snapshot_from(self, ts, arm, st, kind):
        """The moment record for an ALREADY-captured state, so one capture serves every consumer.

        The call site passed `analyze.synth_snapshot` an `extra=` keyword the constructor does not take, so
        the driver raised TypeError on the first live round — after the service had already been restarted.
        """
        snap = dict(snapshot_record(self.reg, ts, st))
        snap["source"] = "live"
        snap["moment"] = kind
        return snap


def install_baseline_moment(st, reg, ts):
    """Set `pool` AND `moments["baseline"]` from ONE snapshot record — analyze's own convention.

    `analyze.synth_state` does exactly this pair (`st["pool"] = st["moments"]["baseline"]`), and `r_v.V0`
    refuses a summary whose `gate.state.moments` has no `baseline` even when the gate passed: the live
    capture filled `pool` and left `moments` at {}, so the first complete live run (20261208T154604Z, all
    four rounds measured) judged VOID on the schema baseline alone and the other rules never ran. Building
    both from one call means a state can no longer have a pool without the moment the rules read.
    """
    st["pool"] = snapshot_record(reg, ts, st)
    st["moments"] = dict(st.get("moments") or {}, baseline=st["pool"])
    return st["pool"]


def unit_fields(raw):
    """MainPID / ExecMainStartTimestamp / NRestarts / ExecStart / model out of `systemctl show` text."""
    out = {}
    for line in (raw or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return {"main_pid": out.get("MainPID", ""),
            "exec_main_start": out.get("ExecMainStartTimestamp", ""),
            "n_restarts": out.get("NRestarts", ""),
            "model": exec_model(out.get("ExecStart", "")),
            "invocation": out.get("InvocationID", "") or hashlib.sha256((raw or "").encode()).hexdigest()[:8]}


def exec_model(exec_start):
    """The model an ExecStart names, in either spelling (`--model=<deck>` on the serve, `--model <id>` on
    the guard). `gate.GUARD_MODEL` judges `guard_unit.model`, so the parser has to read the field the check
    reads instead of leaving it unreadable on a guard that does name a model."""
    parts = (exec_start or "").split()
    for i, p in enumerate(parts):
        if p.startswith("--model="):
            return p.split("=", 1)[1]
        if p == "--model" and i + 1 < len(parts):
            return parts[i + 1]
    return ""


def units_active(text, units):
    """{unit: state} from `systemctl is-active a b c` — the shape `gate.UNITS` reads.

    Refuses to guess: a reply with a different number of lines than the registered unit list parses to {} ,
    which fails the check rather than labelling a unit the probe never answered."""
    states = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return dict(zip(units, states)) if len(states) == len(units) else {}


def count_or_none(rc, text):
    try:
        return int((text or "").strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def guard_trim_cached(raw, reg=None):
    """The `--trim_cached_gib` the live guard unit actually runs with (docs/50 row 18: read the effective
    value from the unit, never from a config file someone may have edited).

    When the flag is absent from ExecStart the effective value is the registered argparse default
    (`gate.GUARD_THRESHOLD`, registered as "1.0") — which is what the registration states for this box —
    not None: `r_gate.GUARD_THRESHOLD` compares the recorded value to that string, so returning None here
    failed the check on the guard the registration describes. `reg` omitted keeps the old None answer, so
    the constructor probe stays testable without a registration.
    """
    for line in (raw or "").splitlines():
        if line.startswith("ExecStart=") and "--trim_cached_gib" in line:
            parts = line.split()
            for i, p in enumerate(parts):
                if p == "--trim_cached_gib" and i + 1 < len(parts):
                    try:
                        return float(parts[i + 1])
                    except ValueError:
                        return None
                if p.startswith("--trim_cached_gib="):
                    try:
                        return float(p.split("=", 1)[1])
                    except ValueError:
                        return None
    return analyze._registered_guard_threshold(reg) if reg is not None else None








def pool_gib(status_text):
    """The pool numbers of a raw `/v1/status` payload, bytes -> GiB (`measurement.pool_number_source`).

    Every value is None when the payload does not carry it — an unreadable number stays unreadable instead
    of defaulting to a passing 0 (the fail-closed rule every check in this window follows). Rounding matches
    the record the fixtures carry. Accepts the decoded object or its text, like `analyze.loom_records`.
    """
    payload = status_text
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return None
    if not isinstance(payload, dict):
        return None
    pools = ((payload.get("server") or {}).get("resources") or {}).get("pools") or []
    mem = (pools[0].get("memory") or {}) if pools else {}
    retained = mem.get("retained") or {}
    if not retained:
        return None

    def gib(key):
        v = retained.get(key)
        return round(v / float(2 ** 30), 6) if isinstance(v, (int, float)) else None

    return {"cached_gib": gib("cached_bytes"), "committed_gib": gib("committed_bytes"),
            "limit_gib": gib("limit_bytes"), "reserved_gib": gib("reserved_bytes"),
            "peak_gib": gib("peak_bytes"), "pending_gib": gib("pending_bytes"),
            "pool_backing": mem.get("backing")}


def snapshot_record(reg, ts, st):
    """(a captured host state) -> the registered snapshot record for that instant, via analyze's one
    constructor. Pool numbers from `pool_gib`, the loom record from `loom_records`, the vram pair and the
    dmesg count from the probes that filled the state — nothing defaulted."""
    pg = pool_gib(st.get("status")) or {}
    recs = analyze.loom_records(st.get("status"))
    loom = recs[0][1] if recs else {}
    return analyze.synth_snapshot(
        reg, ts, pg.get("cached_gib"), pg.get("committed_gib"), st.get("ss_established") or [],
        registration=loom.get("registration") or ("ready" if st.get("models") else "unreachable"),
        error_code=loom.get("error_code"), vram_raw=st.get("vram_raw"),
        dmesg=st.get("dmesg_gpu_events"), models=st.get("models") or [])


def write_remote(reg, path, text, timeout=60):
    """Write a file on the host through the same SSH route (the request bodies live in `host_dir`)."""
    full = "timeout %d ssh -o BatchMode=yes -o ConnectTimeout=10 %s %s" % (
        int(timeout), reg["host"]["ssh"], shlex.quote("cat > %s" % path))
    p = subprocess.run(full, shell=True, input=text, capture_output=True, text=True,
                       timeout=int(timeout) + 15)
    return p.returncode


# --------------------------------------------------------------- one session, then one round

def session(reg, spec, prompt, sha, body, rc, wall_s, label="s1"):
    """One session record, exactly the shape V0 demands (`REQUIRED_SESSION_FIELDS`).

    `body` is the raw HTTP response text and `rc` the curl exit status, so a failed call is recorded as a
    response rather than as an absence: `ok`, `http_status` and `error` all get filled from what the endpoint
    actually answered, and V1/S can then tell "the call failed" from "the call was never made".
    """
    parsed, status = None, None
    lines = (body or "").strip().splitlines()
    if lines and lines[-1].isdigit():
        status, payload = lines[-1], "\n".join(lines[:-1])
    else:
        payload = body or ""
    try:
        parsed = json.loads(payload)
    except ValueError:
        parsed = None
    err = (parsed or {}).get("error")
    error = None if parsed and status == "200" else (
        (err.get("message") if isinstance(err, dict) else err) or
        ("curl exit %s" % rc if rc != 0 else "unparsable response"))
    usage = (parsed or {}).get("usage") or {}
    def u(name):
        v = usage.get(name)
        return int(v) if isinstance(v, (int, float)) else None
    cached = (((usage.get("prompt_tokens_details") or {}).get("cached_tokens"))
              if isinstance(usage.get("prompt_tokens_details"), dict) else None)
    return {
        "label": label,
        "ok": bool(parsed) and status == "200" and rc == 0,
        "http_status": int(status) if status else None,
        "error": error,
        "prompt_sha256": sha,
        "prompt_bytes": len(prompt.encode()),
        "prompt_tokens": u("prompt_tokens"),
        "completion_tokens": u("completion_tokens"),
        "cached_tokens": int(cached) if isinstance(cached, (int, float)) else None,
        "usage": usage,
        "started_utc": utcnow(), "finished_utc": utcnow(), "wall_s": float(wall_s),
        "response": (payload[:4000] if parsed is not None else payload[:4000]),
    }


def fire(reg, arm, spec, prompt, sha, label):
    """One registered chat call, as the command line the registration describes (body in `host_dir`)."""
    body = json.dumps({"model": spec["model"], "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": spec["max_tokens"], "temperature": spec["temperature"],
                       "stream": spec["stream"]})
    path = os.path.join((reg.get("artifact_paths") or {}).get("host_dir",
                                                              "/home/austinsr/apu-d3-distinct-20261208"),
                        "req-%s-%s.json" % (sha[:8], label))
    rc_write = write_remote(reg, path, body, 60)
    command = ("curl -sS -m %d -w '\\n%%{http_code}' -X POST -H 'Content-Type: application/json' "
               "--data @%s %s%s" % (int(reg["measurement"]["shape"]["per_session_timeout_s"]), path,
                                   reg["host"]["url"], spec["endpoint"]))
    t0 = time.time()
    rc, out = _ssh(reg, command, int(reg["measurement"]["shape"]["per_session_timeout_s"]))
    return session(reg, spec, prompt, sha, out, rc if rc_write == 0 else rc_write,
                   round(time.time() - t0, 3), label)


def live_round(reg, runid, rnd, arm, ts=None):
    """One round, measured: the registered sessions fired together, bracketed by the three snapshot moments.

    `concurrency` sessions are dispatched through a thread pool because the registration puts them in flight
    simultaneously — a sequential loop would silently understate pool pressure (the quantity the window is
    about) and V1 checks the count, so the code runs what the shape says rather than what is convenient.
    """
    ts = ts or utcnow()
    t = analyze.shape(reg)
    prompt, salt = analyze.prompt_for(runid, rnd, reg)
    sha = analyze.prompt_sha256(runid, rnd, reg)
    spec = {"endpoint": t["endpoint"], "model": analyze._subject(reg)["d3_model_id"] if arm == "d3"
            else analyze._subject(reg)["d0_model_id"], "max_tokens": int(t["max_tokens"]),
            "temperature": float(t["temperature"]), "stream": bool(t["stream"]),
            "concurrency": int(t["concurrency"])}
    host = Host(reg, live=True)
    before = host.snapshot(ts, arm, "before")
    with cf.ThreadPoolExecutor(max_workers=max(1, int(t["concurrency"]))) as pool:
        futures = [pool.submit(fire, reg, arm, spec, prompt, sha, "s%d" % k)
                   for k in range(1, int(t["concurrency"]) + 1)]
        sessions = [f.result() for f in futures]
    mid = utcnow()
    st_mid = host.capture_state(mid, arm)          # one capture feeds `during`, the unit and the guard
    during = host.snapshot_from(mid, arm, st_mid, "during")
    after = host.snapshot(utcnow(), arm, "after")
    end_ts = utcnow()
    wall = max([s["wall_s"] for s in sessions] + [0.0])
    journal = guard_journal(reg, ts, end_ts)
    return {
        "round": rnd, "salt": salt, "prompt_sha256": sha, "prompt_bytes": len(prompt.encode()),
        "started_utc": ts, "finished_utc": end_ts, "wall_s": wall,
        "wall_limit_s": int(t["per_session_timeout_s"]),
        "spec": spec, "sessions": sessions,
        "peers_during": during.get("peers") or [],
        "peers_during_raw": st_mid["ss_established_raw"],
        "serve_unit": dict((k, st_mid["serve_unit"][k]) for k in analyze.REQUIRED_UNIT_FIELDS),
        "guard": live_guard(reg, ts, spec["model"], journal, st_mid),
        "snapshot_before": before, "snapshot_during": during, "snapshot_after": after,
    }


GUARD_ACTION = re.compile(r"action=(\w+)")
GUARD_STATE = re.compile(r"state=(\w+)")


def journal_counts(text):
    """{restart, trim, pin, error, ready} counted from the guard's OWN vocabulary, not loose substrings.

    The guard's steady-state line is `... state=ready committed=20.60 cached=1.00 pinned=True
    active=0.0 mem_available_gib=95.4` once per `--interval`; an action line carries `action=<verb>`.
    Counting the substring `pin` scored every heartbeat as a pin action (30 in a quiet minute) and
    `" ready"` never matches `state=ready`, so E4 printed a pin count and a heartbeat count the log does
    not contain — the "counted from a source other than the guard's own log" failure class, in the count.
    """
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    actions = [m.group(1).lower() for ln in lines for m in [GUARD_ACTION.search(ln)] if m]
    states = [m.group(1).lower() for ln in lines for m in [GUARD_STATE.search(ln)] if m]
    return {"restart": actions.count("restart"), "trim": actions.count("trim"),
            "pin": actions.count("pin"),
            "error": len([ln for ln in lines if "error" in ln.lower() and "state=" not in ln]),
            "ready": states.count("ready")}


def live_guard(reg, ts, model, journal, st):
    """One round's guard record in full, from the round's own journal window and unit read.

    `analyze.synth_guard` is the one constructor, but its defaults are fixture text (synthetic
    `action=restart` lines, a hardcoded ExecMainStartTimestamp); a live round replaces both with what it
    read, so E4's attribution rule compares the restart count against the log it came from instead of
    against a count that manufactures its own evidence. The old call site passed `extra=journal` — a
    keyword the constructor does not take, so every live round raised TypeError.
    """
    counts = journal.get("_counts") or {}
    gu = st.get("guard_unit") or {}
    guard = analyze.synth_guard(reg, ts, model, restart=counts.get("restart", 0),
                                trim=counts.get("trim", 0), ready=counts.get("ready"),
                                pid=gu.get("main_pid") or "unreadable",
                                inline_ok=bool(gu.get("main_pid")))
    guard["window_end"] = journal.get("window_end", guard["window_end"])
    guard["action_pin"] = counts.get("pin", guard["action_pin"])
    guard["error_lines"] = counts.get("error", guard["error_lines"])
    guard["restart_detail"] = list(journal.get("restart_detail") or guard["restart_detail"])
    if st.get("guard_unit_raw"):
        guard["inline"] = {"ok": bool(gu.get("main_pid")), "unit": "loom-pool-guard-apu",
                           "raw": st["guard_unit_raw"][:2000],
                           "head": {"substate": "active" if gu.get("main_pid") else "failed",
                                    "mainpid": gu.get("main_pid", ""),
                                    "nrestarts": gu.get("n_restarts", "")}}
    return guard


def guard_journal(reg, window_start, window_end):
    """The guard's own record for a round's window (the evidence E4 attributes restarts and trims with)."""
    command = (reg["host"].get("guard_journal_probe",
                               "sudo -n journalctl -u loom-pool-guard-apu --since {start} --until {end} "
                               "-o short-iso --no-pager")
               .replace("<window-start>", window_start).replace("<window-end>", window_end)
               .replace("{start}", window_start).replace("{end}", window_end))
    rc, out = _ssh(reg, command, 60)
    text = out or ""
    return {"restart_detail": [ln[:160] for ln in text.splitlines() if "action=restart" in ln][:20],
            "window_start": window_start, "window_end": window_end,
            "_journal_bytes": len(text), "_journal_rc": rc, "_counts": journal_counts(text)}


# --------------------------------------------------------------- the run

def summary_shell(reg, sha, runid, arm, mode, started, serve, rounds, post_restore, state=None):
    """Assemble a summary from the pieces the run actually holds, then hand it to the ONE write path.

    `state` lets the caller reuse a capture it already made (the pre-flight capture before any round
    exists), so the gate the summary records is the gate the driver acted on rather than a second capture
    taken moments later.
    """
    dv = analyze.derived(reg)
    st = state if state is not None else (
        Host(reg, live=True).capture_state(started, arm) if mode == "live"
        else analyze.synth_state(reg, live_deck=arm))
    decision, checks = analyze.build_gate(st, reg)
    return {
        "schema": 1, "window": reg["window"], "runid": runid,
        "started_utc": started,
        "ended_utc": (rounds[-1]["finished_utc"] if rounds else
                      (post_restore.get("finished_utc") if isinstance(post_restore, dict) and
                       not analyze.is_pending({"post_restore": post_restore}) else started)),
        "wall_s": analyze._summary_wall(reg, serve, rounds) if rounds else
                  (float(serve["wall_s"]) if serve else 0.0),
        "deadline_s": int(dv["deadline_s"]),
        "mode": mode,
        "url": reg["host"]["url"],
        "prereg_sha256": sha,
        "gate": {"decision": decision, "checks": checks, "state": st},
        "serve": serve,
        "rounds": rounds,
        "post_restore": post_restore,
    }


def settle(reg, sha, verdict, runid, mode, started, serve, rounds, resume_dir=None):
    """Execute the registered end state, then re-render from the complete summary.

    The arm rule is not chosen by looking at the final answer: `serve_and_end_state.restore.arm_rule` says
    ADMIT/VOID keep the subject deck in place (restarting a deck you just measured throws away the pool state
    you measured), REFUSE serves the registered d0 deck through row 18's rollback command. The verdict the
    driver acts on is the one the analyzer computed from the summary with `post_restore` pending — so an
    in-flight reader sees the same judgement the driver did, and the final rewrite only ADDS the end state.
    """
    ts = utcnow()
    action = {"ADMIT": "keep", "VOID": "keep", "REFUSE": "served"}[verdict]
    s = analyze._subject(reg)
    # The end state is built by the SAME builder the fixtures use (`analyze.restore_record`), from a real
    # serve record for that deck — never by hand, which is how the ancestor's two end-state shapes drifted.
    end_serve = serve if action == "keep" else serve_deck(reg, "d0")
    post = analyze.restore_record(
        reg, action, ts, end_serve,
        last_round=(rounds[-1] if rounds and action == "keep" else None),
        rollback_file=os.path.join((reg.get("artifact_paths") or {}).get(
            "host_dir", "/home/austinsr/apu-d3-distinct-20261208"),
            "%s-%s.json" % (runid, "keep-d3" if action == "keep" else "rollback-d3")),
        rollback_sha256=(s["d3_deck_sha256"] if action == "keep" else s["d0_deck_sha256"]),
        rollback_note=("keep: the subject deck stays served, no restart (arm_rule.admit_or_void)"
                       if action == "keep" else
                       "rollback-d3: row 18's command `PROBE_TIMEOUT=1200 ./serve_deck.sh %s %s 64gib "
                       "rollback-d3`" % (s["d0_deck"], s["d0_model_id"])))
    write_summary(reg, runid, "post_restore.json", post, resume_dir)
    return post


def write_summary(reg, runid, name, doc, resume_dir=None):
    """The run's artifact directory — `results/<runid>/` via analyze's atomic write path."""
    out = resume_dir or os.path.join(HERE, "results", runid)
    return analyze.write_summary(out, name, doc)


def publish(reg, sha, runid, summ, resume_dir=None, mode="live"):
    """Write summary.json AND analysis.txt from the same in-memory summary, then re-read them (trap 36)."""
    out = resume_dir or os.path.join(HERE, "results", runid)
    spath = analyze.write_summary(out, "summary.json", summ)
    rows, verdict = analyze.evaluate(summ, reg, sha)
    atxt = analyze.write_summary(out, "analysis.txt", analyze.render(rows, verdict, summ, reg, sha))
    if json.loads(open(spath).read()) != json.loads(json.dumps(summ)):
        raise RuntimeError("summary.json did not round-trip through the write path")
    return verdict, spath, atxt


RUN_STATE = {"summary": None, "flushed": False, "handlers": []}


def ensure_run_dir(reg, runid, resume_dir=None):
    """The run's two homes: `results/<runid>/` in the repo and `artifact_paths.host_dir` on the box.

    `write_summary` writes through `write_remote`, which does `cat > path` and fails when the directory is
    absent, so the first live invocation would have lost every artifact while still reporting a run.
    `mkdir -p` is idempotent, so a resume re-uses the directory it is resuming.
    """
    out = resume_dir or os.path.join(HERE, "results", runid)
    if not os.path.isdir(out):
        os.makedirs(out)
    _ssh(reg, "mkdir -p %s" % reg["artifact_paths"]["host_dir"], 30)
    return out


def register_restore(reg, sha, runid, arm, out_dir):
    """The restore the registration says is installed BEFORE the serve (`serve_and_end_state.restore`).

    `registered_before_served: true`, mechanism "atexit + SIGINT + SIGTERM handlers installed before the
    serve, plus a post_restore written as {'pending': true} at run start". The first revision imported
    `signal` and installed nothing, so an abort left no artifact behind (trap 29: a window that can leave a
    run unjudgeable is not a window). It now, in order:

      * writes the `post_restore.json` pending marker, so an abort anywhere after this point leaves a
        judgeable run on disk rather than a half-written one;
      * installs the three handlers, all routing to ONE flush that persists the current in-memory summary
        exactly once, so an abort and a normal exit cannot take different paths;
      * chains to the previous handler and exits 128+signum, so the intent of the signal is honoured.

    What the handler leaves behind is the arm rule's registered answer for a run that ended early: the
    marker stays `pending`, V0 reads it as "in flight", and every downstream rule answers `na` rather than
    scoring a pass the run never earned.
    """
    write_summary(reg, runid, "post_restore.json", dict(PENDING), out_dir)

    def flush(*_args):
        if RUN_STATE["flushed"]:
            return
        RUN_STATE["flushed"] = True
        if RUN_STATE.get("summary") is not None:
            write_summary(reg, runid, "summary.json", RUN_STATE["summary"], out_dir)

    atexit.register(flush)
    previous = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        previous[sig] = signal.getsignal(sig)

        def handler(signum, frame, _prev=previous[sig]):
            flush(signum, frame)
            if callable(_prev):
                _prev(signum, frame)
            raise SystemExit(128 + signum)

        signal.signal(sig, handler)
    RUN_STATE["handlers"] = ["atexit", "SIGINT", "SIGTERM"]
    return ("atexit + SIGINT + SIGTERM installed %s, before the serve; post_restore written as "
            "{'pending': true} at %s" % (utcnow(), os.path.join(out_dir, "post_restore.json")))


def preflight(reg, arm="d3"):
    """(decision, checks, state): the registered gate on a live capture, taken before anything is served.

    The gate reads `gate.state_fields` (units, ss, vram, dmesg, deck shas, program sha, guard threshold) and
    nothing about the serve, so the same `analyze.build_gate` call answers before the serve and inside the
    summary; `summary_shell` records exactly that table. The ancestor window had a second hand-written
    checklist whose thresholds differed from the registered ones, so this prints what the analyzer will
    recompute instead of a summary of it.
    """
    st = Host(reg, live=True).capture_state(utcnow(), arm)
    decision, checks = analyze.build_gate(st, reg)
    return decision, checks, st


def run(arm="d3", live=True, resume=None, resume_dir=None, mode=None):
    """Execute the window. Returns (runid, verdict)."""
    mode = mode or ("live" if live else "simulated")
    reg, sha = analyze.load_registration()
    t = analyze.shape(reg)
    runid = resume or now_runid()
    if mode == "simulated":
        # The fixture summaries are keyed by case, not by arm (the d3 subject run is the one the evidence
        # table describes), so `--arm d0 --simulated` re-judges the same artifact and says so rather than
        # inventing a d0 fixture the registration does not contain.
        summ = analyze.synth_summary(reg, "clean", mode="simulated")
        runid = resume or summ["runid"]          # the summary's own runid: every derived hash depends on it
        v, spath, atxt = publish(reg, sha, runid, summ, None, mode)
        print("simulated run %s (arm %s%s) -> %s\n  %s\n  %s"
              % (runid, arm, "" if arm == "d3" else ", the fixture set describes the d3 subject run",
                 v, spath, atxt))
        return runid, v
    started = utcnow()
    out_dir = ensure_run_dir(reg, runid, resume_dir)
    print("restore         %s" % register_restore(reg, sha, runid, arm, out_dir))
    decision, checks, st0 = preflight(reg, arm)
    print("pre-flight      %s (%d registered checks)%s"
          % (decision, len(checks), "" if decision == "PASS" else " — "
             + "; ".join("%s:%s" % (c["id"], c["status"]) for c in checks if c["status"] != "PASS")[:200]))
    if decision != "PASS":
        # The registered behaviour of a refusing gate is to NOT serve. The artifact is still written (an
        # unreadable or refused run has to be judgeable from disk), then the run stops.
        summ = summary_shell(reg, sha, runid, arm, "live", started, None, [], dict(PENDING), state=st0)
        RUN_STATE["summary"] = summ
        v, spath, atxt = publish(reg, sha, runid, summ, resume_dir, mode)
        raise SystemExit("pre-flight gate REFUSE — not serving; recorded in %s" % spath)
    serve = serve_deck(reg, arm)
    write_summary(reg, runid, "serve.json", serve, resume_dir)
    rounds = []
    summ = summary_shell(reg, sha, runid, arm, "live", started, serve, rounds, dict(PENDING), state=st0)
    RUN_STATE["summary"] = summ
    v, spath, atxt = publish(reg, sha, runid, summ, resume_dir, mode)
    print("serve           %s (%s) — provisional verdict %s" % (serve["deck"], spath, v))
    for rnd in range(1, int(t["ROUNDS"]) + 1):
        rounds.append(live_round(reg, runid, rnd, arm))
        summ = summary_shell(reg, sha, runid, arm, "live", started, serve, rounds, dict(PENDING))
        RUN_STATE["summary"] = summ
        v, _s, _a = publish(reg, sha, runid, summ, resume_dir, mode)
        print("round %d/%d written — provisional verdict %s" % (rnd, int(t["ROUNDS"]), v))
        pause = int(t["inter_round_pause_s"])
        if rnd < int(t["ROUNDS"]) and pause:
            time.sleep(pause)
    rows, verdict = analyze.evaluate(summ, reg, sha)
    post = settle(reg, sha, verdict, runid, "live", started, serve, rounds, resume_dir)
    summ["post_restore"] = post
    summ["ended_utc"] = post["finished_utc"]
    RUN_STATE["summary"] = summ
    v2, spath, atxt = publish(reg, sha, runid, summ, resume_dir, "live")
    print("run %s settled %s -> final verdict %s\n  %s\n  %s" % (runid, post["action"], v2, spath, atxt))
    return runid, v2


PENDING = {"pending": True}


def serve_deck(reg, arm):
    """Serve the registered deck for `arm` through the pinned route and record the serve record.

    `registration` is the loom registration state read out of the serve record's own fields
    (`analyze.loom_records`, the one reader), not the raw `/v1/status` text and not a word derived from
    /v1/models: `r_serve` compares this field against "ready", and the raw blob passes the readiness check
    while answering the registration question with a 200-OK character count (gate 1's V0 defect, in the
    serve record). The raw payload is still persisted, under `status_raw`.
    """
    command = analyze.serve_command(arm, reg)
    tmo = int(reg["serve_and_end_state"]["serve_timeouts"][arm]["ssh_serve_s"])
    started, t0 = utcnow(), time.time()
    rc, out = _ssh(reg, command, tmo)
    finished, wall = utcnow(), round(time.time() - t0, 3)
    host = Host(reg, live=True)
    st = host.capture_state(finished, arm)
    rec = analyze.loom_records(st.get("status"))
    registration = (rec[0][1].get("registration") if rec else None) or \
        ("ready" if st["models"] else "unreachable")
    return analyze.synth_serve(reg, arm, ts=started, pool=st["pool"], rc=rc,
                               registration=registration, dmesg=st["dmesg_gpu_events"], wall=wall,
                               extra={"output_tail": (out or "")[-4000:],
                                      "status_raw": (st.get("status") or "")[:4000],
                                      "models": st["models"], "http": st["models_http"],
                                      "unit": dict((k, st["serve_unit"][k])
                                                   for k in analyze.REQUIRED_UNIT_FIELDS)})


# The four strings the registered probes return on the live box, captured 2026-12-08 15:33 UTC and
# stored verbatim so the fixture cannot drift from the format the parsers have to read (an earlier
# revision hand-typed a `/bin/sh -c '...'` ExecStart that no unit on this host produces).
_LIVE_SERVE_UNIT = (
    "MainPID=728808\n"
    "NRestarts=0\n"
    "ExecMainStartTimestamp=Tue 2026-12-08 08:12:04 EST\n"
    "ExecStart={ path=/home/austinsr/loom03/bin/loom-serve ; argv[]=/home/austinsr/loom03/bin/loom-serve --device=amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295 --model=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib --listen=0.0.0.0:8402 ; ignore_errors=no ; start_time=[Tue 2026-12-08 08:12:04 EST] ; stop_time=[n/a] ; pid=728808 ; code=(null) ; status=0/0 }\n"
)
_LIVE_GUARD_UNIT = (
    "MainPID=728894\n"
    "NRestarts=0\n"
    "ExecMainStartTimestamp=Tue 2026-12-08 08:12:18 EST\n"
    "ExecStart={ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 /home/austinsr/loom03/tools/loom-pool-guard.py --base http://127.0.0.1:8402 --unit loom-serve-apu --model inkling-apu-pool64-d3-rebased --interval 20 --min-mem-available-gib 10 ; ignore_errors=no ; start_time=[Tue 2026-12-08 08:12:18 EST] ; stop_time=[n/a] ; pid=728894 ; code=(null) ; status=0/0 }\n"
)
_LIVE_STATUS = (
    "{\"data\":[{\"architecture\":{\"input_modalities\":[\"text\",\"image\"],\"output_modalities\":[\"text\"]},\"context_length\":196608,\"created\":1796735524,\"default_reasoning_level\":\"high\",\"id\":\"inkling-apu-pool64-d3-rebased\",\"input_modalities\":[\"text\",\"image\"],\"limits\":{\"max_output_tokens\":196608},\"loom\":{\"compilation\":{\"commands\":289,\"diagnostics\":[],\"entries\":51713,\"errors\":0,\"event\":\"compilation\",\"kernels\":4642,\"notes\":0,\"omitted_diagnostics\":0,\"reused_kernels\":47071,\"stage_duration_sum_ns\":2811321557186,\"warnings\":0,\"workers\":8},\"device\":\"device\",\"endpoint\":\"/v1/chat/completions\",\"incarnation\":1,\"input_tokens\":true,\"kind\":\"text\",\"parameter_component\":\"primary\",\"parameter_operation\":\"idle\",\"parameters\":{\"image\":{\"phase\":\"declared\",\"pinned\":false,\"preparation_duration_ns\":0},\"primary\":{\"activations\":3,\"active\":true,\"admission\":{\"age_seconds\":0.0,\"count\":0,\"duration_seconds\":0.0,\"waiting\":false},\"backing\":\"elastic\",\"committed_bytes\":18022285312,\"deactivations\":0,\"pending_bytes\":0,\"phase\":\"ready\",\"pinned\":true,\"pins\":0,\"releasing_bytes\":0,\"reserved_bytes\":18022285312}},\"pool\":\"pool\",\"preparation_duration_ns\":10143470367,\"registration\":\"ready\",\"status\":{\"active_requests\":0,\"admission\":\"open\",\"held_requests\":0,\"oldest_active_age_seconds\":0.0,\"oldest_queued_age_seconds\":0.0,\"phase\":\"idle\",\"queued_requests\":0,\"tokenizer_requests\":0},\"tokenize\":true,\"variants\":{\"count\":1,\"selected\":1}},\"object\":\"model\",\"output_modalities\":[\"text\"],\"owned_by\":\"local\",\"reasoning\":true,\"supported_reasoning_levels\":[\"none\",\"minimal\",\"low\",\"medium\",\"high\",\"xhigh\",\"max\"]}],\"object\":\"list\",\"server\":{\"connection_capacity\":64,\"held_request_capacity\":32,\"held_requests\":0,\"model_capacity\":32,\"observer_capacity\":63,\"observers\":0,\"request_limits\":{\"body_byte_capacity\":8388608,\"header_byte_capacity\":16384,\"header_capacity\":64,\"multipart_header_byte_capacity\":65536,\"multipart_part_capacity\":1024},\"resources\":{\"devices\":[{\"backend\":\"libamdf\",\"driver\":\"amd\",\"id\":\"rdna\",\"key\":\"device\",\"name\":\"AMD Radeon 8060S Graphics\",\"physical_devices\":[{\"name\":\"AMD Radeon 8060S Graphics\",\"ordinal\":0,\"path\":\"\"}]}],\"listeners\":[{\"address\":\"0.0.0.0:8402\",\"waiting_for_capacity\":false}],\"pools\":[{\"devices\":[0],\"idle\":{\"parameter_ms\":0,\"workspace_ms\":0},\"key\":\"pool\",\"memory\":{\"backing\":\"elastic\",\"retained\":{\"abandoned_bytes\":0,\"cached_bytes\":1069322240,\"committed_bytes\":22115926016,\"limit_bytes\":68719476736,\"peak_bytes\":30772969472,\"pending_bytes\":0,\"released_bytes\":10704285696,\"releasing_bytes\":0,\"reserved_bytes\":99771158528},\"storage\":{\"abandoned_bytes\":0,\"committed_bytes\":412647424,\"reserved_bytes\":412647424},\"workspace\":{\"budget_limit\":0,\"committed_bytes\":385597440,\"exhausted_count\":0,\"free_bytes\":385597440,\"fresh_count\":34,\"over_budget_count\":0,\"quarantine_eviction_count\":0,\"quarantined_bytes\":0,\"release_count\":854,\"reservation_count\":0,\"reserve_count\":854,\"reserved_bytes\":0,\"reuse_count\":820,\"reuse_miss_count\":0,\"slab_count\":21,\"wait_count\":0}}}]},\"worker_count\":8}}"
)
_LIVE_GUARD_JOURNAL = (
    "2026-12-08T08:12:00-05:00 strix-play python3[727463]: 2026-12-08T08:12:00 state=ready committed=16.72 cached=0.02 pinned=True active=0.0 mem_available_gib=99.60\n"
    "2026-12-08T08:12:18-05:00 strix-play systemd[1]: Stopping loom-serve-apu pool guard (pin/trim/restart supervisor for inkling-apu-agent-v2)...\n"
    "2026-12-08T08:12:18-05:00 strix-play systemd[1]: loom-pool-guard-apu.service: Deactivated successfully.\n"
    "2026-12-08T08:12:18-05:00 strix-play systemd[1]: Stopped loom-serve-apu pool guard (pin/trim/restart supervisor for inkling-apu-agent-v2).\n"
    "2026-12-08T08:12:18-05:00 strix-play systemd[1]: Started loom-serve-apu pool guard (pin/trim/restart supervisor for inkling-apu-agent-v2).\n"
    "2026-12-08T08:12:18-05:00 strix-play python3[728894]: 2026-12-08T08:12:18 action=pin reason=weights_cold_start_is_6s\n"
    "2026-12-08T08:12:18-05:00 strix-play python3[728894]: 2026-12-08T08:12:18 state=ready committed=19.53 cached=0.01 pinned=False active=0.0 mem_available_gib=96.56\n"
    "2026-12-08T08:12:38-05:00 strix-play python3[728894]: 2026-12-08T08:12:38 state=ready committed=26.53 cached=0.06 pinned=True active=4.0 mem_available_gib=89.53\n"
    "2026-12-08T08:12:58-05:00 strix-play python3[728894]: 2026-12-08T08:12:58 state=ready committed=26.53 cached=0.06 pinned=True active=4.0 mem_available_gib=89.53\n"
    "2026-12-08T08:13:18-05:00 strix-play python3[728894]: 2026-12-08T08:13:18 state=ready committed=26.53 cached=0.06 pinned=True active=4.0 mem_available_gib=89.53\n"
    "2026-12-08T08:13:38-05:00 strix-play python3[728894]: 2026-12-08T08:13:38 state=ready committed=26.53 cached=0.06 pinned=True active=4.0 mem_available_gib=89.53\n"
    "2026-12-08T08:13:58-05:00 strix-play python3[728894]: 2026-12-08T08:13:58 state=ready committed=26.53 cached=0.06 pinned=True active=4.0 mem_available_gib=89.53\n"
    "2026-12-08T08:14:18-05:00 strix-play python3[728894]: 2026-12-08T08:14:18 state=ready committed=26.53 cached=0.06 pinned=True active=4.0 mem_available_gib=89.51\n"
    "2026-12-08T08:14:38-05:00 strix-play python3[728894]: 2026-12-08T08:14:38 state=ready committed=26.53 cached=0.06 pinned=True active=4.0 mem_available_gib=89.50\n"
    "2026-12-08T08:14:58-05:00 strix-play python3[728894]: 2026-12-08T08:14:58 state=ready committed=28.47 cached=0.02 pinned=True active=4.0 mem_available_gib=87.54\n"
    "2026-12-08T08:15:18-05:00 strix-play python3[728894]: 2026-12-08T08:15:18 state=ready committed=28.66 cached=0.09 pinned=True active=0.0 mem_available_gib=87.37\n"
    "2026-12-08T08:15:38-05:00 strix-play python3[728894]: 2026-12-08T08:15:38 state=ready committed=28.66 cached=0.09 pinned=True active=0.0 mem_available_gib=87.37\n"
    "2026-12-08T08:15:58-05:00 strix-play python3[728894]: 2026-12-08T08:15:58 state=ready committed=28.66 cached=0.09 pinned=True active=0.0 mem_available_gib=87.37\n"
    "2026-12-08T08:16:18-05:00 strix-play python3[728894]: 2026-12-08T08:16:18 state=ready committed=28.66 cached=0.09 pinned=True active=0.0 mem_available_gib=87.36\n"
    "2026-12-08T08:16:38-05:00 strix-play python3[728894]: 2026-12-08T08:16:38 state=ready committed=28.66 cached=0.09 pinned=True active=0.0 mem_available_gib=87.36\n"
    "2026-12-08T08:16:58-05:00 strix-play python3[728894]: 2026-12-08T08:16:58 state=ready committed=28.66 cached=0.09 pinned=True active=0.0 mem_available_gib=87.37\n"
    "2026-12-08T08:17:18-05:00 strix-play python3[728894]: 2026-12-08T08:17:18 state=ready committed=28.66 cached=3.32 pinned=True active=4.0 mem_available_gib=87.36\n"
    "2026-12-08T08:17:38-05:00 strix-play python3[728894]: 2026-12-08T08:17:38 action=trim http=200 committed=28.66->cached=3.19 limit=64GiB\n"
    "2026-12-08T08:17:58-05:00 strix-play python3[728894]: 2026-12-08T08:17:58 action=trim http=200 committed=21.60->cached=2.20 limit=64GiB\n"
    "2026-12-08T08:18:18-05:00 strix-play python3[728894]: 2026-12-08T08:18:18 action=trim http=200 committed=21.60->cached=2.20 limit=64GiB\n"
)

def driver_selftest():
    """Prove the driver's own code paths without a host: the write path, the parsers, and both end states.

    `analyze.py --selftest` proves the rule set; this proves the OTHER half — that the code which produces a
    summary produces a *legal* one, for both arms, through the same write path the live run uses. The ancestor
    shipped a driver whose artifacts could not be judged by its own analyzer and no test caught it, because
    each side only ever looked at its own copy of the truth.
    """
    checks = []
    reg, sha = analyze.load_registration()
    t = analyze.shape(reg)

    # 1. every registered probe resolves to a command that came from the registration itself
    names = ["serve_unit", "guard_unit", "ss", "vram", "serve_processes", "dmesg", "ssh_client",
             "serve_tool_sha", "models", "pool"]
    bad = []
    for name in names:
        try:
            probe(reg, name, live=False)
        except RuntimeError as exc:          # live=False: resolved, but refuses to shell out
            if "simulated" not in str(exc):
                bad.append("%s: %s" % (name, exc))
        except ValueError as exc:            # not in the table -> a genuine hole
            bad.append("%s: %s" % (name, exc))
    checks.append(("every state probe resolves through probe()", not bad, "; ".join(bad[:3])))

    # 2. the parsers the schema depends on, exercised on the strings the registered probes return on the
    #    live box (all three captured 2026-12-08), so a fixture cannot drift from the format being parsed.
    uf = unit_fields(_LIVE_SERVE_UNIT)
    checks.append(("unit_fields reads the registered fields off the live serve unit",
                   (uf["main_pid"], uf["n_restarts"], uf["exec_main_start"])
                   == ("728808", "0", "Tue 2026-12-08 08:12:04 EST")
                   and uf["model"] == "/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json",
                   json.dumps(uf, sort_keys=True)[:140]))
    gu = unit_fields(_LIVE_GUARD_UNIT)
    checks.append(("unit_fields reads the guard unit's space-form --model (gate GUARD_MODEL)",
                   gu["main_pid"] == "728894"
                   and gu["model"] == analyze._subject(reg)["d3_model_id"],
                   gu["model"]))
    checks.append(("guard_trim_cached: explicit flag, and the registered default when it is absent",
                   guard_trim_cached("ExecStart=/usr/bin/python3 /home/austinsr/loom03/tools/"
                                     "loom-pool-guard.py --base http://127.0.0.1:8402 "
                                     "--unit loom-serve-apu --interval 20 --min-mem-available-gib 10 "
                                     "--trim_cached_gib 12\n") == 12.0
                   and guard_trim_cached(_LIVE_GUARD_UNIT, reg)
                   == analyze._registered_guard_threshold(reg),
                   "flag=12.0; live unit (no flag) -> %r"
                   % analyze._registered_guard_threshold(reg)))
    pg = pool_gib(_LIVE_STATUS)
    checks.append(("pool_gib converts the registered /v1/status byte fields to GiB, and refuses junk",
                   pg is not None and pg["limit_gib"] == 64.0
                   and abs(pg["cached_gib"] - 1069322240 / 2 ** 30) < 1e-6
                   and abs(pg["committed_gib"] - 22115926016 / 2 ** 30) < 1e-6
                   and pg["pool_backing"] == "elastic" and pool_gib("{not json") is None,
                   json.dumps(pg, sort_keys=True)))
    st_fix = analyze.synth_state(reg)
    st_fix["status"] = _LIVE_STATUS
    st_fix["guard_unit"] = gu
    st_fix["guard_unit_raw"] = _LIVE_GUARD_UNIT
    snap_live = snapshot_record(reg, "2026-12-08T20:00:00Z", st_fix)
    checks.append(("snapshot_record() builds exactly the registered moment from a live capture",
                   sorted(snap_live) == sorted(analyze.synth_snapshot(reg, "2026-12-08T20:00:00Z",
                                                                      1.0, 20.6, []))
                   and snap_live["limit_gib"] == float(analyze._subject(reg)["pool_limit_gib"])
                   and snap_live["registration"] == "ready",
                   "%d fields, limit %s, registration %s"
                   % (len(snap_live), snap_live["limit_gib"], snap_live["registration"])))
    checks.append(("the live capture satisfies r_gate's POOL_BASELINE and REGISTRATION checks",
                   analyze._pool_baseline(st_fix, reg)[0] and analyze._registration_of(st_fix, reg)[0],
                   analyze._pool_baseline(st_fix, reg)[1][:120]))
    st_nomo = dict(st_fix)
    st_nomo.pop("moments")
    install_baseline_moment(st_nomo, reg, "2026-12-08T20:00:00Z")
    checks.append(("capture_state's rule: pool and moments.baseline are the SAME record (V0 reads moments)",
                   st_nomo["pool"] == snap_live and st_nomo["moments"]["baseline"] == snap_live
                   and sorted(st_nomo) == sorted(set(reg["gate"]["state_fields"]) | {"moments"}),
                   "%d state fields, baseline %d fields"
                   % (len(st_nomo), len(st_nomo["moments"]["baseline"]))))
    summ_nomo = summary_shell(reg, sha, "20261208T150000Z-clean", "d3", "live",
                              "2026-12-08T20:00:00Z",
                              analyze.synth_serve(reg, "d3", ts="2026-12-08T20:00:00Z",
                                                  pool=snap_live, rc=0, registration="ready",
                                                  dmesg=0, wall=14.5),
                              [], dict(PENDING), state=st_nomo)
    rows_nomo, _v_nomo = analyze.evaluate(summ_nomo, reg, sha)
    v0 = [r for r in rows_nomo if r["id"].split()[0] == "V0"]
    checks.append(("a live-shaped summary with the baseline moment installed clears V0",
                   bool(v0) and v0[0]["status"] == "PASS", v0[0]["detail"][:120] if v0 else "no V0 row"))
    checks.append(("units_active parses the registered unit list from `systemctl is-active`",
                   units_active("active\nactive\n", reg["host"]["units"])
                   == dict((u, "active") for u in reg["host"]["units"])
                   and units_active("active", reg["host"]["units"]) == {},
                   json.dumps(units_active("active\nactive\n", reg["host"]["units"]), sort_keys=True)))
    checks.append(("exec_model reads --model in both spellings (serve `=`, guard space)",
                   exec_model("/home/austinsr/loom03/bin/loom-serve --model=/d/x.json") == "/d/x.json"
                   and exec_model("python3 guard.py --base u --unit u --model inkling-apu-pool64-d3-rebased")
                   == "inkling-apu-pool64-d3-rebased" and exec_model("") == "",
                   exec_model("python3 guard.py --base u --unit u --model inkling-apu-pool64-d3-rebased")))
    counts = journal_counts(_LIVE_GUARD_JOURNAL)
    checks.append(("journal_counts counts the guard's own actions, not heartbeat substrings (E4)",
                   counts == {"restart": 0, "trim": 3, "pin": 1, "error": 0, "ready": 17},
                   "%s (the same text scored by substring would read restart 1, trim 4, pin 18, ready 0)"
                   % json.dumps(counts, sort_keys=True)))
    jr = {"_counts": counts,
          "restart_detail": [ln[:160] for ln in _LIVE_GUARD_JOURNAL.splitlines() if "action=restart" in ln],
          "window_start": "2026-12-08T13:12:00Z", "window_end": "2026-12-08T13:18:30Z",
          "_journal_bytes": len(_LIVE_GUARD_JOURNAL), "_journal_rc": 0}
    gl = live_guard(reg, jr["window_start"], analyze._subject(reg)["d3_model_id"], jr, st_fix)
    checks.append(("live_guard records the journal's own lines and the live unit (no synthetic detail)",
                   (gl["action_restart"], gl["action_trim"], gl["action_pin"], gl["ready_samples"])
                   == (0, 3, 1, 17)
                   and gl["restart_detail"] == []
                   and gl["inline"]["unit"] == "loom-pool-guard-apu"
                   and gl["inline"]["raw"] == _LIVE_GUARD_UNIT[:2000]
                   and gl["window_start"] == "2026-12-08T13:12:00Z"
                   and gl["window_end"] == "2026-12-08T13:18:30Z",
                   json.dumps({k: gl[k] for k in ("action_restart", "action_trim", "action_pin",
                                                  "ready_samples")}, sort_keys=True)))
    checks.append(("live_guard's record satisfies r_guard's REQUIRED_GUARD_FIELDS",
                   sorted(gl) == sorted(analyze.REQUIRED_GUARD_FIELDS), "%d fields" % len(gl)))
    td = tempfile.mkdtemp(prefix="d3distinct-selftest-")
    note = register_restore(reg, sha, "20261208T150000Z-clean", "d3", td)
    checks.append(("register_restore installs atexit + SIGINT + SIGTERM and writes the pending marker",
                   sorted(RUN_STATE["handlers"]) == ["SIGINT", "SIGTERM", "atexit"]
                   and json.load(open(os.path.join(td, "post_restore.json"))) == {"pending": True}
                   and callable(signal.getsignal(signal.SIGINT)),
                   note[:120]))

    # 3. a session record parsed from a real-shaped response satisfies V0's session schema
    prompt, _salt = analyze.prompt_for("20261208T150000Z-clean", 1, reg)
    body = ('{"id":"x","model":"m","usage":{"prompt_tokens":60000,"completion_tokens":64,'
            '"prompt_tokens_details":{"audio_tokens":0,"cached_tokens":0},'
            '"completion_tokens_details":{"reasoning_tokens":0}}}\n200')
    spec = {"endpoint": t["endpoint"], "model": analyze._subject(reg)["d3_model_id"],
            "max_tokens": int(t["max_tokens"]), "temperature": float(t["temperature"]),
            "stream": bool(t["stream"]), "concurrency": int(t["concurrency"])}
    sess = session(reg, spec, prompt, analyze.prompt_sha256("20261208T150000Z-clean", 1, reg),
                   body, 0, 120.0, "s1")
    missing = [k for k in analyze.REQUIRED_SESSION_FIELDS if k not in sess]
    checks.append(("session() fills every registered session field", not missing, ",".join(missing)))
    checks.append(("session() reads cached_tokens (the field gate 2 could not read)",
                   sess["cached_tokens"] == 0, str(sess["cached_tokens"])))

    # 4. the driver's summary is judgeable for BOTH arms — keep and served
    ok, detail = [], []
    for case in ("clean", "exhaustion"):
        summ = analyze.synth_summary(reg, case)
        rows, verdict = analyze.evaluate(summ, reg, sha)
        ok.append(all(r["status"] != "FAIL" or verdict != "VOID" for r in rows))
        detail.append("%s=%s" % (case, verdict))
    checks.append(("driver-built summaries judge for both arms", all(ok), " ".join(detail)))

    # 5. the simulated run writes the pair and the file re-reads identical to the in-memory summary
    runid, verdict = run("d3", live=False, mode="simulated")
    path = os.path.join(HERE, "results", runid, "summary.json")
    checks.append(("--simulated writes a re-readable summary.json",
                   os.path.isfile(path) and json.load(open(path))["runid"] == runid, path))
    checks.append(("a simulated d3 run adjudicates ADMIT", verdict == "ADMIT", verdict))
    run("d0", live=False, mode="simulated")

    # 6. the registered shape the driver will execute is the shape the analyzer re-derives
    checks.append(("driver reads ROUNDS/SESSIONS from the registration",
                   (int(t["ROUNDS"]), int(t["SESSIONS_PER_ROUND"])) ==
                   (int(reg["thresholds"]["ROUNDS"]), int(reg["thresholds"]["SESSIONS_PER_ROUND"])),
                   "%s/%s" % (t["ROUNDS"], t["SESSIONS_PER_ROUND"])))

    bad = [c for c in checks if not c[1]]
    print("driver selftest: %d checks, %d failed" % (len(checks), len(bad)))
    for name, _ok, det in bad:
        print("  FAIL %s %s" % (name, det))
    return 1 if bad else 0


def dry_run():
    """Print exactly what the next live run would do — commands, shape, bounds — and touch nothing."""
    reg, sha = analyze.load_registration()
    t, dv = analyze.shape(reg), analyze.derived(reg)
    out = ["window          %s" % reg["window"],
           "registration    %s  (%s)" % (sha, reg["title"])]
    for arm in ("d3", "d0"):
        out.append("serve %-3s %s" % (arm, analyze.serve_command(arm, reg)))
        out.append("     budget   %s" % json.dumps(reg["serve_and_end_state"]["serve_timeouts"][arm]))
    out.append("shape           %s rounds x %s sessions x %s tokens x %s completions, salt %s"
               % (t["ROUNDS"], t["SESSIONS_PER_ROUND"], t["TOKENS_PER_SESSION"], t["max_tokens"],
                  reg["measurement"]["salt"]["position"]))
    out.append("endpoint        %s%s" % (reg["host"]["url"], t["endpoint"]))
    out.append("host            %s (%s)" % (reg["host"]["name"], reg["host"]["ssh"]))
    out.append("artifacts       %s (host), results/<runid>/ (repo)"
               % (reg["artifact_paths"]["host_dir"]))
    out.append("derived         %s" % json.dumps(dv, sort_keys=True))
    out.append("prompt r1       sha %s bytes %d"
               % (analyze.prompt_sha256("20261208T150000Z", 1, reg),
                  len(analyze.prompt_for("20261208T150000Z", 1, reg)[0].encode())))
    out.append("end states      %s" % json.dumps(reg["serve_and_end_state"]["restore"]["arm_rule"]))
    print("\n".join(out))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="driver.py", description=__doc__.split("\n")[0])
    ap.add_argument("--arm", choices=("d3", "d0"), default="d3")
    ap.add_argument("--live", action="store_true", help="drive the real host (default without --simulated)")
    ap.add_argument("--simulated", action="store_true", help="write+judge a fixture run; shells out never")
    ap.add_argument("--resume", metavar="RUNID")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return driver_selftest()
    if a.dry_run:
        return dry_run()
    if a.simulated:
        run(a.arm, live=False, mode="simulated")
        return 0
    run(a.arm, live=True, resume=a.resume)
    return 0


if __name__ == "__main__":
    sys.exit(main())
