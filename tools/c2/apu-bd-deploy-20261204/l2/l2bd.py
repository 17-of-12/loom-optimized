#!/usr/bin/env python3
"""l2bd.py — L2 content-only equivalence driver for the apu-bd-deploy-20261204 window on
strix-play. Arm A (production, 4632583b…) vs arm B (composed BD, 13b916c9…).

Window: tools/c2/apu-bd-deploy-20261204/l2/, protocol: ../PLAN.md §2 + plan.json
(pre-registered, committed before any graded request). This file EXECUTES that plan;
it decides nothing — the verdict is gate_bd.py l2.

  init               record the pre-registration marker + dmesg/journal baseline
  preflight          refuse unless the box is exactly in the expected state (units,
                     registration, live program sha == A, 64gib, no device_profiling,
                     readyz, 0 compile errors, device held only by the unit, MemAvailable
                     > 40 GiB, both arms assembled with shas verified, deck model.path
                     absolute + existing — the spanl1 deployment-failure lesson)
  serve --what A|B   stop the guard, serve the arm's deck at 64gib via serve_deck.sh,
                     record the swap (the 391 probe inside serve_deck.sh is non-graded)
  fit --arm A|B      build + fit the 14 prompts per depth (12 main + control + needle +
                     arithmetic) through the arm's own /tokenize; write prompts-<arm>.json;
                     arm B's fitted shas must equal arm A's (fatal mismatch)
  run --arm A|B      3 interleaved reps of [m1..m12, c, n, a] per depth, greedy,
                     max_tokens 256, 10 s gaps; live program sha re-read before every
                     request; full text + content/reasoning/full shas recorded.
                     Resume-safe: completed (key, rep) pairs are skipped.
  restore-check      the restore evidence after the window: production sha back,
                     registration ready, 391, both units active, device held only by
                     the unit's MainPID
  gate               run gate_bd.py l2 on the data dir and write data/GATE.txt

All paths are relative to this file's directory (on the box: $HOME/apu-bd-deploy-20261204/l2).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import commonbd as cb  # noqa: E402
log = cb.log

DATA = os.path.join(HERE, "data")
URL = cb.URL
SERVE_DECK_SH = os.path.join(HERE, "serve_deck.sh")
CPTS_PRIOR = 2.7549  # chars/token on this box+model (apu192k bisection)

PLAN = None


def load_plan():
    global PLAN
    with open(os.path.join(HERE, "plan.json")) as fh:
        PLAN = json.load(fh)


def tokenize(text, model):
    return len(cb.http_json("/tokenize", {"model": model, "content": text},
                            timeout=1800)["tokens"])


def fit(model, builder, key, target, max_tokens, context, probes, band):
    """Size builder(chars) so the MEASURED token count is the largest value <= target the
    builder can produce, then require landing inside `band` (plan.json, per depth)."""
    cap = context - max_tokens
    chars = min(int(round(target * CPTS_PRIOR)), int(cap * CPTS_PRIOR))
    tol = max(4, int(target * 0.0005))
    best, best_text, seen, best_over = None, None, set(), None
    for _ in range(14):
        text = builder(chars)
        rec = {"key": key, "chars": chars, "tokens": tokenize(text, model),
               "sha256": cb.sha256_text(text)}
        probes.append(rec)
        seen.add(chars)
        if rec["tokens"] <= min(target, cap):
            if best is None or rec["tokens"] > best["tokens"]:
                best, best_text = rec, text
            if target - rec["tokens"] <= tol:
                break
            if best_over is not None and best_over["tokens"] - rec["tokens"] <= 32:
                break
            nxt = min(int(cap * CPTS_PRIOR),
                      chars + max(64, int((target - rec["tokens"]) * CPTS_PRIOR)))
        else:
            if best_over is None or rec["tokens"] < best_over["tokens"]:
                best_over = rec
            if best is not None and rec["tokens"] - best["tokens"] <= 32:
                break
            cpts = chars / float(rec["tokens"])
            nxt = max(1, chars - max(64, int((rec["tokens"] - min(target, cap)) * cpts)))
        if nxt in seen:
            break
        chars = nxt
    if best is None:
        raise SystemExit("cannot fit %s: target %d under cap %d (probes %s)"
                         % (key, target, cap, json.dumps(probes)))
    lo, hi = band
    if not (lo <= best["tokens"] <= hi):
        raise SystemExit("fit for %s landed at %d (target %d, band [%d,%d])"
                         % (key, best["tokens"], target, lo, hi))
    return best, best_text


# ---------------------------------------------------------------- the prompt set
def depth_specs(depth):
    """14 prompt specs for one depth: m1..m12, c (control), n (needle), a (arithmetic)."""
    prompt_for = cb.load_prompt_for(cb.DRIVER_DEFAULT)
    band = depth["band"]
    target = depth["target"]
    specs = []
    for i, seed in enumerate(depth["main_seeds"]):
        specs.append({"key": "m%d-s%d" % (i + 1, seed), "kind": "main", "seed": seed,
                      "builder": (lambda chars, s=seed: prompt_for(chars, s)),
                      "band": band, "target": target})
    specs.append({"key": "c", "kind": "control", "seed": depth["control_seed"],
                  "builder": (lambda chars, s=depth["control_seed"]: prompt_for(chars, s)),
                  "band": band, "target": target})
    nseed = depth["needle_seed"]
    sent = PLAN["needle_sent_tpl"].format(seed=nseed)
    specs.append({"key": "n", "kind": "needle", "seed": nseed,
                  "builder": (lambda chars, s=nseed:
                              sent + prompt_for(chars - len(sent) - 60, s) + PLAN["needle_q"]),
                  "band": band, "target": target})
    aseed = depth["arith_seed"]
    specs.append({"key": "a", "kind": "arith", "seed": aseed,
                  "builder": (lambda chars, s=depth["arith_seed"]:
                              prompt_for(chars - 60, s) + PLAN["arith_q"]),
                  "band": band, "target": target})
    return specs


def fit_phase(arm):
    model = PLAN["arms"][arm]["model"]
    p = PLAN["params"]
    ctx = int(PLAN["context_capacity"])
    out = {"arm": arm, "model": model, "fitted_utc": cb.now_utc(),
           "params": p, "context_capacity": ctx, "depths": {}, "all_measurements": []}
    for depth in PLAN["depths"]:
        name = depth["name"]
        fitted = []
        for sp in depth_specs(depth):
            rec, text = fit(model, sp["builder"], "%s.%s" % (name, sp["key"]), sp["target"],
                            int(p["max_tokens"]), ctx, out["all_measurements"], sp["band"])
            fitted.append({"key": sp["key"], "kind": sp["kind"], "seed": sp["seed"],
                           "chars": rec["chars"], "tokens": rec["tokens"],
                           "sha256": rec["sha256"], "text": text})
        out["depths"][name] = fitted
        log("arm %s %s: fitted %d prompts, tokens %s"
            % (arm, name, len(fitted), [f["tokens"] for f in fitted]))
    os.makedirs(DATA, exist_ok=True)
    path = os.path.join(DATA, "prompts-%s.json" % arm)
    with open(path, "w") as fh:
        json.dump(out, fh)
    # arm B identity: same tokenizer -> byte-identical prompts required
    if arm == "B" and os.path.exists(os.path.join(DATA, "prompts-A.json")):
        pa = json.load(open(os.path.join(DATA, "prompts-A.json")))
        bad = []
        for name in out["depths"]:
            for fa, fb in zip(pa["depths"][name], out["depths"][name]):
                if fa["sha256"] != fb["sha256"] or fa["tokens"] != fb["tokens"]:
                    bad.append("%s.%s" % (name, fa["key"]))
        if bad:
            cb.record({"rec": "refusal", "why": "prompt identity mismatch between arms",
                       "keys": bad, "utc": cb.now_utc()}, DATA)
            raise SystemExit("FATAL: arm B fitted prompts differ from arm A on %s" % bad)
        log("arm B prompt identity vs arm A: MATCH (all keys, shas + tokens)")
    return 0


def load_prompts(arm):
    path = os.path.join(DATA, "prompts-%s.json" % arm)
    if not os.path.exists(path):
        raise SystemExit("no prompts file for arm %s (run fit first)" % arm)
    doc = json.load(open(path))
    for name, fitted in doc["depths"].items():
        for f in fitted:
            if cb.sha256_text(f["text"]) != f["sha256"]:
                raise SystemExit("prompt file for arm %s corrupt at %s.%s" % (arm, name, f["key"]))
    return doc


# ---------------------------------------------------------------- one request
def chat_text(model, prompt, max_tokens, sess, temperature=0.0, timeout=1800):
    """One streaming chat completion with full text capture (content + reasoning)."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True}}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": sess})
    t0 = time.time()
    first, n, usage, finish = None, 0, None, None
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
                u = d["usage"]
                usage = {"prompt": u.get("prompt_tokens"),
                         "completion": u.get("completion_tokens"),
                         "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
        t1 = time.time()
        ct, rt = "".join(content), "".join(reasoning)
        return {"ok": True, "session": sess, "ttft_ms": round(1000 * ((first or t1) - t0), 1),
                "gen_s": round(t1 - (first or t1), 3), "chunks": n, "finish": finish,
                "usage": usage, "wall_ms": round(1000 * (t1 - t0), 1), "content": ct,
                "reasoning": rt,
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
                "finish": finish, "usage": None, "wall_ms": round(1000 * (t1 - t0), 1),
                "content": "".join(content), "reasoning": "".join(reasoning),
                "full_sha256": None,
                "error": "%s: %s%s" % (type(exc).__name__, str(exc)[:400],
                                       " body=" + body_txt if body_txt else "")}


# ---------------------------------------------------------------- phases
def phase_init(args):
    cb.precommit_marker(DATA, "tools/c2/apu-bd-deploy-20261204/l2")
    os.makedirs(DATA, exist_ok=True)
    bp = os.path.join(DATA, "baseline.json")
    if not os.path.exists(bp):
        b = {"utc": cb.now_utc(), "epoch": int(time.time()), "dmesg": cb.dmesg_faults(),
             "journal_since_epoch": cb.journal_errors(int(time.time()))}
        json.dump(b, open(bp, "w"), indent=1)
    cb.record({"rec": "init", "utc": cb.now_utc()}, DATA)
    return 0


def phase_preflight(args):
    want = PLAN["arms"]["A"]["program_sha256"]
    checks = {"phase": "preflight", "utc": cb.now_utc()}
    checks["hostname"] = subprocess.run(["hostname"], capture_output=True,
                                        text=True).stdout.strip()
    checks["units_active"] = cb.units_active()
    ex = cb.unit_execstart()
    checks["serve_has_device_profiling"] = "--device_profiling" in ex
    rb = cb.readback()
    checks["readback"] = rb
    holders, main_pid = cb.device_holders()
    checks["device_holders"] = holders
    checks["serve_main_pid"] = main_pid
    try:
        checks["readyz"] = urllib.request.urlopen(URL + "/readyz", timeout=10).status
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = repr(exc)[:120]
    try:
        st = cb.http_json("/v1/status", timeout=20)
        models = st.get("data", [])
        mm = next((m for m in models if m.get("id") == PLAN["arms"]["A"]["model"]), None)
        checks["registration"] = (mm or {}).get("loom", {}).get("registration")
        checks["compilation_errors"] = (mm or {}).get("loom", {}).get("compilation", {}).get("errors")
    except Exception as exc:  # noqa: BLE001
        checks["status"] = repr(exc)[:120]
    for arm in "AB":
        spec = PLAN["arms"][arm]
        deck = cb.expand(spec["deck"])
        prog = cb.expand(spec["program"])
        entry = {"deck_path": deck, "deck_exists": os.path.exists(deck),
                 "deck_sha256": cb.sha256_file(deck) if os.path.exists(deck) else None,
                 "program_path": prog, "program_exists": os.path.exists(prog),
                 "program_sha256": cb.sha256_file(prog) if os.path.exists(prog) else None,
                 "program_sha_expected": spec["program_sha256"]}
        try:
            mpath = json.load(open(deck))["model"]["path"]
            entry["deck_model_path"] = mpath
            # the server does NOT expand $HOME in a deck model.path (the spanl1
            # deployment failure #1) - require an absolute, existing path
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
          and rb["program_sha256"] == want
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
    cb.record({"rec": "preflight", "checks": checks, "utc": cb.now_utc()}, DATA)
    log("preflight: %s" % ("PASS" if ok else
                           "FAIL %s" % {k: v for k, v in checks.items()
                                        if k in ("units_active", "registration", "readyz",
                                                 "device_holders", "pass")}))
    return 0 if ok else 1


def phase_serve(args):
    what = args.what
    if what == "restore":
        deck = cb.expand(PLAN["service"]["production_deck"])
        model = PLAN["service"]["production_model"]
        label = "bdwin-l2-restore"
    else:
        arm = PLAN["arms"][what]
        deck = cb.expand(arm["deck"])
        model = arm["model"]
        label = "bdwin-l2-%s" % what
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
           "rc": r.returncode, "duration_s": round(time.time() - t0, 1), "tail": tail,
           "ok": ok}
    cb.record(rec, DATA)
    log("serve %s: rc=%d ok=%r (%.0fs)\n%s" % (what, r.returncode, ok,
                                               time.time() - t0, tail))
    if ok:
        return 0
    if what == "B":
        cb.record({"rec": "deploy_failed", "utc": cb.now_utc(), "detail": tail[-1500:]}, DATA)
    return 1


