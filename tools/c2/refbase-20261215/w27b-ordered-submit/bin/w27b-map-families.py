#!/usr/bin/env python3
"""w27b-map-families.py — cross-arm per-session family map (venus-side, W27-B).

For each arm directory of per-round workload JSONs (w6a_workload.py / w27b_stagger.py
summary format), computes per-session text-sha families across rounds. Then, using the
control arm (A, concurrent) as reference, classifies each control session as:
  - "variable": its text sha differs across control rounds (candidate truncated/factorised)
  - "fixed":    its text sha is identical across all control rounds
and for every ordered arm reports, per session: the stable sha (if any), whether it
matches the control arm's fixed-family sha for that session, and the arrival receipts
(t_send_rel / t_first_event_rel spread). Descriptive only — decision rules live in PLAN.md.

Usage: w27b-map-families.py --control <dir> --arm <label>=<dir> [...] [--json out] [--md out]
"""
import argparse, glob, hashlib, json, os


def text_sha(row):
    return hashlib.sha256((row["content"] + "\x00" + row["reason"]).encode()).hexdigest()


def load_arm(d):
    rounds = []
    for f in sorted(glob.glob(os.path.join(d, "x4_*.json"))):
        j = json.load(open(f))
        rows = sorted(j.get("rows", []), key=lambda r: r["session"])
        rounds.append({"label": j.get("label", os.path.basename(f)),
                       "shas": [text_sha(r) for r in rows],
                       "t_send": [r.get("t_send_rel") for r in rows],
                       "t_first": [r.get("t_first_event_rel") for r in rows],
                       "submit_mode": j.get("submit_mode")})
    return rounds


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--control", required=True)
    ap.add_argument("--arm", action="append", required=True, help="LABEL=DIR")
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    a = ap.parse_args()
    ctrl = load_arm(a.control)
    n = len(ctrl[0]["shas"]) if ctrl else 0
    out = {"control_dir": a.control, "n_control_rounds": len(ctrl)}
    # control per-session variability + fixed reference shas
    ctrl_var, ctrl_fixed = [], []
    for k in range(n):
        shas = {r["shas"][k] for r in ctrl}
        (ctrl_var if len(shas) > 1 else ctrl_fixed).append(k)
    out["control_variable_sessions"] = ctrl_var
    out["control_fixed_sessions"] = ctrl_fixed
    out["control_fixed_shas"] = {str(k): ctrl[0]["shas"][k] for k in ctrl_fixed}
    arms = {}
    for spec in a.arm:
        label, d = spec.split("=", 1)
        rounds = load_arm(d)
        per_sess = {}
        for k in range(n):
            shas = {r["shas"][k] for r in rounds}
            per_sess[str(k)] = {"n_rounds": len(rounds), "n_distinct": len(shas),
                                "shas": sorted(shas),
                                "matches_control_fixed": (len(shas) == 1 and
                                    list(shas)[0] == out["control_fixed_shas"].get(str(k)))}
        fps = {tuple(r["shas"]) for r in rounds}
        t_sends = [r["t_send"] for r in rounds if r["t_send"] and all(x is not None for x in r["t_send"])]
        spread = None
        if t_sends:
            spreads = [round(max(r) - min(r), 4) for r in t_sends]
            spread = {"min": min(spreads), "max": max(spreads)}
        arms[label] = {"dir": d, "n_rounds": len(rounds), "distinct_fps": len(fps),
                       "submit_mode": rounds[0]["submit_mode"] if rounds else None,
                       "t_send_spread_s": spread, "per_session": per_sess}
    out["arms"] = arms
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(out, fh, indent=1, sort_keys=True)
            fh.write("\n")
    if a.md:
        lines = ["| arm | rounds | distinct FP | t_send spread (s) | per-session stable? | matches control fixed? |",
                 "|---|---|---|---|---|---|"]
        for label, r in arms.items():
            sp = r["t_send_spread_s"]
            sps = "n/a" if not sp else "%.3f-%.3f" % (sp["min"], sp["max"])
            stable = sum(1 for v in r["per_session"].values() if v["n_distinct"] == 1)
            match = sum(1 for v in r["per_session"].values() if v["matches_control_fixed"])
            lines.append("| %s | %d | %d | %s | %d/%d | %d/%d |" % (
                label, r["n_rounds"], r["distinct_fps"], sps, stable, n, match, n))
        with open(a.md, "w") as fh:
            fh.write("\n".join(lines) + "\n")
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())