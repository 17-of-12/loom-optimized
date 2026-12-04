#!/usr/bin/env python3
"""driver.py — L2 2k-arithmetic bisect driver for the apu-l2-bisect-20261204 window
on strix-play. Four arms (A production, B span-L1, D ts2-only, BD composite) x two
budgets (max_tokens 1024 / 4096) x 3 reps on the exact L2-window 2k arithmetic probe
(sha 2b913043...), temperature 0.0. Plus the conditional step 5: L2 content
comparison BD vs A at 2k/32k/180k with max_tokens 4096 (15 keys x 3 reps per depth
per arm, the L2 window's fitted prompts from l2prompts.json).

Window: tools/c2/apu-l2-bisect-20261204/, protocol: ../PLAN.md + plan.json
(pre-registered, committed before any graded request). This file EXECUTES that plan;
the verdict is gate.py — the driver decides nothing.

  init               pre-registration marker (PRECOMMIT.json -> data/plan_commit.json)
  preflight          refuse unless the box is in the expected state (host, units,
                     production live + sha, readyz, MemAvailable, all four arm
                     packages' program/tokenizer shas, probe sha, decks, D package
                     deck absolute path, no device_profiling, device held only by the
                     unit's MainPID)
  serve --what A|B|D|BD|restore
                     stop the guard, serve_deck.sh <deck> <model> 64gib <label>,
                     record the swap, then verify the live readback sha == expected
                     (the 391 probe inside serve_deck.sh is non-graded)
  run --arm A|B|D|BD
                     6 graded requests: budget 1024 reps 1-3, then 4096 reps 1-3;
                     live program sha re-read before every request (fail-closed),
                     probe sha re-verified, full text + usage + finish + reasoning
                     length recorded. Resume-safe.
  l2r --arm A|BD --depth 2k|32k|180k
                     step 5: 45 graded requests (3 interleaved reps of the 15 keys)
                     at max_tokens 4096, the L2 window's fitted texts.
  restore-check      the restore evidence (PLAN.md §6)

All paths are relative to this file's directory (on the box: $HOME/apu-l2-bisect-20261204).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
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
PROBE_FILE = os.path.join(HERE, "probe", "arith2k.txt")
L2PROMPTS = os.path.join(HERE, "l2prompts.json")
PLAN = None


def load_plan():
    global PLAN
    with open(os.path.join(HERE, "plan.json")) as fh:
        PLAN = json.load(fh)


def deadline_expired(which):
    dl = PLAN["deadlines_utc"][which]
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if now > dl:
        cb.record({"rec": "refusal", "why": "not-run: deadline", "deadline": dl,
                   "utc": cb.now_utc()}, DATA)
        log("DEADLINE %s (%s) expired at %s — stopping graded work" % (which, dl, now))
        return True
    return False


def probe_text():
    with open(PROBE_FILE) as fh:
        t = fh.read()
    sha = cb.sha256_text(t)
    if sha != PLAN["probe"]["sha256"]:
        raise SystemExit("FATAL: probe file sha %s != pinned %s" % (sha, PLAN["probe"]["sha256"]))
    return t


def tokenize(text, model):
    return len(cb.http_json("/tokenize", {"model": model, "content": text},
                            timeout=1800)["tokens"])


def chat_text(model, prompt, max_tokens, sess, temperature=0.0, timeout=1800):
    """One streaming chat completion with full text capture (content + reasoning)
    and the raw usage object."""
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
                "content": ct, "reasoning": rt,
                "full_sha256": cb.sha256_text(ct + "\n===REASONING===\n" + rt)}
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
                "reasoning": "".join(reasoning), "full_sha256": None,
                "error": "%s: %s%s" % (type(exc).__name__, str(exc)[:400],
                                       " body=" + body_txt if body_txt else "")}


def usage_fields(u):
    if not u:
        return {"prompt_tokens": None, "cached_tokens": None, "completion_tokens": None,
                "reasoning_tokens_api": None}
    return {"prompt_tokens": u.get("prompt_tokens"),
            "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
            "completion_tokens": u.get("completion_tokens"),
            # "reasoning tokens if exposed": any completion-detail field the API
            # carries (recorded as exposed, or null)
            "reasoning_tokens_api": (u.get("completion_tokens_details") or {}).get("reasoning_tokens")}


def live_check(arm):
    """Fail-closed identity check before a graded send: the live unit must be
    serving this arm's program."""
    rb = cb.readback()
    want = PLAN["arms"][arm]["program_sha256"]
    if rb["program_sha256"] != want:
        cb.record({"rec": "refusal", "why": "live program sha mismatch", "arm": arm,
                   "live": rb["program_sha256"], "want": want, "utc": cb.now_utc()}, DATA)
        raise SystemExit("FATAL: live program %s != arm %s expected %s"
                         % (rb["program_sha256"][:12], arm, want[:12]))
    return rb["program_sha256"]


