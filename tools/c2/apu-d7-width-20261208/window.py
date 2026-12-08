#!/usr/bin/env python3
"""window.py — the executor for `apu-d7-width-20261208`.

Every rule this driver applies lives in `analyze.py` (the registration): the arm table and the deck shas,
the depth table and the prompt builder, the MDE, the pool abort margin, the block plan, the verdict rules
and the renderer. The driver adds only (a) the SSH probes, (b) the serve/restore calls, (c) the round
loop, and (d) the result files. That split is the fix for the ancestor windows, where a threshold existed
in the driver and a different one in the document.

    window.py --dry-run     print the exact commands and the plan; touch nothing
    window.py --selftest    off-box checks of the command builders, the parsers and the write path
    window.py               execute the window (also honours WINDOW_ATTEMPT as the run id)

Layout written: results/<runid>/{preflight.json, window.json, block-{1..4}-{A,B}.json,
deploy-arm-b.json, restore.json, verify-live.json, runs.jsonl, metrics-<tag>.txt, pool-probe-*.json,
pool-abort.json (if fired), summary.json, analysis.txt}; results/LATEST -> the newest run.

Transfers: one ssh call per moment (all sections separated by `@@MARKER` lines, every command wrapped
`( cmd; echo )` so a body without a trailing newline cannot glue the next marker onto its last line — the
defect that cost the ancestor window three unreadable moments), and every response body moved as base64
rather than interpolated into a shell string.
"""
import argparse
import atexit
import base64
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
import analyze  # noqa: E402  — the ONE home of the rule set

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS_ROOT = os.path.join(HERE, "results")
SSH_TARGET = analyze.HOST_SSH
URL = analyze.URL
SSH_OPTS = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
GIB = 2 ** 30

# The executor owns only the wall budgets (the tool-side timeouts and the window deadline); every rule,
# threshold and record field is imported from analyze.py.
DEADLINE_MIN = 90                       # generous: the estimate is ~25 min (see PREREGISTRATION §9)
DEPLOY_ATTEMPTS = 2                     # §8: two attempts, then the arm is REFUSED and that is the answer
DEPLOY_SSH_TIMEOUT = 300                # ssh-side cap on serve_deck.sh itself
SETTLE_S = 20                           # one guard tick + a second, so a supervisor trim is attributed
MAX_LINE = 4000                         # the ancestor's cap on a stored response body

PROBE_MARKS = ("STATUS", "MODELS", "SS", "VRAM", "DMESG", "SERVE_UNIT", "GUARD_UNIT", "METRICS")


class Abort(Exception):
    """A registered failure: the run stops, the restore runs, the reason is written down."""


# ------------------------------------------------------------------ clock, paths, writes

def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def write_text(path, text):
    """tmp + fsync + rename — a crash never leaves half a record (trap 36)."""
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def write_json(path, obj):
    write_text(path, json.dumps(obj, indent=1, sort_keys=True))


def point_latest(runid):
    link = os.path.join(RESULTS_ROOT, "LATEST")
    if os.path.islink(link) or os.path.exists(link):
        os.unlink(link)
    os.symlink(runid, link)


class Sink:
    """The single write path. Everything the run produces goes through put()."""

    def __init__(self, runid):
        self.runid = runid
        self.dir = os.path.join(RESULTS_ROOT, runid)
        os.makedirs(self.dir, exist_ok=True)
        point_latest(runid)
        self._runs = []

    def put(self, name, obj):
        write_json(os.path.join(self.dir, name), obj)

    def put_text(self, name, text):
        write_text(os.path.join(self.dir, name), text)

    def record(self, rec):
        """One measurement record: kept in memory for analyze, appended to runs.jsonl, fsynced."""
        analyze.validate(rec)
        self._runs.append(rec)
        with open(os.path.join(self.dir, "runs.jsonl"), "a") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())


# ------------------------------------------------------------------ the SSH / HTTP layer

def ssh(command, timeout=60, stdin=None):
    """One ssh call, hard timeout, never a retry that hides a failure (the rc is returned, not raised).

    `stdin` is fed to the remote command instead of being inlined in it. A single argument longer than
    MAX_ARG_STRLEN (128 KB) cannot be exec'd at all, and the whole command line is capped at ARG_MAX:
    the base64-in-command form died with `OSError: [Errno 7] Argument list too long` on the first D32
    leg of attempt 20261208T201539Z (a 144 KB prompt body is 192 KB once base64'd, and the registered
    D132 body is 660 KB). The payload now travels over the ssh pipe; only the command stays in argv."""
    argv = "timeout %d %s %s %s" % (int(timeout) + 15, " ".join(SSH_OPTS), SSH_TARGET, shlex.quote(command))
    try:
        p = subprocess.run(argv, shell=True, capture_output=True, text=True, timeout=int(timeout) + 15,
                           input="" if stdin is None else stdin)
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        return 124, ""


def http(method, path, body=None, timeout=20):
    """HTTP through the registered route. A request body is moved over ssh's stdin as base64 and decoded
    into a host-side temp file (see ssh()): never interpolated into the command string, so no quoting can
    corrupt it and no prompt size can overflow the argument limit. The temp file carries the pid, is
    removed after the call, and the response is whatever curl printed."""
    if body is None:
        return ssh("curl -sS -m %d -X %s %s 2>&1" % (int(timeout), method, shlex.quote(URL + path)),
                   timeout=timeout)
    tmp = shlex.quote("/tmp/apu-d7-body.%d.json" % os.getpid())
    cmd = ("base64 -d > %s && curl -sS -m %d -X %s -H 'Content-Type: application/json' "
           "--data-binary @%s %s 2>&1; rc=$?; rm -f %s; exit $rc"
           % (tmp, int(timeout), method, tmp, shlex.quote(URL + path), tmp))
    return ssh(cmd, timeout=timeout + 10, stdin=base64.b64encode(body.encode()).decode())


