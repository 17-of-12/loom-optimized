#!/usr/bin/env python3
"""driver.py — apu-rebase-l2-20261207 L2 content-equivalence driver, run ON strix-play.

Executes plan.json (the pre-registration) and nothing else:

  preflight                 host, units, the single-serve invariant, the arm-A program sha read
                            back from the live unit, /v1/models non-empty, the request-set sha,
                            the arm-B package pair shas, both decks, dmesg baseline
  serve --what A|B|restore  serve_deck.sh <deck> inkling-apu-pool64 64gib <label>, then the
                            readback (program sha + non-empty /v1/models); rc!=0 aborts
  run --arm A|B --depth …   15 keys x 3 reps, one request at a time, every send preceded by a
                            live-program-sha check (G-R1); full content + reasoning + usage
                            recorded; resume-safe (an existing ok tag is skipped)
  runall                    preflight, serve A, run A x3 depths, serve B, run B x3 depths,
                            restore A, invoke gate.py
  status                    how many graded records exist per arm/depth

The window decides nothing: gate.py turns data/records.jsonl into the verdict. Every failure path
restores arm A (serve_deck.sh reverts on its own failure; runall registers an atexit restore).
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

DATA = os.path.join(HERE, "data")
SERVE_DECK_SH = os.path.join(HERE, "serve_deck.sh")
PROMPTS_FILE = os.path.join(HERE, "l2prompts.json")
GATE = os.path.join(HERE, "gate.py")
PLAN = None
_state = {"finalized": False, "restored": False}


def load_plan():
    global PLAN
    with open(os.path.join(HERE, "plan.json")) as fh:
        PLAN = json.load(fh)
    return PLAN


def prompts():
    """The registered request set, sha-gated: any byte of drift is fatal."""
    if cb.sha256_file(PROMPTS_FILE) != PLAN["request_set"]["sha256"]:
        raise SystemExit("FATAL: l2prompts.json sha %s != registered %s"
                         % (cb.sha256_file(PROMPTS_FILE), PLAN["request_set"]["sha256"]))
    return json.load(open(PROMPTS_FILE))


def rows_for(depth):
    doc = prompts()
    rows = doc["depths"][depth]
    registered = PLAN["request_set"]["depths"][depth]["keys"]
    if [r["key"] for r in rows] != registered:
        raise SystemExit("FATAL: %s key list %s != registered %s"
                         % (depth, [r["key"] for r in rows], registered))
    for r in rows:
        if cb.sha256_text(r["text"]) != r["sha256"]:
            raise SystemExit("FATAL: l2prompts corrupt at %s.%s" % (depth, r["key"]))
    return rows


# ----------------------------------------------------------------- generic helpers

def jdump(name, obj):
    os.makedirs(DATA, exist_ok=True)
    tmp = os.path.join(DATA, name + ".tmp")
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(DATA, name))


def record(rec):
    cb.record(rec, DATA)
    return rec


def existing_tags():
    return {r.get("tag") for r in cb.load_records(DATA)
            if r.get("rec") == "graded" and r.get("ok")}


def live_sha():
    return cb.readback()["program_sha256"]


def wait_models(timeout=180):
    """/v1/models must be NON-EMPTY (the service answers /ready ~6 s before the list fills)."""
    t0 = time.time()
    ids = []
    while time.time() - t0 < timeout:
        try:
            doc = cb.http_json("/v1/models", timeout=10)
            ids = [m.get("id") for m in (doc.get("data") or [])]
            if ids:
                return ids, round(time.time() - t0, 1)
        except Exception:  # noqa: BLE001 - a refused read is retried until the deadline
            pass
        time.sleep(2)
    return ids, round(time.time() - t0, 1)


# ----------------------------------------------------------------- preflight

def phase_preflight(_args):
    p = {"utc": cb.now_utc(), "host": os.uname().nodename,
         "units_active": cb.units_active(),
         "serve_processes": subprocess.run(["pgrep", "-f", "[l]oom-serve --device"],
                                           capture_output=True, text=True).stdout.split(),
         "url": PLAN["service"]["url"]}
    problems = []
    if p["host"] != PLAN["host"]:
        problems.append("host %s != %s" % (p["host"], PLAN["host"]))
    if p["units_active"] != ["active", "active"]:
        problems.append("units not both active: %s" % p["units_active"])
    rb = cb.readback()
    p["live_readback"] = rb
    p["live_models"] = wait_models()[0]
    if not p["live_models"]:
        problems.append("/v1/models is empty before the window started")
    if rb["program_sha256"] != PLAN["arms"]["A"]["program_sha256"]:
        problems.append("live program sha %s != arm A %s (the restore target is not what the "
                        "plan registers)" % (rb["program_sha256"], PLAN["arms"]["A"]["program_sha256"]))
    if rb["memory_bytes"] != PLAN["service"]["memory_bytes"]:
        problems.append("memory_bytes %s != %s" % (rb["memory_bytes"], PLAN["service"]["memory_bytes"]))
    if rb["execstart_has_device_profiling"]:
        problems.append("device_profiling present in ExecStart")
    if rb["deck_path"] != PLAN["arms"]["A"]["deck"]:
        problems.append("live deck %s != %s" % (rb["deck_path"], PLAN["arms"]["A"]["deck"]))
    p["arm_A_program_sha_actual"] = cb.sha256_file(PLAN["arms"]["A"]["program"])
    p["arm_A_tokenizer_actual"] = cb.sha256_file(os.path.join(PLAN["arms"]["A"]["package"], "tokenizer.json"))
    p["arm_B_program_sha_actual"] = cb.sha256_file(PLAN["arms"]["B"]["program"])
    p["arm_B_storage_sha_actual"] = cb.sha256_file(os.path.join(PLAN["arms"]["B"]["package"], "program", "storage.loom"))
    p["arm_B_tokenizer_actual"] = cb.sha256_file(os.path.join(PLAN["arms"]["B"]["package"], "tokenizer.json"))
    for arm in ("A", "B"):
        a = PLAN["arms"][arm]
        got = p["arm_%s_program_sha_actual" % arm]
        if got != a["program_sha256"]:
            problems.append("arm %s program sha %s != registered %s" % (arm, got, a["program_sha256"]))
        if not os.path.isfile(cb.expand(a["deck"])):
            problems.append("arm %s deck missing: %s" % (arm, a["deck"]))
    if p["arm_A_tokenizer_actual"] != PLAN["arms"]["A"]["tokenizer_sha256"]:
        problems.append("arm A tokenizer sha drift")
    if p["arm_B_tokenizer_actual"] != PLAN["arms"]["B"]["tokenizer_sha256"]:
        problems.append("arm B tokenizer sha drift")
    p["request_set_sha_actual"] = cb.sha256_file(PROMPTS_FILE)
    if p["request_set_sha_actual"] != PLAN["request_set"]["sha256"]:
        problems.append("request set sha drift")
    for f in (SERVE_DECK_SH, GATE):
        if not os.path.isfile(f):
            problems.append("missing %s" % f)
    p["dmesg_baseline"] = cb.dmesg_faults()
    p["problems"] = problems
    jdump("preflight.json", p)
    if problems:
        record({"rec": "preflight_failed", "problems": problems, "utc": cb.now_utc()})
        raise SystemExit("PREFLIGHT FAILED: " + "; ".join(problems))
    cb.log("preflight PASS (live %s, %d serve process(es))" % (rb["program_sha256"][:12],
                                                               len(p["serve_processes"])))
    return 0


# ----------------------------------------------------------------- serve

def phase_serve(what, persist=True, label=None):
    """serve_deck.sh <deck> <model> <mem> <label> + readback verification. `restore` serves the
    production deck (arm A) and writes data/restore-check.json. `label` overrides the backup
    label (supplement.py uses its own so the two windows' backups stay distinguishable)."""
    if not os.path.isfile(SERVE_DECK_SH):
        raise SystemExit("serve_deck.sh missing at %s" % SERVE_DECK_SH)
    if what == "restore":
        deck, model = cb.expand(PLAN["restore"]["deck"]), PLAN["restore"]["model"]
        want = PLAN["restore"]["program_sha256"]
        label = label or "rebasel2-restore"
    else:
        arm = PLAN["arms"][what]
        deck, model = cb.expand(arm["deck"]), arm["model"]
        want = arm["program_sha256"]
        label = label or "rebasel2-%s" % what.lower()
    cb.log("serve %s: %s %s %s %s" % (what, deck, model, PLAN["service"]["memory_bytes"], label))
    t0 = time.time()
    r = subprocess.run(["bash", SERVE_DECK_SH, deck, model,
                        PLAN["service"]["memory_bytes"], label],
                       capture_output=True, text=True, timeout=2400)
    out = (r.stdout + r.stderr).strip()
    ok = r.returncode == 0 and "OK:" in out
    ids, wait_s = wait_models()
    rec = {"rec": "swap", "what": what, "utc": cb.now_utc(), "deck": deck,
           "deck_sha256": cb.sha256_file(deck), "model": model, "label": label,
           "rc": r.returncode, "duration_s": round(time.time() - t0, 1),
           "ok": ok, "models_after": ids, "models_wait_s": wait_s, "tail": out[-2500:]}
    if not ok:
        rec["live_program_sha256"] = cb.readback()["program_sha256"]
        jdump("swap-%s-failed.json" % what, rec)
        raise SystemExit("serve %s failed rc=%s: %s" % (what, r.returncode, out[-800:]))
    rb = cb.readback()
    rec["live_program_sha256"] = rb["program_sha256"]
    rec["live_program_sha_ok"] = rb["program_sha256"] == want
    rec["models_non_empty"] = bool(ids)
    if not rec["live_program_sha_ok"]:
        jdump("swap-%s-bad-readback.json" % what, rec)
        raise SystemExit("serve %s: live program %s != registered %s"
                         % (what, rb["program_sha256"], want))
    if not rec["models_non_empty"]:
        jdump("swap-%s-bad-readback.json" % what, rec)
        raise SystemExit("serve %s: /v1/models still empty after the wait" % what)
    if persist:
        jdump("swap-%s.json" % what, rec)
    cb.log("serve %s ok in %.0fs: live sha %s (%s), /v1/models=%s after %.1fs"
           % (what, rec["duration_s"], rb["program_sha256"][:12],
              os.path.basename(os.path.dirname(rb["package"])) if False else rb["package"],
              ids, wait_s))
    if what == "restore":
        st = cb.http_json("/v1/status", timeout=20)
        reg, errs = None, None
        for m in st.get("data", []) or []:
            if m.get("id") == model:
                reg = (m.get("loom") or {}).get("registration")
                errs = (m.get("loom") or {}).get("compilation", {}).get("errors")
        answer = cb.probe_391(model)
        r2 = {"rec": "restore-check", "utc": cb.now_utc(),
              "program_sha256": rb["program_sha256"],
              "program_sha_ok": rb["program_sha256"] == PLAN["restore"]["program_sha256"],
              "deck_sha256": rb["deck_sha256"], "memory_bytes": rb["memory_bytes"],
              "registration": reg, "compile_errors": errs,
              "models": ids, "models_non_empty": bool(ids),
              "units_active": cb.units_active(),
              "serve_processes": subprocess.run(["pgrep", "-f", "[l]oom-serve --device"],
                                                capture_output=True, text=True).stdout.split(),
              "content_391": answer, "has_391": "391" in (answer or ""),
              "dmesg": cb.dmesg_faults()}
        jdump("restore-check.json", r2)
        record(r2)
        cb.log("restore-check %s (sha_ok=%s reg=%s 391=%s units=%s)"
               % ("PASS" if r2["program_sha_ok"] and r2["registration"] == "ready" and r2["has_391"]
                  and r2["units_active"] == ["active", "active"] else "FAIL",
                  r2["program_sha_ok"], r2["registration"], r2["has_391"], r2["units_active"]))
    return 0


# ----------------------------------------------------------------- graded requests

def chat(arm, prompt, tag):
    """One greedy streaming completion with full capture, exactly as the bisect driver captured
    them (content + reasoning deltas, finish_reason, the raw usage object)."""
    p = PLAN["params"]
    model = PLAN["arms"][arm]["model"]
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": p["max_tokens"], "temperature": p["temperature"],
            "top_p": p["top_p"], "top_k": p["top_k"], "min_p": p["min_p"],
            "stream": p["stream"], "stream_options": {"include_usage": True}}
    session = "%s-%s" % (tag, uuid.uuid4().hex[:8])
    req = urllib.request.Request(cb.URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": session})
    t0 = time.time()
    first, n, usage, finish = None, 0, None, None
    content, reasoning = [], []
    try:
        for raw in urllib.request.urlopen(req, timeout=p["timeout_s"]):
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
                usage = d["usage"]
        t1 = time.time()
        ct, rt = "".join(content), "".join(reasoning)
        return {"ok": True, "error": None, "session": session,
                "ttft_ms": round(1000 * ((first or t1) - t0), 1),
                "wall_ms": round(1000 * (t1 - t0), 1), "chunks": n,
                "finish_reason": finish, "usage_raw": usage,
                "content": ct, "reasoning": rt,
                "full_sha256": cb.sha256_text(ct + "\n===REASONING===\n" + rt),
                "content_sha256": cb.sha256_text(ct), "content_sha_ws": cb.content_sha(ct),
                "reasoning_chars": len(rt)}
    except Exception as exc:  # noqa: BLE001 - a refused request is data, not a crash
        t1 = time.time()
        body_txt = ""
        if hasattr(exc, "read"):
            try:
                body_txt = exc.read().decode("utf-8", "replace")[:400]
            except Exception:  # noqa: BLE001
                body_txt = ""
        return {"ok": False, "error": "%s: %s%s" % (type(exc).__name__, str(exc)[:300],
                                                    " body=" + body_txt if body_txt else ""),
                "session": session, "ttft_ms": None,
                "wall_ms": round(1000 * (t1 - t0), 1), "chunks": n,
                "finish_reason": finish, "usage_raw": None,
                "content": "".join(content), "reasoning": "".join(reasoning),
                "full_sha256": None,
                "content_sha256": cb.sha256_text("".join(content)),
                "content_sha_ws": cb.content_sha("".join(content)),
                "reasoning_chars": len("".join(reasoning))}


def usage_of(u):
    if not u:
        return {"prompt_tokens": None, "cached_tokens": None, "completion_tokens": None}
    return {"prompt_tokens": u.get("prompt_tokens"),
            "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
            "completion_tokens": u.get("completion_tokens")}


def graded(arm, row, depth, rep):
    """One graded send: live-identity gate (G-R1), the request, the record. One retry on
    transport failure, mirroring the bisect driver."""
    p = PLAN["params"]
    tag = "l2-%s-%s-%s-r%d" % (arm.lower(), depth, row["key"], rep)
    live = live_sha()
    if live != PLAN["arms"][arm]["program_sha256"]:
        record({"rec": "refusal", "why": "live program sha mismatch", "arm": arm, "tag": tag,
                "live": live, "want": PLAN["arms"][arm]["program_sha256"], "utc": cb.now_utc()})
        raise SystemExit("FATAL G-R1: live program %s != arm %s %s"
                         % (live[:12], arm, PLAN["arms"][arm]["program_sha256"][:12]))
    res = chat(arm, row["text"], tag)
    if not res["ok"]:
        time.sleep(p["gap_s"])
        res = chat(arm, row["text"], tag)
    rec = {"rec": "graded", "tag": tag, "arm": arm, "depth": depth, "key": row["key"],
           "kind": row["kind"], "rep": rep, "max_tokens": p["max_tokens"],
           "temperature": p["temperature"], "prompt_sha256": row["sha256"],
           "fitted_tokens": row["tokens"], "live_sha256": live,
           "registered_prompt_tokens": row["tokens"], "utc": cb.now_utc()}
    rec.update(res)
    rec.update(usage_of(res["usage_raw"]))
    rec["prompt_tokens_delta_vs_fitted"] = (None if rec["prompt_tokens"] is None
                                            else rec["prompt_tokens"] - row["tokens"])
    record(rec)
    cb.log("graded %s ok=%s finish=%s pt=%s ct=%s ws=%s%.8s wall=%.0fs"
           % (tag, res["ok"], res["finish_reason"], rec["prompt_tokens"],
              rec["completion_tokens"], "", res["content_sha_ws"][:8], res["wall_ms"] / 1000.0))
    return res


def phase_run(arm, depth):
    """All reps of all 15 keys of one depth, one at a time, in the registered order."""
    done = existing_tags()
    for rep in range(1, PLAN["request_set"]["reps_per_key"] + 1):
        for row in rows_for(depth):
            tag = "l2-%s-%s-%s-r%d" % (arm.lower(), depth, row["key"], rep)
            if tag in done:
                continue
            graded(arm, row, depth, rep)
            time.sleep(PLAN["params"]["gap_s"])
    return 0


def phase_runall(_args):
    import atexit
    import signal
    atexit.register(final_restore)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(1))
    phase_preflight(_args)
    phase_serve("A")
    for depth in ("2k", "32k", "180k"):
        phase_run("A", depth)
    phase_serve("B")
    for depth in ("2k", "32k", "180k"):
        phase_run("B", depth)
    _state["finalized"] = True
    phase_serve("restore")
    subprocess.run([sys.executable, GATE], check=False)
    return 0


