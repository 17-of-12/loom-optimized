#!/usr/bin/env python3
"""The execution side of apu-d3-exhaustion-20261208 — second, different d3 gate on strix-play.

WHAT THIS DRIVER DOES. Probes the host, asks the registered pre-flight gate (`analyze.build_gate`), and if
the gate passes: serves the registered d3 deck with the pinned serve tool, runs the registered rounds of
distinct content, restores the d0 deck, and hands the finished summary to `analyze.py` for the verdict.
Every exit path — including SIGINT, SIGTERM and an exception mid-round — goes through the restore
(`restore.register` before anything is served; trap 29: *a window that can leave production down is not a
window*).

WHAT IT DOES NOT DO. It does not own a second copy of anything. The thresholds, the prompt rule, the gate
table, the summary field lists and the verdict all come from `analyze.py`, which reads
`PREREGISTRATION.md`:

    from analyze import load_registration, shape, prompt_for, base_state, build_gate,
                        peer_peers, write_summary, f

The ancestor driver (`../apu-d3pool-residency-20261208/driver.py`) is why: its `GATE_IMPL` and `shape()`
were second implementations of things its own registration already stated — Amend 1 recorded "a gate table
whose thresholds differed from the registered ones", and its prompt builder had drifted from the registered
`prompt_rule` too (no salt at all, so every burst asked the same question and the pool's prefix cache
answered burst 2). Here the driver *imports* the rule it executes, so a run cannot be executed against one
rule and judged against another.

  gate   [--state FILE] [--ss TEXT|FILE]   probe only: write results/<runid>/gate.json (+ analysis), serve
                                           nothing. A refused pre-flight still produces a full record.
  run    [--state FILE] [--dry-run]        the registered sequence. `--dry-run` prints the plan and writes
                                           nothing; `--state FILE` builds the run from a captured host state
                                           instead of ssh (used by the verifier and by the synthetics).
  analyze [results/<runid>/summary.json]   re-render analysis.txt (defaults to results/LATEST).
  selftest                                 every synthetic summary the registration defines, written and
                                           judged through these exact code paths.
"""
import concurrent.futures
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import analyze                                                # the registration, the gate, the verdicts

RESULTS_ROOT = os.path.join(HERE, "results")
STATE = {"results": None, "finalized": False, "restored": False, "summary": None, "t0": None}


# ------------------------------------------------------------------------------- plumbing

def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def runid_now():
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def load_reg():
    """(registration, sha) — the same call the analyzer makes, so driver and analyzer cannot pair with
    different files (`analyze.doc_path()`, i.e. `PG_DOC` or this directory's PREREGISTRATION.md)."""
    return analyze.load_registration()


def ssh(cmd, timeout, reg):
    """One ssh invocation with a hard timeout (AGENTS §7: bound anything that can hang; trap 29: a run
    that can hang is not a run)."""
    try:
        p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15",
                            reg["host"]["ssh"], cmd], capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return 124, out, "%s\nTIMEOUT after %ss" % (err, timeout)
    except OSError as exc:
        return 127, "", "%s: %s" % (type(exc).__name__, str(exc)[:200])


