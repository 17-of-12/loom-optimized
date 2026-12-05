#!/usr/bin/env python3
"""driver.py — arm-BF prefix-cache capacity ladder for apu-bfcache-20261205 on strix-play.

Executes the pre-registered plan (PLAN.md + plan.json, committed before the first
graded request): the arms B8 (production baseline) and BF16/BF24/BF32 (the BF
program at prefix cache 16/24/32 GiB), each served fresh then run through two
consecutive four-session 192K rounds (warm, repeat); the decision rule is the
repeat round (4/4 rows cached >= 180,000, wall <= 340 s, pool committed <= 58
GiB, registration ready + 0 compile errors, zero errors, 391 probe). The gate
(gate.py) is the only interpreter.

Phases:
  init                 precommit marker -> data/plan_commit.json + baseline.json
  stage                generate the BF cap16/24/32 decks on the box from the BF
                       cap0 deck (name + prefix_cache_capacity + notes only),
                       verify the single-variable drift bound vs the production
                       deck, record their shas
  preflight            fail-closed box state checks (host, units, production live
                       at bbd1589a on the production deck, packages pinned and
                       single-variable, soakprompts pin, device, dmesg baseline)
  serve --arm A        serve_deck.sh on the arm's deck (64gib); post-serve
                       readback sha + pool snapshot
  round --arm A --stage warm|repeat
                       the four 191,996-token rows concurrent (max_tokens 256,
                       T=0); per-row records + round wall + pool/dmesg snapshot
  probe-391 --arm A    the recorded 391 probe (a real arithmetic question)
  deploy               only on a gate deploy verdict: backup deck + program,
                       rewrite the production deck's prefix_cache_capacity,
                       atomic program swap to BF, serve, verify
  deploy-soak          the post-deploy soak: WARM round (stage 'post-warm') then
                       REPEAT round (stage 'post-repeat') on the deployed
                       production model — the same two-round protocol; the gate
                       judges post-repeat with the same repeat rule
  rollback             converge to production (deck + program bbd1589a + ready
                       + 391); idempotent; a failed restore is the first line of
                       the report
  restore-check        the restore evidence (plan.json restore.checks)
  status-snap          one /v1/status + dmesg record

All paths are relative to this file's directory (on the box:
$HOME/apu-bfcache-20261205). Hard timeouts everywhere.
"""
from __future__ import annotations

import argparse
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
SOAKPROMPTS = os.path.join(HERE, "soakprompts.json")
PLAN = None
ARM_ORDER = ["B8", "BF16", "BF24", "BF32"]


def load_plan():
    global PLAN
    with open(os.path.join(HERE, "plan.json")) as fh:
        PLAN = json.load(fh)


def now_iso():
    return cb.now_utc()


def deadline_expired():
    dl = PLAN["deadlines_utc"]["graded"]
    now = now_iso()
    if now > dl:
        cb.record({"rec": "refusal", "why": "not-run: deadline", "deadline": dl,
                   "utc": now}, DATA)
        log("DEADLINE (%s) expired at %s — stopping graded work" % (dl, now))
        return True
    return False


def is_bf_arm(arm):
    return arm.startswith("BF")


def chat_text(model, prompt, max_tokens, sess, temperature=0.0, timeout=1800):
    """One streaming chat completion with full text capture (content + reasoning)
    and the raw usage object. Same capture contract as the previous windows:
    TTFT is the wall time on the service stream from request start to the first
    non-empty delta chunk; token/cache accounting comes from the server's usage."""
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
        return {"ok": True, "session": sess, "ttft_ms": round(1000 * ((first or t1) - t0), 1),
                "gen_s": round(t1 - (first or t1), 3), "chunks": n, "finish_reason": finish,
                "usage_raw": usage_raw, "wall_ms": round(1000 * (t1 - t0), 1),
                "content": "".join(content), "reasoning": "".join(reasoning)}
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


