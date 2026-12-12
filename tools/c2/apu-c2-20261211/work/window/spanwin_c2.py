#!/usr/bin/env python3
"""spanwin_c2.py — the driver for the apu-c2-20261211 measurement window on strix-play.

Window: `tools/c2/apu-c2-20261211/work/window/`, copied to the box as
$HOME/apu-c2-20261211. Protocol: plan.json, materialised at dispatch from
`tools/c2/c2-register-20261211/APU-WINDOW-PREREG.md` (the APU re-registration of the C2
merged-route window; section 4 names this file set: "spanwin / handoff / gate, the c1
pattern ... materialize at dispatch"). Arm A = the deployed production program
(c8ab834b, d3-rebased deck, 64 GiB pool); arm B = the C2 merged-route program (b3690433,
107,461 lines: the 96 live route-pair sites merged into g_moe_route_bucket_split128i and
the 14 census dead defs removed), served from a scratch package whose only difference is
program/llm.loom. This file only EXECUTES that plan; it decides nothing. The C1 driver
(tools/c2/c1-relbias-20261210/work/window/spanwin_c1.py) is the pattern; the C2
differences are the plan/gate names, the record tag, the pool field C2's G3 needs, and the
two phases C2's wording requires that C1 did not have (`content`, `g4-audit`).

  preflight          refuse to run unless the box is exactly in the expected state
  snapshot           copy the production unit files + deck to data/restore/ (the trap's
                     hard-fallback source)
  serve --what A|B|restore
                     stop the guard, run serve_deck.sh with the arm's deck, record the
                     swap. A failure to come up ready is a deployment failure, not an
                     exception: for B it records rec=deploy_failed plus B01..B16
                     refusals and exits 1 (the window script's trap restores production).
  probe --what A|B
                     the LOAD REHEARSAL (L4 contract, docs/50 row 116): serve the arm's
                     deck once through serve_deck.sh --probe-only (serve, poll
                     registration fail-fast on failed/refused, one real completion,
                     restore production), record rec=probe, and stop. No measured round
                     is spent. Exit 0 = the arm loads; 1 = it does not (the error block
                     is in the record's tail).
  fit-warm --arm A|B
                     fit the four 192K prompts once per arm through POST /tokenize
                     (burstn.py's Measurer, the pool64 prompt set, seeds 11..14), write
                     data/prompts-<arm>.json, then run ONE 4-row round (max_tokens 256)
                     that prefills the four prefixes. Arm B's fitted shas must equal
                     arm A's (same tokenizer; the only delta is program/llm.loom).
  round --arm --index
                     the four byte-identical prompts re-sent concurrently, max_tokens 256;
                     record wall, per-row TTFT / cached_tokens / completion / gen_s /
                     decode ms-per-token, the round median, the read-back program + deck
                     sha256 of what the live unit serves, the pool state (G3), and the
                     validity flag per plan.json. Exit 0 valid, 4 ran-but-invalid,
                     3 prompt-identity failure (fatal for the window).
  block --arm A|B    the 16-round loop (subprocess per round, 315 s timeout, rejection cap
                     2/arm, one re-warm per arm, the 10 s gap, the 240 min budget); every
                     index ends with exactly one terminal record.
  bar-decision       after arm A's block: arm A's own variance, for information only (the
                     C2 gate reads plan.json, never this file).
  content --arm B    the G1 content pair: N consecutive production-shape rounds whose
                     SERVED TEXT is recorded (burstn.chat keeps only counters, so this
                     phase fires non-streaming completions and hashes the answers), plus
                     the 17x23 -> 391 probe. Two rounds at the pre-registered temperature
                     1.0 plus a supplementary greedy pair are what the pre-registered race
                     falsifier (the dead g_moe_route's cross-WG readback that "varied
                     prefill outputs run to run") is judged on.
  g4-audit --arm B   while arm B is served: hash the live program and re-run the arm-B
                     structural census on it (the 14 dead defs gone, the merged kernel
                     def present once with 96 launches, the replaced pair's sites no
                     longer launching, cnt256 converted) - the numbers the gate's G4
                     refuses to take on trust from the build script.
  restore-check      the restore evidence: /readyz, registration ready, model listed, program
                     sha256 c8ab834b..., one real 391 completion, both units active, and the
                     device held only by the unit's own process.
  gate               run gate_c2.py on the local data dir and write data/GATE.txt.

All paths are relative to this file's directory (on the box: $HOME/apu-c2-20261211).
All data goes to data/ under $HOME. Nothing here re-measures or queries the service except
the phases that exist to do exactly that; the gate itself reads jsonl only.

LOAD REHEARSAL CONTRACT (L4, docs/50 row 116 — read this before dispatching a window):
  1. The treatment arm's first-ever load must never happen inside the measured window.
     run_window_c2.sh runs `--phase probe --what B` right after snapshot and before
     serve A; a probe failure stops the window before any card time is spent on rounds.
     The probe is serve_deck.sh --probe-only: serve the arm's deck, poll /v1/status
     through the SHARED fail-fast poller (tools/c2/windowlib/registration_poll.py —
     registration == failed/refused stops the poll immediately with the error block
     pasted, it never waits out the 900 s timeout), run one real completion, restore
     production, and record rec=probe in data/rounds.jsonl.
  2. Every readiness poll in this driver's serve path goes through that same poller
     (inside serve_deck.sh). A poll that ignores `registration == failed` is the defect
     that cost the C2 window 921.7 s for a rejection visible in ~4.6 s.
  3. Staging: stage_c2.sh copies tools/serve_deck.sh + tools/c2/windowlib/
     registration_poll.py (into windowlib/ next to serve_deck.sh) to the box. A window
     whose serve_deck.sh has no windowlib/ next to it aborts by design (fail closed).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import time
import concurrent.futures as cf
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
ROUNDS_DIR = os.path.join(DATA, "rounds")
PROMPTS = {arm: os.path.join(DATA, "prompts-%s.json" % arm) for arm in "AB"}
STATE_PATH = os.path.join(DATA, "state.json")
ROUNDS_JSONL = os.path.join(DATA, "rounds.jsonl")
DRIVER_DEFAULT = "/home/austinsr/apuprof/driver.py"
URL = "http://127.0.0.1:8402"
SERVE_UNIT = "/etc/systemd/system/loom-serve-apu.service"
GUARD_UNIT = "/etc/systemd/system/loom-pool-guard-apu.service"
SERVE_DECK_SH = os.path.join(HERE, "serve_deck.sh")
SELF = os.path.abspath(__file__)

PLAN = None  # loaded in main()


def now_utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def log(msg):
    print("[%s] %s" % (now_utc(), msg), flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def record(rec):
    os.makedirs(DATA, exist_ok=True)
    with open(ROUNDS_JSONL, "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


def load_records():
    if not os.path.exists(ROUNDS_JSONL):
        return []
    with open(ROUNDS_JSONL) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def median(vals):
    vals = sorted(vals)
    n = len(vals)
    if n == 0:
        return None
    mid = n // 2
    return vals[mid] if n % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def http_json(path, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def unit_execstart(unit_path=SERVE_UNIT):
    with open(unit_path) as fh:
        for line in fh:
            if line.startswith("ExecStart="):
                return line.rstrip("\n")
    raise SystemExit("no ExecStart in %s" % unit_path)


def readback_from_deck(deck_path):
    """deck -> model.json -> package -> program/llm.loom, with shas. Pure file reads: no
    unit, no service. This is the path the g4 audit takes on the serve-FAILURE, where
    serve_deck.sh has already reverted the units to production and the live unit would
    be read back as the wrong arm."""
    deck = json.load(open(deck_path))
    model_path = deck["model"]["path"].replace("$HOME", os.path.expanduser("~"))
    pkg = os.path.dirname(model_path)
    prog = os.path.join(pkg, "program", "llm.loom")
    return {"deck_path": deck_path, "deck_sha256": sha256_file(deck_path),
            "model": deck.get("name"), "model_json": model_path, "package": pkg,
            "program_path": prog, "program_sha256": sha256_file(prog)}


def readback():
    """What the live unit actually serves: deck path + sha, the model.json the deck points at,
    and the sha256 of the program/llm.loom that file compiles. Read from the box, not asserted."""
    ex = unit_execstart()
    m = re.search(r"--model=(\S+)", ex)
    mem = re.search(r"--memory_bytes=(\S+)", ex)
    if not m:
        raise SystemExit("no --model in the serve unit ExecStart: %s" % ex)
    rb = readback_from_deck(m.group(1))
    rb["memory_bytes"] = mem.group(1) if mem else None
    rb["execstart_has_device_profiling"] = "--device_profiling" in ex
    return rb


def device_holders():
    """Who holds /dev/kfd, and whether that process is the serve unit's MainPID.

    fuser (PSmisc 23.7) writes the bare holder PIDs on stdout; its -v table on
    stderr omits the PID column for a single file, so the command/uid are resolved
    from /proc/<pid>."""
    out = subprocess.run(["fuser", "-v", "/dev/kfd"], capture_output=True, text=True)
    pids, seen = [], set()
    for tok in (out.stdout or "").split():
        if tok.strip().isdigit() and int(tok) not in seen:
            seen.add(int(tok))
            pids.append(int(tok))
    holders = []
    for pid in pids:
        cmd = uid = None
        try:
            with open("/proc/%d/comm" % pid) as fh:
                cmd = fh.read().strip()
            uid = os.stat("/proc/%d" % pid).st_uid
        except OSError:
            pass
        holders.append({"pid": pid, "cmd": cmd, "uid": uid})
    main_pid = subprocess.run(
        ["systemctl", "show", "-p", "MainPID", "--value", "loom-serve-apu"],
        capture_output=True, text=True).stdout.strip()
    return holders, main_pid


def units_active():
    out = subprocess.run(["systemctl", "is-active", "loom-serve-apu", "loom-pool-guard-apu"],
                         capture_output=True, text=True).stdout.split()
    return out


def stop_guard():
    r = subprocess.run(["sudo", "-n", "systemctl", "stop", "loom-pool-guard-apu"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("cannot stop the guard: %s" % r.stderr.strip())
    log("guard stopped")


# ---------------------------------------------------------------- prompt building
def load_burstn():
    spec = importlib.util.spec_from_file_location("burstn", os.path.join(HERE, "burstn.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_prompt_for(path):
    spec = importlib.util.spec_from_file_location("harness_driver", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prompt_for


def fit_prompts(arm):
    """Fit the four 192K prompts through the arm's own /tokenize (once per arm, ever)."""
    meas = PLAN["measurement"]
    rows, target, max_tok, ctx = (int(meas["rows"]), int(meas["prompt_target_tokens"]),
                                  int(meas["max_tokens"]), int(meas["context_capacity"]))
    burstn = load_burstn()
    prompt_for = load_prompt_for(DRIVER_DEFAULT)
    m = burstn.Measurer(URL, PLAN["arms"][arm]["model"])
    sessions = []
    for i in range(rows):
        plain = lambda chars, seed=11 + i: prompt_for(chars, seed)
        rec = m.fit(plain, "s%d" % (i + 1), target, max_tok, ctx)
        sessions.append({"key": rec["key"], "seed": 11 + i, "chars": rec["chars"],
                         "tokens": rec["tokens"], "sha256": rec["sha256"],
                         "target_tokens": rec["target_tokens"], "probes": rec["probes"],
                         "text": m.text(rec["key"])})
    band = meas["token_band"]
    for s in sessions:
        if not (band[0] <= s["tokens"] <= band[1]):
            raise SystemExit("arm %s prompt %s measured %d tokens, outside band %s"
                             % (arm, s["key"], s["tokens"], band))
    doc = {"arm": arm, "model": PLAN["arms"][arm]["model"], "fitted_utc": now_utc(),
           "target_tokens": target, "max_tokens": max_tok, "context_capacity": ctx,
           "band": band, "driver": DRIVER_DEFAULT, "sessions": sessions,
           "all_measurements": m.records}
    os.makedirs(DATA, exist_ok=True)
    with open(PROMPTS[arm], "w") as fh:
        json.dump(doc, fh)
    log("arm %s: fitted %d prompts, tokens %s, shas %s"
        % (arm, len(sessions), [s["tokens"] for s in sessions],
           [s["sha256"][:10] for s in sessions]))
    return doc