def http_get(path, timeout, reg):
    """GET one registered endpoint. A dead service is data, not a crash: rc 0 plus the exception text."""
    try:
        with urllib.request.urlopen(reg["host"]["url"] + path, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except Exception as exc:                                   # noqa: BLE001 — 503s and resets are results
        body = ""
        if isinstance(exc, urllib.error.HTTPError):
            try:
                body = exc.read().decode()[:400]
            except Exception:                                  # noqa: BLE001
                body = ""
        return getattr(exc, "code", 0) or 0, {"error": "%s: %s" % (type(exc).__name__,
                                                                    str(exc)[:200]), "body": body}


def sha_local(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def sha_on_box(path, reg):
    rc, out, _ = ssh("sha256sum %s 2>/dev/null | cut -d' ' -f1" % path,
                     reg["serve_tool_timeouts"]["sha256_s"], reg)
    return out.strip() if rc == 0 and out.strip() else None


def artifact(name, doc):
    """Every artefact this driver writes goes through `analyze.write_summary`: `.tmp` + fsync + rename,
    plus the `results/LATEST` symlink update (trap 36 — an analysis must never attach to the wrong run)."""
    if not STATE["results"]:
        raise SystemExit("driver: no run directory yet")
    analyze.write_summary(STATE["results"], name, doc)


def write_log(name, text):
    os.makedirs(os.path.join(STATE["results"], "logs"), exist_ok=True)
    with open(os.path.join(STATE["results"], "logs", name), "w") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")


def as_int(value):
    """Int when a probe printed a number, the value unchanged otherwise.

    Numeric probes come back from ssh as strings (`"0"`), and `analyze.r_gpu` *subtracts* the baseline from
    the post-run count — which raises on two strings. Everything numeric in the host state passes through
    here so live and captured states are the same shape."""
    if isinstance(value, str):
        value = value.strip()
        return int(value) if value.lstrip("-").isdigit() else value
    return value


def vram_from(raw):
    """(used_gib, total_gib) from the registered `host.vram_probe` output (sysfs `mem_info_vram_*`).

    rocm-smi is absent on this box and its index-based table misleads anyway (trap 43); the sysfs read is
    through the device's own PCI path, and the number it prints is the 1.0 GiB BAR aperture, not the pool
    (docs/50 row 18) — which is why the pool is read separately in `pool_snapshot`."""
    nums = re.findall(r"(\d+)\s+bytes", raw or "") or re.findall(r"\b(\d{7,})\b", raw or "")
    if len(nums) >= 2:
        vals = sorted(int(n) for n in nums)
        return round(vals[0] / 2 ** 30, 4), round(vals[-1] / 2 ** 30, 4)
    return None, None


def process_list(raw):
    """`host.serve_processes_probe` output as the registered `serve_processes` list ([] when no match)."""
    return [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]


def pool_snapshot(status_payload, ts=None):
    """The registered pool record: `/v1/status -> server.resources.pools[0].memory.retained`.

    Not /metrics (no pool numbers) and not /v1/models (no capacity_tokens on this SDK, trap 25b). Every
    field of `measurement.snapshot_fields` is filled, so an unreadable number is `None` — which the
    analyzer's V2 refuses — instead of being defaulted to a passing 0.

    Accepts the decoded JSON object or its text: a captured host state stores the payload either way, and
    parsing only one spelling is how the first live run read its own pool as unreadable.
    """
    if isinstance(status_payload, str):
        try:
            status_payload = json.loads(status_payload)
        except ValueError:
            status_payload = {}
    if not isinstance(status_payload, dict):
        status_payload = {}
    pools = ((status_payload.get("server") or {}).get("resources") or {}).get("pools") or []
    mem = (pools[0].get("memory") or {}) if pools else {}
    retained = mem.get("retained") or {}

    def gib(key):
        val = retained.get(key)
        return round(val / 2 ** 30, 6) if isinstance(val, (int, float)) else None

    snap = {"ts": ts or now(), "cached_gib": gib("cached_bytes"), "committed_gib": gib("committed_bytes"),
            "limit_gib": gib("limit_bytes"), "reserved_gib": gib("reserved_bytes"),
            "peak_gib": gib("peak_bytes"), "pending_gib": gib("pending_bytes"),
            "pool_backing": mem.get("backing")}
    # One reader for the registration fields, shared with the gate (`analyze.loom_records`): the endpoint
    # answers `{"loom": ...}` and `{"data": [{"loom": ...}]}` depending on the build, and a second reader
    # that knows only one of them is how a ready service got reported as unreadable.
    recs = analyze.loom_records(status_payload)
    loom = recs[0][1] if recs else {}
    snap["registration"] = loom.get("registration")
    snap["compile_errors"] = (loom.get("compilation") or {}).get("errors")
    snap["error_code"] = loom.get("error_code") if loom.get("error_code") is not None else None
    return snap


def snapshot_for(reg, t=None, vram_raw=None, dmesg=None, pool=None):
    """One snapshot moment in the registered shape: pool record + vram pair + dmesg count, all three
    probed (or supplied) so every moment — baseline, each round, post-restore — is the same shape."""
    snap = dict(pool) if pool is not None else pool_snapshot({}, t)
    used, total = vram_from(vram_raw)
    snap["vram_used_gib"] = used
    snap["vram_total_gib"] = total
    snap["dmesg_gpu_events"] = as_int(dmesg)
    for fld in reg["measurement"]["snapshot_fields"]:
        snap.setdefault(fld, None)
    return snap


def probe_snapshot(reg, t=None):
    """Take one snapshot moment live: every field of `measurement.snapshot_fields`, all measured.

    /v1/models is queried here as well as /v1/status because `models_non_empty` is a registered snapshot
    field: the first executions of this driver recorded it as None at every round, and E1 read the missing
    measurement as "/v1/models empty" and refused a run whose service was answering fine. A field that a
    rule judges must be measured by the probe that produces the record, not defaulted."""
    t = t or reg["serve_tool_timeouts"]["ssh_generic_s"]
    http_timeout = reg["serve_tool_timeouts"]["http_request_s"]
    code, payload = http_get("/v1/status", http_timeout, reg)
    pool = pool_snapshot(payload, ts=None) if code == 200 else pool_snapshot({}, ts=None)
    pool["status_http"] = code
    mcode, mpay = http_get("/v1/models", http_timeout, reg)
    pool["models_http"] = mcode
    pool["models"] = [m.get("id") for m in (mpay.get("data") or [])] if mcode == 200 else None
    pool["models_non_empty"] = bool(pool["models"]) if mcode == 200 else None
    return snapshot_for(reg, t=now(),
                        vram_raw=ssh(reg["host"]["vram_probe"], t, reg)[1],
                        dmesg=ssh(reg["host"]["dmesg_probe"], t, reg)[1],
                        pool=pool)
# ------------------------------------------------------------------- the host probe (live or captured)

def _exec_start(reg, which):
    """The unit's ExecStart line. `host.serve_unit_probe` omits it (MainPID/start/NRestarts only), so the
    serve arm's ExecStart is read separately — it is evidence `analyze.LIVE_DECK` and the serve record
    check, and guessing it is how the ancestor recorded a command that was never run."""
    unit = reg["host"]["units"][0] if which == "serve" else "loom-pool-guard-apu"
    rc, out, _ = ssh("systemctl show %s -p ExecStart --value 2>/dev/null || sudo -n "
                     "cat /etc/systemd/system/%s.service 2>/dev/null | grep -m1 '^ExecStart=' "
                     "| cut -d= -f2-" % (unit, unit), reg["serve_tool_timeouts"]["ssh_generic_s"], reg)
    return out.strip() if rc == 0 else None


def unit_record(reg, which):
    """(dict, raw) for one registered unit — `systemctl show` output parsed, exactly as the gate reads it.

    `serve_unit`/`guard_unit` are registered `gate.state_fields`; the raw text is registered alongside each
    so a parsed record can always be checked against what the box actually printed (the ancestor's V7 could
    not tell a restore's own restart from a crash until Amend 1 added per-round unit records — here the
    parse is explicit and the raw text is kept)."""
    probe = reg["host"]["serve_unit_probe"] if which == "serve" else reg["host"]["guard_unit_probe"]
    rc, out, err = ssh(probe, reg["serve_tool_timeouts"]["ssh_generic_s"], reg)
    if rc != 0:
        return None, "ERROR %s: %s" % (rc, err.strip()[:200])
    kv = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k] = v.strip()
    rec = {"main_pid": kv.get("MainPID") or None,
           "exec_main_start": kv.get("ExecMainStartTimestamp") or None,
           "n_restarts": kv.get("NRestarts")}
    if "ExecStart" in kv:
        rec["exec_start"] = kv["ExecStart"]
        # `systemctl show` prints the whole argv; the model arrives as `--model=x` *or* `--model x`
        # depending on the unit (the guard unit uses the space form), and reading only one spelling made
        # GUARD_MODEL report `unreadable` on a unit that names its model plainly.
        toks = kv["ExecStart"].split()
        model = None
        for i, tok in enumerate(toks):
            if tok.startswith("--model="):
                model = tok.split("=", 1)[1]
                break
            if tok == "--model" and i + 1 < len(toks):
                model = toks[i + 1]
                break
        if model:
            rec["model"] = model
    return rec, out


def live_probe(reg):
    """The host probe executed for real: read-only ssh + HTTP, filling exactly `analyze.base_state(reg)`.

    `controller_peer` is read from `$SSH_CLIENT` rather than guessed — the ancestor recorded the ssh
    *destination* as the controller and then treated its own real client as a foreign co-tenant (Amend 1).
    """
    t = reg["serve_tool_timeouts"]
    st = analyze.base_state(reg)
    st["hostname"] = ssh("hostname", t["ssh_generic_s"], reg)[1].strip() or None
    states = ssh("systemctl is-active %s 2>&1" % " ".join(reg["host"]["units"]),
                 t["ssh_generic_s"], reg)[1].split()
    st["units"] = dict(zip(reg["host"]["units"], states)) \
        if len(states) == len(reg["host"]["units"]) else states
    rc, out, err = ssh(reg["host"]["ss_probe"], t["ssh_generic_s"], reg)
    st["ss_established_raw"] = out if rc == 0 else "ERROR %s: %s" % (rc, err.strip()[:200])
    st["ss_established"] = analyze.peer_peers(out if rc == 0 else "")
    peer = ssh("echo $SSH_CLIENT", t["ssh_generic_s"], reg)[1].split()
    st["controller_peer"] = peer[0] if peer else reg["host"]["ssh"].split("@")[-1]
    st["serve_processes"] = process_list(ssh(reg["host"]["serve_processes_probe"], t["ssh_generic_s"],
                                             reg)[1])
    st["dmesg_gpu_events"] = as_int(ssh(reg["host"]["dmesg_probe"], t["ssh_generic_s"], reg)[1])
    st["vram_raw"] = (ssh(reg["host"]["vram_probe"], t["ssh_generic_s"], reg)[1] or "").strip() or None
    st["vram_used_gib"], st["vram_total_gib"] = vram_from(st["vram_raw"])
    st["serve_tool_sha"] = sha_on_box(reg["subject"]["serve_tool"], reg)
    serve_unit, serve_raw = unit_record(reg, "serve")
    guard_unit, guard_raw = unit_record(reg, "guard")
    st["serve_unit"], st["serve_unit_raw"] = serve_unit, serve_raw
    st["guard_unit"], st["guard_unit_raw"] = guard_unit, guard_raw
    st["models_http"], mpayload = http_get("/v1/models", t["http_request_s"], reg)
    st["models"] = [m.get("id") for m in (mpayload.get("data") or [])] if st["models_http"] == 200 else None
    st["live_deck"] = live_deck_for(reg, st["models"], (serve_unit or {}).get("exec_start")
                                   or _exec_start(reg, "serve"))
    st["d0_deck_sha"] = sha_on_box(reg["subject"]["d0_deck"], reg)
    st["d3_deck_sha"] = sha_on_box(reg["subject"]["d3_deck"], reg)
    st["program_sha"] = sha_on_box(reg["subject"]["package"] + "/program/llm.loom", reg)
    # `status` is the raw /v1/status payload the gate's REGISTRATION and COMPILE_ERRORS checks read, and
    # `pool` is the registered snapshot shape (pool numbers + the vram pair + the dmesg count). Keeping the
    # HTTP code in `status` — and the pool numbers alone in `pool` — is what made the first live run fail
    # four checks whose inputs it had actually measured.
    code, payload = http_get("/v1/status", t["http_request_s"], reg)
    st["status"] = payload if code == 200 else None
    pool = pool_snapshot(payload) if code == 200 else pool_snapshot({})
    pool["status_http"] = code
    pool["models_http"] = st["models_http"]
    pool["models"] = st["models"]
    pool["models_non_empty"] = bool(st["models"]) if st["models"] is not None else None
    pool["vram_used_gib"], pool["vram_total_gib"] = st["vram_used_gib"], st["vram_total_gib"]
    pool["dmesg_gpu_events"] = st["dmesg_gpu_events"]
    st["pool"] = pool
    return st


def live_deck_for(reg, models, exec_start):
    """Which registered deck the box is actually running: 'd0', 'd3', or None.

    Resolved from what the port publishes first (readiness *is* /v1/models, trap 25b) and from the unit's
    `--model=` argument second, because the ancestor's single source — the ExecStart string — let a box
    that answered with a different model than its unit claimed pass unnoticed. Anything unregistered
    resolves to None, which `analyze._live_deck` refuses: a box left on an unregistered deck needs its own
    disposition, not a second swap.
    """
    s = reg["subject"]
    if s["d0_model_id"] in (models or []):
        return "d0"
    if s["d3_model_id"] in (models or []):
        return "d3"
    for token in (exec_start or "").split():
        if token.startswith("--model="):
            path = token.split("=", 1)[1]
            if path == s["d0_deck"]:
                return "d0"
            if path == s["d3_deck"]:
                return "d3"
    return None


def deck_for_model(reg, model_id):
    """Map a unit's `--model=` back to the registered deck that publishes it (d0 or d3, else None)."""
    s = reg["subject"]
    if model_id == s["d0_model_id"]:
        return "d0"
    if model_id == s["d3_model_id"]:
        return "d3"
    return None


def resolve_state(args, reg):
    """`--state FILE` / PG_STATE reads a captured state (nothing on the box is touched); otherwise ssh+HTTP."""
    path = getattr(args, "state", None) or os.environ.get("PG_STATE")
    if path:
        with open(path) as fh:
            doc = json.load(fh)
        source = "captured:%s" % path
        if not isinstance(doc, dict):
            raise SystemExit("driver: the host state %s is not a JSON object" % path)
        merged = analyze.base_state(reg)
        merged.update(doc)                                     # a partial capture still fails closed
        doc = merged
    else:
        doc, source = live_probe(reg), "live"
    ss = getattr(args, "ss", None) or os.environ.get("PG_SS")
    if ss:
        raw = open(ss).read() if os.path.isfile(ss) else ss
        doc["ss_established_raw"] = raw
        doc["ss_established"] = analyze.peer_peers(raw)
        source += "+ss:%s" % ("file" if os.path.isfile(ss) else "inline")
    return doc, source


# ------------------------------------------------------------------------- the serve (both arms)

def serve_command(arm, reg):
    """The one command string for an arm — printed by `--dry-run`, executed by `serve_arm`.

    `serve_deck.sh <deck.json> <model-id> <memory_bytes> [label]` is the tool's real interface: it backs
    the current units up (sha sidecars), applies the deck to both units, restarts them, polls
    /v1/status to registration=ready, refuses a model with compile errors, runs the 17x23->391 completion
    and reverts its own backups on any failure. The ancestor recorded a *display* command and executed a
    different one (Amend 1: an `ssh ... 'ssh ...'` double-hop that died in 0.2 s as rc 255) — here the
    string printed by the plan is the string passed to `ssh()`, so a record cannot describe a command that
    was never run.
    """
    s, t = reg["subject"], reg["serve_tool_timeouts"]
    if arm not in ("d0", "d3"):
        raise SystemExit("driver: unknown serve arm %r (registered arms: d3, d0)" % arm)
    deck = s["d3_deck"] if arm == "d3" else s["d0_deck"]
    model = s["d3_model_id"] if arm == "d3" else s["d0_model_id"]
    cmd = ("cd %s && PROBE_TIMEOUT=%d ./serve_deck.sh %s %s %s d3exhaustion"
           % (os.path.dirname(s["serve_tool"]), t["probe_timeout_%s_s" % arm], deck, model,
              s["memory_bytes"]))
    return cmd, deck, model, t["ssh_serve_%s_s" % arm]


def serve_arm(arm, reg):
    """Run one registered serve and record it in the shape `analyze.REQUIRED_SERVE_FIELDS` demands.

    The tool's own stdout is kept verbatim in `logs/serve-<arm>.log`, so a refusal is evidence rather than
    a paraphrase; everything else here is parsed out of that text or re-read from the box."""
    cmd, deck, model, ssh_timeout = serve_command(arm, reg)
    t0 = time.time()
    rc, out, err = ssh(cmd, ssh_timeout, reg)
    write_log("serve-%s.log" % arm, out + ("\n[stderr]\n%s" % err if err.strip() else ""))
    ready = re.search(r"ready t=(\d+)s registration=(\w+)", out)
    status = re.search(r"status ctx/commands/kernels/errors/pool_limit_bytes: (\S+) (\S+) (\S+) "
                       r"(\S+) (\S+)", out)
    probe = re.search(r"completion probe: (.*)", out)
    st, mpayload = http_get("/v1/models", reg["serve_tool_timeouts"]["http_request_s"], reg)
    st2, spayload = http_get("/v1/status", reg["serve_tool_timeouts"]["http_request_s"], reg)
    loom = (spayload or {}).get("loom") if isinstance(spayload, dict) else None
    loom = loom if isinstance(loom, dict) else {}
    # The tool prints `registration=`; /v1/status is the second reading. Prefer the tool's own word (it is
    # the one that decides whether to revert), then the live status, and never a guess.
    registration = ready.group(2) if ready else (loom.get("registration") or None)
    compile_errors = (int(status.group(4)) if status and status.group(4).lstrip("-").isdigit()
                      else (loom.get("compilation") or {}).get("errors"))
    # The registered restore field is `completion_contains_391`; the serve record carries the same fact
    # under `probe_ok` too (the ancestor named it `completion_contains_391` and read it as a distinct
    # measurement, so both names are filled from the one probe rather than one being defaulted).
    probe_ok = bool(probe) and "391" in (probe.group(1) if probe else "")
    doc = {
        "deck": deck, "command": cmd, "rc": rc, "log": "logs/serve-%s.log" % arm,
        "deck_sha256": (sha_local(deck) if os.path.isfile(deck) else None)
                       or (reg["subject"]["d3_deck_sha256" if arm == "d3" else "d0_deck_sha256"]),
        "draft_depth": int(reg["subject"]["draft_depth"]) if arm == "d3"
                       else int(reg["subject"]["from_draft_depth"]),
        "attempted_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
        "seconds": round(time.time() - t0, 1),
        "models": [m.get("id") for m in (mpayload.get("data") or [])] if st == 200 else None,
        "models_http": st,
        "models_non_empty": bool(st == 200 and (mpayload.get("data") or [])),
        "registration": registration,
        "compile_errors": compile_errors,
        "error_code": (spayload.get("error_code") if isinstance(spayload, dict) else None),
        "completion": probe.group(1)[:400] if probe else None,
        "probe_ran": bool(probe),
        "probe_ok": probe_ok,
        "completion_contains_391": probe_ok,
        "pool": pool_snapshot(spayload) if st2 == 200 else None,
        "pool_raw": json.dumps(spayload, sort_keys=True)[:4000] if st2 == 200 else None,
        "unit": unit_record(reg, "serve")[0],
        "unreachable": None if st == 200 else "http %s: %s" % (st, str(mpayload)[:160]),
        "unreachable_reason": None if st == 200 else str(mpayload.get("error", ""))[:200],
        "serve_tool_sha_at_record": sha_on_box(reg["subject"]["serve_tool"], reg),
        "ok": rc == 0 and any(ln.startswith("OK:") for ln in out.splitlines()),
        "ready_in_s": int(ready.group(1)) if ready else None,
        "context_length": status.group(1) if status else None,
        "reverted": ("REVERTING" in out) or ("REVERTING" in err),
        "tool_failures": [ln for ln in out.splitlines() if ln.startswith("FAIL:")] or None,
    }
    return doc


def register_restore(reg, summary):
    """The restore registered BEFORE anything is served (registered `restore.registered_before_served`).

    atexit plus SIGINT/SIGTERM, idempotent through STATE. The ancestor's restore ran only after burst 2 and
    from atexit, so a SIGINT before that point left the box on the variant deck with no record (trap 29).
    """
    def handler(*_args):
        restore_and_verify(reg, summary)
    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)
    import atexit
    atexit.register(lambda: restore_and_verify(reg, summary))


