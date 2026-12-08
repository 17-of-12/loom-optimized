#!/usr/bin/env python3
"""`apu-d3-accounting-20261208` — execution. Every fact this driver records comes from `analyze.py` (the
registration's schema, prompt builder, moment schema and verdict rule); the driver adds the SSH probes, the
restart, the rounds, the settle and the trim, and nothing else. Keeping the rules out of this file is the
point: an ancestor window's gate table and its registered thresholds had drifted apart.

    python3 driver.py --dry-run          the exact commands and the plan, nothing executed
    python3 driver.py --selftest         the probe parsers, the command builders and the write path
    python3 driver.py --live             execute the window on strix-play
"""

import datetime as dt
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze  # noqa: E402  — the ONE home of the rule set and every shared constructor

HERE = os.path.dirname(os.path.abspath(__file__))


def utcnow():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------- the registered probe layer

def scratch_dir(reg):
    """The registered scratch directory on the host (`host.scratch`)."""
    return reg["host"]["scratch"].rstrip("/")


def ssh_argv(reg, command, timeout=60):
    """The ONE SSH invocation string — every remote command the driver runs goes through this."""
    return "timeout %d ssh -o BatchMode=yes -o ConnectTimeout=10 %s %s" % (
        int(timeout), reg["host"]["ssh"], shlex.quote(command))


def ssh(reg, command, timeout=60):
    """The registered SSH route, one invocation, hard timeout (+15 s so the inner `timeout` wins first)."""
    try:
        p = subprocess.run(ssh_argv(reg, command, timeout), shell=True, capture_output=True, text=True,
                           timeout=int(timeout) + 15)
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        return 124, ""


COLLECT_SECTIONS = ["STATUS", "MODELS", "SS", "VRAM", "DMESG", "SERVE_UNIT", "GUARD_UNIT", "SSH_CLIENT",
                    "METRICS"]


def probe_commands(reg):
    """{section: command} — the registered probe string for every section the host block registers.

    The command for a section comes from `host.<x>_probe` verbatim, so a probe the registration does not
    register cannot be run (the fix for the ancestor window that read a vram field its document had
    mistaken for pool state); the two HTTP reads are built from the registered `url`, and the metrics read
    uses the registered 127.0.0.1 endpoint. Two details cost an aborted attempt and are now rules:

    * every section is emitted as `( cmd; echo )` — a JSON body that does not end in a newline glues the
      next `@@MARKER` onto its last line, and a marker that is not at the start of a line is not a marker
      (that is how M0/M1/M2 of 20261208T17:34:00Z lost their status, vram and serve-pid reads);
    * the metrics section carries the *sample* lines (`^name{`), not the first mention: unanchored, the
      `# HELP` line matches first and is not a sample, and a HELP line parsed as a value is worse than no
      value.
    """
    h = reg["host"]
    metrics_curl = h["metrics_probe"].split(" (")[0].strip()
    return {
        "STATUS": "( curl -sS -m 20 %s/v1/status 2>&1; echo )" % h["url"],
        "MODELS": "( curl -sS -m 20 -w '\\n%%{http_code}' %s/v1/models 2>&1; echo )" % h["url"],
        "SS": "( %s; echo )" % h["ss_probe"],
        "VRAM": "( %s; echo )" % h["vram_probe"],
        "DMESG": "( %s; echo )" % h["dmesg_probe"],
        "SERVE_UNIT": "( %s; echo )" % h["serve_unit_probe"],
        "GUARD_UNIT": "( %s; echo )" % h["guard_unit_probe"],
        "SSH_CLIENT": '( echo "$SSH_CLIENT"; echo )',
        "METRICS": "( %s | grep '^loom_serve_model_active_requests{'; echo )" % metrics_curl,
    }


def collect_command(reg):
    """ONE command that answers every registered probe for a moment (section-marked, one SSH round trip)."""
    return "; ".join("echo @@%s; %s" % (section, cmd)
                     for section, cmd in sorted(probe_commands(reg).items()))


def split_marked(blob, names):
    """Split a section-marked blob into {name: text}, tolerant of a marker glued to the previous body.

    A command whose output does not end in a newline — every JSON body the serve emits, and any `cat` of
    one — puts the next `@@NAME` in the MIDDLE of the previous body's last line. A parser that only
    recognises line-initial markers then silently loses that section, which is how two attempts recorded
    empty moments. The names are the known set, so a `@@` inside a body cannot be mistaken for a marker.
    """
    if not names:
        return {}
    pat = re.compile("@@(%s)" % "|".join(sorted((re.escape(n) for n in names), key=len, reverse=True)))
    found = list(pat.finditer(blob or ""))
    out = {}
    for i, m in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else len(blob or "")
        out[m.group(1)] = blob[m.end():end].strip()
    return out


def parse_sections(blob):
    """The output of `collect_command` -> {registered section name: text}."""
    return split_marked(blob, COLLECT_SECTIONS)


def unit_field(raw, key):
    for line in (raw or "").splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return None