def load_prompts(arm):
    if not os.path.exists(PROMPTS[arm]):
        raise SystemExit("no prompts file for arm %s (run fit-warm first)" % arm)
    with open(PROMPTS[arm]) as fh:
        doc = json.load(fh)
    for s in doc["sessions"]:
        if sha256_text(s["text"]) != s["sha256"]:
            raise SystemExit("prompt file for arm %s is corrupt (sha mismatch on %s)"
                             % (arm, s["key"]))
    return doc


# ---------------------------------------------------------------- round execution
def run_round_phase(arm, index):
    name = "%s%02d" % (arm, index)
    tag = "%s%s%02d" % (PLAN.get("tag", "c1"), arm, index)
    meas = PLAN["measurement"]
    max_tok = int(meas["max_tokens"])
    ctx = int(meas["context_capacity"])
    temp = float(PLAN["measurement"]["sampling"]["temperature"])
    doc = load_prompts(arm)
    prompts = []
    for i, s in enumerate(doc["sessions"]):
        if sha256_text(s["text"]) != s["sha256"]:
            log("FATAL: prompt identity failure for %s (row %d)" % (name, i + 1))
            record({"rec": "refusal", "round": name, "arm": arm, "pair_index": index,
                    "utc": now_utc(), "attempt": 1, "reason": "prompt identity failure",
                    "valid": False, "reject_reasons": ["prompt identity failure"]})
            return 3
        prompts.append(("%s-s%d" % (tag, i + 1), s["key"], s["text"], s["tokens"]))
    outdir = os.path.join(ROUNDS_DIR, name)
    os.makedirs(outdir, exist_ok=True)
    burstn = load_burstn()
    log("%s: firing %d rows, %d prompt tokens each, max_tokens %d"
        % (name, len(prompts), doc["sessions"][0]["tokens"], max_tok))
    sm = burstn.run_round(URL, PLAN["arms"][arm]["model"], prompts, max_tok, "r1", 5.0,
                          outdir, tag, ctx, temp)
    rows = []
    for r in sm["requests"]:
        usage = r.get("usage") or {}
        comp = usage.get("completion")
        gen = r.get("gen_s")
        rows.append({"session": r.get("session"), "ok": r.get("ok"), "finish": r.get("finish"),
                     "ttft_s": r.get("ttft"), "gen_s": gen, "chunks": r.get("chunks"),
                     "prompt": usage.get("prompt"), "completion": comp,
                     "cached": usage.get("cached"),
                     "decode_ms_tok": round(1000.0 * gen / comp, 3)
                     if (r.get("ok") and comp and gen) else None,
                     "error": (r.get("error") or "")[:400] or None})
    vals = [r["decode_ms_tok"] for r in rows if r["decode_ms_tok"] is not None]
    round_val = median(vals)
    rb = readback()
    regs = sm.get("pool_after", {}).get("registrations") or []
    rec = {"rec": "round", "round": name, "arm": arm, "pair_index": index,
           "utc": now_utc(), "tag": tag, "model": PLAN["arms"][arm]["model"],
           "program_sha256": rb["program_sha256"], "deck_sha256": rb["deck_sha256"],
           "memory_bytes": rb["memory_bytes"], "rows": rows,
           "decode_ms_tok": round(round_val, 3) if round_val is not None else None,
           "wall_s": sm.get("wall_s"), "registration": "|".join(regs),
           "pool_before": sm.get("pool_before"), "pool_after": sm.get("pool_after"),
           "pool_max_committed_during_run": sm.get("pool_max_committed_during_run"),
           "meminfo_min_kb_during_run": sm.get("meminfo_min_kb_during_run"),
           "summary_file": os.path.join("data", "rounds", name, "summary-%s-r1.json" % tag)}
    valid, reasons = validity(rec)
    rec["valid"] = valid
    rec["reject_reasons"] = reasons
    record(rec)
    log("%s: %s wall=%.1fs decode=%s ms/tok ttft=%s cached=%s"
        % (name, "VALID" if valid else "INVALID (%s)" % "; ".join(reasons[:3]),
           sm.get("wall_s") or -1,
           ("%.1f" % round_val) if round_val is not None else "n/a",
           [r["ttft_s"] for r in rows], [r["cached"] for r in rows]))
    return 0 if valid else 4


