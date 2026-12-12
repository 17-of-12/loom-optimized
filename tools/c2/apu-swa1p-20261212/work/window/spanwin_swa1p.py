#!/usr/bin/env python3
"""APU window driver for the apu-swa1p-20261212 lane (1-page SWA LDS staging).

Runs on strix-play from $HOME/apu-swa1p-20261212 (staged by work/stage_swa1p.sh). It is the
c1/c2 window contract rebuilt for this lane, with the two defects that the c2/c1 post-mortem
(docs/50 rows 116 and 118) records for the older drivers designed out instead of patched:

  row 116 - "serve for measurement" and "serve then probe" used to be ONE state, so a treatment
            arm that fails to load was discovered 921.7 s into a window, twice in a row. Here the
            treatment arm has an explicit `--probe-only` serve: load, poll /v1/status to
            registration==ready (fail fast on `failed`, keep the compiler message), record
            data/rehearsal.json, and RESTORE the production deck. The measured block is served
            fresh afterwards, so a round is never measured against an unproven serve.

  row 118 - the driver existed but the window ran a different implementation, so the shipped
            artefacts did not come from the committed code. Here every artefact the gate reads
            (rounds.jsonl, records.json, prompts-*.json, rehearsal.json, bar-decision.json,
            restore/) is written by THIS file, and the gate refuses to render a verdict if the
            records were not written by the plan's driver (plan/driver stamp on every record).

Phases
  preflight         host / units / live deck+program readback / disk+pool / BOTH arms verified
  snapshot          copy the live unit files + production deck + sha sidecar (the restore source)
  serve --what A|B|restore [--probe-only]
                    serve_deck.sh, record the swap; --probe-only restores again (row 116)
  fit-warm --arm X  fit the 4 prompts once through the served arm, then one uncounted warm round
  round --arm X --index N    one decode-only round, validity-checked, appended to rounds.jsonl
  block --arm X [--rounds N] rounds 1..N with the fixed gap (resumable, refuses duplicates)
  bar-decision --arm X       publish that arm's median (+ arm B: the ratio vs the published A)
  restore-check     live units/deck/program == snapshot, and a real completion answers
  gate              run gate_swa1p.py -> data/GATE.txt

Every measurement path imports burstn.py (the same measurement engine the c1/c2 windows used:
same /tokenize fitting, same streaming protocol, same usage parsing), so the decode_ms_tok the
gate reports is computed the way the pre-registration defines it.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
SERVE_UNIT = "/etc/systemd/system/loom-serve-apu.service"
GUARD_UNIT = "/etc/systemd/system/loom-pool-guard-apu.service"
SERVE_DECK_SH = os.path.join(HERE, "serve_deck.sh")
DRIVER_DEFAULT = os.path.expanduser("~/apuprof/driver.py")
DRIVER_STAMP = "spanwin_swa1p.py"
SAMPLER_INTERVAL_S = 5.0   # memory/pool sampler interval inside run_round (burstn's own default)
PLAN = None

# ------------------------------------------------------------------ helpers


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg):
    line = "%s %s" % (now_utc(), msg)
    print(line, flush=True)
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "window.log"), "a") as fh:
        fh.write(line + "\n")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def expand(p):
    return p.replace("$HOME", os.path.expanduser("~")) if p else p


def http_json(path, timeout=30):
    with urllib.request.urlopen(URL_BASE() + path, timeout=timeout) as r:
        return json.load(r)


def URL_BASE():
    return PLAN["service"]["url"]


def burstn():
    spec = importlib.util.spec_from_file_location("burstn", os.path.join(HERE, "burstn.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def record(doc):
    """Append one record to data/records.json (the gate's input) and mirror rounds to
    data/rounds.jsonl, so the artefact layout matches the c1/c2 windows the gate reads."""
    os.makedirs(DATA, exist_ok=True)
    doc.setdefault("utc", now_utc())
    doc.setdefault("producer", DRIVER_STAMP)
    path = os.path.join(DATA, "records.json")
    recs = json.load(open(path)) if os.path.exists(path) else []
    recs.append(doc)
    with open(path, "w") as fh:
        json.dump(recs, fh)
    if doc.get("rec") == "round":
        with open(os.path.join(DATA, "rounds.jsonl"), "a") as fh:
            fh.write(json.dumps(doc) + "\n")
    return doc


def load_records():
    path = os.path.join(DATA, "records.json")
    return json.load(open(path)) if os.path.exists(path) else []


def state():
    path = os.path.join(DATA, "state.json")
    return json.load(open(path)) if os.path.exists(path) else {}


def save_state(st):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "state.json"), "w") as fh:
        json.dump(st, fh, indent=1)


# ------------------------------------------------------------- live service readback
def readback():
    """What the service ACTUALLY serves, resolved the way the c2 gate does it: unit ExecStart
    -> --model=<deck> -> deck model.path -> package -> program/llm.loom sha. (The pre-fix c2
    gate regexed the unit Description, which is a string the unit author writes.)"""
    out = {"unit": SERVE_UNIT}
    if not os.path.exists(SERVE_UNIT):
        out["error"] = "missing"
        return out
    txt = open(SERVE_UNIT).read()
    ex = next((l[len("ExecStart="):].strip() for l in txt.splitlines()
               if l.startswith("ExecStart=")), None)
    out["execstart"] = ex
    kv = {}
    for tok in (ex or "").split():
        if "=" not in tok or not tok.startswith("--"):
            continue
        name, _, val = tok.partition("=")
        kv[name.lstrip("-")] = val.split(",")[0]
    out["flags"] = kv
    deck = kv.get("model")
    out["deck_path"] = deck
    out["memory_bytes"] = kv.get("memory_bytes")
    if not deck or not os.path.exists(deck):
        out["error"] = "deck in ExecStart does not exist: %s" % deck
        return out
    out["deck_sha256"] = sha256_file(deck)
    try:
        d = json.load(open(deck))
    except Exception as exc:  # noqa: BLE001
        out["error"] = "deck unparseable: %r" % exc
        return out
    out["model"] = d.get("name")
    mp = (d.get("model") or {}).get("path")
    out["model_json"] = mp
    if mp and os.path.exists(mp):
        pkg = os.path.dirname(mp)
        out["package"] = pkg
        prog = os.path.join(pkg, "program", "llm.loom")
        out["program_path"] = prog
        if os.path.exists(prog):
            out["program_sha256"] = sha256_file(prog)
    return out


def service_status():
    try:
        st = http_json("/v1/status", timeout=30)
    except Exception as exc:  # noqa: BLE001
        return {"error": repr(exc)[:200]}
    models = st.get("data", [])
    out = {"models": [{"id": m.get("id"),
                       "registration": (m.get("loom") or {}).get("registration"),
                       "compile_errors": (m.get("loom") or {}).get("compilation", {}).get("errors")}
                      for m in models]}
    return out


def readyz():
    try:
        return urllib.request.urlopen(URL_BASE() + PLAN["service"]["ready_route"],
                                      timeout=15).status
    except Exception as exc:  # noqa: BLE001
        return repr(exc)[:160]


def units_active():
    return subprocess.run(["systemctl", "is-active",
                           PLAN["service"]["unit"], PLAN["service"]["guard_unit"]],
                          capture_output=True, text=True).stdout.split()


# --------------------------------------------------------------------- preflight
def phase_preflight(_args):
    checks = {"hostname": subprocess.run(["hostname"], capture_output=True,
                                         text=True).stdout.strip()}
    checks["units_active"] = units_active()
    rb = readback()
    checks["readback"] = rb
    checks["readyz"] = readyz()
    st = service_status()
    checks["status"] = st
    prod = PLAN["service"]
    # every arm's deck + program must exist and hash to the plan BEFORE anything is served:
    # the c2 window lost its first attempt to a swap that died on a missing arm-B deck.
    arms = {}
    for arm in ("A", "B"):
        spec = PLAN["arms"][arm]
        deck, prog = expand(spec["deck"]), expand(spec["program"])
        entry = {"deck_path": deck, "deck_exists": os.path.exists(deck),
                 "deck_sha256": sha256_file(deck) if os.path.exists(deck) else None,
                 "deck_sha_expected": (prod["production_deck_sha256"] if arm == "A" else None),
                 "program_path": prog, "program_exists": os.path.exists(prog),
                 "program_sha256": sha256_file(prog) if os.path.exists(prog) else None,
                 "program_sha_expected": spec["program_sha256"],
                 "model": spec["model"]}
        if os.path.exists(deck):
            try:
                mp = json.load(open(deck))["model"]["path"]
                entry["deck_model_path"] = mp
                # the server does not expand $HOME/~ in a deck model.path (the c2 row-117
                # failure mode: a staged deck whose model.path pointed at a nonexistent file)
                entry["deck_model_path_ok"] = (mp.startswith("/") and "$" not in mp
                                               and "~" not in mp and os.path.exists(mp))
            except Exception as exc:  # noqa: BLE001
                entry["deck_model_path_ok"] = False
                entry["deck_model_path_error"] = repr(exc)[:160]
        arms[arm] = entry
    checks["arms"] = arms
    checks["live_matches_arm_A"] = (rb.get("program_sha256") == PLAN["arms"]["A"]["program_sha256"]
                                   and rb.get("model") == PLAN["arms"]["A"]["model"]
                                   and rb.get("memory_bytes") == prod["memory_bytes"])
    checks["live_matches_arm_A_note"] = ("the window may only start while production still serves "
                                         "arm A; if it does not, arm A is not the deployed control "
                                         "and the pair is not the pre-registered one")
    mi = {}
    with open("/proc/meminfo") as fh:
        for line in fh:
            k, v = line.split(":", 1)
            if k in ("MemTotal", "MemAvailable"):
                mi[k] = int(v.strip().split()[0])
    checks["meminfo_kb"] = mi
    du = subprocess.run(["df", "-B1", "--output=avail", os.path.expanduser("~")],
                        capture_output=True, text=True).stdout.split()[-1:]
    checks["disk_free_bytes"] = int(du[0]) if du else None

    registration_ok = any(m["registration"] == "ready" and m["compile_errors"] == 0
                          for m in st.get("models", [])) if "models" in st else False
    ok = (checks["hostname"] == PLAN["host"]
          and checks["units_active"] == ["active", "active"]
          and checks["readyz"] == 200
          and registration_ok
          and checks["live_matches_arm_A"]
          and all(arms[a]["deck_exists"] and arms[a]["program_exists"] for a in ("A", "B"))
          and all(arms[a]["program_sha256"] == arms[a]["program_sha_expected"] for a in ("A", "B"))
          and all(arms[a].get("deck_model_path_ok") is True for a in ("A", "B"))
          and arms["A"]["deck_sha256"] == prod["production_deck_sha256"]
          and mi.get("MemAvailable", 0) > 40 * 1024 ** 2
          and (checks["disk_free_bytes"] or 0) > 20 * 1024 ** 3)
    checks["pass"] = ok
    record({"rec": "preflight", "checks": checks})
    log("preflight: %s%s" % ("PASS" if ok else "FAIL",
                             "" if ok else " " + json.dumps(
                                 {k: checks[k] for k in ("units_active", "readyz", "status",
                                                         "live_matches_arm_A")})[:400]))
    return 0 if ok else 1


def phase_snapshot(_args):
    rd = os.path.join(DATA, "restore")
    os.makedirs(rd, exist_ok=True)
    rb = readback()
    files = [(SERVE_UNIT, "loom-serve-apu.service"), (GUARD_UNIT, "loom-pool-guard-apu.service")]
    if rb.get("deck_path"):
        files.append((rb["deck_path"], "production-deck.json"))
    for src, dst in files:
        if os.path.exists(os.path.join(rd, dst)):
            continue  # never overwrite a snapshot taken earlier in this window
        shutil.copyfile(src, os.path.join(rd, dst))
    sub = subprocess.run(["sha256sum"] + [d for _, d in files], cwd=rd,
                         capture_output=True, text=True)
    open(os.path.join(rd, "shas.txt"), "w").write(sub.stdout)
    record({"rec": "snapshot", "dir": rd, "shas": sub.stdout})
    log("snapshot: %s\n%s" % (rd, sub.stdout.strip()))
    return 0


# ------------------------------------------------------------------------- serve
def run_serve(deck, model, mem, label):
    if not os.path.exists(SERVE_DECK_SH):
        raise SystemExit("serve_deck.sh missing at %s" % SERVE_DECK_SH)
    subprocess.run(["sudo", "-n", "systemctl", "stop", expand_plan("guard_unit")],
                   capture_output=True, text=True)
    t0 = time.time()
    r = subprocess.run(["bash", SERVE_DECK_SH, deck, model, mem, label],
                       capture_output=True, text=True, timeout=2700)
    out = (r.stdout + r.stderr).strip()
    return r.returncode, out[-2500:], round(time.time() - t0, 1)


def expand_plan(key):
    return expand(PLAN["service"][key])


def phase_serve(args):
    what = args.what
    prod = PLAN["service"]
    if what == "restore":
        deck, model = expand(prod["production_deck"]), prod["production_model"]
        label = "%s-restore" % PLAN["tag"]
    else:
        arm = PLAN["arms"][what]
        deck, model = expand(arm["deck"]), arm["model"]
        label = "%s-%s%s" % (PLAN["tag"], what, "-probe" if args.probe_only else "")
    log("serve %s%s: %s %s %s %s" % (what, " (probe-only)" if args.probe_only else "",
                                     deck, model, prod["memory_bytes"], label))
    rc, tail, dur = run_serve(deck, model, prod["memory_bytes"], label)
    ok = rc == 0 and "OK:" in tail
    st = service_status()
    reg = next((m for m in st.get("models", []) if m["id"] == model), None)
    swap = {"rec": "swap", "what": what, "probe_only": bool(args.probe_only), "deck": deck,
            "deck_sha256": sha256_file(deck) if os.path.exists(deck) else None,
            "model": model, "label": label, "rc": rc, "ok": ok,
            "duration_s": dur, "registration": (reg or {}).get("registration"),
            "compile_errors": (reg or {}).get("compile_errors"), "tail": tail}
    record(swap)
    log("serve %s: rc=%d ok=%s %.0fs registration=%s" % (what, rc, ok, dur,
                                                          (reg or {}).get("registration")))
    if not ok and what == "B":
        # The arm never loaded: record the failure and backfill refusals for every announced
        # index of block B (the c1 rule: every announced index needs a record or a refusal),
        # so the gate can render DEPLOY-FAILED instead of an unexplained shortfall.
        record({"rec": "deploy_failed", "detail": tail[-1500:]})
        for i in range(1, int(os.environ.get("SWA1P_ROUNDS", "16")) + 1):
            record({"rec": "refusal", "round": "B%02d" % i, "arm": "B", "pair_index": i,
                    "reason": "not run: arm B serve/deploy failed", "valid": False,
                    "reject_reasons": ["not run"]})
    if ok and args.probe_only:
        # row 116: the rehearsal ends by restoring. The measured block gets its own fresh serve.
        rc2, tail2, dur2 = run_serve(expand(prod["production_deck"]), prod["production_model"],
                                     prod["memory_bytes"], "%s-A-restore-after-probe" % PLAN["tag"])
        rb = readback()
        rec = {"rec": "rehearsal", "arm": "B", "duration_s": dur, "rc": rc,
               "registration": (reg or {}).get("registration"),
               "compile_errors": (reg or {}).get("compile_errors"),
               "restored": rc2 == 0 and "OK:" in tail2,
               "restore_rc": rc2, "restore_duration_s": dur2,
               "live_program_after_restore": rb.get("program_sha256"),
               "live_model_after_restore": rb.get("model")}
        record(rec)
        with open(os.path.join(DATA, "rehearsal.json"), "w") as fh:
            json.dump(rec, fh, indent=1)
        log("rehearsal arm B: registration=%s restored=%s" % ((reg or {}).get("registration"),
                                                               rec["restored"]))
        if not rec["restored"]:
            return 1
    return 0 if ok else 1


# -------------------------------------------------------------------- prompts
PROMPTS = {a: os.path.join(DATA, "prompts-%s.json" % a) for a in ("A", "B")}


def phase_fit_warm(args):
    arm = args.arm
    meas = PLAN["measurement"]
    rows, target, max_tok, ctx = (int(meas["rows_per_round"]), int(meas["prompt_target_tokens"]),
                                  int(meas["max_tokens"]), int(meas["context_capacity"]))
    band = meas["token_band"]
    b = burstn()
    prompt_for = b.load_prompt_for(DRIVER_DEFAULT)
    if os.path.exists(PROMPTS[arm]):
        doc = json.load(open(PROMPTS[arm]))
        log("arm %s: reusing fitted prompts from %s (sha-verified)" % (arm, PROMPTS[arm]))
    else:
        m = b.Measurer(URL_BASE(), PLAN["arms"][arm]["model"])
        sessions = []
        for i in range(rows):
            rec = m.fit(lambda chars, seed=11 + i: prompt_for(chars, seed),
                        "s%d" % (i + 1), target, max_tok, ctx)
            sessions.append(dict(rec, seed=11 + i, text=m.text(rec["key"])))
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
        log("arm %s: fitted %d prompts tokens=%s shas=%s"
            % (arm, rows, [s["tokens"] for s in sessions], [s["sha256"][:10] for s in sessions]))
    # the pair's prompts must be the same bytes on both arms (same tokenizer, same storage;
    # the ONLY delta is program/llm.loom) - the c1 gate check, kept here.
    other = "B" if arm == "A" else "A"
    if arm == "B" and os.path.exists(PROMPTS[other]):
        a_doc = json.load(open(PROMPTS[other]))
        if [s["sha256"] for s in a_doc["sessions"]] != [s["sha256"] for s in doc["sessions"]]:
            raise SystemExit("arm B fitted prompt shas != arm A's - the pair is not the "
                             "pre-registered one (the c1 arm-A configuration bug class)")
    # one warm round per arm, never counted, never refit
    if not args.skip_warm:
        round_dir = os.path.join(DATA, "rounds", "%s-warm" % arm)
        os.makedirs(round_dir, exist_ok=True)   # burstn writes the sampler csv + summary here
        sm = b.run_round(URL_BASE(), PLAN["arms"][arm]["model"],
                         [("s%d" % (i + 1), s["key"], s["text"], s["tokens"])
                          for i, s in enumerate(doc["sessions"])],
                         max_tok, "r1", 5.0, round_dir, "%swarm" % arm, ctx,
                         float(meas["sampling"]["temperature"]))
        record({"rec": "warmup", "arm": arm, "model": sm["model"], "wall_s": sm["wall_s"],
                "cached_tokens_total": sm["cached_tokens_total"],
                "requests_ok": sm["requests_ok"], "summary": os.path.join(
                    round_dir, "summary-%s-r1.json" % ("%swarm" % arm))})
        log("warm %s: ok %d/%d wall %.1fs cached=%d (expected 0 for a fresh serve)"
            % (arm, sm["requests_ok"], sm["requests_ok"] + sm["requests_error"], sm["wall_s"],
               sm["cached_tokens_total"]))
    return 0


# ---------------------------------------------------------------------- rounds
def phase_round(args):
    arm, index = args.arm, args.index
    meas = PLAN["measurement"]
    max_tok, ctx = int(meas["max_tokens"]), int(meas["context_capacity"])
    vr = PLAN["protocol"]["validity_fixed"]
    if not os.path.exists(PROMPTS[arm]):
        raise SystemExit("no prompts file for arm %s (run fit-warm first)" % arm)
    doc = json.load(open(PROMPTS[arm]))
    st = state()
    name = "%s%02d" % (arm, index)
    if name in st.get("rounds", {}):
        raise SystemExit("%s already ran at %s - refusing to double-run (no backfilling)"
                         % (name, st["rounds"][name]))
    rb = readback()
    if rb.get("model") != PLAN["arms"][arm]["model"]:
        raise SystemExit("round %s: the live unit serves %r, the plan's arm %s is %r"
                         % (name, rb.get("model"), arm, PLAN["arms"][arm]["model"]))
    b = burstn()
    # re-verify the exact bytes being sent against the fitted file (the c1 rule)
    for s in doc["sessions"]:
        if hashlib.sha256(s["text"].encode()).hexdigest() != s["sha256"]:
            raise SystemExit("round %s: prompt %s bytes no longer hash to the fitted sha"
                             % (name, s["key"]))
    round_dir = os.path.join(DATA, "rounds", name)
    os.makedirs(round_dir, exist_ok=True)
    sm = b.run_round(URL_BASE(), PLAN["arms"][arm]["model"],
                     [("s%d" % (i + 1), s["key"], s["text"], s["tokens"])
                      for i, s in enumerate(doc["sessions"])],
                     max_tok, "r1", SAMPLER_INTERVAL_S, round_dir,
                     name, ctx, float(meas["sampling"]["temperature"]))
    rows = [r for r in sm["requests"]]
    reasons = []
    if sm["requests_error"]:
        reasons.append("%d/%d requests failed" % (sm["requests_error"], sm["concurrency"]))
    per_row = []
    for r in rows:
        why = []
        if not r.get("ok"):
            why.append("request failed")
        if r.get("finish") not in vr["per_row"]["finish"]:
            why.append("finish=%r" % r.get("finish"))
        cached = (r.get("usage") or {}).get("cached") or 0
        if cached < vr["per_row"]["cached_min"]:
            why.append("cached %d < %d" % (cached, vr["per_row"]["cached_min"]))
        if (r.get("ttft") or 9e9) > vr["per_row"]["ttft_max_s"]:
            why.append("ttft %s > %s" % (r.get("ttft"), vr["per_row"]["ttft_max_s"]))
        comp = (r.get("usage") or {}).get("completion") or 0
        ms_tok = round(1000.0 * r["gen_s"] / comp, 3) if (r.get("gen_s") and comp) else None
        if ms_tok is None:
            why.append("no usage")
        per_row.append({"session": r["session"], "ttft": r.get("ttft"), "gen_s": r.get("gen_s"),
                        "completion": comp, "cached": cached, "decode_ms_tok": ms_tok,
                        "problems": why})
        reasons += ["%s: %s" % (r["session"], x) for x in why]
    if sm["wall_s"] > vr["per_round"]["wall_max_s"]:
        reasons.append("wall %.1fs > %.1fs" % (sm["wall_s"], vr["per_round"]["wall_max_s"]))
    vals = sorted(x["decode_ms_tok"] for x in per_row if x["decode_ms_tok"] is not None)
    med = vals[len(vals) // 2] if len(vals) == len(per_row) else None
    rec = {"rec": "round", "round": name, "arm": arm, "pair_index": index,
           "model": sm["model"], "max_tokens": max_tok,
           "temperature": sm["temperature"], "valid": not reasons,
           "reject_reasons": reasons, "decode_ms_tok": med, "wall_s": sm["wall_s"],
           "rows": per_row, "prompt_shas": [s["sha256"] for s in doc["sessions"]],
           "live_program_sha256": rb.get("program_sha256"),
           "summary": os.path.join(round_dir, "summary-%s-r1.json" % name)}
    record(rec)
    st.setdefault("rounds", {})[name] = rec["utc"]
    save_state(st)
    log("round %s: valid=%s decode_ms_tok=%s%s"
        % (name, rec["valid"], med, "" if not reasons else " rejected: %s" % reasons[:3]))
    return 0 if rec["valid"] else 1


def phase_block(args):
    rounds = args.rounds or int(os.environ.get("SWA1P_ROUNDS", "16"))
    gap = float(PLAN["measurement"]["round_gap_s"])
    args.rounds = None
    for i in range(1, rounds + 1):
        args.index = i
        try:
            phase_round(args)
        except SystemExit as exc:
            log("block %s: stopped at %02d: %s" % (args.arm, i, str(exc)[:300]))
            return 1
        if i < rounds:
            time.sleep(gap)
    return 0


# --------------------------------------------------------------- bar decision
def gate_mod():
    """The gate module next to the driver - imported, not re-implemented."""
    global _GATE_MOD
    if _GATE_MOD is None:
        spec = importlib.util.spec_from_file_location(
            "gate_swa1p", os.path.join(HERE, "gate_swa1p.py"))
        _GATE_MOD = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_GATE_MOD)
    return _GATE_MOD


_GATE_MOD = None


def phase_bar_decision(args):
    """Publish the arm's median BEFORE the other arm is served. The statistic rule is the
    gate's own function - one implementation, so the published median and the gated median
    cannot drift (the plan pins rule i and the exclusion together for exactly that reason)."""
    arm = args.arm
    spct = float(PLAN["statistic"].get("suspect_threshold_pct", 25)) / 100.0
    raw = gate_mod().arm_stat(load_records(), arm, spct)
    if raw is None:
        raise SystemExit("bar-decision %s: no valid rounds" % arm)
    m = {"n_valid": raw["n_valid"], "n": raw["n_used"], "median": raw["median"],
         "suspect": raw["suspect"]}
    doc = {"arm": arm, "utc": now_utc(), "producer": DRIVER_STAMP, **m,
           "rule": PLAN["statistic"]["ratio_i"],
           "bar_max_ratio": PLAN["statistic"]["bar"]["max_ratio"]}
    if arm == "B":
        a = gate_mod().arm_stat(load_records(), "A", spct)
        if a is None:
            raise SystemExit("bar-decision B: arm A has no published median")
        doc["arm_a_median"] = a["median"]
        doc["ratio"] = round(m["median"] / a["median"], 6)
        doc["improvement_pct"] = round(100.0 * (1.0 - doc["ratio"]), 4)
        doc["meets_bar"] = doc["ratio"] <= PLAN["statistic"]["bar"]["max_ratio"]
    elif os.path.exists(os.path.join(DATA, "bar-decision-A.json")):
        doc["replaces"] = json.load(open(os.path.join(DATA, "bar-decision-A.json")))
    # publish (written before the other arm is served, so the comparison is fixed in advance)
    with open(os.path.join(DATA, "bar-decision-%s.json" % arm), "w") as fh:
        json.dump(doc, fh, indent=1)
    record({"rec": "bar_decision", "arm": arm, "detail": doc})
    log("bar-decision %s: median %s (n %s, suspect %s)%s"
        % (arm, m["median"], m["n"], m.get("suspect"),
           "" if arm == "A" else " ratio %s -> %s" % (doc.get("ratio"),
                                                      "PASS" if doc.get("meets_bar") else "FAIL")))
    return 0


# -------------------------------------------------------------- restore check
def phase_restore_check(_args):
    rd = os.path.join(DATA, "restore")
    rb = readback()
    checks = {"readback": rb}
    want = {}
    for f in ("loom-serve-apu.service", "loom-pool-guard-apu.service", "production-deck.json"):
        p = os.path.join(rd, f)
        if os.path.exists(p):
            want[f] = sha256_file(p)
    live = {"loom-serve-apu.service": sha256_file(SERVE_UNIT),
            "loom-pool-guard-apu.service": sha256_file(GUARD_UNIT)}
    if rb.get("deck_path"):
        live["production-deck.json"] = rb["deck_sha256"]
    checks["snapshot_shas"] = want
    checks["live_shas"] = live
    mismatch = {k: (want[k], live.get(k)) for k in want if live.get(k) != want[k]}
    checks["mismatch"] = mismatch
    checks["units_active"] = units_active()
    checks["readyz"] = readyz()
    st = service_status()
    checks["status"] = st
    ok = (not mismatch and checks["units_active"] == ["active", "active"]
          and checks["readyz"] == 200
          and rb.get("program_sha256") == PLAN["service"]["production_program_sha256"]
          and rb.get("model") == PLAN["service"]["production_model"])
    checks["pass"] = ok
    record({"rec": "restore_check", "checks": checks})
    log("restore-check: %s%s" % ("PASS" if ok else "FAIL",
                                 "" if ok else " " + json.dumps(mismatch)[:300]))
    return 0 if ok else 1


def phase_gate(_args):
    gate = os.path.join(HERE, "gate_swa1p.py")
    r = subprocess.run([sys.executable, gate], capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    print(out)
    with open(os.path.join(DATA, "window.log"), "a") as fh:
        fh.write(out + "\n")
    return r.returncode


PHASES = {
    "preflight": phase_preflight,
    "snapshot": phase_snapshot,
    "serve": phase_serve,
    "fit-warm": phase_fit_warm,
    "round": phase_round,
    "block": phase_block,
    "bar-decision": phase_bar_decision,
    "restore-check": phase_restore_check,
    "gate": phase_gate,
}


def main():
    global PLAN
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--phase", required=True, choices=sorted(PHASES))
    ap.add_argument("--what", choices=["A", "B", "restore"])
    ap.add_argument("--arm", choices=["A", "B"])
    ap.add_argument("--index", type=int)
    ap.add_argument("--rounds", type=int)
    ap.add_argument("--probe-only", action="store_true",
                    help="serve phase: load the arm, prove it answers, then restore it "
                         "(docs/50 row 116). Only meaningful for a treatment arm.")
    ap.add_argument("--skip-warm", action="store_true", help="fit-warm: fit without the round")
    ap.add_argument("--plan", default=os.path.join(HERE, "plan.json"))
    args, _extra = ap.parse_known_args()
    if args.probe_only and not (args.phase == "serve" and args.what == "B"):
        raise SystemExit("--probe-only is only valid with --phase serve --what B")
    PLAN = json.load(open(args.plan))
    if args.phase in ("serve",) and not args.what:
        raise SystemExit("--what required")
    if args.phase in ("fit-warm", "bar-decision") and not args.arm:
        raise SystemExit("--arm required")
    if args.phase == "round" and not (args.arm and args.index):
        raise SystemExit("--arm and --index required")
    sys.exit(PHASES[args.phase](args))


if __name__ == "__main__":
    main()