def restore_and_verify(reg, summary):
    """The registered restore + its verification battery (`restore.verify`), every item read, not assumed."""
    if STATE["restored"] or not STATE["results"] or summary is None:
        return None
    STATE["restored"] = True
    doc = serve_arm("d0", reg)
    rc, out, _ = ssh("systemctl is-active %s 2>&1" % " ".join(reg["host"]["units"]),
                     reg["serve_tool_timeouts"]["ssh_generic_s"], reg)
    states = out.split()
    doc["units"] = dict(zip(reg["host"]["units"], states)) \
        if len(states) == len(reg["host"]["units"]) else out
    doc["units_active"] = all(s == "active" for s in (states or [""]))
    doc["program_sha256"] = sha_on_box(reg["subject"]["package"] + "/program/llm.loom", reg)
    doc["program_sha_ok"] = doc["program_sha256"] == reg["subject"]["program_sha256"]
    snap = probe_snapshot(reg)
    doc["pool"] = snap
    doc["pool_raw"] = json.dumps(snap, sort_keys=True)[:4000]
    doc["vram_used_gib"], doc["vram_total_gib"] = snap["vram_used_gib"], snap["vram_total_gib"]
    doc["dmesg_gpu_events"] = snap["dmesg_gpu_events"]
    ss_rc, ss_raw, _ = ssh(reg["host"]["ss_probe"], reg["serve_tool_timeouts"]["ssh_generic_s"], reg)
    doc["peers_after_raw"] = ss_raw if ss_rc == 0 else "ERROR %s" % ss_rc
    doc["peers_after"] = analyze.peer_peers(ss_raw if ss_rc == 0 else "")
    doc["rollback_file"] = "%s/.serve_deck_backups/loom-serve-apu.service" % reg["host"]["scratch"]
    doc["rollback_note"] = ("serve_deck.sh keeps sha-sidecar backups of both units and reverts them "
                            "itself when a serve fails; the d0 deck file is the rollback for the deck")
    doc["rollback_sha256"] = (sha_local(reg["subject"]["d0_deck"])
                              if os.path.isfile(reg["subject"]["d0_deck"])
                              else reg["subject"]["d0_deck_sha256"])
    if doc["rc"] != 0 or not doc["ok"] or not doc["program_sha_ok"]:
        doc["error"] = "restore verification failed (rc=%s ok=%s program_sha_ok=%s)" % (
            doc["rc"], doc["ok"], doc["program_sha_ok"])
    summary["post_restore"] = doc
    artifact("summary.json", summary)
    return doc