def graded_request(arm, prompt, max_tokens, tag, deadline_key, extra=None, probe=True):
    """One graded send with the pre-send identity checks and one retry on
    transport failure. Returns the (last) result dict, already recorded.
    probe=True pins the prompt to the bisect probe sha."""
    model = PLAN["arms"][arm]["model"]
    if deadline_expired(deadline_key):
        return None
    live = live_check(arm)
    if probe and cb.sha256_text(prompt) != PLAN["probe"]["sha256"]:
        raise SystemExit("FATAL: probe sha drift")
    for attempt in (1, 2):
        sess = "%s-%s" % (tag, uuid.uuid4().hex[:8])
        res = chat_text(model, prompt, max_tokens, sess)
        uf = usage_fields(res["usage_raw"])
        rec = {"rec": "graded", "arm": arm, "model": model, "max_tokens": max_tokens,
               "tag": tag, "attempt": attempt, "utc": cb.now_utc(),
               "session": sess, "live_sha256": live,
               "prompt_sha256": cb.sha256_text(prompt)}
        if extra:
            rec.update(extra)
        rec.update(res)
        rec.update(uf)
        rec["content_sha256"] = cb.sha256_text(res["content"])
        rec["reasoning_chars"] = len(res["reasoning"])
        rec["has_391_content"] = "391" in res["content"]
        rec["has_391_reasoning"] = "391" in res["reasoning"]
        if res["ok"] and res["reasoning"]:
            try:
                rec["reasoning_tokens"] = tokenize(res["reasoning"], model)
            except Exception as exc:  # noqa: BLE001 - a tokenize failure is noted, not fatal
                rec["reasoning_tokens"] = None
                rec["reasoning_tokenize_error"] = str(exc)[:200]
        cb.record(rec, DATA)
        log("graded %s attempt %d: ok=%s finish=%s completion=%s reasoning_chars=%d "
            "391c=%s 391r=%s wall=%.0fs"
            % (tag, attempt, res["ok"], res["finish_reason"], uf["completion_tokens"],
               rec["reasoning_chars"], rec["has_391_content"], rec["has_391_reasoning"],
               rec["wall_ms"] / 1000.0))
        if res["ok"]:
            return res
        log("  transport failure; retrying once after 10 s")
        time.sleep(10)
    return res  # both attempts failed; recorded; the cell becomes NOT RUN


def phase_init(_args):
    cb.precommit_marker(DATA, "tools/c2/apu-l2-bisect-20261204")
    os.makedirs(DATA, exist_ok=True)
    bp = os.path.join(DATA, "baseline.json")
    if not os.path.exists(bp):
        b = {"utc": cb.now_utc(), "epoch": int(time.time()), "dmesg": cb.dmesg_faults(),
             "journal_since_epoch": cb.journal_errors(int(time.time()))}
        json.dump(b, open(bp, "w"), indent=1)
    cb.record({"rec": "init", "utc": cb.now_utc()}, DATA)
    return 0


