#!/usr/bin/env python3
"""gate.py — the only interpreter for apu-bf-deploy-20261205.

Reads plan.json (the pre-registered protocol), PRECOMMIT.json/plan_commit.json,
baseline.json, refcontent.json and records.jsonl; writes GATE.json + GATE.txt
(first line = the verdict, restore status included). It never runs requests and
never talks to the service — records only.

Verdict ladder (pre-registered in PLAN.md):
  MEASURE:  PASS | FAIL | FAIL-INSUFFICIENT   (n == 3 and median(TTFT(BF)/TTFT(B)) <= 0.85)
  CONTENT:  PASS | FAIL | INSUFFICIENT        (12 checks vs the pinned B reference)
  DEPLOY:   OK | FAILED
  SOAK:     KEEP | ROLLBACK
  OVERALL:
    no graded rounds yet                     -> AWAITING-MEASURE
    MEASURE not PASS or CONTENT not PASS     -> NO-DEPLOY (B stays in production)
    DEPLOY FAILED                            -> ROLLBACK
    DEPLOY OK + no soak                      -> DEPLOYED-AWAITING-SOAK
    DEPLOY OK + SOAK KEEP                    -> KEEP (production now runs arm BF)
    DEPLOY OK + SOAK ROLLBACK                -> ROLLBACK
"""
from __future__ import annotations

import calendar
import datetime
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import commonbd as cb  # noqa: E402

DATA = os.path.join(HERE, "data")
GIB = 1024 ** 3
GATE_RATIO = 0.85
GRADED_POSITIONS = (3, 4, 5)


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
    ref = None
    rp = os.path.join(DATA, "refcontent.json")
    if os.path.exists(rp):
        ref = json.load(open(rp))
    state = None
    sp = os.path.join(DATA, "state.json")
    if os.path.exists(sp):
        state = json.load(open(sp))
    return plan, recs, precommit, baseline, ref, state


def precommit_check(plan, recs, precommit):
    """G-D0: every graded/soak/deploy/rollback record postdates the protocol
    commit's committer timestamp (the pre-registration anchor)."""
    anchor = precommit.get("precommit_committed_utc")
    if not anchor:
        return {"anchor": None, "ok": False, "offenders": [],
                "error": precommit.get("error", "no anchor")}
    offenders = [r.get("tag") or r.get("rec") for r in recs
                 if r.get("rec") in ("round", "soak-row", "soak-snap", "deploy",
                                     "rollback", "probe-391")
                 and str(r.get("utc", "")) < anchor]
    return {"anchor": anchor, "ok": not offenders, "offenders": offenders[:10]}


def round_valid(plan, r):
    """plan.json measure.round_valid_rule, evaluated on one record."""
    if not r.get("ok"):
        return False, "send failed"
    if r.get("finish_reason") not in ("stop", "length"):
        return False, "finish %r" % r.get("finish_reason")
    lo, hi = plan["measure"]["prompt"]["band"]
    pt = r.get("prompt_tokens")
    if pt is None or not (lo <= pt <= hi):
        return False, "prompt_tokens %s outside [%s, %s]" % (pt, lo, hi)
    if r.get("cached_tokens") != 0:
        return False, "cached_tokens %r != 0 (expected cache state for cap0)" % r.get("cached_tokens")
    if not r.get("ttft_ms"):
        return False, "no TTFT"
    return True, ""


