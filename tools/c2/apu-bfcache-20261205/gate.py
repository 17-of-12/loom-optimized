#!/usr/bin/env python3
"""gate.py — the only interpreter for apu-bfcache-20261205.

Reads plan.json (the pre-registered protocol), PRECOMMIT.json/plan_commit.json,
baseline.json and records.jsonl; writes GATE.json + GATE.txt (first line = the
verdict, restore status included). It never runs requests and never talks to
the service — records only.

Verdict ladder (pre-registered in PLAN.md):
  per BF arm (BF16/BF24/BF32) on its REPEAT round:
    PASS iff  warm round valid (4/4 ok, 4/4 cached == 0)
        and   4/4 rows cached_tokens >= 180,000
        and   round wall <= 340 s
        and   pool committed <= 58 GiB (post-round snapshot)
        and   registration ready + 0 compile errors
        and   zero errors (all rows ok, finish in {stop,length},
               window journal 0, no new dmesg fault line)
        and   the post-repeat 391 probe answers 391
    otherwise FAIL (any single criterion). 3/4 rows cached is a FAIL.
  OVERALL:
    no rounds yet                     -> AWAITING
    precommit anchor broken           -> NO-DEPLOY (fail-closed)
    deploy attempted + verify + post  -> DEPLOY-OK (production runs BF)
    deploy attempted, post failed     -> ROLLBACK
    no deploy yet, >=1 BF arm PASS    -> DEPLOY-BF<smallest passing cap>
    no deploy yet, none PASS          -> KEEP-B (production stays B @ 8)
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import commonbd as cb  # noqa: E402

DATA = os.path.join(HERE, "data")
GIB = 1024 ** 3
ARM_ORDER = ["B8", "BF16", "BF24", "BF32"]
STAGES = ("warm", "repeat", "post")
PLAN = None  # set in main() from plan.json


def load():
    plan = json.load(open(os.path.join(HERE, "plan.json")))
    recs = cb.load_records(DATA)
    try:
        precommit = json.load(open(os.path.join(DATA, "plan_commit.json")))
    except Exception:  # noqa: BLE001 - init never ran: report, don't crash
        precommit = {"precommit_committed_utc": None,
                     "error": "plan_commit.json missing (init did not run)"}
    try:
        baseline = json.load(open(os.path.join(DATA, "baseline.json")))
    except Exception:  # noqa: BLE001
        baseline = {}
    state = None
    sp = os.path.join(DATA, "state.json")
    if os.path.exists(sp):
        state = json.load(open(sp))
    return plan, recs, precommit, baseline, state


def precommit_check(recs, precommit):
    """G-D0: every graded record postdates the protocol commit's committer
    timestamp (the pre-registration anchor)."""
    anchor = precommit.get("precommit_committed_utc")
    if not anchor:
        return {"anchor": None, "ok": False, "offenders": [],
                "error": precommit.get("error", "no anchor")}
    offenders = [r.get("arm") or r.get("stage") or r.get("rec") for r in recs
                 if r.get("rec") in ("soak-row", "soak-snap", "probe-391",
                                     "deploy", "rollback", "swap")
                 and str(r.get("utc", "")) < anchor]
    return {"anchor": anchor, "ok": not offenders, "offenders": offenders[:10]}


def _rows_for(recs, arm, stage):
    """Last record per row key for (arm, stage)."""
    out = {}
    for r in recs:
        if r.get("rec") == "soak-row" and r.get("arm") == arm and r.get("stage") == stage:
            out[r.get("key")] = r
    return out


def _snap_for(recs, arm, stage):
    snaps = [s for s in recs if s.get("rec") == "soak-snap"
             and s.get("arm") == arm and s.get("stage") == stage]
    return snaps[-1] if snaps else None


def _serve_for(recs, arm):
    swaps = [s for s in recs if s.get("rec") == "swap" and s.get("arm") == arm]
    return swaps[-1] if swaps else None


def _probe_for(recs, arm):
    ps = [p for p in recs if p.get("rec") == "probe-391"
          and p.get("arm") == arm and p.get("stage") == "after-repeat"]
    return ps[-1] if ps else None


def _row_detail(rows, keys):
    cmin = PLAN["rule"]["constants"]["cached_min_tokens"]
    detail = {"rows": {}, "rows_ok": 0, "rows_cached_full": 0}
    for k in keys:
        r = rows.get(k)
        if r is None:
            detail["rows"][k] = {"ok": False, "error": "no record"}
            continue
        cached = r.get("cached_tokens")
        ttft = r.get("ttft_ms")
        row_ok = bool(r.get("ok"))
        detail["rows"][k] = {"ok": row_ok, "finish": r.get("finish_reason"),
                             "prompt_tokens": r.get("prompt_tokens"),
                             "cached_tokens": cached,
                             "completion_tokens": r.get("completion_tokens"),
                             "ttft_ms": ttft, "wall_ms": r.get("wall_ms"),
                             "error": r.get("error")}
        if row_ok:
            detail["rows_ok"] += 1
        if cached is not None and cached >= cmin:
            detail["rows_cached_full"] += 1
    return detail


def _empty_stage():
    return {"rows": {}, "rows_ok": 0, "rows_cached_full": 0, "snap_present": False}


def eval_arm(plan, recs, arm, window_issues):
    """One arm's evaluation. For BF arms: the pre-registered rule. For B8:
    the baseline report (ISSUE-advisory, never a rule target)."""
    spec = plan["arms"][arm]
    keys = plan["rounds"]["prompts"]["rows"]
    is_bf = arm.startswith("BF")
    e = {"arm": arm, "cache_gib": spec["cache_gib"], "serve": None,
         "stages": {"warm": _empty_stage(), "repeat": _empty_stage()},
         "rule_ok": None, "problems": [],
         "probe_391": {"present": False, "has_391": False}}
    srv = _serve_for(recs, arm)
    if srv is None:
        e["serve"] = None
        if is_bf:
            e["rule_ok"] = False
            e["problems"].append("no serve record for the arm")
        return e
    e["serve"] = {"ok": srv.get("ok"), "duration_s": srv.get("duration_s"),
                  "post_readback": (srv.get("post_readback") or "")[:12],
                  "post_registration": srv.get("post_registration"),
                  "post_compile_errors": srv.get("post_compile_errors"),
                  "pool_committed_gib": round((srv.get("post_pool") or {}).get("committed_bytes", 0) / GIB, 3)}
    if not srv.get("ok"):
        e["problems"].append("serve failed (serve_deck.sh reverted to the previous units)")
        if is_bf:
            e["rule_ok"] = False
        return e

    for stage in ("warm", "repeat"):
        rows = _rows_for(recs, arm, stage)
        snap = _snap_for(recs, arm, stage)
        d = _row_detail(rows, keys)
        d["snap_present"] = snap is not None
        if snap is not None:
            d["wall_s"] = snap.get("wall_s")
            d["registration"] = snap.get("registration")
            d["compile_errors"] = snap.get("compile_errors")
            d["pool_gib"] = {k: round(v / GIB, 3) for k, v in
                             (snap.get("pool") or {}).items() if isinstance(v, (int, float))}
            d["dmesg_count"] = (snap.get("dmesg") or {}).get("count")
        e["stages"][stage] = d

    # warm validity (rule input for BF arms): all rows ok and no row carried in a
    # full 192k prefix (a concurrent sibling's ~4k header match is valid)
    warm_max = plan["rule"]["constants"]["cached_warm_max_exclusive"]
    warm = e["stages"]["warm"]
    warm_valid = (warm["rows_ok"] == 4 and
                  all(warm["rows"][k]["cached_tokens"] is None or
                      warm["rows"][k]["cached_tokens"] < warm_max
                      for k in keys if k in warm["rows"]))
    warm_missing = [k for k in keys if k not in warm["rows"]]
    e["warm_valid"] = warm_valid and not warm_missing
    if is_bf:
        if warm_missing:
            e["problems"].append("warm round missing rows: %s" % warm_missing)
        elif not warm_valid:
            bad = [k for k in keys if k in warm["rows"] and
                   (not warm["rows"][k]["ok"] or
                    (warm["rows"][k]["cached_tokens"] is not None
                     and warm["rows"][k]["cached_tokens"] >= warm_max))]
            e["problems"].append("warm round not valid (rows not ok, or a row carried in a full prefix >= %d: %s)"
                                 % (warm_max, bad))

    # repeat rule (BF arms); baseline reporting (B8)
    rep = e["stages"]["repeat"]
    if not rep["snap_present"]:
        if is_bf:
            e["rule_ok"] = False
            e["problems"].append("no repeat round (not run)")
        return e
    wall = rep.get("wall_s")
    committed = (rep.get("pool_gib") or {}).get("committed_bytes")
    probe = _probe_for(recs, arm)
    e["probe_391"] = {"present": probe is not None,
                      "has_391": bool(probe and probe.get("has_391"))}
    repeat_problems = []
    if warm.get("snap_present") and warm["rows_ok"] < 4:
        repeat_problems.append("warm round rows not all ok (%d/4)" % warm["rows_ok"])
    if rep["rows_ok"] < 4:
        bad = [k for k in keys if k in rep["rows"] and not rep["rows"][k]["ok"]]
        repeat_problems.append("repeat rows not all ok (%d/4; %s)" % (rep["rows_ok"], bad))
    badfinish = [k for k in keys if k in rep["rows"] and rep["rows"][k]["finish"] not in ("stop", "length")]
    if badfinish:
        repeat_problems.append("repeat rows with finish outside {stop,length}: %s" % badfinish)
    cmin = plan["rule"]["constants"]["cached_min_tokens"]
    if rep["rows_cached_full"] < 4:
        repeat_problems.append("only %d/4 rows cached >= %d (cached: %s)"
                               % (rep["rows_cached_full"], cmin,
                                  {k: rep["rows"][k]["cached_tokens"] for k in keys if k in rep["rows"]}))
    if wall is None or wall > plan["rule"]["constants"]["wall_s"]:
        repeat_problems.append("repeat wall %s s > %s s"
                               % (wall, plan["rule"]["constants"]["wall_s"]))
    if committed is None or committed > plan["rule"]["constants"]["pool_committed_gib"]:
        repeat_problems.append("pool committed %s GiB > %s GiB"
                               % (committed, plan["rule"]["constants"]["pool_committed_gib"]))
    if rep.get("registration") != "ready":
        repeat_problems.append("registration %r after repeat" % rep.get("registration"))
    if rep.get("compile_errors") != 0:
        repeat_problems.append("compile errors %r after repeat" % rep.get("compile_errors"))
    if not e["probe_391"]["present"] or not e["probe_391"]["has_391"]:
        repeat_problems.append("391 probe missing or did not answer 391")
    for p in window_issues:
        repeat_problems.append("window: %s" % p)

    e["repeat_problems"] = repeat_problems
    if is_bf:
        e["rule_ok"] = (e["warm_valid"] and not repeat_problems)
        e["problems"] = e["problems"] + repeat_problems
    else:
        e["baseline_issues"] = repeat_problems
    return e


def main():
    global PLAN
    plan, recs, precommit, baseline, state = load()
    PLAN = plan
    pc = precommit_check(recs, precommit)

    # window-level error channels (the zero-errors bar is window-wide)
    window_issues = []
    journal = {"count": None, "samples": []}
    if baseline.get("epoch"):
        j = cb.journal_errors(baseline["epoch"])
        journal = j
        if j["count"] > 0:
            window_issues.append("%d journal error-class lines for loom-serve-apu over the window" % j["count"])
    dmesg_base = (baseline.get("dmesg") or {}).get("count")
    dmesg_after = None
    for s in sorted((s for s in recs if s.get("rec") == "soak-snap"),
                    key=lambda s: s.get("utc", "")):
        if s.get("dmesg"):
            dmesg_after = s["dmesg"]["count"]
    if dmesg_base is not None and dmesg_after is not None and dmesg_after > dmesg_base:
        window_issues.append("new dmesg fault lines (baseline %s -> %s)" % (dmesg_base, dmesg_after))

    arms = {a: eval_arm(plan, recs, a, window_issues) for a in ARM_ORDER}
    bf_arms = {a: arms[a] for a in ARM_ORDER if a.startswith("BF")}
    passing = [a for a in ("BF16", "BF24", "BF32") if bf_arms[a]["rule_ok"] is True]

    dep = [r for r in recs if r.get("rec") == "deploy"]
    dep = dep[-1] if dep else None
    dep_ok = bool(dep and dep.get("ok")) and all(s.get("ok") for s in (dep or {}).get("steps", []))
    post = None
    post_ok = None
    if dep:
        # post-deploy soak: the same two-round protocol (post-warm + post-repeat)
        # on the deployed production model; post-repeat is judged by the same
        # repeat rule the ladder uses.
        keys = plan["rounds"]["prompts"]["rows"]
        warm_max = plan["rule"]["constants"]["cached_warm_max_exclusive"]
        pw = _row_detail(_rows_for(recs, "BF16", "post-warm"), keys)
        pr = _row_detail(_rows_for(recs, "BF16", "post-repeat"), keys)
        snap_w = _snap_for(recs, "BF16", "post-warm")
        snap_r = _snap_for(recs, "BF16", "post-repeat")
        pr["snap_present"] = snap_r is not None
        problems = []
        warm_valid_post = (pw["rows_ok"] == len(keys)
                           and all(pw["rows"][k]["cached_tokens"] is None or
                                   pw["rows"][k]["cached_tokens"] < warm_max
                                   for k in keys if k in pw["rows"]))
        if not warm_valid_post:
            problems.append("post-warm not a valid warm round (rows not ok, or a row carried in a full prefix)")
        if snap_r is None:
            problems.append("no post-repeat round (not run)")
        else:
            pr["wall_s"] = snap_r.get("wall_s")
            pr["registration"] = snap_r.get("registration")
            pr["compile_errors"] = snap_r.get("compile_errors")
            pr["pool_gib"] = {k: round(v / GIB, 3) for k, v in
                              (snap_r.get("pool") or {}).items() if isinstance(v, (int, float))}
            if pr["rows_ok"] < 4:
                problems.append("post rows not all ok (%d/4)" % pr["rows_ok"])
            if pr["rows_cached_full"] < 4:
                problems.append("post: only %d/4 rows cached >= %d (cached: %s)"
                                % (pr["rows_cached_full"],
                                   plan["rule"]["constants"]["cached_min_tokens"],
                                   {k: pr["rows"][k]["cached_tokens"] for k in keys if k in pr["rows"]}))
            if snap_r.get("wall_s") is None or snap_r.get("wall_s") > plan["rule"]["constants"]["wall_s"]:
                problems.append("post wall %s s > %s s" % (snap_r.get("wall_s"),
                                                           plan["rule"]["constants"]["wall_s"]))
            committed = (pr.get("pool_gib") or {}).get("committed_bytes")
            if committed is None or committed > plan["rule"]["constants"]["pool_committed_gib"]:
                problems.append("post pool committed %s GiB > %s GiB"
                                % (committed, plan["rule"]["constants"]["pool_committed_gib"]))
            if snap_r.get("registration") != "ready":
                problems.append("post registration %r" % snap_r.get("registration"))
            if snap_r.get("compile_errors") != 0:
                problems.append("post compile errors %r" % snap_r.get("compile_errors"))
        post = {"post_warm": {"rows": pw["rows"], "valid": warm_valid_post},
                "rows": pr["rows"], "problems": problems,
                "wall_s": (snap_r or {}).get("wall_s"),
                "pool_gib": pr.get("pool_gib"),
                "registration": (snap_r or {}).get("registration"),
                "ok": not problems and dep_ok}
        post_ok = post["ok"]

    has_rounds = any(r.get("rec") in ("soak-row", "soak-snap") for r in recs)
    if not has_rounds:
        overall = "AWAITING"
    elif not pc["ok"]:
        overall = "NO-DEPLOY"
    elif dep:
        overall = "DEPLOY-OK" if (dep_ok and post_ok) else "ROLLBACK"
    elif passing:
        overall = "DEPLOY-" + passing[0]   # ascending ladder: passing[0] is smallest
    else:
        overall = "KEEP-B"

    restores = [r for r in recs if r.get("rec") in ("verify-live", "rollback")]
    last_restore = restores[-1] if restores else None
    restore_line = "unknown"
    if last_restore:
        if last_restore.get("rec") == "verify-live":
            restore_line = "live at %s (verify-live %s ok=%s)" % (
                (last_restore.get("program_sha256") or "?")[:12],
                last_restore.get("label"), last_restore.get("ok"))
        else:
            restore_line = "rollback ok=%s error=%s" % (last_restore.get("ok"),
                                                        (last_restore.get("error") or "-")[:120])
    expect = "854354a3" if overall == "DEPLOY-OK" else "bbd1589a"
    if last_restore and str(last_restore.get("program_sha256", "")).startswith(expect):
        restore_line += " [AS-EXPECTED: %s...]" % expect
    elif last_restore:
        restore_line += " [WARNING: expected %s...]" % expect

    out = {"utc": cb.now_utc(), "precommit": pc, "arms": arms, "post_soak": post,
           "deploy": {"attempted": dep is not None, "ok": dep_ok,
                      "cap": (dep or {}).get("cap"),
                      "steps": (dep or {}).get("steps", []),
                      "error": (dep or {}).get("error")},
           "passing_arms": passing,
           "window": {"journal": journal, "dmesg": {"baseline": dmesg_base, "after": dmesg_after},
                      "issues": window_issues},
           "overall": overall, "restore": restore_line, "state": state}
    json.dump(out, open(os.path.join(DATA, "GATE.json"), "w"), indent=1)

    L = []
    L.append("GATE VERDICT: %s | restore: %s" % (overall, restore_line))
    L.append("")
    L.append("precommit (G-D0): %s (anchor %s)" % ("PASS" if pc["ok"] else "FAIL", pc["anchor"]))
    if not pc["offenders"]:
        L.append("  all graded records postdate the protocol commit")
    else:
        L.append("  OFFENDERS: %s" % pc["offenders"])
    L.append("")
    L.append("window errors: journal=%s dmesg %s -> %s issues=%s"
             % (journal.get("count"), dmesg_base, dmesg_after, window_issues or "none"))
    L.append("")
    for a in ARM_ORDER:
        e = arms[a]
        cap = e["cache_gib"]
        srv = e["serve"]
        head = "ARM %s (cache %s GiB)" % (a, cap)
        if e["rule_ok"] is True:
            head += ": PASS"
        elif e["rule_ok"] is False:
            head += ": FAIL"
        else:
            head += ": baseline"
        L.append(head)
        if srv:
            L.append("  serve ok=%s t=%ss readback=%s reg=%s errors=%s pool_committed=%.3f GiB"
                     % (srv["ok"], srv["duration_s"], srv["post_readback"],
                        srv["post_registration"], srv["post_compile_errors"],
                        srv["pool_committed_gib"]))
        for stage in ("warm", "repeat"):
            d = e["stages"][stage]
            if not d["snap_present"] and not d["rows"]:
                L.append("  %-6s not run" % stage)
                continue
            wall = d.get("wall_s")
            pg = d.get("pool_gib") or {}
            warm_max = plan["rule"]["constants"]["cached_warm_max_exclusive"]
            L.append("  %-6s valid-warm=%s wall=%ss reg=%s compile_errors=%s pool committed=%.3f cached=%.3f GiB dmesg=%s"
                     % (stage,
                        (d.get("rows_ok") == 4 and all(
                            d["rows"][k].get("cached_tokens") is None or
                            d["rows"][k].get("cached_tokens") < warm_max
                            for k in d["rows"])) if stage == "warm" else "-",
                        wall, d.get("registration"), d.get("compile_errors"),
                        pg.get("committed_bytes", float("nan")), pg.get("cached_bytes", float("nan")),
                        d.get("dmesg_count")))
            for k in sorted(d["rows"]):
                r = d["rows"][k]
                L.append("    %s ok=%s finish=%s cached=%s completion=%s ttft=%s"
                         % (k, r.get("ok"), r.get("finish"), r.get("cached_tokens"),
                            r.get("completion_tokens"),
                            ("%.1fs" % (r["ttft_ms"] / 1000)) if r.get("ttft_ms") else None))
        if e["probe_391"]["present"] or e["probe_391"]["has_391"]:
            L.append("  probe-391 after repeat: present=%s has_391=%s"
                     % (e["probe_391"]["present"], e["probe_391"]["has_391"]))
        if e["rule_ok"] is not None and e["rule_ok"] is False:
            for p in e["problems"]:
                L.append("  PROBLEM: %s" % p)
        if a == "B8" and e.get("baseline_issues"):
            for p in e["baseline_issues"]:
                L.append("  BASELINE-ISSUE (advisory): %s" % p)
        L.append("")
    if dep is not None:
        L.append("DEPLOY (cap %s): ok=%s" % ((dep or {}).get("cap"), dep_ok))
        for s in (dep or {}).get("steps", []):
            L.append("  %-18s %s %s" % (s["step"], "OK" if s["ok"] else "FAIL",
                                        s.get("detail", "")[:120]))
        if (dep or {}).get("error"):
            L.append("  error: %s" % dep["error"])
        if post:
            L.append("POST-SOAK (post-deploy 2-round protocol on production): ok=%s post-warm-valid=%s"
                     % (post["ok"], post["post_warm"]["valid"]))
            for k in sorted(post["post_warm"]["rows"]):
                r = post["post_warm"]["rows"][k]
                L.append("    post-warm %s ok=%s cached=%s" % (k, r.get("ok"), r.get("cached_tokens")))
            L.append("  post-repeat: ok=%s wall=%ss reg=%s pool=%s" % (
                post_ok, post.get("wall_s"), post.get("registration"), post.get("pool_gib")))
            for k in sorted(post["rows"]):
                r = post["rows"][k]
                L.append("    %s ok=%s finish=%s cached=%s completion=%s ttft=%s"
                         % (k, r.get("ok"), r.get("finish"), r.get("cached_tokens"),
                            r.get("completion_tokens"),
                            ("%.1fs" % (r["ttft_ms"] / 1000)) if r.get("ttft_ms") else None))
            for p in post["problems"]:
                L.append("  PROBLEM: %s" % p)
        L.append("")
    txt = "\n".join(L) + "\n"
    open(os.path.join(DATA, "GATE.txt"), "w").write(txt)
    sys.stdout.write(txt)

    if overall in ("DEPLOY-OK", "ROLLBACK", "KEEP-B"):
        json.dump({"final": True, "decision": overall, "utc": cb.now_utc(),
                   "restore": restore_line}, open(os.path.join(DATA, "state.json"), "w"),
                  indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
