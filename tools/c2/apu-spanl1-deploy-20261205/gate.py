#!/usr/bin/env python3
"""gate.py — the only interpreter for apu-spanl1-deploy-20261205.

Reads plan.json (the pre-registered protocol), PRECOMMIT.json/plan_commit.json,
baseline.json and records.jsonl; writes GATE.json + GATE.txt (first line = the
verdict, restore status included). It never runs requests and never talks to
the service — records only.

Verdict ladder (pre-registered in PLAN.md):
  L2:   PASS | FAIL (any stop-rep MISMATCH) | INSUFFICIENT (any missing/failed rep)
  DEPLOY: OK | FAILED (any failed step, or verification failure)
  SOAK: KEEP | ROLLBACK (any keep-criterion failure)
  OVERALL:
    L2 FAIL|INSUFFICIENT            -> NO-DEPLOY (production restored to A)
    DEPLOY FAILED                   -> ROLLBACK
    DEPLOY OK + SOAK KEEP           -> KEEP (production now runs arm B)
    DEPLOY OK + SOAK ROLLBACK       -> ROLLBACK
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


def load():
    plan = json.load(open(os.path.join(HERE, "plan.json")))
    recs = cb.load_records(DATA)
    try:
        precommit = json.load(open(os.path.join(DATA, "plan_commit.json")))
    except Exception:  # noqa: BLE001 - init never ran: report, don't crash
        precommit = {"precommit_committed_utc": None, "error": "plan_commit.json missing (init did not run)"}
    try:
        baseline = json.load(open(os.path.join(DATA, "baseline.json")))
    except Exception:  # noqa: BLE001
        baseline = {}
    state = None
    sp = os.path.join(DATA, "state.json")
    if os.path.exists(sp):
        state = json.load(open(sp))
    return plan, recs, precommit, baseline, state


def precommit_check(plan, recs, precommit):
    """G-D0: every graded/soak/deploy/rollback record postdates the protocol
    commit's committer timestamp (the pre-registration anchor)."""
    anchor = precommit.get("precommit_committed_utc")
    if not anchor:
        return {"anchor": None, "ok": False, "offenders": [],
                "error": precommit.get("error", "no anchor")}
    offenders = [r.get("tag") or r.get("rec") for r in recs
                 if r.get("rec") in ("graded", "soak-row", "soak-snap", "deploy",
                                     "rollback", "probe-391")
                 and str(r.get("utc", "")) < anchor]
    return {"anchor": anchor, "ok": not offenders, "offenders": offenders[:10]}


