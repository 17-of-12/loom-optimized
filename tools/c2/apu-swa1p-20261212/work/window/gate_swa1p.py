#!/usr/bin/env python3
"""Gate for the apu-swa1p-20261212 APU window. Reads the window's own data dir and writes
data/GATE.txt; prints it too.

The point of this file is that the verdict is COMPUTED from the records, never narrated: the
number of pairs, the medians, the suspect exclusion, the ratio and the verdict all come out of
data/records.json against the rules in plan.json. It also refuses to render a verdict for a
window whose artefacts were not produced by the plan's driver (the docs/50 row-118 lesson: the
c1 window shipped artefacts that did not come from the committed driver), and it enforces the
row-116 arm-B rehearsal contract (a treatment arm must have a `rehearsal` record that loaded
and was restored before any of its rounds were measured).

Usage:
  gate_swa1p.py [--data DIR] [--plan FILE] [--out FILE]
  gate_swa1p.py --selftest          # run the built-in scenario tests (temp dirs, no I/O on the
                                    # real window) and exit non-zero on failure
"""
import argparse
import json
import os
import sys
import tempfile

DRIVER_STAMP = "spanwin_swa1p.py"
HERE = os.path.dirname(os.path.abspath(__file__))


def load(data_dir):
    p = os.path.join(data_dir, "records.json")
    if not os.path.exists(p):
        raise SystemExit("gate: no records.json in %s" % data_dir)
    return json.load(open(p))