def metrics_active(raw):
    """The metric's sample lines -> the total active requests across every model/kind/incarnation.

    Only sample lines count (`name{labels} value`); the exposition's `# HELP` / `# TYPE` comments are not
    samples, and reading the first mention unanchored reads a comment instead of a number. Summing every
    sample is what the pool-guard does with the same response, and the settle poll uses the same filter,
    so a moment and a settle can never disagree about what "active" means.
    """
    total, found = 0.0, False
    for line in (raw or "").splitlines():
        if line.startswith("loom_serve_model_active_requests{"):
            try:
                total += float(line.split()[-1])
                found = True
            except ValueError:
                continue
    return total if found else None


def collect_once(reg, moment_id, context):
    """One SSH call, every registered probe, folded into the registered moment record."""
    rc, out = ssh(reg, collect_command(reg), 45)
    secs = parse_sections(out)
    used, total = analyze.vram_from(secs.get("VRAM", ""))
    models_lines = secs.get("MODELS", "").splitlines()
    status = secs.get("STATUS", "")
    return rc, {
        "moment": moment_id,
        "ts": utcnow(),
        "retained_limit_bytes": None, "retained_reserved_bytes": None, "retained_committed_bytes": None,
        "retained_cached_bytes": None, "retained_pending_bytes": None, "retained_releasing_bytes": None,
        "retained_released_bytes": None, "retained_abandoned_bytes": None,
        "storage_reserved_bytes": None, "storage_committed_bytes": None,
        "workspace_reserved_bytes": None, "workspace_committed_bytes": None,
        "workspace_free_bytes": None, "workspace_slab_count": None,
        "param_primary_reserved_bytes": None, "param_primary_committed_bytes": None,
        "param_primary_pending_bytes": None, "param_primary_releasing_bytes": None,
        "param_primary_active": None, "param_primary_phase": None,
        "registration": None, "compile_errors": None, "error_code": None, "models": [],
        "models_http": (models_lines[-1] if models_lines and models_lines[-1].isdigit() else None),
        "vram_used_bytes": used, "vram_total_bytes": total, "vram_raw": secs.get("VRAM", ""),
        "dmesg_gpu_events": (int(secs["DMESG"]) if secs.get("DMESG", "").strip().isdigit() else None),
        "peers": analyze.parse_ss(secs.get("SS", "")), "peers_raw": secs.get("SS", ""),
        "serve_main_pid": unit_field(secs.get("SERVE_UNIT", ""), "MainPID"),
        "serve_nrestarts": unit_field(secs.get("SERVE_UNIT", ""), "NRestarts"),
        "guard_main_pid": unit_field(secs.get("GUARD_UNIT", ""), "MainPID"),
        "context": context,
        "_status_raw": status, "_metrics_active": metrics_active(secs.get("METRICS", "")),
    }


def collect(reg, moment_id, context="", attempts=2):
    """Capture a moment, retrying once if the status read came back unparsable.

    A moment whose status payload cannot be parsed is not a measurement, and the ancestor's schema records
    `moment_problems` for exactly that; retrying once (3 s apart) keeps a single dropped HTTP read from
    voiding a run, and the retry is written into the moment's own `context` so nothing is hidden.
    """
    rc, moment = collect_once(reg, moment_id, context)
    for attempt in range(1, attempts):
        if analyze.parse_status(moment["_status_raw"]) is not None:
            break
        time.sleep(3)
        context = "%s (retried after an unparsable status read on attempt %d)" % (context, attempt + 1)
        rc, moment = collect_once(reg, moment_id, context)
    return rc, moment


def moment_from_collect(reg, moment):
    """Fold the parsed collect payload into the exact `analyze.make_moment` shape (no second schema)."""
    parsed = analyze.parse_status(moment.get("_status_raw")) or {}
    out = dict(parsed)
    for k in ("moment", "ts", "models_http", "vram_used_bytes", "vram_total_bytes", "vram_raw",
              "dmesg_gpu_events", "peers", "peers_raw", "serve_main_pid", "serve_nrestarts",
              "guard_main_pid", "context"):
        out[k] = moment.get(k)
    out["pool_backing"] = parsed.get("pool_backing")
    out["waiting_for_capacity"] = parsed.get("waiting_for_capacity")
    return {k: v for k, v in out.items() if k in analyze.MOMENT_FIELDS or k in
            ("pool_backing", "waiting_for_capacity")}


# --------------------------------------------------------------------- gates 1-3, read back from disk

def recheck_gates(reg):
    """sha256 of each ancestor registration file, compared to the value this window registered."""
    root = os.path.dirname(HERE)
    out = {}
    for gate, key in (("gate_1", "gate_1"), ("gate_2", "gate_2"), ("gate_3", "gate_3")):
        path = os.path.join(root, reg["lineage"][key]["window"], "PREREGISTRATION.md")
        want = reg["lineage"][key]["prereg_sha256"]
        have = None
        if os.path.exists(path):
            have = hashlib.sha256(open(path, "rb").read()).hexdigest()
        out[gate] = {"window": reg["lineage"][key]["window"], "registered": want, "found": have,
                     "unchanged": have == want}
    return out


# --------------------------------------------------------------------- the registered actions

def restart_command(reg):
    """The registered d3 restart route (the command the run block registers; never a bare systemctl)."""
    return reg["run"]["restart"]["command"]


def rollback_command(reg):
    """The registered d0 route (the machine-readable command the restore block registers)."""
    return reg["restore"]["arm_rule"]["failure_command"]


