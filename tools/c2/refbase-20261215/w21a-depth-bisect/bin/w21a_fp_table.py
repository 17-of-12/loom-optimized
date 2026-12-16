#!/usr/bin/env python3
"""w21a_fp_table.py — W21-A window-2 companion fingerprint table (venus-side analysis).

Reads the per-depth round JSONs written by w6a_workload.py (pulled from casper) and emits,
per depth: per-round fingerprint (session-sorted 4-tuple of sha256(content+NUL+reason)),
per-session family membership, pairwise round-pair agreement, and a consistency check that
each round's recorded rows[k].text_sha256 equals sha256(content + NUL + reason) (the value
scan_score.py / fingerprint_gate.py recompute). Cross-checks distinct/repertoire counts
against the scan_score.py --json output for the same depth. Descriptive only — the decision
rule lives in w21a-depth-bisect/PLAN.md §4 and is applied by the analyst, not here.

Usage: w21a_fp_table.py --depths "1024 1025 ..." --rounds-root <dir-with-scan-subdirs>
                        [--scan-json <dir-with-scan-<depth>.json>] [--json <out>] [--md <out>]
"""
import argparse
import glob
import hashlib
import json
import os
import sys


def text_sha(row):
    return hashlib.sha256((row["content"] + "\x00" + row["reason"]).encode()).hexdigest()


def round_fp(rows):
    shas = tuple(text_sha(r) for r in sorted(rows, key=lambda r: r["session"]))
    return shas


def analyze_depth(round_dir):
    rounds = []
    for f in sorted(glob.glob(os.path.join(round_dir, "bd_*.json"))):
        d = json.load(open(f))
        rows = d.get("rows", [])
        errs = []
        if len(rows) != 4:
            errs.append("session count %d != 4" % len(rows))
        for r in rows:
            rec = r.get("text_sha256")
            recomp = text_sha(r)
            if rec != recomp:
                errs.append("session %s text_sha256 mismatch: recorded %s != recomputed %s"
                            % (r.get("session"), rec, recomp))
        shas = round_fp(rows) if len(rows) == 4 else None
        rounds.append({
            "label": d.get("label", os.path.basename(f)),
            "valid": not errs,
            "errors": errs,
            "session_shas": list(shas) if shas else None,
            "fp_sha": hashlib.sha256("\x00".join(shas).encode()).hexdigest() if shas else None,
            "prompt_tokens": [r.get("prompt_tokens") for r in rows],
        })
    valid = [r for r in rounds if r["valid"]]
    fps = {}
    for r in valid:
        fps.setdefault(r["fp_sha"], []).append(r["label"])
    per_session = {}
    for r in valid:
        for k, s in enumerate(r["session_shas"]):
            per_session.setdefault(k, {}).setdefault(s, 0)
            per_session[k][s] += 1
    # pairwise round-pair agreement (valid rounds only)
    n_pairs = n_agree = 0
    for i in range(len(valid)):
        for j in range(i + 1, len(valid)):
            n_pairs += 1
            if valid[i]["fp_sha"] == valid[j]["fp_sha"]:
                n_agree += 1
    return {
        "rounds": rounds,
        "n_files": len(rounds),
        "n_valid": len(valid),
        "distinct_fingerprints": len(fps),
        "repertoire": sorted((len(v) for v in fps.values()), reverse=True),
        "family_labels": {fp: sorted(labs) for fp, labs in fps.items()},
        "per_session_families": {str(k): {s: c for s, c in v.items()}
                                 for k, v in per_session.items()},
        "pairwise_agreement": {"pairs": n_pairs, "agreeing": n_agree,
                               "fraction": (n_agree / n_pairs) if n_pairs else None},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--depths", required=True)
    ap.add_argument("--rounds-root", required=True)
    ap.add_argument("--scan-json", default=None)
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    a = ap.parse_args()
    depths = a.depths.split()
    out = {}
    for depth in depths:
        rd = os.path.join(a.rounds_root, "scan", depth)
        if not os.path.isdir(rd):
            print("MISSING depth dir: %s" % rd, file=sys.stderr)
            out[depth] = {"status": "not_attempted"}
            continue
        res = analyze_depth(rd)
        if a.scan_json:
            sj = os.path.join(a.scan_json, "scan-%s.json" % depth)
            if os.path.exists(sj):
                s = json.load(open(sj))
                res["scan_score_crosscheck"] = {
                    "scan_score_distinct": s["distinct_fingerprints"],
                    "scan_score_valid": s["valid"],
                    "agree": s["distinct_fingerprints"] == res["distinct_fingerprints"]
                             and s["valid"] == res["n_valid"],
                }
        out[depth] = res
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(out, fh, indent=1, sort_keys=True)
            fh.write("\n")
    if a.md:
        lines = ["| depth | files | valid | distinct FP | repertoire | pairwise agreement |",
                 "|---|---|---|---|---|---|"]
        for depth in depths:
            r = out[depth]
            if r.get("status") == "not_attempted":
                lines.append("| %s | - | - | - | - | not_attempted |" % depth)
                continue
            pa = r["pairwise_agreement"]
            paf = "n/a" if pa["fraction"] is None else "%d/%d = %.1f%%" % (
                pa["agreeing"], pa["pairs"], 100 * pa["fraction"])
            lines.append("| %s | %d | %d | %d | %s | %s |" % (
                depth, r["n_files"], r["n_valid"], r["distinct_fingerprints"],
                r["repertoire"], paf))
        with open(a.md, "w") as fh:
            fh.write("\n".join(lines) + "\n")
    print(json.dumps({d: {k: v for k, v in r.items()
                          if k in ("status", "n_files", "n_valid", "distinct_fingerprints",
                                   "repertoire", "pairwise_agreement", "scan_score_crosscheck")}
                      for d, r in out.items()}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())