def live_check(arm, want_deck=None):
    """Fail-closed identity check before a graded send / deploy / soak: the live
    unit must be serving this arm's program AND deck (read back from the unit's
    own deck -> package -> program/llm.loom). want_deck overrides the arm's
    deck (the post-deploy soak runs on the production deck carrying BF)."""
    rb = cb.readback()
    spec = PLAN["arms"][arm]
    problems = []
    if rb["program_sha256"] != spec["program_sha256"]:
        problems.append("program %s != arm pin %s"
                        % (rb["program_sha256"][:12], spec["program_sha256"][:12]))
    want_deck = want_deck or cb.expand(spec["deck"])
    if rb["deck_path"] != want_deck:
        problems.append("deck %s != arm deck %s" % (rb["deck_path"], want_deck))
    if problems:
        cb.record({"rec": "refusal", "why": "live state mismatch", "arm": arm,
                   "problems": problems, "readback": rb, "utc": now_iso()}, DATA)
        raise SystemExit("FATAL: live state mismatch for arm %s: %s" % (arm, "; ".join(problems)))
    return rb


def status_fields():
    st = cb.http_json("/v1/status", timeout=20)
    reg = errs = None
    pools = (((st.get("server") or {}).get("resources") or {}).get("pools")) or []
    r = pools[0].get("memory", {}).get("retained", {}) if pools else {}
    for m in st.get("data", []):
        mm = m.get("loom") or {}
        reg = mm.get("registration")
        errs = (mm.get("compilation") or {}).get("errors")
    models = [(m.get("id"), (m.get("loom") or {}).get("registration")) for m in st.get("data", [])]
    return {"models": models, "registration": reg, "compile_errors": errs,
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


def phase_init(_args):
    cb.precommit_marker(DATA, "tools/c2/apu-bfcache-20261205")
    os.makedirs(DATA, exist_ok=True)
    bp = os.path.join(DATA, "baseline.json")
    if not os.path.exists(bp):
        b = {"utc": now_iso(), "epoch": int(time.time()), "dmesg": cb.dmesg_faults()}
        json.dump(b, open(bp, "w"), indent=1)
    cb.record({"rec": "init", "utc": now_iso()}, DATA)
    return 0


def _derive_deck(cap):
    """The BF cap<cap> deck: the BF cap0 deck with name + prefix_cache_capacity +
    notes changed. Returns the doc; the caller writes it on the box."""
    base = json.load(open(cb.expand(PLAN["bf_deck_base"]["deck"])))
    name = "inkling-apu-pool64-bf-cap%d" % cap
    d = json.loads(json.dumps(base))
    d["name"] = name
    d["definition"]["prefix_cache_capacity"] = cap
    d.setdefault("definition", {}).setdefault("options", {})["notes"] = (
        "strix-play deck for apu-bfcache-20261205 (tools/c2/apu-bfcache-20261205/PLAN.md): "
        "BF package (llm.loom 854354a3...) at prefix_cache_capacity %d GiB. Every other "
        "field identical to the production deck inkling-apu-pool64.json; verified by the "
        "stage phase." % cap)
    return d


def phase_stage(_args):
    """Generate the BF cap16/24/32 decks on the box and verify the drift bound."""
    prod_deck_path = cb.expand(PLAN["service"]["production_deck"])
    if cb.sha256_file(prod_deck_path) != PLAN["service"]["production_deck_sha256"]:
        raise SystemExit("FATAL: production deck sha drift before stage")
    prod_doc = json.load(open(prod_deck_path))
    rec = {"rec": "stage", "utc": now_iso(), "decks": {}, "problems": []}
    for arm in ("BF16", "BF24", "BF32"):
        spec = PLAN["arms"][arm]
        cap = spec["cache_gib"]
        doc = _derive_deck(cap)
        dpath = cb.expand(spec["deck"])
        # drift bound vs the production deck: only name/model.path/capacity/notes
        ref = json.loads(json.dumps(prod_doc))
        ref["name"] = doc["name"]
        ref["model"]["path"] = doc["model"]["path"]
        ref["definition"]["prefix_cache_capacity"] = doc["definition"]["prefix_cache_capacity"]
        ref["definition"]["options"] = doc["definition"].get("options")
        drift_ok = ref == doc
        model_path = cb.expand(doc["model"]["path"])
        ok_fields = {"name": doc["name"] == spec["model"],
                     "model_path": doc["model"]["path"] == model_path,
                     "model_path_exists": os.path.exists(model_path),
                     "model_path_absolute": doc["model"]["path"].startswith("/"),
                     "prefix_cache_capacity": doc["definition"]["prefix_cache_capacity"] == cap,
                     "rows": doc["definition"]["rows"] == 4,
                     "context_capacity": doc["definition"]["context_capacity"] == 196608,
                     "prefill_capacity": doc["definition"]["prefill_capacity"] == 4096,
                     "max_tokens": doc["definition"]["max_tokens"] == 16384,
                     "draft_depth": doc["definition"]["draft_depth"] == 0,
                     "drift_ok": drift_ok}
        if any(not v for v in ok_fields.values()):
            rec["problems"].append("%s: %s" % (arm, {k: v for k, v in ok_fields.items() if not v}))
        # write (atomic: tmp + replace); refuse to overwrite a deck that already exists
        if os.path.exists(dpath):
            rec["problems"].append("%s: deck %s already exists (stage is one-shot)" % (arm, dpath))
            continue
        tmp = dpath + ".tmp-%s" % uuid.uuid4().hex[:8]
        with open(tmp, "w") as fh:
            json.dump(doc, fh, indent=1)
            fh.write("\n")
        os.replace(tmp, dpath)
        rec["decks"][arm] = {"path": dpath, "sha256": cb.sha256_file(dpath), **ok_fields}
    cb.record(rec, DATA)
    for arm in ("BF16", "BF24", "BF32"):
        d = rec["decks"].get(arm)
        if d:
            log("stage %s: %s sha %s" % (arm, d["path"], d["sha256"][:16]))
    if rec["problems"]:
        raise SystemExit("STAGE FAILED: " + "; ".join(rec["problems"]))
    log("stage OK: three BF decks derived (single-variable vs the production deck)")
    return 0


def phase_preflight(_args):
    checks = {"host": os.uname().nodename,
              "units_active": cb.units_active(),
              "readyz": None,
              "readback": cb.readback(),
              "packages": {}, "soakprompts_sha": cb.sha256_file(SOAKPROMPTS),
              "dmesg": cb.dmesg_faults(), "utc": now_iso()}
    try:
        with urllib.request.urlopen(URL + "/readyz", timeout=5) as r:
            checks["readyz"] = r.status
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = str(exc)
    for arm in ("B8", "BF16", "BF24", "BF32"):
        spec = PLAN["arms"][arm]
        prog = cb.expand(spec["program"])
        pkg = os.path.dirname(os.path.dirname(prog))
        checks["packages"][arm] = {
            "program_sha256": cb.sha256_file(prog),
            "program_size": os.path.getsize(prog),
            "tokenizer_sha256": cb.sha256_file(os.path.join(pkg, "tokenizer.json")),
            "model_json_sha256": cb.sha256_file(os.path.join(pkg, "model.json"))}
    b, f = checks["packages"]["B8"], checks["packages"]["BF16"]
    checks["bf_single_variable"] = (b["tokenizer_sha256"] == f["tokenizer_sha256"]
                                    and b["model_json_sha256"] == f["model_json_sha256"])
    holders, main_pid = cb.device_holders()
    checks["device"] = {"holders": holders, "unit_main_pid": main_pid,
                        "only_unit": ([h["pid"] for h in holders] == [int(main_pid)] if main_pid else False)}
    st = cb.http_json("/v1/status", timeout=20)
    checks["live_registration"] = checks["live_compile_errors"] = None
    for m in st.get("data", []):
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
    if rb["program_sha256"] != PLAN["service"]["production_program_sha256"]:
        problems.append("production not live at the B pin (sha %s)" % rb["program_sha256"][:12])
    if rb["deck_path"] != cb.expand(PLAN["service"]["production_deck"]):
        problems.append("live deck is not the production deck: %s" % rb["deck_path"])
    if rb["memory_bytes"] != "64gib":
        problems.append("memory_bytes != 64gib")
    if checks["live_registration"] != "ready" or checks["live_compile_errors"] != 0:
        problems.append("live model registration=%r errors=%r"
                        % (checks["live_registration"], checks["live_compile_errors"]))
    for arm in ("B8", "BF16", "BF24", "BF32"):
        pa = checks["packages"][arm]
        if pa["program_sha256"] != PLAN["arms"][arm]["program_sha256"]:
            problems.append("%s program sha %s != pin" % (arm, pa["program_sha256"][:12]))
        if pa["program_size"] != PLAN["arms"][arm]["program_size"]:
            problems.append("%s program size %s != pin" % (arm, pa["program_size"]))
    if not checks["bf_single_variable"]:
        problems.append("BF package not single-variable vs B (tokenizer/model.json drift)")
    if checks["soakprompts_sha"] != PLAN["rounds"]["prompts"]["file_sha256"]:
        problems.append("soakprompts.json sha drift")
    if not checks["device"]["only_unit"]:
        problems.append("device held by more than the unit's MainPID")
    if problems:
        cb.record({"rec": "preflight_failed", "problems": problems, "utc": now_iso()}, DATA)
        raise SystemExit("PREFLIGHT FAILED: " + "; ".join(problems))
    log("preflight PASS (dmesg baseline %s)" % checks["dmesg"])
    return 0


def phase_serve(args):
    arm = args.arm
    spec = PLAN["arms"][arm]
    deck = cb.expand(spec["deck"])
    mem = PLAN["service"]["memory_bytes"]
    cb.stop_guard()
    label = "bfcache-%s" % arm
    log("serve %s: serve_deck.sh %s %s %s %s" % (arm, deck, spec["model"], mem, label))
    t0 = time.time()
    r = subprocess.run(["bash", SERVE_DECK_SH, deck, spec["model"], mem, label],
                       capture_output=True, text=True, timeout=PLAN["rounds"]["timeouts_s"]["serve"])
    out = (r.stdout + r.stderr).strip()
    ok = r.returncode == 0 and "OK:" in out
    rb = cb.readback()
    snap = status_fields()
    rec = {"rec": "swap", "arm": arm, "utc": now_iso(), "deck": deck,
           "deck_sha256": cb.sha256_file(deck), "model": spec["model"],
           "cache_gib": spec["cache_gib"], "rc": r.returncode,
           "duration_s": round(time.time() - t0, 1), "tail": out[-2000:], "ok": ok,
           "post_readback": rb["program_sha256"],
           "post_pool": snap["pool"], "post_registration": snap["registration"],
           "post_compile_errors": snap["compile_errors"]}
    cb.record(rec, DATA)
    log("serve %s: rc=%d ok=%r (%.0fs)\n%s" % (arm, r.returncode, ok, time.time() - t0, out[-800:]))
    if not ok:
        # serve_deck.sh already reverted to the previous units on its own failure
        return 1
    if rb["program_sha256"] != spec["program_sha256"]:
        cb.record({"rec": "swap_bad_readback", "arm": arm, "live": rb["program_sha256"],
                   "utc": now_iso()}, DATA)
        raise SystemExit("FATAL: post-serve readback %s != expected %s"
                         % (rb["program_sha256"][:12], spec["program_sha256"][:12]))
    log("post-serve readback sha OK (%s); pool committed=%s reg=%s"
        % (rb["program_sha256"][:12], snap["pool"].get("committed_bytes"), snap["registration"]))
    return 0


def _soak_rows(arm, stage, want_deck=None):
    """Fire the four 192K rows concurrently on the arm's served model. Returns
    (ok, results, snap). The model id is the arm's deck name — the test decks
    serve different model ids than production (the post-deploy soak uses the
    production model on the production deck carrying BF)."""
    doc = json.load(open(SOAKPROMPTS))
    prompts = {p["key"]: p for p in doc["prompts"]}
    keys = PLAN["rounds"]["prompts"]["rows"]
    if sorted(prompts) != sorted(keys):
        raise SystemExit("FATAL: soakprompts keys %s != plan %s" % (sorted(prompts), keys))
    p = PLAN["rounds"]["params"]
    timeout = PLAN["rounds"]["timeouts_s"][{"warm": "warm_row", "repeat": "repeat_row",
                                             "post-warm": "warm_row",
                                             "post-repeat": "repeat_row"}[stage]]
    model = PLAN["arms"][arm]["model"] if stage in ("warm", "repeat") else PLAN["service"]["production_model"]
    live = live_check(arm, want_deck=want_deck)
    results = {}
    t0 = time.time()

    def fire(key):
        sp = prompts[key]
        if cb.sha256_text(sp["text"]) != sp["sha256"]:
            raise SystemExit("FATAL: soak prompt sha drift at %s.%s" % (stage, key))
        res = None
        for attempt in (1, 2):
            sess = "bfcache-%s-%s-%s" % (arm, stage, uuid.uuid4().hex[:8])
            res = chat_text(model, sp["text"], p["max_tokens"], sess,
                            temperature=p["temperature"], timeout=timeout)
            uf = usage_fields(res["usage_raw"])
            rec = {"rec": "soak-row", "stage": stage, "arm": arm, "model": model,
                   "max_tokens": p["max_tokens"], "key": key, "seed": sp["seed"],
                   "attempt": attempt, "utc": now_iso(), "session": sess,
                   "live_sha256": live["program_sha256"],
                   "live_deck": live["deck_path"],
                   "prompt_sha256": cb.sha256_text(sp["text"])}
            rec.update(res)
            rec.update(uf)
            rec["content_sha256"] = cb.sha256_text(res["content"])
            cb.record(rec, DATA)
            if res["ok"]:
                break
            time.sleep(10)
        results[key] = res

    threads = [threading.Thread(target=fire, args=(k,)) for k in keys]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout + 300)
    wall = round(time.time() - t0, 1)
    for k in keys:
        if k not in results:
            cb.record({"rec": "soak-row", "stage": stage, "arm": arm, "key": k,
                       "ok": False, "error": "thread did not return within timeout",
                       "utc": now_iso()}, DATA)
    snap = status_fields()
    snap["dmesg"] = cb.dmesg_faults()
    cb.record({"rec": "soak-snap", "stage": stage, "arm": arm, "utc": now_iso(),
               "wall_s": wall, **snap}, DATA)
    ok = all(results.get(k) is not None and results[k].get("ok") for k in keys)
    log("soak %s %s: ok=%s wall=%.0fs pool committed=%s cached=%s reg=%s"
        % (arm, stage, ok, wall,
           ((snap.get("pool") or {}).get("committed_bytes")),
           ((snap.get("pool") or {}).get("cached_bytes")), snap.get("registration")))
    return ok, results, snap