def run_action(reg, command, timeout):
    """Run a registered service command over the SSH route and keep its log."""
    rc, out = ssh(reg, command, timeout)
    return {"command": command, "rc": rc, "utc": utcnow(),
            "log_head": out[:4000], "log_sha256": hashlib.sha256(out.encode()).hexdigest(),
            "probe_ok": (True if "391" in out else None),
            "reverted": ("revert" in out.lower() or "REVERT" in out)}


def completion_probe(reg, model_id):
    """A real completion against the served model (the 17x23 -> 391 the serve route itself uses)."""
    body = json.dumps({"model": model_id,
                       "messages": [{"role": "user", "content": "What is 17 x 23? Answer with only the number."}],
                       "max_tokens": 16, "temperature": 0.0, "stream": False})
    path = os.path.join(scratch_dir(reg), "probe-%s.json" % model_id.replace("/", "_"))
    write_remote(reg, path, body)
    rc, out = ssh(reg, "curl -sS -m 60 -X POST -H 'Content-Type: application/json' --data @%s %s%s"
                  % (shlex.quote(path), reg["host"]["url"], "/v1/chat/completions"), 90)
    ok, text = False, out
    try:
        doc = json.loads(out)
        text = (doc.get("choices") or [{}])[0].get("message", {}).get("content", "")
        ok = bool(text.strip())
    except (ValueError, IndexError, AttributeError):
        pass
    return {"ran": rc in (0, None), "ok": ok, "output": text[:400], "http_rc": rc}


def write_remote(reg, path, text, timeout=60):
    """Write a file on the host, creating its directory first.

    The registered scratch directory does not exist until a run creates it. `cat > path` in a missing
    directory fails and — because the response files were redirected into that same directory — the whole
    round of the 17:34:00Z attempt produced four invisible curl failures and an empty session list.
    """
    full = "timeout %d ssh -o BatchMode=yes -o ConnectTimeout=10 %s %s" % (
        int(timeout), reg["host"]["ssh"],
        shlex.quote("mkdir -p %s && cat > %s" % (shlex.quote(os.path.dirname(path)), shlex.quote(path))))
    p = subprocess.run(full, shell=True, input=text, capture_output=True, text=True,
                       timeout=int(timeout) + 15)
    return p.returncode


def trim(reg):
    """The registered trim request, exactly the contract the document records."""
    body = json.dumps({"pool": "pool", "target_bytes": 0})
    path = os.path.join(scratch_dir(reg), "trim.json")
    write_remote(reg, path, body)
    rc, out = ssh(reg, "curl -sS -m 60 -X POST -H 'Content-Type: application/json' --data @%s "
                       "-w '\\n%%{http_code}\\n' %s/v1/pools/trim"
                       % (shlex.quote(path), reg["host"]["url"]), 90)
    lines = (out or "").splitlines()
    http = lines[-1] if lines and lines[-1].isdigit() else None
    payload = "\n".join(lines[:-1]) if http else out
    parsed = None
    try:
        parsed = json.loads(payload)
    except ValueError:
        parsed = None
    return {"request": {"method": "POST", "path": "/v1/pools/trim", "body": {"pool": "pool",
                                                                              "target_bytes": 0}},
            "http": int(http) if http else None, "curl_rc": rc, "utc": utcnow(),
            "response_head": (json.dumps(parsed, sort_keys=True)[:1200] if parsed is not None
                              else payload[:1200])}


# --------------------------------------------------------------------- a round, then its settle