def http_json(path, timeout=20):
    """(ok, parsed) — a body that is not JSON is a failed read, never a silently empty dict."""
    rc, out = http("GET", path, timeout=timeout)
    body = out.strip()
    brace = body.find("{")
    if rc != 0 or brace < 0:
        return False, {"raw": body[:MAX_LINE], "rc": rc}
    try:
        return True, json.loads(body[brace:])
    except ValueError:
        return False, {"raw": body[:MAX_LINE], "rc": rc}


def collect_moments():
    """One ssh call, every registered probe section, `@@MARKER`-delimited. Returns {section: text}."""
    cmds = [
        ("STATUS", "( curl -sS -m 20 %s/v1/status 2>&1; echo )" % shlex.quote(URL)),
        ("MODELS", "( curl -sS -m 20 -w '\\n%%{http_code}' %s/v1/models 2>&1; echo )" % shlex.quote(URL)),
        ("SS", "( sudo -n ss -tn state established '( sport = :8402 )' 2>&1; echo )"),
        ("VRAM", "( cat /sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_used "
                 "/sys/bus/pci/devices/0000:c5:00.0/drm/card0/device/mem_info_vram_total 2>&1; echo )"),
        ("DMESG", "( sudo -n dmesg 2>/dev/null | grep -cE 'page fault|GCVM|gpu reset'; echo )"),
        ("SERVE_UNIT", "systemctl show loom-serve-apu -p MainPID,NRestarts,ActiveState,"
                       "ExecMainStartTimestamp 2>&1"),
        ("GUARD_UNIT", "systemctl show loom-pool-guard-apu -p MainPID,NRestarts,ActiveState 2>&1"),
        ("METRICS", "( curl -sS -m 10 http://127.0.0.1:8402/metrics 2>&1; echo )"),
    ]
    script = "; ".join("echo '@@%s'; %s" % (k, c) for k, c in cmds)
    rc, raw = ssh(script, timeout=120)
    sections, cur, buf = {}, None, []
    for line in raw.splitlines():
        m = re.match(r"^@@([A-Z_]+)$", line.strip())
        if m and m.group(1) in PROBE_MARKS:
            if cur:
                sections[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1), []
        elif cur is not None:
            buf.append(line)
    if cur:
        sections[cur] = "\n".join(buf).strip()
    missing = [k for k in PROBE_MARKS if k not in sections]
    if missing:
        raise Abort("probe read returned no section(s) %s (rc=%s, %d bytes)"
                    % (",".join(missing), rc, len(raw)))
    return sections


# ------------------------------------------------------------------ the registered probe parsers

MODEL_RE = re.compile(r'"id"\s*:\s*"([^"]+)"')
REG_RE = re.compile(r'"registration"\s*:\s*"([^"]+)"')
ERRCODE_RE = re.compile(r'"code"\s*:\s*(\d+)')
COMPILATION_RE = re.compile(r'"compilation"\s*:\s*(\{.*?\})', re.S)


def models_of(status_text):
    ok, doc = http_json("/v1/models")
    if not ok:
        return None, {"raw": str(doc)[:MAX_LINE]}
    return [m.get("id") for m in (doc.get("data") or [])], {}


def parse_status(status_text):
    """The pool record + registration, parsed from ONE /v1/status body. A field the endpoint does not
    answer is recorded None — never defaulted into a pass."""
    ok, doc = http_json("/v1/status")
    if not ok:
        return None
    pools = ((doc.get("server") or {}).get("resources") or {}).get("pools") or []
    pool = pools[0] if pools else {}
    mem = pool.get("memory") or {}
    retained = mem.get("retained") or {}
    data = doc.get("data") or []
    entry = data[0] if data else {}
    loom = entry.get("loom") or {}
    primary = ((loom.get("parameters") or {}).get("primary")) or {}
    return {
        "ts": now(),
        "model_ids": [m.get("id") for m in data],
        "registration": loom.get("registration"),
        "compile_errors": (loom.get("compilation") or {}).get("errors"),
        "error_code": (loom.get("error") or {}).get("code"),
        "active_requests": loom.get("active_requests"),
        "limit_bytes": retained.get("limit_bytes"),
        "reserved_bytes": retained.get("reserved_bytes"),
        "committed_bytes": retained.get("committed_bytes"),
        "cached_bytes": retained.get("cached_bytes"),
        "pending_bytes": retained.get("pending_bytes"),
        "releasing_bytes": retained.get("releasing_bytes"),
        "released_bytes": retained.get("released_bytes"),
        "abandoned_bytes": retained.get("abandoned_bytes"),
        "peak_bytes": retained.get("peak_bytes"),
        "storage_reserved_bytes": (mem.get("storage") or {}).get("reserved_bytes"),
        "storage_committed_bytes": (mem.get("storage") or {}).get("committed_bytes"),
        "workspace_free_bytes": (mem.get("workspace") or {}).get("free_bytes"),
        "workspace_committed_bytes": (mem.get("workspace") or {}).get("committed_bytes"),
        "n_pools": len(pools),
    }


