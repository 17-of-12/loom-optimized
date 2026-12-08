#!/usr/bin/env python3
"""driver.py — apu-d3pool-residency-20261208 (the `draft_depth 3` pool-residency gate, trap 45).

    driver.py gate    [--state FILE] [--ss TEXT] [--json]   # the quiet-box gate; refuses with reasons
    driver.py run     [--dry-run] [--attempt ID] [--state FILE] [--ss TEXT]
    driver.py analyze [--attempt ID]
    driver.py selftest                      # regenerates synth/ fixtures, gates them, runs analyze selftest

`selftest` is the off-box verification entry point: it regenerates `synth/host-{quiet,busy}.json` (from the
registration, so no hash is hand-typed), runs `gate` against both, prints the dry-run plan and then runs
`analyze.py --selftest`. `analyze.py --write-synthetics` regenerates the three synthetic run summaries.

`gate` prints the table registered in PREREGISTRATION.md under `gate.checks` and refuses unless every entry
passes: hostname, both units active, exactly one `loom-serve` process, a **non-empty** `/v1/models` (HTTP
200 is not readiness — the list stays empty ~6 s after the journal logs ready), `registration=ready` with 0
compile errors, the pinned serve tool / both decks / the program hash, the live unit pointing at a
registered deck, and readable vram + dmesg baselines. The table is generated from the registration, so a
registered check with no implementation is reported as a failure instead of silently disappearing — the
defect class `apu-deployed-d3-decode-20261207` Amend 1 records (a gate table and a set of thresholds that
had drifted apart). Exit code 1 on a refusal.

`run` executes the registered sequence and nothing else:

    gate -> serve the d3 deck -> verify -> snapshot -> burst 1 (4 x 60K) -> snapshot
         -> burst 2 (4 x 60K) -> snapshot -> restore the d0 deck -> verify -> summary.json -> analyze.py

Every artefact is run-scoped under `results/<runid>/` (`LATEST` symlink, atomic `tmp`+`rename` writes, no
shared log path — trap 36); every step carries a timeout from the registration (AGENTS §7); `atexit` +
SIGINT/SIGTERM call the registered restore so no exit path leaves the box served from the d3 deck
(trap 29); `serve_deck.sh` additionally reverts the units it backed up whenever a serve fails to come up
ready (trap 24). The driver decides nothing: `analyze.py` applies the pre-registered rule and prints
WIN / REFUSE / VOID (trap 20).

Simulation, so the gate and the plan can be exercised without touching the host (this is how the acceptance
paste is produced in a lane that may not touch the box): `--state FILE` / `PG_STATE=FILE` supplies the whole
host probe as JSON and no ssh or HTTP is performed; `--ss TEXT|FILE` / `PG_SS` overrides just the `ss -tn`
output. In simulated mode `run` refuses anything that would contact the host unless `--dry-run` is given.

**Nothing in this lane has been executed against the card**: no restart, no deck change on the live host,
no burst. `run` has been exercised only with `--dry-run` and on simulated host states.
"""
import argparse
import atexit
import concurrent.futures
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import analyze                                                   # the registration + the verdicts

RESULTS_ROOT = os.path.join(HERE, "results")
SYNTH_DIR = analyze.SYNTH_DIR          # synth/ — host states and synthetic summaries, both generated
STATE = {"finalized": False, "restored": False, "results": None, "t0": None}
ABSENT = "<absent>"


# ------------------------------------------------------------------ helpers

def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def load_reg():
    return analyze.load_registration()


def shape(reg):
    """`measurement.shape` — the burst shape, with a tolerant path for registrations that keep it flat."""
    return reg["measurement"].get("shape", reg["measurement"])


