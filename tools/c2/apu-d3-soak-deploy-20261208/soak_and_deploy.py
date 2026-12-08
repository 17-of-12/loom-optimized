#!/usr/bin/env python3
"""apu-d3-soak-deploy-20261208 — the adoption action that the d3-exhaustion gate's ADMIT names.

Gate 2 (`../apu-d3-exhaustion-20261208`, registration `de96af24...`, attempt `20261208T125631Z`) returned
ADMIT and then stopped: its own `soak_and_deploy` section (PREREGISTRATION.md:261-266) registers what
follows an ADMIT — the trap-23 soak, the `serve_deck.sh` deploy of the d3 deck, and the `docs/34` ledger
row — and none of it ran, so no `soak.json`, no `deploy.json` and no ledger row existed. This directory
runs that action and records it. Gate 1 (`apu-d3pool-residency-20261208`, REFUSE) and gate 2's own
registration and results are not touched: everything here writes under this directory.

    preflight   the registered host probe + the registered 19-check pre-flight gate, captured live
    deploy      the registered d3 serve command (the pinned tool), recorded as `deploy.json`
    soak        trap 23 — two consecutive registered rounds (4 x 60,000 derived-salt sessions), each
                followed by the registered verification battery; recorded as `soak.json`
    state       the live-state table (deck + sha, program sha, draft_depth, /v1/models, a real completion,
                units, MainPID, vram, pool) read from the box, not from the records

Everything is read through gate 2's own driver and analyzer, so the serve command string, the prompt/salt
rule, the snapshot shape and the gate table are the registered ones rather than a second implementation
(the ancestor's Amend-1 defect class: an executor with its own copy of the rules).
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

GATE_DIR = "/home/user/projects/loom-optimized/tools/c2/apu-d3-exhaustion-20261208"
sys.path.insert(0, GATE_DIR)
import analyze                                               # noqa: E402  (the registration)
import driver                                                # noqa: E402  (the registered probes + serve)

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")
NEEDLE = "What is 17 x 23? Reply with only the number."    # serve_deck.sh's own probe, reused verbatim


# ------------------------------------------------------------------------------- recording

def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def runid():
    """One run id shared by every subcommand (the attempt dir under results/, trap 36)."""
    os.makedirs(RESULTS, exist_ok=True)
    marker = os.path.join(RESULTS, "RUNID")
    if not os.path.isfile(marker):
        with open(marker + ".tmp", "w") as fh:
            fh.write(driver.runid_now())
        os.replace(marker + ".tmp", marker)
    with open(marker) as fh:
        return fh.read().strip()


def attach(rid):
    """Point the gate driver's output at THIS directory's run dir (its RESULTS_ROOT is gate 2's)."""
    path = os.path.join(RESULTS, rid)
    os.makedirs(path, exist_ok=True)
    driver.STATE["runid"] = rid
    driver.STATE["results"] = path
    return path


def write(name, doc):
    analyze.write_summary(driver.STATE["results"], name, doc)
    return os.path.join(driver.STATE["results"], name)


def read(name):
    with open(os.path.join(driver.STATE["results"], name)) as fh:
        return json.load(fh)


# --------------------------------------------------------------------------------- probes

def completion(reg, model, content, max_tokens=64):
    """One real completion, in the shape serve_deck.sh's own probe produces (content + the 391 verdict)."""
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}],
                       "max_tokens": max_tokens, "temperature": 0.0, "stream": False}).encode()
    t0 = time.time()
    try:
        req = urllib.request.Request(reg["host"]["url"] + "/v1/chat/completions", body,
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as resp:
            payload = json.loads(resp.read().decode())
    except (urllib.error.HTTPError, Exception) as exc:       # noqa: BLE001 - a refusal is a result
        return {"ok": False, "content": None, "contains_391": False,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:200]),
                "seconds": round(time.time() - t0, 2)}
    content_out = ((payload.get("choices") or [{}])[0].get("message") or {}).get("content")
    return {"ok": True, "content": (content_out or "")[:200], "contains_391": "391" in (content_out or ""),
            "error": None, "seconds": round(time.time() - t0, 2),
            "usage": payload.get("usage") or {}}


def deck_fields(reg, path):
    """`draft_depth` / `prefix_cache_capacity` / `name` of a deck, read from the box (never from a record)."""
    cmd = ("python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));"
           "print(json.dumps({\"name\":d.get(\"name\"),\"draft_depth\":(d.get(\"definition\") or {}).get("
           "\"draft_depth\"),\"prefix_cache_capacity\":(d.get(\"definition\") or {}).get("
           "\"prefix_cache_capacity\")}))' %s 2>/dev/null" % path)
    rc, out, _ = driver.ssh(cmd, reg["serve_tool_timeouts"]["ssh_generic_s"], reg)
    try:
        return json.loads(out.strip()) if rc == 0 and out.strip() else None
    except ValueError:
        return None