def parse_unit(text):
    out = {}
    for part in text.splitlines():
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def parse_vram(text):
    lines = [l.strip() for l in text.splitlines() if l.strip().isdigit()]
    if len(lines) < 2:
        return {"used_bytes": None, "total_bytes": None, "raw": text[:400]}
    return {"used_bytes": int(lines[0]), "total_bytes": int(lines[1])}


def count_gpu_events(text):
    t = text.strip()
    return int(t) if t.isdigit() else None


def parse_metrics(text, model):
    """{field: value} + the incarnation for one model, anchored on the sample lines (a `# HELP` line
    parsed as a value is worse than no value — the ancestor's lesson)."""
    fields, incarnation = {}, None
    for line in text.splitlines():
        if not line.startswith("loom_serve_model_") or "{" not in line:
            continue
        name, _, rest = line.partition("{")
        tags, _, val = rest.rpartition("}")
        mp = re.search(r'model="([^"]*)"', tags)
        if mp is None or (model and mp.group(1) != model):
            continue
        try:
            value = int(float(val.strip()))
        except ValueError:
            continue
        # schema 2 packs every per-model counter under one metric name and puts the counter's name in a
        # `field=` label (`loom_serve_model_observation_total{...,field="draft_accepted_inputs",...} 61`).
        # Keying on the metric name alone loses all the draft counters and renders `tps_step=—`, which is
        # what attempt 20261208T202027Z recorded; the legacy `loom_serve_model_<field>{...}` spelling
        # still keys on the name, so both schemas are read.
        fp = re.search(r'field="([^"]*)"', tags)
        fields[fp.group(1) if fp else name.split("_", 2)[-1]] = value
        inc = re.search(r'incarnation="([^"]*)"', tags)
        if inc:
            incarnation = inc.group(1)
    return {"model": model, "incarnation": incarnation, "fields": fields}


def draft_counters(model, sink=None, tag=None):
    """draft_proposed_tokens / draft_accepted_inputs for one model, with the raw lines kept when the
    caller gives a tag (a parsed null and a missing field are indistinguishable otherwise)."""
    rc, raw = ssh("curl -sS -m 15 http://127.0.0.1:8402/metrics 2>&1", timeout=40)
    m = parse_metrics(raw, model)
    if sink is not None and tag is not None:
        lines = [ln for ln in raw.splitlines() if 'model="%s"' % model in ln]
        sink.put_text("metrics-%s.txt" % tag, "\n".join(lines[:300]) or raw[:MAX_LINE])
    return {"model": model, "incarnation": m.get("incarnation"),
            "proposed": m["fields"].get("draft_proposed_tokens"),
            "accepted": m["fields"].get("draft_accepted_inputs")}


def acceptance_delta(before, after):
    """The delta of the two draft counters across one round. An absent counter stays None — it is never
    folded into 0 (the d3 window's Amend 2).

    The value returned is always the per-round *delta* whenever both readings of a counter exist:
    `analyze.tokens_per_step` reads `acceptance.accepted` as the tokens accepted in that round, so the
    cumulative `after` value (what the old branch returned whenever `draft_proposed_tokens` was absent —
    the schema-2 spelling, docs/50 row 34) was read as a round total and produced a wrong tokens/step. """
    if not before or not after:
        return None
    p0, p1 = before.get("proposed"), after.get("proposed")
    a0, a1 = before.get("accepted"), after.get("accepted")
    if a0 is None and p0 is None:
        return None                                     # neither counter existed: nothing measured
    if a0 is None or a1 is None:                        # no accepted pair -> absolute values, no rate
        return {"proposed": p1, "accepted": a1,
                "note": "counter absent (proposed %s -> %s, accepted %s -> %s); absolute values "
                        "reported, no rate computable" % (p0, p1, a0, a1)}
    if a1 < a0:                                         # incarnation restart mid-round
        return {"proposed": p1, "accepted": a1,
                "note": "counters decreased; incarnation %s -> %s, absolute values reported"
                        % (before.get("incarnation"), after.get("incarnation"))}
    if p0 is None or p1 is None:                        # schema 2: accepted without proposed
        return {"proposed": None, "accepted": a1 - a0,
                "note": "draft_proposed_tokens absent (proposed %s -> %s, accepted %s -> %s); "
                        "accepted delta reported, no rate computable"
                        % (p0, p1, a0, a1)}
    return {"proposed": p1 - p0, "accepted": a1 - a0}


# ------------------------------------------------------------------ the moment (one ssh call, all probes)

def moment(label, sink, arm, phase):
    """One probe moment: the status parse (pool/registration), the unit states, vram, dmesg, the peers,
    and the model counters. `arm`/`phase` are recorded on the record so a reading can be attributed."""
    s = collect_moments()
    status = parse_status(s["STATUS"])
    v = {"label": label, "ts": now(), "arm": arm, "phase": phase, "status": status,
         "models_http": s["MODELS"].splitlines()[-1].strip() if s["MODELS"] else None,
         "serve_unit": parse_unit(s["SERVE_UNIT"]), "guard_unit": parse_unit(s["GUARD_UNIT"]),
         "vram": parse_vram(s["VRAM"]),
         "dmesg_gpu_events": count_gpu_events(s["DMESG"]),
         "peers": [ln.split()[-1] for ln in s["SS"].splitlines()[1:] if ln.strip()]}
    sink.put("moment-%s.json" % label, v)
    return v