def phase_preflight(_args):
    checks = {"host": os.uname().nodename,
              "units_active": cb.units_active(),
              "readyz": None, "mem_available_kb": None,
              "readback": cb.readback(),
              "packages": {}, "probe_sha": cb.sha256_text(probe_text()),
              "decks": {}, "utc": cb.now_utc()}
    try:
        with urllib.request.urlopen(URL + "/readyz", timeout=5) as r:
            checks["readyz"] = r.status
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = str(exc)
    with open("/proc/meminfo") as fh:
        for line in fh:
            if line.startswith("MemAvailable:"):
                checks["mem_available_kb"] = int(line.split()[1])
    for arm, spec in PLAN["arms"].items():
        pkg = os.path.dirname(os.path.dirname(cb.expand(spec["program"])))
        checks["packages"][arm] = {
            "program_sha256": cb.sha256_file(cb.expand(spec["program"])),
            "tokenizer_sha256": cb.sha256_file(os.path.join(pkg, "tokenizer.json")),
            "model_json_sha256": cb.sha256_file(os.path.join(pkg, "model.json"))}
    for arm, spec in PLAN["arms"].items():
        d = cb.expand(spec["deck"])
        doc = json.load(open(d))
        checks["decks"][arm] = {"exists": True, "path": d,
                                "model_path": doc["model"]["path"],
                                "model_path_exists": os.path.exists(cb.expand(doc["model"]["path"])),
                                "model_id": doc["name"]}
    holders, main_pid = cb.device_holders()
    checks["device"] = {"holders": holders, "unit_main_pid": main_pid,
                        "only_unit": [h["pid"] for h in holders] == [int(main_pid)] if main_pid else False}
    # status: registration + compile errors for the live model (the served ID is
    # the deck's "name"; model.json's "model" field is a dict, not the ID)
    st = cb.http_json("/v1/status", timeout=20)
    live_id = json.load(open(checks["readback"]["deck_path"])).get("name")
    if not live_id:
        live_id = checks["readback"]["deck_path"].rsplit("/", 1)[-1][:-5]
    checks["live_id"] = live_id
    checks["live_registration"], checks["live_compile_errors"] = None, None
    for m in st.get("data", []):
        if m.get("id") == live_id:
            mm = m.get("loom") or {}
            checks["live_registration"] = mm.get("registration")
            checks["live_compile_errors"] = (mm.get("compilation") or {}).get("errors")
    cb.record({"rec": "preflight", "checks": checks}, DATA)
    print(json.dumps(checks, indent=1)[:4000])
    # fail-closed on the invariants the window needs before it spends a single request
    problems = []
    if checks["host"] != "strix-play":
        problems.append("host != strix-play")
    if checks["units_active"] != ["active", "active"]:
        problems.append("units not both active: %s" % checks["units_active"])
    if checks["readyz"] != 200:
        problems.append("readyz != 200")
    if checks["readback"]["program_sha256"] != PLAN["service"]["production_program_sha256"]:
        problems.append("production not live (sha %s)" % checks["readback"]["program_sha256"][:12])
    if checks["readback"]["memory_bytes"] != "64gib":
        problems.append("memory_bytes != 64gib")
    if checks["readback"]["execstart_has_device_profiling"]:
        problems.append("device_profiling in ExecStart")
    if checks["live_registration"] != "ready" or checks["live_compile_errors"] != 0:
        problems.append("live model registration=%r compile_errors=%r"
                        % (checks["live_registration"], checks["live_compile_errors"]))
    for arm, spec in PLAN["arms"].items():
        if checks["packages"][arm]["program_sha256"] != spec["program_sha256"]:
            problems.append("arm %s program sha %s != %s"
                            % (arm, checks["packages"][arm]["program_sha256"][:12],
                               spec["program_sha256"][:12]))
    base_tk = checks["packages"]["A"]["tokenizer_sha256"]
    for arm in ("B", "D", "BD"):
        if checks["packages"][arm]["tokenizer_sha256"] != base_tk:
            problems.append("arm %s tokenizer differs from A" % arm)
    if checks["probe_sha"] != PLAN["probe"]["sha256"]:
        problems.append("probe sha mismatch")
    for arm, d in checks["decks"].items():
        if not d["model_path_exists"]:
            problems.append("arm %s deck model.path missing" % arm)
        if not d["model_path"].startswith("/"):
            problems.append("arm %s deck model.path not absolute" % arm)
    if not checks["device"]["only_unit"]:
        problems.append("device held by more than the unit's MainPID")
    if problems:
        cb.record({"rec": "preflight_failed", "problems": problems, "utc": cb.now_utc()}, DATA)
        raise SystemExit("PREFLIGHT FAILED: " + "; ".join(problems))
    log("preflight PASS")
    return 0