def live_state(reg):
    """The live-state table, every cell read from the box through the registered probes."""
    st = driver.live_probe(reg)
    live = st.get("live_deck")
    deck_path = {"d0": reg["subject"]["d0_deck"], "d3": reg["subject"]["d3_deck"]}.get(live)
    deck_sha = {"d0": st.get("d0_deck_sha"), "d3": st.get("d3_deck_sha")}.get(live)
    served = (st.get("models") or [None])[0]
    doc = {
        "utc": utc(), "hostname": st.get("hostname"),
        "live_deck_arm": live, "deck_path": deck_path, "deck_sha256": deck_sha,
        "deck_fields": deck_fields(reg, deck_path) if deck_path else None,
        "deck_sha256_both": {"d0": st.get("d0_deck_sha"), "d3": st.get("d3_deck_sha")},
        "program_sha256": st.get("program_sha"),
        "program_sha_matches_registration": st.get("program_sha") == reg["subject"]["program_sha256"],
        "serve_exec_start": (st.get("serve_unit") or {}).get("exec_start")
                            or driver._exec_start(reg, "serve"),
        "guard_exec_start": (st.get("guard_unit") or {}).get("exec_start")
                            or driver._exec_start(reg, "guard"),
        "serve_unit": st.get("serve_unit"), "guard_unit": st.get("guard_unit"),
        "units": st.get("units"), "serve_processes": st.get("serve_processes"),
        "models_http": st.get("models_http"), "models": st.get("models"),
        "models_non_empty": bool(st.get("models")),
        "pool": st.get("pool"), "vram": {"used_gib": st.get("vram_used_gib"),
                                         "total_gib": st.get("vram_total_gib"),
                                         "raw": st.get("vram_raw")},
        "dmesg_gpu_events": st.get("dmesg_gpu_events"),
        "ss_established": st.get("ss_established"), "controller_peer": st.get("controller_peer"),
        "serve_tool_sha": st.get("serve_tool_sha"),
    }
    if served:
        doc["completion"] = completion(reg, served, NEEDLE)
    return doc


# ------------------------------------------------------------------------------ pre-flight

def cmd_preflight():
    reg, reg_sha = driver.load_reg()
    rid = runid()
    attach(rid)
    st = driver.live_probe(reg)
    decision, checks = analyze.build_gate(st, reg)
    doc = {"runid": rid, "utc": utc(), "preregistration": os.path.join(GATE_DIR, "PREREGISTRATION.md"),
           "prereg_sha256": reg_sha,
           "decision": decision, "checks": checks, "state": st,
           "serve_exec_start": driver._exec_start(reg, "serve"),
           "guard_exec_start": driver._exec_start(reg, "guard"),
           "deck_fields": {"d0": deck_fields(reg, reg["subject"]["d0_deck"]),
                           "d3": deck_fields(reg, reg["subject"]["d3_deck"])},
           "note": ("gate 2's registered pre-flight, re-run live immediately before the registered "
                    "soak_and_deploy action; the ADMIT attempt's own gate.json in the gate directory is "
                    "untouched")}
    path = write("preflight.json", doc)
    print("preflight %s (%d checks) -> %s" % (decision, len(checks), path))
    for row in checks:
        print("  %-4s %-20s %s" % (row["status"], row["id"], row["detail"]))
    for key in ("hostname", "live_deck", "d0_deck_sha", "d3_deck_sha", "serve_tool_sha", "program_sha",
                "dmesg_gpu_events", "vram_used_gib", "vram_total_gib", "models_http"):
        print("  %-18s %s" % (key, st.get(key)))
    print("  serve ExecStart  %s" % doc["serve_exec_start"])
    print("  guard ExecStart  %s" % doc["guard_exec_start"])
    print("  deck fields      %s" % json.dumps(doc["deck_fields"]))
    print("  serve_unit         %s" % json.dumps(st.get("serve_unit")))
    print("  pool               %s" % json.dumps(st.get("pool")))
    if decision != "PASS":
        raise SystemExit("preflight refused: refusing to deploy")
    return 0


# ---------------------------------------------------------------------------------- deploy