def phase_run(args):
    arm = args.arm
    model = PLAN["arms"][arm]["model"]
    want = PLAN["arms"][arm]["program_sha256"]
    p = PLAN["params"]
    reps = int(PLAN["reps"])
    gap = float(p["gap_s"])
    doc = load_prompts(arm)
    out_path = os.path.join(DATA, "l2-%s.jsonl" % arm)
    done = set()
    if os.path.exists(out_path):
        for line in open(out_path):
            r = json.loads(line)
            if r.get("ok") and r.get("rec") == "run":
                done.add((r["key"], r["rep"]))
    # the interleaved rep order: for rep in 1..reps: for key in [m1..m12, c, n, a]
    order = []
    for name in [d["name"] for d in PLAN["depths"]]:
        keys = [f["key"] for f in doc["depths"][name]]
        for rep in range(1, reps + 1):
            order.append((name, rep, keys))
    n = 0
    for name, rep, keys in order:
        for key in keys:
            if (key, rep) in done:
                log("%s %s rep%d: already done, skipping" % (arm, name, rep))
                continue
            f = next(x for x in doc["depths"][name] if x["key"] == key)
            live = cb.sha256_file(os.path.join(cb.readback()["package"], "program", "llm.loom"))
            if live != want:
                cb.record({"rec": "run", "arm": arm, "depth": name, "key": key, "rep": rep,
                           "ok": False, "error": "live program sha %s != expected %s"
                                    % (live[:16], want[:16])},
                          DATA, path=out_path)
                raise SystemExit("FATAL live sha drift before %s %s rep%d" % (name, key, rep))
            sess = "bdl2-%s-%s-r%d" % (arm, key, rep)
            log("%s %s %s rep%d: firing (tokens=%d)" % (arm, name, key, rep, f["tokens"]))
            t0 = time.time()
            r = chat_text(model, f["text"], int(p["max_tokens"]), sess,
                          float(p["temperature"]), int(p["timeout_s"]))
            rec = {"rec": "run", "arm": arm, "depth": name, "key": key, "kind": f["kind"],
                   "seed": f["seed"], "rep": rep, "model": model, "utc": cb.now_utc(),
                   "program_sha256_live": live, "text_sha256": f["sha256"],
                   "text_tokens": f["tokens"], "max_tokens": p["max_tokens"],
                   "temperature": p["temperature"],
                   **{k: r[k] for k in ("ok", "ttft_ms", "gen_s", "chunks", "finish",
                                        "usage", "wall_ms", "full_sha256")},
                   "content_sha": cb.content_sha(r["content"]) if r["ok"] else None,
                   "reasoning_sha": cb.sha256_text(r["reasoning"]) if r["ok"] else None,
                   "content": r["content"], "reasoning": r["reasoning"],
                   "error": r.get("error")}
            if r["ok"]:
                if f["kind"] == "needle":
                    want_s = PLAN["needle_want_tpl"].format(seed=f["seed"])
                    rec["probe"] = {"want": want_s,
                                    "in_content": want_s in r["content"],
                                    "in_reasoning": want_s in r["reasoning"]}
                    rec["probe_ok"] = rec["probe"]["in_content"] or rec["probe"]["in_reasoning"]
                elif f["kind"] == "arith":
                    in_c = re.search(r"(?<!\d)391(?!\d)", r["content"]) is not None
                    in_r = re.search(r"(?<!\d)391(?!\d)", r["reasoning"]) is not None
                    rec["probe"] = {"want": "391", "in_content": in_c, "in_reasoning": in_r}
                    rec["probe_ok"] = in_c or in_r
            with open(out_path, "a") as fh:
                fh.write(json.dumps(rec) + "\n")
            if not r["ok"]:
                log("%s %s %s rep%d: FAILED: %s" % (arm, name, key, rep,
                                                    (r.get("error") or "")[:200]))
                return 1
            log("%s %s %s rep%d: ok finish=%s ttft=%.0fms cached=%s outlen=%d (%.0fs)"
                % (arm, name, key, rep, r["finish"], r["ttft_ms"] or -1,
                   (r["usage"] or {}).get("cached"), len(r["content"]) + len(r["reasoning"]),
                   time.time() - t0))
            n += 1
            time.sleep(gap)  # 10 s between every request (plan.json params.gap_s)
    log("%s: %d new requests sent" % (arm, n))
    return 0