def measure_gate(plan, recs):
    rounds = [r for r in recs if r.get("rec") == "round"]
    pos = {}
    for r in rounds:
        arm = r.get("arm")
        p = r.get("position")
        if arm not in ("B", "BF") or p not in (1, 2, 3, 4, 5):
            continue
        valid, why = round_valid(plan, r)
        entry = pos.setdefault(p, {})[arm] = {"record": r, "valid": valid, "why": why}
    pairs = []
    for p in GRADED_POSITIONS:
        b = pos.get(p, {}).get("B")
        f = pos.get(p, {}).get("BF")
        if not b or not f:
            pairs.append({"position": p, "status": "MISSING",
                          "missing": [a for a, e in (("B", b), ("BF", f)) if not e]})
            continue
        if not (b["valid"] and f["valid"]):
            pairs.append({"position": p, "status": "INVALID",
                          "B_valid": b["valid"], "BF_valid": f["valid"],
                          "B_why": b["why"], "BF_why": f["why"]})
            continue
        rb, rf = b["record"], f["record"]
        ratio = rf["ttft_ms"] / rb["ttft_ms"]
        pairs.append({"position": p, "status": "VALID",
                      "B_ttft_ms": rb["ttft_ms"], "BF_ttft_ms": rf["ttft_ms"],
                      "ratio": round(ratio, 5), "bf_minus_b_ms": round(rf["ttft_ms"] - rb["ttft_ms"], 1),
                      "B_prompt_tokens": rb.get("prompt_tokens"),
                      "BF_prompt_tokens": rf.get("prompt_tokens"),
                      "B_finish": rb.get("finish_reason"), "BF_finish": rf.get("finish_reason")})
    valid_pairs = [p for p in pairs if p["status"] == "VALID"]
    n = len(valid_pairs)
    med = cb.median([p["ratio"] for p in valid_pairs]) if n else None
    # sign test: BF faster than B, two-sided exact binomial over n pairs
    k = sum(1 for p in valid_pairs if p["ratio"] < 1.0)
    pval = 1.0
    if n:
        cdf = sum(math.comb(n, i) for i in range(0, min(k, n - k) + 1)) / 2 ** n
        pval = min(1.0, 2 * cdf)
    spread = None
    if n == 3:
        ts = sorted(p["BF_ttft_ms"] for p in valid_pairs)
        spread = round(ts[-1] - ts[0], 1)
    measure_ok = (n == 3 and med is not None and med <= GATE_RATIO)
    if n < 3:
        verdict = "FAIL-INSUFFICIENT"
    elif measure_ok:
        verdict = "PASS"
    else:
        verdict = "FAIL"
    # warm rounds (positions 1-2) and any excluded rows: reported, not deciding
    warm = []
    for p in (1, 2):
        for arm in ("B", "BF"):
            e = pos.get(p, {}).get(arm)
            if e:
                r = e["record"]
                warm.append({"position": p, "arm": arm, "valid": e["valid"], "why": e["why"],
                             "ttft_ms": r.get("ttft_ms"), "ok": r.get("ok"),
                             "finish": r.get("finish_reason"),
                             "cached_tokens": r.get("cached_tokens"),
                             "prompt_tokens": r.get("prompt_tokens")})
    return {"gate_rule": "n == 3 and median(ratio) <= %.2f" % GATE_RATIO,
            "n": n, "median_ratio": med, "verdict": verdict,
            "pairs": pairs,
            "sign_test": {"bf_faster_count": k, "n": n,
                          "two_sided_exact_binomial_p": round(pval, 4)},
            "bf_round_spread_ms": spread,
            "warm_rounds": warm,
            "rounds_recorded": len(rounds)}


def content_gate(plan, recs, ref):
    spec = plan["content"]
    depths = {d["name"]: d for d in spec["depths"]}
    if not ref or not ref.get("ok"):
        return {"verdict": "INSUFFICIENT", "error": "reference capture missing or failed",
                "checks": [], "expected": 12, "budget": spec["budget"], "pass": 0,
                "fail": 0, "missing": 0, "rule": spec["rule"]}
    ref_by_depth = {k: v for k, v in (ref.get("depths") or {}).items()}
    checks = [r for r in recs if r.get("rec") == "content"]
    # last check per (position, arm, depth)
    cells = {}
    for r in checks:
        key = (r.get("position"), r.get("arm"), r.get("depth"))
        cells[key] = r
    rows = []
    n_pass = n_fail = n_miss = 0
    for p in GRADED_POSITIONS:
        for arm in ("B", "BF"):
            for d in ("2k", "32k"):
                r = cells.get((p, arm, d))
                pin = depths[d]
                row = {"position": p, "arm": arm, "depth": d}
                if r is None:
                    row["status"] = "MISSING"
                    n_miss += 1
                else:
                    row.update({"ok": r.get("ok"), "finish": r.get("finish_reason"),
                                "max_tokens": r.get("max_tokens"),
                                "prompt_tokens": r.get("prompt_tokens"),
                                "cached_tokens": r.get("cached_tokens"),
                                "content_sha_ws": r.get("content_sha_ws"),
                                "ref_sha_ws": ref_by_depth.get(d, {}).get("content_sha_ws"),
                                "completion_tokens": r.get("completion_tokens"),
                                "wall_ms": r.get("wall_ms")})
                    problems = []
                    if not r.get("ok"):
                        problems.append("send failed")
                    if r.get("finish_reason") != "stop":
                        problems.append("finish %r != stop" % r.get("finish_reason"))
                    if r.get("max_tokens") != spec["budget"]:
                        problems.append("max_tokens %r != %s" % (r.get("max_tokens"), spec["budget"]))
                    if r.get("prompt_sha256") != pin["text_sha256"]:
                        problems.append("prompt sha mismatch vs pinned fixture")
                    if r.get("content_sha_ws") != ref_by_depth.get(d, {}).get("content_sha_ws"):
                        problems.append("content diverges from the B reference")
                    row["problems"] = problems
                    if problems:
                        row["status"] = "FAIL"
                        n_fail += 1
                    else:
                        row["status"] = "PASS"
                        n_pass += 1
                rows.append(row)
    if n_fail:
        verdict = "FAIL"
    elif n_miss:
        verdict = "INSUFFICIENT"
    else:
        verdict = "PASS"
    return {"rule": spec["rule"], "budget": spec["budget"],
            "reference_ok": True,
            "reference": {d: {"content_sha_ws": v.get("content_sha_ws"),
                              "finish": v.get("finish_reason"),
                              "completion_tokens": v.get("completion_tokens"),
                              "prompt_tokens": v.get("prompt_tokens")}
                          for d, v in ref_by_depth.items()},
            "expected": len(GRADED_POSITIONS) * 2 * 2,
            "pass": n_pass, "fail": n_fail, "missing": n_miss,
            "verdict": verdict, "checks": rows}


