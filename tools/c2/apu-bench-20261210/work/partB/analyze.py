#!/usr/bin/env python3
"""analyze.py PULL|BAR|VERDICT MODE — the Part B analyzer, all three steps from one file.

  pull MODE     copy the window's artefacts off strix-play into work/partB/<mode>/
  bar MODE      the pre-measurement step: compute the significance bar from the BASELINE
                rounds only and freeze it in bar-decision.json (refuses to overwrite).
                Same discipline as apu-ggu-lds-20261209/analyze.py: the bar is decided from
                the baseline arm's own spread before any pair is read.
  verdict MODE  the per-round table + the per-variant verdict lines, computed from
                rounds.jsonl and bar-decision.json.

Every threshold comes from work/partB/preregistration.json — this file deliberately has no
tunable constants of its own beyond what the registration names.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))              # .../apu-bench-20261210
REG = json.load(open(os.path.join(HERE, "preregistration.json")))
HOST = os.environ.get("HOST", "austinsr@192.168.6.143")
REMOTE_BASE = os.environ.get("REMOTE_BASE", "/home/austinsr/loom-bench-20261210")


def med(xs):
    return statistics.median(xs) if xs else None


def sign_p_ge(k, n):
    """exact one-sided binomial P(X >= k) for p = 1/2"""
    return sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n


def metric(row):
    """ms per 1,000 decoded tokens, prefill removed (preregistration.metric)."""
    ct = (row.get("usage") or {}).get("completion_tokens")
    wall, ttft = row.get("wall_s"), row.get("ttft_s")
    if not ct or wall is None or ttft is None:
        return None
    gen = wall - ttft
    if gen <= 0:
        return None
    return 1000.0 * gen / ct


def stage_dir(mode):
    d = os.path.join(HERE, mode)
    os.makedirs(d, exist_ok=True)
    return d


def cmd_pull(mode):
    d = stage_dir(mode)
    outs = [f"partB/window.{mode}.out"] + (["partB/window.out"] if mode != "abort" else [])
    for remote, local in ((f"partB/rounds.{mode}.jsonl", "rounds.jsonl"),
                          (outs[0], "window.out"),
                          ("partB/window.log", "window.log")):
        p = subprocess.run(["ssh", "-o", "StrictHostKeyChecking=no", HOST,
                            f"cat {REMOTE_BASE}/{remote}"], capture_output=True, text=True, timeout=120)
        if p.returncode != 0:
            print(f"pull: {remote}: rc={p.returncode} {p.stderr.strip()[:120]}")
            continue
        open(os.path.join(d, local), "w").write(p.stdout)
        print(f"pull: {remote} -> work/partB/{mode}/{local} ({len(p.stdout)} B)")
    return 0


def load_rounds(mode):
    path = os.path.join(stage_dir(mode), "rounds.jsonl")
    return [json.loads(l) for l in open(path) if l.strip()]


def cmd_bar(mode):
    d = stage_dir(mode)
    path = os.path.join(d, "bar-decision.json")
    if os.path.exists(path):
        print(f"bar: {path} exists — the bar is frozen once measured\n{open(path).read()}")
        return 0
    rows = load_rounds(mode)
    if not rows:
        print(f"bar: no rounds in {mode}")
        return 1
    out, rounds_sha = {}, hashlib.sha256(
        open(os.path.join(d, "rounds.jsonl"), "rb").read()).hexdigest()
    variants = [mode] if mode in ("gemm", "gdn") else ["gemm", "gdn"]
    for v in variants:
        base = [metric(r) for r in rows if r["variant"] == v and r["arm"] == "base"]
        base = [m for m in base if m]
        if len(base) < 4:
            out[v] = {"bar": REG["decision_rule"]["floor"], "n_base": len(base),
                      "note": "fewer than 4 baseline rounds — base bar"}
            continue
        m = med(base)
        mad_ratio = med([abs(x - m) for x in base]) / m
        base_bar = REG["decision_rule"]["floor"]
        bar = min(REG["decision_rule"]["raise_only_cap"] if "raise_only_cap" in REG["decision_rule"] else 0.10,
                  max(base_bar, 2 * mad_ratio)) if mad_ratio > base_bar / 2 else base_bar
        out[v] = {"bar": round(bar, 5), "base_bar": base_bar, "mad_ratio": round(mad_ratio, 5),
                  "n_base": len(base), "baseline_median_ms_per_1k": round(m, 2),
                  "note": "raised" if bar > base_bar else "base"}
    doc = {"mode": mode, "rounds_sha256": rounds_sha,
           "prereg_sha256": hashlib.sha256(open(os.path.join(HERE, "preregistration.json"), "rb").read()).hexdigest(),
           "bar": out}
    text = json.dumps(doc, indent=1, sort_keys=True) + "\n"
    open(path, "w").write(text)
    print(text, end="")
    return 0


def pair_table(rows, variant):
    by = {(r["variant"], r["arm"], r["round"]): r for r in rows}
    rounds = sorted({rnd for (v, a, rnd) in by if v == variant})
    table, diffs, invalid = [], [], []
    for rnd in rounds:
        rb, rv = by.get((variant, "base", rnd)), by.get((variant, variant, rnd))
        if rb is None or rv is None:
            continue
        reason = ""
        tol = REG["validity"]["completion_token_tolerance"]
        ptol = REG["validity"]["prompt_token_tolerance"]
        obs = {}
        for arm in ("base", variant):
            r = rb if arm == "base" else rv
            u = r.get("usage") or {}
            if not r.get("ok"):
                reason = (reason + f" {arm}:not-ok").strip()
            elif r.get("finish_reason") not in ("stop", "length"):
                reason = (reason + f" {arm}:finish={r.get('finish_reason')}").strip()
            elif not u.get("completion_tokens"):
                reason = (reason + f" {arm}:no-usage").strip()
            else:
                obs[arm] = (u["completion_tokens"], u.get("prompt_tokens"))
        if not reason and len(obs) == 2 and abs(obs["base"][0] - obs[variant][0]) > tol:
            reason = f"completion_tokens {obs['base'][0]}/{obs[variant][0]}"
        if not reason and len(obs) == 2:
            pbs = [obs["base"][1], obs[variant][1]]
            if None not in pbs and abs(pbs[0] - pbs[1]) > ptol:
                reason = f"prompt_tokens {pbs[0]}/{pbs[1]}"
        mb, mv = metric(rb), metric(rv)
        if not reason and (mb is None or mv is None):
            reason = "metric-unavailable"
        row = {"round": rnd,
               "base_program": rb.get("program_sha", "")[:12],
               "variant_program": rv.get("program_sha", "")[:12],
               "base_completion_tokens": obs.get("base", (None, None))[0],
               "variant_completion_tokens": obs.get(variant, (None, None))[0],
               "base_ms_per_1k": round(mb, 2) if mb else None,
               "variant_ms_per_1k": round(mv, 2) if mv else None,
               "base_health_s": rb.get("health_s"), "variant_health_s": rv.get("health_s"),
               "base_utc": rb.get("utc"), "variant_utc": rv.get("utc")}
        if not reason:
            row["ratio"] = round(mv / mb, 5)
            row["rel_diff"] = round((mb - mv) / mb, 5)
            diffs.append((mb - mv) / mb)
        else:
            row["invalid"] = reason
            invalid.append(row)
        table.append(row)
    return table, diffs, invalid


def cmd_verdict(mode):
    d = stage_dir(mode)
    rows = load_rounds(mode)
    bar_path = os.path.join(d, "bar-decision.json")
    if not os.path.exists(bar_path):
        print("verdict: run `analyze.py bar %s` first (the bar is frozen before the pairs are read)" % mode)
        return 1
    bar_doc = json.load(open(bar_path))
    variants = [mode] if mode in ("gemm", "gdn") else sorted({r["variant"] for r in rows})
    lines, result = [], {"mode": mode, "bar": bar_doc, "variants": {}}
    for v in variants:
        st = REG["variants"][v]["static"]
        table, diffs, invalid = pair_table(rows, v)
        bar = bar_doc["bar"][v]["bar"] if v in bar_doc["bar"] else REG["decision_rule"]["floor"]
        need = REG["decision_rule"]["sign_consistency_min"]
        n = len(diffs)
        entry = {"static": st, "kernel": REG["variants"][v]["kernel"],
                 "program_sha": REG["variants"][v]["program_sha"],
                 "table": table, "pairs_valid": n,
                 "pairs_total": len({r["round"] for r in rows if r["variant"] == v}),
                 "invalid_pairs": invalid, "bar": bar}
        if n:
            md = med(diffs)
            pos = sum(1 for x in diffs if x > 0)
            entry.update({"median_rel_diff": round(md, 5),
                          "median_ms_per_1k_gain_pct": round(100 * md, 3),
                          "sign_faster": pos, "sign_slower": n - pos,
                          "p_one_sided_at_observed_sign": round(min(sign_p_ge(max(pos, n - pos), n), 1.0), 6)})
            if n < REG["decision_rule"].get("min_valid_pairs", 8):
                verdict = "INCONCLUSIVE"
                why = f"only {n} valid pairs (< {REG['decision_rule'].get('min_valid_pairs', 8)})"
            elif abs(md) <= bar:
                verdict, why = "INCONCLUSIVE", f"|median| {abs(md):.5f} <= bar {bar:.5f}"
            elif max(pos, n - pos) < need:
                verdict, why = "INCONCLUSIVE", f"sign count {max(pos, n - pos)}/{n} < {need}"
            else:
                verdict = "PASS"
                why = ("variant faster" if md > 0 else "variant slower") + \
                      f", |median| {abs(md):.5f} > bar {bar:.5f}, sign {max(pos, n - pos)}/{n}"
            entry["verdict"], entry["reason"] = verdict, why
            lines.append(f"{v}({REG['variants'][v]['kernel']}) W{REG['variants'][v].get('from_W')}->W{REG['variants'][v].get('to_W')} "
                         f"LDS {st['lds_before']}B->{st['lds_after']}B tier {st['tier_before']}->{st['tier_after']} "
                         f"emulator {st['emulator_mix_pct']:+.2f}% | n={n} pairs, "
                         f"median rel_diff {md:+.5f} ({100 * md:+.2f}%), bar {bar:.5f}, "
                         f"sign {max(pos, n - pos)}/{n} -> {verdict}: {why}")
        else:
            entry["verdict"], entry["reason"] = "INCONCLUSIVE", "no valid pairs"
            lines.append(f"{v}({REG['variants'][v]['kernel']}) — no valid pairs")
        result["variants"][v] = entry
    text = json.dumps(result, indent=1, sort_keys=True) + "\n"
    open(os.path.join(d, "analysis.json"), "w").write(text)
    print("\n".join(lines))
    return 0


def cmd_combo():
    """Cross-variant summary table for the report: measured rows + the registered static row."""
    out = []
    for mode in ("gemm", "gdn", "both"):
        p = os.path.join(HERE, mode, "analysis.json")
        if not os.path.exists(p):
            continue
        doc = json.load(open(p))
        out.append({"mode": mode,
                    "variants": {v: {"verdict": e.get("verdict"), "reason": e.get("reason"),
                                     "pairs_valid": e.get("pairs_valid"),
                                     "median_rel_diff": e.get("median_rel_diff"),
                                     "bar": e.get("bar")}
                                 for v, e in doc["variants"].items()}})
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0


CMDS = {"pull": cmd_pull, "bar": cmd_bar, "verdict": cmd_verdict, "combo": lambda *a: cmd_combo()}


def main(argv):
    cmd = (argv[1] if len(argv) > 1 else "").lower()
    if cmd not in CMDS:
        print(__doc__)
        return 2
    return CMDS[cmd](*argv[2:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