# ------------------------------------------------------------------------- rounds and sessions

def ask(model, content, spec, reg):
    """One registered session, recorded in the shape `analyze.REQUIRED_SESSION_FIELDS` demands.

    A 503 is read as a *result*: `http_status` and the response body are kept so
    `analyze.signature_of` can tell "the deck refused: waiting for capacity" (E1, the hypothesis) from
    "the harness broke" (V1). Collapsing the two is how a gate reports an exhaustion as a tooling problem.
    """
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}],
                       "max_tokens": spec["max_tokens"], "temperature": spec["temperature"],
                       "stream": bool(spec.get("stream", False))}).encode()
    t0 = time.time()
    try:
        req = urllib.request.Request(reg["host"]["url"] + spec.get("endpoint", "/v1/chat/completions"),
                                     body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=spec["per_session_timeout_s"]) as resp:
            status, payload = resp.status, json.loads(resp.read().decode())
            content_out = ((payload.get("choices") or [{}])[0].get("message") or {}).get("content")
    except urllib.error.HTTPError as exc:
        try:
            text = exc.read().decode()[:300]
        except Exception:                                      # noqa: BLE001
            text = ""
        return {"ok": False, "http_status": exc.code, "error": "HTTP %s" % exc.code,
                "prompt_tokens": None, "completion_tokens": 0, "seconds": round(time.time() - t0, 2),
                "content": text}
    except Exception as exc:                                   # noqa: BLE001 — timeout/reset is a result
        return {"ok": False, "http_status": 0,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:200]), "prompt_tokens": None,
                "completion_tokens": 0, "seconds": round(time.time() - t0, 2), "content": None}
    usage = payload.get("usage") or {}
    return {"ok": "prompt_tokens" in usage, "http_status": status,
            "error": None if "prompt_tokens" in usage else "response carried no usage.prompt_tokens",
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "seconds": round(time.time() - t0, 2),
            "content": (content_out or "")[:200]}


