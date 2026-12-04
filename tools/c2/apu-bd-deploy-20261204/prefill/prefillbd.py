#!/usr/bin/env python3
"""prefillbd.py — prefill A/B driver for the apu-bd-deploy-20261204 window on strix-play.

Arm A (production, cap0 deck) vs arm B (composed BD, cap0 deck). Protocol: ../PLAN.md §3 +
plan.json (pre-registered, committed before any graded request). This file EXECUTES that
plan; it decides nothing — the verdict is gate_bd.py prefill.

  init               pre-registration marker + baseline
  preflight          box-state checks (same family as the L2 window; live sha must be A)
  serve --what A|B   stop guard, serve the arm's CAP0 deck at 64gib, record the swap
  fit --prompt 4k    fit the single 4,096-token prompt through the live arm's /tokenize
                     (seed 311); band [4048, 4096]; recorded in data/prompts.json
  run-pairs          the 16 pairs, order AB,BA,AB,...: before every request (warm or
                     graded) the live deck is checked against the requested arm and
                     re-served if it is not; 2 non-graded 4k warms after each serve;
                     graded request = 4k prompt, max_tokens 4, TTFT recorded.
                     Resume-safe per (arm, pair).
  conf126            fresh serve per arm (order A then B), 2 x 4k warms, then the
                     126k prompt (seed 321, band [125500, 126500], fit on the A
                     conf126 serve) as the FIRST 126k request on each serve; max_tokens 4
  restore-check      production sha back, registration ready, 391, units, device
  gate               run gate_bd.py prefill on the data dir and write data/GATE.txt

The metric is TTFT (request issued -> first non-empty content-or-reasoning chunk).
With max_tokens 4 (the 2026-12-04 correction; max_tokens 1 never emits its single token as a
chunk) that is a fresh prefill + one decode step, identical in shape for
both arms; cap0 means no prefix cache can hide a measurement.
"""
from __future__ import annotations

import argparse
import json
import os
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
CPTS_PRIOR = 2.7549
PROMPTS_PATH = os.path.join(DATA, "prompts.json")
SERVE_STATE = os.path.join(DATA, "serve-state.json")

PLAN = None


def load_plan():
    global PLAN
    with open(os.path.join(HERE, "plan.json")) as fh:
        PLAN = json.load(fh)


def tokenize(text, model):
    return len(cb.http_json("/tokenize", {"model": model, "content": text},
                            timeout=1800)["tokens"])


def fit(model, builder, key, target, max_tokens, context, probes, band):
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
        raise SystemExit("cannot fit %s: target %d under cap %d" % (key, target, cap))
    lo, hi = band
    if not (lo <= best["tokens"] <= hi):
        raise SystemExit("fit for %s landed at %d (target %d, band [%d,%d])"
                         % (key, best["tokens"], target, lo, hi))
    return best, best_text