def validity(rec):
    """plan.json protocol.validity_fixed, applied to one round record."""
    vr = PLAN["protocol"]["validity_fixed"]
    cached_min = int(vr["per_row"]["cached_min"])
    ttft_max = float(vr["per_row"]["ttft_max_s"])
    wall_max = float(vr["per_round"]["wall_max_s"])
    finishes = tuple(vr["per_row"]["finish"])
    reasons = []
    for r in rec.get("rows") or []:
        sess = r.get("session", "?")
        if r.get("ok") is not True:
            reasons.append("%s: not ok (%s)" % (sess, (r.get("error") or "")[:120]))
            continue
        if r.get("finish") not in finishes:
            reasons.append("%s: finish=%r" % (sess, r.get("finish")))
        cached = r.get("cached")
        if cached is None or cached < cached_min:
            reasons.append("%s: cached=%s < %d" % (sess, cached, cached_min))
        ttft = r.get("ttft_s")
        if ttft is None or ttft > ttft_max:
            reasons.append("%s: ttft=%s > %s s" % (sess, ttft, ttft_max))
        if not r.get("completion") or r.get("gen_s") is None:
            reasons.append("%s: no completion/gen_s" % sess)
    wall = rec.get("wall_s")
    if wall is None or wall > wall_max:
        reasons.append("wall=%s > %s s" % (wall, wall_max))
    return (not reasons), reasons