def phase_round(args):
    if deadline_expired():
        return 1
    arm = args.arm
    stage = args.stage
    ok, _results, _snap = _soak_rows(arm, stage)
    return 0 if ok else 1


def phase_probe391(args):
    arm = args.arm
    model = PLAN["arms"][arm]["model"]
    live = live_check(arm)
    try:
        content = cb.probe_391(model, timeout=600)
    except Exception as exc:  # noqa: BLE001
        content = "ERROR: %s" % str(exc)[:200]
    has = content is not None and "391" in content
    cb.record({"rec": "probe-391", "arm": arm, "stage": "after-repeat",
               "model": model, "utc": now_iso(), "live_sha256": live["program_sha256"],
               "content": content, "has_391": has}, DATA)
    log("probe-391 %s: has=%r content=%r" % (arm, has, (content or "")[:80]))
    return 0 if has else 1


def _wait_ready(timeout_s):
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
                return True, round(time.time() - t0, 1)
    return False, round(time.time() - t0, 1)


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


def _verify_live(want_arm, label, want_deck):
    """Full live verification (plan.json restore.checks + deploy additions)."""
    spec = PLAN["arms"][want_arm]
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
    ok = (rb["program_sha256"] == spec["program_sha256"]
          and rb["deck_path"] == want_deck
          and reg == "ready" and errs == 0 and readyz == 200
          and model_listed and models_ok
          and cb.units_active() == ["active", "active"]
          and ([h["pid"] for h in holders] == [int(main_pid)] if main_pid else False)
          and content is not None and "391" in content)
    rec = {"rec": "verify-live", "label": label, "arm": want_arm, "utc": now_iso(),
           "program_sha256": rb["program_sha256"],
           "program_sha_ok": rb["program_sha256"] == spec["program_sha256"],
           "deck_path": rb["deck_path"], "registration": reg, "compile_errors": errs,
           "readyz": readyz, "model_in_status": model_listed,
           "model_in_v1_models": models_ok, "units_active": cb.units_active(),
           "device_only_unit": ([h["pid"] for h in holders] == [int(main_pid)] if main_pid else False),
           "has_391": content is not None and "391" in content, "ok": ok}
    cb.record(rec, DATA)
    log("verify-live %s (%s): %s" % (label, rb["program_sha256"][:12], "PASS" if ok else "FAIL"))
    return ok