# ------------------------------------------------------------------ the pool gate (registered margin)

def pool_gate(status, where):
    """§6: abort the window if `committed` is above the registered margin, or `cached` above the
    trap-45 stop line, or registration is anything but ready. Checked before AND after every round."""
    if status is None:
        raise Abort("%s: /v1/status unreadable" % where)
    if status.get("registration") not in ("ready", None):
        raise Abort("%s: registration=%s, not ready" % (where, status.get("registration")))
    if status.get("error_code") is not None:
        raise Abort("%s: loom.error.code=%s (trap 45's terminal code 8 family)"
                    % (where, status.get("error_code")))
    committed = status.get("committed_bytes")
    if committed is not None and committed / GIB > analyze.POOL_ABORT_COMMITTED_GIB:
        raise Abort("%s: pool committed %.6f GiB exceeds the registered abort margin %.1f GiB"
                    % (where, committed / GIB, analyze.POOL_ABORT_COMMITTED_GIB))
    cached = status.get("cached_bytes")
    if cached is not None and cached / GIB > analyze.POOL_STOP_CACHED_GIB:
        raise Abort("%s: pool cached %.6f GiB exceeds the registered stop rule %.1f GiB (trap 45)"
                    % (where, cached / GIB, analyze.POOL_STOP_CACHED_GIB))


# ------------------------------------------------------------------ preflight (§7)

def preflight(sink):
    rc, hostname = ssh("hostname", timeout=30)
    p = {"ts": now(), "hostname": hostname.strip(), "expected_hostname": analyze.HOST_NAME, "url": URL,
         "ssh": SSH_TARGET, "arms_are_one_program":
             analyze.ARMS_META["A"]["llm_sha"] == analyze.ARMS_META["B"]["llm_sha"]
             == analyze.PROGRAM_SHA}
    if hostname.strip() != analyze.HOST_NAME:
        raise Abort("ssh target is %r, expected %r" % (hostname.strip(), analyze.HOST_NAME))
    if not p["arms_are_one_program"]:
        raise Abort("the two arms do not name the same llm.loom that analyze.py registers")

    rc, out = ssh("systemctl is-active loom-serve-apu loom-pool-guard-apu 2>&1", timeout=30)
    p["units"] = out.split()
    if out.split() != ["active", "active"]:
        raise Abort("the two permitted units are not both active: %s" % out.strip())
    rc, out = ssh("pgrep -af '[l]oom-serve --device' 2>/dev/null | head -20", timeout=30)
    procs = [ln for ln in out.splitlines() if ln.strip()]
    p["n_serve_processes"] = len(procs)
    p["serve_processes"] = procs
    if len(procs) != 1:
        raise Abort("%d loom-serve processes (expected exactly 1): %s" % (len(procs), procs))

    rc, out = ssh("sha256sum %s 2>/dev/null | cut -d' ' -f1" % shlex.quote(analyze.SERVE_TOOL),
                  timeout=60)
    p["serve_tool_sha"] = out.strip()
    if p["serve_tool_sha"] != analyze.SERVE_TOOL_SHA:
        raise Abort("serve_deck.sh sha %s != the registered %s"
                    % (p["serve_tool_sha"], analyze.SERVE_TOOL_SHA))
    for arm, a in analyze.ARMS_META.items():
        rc, out = ssh("sha256sum %s 2>/dev/null | cut -d' ' -f1" % shlex.quote(a["deck"]), timeout=60)
        p["arm_%s_deck_sha_on_box" % arm] = out.strip()
        if out.strip() != a["deck_sha"]:
            raise Abort("arm %s deck on the box is %s, registered %s"
                        % (arm, out.strip() or "missing", a["deck_sha"]))
        rc, out = ssh("cat %s 2>/dev/null" % shlex.quote(a["deck"]), timeout=60)
        try:
            doc = json.loads(out)
        except ValueError:
            raise Abort("arm %s deck does not parse as json" % arm)
        if doc.get("name") != a["model"] or (doc.get("definition") or {}).get("draft_depth") \
                != a["draft_depth"]:
            raise Abort("arm %s deck names %s/draft_depth %s, registered %s/%s"
                        % (arm, doc.get("name"), (doc.get("definition") or {}).get("draft_depth"),
                           a["model"], a["draft_depth"]))
    rc, out = ssh("sha256sum %s 2>/dev/null | cut -d' ' -f1"
                  % shlex.quote(analyze.PACKAGE + "/program/llm.loom"), timeout=300)
    p["program_sha_on_disk"] = out.strip()
    if out.strip() != analyze.PROGRAM_SHA:
        raise Abort("the package llm.loom is %s, not the registered %s"
                    % (out.strip(), analyze.PROGRAM_SHA))

    rc, out = ssh("sudo -n grep -m1 '^ExecStart=' /etc/systemd/system/loom-serve-apu.service 2>&1",
                  timeout=60)
    live_deck = next((t.split("=", 1)[1] for t in out.split() if t.startswith("--model=")), None)
    p["live_deck"] = live_deck
    p["live_deck_is_arm_A"] = (live_deck == analyze.ARMS_META["A"]["deck"])
    if not p["live_deck_is_arm_A"]:
        raise Abort("the live serve points at %s, not the arm-A deck %s — block 1 would not measure "
                    "arm A" % (live_deck, analyze.ARMS_META["A"]["deck"]))
    p["memory_bytes_on_unit"] = next((t.split("=", 1)[1] for t in out.split()
                                      if t.startswith("--memory_bytes=")), None)
    if p["memory_bytes_on_unit"] != analyze.MEMORY_BYTES:
        raise Abort("the live unit uses --memory_bytes=%s, registered %s"
                    % (p["memory_bytes_on_unit"], analyze.MEMORY_BYTES))

    ok, doc = http_json("/v1/models")
    p["models"] = [m.get("id") for m in (doc.get("data") or [])] if ok else None
    if not p["models"] or analyze.ARMS_META["A"]["model"] not in p["models"]:
        raise Abort("/v1/models is %s, expected it to contain %s"
                    % (p["models"], analyze.ARMS_META["A"]["model"]))
    base = moment("M0-preflight", sink, "A", "preflight")
    p["pool_baseline"] = base["status"]
    p["vram_baseline"] = base["vram"]
    p["dmesg_baseline"] = base["dmesg_gpu_events"]
    p["serve_main_pid"] = base["serve_unit"].get("MainPID")
    p["guard_baseline"] = base["guard_unit"]
    pool_gate(base["status"], "preflight")
    rc, out = ssh("sudo -n journalctl -u loom-pool-guard-apu -n 3 --no-pager 2>&1", timeout=60)
    p["guard_journal_tail"] = out.splitlines()[-3:]
    return p


