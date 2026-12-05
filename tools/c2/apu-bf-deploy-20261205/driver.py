#!/usr/bin/env python3
"""driver.py — arm-BF deploy window for apu-bf-deploy-20261205 on strix-play.

Executes the pre-registered plan (PLAN.md + plan.json, committed before the first
graded request): the far plan's deciding measurement (single-row 126k TTFT, cap0
decks, max_tokens 4, two warm rounds plus three position-aligned pairs) with arms
re-based to B vs BF, the content check added by the task (after each graded request
the answer at 2k and 32k must equal B's, budget 1024, stop only), the in-place
production deploy of BF (backup + sha256 sidecar + atomic .new/mv) on gate pass,
the advisory 68k prefix-cache extcheck, and the two-round 4x192K soak. The gate
(gate.py) is the only interpreter.

Phases:
  init               precommit marker -> data/plan_commit.json + baseline.json
  stage              work/stage_artifacts.py (BF package single-variable vs B;
                     both cap0 decks) + record
  preflight          fail-closed box state checks (host, units, production live at
                     bbd1589a, packages, decks, prompt pins, device, dmesg baseline)
  serve --what B|BF  serve_deck.sh on the arm's cap0 deck (64gib); post-serve
                     readback sha + pool baseline snapshot
  cap0-smoke         on the served B cap0 deck: one 391 probe with usage; require
                     391 + cached_tokens == 0 (the cap0 deck is new on this box)
  ref-capture        on arm B (cap0): the 2k/32k answerable prompts at budget 1024,
                     T=0 -> data/refcontent.json (the content reference)
  round --arm B|BF --pos 1..5
                     one 126k TTFT round (max_tokens 4, T=1.0); live-sha +
                     pool-baseline fail-closed before the send
  content --arm B|BF --pos 3..5
                     the 2k/32k answerable checks after a graded round (budget 1024,
                     T=0) vs the B reference
  deploy             in-place swap of the production package's program/llm.loom to
                     BF: backup + sidecar + cp .new + sha-verify + mv -f, serve the
                     production deck, verify (readback 854354a3, /v1/models, 391,
                     units, device)
  extcheck           (advisory) 68k prefix request, then the full 126k prompt at
                     budget 1024 T=0; cached band + 391
  rollback           converge to production (deck + program bbd1589a + ready + 391);
                     idempotent; records the restore-check
  soak --stage warm|r1|r2
                     the four 191,996-token soak prompts, 4 concurrent rows;
                     /v1/status snapshot after every stage, dmesg before/after
  probe-391 [--stage after-r2]  recorded 391 probe
  status-snap        one /v1/status + dmesg record
  restore-check      the restore evidence (plan.json restore.checks)

All paths are relative to this file's directory (on the box:
$HOME/apu-bf-deploy-20261205). Hard timeouts everywhere; a failed restore is the
first line of the report.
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
PROMPT126 = os.path.join(HERE, "prompt-126k.json")
STAGE_SH = os.path.join(HERE, "work", "stage_artifacts.py")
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


def prompt126_doc():
    doc = json.load(open(PROMPT126))
    if doc["prompt"]["sha256"] != PLAN["measure"]["prompt"]["text_sha256"] \
            or doc["prefix68"]["sha256"] != PLAN["deploy"]["extcheck"]["prefix68"]["text_sha256"]:
        raise SystemExit("FATAL: prompt-126k.json does not carry the pinned fixture shas")
    return doc


def depth_spec(name):
    for d in PLAN["content"]["depths"]:
        if d["name"] == name:
            return d
    raise SystemExit("FATAL: no depth %s in plan.json" % name)


def answerable(depth):
    spec = depth_spec(depth)
    doc = json.load(open(L2PROMPTS))
    for r in doc["depths"][depth]:
        if r["key"] == "a":
            if r["sha256"] != spec["text_sha256"]:
                raise SystemExit("FATAL: l2prompts answerable %s sha drift" % depth)
            return r["text"]
    raise SystemExit("FATAL: no answerable key in l2prompts %s" % depth)


def chat_text(model, prompt, max_tokens, sess, temperature=0.0, timeout=1800):
    """One streaming chat completion with full text capture (content + reasoning)
    and the raw usage object. (Same capture contract as the spanl1/bisect windows.)"""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True},
            "top_p": PLAN["measure"]["params"]["top_p"],
            "top_k": PLAN["measure"]["params"]["top_k"],
            "min_p": PLAN["measure"]["params"]["min_p"]}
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


def pool_baseline(arm):
    """The post-serve pool committed bytes from the arm's latest swap record."""
    recs = cb.load_records(DATA)
    for r in reversed(recs):
        if r.get("rec") == "swap" and r.get("what") == arm and r.get("ok") \
                and (r.get("post_pool") or {}).get("committed_bytes") is not None:
            return r["post_pool"]["committed_bytes"]
    return None