# ---------------------------------------------------------------- phases
def phase_preflight(args):
    checks = {}
    checks["hostname"] = subprocess.run(["hostname"], capture_output=True,
                                        text=True).stdout.strip()
    checks["units_active"] = units_active()
    ex = unit_execstart()
    checks["serve_execstart"] = ex
    checks["serve_has_device_profiling"] = "--device_profiling" in ex
    checks["guard_execstart"] = unit_execstart(GUARD_UNIT)
    rb = readback()
    checks["readback"] = rb
    holders, main_pid = device_holders()
    checks["device_holders"] = holders
    checks["serve_main_pid"] = main_pid
    try:
        checks["readyz"] = urllib.request.urlopen(URL + "/readyz", timeout=10).status
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = repr(exc)[:120]
    try:
        st = http_json("/v1/status", timeout=20)
        models = st.get("data", [])
        mm = next((m for m in models if m.get("id") == PLAN["arms"]["A"]["model"]), None)
        checks["registration"] = (mm or {}).get("loom", {}).get("registration")
        checks["compilation_errors"] = (mm or {}).get("loom", {}).get("compilation", {}).get("errors")
    except Exception as exc:  # noqa: BLE001
        checks["status"] = repr(exc)[:120]
    # both arms must be fully assembled on the box BEFORE anything is served: the first
    # attempt of this window lost arm A's block to a swap that crashed on a missing
    # arm-B deck (recorded in the REPORT as deployment failure #1).
    for arm in "AB":
        spec = PLAN["arms"][arm]
        deck = spec["deck"].replace("$HOME", os.path.expanduser("~"))
        prog = spec["program"].replace("$HOME", os.path.expanduser("~"))
        entry = {
            "deck_path": deck,
            "deck_exists": os.path.exists(deck),
            "deck_sha256": sha256_file(deck) if os.path.exists(deck) else None,
            "program_path": prog,
            "program_exists": os.path.exists(prog),
            "program_sha256": sha256_file(prog) if os.path.exists(prog) else None,
            "program_sha_expected": spec["program_sha256"],
        }
        try:
            mpath = json.load(open(deck))["model"]["path"]
            entry["deck_model_path"] = mpath
            # the server does NOT expand $HOME in a deck model.path (it resolves it
            # relative to the deck's directory) - an arm-B deployment failed
            # registration on exactly this, so require an absolute existing path
            entry["deck_model_path_ok"] = (
                mpath.startswith("/") and "$" not in mpath and os.path.exists(mpath))
        except Exception as exc:  # noqa: BLE001
            entry["deck_model_path_ok"] = False
            entry["deck_model_path_error"] = repr(exc)[:120]
        checks["arm_%s" % arm] = entry
    mi = {}
    with open("/proc/meminfo") as fh:
        for line in fh:
            k, v = line.split(":", 1)
            if k in ("MemTotal", "MemAvailable"):
                mi[k] = int(v.strip().split()[0])
    checks["meminfo_kb"] = mi
    ok = (checks["hostname"] == "strix-play"
          and checks["units_active"] == ["active", "active"]
          and not checks["serve_has_device_profiling"]
          and rb["program_sha256"] == PLAN["arms"]["A"]["program_sha256"]
          and rb["memory_bytes"] == PLAN["service"]["memory_bytes"]
          and checks.get("registration") == "ready"
          and checks.get("compilation_errors") == 0
          and checks.get("readyz") == 200
          and len(holders) == 1 and holders[0]["cmd"] == "loom-serve"
          and str(holders[0]["pid"]) == str(main_pid)
          and mi.get("MemAvailable", 0) > 40 * 1024 ** 2
          and all(checks["arm_%s" % a]["deck_exists"] for a in "AB")
          and all(checks["arm_%s" % a]["program_exists"] for a in "AB")
          and all(checks["arm_%s" % a]["program_sha256"] == checks["arm_%s" % a]["program_sha_expected"]
                  for a in "AB")
          and all(checks["arm_%s" % a].get("deck_model_path_ok") is True for a in "AB"))
    checks["pass"] = ok
    record({"rec": "preflight", "utc": now_utc(), "checks": checks})
    log("preflight: %s" % ("PASS" if ok else "FAIL %s"
                           % {k: v for k, v in checks.items()
                              if k in ("units_active", "registration", "readyz", "device_holders",
                                       "serve_main_pid", "pass")}))
    return 0 if ok else 1


def phase_snapshot(args):
    rd = os.path.join(DATA, "restore")
    os.makedirs(rd, exist_ok=True)
    for src, dst in ((SERVE_UNIT, "loom-serve-apu.service"),
                     (GUARD_UNIT, "loom-pool-guard-apu.service"),
                     (PLAN["service"]["production_deck"].replace("$HOME", os.path.expanduser("~")),
                      "production-deck.json")):
        subprocess.run(["cp", src, os.path.join(rd, dst)], check=True)
    subs = subprocess.run(["sha256sum",
                           "loom-serve-apu.service", "loom-pool-guard-apu.service",
                           "production-deck.json"], cwd=rd, capture_output=True, text=True)
    open(os.path.join(rd, "shas.txt"), "w").write(subs.stdout)
    log("snapshot: %s (sha sidecar written)" % rd)
    return 0


def phase_serve(args):
    what = args.what
    if what == "restore":
        deck = PLAN["service"]["production_deck"].replace("$HOME", os.path.expanduser("~"))
        model = PLAN["service"]["production_model"]
        label = "%s-restore" % PLAN.get("tag", "c1")
    else:
        arm = PLAN["arms"][what]
        deck = arm["deck"].replace("$HOME", os.path.expanduser("~"))
        model = arm["model"]
        label = "%s-%s" % (PLAN.get("tag", "c1"), what)
    mem = PLAN["service"]["memory_bytes"]
    if not os.path.exists(SERVE_DECK_SH):
        raise SystemExit("serve_deck.sh missing at %s" % SERVE_DECK_SH)
    stop_guard()
    log("serve %s: serve_deck.sh %s %s %s %s" % (what, deck, model, mem, label))
    t0 = time.time()
    r = subprocess.run(["bash", SERVE_DECK_SH, deck, model, mem, label],
                       capture_output=True, text=True, timeout=2400)
    out = (r.stdout + r.stderr).strip()
    tail = out[-2000:]
    rec = {"rec": "swap", "what": what, "utc": now_utc(), "deck": deck,
           "deck_sha256": sha256_file(deck), "model": model, "label": label,
           "rc": r.returncode, "duration_s": round(time.time() - t0, 1), "tail": tail}
    ok = r.returncode == 0 and "OK:" in out
    rec["ok"] = ok
    record(rec)
    log("serve %s: rc=%d ok=%r (%.0fs)\n%s" % (what, r.returncode, ok, time.time() - t0, tail))
    if ok:
        return 0
    if what == "B":
        record({"rec": "deploy_failed", "utc": now_utc(), "detail": tail[-1500:]})
        # G4 evidence for the failure itself: serve_deck.sh has already reverted the
        # units to production, so the audit reads the arm-B program file from the plan
        # deck (what the failed serve installed), not the live unit. A window that dies
        # on serve B must still leave a g4_audit record, or the gate reports G4 as
        # 'never audited' — unverifiable in the one shape the audit exists to answer
        # (observed 2026-12-12: serve B rc=4 after 921.7 s, G4_PROGRAM closed FAIL
        # with zero G4 failure lines beyond 'no g4_audit record').
        try:
            take_g4_audit("B", "plan-deck")
        except Exception as exc:  # noqa: BLE001 — the audit never masks the deploy failure
            record({"rec": "g4_audit", "arm": "B", "source": "plan-deck", "utc": now_utc(),
                    "error": repr(exc)[:300], "pass": False})
        # Gate G1 requires a record (round or refusal) for every announced index.
        # A serve-B failure means block B will never run, so backfill refusals for
        # B01..B16 now, mirroring phase_block's not-run backfill. Without this the
        # gate sees 16 absent B indices, reports FAIL, and the plan's DEPLOY-FAILED
        # verdict is unreachable in exactly the case it exists to describe
        # (observed in the apu-c1-20261211 window).
        for i in range(1, 17):
            name = "B%02d" % i
            if [r for r in load_records()
                if r.get("rec") in ("round", "refusal") and r.get("round") == name
                and r.get("pair_index") >= 1]:
                continue
            record({"rec": "refusal", "round": name, "arm": "B", "pair_index": i,
                    "utc": now_utc(),
                    "reason": "not run: arm B serve/deploy failed before block B",
                    "valid": False, "reject_reasons": ["not run"]})
    return 1