def l2_gate(plan, recs):
    budget = plan["l2"]["budget"]
    reps = plan["l2"]["reps"]
    graded = [r for r in recs if r.get("rec") == "graded"]
    depths = {}
    for d in plan["l2"]["depths"]:
        depth = d["name"]
        keys = []
        for k in plan["l2"]["key_order"][depth]:
            cell = {"key": k, "reps": {}}
            for rep in range(1, reps + 1):
                side = {}
                for arm in ("A", "B"):
                    tag = "l2-%s-%s-%s-r%d" % (arm, depth, k, rep)
                    rs = [r for r in graded if r.get("tag") == tag and r.get("ok")]
                    if not rs:
                        rs = [r for r in graded if r.get("tag") == tag]
                        side[arm] = {"status": "MISSING",
                                     "detail": ("transport failure" if rs
                                                else "no record")}
                        continue
                    r = rs[-1]
                    if r.get("max_tokens") != budget:
                        side[arm] = {"status": "MISSING",
                                     "detail": "budget %s != %s" % (r.get("max_tokens"), budget)}
                        continue
                    if r.get("prompt_sha256") != r.get("fitted_sha256"):
                        side[arm] = {"status": "MISSING",
                                     "detail": "prompt sha mismatch vs pinned file"}
                        continue
                    st = "stop" if r.get("finish_reason") == "stop" else "truncated" \
                        if r.get("finish_reason") == "length" else "other"
                    e = {"status": st, "finish": r.get("finish_reason"),
                         "completion_tokens": r.get("completion_tokens"),
                         "ttft_ms": r.get("ttft_ms"), "wall_ms": r.get("wall_ms"),
                         "content_sha_ws": r.get("content_sha_ws"),
                         "content_sha256": r.get("content_sha256"),
                         "content_len": len(r.get("content") or "")}
                    if k == "a":
                        e["has_391"] = "391" in (r.get("content") or "")
                    if k == "n":
                        e["needle_present"] = d["needle"] in (r.get("content") or "")
                    side[arm] = e
                cell["reps"][rep] = side
            # per-cell status across reps
            cell_status = []
            for rep in range(1, reps + 1):
                sa, sb = cell["reps"][rep]["A"], cell["reps"][rep]["B"]
                if sa["status"] == "MISSING" or sb["status"] == "MISSING":
                    cell_status.append("MISSING")
                elif sa["status"] != "stop" or sb["status"] != "stop":
                    cell_status.append("UNINTERPRETABLE")
                elif sa["content_sha_ws"] == sb["content_sha_ws"]:
                    cell_status.append("EQUAL")
                else:
                    cell_status.append("MISMATCH")
            cell["cell_status"] = cell_status
            keys.append(cell)
        depths[depth] = keys
    # per-depth + overall
    summary = {}
    overall = "PASS"
    for d in plan["l2"]["depths"]:
        depth = d["name"]
        statuses = [s for cell in depths[depth] for s in cell["cell_status"]]
        mism = [c["key"] for c in depths[depth]
                if any(s == "MISMATCH" for s in c["cell_status"])]
        miss = [c["key"] for c in depths[depth]
                if any(s == "MISSING" for s in c["cell_status"])]
        uninter = [(c["key"], i + 1) for c in depths[depth]
                   for i, s in enumerate(c["cell_status"]) if s == "UNINTERPRETABLE"]
        # presence checks on stop reps of a / n
        presence_ok = True
        for cell in depths[depth]:
            if cell["key"] == "a":
                for rep in cell["reps"].values():
                    for arm in ("A", "B"):
                        if rep[arm]["status"] == "stop" and not rep[arm].get("has_391"):
                            presence_ok = False
            if cell["key"] == "n":
                for rep in cell["reps"].values():
                    for arm in ("A", "B"):
                        if rep[arm]["status"] == "stop" and not rep[arm].get("needle_present"):
                            presence_ok = False
        if mism:
            verdict = "FAIL"
        elif miss or not presence_ok:
            verdict = "INSUFFICIENT"
        else:
            verdict = "PASS"
        if verdict == "FAIL":
            overall = "FAIL"
        elif verdict == "INSUFFICIENT" and overall != "FAIL":
            overall = "INSUFFICIENT"
        summary[depth] = {"verdict": verdict, "mismatch_keys": mism,
                          "missing_keys": miss, "uninterpretable_reps": uninter,
                          "presence_ok": presence_ok,
                          "status_counts": {s: statuses.count(s)
                                            for s in ("EQUAL", "MISMATCH", "UNINTERPRETABLE", "MISSING")}}
    return {"budget": budget, "depths": depths, "summary": summary,
            "overall": overall, "graded_requests": len(graded)}


def deploy_gate(plan, recs):
    ds = [r for r in recs if r.get("rec") == "deploy"]
    if not ds:
        return {"attempted": False, "ok": None, "steps": []}
    d = ds[-1]
    ok = bool(d.get("ok")) and all(s.get("ok") for s in d.get("steps", []))
    return {"attempted": True, "ok": ok,
            "backup": d.get("backup"), "sidecar": d.get("sidecar"),
            "steps": d.get("steps", []), "error": d.get("error")}


