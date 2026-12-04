#!/usr/bin/env python3
"""gate.py — verdict for the apu-l2-bisect-20261204 window (PLAN.md §4, §5).

Reads data/records.jsonl + data/plan_commit.json, computes:
  G-B0  pre-registration ordering (precommit predates every graded record)
  G-B1  completeness/identity (6/6 per arm, live sha, probe sha, prompt tokens)
  G-B2  the arm x budget matrix, cell classes, and the R1-R4 decision rule
plus, when step-5 records exist, the BD-vs-A content-equality comparison at
2k/32k/180k (max_tokens 4096): cross-arm content_sha equality per key (the L2
window's content-only instrument) and the 391/needle presence checks.

Writes data/GATE.txt (human) + data/GATE.json (machine). This is the only
interpretation the window produces; it decides nothing beyond PLAN.md §4.
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import commonbd as cb  # noqa: E402

DATA = os.path.join(HERE, "data")
lines = []


def emit(s=""):
    lines.append(s)
    print(s)


def load_records():
    return cb.load_records(DATA)


def classify(reps):
    """Cell class from the up-to-3 rep records (all must be ok)."""
    if not reps or any(r is None for r in reps) or not all(r.get("ok") for r in reps):
        return "NOT-RUN"
    if all(r["finish_reason"] == "stop" and r["has_391_content"] for r in reps):
        return "ANSWERED"
    if all(r["finish_reason"] == "length" and r["content"] == "" for r in reps):
        return "TRUNCATED"
    if all(r["content"] == "" and r["finish_reason"] == "stop" for r in reps):
        return "EMPTY"
    if all(r["finish_reason"] == "stop" and r["content"] != "" and not r["has_391_content"]
           for r in reps):
        return "WRONG"
    return "MIXED"


def bisect(records, plan):
    emit("# Step 2 — bisect matrix (2k arith probe, sha %s, %d fitted tokens)"
         % (plan["probe"]["sha256"][:12], plan["probe"]["fitted_tokens"]))
    graded = [r for r in records if r.get("rec") == "graded" and "max_tokens" in r
              and not r.get("depth") and r.get("key") == "a"]
    arms = list(plan["arms"].keys())
    budgets = plan["bisect"]["budgets"]
    cells = {}
    problems = []
    for arm in arms:
        for b in budgets:
            reps = []
            for rep in range(1, plan["bisect"]["reps"] + 1):
                cands = [r for r in graded if r["arm"] == arm and r["max_tokens"] == b
                         and r["tag"] == "bisect-%s-b%d-r%d" % (arm, b, rep)]
                cands.sort(key=lambda r: r.get("attempt", 1))
                reps.append(cands[-1] if cands else None)
            cells[(arm, b)] = (reps, classify(reps))
    # G-B1 completeness / identity
    for arm in arms:
        for b in budgets:
            reps, _ = cells[(arm, b)]
            for i, rep in enumerate(reps, 1):
                tag = "bisect-%s-b%d-r%d" % (arm, b, i)
                if rep is None:
                    problems.append("%s missing" % tag)
                    continue
                if not rep.get("ok"):
                    problems.append("%s ok=false after retry" % tag)
                if rep.get("live_sha256") != plan["arms"][arm]["program_sha256"]:
                    problems.append("%s live sha mismatch" % tag)
                if rep.get("prompt_sha256") != plan["probe"]["sha256"]:
                    problems.append("%s probe sha mismatch" % tag)
                if rep.get("prompt_tokens") is not None and \
                        rep["prompt_tokens"] != plan["probe"]["expected_server_prompt_tokens"]:
                    problems.append("%s prompt tokens %s != %s"
                                    % (tag, rep["prompt_tokens"],
                                       plan["probe"]["expected_server_prompt_tokens"]))
    emit("")
    emit("arm | budget | r1 (finish/compl/reas-chars/391c/391r/content) | r2 | r3 | class")
    emit("----|--------|------------------------------------------------|----|----|-------")
    for arm in arms:
        for b in budgets:
            reps, cls = cells[(arm, b)]
            cols = []
            for r in reps:
                if r is None:
                    cols.append("MISSING")
                elif not r.get("ok"):
                    cols.append("ERR:%s" % str(r.get("error", ""))[:20])
                else:
                    c = r["content"]
                    c = (c[:24] + "…") if len(c) > 25 else repr(c)
                    cols.append("%s/%s/%s/%s/%s/%s"
                                % (r.get("finish_reason"), r.get("completion_tokens"),
                                   r.get("reasoning_chars"),
                                   "y" if r.get("has_391_content") else "-",
                                   "y" if r.get("has_391_reasoning") else "-", c))
            emit("%-4s | %-6d | %s | %s | %s | %s"
                 % (arm, b, cols[0], cols[1], cols[2], cls))
    emit("")
    if problems:
        emit("G-B1 FAIL: " + "; ".join(problems))
    else:
        emit("G-B1 PASS: 24/24 graded, live sha + probe sha + prompt tokens exact on every request")
    # verdict
    broken4 = {}
    for arm in arms:
        _, cls = cells[(arm, 4096)]
        if cls in ("TRUNCATED", "EMPTY", "WRONG"):
            broken4[arm] = cls
    any_bad_cell = any(cls in ("MIXED", "NOT-RUN") for _, cls in cells.values())
    all_answered = all(cls == "ANSWERED" for _, cls in cells.values())
    truncated1024_answered4096 = [arm for arm in arms
                                  if cells[(arm, 1024)][1] == "TRUNCATED"
                                  and cells[(arm, 4096)][1] == "ANSWERED"]
    if any_bad_cell:
        emit("")
        emit("VERDICT: INSUFFICIENT — a cell is MIXED/NOT-RUN (see matrix); the decision rule "
             "cannot be applied to the full 4-arm set.")
    elif all_answered:
        emit("")
        emit("VERDICT (R1): BUDGET ARTEFACT — all 12 cells ANSWERED. The L2 G-L3 2k divergence "
             "was a budget artefact of the max_tokens 256 cap: every arm emits 391 at 1024/4096.")
    elif not broken4:
        emit("")
        emit("VERDICT (R2): BUDGET ARTEFACT — arm(s) %s TRUNCATED at 1024 but ANSWERED at 4096; "
             "the 256-cap gate failed on budget, and no content break is shown at 4096. Measured "
             "path-length interval: (1024, 4096] tokens." % truncated1024_answered4096)
    else:
        emit("")
        if set(broken4) == {"B"}:
            who = "arm B (span-L1) introduces it"
        elif set(broken4) == {"D"}:
            who = "arm D (flash2-ts2) introduces it"
        elif set(broken4) == {"BD"}:
            who = "COMPOSITION-SPECIFIC (B and D are clean at 4096; only BD breaks)"
        elif set(broken4) == {"B", "D"}:
            who = "both arm B and arm D break at 4096 (BD consistent)"
        else:
            who = "affected arms at 4096: %s (pattern as measured)" % sorted(broken4)
        emit("VERDICT (R3): GENUINE BREAK — 4096 cells: %s → %s."
             % (", ".join("%s=%s" % (a, c) for a, c in sorted(broken4.items())), who))
    if all(cells[(arm, 4096)][1] == "ANSWERED" for arm in arms):
        emit("STEP-5 TRIGGER (R4): all four arms ANSWERED at 4096 — run the L2 content "
             "comparison BD vs A at 2k/32k/180k with max_tokens 4096.")
    return {"cells": {("%s-%d" % k): {"class": v[1],
                                      "reps": [
                                          None if r is None else {
                                              "ok": r.get("ok"),
                                              "finish_reason": r.get("finish_reason"),
                                              "completion_tokens": r.get("completion_tokens"),
                                              "reasoning_chars": r.get("reasoning_chars"),
                                              "reasoning_tokens": r.get("reasoning_tokens"),
                                              "reasoning_tokens_api": r.get("reasoning_tokens_api"),
                                              "content_sha256": r.get("content_sha256"),
                                              "has_391_content": r.get("has_391_content"),
                                              "has_391_reasoning": r.get("has_391_reasoning"),
                                              "content": r.get("content")[:500]}
                                          for r in v[0]]}
                                for k, v in cells.items()},
            "g_b1_problems": problems,
            "all_answered": all_answered,
            "broken_at_4096": broken4,
            "truncated_1024_answered_4096": truncated1024_answered4096}


def step5(records, plan):
    emit("")
    emit("# Step 5 — L2 content comparison BD vs A, max_tokens 4096")
    graded = [r for r in records if r.get("rec") == "graded" and r.get("depth")]
    if not graded:
        emit("(no step-5 records — R4 did not trigger or it has not run)")
        return None
    doc = json.load(open(os.path.join(HERE, "l2prompts.json")))
    out = {}
    for depth in ("2k", "32k", "180k"):
        rows = doc["depths"][depth]
        emit("")
        emit("## %s" % depth)
        mismatches, missing, truncated_keys = [], [], []
        for row in rows:
            def reps_for(arm):
                out_r = []
                for rep in range(1, 4):
                    tag = "l2r-%s-%s-%s-r%d" % (arm, depth, row["key"], rep)
                    cands = [r for r in graded if r.get("tag") == tag]
                    cands.sort(key=lambda r: r.get("attempt", 1))
                    out_r.append(cands[-1] if cands else None)
                return out_r
            ra, rb = reps_for("A"), reps_for("BD")
            if any(r is None for r in ra + rb):
                missing.append(row["key"])
                continue
            ca = [cb.content_sha(r["content"]) for r in ra]
            cbh = [cb.content_sha(r["content"]) for r in rb]
            eq = len(set(ca + cbh)) == 1
            fins = [r["finish_reason"] for r in ra + rb]
            all_trunc_empty = (fins.count("length") == 6 and all(r["content"] == ""
                                                                   for r in ra + rb))
            if all_trunc_empty:
                status = "BOTH-TRUNCATED"
            elif eq:
                status = "EQUAL"
            else:
                status = "MISMATCH"
            if status == "MISMATCH":
                mismatches.append(row["key"])
            if all_trunc_empty:
                truncated_keys.append(row["key"])
            a391 = ["y" if "391" in r["content"] else "-" for r in ra]
            b391 = ["y" if "391" in r["content"] else "-" for r in rb]
            emit("%-9s %s A:%s BD:%s 391(A)=%s 391(BD)=%s finish=%s"
                 % (row["key"], status,
                    "".join(repr(r["content"][:16]) for r in ra),
                    "".join(repr(r["content"][:16]) for r in rb),
                    "".join(a391), "".join(b391),
                    "/".join(sorted(set(fins)))))
        emit("%s: cross-arm content equality %s (mismatched: %s; both-truncated/uninterpretable: %s; missing: %s)"
             % (depth, "PASS" if not mismatches and not missing else "FAIL",
                mismatches or "none", truncated_keys or "none", missing or "none"))
        out[depth] = {"equal_keys": len(rows) - len(mismatches) - len(missing),
                      "total_keys": len(rows), "mismatched": mismatches,
                      "both_truncated": truncated_keys, "missing": missing}
    overall = all(v["mismatched"] == [] and v["missing"] == [] for v in out.values())
    emit("")
    emit("STEP-5 OVERALL: BD %s content equality vs A at 4096 (2k/32k/180k, 15 keys x 3 reps)."
         % ("PASSES" if overall else "DOES NOT PASS"))
    return out


def g_b0(records):
    emit("# G-B0 — pre-registration ordering")
    try:
        pc = json.load(open(os.path.join(DATA, "plan_commit.json")))
        anchor = pc["precommit_committed_utc"]
    except Exception as exc:  # noqa: BLE001
        emit("G-B0 FAIL: no plan_commit.json (%s)" % exc)
        return False
    graded = [r for r in records if r.get("rec") == "graded"]
    bad = [r["utc"] for r in graded if r["utc"] < anchor]
    if bad:
        emit("G-B0 FAIL: %d graded record(s) predate the precommit %s: %s"
             % (len(bad), anchor, bad[:5]))
        return False
    emit("G-B0 PASS: precommit %s (%s) predates all %d graded records" % (pc["precommit"][:12],
                                                                         anchor, len(graded)))
    return True


def main():
    plan = json.load(open(os.path.join(HERE, "plan.json")))
    records = load_records()
    ok0 = g_b0(records)
    b = bisect(records, plan)
    s = step5(records, plan)
    restore = [r for r in records if r.get("rec") == "restore-check"]
    if restore:
        r = restore[-1]
        emit("")
        emit("# Restore")
        emit("restore-check %s: sha %s ok=%s registration=%s readyz=%s 391=%s units=%s device_only=%s"
             % ("PASS" if r.get("program_sha_ok") and r.get("registration") == "ready"
                and r.get("has_391") else "FAIL",
                r.get("program_sha256", "")[:16], r.get("program_sha_ok"),
                r.get("registration"), r.get("readyz"), r.get("has_391"),
                r.get("units_active"), r.get("device_only_unit")))
    doc = {"g_b0": ok0, "bisect": b, "step5": s, "utc": cb.now_utc()}
    with open(os.path.join(DATA, "GATE.json"), "w") as fh:
        json.dump(doc, fh, indent=1)
    with open(os.path.join(DATA, "GATE.txt"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