def _prod_paths():
    prod_deck = cb.expand(PLAN["service"]["production_deck"])
    deck_doc = json.load(open(prod_deck))
    model_json = cb.expand(deck_doc["model"]["path"])
    prod_prog = os.path.join(os.path.dirname(model_json), "program", "llm.loom")
    return prod_deck, prod_prog


def phase_deploy(args):
    """In-place production deploy of the passing BF arm at the passing cache size
    (PLAN.md Deploy): backup deck + program, rewrite the production deck's
    prefix_cache_capacity, atomic program swap, serve, verify."""
    if deadline_expired():
        return 1
    cap = args.cap
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    prod_deck, prod_prog = _prod_paths()
    bf_prog = cb.expand(PLAN["arms"]["BF16"]["program"])
    want_b = PLAN["service"]["production_program_sha256"]
    want_bf = PLAN["arms"]["BF16"]["program_sha256"]
    rec = {"rec": "deploy", "utc": now_iso(), "ts": ts, "cap": cap, "backup_deck": None,
           "backup_program": None, "steps": []}

    def step(name, ok, detail=""):
        rec["steps"].append({"step": name, "ok": ok, "detail": detail[:400]})
        log("deploy: %s %s %s" % (name, "OK" if ok else "FAIL", detail[:200]))
        return ok

    try:
        if cb.sha256_file(prod_prog) != want_b:
            step("preflight-prod-sha", False, "production program sha not the B pin")
            raise SystemExit("FATAL: production program %s != B pin"
                             % (cb.sha256_file(prod_prog)[:12],))
        step("preflight-prod-sha", True, want_b[:16])
        if cb.sha256_file(prod_deck) != PLAN["service"]["production_deck_sha256"]:
            step("preflight-prod-deck", False, "production deck sha drift")
            raise SystemExit("FATAL: production deck sha drift")
        step("preflight-prod-deck", True, PLAN["service"]["production_deck_sha256"][:16])
        backup_deck = "%s.pre-bfcache.%s" % (prod_deck, ts)
        backup_prog = "%s.pre-bfcache.%s" % (prod_prog, ts)
        for bak in (backup_deck, backup_prog):
            if os.path.exists(bak) or os.path.exists(bak + ".sha256"):
                step("backup", False, "backup name exists: %s" % bak)
                raise SystemExit("FATAL: backup name exists")
        subprocess.run(["cp", "-p", prod_deck, backup_deck], check=True)
        subprocess.run(["cp", "-p", prod_prog, backup_prog], check=True)
        with open(backup_deck + ".sha256", "w") as fh:
            fh.write("%s  %s\n" % (PLAN["service"]["production_deck_sha256"], os.path.basename(backup_deck)))
        with open(backup_prog + ".sha256", "w") as fh:
            fh.write("%s  %s\n" % (want_b, os.path.basename(backup_prog)))
        if cb.sha256_file(backup_deck) != PLAN["service"]["production_deck_sha256"] \
                or cb.sha256_file(backup_prog) != want_b:
            step("backup-verify", False, "backup sha mismatch")
            raise SystemExit("FATAL: backup sha mismatch")
        step("backup-verify", True, "deck + program backups verified")
        rec["backup_deck"], rec["backup_program"] = backup_deck, backup_prog
        # the new production deck: prefix_cache_capacity 8 -> cap; the notes are
        # updated to say so (descriptive field); nothing else changes
        deck_doc = json.load(open(prod_deck))
        new_deck = json.loads(json.dumps(deck_doc))
        new_deck["definition"]["prefix_cache_capacity"] = cap
        old_notes = (new_deck.get("definition", {}).get("options", {}) or {}).get("notes", "")
        new_deck.setdefault("definition", {}).setdefault("options", {})["notes"] = (
            old_notes + " 2026-12-05 (tools/c2/apu-bfcache-20261205): prefix_cache_capacity "
            "raised 8 -> %d for the BF program 854354a3 (repeat-round rule PASS at cap %d); "
            "all other fields unchanged." % (cap, cap))
        ref = json.loads(json.dumps(deck_doc))
        ref["definition"]["prefix_cache_capacity"] = cap
        ref["definition"]["options"] = new_deck["definition"]["options"]
        if ref != new_deck:
            step("new-deck-build", False, "new deck differs from production beyond capacity + notes")
            raise SystemExit("FATAL: new deck build drifted")
        tmp = prod_deck + ".new"
        with open(tmp, "w") as fh:
            json.dump(new_deck, fh, indent=1)
            fh.write("\n")
        os.replace(tmp, prod_deck)
        rec["new_deck_sha256"] = cb.sha256_file(prod_deck)
        step("new-deck-write", True, "production deck now cap %d (sha %s)"
             % (cap, rec["new_deck_sha256"][:16]))
        if cb.sha256_file(bf_prog) != want_bf or os.path.getsize(bf_prog) != PLAN["arms"]["BF16"]["program_size"]:
            step("stage-src", False, "BF source program sha/size mismatch")
            raise SystemExit("FATAL: BF source program not 854354a3")
        new = prod_prog + ".new"
        subprocess.run(["cp", "-p", bf_prog, new], check=True)
        if cb.sha256_file(new) != want_bf:
            step("stage-new-verify", False, ".new sha != BF pin")
            os.unlink(new)
            raise SystemExit("FATAL: .new sha mismatch")
        step("stage-new-verify", True, "llm.loom.new sha == BF pin %s" % want_bf[:16])
        os.replace(new, prod_prog)
        step("mv-atomic", True, "llm.loom now carries arm BF")
        cb.stop_guard()
        r = subprocess.run(["bash", SERVE_DECK_SH, prod_deck,
                            PLAN["service"]["production_model"],
                            PLAN["service"]["memory_bytes"], "bfcache-proddeck"],
                           capture_output=True, text=True,
                           timeout=PLAN["rounds"]["timeouts_s"]["serve"])
        out = (r.stdout + r.stderr).strip()
        step("serve-prod-deck", r.returncode == 0 and "OK:" in out, out[-400:])
        if r.returncode != 0:
            raise SystemExit("FATAL: production deck serve failed")
        ok, waited = _wait_ready(PLAN["rounds"]["timeouts_s"]["wait_ready"])
        step("wait-ready", ok, "t=%ss" % waited)
        if not ok:
            raise SystemExit("FATAL: registration not ready")
        _restart_guard()
        step("restart-guard", True, "")
        ok = _verify_live("BF16", "deploy", want_deck=prod_deck)
        step("verify", ok, "readback sha %s via production deck->package" % want_bf[:16])
        if not ok:
            raise SystemExit("FATAL: deploy verification failed")
        rec["ok"] = True
        cb.record(rec, DATA)
        log("DEPLOY OK: production now serves arm BF at cap %d" % cap)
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