def run_round(rnd, reg, runid, model_id):
    """One registered round: the derived-salt prompt, its sessions fired at the registered concurrency, and
    every piece of evidence the rules need taken *during* the round (peers, serve unit, guard journal
    window, pool snapshot) rather than reconstructed afterwards."""
    spec = analyze.shape(reg)
    text, salt = analyze.prompt_for(runid, rnd, reg)
    t, t0 = reg["serve_tool_timeouts"], time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=spec["concurrency"]) as pool:
        futures = {pool.submit(ask, model_id, text, spec, reg): i
                   for i in range(1, int(spec["SESSIONS_PER_ROUND"]) + 1)}
        time.sleep(2)                                          # let the connections establish, then look
        ss_rc, ss_raw, _ = ssh(reg["host"]["ss_probe"], t["ssh_generic_s"], reg)
        sessions = []
        for fut in concurrent.futures.as_completed(futures):
            rec = dict(fut.result())
            rec["label"] = "r%ds%d" % (rnd, futures[fut])
            sessions.append(rec)
    sessions.sort(key=lambda r: r["label"])
    serve_unit, serve_raw = unit_record(reg, "serve")
    snap = probe_snapshot(reg)
    end = now()
    guard = guard_record(reg, time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t0)),
                         time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time())))
    record = {"round": int(rnd), "salt": salt,
              "prompt_sha256": hashlib.sha256(text.encode()).hexdigest(),
              "prompt_bytes": len(text.encode()),
              "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
              "finished_utc": end, "wall_s": round(time.time() - t0, 2),
              "wall_limit_s": int(spec["per_session_timeout_s"]),
              "sessions": sessions,
              "peers_during_raw": ss_raw if ss_rc == 0 else "ERROR %s" % ss_rc,
              "peers_during": analyze.peer_peers(ss_raw if ss_rc == 0 else ""),
              "serve_unit": dict(serve_unit or {}, raw=serve_raw),
              "snapshot": snap, "guard": guard}
    artifact("round-%s.json" % rnd, record)
    return record


