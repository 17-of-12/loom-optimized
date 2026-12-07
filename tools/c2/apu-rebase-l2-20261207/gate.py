#!/usr/bin/env python3
"""gate.py — the only interpretation the apu-rebase-l2-20261207 window produces.

Reads data/records.jsonl + plan.json and emits data/GATE.txt / data/GATE.json:

  G-R1  identity     every graded record's live program sha == its arm's registered sha, and its
                     prompt sha == the registered request-set sha (a request sent while the wrong
                     program was live voids the run)
  G-R2  completeness 135 graded requests per arm (15 keys x 3 reps x 3 depths), all ok
  cells              per (arm, depth, key): ANSWERED / TRUNCATED / MIXED from finish_reason
  cross-arm          per (depth, key): EQUAL / BOTH-TRUNCATED / TRUNCATION-ASYMMETRIC /
                     UNSTABLE-WITHIN-ARM / MISMATCH / INCOMPLETE (rules in plan.json), with the
                     exact diff (first divergent character + both continuations) for MISMATCH
  answers            the answerable keys checked against their registered answers
                     (a -> "391", n -> the depth's needle string)
  verdict            content-equivalent / not content-equivalent / inconclusive
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import commonbd as cb  # noqa: E402

DATA = os.path.join(HERE, "data")
L2PROMPTS = os.path.join(HERE, "l2prompts.json")
DEPTH_ORDER = ["2k", "32k", "180k"]
lines = []
_PROMPTS = None


def prompts():
    global _PROMPTS
    if _PROMPTS is None:
        _PROMPTS = json.load(open(L2PROMPTS))
    return _PROMPTS


def emit(s=""):
    lines.append(s)
    print(s)


def first_diff(a, b):
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]:
            return i
    return n if len(a) != len(b) else -1


def quote(text, n=160):
    t = " ".join(text.split())
    return repr(t[:n] + ("…" if len(t) > n else ""))


def cell(reps):
    """(arm, depth, key) cell class from its rep records."""
    if not reps or any(r is None for r in reps) or not all(r.get("ok") for r in reps):
        return "INCOMPLETE", reps
    fins = [r.get("finish_reason") for r in reps]
    if all(f == "stop" for f in fins):
        return "ANSWERED", reps
    if all(f == "length" for f in fins):
        return "TRUNCATED", reps
    return "MIXED", reps


def expected_answer(plan, key, depth):
    ans = plan["request_set"]["answerable"]
    if key == "a":
        return ans["a"]["expected_content"]
    if key == "n":
        return ans["n"]["expected_content"][depth]
    return None


def rep_records(records, arm, depth, key, nreps):
    out = []
    for rep in range(1, nreps + 1):
        tag = "l2-%s-%s-%s-r%d" % (arm.lower(), depth, key, rep)
        cands = sorted([r for r in records if r.get("tag") == tag],
                       key=lambda r: (r.get("utc") or "",))
        ok = [r for r in cands if r.get("ok")]
        out.append(ok[-1] if ok else (cands[-1] if cands else None))
    return out


def identity_gate(records, plan):
    problems = []
    graded = [r for r in records if r.get("rec") == "graded"]
    registered = {}
    for depth, rows in prompts()["depths"].items():
        for r in rows:
            registered[(depth, r["key"])] = r["sha256"]
    for r in graded:
        arm = r.get("arm")
        if arm not in plan["arms"]:
            problems.append("record %s: unknown arm %r" % (r.get("tag"), arm))
            continue
        if r.get("live_sha256") != plan["arms"][arm]["program_sha256"]:
            problems.append("%s: live sha %s != registered %s"
                            % (r.get("tag"), str(r.get("live_sha256"))[:12],
                               plan["arms"][arm]["program_sha256"][:12]))
        want = registered.get((r.get("depth"), r.get("key")))
        if want is None:
            problems.append("%s: prompt not in the registered set" % r.get("tag"))
        elif r.get("prompt_sha256") != want:
            problems.append("%s: prompt sha %s != registered %s"
                            % (r.get("tag"), str(r.get("prompt_sha256"))[:12], want[:12]))
        if r.get("max_tokens") != plan["params"]["max_tokens"]:
            problems.append("%s: max_tokens %s != registered %s"
                            % (r.get("tag"), r.get("max_tokens"), plan["params"]["max_tokens"]))
        if r.get("temperature") != plan["params"]["temperature"]:
            problems.append("%s: temperature %s != registered %s"
                            % (r.get("tag"), r.get("temperature"), plan["params"]["temperature"]))
    emit("# G-R1 — identity (live program sha per request + prompt sha + params)")
    if problems:
        emit("G-R1 FAIL (%d): %s" % (len(problems), "; ".join(problems[:6])))
    else:
        emit("G-R1 PASS: %d graded records, every one sent while its arm's registered program was "
             "live, on a registered prompt sha, at max_tokens %s / temperature %s"
             % (len(graded), plan["params"]["max_tokens"], plan["params"]["temperature"]))
    return problems, graded


def completeness_gate(graded, plan):
    emit("")
    emit("# G-R2 — completeness (135 requests per arm)")
    out = {}
    nreps = plan["request_set"]["reps_per_key"]
    all_ok = True
    for arm in ("A", "B"):
        out[arm] = {}
        for depth in DEPTH_ORDER:
            rows = plan["request_set"]["depths"][depth]["keys"]
            got = sum(1 for k in rows for r in rep_records(graded, arm, depth, k, nreps)
                      if r is not None and r.get("ok"))
            want = len(rows) * nreps
            out[arm][depth] = {"ok": got, "want": want}
            all_ok = all_ok and got >= want
            emit("  arm %s %-4s %3d/%3d ok" % (arm, depth, got, want))
    emit("G-R2 %s" % ("PASS" if all_ok else "INCOMPLETE (see counts)"))
    return all_ok, out


def per_depth(records, plan):
    nreps = plan["request_set"]["reps_per_key"]
    result = {}
    for depth in DEPTH_ORDER:
        emit("")
        emit("## %s" % depth)
        emit("key           kind      A(cell,ct,reasoning-chars)        B(cell,ct,reasoning-chars)"
             "              status")
        rows = plan["request_set"]["depths"][depth]["keys"]
        depth_res = {}
        for key in rows:
            ra = rep_records(records, "A", depth, key, nreps)
            rb = rep_records(records, "B", depth, key, nreps)
            ca, ra = cell(ra)
            cbh, rb = cell(rb)
            if "INCOMPLETE" in (ca, cbh):
                status = "INCOMPLETE"
            elif ca == "TRUNCATED" and cbh == "TRUNCATED":
                status = "BOTH-TRUNCATED"
            elif ca == "ANSWERED" and cbh == "ANSWERED":
                sa = {r["content_sha_ws"] for r in ra}
                sb = {r["content_sha_ws"] for r in rb}
                if sa == sb and len(sa) == 1:
                    status = "EQUAL"
                elif len(sa) > 1 or len(sb) > 1:
                    status = "UNSTABLE-WITHIN-ARM"
                else:
                    status = "MISMATCH"
            elif ca == "MIXED" or cbh == "MIXED":
                status = "MIXED"
            else:
                status = "TRUNCATION-ASYMMETRIC"
            # answerable check
            answer = {}
            want_ans = expected_answer(plan, key, depth)
            if want_ans is not None:
                for arm, reps_ in (("A", ra), ("B", rb)):
                    answer[arm] = [brief(r, want_ans) for r in reps_]
            entry = {"key": key, "status": status,
                     "A": {"cell": ca, "reps": [brief(r) for r in ra]},
                     "B": {"cell": cbh, "reps": [brief(r) for r in rb]}}
            if want_ans is not None:
                entry["answer_check"] = answer
                entry["expected_answer"] = want_ans
            if status == "MISMATCH":
                entry["diff"] = [rep_diff(ra[i], rb[i]) for i in range(nreps)
                                 if ra[i] and rb[i]]
            depth_res[key] = entry
            emit("%-11s %-9s %-31s %-31s %s"
                 % (key, kind(depth, key),
                    "%s/%s/%s" % (ca, joined(ra, "completion_tokens"), joined(ra, "reasoning_chars")),
                    "%s/%s/%s" % (cbh, joined(rb, "completion_tokens"), joined(rb, "reasoning_chars")),
                    status))
        result[depth] = depth_res
    return result


def kind(depth, key):
    for row in prompts()["depths"][depth]:
        if row["key"] == key:
            return row["kind"]
    return "?"


def brief(r, want=None):
    """The fields of one graded record the gate reasons over (content omitted unless the key
    has a registered answer, so GATE.json stays small for the 1024-token rows)."""
    if r is None:
        out = {"finish": None, "completion_tokens": None, "reasoning_chars": None,
               "prompt_tokens": None, "cached_tokens": None, "content": None,
               "content_sha_ws": None}
        if want:
            out["has_expected"] = None
            out["expected_in_reasoning"] = None
        return out
    out = {"finish": r.get("finish_reason"), "completion_tokens": r.get("completion_tokens"),
           "reasoning_chars": r.get("reasoning_chars"), "prompt_tokens": r.get("prompt_tokens"),
           "cached_tokens": r.get("cached_tokens"), "content_sha_ws": r.get("content_sha_ws")}
    if want:
        out["content"] = r.get("content")
        out["has_expected"] = want in " ".join((r.get("content") or "").split())
        out["expected_in_reasoning"] = want in (r.get("reasoning") or "")
    return out


def joined(reps, field):
    vals = [str(r.get(field)) if r else "—" for r in reps]
    s = ",".join(v if len(v) <= 6 else v[:6] for v in vals)
    return s


def rep_diff(a, b):
    i = first_diff(a.get("content") or "", b.get("content") or "")
    return {"first_diff_char": i,
            "A": quote(a.get("content") or ""), "B": quote(b.get("content") or ""),
            "A_sha_ws": a.get("content_sha_ws"), "B_sha_ws": b.get("content_sha_ws")}


def verdict(result, plan):
    emit("")
    emit("# Verdict")
    answerable_fail, inconclusive, open_mismatch = [], [], []
    for depth in DEPTH_ORDER:
        for key, e in result[depth].items():
            if key in ("a", "n"):
                if e["status"] in ("INCOMPLETE",):
                    inconclusive.append("%s/%s" % (depth, key))
                elif e["status"] in ("TRUNCATED", "BOTH-TRUNCATED", "TRUNCATION-ASYMMETRIC",
                                     "MIXED"):
                    inconclusive.append("%s/%s(%s)" % (depth, key, e["status"]))
                else:
                    bad = [arm for arm in ("A", "B")
                           if not all(x.get("has_expected") for x in e["answer_check"][arm])]
                    if e["status"] == "MISMATCH":
                        answerable_fail.append("%s/%s" % (depth, key))
                    elif bad:
                        answerable_fail.append("%s/%s(answer missing on %s)"
                                               % (depth, key, ",".join(bad)))
            elif e["status"] == "MISMATCH":
                open_mismatch.append("%s/%s" % (depth, key))
    if answerable_fail:
        v = "NOT CONTENT-EQUIVALENT"
        why = "answerable keys differ or mis-answer: %s" % ", ".join(answerable_fail)
    elif inconclusive:
        v = "INCONCLUSIVE"
        why = ("answerable cells not decidable at %s (truncated/not-run at the registered budget); "
               "open-ended keys differ: %s"
               % (", ".join(inconclusive), ", ".join(open_mismatch) or "none"))
    elif open_mismatch:
        v = "NOT CONTENT-EQUIVALENT"
        why = "open-ended keys differ with both arms self-consistent: %s" % ", ".join(open_mismatch)
    else:
        v = "CONTENT-EQUIVALENT"
        why = "every answerable key answered identically on both arms at every depth and no " \
              "open-ended key shows a content mismatch"
    emit("VERDICT: %s — %s" % (v, why))
    emit("")
    emit("SCOPE: %s" % ("greedy temperature-0 free-running content at 2k/32k/180k on "
                        "loom-serve-apu (strix-play), arm A 854354a3 vs arm B c8ab834b; this is "
                        "the content half of the docs/23 L2 surface, not the full-vocabulary KL "
                        "rung, which needs a capture-patched sequence package for both arms"))
    return {"verdict": v, "reason": why,
            "answerable_fail": answerable_fail, "inconclusive": inconclusive,
            "open_ended_mismatch": open_mismatch}


def main():
    plan = json.load(open(os.path.join(HERE, "plan.json")))
    records = cb.load_records(DATA)
    emit("# apu-rebase-l2-20261207 — L2 content-equivalence gate")
    emit("generated %s · %d records in data/records.jsonl" % (cb.now_utc(), len(records)))
    emit("")
    problems, graded = identity_gate(records, plan)
    complete, counts = completeness_gate(graded, plan)
    result = per_depth(records, plan)
    v = verdict(result, plan)
    restore = [r for r in records if r.get("rec") == "restore-check"]
    if restore:
        r = restore[-1]
        emit("")
        emit("# Restore")
        line = ("restore-check %s: sha %s ok=%s registration=%s compile_errors=%s models=%s "
                "391=%s units=%s serve_processes=%s"
                % ("PASS" if r.get("program_sha_ok") and r.get("registration") == "ready"
                   and r.get("has_391") and r.get("units_active") == ["active", "active"]
                   else "FAIL",
                   str(r.get("program_sha256"))[:16], r.get("program_sha_ok"),
                   r.get("registration"), r.get("compile_errors"), r.get("models"),
                   r.get("content_391"), r.get("units_active"), r.get("serve_processes")))
        emit(line)
    doc = {"utc": cb.now_utc(), "g_r1": {"problems": problems}, "g_r2": counts,
           "params": plan["params"], "depths": result, "verdict": v}
    with open(os.path.join(DATA, "GATE.json"), "w") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
    with open(os.path.join(DATA, "GATE.txt"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