def final_restore():
    """atexit backstop: a run that ended without finishing arm B (or before the restore) still
    leaves the box serving arm A."""
    if _state["finalized"] or _state["restored"]:
        return
    _state["restored"] = True
    try:
        phase_serve("restore")
    except Exception as exc:  # noqa: PRAGMA - last resort, recorded not raised
        jdump("finalize-error.json", {"error": repr(exc), "utc": cb.now_utc()})


def phase_status(_args):
    counts = {}
    for r in cb.load_records(DATA):
        if r.get("rec") == "graded":
            counts.setdefault(f"{r['arm']}/{r['depth']}", {"ok": 0, "failed": 0})
            counts[f"{r['arm']}/{r['depth']}"]["ok" if r.get("ok") else "failed"] += 1
    print(json.dumps(counts, indent=1, sort_keys=True))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="phase")
    sub.add_parser("preflight")
    p = sub.add_parser("serve")
    p.add_argument("--what", required=True, choices=["A", "B", "restore"])
    p = sub.add_parser("run")
    p.add_argument("--arm", required=True, choices=["A", "B"])
    p.add_argument("--depth", required=True, choices=["2k", "32k", "180k"])
    sub.add_parser("runall")
    sub.add_parser("status")
    args = ap.parse_args()
    load_plan()
    if not args.phase:
        ap.print_help()
        return 2
    if args.phase == "preflight":
        return phase_preflight(args)
    if args.phase == "serve":
        return phase_serve(args.what)
    if args.phase == "run":
        return phase_run(args.arm, args.depth)
    if args.phase == "runall":
        return phase_runall(args)
    return phase_status(args)


if __name__ == "__main__":
    sys.exit(main())