# ------------------------------------------------------------------ serving an arm (§8)

def serve_command(arm, label):
    a = analyze.ARMS_META[arm]
    return ("cd %s && PROBE_TIMEOUT=%d ./serve_deck.sh %s %s %s %s"
            % (shlex.quote(os.path.dirname(analyze.SERVE_TOOL)), a["probe_timeout_s"],
               shlex.quote(a["deck"]), shlex.quote(a["model"]), analyze.MEMORY_BYTES,
               shlex.quote(label)))


def serve(arm, label):
    """serve_deck.sh with the registered per-arm timeout, two attempts (§8). For arm B the tool's own
    refusal text is the answer to 'does this program come up at draft_depth 7' and is kept verbatim."""
    a = analyze.ARMS_META[arm]
    attempts = []
    for i in range(1, DEPLOY_ATTEMPTS + 1):
        t0 = time.time()
        try:
            p = subprocess.run(SSH_OPTS + [SSH_TARGET, serve_command(arm, label)],
                               capture_output=True, text=True, timeout=DEPLOY_SSH_TIMEOUT + 60)
            rc, out = p.returncode, p.stdout + p.stderr
        except subprocess.TimeoutExpired as e:
            rc = 124
            out = (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) \
                else (e.stdout or "")
            out += "\nssh-side timeout after %ss" % (DEPLOY_SSH_TIMEOUT + 60)
        attempts.append({"label": label, "attempt": i, "rc": rc, "seconds": round(time.time() - t0, 1),
                         "command": serve_command(arm, label), "out": out[-6000:]})
        if rc == 0:
            break
        time.sleep(5)
    doc = {"arm": arm, "arm_label": a["label"], "deck": a["deck"], "deck_sha": a["deck_sha"],
           "model": a["model"], "attempts": attempts,
           "ok": bool(attempts) and attempts[-1]["rc"] == 0}
    if not doc["ok"]:
        raise Abort("arm %s (draft_depth %s) failed to serve twice — the d7 deck is REFUSED and that is "
                    "the answer, not something to force: %s"
                    % (arm, a["draft_depth"], json.dumps(attempts[-1])[-1200:]))
    rc, out = ssh("sha256sum %s 2>/dev/null | cut -d' ' -f1" % shlex.quote(a["pkg"] + "/program/llm.loom"),
                  timeout=300)
    doc["program_sha_on_box"] = out.strip()
    doc["program_sha_matches_arm"] = out.strip() == a["llm_sha"]
    ok, mdoc = http_json("/v1/models")
    doc["models"] = [m.get("id") for m in (mdoc.get("data") or [])] if ok else None
    doc["model_served"] = a["model"] in (doc["models"] or [])
    if not doc["program_sha_matches_arm"] or not doc["model_served"]:
        raise Abort("after serving arm %s: program %s, models %s"
                    % (arm, doc["program_sha_on_box"], doc["models"]))
    return doc


def serve_and_verify(arm, label, sink):
    """serve() plus the moment it leaves behind: the pool reading is gated and stored with the record."""
    doc = serve(arm, label)
    m = moment("deploy-arm-%s" % arm.lower(), sink, arm, "deploy")
    doc["moment"] = m["status"]
    pool_gate(m["status"], "deploy arm %s" % arm)
    sink.put("deploy-arm-%s.json" % arm.lower(), doc)
    return doc


# ------------------------------------------------------------------ one round (one depth, one arm)

def ask(arm, content, max_tokens, timeout):
    """One /v1/chat/completions call. A failed leg is data, not a crash: the record keeps the error and
    the caller voids the round (record first, enforce second)."""
    body = json.dumps({"model": analyze.ARMS_META[arm]["model"],
                       "messages": [{"role": "user", "content": content}],
                       "max_tokens": max_tokens, "temperature": 1.0, "stream": False})
    t0 = time.time()
    rc, raw = http("POST", "/v1/chat/completions", body, timeout=timeout)
    wall = round(time.time() - t0, 2)
    try:
        d = json.loads(raw[raw.find("{"):])
    except ValueError:
        return {"ok": False, "error": "unparseable rc=%s: %s" % (rc, raw[:300]), "wall": wall,
                "pt": None, "ct": None, "cached": None, "finish_reason": None}
    u = d.get("usage") or {}
    if "prompt_tokens" not in u:
        return {"ok": False, "error": "no usage.prompt_tokens: %s" % json.dumps(d)[:300], "wall": wall,
                "pt": None, "ct": None, "cached": None, "finish_reason": None}
    ch = (d.get("choices") or [{}])[0]
    return {"ok": True, "error": None, "wall": wall, "pt": u["prompt_tokens"],
            "ct": u.get("completion_tokens"),
            "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0),
            "finish_reason": ch.get("finish_reason")}