def chat_text(model, prompt, max_tokens, sess, temperature=0.0, timeout=120):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": temperature, "stream": True,
            "stream_options": {"include_usage": True}}
    req = urllib.request.Request(URL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream",
                                          "X-Loom-Session": sess})
    t0 = time.time()
    first, usage, finish = None, None, None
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
            if dl.get("content") or dl.get("reasoning_content"):
                if first is None:
                    first = time.time()
            finish = ch.get("finish_reason") or finish
            if d.get("usage"):
                u = d["usage"]
                usage = {"prompt": u.get("prompt_tokens"),
                         "completion": u.get("completion_tokens"),
                         "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}
        t1 = time.time()
        return {"ok": first is not None, "ttft_ms": round(1000 * (first - t0), 1)
                if first else None, "finish": finish, "usage": usage,
                "wall_ms": round(1000 * (t1 - t0), 1)}
    except Exception as exc:  # noqa: BLE001
        t1 = time.time()
        body_txt = ""
        if hasattr(exc, "read"):
            try:
                body_txt = exc.read().decode("utf-8", "replace")[:600]
            except Exception:  # noqa: BLE001
                body_txt = ""
        return {"ok": False, "ttft_ms": None, "finish": finish, "usage": usage,
                "wall_ms": round(1000 * (t1 - t0), 1),
                "error": "%s: %s%s" % (type(exc).__name__, str(exc)[:300],
                                       " body=" + body_txt if body_txt else "")}


# ---------------------------------------------------------------- serve state
def live_arm():
    """Which arm's deck the live unit serves (from the unit file, not asserted)."""
    rb = cb.readback()
    for arm in "AB":
        if rb["deck_path"] == cb.expand(PLAN["arms"][arm]["deck"]):
            return arm, rb
    return None, rb


def ensure_serve(arm, need_warms):
    """Serve `arm` if the live deck is not its deck; run the 2 non-graded warms after
    every (re)serve. Returns the serve-state after the call."""
    cur, rb = live_arm()
    state = json.load(open(SERVE_STATE)) if os.path.exists(SERVE_STATE) else {"deck": None}
    if state.get("deck") != rb["deck_path"]:
        # unit was (re)served out-of-band: warms belong to the new serve
        state = {"deck": rb["deck_path"], "warms_done": 0}
    if cur != arm:
        phase_serve(arm)
        state = {"deck": cb.expand(PLAN["arms"][arm]["deck"]), "warms_done": 0}
        json.dump(state, open(SERVE_STATE, "w"))
        cur, rb = live_arm()
    if state.get("warms_done", 0) < need_warms:
        prompts = load_prompts()
        text = prompts["4k"]["text"]
        for w in range(state.get("warms_done", 0), need_warms):
            sess = "bdpf-%s-warm%d" % (arm, w + 1)
            r = chat_text(PLAN["arms"][arm]["model"], text, int(PLAN["prompt_4k"]["max_tokens"]), sess,
                          timeout=int(PLAN["prompt_4k"]["timeout_s"]))
            rec = {"rec": "warm", "arm": arm, "model": PLAN["arms"][arm]["model"],
                   "utc": cb.now_utc(), "program_sha256_live": rb["program_sha256"],
                   "text_sha256": prompts["4k"]["sha256"], **r}
            cb.record(rec, DATA)
            log("warm %s #d%d: ok=%s ttft=%sms (non-graded)" % (arm, w + 1, r["ok"],
                                                                r["ttft_ms"]))
            if not r["ok"]:
                raise SystemExit("warm failed: %s" % (r.get("error") or ""))
        state["warms_done"] = need_warms
        json.dump(state, open(SERVE_STATE, "w"))
    return state


def phase_serve(arm):
    if arm == "restore":
        deck = cb.expand(PLAN["service"]["production_deck"])
        model = PLAN["service"]["production_model"]
        label = "bdwin-pf-restore"
    else:
        spec = PLAN["arms"][arm]
        deck = cb.expand(spec["deck"])
        model = spec["model"]
        label = "bdwin-pf-%s" % arm
    mem = PLAN["service"]["memory_bytes"]
    if not os.path.exists(SERVE_DECK_SH):
        raise SystemExit("serve_deck.sh missing at %s" % SERVE_DECK_SH)
    cb.stop_guard()
    log("serve %s: %s %s %s" % (arm, deck, model, mem))
    t0 = time.time()
    r = subprocess.run(["bash", SERVE_DECK_SH, deck, model, mem, label],
                       capture_output=True, text=True, timeout=2400)
    out = (r.stdout + r.stderr).strip()
    tail = out[-2000:]
    ok = r.returncode == 0 and "OK:" in out
    cb.record({"rec": "swap", "what": arm, "utc": cb.now_utc(), "deck": deck,
               "deck_sha256": cb.sha256_file(deck), "model": model, "label": label,
               "rc": r.returncode, "duration_s": round(time.time() - t0, 1),
               "tail": tail, "ok": ok}, DATA)
    log("serve %s: rc=%d ok=%r (%.0fs)" % (arm, r.returncode, ok, time.time() - t0))
    if not ok:
        log(tail)
        raise SystemExit("serve %s failed" % arm)
    return 0


# ---------------------------------------------------------------- prompts
def fit_phase(args):
    which = args.prompt
    spec = PLAN["prompt_4k" if which == "4k" else "prompt_126k"]
    arm, rb = live_arm()
    if arm is None:
        raise SystemExit("live deck matches neither arm; cannot fit")
    prompt_for = cb.load_prompt_for(cb.DRIVER_DEFAULT)
    seed = spec["seed"]
    ctx = int(PLAN["context_capacity"])
    out = json.load(open(PROMPTS_PATH)) if os.path.exists(PROMPTS_PATH) else {"prompts": {}}
    if which in out["prompts"]:
        log("%s prompt already fitted: %s" % (which, out["prompts"][which]["sha256"][:16]))
        return 0
    rec, text = fit(PLAN["arms"][arm]["model"],
                    (lambda chars, s=seed: prompt_for(chars, s)),
                    which, spec["target"], int(spec["max_tokens"]), ctx,
                    out.setdefault("all_measurements", []), spec["band"])
    out["prompts"][which] = {"seed": seed, "target": spec["target"], "band": spec["band"],
                             "chars": rec["chars"], "tokens": rec["tokens"],
                             "sha256": rec["sha256"], "fitted_by_arm": arm,
                             "fitted_utc": cb.now_utc(), "text": text}
    json.dump(out, open(PROMPTS_PATH, "w"))
    log("fitted %s prompt: %d tokens (band %s), sha %s"
        % (which, rec["tokens"], spec["band"], rec["sha256"][:16]))
    return 0


def load_prompts(which="4k"):
    if not os.path.exists(PROMPTS_PATH):
        raise SystemExit("no prompts.json (run fit --prompt 4k first)")
    doc = json.load(open(PROMPTS_PATH))
    p = doc["prompts"][which]
    if cb.sha256_text(p["text"]) != p["sha256"]:
        raise SystemExit("prompts.json corrupt on %s" % which)
    return doc["prompts"]


# ---------------------------------------------------------------- one graded request
def graded_request(arm, index, kind, which):
    prompts = load_prompts(which)
    p = prompts[which]
    spec = PLAN["prompt_4k" if which == "4k" else "prompt_126k"]
    ensure_serve(arm, int(PLAN["warms_per_serve"]))
    _, rb = live_arm()
    if rb["program_sha256"] != PLAN["arms"][arm]["program_sha256"]:
        raise SystemExit("FATAL live program sha drift before %s %s" % (kind, arm))
    sess = "bdpf-%s-%s-%d" % (arm, which, index)
    t0 = time.time()
    r = chat_text(PLAN["arms"][arm]["model"], p["text"], int(spec["max_tokens"]), sess,
                  float(spec["temperature"]), int(spec["timeout_s"]))
    rec = {"rec": "request", "kind": kind, "arm": arm, "index": index, "which": which,
           "model": PLAN["arms"][arm]["model"], "utc": cb.now_utc(),
           "program_sha256_live": rb["program_sha256"], "deck_path": rb["deck_path"],
           "text_sha256": p["sha256"], "fitted_tokens": p["tokens"],
           **{k: r[k] for k in ("ok", "ttft_ms", "finish", "usage", "wall_ms")},
           "error": r.get("error")}
    cb.record(rec, DATA)
    log("%s %s %s: ok=%s ttft=%sms cached=%s prompt=%s (%.0fs)"
        % (kind, arm, which, r["ok"], r["ttft_ms"],
           (r.get("usage") or {}).get("cached"),
           (r.get("usage") or {}).get("prompt"), time.time() - t0))
    if not r["ok"]:
        raise SystemExit("graded %s %s failed: %s" % (kind, arm, r.get("error")))
    return rec


def phase_run_pairs(args):
    gap = float(PLAN["gap_s"])
    n_pairs = int(PLAN["pairs"])
    done = set()
    for line in open(os.path.join(DATA, "records.jsonl")) if os.path.exists(
            os.path.join(DATA, "records.jsonl")) else []:
        r = json.loads(line)
        if r.get("rec") == "request" and r.get("kind") == "graded" and r.get("ok"):
            done.add((r["arm"], r["index"]))
    for i in range(1, n_pairs + 1):
        first = "A" if i % 2 == 1 else "B"
        second = "B" if first == "A" else "A"
        for arm in (first, second):
            if (arm, i) in done:
                log("pair %d arm %s: already done, skipping" % (i, arm))
                continue
            graded_request(arm, i, "graded", "4k")
            time.sleep(gap)
    log("pairs complete")
    return 0


def phase_conf126(args):
    doc = json.load(open(PROMPTS_PATH)) if os.path.exists(PROMPTS_PATH) else None
    if not doc or "126k" not in doc.get("prompts", {}):
        fit_phase(argparse.Namespace(prompt="126k"))
    recs = cb.load_records(DATA)
    for arm in "AB":
        if any(r.get("rec") == "request" and r.get("kind") == "conf126"
               and r.get("arm") == arm and r.get("ok") for r in recs):
            log("conf126 %s: already done, skipping" % arm)
            continue
        # fresh serve per arm: force a (re)serve even if the deck already matches
        if os.path.exists(SERVE_STATE):
            os.remove(SERVE_STATE)
        phase_serve(arm)
        graded_request(arm, 0, "conf126", "126k")
    return 0


def phase_init(args):
    cb.precommit_marker(DATA, "tools/c2/apu-bd-deploy-20261204/prefill")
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
    # both CAP0 decks + both programs assembled
    for arm in "AB":
        spec = PLAN["arms"][arm]
        deck = cb.expand(spec["deck"])
        prog = cb.expand(spec["program"])
        entry = {"deck_path": deck, "deck_exists": os.path.exists(deck),
                 "deck_sha256": cb.sha256_file(deck) if os.path.exists(deck) else None,
                 "prefix_cache_capacity": json.load(open(deck)).get("definition", {})
                                            .get("prefix_cache_capacity")
                 if os.path.exists(deck) else None,
                 "program_sha256": cb.sha256_file(prog) if os.path.exists(prog) else None,
                 "program_sha_expected": spec["program_sha256"]}
        try:
            mpath = json.load(open(deck))["model"]["path"]
            entry["deck_model_path_ok"] = (
                mpath.startswith("/") and "$" not in mpath and os.path.exists(mpath))
        except Exception:  # noqa: BLE001
            entry["deck_model_path_ok"] = False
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
          and all(checks["arm_%s" % a]["prefix_cache_capacity"] == 0 for a in "AB")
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
    except Exception as exc:  # noqa: BLE001
        checks["probe_391"] = False
    holders, main_pid = cb.device_holders()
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
                        "prefill", "--data", DATA, "--out", os.path.join(DATA, "GATE.txt")],
                       capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.stderr:
        sys.stderr.write(r.stderr)
    return 0 if r.returncode in (0, 1) else r.returncode


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--phase", required=True,
                    choices=["init", "preflight", "serve", "fit", "run-pairs",
                             "conf126", "restore-check", "gate"])
    ap.add_argument("--what", choices=["A", "B", "restore"], help="serve target")
    ap.add_argument("--prompt", choices=["4k", "126k"], help="fit target")
    args = ap.parse_args()
    load_plan()
    if args.phase == "serve":
        if not args.what:
            raise SystemExit("--what required for serve")
        return phase_serve(args.what)
    if args.phase == "fit" and not args.prompt:
        raise SystemExit("--prompt required for fit")
    return {"init": phase_init, "preflight": phase_preflight, "fit": fit_phase,
            "run-pairs": phase_run_pairs, "conf126": phase_conf126,
            "restore-check": phase_restore_check, "gate": phase_gate}[args.phase](args)


if __name__ == "__main__":
    sys.exit(main())