def soak_gate(plan, recs, baseline):
    spec = plan["soak"]
    rows = [r for r in recs if r.get("rec") == "soak-row" and r.get("attempt") in (1, 2)]
    # keep the last attempt per stage/key
    bysk = {}
    for r in rows:
        bysk[(r["stage"], r["key"])] = r
    snaps = {s["stage"]: s for s in recs if s.get("rec") == "soak-snap"}
    warm = [r for s, k in bysk if s == "warm" for r in [bysk[(s, k)]]]
    r1 = [bysk[k] for k in bysk if k[0] == "r1"]
    r2 = [bysk[k] for k in bysk if k[0] == "r2"]
    issues = []
    detail = {}
    lo, hi = spec["pool_charge_gib"]

    def check_round(name, rs, snap, first=False):
        d = {"rows": {}, "valid": True, "problems": []}
        for r in rs:
            cached = r.get("cached_tokens")
            ttft = r.get("ttft_ms")
            row_ok = bool(r.get("ok"))
            d["rows"][r["key"]] = {"ok": row_ok, "finish": r.get("finish_reason"),
                                   "prompt_tokens": r.get("prompt_tokens"),
                                   "cached_tokens": cached,
                                   "completion_tokens": r.get("completion_tokens"),
                                   "ttft_ms": ttft, "wall_ms": r.get("wall_ms"),
                                   "content_sha256": r.get("content_sha256")}
            if not row_ok:
                d["valid"] = False
                d["problems"].append("%s: send failed" % r["key"])
            if first:
                if cached != 0:
                    d["valid"] = False
                    d["problems"].append("%s: warm cached %s != 0" % (r["key"], cached))
                if ttft is not None and ttft / 1000 > spec["warm_ttft_s"]:
                    d["valid"] = False
                    d["problems"].append("%s: warm TTFT %.0fs > %ss"
                                         % (r["key"], ttft / 1000, spec["warm_ttft_s"]))
            else:
                if cached is None or not (spec["cached_lo"] <= cached <= spec["cached_hi"]):
                    d["valid"] = False
                    d["problems"].append("%s: cached %s outside [%s, %s]"
                                         % (r["key"], cached, spec["cached_lo"], spec["cached_hi"]))
                if ttft is not None and ttft / 1000 > spec["round_ttft_s"]:
                    d["valid"] = False
                    d["problems"].append("%s: TTFT %.1fs > %ss"
                                         % (r["key"], ttft / 1000, spec["round_ttft_s"]))
                if r.get("finish_reason") not in ("stop", "length"):
                    d["valid"] = False
                    d["problems"].append("%s: finish %r" % (r["key"], r.get("finish_reason")))
        if snap is not None:
            wall = snap.get("wall_s")
            d["wall_s"] = wall
            if not first and wall is not None and wall > spec["round_wall_s"]:
                d["valid"] = False
                d["problems"].append("round wall %.0fs > %ss" % (wall, spec["round_wall_s"]))
            reg = snap.get("registration")
            d["registration"] = reg
            d["pool_gib"] = {k: round(v / GIB, 3) for k, v in
                             (snap.get("pool") or {}).items() if isinstance(v, (int, float))}
            if reg != "ready":
                d["valid"] = False
                d["problems"].append("registration %r after %s" % (reg, name))
            if snap.get("compile_errors") != 0:
                d["valid"] = False
                d["problems"].append("compile errors %r after %s"
                                     % (snap.get("compile_errors"), name))
            committed = (snap.get("pool") or {}).get("committed_bytes")
            if not first and committed is not None:
                cg = committed / GIB
                d["pool_charge_gib"] = round(cg, 3)
                if not (lo <= cg <= hi):
                    d["valid"] = False
                    d["problems"].append("pool charge %.3f GiB outside bar [%.2f, %.2f]"
                                         % (cg, lo, hi))
        return d

    detail["warm"] = check_round("warm", warm, snaps.get("warm"), first=True)
    detail["r1"] = check_round("r1", r1, snaps.get("r1"))
    detail["r2"] = check_round("r2", r2, snaps.get("r2"))

    # dmesg: no new fault lines since baseline
    base_count = (baseline.get("dmesg") or {}).get("count")
    after = None
    for s in ("r2", "r1"):
        if s in snaps and snaps[s].get("dmesg"):
            after = snaps[s]["dmesg"]["count"]
            break
    detail["dmesg"] = {"baseline": base_count, "after": after,
                       "ok": (base_count is not None and after is not None
                              and after <= base_count)}
    if not detail["dmesg"]["ok"]:
        issues.append("new dmesg fault lines (baseline %s -> %s)" % (base_count, after))
    # journal: no new error-class lines for loom-serve-apu over the soak window
    soak_ts = sorted(r["utc"] for r in rows if r.get("ok"))
    if soak_ts:
        j = cb.journal_errors(int(time_epoch(soak_ts[0])))
        detail["journal"] = j
        if j["count"] > 0:
            issues.append("%d journal error-class lines over soak window" % j["count"])
    # 391 probe after r2
    probes = [r for r in recs if r.get("rec") == "probe-391"]
    probe = probes[-1] if probes else None
    detail["probe_391_after_r2"] = {"present": probe is not None,
                                    "has_391": bool(probe and probe.get("has_391"))}
    if probe is None or not probe.get("has_391"):
        issues.append("391 probe missing or failed after round 2")
    # r1 vs r2 content identity (temp 0 -> deterministic; divergence is a content mismatch)
    div = []
    for k in sorted(x[1] for x in bysk if x[0] == "r1"):
        a, b = bysk[("r1", k)], bysk[("r2", k)]
        if a.get("content_sha256") != b.get("content_sha256"):
            div.append(k)
    detail["r1_r2_content_divergence"] = div
    if div:
        issues.append("r1/r2 content divergence on keys %s (content mismatch)" % div)
    for name in ("warm", "r1", "r2"):
        for p in detail[name]["problems"]:
            issues.append("%s: %s" % (name, p))
    valid = all(detail[n]["valid"] for n in ("warm", "r1", "r2"))
    keep = valid and not issues
    return {"stages": detail, "issues": issues, "keep": keep}


