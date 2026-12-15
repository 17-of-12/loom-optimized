#!/usr/bin/env python3
"""compare_gates.py — W6-A equivalence-gate comparator (PLAN.md §1).

Groups (each a fresh-restart run unless stated; all on the draft0 deck):
  G1a  t=4 regime, 4 sessions ~102-tok prompts:  g1a_a1 g1a_a2 g1a_b1 g1a_b2
  G1b  t=1 regime, 1 session:                    g1b_a1 g1b_a2 g1b_b1 g1b_b2
  G2a  t=2 regime, 2 sessions:                   g2a_a1 g2a_a2 g2a_b1 g2a_b2
  G2b  same-restart repeats, 4 sessions:         g2b_a_r1 g2b_a_r2 | g2b_b_r1 g2b_b_r2
                                                 (r2 runs need NO restart between)

A group PASSES iff every run in it is identical to every other run in the
group, per session, on (text_sha256, tokens, prompt_tokens). Within-arm
identity is required before cross-arm identity is interpretable (W5-A's E1
tightening): if the two A runs differ or the two B runs differ the group is
GATE_UNSTABLE (instrument problem, not attributable to the patch); if both
arms are internally stable but A != B the group is GATE_FAIL (wiring bug per
W4-B EQUIV.md §4).

Decisions (written to <W>/equivalence_gate.json; the driver reads them):
  GATE_PASS      all four groups pass — the only decision that lets the window
                 proceed to timing.
  GATE_UNSTABLE  any group with a within-arm mismatch.
  GATE_FAIL      no within-arm mismatch, but a cross-arm mismatch exists.
  GATE_ERROR     a record is missing/unreadable (fail closed, never a pass).

Always exits 0 (the driver branches on the written decision).

Usage: compare_gates.py <W>
"""
import json
import os
import sys

GROUPS = {
    "G1a": {"labels": ["g1a_a1", "g1a_a2", "g1a_b1", "g1a_b2"],
            "a_labels": ["g1a_a1", "g1a_a2"], "b_labels": ["g1a_b1", "g1a_b2"],
            "nsess": 4,
            "regime": "t=4, 4 sessions, ~102-token prompts, 256 tok, T=0 seed 7"},
    "G1b": {"labels": ["g1b_a1", "g1b_a2", "g1b_b1", "g1b_b2"],
            "a_labels": ["g1b_a1", "g1b_a2"], "b_labels": ["g1b_b1", "g1b_b2"],
            "nsess": 1,
            "regime": "t=1, 1 session, ~102-token prompt, 256 tok, T=0 seed 7"},
    "G2a": {"labels": ["g2a_a1", "g2a_a2", "g2a_b1", "g2a_b2"],
            "a_labels": ["g2a_a1", "g2a_a2"], "b_labels": ["g2a_b1", "g2a_b2"],
            "nsess": 2,
            "regime": "t=2, 2 sessions, ~102-token prompts, 256 tok, T=0 seed 7"},
    "G2b": {"labels": ["g2b_a_r1", "g2b_a_r2", "g2b_b_r1", "g2b_b_r2"],
            "a_labels": ["g2b_a_r1", "g2b_a_r2"], "b_labels": ["g2b_b_r1", "g2b_b_r2"],
            "nsess": 4,
            "regime": "same-restart repeats of the G1a workload; r2 has NO restart"},
}
FIELDS = ("text_sha256", "tokens", "prompt_tokens")


def load_rows(w, label):
    fn = os.path.join(w, "runs", "%s.summary.json" % label)
    s = json.load(open(fn))
    rows = s["rows"]
    return rows


def sig(rows):
    """Per-session comparison signature."""
    return [{f: r[f] for f in FIELDS} for r in rows]


def diffs(ra, rb):
    out = []
    sa, sb = sig(ra), sig(rb)
    if len(sa) != len(sb):
        return [{"kind": "nsess", "a": len(sa), "b": len(sb)}]
    for k, (x, y) in enumerate(zip(sa, sb)):
        for f in FIELDS:
            if x[f] != y[f]:
                out.append({"session": k, "field": f, "a": x[f], "b": y[f]})
    return out


def evaluate_group(w, spec):
    recs = {}
    for lab in spec["labels"]:
        recs[lab] = load_rows(w, lab)
    res = {"regime": spec["regime"],
           "text_sha256": {lab: [r["text_sha256"] for r in recs[lab]]
                           for lab in spec["labels"]},
           "tokens": {lab: [r["tokens"] for r in recs[lab]] for lab in spec["labels"]},
           "cached_all_zero": all(r["cached_tokens"] == 0
                                  for lab in spec["labels"] for r in recs[lab])}
    a0, a1 = recs[spec["a_labels"][0]], recs[spec["a_labels"][1]]
    b0, b1 = recs[spec["b_labels"][0]], recs[spec["b_labels"][1]]
    d_a_within = diffs(a0, a1)
    d_b_within = diffs(b0, b1)
    d_cross = diffs(a0, b0)
    res.update(within_arm_A_match=not d_a_within,
               within_arm_B_match=not d_b_within,
               cross_arm_match=not d_cross,
               diffs_within_A=d_a_within, diffs_within_B=d_b_within,
               diffs_cross_arm=d_cross)
    if d_a_within or d_b_within:
        res["decision"] = "GATE_UNSTABLE"
    elif d_cross:
        res["decision"] = "GATE_FAIL"
    else:
        res["decision"] = "GATE_PASS"
    return res


def main():
    if len(sys.argv) != 2:
        print("usage: compare_gates.py <W>", file=sys.stderr)
        return 2
    w = sys.argv[1]
    out = {"groups": {}}
    try:
        for name, spec in GROUPS.items():
            out["groups"][name] = evaluate_group(w, spec)
    except Exception as e:
        out["decision"] = "GATE_ERROR"
        out["detail"] = "missing/unreadable record: %s: %s" % (type(e).__name__, e)
        json.dump(out, open(os.path.join(w, "equivalence_gate.json"), "w"), indent=1)
        print("[gates] GATE_ERROR: %s" % out["detail"])
        return 0
    decisions = {name: out["groups"][name]["decision"] for name in GROUPS}
    if any(d != "GATE_PASS" for d in decisions.values()):
        out["decision"] = ("GATE_UNSTABLE"
                           if any(d == "GATE_UNSTABLE" for d in decisions.values())
                           else "GATE_FAIL")
    else:
        out["decision"] = "GATE_PASS"
    json.dump(out, open(os.path.join(w, "equivalence_gate.json"), "w"), indent=1)
    print("[gates] decision=%s  per-group=%s" % (out["decision"], decisions))
    for name in GROUPS:
        g = out["groups"][name]
        print("[gates] %s (%s): %s  A_within=%s B_within=%s cross=%s cached_ok=%s"
              % (name, g["regime"], g["decision"], g["within_arm_A_match"],
                 g["within_arm_B_match"], g["cross_arm_match"], g["cached_all_zero"]))
        for key in ("diffs_within_A", "diffs_within_B", "diffs_cross_arm"):
            if g[key]:
                print("[gates]   %s: %r" % (key, g[key][:4]))
    return 0


if __name__ == "__main__":
    sys.exit(main())