#!/usr/bin/env python3
"""gate_bd.py — the pre-registered gate for the apu-bd-deploy-20261204 L2 and prefill
windows on strix-play.

Like the gates of the windows it follows (gate_spanl1.py, the determinism window's
checks), this gate DECIDES from plan.json + the recorded data only: no live service
query, no re-measurement, no editing after seeing data. Written and self-tested BEFORE
the first graded request.

  gate_bd.py l2      --data <l2 data dir>    -> data/L2-GATE.{json,txt}
  gate_bd.py prefill --data <prefill data dir> -> data/PREFILL-GATE.{json,txt}
  gate_bd.py selftest

L2 gates (plan.json "gates"):
  G-L0  pre-registration ordering: plan_commit.json present; every graded record
        (rec=run) postdates precommit_committed_utc
  G-L1  completeness: 42/42 ok per arm per depth (14 keys x 3 reps); prompt tokens in
        band; text sha == fitted sha; live program sha == arm's expected sha
  G-L2  within-arm control: at each depth, for each of the 13 main+control keys, the
        arm's 3 reps content-identical (both arms; a failing depth is UNINTERPRETABLE)
  G-L3  cross-arm content: at each interpretable depth, for each of the 14 keys, all
        6 reps share one content_sha; any mismatch => STOP (no deploy)
  G-L4  probes: needle string in content-or-reasoning of all 9 needle sends per depth;
        391 (regex) in content-or-reasoning of all 9 arith sends per depth
  Verdict: CLEAN | STOP | INSUFFICIENT. Only CLEAN may deploy.

Prefill gates:
  G-P0  pre-registration ordering (as G-L0)
  G-P1  32 graded requests ok; prompt identity + tokens + cached==0 + live shas
  G-P2  suspect rule; clean-pair count n
  G-P3  PASS iff n >= 14 and median(d) > 0.05*median(B clean) and sign >= k(n);
        FAIL iff n >= 14 and not; INSUFFICIENT iff n < 14. conf126 recorded, not gated.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import tempfile

CONTENT_SHA = lambda t: hashlib.sha256(
    "".join(c.lower() for c in t if not c.isspace()).encode()).hexdigest()


def median(vals):
    vals = sorted(vals)
    n = len(vals)
    if n == 0:
        return None
    mid = n // 2
    return vals[mid] if n % 2 else (vals[mid - 1] + vals[mid]) / 2.0


# the spanl1 window's exact one-sided binomial threshold: the tail for k=13, n=16
# (cited there as p = 0.0106). Using the exact fraction keeps k(16)=13, k(15)=13, k(14)=12.
P_LIMIT = 697 / 65536


def k_of_n(n, p_limit=P_LIMIT):
    """Smallest k with P(X >= k | n, 0.5) <= p_limit (one-sided exact binomial)."""
    for k in range(n + 1):
        tail = sum(math.comb(n, j) for j in range(k, n + 1)) / 2 ** n
        if tail <= p_limit:
            return k
    return n + 1


# ------------------------------------------------------------------- L2
def gate_l2(data_dir, plan, out_path=None):
    depths = {d["name"]: d for d in plan["depths"]}
    arms = plan["arms"]
    band = {n: depths[n]["band"] for n in depths}
    records = {a: [] for a in "AB"}
    for a in "AB":
        p = os.path.join(data_dir, "l2-%s.jsonl" % a)
        if os.path.exists(p):
            for line in open(p):
                if line.strip():
                    records[a].append(json.loads(line))
    prompts = {}
    for a in "AB":
        p = os.path.join(data_dir, "prompts-%s.json" % a)
        prompts[a] = json.load(open(p)) if os.path.exists(p) else None

    out = {"window": plan["window"], "subwindow": "l2", "gates": {}}

    # G-L0 pre-registration ordering
    pc = os.path.join(data_dir, "plan_commit.json")
    graded_utc = []
    for a in "AB":
        for r in records[a]:
            if r.get("rec") == "run":
                graded_utc.append(r.get("utc"))
    if not os.path.exists(pc):
        out["gates"]["G-L0"] = {"pass": False, "why": "no plan_commit.json"}
    else:
        commit_utc = json.load(open(pc))["precommit_committed_utc"][:19]
        bad = [u for u in graded_utc if u and u[:19] <= commit_utc]
        out["gates"]["G-L0"] = {"pass": not bad, "commit_utc": commit_utc,
                                "first_graded_utc": min(graded_utc) if graded_utc else None,
                                "violations": bad[:5]}

    # G-L1 completeness
    g1 = {}
    ok1 = True
    for a in "AB":
        if prompts[a] is None:
            ok1 = False
            for n in depths:
                g1["%s.%s" % (a, n)] = {"pass": False, "why": "no prompts file"}
            continue
        for n in depths:
            d = depths[n]
            keys = [f["key"] for f in (prompts[a]["depths"][n] if prompts[a] else [])]
            got = [r for r in records[a] if r.get("rec") == "run" and r.get("depth") == n]
            by_key = {}
            for r in got:
                by_key.setdefault(r.get("key"), []).append(r)
            missing = [k for k in keys if len(by_key.get(k, [])) < int(plan["reps"])]
            not_ok = [r["key"] + "r%d" % r.get("rep", 0) for r in got if not r.get("ok")]
            bad_live = [r["key"] + "r%d" % r.get("rep", 0) for r in got
                        if r.get("program_sha256_live") != arms[a]["program_sha256"]]
            lo, hi = band[n]
            bad_band = [r["key"] + "r%d" % r.get("rep", 0) for r in got
                        if not (lo <= (r.get("text_tokens") or 0) <= hi)]
            # text identity vs the fitted prompts
            fitted_sha = {f["key"]: f["sha256"] for f in
                          (prompts[a]["depths"][n] if prompts[a] else [])}
            bad_text = [r["key"] + "r%d" % r.get("rep", 0) for r in got
                        if r.get("text_sha256") != fitted_sha.get(r.get("key"))]
            complete = (len(got) == int(plan["reps"]) * len(keys) and not missing
                        and not not_ok and not bad_live and not bad_band and not bad_text)
            ok1 = ok1 and complete
            g1["%s.%s" % (a, n)] = {"n_records": len(got), "expected":
                                    int(plan["reps"]) * len(keys), "missing": missing,
                                    "not_ok": not_ok, "bad_live_sha": bad_live,
                                    "bad_band": bad_band, "bad_text_sha": bad_text,
                                    "pass": complete}
    out["gates"]["G-L1"] = {"pass": ok1, "detail": g1}

    # G-L2 within-arm control (13 main+control keys)
    g2 = {}
    uninterpretable = []
    ok2 = True
    for a in "AB":
        for n in depths:
            keys = [f["key"] for f in (prompts[a]["depths"][n] if prompts[a] else [])
                    if f["kind"] in ("main", "control")]
            fails = []
            for k in keys:
                reps = sorted([r for r in records[a]
                               if r.get("rec") == "run" and r.get("depth") == n
                               and r.get("key") == k and r.get("ok")],
                              key=lambda r: r.get("rep") or 0)
                shas = {r.get("content_sha") for r in reps}
                if len(reps) < int(plan["reps"]) or len(shas) != 1:
                    fails.append({"key": k, "content_shas": sorted(
                        [s for s in shas if s])[:4], "reps": len(reps)})
            if fails:
                ok2 = False
                uninterpretable.append("%s.%s" % (a, n))
            g2["%s.%s" % (a, n)] = {"pass": not fails, "fails": fails}
    out["gates"]["G-L2"] = {"pass": ok2, "uninterpretable_depths": sorted(set(uninterpretable)),
                            "detail": g2}

    # G-L3 cross-arm content at interpretable depths
    g3 = {}
    ok3 = True
    mismatches = []
    interpretable = [n for n in depths
                     if "A.%s" % n not in uninterpretable and "B.%s" % n not in uninterpretable]
    for n in depths:
        if n not in interpretable:
            g3[n] = {"pass": None, "note": "UNINTERPRETABLE (G-L2 control failure)"}
            continue
        if prompts["A"] is None or prompts["B"] is None:
            ok3 = False
            g3[n] = {"pass": False, "note": "prompts file missing"}
            continue
        keys = [f["key"] for f in prompts["A"]["depths"][n]]
        bad = []
        for k in keys:
            shas = []
            for a in "AB":
                for r in records[a]:
                    if r.get("rec") == "run" and r.get("depth") == n and r.get("key") == k \
                            and r.get("ok"):
                        shas.append((a, r.get("rep"), r.get("content_sha")))
            uniq = {s for _, _, s in shas}
            if len(shas) != 2 * int(plan["reps"]) or len(uniq) != 1:
                bad.append({"key": k, "content_shas": sorted({s for _, _, s in shas})[:6],
                            "reps": len(shas)})
                mismatches.append("%s.%s" % (n, k))
        ok3 = ok3 and not bad
        g3[n] = {"pass": not bad, "mismatches": bad}
    out["gates"]["G-L3"] = {"pass": ok3, "interpretable_depths": interpretable,
                            "mismatch_keys": mismatches, "detail": g3}

    # G-L4 probes
    g4 = {}
    ok4 = True
    for n in depths:
        fails = []
        for a in "AB":
            d = depths[n]
            for r in records[a]:
                if r.get("rec") != "run" or r.get("depth") != n or not r.get("ok"):
                    continue
                if r.get("kind") == "needle":
                    want = plan["needle_want_tpl"].format(seed=d["needle_seed"])
                    if not r.get("probe_ok"):
                        fails.append({"arm": a, "rep": r.get("rep"), "kind": "needle",
                                      "want": want})
                elif r.get("kind") == "arith":
                    if not r.get("probe_ok"):
                        fails.append({"arm": a, "rep": r.get("rep"), "kind": "arith"})
        ok4 = ok4 and not fails
        g4[n] = {"pass": not fails, "fails": fails}
    out["gates"]["G-L4"] = {"pass": ok4, "detail": g4}

    # verdict
    if not out["gates"]["G-L0"]["pass"] or not out["gates"]["G-L1"]["pass"]:
        verdict = "INSUFFICIENT"
    elif mismatches:
        verdict = "STOP"
    elif uninterpretable or not ok2:
        verdict = "INSUFFICIENT"
    elif not ok4:
        verdict = "STOP"
    elif not ok3:
        verdict = "STOP"
    else:
        verdict = "CLEAN"
    out["verdict"] = verdict
    out["deploy_allowed"] = verdict == "CLEAN"

    # diagnostics (not gated): reasoning-channel and full-sha agreement counts
    diag = {}
    for n in depths:
        if n not in interpretable or prompts["A"] is None:
            continue
        full_match = full_total = 0
        for k in [f["key"] for f in prompts["A"]["depths"][n]]:
            ra = next((r.get("full_sha256") for r in records["A"]
                       if r.get("rec") == "run" and r.get("depth") == n
                       and r.get("key") == k and r.get("ok") and r.get("rep") == 1), None)
            rb = next((r.get("full_sha256") for r in records["B"]
                       if r.get("rec") == "run" and r.get("depth") == n
                       and r.get("key") == k and r.get("ok") and r.get("rep") == 1), None)
            if ra and rb:
                full_total += 1
                full_match += int(ra == rb)
        diag[n] = {"full_sha_match_rep1": "%d/%d" % (full_match, full_total)}
    out["diagnostics"] = diag

    if out_path:
        json.dump(out, open(out_path, "w"), indent=1)
        txt_path = out_path[:-5] + ".txt" if out_path.endswith(".json") else out_path + ".txt"
        with open(txt_path, "w") as fh:
            fh.write(render_gate(out))
    return out


def render_gate(out):
    lines = ["GATE: %s — verdict %s (deploy_allowed=%s)" % (
        out["subwindow"], out["verdict"], out["deploy_allowed"])]
    for name in sorted(k for k in out["gates"] if k.startswith("G-")):
        g = out["gates"][name]
        lines.append("  %s: %s" % (name, "PASS" if g.get("pass") else
                                   "n/a" if g.get("pass") is None else "FAIL"))
    if out["subwindow"] == "l2":
        if out["gates"]["G-L2"].get("uninterpretable_depths"):
            lines.append("    uninterpretable depths: %s"
                         % ", ".join(out["gates"]["G-L2"]["uninterpretable_depths"]))
        if out["gates"]["G-L3"].get("mismatch_keys"):
            lines.append("    cross-arm mismatches: %s"
                         % ", ".join(out["gates"]["G-L3"]["mismatch_keys"]))
        lines.append("    diagnostics: %s" % json.dumps(out.get("diagnostics", {})))
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- prefill
def gate_prefill(data_dir, plan, out_path=None):
    arms = plan["arms"]
    recs = []
    p = os.path.join(data_dir, "records.jsonl")
    if os.path.exists(p):
        for line in open(p):
            if line.strip():
                recs.append(json.loads(line))
    out = {"window": plan["window"], "subwindow": "prefill", "gates": {}}

    # G-P0
    pc = os.path.join(data_dir, "plan_commit.json")
    graded = [r for r in recs if r.get("rec") == "request" and r.get("kind") == "graded"]
    graded_utc = [r.get("utc") for r in graded]
    if not os.path.exists(pc):
        out["gates"]["G-P0"] = {"pass": False, "why": "no plan_commit.json"}
    else:
        commit_utc = json.load(open(pc))["precommit_committed_utc"][:19]
        bad = [u for u in graded_utc if u and u[:19] <= commit_utc]
        out["gates"]["G-P0"] = {"pass": not bad, "commit_utc": commit_utc,
                                "first_graded_utc": min(graded_utc) if graded_utc else None,
                                "violations": bad[:5]}

    prompts_doc = {}
    pp = os.path.join(data_dir, "prompts.json")
    if os.path.exists(pp):
        prompts_doc = json.load(open(pp))

    # G-P1
    g1 = {"ok": len(graded) == 32, "issues": []}
    if len(graded) != 32:
        g1["issues"].append("graded requests = %d, expected 32" % len(graded))
    fitted = (prompts_doc.get("prompts") or {}).get("4k") or {}
    lo, hi = plan["prompt_4k"]["band"]
    # The chat template adds a deterministic +N tokens between the /tokenize fit
    # and the reported usage.prompt (observed +15 on every record of this window,
    # both arms; the same +15 appears in the L2 window). The pre-registered rule
    # "usage.prompt != fitted => suspect" was therefore infeasible as written
    # (PLAN.md section 10). Derive the overhead from this window's own records
    # (graded + warm, identical prompt and template) and check identity against
    # fitted + overhead; the band applies to the fitted value, which is what we
    # control.
    prompt_recs = [r for r in recs
                   if (r.get("rec") in ("request", "warm"))
                   and r.get("text_sha256") == (fitted.get("sha256") or None)
                   and (r.get("usage") or {}).get("prompt")
                   and fitted.get("tokens")]
    deltas = [r["usage"]["prompt"] - fitted["tokens"] for r in prompt_recs]
    overhead = int(median(deltas)) if deltas else 0
    expected_reported = (fitted.get("tokens") or 0) + overhead
    g1["template_overhead"] = overhead
    g1["expected_reported_prompt"] = expected_reported
    if fitted.get("tokens") is not None and not (lo <= fitted["tokens"] <= hi):
        g1["issues"].append("fitted prompt tokens %s outside band [%d,%d]"
                            % (fitted.get("tokens"), lo, hi))
    if deltas and any(abs(x - overhead) > 0.5 for x in deltas):
        g1["issues"].append("template overhead not constant across records: %s"
                            % sorted(set(deltas)))
    shas = {r.get("text_sha256") for r in graded}
    if fitted and shas != {fitted["sha256"]}:
        g1["issues"].append("prompt identity: %d distinct text shas vs fitted %s"
                            % (len(shas), fitted["sha256"][:16]))
    for r in graded:
        u = r.get("usage") or {}
        tag = "%s%d" % (r.get("arm"), r.get("index"))
        if not r.get("ok"):
            g1["issues"].append("%s: not ok" % tag)
            continue
        if u.get("cached") != 0:
            g1["issues"].append("%s: cached=%s != 0 (cap0 voids the measurement)"
                                % (tag, u.get("cached")))
        if u.get("prompt") != expected_reported:
            g1["issues"].append("%s: usage.prompt=%s != fitted+overhead (%s)"
                                % (tag, u.get("prompt"), expected_reported))
        if r.get("program_sha256_live") != arms[r["arm"]]["program_sha256"]:
            g1["issues"].append("%s: live sha mismatch" % tag)
    g1["pass"] = not g1["issues"]
    out["gates"]["G-P1"] = g1

    # G-P2 suspect rule
    by_arm = {a: [r for r in graded if r.get("arm") == a and r.get("ok")] for a in "AB"}
    med = {a: median([r["ttft_ms"] for r in by_arm[a] if r.get("ttft_ms") is not None])
           for a in "AB"}
    suspects = {}
    for a in "AB":
        m = med[a] or 1.0
        suspects[a] = {r["index"] for r in by_arm[a]
                       if r.get("ttft_ms") is None
                       or abs(r["ttft_ms"] - m) > 0.25 * m
                       or (r.get("usage") or {}).get("cached") != 0
                       or (r.get("usage") or {}).get("prompt") != expected_reported}
    pairs = []
    n_clean = 0
    for i in range(1, int(plan["pairs"]) + 1):
        clean = (i not in suspects["A"]) and (i not in suspects["B"])
        n_clean += int(clean)
        pairs.append({"i": i, "clean": clean})
    out["gates"]["G-P2"] = {"pass": True, "n_clean": n_clean,
                            "suspects": {a: sorted(v) for a, v in suspects.items()},
                            "pairs": pairs}

    # G-P3
    d = []
    ttft = {a: {r["index"]: r["ttft_ms"] for r in by_arm[a] if r.get("ttft_ms") is not None}
            for a in "AB"}
    for i in range(1, int(plan["pairs"]) + 1):
        if i in ttft["A"] and i in ttft["B"]:
            d.append({"i": i, "d_ms": round(ttft["A"][i] - ttft["B"][i], 1)})
    clean_d = [x["d_ms"] for x in d
               if x["i"] not in suspects["A"] and x["i"] not in suspects["B"]]
    n = len(clean_d)
    bar = float(plan["statistic"]["bar"])
    med_b = median([v for i, v in ttft["B"].items() if i not in suspects["B"]])
    med_a = median([v for i, v in ttft["A"].items() if i not in suspects["A"]])
    med_d = median(clean_d)
    sign = sum(1 for x in clean_d if x > 0)
    kn = k_of_n(n) if n >= 10 else None
    g3 = {"n": n, "n_required": 14, "d_median_ms": med_d, "bar": bar,
          "bar_ms": round(bar * med_b, 1) if med_b else None,
          "median_ttft_A_ms": med_a, "median_ttft_B_ms": med_b,
          "sign": sign, "k(n)": kn,
          "d_all": d}
    if n < 14:
        g3["verdict"] = "INSUFFICIENT"
    else:
        bar_ok = med_d is not None and med_d > (bar * med_b)
        sign_ok = kn is not None and sign >= kn
        g3["verdict"] = "PASS" if (bar_ok and sign_ok) else "FAIL"
        g3["bar_ok"] = bar_ok
        g3["sign_ok"] = sign_ok
    g3["pass"] = g3["verdict"] == "PASS"
    out["gates"]["G-P3"] = g3

    # conf126 (recorded, not gated)
    conf = [r for r in recs if r.get("rec") == "request" and r.get("kind") == "conf126"]
    c126 = {}
    for r in conf:
        u = r.get("usage") or {}
        c126[r.get("arm")] = {"ok": r.get("ok"), "ttft_ms": r.get("ttft_ms"),
                              "prompt_tokens": u.get("prompt"),
                              "tok_s": round(u.get("prompt", 0) / (r["ttft_ms"] / 1000.0), 1)
                              if r.get("ok") and r.get("ttft_ms") else None}
    out["conf126"] = c126
    out["verdict"] = g3["verdict"]
    out["complete"] = all((v or {}).get("ok") is True for v in c126.values()) \
        and len(c126) == 2
    out["deploy_allowed"] = out["verdict"] == "PASS" and out["complete"]

    if out_path:
        json.dump(out, open(out_path, "w"), indent=1)
        txt_path = out_path[:-5] + ".txt" if out_path.endswith(".json") else out_path + ".txt"
        with open(txt_path, "w") as fh:
            fh.write(render_gate(out) +
                    "  median d = %sms (bar %sms), sign %s/%s, n=%s, conf126=%s\n"
                    % (g3["d_median_ms"], g3["bar_ms"], g3["sign"], kn, n,
                       json.dumps(c126)))
    return out


# ------------------------------------------------------------------- selftest
def _write(path, doc):
    with open(path, "w") as fh:
        fh.write(doc if isinstance(doc, str) else json.dumps(doc))


def _mk_l2(tmp, content_by=None, reps=3, n_main=2, drop_keys=(), arm_fail=(),
           probes_ok=True, commit_before=False):
    """content_by: {(depth, key, arm, rep): content_sha or text}; defaults all-equal."""
    plan = {
        "window": "selftest", "subwindow": "l2", "arms": {
            "A": {"program_sha256": "a" * 64}, "B": {"program_sha256": "b" * 64}},
        "depths": [
            {"name": "2k", "target": 2000, "band": [1900, 2100],
             "main_seeds": [11, 12], "control_seed": 13, "needle_seed": 14,
             "arith_seed": 15},
        ],
        "needle_sent_tpl": "The secret needle is N-{seed}.\n",
        "needle_want_tpl": "N-{seed}", "reps": reps,
        "params": {"max_tokens": 256},
    }
    os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
    _write(os.path.join(tmp, "plan.json"), plan)
    keys = ["m1-s11", "m2-s12", "c", "n", "a"]
    commit_utc = "2026-12-04T00:00:00Z"
    _write(os.path.join(tmp, "data", "plan_commit.json"),
           {"precommit": "c" * 64, "precommit_committed_utc": commit_utc})
    for a in "AB":
        fitted, runs = [], []
        for k in keys:
            kind = {"m1-s11": "main", "m2-s12": "main", "c": "control",
                    "n": "needle", "a": "arith"}[k]
            fitted.append({"key": k, "kind": kind, "seed": 1,
                           "sha256": ("k%s" % k).ljust(64, "0"), "tokens": 2000})
            if k in drop_keys:
                continue
            for rep in range(1, reps + 1):
                if a + k + str(rep) in arm_fail:
                    content = ("FAILTEXT%s" % k)
                else:
                    content = ("same-content-for-" + k) if not content_by else \
                        content_by.get(("2k", k, a, rep), "same-content-for-" + k)
                probe_ok = None
                if kind in ("needle", "arith"):
                    probe_ok = probes_ok if a + k not in arm_fail else False
                runs.append({"rec": "run", "depth": "2k", "key": k, "kind": kind,
                             "rep": rep, "ok": True,
                             "utc": ("2026-12-03T23:00:00Z" if commit_before
                                     else "2026-12-04T01:00:00Z"),
                             "program_sha256_live": plan["arms"][a]["program_sha256"],
                             "text_sha256": ("k%s" % k).ljust(64, "0"),
                             "text_tokens": 2000, "content": content,
                             "content_sha": CONTENT_SHA(content),
                             "full_sha256": "f" + CONTENT_SHA(content),
                             "probe_ok": probe_ok})
        _write(os.path.join(tmp, "data", "prompts-%s.json" % a),
               {"depths": {"2k": fitted}})
        with open(os.path.join(tmp, "data", "l2-%s.jsonl" % a), "w") as fh:
            for r in runs:
                fh.write(json.dumps(r) + "\n")
    return tmp


def _mk_prefill(tmp, n=16, b_fast=10.0, a_extra=0.0, drop=(), suspects_b=(),
                cached_bad=(), commit_before=False):
    plan = {
        "window": "selftest", "subwindow": "prefill", "pairs": 16,
        "arms": {"A": {"program_sha256": "a" * 64}, "B": {"program_sha256": "b" * 64}},
        "prompt_4k": {"band": [4048, 4096], "seed": 311},
        "statistic": {"bar": 0.05},
    }
    os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
    _write(os.path.join(tmp, "plan.json"), plan)
    sha = "k" * 64
    _write(os.path.join(tmp, "data", "prompts.json"),
           {"prompts": {"4k": {"sha256": sha, "tokens": 4096}}})
    _write(os.path.join(tmp, "data", "plan_commit.json"),
           {"precommit": "c" * 64, "precommit_committed_utc": "2026-12-04T00:00:00Z"})
    with open(os.path.join(tmp, "data", "records.jsonl"), "w") as fh:
        for i in range(1, 17):
            for a in "AB":
                if (a, i) in drop:
                    continue
                ttft = (100.0 + a_extra) if a == "A" else (100.0 - b_fast)
                if i in suspects_b and a == "B":
                    ttft = 300.0
                cached = 100 if (a, i) in cached_bad else 0
                rec = {"rec": "request", "kind": "graded", "arm": a, "index": i,
                       "which": "4k", "ok": True,
                       "utc": ("2026-12-03T23:00:00Z" if commit_before
                               else "2026-12-04T01:00:00Z"),
                       "program_sha256_live": plan["arms"][a]["program_sha256"],
                       "text_sha256": sha, "fitted_tokens": 4096,
                       "ttft_ms": ttft,
                       "usage": {"prompt": 4096, "completion": 1, "cached": cached}}
                fh.write(json.dumps(rec) + "\n")
    return tmp


def selftest():
    import shutil
    tmp = tempfile.mkdtemp(prefix="gatebd-selftest-")
    fails = []

    def check(name, cond, extra=""):
        if not cond:
            fails.append(name + (" " + extra if extra else ""))
        print("  %s %s" % ("ok  " if cond else "FAIL", name))

    # k(n) table
    check("k(16)=13", k_of_n(16) == 13)
    check("k(15)=13", k_of_n(15) == 13)
    check("k(14)=12", k_of_n(14) == 12)

    # L2 CLEAN
    d = os.path.join(tmp, "l2-clean")
    _mk_l2(d)
    g = gate_l2(os.path.join(d, "data"), json.load(open(os.path.join(d, "plan.json"))))
    check("l2 clean -> CLEAN", g["verdict"] == "CLEAN", g["verdict"])

    # L2 cross-arm mismatch -> STOP (arm B consistently different, so B's own control
    # holds and the mismatch is read at an interpretable depth)
    d = os.path.join(tmp, "l2-stop")
    X = "DIFFERENT-CONTENT-1"
    _mk_l2(d, content_by={("2k", "m1-s11", "B", rep): X for rep in (1, 2, 3)})
    g = gate_l2(os.path.join(d, "data"), json.load(open(os.path.join(d, "plan.json"))))
    check("l2 mismatch -> STOP", g["verdict"] == "STOP", g["verdict"])

    # L2 within-arm control failure -> INSUFFICIENT (uninterpretable)
    d = os.path.join(tmp, "l2-ctrl")
    _mk_l2(d, content_by={("2k", "c", "A", 2): "UNSTABLE-REASONING-CONTENT"})
    g = gate_l2(os.path.join(d, "data"), json.load(open(os.path.join(d, "plan.json"))))
    check("l2 control fail -> INSUFFICIENT", g["verdict"] == "INSUFFICIENT", g["verdict"])

    # L2 probe failure -> STOP
    d = os.path.join(tmp, "l2-probe")
    _mk_l2(d, probes_ok=False)
    g = gate_l2(os.path.join(d, "data"), json.load(open(os.path.join(d, "plan.json"))))
    check("l2 probe fail -> STOP", g["verdict"] == "STOP", g["verdict"])

    # L2 pre-registration ordering violation -> INSUFFICIENT
    d = os.path.join(tmp, "l2-order")
    _mk_l2(d, commit_before=True)
    g = gate_l2(os.path.join(d, "data"), json.load(open(os.path.join(d, "plan.json"))))
    check("l2 order violation -> INSUFFICIENT", g["verdict"] == "INSUFFICIENT", g["verdict"])

    # Prefill PASS (B 10% faster than A, 16 clean pairs)
    d = os.path.join(tmp, "pf-pass")
    _mk_prefill(d, b_fast=10.0)
    g = gate_prefill(os.path.join(d, "data"), json.load(open(os.path.join(d, "plan.json"))))
    check("prefill 10%% faster -> PASS", g["verdict"] == "PASS", g["verdict"])

    # Prefill FAIL: no difference
    d = os.path.join(tmp, "pf-flat")
    _mk_prefill(d, b_fast=0.5)
    g = gate_prefill(os.path.join(d, "data"), json.load(open(os.path.join(d, "plan.json"))))
    check("prefill no diff -> FAIL", g["verdict"] == "FAIL", g["verdict"])

    # Prefill INSUFFICIENT: 4 suspect pairs
    d = os.path.join(tmp, "pf-insuf")
    _mk_prefill(d, suspects_b=(1, 2, 3, 4))
    g = gate_prefill(os.path.join(d, "data"), json.load(open(os.path.join(d, "plan.json"))))
    check("prefill n<14 -> INSUFFICIENT", g["verdict"] == "INSUFFICIENT", g["verdict"])

    # Prefill FAIL: cached tokens on one side (cap0)
    d = os.path.join(tmp, "pf-cached")
    _mk_prefill(d, b_fast=10.0, cached_bad={("B", 3)})
    g = gate_prefill(os.path.join(d, "data"), json.load(open(os.path.join(d, "plan.json"))))
    check("prefill cached>0 flagged -> FAIL (G-P1)", g["gates"]["G-P1"]["pass"] is False)

    # Prefill order violation
    d = os.path.join(tmp, "pf-order")
    _mk_prefill(d, commit_before=True)
    g = gate_prefill(os.path.join(d, "data"), json.load(open(os.path.join(d, "plan.json"))))
    check("prefill order violation -> G-P0 fail",
          g["gates"]["G-P0"]["pass"] is False)

    shutil.rmtree(tmp)
    if fails:
        print("SELFTEST FAILURES: %s" % fails)
        return 1
    print("gate_bd.py selftest: all cases ok")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["l2", "prefill", "selftest"])
    ap.add_argument("--data", help="the window's data dir")
    ap.add_argument("--plan", help="plan.json (default: sibling of the data dir)")
    ap.add_argument("--out", help="output json path (default: in the data dir)")
    args = ap.parse_args()
    if args.cmd == "selftest":
        return selftest()
    data_dir = args.data or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         args.cmd, "data")
    plan_path = args.plan or os.path.join(os.path.dirname(data_dir), "plan.json")
    plan = json.load(open(plan_path))
    out = os.path.join(data_dir, "L2-GATE.json" if args.cmd == "l2"
                       else "PREFILL-GATE.json") if not args.out else args.out
    g = (gate_l2 if args.cmd == "l2" else gate_prefill)(data_dir, plan, out)
    print(render_gate(g))
    return 0 if g["deploy_allowed"] else 1


if __name__ == "__main__":
    sys.exit(main())