def phase_serve(args):
    what = args.what
    if what == "restore":
        deck = cb.expand(PLAN["service"]["production_deck"])
        model = PLAN["service"]["production_model"]
        label = "l2bisect-restore"
    else:
        arm = PLAN["arms"][what]
        deck = cb.expand(arm["deck"])
        model = arm["model"]
        label = "l2bisect-%s" % what
    mem = PLAN["service"]["memory_bytes"]
    if not os.path.exists(SERVE_DECK_SH):
        raise SystemExit("serve_deck.sh missing at %s" % SERVE_DECK_SH)
    cb.stop_guard()
    log("serve %s: serve_deck.sh %s %s %s %s" % (what, deck, model, mem, label))
    t0 = time.time()
    r = subprocess.run(["bash", SERVE_DECK_SH, deck, model, mem, label],
                       capture_output=True, text=True, timeout=2400)
    out = (r.stdout + r.stderr).strip()
    tail = out[-2000:]
    ok = r.returncode == 0 and "OK:" in out
    rec = {"rec": "swap", "what": what, "utc": cb.now_utc(), "deck": deck,
           "deck_sha256": cb.sha256_file(deck), "model": model, "label": label,
           "rc": r.returncode, "duration_s": round(time.time() - t0, 1), "tail": tail, "ok": ok}
    cb.record(rec, DATA)
    log("serve %s: rc=%d ok=%r (%.0fs)\n%s" % (what, r.returncode, ok, time.time() - t0, tail))
    if not ok:
        return 1
    # post-serve identity: the live unit must now be this arm's program
    rb = cb.readback()
    want = (PLAN["service"]["production_program_sha256"] if what == "restore"
            else PLAN["arms"][what]["program_sha256"])
    if rb["program_sha256"] != want:
        cb.record({"rec": "swap_bad_readback", "what": what, "live": rb["program_sha256"],
                   "want": want, "utc": cb.now_utc()}, DATA)
        raise SystemExit("FATAL: post-serve readback %s != expected %s"
                         % (rb["program_sha256"][:12], want[:12]))
    log("post-serve readback sha OK (%s)" % rb["program_sha256"][:12])
    return 0


def phase_run(args):
    arm = args.arm
    text = probe_text()
    recs = cb.load_records(DATA)
    for budget in PLAN["bisect"]["budgets"]:
        for rep in range(1, PLAN["bisect"]["reps"] + 1):
            tag = "bisect-%s-b%d-r%d" % (arm, budget, rep)
            if any(r.get("rec") == "graded" and r.get("tag") == tag and r.get("ok")
                   for r in recs):
                log("skip %s (already recorded)" % tag)
                continue
            res = graded_request(arm, text, budget, tag, "bisect",
                                 extra={"key": "a", "fitted_tokens": PLAN["probe"]["fitted_tokens"]},
                                 probe=True)
            if res is None:
                return 1
            time.sleep(PLAN["params"]["gap_s"])
    return 0