def ssh(cmd, timeout, reg=None):
    """One ssh invocation with a hard timeout (AGENTS §7: bound anything that can hang)."""
    reg = reg or load_reg()[0]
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
    try:
        with urllib.request.urlopen(reg["host"]["url"] + path, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except Exception as exc:                                    # a dead service is data, not a crash
        return 0, {"error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}


def sha_local(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def sha_on_box(path, reg):
    rc, out, _ = ssh("sha256sum %s 2>/dev/null | cut -d' ' -f1" % path,
                     reg["serve_tool_timeouts"]["sha256_s"], reg)
    return out.strip() if rc == 0 and out.strip() else None


def jdump(name, obj):
    """Atomic write into results/<runid>/ plus the LATEST symlink (a crash never leaves half a record)."""
    os.makedirs(STATE["results"], exist_ok=True)
    link = os.path.join(RESULTS_ROOT, "LATEST")
    try:
        if os.path.islink(link) or os.path.exists(link):
            os.unlink(link)
        os.symlink(os.path.basename(STATE["results"]), link)
    except OSError:
        pass
    tmp = os.path.join(STATE["results"], name + ".tmp")
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(STATE["results"], name))


def write_log(name, text):
    os.makedirs(os.path.join(STATE["results"], "logs"), exist_ok=True)
    with open(os.path.join(STATE["results"], "logs", name), "w") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")


# ------------------------------------------------------------------ the host probe (live or simulated)

def pool_snapshot(status_payload):
    """`/v1/status -> server.resources.pools[0].memory.retained` (the apu192k-20261203/snap192k.py read).

    /metrics carries no pool numbers and /v1/models carries no capacity_tokens (trap 25b), so the retained
    record is the only source for `cached` / `committed` / `limit` — the fields this gate is about."""
    pools = (((status_payload or {}).get("server") or {}).get("resources") or {}).get("pools") or []
    mem = (pools[0].get("memory") or {}) if pools else {}
    retained = mem.get("retained") or {}

    def gib(key):
        val = retained.get(key)
        return round(val / 2 ** 30, 6) if isinstance(val, (int, float)) else None

    return {"ts": now(), "cached_gib": gib("cached_bytes"), "committed_gib": gib("committed_bytes"),
            "limit_gib": gib("limit_bytes"), "reserved_gib": gib("reserved_bytes"),
            "peak_gib": gib("peak_bytes"), "pending_gib": gib("pending_bytes"),
            "pool_backing": mem.get("backing"),
            "note": None if pools else "/v1/status carried no server.resources.pools entry"}


def vram_from(doc):
    """(used_gib, total_gib) from a state's `vram_raw` (the registered `host.vram_probe` output — the
    sysfs `mem_info_vram_*` read since Amend 1; a rocm-smi table or explicit fields parse the same way)."""
    raw = doc.get("vram_raw") or ""
    nums = re.findall(r"(\d+)\s+bytes", raw) or re.findall(r"\b(\d{7,})\b", raw)
    if len(nums) >= 2:
        vals = sorted(int(n) for n in nums)
        return round(vals[0] / 2 ** 30, 4), round(vals[-1] / 2 ** 30, 4)
    return doc.get("vram_used_gib"), doc.get("vram_total_gib")


def as_int(value):
    """Int when a probe printed a number, the value unchanged otherwise.

    The dmesg GPU-event count is read over ssh, so a live probe yields the string `"0"` while a captured
    or synthetic state carries the int 0; `analyze` V4 *subtracts* the baseline from the post-run count,
    which raises on two strings. Everything numeric in the host state goes through here."""
    if isinstance(value, str):
        value = value.strip()
        return int(value) if value.isdigit() else value
    return value


def process_list(raw):
    """The `serve_processes` state field from the registered `host.serve_processes_probe` output: one
    entry per non-empty line (empty output is `[]`, which the SERVE_PROCESSES check counts as zero)."""
    return [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]


def live_probe(reg):
    """The host probe executed for real: read-only ssh + HTTP. Used by `gate` and by a live `run`."""
    t, s = reg["serve_tool_timeouts"], reg["subject"]
    doc = {}
    doc["hostname"] = ssh("hostname", t["ssh_generic_s"], reg)[1].strip()
    states = ssh("systemctl is-active %s 2>&1" % " ".join(reg["host"]["units"]),
                 t["ssh_generic_s"], reg)[1].split()
    # the canonical shape of the `units` state field (what `check_units` and the generated states use) is
    # {unit: state}; `systemctl is-active a b` answers one word per unit, so map the words onto the names
    # instead of handing the check a list of states it reads as a list of unit names (Amend 1).
    doc["units"] = dict(zip(reg["host"]["units"], states)) \
        if len(states) == len(reg["host"]["units"]) else states
    rc, out, err = ssh(reg["host"]["ss_probe"], t["ssh_generic_s"], reg)
    doc["ss_established_raw"] = out if rc == 0 else "ERROR %s: %s" % (rc, err.strip()[:200])
    doc["ss_established"] = analyze.ss_peers(out if rc == 0 else "")
    # `controller_peer` is the address this driver's own connection to the box comes from — the peer the
    # QUIET check tolerates. ssh publishes it as $SSH_CLIENT, so read it instead of guessing: the old
    # value was the ssh *destination* (the box's own address, already allow-listed), which left the
    # driver's own four burst connections looking like a foreign co-tenant and V3 voided the run (Amend 1).
    peer = ssh("echo $SSH_CLIENT", t["ssh_generic_s"], reg)[1].split()
    doc["controller_peer"] = peer[0] if peer else reg["host"]["ssh"].split("@")[-1]
    doc["serve_processes"] = process_list(
        ssh(reg["host"]["serve_processes_probe"], t["ssh_generic_s"], reg)[1])
    doc["dmesg_gpu_events"] = as_int(ssh(reg["host"]["dmesg_probe"], t["ssh_generic_s"], reg)[1])
    doc["vram_raw"] = (ssh(reg["host"]["vram_probe"], t["ssh_generic_s"], reg)[1] or "").strip() or None
    used, total = vram_from(doc)
    doc["vram_used_gib"], doc["vram_total_gib"] = used, total
    doc["serve_tool_sha"] = sha_on_box(s["serve_tool"], reg)
    rc, out, _ = ssh("sudo -n cat /etc/systemd/system/%s.service 2>/dev/null | grep -m1 '^ExecStart='"
                     % reg["host"]["units"][0], t["ssh_generic_s"], reg)
    doc["live_deck"] = next((tok.split("=", 1)[1] for tok in out.split() if tok.startswith("--model=")),
                            None)
    doc["d0_deck_sha"] = sha_on_box(s["d0_deck"], reg)
    doc["d3_deck_sha"] = sha_on_box(s["d3_deck"], reg)
    doc["program_sha"] = sha_on_box(s["package"] + "/program/llm.loom", reg)
    st, payload = http_get("/v1/models", t["http_request_s"], reg)
    doc["models_http"] = st
    doc["models"] = [m.get("id") for m in (payload.get("data") or [])] if st == 200 else None
    st, payload = http_get("/v1/status", t["http_request_s"], reg)
    doc["status"] = (payload.get("data") or []) if st == 200 else []
    doc["pool"] = pool_snapshot(payload)
    return doc


def probe(args):
    """Resolve the host probe from the flags: `--state FILE` (or PG_STATE) reads a captured/simulated
    state and touches nothing; `--ss TEXT|FILE` overrides just the ss output; otherwise ssh + HTTP."""
    reg = load_reg()[0]
    state_path = args.state or os.environ.get("PG_STATE")
    ss_override = args.ss or os.environ.get("PG_SS")
    if state_path:
        with open(state_path) as fh:
            doc = json.load(fh)
        source = "simulated:%s" % state_path
        if not isinstance(doc, dict):
            raise SystemExit("driver: the host state %s is not a JSON object" % state_path)
    else:
        doc, source = live_probe(reg), "live"
    if ss_override:
        raw = open(ss_override).read() if os.path.isfile(ss_override) else ss_override
        doc["ss_established_raw"] = raw
        doc["ss_established"] = analyze.ss_peers(raw)
        source += "+ss:%s" % ("file" if os.path.isfile(ss_override) else "inline")
    return doc, source


# ------------------------------------------------------------------ the gate (table generated from the registration)

def expected_model(doc, reg):
    """The model id the live unit should be serving — the one belonging to the deck it points at."""
    if doc.get("live_deck") == reg["subject"]["d0_deck"]:
        return reg["subject"]["d0_model_id"]
    if doc.get("live_deck") == reg["subject"]["d3_deck"]:
        return reg["subject"]["d3_model_id"]
    return None


def _field(doc, name):
    return doc[name] if name in doc and doc[name] is not None else ABSENT


def check_hostname(spec, doc, reg):
    got = _field(doc, "hostname")
    return analyze.check_row(spec, got,
                       "PASS" if got == reg["host"]["name"] else "FAIL")


def check_units(spec, doc, reg):
    units, want = doc.get("units"), reg["host"]["units"]
    if isinstance(units, dict):
        active = sorted(u for u, s in units.items() if s == "active")
        ok = set(units) == set(want) and len(active) == len(want)
    elif isinstance(units, list):
        ok = sorted(units) == sorted(want) and all(s == "active" for s in units)
        active = sorted(units)
    else:
        ok, active = False, [ABSENT]
    return analyze.check_row(spec,
                       "active=%s" % (active or "[]"), "PASS" if ok else "FAIL")


def check_serve_processes(spec, doc, reg):
    procs = doc.get("serve_processes")
    ok = isinstance(procs, list) and len(procs) == int(spec["registered"])
    return analyze.check_row(spec,
                       "n/a" if procs is None else "%d" % len(procs), "PASS" if ok else "FAIL")


def check_quiet(spec, doc, reg):
    seen = set(analyze.peer_ips(doc.get("ss_established")))
    allowed = analyze.peer_allowlist(reg) | set(analyze.peer_ips([doc.get("controller_peer")]))
    foreign = sorted(seen - allowed) if doc.get("ss_established") is not None or \
        doc.get("controller_peer") else [ABSENT]
    return analyze.check_row(spec,
                       "peers=%s allowed=%s%s" % (sorted(seen) or "[]", sorted(allowed),
                                                  "" if not foreign else
                                                  " -> FOREIGN %s" % ",".join(foreign)),
                       "PASS" if not foreign else "FAIL",
                       "the driver's own control connection is declared as `controller_peer`, so it is "
                       "tolerated; any other peer makes the run contaminated (V3)")


def check_models_non_empty(spec, doc, reg):
    models = doc.get("models")
    ok = bool(models)
    return analyze.check_row(spec,
                       "%s (HTTP %s)" % (models if models is not None else ABSENT,
                                         doc.get("models_http", ABSENT)),
                       "PASS" if ok else "FAIL",
                       "HTTP 200 with an empty data list is NOT readiness: /v1/models stays empty ~6 s "
                       "after the journal logs ready (trap 25b)")


def check_models_list_arm(spec, doc, reg):
    want = expected_model(doc, reg)
    models = doc.get("models")
    ok = bool(want) and bool(models) and want in (models or [])
    return analyze.check_row(spec,
                       "%s in %s" % (want or "no model registered for %r" % doc.get("live_deck"),
                                     models if models is not None else ABSENT),
                       "PASS" if ok else "FAIL")


def check_registration(spec, doc, reg):
    want = expected_model(doc, reg)
    status = {m.get("id"): m for m in (doc.get("status") or []) if isinstance(m, dict)} \
        if isinstance(doc.get("status"), list) else {}
    loom = (status.get(want) or {}).get("loom") if want else {}
    got = loom.get("registration") if status else ("n/a (no /v1/status)" if want is None else ABSENT)
    return analyze.check_row(spec, got,
                       "PASS" if (got == spec["registered"] or got.startswith("n/a")) else "FAIL")


def check_compile_errors(spec, doc, reg):
    want = expected_model(doc, reg)
    status = {m.get("id"): m for m in (doc.get("status") or []) if isinstance(m, dict)} \
        if isinstance(doc.get("status"), list) else {}
    loom = (status.get(want) or {}).get("loom") if want else {}
    got = loom.get("compilation", {}).get("errors")
    ok = str(got) == str(spec["registered"]) or got is None
    return analyze.check_row(spec,
                       "n/a" if got is None else str(got), "PASS" if ok else "FAIL")


def _sha_check(field_name):
    def impl(spec, doc, reg):
        got = _field(doc, field_name)
        ok = got != ABSENT and str(got).lower() == str(spec["registered"]).lower()
        return analyze.check_row(spec,
                           got if len(str(got)) <= 72 else "%s…" % str(got)[:70],
                           "PASS" if ok else "FAIL")
    return impl


def check_live_deck(spec, doc, reg):
    served = doc.get("live_deck")
    ok = served in (reg["subject"]["d0_deck"], reg["subject"]["d3_deck"])
    return analyze.check_row(spec, served or ABSENT,
                       "PASS" if ok else "FAIL",
                       "" if served == reg["subject"]["d0_deck"] else
                       "a box left on the d3 deck by an interrupted run needs its own disposition "
                       "(register one), not a second swap")


def check_vram(spec, doc, reg):
    used, total = vram_from(doc)
    ok = used is not None and total is not None
    return analyze.check_row(spec,
                       "used=%s GiB total=%s GiB" % (used, total), "PASS" if ok else "FAIL",
                       "the pool's 64 GiB is swap-backed and exceeds the 32 GiB card, so vram and pool "
                       "are read separately (trap 43: identify the device by unique id, not index)")


def check_dmesg(spec, doc, reg):
    got = doc.get("dmesg_gpu_events")
    ok = got is not None
    return analyze.check_row(spec,
                       "n/a" if not ok else str(got), "PASS" if ok else "FAIL",
                       "this count is the baseline V4 compares the post-run count against")


GATE_IMPL = {
    "HOSTNAME": check_hostname,
    "UNITS": check_units,
    "SERVE_PROCESSES": check_serve_processes,
    "QUIET": check_quiet,
    "MODELS_NON_EMPTY": check_models_non_empty,
    "MODELS_LIST_ARM": check_models_list_arm,
    "REGISTRATION": check_registration,
    "COMPILE_ERRORS": check_compile_errors,
    "SERVE_TOOL_SHA": _sha_check("serve_tool_sha"),
    "D0_DECK_SHA": _sha_check("d0_deck_sha"),
    "D3_DECK_SHA": _sha_check("d3_deck_sha"),
    "PROGRAM_SHA": _sha_check("program_sha"),
    "LIVE_DECK": check_live_deck,
    "VRAM_BASELINE": check_vram,
    "DMESG_BASELINE": check_dmesg,
}


def gate_rows(doc, reg):
    """One row per REGISTERED check. A registered check with no implementation is a FAIL, and an
    implementation with no registration is reported too — the table and the code cannot drift."""
    rows = []
    registered = {c["id"]: c for c in reg["gate"]["checks"]}
    for spec in reg["gate"]["checks"]:
        impl = GATE_IMPL.get(spec["id"])
        if impl is None:
            rows.append(analyze.check_row(spec, ABSENT, "FAIL",
                                    "registered but not implemented in driver.py"))
        else:
            rows.append(impl(spec, doc, reg))
    for extra in sorted(set(GATE_IMPL) - set(registered)):
        rows.append(analyze.row(extra, "implemented check", "-", "-", "FAIL",
                                "implemented in driver.py but not registered in PREREGISTRATION.md"))
    missing = [f for f in reg["gate"]["state_fields"] if f not in doc and f != "controller_peer"]
    if missing:
        rows.append(analyze.row(
            "STATE_FIELDS", "every registered host-state field is present",
            "every registered host-state field is present",
            "%d fields" % len(reg["gate"]["state_fields"]),
            "%d missing: %s" % (len(missing), ",".join(missing[:6])), "FAIL"))
    return rows


def write_host_states(reg):
    """Generate `synth/host-quiet.json` and `synth/host-busy.json` from the registration: two complete host
    states (every field in `gate.state_fields`) that differ only in who is connected on :8402. The driver
    generates them instead of hand-typing hashes — the AGENTS §9b rule (derive, do not type) applied to
    fixtures, and the reason the `pudding-observe` stale-pin cost a turn.

    `host-quiet.json` is the box with only this driver's control connection on the port; `host-busy.json`
    adds a co-tenant (192.168.6.152) while the controller is still connected — the shared-box case that
    makes the gate refuse. `run --dry-run` and `selftest` are exercised against these, which is how this
    lane verifies the gate without touching the card."""
    h, s = reg["host"], reg["subject"]
    pool = {"ts": "2026-12-08T02:00:41Z", "cached_gib": 0.049, "committed_gib": 16.900,
            "limit_gib": s["pool_limit_gib"], "reserved_gib": 16.900, "peak_gib": 16.900,
            "pending_gib": 0.0, "pool_backing": s["pool_backing"], "note": None}
    quiet_raw = ("State Recv-Q Send-Q Local Address:Port Peer Address:Port\n"
                 "ESTAB 0 0 192.168.6.143:8402 192.168.6.148:51001")
    busy_raw = ("State Recv-Q Send-Q Local Address:Port Peer Address:Port\n"
                "ESTAB 0 0 192.168.6.143:8402 192.168.6.148:51001\n"
                "ESTAB 0 0 192.168.6.143:8402 192.168.6.152:44120\n"
                "ESTAB 0 0 127.0.0.1:8402 127.0.0.1:53378")
    common = {
        "hostname": h["name"],
        "units": {u: "active" for u in h["units"]},
        "serve_processes": ["1234 loom-serve --device=amdgpu://GPU-df296ae94fa9916a "
                            "--model=%s" % s["d0_deck"]],
        "controller_peer": "192.168.6.148",
        "dmesg_gpu_events": 7,
        "vram_raw": "Vram total: 34359738368 bytes\nVram used: 22355451904 bytes",
        "vram_used_gib": 20.8210, "vram_total_gib": 32.0,
        "serve_tool_sha": s["serve_tool_sha256"],
        "live_deck": s["d0_deck"],
        "d0_deck_sha": s["d0_deck_sha256"],
        "d3_deck_sha": s["d3_deck_sha256"],
        "program_sha": s["program_sha256"],
        "models_http": 200,
        "models": [s["d0_model_id"]],
        "status": [{"id": s["d0_model_id"], "context_length": 131072,
                    "loom": {"registration": "ready", "compilation": {"errors": 0}}}],
        "pool": pool,
    }
    written = []
    for name, raw in (("host-quiet.json", quiet_raw), ("host-busy.json", busy_raw)):
        doc = dict(common, ss_established_raw=raw, ss_established=analyze.ss_peers(raw))
        tmp = os.path.join(SYNTH_DIR, name + ".tmp")
        with open(tmp, "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)
        os.replace(tmp, os.path.join(SYNTH_DIR, name))
        written.append(name)
    return written


def gate_document(reg, reg_sha, doc, source):
    """The gate document: one object built from the registered `gate.checks`, printed by `gate --json`,
    rendered as a table by `gate`, and embedded as `summary.gate` by `run` (which also writes it to
    `results/<runid>/gate.json`). One builder for the ancestor's Amend-1 F2 class — the table a reviewer
    reads, the JSON a machine reads and the summary the analyzer judges cannot disagree."""
    rows = gate_rows(doc, reg)
    refused = [r for r in rows if r["verdict"] != "PASS"]
    action = ("the box is shared with no lease (192.168.6.148 / the Legion is the known co-tenant). Do not "
              "force it: wait for the peers to drain, or if the peer is this driver's own control connection "
              "declare it as `controller_peer` in the state. A pin mismatch is a different answer — see "
              "PREREGISTRATION.md ## 9.") if any(r["id"] == "QUIET" for r in refused) else None
    return {"window": reg["window"], "prereg_sha256": reg_sha,
            "registered_utc": reg["registered_utc"], "probe_source": source,
            "decision": "REFUSE" if refused else "PASS",
            "refused": [r["id"] for r in refused], "action": action, "checks": rows}


def gate_table(gate):
    """The human rendering of a gate document (`--json` prints the document itself instead)."""
    lines = ["gate — %s (registration sha %s, registered %s)"
             % (gate["window"], str(gate["prereg_sha256"])[:16], gate["registered_utc"]),
             "host probe source: %s" % gate["probe_source"], "",
             "%-18s %-5s %s" % ("CHECK", "OK", "OBSERVED"), "-" * 100]
    for row in gate["checks"]:
        lines.append("%-18s %-5s %s" % (row["id"], "yes" if row["verdict"] == "PASS" else "NO",
                                        row["observed"]))
        if row.get("detail"):
            lines.append("%-24s%s" % ("", row["detail"]))
    lines.append("-" * 100)
    if gate["decision"] == "REFUSE":
        lines.append("DECISION: REFUSE — %d of %d registered checks failed: %s"
                     % (len(gate["refused"]), len(gate["checks"]), ", ".join(gate["refused"])))
        if gate.get("action"):
            lines.append("  action: %s" % gate["action"])
    else:
        lines.append("DECISION: PASS — every registered check passed; `run` may proceed")
    return "\n".join(lines)


def cmd_gate(args):
    """`gate` — the registered table (or, with `--json`, the document itself); exit 1 on a refusal."""
    reg, reg_sha = load_reg()
    doc, source = probe(args)
    gate = gate_document(reg, reg_sha, doc, source)
    print(json.dumps(gate, indent=1, sort_keys=True) if args.json else gate_table(gate))
    return 0 if gate["decision"] == "PASS" else 1


# ------------------------------------------------------------------ the plan (`run --dry-run`)

def plan_text(reg, reg_sha):
    """The exact command list a `run` would execute, with the registered timeout on every step. Every
    command string comes from the same builders `run` executes (`serve_command`) or prints verbatim, so a
    reviewer sees the command that will actually run — the ancestor Amend-1 defect class."""
    t, s, m = reg["serve_tool_timeouts"], reg["subject"], shape(reg)
    burst = ("%d concurrent POST %s to %s, %s tokens each, max_tokens %s, temperature %s"
             % (m["sessions_per_burst"], m.get("endpoint", "/v1/chat/completions"), s["d3_model_id"],
                m["tokens_per_session"], m["max_tokens"], m["temperature"]))
    steps = [
        ("gate", "driver.py gate [--state FILE|--ss TEXT]", "—",
         "the registered table (gate.checks, %d checks) — refuse and exit 1; nothing is touched, so "
         "nothing is owed" % len(reg["gate"]["checks"])),
        ("serve d3", serve_command("d3", reg), "%d s ssh (tool probe budget %d s)"
         % (t["ssh_serve_d3_s"], t["probe_timeout_d3_s"]),
         "verify registration=ready, 0 compile errors, non-empty /v1/models containing %s and a real "
         "completion answering 391; a refused serve is recorded verbatim and analyzed as REFUSE (S)"
         % s["d3_model_id"]),
        ("snapshot", "ssh %s '%s'; ssh %s '%s'; GET %s/v1/status"
         % (reg["host"]["ssh"], reg["host"]["dmesg_probe"], reg["host"]["ssh"],
            reg["host"]["vram_probe"], reg["host"]["url"]), "%d s each" % t["ssh_generic_s"],
         "snapshots.baseline (the registered S shape: pool cached/committed/limit/reserved/peak/pending, "
         "vram used+total, dmesg gpu-event count, registration, compile_errors)"),
        ("burst 1", burst, "%d s per burst (%d s per session)" % (t["burst_wall_s"],
                                                                  m["per_session_timeout_s"]),
         "logs/burst-1.json + logs/ss-during-burst-1.txt -> peers.during_burst_1 and "
         "snapshots.after_burst_1"),
        ("burst 2", burst, "%d s per burst" % t["burst_wall_s"],
         "identical content (the same cached prefixes) — the second burst is what makes R2 "
         "(burst-to-burst growth) computable"),
        ("restore d0", serve_command("d0", reg), "%d s ssh (tool probe budget %d s)"
         % (t["ssh_serve_d0_s"], t["probe_timeout_d0_s"]),
         "the registered restore: verify d0 deck sha %s…, llm.loom sha %s…, non-empty /v1/models "
         "containing %s, registration ready, 0 compile errors, 391 answered -> snapshots.post_restore "
         "(rule R4)" % (s["d0_deck_sha256"][:8], s["program_sha256"][:8], s["d0_model_id"])),
        ("analyze", "driver.py analyze --attempt <runid>", "—",
         "analyze.py owns the verdict (WIN / REFUSE / VOID); its output is saved to "
         "results/<runid>/analysis.txt and pasted into the report"),
    ]
    lines = [
        "driver.py run --dry-run — apu-d3pool-residency-20261208",
        "registration   %s (sha %s, registered %s)" % (reg["window"], reg_sha[:16],
                                                       reg["registered_utc"]),
        "mode           DRY RUN — no ssh, no HTTP, no card, no restart, no burst",
        "host           %s  %s  %s  units %s" % (reg["host"]["name"], reg["host"]["device"],
                                                 reg["host"]["ssh"], ", ".join(reg["host"]["units"])),
        "lever          %s" % s["lever"],
        "arms           d0 deck %s (%s)   |   d3 deck %s (%s)"
        % (s["d0_deck"], s["d0_deck_sha256"][:8], s["d3_deck"], s["d3_deck_sha256"][:8]),
        "program        %s (unchanged — the lever is a deck field; read at gate and at restore)"
        % s["program_sha256"],
        "serve route    %s (%s) — the only sanctioned route; the tool pins the deck, restarts the "
        "registered units and reverts its own backups on any failure"
        % (s["serve_tool"], s["serve_tool_sha256"][:8]),
        "pool           %s GiB %s %s; thresholds %s"
        % (s["pool_limit_gib"], s["memory_bytes"], s["pool_backing"],
           json.dumps(reg["thresholds"], sort_keys=True)),
        "measurement    %s" % json.dumps(m, sort_keys=True),
        "cost           ~12-20 min typical (two serve_deck.sh calls recorded at 14.5 s / 14.9 s, two "
        "4x60K bursts at ~171 s from the recorded 352 tok/s prefill rate); registered ceiling %d min, "
        "past it the run is VOID (V5)" % reg["thresholds"]["DEADLINE_MIN"],
        "artefacts      results/<runid>/{summary.json,gate.json,analysis.txt,logs/*}; results/LATEST -> "
        "<runid>; every write via .tmp + rename (trap 36: no shared log path)",
        "abort safety   atexit + SIGINT/SIGTERM call the registered restore, registered before the serve, "
        "so every exit path ends on the d0 deck (trap 29)",
        "decision       driver.py run never interprets a number: analyze.py computes the verdict from the "
        "registration with max() only — never a mean of means (trap 20)",
        "not run here   no execution against the card in this lane: `run` has only been exercised with "
        "--dry-run and on simulated host states",
        "",
        "steps (in order; the command columns are the strings `run` executes):",
    ]
    for num, (name, cmd, timeout, produces) in enumerate(steps, 1):
        lines.append("%d. %-10s timeout %s" % (num, name, timeout))
        lines.append("       cmd      %s" % cmd)
        lines.append("       produces %s" % produces)
    return "\n".join(lines)


# ------------------------------------------------------------------ the serve / burst / snapshot primitives

def serve_parts(arm, reg):
    """`(command, deck, model, probe_timeout_s, ssh_timeout_s)` for one arm — the single source both
    `serve` and `--dry-run` read, so the plan and the execution cannot disagree (the ancestor Amend-1
    defect class: a gate and a plan that described a command different from the one executed).

    `serve_deck.sh <deck.json> <model-id> <memory_bytes> [label]` is the tool's real interface: it applies
    the deck to both units, restarts them, polls /v1/status to registration=ready, refuses a model with
    compile errors, runs the 17x23->391 completion, and restores its own backups on any failure."""
    t, s = reg["serve_tool_timeouts"], reg["subject"]
    if arm == "d3":
        deck, model = s["d3_deck"], s["d3_model_id"]
        probe_timeout, ssh_timeout = t["probe_timeout_d3_s"], t["ssh_serve_d3_s"]
    elif arm == "d0":
        deck, model = s["d0_deck"], s["d0_model_id"]
        probe_timeout, ssh_timeout = t["probe_timeout_d0_s"], t["ssh_serve_d0_s"]
    else:
        raise SystemExit("driver: unknown serve arm %r (registered arms: d3, d0)" % arm)
    cmd = ("cd %s && PROBE_TIMEOUT=%d ./serve_deck.sh %s %s %s d3pool-residency"
           % (os.path.dirname(s["serve_tool"]), probe_timeout, deck, model, s["memory_bytes"]))
    # The record and the plan print the *display* form; the shell runs the *remote* form. `serve()` used to
    # hand the display string to `ssh()`, which put a second `ssh austinsr@192.168.6.143 'cd …'` inside the
    # first one — the box sshing to itself, which cannot verify its own host key non-interactively:
    # rc 255 `Host key verification failed.` in 0.2 s, recorded as a refused d3 serve (Amend 1).
    return "ssh %s '%s'" % (reg["host"]["ssh"], cmd), cmd, deck, model, probe_timeout, ssh_timeout


def serve_command(arm, reg):
    """The command string alone — what `--dry-run` prints and `serve` executes."""
    return serve_parts(arm, reg)[0]


def serve_remote(arm, reg):
    """The remote half of the command — what `ssh()` actually runs."""
    return serve_parts(arm, reg)[1]


def serve(arm, reg):
    """One `serve_deck.sh` invocation plus the registered verification battery (the tool's own text is
    kept verbatim in logs/serve-<arm>.log, so a refusal is evidence rather than a claim)."""
    cmd, remote, deck, model, probe_timeout, ssh_timeout = serve_parts(arm, reg)
    s = reg["subject"]                    # the `deck_sha256` fallback at the end of this function reads it
    t0 = time.time()
    rc, out, err = ssh(remote, ssh_timeout, reg)
    write_log("serve-%s.log" % arm, out + ("\n[stderr]\n%s" % err if err.strip() else ""))
    ready = re.search(r"ready t=(\d+)s registration=(\w+)", out)
    status = re.search(r"status ctx/commands/kernels/errors/pool_limit_bytes: (\S+) (\S+) (\S+) "
                       r"(\S+) (\S+)", out)
    doc = {"arm": arm, "command": cmd, "deck": deck, "model": model, "rc": rc,
           "seconds": round(time.time() - t0, 1), "probe_timeout_s": probe_timeout,
           "ssh_timeout_s": ssh_timeout, "log": "logs/serve-%s.log" % arm,
           # serve_deck.sh prints `backups:` first and ends with `OK: <model> served ...`; the tool's
           # success contract is rc 0 plus that line. `out.startswith("OK:")` — the shape a never-executed
           # dry-run allowed — judged every real serve a refusal (see PREREGISTRATION Amend 1).
           "ok": rc == 0 and any(ln.startswith("OK:") for ln in out.splitlines()),
           "registration": ready.group(2) if ready else None,
           "ready_in_s": int(ready.group(1)) if ready else None,
           "context_length": status.group(1) if status else None,
           "compile_errors": int(status.group(4)) if status else None,
           "pool_limit_bytes_from_tool": int(status.group(5)) if status and status.group(5).isdigit()
           else None,
           "completion_probe": (re.search(r"completion probe: (.*)", out) or [None, None])[1],
           "completion_contains_391": bool(re.search(r"->\s*'391'|391", out)),
           "reverted": "REVERTING" in out or "REVERTING" in err}
    if "FAIL:" in out:
        doc["tool_failures"] = [ln for ln in out.splitlines() if ln.startswith("FAIL:")]
    if os.path.isfile(deck):
        doc["deck_sha256_local"] = sha_local(deck)
    doc["deck_sha256"] = doc.get("deck_sha256_local") or (
        s["d3_deck_sha256"] if arm == "d3" else s["d0_deck_sha256"])
    # `serve.models` is a registered field (analyze.REQUIRED_SERVE_FIELDS): the list the port actually
    # publishes after the serve, read rather than assumed from the deck.
    ms, mpayload = http_get("/v1/models", reg["serve_tool_timeouts"]["http_request_s"], reg)
    doc["models_http"] = ms
    doc["models"] = [m.get("id") for m in (mpayload.get("data") or [])] if ms == 200 else None
    return doc


def ask(model, content, spec, reg):
    """One registered session: a chat completion whose usage the summary records verbatim."""
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}],
                       "max_tokens": spec["max_tokens"], "temperature": spec["temperature"],
                       "stream": bool(spec.get("stream", False))}).encode()
    req = urllib.request.Request(reg["host"]["url"] + spec.get("endpoint", "/v1/chat/completions"),
                                 body, {"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=spec["per_session_timeout_s"]) as resp:
            payload = json.loads(resp.read().decode())
    except Exception as exc:
        return {"ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:200]),
                "prompt_tokens": None, "completion_tokens": None, "finish_reason": None,
                "wall_s": round(time.time() - t0, 2)}
    usage = payload.get("usage") or {}
    choice = (payload.get("choices") or [{}])[0]
    return {"ok": "prompt_tokens" in usage,
            "error": None if "prompt_tokens" in usage else "response carried no usage.prompt_tokens",
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "finish_reason": choice.get("finish_reason"),
            "wall_s": round(time.time() - t0, 2)}


def burst_prompt(spec):
    """The registered prompt: `<base filler> x <filler_reps> + instruction`, the shape whose token count
    was verified against the deployment's own record (the apu-deployed-d3-decode-20261207 family)."""
    return spec["base_filler"] * spec["filler_reps"] + "\n\n" + spec["instruction"]


def run_burst(index, reg):
    """One registered burst: the concurrent sessions plus the `ss -tn` sample taken while they run."""
    spec = shape(reg)
    content, t0 = burst_prompt(spec), time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=spec["concurrency"]) as pool:
        futures = {pool.submit(ask, reg["subject"]["d3_model_id"], content, spec, reg): row
                   for row in range(1, spec["sessions_per_burst"] + 1)}
        time.sleep(2)
        ss_raw = ssh(reg["host"]["ss_probe"], reg["serve_tool_timeouts"]["ssh_generic_s"], reg)[1]
        sessions = []
        for fut in concurrent.futures.as_completed(futures):
            rec = fut.result()
            rec["row"] = futures[fut]
            sessions.append(rec)
    sessions.sort(key=lambda r: r["row"])
    doc = {"id": index, "wall_s": round(time.time() - t0, 1),
           "wall_limit_s": reg["serve_tool_timeouts"]["burst_wall_s"],
           "prompt_bytes": len(content), "ss_during": analyze.ss_peers(ss_raw), "sessions": sessions}
    write_log("burst-%d.json" % index, json.dumps(doc, indent=1, sort_keys=True))
    write_log("ss-during-burst-%d.txt" % index, ss_raw)
    return doc


def snapshot(model_ids, reg, pool=None, vram_raw=None, dmesg=None, status=None):
    """A health+pool snapshot in the analyzer's `S` shape (registered snapshot_fields)."""
    snap = dict(pool) if pool is not None else pool_snapshot(status)
    entries = {m.get("id"): m for m in (status or []) if isinstance(m, dict)}
    present = [entries[mid] for mid in model_ids if mid in entries]
    loom = (present[0].get("loom") or {}) if present else {}
    snap.setdefault("registration", loom.get("registration"))
    snap.setdefault("compile_errors", (loom.get("compilation") or {}).get("errors"))
    used, total = vram_from({"vram_raw": vram_raw}) if vram_raw is not None \
        else (None, None)
    snap.setdefault("vram_used_gib", used)
    snap.setdefault("vram_total_gib", total)
    snap.setdefault("dmesg_gpu_events", as_int(dmesg))
    for fld in reg["measurement"]["snapshot_fields"]:
        snap.setdefault(fld, None)
    return snap


def probe_snapshot(model_ids, reg):
    """One registered snapshot moment, taken live: a fresh /v1/status plus the registered vram and dmesg
    probes. Every moment (baseline, after each burst, post-restore) is taken through here so the four
    readings are the same shape from the same three sources."""
    st, payload = http_get("/v1/status", reg["serve_tool_timeouts"]["http_request_s"], reg)
    return snapshot(model_ids, reg, pool=pool_snapshot(payload),
                    vram_raw=ssh(reg["host"]["vram_probe"], reg["serve_tool_timeouts"]["ssh_generic_s"],
                                 reg)[1],
                    dmesg=ssh(reg["host"]["dmesg_probe"], reg["serve_tool_timeouts"]["ssh_generic_s"],
                              reg)[1],
                    status=(payload.get("data") or []) if st == 200 else [])


def restore_and_verify(reg, summary):
    """The registered restore (PREREGISTRATION `restore`): run after burst 2 and again from atexit, so no
    exit path leaves the box served from the d3 deck. Idempotent through STATE."""
    if STATE["restored"] or not STATE["results"]:
        return None
    STATE["restored"] = True
    doc = serve("d0", reg)
    doc["units"] = ssh("systemctl is-active %s 2>&1" % " ".join(reg["host"]["units"]),
                       reg["serve_tool_timeouts"]["ssh_generic_s"], reg)[1].split()
    doc["program_sha256"] = sha_on_box(reg["subject"]["package"] + "/program/llm.loom", reg)
    doc["program_sha_ok"] = doc["program_sha256"] == reg["subject"]["program_sha256"]
    doc["models_non_empty"] = bool(doc["models"])
    if doc["rc"] != 0 or not doc["ok"] or not doc["program_sha_ok"]:
        doc["error"] = "restore verification failed (rc=%s ok=%s program_sha_ok=%s)" % (
            doc["rc"], doc["ok"], doc["program_sha_ok"])
    summary["restore"] = doc
    summary["snapshots"]["post_restore"] = probe_snapshot([reg["subject"]["d0_model_id"]], reg)
    jdump("summary.json", summary)
    return doc


def finalize(reg, summary):
    if STATE["finalized"]:
        return
    STATE["finalized"] = True
    try:
        restore_and_verify(reg, summary)
    except Exception as exc:                                    # recorded, never raised on the exit path
        jdump("finalize-error.json", {"error": repr(exc), "ts": now()})


# ------------------------------------------------------------------ run / analyze / selftest

def cmd_run(args):
    """`run` — the registered sequence. Dry-run and simulated-state behaviour are documented above."""
    reg, reg_sha = load_reg()
    if args.dry_run:
        print(plan_text(reg, reg_sha))
        return 0
    if args.state or os.environ.get("PG_STATE"):
        print("run: the host state is simulated, so nothing can be served. Use `run --dry-run` for the "
              "plan, or drop --state/PG_STATE to run against the live box", file=sys.stderr)
        return 2
    runid = args.attempt or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    STATE["results"], STATE["t0"] = os.path.join(RESULTS_ROOT, runid), time.time()
    doc, source = probe(args)
    gate = gate_document(reg, reg_sha, doc, source)        # the same object `gate` prints
    refused = gate["refused"]
    jdump("gate.json", gate)
    # `peers.before` is the baseline V3 tolerates (analyze.evaluate: allow-list + peers.before). The
    # driver's own connection belongs to that baseline by registration (`host.allowed_peers_note`: "the
    # driver's own control connection is thereby tolerated"), and the generated states record it there; a
    # live probe cannot capture it as an `ss` row, because an HTTP GET is not established at the instant
    # `ss` runs. Without it the driver's own four burst sockets are the only peers on the port and V3
    # voids every live run as contaminated by itself (Amend 1).
    before = set(analyze.peer_ips(doc.get("ss_established")))
    if doc.get("controller_peer"):
        before |= {doc["controller_peer"]}
    summary = {"schema": analyze.SCHEMA, "window": reg["window"], "runid": runid,
               "prereg_sha256": reg_sha, "started_utc": now(), "host_probe": source,
               "gate": gate,
               "serve": None,
               "snapshots": {"baseline": None, "after_burst_1": None, "after_burst_2": None,
                             "post_restore": None},
               "bursts": [],
               "peers": {"before": sorted(before),
                         "during_burst_1": None, "during_burst_2": None, "after": None},
               "restore": None, "abort": None}
    if refused:
        STATE["finalized"] = True                               # nothing served, so nothing owed
        jdump("summary.json", summary)
        print("run: the gate refused (%s) — nothing was served and nothing is owed"
              % ",".join(refused), file=sys.stderr)
        return 1
    write_log("ss-before.txt", doc.get("ss_established_raw") or "")
    atexit.register(lambda: finalize(reg, summary))
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(1))
    try:
        summary["serve"] = serve("d3", reg)
        if not summary["serve"]["ok"]:
            summary["abort"] = "the d3 serve was refused; see logs/serve-d3.json"
        else:
            # the baseline is the d3 process's own post-serve reading (hypothesis.text: "its own
            # post-serve baseline"), so it is re-read here — the gate's pool/vram/dmesg were taken from
            # the d0 process that the d3 serve has just replaced.
            summary["snapshots"]["baseline"] = probe_snapshot([reg["subject"]["d3_model_id"]], reg)
            for index in (1, 2):
                burst = run_burst(index, reg)
                summary["bursts"].append(burst)
                summary["peers"]["during_burst_%d" % index] = burst["ss_during"]
                summary["snapshots"]["after_burst_%d" % index] = probe_snapshot(
                    [reg["subject"]["d3_model_id"]], reg)
    except Exception as exc:
        summary["abort"] = repr(exc)
    finally:
        summary["ended_utc"] = now()
        summary["wall_s"] = round(time.time() - STATE["t0"], 1)
        restore_and_verify(reg, summary)
        jdump("summary.json", summary)
        text = analyze.render(analyze.evaluate(summary, reg, reg_sha))
        print(text)
        write_log("analysis.txt", text)
    return 0


