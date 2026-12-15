#!/usr/bin/env python3
"""compare_gates_d0.py — FB-2 fallback comparator (W9-A PLAN §4, frozen fork).

Byte-logic fork of compare_gates.py (sha 13a98dbb9d9d4a2675f0718cf2c052ad7503ad3663e52bff99143f9c60486ff2)
with exactly two changes, both frozen by W9-A PLAN §4 before any data:
  1. every gate label carries the `_d0` suffix (the FB-2 suite runs under the
     draft0 deck — the W5-A/W6-A deterministic regime);
  2. the decision is written to `equivalence_gate_draft0.json` instead of
     `equivalence_gate.json`.

The group definitions, FIELDS, the within-arm-before-cross-arm rule and every
decision string are UNCHANGED. Fail closed exactly as the ancestor: a missing
or unreadable record is GATE_ERROR, never a pass.

Usage: compare_gates_d0.py <W>
"""
import json
import os
import sys

GROUPS = {
    "G1a": {"labels": ["g1a_d0_a1", "g1a_d0_a2", "g1a_d0_b1", "g1a_d0_b2"],
            "a_labels": ["g1a_d0_a1", "g1a_d0_a2"], "b_labels": ["g1a_d0_b1", "g1a_d0_b2"],
            "nsess": 4,
            "regime": "FB-2: t=4, 4 sessions, ~102-token prompts, 256 tok, T=0 seed 7, draft0 deck"},
    "G1b": {"labels": ["g1b_d0_a1", "g1b_d0_a2", "g1b_d0_b1", "g1b_d0_b2"],
            "a_labels": ["g1b_d0_a1", "g1b_d0_a2"], "b_labels": ["g1b_d0_b1", "g1b_d0_b2"],
            "nsess": 1,
            "regime": "FB-2: t=1, 1 session, ~102-token prompt, 256 tok, T=0 seed 7, draft0 deck"},
    "G2a": {"labels": ["g2a_d0_a1", "g2a_d0_a2", "g2a_d0_b1", "g2a_d0_b2"],
            "a_labels": ["g2a_d0_a1", "g2a_d0_a2"], "b_labels": ["g2a_d0_b1", "g2a_d0_b2"],
            "nsess": 2,
            "regime": "FB-2: t=2, 2 sessions, ~102-token prompts, 256 tok, T=0 seed 7, draft0 deck"},
    "G2b": {"labels": ["g2b_d0_a_r1", "g2b_d0_a_r2", "g2b_d0_b_r1", "g2b_d0_b_r2"],
            "a_labels": ["g2b_d0_a_r1", "g2b_d0_a_r2"], "b_labels": ["g2b_d0_b_r1", "g2b_d0_b_r2"],
            "nsess": 4,
            "regime": "FB-2: same-restart repeats of the G1a workload; r2 has NO restart; draft0 deck"},
}
FIELDS = ("text_sha256", "tokens", "prompt_tokens")
OUT_NAME = "equivalence_gate_draft0.json"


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
        print("usage: compare_gates_d0.py <W>", file=sys.stderr)
        return 2
    w = sys.argv[1]
    out = {"groups": {}}
    try:
        for name, spec in GROUPS.items():
            out["groups"][name] = evaluate_group(w, spec)
    except Exception as e:
        out["decision"] = "GATE_ERROR"
        out["detail"] = "missing/unreadable record: %s: %s" % (type(e).__name__, e)
        json.dump(out, open(os.path.join(w, OUT_NAME), "w"), indent=1)
        print("[gates-d0] GATE_ERROR: %s" % out["detail"])
        return 0
    decisions = {name: out["groups"][name]["decision"] for name in GROUPS}
    if any(d != "GATE_PASS" for d in decisions.values()):
        out["decision"] = ("GATE_UNSTABLE"
                           if any(d == "GATE_UNSTABLE" for d in decisions.values())
                           else "GATE_FAIL")
    else:
        out["decision"] = "GATE_PASS"
    json.dump(out, open(os.path.join(w, OUT_NAME), "w"), indent=1)
    print("[gates-d0] decision=%s  per-group=%s" % (out["decision"], decisions))
    for name in GROUPS:
        g = out["groups"][name]
        print("[gates-d0] %s (%s): %s  A_within=%s B_within=%s cross=%s cached_ok=%s"
              % (name, g["regime"], g["decision"], g["within_arm_A_match"],
                 g["within_arm_B_match"], g["cross_arm_match"], g["cached_all_zero"]))
        for key in ("diffs_within_A", "diffs_within_B", "diffs_cross_arm"):
            if g[key]:
                print("[gates-d0]   %s: %r" % (key, g[key][:4]))
    return 0


if __name__ == "__main__":
    sys.exit(main())