def run_round(arm, block, depth_id, runid, sink):
    """The registered decode protocol for one depth (§5): two max_tokens=1 warm-ups, then the (8, 256)
    pair; decode_tps = (ct256 - ct8) / (wall256 - wall8), so the shared prefix's prefill cancels.
    Every field the task's round table asks for is filled here or refused by name."""
    reps, expected, tier, budget = analyze.DEPTH_SPEC[depth_id]
    content, salt, _ = analyze.prompt_for(runid, block, arm, depth_id)
    before = moment("b%d-%s-%s-before" % (block, arm, depth_id), sink, arm, "before")
    pool_gate(before["status"], "round %d/%s %s before" % (block, arm, depth_id))
    acc_before = draft_counters(analyze.ARMS_META[arm]["model"], sink,
                                "b%d-%s-%s-before" % (block, arm, depth_id))
    t0 = time.time()
    warm = [ask(arm, content, 1, budget) for _ in range(2)]
    a = ask(arm, content, 8, budget)
    b = ask(arm, content, 256, budget)
    probe_wall = round(time.time() - t0, 2)
    time.sleep(SETTLE_S)
    after = moment("b%d-%s-%s-after" % (block, arm, depth_id), sink, arm, "after")
    sink.put_text("pool-probe-b%d-%s-%s.json" % (block, arm, depth_id),
                  json.dumps({"before": before["status"], "after": after["status"]}, indent=1,
                             sort_keys=True))
    acc_after = draft_counters(analyze.ARMS_META[arm]["model"], sink, "b%d-%s-%s-after"
                               % (block, arm, depth_id))
    pool_gate(after["status"], "round %d/%s %s after" % (block, arm, depth_id))

    rec = {"block": block, "arm": arm, "depth": depth_id, "metric": analyze.METRIC[depth_id],
           "prompt_tokens": (b["pt"] if b["ok"] else (a["pt"] if a["ok"] else None)),
           "cached_tokens": b["cached"], "ct_8": a["ct"], "ct_256": b["ct"],
           "wall_8": a["wall"], "wall_256": b["wall"], "ttft_s": warm[0]["wall"] if warm else None,
           "leg_walls": [l["wall"] for l in warm] + [a["wall"], b["wall"]],
           "leg_errors": [l["error"] for l in warm] + [a["error"], b["error"]],
           "leg_finish_reasons": [l.get("finish_reason") for l in warm] + [a.get("finish_reason"),
                                                                            b.get("finish_reason")],
           "prompt_sha256": analyze.prompt_sha(content), "salt": salt, "ts": now(), "value": None,
           "probe_wall_s": probe_wall,
           "acceptance": acceptance_delta(acc_before, acc_after),
           "pool": ({"before_gib": before["status"].get("cached_bytes", 0) / GIB
                     if before["status"].get("cached_bytes") is not None else None,
                     "after_gib": after["status"].get("cached_bytes", 0) / GIB
                     if after["status"].get("cached_bytes") is not None else None,
                     "committed_before_gib": before["status"].get("committed_bytes", 0) / GIB
                     if before["status"].get("committed_bytes") is not None else None,
                     "committed_after_gib": after["status"].get("committed_bytes", 0) / GIB
                     if after["status"].get("committed_bytes") is not None else None,
                     "workspace_free_before_bytes": before["status"].get("workspace_free_bytes"),
                     "workspace_free_after_bytes": after["status"].get("workspace_free_bytes"),
                     "registration_before": before["status"].get("registration"),
                     "registration_after": after["status"].get("registration"),
                     "limit_gib": before["status"].get("limit_bytes", 0) / GIB
                     if before["status"].get("limit_bytes") is not None else None,
                     "peak_after_gib": after["status"].get("peak_bytes", 0) / GIB
                     if after["status"].get("peak_bytes") is not None else None}
                    if after.get("status") else None),
           "vram": after.get("vram"), "dmesg_gpu_events": after.get("dmesg_gpu_events"),
           "guard_actions": guard_actions(sink, "b%d-%s-%s" % (block, arm, depth_id),
                                          before["ts"], after["ts"])}
    reasons = []
    if any(not l["ok"] for l in warm):
        reasons.append("warm-up leg failed: %s" % [l["error"] for l in warm if not l["ok"]])
    if not a["ok"] or not b["ok"]:
        reasons.append("measured leg failed: %s" % [l["error"] for l in (a, b) if not l["ok"]])
    else:
        dt = round(b["wall"] - a["wall"], 2)
        n = (b["ct"] or 0) - (a["ct"] or 0)
        rec["new_tokens"] = n
        if dt <= 0 or n <= 0:
            reasons.append("decode pair unusable (dt=%s, new_tokens=%s)" % (dt, n))
        else:
            rec["value"] = round(n / dt, 4)
        if b["cached"] is not None and b["pt"] and b["cached"] < 0.95 * b["pt"]:
            reasons.append("leg256 cached_tokens=%s < 0.95*prompt_tokens=%s (decode is measured on a "
                           "warm prefix)" % (b["cached"], b["pt"]))
    if rec.get("value") is None:
        reasons.append("no value computed")
    if probe_wall > budget:
        reasons.append("probe wall %.1fs exceeds the registered budget %ss (tier %.1fs)"
                       % (probe_wall, budget, tier))
    rec["void_reason"] = "; ".join(reasons) or None
    sink.record(rec)
    return rec