def deploy_gate(plan, recs):
    ds = [r for r in recs if r.get("rec") == "deploy"]
    if not ds:
        return {"attempted": False, "ok": None, "steps": []}
    d = ds[-1]
    ok = bool(d.get("ok")) and all(s.get("ok") for s in d.get("steps", []))
    return {"attempted": True, "ok": ok,
            "backup": d.get("backup"), "sidecar": d.get("sidecar"),
            "steps": d.get("steps", []), "error": d.get("error")}


def extcheck_view(plan, recs):
    xs = [r for r in recs if r.get("rec") == "extcheck"]
    if not xs:
        return {"attempted": False}
    x = xs[-1]
    band = plan["deploy"]["extcheck"]["cached_band_on_second"]
    ok = (x.get("ok") and x.get("second_cached_tokens") is not None
          and band[0] <= x["second_cached_tokens"] <= band[1]
          and x.get("has_391"))
    return {"attempted": True, "status": "PASS" if ok else "ISSUES",
            "first_cached_tokens": x.get("first_cached_tokens"),
            "second_cached_tokens": x.get("second_cached_tokens"),
            "has_391": x.get("has_391"), "ok": ok, "note": "advisory — not a keep/rollback input"}


def time_epoch(utc_iso):
    dt = datetime.datetime.strptime(utc_iso, "%Y-%m-%dT%H:%M:%SZ")
    return calendar.timegm(dt.timetuple())


def soak_gate(plan, recs, baseline):
    spec = plan["soak"]
    rows = [r for r in recs if r.get("rec") == "soak-row" and r.get("stage") in ("warm", "r1", "r2")]
    bysk = {}
    for r in rows:
        bysk[(r["stage"], r["key"])] = r
    snaps = {s["stage"]: s for s in recs if s.get("rec") == "soak-snap"}
    issues = []
    detail = {}
    lo, hi = spec["pool_charge_gib"]

    def check_round(name, stage, snap, first=False):
        rs = [bysk[k] for k in bysk if k[0] == stage]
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
                if cached != spec["warm_cached_must_be"]:
                    d["valid"] = False
                    d["problems"].append("%s: warm cached %s != %s"
                                         % (r["key"], cached, spec["warm_cached_must_be"]))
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
            if first and wall is not None and wall > spec["warm_wall_s"]:
                d["valid"] = False
                d["problems"].append("warm wall %.0fs > %ss" % (wall, spec["warm_wall_s"]))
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

    detail["warm"] = check_round("warm", "warm", snaps.get("warm"), first=True)
    detail["r1"] = check_round("r1", "r1", snaps.get("r1"))
    detail["r2"] = check_round("r2", "r2", snaps.get("r2"))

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
    soak_ts = sorted(r["utc"] for r in rows if r.get("ok"))
    if soak_ts:
        j = cb.journal_errors(int(time_epoch(soak_ts[0])))
        detail["journal"] = j
        if j["count"] > 0:
            issues.append("%d journal error-class lines over soak window" % j["count"])
    probes = [r for r in recs if r.get("rec") == "probe-391" and r.get("stage") == "after-r2"]
    probe = probes[-1] if probes else None
    detail["probe_391_after_r2"] = {"present": probe is not None,
                                    "has_391": bool(probe and probe.get("has_391"))}
    if probe is None or not probe.get("has_391"):
        issues.append("391 probe missing or failed after round 2")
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


