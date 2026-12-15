#!/usr/bin/env python3
"""compare_equiv.py — W5-A equivalence-gate comparator (PLAN.md §1).

Compares the three equivalence-phase summaries (e0_a, e1_a, e2_b) per
session on: text_sha256 (sha256 of content + "\\x00" + reasoning_content),
completion tokens, prompt_tokens, and cached_tokens == 0.

Decisions (written to <W>/equivalence_gate.json; the driver reads them):
  EQUIV_PASS      E0 == E1 (within-arm determinism at 33k) AND E0 == E2 (B
                  content-identical to A). The only decision that lets the
                  window proceed to timing.
  EQUIV_UNSTABLE  E0 != E1 — service non-determinism at this context depth;
                  the gate is unenforceable; abort.
  EQUIV_FAIL      E0 == E1 but E0 != E2 — the fused build differs on a
                  deterministic run; wiring bug per EQUIV.md §4; abort.
  EQUIV_ERROR     a record is missing/unreadable; abort.

Always exits 0 (the driver branches on the written decision); a missing file
or unreadable summary yields EQUIV_ERROR, never a pass.

Usage: compare_equiv.py <W>
"""
import json
import os
import sys


def load_rows(w, label):
    fn = os.path.join(w, "runs", "%s.summary.json" % label)
    s = json.load(open(fn))
    return s["rows"]


def cmp_runs(a, b):
    diffs = []
    if len(a) != len(b):
        diffs.append({"kind": "nsess", "a": len(a), "b": len(b)})
        return diffs
    for x, y in zip(a, b):
        for field in ("text_sha256", "tokens", "prompt_tokens"):
            if x[field] != y[field]:
                diffs.append({"session": x["session"], "field": field,
                              "a": x[field], "b": y[field]})
        if x["cached_tokens"] != 0:
            diffs.append({"session": x["session"], "field": "cached_tokens",
                          "a": x["cached_tokens"], "b": None})
    return diffs


def main():
    if len(sys.argv) != 2:
        print("usage: compare_equiv.py <W>", file=sys.stderr)
        return 2
    w = sys.argv[1]
    out = {"labels": ["e0_a", "e1_a", "e2_b"]}
    try:
        r0 = load_rows(w, "e0_a")
        r1 = load_rows(w, "e1_a")
        r2 = load_rows(w, "e2_b")
    except Exception as e:
        out.update(decision="EQUIV_ERROR", detail="missing/unreadable record: %s" % e,
                   e0_vs_e1=None, e0_vs_e2=None)
        json.dump(out, open(os.path.join(w, "equivalence_gate.json"), "w"), indent=1)
        print("[equiv] EQUIV_ERROR: %s" % e)
        return 0
    d01 = cmp_runs(r0, r1)
    d02 = cmp_runs(r0, r2)
    if d01:
        decision = "EQUIV_UNSTABLE"
    elif d02:
        decision = "EQUIV_FAIL"
    else:
        decision = "EQUIV_PASS"
    out.update(decision=decision,
               e0_vs_e1={"match": not d01, "diffs": d01},
               e0_vs_e2={"match": not d02, "diffs": d02},
               text_sha256={lab: [r["text_sha256"] for r in rows]
                            for lab, rows in (("e0_a", r0), ("e1_a", r1), ("e2_b", r2))},
               tokens={lab: [r["tokens"] for r in rows]
                       for lab, rows in (("e0_a", r0), ("e1_a", r1), ("e2_b", r2))})
    json.dump(out, open(os.path.join(w, "equivalence_gate.json"), "w"), indent=1)
    print("[equiv] decision=%s  E0_vs_E1 diffs=%d  E0_vs_E2 diffs=%d"
          % (decision, len(d01), len(d02)))
    if d01:
        print("[equiv] E0 vs E1 (within-arm determinism) DIFFERS: %r" % (d01,))
    if d02:
        print("[equiv] E0 vs E2 (arm A vs arm B) DIFFERS: %r" % (d02,))
    return 0


if __name__ == "__main__":
    sys.exit(main())