def guard_actions(sink, tag, since, until):
    """The guard journal between two timestamps, summarised and stored (a pool emptied by the
    supervisor is not the pool's own eviction — the ancestor's lesson)."""
    rc, out = ssh("sudo -n journalctl -u loom-pool-guard-apu --since '%s' --until '%s' --no-pager 2>&1"
                  % (since, until), timeout=60)
    lines = [l for l in out.splitlines() if "action=" in l]
    actions = {"trim": 0, "pin": 0, "restart": 0}
    for l in lines:
        for k in actions:
            if "action=%s" % k in l:
                actions[k] += 1
    sink.put_text("guard-%s.txt" % tag, "\n".join(lines) or "(no guard lines in the window)")
    return actions


def run_block(arm, block, runid, sink):
    doc = {"block": block, "arm": arm, "arm_label": analyze.ARMS_META[arm]["label"], "start": now(),
           "depths": {}}
    for depth_id in analyze.DEPTHS:
        rec = run_round(arm, block, depth_id, runid, sink)
        doc["depths"][depth_id] = {"metric": rec["metric"], "value": rec.get("value"),
                                   "void_reason": rec["void_reason"], "salt": rec["salt"],
                                   "acceptance": rec["acceptance"], "pool": rec["pool"]}
    if all(v["void_reason"] for v in doc["depths"].values()):
        sink.put("block-%d-%s.json" % (block, arm), doc)
        raise Abort("block %d/%s produced no usable measurement at any depth" % (block, arm))
    doc["end"] = now()
    sink.put("block-%d-%s.json" % (block, arm), doc)
    return doc


# ------------------------------------------------------------------ restore + verify (§10)

def verify_restored(sink, expect_arm="A"):
    """The battery the task's acceptance names, computed after every restore. Any miss is an Abort."""
    a = analyze.ARMS_META[expect_arm]
    v = {"ts": now(), "arm": expect_arm, "arm_label": a["label"]}
    rc, out = ssh("sha256sum %s 2>/dev/null | cut -d' ' -f1" % shlex.quote(a["deck"]), timeout=60)
    v["deck_sha"] = out.strip()
    v["deck_sha_matches"] = out.strip() == a["deck_sha"]
    rc, out = ssh("cat %s 2>/dev/null" % shlex.quote(a["deck"]), timeout=60)
    try:
        v["deck_draft_depth"] = json.loads(out)["definition"]["draft_depth"]
    except (ValueError, KeyError):
        v["deck_draft_depth"] = None
    v["deck_draft_depth_is_registered"] = v["deck_draft_depth"] == a["draft_depth"]
    rc, out = ssh("sha256sum %s 2>/dev/null | cut -d' ' -f1"
                  % shlex.quote(a["pkg"] + "/program/llm.loom"), timeout=300)
    v["program_sha"] = out.strip()
    v["program_sha_matches"] = out.strip() == a["llm_sha"]
    ok, mdoc = http_json("/v1/models")
    v["models_http_ok"] = ok
    v["model_ids"] = [m.get("id") for m in (mdoc.get("data") or [])] if ok else None
    v["models_non_empty"] = bool(v["model_ids"])
    v["served_model_is_expected"] = a["model"] in (v["model_ids"] or [])
    # a real completion, the same arithmetic the ancestor used (temperature 0, 17x23 -> 391)
    body = json.dumps({"model": a["model"],
                       "messages": [{"role": "user", "content": "What is 17 x 23? Reply with only the "
                                                                 "number."}],
                       "max_tokens": 64, "temperature": 0.0, "stream": False})
    rc, raw = http("POST", "/v1/chat/completions", body, timeout=300)
    try:
        txt = json.loads(raw[raw.find("{"):]).get("choices", [{}])[0].get("message", {}).get("content")
    except ValueError:
        txt = None
    v["completion_raw"] = (txt if txt is not None else raw[:400])
    v["completion_contains_391"] = bool(txt) and "391" in txt
    rc, out = ssh("systemctl is-active loom-serve-apu loom-pool-guard-apu 2>&1", timeout=30)
    v["units"] = out.split()
    m = moment("post-restore", sink, expect_arm, "restore")
    v["registration"] = m["status"].get("registration")
    v["compile_errors"] = m["status"].get("compile_errors")
    v["pool_after_restore"] = m["status"]
    v["dmesg_gpu_events"] = m["dmesg_gpu_events"]
    v["vram"] = m["vram"]
    v["guard_unit"] = m["guard_unit"]
    for key in ("deck_sha_matches", "deck_draft_depth_is_registered", "program_sha_matches",
                "models_non_empty", "served_model_is_expected", "completion_contains_391"):
        if not v.get(key):
            sink.put("verify-live.json", v)
            raise Abort("restore verification failed: %s (%s)" % (key, str(v.get(key))[:200]))
    if v["units"] != ["active", "active"]:
        sink.put("verify-live.json", v)
        raise Abort("restore verification failed: units %s (both units must be active)" % v["units"])
    if v["registration"] != "ready":
        sink.put("verify-live.json", v)
        raise Abort("restore verification failed: registration=%s" % v["registration"])
    pool_gate(m["status"], "post-restore")
    sink.put("verify-live.json", v)
    return v


