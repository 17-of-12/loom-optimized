#!/usr/bin/env python3
"""driver.py — arm-B deploy window for apu-spanl1-deploy-20261205 on strix-play.

Executes the pre-registered plan (PLAN.md + plan.json, committed before the first
graded request): L2 content equivalence A vs B at the CORRECTED budget (the
apu-l2-bisect-20261204 REPORT.md section 8 rec-1 gate rule: budget >= the longest
arm trajectory = 1024; cross-arm comparison on finish=stop reps only), the
in-place production deploy of arm B (backup + sha256 sidecar + atomic .new/mv),
and the two-round 4x192K soak. The gate (gate.py) is the only interpreter.

Phases:
  init               precommit marker -> data/plan_commit.json + baseline.json
  preflight          fail-closed box state checks (host, units, production live at
                     4632583b, B package at bbd1589a, decks, prompt pins, device,
                     dmesg baseline 21)
  drafter-preflight  inkling bin/drafter_preflight.py on the B program + production
                     package + production deck (draft_depth 0 -> advisory)
  l2 --arm A|B --depth 2k|32k|180k
                     45 graded requests (15 keys x 3 reps, key order a,n,m1..m12,c),
                     max_tokens 1024, live-sha fail-closed before every send
  serve --what A|B   serve_deck.sh on the arm's deck (A is a no-op when production
                     is already live); post-serve readback must equal the arm sha
  deploy             in-place swap of the production package's program/llm.loom:
                     backup + sidecar + cp .new + sha-verify + mv -f, then serve
                     the production deck, then verify (readback bbd1589a via the
                     production deck->package path, /v1/models, 391, units, device)
  rollback           converge to production (deck A + program 4632583b + ready + 391);
                     idempotent; records the restore-check
  soak [--stage warm|r1|r2]
                     the four 191,996-token soak prompts, 4 concurrent rows;
                     /v1/status snapshot after every stage, dmesg before/after
  status-snap        one /v1/status + dmesg record
  restore-check      the restore evidence (plan.json restore.checks)

All paths are relative to this file's directory (on the box:
$HOME/apu-spanl1-deploy-20261205). Hard timeouts everywhere; a failed restore is
the first line of the report.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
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
URL = cb.URL
SERVE_DECK_SH = os.path.join(HERE, "serve_deck.sh")
L2PROMPTS = os.path.join(HERE, "l2prompts.json")
SOAKPROMPTS = os.path.join(HERE, "soakprompts.json")
PLAN = None


def load_plan():
    global PLAN
    with open(os.path.join(HERE, "plan.json")) as fh:
        PLAN = json.load(fh)


def now_iso():
    return cb.now_utc()


def deadline_expired(which):
    dl = PLAN["deadlines_utc"][which]
    now = now_iso()
    if now > dl:
        cb.record({"rec": "refusal", "why": "not-run: deadline", "deadline": dl,
                   "utc": now}, DATA)
        log("DEADLINE %s (%s) expired at %s — stopping graded work" % (which, dl, now))
        return True
    return False


def l2_rows(depth):
    """15 keys in the pre-registered key order (a, n, m1..m12, c)."""
    doc = json.load(open(L2PROMPTS))
    order = PLAN["l2"]["key_order"][depth]
    rows = {r["key"]: r for r in doc["depths"][depth]}
    return [rows[k] for k in order]


def band_for(depth):
    return PLAN["l2"]["depths"][[d["name"] for d in PLAN["l2"]["depths"]].index(depth)]["band"]


def needle_for(depth):
    return PLAN["l2"]["depths"][[d["name"] for d in PLAN["l2"]["depths"]].index(depth)]["needle"]


def chat_text(model, prompt, max_tokens, sess, temperature=0.0, timeout=1800):
    """One streaming chat completion with full text capture (content + reasoning)
    and the raw usage object. (Same capture contract as the bisect window.)"""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True}}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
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
        ct, rt = "".join(content), "".join(reasoning)
        return {"ok": True, "session": sess, "ttft_ms": round(1000 * ((first or t1) - t0), 1),
                "gen_s": round(t1 - (first or t1), 3), "chunks": n, "finish_reason": finish,
                "usage_raw": usage_raw, "wall_ms": round(1000 * (t1 - t0), 1),
                "content": ct, "reasoning": rt}
    except Exception as exc:  # noqa: BLE001 - a refused request is a result, not a crash
        t1 = time.time()
        body_txt = ""
        if hasattr(exc, "read"):
            try:
                body_txt = exc.read().decode("utf-8", "replace")[:600]
            except Exception:  # noqa: BLE001
                body_txt = ""
        return {"ok": False, "session": sess, "ttft_ms": None, "gen_s": None, "chunks": n,
                "finish_reason": finish, "usage_raw": None,
                "wall_ms": round(1000 * (t1 - t0), 1), "content": "".join(content),
                "reasoning": "".join(reasoning),
                "error": "%s: %s%s" % (type(exc).__name__, str(exc)[:400],
                                       " body=" + body_txt if body_txt else "")}


def usage_fields(u):
    if not u:
        return {"prompt_tokens": None, "cached_tokens": None, "completion_tokens": None}
    return {"prompt_tokens": u.get("prompt_tokens"),
            "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
            "completion_tokens": u.get("completion_tokens")}


def live_check(arm):
    """Fail-closed identity check before a graded send / deploy / soak: the live
    unit must be serving this arm's program (read back from the unit's own
    deck -> package -> program/llm.loom)."""
    rb = cb.readback()
    want = PLAN["arms"][arm]["program_sha256"]
    if rb["program_sha256"] != want:
        cb.record({"rec": "refusal", "why": "live program sha mismatch", "arm": arm,
                   "live": rb["program_sha256"], "want": want, "utc": now_iso()}, DATA)
        raise SystemExit("FATAL: live program %s != arm %s expected %s"
                         % (rb["program_sha256"][:12], arm, want[:12]))
    return rb


def status_fields():
    """/v1/status snapshot for the live model (registration, errors, pool)."""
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
    models = [(m.get("id"), (m.get("loom") or {}).get("registration")) for m in st.get("data", [])]
    return {"models": models, "registration": reg, "compile_errors": errs,
            "context_length": ctx,
            "pool": {k: r.get(k) for k in ("limit_bytes", "committed_bytes", "cached_bytes",
                                           "peak_bytes")},
            "active_requests": (st.get("server") or {}).get("active_requests"),
            "readyz": _readyz()}


def _readyz():
    try:
        with urllib.request.urlopen(URL + "/readyz", timeout=5) as r:
            return r.status
    except Exception as exc:  # noqa: BLE001
        return str(exc)


def graded_request(arm, prompt, max_tokens, tag, deadline_key, extra=None, probe_sha=None):
    """One graded send with pre-send identity checks and one retry on transport
    failure. Returns the (last) result dict, already recorded."""
    model = PLAN["arms"][arm]["model"]
    if deadline_expired(deadline_key):
        return None
    live = live_check(arm)
    if probe_sha is not None and cb.sha256_text(prompt) != probe_sha:
        raise SystemExit("FATAL: prompt sha drift at %s" % tag)
    for attempt in (1, 2):
        sess = "%s-%s" % (tag, uuid.uuid4().hex[:8])
        res = chat_text(model, prompt, max_tokens, sess)
        uf = usage_fields(res["usage_raw"])
        rec = {"rec": "graded", "arm": arm, "model": model, "max_tokens": max_tokens,
               "tag": tag, "attempt": attempt, "utc": now_iso(), "session": sess,
               "live_sha256": live["program_sha256"],
               "prompt_sha256": cb.sha256_text(prompt)}
        if extra:
            rec.update(extra)
        rec.update(res)
        rec.update(uf)
        rec["content_sha256"] = cb.sha256_text(res["content"])
        rec["content_sha_ws"] = cb.content_sha(res["content"])
        rec["reasoning_chars"] = len(res["reasoning"])
        cb.record(rec, DATA)
        log("graded %s attempt %d: ok=%s finish=%s completion=%s wall=%.0fs"
            % (tag, attempt, res["ok"], res["finish_reason"], uf["completion_tokens"],
               res["wall_ms"] / 1000.0))
        if res["ok"]:
            return res
        log("  transport failure; retrying once after 10 s")
        time.sleep(10)
    return res


def phase_init(_args):
    cb.precommit_marker(DATA, "tools/c2/apu-spanl1-deploy-20261205")
    os.makedirs(DATA, exist_ok=True)
    bp = os.path.join(DATA, "baseline.json")
    if not os.path.exists(bp):
        b = {"utc": now_iso(), "epoch": int(time.time()), "dmesg": cb.dmesg_faults(),
             "journal_since_epoch": cb.journal_errors(int(time.time()))}
        json.dump(b, open(bp, "w"), indent=1)
    cb.record({"rec": "init", "utc": now_iso()}, DATA)
    return 0


def phase_preflight(_args):
    plan = PLAN
    checks = {"host": os.uname().nodename,
              "units_active": cb.units_active(),
              "readyz": None, "mem_available_kb": None,
              "readback": cb.readback(),
              "packages": {}, "l2prompts_sha": cb.sha256_file(L2PROMPTS),
              "soakprompts_sha": cb.sha256_file(SOAKPROMPTS),
              "decks": {}, "dmesg": cb.dmesg_faults(),
              "utc": now_iso()}
    try:
        with urllib.request.urlopen(URL + "/readyz", timeout=5) as r:
            checks["readyz"] = r.status
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = str(exc)
    with open("/proc/meminfo") as fh:
        for line in fh:
            if line.startswith("MemAvailable:"):
                checks["mem_available_kb"] = int(line.split()[1])
    for arm, spec in plan["arms"].items():
        pkg = os.path.dirname(os.path.dirname(cb.expand(spec["program"])))
        checks["packages"][arm] = {
            "program_sha256": cb.sha256_file(cb.expand(spec["program"])),
            "program_size": os.path.getsize(cb.expand(spec["program"])),
            "tokenizer_sha256": cb.sha256_file(os.path.join(pkg, "tokenizer.json")),
            "model_json_sha256": cb.sha256_file(os.path.join(pkg, "model.json")),
            "storage_sha256": cb.sha256_file(os.path.join(pkg, "program", "storage.loom"))}
    for arm, spec in plan["arms"].items():
        d = cb.expand(spec["deck"])
        doc = json.load(open(d))
        checks["decks"][arm] = {"path": d, "sha256": cb.sha256_file(d),
                                "model_path": doc["model"]["path"],
                                "model_path_exists": os.path.exists(cb.expand(doc["model"]["path"])),
                                "name": doc["name"],
                                "draft_depth": (doc.get("definition") or {}).get("draft_depth"),
                                "rows": (doc.get("definition") or {}).get("rows"),
                                "context_capacity": (doc.get("definition") or {}).get("context_capacity")}
    holders, main_pid = cb.device_holders()
    checks["device"] = {"holders": holders, "unit_main_pid": main_pid,
                        "only_unit": [h["pid"] for h in holders] == [int(main_pid)] if main_pid else False}
    st = cb.http_json("/v1/status", timeout=20)
    checks["live_registration"] = checks["live_compile_errors"] = None
    for m in st.get("data", []):
        if m.get("id") == plan["service"]["production_model"]:
            mm = m.get("loom") or {}
            checks["live_registration"] = mm.get("registration")
            checks["live_compile_errors"] = (mm.get("compilation") or {}).get("errors")
    cb.record({"rec": "preflight", "checks": checks}, DATA)
    problems = []
    if checks["host"] != "strix-play":
        problems.append("host != strix-play")
    if checks["units_active"] != ["active", "active"]:
        problems.append("units not both active: %s" % checks["units_active"])
    if checks["readyz"] != 200:
        problems.append("readyz != 200")
    rb = checks["readback"]
    if rb["program_sha256"] != plan["service"]["production_program_sha256"]:
        problems.append("production not live (sha %s)" % rb["program_sha256"][:12])
    if rb["deck_path"] != cb.expand(plan["service"]["production_deck"]):
        problems.append("live deck is not the production deck: %s" % rb["deck_path"])
    if rb["memory_bytes"] != "64gib":
        problems.append("memory_bytes != 64gib")
    if rb["execstart_has_device_profiling"]:
        problems.append("device_profiling in ExecStart")
    if checks["live_registration"] != "ready" or checks["live_compile_errors"] != 0:
        problems.append("live model registration=%r errors=%r"
                        % (checks["live_registration"], checks["live_compile_errors"]))
    pa, pb = checks["packages"]["A"], checks["packages"]["B"]
    if pa["program_sha256"] != plan["arms"]["A"]["program_sha256"]:
        problems.append("A program sha %s != %s" % (pa["program_sha256"][:12],
                                                    plan["arms"]["A"]["program_sha256"][:12]))
    if pb["program_sha256"] != plan["arms"]["B"]["program_sha256"]:
        problems.append("B program sha %s != %s" % (pb["program_sha256"][:12],
                                                    plan["arms"]["B"]["program_sha256"][:12]))
    if pb["program_size"] != plan["arms"]["B"]["program_size"]:
        problems.append("B program size %s != %s" % (pb["program_size"],
                                                     plan["arms"]["B"]["program_size"]))
    for arm in ("A", "B"):
        for f in ("tokenizer_sha256", "model_json_sha256", "storage_sha256"):
            if checks["packages"][arm][f] != checks["packages"]["A"][f]:
                problems.append("%s %s differs from A" % (arm, f))
    if checks["l2prompts_sha"] != plan["l2"]["prompts_sha256"]:
        problems.append("l2prompts.json sha drift")
    if checks["soakprompts_sha"] != plan["soak"]["prompts_sha256"]:
        problems.append("soakprompts.json sha drift")
    for arm, d in checks["decks"].items():
        if not d["model_path_exists"]:
            problems.append("arm %s deck model.path missing" % arm)
        if not d["model_path"].startswith("/"):
            problems.append("arm %s deck model.path not absolute" % arm)
        if d["draft_depth"] != 0:
            problems.append("arm %s deck draft_depth %r != 0" % (arm, d["draft_depth"]))
    if not checks["device"]["only_unit"]:
        problems.append("device held by more than the unit's MainPID")
    if problems:
        cb.record({"rec": "preflight_failed", "problems": problems, "utc": now_iso()}, DATA)
        raise SystemExit("PREFLIGHT FAILED: " + "; ".join(problems))
    log("preflight PASS (dmesg baseline %s)" % checks["dmesg"])
    return 0


def phase_drafter_preflight(_args):
    """inkling:bin/drafter_preflight.py on the B program + the production package's
    storage/control + the production deck. draft_depth 0 -> advisory expected.
    PARSes the package; no build."""
    prod = PLAN["arms"]["A"]
    pkg = os.path.dirname(os.path.dirname(cb.expand(prod["program"])))
    deck = cb.expand(prod["deck"])
    bprog = cb.expand(PLAN["arms"]["B"]["program"])
    cmd = ["python3", os.path.join(HERE, "drafter_preflight.py"),
           "--storage", os.path.join(pkg, "program", "storage.loom"),
           "--control", os.path.join(pkg, "program", "control.loom"),
           "--program", bprog, "--config", deck, "--json"]
    log("drafter preflight: %s" % " ".join(cmd))
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    out = (r.stdout + r.stderr).strip()
    verdict = None
    try:
        verdict = json.loads(r.stdout[out.rfind("{"):]) if "{" in out else None
    except Exception:  # noqa: BLE001
        verdict = None
    rec = {"rec": "drafter-preflight", "rc": r.returncode, "verdict": verdict,
           "tail": out[-2000:], "utc": now_iso()}
    cb.record(rec, DATA)
    print(out[-1200:])
    return 0 if r.returncode == 0 else 1


def phase_serve(args):
    what = args.what
    arm = PLAN["arms"][what]
    deck = cb.expand(arm["deck"])
    mem = PLAN["service"]["memory_bytes"]
    # serve A is a no-op when production is already live at the A program
    rb = cb.readback()
    if what == "A" and rb["deck_path"] == cb.expand(PLAN["service"]["production_deck"]) \
            and rb["program_sha256"] == PLAN["arms"]["A"]["program_sha256"]:
        cb.record({"rec": "swap", "what": "A", "utc": now_iso(), "deck": deck,
                   "model": arm["model"], "ok": True, "note": "already live, no swap",
                   "live_sha256": rb["program_sha256"]}, DATA)
        log("serve A: already live (no swap)")
        return 0
    if not os.path.exists(SERVE_DECK_SH):
        raise SystemExit("serve_deck.sh missing at %s" % SERVE_DECK_SH)
    cb.stop_guard()
    log("serve %s: serve_deck.sh %s %s %s spanl1deploy-%s" % (what, deck, arm["model"], mem, what))
    t0 = time.time()
    r = subprocess.run(["bash", SERVE_DECK_SH, deck, arm["model"], mem, "spanl1deploy-%s" % what],
                       capture_output=True, text=True, timeout=2400)
    out = (r.stdout + r.stderr).strip()
    ok = r.returncode == 0 and "OK:" in out
    rec = {"rec": "swap", "what": what, "utc": now_iso(), "deck": deck,
           "deck_sha256": cb.sha256_file(deck), "model": arm["model"],
           "rc": r.returncode, "duration_s": round(time.time() - t0, 1),
           "tail": out[-2000:], "ok": ok}
    cb.record(rec, DATA)
    log("serve %s: rc=%d ok=%r (%.0fs)\n%s" % (what, r.returncode, ok, time.time() - t0, out[-800:]))
    if not ok:
        return 1
    rb = cb.readback()
    if rb["program_sha256"] != PLAN["arms"][what]["program_sha256"]:
        cb.record({"rec": "swap_bad_readback", "what": what, "live": rb["program_sha256"],
                   "utc": now_iso()}, DATA)
        raise SystemExit("FATAL: post-serve readback %s != expected %s"
                         % (rb["program_sha256"][:12], PLAN["arms"][what]["program_sha256"][:12]))
    log("post-serve readback sha OK (%s)" % rb["program_sha256"][:12])
    return 0


def _wait_ready(timeout_s=900):
    t0 = time.time()
    reg = ""
    while time.time() - t0 < timeout_s:
        time.sleep(3)
        try:
            st = cb.http_json("/v1/status", timeout=10)
        except Exception:  # noqa: BLE001
            continue
        for m in st.get("data", []):
            mm = m.get("loom") or {}
            reg = mm.get("registration", "")
            errs = (mm.get("compilation") or {}).get("errors")
            if reg == "ready" and errs == 0:
                return True, round(time.time() - t0, 1), errs
    return False, round(time.time() - t0, 1), reg


def _restart_serve():
    r = subprocess.run(["sudo", "-n", "systemctl", "restart", "loom-serve-apu"],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise SystemExit("FATAL: systemctl restart loom-serve-apu: %s" % r.stderr.strip()[:300])


def _restart_guard():
    r = subprocess.run(["sudo", "-n", "systemctl", "restart", "loom-pool-guard-apu"],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise SystemExit("FATAL: systemctl restart loom-pool-guard-apu: %s" % r.stderr.strip()[:300])


def _verify_live(arm, label):
    """Full live verification for an arm (plan.json restore.checks + /v1/models)."""
    rb = cb.readback()
    st = cb.http_json("/v1/status", timeout=20)
    reg = errs = None
    model_listed = False
    for m in st.get("data", []):
        mm = m.get("loom") or {}
        if m.get("id") == PLAN["service"]["production_model"]:
            model_listed = True
        reg = mm.get("registration")
        errs = (mm.get("compilation") or {}).get("errors")
    with urllib.request.urlopen(URL + "/v1/models", timeout=10) as r:
        models = json.loads(r.read().decode()).get("data", [])
    models_ok = any(m.get("id") == PLAN["service"]["production_model"] for m in models)
    holders, main_pid = cb.device_holders()
    readyz = _readyz()
    content = None
    try:
        content = cb.probe_391(PLAN["service"]["production_model"], timeout=600)
    except Exception as exc:  # noqa: BLE001
        content = "ERROR: %s" % str(exc)[:200]
    ok = (rb["program_sha256"] == PLAN["arms"][arm]["program_sha256"]
          and rb["deck_path"] == cb.expand(PLAN["service"]["production_deck"])
          and reg == "ready" and errs == 0 and readyz == 200
          and model_listed and models_ok
          and cb.units_active() == ["active", "active"]
          and ([h["pid"] for h in holders] == [int(main_pid)] if main_pid else False)
          and content is not None and "391" in content)
    rec = {"rec": "verify-live", "label": label, "arm": arm, "utc": now_iso(),
           "program_sha256": rb["program_sha256"],
           "program_sha_ok": rb["program_sha256"] == PLAN["arms"][arm]["program_sha256"],
           "deck_path": rb["deck_path"],
           "registration": reg, "compile_errors": errs, "readyz": readyz,
           "model_in_status": model_listed, "model_in_v1_models": models_ok,
           "units_active": cb.units_active(),
           "device_only_unit": ([h["pid"] for h in holders] == [int(main_pid)] if main_pid else False),
           "content_391": content, "has_391": content is not None and "391" in content,
           "ok": ok}
    cb.record(rec, DATA)
    log("verify-live %s %s (%s)" % (label, "PASS" if ok else "FAIL",
                                    rb["program_sha256"][:12]))
    return ok


def phase_deploy(_args):
    """In-place production deploy of arm B (PLAN.md section 4). The unit's deck is
    unchanged: production deck -> production package -> program/llm.loom, whose
    bytes become arm B's. Backup + sidecar first, atomic .new + mv second,
    serve the production deck, verify. Any failure -> rollback engaged."""
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    prod_prog = cb.expand(PLAN["arms"]["A"]["program"])
    b_prog = cb.expand(PLAN["arms"]["B"]["program"])
    backup = "%s.pre-spanl1deploy.%s" % (prod_prog, ts)
    sidecar = backup + ".sha256"
    want_a = PLAN["arms"]["A"]["program_sha256"]
    want_b = PLAN["arms"]["B"]["program_sha256"]
    rec = {"rec": "deploy", "utc": now_iso(), "ts": ts, "backup": backup,
           "sidecar": sidecar, "steps": []}

    def step(name, ok, detail=""):
        rec["steps"].append({"step": name, "ok": ok, "detail": detail[:400]})
        log("deploy: %s %s %s" % (name, "OK" if ok else "FAIL", detail[:200]))
        return ok

    try:
        if cb.sha256_file(prod_prog) != want_a:
            step("preflight-prod-sha", False,
                 "production program sha is not the A pin (unexpected state)")
            raise SystemExit("FATAL: production program %s != A pin %s"
                             % (cb.sha256_file(prod_prog)[:12], want_a[:12]))
        step("preflight-prod-sha", True, want_a[:16])
        # 1. backup + sidecar (a backup is never overwritten)
        if os.path.exists(backup):
            step("backup", False, "backup name already exists: %s" % backup)
            raise SystemExit("FATAL: backup exists")
        subprocess.run(["cp", "-p", prod_prog, backup], check=True)
        with open(sidecar, "w") as fh:
            fh.write("%s  %s\n" % (want_a, os.path.basename(backup)))
        if cb.sha256_file(backup) != want_a:
            step("backup-verify", False, "backup sha != A pin")
            raise SystemExit("FATAL: backup sha mismatch")
        step("backup-verify", True, "backup sha == A pin %s" % want_a[:16])
        # 2. stage + verify arm B's program
        if cb.sha256_file(b_prog) != want_b or os.path.getsize(b_prog) != PLAN["arms"]["B"]["program_size"]:
            step("stage-src", False, "arm B source program sha/size mismatch")
            raise SystemExit("FATAL: arm B source program not bbd1589a")
        new = prod_prog + ".new"
        subprocess.run(["cp", "-p", b_prog, new], check=True)
        if cb.sha256_file(new) != want_b:
            step("stage-new-verify", False, ".new sha != B pin")
            os.unlink(new)
            raise SystemExit("FATAL: .new sha mismatch")
        step("stage-new-verify", True, "llm.loom.new sha == B pin %s" % want_b[:16])
        # 3. atomic install (same directory -> rename is atomic)
        os.replace(new, prod_prog)
        step("mv-atomic", True, "llm.loom now carries arm B")
        # 4. point the unit at the production deck (it may currently be on the B deck)
        rb = cb.readback()
        if rb["deck_path"] != cb.expand(PLAN["service"]["production_deck"]):
            cb.stop_guard()
            r = subprocess.run(["bash", SERVE_DECK_SH, cb.expand(PLAN["service"]["production_deck"]),
                                PLAN["service"]["production_model"], PLAN["service"]["memory_bytes"],
                                "spanl1deploy-proddeck"],
                               capture_output=True, text=True, timeout=2400)
            out = (r.stdout + r.stderr).strip()
            step("serve-prod-deck", r.returncode == 0 and "OK:" in out, out[-400:])
            if r.returncode != 0:
                raise SystemExit("FATAL: production deck serve failed")
        else:
            _restart_serve()
            step("restart-serve", True, "deck already production; restarted the unit")
        ok, waited, _errs = _wait_ready(900)
        step("wait-ready", ok, "t=%ss" % waited)
        if not ok:
            raise SystemExit("FATAL: registration not ready after 900 s")
        _restart_guard()
        step("restart-guard", True, "")
        # 5. verify (the task's step-4 list, read back through the production deck)
        ok = _verify_live("B", "deploy")
        step("verify", ok, "readback sha %s via production deck->package" % want_b[:16])
        if not ok:
            raise SystemExit("FATAL: deploy verification failed")
        rec["ok"] = True
        cb.record(rec, DATA)
        log("DEPLOY OK: production now serves arm B (bbd1589a...) via the production deck")
        return 0
    except SystemExit as exc:
        rec["ok"] = False
        rec["error"] = str(exc)[:400]
        cb.record(rec, DATA)
        log("DEPLOY FAILED: %s — rollback engaged" % exc)
        return phase_rollback(_args) or 1
    except Exception as exc:  # noqa: BLE001
        rec["ok"] = False
        rec["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:400])
        cb.record(rec, DATA)
        log("DEPLOY FAILED (exception): %s — rollback engaged" % exc)
        return phase_rollback(_args) or 1


def phase_rollback(_args):
    """Converge to production: program 4632583b in the production package + the
    production deck live + ready + 391. Idempotent; every failure is recorded.
    A failed restore is the first line of the report."""
    ts = now_iso()
    prod_prog = cb.expand(PLAN["arms"]["A"]["program"])
    want_a = PLAN["arms"]["A"]["program_sha256"]
    rec = {"rec": "rollback", "utc": ts, "steps": []}

    def step(name, ok, detail=""):
        rec["steps"].append({"step": name, "ok": ok, "detail": detail[:400]})
        log("rollback: %s %s %s" % (name, "OK" if ok else "FAIL", detail[:200]))
        return ok

    try:
        # 1. restore the program if (and only if) it is not the A pin
        if cb.sha256_file(prod_prog) != want_a:
            cands = sorted(glob.glob(prod_prog + ".pre-spanl1deploy.*"))
            cands = [c for c in cands if not c.endswith(".sha256")]
            backup = None
            for c in cands:
                if os.path.exists(c + ".sha256") and cb.sha256_file(c) == want_a:
                    backup = c
            if backup is None:
                step("restore-program", False, "no verified backup of the A program found")
                raise SystemExit("FATAL: cannot restore: no verified A-program backup")
            os.replace(backup, prod_prog)
            step("restore-program", True, "restored %s (sha verified %s)" % (os.path.basename(backup),
                                                                            want_a[:16]))
        else:
            step("restore-program", True, "production program already at A pin")
        # 2. point the unit at the production deck (or restart it if it already is)
        rb = cb.readback()
        if rb["deck_path"] != cb.expand(PLAN["service"]["production_deck"]):
            cb.stop_guard()
            r = subprocess.run(["bash", SERVE_DECK_SH, cb.expand(PLAN["service"]["production_deck"]),
                                PLAN["service"]["production_model"], PLAN["service"]["memory_bytes"],
                                "spanl1deploy-rollback"],
                               capture_output=True, text=True, timeout=2400)
            out = (r.stdout + r.stderr).strip()
            step("serve-prod-deck", r.returncode == 0 and "OK:" in out, out[-400:])
            if r.returncode != 0:
                raise SystemExit("FATAL: production deck serve failed during rollback")
        else:
            _restart_serve()
            step("serve-prod-deck", True, "deck already production; restarted the unit")
        ok, waited, _e = _wait_ready(900)
        step("wait-ready", ok, "t=%ss" % waited)
        if not ok:
            raise SystemExit("FATAL: registration not ready after 900 s")
        _restart_guard()
        step("restart-guard", True, "")
        ok = _verify_live("A", "rollback")
        step("verify", ok, "")
        if not ok:
            raise SystemExit("FATAL: rollback verification failed")
        rec["ok"] = True
        _write_state("ROLLBACK" if _deploy_attempted() else "NO-DEPLOY", detail=ts)
        cb.record(rec, DATA)
        log("ROLLBACK OK: production restored and verified at %s" % want_a[:12])
        return 0
    except SystemExit as exc:
        rec["ok"] = False
        rec["error"] = str(exc)[:400]
        cb.record(rec, DATA)
        log("ROLLBACK FAILED: %s — the box state is UNRESOLVED; first line of the report" % exc)
        _write_state("RESTORE-FAILED", detail=str(exc)[:300])
        return 1
    except Exception as exc:  # noqa: BLE001
        rec["ok"] = False
        rec["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:400])
        cb.record(rec, DATA)
        log("ROLLBACK FAILED (exception): %s" % exc)
        _write_state("RESTORE-FAILED", detail=str(exc)[:300])
        return 1


def _deploy_attempted():
    for r in cb.load_records(DATA):
        if r.get("rec") == "deploy":
            return True
    return False


def _write_state(decision, detail=""):
    p = os.path.join(DATA, "state.json")
    doc = {"final": True, "decision": decision, "utc": now_iso(), "detail": detail}
    json.dump(doc, open(p, "w"), indent=1)
    log("state: final=%s" % decision)


def _soak_rows(stage, deadline_key):
    """Fire the four 192K soak rows concurrently. Returns the per-row result list."""
    doc = json.load(open(SOAKPROMPTS))
    prompts = doc["prompts"]
    max_tokens = PLAN["soak"]["max_tokens"]
    model = PLAN["service"]["production_model"]
    arm = "B" if PLAN["arms"]["B"]["program_sha256"] == cb.readback()["program_sha256"] else "A"
    live = live_check(arm)
    results = [None] * len(prompts)
    t0 = time.time()

    def fire(i, p):
        tag = "soak-%s-%s" % (stage, p["key"])
        if cb.sha256_text(p["text"]) != p["sha256"]:
            raise SystemExit("FATAL: soak prompt sha drift at %s.%s" % (stage, p["key"]))
        res = None
        for attempt in (1, 2):
            sess = "%s-%s" % (tag, uuid.uuid4().hex[:8])
            res = chat_text(model, p["text"], max_tokens, sess,
                            temperature=PLAN["soak"]["temperature"],
                            timeout=PLAN["soak"]["timeout_s"])
            uf = usage_fields(res["usage_raw"])
            rec = {"rec": "soak-row", "stage": stage, "arm": arm, "model": model,
                   "max_tokens": max_tokens, "key": p["key"], "seed": p["seed"],
                   "attempt": attempt, "utc": now_iso(), "session": sess,
                   "live_sha256": live["program_sha256"],
                   "prompt_sha256": cb.sha256_text(p["text"])}
            rec.update(res)
            rec.update(uf)
            rec["content_sha256"] = cb.sha256_text(res["content"])
            cb.record(rec, DATA)
            if res["ok"]:
                break
            time.sleep(10)
        results[i] = res

    threads = [threading.Thread(target=fire, args=(i, p)) for i, p in enumerate(prompts)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(PLAN["soak"]["timeout_s"] + 300)
    wall = round(time.time() - t0, 1)
    for i, res in enumerate(results):
        if res is None:
            cb.record({"rec": "soak-row", "stage": stage, "key": prompts[i]["key"],
                       "ok": False, "error": "thread did not return within timeout",
                       "utc": now_iso()}, DATA)
    snap = status_fields()
    snap["dmesg"] = cb.dmesg_faults()
    cb.record({"rec": "soak-snap", "stage": stage, "arm": arm, "utc": now_iso(),
               "wall_s": wall, **snap}, DATA)
    ok = all(r is not None and r.get("ok") for r in results)
    log("soak %s: ok=%s wall=%.0fs pool committed=%s cached=%s reg=%s"
        % (stage, ok, wall,
           ((snap.get("pool") or {}).get("committed_bytes")),
           ((snap.get("pool") or {}).get("cached_bytes")), snap.get("registration")))
    return ok, results, snap


def phase_soak(args):
    if deadline_expired("soak"):
        return 1
    ok, _results, _snap = _soak_rows(args.stage, "soak")
    return 0 if ok else 1


def phase_status_snap(_args):
    snap = status_fields()
    snap["dmesg"] = cb.dmesg_faults()
    cb.record({"rec": "status-snap", "utc": now_iso(), **snap}, DATA)
    print(json.dumps(snap, indent=1))
    return 0


def phase_verify_deployed(_args):
    """Re-verify the deployed state before the soak: production deck live with
    arm B's program (bbd1589a...) read back from the production deck->package
    path, ready, 0 errors, /v1/models, units, device, 391."""
    ok = _verify_live("B", "verify-deployed")
    return 0 if ok else 1


def phase_probe391(_args):
    """Recorded 391 probe (deploy verification + after soak round 2)."""
    content = cb.probe_391(PLAN["service"]["production_model"], timeout=600)
    has = content is not None and "391" in content
    cb.record({"rec": "probe-391", "utc": now_iso(), "content": content, "has_391": has},
              DATA)
    log("probe-391: has=%r content=%r" % (has, content))
    return 0 if has else 1


def phase_restore_check(_args):
    ok = _verify_live("A", "restore-check")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="phase")
    sub.add_parser("init")
    sub.add_parser("preflight")
    sub.add_parser("drafter-preflight")
    p = sub.add_parser("l2")
    p.add_argument("--arm", required=True, choices=["A", "B"])
    p.add_argument("--depth", required=True, choices=["2k", "32k", "180k"])
    p = sub.add_parser("serve")
    p.add_argument("--what", required=True, choices=["A", "B"])
    sub.add_parser("deploy")
    sub.add_parser("rollback")
    p = sub.add_parser("soak")
    p.add_argument("--stage", required=True, choices=["warm", "r1", "r2"])
    sub.add_parser("status-snap")
    sub.add_parser("verify-deployed")
    sub.add_parser("probe-391")
    sub.add_parser("restore-check")
    args = ap.parse_args()
    load_plan()
    if not args.phase:
        ap.print_help()
        return 2
    return {"init": phase_init, "preflight": phase_preflight,
            "drafter-preflight": phase_drafter_preflight,
            "l2": phase_l2, "serve": phase_serve, "deploy": phase_deploy,
            "rollback": phase_rollback, "soak": phase_soak,
            "status-snap": phase_status_snap, "verify-deployed": phase_verify_deployed,
            "probe-391": phase_probe391,
            "restore-check": phase_restore_check}[args.phase](args)


def phase_l2(args):
    arm = args.arm
    depth = args.depth
    rows = l2_rows(depth)
    band = band_for(depth)
    recs = cb.load_records(DATA)
    for rep in range(1, PLAN["l2"]["reps"] + 1):
        for row in rows:
            tag = "l2-%s-%s-%s-r%d" % (arm, depth, row["key"], rep)
            if any(r.get("rec") == "graded" and r.get("tag") == tag and r.get("ok")
                   for r in recs):
                log("skip %s (already recorded)" % tag)
                continue
            if cb.sha256_text(row["text"]) != row["sha256"]:
                raise SystemExit("FATAL: l2prompts corrupt at %s.%s" % (depth, row["key"]))
            extra = {"key": row["key"], "kind": row["kind"], "depth": depth,
                     "fitted_tokens": row["tokens"],
                     "band_ok": band[0] <= row["tokens"] <= band[1],
                     "fitted_sha256": row["sha256"],
                     "needle": needle_for(depth) if row["key"] == "n" else None}
            res = graded_request(arm, row["text"], PLAN["l2"]["budget"], tag,
                                 "l2", extra=extra, probe_sha=row["sha256"])
            if res is None:
                return 1
            time.sleep(PLAN["l2"]["params"]["gap_s"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