def main():
    plan, recs, precommit, baseline, ref, state = load()
    pc = precommit_check(plan, recs, precommit)
    measure = measure_gate(plan, recs)
    content = content_gate(plan, recs, ref)
    dep = deploy_gate(plan, recs)
    ext = extcheck_view(plan, recs)
    has_soak = any(r.get("rec") in ("soak-row", "soak-snap", "probe-391") for r in recs)
    soak = soak_gate(plan, recs, baseline) if (dep["attempted"] and dep["ok"]) else None

    # overall verdict
    measure_pass = measure["verdict"] == "PASS"
    content_pass = content["verdict"] == "PASS"
    if not any(r.get("rec") == "round" for r in recs):
        overall = "AWAITING-MEASURE"
    elif (not pc["ok"]) and not dep["attempted"]:
        # fail-closed: the pre-registration anchor is broken (missing or a graded
        # record predates it), so the measurement is not trustworthy and cannot
        # support a deploy. Reported in the precommit section above.
        overall = "NO-DEPLOY"
    elif not (measure_pass and content_pass):
        overall = "NO-DEPLOY"
    elif dep["attempted"] and not dep["ok"]:
        overall = "ROLLBACK"
    elif dep["attempted"] and dep["ok"] and not has_soak:
        overall = "DEPLOYED-AWAITING-SOAK"
    elif dep["attempted"] and dep["ok"] and has_soak:
        overall = "KEEP" if soak["keep"] else "ROLLBACK"
    else:
        overall = "MEASURE-PASS-DEPLOY"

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
    expect = "854354a3" if overall == "KEEP" else "bbd1589a"
    if last_restore and last_restore.get("program_sha256", "").startswith(expect):
        restore_line += " [AS-EXPECTED: %s...]" % expect
    elif last_restore:
        restore_line += " [WARNING: expected %s...]" % expect

    out = {"utc": cb.now_utc(), "precommit": pc, "measure": measure,
           "content": content, "deploy": dep, "extcheck": ext, "soak": soak,
           "soak_started": has_soak, "overall": overall,
           "restore": restore_line, "state": state}
    json.dump(out, open(os.path.join(DATA, "GATE.json"), "w"), indent=1)

    L = []
    L.append("GATE VERDICT: %s | restore: %s" % (overall, restore_line))
    L.append("")
    L.append("precommit (G-D0): %s (anchor %s)" % ("PASS" if pc["ok"] else "FAIL", pc["anchor"]))
    if not pc["offenders"]:
        L.append("  all graded/soak/deploy/rollback records postdate the protocol commit")
    else:
        L.append("  OFFENDERS: %s" % pc["offenders"])
    L.append("")
    L.append("MEASURE (single-row 126k TTFT, cap0, max_tokens 4, B vs BF): %s | n=%d median ratio=%s (gate <= %.2f)"
             % (measure["verdict"], measure["n"],
                ("%.5f" % measure["median_ratio"]) if measure["median_ratio"] else None,
                GATE_RATIO))
    L.append("  sign test: BF faster in %d/%d pairs (two-sided exact binomial p=%s) — reported, non-deciding"
             % (measure["sign_test"]["bf_faster_count"], measure["sign_test"]["n"],
                measure["sign_test"]["two_sided_exact_binomial_p"]))
    for p in measure["pairs"]:
        if p["status"] == "VALID":
            L.append("  pos%d VALID: B %9.1f ms | BF %9.1f ms | ratio %.5f (%+.1f ms)"
                     % (p["position"], p["B_ttft_ms"], p["BF_ttft_ms"], p["ratio"],
                        p["bf_minus_b_ms"]))
        else:
            L.append("  pos%d %s %s" % (p["position"], p["status"],
                                        p.get("missing") or {"B": p.get("B_why"), "BF": p.get("BF_why")}))
    L.append("  warm rounds:")
    for w in measure["warm_rounds"]:
        L.append("    pos%d %-2s ok=%s valid=%s ttft=%s finish=%s cached=%s prompt_tokens=%s %s"
                 % (w["position"], w["arm"], w["ok"], w["valid"],
                    ("%.1f ms" % w["ttft_ms"]) if w.get("ttft_ms") else None,
                    w["finish"], w["cached_tokens"], w["prompt_tokens"],
                    ("(%s)" % w["why"]) if w["why"] else ""))
    L.append("")
    L.append("CONTENT (12 checks vs the B reference, budget %d, T=0, stop only): %s | pass=%d fail=%d missing=%d"
             % (content["budget"], content["verdict"], content["pass"],
                content["fail"], content["missing"]))
    if content.get("reference"):
        for d in ("2k", "32k"):
            r = content["reference"].get(d) or {}
            L.append("  reference %-3s: finish=%s completion=%s prompt=%s sha_ws=%s"
                     % (d, r.get("finish"), r.get("completion_tokens"),
                        r.get("prompt_tokens"), (r.get("content_sha_ws") or "?")[:16]))
    for c in content["checks"]:
        if c["status"] != "PASS":
            L.append("  pos%d %-2s %-3s %s %s"
                     % (c["position"], c["arm"], c["depth"], c["status"],
                        "; ".join(c.get("problems", [])) or "MISSING"))
    L.append("")
    if dep["attempted"]:
        L.append("DEPLOY: ok=%s backup=%s" % (dep["ok"],
                                              (dep.get("backup") or "?").split("/")[-1]))
        for s in dep["steps"]:
            L.append("  %-18s %s %s" % (s["step"], "OK" if s["ok"] else "FAIL",
                                        s.get("detail", "")[:120]))
        if dep.get("error"):
            L.append("  error: %s" % dep["error"])
    else:
        L.append("DEPLOY: not attempted")
    if ext["attempted"]:
        L.append("EXTCHECK (advisory, prefix-cache far-path): %s first_cached=%s second_cached=%s 391=%s"
                 % (ext["status"], ext.get("first_cached_tokens"),
                    ext.get("second_cached_tokens"), ext.get("has_391")))
    L.append("")
    if soak and has_soak:
        L.append("SOAK: keep=%s" % soak["keep"])
        for name in ("warm", "r1", "r2"):
            d = soak["stages"][name]
            L.append("  %-4s valid=%s wall=%ss reg=%s pool=%s"
                     % (name, d["valid"], d.get("wall_s"), d.get("registration"),
                        d.get("pool_gib") or d.get("pool_charge_gib")))
            for k in sorted(d["rows"]):
                r = d["rows"][k]
                L.append("    %s ok=%s finish=%s cached=%s completion=%s ttft=%s"
                         % (k, r["ok"], r["finish"], r["cached_tokens"],
                            r["completion_tokens"],
                            "%.1fs" % (r["ttft_ms"] / 1000) if r.get("ttft_ms") else None))
            for p in d["problems"]:
                L.append("    PROBLEM: %s" % p)
        L.append("  dmesg: %s -> %s (ok=%s)" % (soak["stages"]["dmesg"]["baseline"],
                                                soak["stages"]["dmesg"]["after"],
                                                soak["stages"]["dmesg"]["ok"]))
        if soak["stages"].get("journal"):
            L.append("  journal over soak window: %d error-class lines"
                     % soak["stages"]["journal"]["count"])
        L.append("  probe 391 after r2: %s" % soak["stages"]["probe_391_after_r2"])
        L.append("  r1/r2 content divergence: %s"
                 % (soak["stages"]["r1_r2_content_divergence"] or "none"))
        for i in soak["issues"]:
            L.append("  ISSUE: %s" % i)
    else:
        if has_soak:
            L.append("SOAK: not run (or deploy did not pass)")
        else:
            L.append("SOAK: not started (deploy awaiting its two counted rounds)")
    txt = "\n".join(L) + "\n"
    open(os.path.join(DATA, "GATE.txt"), "w").write(txt)
    sys.stdout.write(txt)

    if overall in ("KEEP", "ROLLBACK", "NO-DEPLOY"):
        json.dump({"final": True, "decision": overall, "utc": cb.now_utc(),
                   "restore": restore_line}, open(os.path.join(DATA, "state.json"), "w"),
                  indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