def phase_deploy_soak(_args):
    """The pre-registered post-deploy soak: the same two-round protocol on the
    deployed production model — WARM (stage 'post-warm') then REPEAT (stage
    'post-repeat'). The deploy's serve restart left the pool fresh."""
    if deadline_expired():
        return 1
    prod_deck, _ = _prod_paths()
    ok1, _r1, _s1 = _soak_rows("BF16", "post-warm", want_deck=prod_deck)
    if not ok1:
        return 1
    ok2, _r2, _s2 = _soak_rows("BF16", "post-repeat", want_deck=prod_deck)
    return 0 if ok2 else 1


def phase_rollback(_args):
    """Converge to production: program bbd1589a + the original production deck
    (cap 8) live + ready + 391. Idempotent. A failed restore is the first line
    of the report."""
    import glob
    ts = now_iso()
    prod_deck, prod_prog = _prod_paths()
    want_b = PLAN["service"]["production_program_sha256"]
    rec = {"rec": "rollback", "utc": ts, "steps": []}

    def step(name, ok, detail=""):
        rec["steps"].append({"step": name, "ok": ok, "detail": detail[:400]})
        log("rollback: %s %s %s" % (name, "OK" if ok else "FAIL", detail[:200]))
        return ok

    try:
        # 1) restore the program if it is not at the B pin
        if cb.sha256_file(prod_prog) != want_b:
            cands = sorted(glob.glob(prod_prog + ".pre-bfcache.*"))
            cands = [c for c in cands if not c.endswith(".sha256")]
            backup = None
            for c in cands:
                if os.path.exists(c + ".sha256") and cb.sha256_file(c) == want_b:
                    backup = c
            if backup is None:
                step("restore-program", False, "no verified backup of the B program found")
                raise SystemExit("FATAL: cannot restore: no verified B-program backup")
            os.replace(backup, prod_prog)
            step("restore-program", True, "restored %s (sha verified)" % os.path.basename(backup))
        else:
            step("restore-program", True, "production program already at B pin")
        # 2) restore the production deck if it is not at the original sha
        if cb.sha256_file(prod_deck) != PLAN["service"]["production_deck_sha256"]:
            cands = sorted(glob.glob(prod_deck + ".pre-bfcache.*"))
            cands = [c for c in cands if not c.endswith(".sha256")]
            backup = None
            for c in cands:
                if cb.sha256_file(c) == PLAN["service"]["production_deck_sha256"]:
                    backup = c
            if backup is None:
                step("restore-deck", False, "no verified backup of the production deck found")
                raise SystemExit("FATAL: cannot restore: no verified production-deck backup")
            os.replace(backup, prod_deck)
            step("restore-deck", True, "restored %s (sha verified)" % os.path.basename(backup))
        else:
            step("restore-deck", True, "production deck already at original sha")
        # 3) serve the production deck (restart -> cold pool), wait, guard, verify
        rb = cb.readback()
        if rb["deck_path"] != prod_deck:
            cb.stop_guard()
            r = subprocess.run(["bash", SERVE_DECK_SH, prod_deck,
                                PLAN["service"]["production_model"],
                                PLAN["service"]["memory_bytes"], "bfcache-rollback"],
                               capture_output=True, text=True,
                               timeout=PLAN["rounds"]["timeouts_s"]["serve"])
            out = (r.stdout + r.stderr).strip()
            step("serve-prod-deck", r.returncode == 0 and "OK:" in out, out[-400:])
            if r.returncode != 0:
                raise SystemExit("FATAL: production deck serve failed during rollback")
        else:
            _restart_serve()
            step("serve-prod-deck", True, "deck already production; restarted the unit")
        ok, waited = _wait_ready(PLAN["rounds"]["timeouts_s"]["wait_ready"])
        step("wait-ready", ok, "t=%ss" % waited)
        if not ok:
            raise SystemExit("FATAL: registration not ready after restart")
        _restart_guard()
        step("restart-guard", True, "")
        ok = _verify_live("B8", "rollback", want_deck=prod_deck)
        step("verify", ok, "")
        if not ok:
            raise SystemExit("FATAL: rollback verification failed")
        rec["ok"] = True
        _write_state("ROLLBACK" if _deploy_attempted() else "NO-DEPLOY", detail=ts)
        cb.record(rec, DATA)
        log("ROLLBACK OK: production restored and verified at %s" % want_b[:12])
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
    return any(r.get("rec") == "deploy" for r in cb.load_records(DATA))