def phase_restore_check(args):
    prod = PLAN["service"]
    checks = {"phase": "restore-check", "utc": cb.now_utc()}
    rb = cb.readback()
    checks["program_sha256"] = rb["program_sha256"]
    checks["deck_sha256"] = rb["deck_sha256"]
    checks["memory_bytes"] = rb["memory_bytes"]
    checks["units_active"] = cb.units_active()
    try:
        checks["readyz"] = urllib.request.urlopen(URL + "/readyz", timeout=10).status
    except Exception as exc:  # noqa: BLE001
        checks["readyz"] = repr(exc)[:120]
    try:
        st = cb.http_json("/v1/status", timeout=20)
        models = st.get("data", [])
        mm = next((m for m in models if m.get("id") == prod["production_model"]), None)
        checks["model_listed"] = mm is not None
        checks["registration"] = (mm or {}).get("loom", {}).get("registration")
        checks["compilation_errors"] = (mm or {}).get("loom", {}).get("compilation", {}).get("errors")
    except Exception as exc:  # noqa: BLE001
        checks["status"] = repr(exc)[:120]
    try:
        answer = cb.probe_391(prod["production_model"])
        checks["probe_391"] = "391" in answer
        checks["probe_answer"] = answer[:120]
    except Exception as exc:  # noqa: BLE001
        checks["probe_391"] = False
        checks["probe_answer"] = repr(exc)[:200]
    holders, main_pid = cb.device_holders()
    checks["device_holders"] = holders
    checks["serve_main_pid"] = main_pid
    checks["device_held_only_by_unit"] = (len(holders) == 1
                                          and holders[0]["cmd"] == "loom-serve"
                                          and str(holders[0]["pid"]) == str(main_pid))
    checks["pass"] = (checks.get("program_sha256") == prod["production_program_sha256"]
                      and checks.get("registration") == "ready"
                      and checks.get("compilation_errors") == 0
                      and checks.get("model_listed") is True
                      and checks.get("readyz") == 200
                      and checks.get("probe_391") is True
                      and checks.get("units_active") == ["active", "active"]
                      and checks.get("device_held_only_by_unit") is True
                      and rb["memory_bytes"] == prod["memory_bytes"])
    cb.record({"rec": "restore", "checks": checks, "utc": cb.now_utc()}, DATA)
    log("restore-check: %s (sha=%s 391=%s)" % ("PASS" if checks["pass"] else "FAIL",
                                               str(checks.get("program_sha256"))[:12],
                                               checks.get("probe_391")))
    return 0 if checks["pass"] else 1


def phase_gate(args):
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "gate_bd.py"),
                        "l2", "--data", DATA, "--out", os.path.join(DATA, "GATE.txt")],
                       capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    return 0 if r.returncode in (0, 1) else r.returncode


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--phase", required=True,
                    choices=["init", "preflight", "serve", "fit", "run",
                             "restore-check", "gate"])
    ap.add_argument("--what", choices=["A", "B", "restore"], help="serve target")
    ap.add_argument("--arm", choices=["A", "B"], help="fit / run arm")
    args = ap.parse_args()
    load_plan()
    if args.phase == "serve" and not args.what:
        raise SystemExit("--what required for serve")
    if args.phase in ("fit", "run") and not args.arm:
        raise SystemExit("--arm required for %s" % args.phase)
    return {"init": phase_init, "preflight": phase_preflight, "serve": phase_serve,
            "fit": lambda a: fit_phase(args.arm), "run": phase_run,
            "restore-check": phase_restore_check, "gate": phase_gate}[args.phase](args)


if __name__ == "__main__":
    sys.exit(main())