def phase_l2r(args):
    arm = args.arm
    depth = args.depth
    doc = json.load(open(L2PROMPTS))
    rows = doc["depths"][depth]
    band = PLAN["step5"]["depths"][[d["name"] for d in PLAN["step5"]["depths"]].index(depth)]["band"]
    recs = cb.load_records(DATA)
    for rep in range(1, PLAN["step5"]["reps"] + 1):
        for row in rows:  # m1..m12, c, n, a in file order (the L2 window's order)
            tag = "l2r-%s-%s-%s-r%d" % (arm, depth, row["key"], rep)
            if any(r.get("rec") == "graded" and r.get("tag") == tag and r.get("ok")
                   for r in recs):
                log("skip %s (already recorded)" % tag)
                continue
            if cb.sha256_text(row["text"]) != row["sha256"]:
                raise SystemExit("FATAL: l2prompts corrupt at %s.%s" % (depth, row["key"]))
            extra = {"key": row["key"], "kind": row["kind"], "depth": depth,
                     "fitted_tokens": row["tokens"],
                     "band_ok": band[0] <= row["tokens"] <= band[1],
                     "fitted_sha256": row["sha256"]}
            res = graded_request(arm, row["text"], PLAN["step5"]["max_tokens"], tag,
                                 "step5", extra=extra, probe=False)
            if res is None:
                return 1
            time.sleep(PLAN["params"]["gap_s"])
    return 0


def phase_restore_check(_args):
    rb = cb.readback()
    st = cb.http_json("/v1/status", timeout=20)
    reg, errs = None, None
    for m in st.get("data", []):
        if m.get("id") == PLAN["service"]["production_model"]:
            mm = m.get("loom") or {}
            reg = mm.get("registration")
            errs = (mm.get("compilation") or {}).get("errors")
    try:
        with urllib.request.urlopen(URL + "/readyz", timeout=5) as r:
            readyz = r.status
    except Exception as exc:  # noqa: BLE001
        readyz = str(exc)
    holders, main_pid = cb.device_holders()
    content = cb.probe_391(PLAN["service"]["production_model"])
    rec = {"rec": "restore-check", "utc": cb.now_utc(),
           "program_sha256": rb["program_sha256"],
           "program_sha_ok": rb["program_sha256"] == PLAN["service"]["production_program_sha256"],
           "deck_sha256": rb["deck_sha256"], "memory_bytes": rb["memory_bytes"],
           "registration": reg, "compile_errors": errs, "readyz": readyz,
           "units_active": cb.units_active(),
           "device_only_unit": [h["pid"] for h in holders] == [int(main_pid)] if main_pid else False,
           "content_391": content, "has_391": "391" in content}
    cb.record(rec, DATA)
    print(json.dumps(rec, indent=1))
    ok = (rec["program_sha_ok"] and rec["registration"] == "ready" and readyz == 200
          and errs == 0 and rec["units_active"] == ["active", "active"]
          and rec["has_391"] and rec["device_only_unit"])
    log("restore-check %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="phase")
    sub.add_parser("init")
    sub.add_parser("preflight")
    p = sub.add_parser("serve")
    p.add_argument("--what", required=True, choices=["A", "B", "D", "BD", "restore"])
    p = sub.add_parser("run")
    p.add_argument("--arm", required=True, choices=["A", "B", "D", "BD"])
    p = sub.add_parser("l2r")
    p.add_argument("--arm", required=True, choices=["A", "BD"])
    p.add_argument("--depth", required=True, choices=["2k", "32k", "180k"])
    sub.add_parser("restore-check")
    args = ap.parse_args()
    load_plan()
    if not args.phase:
        ap.print_help()
        return 2
    return {"init": phase_init, "preflight": phase_preflight, "serve": phase_serve,
            "run": phase_run, "l2r": phase_l2r, "restore-check": phase_restore_check}[args.phase](args)


if __name__ == "__main__":
    sys.exit(main())