def _write_state(decision, detail=""):
    p = os.path.join(DATA, "state.json")
    doc = {"final": True, "decision": decision, "utc": now_iso(), "detail": detail}
    json.dump(doc, open(p, "w"), indent=1)
    log("state: final=%s" % decision)


def phase_restore_check(_args):
    prod_deck, _ = _prod_paths()
    ok = _verify_live("B8", "restore-check", want_deck=prod_deck)
    return 0 if ok else 1


def phase_status_snap(_args):
    snap = status_fields()
    snap["dmesg"] = cb.dmesg_faults()
    cb.record({"rec": "status-snap", "utc": now_iso(), **snap}, DATA)
    print(json.dumps(snap, indent=1))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="phase")
    sub.add_parser("init")
    sub.add_parser("stage")
    sub.add_parser("preflight")
    p = sub.add_parser("serve")
    p.add_argument("--arm", required=True, choices=ARM_ORDER)
    p = sub.add_parser("round")
    p.add_argument("--arm", required=True, choices=ARM_ORDER)
    p.add_argument("--stage", required=True, choices=["warm", "repeat"])
    p = sub.add_parser("probe-391")
    p.add_argument("--arm", required=True, choices=ARM_ORDER)
    p = sub.add_parser("deploy")
    p.add_argument("--cap", required=True, type=int, choices=[16, 24, 32])
    sub.add_parser("deploy-soak")
    sub.add_parser("rollback")
    sub.add_parser("restore-check")
    sub.add_parser("status-snap")
    args = ap.parse_args()
    load_plan()
    if not args.phase:
        ap.print_help()
        return 2
    return {"init": phase_init, "stage": phase_stage, "preflight": phase_preflight,
            "serve": phase_serve, "round": phase_round, "probe-391": phase_probe391,
            "deploy": phase_deploy, "deploy-soak": phase_deploy_soak,
            "rollback": phase_rollback, "restore-check": phase_restore_check,
            "status-snap": phase_status_snap}[args.phase](args)


if __name__ == "__main__":
    sys.exit(main())