def guard_record(reg, start, end):
    """The guard's own words for a time window, classified by its registered log vocabulary.

    `action=restart` / `action=trim` / `action=pin` / `state=...` / error lines / heartbeat samples —
    counted from the journal for exactly this round's window, so "what the guard did" and "what the deck
    did" are two readings of one log instead of one number that could be either (the ancestor collapsed
    them; E4 and V6 here keep them apart and make the counts prove each other)."""
    cmd = (reg["host"]["guard_journal_probe"]
           .replace("<window-start>", start).replace("<window-end>", end))
    rc, out, err = ssh(cmd, reg["serve_tool_timeouts"]["ssh_generic_s"], reg)
    lines = out.splitlines() if rc == 0 else []
    detail = [ln for ln in lines if "action=restart" in ln]
    inline_unit, inline_raw = unit_record(reg, "guard")
    return {"window_start": start, "window_end": end,
            "action_restart": len(detail),
            "action_trim": len([ln for ln in lines if "action=trim" in ln]),
            "action_pin": len([ln for ln in lines if "action=pin" in ln]),
            "state_bad": len([ln for ln in lines if "state=bad" in ln or "state=degraded" in ln]),
            "error_lines": len([ln for ln in lines if " error " in ln.lower() or "ERROR" in ln]),
            "ready_samples": len([ln for ln in lines if "state=ready" in ln]),
            "restart_detail": detail[:20],
            "inline": {"ok": rc == 0 and bool(inline_raw), "unit": "loom-pool-guard-apu",
                       "raw": (inline_raw or "")[:600],
                       "head": (inline_raw or "").splitlines()[0][:200] if inline_raw else None},
            "journal_rc": rc, "journal_error": err.strip()[:200] if rc else None}