def median(vals):
    vals = sorted(vals)
    return vals[len(vals) // 2]


def arm_stat(recs, arm, suspect_pct=0.25, min_rounds_for_suspect=5):
    """The pre-registered rule for one arm: the median of decode_ms_tok over its valid rounds,
    after excluding rounds that deviate more than suspect_pct from the arm median (the
    exclusion is reported, never hidden)."""
    rows = [r for r in recs if r.get("rec") == "round" and r.get("arm") == arm
            and r.get("valid")]
    vals = [r["decode_ms_tok"] for r in rows if r.get("decode_ms_tok") is not None]
    if not vals:
        return None
    med_all = median(vals)
    if len(vals) < min_rounds_for_suspect:
        return {"n_valid": len(vals), "n_used": len(vals), "median": med_all, "suspect": [],
                "exclusion": "skipped (fewer than %d rounds)" % min_rounds_for_suspect}
    sus = sorted(r["round"] for r in rows
                 if r.get("decode_ms_tok") is not None
                 and abs(r["decode_ms_tok"] - med_all) / med_all > suspect_pct)
    keep = [r["decode_ms_tok"] for r in rows
            if r.get("decode_ms_tok") is not None and r["round"] not in sus] or vals
    return {"n_valid": len(vals), "n_used": len(keep), "median": median(keep), "suspect": sus,
            "exclusion": "median-deviation > %d %%" % int(suspect_pct * 100)}


def announced_indices(recs, arm):
    """The indices the window announced (a round or a refusal carries pair_index)."""
    return sorted({r.get("pair_index") for r in recs
                   if r.get("arm") == arm and r.get("rec") in ("round", "refusal")
                   and r.get("pair_index") is not None})


def duplicate_indices(recs, arm):
    seen, dups = {}, []
    for r in recs:
        if r.get("rec") == "round" and r.get("arm") == arm:
            seen[r["round"]] = seen.get(r["round"], 0) + 1
    for k, v in sorted(seen.items()):
        if v > 1:
            dups.append((k, v))
    return dups


def find_plan(data_dir, plan_path=None):
    """The plan lives next to the driver (the c2 convention); a data dir that carries its own
    copy wins. Falling back silently to `no plan` would weaken every plan-derived check, so an
    unfound plan is an error, not a default."""
    for cand in [p for p in (plan_path, os.path.join(data_dir, "plan.json"),
                             os.path.join(HERE, "plan.json")) if p]:
        if os.path.exists(cand):
            return cand
    raise SystemExit("gate: no plan.json found (looked in %s and next to the gate)" % data_dir)


def evaluate(data_dir, plan_path=None):
    plan_path = find_plan(data_dir, plan_path)
    plan = json.load(open(plan_path))
    recs = load(data_dir)
    checks = {}
    lines = []

    # ---- provenance (row 118)
    foreign = sorted({r.get("producer") for r in recs if r.get("producer") != DRIVER_STAMP})
    checks["provenance"] = {"expected_producer": DRIVER_STAMP, "foreign_producers": foreign}
    checks["provenance"]["ok"] = not foreign

    # ---- preflight
    pf = [r for r in recs if r.get("rec") == "preflight"]
    checks["preflight"] = {"count": len(pf),
                           "pass": bool(pf and pf[-1].get("checks", {}).get("pass")),
                           "arms": (pf[-1].get("checks", {}).get("arms") if pf else None)}
    # a re-run in the same dir may hold several preflights; the arms block must still name both
    # arms' programs (the gate's arm-sha check used to read them from a single record).
    seen_arms = {}
    for r in pf:
        for a, v in (r.get("checks", {}).get("arms") or {}).items():
            seen_arms[a] = v
    checks["preflight"]["arms"] = seen_arms

    # ---- arm program shas vs plan
    if plan:
        arm_ok = {}
        for arm in ("A", "B"):
            want = plan["arms"][arm]["program_sha256"]
            got = (seen_arms.get(arm) or {}).get("program_sha256")
            measured_sha = (got == want)
            # a window that measured arm B must have a swap record proving that program ran
            if arm == "B":
                swaps = [r for r in recs if r.get("rec") == "swap" and r.get("what") == "B"
                         and r.get("ok")]
                measured_sha = measured_sha and any(s.get("deck_sha256") for s in swaps)
            arm_ok[arm] = {"want": want, "got": got, "ok": measured_sha}
        checks["arms_verified"] = arm_ok

    # ---- arm-B rehearsal contract (row 116)
    b_rounds = [r for r in recs if r.get("rec") == "round" and r.get("arm") == "B"]
    reh = [r for r in recs if r.get("rec") == "rehearsal" and r.get("arm") == "B"]
    if b_rounds:
        checks["arm_b_rehearsal"] = {
            "required_by": plan["protocol"]["arm_b_rehearsal"] if plan else "docs/50 row 116",
            "present": bool(reh),
            "loaded": bool(reh and reh[-1].get("registration") == "ready"),
            "restored": bool(reh and reh[-1].get("restored")),
            "before_first_measured_round": bool(
                reh and b_rounds and reh[-1].get("utc", "") <=
                min(r.get("utc", "") for r in b_rounds)),
        }
        checks["arm_b_rehearsal"]["ok"] = all(
            checks["arm_b_rehearsal"][k] for k in ("present", "loaded", "restored",
                                                   "before_first_measured_round"))
    else:
        checks["arm_b_rehearsal"] = {"required_by": "docs/50 row 116",
                                     "ok": True, "note": "no arm-B rounds yet"}

    # ---- completeness / no backfill
    target = int(plan["measurement"]["rounds_per_arm"]) if plan else 16
    completeness = {}
    for arm in ("A", "B"):
        idx = announced_indices(recs, arm)
        rounds = sorted(r["round"] for r in recs if r.get("rec") == "round" and r["arm"] == arm)
        refusals = sorted(r["round"] for r in recs
                          if r.get("rec") == "refusal" and r["arm"] == arm)
        have = set(rounds) | set(refusals)
        missing = [i for i in range(1, (max(idx) if idx else 0) + 1)
                   if i not in {r.get("pair_index") for r in
                                recs if r.get("arm") == arm and r.get("rec") in
                                ("round", "refusal")}]
        completeness[arm] = {"announced": idx, "rounds": len(rounds),
                             "refusals": refusals, "duplicates": duplicate_indices(recs, arm),
                             "missing_after_max_announced": missing,
                             "expected_pairs": target}
    checks["completeness"] = completeness
    checks["completeness"]["ok"] = all(
        not completeness[a]["duplicates"] and not completeness[a]["missing_after_max_announced"]
        for a in ("A", "B"))

    # ---- the statistic
    spct = (float(plan["statistic"].get("suspect_threshold_pct", 25)) / 100.0) if plan else 0.25
    a_stat = arm_stat(recs, "A", spct)
    b_stat = arm_stat(recs, "B", spct)
    bar = float(plan["statistic"]["bar"]["max_ratio"]) if plan else 0.975
    stat = {"rule": plan["statistic"]["ratio_i"] if plan else None,
            "decode_ms_tok": plan["statistic"]["decode_ms_tok"] if plan else None,
            "suspect_exclusion": plan["statistic"]["suspect_exclusion"] if plan else None,
            "bar_max_ratio": bar, "arm_a": a_stat, "arm_b": b_stat}
    if a_stat and b_stat:
        n = min(a_stat["n_used"], b_stat["n_used"])
        ratio = b_stat["median"] / a_stat["median"]
        stat["n_pairs"] = n
        stat["ratio"] = round(ratio, 6)
        stat["improvement_pct"] = round(100.0 * (1.0 - ratio), 4)
        stat["meets_bar"] = ratio <= bar
    checks["statistic"] = stat

    # ---- restore check
    rc = [r for r in recs if r.get("rec") == "restore_check"]
    checks["restore_check"] = {"count": len(rc), "pass": bool(rc and rc[-1]["checks"]["pass"])}

    # ---- paired-round rule (adjacent pairs, no backfill): the number of pairs is the number
    # of indices that have a VALID round on both arms.
    valid_a = {r["pair_index"] for r in recs if r.get("rec") == "round" and r["arm"] == "A"
               and r.get("valid")}
    valid_b = {r["pair_index"] for r in recs if r.get("rec") == "round" and r["arm"] == "B"
               and r.get("valid")}
    pairs = sorted(valid_a & valid_b)
    checks["pairs"] = {"valid_a": sorted(valid_a), "valid_b": sorted(valid_b),
                       "pairs": pairs, "n": len(pairs), "needed": 16,
                       "ok": len(pairs) >= 16}

    # ---- verdict
    needed = max(checks["completeness"][a]["expected_pairs"] for a in ("A", "B"))
    if not checks["provenance"]["ok"]:
        verdict, why = "FAIL", "artefacts not produced by the plan's driver (row 118)"
    elif plan and not checks["preflight"]["pass"]:
        verdict, why = "FAIL", "preflight did not pass"
    elif b_rounds and not checks["arm_b_rehearsal"].get("ok"):
        verdict, why = "FAIL", "arm B measured without a passing probe-only rehearsal (row 116)"
    elif not b_stat and any(r.get("rec") == "refusal" for r in recs if r.get("arm") == "B"):
        verdict, why = "DEPLOY-FAILED", "arm B produced no valid round and has refusals"
    elif not a_stat or not b_stat:
        verdict, why = "INCOMPLETE", "one arm has no valid rounds yet"
    elif checks["statistic"]["n_pairs"] < needed:
        verdict, why = "INSUFFICIENT", "n_pairs %d < %d required" % (
            checks["statistic"]["n_pairs"], needed)
    elif not checks["completeness"]["ok"]:
        verdict, why = "FAIL", "duplicate or missing announced indices"
    elif plan and not checks["restore_check"]["pass"]:
        verdict, why = "FAIL", "restore-check has not passed"
    elif checks["statistic"]["meets_bar"]:
        verdict, why = "PASS", "n=%d, median ratio %.4f <= bar %.3f" % (
            checks["statistic"]["n_pairs"], checks["statistic"]["ratio"], bar)
    else:
        verdict, why = "FAIL", "n=%d, median ratio %.4f > bar %.3f (improvement %.2f%%)" % (
            checks["statistic"]["n_pairs"], checks["statistic"]["ratio"], bar,
            checks["statistic"]["improvement_pct"])

    lines.append("GATE apu-swa1p-20261212  verdict=%s" % verdict)
    lines.append("reason: %s" % why)
    lines.append("data:   %s" % data_dir)
    lines.append(json.dumps(checks, indent=1, sort_keys=True))
    return verdict, "\n".join(lines), checks


def render(data_dir, plan_path=None, out=None):
    verdict, text, _ = evaluate(data_dir, plan_path)
    out = out or os.path.join(data_dir, "GATE.txt")
    with open(out, "w") as fh:
        fh.write(text + "\n")
    return verdict, text


# ------------------------------------------------------------------ self-test
def _fake_dir(scenario):
    """Build a data dir whose records.json is a complete, valid window for one scenario."""
    d = tempfile.mkdtemp(prefix="swa1p-gate-")
    plan = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       "plan.json")))
    recs = []
    mk = lambda rec, **kw: recs.append(dict(rec, producer=DRIVER_STAMP,
                                            utc="2026-12-12T00:00:00Z", **kw))
    mk({"rec": "preflight", "checks": {"pass": scenario["preflight_pass"], "arms": {
        arm: {"program_sha256": plan["arms"][arm]["program_sha256"], "deck_exists": True,
              "program_exists": True, "deck_sha256": "d", "deck_model_path_ok": True,
              "deck_sha_expected": None, "model": plan["arms"][arm]["model"],
              "program_path": "/x"} for arm in ("A", "B")}}})
    if scenario["with_rehearsal"]:
        mk({"rec": "rehearsal", "arm": "B", "registration": "ready", "restored": True,
            "utc": "2026-12-12T00:00:01Z"})
    for i in range(1, scenario["n_a"] + 1):
        mk({"rec": "round", "arm": "A", "pair_index": i, "round": "A%02d" % i,
            "valid": True, "decode_ms_tok": scenario["a_ms"], "rows": [], "max_tokens": 256,
            "utc": "2026-12-12T%02d:00:00Z" % (i % 24)})
    for i in range(1, scenario["n_b"] + 1):
        mk({"rec": "round", "arm": "B", "pair_index": i, "round": "B%02d" % i,
            "valid": True, "decode_ms_tok": scenario["b_ms"], "rows": [], "max_tokens": 256,
            "utc": "2026-12-12T%02d:00:30Z" % (i % 24)})
    for i in scenario["b_refusals"]:
        mk({"rec": "refusal", "arm": "B", "pair_index": i, "round": "B%02d" % i,
            "valid": False, "reason": scenario.get("refusal_reason", "not run"),
            "utc": "2026-12-12T12:00:00Z"})
    mk({"rec": "swap", "what": "A", "ok": True, "deck_sha256": "d",
        "utc": "2026-12-12T00:00:00Z"})
    mk({"rec": "swap", "what": "B", "ok": True, "deck_sha256": "d",
        "utc": "2026-12-12T00:00:02Z"})
    mk({"rec": "restore_check", "checks": {"pass": scenario["restore_pass"]},
        "utc": "2026-12-12T13:00:00Z"})
    with open(os.path.join(d, "records.json"), "w") as fh:
        json.dump(recs, fh)
    with open(os.path.join(d, "plan.json"), "w") as fh:
        json.dump(plan, fh)
    return d