def pool_check(arm, pos):
    """The position-alignment rule: the pool before a graded round must be within
    +/-5 % of the post-serve baseline (fresh pool; no leaked allocation)."""
    base = pool_baseline(arm)
    cur = status_fields()["pool"].get("committed_bytes")
    if base is None or cur is None:
        cb.record({"rec": "refusal", "why": "pool baseline unavailable", "arm": arm,
                   "pos": pos, "baseline": base, "current": cur, "utc": now_iso()}, DATA)
        raise SystemExit("FATAL: pool baseline check unavailable for arm %s pos %s" % (arm, pos))
    ok = abs(cur - base) <= 0.05 * base
    cb.record({"rec": "pool-check", "arm": arm, "pos": pos, "baseline": base,
               "current": cur, "ok": ok, "utc": now_iso()}, DATA)
    if not ok:
        raise SystemExit("FATAL: pool committed %s not within 5 %% of post-serve baseline %s"
                         % (cur, base))
    return cur


def phase_init(_args):
    cb.precommit_marker(DATA, "tools/c2/apu-bf-deploy-20261205")
    os.makedirs(DATA, exist_ok=True)
    bp = os.path.join(DATA, "baseline.json")
    if not os.path.exists(bp):
        b = {"utc": now_iso(), "epoch": int(time.time()), "dmesg": cb.dmesg_faults(),
             "journal_since_epoch": cb.journal_errors(int(time.time()))}
        json.dump(b, open(bp, "w"), indent=1)
    cb.record({"rec": "init", "utc": now_iso()}, DATA)
    return 0


def phase_stage(_args):
    if not os.path.exists(STAGE_SH):
        raise SystemExit("stage_artifacts.py missing at %s" % STAGE_SH)
    r = subprocess.run([sys.executable, STAGE_SH], capture_output=True, text=True, timeout=900)
    out = (r.stdout + r.stderr).strip()
    rec = {"rec": "stage", "rc": r.returncode, "out": out[-4000:], "utc": now_iso(),
           "ok": r.returncode == 0 and out.startswith("stage OK")}
    cb.record(rec, DATA)
    print(out[-1500:])
    if not rec["ok"]:
        raise SystemExit("FATAL: staging failed")
    return 0