def phase_probe(args):
    """The load rehearsal (L4 contract, docs/50 row 116): serve the arm's deck ONCE
    through serve_deck.sh --probe-only — serve, poll registration fail-fast, one real
    completion, restore production — record the outcome as rec=probe, and stop. No
    measured round is spent. The gate ignores rec=probe (it filters by rec type); the
    record exists so the window log and any post-mortem can see the rehearsal happened
    and what the arm's first load said."""
    what = args.what
    arm = PLAN["arms"][what]
    deck = arm["deck"].replace("$HOME", os.path.expanduser("~"))
    model = arm["model"]
    mem = PLAN["service"]["memory_bytes"]
    label = "%s-probe-%s" % (PLAN.get("tag", "c2"), what)
    if not os.path.exists(SERVE_DECK_SH):
        raise SystemExit("serve_deck.sh missing at %s" % SERVE_DECK_SH)
    stop_guard()
    log("probe %s: serve_deck.sh --probe-only %s %s %s %s" % (what, deck, model, mem, label))
    t0 = time.time()
    r = subprocess.run(["bash", SERVE_DECK_SH, deck, model, mem, label, "--probe-only"],
                       capture_output=True, text=True, timeout=2400)
    out = (r.stdout + r.stderr).strip()
    rec = {"rec": "probe", "what": what, "utc": now_utc(), "deck": deck,
           "deck_sha256": sha256_file(deck), "model": model, "label": label,
           "rc": r.returncode, "duration_s": round(time.time() - t0, 1),
           "ok": r.returncode == 0 and "OK-PROBE:" in out, "tail": out[-2000:]}
    record(rec)
    log("probe %s: rc=%d ok=%r (%.0fs)\n%s"
        % (what, r.returncode, rec["ok"], time.time() - t0, rec["tail"]))
    return 0 if rec["ok"] else 1


def phase_fit_warm(args):
    arm = args.arm
    if not os.path.exists(PROMPTS[arm]):
        fit_prompts(arm)
    else:
        log("arm %s: reusing fitted prompts from %s (sha-verified)" % (arm, PROMPTS[arm]))
    if arm == "B" and os.path.exists(PROMPTS["A"]):
        pa, pb = load_prompts("A"), load_prompts("B")
        same = [a["sha256"] == b["sha256"]
                for a, b in zip(pa["sessions"], pb["sessions"])]
        log("arm B prompt identity vs arm A: %s" % ("MATCH" if all(same) else "MISMATCH %s" % same))
        if not all(same):
            record({"rec": "refusal", "round": "B00", "arm": "B", "pair_index": 0,
                    "utc": now_utc(), "reason": "prompt identity mismatch between arms",
                    "valid": False, "reject_reasons": ["prompt identity mismatch"]})
            return 3
    if not os.path.exists(STATE_PATH):
        with open(STATE_PATH, "w") as fh:
            json.dump({"window_start_utc": now_utc(), "window_start_epoch": time.time(),
                       "budget_s": int(PLAN["protocol"]["budget"].split(" min")[0]) * 60
                       if " min" in PLAN["protocol"]["budget"] else 14400,
                       "rewarms": {"A": 0, "B": 0}}, fh)
        log("budget epoch stamped: %s" % now_utc())
    # the warm round: one 4-row fire that prefills the four prefixes into the cache
    doc = load_prompts(arm)
    tag = "%s%s-warm" % (PLAN.get("tag", "c1"), arm)
    prompts = [("%s-s%d" % (tag, i + 1), s["key"], s["text"], s["tokens"])
               for i, s in enumerate(doc["sessions"])]
    outdir = os.path.join(ROUNDS_DIR, "%s-warm" % arm)
    os.makedirs(outdir, exist_ok=True)
    burstn = load_burstn()
    log("arm %s: warm round (tag %s) — this is the prefill; not counted" % (arm, tag))
    t0 = time.time()
    sm = burstn.run_round(URL, PLAN["arms"][arm]["model"], prompts,
                          int(PLAN["measurement"]["max_tokens"]), "r1", 5.0, outdir, tag,
                          int(PLAN["measurement"]["context_capacity"]),
                          float(PLAN["measurement"]["sampling"]["temperature"]))
    rb = readback()
    rows = []
    for r in sm["requests"]:
        usage = r.get("usage") or {}
        rows.append({"session": r.get("session"), "ok": r.get("ok"),
                     "ttft_s": r.get("ttft"), "gen_s": r.get("gen_s"),
                     "completion": usage.get("completion"), "cached": usage.get("cached"),
                     "prompt": usage.get("prompt")})
    record({"rec": "warmup", "arm": arm, "tag": tag, "utc": now_utc(),
            "program_sha256": rb["program_sha256"], "deck_sha256": rb["deck_sha256"],
            "wall_s": sm.get("wall_s"), "duration_s": round(time.time() - t0, 1),
            "rows": rows,
            "pool_after": sm.get("pool_after"),
            "meminfo_min_kb_during_run": sm.get("meminfo_min_kb_during_run")})
    log("arm %s: warm done wall=%.1fs ttft=%s cached=%s"
        % (arm, sm.get("wall_s") or -1, [r["ttft_s"] for r in rows],
           [r["cached"] for r in rows]))
    return 0


def budget_left():
    if not os.path.exists(STATE_PATH):
        return None
    st = json.load(open(STATE_PATH))
    return st["budget_s"] - (time.time() - st["window_start_epoch"])


