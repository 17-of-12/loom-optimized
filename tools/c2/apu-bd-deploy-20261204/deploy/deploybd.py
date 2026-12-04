#!/usr/bin/env python3
"""deploybd.py — the deploy driver for the apu-bd-deploy-20261204 window on strix-play
(PLAN.md §5, pre-registered). Only invoked after windows 2-4 are all green.

  init               pre-registration marker + fault baseline + snapshot of the unit
                     files + production deck to data/restore/ (hard-fallback source)
  backup             cp -a the production package's program/ dir to
                     $HOME/deploy-backups/program-pre-bd.<ts>/ + sha256 sidecar (current
                     must be 4632583b…, target BD.llm must be 13b916c9…)
  install            write BD.llm to <pkg>/program/llm.loom.new, mv -f over llm.loom,
                     read back sha256 (must be 13b916c9…)
  restart-verify     stop guard, systemctl restart loom-serve-apu, wait for /readyz,
                     restart guard, then the full verify block (registration, 0 compile
                     errors, ctx, pool limit, /v1/models, 391, program sha read-back,
                     units, device held only by the unit)
  soak --round 1|2   one four-session 192K round (burstn.py): round 1 cold (seeds 11-14,
                     fitted once via /tokenize, target 191996, max_tokens 512,
                     temperature 1.0), round 2 the same four byte-identical prompts
                     (prefix hits expected); /v1/status snapshots + fault deltas
  rollback           restore the backed-up program (mv), restart, verify A (4632583b…)
  verify             write data/postdeploy.json — the verification reads pasted into
                     the report and the ledger line

No unit file and no deck is modified by the deploy: the production deck points at the
production package, which is the file being swapped.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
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
PKG = "$HOME/models/Inkling-attnv2-pool64"
PROG = os.path.join(PKG, "program", "llm.loom").replace("$HOME", os.path.expanduser("~"))
TARGET = os.path.join(HERE, "BD.llm")
SHA_A = "4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef"
SHA_BD = "13b916c90e2dd05f299fefa032a02b9b8283dd7853e0747264752ddcdf0f1cd5"
MODEL = "inkling-apu-pool64"
SOAK_TARGET = 191996
SOAK_MAX_TOKENS = 512
SOAK_TEMP = 1.0
SOAK_SEEDS = [11, 12, 13, 14]
CTX = 196608


def ts():
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def phase_init(args):
    cb.precommit_marker(DATA, "tools/c2/apu-bd-deploy-20261204/deploy")
    os.makedirs(DATA, exist_ok=True)
    rd = os.path.join(DATA, "restore")
    os.makedirs(rd, exist_ok=True)
    for src, dst in (("/etc/systemd/system/loom-serve-apu.service", "loom-serve-apu.service"),
                     ("/etc/systemd/system/loom-pool-guard-apu.service",
                      "loom-pool-guard-apu.service"),
                     ("$HOME/loom-decks/inkling-apu-pool64.json", "production-deck.json")):
        shutil.copy2(src.replace("$HOME", os.path.expanduser("~")),
                     os.path.join(rd, dst))
    subs = subprocess.run(["sha256sum", "loom-serve-apu.service", "loom-pool-guard-apu.service",
                           "production-deck.json"], cwd=rd, capture_output=True, text=True)
    open(os.path.join(rd, "shas.txt"), "w").write(subs.stdout)
    bp = os.path.join(DATA, "baseline.json")
    if not os.path.exists(bp):
        b = {"utc": cb.now_utc(), "epoch": int(time.time()), "dmesg": cb.dmesg_faults(),
             "journal_since_epoch": cb.journal_errors(int(time.time()))}
        json.dump(b, open(bp, "w"), indent=1)
    # the target program must be on the box and must be exactly BD
    if not os.path.exists(TARGET):
        raise SystemExit("BD.llm missing at %s (scp it into deploy/ first)" % TARGET)
    tgt_sha = cb.sha256_file(TARGET)
    if tgt_sha != SHA_BD:
        raise SystemExit("FATAL: target program sha %s != BD %s" % (tgt_sha[:16], SHA_BD[:16]))
    live = cb.sha256_file(PROG)
    if live != SHA_A:
        raise SystemExit("FATAL: production program sha %s != A %s" % (live[:16], SHA_A[:16]))
    cb.record({"rec": "init", "utc": cb.now_utc(), "target_sha256": tgt_sha,
               "production_sha256": live}, DATA)
    log("deploy init: production sha ok (%s…), target sha ok (%s…)" % (live[:12], tgt_sha[:12]))
    return 0


def backup_dir():
    return json.load(open(os.path.join(DATA, "backup.json"))) ["backup_dir"].strip()


def phase_backup(args):
    live = cb.sha256_file(PROG)
    if live != SHA_A:
        raise SystemExit("FATAL: production program sha %s != A; refusing to back up"
                         " anything else" % live[:16])
    tgt_sha = cb.sha256_file(TARGET)
    if tgt_sha != SHA_BD:
        raise SystemExit("FATAL: target sha %s != BD" % tgt_sha[:16])
    bdir = os.path.expanduser("~/deploy-backups/program-pre-bd.%s" % ts())
    os.makedirs(os.path.dirname(bdir), exist_ok=True)
    shutil.copytree(os.path.join(os.path.dirname(PROG)), bdir)
    cur = cb.sha256_file(os.path.join(bdir, "llm.loom"))
    if cur != SHA_A:
        shutil.rmtree(bdir)
        raise SystemExit("FATAL: backup copy sha %s != A" % cur[:16])
    sidecar = ("backup of %s before arm-BD deploy, %s\n" % (PROG, cb.now_utc()) +
               "current (must be arm A): %s  %s/llm.loom\n" % (cur, bdir) +
               "target (arm BD):       %s  %s\n" % (tgt_sha, TARGET))
    open(os.path.join(bdir, "shas.txt"), "w").write(sidecar)
    json.dump({"utc": cb.now_utc(), "backup_dir": bdir, "current_sha256": cur,
               "target_sha256": tgt_sha}, open(os.path.join(DATA, "backup.json"), "w"),
              indent=1)
    cb.record({"rec": "backup", "utc": cb.now_utc(), "backup_dir": bdir,
               "current_sha256": cur, "target_sha256": tgt_sha}, DATA)
    log("backup: %s (sha %s…)" % (bdir, cur[:12]))
    return 0


def phase_install(args):
    tgt_sha = cb.sha256_file(TARGET)
    if tgt_sha != SHA_BD:
        raise SystemExit("FATAL: target sha %s != BD" % tgt_sha[:16])
    new = PROG + ".new"
    shutil.copy2(TARGET, new)
    if cb.sha256_file(new) != SHA_BD:
        os.remove(new)
        raise SystemExit("FATAL: .new copy sha mismatch")
    os.replace(new, PROG)
    got = cb.sha256_file(PROG)
    ok = got == SHA_BD
    cb.record({"rec": "install", "utc": cb.now_utc(), "program_sha256": got, "ok": ok}, DATA)
    log("install: program now %s… ok=%s" % (got[:12], ok))
    return 0 if ok else 1


def wait_ready(timeout_s=180):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout_s:
        try:
            st = urllib.request.urlopen(URL + "/readyz", timeout=5).status
            if st == 200:
                return True, "readyz 200 after %.0fs" % (time.time() - t0)
            last = "readyz %s" % st
        except Exception as exc:  # noqa: BLE001
            last = repr(exc)[:100]
        time.sleep(3)
    return False, "not ready after %ds (%s)" % (timeout_s, last)


def verify_block(tag):
    checks = {"phase": tag, "utc": cb.now_utc()}
    rb = cb.readback()
    checks["program_sha256"] = rb["program_sha256"]
    checks["deck_path"] = rb["deck_path"]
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
        mm = next((m for m in models if m.get("id") == MODEL), None)
        checks["model_listed"] = mm is not None
        checks["registration"] = (mm or {}).get("loom", {}).get("registration")
        checks["compilation"] = (mm or {}).get("loom", {}).get("compilation")
        checks["context_length"] = mm.get("context_length")
        pools = (((st.get("server") or {}).get("resources") or {}).get("pools")) or []
        checks["pool_limit_bytes"] = (pools[0].get("memory", {})
                                      .get("limit_bytes") if pools else None)
    except Exception as exc:  # noqa: BLE001
        checks["status"] = repr(exc)[:200]
    try:
        answer = cb.probe_391(MODEL)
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
    return checks


def phase_restart_verify(args):
    cb.stop_guard()
    r = subprocess.run(["sudo", "-n", "systemctl", "restart", "loom-serve-apu"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("restart failed: %s" % r.stderr.strip())
    ok, detail = wait_ready()
    if not ok:
        raise SystemExit("serve did not come up ready: %s" % detail)
    subprocess.run(["sudo", "-n", "systemctl", "restart", "loom-pool-guard-apu"],
                   capture_output=True, text=True)
    time.sleep(5)
    checks = verify_block("restart-verify")
    expected = SHA_BD
    checks["pass"] = (checks.get("program_sha256") == expected
                      and checks.get("registration") == "ready"
                      and (checks.get("compilation") or {}).get("errors") == 0
                      and checks.get("context_length") == CTX
                      and checks.get("pool_limit_bytes") == 68719476736
                      and checks.get("model_listed") is True
                      and checks.get("readyz") == 200
                      and checks.get("probe_391") is True
                      and checks.get("units_active") == ["active", "active"]
                      and checks.get("device_held_only_by_unit") is True
                      and rb_memory_ok(checks))
    cb.record({"rec": "restart-verify", "checks": checks, "utc": cb.now_utc()}, DATA)
    log("restart-verify: %s (sha=%s 391=%s reg=%s)"
        % ("PASS" if checks["pass"] else "FAIL", str(checks.get("program_sha256"))[:12],
           checks.get("probe_391"), checks.get("registration")))
    return 0 if checks["pass"] else 1


def rb_memory_ok(checks):
    return checks.get("memory_bytes") == "64gib"


def soak_round(args):
    which = args.round
    burstn = cb.load_burstn(HERE)
    prompts_path = os.path.join(DATA, "soak-prompts.json")
    if which == 1:
        m = burstn.Measurer(URL, MODEL)
        prompt_for = cb.load_prompt_for(cb.DRIVER_DEFAULT)
        sessions = []
        for i in range(4):
            rec = m.fit((lambda chars, s=SOAK_SEEDS[i]: prompt_for(chars, s)),
                        "s%d" % (i + 1), SOAK_TARGET, SOAK_MAX_TOKENS, CTX)
            sessions.append({"key": rec["key"], "seed": SOAK_SEEDS[i], "chars": rec["chars"],
                             "tokens": rec["tokens"], "sha256": rec["sha256"],
                             "text": m.text(rec["key"])})
        for s in sessions:
            if not (SOAK_TARGET - max(16, int(SOAK_TARGET * 0.002)) <= s["tokens"] <= SOAK_TARGET):
                raise SystemExit("soak prompt %s at %d tokens, outside criterion"
                                 % (s["key"], s["tokens"]))
        json.dump({"fitted_utc": cb.now_utc(), "sessions": sessions,
                   "all_measurements": m.records}, open(prompts_path, "w"))
    else:
        doc = json.load(open(prompts_path))
        for s in doc["sessions"]:
            if cb.sha256_text(s["text"]) != s["sha256"]:
                raise SystemExit("soak prompt file corrupt on %s" % s["key"])
        sessions = doc["sessions"]
    prompts = [("soak%d-s%d" % (which, i + 1), s["key"], s["text"], s["tokens"])
               for i, s in enumerate(sessions)]
    outdir = os.path.join(DATA, "soak-r%d" % which)
    os.makedirs(outdir, exist_ok=True)
    log("soak round %d: firing 4 rows x ~%d tokens, max_tokens %d, temp %.1f"
        % (which, sessions[0]["tokens"], SOAK_MAX_TOKENS, SOAK_TEMP))
    t0 = time.time()
    sm = burstn.run_round(URL, MODEL, prompts, SOAK_MAX_TOKENS, "r%d" % which, 5.0,
                          outdir, "soak%d" % which, CTX, SOAK_TEMP)
    rb = cb.readback()
    rows = []
    for r in sm["requests"]:
        u = r.get("usage") or {}
        rows.append({"session": r.get("session"), "ok": r.get("ok"),
                     "finish": r.get("finish"), "ttft_s": r.get("ttft"),
                     "gen_s": r.get("gen_s"), "chunks": r.get("chunks"),
                     "prompt": u.get("prompt"), "completion": u.get("completion"),
                     "cached": u.get("cached"),
                     "decode_ms_tok": round(1000.0 * r["gen_s"] / u["completion"], 3)
                     if (r.get("ok") and r.get("gen_s") and u.get("completion")) else None,
                     "error": (r.get("error") or "")[:300] or None})
    reg_after = []
    try:
        st = cb.http_json("/v1/status", timeout=20)
        for mm in st.get("data", []):
            reg_after.append((mm.get("id"), (mm.get("loom") or {}).get("registration")))
    except Exception as exc:  # noqa: BLE001
        reg_after = [repr(exc)[:120]]
    base = json.load(open(os.path.join(DATA, "baseline.json")))
    rec = {"rec": "soak", "round": which, "utc": cb.now_utc(),
           "program_sha256": rb["program_sha256"], "model": MODEL,
           "wall_s": sm.get("wall_s"), "requests_ok": sm.get("requests_ok"),
           "requests_error": sm.get("requests_error"),
           "prompt_tokens_total": sm.get("prompt_tokens_total"),
           "cached_tokens_total": sm.get("cached_tokens_total"),
           "aggregate_tok_s_wall": sm.get("aggregate_tok_s_wall"),
           "ttft_s": sm.get("ttft_s"), "decode_tok_s": sm.get("decode_tok_s"),
           "cached_reported": sm.get("cached_tokens_reported"),
           "rows": rows, "registration_after": reg_after,
           "pool_before": sm.get("pool_before"), "pool_after": sm.get("pool_after"),
           "meminfo_min_kb_during_run": sm.get("meminfo_min_kb_during_run"),
           "dmesg_now": cb.dmesg_faults(),
           "journal_since_baseline": cb.journal_errors(base["epoch"]),
           "duration_s": round(time.time() - t0, 1)}
    cb.record(rec, DATA)
    log("soak round %d: ok=%s/%s wall=%.0fs ttft=%s cached=%s"
        % (which, sm.get("requests_ok"), len(prompts), sm.get("wall_s") or -1,
           [r["ttft_s"] for r in rows], [r["cached"] for r in rows]))
    return 0 if sm.get("requests_ok") == len(prompts) else 1


def phase_rollback(args):
    bd = backup_dir()
    src = os.path.join(bd, "llm.loom")
    if cb.sha256_file(src) != SHA_A:
        raise SystemExit("FATAL: backup llm.loom sha %s != A; refusing to roll back"
                         " to something unverified" % cb.sha256_file(src)[:16])
    cb.stop_guard()
    shutil.copy2(src, PROG + ".new")
    os.replace(PROG + ".new", PROG)
    if cb.sha256_file(PROG) != SHA_A:
        raise SystemExit("FATAL: rollback read-back sha mismatch")
    subprocess.run(["sudo", "-n", "systemctl", "restart", "loom-serve-apu"],
                   capture_output=True, text=True)
    ok, detail = wait_ready()
    if not ok:
        raise SystemExit("rollback: serve not ready: %s" % detail)
    subprocess.run(["sudo", "-n", "systemctl", "restart", "loom-pool-guard-apu"],
                   capture_output=True, text=True)
    time.sleep(5)
    checks = verify_block("rollback")
    checks["pass"] = (checks.get("program_sha256") == SHA_A
                      and checks.get("registration") == "ready"
                      and (checks.get("compilation") or {}).get("errors") == 0
                      and checks.get("probe_391") is True
                      and checks.get("units_active") == ["active", "active"])
    cb.record({"rec": "rollback", "checks": checks, "utc": cb.now_utc()}, DATA)
    log("rollback: %s (sha=%s 391=%s)" % ("PASS" if checks["pass"] else "FAIL",
                                          str(checks.get("program_sha256"))[:12],
                                          checks.get("probe_391")))
    return 0 if checks["pass"] else 1


def phase_verify(args):
    checks = verify_block("postdeploy")
    soaks = [r for r in cb.load_records(DATA) if r.get("rec") == "soak"]
    doc = {"utc": cb.now_utc(), "checks": checks, "soaks": [
        {k: s.get(k) for k in ("round", "utc", "program_sha256", "wall_s", "requests_ok",
                               "requests_error", "prompt_tokens_total",
                               "cached_tokens_total", "aggregate_tok_s_wall", "ttft_s",
                               "decode_tok_s", "pool_after", "dmesg_now",
                               "journal_since_baseline")} for s in soaks]}
    json.dump(doc, open(os.path.join(DATA, "postdeploy.json"), "w"), indent=1)
    cb.record({"rec": "verify", "checks": checks, "utc": cb.now_utc()}, DATA)
    print(json.dumps(doc, indent=1))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--phase", required=True,
                    choices=["init", "backup", "install", "restart-verify", "soak",
                             "rollback", "verify"])
    ap.add_argument("--round", type=int, choices=[1, 2], help="soak round")
    args = ap.parse_args()
    if args.phase == "soak" and not args.round:
        raise SystemExit("--round required for soak")
    return {"init": phase_init, "backup": phase_backup, "install": phase_install,
            "restart-verify": phase_restart_verify, "soak": soak_round,
            "rollback": phase_rollback, "verify": phase_verify}[args.phase](args)


if __name__ == "__main__":
    sys.exit(main())