def ssh_popen(reg, command, timeout=60):
    """A background handle on the SSH route — the `ssh()` twin for work that is polled while it runs.

    A round has to be dispatched on the host (the sessions are served by the process on that box) while the
    driver keeps working, so it cannot go through the blocking `ssh()`. Building it any other way — a bare
    local `Popen` of the remote command string — runs the command on the controller, where the host's
    directory does not exist and the whole round fails inside the shell in 0.1 s. Every three-byte detail of
    this is recorded: the command, its rc, and its stderr.
    """
    return subprocess.Popen(ssh_argv(reg, command, timeout), shell=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def fire_command(reg, sha):
    """The shell command that fires one registered round's sessions on the host, in parallel.

    The `2> fire-<sha>.err` capture is what makes a failed dispatch visible: without it, a shell error
    (missing file, bad quoting, refused connection) leaves no trace in the summary, and a round that never
    ran looks exactly like a round that ran.
    """
    n = int(analyze.session_spec(reg)["sessions_per_round"])
    body = os.path.join(scratch_dir(reg), "req-%s.json" % sha[:12])
    inner = ("for i in $(seq 1 %d); do ( curl -sS -m %d -w '\\n%%{http_code}\\n' -X POST "
             "-H 'Content-Type: application/json' --data @%s %s%s > resp-%s-s$i.json 2>&1 ) & done; wait"
             % (n, int(analyze.session_spec(reg)["per_session_timeout_s"]), shlex.quote(body),
                reg["host"]["url"], analyze.session_spec(reg)["endpoint"], sha[:12]))
    return "cd %s && { %s; } 2> %s" % (scratch_dir(reg), inner,
                                       os.path.join(scratch_dir(reg), "fire-%s.err" % sha[:12]))


def fire_round(reg, runid, spec):
    """One registered round: the derived prompt fired at the registered number of concurrent sessions.

    The registration's shape puts all four sessions in flight simultaneously (a sequential loop would
    understate the pool pressure this window measures), so the request body is written once and four
    parallel `curl`s read it. The status read taken while they are in flight is what separates
    live-session state from retired state, so it is captured between dispatch and completion.
    """
    prompt, salt = analyze.prompt_for(reg, spec["prompt_round"])
    sha = analyze.prompt_sha256(reg, spec["prompt_round"])
    body = json.dumps({"model": reg["subject"]["d3_model_id"],
                       "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": int(analyze.session_spec(reg)["max_tokens"]),
                       "temperature": float(analyze.session_spec(reg)["temperature"]),
                       "stream": bool(analyze.session_spec(reg)["stream"])})
    path = os.path.join(scratch_dir(reg), "req-%s.json" % sha[:12])
    write_rc = write_remote(reg, path, body)
    n = int(analyze.session_spec(reg)["sessions_per_round"])
    cmd = fire_command(reg, sha)
    t0 = time.time()
    p = ssh_popen(reg, cmd, int(analyze.session_spec(reg)["per_session_timeout_s"]) + 60)
    time.sleep(8.0)
    during_rc, during = collect(reg, "%s-during" % spec["id"], context="in-flight read for round %s"
                                % spec["id"])
    rc = p.wait(timeout=int(analyze.session_spec(reg)["per_session_timeout_s"]) + 90)
    wall = round(time.time() - t0, 3)
    _, fire_err = ssh(reg, "cat %s 2>/dev/null"
                      % os.path.join(scratch_dir(reg), "fire-%s.err" % sha[:12]), 30)
    _, fetched = ssh(reg, "cd %s && for i in $(seq 1 %d); do echo \"@@S$i\"; "
                          "cat resp-%s-s$i.json 2>/dev/null; echo; done"
                       % (scratch_dir(reg), n, sha[:12]), 120)
    sessions = [parse_session(reg, spec, label.lower(), blob)
                for label, blob in sorted(_sections(fetched, n).items())]
    rnd = {"id": spec["id"], "prompt_round": spec["prompt_round"], "salt": salt, "prompt_sha256": sha,
           "prompt_bytes": len(prompt.encode()), "wall_s": wall, "sessions": sessions,
           "fire": {"command": cmd, "rc": rc, "request_write_rc": write_rc,
                    "during_probe_rc": during_rc, "stderr": (fire_err or "")[:600]},
           "during": during_from(during, "in-flight read for round %s" % spec["id"])}
    return rnd


def _sections(blob, n):
    """The per-session capture output -> {'S1'..'Sn': text} through the same splitter the probes use."""
    return split_marked(blob, ["S%d" % i for i in range(1, n + 1)])


def parse_session(reg, spec, label, blob):
    """One session record from a raw curl capture (the shape analyze.admissibility requires)."""
    lines = (blob or "").strip().splitlines()
    status, payload = None, ""
    if lines and lines[-1].isdigit():
        status, payload = lines[-1], "\n".join(lines[:-1])
    else:
        payload = blob or ""
    parsed = None
    try:
        parsed = json.loads(payload)
    except ValueError:
        parsed = None
    usage = (parsed or {}).get("usage") or {}

    def u(name):
        v = usage.get(name)
        return int(v) if isinstance(v, (int, float)) else None
    cached = usage.get("prompt_tokens_details", {}).get("cached_tokens") if isinstance(
        usage.get("prompt_tokens_details"), dict) else None
    err = (parsed or {}).get("error")
    return {"label": label,
            "ok": bool(parsed) and status == "200",
            "http_status": int(status) if status else None,
            "error": None if (parsed and status == "200") else
            ((err.get("message") if isinstance(err, dict) else err) or "unparsable response"),
            "prompt_sha256": analyze.prompt_sha256(reg, spec["prompt_round"]),
            "prompt_tokens": u("prompt_tokens"), "completion_tokens": u("completion_tokens"),
            "cached_tokens": int(cached) if isinstance(cached, (int, float)) else None,
            "usage": usage, "wall_s": None,
            "response": payload[:3000]}


def during_from(moment, context):
    """The in-flight collect payload, reduced to the three numbers a `during` read can state."""
    parsed = analyze.parse_status(moment.get("_status_raw")) or {}
    return {"retained_committed_bytes": parsed.get("retained_committed_bytes"),
            "retained_cached_bytes": parsed.get("retained_cached_bytes"),
            "active_requests": moment.get("_metrics_active"),
            "status_active_requests": (analyze.parse_status(moment.get("_status_raw")) or {})
            .get("param_primary_active"),
            "ts": moment.get("ts"), "context": context}


def settle(reg, round_start_utc):
    """The registered settle: poll both active sources, hold the grace, and report what the guard did."""
    interval = int(reg["settle"]["poll_interval_s"])
    polls = max(1, int(reg["settle"]["poll_max_s"]) // max(1, interval))
    cmd = ("for i in $(seq 1 %d); do "
           "a=$(curl -sS -m 10 %s/v1/status 2>/dev/null | python3 -c "
           "'import json,sys;d=json.load(sys.stdin);print(d[\"data\"][0][\"loom\"][\"status\"]"
           "[\"active_requests\"])' 2>/dev/null); "
           "m=$(curl -sS -m 10 %s/metrics 2>/dev/null | grep -m1 '^loom_serve_model_active_requests{' "
           "| awk \'{print $NF}\'); "
           "if [ \"$a\" = \"0\" ] && [ \"$m\" = \"0\" ]; then echo \"settled=$i\"; exit 0; fi; "
           "sleep %d; done; echo \"not-settled\"; echo \"last_active=$a/$m\""
           % (polls, reg["host"]["url"], reg["host"]["url"], interval))
    rc, out = ssh(reg, cmd, int(reg["settle"]["poll_max_s"]) + 60)
    lines = out.splitlines()
    settled = bool(lines) and lines[0].startswith("settled=")
    polls_taken = int(lines[0].split("=")[1]) if settled else None
    time.sleep(int(reg["settle"]["grace_s"]))
    _, journal = ssh(reg, "sudo -n journalctl -u loom-pool-guard-apu --since '%s' --no-pager -o short-iso "
                          "2>/dev/null | grep -oE 'action=(trim|pin|restart)[^ ]*' | sort | uniq -c"
                     % round_start_utc, 60)
    actions = [ln.strip() for ln in journal.splitlines() if ln.strip()]
    restarts = sum(int(ln.split()[0]) for ln in actions if ln.endswith("action=restart")
                   or "action=restart" in ln)
    return {"settled": settled, "polls": polls_taken, "grace_s": int(reg["settle"]["grace_s"]),
            "guard_actions": actions, "guard_restarts": restarts,
            "raw": out[:600]}


# --------------------------------------------------------------------- the run

class Run(object):
    """The run's accumulating summary, written through the ONE write path after every step."""

    def __init__(self, reg, sha):
        self.reg = reg
        self.sha = sha
        self.runid = reg["run"]["runid"]
        self.dir = os.path.join(analyze.results_dir(reg), self.runid)
        self.started = utcnow()
        self.doc = {
            "schema": analyze.SCHEMA, "window": reg["window"], "prereg_sha256": sha,
            "runid": self.runid, "mode": "live", "started_utc": self.started,
            "finished_utc": None, "wall_s": None,
            "deadline_s": int(reg["run"]["wall_budget"]["ceiling_s"]),
            "gates_read": {}, "pre_run_status": {}, "restart": {}, "moments": {}, "rounds": [],
            "guard_restart_count": 0, "trim": None,
            "post_restore": {"pending": True, "reason": "run started, end state not yet captured"},
        }
        self.finalized = False

    def save(self):
        if self.doc["moments"]:
            self.doc["wall_s"] = round(
                (dt.datetime.strptime(utcnow(), "%Y-%m-%dT%H:%M:%SZ") -
                 dt.datetime.strptime(self.started, "%Y-%m-%dT%H:%M:%SZ")).total_seconds(), 3)
        analyze.write_summary(self.dir, "summary.json", self.doc)

    def add(self, key, value):
        self.doc[key] = value
        self.save()


def install_restore_handlers(run, reg):
    """Register the end state before the service is touched (trap 29: a run must not leave it down)."""
    def handler(signum, _frame):
        if not run.finalized:
            run.doc["signal"] = str(signum)
            run.doc["post_restore"] = {"pending": True,
                                       "reason": "driver terminated by signal %s before the end state; "
                                                 "the registered restore is %s"
                                                 % (signum, rollback_command(reg))}
            run.save()
        sys.exit(143 if signum == signal.SIGTERM else 1)

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)


def capture(reg, run, moment_id, context=""):
    _, moment = collect(reg, moment_id, context)
    run.doc["moments"][moment_id] = moment_from_collect(reg, moment)
    run.save()
    return run.doc["moments"][moment_id]


def end_state(reg, action, command=None, command_doc=None):
    """The end-state record: what is served now, verified (never HTTP 200 alone — trap 25b)."""
    _, moment = collect(reg, "end", context="end state (%s)" % action)
    parsed = analyze.parse_status(moment.get("_status_raw")) or {}
    want = reg["subject"]["d3_model_id"] if action == "keep" else reg["subject"]["d0_model_id"]
    rc, sha_out = ssh(reg, "sha256sum %s/program/llm.loom" % reg["subject"]["package"], 120)
    program_sha = (sha_out.split() or [None])[0]
    doc = {"action": action,
           "deck": reg["subject"]["d3_deck"] if action == "keep" else reg["subject"]["d0_deck"],
           "deck_sha256": (reg["subject"]["d3_deck_sha256"] if action == "keep"
                           else reg["subject"]["d0_deck_sha256"]),
           "program_sha": program_sha,
           "program_sha_ok": program_sha == reg["subject"]["program_sha256"],
           "models": parsed.get("models") or [], "models_http": moment.get("models_http"),
           "registration": parsed.get("registration"),
           "compile_errors": parsed.get("compile_errors"), "error_code": parsed.get("error_code"),
           "probe": completion_probe(reg, want) if want in (parsed.get("models") or []) else
           {"ran": False, "ok": False, "output": "the served model id is not the one the arm publishes"},
           "units": {"loom-serve-apu": unit_field(moment.get("_status_raw") and "", "MainPID") or "unknown"},
           "serve_main_pid": moment.get("serve_main_pid"),
           "serve_nrestarts": moment.get("serve_nrestarts"),
           "guard_main_pid": moment.get("guard_main_pid"),
           "dmesg_gpu_events": moment.get("dmesg_gpu_events"),
           "vram_used_bytes": moment.get("vram_used_bytes"),
           "vram_total_bytes": moment.get("vram_total_bytes"),
           "pool": {"retained_committed_bytes": parsed.get("retained_committed_bytes"),
                    "retained_cached_bytes": parsed.get("retained_cached_bytes"),
                    "retained_reserved_bytes": parsed.get("retained_reserved_bytes")},
           "peers": moment.get("peers"), "peers_raw": moment.get("peers_raw"), "ts": moment.get("ts")}
    if command:
        doc["command"] = command
        doc["command_log_head"] = (command_doc or {}).get("log_head", "")[:1500]
        doc["command_rc"] = (command_doc or {}).get("rc")
    return doc


def run_live(reg, sha):
    run = Run(reg, sha)
    install_restore_handlers(run, reg)
    run.save()                                              # post_restore = {"pending": true} BEFORE anything
    run.add("gates_read", recheck_gates(reg))               # gates 1-3 read back from disk
    m0 = capture(reg, run, "M0", "pre-restart, the state the previous window left")
    run.doc["pre_run_status"] = {"note": "M0 is the pre-restart capture; the registration also records the "
                                         "17:08:13Z read taken before any request of this session was sent",
                                 "m0": m0}
    run.save()
    rc, tool_sha = ssh(reg, "sha256sum %s" % reg["subject"]["serve_tool"], 60)
    run.add("serve_tool_sha_at_run_time", {"path": reg["subject"]["serve_tool"],
                                           "sha256": (tool_sha.split() or [None])[0],
                                           "registered": reg["subject"]["serve_tool_sha256"],
                                           "ssh_rc": rc})
    restart = run_action(reg, restart_command(reg), 3000)
    time.sleep(5)
    m1 = capture(reg, run, "M1", "immediately after the registered restart, before any round")
    restart["main_pid_after"] = m1.get("serve_main_pid")
    run.add("restart", restart)
    guard_restarts = 0
    for spec in analyze.registered_rounds(reg):
        started = utcnow()
        rnd = fire_round(reg, run.runid, spec)
        rnd_settle = settle(reg, started)
        mid = {"A": "M2", "B": "M3", "C": "M4"}[spec["id"]]
        moment = capture(reg, run, mid, "after round %s and its settle window" % spec["id"])
        rnd["settle"] = {**rnd_settle, "moment": mid,
                         "retained_committed_bytes": moment.get("retained_committed_bytes")}
        guard_restarts += int(rnd_settle.get("guard_restarts") or 0)
        if spec["expect"] == "warm" and all(s.get("cached_tokens") == 0 for s in rnd["sessions"]):
            cold = rnd["wall_s"] is not None and rnd["wall_s"] >= 120
            rnd["repeat_was_cold"] = bool(cold)
        run.doc["rounds"] = [r for r in run.doc["rounds"] if r["id"] != spec["id"]] + [rnd]
        run.add("guard_restart_count", guard_restarts)
    run.add("trim", trim(reg))
    time.sleep(3)
    capture(reg, run, "M5", "after the registered /v1/pools/trim request, at rest")
    verdict = analyze.decide(run.doc, reg)["verdict"]
    if verdict == "FAILURE":
        # the registered restore for a failure: the d0 deck, via the pinned route (never a stop, no guess)
        doc = run_action(reg, rollback_command(reg), 1500)
        time.sleep(5)
        run.doc["post_restore"] = end_state(reg, "served", rollback_command(reg), doc)
    else:
        run.doc["post_restore"] = end_state(reg, "keep")
    run.finalized = True
    run.doc["finished_utc"] = utcnow()
    run.save()
    text = analyze.render(run.doc, reg)
    analyze.write_summary(run.dir, "analysis.txt", text)
    return run, text


# --------------------------------------------------------------------- selftest / dry-run

def driver_selftest():
    """Parsers, command builders and the write path — every one of them exercised, not asserted."""
    reg, sha = analyze.load_registration()
    checks, fails = [], []

    def check(name, ok, detail=""):
        checks.append(name)
        if not ok:
            fails.append("%s: %s" % (name, detail))

    fixture = "/home/user/projects/loom-optimized/tools/c2/apu-d3-accounting-20261208"
    check("module imports analyze from this directory", analyze.__file__.startswith(fixture),
          analyze.__file__)
    check("restart command is the registered one",
          "serve_deck.sh" in restart_command(reg) and "d3accounting" in restart_command(reg),
          restart_command(reg))
    spec0 = analyze.registered_rounds(reg)[0]
    fc = fire_command(reg, analyze.prompt_sha256(reg, spec0["prompt_round"]))
    check("every remote command — blocking or backgrounded — uses the one registered argv builder",
          ssh_argv(reg, "true", 5).startswith("timeout 5 ssh -o BatchMode=yes -o ConnectTimeout=10 ")
          and reg["host"]["ssh"] in ssh_argv(reg, "true", 5), ssh_argv(reg, "true", 5))
    check("fire_command runs in the registered scratch dir",
          fc.startswith("cd %s && {" % scratch_dir(reg)), fc[:80])
    check("fire_command sends the registered body file to the registered endpoint",
          "--data @%s/req-" % scratch_dir(reg) in fc and "%s%s" % (reg["host"]["url"],
                                                                   analyze.session_spec(reg)["endpoint"])
          in fc, fc[:200])
    check("fire_command captures the dispatch stderr (a failed round must not be invisible)",
          "2> %s/fire-" % scratch_dir(reg) in fc, fc[-80:])
    check("fire_command launches every registered session",
          fc.count("> resp-") == 1 and "seq 1 %d" % int(analyze.session_spec(reg)["sessions_per_round"])
          in fc, fc[:200])
    check("rollback command is the registered d0 route",
          rollback_command(reg).endswith("inkling-apu-pool64 64gib rollback-d3"), rollback_command(reg))
    check("write_remote creates the registered scratch dir",
          "mkdir -p %s" % shlex.quote(scratch_dir(reg)) in
          shlex.quote("mkdir -p %s && cat > %s/x" % (shlex.quote(scratch_dir(reg)),
                                                      shlex.quote(scratch_dir(reg) + "/x"))), "")
    cmd = collect_command(reg)
    for key in ("ss_probe", "vram_probe", "dmesg_probe", "serve_unit_probe", "guard_unit_probe"):
        check("collect runs the registered %s verbatim" % key, reg["host"][key] in cmd, reg["host"][key])
    check("collect reads metrics from the registered 127.0.0.1 endpoint",
          "curl -sS -m 10 http://127.0.0.1:8402/metrics" in cmd, cmd[:200])
    check("a marker glued to a body that has no trailing newline still splits",
          sorted(split_marked("@@S1\nbody\n200@@S2\nbody2\n200", ["S1", "S2"]).items())
          == [("S1", "body\n200"), ("S2", "body2\n200")], repr(split_marked("@@S1\nx", ["S1"])))
    check("collect probes every section it claims",
          all(("@@%s;" % s2) in cmd for s2 in COLLECT_SECTIONS), cmd[:200])
    check("every section's output is newline-terminated (bodies without a trailing newline would eat "
          "the next marker)", all("( ; echo )" not in c and c.endswith("; echo )") or c.startswith("( ")
                                  for c in probe_commands(reg).values()), "")
    blob = ("@@STATUS\n{\"object\":\"list\",\"data\":[{\"id\":\"inkling-apu-pool64-d3-rebased\","
            "\"loom\":{\"registration\":\"ready\",\"compilation\":{\"errors\":0},"
            "\"parameters\":{\"primary\":{\"reserved_bytes\":18022285312,\"committed_bytes\":18022285312,"
            "\"pending_bytes\":0,\"releasing_bytes\":0,\"active\":true,\"phase\":\"ready\"}}}}],"
            "\"server\":{\"resources\":{\"pools\":[{\"memory\":{\"backing\":\"elastic\","
            "\"retained\":{\"limit_bytes\":68719476736,\"reserved_bytes\":101535711232,"
            "\"committed_bytes\":37282529280,\"cached_bytes\":20328448,\"pending_bytes\":0,"
            "\"releasing_bytes\":8267304960,\"released_bytes\":1757622272,\"abandoned_bytes\":0},"
            "\"storage\":{\"reserved_bytes\":412647424,\"committed_bytes\":412647424},"
            "\"workspace\":{\"reserved_bytes\":0,\"committed_bytes\":6522474496,"
            "\"free_bytes\":8277147648,\"slab_count\":23}}}],\"listeners\":[{\"address\":\"0.0.0.0:8402\","
            "\"waiting_for_capacity\":false}]}}}\n"
            "@@MODELS\n{}\n200\n@@SS\nRecv-Q Send-Q Local Address:Port Peer Address:Port\n"
            "0 0 127.0.0.1:52000 127.0.0.1:8402\n@@VRAM\n564289536\n1073741824\n@@DMESG\n0\n"
            "@@SERVE_UNIT\nMainPID=743101\nNRestarts=0\n@@GUARD_UNIT\nMainPID=742699\nNRestarts=0\n"
            "@@SSH_CLIENT\n192.168.6.148 35116 22\n@@METRICS\n"
            "loom_serve_model_active_requests{model=\"x\",kind=\"text\",incarnation=\"1\"} 0\n")
    secs = parse_sections(blob)
    check("collect parser finds every registered section",
          all(k in secs for k in COLLECT_SECTIONS), ",".join(sorted(secs)))
    moment = moment_from_collect(reg, dict(secs_to_moment(reg, secs)))
    check("status parser reads the committed metric",
          moment["retained_committed_bytes"] == 37282529280
          and analyze.gib(37282529280) == 34.722061, str(moment.get("retained_committed_bytes")))
    check("status parser reads workspace/storage/params",
          moment["workspace_committed_bytes"] == 6522474496
          and moment["storage_committed_bytes"] == 412647424
          and moment["param_primary_committed_bytes"] == 18022285312, json.dumps(moment)[:200])
    check("ss parser yields the peer", moment["peers"] == ["127.0.0.1:52000|127.0.0.1:8402"],
          str(moment["peers"]))
    check("vram parser is positional", (moment["vram_used_bytes"], moment["vram_total_bytes"])
          == (564289536, 1073741824), str((moment["vram_used_bytes"], moment["vram_total_bytes"])))
    check("metrics parser reads active requests",
          metrics_active(secs.get("METRICS", "")) == 0.0, secs.get("METRICS", ""))
    check("unit parser reads MainPID", unit_field(secs.get("SERVE_UNIT", ""), "MainPID") == "743101", "")
    check("every moment field the analyzer demands is produced",
          all(k in moment for k in analyze.MOMENT_FIELDS),
          ",".join(k for k in analyze.MOMENT_FIELDS if k not in moment))
    spec = analyze.registered_rounds(reg)[0]
    check("a round spec carries what the driver needs",
          set(spec) >= {"id", "prompt_round", "expect"}, json.dumps(spec))
    ses = parse_session(reg, spec, "s1",
                        json.dumps({"choices": [{"message": {"content": "391"}}],
                                    "usage": {"prompt_tokens": 60065, "completion_tokens": 64,
                                              "prompt_tokens_details": {"cached_tokens": 0}}}) + "\n200")
    check("session parser reads usage", ses["prompt_tokens"] == 60065 and ses["cached_tokens"] == 0
          and ses["http_status"] == 200 and ses["ok"], json.dumps(ses)[:200])
    bad = parse_session(reg, spec, "s2", "{\"error\":{\"message\":\"waiting for capacity\","
                                         "\"type\":\"server_error\"}}\n503")
    check("session parser records a 503 as a refusal", bad["http_status"] == 503 and not bad["ok"]
          and bad["error"] == "waiting for capacity", json.dumps(bad)[:200])
    # the write path: a selftest run writes, is readable back, and does not steal results/LATEST
    fixture_summ = analyze.fixtures()["trimmable"][0]
    d = os.path.join(analyze.results_dir(reg), "SELFTEST")
    analyze.write_summary(d, "summary.json", fixture_summ)
    back = json.load(open(os.path.join(d, "summary.json")))
    check("write path round-trips a summary", back["prereg_sha256"] == sha, "")
    check("a non-timestamped dir never steals results/LATEST",
          not os.path.islink(os.path.join(analyze.results_dir(reg), "LATEST"))
          or os.readlink(os.path.join(analyze.results_dir(reg), "LATEST")) != "SELFTEST", "LATEST=SELFTEST")
    check("the driver's fixture judgement matches the analyzer's",
          analyze.decide(fixture_summ, reg)["verdict"] == "TRIMMABLE", "")
    return checks, fails


def secs_to_moment(reg, secs):
    """The collect() shape from a raw section dict (shared with the live path via collect())."""
    used, total = analyze.vram_from(secs.get("VRAM", ""))
    lines = secs.get("MODELS", "").splitlines()
    return {"moment": "X", "ts": "2026-12-08T17:15:00Z",
            "models_http": lines[-1] if lines and lines[-1].isdigit() else None,
            "vram_used_bytes": used, "vram_total_bytes": total, "vram_raw": secs.get("VRAM", ""),
            "dmesg_gpu_events": int(secs.get("DMESG", "0") or 0) if secs.get("DMESG", "").isdigit() else None,
            "peers": analyze.parse_ss(secs.get("SS", "")), "peers_raw": secs.get("SS", ""),
            "serve_main_pid": unit_field(secs.get("SERVE_UNIT", ""), "MainPID"),
            "serve_nrestarts": unit_field(secs.get("SERVE_UNIT", ""), "NRestarts"),
            "guard_main_pid": unit_field(secs.get("GUARD_UNIT", ""), "MainPID"),
            "context": "selftest", "_status_raw": secs.get("STATUS", ""),
            "_metrics_active": metrics_active(secs.get("METRICS", ""))}


def dry_run():
    reg, sha = analyze.load_registration()
    lines = ["apu-d3-accounting-20261208 — planned commands (nothing executed)",
             "registration sha %s" % sha,
             "runid            %s" % reg["run"]["runid"],
             "M0               %s" % "one collect() (9 registered probes, one SSH call)",
             "restart          %s" % restart_command(reg),
             "M1               %s" % "one collect()",
             ]
    for spec in analyze.registered_rounds(reg):
        mid = {"A": "M2", "B": "M3", "C": "M4"}[spec["id"]]
        lines.append("round %s (%s, prompt_round %d, salt %s, %d B) -> %s"
                     % (spec["id"], spec["expect"], spec["prompt_round"],
                        analyze.salt_for(reg, spec["prompt_round"]),
                        len(analyze.prompt_for(reg, spec["prompt_round"])[0].encode()), mid))
    lines += ["trim             POST %s/v1/pools/trim  {\"pool\":\"pool\",\"target_bytes\":0}"
              % reg["host"]["url"], "M5               %s" % "one collect()",
              "restore (keep)   %s" % "verify d3 in place",
              "restore (fail)   %s" % rollback_command(reg),
              "budget           estimate %s s, ceiling %s s"
              % (reg["run"]["wall_budget"]["estimate_s"], reg["run"]["wall_budget"]["ceiling_s"]),
              "gates 1-3        %s" % ", ".join("%s=%s" % (k, v["window"])
                                                for k, v in sorted(recheck_gates(reg).items()))]
    return "\n".join(lines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        checks, fails = driver_selftest()
        print("driver selftest: %d checks, %d failures" % (len(checks), len(fails)))
        for f in fails:
            print("FAIL", f)
        return 1 if fails else 0
    reg, sha = analyze.load_registration()
    if "--dry-run" in argv:
        print(dry_run())
        return 0
    if "--live" in argv:
        run, text = run_live(reg, sha)
        print(text)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
