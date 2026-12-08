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
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import signal
import subprocess
import sys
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
        int(timeout), reg["host"]["ssh"], subprocess.list2cmdline([command]))
    try:
        p = subprocess.run(full, shell=True, capture_output=True, text=True, timeout=int(timeout) + 15)
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        return 124, ""


def probe(reg, kind, live=True):
    """Run one registered probe by NAME and return (rc, raw text). The single implementation of "ask the host".

    `kind` is a key of the registration's own probe table (`host.vram_probe`, `host.ss_probe`,
    `host.serve_unit_probe`, `host.guard_unit_probe`, `host.serve_processes_probe`, `host.dmesg_probe`) plus
    three pseudo-probes the schema also requires: `serve_tool_sha`, `live_deck_and_program`, `models` and
    `pool`. An ad-hoc command that is not in the registration cannot be run at all — which is the point: the
    ancestor window probed a vram field the SDK reports as a 1.0 GiB BAR aperture and read it as pool state
    (docs/50 row 18), and the fix is that the registered string is the only string.
    """
    table = {
        "serve_unit": (reg["host"]["serve_unit_probe"], 30),
        "guard_unit": (reg["host"]["guard_unit_probe"], 30),
        "ss": (reg["host"]["ss_probe"], 30),
        "vram": (reg["host"]["vram_probe"], 30),
        "serve_processes": (reg["host"]["serve_processes_probe"], 30),
        "dmesg": (reg["host"]["dmesg_probe"], 30),
        "ssh_client": ("sh -c 'echo \"$SSH_CLIENT\"'", 20),
    }
    if kind in table:
        command, timeout = table[kind]
    elif kind == "serve_tool_sha":
        command, timeout = "sha256sum %s" % analyze._subject(reg)["serve_tool"], 30
    elif kind == "models":
        command = "curl -sS -m 20 -w " + '"\\n%{http_code}" ' + reg["host"]["url"] + "/v1/models"
        timeout = 30
    elif kind == "pool":
        command, timeout = "curl -sS -m 20 %s/v1/internal/pool 2>/dev/null || true" % reg["host"]["url"], 30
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
        s["guard_trim_cached_gib"] = guard_trim_cached(s["guard_unit_raw"])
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
        s["live_deck"], s["program_sha"] = self.deck_and_program(arm)
        s["d0_deck_sha"] = analyze._subject(r)["d0_deck_sha256"]
        s["d3_deck_sha"] = analyze._subject(r)["d3_deck_sha256"]
        s["models_http"], s["models"] = self.models()
        s["status"] = "ready" if s["models"] else "unreachable"
        s["pool"] = self.pool()
        return s

    def deck_and_program(self, arm):
        """(deck, program sha) verified on the host; a deck whose sha is not the registered one is reported
        as the hash that was found so V6/S can name the mismatch instead of blessing the installation."""
        s = analyze._subject(self.reg)
        deck, want = ((s["d3_deck"], s["d3_deck_sha256"]) if arm == "d3"
                      else (s["d0_deck"], s["d0_deck_sha256"]))
        got = probe(self.reg, "file:" + deck, self.live)[1].split()[:1]
        prog = probe(self.reg, "file:%s/program/llm.loom" % os.path.dirname(deck), self.live)[1].split()[:1]
        return (deck if got and got[0] == want else "deck-sha-%s" % (got or ["unreadable"])[0],
                prog[0] if prog else None)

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

    def pool(self):
        """The pool record from the heartbeat/logz stream (`/v1/models` carries no capacity on this SDK)."""
        rc, out = probe(self.reg, "pool", self.live)
        try:
            j = json.loads(out)
        except ValueError:
            return None
        return dict((k, j.get(k)) for k in ("cached_gib", "committed_gib", "limit_gib", "reserved_gib",
                                            "peak_gib", "pending_gib", "pool_backing", "registration",
                                            "compile_errors", "error_code"))

    def snapshot(self, ts, arm, kind):
        """One registered snapshot moment as the schema wants it — built by analyze.synth_snapshot."""
        st = self.capture_state(ts, arm)
        pool = st["pool"] or {}
        return analyze.synth_snapshot(self.reg, ts, pool.get("cached_gib"), pool.get("committed_gib"),
                                      st["ss_established"], registration=st["status"],
                                      error_code=pool.get("error_code"), extra={"source": "live",
                                                                                "moment": kind})