# ---------------------------------------------------------------------------- the CLI

def build_summary(reg, reg_sha, state, source, mode="live"):
    summary = {"schema": analyze.SCHEMA, "window": reg["window"], "runid": STATE["runid"],
               "started_utc": now(), "ended_utc": None, "wall_s": None,
               "deadline_s": int(reg["thresholds"]["DEADLINE_MIN"]) * 60, "mode": mode,
               "url": reg["host"]["url"], "prereg_sha256": reg_sha,
               "gate": {"decision": "REFUSE", "checks": [], "state": state},
               # `baseline` is the first registered snapshot moment (measurement.snapshot_moments): the
               # pool/vram/dmesg reading of the process that was running before this window served d3.
               # Leaving it out was a V0 failure on a run that had probed everything.
               "baseline": state.get("pool") if isinstance(state.get("pool"), dict) else None,
               "rounds": [],
               "peers": {"before": state.get("ss_established") or [], "after": [],
                         "before_raw": state.get("ss_established_raw"), "after_raw": None}}
    return summary


def cmd_gate(args):
    """`gate` — probe and decide, serve nothing.

    A refused pre-flight is a complete record: `gate.json` *and* `summary.json` (the shape `analyze.V0`
    exempts a refused run from) *and* `analysis.txt`. A passing probe writes `gate.json` only — a
    `summary.json` with no serve would summarise a run that did not happen.
    """
    reg, reg_sha = load_reg()
    STATE["runid"] = args.runid or runid_now()
    STATE["results"] = os.path.join(RESULTS_ROOT, STATE["runid"])
    STATE["t0"] = time.time()
    state, source = resolve_state(args, reg)
    decision, checks = analyze.build_gate(state, reg)
    gate = {"decision": decision, "checks": checks, "state": state, "source": source,
            "prereg_sha256": reg_sha}
    artifact("gate.json", gate)
    print("gate %s (%d checks) source=%s -> %s"
          % (decision, len(checks), source, os.path.join(STATE["results"], "gate.json")))
    for row in checks:
        if row["status"] != "PASS":
            print("  FAIL %-20s %s" % (row["id"], row["detail"]))
    if decision == "REFUSE":
        summary = build_summary(reg, reg_sha, state, source,
                                "captured" if source != "live" else "live")
        summary["gate"] = gate
        summary["ended_utc"] = now()
        summary["wall_s"] = round(time.time() - STATE["t0"], 1)
        artifact("summary.json", summary)
        text = analyze.render(*analyze.evaluate(summary, reg, reg_sha), summary, reg, reg_sha)
        artifact("analysis.txt", text)
        print(text)
    else:
        print("gate PASS — nothing served, nothing restored; run `driver.py run` to execute")
    return 0 if decision == "PASS" else 3