def time_epoch(utc_iso):
    import calendar
    import datetime
    dt = datetime.datetime.strptime(utc_iso, "%Y-%m-%dT%H:%M:%SZ")
    return calendar.timegm(dt.timetuple())


def main():
    plan, recs, precommit, baseline, state = load()
    pc = precommit_check(plan, recs, precommit)
    l2 = l2_gate(plan, recs)
    dep = deploy_gate(plan, recs)
    # A soak that has not started is not a failed soak: with no soak records the
    # verdict stays DEPLOYED-AWAITING-SOAK (protocol fix 2026-12-05: the first gate
    # pass after the deploy must not adjudicate ROLLBACK on an empty soak).
    has_soak = any(r.get("rec") in ("soak-row", "soak-snap", "probe-391") for r in recs)
    soak = soak_gate(plan, recs, baseline) if (dep["attempted"] and dep["ok"]) else None

    # overall verdict
    if l2["overall"] == "PASS" and not dep["attempted"]:
        overall = "L2-PASS-AWAITING-DEPLOY"
    elif l2["overall"] in ("FAIL", "INSUFFICIENT"):
        overall = "NO-DEPLOY"
    elif dep["attempted"] and not dep["ok"]:
        overall = "ROLLBACK"
    elif dep["attempted"] and dep["ok"] and not has_soak:
        overall = "DEPLOYED-AWAITING-SOAK"
    elif dep["attempted"] and dep["ok"] and has_soak:
        overall = "KEEP" if soak["keep"] else "ROLLBACK"
    else:
        overall = "INCOMPLETE"

    # restore status: where the box is at gate time (last verify-live / rollback record)
    restores = [r for r in recs if r.get("rec") in ("verify-live", "rollback")]
    last_restore = restores[-1] if restores else None
    restore_line = "unknown"
    if last_restore:
        if last_restore.get("rec") == "verify-live":
            restore_line = "live at %s (verify-live %s ok=%s)" % (
                (last_restore.get("program_sha256") or "?")[:12],
                last_restore.get("label"), last_restore.get("ok"))
        else:
            restore_line = "rollback ok=%s" % last_restore.get("ok")
    if overall == "KEEP":
        expect = "bbd1589a"
    else:
        expect = "4632583b"
    if last_restore and last_restore.get("program_sha256", "").startswith(expect):
        restore_line += " [AS-EXPECTED: %s...]" % expect
    elif last_restore:
        restore_line += " [WARNING: expected %s...]" % expect

    out = {"utc": cb.now_utc(), "precommit": pc, "l2": l2, "deploy": dep,
           "soak": soak, "soak_started": has_soak, "overall": overall,
           "restore": restore_line, "state": state}
    json.dump(out, open(os.path.join(DATA, "GATE.json"), "w"), indent=1)

    lines = []
    lines.append("GATE VERDICT: %s | restore: %s" % (overall, restore_line))
    lines.append("")
    lines.append("precommit (G-D0): %s (anchor %s)" % ("PASS" if pc["ok"] else "FAIL",
                                                       pc["anchor"]))
    if not pc["offenders"]:
        lines.append("  all graded/soak records postdate the protocol commit")
    else:
        lines.append("  OFFENDERS: %s" % pc["offenders"])
    lines.append("")
    lines.append("L2 (budget %d, stop-rep comparison): overall=%s, graded requests=%d"
                 % (l2["budget"], l2["overall"], l2["graded_requests"]))
    for d in plan["l2"]["depths"]:
        depth = d["name"]
        s = l2["summary"][depth]
        sc = s["status_counts"]
        lines.append("  %-5s %s: EQUAL=%d MISMATCH=%d UNINTERPRETABLE=%d MISSING=%d "
                     "presence_ok=%s" % (depth, s["verdict"], sc["EQUAL"], sc["MISMATCH"],
                                         sc["UNINTERPRETABLE"], sc["MISSING"], s["presence_ok"]))
        if s["uninterpretable_reps"]:
            lines.append("    truncated reps (excluded from comparison): %s"
                         % s["uninterpretable_reps"])
        if s["mismatch_keys"]:
            lines.append("    MISMATCHED keys: %s" % s["mismatch_keys"])
        if s["missing_keys"]:
            lines.append("    MISSING keys: %s" % s["missing_keys"])
        # the two answerable keys, per rep
        for cell in l2["depths"][depth]:
            if cell["key"] not in ("a", "n"):
                continue
            for rep in sorted(cell["reps"]):
                sa, sb = cell["reps"][rep]["A"], cell["reps"][rep]["B"]
                mark = "391" if cell["key"] == "a" else d["needle"]
                la = "%s(%s)" % (sa["status"], sa.get("completion_tokens"))
                lb = "%s(%s)" % (sb["status"], sb.get("completion_tokens"))
                eq = ("sha=%s" % sa["content_sha_ws"][:12]) if sa["status"] == "stop" else ""
                lines.append("    %s %-4s rep%s: A=%s B=%s %s"
                             % (d["needle"][:6], cell["key"], rep, la, lb, eq))
    lines.append("")
    if dep["attempted"]:
        lines.append("DEPLOY: ok=%s backup=%s" % (dep["ok"],
                                                  (dep.get("backup") or "?").split("/")[-1]))
        for s in dep["steps"]:
            lines.append("  %-18s %s %s" % (s["step"], "OK" if s["ok"] else "FAIL",
                                            s.get("detail", "")[:120]))
        if dep.get("error"):
            lines.append("  error: %s" % dep["error"])
    else:
        lines.append("DEPLOY: not attempted")
    lines.append("")
    if soak and has_soak:
        lines.append("SOAK: keep=%s" % soak["keep"])
        for name in ("warm", "r1", "r2"):
            d = soak["stages"][name]
            lines.append("  %-4s valid=%s wall=%ss reg=%s pool=%s"
                         % (name, d["valid"], d.get("wall_s"), d.get("registration"),
                            d.get("pool_gib") or d.get("pool_charge_gib")))
            for k in sorted(d["rows"]):
                r = d["rows"][k]
                lines.append("    %s ok=%s finish=%s cached=%s completion=%s ttft=%s"
                             % (k, r["ok"], r["finish"], r["cached_tokens"],
                                r["completion_tokens"],
                                "%.1fs" % (r["ttft_ms"] / 1000) if r.get("ttft_ms") else None))
            for p in d["problems"]:
                lines.append("    PROBLEM: %s" % p)
        lines.append("  dmesg: %s -> %s (ok=%s)" % (soak["stages"]["dmesg"]["baseline"],
                                                    soak["stages"]["dmesg"]["after"],
                                                    soak["stages"]["dmesg"]["ok"]))
        if soak["stages"].get("journal"):
            lines.append("  journal over soak window: %d error-class lines"
                         % soak["stages"]["journal"]["count"])
        lines.append("  probe 391 after r2: %s" % soak["stages"]["probe_391_after_r2"])
        lines.append("  r1/r2 content divergence: %s"
                     % (soak["stages"]["r1_r2_content_divergence"] or "none"))
        for i in soak["issues"]:
            lines.append("  ISSUE: %s" % i)
    else:
        if has_soak:
            lines.append("SOAK: not run (or deploy did not pass)")
        else:
            lines.append("SOAK: not started (deploy awaiting its two counted rounds)")
    txt = "\n".join(lines) + "\n"
    open(os.path.join(DATA, "GATE.txt"), "w").write(txt)
    sys.stdout.write(txt)

    # final state (the trap's stop condition)
    if overall in ("KEEP", "ROLLBACK", "NO-DEPLOY"):
        json.dump({"final": True, "decision": overall, "utc": cb.now_utc(),
                   "restore": restore_line}, open(os.path.join(DATA, "state.json"), "w"),
                  indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