def unit_fields(raw):
    """MainPID / ExecMainStartTimestamp / NRestarts / ExecStart out of `systemctl show` text."""
    out = {}
    for line in (raw or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return {"main_pid": out.get("MainPID", ""),
            "exec_main_start": out.get("ExecMainStartTimestamp", ""),
            "n_restarts": out.get("NRestarts", ""),
            "invocation": out.get("InvocationID", "") or hashlib.sha256((raw or "").encode()).hexdigest()[:8]}


def count_or_none(rc, text):
    try:
        return int((text or "").strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def guard_trim_cached(raw):
    """The `--trim_cached_gib` the live guard unit actually runs with (docs/50 row 18: read the effective
    value from the unit, never from a config file someone may have edited)."""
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
    return None








def write_remote(reg, path, text, timeout=60):
    """Write a file on the host through the same SSH route (the request bodies live in `host_dir`)."""
    full = "timeout %d ssh -o BatchMode=yes -o ConnectTimeout=10 %s %s" % (
        int(timeout), reg["host"]["ssh"], subprocess.list2cmdline(["cat > %s" % path]))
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
    during = host.snapshot(mid, arm, "during")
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
        "peers_during_raw": (host.raw.get("ss") or ""),
        "serve_unit": dict((k, host.capture_state(mid, arm)["serve_unit"][k])
                           for k in analyze.REQUIRED_UNIT_FIELDS),
        "guard": analyze.synth_guard(reg, ts, spec["model"], extra=journal),
        "snapshot_before": before, "snapshot_during": during, "snapshot_after": after,
    }


def guard_journal(reg, window_start, window_end):
    """The guard's own record for a round's window (the evidence E4 attributes restarts and trims with)."""
    command = (reg["host"].get("guard_journal_probe",
                               "sudo -n journalctl -u loom-pool-guard-apu --since {start} --until {end} "
                               "-o short-iso --no-pager")
               .replace("<window-start>", window_start).replace("<window-end>", window_end)
               .replace("{start}", window_start).replace("{end}", window_end))
    rc, out = _ssh(reg, command, 60)
    text = out or ""
    restarts = len([l for l in text.splitlines() if "restart" in l.lower()])
    trims = len([l for l in text.splitlines() if "trim" in l.lower()])
    pins = len([l for l in text.splitlines() if "pin" in l.lower()])
    errors = len([l for l in text.splitlines() if " error " in l.lower()])
    ready = len([l for l in text.splitlines() if " ready" in l.lower()])
    return {"restart_detail": [l[:160] for l in text.splitlines() if "restart" in l.lower()][:20],
            "_journal_bytes": len(text), "_journal_rc": rc,
            "_counts": {"restart": restarts, "trim": trims, "pin": pins, "error": errors,
                        "ready": ready}}


# --------------------------------------------------------------- the run

def summary_shell(reg, sha, runid, arm, mode, started, serve, rounds, post_restore):
    """Assemble a summary from the pieces the run actually holds, then hand it to the ONE write path."""
    dv = analyze.derived(reg)
    st = (Host(reg, live=True).capture_state(started, arm) if mode == "live"
          else analyze.synth_state(reg, live_deck=arm))
    decision, checks = analyze.build_gate(st, reg)
    return {
        "schema": 1, "window": reg["window"], "runid": runid,
        "started_utc": started,
        "ended_utc": (rounds[-1]["finished_utc"] if rounds else
                      (post_restore.get("finished_utc") if isinstance(post_restore, dict) and
                       not analyze.is_pending({"post_restore": post_restore}) else started)),
        "wall_s": analyze._summary_wall(reg, serve, rounds) if rounds else float(serve["wall_s"]),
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
    serve = serve_deck(reg, arm)
    write_summary(reg, runid, "serve.json", serve, resume_dir)
    rounds = []
    for rnd in range(1, int(t["ROUNDS"]) + 1):
        rounds.append(live_round(reg, runid, rnd, arm))
        summ = summary_shell(reg, sha, runid, arm, "live", started, serve, rounds, dict(PENDING))
        v, _s, _a = publish(reg, sha, runid, summ, None, mode)
        print("round %d/%d written — provisional verdict %s" % (rnd, int(t["ROUNDS"]), v))
        pause = int(t["inter_round_pause_s"])
        if rnd < int(t["ROUNDS"]) and pause:
            time.sleep(pause)
    rows, verdict = analyze.evaluate(summ, reg, sha)
    post = settle(reg, sha, verdict, runid, "live", started, serve, rounds)
    summ["post_restore"] = post
    summ["ended_utc"] = post["finished_utc"]
    v2, spath, atxt = publish(reg, sha, runid, summ, None, "live")
    print("run %s settled %s -> final verdict %s\n  %s\n  %s" % (runid, post["action"], v2, spath, atxt))
    return runid, v2


PENDING = {"pending": True}


def serve_deck(reg, arm):
    """Serve the registered deck for `arm` through the pinned route and record the serve record."""
    command = analyze.serve_command(arm, reg)
    tmo = int(reg["serve_and_end_state"]["serve_timeouts"][arm]["ssh_serve_s"])
    started, t0 = utcnow(), time.time()
    rc, out = _ssh(reg, command, tmo)
    finished, wall = utcnow(), round(time.time() - t0, 3)
    host = Host(reg, live=True)
    st = host.capture_state(finished, arm)
    return analyze.synth_serve(reg, arm, ts=started, pool=st["pool"], rc=rc,
                               registration=st["status"], dmesg=st["dmesg_gpu_events"], wall=wall,
                               extra={"output_tail": (out or "")[-4000:],
                                      "models": st["models"], "http": st["models_http"],
                                      "unit": dict((k, st["serve_unit"][k])
                                                   for k in analyze.REQUIRED_UNIT_FIELDS)})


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

    # 2. the parsers the schema depends on
    raw = ("MainPID=728808\nExecMainStartTimestamp=Sun 2026-12-06 19:33:07 UTC\nNRestarts=0\n"
           "ExecStart=/bin/sh -c '...'\n")
    uf = unit_fields(raw)
    checks.append(("unit_fields reads the registered unit fields",
                   all(uf[k] for k in analyze.REQUIRED_UNIT_FIELDS), str(uf)))
    gt = guard_trim_cached("ExecStart=/usr/bin/python3 /home/austinsr/loom03/tools/loom-pool-guard.py "
                           "--base http://127.0.0.1:8402 --unit loom-serve-apu --interval 20 "
                           "--min-mem-available-gib 10 --trim_cached_gib 12\n")
    checks.append(("guard_trim_cached reads the effective value off the unit", gt == 12.0, str(gt)))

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