def restore(sink, run):
    """Serve arm A (the live production d3 deck) and verify it. Called after block 3 and again by the
    atexit backstop — the box is never left on a scratch deck or stopped (trap 29)."""
    doc = serve_and_verify("A", "d7window-restore", sink)
    run["restore"] = doc
    run["verify_live"] = verify_restored(sink, "A")
    return run["verify_live"]


# ------------------------------------------------------------------ main

def build_parser():
    p = argparse.ArgumentParser(prog="window.py", description=__doc__.splitlines()[0])
    p.add_argument("--dry-run", action="store_true", help="print the plan and the exact commands")
    p.add_argument("--selftest", action="store_true", help="run analyze.py's selftest and exit")
    p.add_argument("--attempt", default=None, help="explicit run id (also WINDOW_ATTEMPT)")
    return p


def dry_run():
    print("window    : %s" % analyze.WINDOW)
    print("host      : %s (%s) url %s" % (analyze.HOST_NAME, analyze.HOST_SSH, analyze.URL))
    print("program   : %s  (%s, unchanged by this window)" % (analyze.PROGRAM_SHA[:16], analyze.PACKAGE))
    print("block plan: %s" % " ".join("%d=%s" % (b, a) for b, a in analyze.BLOCK_ORDER))
    for arm in analyze.ARMS:
        print("serve %-2s : %s" % (arm, serve_command(arm, "<runid>")))
    print("depths    : %s" % ", ".join("%s reps=%d expected=%s tier=%ss budget=%ss"
                                       % (d, analyze.DEPTH_SPEC[d][0], analyze.DEPTH_SPEC[d][1],
                                          analyze.DEPTH_SPEC[d][2], analyze.DEPTH_SPEC[d][3])
                                       for d in analyze.DEPTHS))
    print("pool      : abort above %.1f GiB committed, stop above %.1f GiB cached, limit %.1f GiB"
          % (analyze.POOL_ABORT_COMMITTED_GIB, analyze.POOL_STOP_CACHED_GIB, analyze.POOL_LIMIT_GIB))
    print("MDE       : depth %.3f / composite %.3f (carried from the d3 window; trap 21 sigma 2.5%%)"
          % (analyze.MDE_DEPTH, analyze.MDE_COMPOSITE))
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.selftest:
        return analyze.selftest()
    if args.dry_run:
        return dry_run()
    runid = args.attempt or os.environ.get("WINDOW_ATTEMPT") or time.strftime("%Y%m%dT%H%M%SZ",
                                                                                time.gmtime())
    sink = Sink(runid)
    run = {"window": analyze.WINDOW, "runid": runid, "started": now(),
           "prereg_sha256": hashlib.sha256(open(os.path.join(HERE, "PREREGISTRATION.md"),
                                                 "rb").read()).hexdigest(),
           "arms": analyze.ARMS_META, "block_plan": analyze.BLOCK_PLAN, "blocks": {}}
    done = {"v": False}

    def finalize():
        if done["v"]:
            return
        done["v"] = True
        try:
            run["finalize_restore"] = restore(sink, run)
        except Exception as e:                       # the backstop never masks the original error
            sink.put("finalize-error.json", {"error": repr(e), "ts": now()})

    atexit.register(finalize)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(1))
    t0 = time.time()
    try:
        run["preflight"] = preflight(sink)
        sink.put("preflight.json", run["preflight"])
        run["blocks"]["block_1_A"] = run_block("A", 1, runid, sink)          # the live service, no restart
        run["deploy_arm_b"] = serve_and_verify("B", "d7window", sink)        # <-- the d7 answer lives here
        run["blocks"]["block_2_B"] = run_block("B", 2, runid, sink)
        run["blocks"]["block_3_B"] = run_block("B", 3, runid, sink)
        restore(sink, run)                                                   # back to the production deck
        run["blocks"]["block_4_A"] = run_block("A", 4, runid, sink)          # block 4 = the restore read
        run["ended"] = now()
        run["total_wall_s"] = round(time.time() - t0, 1)
        done["v"] = True                                                     # restored inside the plan
        write_run_outputs(sink, run)
        return 0
    except Exception as e:
        run["error"] = repr(e)
        run["ended"] = now()
        run["total_wall_s"] = round(time.time() - t0, 1)
        sink.put("window-abort.json", run)
        raise


def write_run_outputs(sink, run):
    """window.json + summary.json + analysis.txt (the report pastes the analyzer, never retypes it).
    A refused analysis is written down rather than hiding behind an exception."""
    sink.put("window.json", run)
    try:
        summary = analyze.analyze(sink._runs, sink.runid)
    except SystemExit as e:                       # "the window is incomplete, not smaller"
        sink.put("analyze-error.json", {"error": str(e), "n_records": len(sink._runs), "ts": now()})
        write_text(os.path.join(sink.dir, "analysis.txt"),
                   "analyze refused: %s\n%d records were recorded.\n" % (e, len(sink._runs)))
        return
    sink.put("summary.json", summary)
    write_text(os.path.join(sink.dir, "analysis.txt"), analyze.render(summary) + "\n")


if __name__ == "__main__":
    sys.exit(main())