def plan_text(reg, reg_sha):
    """Everything `run` will do, from the registration — the plan and the execution read the same source."""
    sh = analyze.shape(reg)
    bound, toks, rate = analyze.content_bound_gib(reg)
    lines = ["# plan — %s (registration %s)" % (reg["window"], reg_sha[:12]),
             "host              %s (%s) via %s" % (reg["host"]["name"], reg["host"]["url"],
                                                   reg["host"]["ssh"]),
             "shape             %s rounds x %s sessions x %s tokens, concurrency %s, %s s per-session cap"
             % (sh["ROUNDS"], sh["SESSIONS_PER_ROUND"], sh["TOKENS_PER_SESSION"], sh["concurrency"],
                sh["per_session_timeout_s"]),
             "deadline          %s min (%s s); every ssh call carries its own timeout too"
             % (reg["thresholds"]["DEADLINE_MIN"], int(reg["thresholds"]["DEADLINE_MIN"]) * 60),
             "content bound     %.3f GiB cached (%s tokens x %d B/token)" % (bound, "{:,}".format(toks),
                                                                              rate),
             ""]
    for rnd in range(1, int(sh["ROUNDS"]) + 1):
        text, salt = analyze.prompt_for(STATE["runid"], rnd, reg)
        lines.append("round %-2s salt %s  prompt %s  sha %s..."
                     % (rnd, salt, len(text.encode()),
                        hashlib.sha256(text.encode()).hexdigest()[:12]))
    lines += ["", "sequence:"]
    for step in ("probe the host (read-only ssh + HTTP) and run the registered gate",
                 "serve %s (draft_depth %s) with %s" % (reg["subject"]["d3_deck"],
                                                        reg["subject"]["draft_depth"],
                                                        reg["subject"]["serve_tool"]),
                 "run the %s rounds above, capturing peers/unit/guard/pool during each" % sh["ROUNDS"],
                 "restore %s and run the registered verification battery" % reg["subject"]["d0_deck"],
                 "write results/<runid>/summary.json and hand it to analyze.py for the verdict"):
        lines.append("  - %s" % step)
    lines += ["", "serve commands (exactly as executed):",
              "  d3: ssh %s '%s'" % (reg["host"]["ssh"], serve_command("d3", reg)[0]),
              "  d0: ssh %s '%s'" % (reg["host"]["ssh"], serve_command("d0", reg)[0])]
    return "\n".join(lines) + "\n"


def cmd_run(args):
    """`run` — the registered sequence. `--dry-run` prints the plan and writes nothing."""
    reg, reg_sha = load_reg()
    STATE["runid"] = args.runid or runid_now()
    if args.dry_run:
        print(plan_text(reg, reg_sha))
        return 0
    STATE["results"] = os.path.join(RESULTS_ROOT, STATE["runid"])
    STATE["t0"] = time.time()
    state, source = resolve_state(args, reg)
    decision, checks = analyze.build_gate(state, reg)
    summary = build_summary(reg, reg_sha, state, source, mode="captured" if source != "live" else "live")
    summary["gate"] = {"decision": decision, "checks": checks, "state": state, "source": source}
    artifact("gate.json", summary["gate"])
    artifact("summary.json", summary)
    if decision != "PASS":
        print("gate REFUSE — serving nothing, restoring nothing (the box was never taken away)")
        finish(reg, summary)
        return 3
    register_restore(reg, summary)               # before the serve: every later exit path restores
    summary["serve"] = serve_arm("d3", reg)
    artifact("summary.json", summary)
    if summary["serve"]["registration"] != "ready" or not summary["serve"]["models_non_empty"]:
        print("the d3 serve did not come up ready — the rules judge the tool's own output")
        finish(reg, summary)
        return 3
    sh = analyze.shape(reg)
    for rnd in range(1, int(sh["ROUNDS"]) + 1):
        if time.time() - STATE["t0"] > summary["deadline_s"]:
            break
        summary["rounds"].append(run_round(rnd, reg, STATE["runid"], reg["subject"]["d3_model_id"]))
        artifact("summary.json", summary)
    finish(reg, summary)
    return 0


def finish(reg, summary):
    """Restore if needed, close the summary, write it, and render the verdict into the same directory."""
    summary["ended_utc"] = now()
    summary["wall_s"] = round(time.time() - STATE["t0"], 1) if STATE["t0"] else None
    if summary.get("gate", {}).get("decision") == "PASS" and not STATE["restored"]:
        restore_and_verify(reg, summary)
    rows, verdict = analyze.evaluate(summary, reg, summary["prereg_sha256"])
    artifact("analysis.txt", analyze.render(rows, verdict, summary, reg, summary["prereg_sha256"]))
    print("verdict: %s -> %s" % (verdict, os.path.join(STATE["results"], "analysis.txt")))


def cmd_analyze(args):
    path = args.path or os.path.join(RESULTS_ROOT, "LATEST", "summary.json")
    reg, reg_sha = load_reg()
    summary = json.load(open(path))
    rows, verdict = analyze.evaluate(summary, reg, reg_sha)
    text = analyze.render(rows, verdict, summary, reg, reg_sha)
    analyze.write_summary(os.path.dirname(path), "analysis.txt", text)
    print(text)
    return 0


def cmd_selftest(_args):
    """The registration's own selftest, run through this directory's paths (see analyze.selftest)."""
    return analyze.selftest()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "help"
    rest = argv[1:]

    def flag(name, default=None):
        return rest[rest.index(name) + 1] if name in rest else default

    class A(object):
        pass
    a = A()
    a.state = flag("--state")
    a.ss = flag("--ss")
    a.runid = flag("--runid")
    a.dry_run = "--dry-run" in rest
    a.path = rest[0] if rest and not rest[0].startswith("--") else None
    if cmd == "gate":
        return cmd_gate(a)
    if cmd == "run":
        return cmd_run(a)
    if cmd == "analyze":
        return cmd_analyze(a)
    if cmd == "selftest":
        return cmd_selftest(a)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