def phase_block(args):
    arm = args.arm
    n = 16
    max_rejects = 2
    gap = float(PLAN["measurement"]["round_gap_s"])
    state = json.load(open(STATE_PATH))
    rejects = len([r for r in load_records()
                   if r.get("arm") == arm and r.get("rec") in ("refusal",) and r.get("pair_index") >= 1])
    # count invalid rounds too (they are recorded rec=round with valid=false)
    rejects += len([r for r in load_records()
                    if r.get("arm") == arm and r.get("rec") == "round" and r.get("valid") is False])
    for i in range(1, n + 1):
        name = "%s%02d" % (arm, i)
        done = [r for r in load_records()
                if r.get("rec") == "round" and r.get("round") == name and r.get("valid")]
        if done:
            log("%s already valid; skipping" % name)
            continue
        left = budget_left()
        if left is not None and left < 0:
            log("budget exhausted before %s" % name)
            break
        attempt = 1
        while True:
            left = budget_left()
            if left is not None and left < 0:
                break
            log("%s: attempt %d (%s left in budget)" % (name, attempt,
                                                        "n/a" if left is None
                                                        else "%.0f min" % (left / 60.0)))
            timed_out = False
            try:
                r = subprocess.run([sys.executable, SELF,
                                    "--phase", "round", "--arm", arm, "--index", str(i)],
                                   capture_output=True, text=True, timeout=315)
                rc = r.returncode
            except subprocess.TimeoutExpired:
                rc, timed_out = 124, True
            if rc == 0:
                break
            if rc == 3:
                log("FATAL: prompt identity failure on %s" % name)
                return 3
            detail = ""
            if timed_out or rc in (124, 137):
                # no round record exists for a killed process: the refusal IS the record
                record({"rec": "refusal", "round": name, "arm": arm, "pair_index": i,
                        "utc": now_utc(), "attempt": attempt,
                        "reason": "timeout: round process killed at 300 s",
                        "valid": False, "reject_reasons": ["timeout"]})
                detail = "timeout"
            else:
                # rc 4: the round record already exists with its reject_reasons
                last = [x for x in load_records()
                        if x.get("round") == name and x.get("rec") == "round"]
                if last:
                    detail = "; ".join(last[-1].get("reject_reasons", [])[:3])
            rejects += 1
            reason = "timeout" if detail == "timeout" else "ran but invalid (rc=%d)" % rc
            log("%s: attempt %d rejected (%s: %s); rejects=%d/%d"
                % (name, attempt, reason, detail, rejects, max_rejects))
            if rejects >= max_rejects:
                break
            # one re-warm per arm, only for a cache-eviction-shaped failure
            low_cached = any("cached" in d for d in (detail.split(";") if detail else []))
            if low_cached and state["rewarms"][arm] < 1:
                state["rewarms"][arm] += 1
                json.dump(state, open(STATE_PATH, "w"))
                log("%s: cache-eviction-shaped failure; re-warming arm %s (1 of 1)" % (name, arm))
                rr = subprocess.run([sys.executable, SELF,
                                     "--phase", "fit-warm", "--arm", arm],
                                    capture_output=True, text=True, timeout=1800)
                if rr.returncode != 0:
                    log("re-warm failed (rc=%d); continuing without it" % rr.returncode)
            attempt += 1
            time.sleep(gap)
        if rejects >= max_rejects or (budget_left() is not None and budget_left() < 0):
            for j in range(i, n + 1):
                jj = "%s%02d" % (arm, j)
                if [r for r in load_records()
                    if r.get("rec") in ("round", "refusal") and r.get("round") == jj
                    and r.get("pair_index") >= 1]:
                    continue
                record({"rec": "refusal", "round": jj, "arm": arm, "pair_index": j,
                        "utc": now_utc(), "reason": "not run: %s"
                                % ("budget exhausted"
                                   if (budget_left() is not None and budget_left() < 0)
                                   else "rejection cap reached"),
                        "valid": False, "reject_reasons": ["not run"]})
            break
        time.sleep(gap)
    nvalid = len([r for r in load_records()
                  if r.get("arm") == arm and r.get("rec") == "round" and r.get("valid")])
    log("block %s: %d/16 valid rounds" % (arm, nvalid))
    return 0


def phase_bar_decision(args):
    """Record arm A's own spread before any arm-B round exists, so the arm-A variance the
    gate pairs against is on record and cannot be chosen afterwards. The bar itself is read
    from plan.json by the gate (C2: median ratio B/A <= 1.0, fixed); this file is the
    arm-A side of that pairing, never a second source of truth."""
    avals = [r["decode_ms_tok"] for r in load_records()
             if r.get("arm") == "A" and r.get("rec") == "round" and r.get("valid")
             and isinstance(r.get("decode_ms_tok"), (int, float))]
    rule = PLAN["statistic"]["bar"]
    bar = float(rule["max_ratio"] if "max_ratio" in rule else rule["default"])
    doc = {"utc": now_utc(), "arm": "A", "n": len(avals), "bar": bar,
           "rule": "fixed in plan.json (statistic.bar.fixed=%s, max_ratio=%s): the C2 bar is "
                   "median ratio B/A <= 1.0, not the c1 2.5 %% floor"
                   % (rule.get("fixed"), rule.get("max_ratio"))}
    if len(avals) >= 16:
        med = median(avals)
        mad = median([abs(v - med) for v in avals])
        doc.update({"a_median_ms": round(med, 3), "mad_ms": round(mad, 3),
                    "mad_ratio": round(mad / med if med else 0.0, 5)})
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "bar-decision.json"), "w") as fh:
        json.dump(doc, fh, indent=1)
    log("bar decision: %s" % json.dumps(doc))
    return 0


def probe_391(model):
    body = {"model": model,
            "messages": [{"role": "user",
                          "content": "What is 17 x 23? Reply with only the number."}],
            "max_tokens": 64, "temperature": 0.0, "stream": False}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        d = json.loads(resp.read().decode("utf-8", "replace"))
    return ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