def cmd_deploy():
    reg, _ = driver.load_reg()
    rid = runid()
    attach(rid)
    if not os.path.isfile(os.path.join(driver.STATE["results"], "preflight.json")):
        raise SystemExit("deploy: run `preflight` first")
    doc = driver.serve_arm("d3", reg)                        # the registered d3 serve command + its log
    on_box = driver.sha_on_box(reg["subject"]["d3_deck"], reg)
    doc["deck_sha256_on_box"] = on_box
    doc["deck_sha256_matches_registration"] = on_box == reg["subject"]["d3_deck_sha256"]
    doc["deck_fields_on_box"] = deck_fields(reg, reg["subject"]["d3_deck"])
    log = os.path.join(driver.STATE["results"], "logs", "serve-d3.log")
    doc["backup_files"] = backup_paths(log)
    doc["verify_now"] = live_state(reg)
    doc["guard_restart_since_deploy"] = None
    path = write("deploy.json", doc)
    print("deploy rc=%s ok=%s reverted=%s ready_in_s=%s -> %s"
          % (doc["rc"], doc["ok"], doc["reverted"], doc.get("ready_in_s"), path))
    print(json.dumps({k: doc[k] for k in ("command", "deck", "deck_sha256", "deck_sha256_on_box",
                                          "draft_depth", "models", "registration", "compile_errors",
                                          "completion", "backup_files")}, indent=1, default=str))
    if doc["rc"] != 0 or not doc["ok"]:
        raise SystemExit("deploy failed (see %s)" % path)
    return 0


def backup_paths(log):
    """The tool's own `backups:` lines — the rollback files, named in the record, not re-derived."""
    out = []
    try:
        with open(log) as fh:
            lines = fh.read().splitlines()
    except OSError:
        return out
    for i, ln in enumerate(lines):
        if ln.startswith("backups:"):
            out.append(ln.split(":", 1)[1].strip())
            if i + 1 < len(lines) and lines[i + 1].strip():
                out.append(lines[i + 1].strip())
    return [p for p in out if p]


# ------------------------------------------------------------------------------------ soak

def cmd_soak(rounds=2, start=1):
    """Trap 23: N consecutive registered rounds, each followed by the registered verification battery.

    `start` numbers the executed rounds (default 1). The rounds written by this call are the record; any
    other `round-*.json` in the run dir is listed in `prior_round_records` rather than dropped, so the
    directory and the summary cannot disagree (the ancestor's `results/LATEST` defect class).
    """
    reg, reg_sha = driver.load_reg()
    rid = runid()
    attach(rid)
    dep = read("deploy.json")
    model = dep["models"][0] if dep.get("models") else reg["subject"]["d3_model_id"]
    pid_at_deploy = (dep.get("verify_now") or {}).get("serve_unit", {}).get("main_pid")
    mine = set(range(int(start), int(start) + int(rounds)))
    others = []
    for name in sorted(os.listdir(driver.STATE["results"])):
        if re.match(r"^round-\d+\.json$", name) and int(re.findall(r"\d+", name)[0]) not in mine:
            with open(os.path.join(driver.STATE["results"], name)) as fh:
                prior = json.load(fh)
            others.append({"file": name, "round": prior.get("round"), "salt": prior.get("salt"),
                           "started_utc": prior.get("started_utc"), "wall_s": prior.get("wall_s"),
                           "verify_passed": (prior.get("verify") or {}).get("passed"),
                           "note": (prior.get("verify") or {}).get("harness_note")})
    doc = {"runid": rid, "utc": utc(), "prereg_sha256": reg_sha,
           "registered_by": "gate 2 PREREGISTRATION.md soak_and_deploy.soak (trap 23)",
           "served_deck": dep["deck"], "served_model": model,
           "rounds_planned": int(rounds), "rounds": [], "prior_round_records": others}
    for rnd in range(int(start), int(start) + int(rounds)):
        rec = driver.run_round(rnd, reg, rid, model)         # the registered prompt rule + 4 sessions
        ver = after_round(reg, model, pid_at_deploy)
        rec["verify"] = ver
        write("round-%d.json" % rnd, rec)
        doc["rounds"].append(rec)
        print("round %d salt=%s prompt_bytes=%s wall_s=%s sessions=%d/%d ok  "
              "needle391=%s models_non_empty=%s registration=%s mainpid=%s(==deploy:%s) cached=%s "
              "committed=%s vram=%s dmesg=%s"
              % (rnd, rec["salt"], rec["prompt_bytes"], rec["wall_s"],
                 len([s for s in rec["sessions"] if s["ok"]]), len(rec["sessions"]),
                 ver["completion"]["contains_391"], ver["models_non_empty"], ver["registration"],
                 ver["serve_unit"]["main_pid"], ver["mainpid_unchanged"],
                 ver["pool"]["cached_gib"], ver["pool"]["committed_gib"],
                 "%s/%s" % (ver["vram"]["used_gib"], ver["vram"]["total_gib"]), ver["dmesg_gpu_events"]))
        if not ver["passed"]:
            doc["failed_round"] = rnd
            break
    doc["all_rounds_passed"] = (len(doc["rounds"]) == int(rounds)
                                and all(r["verify"]["passed"] for r in doc["rounds"]))
    doc["finished_utc"] = utc()
    path = write("soak.json", doc)
    print("soak all_rounds_passed=%s -> %s" % (doc["all_rounds_passed"], path))
    if not doc["all_rounds_passed"]:
        raise SystemExit("soak failed (see %s)" % path)
    return 0