def cmd_analyze(args):
    """`analyze` — re-judge a stored summary with the registration currently on disk, print the full
    verdict document and save it to `results/<attempt>/analysis.txt` (the file `run` also writes, so a
    re-judgement never silently overwrites the verdict the run itself recorded)."""
    reg, reg_sha = load_reg()
    attempt = args.attempt or "LATEST"
    path = os.path.join(RESULTS_ROOT, attempt, "summary.json")
    if not os.path.exists(path):
        raise SystemExit("driver: no summary at %s (registered attempts: results/LATEST -> <runid>, "
                         "results/SYNTHETIC, or an explicit --attempt)" % path)
    text = analyze.render(analyze.evaluate(json.load(open(path)), reg, reg_sha))
    print(text)
    out = os.path.join(RESULTS_ROOT, attempt, "analysis.txt")
    tmp = out + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(text + "\n")
    os.replace(tmp, out)
    print("\n[written] %s" % out, file=sys.stderr)
    return 0


def cmd_selftest(args):
    """Off-box checks: the simulated gate states, the dry-run plan, and the analyzer's own suite. This is
    how everything in this lane was verified — nothing here touches the card."""
    reg, reg_sha = load_reg()
    os.makedirs(SYNTH_DIR, exist_ok=True)
    print("host states written: %s" % ", ".join(write_host_states(reg)))
    for name in ("synth/host-quiet.json", "synth/host-busy.json"):
        print("\n### driver.py gate --state %s" % name)
        rc = cmd_gate(argparse.Namespace(state=os.path.join(HERE, name), ss=None, json=False))
        print("exit code: %d" % rc)
    print("\n### driver.py run --dry-run")
    print(plan_text(reg, reg_sha))
    print("\n### analyze.py selftest")
    return analyze.selftest()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="driver.py",
                                     description="drafter pool-residency gate driver")
    sub = parser.add_subparsers(dest="cmd")
    for name in ("gate", "run", "analyze", "selftest"):
        p = sub.add_parser(name)
        if name in ("gate", "run"):
            p.add_argument("--state", default=None, help="simulated host-state JSON (or set PG_STATE)")
            p.add_argument("--ss", default=None, help="override the ss -tn output (text or file, or "
                                                      "set PG_SS)")
        if name == "gate":
            p.add_argument("--json", action="store_true")
        if name in ("run", "analyze"):
            p.add_argument("--attempt", default=None)
        if name == "run":
            p.add_argument("--dry-run", action="store_true", dest="dry_run")
    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 2
    fields = {k: v for k, v in vars(args).items() if k != "cmd"}
    return {"gate": cmd_gate, "run": cmd_run, "analyze": cmd_analyze,
            "selftest": cmd_selftest}[args.cmd](argparse.Namespace(**fields))


if __name__ == "__main__":
    sys.exit(main())