def phase_preflight(_args):
    plan = PLAN
    checks = {"host": os.uname().nodename,
              "units_active": cb.units_active(),
              "readyz": None, "mem_available_kb": None,
              "readback": cb.readback(),
              "packages": {}, "l2prompts_sha": cb.sha256_file(L2PROMPTS),
              "soakprompts_sha": cb.sha256_file(SOAKPROMPTS),
              "prompt126_sha": cb.sha256_file(PROMPT126),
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
    base_deck = cb.expand(plan["cap0_deck_base"]["deck"])
    checks["cap0_deck_base_sha"] = cb.sha256_file(base_deck)
    for arm, spec in plan["arms"].items():
        d = cb.expand(spec["deck"])
        doc = json.load(open(d))
        base_doc = json.load(open(base_deck))
        # the only allowed drift: name, model.path, prefix_cache_capacity
        b2 = json.loads(json.dumps(base_doc))
        b2["name"] = doc["name"]
        b2["model"]["path"] = doc["model"]["path"]
        b2["definition"]["prefix_cache_capacity"] = doc["definition"]["prefix_cache_capacity"]
        checks["decks"][arm] = {"path": d, "sha256": cb.sha256_file(d),
                                "model_path": doc["model"]["path"],
                                "model_path_exists": os.path.exists(cb.expand(doc["model"]["path"])),
                                "name": doc["name"],
                                "draft_depth": (doc.get("definition") or {}).get("draft_depth"),
                                "rows": (doc.get("definition") or {}).get("rows"),
                                "context_capacity": (doc.get("definition") or {}).get("context_capacity"),
                                "prefix_cache_capacity": (doc.get("definition") or {}).get("prefix_cache_capacity"),
                                "field_drift_only_allowed": b2 == doc}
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
        problems.append("production not live at the B pin (sha %s)" % rb["program_sha256"][:12])
    if rb["deck_path"] != cb.expand(plan["service"]["production_deck"]):
        problems.append("live deck is not the production deck: %s" % rb["deck_path"])
    if rb["memory_bytes"] != "64gib":
        problems.append("memory_bytes != 64gib")
    if rb["execstart_has_device_profiling"]:
        problems.append("device_profiling in ExecStart")
    if checks["live_registration"] != "ready" or checks["live_compile_errors"] != 0:
        problems.append("live model registration=%r errors=%r"
                        % (checks["live_registration"], checks["live_compile_errors"]))
    for arm in ("B", "BF"):
        pa = checks["packages"][arm]
        if pa["program_sha256"] != plan["arms"][arm]["program_sha256"]:
            problems.append("%s program sha %s != pin" % (arm, pa["program_sha256"][:12]))
        if pa["program_size"] != plan["arms"][arm]["program_size"]:
            problems.append("%s program size %s != pin" % (arm, pa["program_size"]))
    if checks["packages"]["B"]["tokenizer_sha256"] != checks["packages"]["BF"]["tokenizer_sha256"] \
            or checks["packages"]["B"]["model_json_sha256"] != checks["packages"]["BF"]["model_json_sha256"] \
            or checks["packages"]["B"]["storage_sha256"] != checks["packages"]["BF"]["storage_sha256"]:
        problems.append("BF package is not single-variable vs B (tokenizer/model.json/storage drift)")
    if checks["l2prompts_sha"] != plan["content"]["prompts_sha256"]:
        problems.append("l2prompts.json sha drift")
    if checks["soakprompts_sha"] != plan["soak"]["prompts_sha256"]:
        problems.append("soakprompts.json sha drift")
    if checks["prompt126_sha"] != plan["measure"]["prompt"]["file_sha256"]:
        problems.append("prompt-126k.json sha drift")
    if checks["cap0_deck_base_sha"] != plan["cap0_deck_base"]["deck_sha256"]:
        problems.append("cap0 base deck (spanl1lds) sha drift")
    for arm, d in checks["decks"].items():
        if not d["model_path_exists"]:
            problems.append("arm %s deck model.path missing" % arm)
        if not d["model_path"].startswith("/"):
            problems.append("arm %s deck model.path not absolute" % arm)
        if d["draft_depth"] != 0 or d["rows"] != 4 or d["context_capacity"] != 196608:
            problems.append("arm %s deck capacity fields drifted" % arm)
        if d["prefix_cache_capacity"] != 0:
            problems.append("arm %s deck prefix_cache_capacity %r != 0" % (arm, d["prefix_cache_capacity"]))
        if d["name"] != plan["arms"][arm]["model"]:
            problems.append("arm %s deck name %r != model id" % (arm, d["name"]))
        if not d["field_drift_only_allowed"]:
            problems.append("arm %s cap0 deck has field drift beyond name/model.path/prefix_cache_capacity" % arm)
    if not checks["device"]["only_unit"]:
        problems.append("device held by more than the unit's MainPID")
    if problems:
        cb.record({"rec": "preflight_failed", "problems": problems, "utc": now_iso()}, DATA)
        raise SystemExit("PREFLIGHT FAILED: " + "; ".join(problems))
    log("preflight PASS (dmesg baseline %s)" % checks["dmesg"])
    return 0


def phase_serve(args):
    what = args.what
    arm = PLAN["arms"][what]
    deck = cb.expand(arm["deck"])
    mem = PLAN["service"]["memory_bytes"]
    if not os.path.exists(SERVE_DECK_SH):
        raise SystemExit("serve_deck.sh missing at %s" % SERVE_DECK_SH)
    cb.stop_guard()
    log("serve %s: serve_deck.sh %s %s %s bfdeploy-%s" % (what, deck, arm["model"], mem, what))
    t0 = time.time()
    r = subprocess.run(["bash", SERVE_DECK_SH, deck, arm["model"], mem, "bfdeploy-%s" % what],
                       capture_output=True, text=True, timeout=2400)
    out = (r.stdout + r.stderr).strip()
    ok = r.returncode == 0 and "OK:" in out
    rb = cb.readback()
    snap = status_fields()
    rec = {"rec": "swap", "what": what, "utc": now_iso(), "deck": deck,
           "deck_sha256": cb.sha256_file(deck), "model": arm["model"],
           "rc": r.returncode, "duration_s": round(time.time() - t0, 1),
           "tail": out[-2000:], "ok": ok,
           "post_readback": rb["program_sha256"],
           "post_pool": snap["pool"], "post_registration": snap["registration"],
           "post_compile_errors": snap["compile_errors"]}
    cb.record(rec, DATA)
    log("serve %s: rc=%d ok=%r (%.0fs)\n%s" % (what, r.returncode, ok, time.time() - t0, out[-800:]))
    if not ok:
        return 1
    if rb["program_sha256"] != PLAN["arms"][what]["program_sha256"]:
        cb.record({"rec": "swap_bad_readback", "what": what, "live": rb["program_sha256"],
                   "utc": now_iso()}, DATA)
        raise SystemExit("FATAL: post-serve readback %s != expected %s"
                         % (rb["program_sha256"][:12], PLAN["arms"][what]["program_sha256"][:12]))
    log("post-serve readback sha OK (%s); pool committed=%s" % (rb["program_sha256"][:12],
                                                                snap["pool"].get("committed_bytes")))
    return 0


def phase_cap0_smoke(_args):
    """The cap0 deck is a new configuration on this box: prove it serves before any
    graded round. One 391 request with usage; require 391 + cached_tokens == 0."""
    rb = cb.readback()
    if rb["program_sha256"] != PLAN["arms"]["B"]["program_sha256"]:
        raise SystemExit("FATAL: cap0 smoke requires the B cap0 deck live")
    body = {"model": PLAN["arms"]["B"]["model"],
            "messages": [{"role": "user", "content": "What is 17 x 23? Reply with only the number."}],
            "max_tokens": 64, "temperature": 0.0, "stream": False}
    d = cb.http_json("/v1/chat/completions", body, timeout=600)
    content = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    u = d.get("usage") or {}
    cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
    ok = "391" in content and cached == 0
    cb.record({"rec": "cap0-smoke", "ok": ok, "has_391": "391" in content,
               "cached_tokens": cached, "prompt_tokens": u.get("prompt_tokens"),
               "content": content, "live_sha256": rb["program_sha256"],
               "utc": now_iso()}, DATA)
    log("cap0 smoke: 391=%r cached=%r" % ("391" in content, cached))
    return 0 if ok else 1


def _capture(arm, text, tag, deadline_key, extra):
    """One T=0 budget-1024 content capture with pre-send identity checks."""
    if deadline_expired(deadline_key):
        return None
    live = live_check(arm)
    if cb.sha256_text(text) != extra["text_sha256"]:
        raise SystemExit("FATAL: prompt sha drift at %s" % tag)
    model = PLAN["arms"][arm]["model"]
    sess = "%s-%s" % (tag, uuid.uuid4().hex[:8])
    res = chat_text(model, text, PLAN["content"]["budget"], sess,
                    temperature=PLAN["content"]["temperature"],
                    timeout=PLAN["content"]["params"]["timeout_s"])
    uf = usage_fields(res["usage_raw"])
    rec = {"rec": extra["rec"], "arm": arm, "model": model, "tag": tag,
           "utc": now_iso(), "session": sess, "max_tokens": PLAN["content"]["budget"],
           "live_sha256": live["program_sha256"], "prompt_sha256": cb.sha256_text(text)}
    rec.update(extra)
    rec.update(res)
    rec.update(uf)
    rec["content_sha_ws"] = cb.content_sha(res["content"])
    rec["content_sha256"] = cb.sha256_text(res["content"])
    cb.record(rec, DATA)
    log("%s %s: ok=%s finish=%s completion=%s wall=%.0fs"
        % (extra["rec"], tag, res["ok"], res["finish_reason"], uf["completion_tokens"],
           res["wall_ms"] / 1000.0))
    return res


def phase_ref_capture(_args):
    """The content reference on arm B (cap0 deck), before the first graded request."""
    doc = prompt126_doc()
    ref = {"utc": now_iso(), "arm": "B", "ok": True, "depths": {}}
    for depth in ("2k", "32k"):
        spec = depth_spec(depth)
        text = answerable(depth)
        res = _capture("B", text, "ref-%s" % depth, "measure",
                       {"rec": "ref-capture", "depth": depth, "key": "a",
                        "text_sha256": spec["text_sha256"], "expected_tokens": spec["tokens"]})
        if res is None:
            return 1
        if not (res.get("ok") and res.get("finish_reason") == "stop"):
            ref["ok"] = False
            ref["fail"] = "reference %s did not finish stop (ok=%s finish=%s)" % (
                depth, res.get("ok"), res.get("finish_reason"))
            cb.record(ref, DATA)
            raise SystemExit("FATAL: reference capture %s failed: %s" % (depth, ref["fail"]))
        ref["depths"][depth] = {"content_sha_ws": res["content_sha_ws"],
                                "content_sha256": res["content_sha256"],
                                "finish_reason": res["finish_reason"],
                                "prompt_tokens": res["prompt_tokens"],
                                "cached_tokens": res["cached_tokens"],
                                "completion_tokens": res["completion_tokens"],
                                "wall_ms": res["wall_ms"],
                                "tag": "ref-%s" % depth}
        time.sleep(PLAN["content"]["params"]["gap_s"])
    json.dump(ref, open(os.path.join(DATA, "refcontent.json"), "w"), indent=1)
    cb.record(ref, DATA)
    log("reference captured: %s" % {d: v["content_sha_ws"][:12] for d, v in ref["depths"].items()})
    return 0


def phase_round(args):
    """One 126k TTFT round for the arm (warm or graded by position)."""
    if deadline_expired("measure"):
        return 1
    arm = args.arm
    pos = args.pos
    doc = prompt126_doc()
    text = doc["prompt"]["text"]
    live = live_check(arm)
    if cb.sha256_text(text) != PLAN["measure"]["prompt"]["text_sha256"]:
        raise SystemExit("FATAL: 126k prompt sha drift")
    if pos >= 3:
        pool_check(arm, pos)
    model = PLAN["arms"][arm]["model"]
    p = PLAN["measure"]["params"]
    sess = "round-%s-p%d-%s" % (arm, pos, uuid.uuid4().hex[:8])
    res = chat_text(model, text, p["max_tokens"], sess, temperature=p["temperature"],
                    timeout=p["timeout_s"])
    uf = usage_fields(res["usage_raw"])
    rec = {"rec": "round", "arm": arm, "position": pos,
           "graded": pos >= 3, "model": model, "max_tokens": p["max_tokens"],
           "temperature": p["temperature"], "utc": now_iso(), "session": sess,
           "live_sha256": live["program_sha256"],
           "prompt_sha256": cb.sha256_text(text),
           "fitted_tokens": PLAN["measure"]["prompt"]["tokens"]}
    rec.update(res)
    rec.update(uf)
    cb.record(rec, DATA)
    log("round %s pos%d: ok=%s ttft=%s finish=%s prompt_tokens=%s cached=%s"
        % (arm, pos, res["ok"], res["ttft_ms"], res["finish_reason"],
           uf["prompt_tokens"], uf["cached_tokens"]))
    return 0 if res["ok"] else 1


def phase_content(args):
    """The 2k/32k answerable checks after a graded round, vs the B reference."""
    if deadline_expired("measure"):
        return 1
    arm = args.arm
    pos = args.pos
    if pos not in (3, 4, 5):
        raise SystemExit("content checks run after graded rounds only (pos 3..5)")
    rp = os.path.join(DATA, "refcontent.json")
    if not os.path.exists(rp):
        raise SystemExit("FATAL: no reference capture before content checks")
    for depth in ("2k", "32k"):
        spec = depth_spec(depth)
        text = answerable(depth)
        res = _capture(arm, text, "content-%s-p%d-%s" % (arm, pos, depth), "measure",
                       {"rec": "content", "position": pos, "depth": depth, "key": "a",
                        "text_sha256": spec["text_sha256"], "expected_tokens": spec["tokens"]})
        if res is None:
            return 1
        time.sleep(PLAN["content"]["params"]["gap_s"])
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


def _verify_live(arm, label, production_deck=True):
    """Full live verification for an arm (plan.json restore/deploy checks + /v1/models)."""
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
    want_deck = (cb.expand(PLAN["service"]["production_deck"]) if production_deck
                 else cb.expand(PLAN["arms"][arm]["deck"]))
    ok = (rb["program_sha256"] == PLAN["arms"][arm]["program_sha256"]
          and rb["deck_path"] == want_deck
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
    """In-place production deploy of arm BF (PLAN.md Deploy). The unit's deck is
    unchanged: production deck -> production package -> program/llm.loom, whose
    bytes become BF's. Backup + sidecar first, atomic .new + mv second,
    serve the production deck, verify. Any failure -> rollback engaged."""
    if deadline_expired("soak"):
        return 1
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    # production program = the production deck's package program (currently arm B)
    prod_deck = cb.expand(PLAN["service"]["production_deck"])
    deck_doc = json.load(open(prod_deck))
    model_json = cb.expand(deck_doc["model"]["path"])
    prod_prog = os.path.join(os.path.dirname(model_json), "program", "llm.loom")
    bf_prog = cb.expand(PLAN["arms"]["BF"]["program"])
    backup = "%s.pre-bfdeploy.%s" % (prod_prog, ts)
    sidecar = backup + ".sha256"
    want_b = PLAN["service"]["production_program_sha256"]   # bbd1589a (what we back up)
    want_bf = PLAN["arms"]["BF"]["program_sha256"]
    rec = {"rec": "deploy", "utc": now_iso(), "ts": ts, "backup": backup,
           "sidecar": sidecar, "steps": []}

    def step(name, ok, detail=""):
        rec["steps"].append({"step": name, "ok": ok, "detail": detail[:400]})
        log("deploy: %s %s %s" % (name, "OK" if ok else "FAIL", detail[:200]))
        return ok

    try:
        if cb.sha256_file(prod_prog) != want_b:
            step("preflight-prod-sha", False,
                 "production program sha is not the B pin (unexpected state)")
            raise SystemExit("FATAL: production program %s != B pin %s"
                             % (cb.sha256_file(prod_prog)[:12], want_b[:12]))
        step("preflight-prod-sha", True, want_b[:16])
        if os.path.exists(backup):
            step("backup", False, "backup name already exists: %s" % backup)
            raise SystemExit("FATAL: backup exists")
        subprocess.run(["cp", "-p", prod_prog, backup], check=True)
        with open(sidecar, "w") as fh:
            fh.write("%s  %s\n" % (want_b, os.path.basename(backup)))
        if cb.sha256_file(backup) != want_b:
            step("backup-verify", False, "backup sha != B pin")
            raise SystemExit("FATAL: backup sha mismatch")
        step("backup-verify", True, "backup sha == B pin %s" % want_b[:16])
        if cb.sha256_file(bf_prog) != want_bf or os.path.getsize(bf_prog) != PLAN["arms"]["BF"]["program_size"]:
            step("stage-src", False, "arm BF source program sha/size mismatch")
            raise SystemExit("FATAL: arm BF source program not 854354a3")
        new = prod_prog + ".new"
        subprocess.run(["cp", "-p", bf_prog, new], check=True)
        if cb.sha256_file(new) != want_bf:
            step("stage-new-verify", False, ".new sha != BF pin")
            os.unlink(new)
            raise SystemExit("FATAL: .new sha mismatch")
        step("stage-new-verify", True, "llm.loom.new sha == BF pin %s" % want_bf[:16])
        os.replace(new, prod_prog)
        step("mv-atomic", True, "llm.loom now carries arm BF")
        rb = cb.readback()
        if rb["deck_path"] != prod_deck:
            cb.stop_guard()
            r = subprocess.run(["bash", SERVE_DECK_SH, prod_deck,
                                PLAN["service"]["production_model"],
                                PLAN["service"]["memory_bytes"], "bfdeploy-proddeck"],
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
        ok = _verify_live("BF", "deploy")
        step("verify", ok, "readback sha %s via production deck->package" % want_bf[:16])
        if not ok:
            raise SystemExit("FATAL: deploy verification failed")
        rec["ok"] = True
        cb.record(rec, DATA)
        log("DEPLOY OK: production now serves arm BF (854354a3...) via the production deck")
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


def phase_extcheck(_args):
    """Advisory: the far plan's deploy-time prefix-cache validation. The 68k
    prefix request (cached must be 0), then the full 126k prompt at budget 1024,
    T=0 (cached within the pinned band, 391 answer)."""
    if deadline_expired("soak"):
        return 1
    live = live_check("BF")
    if live["deck_path"] != cb.expand(PLAN["service"]["production_deck"]):
        raise SystemExit("FATAL: extcheck requires production (BF) live")
    doc = prompt126_doc()
    model = PLAN["service"]["production_model"]

    def one(text, tag, max_tokens, temperature):
        body = {"model": model, "messages": [{"role": "user", "content": text}],
                "max_tokens": max_tokens, "temperature": temperature, "stream": False}
        d = cb.http_json("/v1/chat/completions", body, timeout=1800)
        content = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        u = d.get("usage") or {}
        return {"ok": True, "finish": (d.get("choices") or [{}])[0].get("finish_reason"),
                "content": content,
                "prompt_tokens": u.get("prompt_tokens"),
                "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
                "completion_tokens": u.get("completion_tokens")}

    r1 = one(doc["prefix68"]["text"], "ext-68k", 64, 0.0)
    r2 = one(doc["prompt"]["text"], "ext-full", PLAN["content"]["budget"],
             PLAN["content"]["temperature"])
    band = PLAN["deploy"]["extcheck"]["cached_band_on_second"]
    has391 = "391" in r2["content"]
    ok = (r1["cached_tokens"] == 0 and r2["cached_tokens"] is not None
          and band[0] <= r2["cached_tokens"] <= band[1] and has391)
    rec = {"rec": "extcheck", "utc": now_iso(), "ok": ok,
           "first_cached_tokens": r1["cached_tokens"], "first_prompt_tokens": r1["prompt_tokens"],
           "second_cached_tokens": r2["cached_tokens"], "second_prompt_tokens": r2["prompt_tokens"],
           "second_finish": r2["finish"], "second_completion_tokens": r2["completion_tokens"],
           "has_391": has391, "second_content_tail": r2["content"][-200:],
           "live_sha256": live["program_sha256"]}
    cb.record(rec, DATA)
    log("extcheck: first cached=%s; second cached=%s (band %s) 391=%r"
        % (r1["cached_tokens"], r2["cached_tokens"], band, has391))
    return 0 if ok else 1


def phase_rollback(_args):
    """Converge to production: program bbd1589a in the production package + the
    production deck live + ready + 391. Idempotent; every failure is recorded.
    A failed restore is the first line of the report."""
    ts = now_iso()
    prod_deck = cb.expand(PLAN["service"]["production_deck"])
    deck_doc = json.load(open(prod_deck))
    model_json = cb.expand(deck_doc["model"]["path"])
    prod_prog = os.path.join(os.path.dirname(model_json), "program", "llm.loom")
    want_b = PLAN["service"]["production_program_sha256"]
    rec = {"rec": "rollback", "utc": ts, "steps": []}

    def step(name, ok, detail=""):
        rec["steps"].append({"step": name, "ok": ok, "detail": detail[:400]})
        log("rollback: %s %s %s" % (name, "OK" if ok else "FAIL", detail[:200]))
        return ok

    try:
        if cb.sha256_file(prod_prog) != want_b:
            cands = sorted(glob.glob(prod_prog + ".pre-bfdeploy.*"))
            cands = [c for c in cands if not c.endswith(".sha256")]
            backup = None
            for c in cands:
                if os.path.exists(c + ".sha256") and cb.sha256_file(c) == want_b:
                    backup = c
            if backup is None:
                step("restore-program", False, "no verified backup of the B program found")
                raise SystemExit("FATAL: cannot restore: no verified B-program backup")
            os.replace(backup, prod_prog)
            step("restore-program", True, "restored %s (sha verified %s)" % (os.path.basename(backup),
                                                                            want_b[:16]))
        else:
            step("restore-program", True, "production program already at B pin")
        rb = cb.readback()
        if rb["deck_path"] != prod_deck:
            cb.stop_guard()
            r = subprocess.run(["bash", SERVE_DECK_SH, prod_deck,
                                PLAN["service"]["production_model"],
                                PLAN["service"]["memory_bytes"], "bfdeploy-rollback"],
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
        ok = _verify_live("B", "rollback")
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
    for r in cb.load_records(DATA):
        if r.get("rec") == "deploy":
            return True
    return False


def _write_state(decision, detail=""):
    p = os.path.join(DATA, "state.json")
    doc = {"final": True, "decision": decision, "utc": now_iso(), "detail": detail}
    json.dump(doc, open(p, "w"), indent=1)
    log("state: final=%s" % decision)


def _soak_rows(stage):
    """Fire the four 192K soak rows concurrently. Returns the per-row result list."""
    doc = json.load(open(SOAKPROMPTS))
    prompts = doc["prompts"]
    max_tokens = PLAN["soak"]["max_tokens"]
    model = PLAN["service"]["production_model"]
    live = live_check("BF")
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
            rec = {"rec": "soak-row", "stage": stage, "arm": "BF", "model": model,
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
    cb.record({"rec": "soak-snap", "stage": stage, "arm": "BF", "utc": now_iso(),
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
    ok, _results, _snap = _soak_rows(args.stage)
    return 0 if ok else 1


def phase_status_snap(_args):
    snap = status_fields()
    snap["dmesg"] = cb.dmesg_faults()
    cb.record({"rec": "status-snap", "utc": now_iso(), **snap}, DATA)
    print(json.dumps(snap, indent=1))
    return 0


def phase_verify_deployed(_args):
    ok = _verify_live("BF", "verify-deployed")
    return 0 if ok else 1


def phase_probe391(args):
    content = cb.probe_391(PLAN["service"]["production_model"], timeout=600)
    has = content is not None and "391" in content
    cb.record({"rec": "probe-391", "stage": getattr(args, "stage", None),
               "utc": now_iso(), "content": content, "has_391": has}, DATA)
    log("probe-391: has=%r content=%r" % (has, content))
    return 0 if has else 1


def phase_restore_check(_args):
    ok = _verify_live("B", "restore-check")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="phase")
    sub.add_parser("init")
    sub.add_parser("stage")
    sub.add_parser("preflight")
    p = sub.add_parser("serve")
    p.add_argument("--what", required=True, choices=["B", "BF"])
    sub.add_parser("cap0-smoke")
    sub.add_parser("ref-capture")
    p = sub.add_parser("round")
    p.add_argument("--arm", required=True, choices=["B", "BF"])
    p.add_argument("--pos", required=True, type=int, choices=[1, 2, 3, 4, 5])
    p = sub.add_parser("content")
    p.add_argument("--arm", required=True, choices=["B", "BF"])
    p.add_argument("--pos", required=True, type=int, choices=[3, 4, 5])
    sub.add_parser("deploy")
    sub.add_parser("extcheck")
    sub.add_parser("rollback")
    p = sub.add_parser("soak")
    p.add_argument("--stage", required=True, choices=["warm", "r1", "r2"])
    p = sub.add_parser("probe-391")
    p.add_argument("--stage", default=None)
    sub.add_parser("status-snap")
    sub.add_parser("verify-deployed")
    sub.add_parser("restore-check")
    args = ap.parse_args()
    load_plan()
    if not args.phase:
        ap.print_help()
        return 2
    return {"init": phase_init, "stage": phase_stage, "preflight": phase_preflight,
            "serve": phase_serve, "cap0-smoke": phase_cap0_smoke,
            "ref-capture": phase_ref_capture, "round": phase_round,
            "content": phase_content, "deploy": phase_deploy, "extcheck": phase_extcheck,
            "rollback": phase_rollback, "soak": phase_soak,
            "status-snap": phase_status_snap, "verify-deployed": phase_verify_deployed,
            "probe-391": phase_probe391,
            "restore-check": phase_restore_check}[args.phase](args)


if __name__ == "__main__":
    sys.exit(main())
