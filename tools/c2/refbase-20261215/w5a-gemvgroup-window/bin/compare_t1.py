#!/usr/bin/env python3
"""compare_t1.py — W5-A t=1 probe text comparator (PLAN.md §2).

The t=1 path must be wrapper-transparent: the fused kernel does not run there
(fused launch sits in the else of scf.if %single) and the sink/conv wrappers
run the original launches under w4sep = ¬(2≤t≤4). Therefore the single-session
response text must be byte-identical across arms.

Reads the six probe summaries (t1_a1, t1_b1, t1_a2, t1_b2, t1_a3, t1_b3),
compares session-0 text_sha256 and tokens across all six, and writes
<W>/t1_probe.json:
  T1_TEXT_PASS   all six identical (medians -> analyzer for the 0.5% block)
  EQUIV_BREACH   any difference (window void — fail closed)
  T1_ERROR       a record missing/unreadable (fail closed)

Always exits 0; the driver branches on the written decision.

Usage: compare_t1.py <W>
"""
import json
import os
import sys

LABELS = ["t1_a1", "t1_b1", "t1_a2", "t1_b2", "t1_a3", "t1_b3"]


def main():
    if len(sys.argv) != 2:
        print("usage: compare_t1.py <W>", file=sys.stderr)
        return 2
    w = sys.argv[1]
    out = {"labels": LABELS}
    try:
        recs = {}
        for lab in LABELS:
            s = json.load(open(os.path.join(w, "runs", "%s.summary.json" % lab)))
            assert len(s["rows"]) == 1, "%s: expected 1 session" % lab
            r = s["rows"][0]
            recs[lab] = {"text_sha256": r["text_sha256"], "tokens": r["tokens"],
                         "prompt_tokens": r["prompt_tokens"],
                         "cached_tokens": r["cached_tokens"],
                         "decode_s": r["decode_s"]}
    except Exception as e:
        out.update(decision="T1_ERROR", detail=str(e))
        json.dump(out, open(os.path.join(w, "t1_probe.json"), "w"), indent=1)
        print("[t1] T1_ERROR: %s" % e)
        return 0
    shas = {lab: recs["text_sha256"] for lab, recs_ in ((l, recs[l]) for l in LABELS)}
    uniq_sha = set(shas.values())
    uniq_tok = {recs[l]["tokens"] for l in LABELS}
    cached_bad = {l: recs[l]["cached_tokens"] for l in LABELS if recs[l]["cached_tokens"] != 0}
    if len(uniq_sha) == 1 and len(uniq_tok) == 1 and not cached_bad:
        decision = "T1_TEXT_PASS"
    else:
        decision = "EQUIV_BREACH"
    out.update(decision=decision, records=recs,
               unique_text_sha256=sorted(uniq_sha), unique_tokens=sorted(uniq_tok),
               cached_violations=cached_bad)
    json.dump(out, open(os.path.join(w, "t1_probe.json"), "w"), indent=1)
    print("[t1] decision=%s  unique_text_sha256=%d unique_tokens=%s cached_violations=%s"
          % (decision, len(uniq_sha), sorted(uniq_tok), cached_bad or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())