def after_round(reg, model, pid_at_deploy):
    """The registered after-each-round battery: models, a real 391 completion, vram, dmesg, both units."""
    t = reg["serve_tool_timeouts"]
    code, mpayload = driver.http_get("/v1/models", t["http_request_s"], reg)
    models = [m.get("id") for m in (mpayload.get("data") or [])] if code == 200 else None
    code2, spayload = driver.http_get("/v1/status", t["http_request_s"], reg)
    pool = driver.pool_snapshot(spayload) if code2 == 200 else driver.pool_snapshot({})
    serve_unit, serve_raw = driver.unit_record(reg, "serve")
    guard_unit, _ = driver.unit_record(reg, "guard")
    rc, vram_raw, _ = driver.ssh(reg["host"]["vram_probe"], t["ssh_generic_s"], reg)
    used, total = driver.vram_from(vram_raw)
    rcd, dmesg_raw, errd = driver.ssh(reg["host"]["dmesg_probe"], t["ssh_generic_s"], reg)
    # `grep -c` exits 1 when the count is zero, so the count comes from stdout exactly as live_probe reads
    # it (AGENTS §4: a zero a probe prints is a measurement; treating a nonzero rc as "unreadable" is the
    # same defect class — the first version of this checker recorded null for a clean, 0-event dmesg).
    dmesg_val = driver.as_int((dmesg_raw or "").strip())
    rcu, units_raw, _ = driver.ssh("systemctl is-active %s 2>&1" % " ".join(reg["host"]["units"]),
                                   t["ssh_generic_s"], reg)
    states = units_raw.split()
    units = dict(zip(reg["host"]["units"], states)) if len(states) == len(reg["host"]["units"]) else states
    comp = completion(reg, model, NEEDLE)
    ver = {
        "utc": utc(),
        "models_http": code, "models": models,
        "models_non_empty": bool(models),
        "models_contain_served": model in (models or []),
        "completion": comp,
        "registration": pool.get("registration"), "compile_errors": pool.get("compile_errors"),
        "error_code": pool.get("error_code"),
        "pool": pool,
        "vram": {"used_gib": used, "total_gib": total, "raw": (vram_raw or "").strip() or None,
                 "probe_rc": rc},
        "dmesg_gpu_events": dmesg_val if isinstance(dmesg_val, int) else None,
        "dmesg_probe_rc": rcd, "dmesg_probe_stderr": (errd or "").strip()[:120] or None,
        "units": units, "units_active": all(v == "active" for v in (units or {}).values()),
        "serve_unit": serve_unit or {}, "serve_unit_raw": (serve_raw or "")[:400],
        "mainpid_unchanged": bool(pid_at_deploy) and (serve_unit or {}).get("main_pid") == pid_at_deploy,
        "guard_unit": guard_unit or {},
    }
    ver["passed"] = bool(ver["models_non_empty"] and ver["models_contain_served"]
                         and comp["ok"] and comp["contains_391"]
                         and ver["registration"] == "ready" and ver["compile_errors"] == 0
                         and ver["units_active"] and ver["mainpid_unchanged"]
                         and ver["dmesg_gpu_events"] is not None)
    return ver


# ----------------------------------------------------------------------------------- state

def cmd_state():
    reg, _ = driver.load_reg()
    doc = live_state(reg)
    print(json.dumps(doc, indent=1, default=str))
    return 0


COMMANDS = {"preflight": cmd_preflight, "deploy": cmd_deploy, "soak": cmd_soak, "state": cmd_state}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in COMMANDS:
        print(__doc__)
        print("commands: %s" % ", ".join(sorted(COMMANDS)))
        return 2
    if argv[0] == "soak":
        return cmd_soak(int(argv[1]) if len(argv) > 1 else 2,
                        int(argv[2]) if len(argv) > 2 else 1)
    return COMMANDS[argv[0]]()


if __name__ == "__main__":
    sys.exit(main())