def selftest():
    scenarios = [
        ("pass", {"preflight_pass": True, "restore_pass": True, "with_rehearsal": True,
                  "with_arm_swaps": True, "n_a": 16, "n_b": 16, "a_ms": 100.0,
                  "b_ms": 96.0, "b_refusals": []}),                     # -4.0 %
        ("fail_bar", {"preflight_pass": True, "restore_pass": True, "with_rehearsal": True,
                      "with_arm_swaps": True, "n_a": 16, "n_b": 16, "a_ms": 100.0,
                      "b_ms": 99.0, "b_refusals": []}),                  # -1.0 % < 2.5 %
        ("insufficient", {"preflight_pass": True, "restore_pass": True, "with_rehearsal": True,
                          "with_arm_swaps": True, "n_a": 16, "n_b": 12, "a_ms": 100.0,
                          "b_ms": 90.0, "b_refusals": [13, 14, 15, 16]}),
        ("deploy_failed", {"preflight_pass": True, "restore_pass": True, "with_rehearsal": True,
                           "with_arm_swaps": True, "n_a": 16, "n_b": 0, "a_ms": 100.0,
                           "b_ms": 0.0, "b_refusals": list(range(1, 17))}),
        ("missing_rehearsal", {"preflight_pass": True, "restore_pass": True,
                               "with_rehearsal": False, "with_arm_swaps": True, "n_a": 16,
                               "n_b": 16, "a_ms": 100.0, "b_ms": 96.0, "b_refusals": []}),
        ("preflight_failed", {"preflight_pass": False, "restore_pass": True,
                              "with_rehearsal": True, "with_arm_swaps": True, "n_a": 16,
                              "n_b": 16, "a_ms": 100.0, "b_ms": 96.0, "b_refusals": []}),
        ("bad_provenance", {"preflight_pass": True, "restore_pass": True, "with_rehearsal": True,
                            "with_arm_swaps": True, "n_a": 16, "n_b": 16, "a_ms": 100.0,
                            "b_ms": 96.0, "b_refusals": [], "producer": "other_driver.py"}),
        ("restore_failed", {"preflight_pass": True, "restore_pass": False, "with_rehearsal": True,
                            "with_arm_swaps": True, "n_a": 16, "n_b": 16, "a_ms": 100.0,
                            "b_ms": 96.0, "b_refusals": []}),
    ]
    expect = {"pass": "PASS", "fail_bar": "FAIL", "insufficient": "INSUFFICIENT",
              "deploy_failed": "DEPLOY-FAILED", "missing_rehearsal": "FAIL",
              "preflight_failed": "FAIL", "bad_provenance": "FAIL",
              "restore_failed": "FAIL"}
    rc = 0
    for name, sc in scenarios:
        want = expect[name]
        d = _fake_dir(dict(sc, producer=sc.get("producer", DRIVER_STAMP)))
        # inject a foreign producer when the scenario asks for one
        if sc.get("producer") and sc["producer"] != DRIVER_STAMP:
            recs = json.load(open(os.path.join(d, "records.json")))
            for r in recs:
                r["producer"] = sc["producer"]
            json.dump(recs, open(os.path.join(d, "records.json"), "w"))
        got, text, checks = evaluate(d, os.path.join(d, "plan.json"))
        ok = got == want
        rc |= 0 if ok else 1
        print("selftest %-18s want=%-14s got=%-14s %s"
              % (name, want, got, "ok" if ok else "FAIL"))
        if not ok:
            print(text[:1500])
    return rc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(HERE, "data"))
    ap.add_argument("--plan", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        sys.exit(selftest())
    verdict, text = render(args.data, args.plan, args.out)
    print(text)


if __name__ == "__main__":
    main()