def completion_once(model, prompt_text, max_tokens, temperature, sess):
    """One NON-streaming completion -> the served bytes (sha256 + preview) and usage.

    burstn.chat() streams and keeps only counters; the C2 G1 gate is about the served
    content (the race falsifier says prefill outputs varied run to run), so this fires a
    plain completion and hashes the answer instead of counting chunks."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt_text}],
            "max_tokens": max_tokens, "temperature": temperature, "stream": False}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "X-Loom-Session": sess})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=3600) as resp:
            d = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:  # a refused completion is a result, not a crash
        return {"session": sess, "ok": False, "error": repr(exc)[:300],
                "finish": None, "prompt": None, "completion": None, "cached": None,
                "text_sha256": None, "text_preview": "", "text_len": 0,
                "wall_s": round(time.time() - t0, 2)}
    ch = (d.get("choices") or [{}])[0]
    msg = (ch.get("message") or {}).get("content")
    if not msg:
        msg = (ch.get("message") or {}).get("reasoning_content") or ""
    usage = d.get("usage") or {}
    return {"session": sess, "ok": True, "finish": ch.get("finish_reason"),
            "prompt": usage.get("prompt_tokens"), "completion": usage.get("completion_tokens"),
            "cached": (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
            "text_sha256": sha256_text(msg), "text_preview": msg[:240], "text_len": len(msg),
            "wall_s": round(time.time() - t0, 2)}


def phase_content(args):
    """G1 content: N consecutive production-shape rounds on one arm, served text recorded.

    plan.json g1_content is the pre-registration's G1 wording (two rounds at the
    pre-registered shape after the arm-B measurement run, 4/4 served in both, cached
    content identical, the 391 probe present) plus the supplementary greedy pair that
    separates sampling variance at temperature 1.0 from a real cross-WG race."""
    arm = args.arm
    g1 = PLAN["g1_content"]
    temp = float(args.temperature) if args.temperature is not None else float(g1["temperature"])
    n_rounds = int(args.rounds) if args.rounds is not None else int(g1["rounds"])
    label = args.label or ("temp-greedy" if temp == 0.0 else "temp-1")
    doc = load_prompts(arm)
    if len(doc["sessions"]) != int(PLAN["measurement"]["rows"]):
        raise SystemExit("prompts-%s.json has %d sessions, plan says %d"
                         % (arm, len(doc["sessions"]), PLAN["measurement"]["rows"]))
    max_tok = int(PLAN["measurement"]["max_tokens"])
    rb = readback()
    if rb["model"] != PLAN["arms"][arm]["model"]:
        raise SystemExit("content %s: the live unit serves model %r (deck %s), the plan's arm "
                         "%s is %r - refusing to fire requests at the wrong arm"
                         % (arm, rb["model"], rb["deck_path"], arm,
                            PLAN["arms"][arm]["model"]))
    log("content %s/%s: %d rounds x %d rows, max_tokens %d, temperature %s "
        "(live program %s, model %s)" % (arm, label, n_rounds, len(doc["sessions"]), max_tok,
                                         temp, rb["program_sha256"][:12], rb["model"]))
    rounds_out = []
    for i in range(1, n_rounds + 1):
        tag = "%s%s-%s-r%d" % (PLAN.get("tag", "c2"), arm, label, i)
        with cf.ThreadPoolExecutor(max_workers=len(doc["sessions"])) as ex:
            futs = [ex.submit(completion_once, PLAN["arms"][arm]["model"], s["text"],
                              max_tok, temp, "%s-s%d" % (tag, k + 1))
                    for k, s in enumerate(doc["sessions"])]
            rows = [f.result() for f in futs]
        rows.sort(key=lambda r: r["session"])
        rounds_out.append({"index": i, "utc": now_utc(), "rows": rows})
        log("  round %d: %d/%d ok, text shas %s"
            % (i, sum(1 for r in rows if r["ok"]), len(rows),
               [str(r.get("text_sha256"))[:10] for r in rows]))
    try:
        answer = probe_391(PLAN["arms"][arm]["model"])
        probe, probe_ok = answer[:120], "391" in answer
    except Exception as exc:  # noqa: BLE001
        probe, probe_ok = repr(exc)[:200], False
    per_row = []
    for k, s in enumerate(doc["sessions"]):
        shas = [r["text_sha256"] for r in rounds_out[0]["rows"]]
        cached = [r["cached"] for r in rounds_out[0]["rows"]]
        for extra in rounds_out[1:]:
            shas += [r["text_sha256"] for r in extra["rows"]]
            cached += [r["cached"] for r in extra["rows"]]
        per_row.append({"prompt_key": s["key"], "prompt_tokens": s["tokens"],
                        "prompt_sha256": s["sha256"], "text_shas": shas,
                        "identical": len(set(shas)) == 1 and None not in shas,
                        "cached": cached, "cached_identical": len(set(cached)) == 1})
    rec = {"rec": "content", "arm": arm, "label": label, "utc": now_utc(),
           "temperature": temp, "n_rounds": n_rounds, "model": PLAN["arms"][arm]["model"],
           "program_sha256": rb["program_sha256"], "deck_sha256": rb["deck_sha256"],
           "rounds": rounds_out, "per_row": per_row,
           "all_rows_identical": all(p["identical"] for p in per_row),
           "all_cached_identical": all(p["cached_identical"] for p in per_row),
           "probe_17x23": probe, "probe_391": probe_ok}
    record(rec)
    with open(os.path.join(DATA, "content-%s-%s.json" % (arm, label)), "w") as fh:
        json.dump(rec, fh, indent=1)
    log("content %s/%s: rows_identical=%s cached_identical=%s probe_391=%s"
        % (arm, label, rec["all_rows_identical"], rec["all_cached_identical"], probe_ok))
    return 0


def take_g4_audit(arm, source):
    """G4 evidence: hash the program and recompute the structural census instead of
    trusting the build script. Records rec=g4_audit and returns (rec, ok).

    source "live": the deck the serve unit currently points at (the normal path: taken
    while the audited arm is served). source "plan-deck": the arm's deck from plan.json
    resolved to its package's program/llm.loom — the serve-FAILURE path, where
    serve_deck.sh has already reverted the units to production, so a live readback would
    audit the wrong arm. The plan-deck file is exactly what the failed serve installed,
    which is the deployment evidence G4 exists to answer (the apu-c2-20261211 window
    closed with 'no g4_audit record: the live arm-B program was never audited' in
    exactly this shape)."""
    spec = PLAN["arms"][arm]
    if source == "plan-deck":
        rb = readback_from_deck(spec["deck"].replace("$HOME", os.path.expanduser("~")))
    else:
        rb = readback()
    prog = rb["program_path"]
    lines = open(prog, errors="replace").read().split("\n")
    text = "\n".join(lines)
    counts = {}
    for name, want in sorted(spec.get("expected_launch_counts", {}).items()):
        counts["launch @%s" % name] = {
            "got": sum(1 for l in lines
                       if re.search(r"kernel\.launch @%s(?![A-Za-z0-9_])" % re.escape(name),
                                    l)),
            "want": want}
    for name, want in sorted(spec.get("expected_def_counts", {}).items()):
        counts["def @%s" % name] = {"got": sum(1 for l in lines
                                                if re.search(r'kernel\.def export\("%s"\)'
                                                             % re.escape(name), l)),
                                   "want": want}
    for name in spec.get("dead_defs", []):
        key = "dead def @%s" % name
        got_def = sum(1 for l in lines
                      if re.search(r'kernel\.def export\("%s"\)' % re.escape(name), l))
        tok = re.compile(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(name))
        got_ref = sum(1 for l in lines if tok.search(l) and not l.strip().startswith("//"))
        counts[key] = {"got": got_def, "want": 0}
        counts["live refs @%s" % name] = {"got": got_ref, "want": 0}
    ok_counts = all(v["got"] == v["want"] for v in counts.values())
    kernel_file = os.path.join(HERE, spec.get("merged_kernel_file", ""))
    kernel = {"path": kernel_file,
              "sha256": sha256_file(kernel_file) if os.path.exists(kernel_file) else None,
              "expected_sha256": spec.get("merged_kernel_sha256")}
    kernel["ok"] = (kernel["sha256"] == spec.get("merged_kernel_sha256"))
    kernel["embedded_verbatim"] = (os.path.exists(kernel_file)
                                   and open(kernel_file, errors="replace").read() in text)
    ok = (rb["program_sha256"] == spec["program_sha256"] and ok_counts and kernel["ok"]
          and kernel["embedded_verbatim"])
    rec = {"rec": "g4_audit", "arm": arm, "source": source, "utc": now_utc(),
           "program_path": prog, "program_sha256": rb["program_sha256"],
           "expected_program_sha256": spec["program_sha256"],
           "deck_sha256": rb["deck_sha256"],
           "line_count": len(lines), "counts": counts, "counts_ok": ok_counts,
           "merged_kernel": kernel, "pass": ok}
    record(rec)
    log("g4-audit %s (%s): %s (program %s, %d lines, %d checks, %d mismatch(es))"
        % (arm, source, "PASS" if ok else "FAIL", rb["program_sha256"][:12], len(lines),
           len(counts), sum(1 for v in counts.values() if v["got"] != v["want"])))
    return rec, ok


def phase_g4_audit(args):
    """G4 evidence, taken while the audited arm is served: hash the live program and
    recompute the structural census on it instead of trusting the build script. The
    serve-FAILURE path records its own plan-deck audit from phase_serve (see there)."""
    _rec, ok = take_g4_audit(args.arm, "live")
    return 0 if ok else 1


def phase_restore_check(args):
    checks = {}
    rb = readback()
    checks["program_sha256"] = rb["program_sha256"]
    checks["deck_sha256"] = rb["deck_sha256"]
    checks["memory_bytes"] = rb["memory_bytes"]
    checks["units_active"] = units_active()
    try:
        checks["readyz"] = urllib.request.urlopen(URL + "/readyz", timeout=10).status
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = repr(exc)[:120]
    try:
        st = http_json("/v1/status", timeout=20)
        models = st.get("data", [])
        mm = next((m for m in models if m.get("id") == PLAN["service"]["production_model"]), None)
        checks["model_listed"] = mm is not None
        checks["registration"] = (mm or {}).get("loom", {}).get("registration")
        checks["compilation_errors"] = (mm or {}).get("loom", {}).get("compilation", {}).get("errors")
    except Exception as exc:  # noqa: BLE001
        checks["status"] = repr(exc)[:120]
    try:
        answer = probe_391(PLAN["service"]["production_model"])
        checks["probe_17x23"] = answer[:120]
        checks["probe_391"] = "391" in answer
    except Exception as exc:  # noqa: BLE001
        checks["probe_17x23"] = repr(exc)[:200]
        checks["probe_391"] = False
    holders, main_pid = device_holders()
    checks["device_holders"] = holders
    checks["serve_main_pid"] = main_pid
    checks["device_held_only_by_unit"] = (len(holders) == 1
                                          and holders[0]["cmd"] == "loom-serve"
                                          and str(holders[0]["pid"]) == str(main_pid))
    prod = PLAN["service"]
    ok = (checks.get("program_sha256") == prod["production_program_sha256"]
          and checks.get("registration") == "ready"
          and checks.get("compilation_errors") == 0
          and checks.get("model_listed") is True
          and checks.get("readyz") == 200
          and checks.get("probe_391") is True
          and checks.get("units_active") == ["active", "active"]
          and checks.get("device_held_only_by_unit") is True
          and rb["memory_bytes"] == prod["memory_bytes"])
    checks["pass"] = ok
    record({"rec": "restore", "utc": now_utc(), "checks": checks})
    log("restore-check: %s\n  program_sha256=%s\n  registration=%s 391=%s readyz=%s\n  holders=%s main_pid=%s"
        % ("PASS" if ok else "FAIL", checks.get("program_sha256"), checks.get("registration"),
           checks.get("probe_391"), checks.get("readyz"), checks.get("device_holders"),
           checks.get("serve_main_pid")))
    return 0 if ok else 1


def phase_gate(args):
    r = subprocess.run([sys.executable, os.path.join(HERE, PLAN.get("gate", {}).get("script", "gate_c2.py")), HERE,
                        "--out", os.path.join(DATA, "GATE.txt")],
                       capture_output=True, text=True)
    print(r.stdout, end="")
    if r.stderr:
        print(r.stderr, file=sys.stderr, end="")
    return 0 if r.returncode in (0, 1) else r.returncode


# ---------------------------------------------------------------- main
def main():
    global PLAN
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--phase", required=True,
                    choices=["preflight", "snapshot", "serve", "probe", "fit-warm", "round",
                             "block", "bar-decision", "content", "g4-audit", "restore-check",
                             "gate"])
    ap.add_argument("--what", choices=["A", "B", "restore"], help="serve / probe phase target")
    ap.add_argument("--arm", choices=["A", "B"],
                    help="fit-warm / round / block / content / g4-audit arm")
    ap.add_argument("--index", type=int, help="round index 1..16")
    ap.add_argument("--temperature", type=float, default=None,
                    help="content phase temperature (default: plan.g1_content.temperature)")
    ap.add_argument("--rounds", type=int, default=None,
                    help="content phase round count (default: plan.g1_content.rounds)")
    ap.add_argument("--label", default=None,
                    help="content phase label (temp-1 / temp-greedy)")
    ap.add_argument("--plan", default=os.path.join(HERE, "plan.json"))
    args = ap.parse_args()
    with open(args.plan) as fh:
        PLAN = json.load(fh)
    if args.phase in ("serve", "probe") and not args.what:
        raise SystemExit("--what required for %s" % args.phase)
    if args.phase == "probe" and args.what == "restore":
        raise SystemExit("probe takes --what A|B (a probe of 'restore' rehearses nothing)")
    if args.phase in ("fit-warm", "round", "block", "content", "g4-audit") and not args.arm:
        raise SystemExit("--arm required for %s" % args.phase)
    if args.phase == "round" and not args.index:
        raise SystemExit("--index required for round")
    fn = {"preflight": phase_preflight, "snapshot": phase_snapshot, "serve": phase_serve,
          "probe": phase_probe, "fit-warm": phase_fit_warm, "round": run_round_phase,
          "block": phase_block, "bar-decision": phase_bar_decision, "content": phase_content,
          "g4-audit": phase_g4_audit, "restore-check": phase_restore_check,
          "gate": phase_gate}[args.phase]
    if args.phase == "round":
        return fn(args.arm, args.index)
    return fn(args)


if __name__ == "__main__":
    sys.exit(main())
