#!/usr/bin/env python3
"""W17-B gap census over the profiled dispatch capture.

Input: tools/c2/casper-profwin-20261214/tmp/profwin-20261214/dispatches.json
       (86,837 dispatch-event records, program 113c95b7 = the W8-A pristine
        monolith that casper ran before the W10-A deploy, workload
        `c4_steady` then `4x33K --max-new 16`, see
        tools/c2/casper-profwin-20261214/evidence/summary.json)

What it answers for W17-B section 3 (the reported 45-67 ms host gap):
  1. a census of every inter-dispatch gap (how many are big, where they are);
  2. the command structure of the decode phase (which command each record
     belongs to, via the per-command `g_token_info` prologue and the
     `g_head_select` / `g_spec_accept` epilogues);
  3. busy vs. span accounting for the decode phase, compared with the
     application-side timing of the very same run (summary.json decode_s).
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = "/home/user/projects/loom-optimized"
# tools/c2/casper-profwin-20261214/... is published as tmp/profwin-20261214/ in the repo root.
DEFAULT = os.path.join(REPO, "tmp", "profwin-20261214", "dispatches.json")
if not os.path.exists(DEFAULT):
    DEFAULT = os.path.join(REPO, "tools", "c2", "casper-profwin-20261214",
                           "tmp", "profwin-20261214", "dispatches.json")
path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT

records = json.load(open(path))
n = len(records)
print("capture            : %s" % os.path.relpath(path, REPO))
print("records            : %d  (ids %s..%s, ids strictly increasing: %s)" % (
    n, records[0]["id"], records[-1]["id"],
    all(int(records[i]["id"].split(":")[1]) > int(records[i - 1]["id"].split(":")[1])
        for i in range(1, n))))
print("timestamp span     : %.3f ms" % (
    (max(r["end"] for r in records) - min(r["start"] for r in records)) / 1e6))
print("queues / agents    : %s / %s" % (
    sorted({r["queue"] for r in records}), sorted({r["agent"] for r in records})))

# ---- 1. gap census ---------------------------------------------------------
gaps = [(records[i]["start"] - records[i - 1]["end"], i)
        for i in range(1, n) if records[i]["start"] > records[i - 1]["end"]]
gaps.sort(reverse=True)
durs = sorted(r["end"] - r["start"] for r in records)
import statistics
print("\n== gap census (all %d queues, every record pair) ==" % len(gaps))
print("positive gaps      : %d, median %.2f us, total %.3f ms" % (
    len(gaps), statistics.median(g[0] for g in gaps) / 1e3,
    sum(g for g, _ in gaps) / 1e6))
print("gaps >= 10 ms      : %d" % len([1 for g, _ in gaps if g >= 10**7]))
print("gaps >= 1 ms       : %d" % len([1 for g, _ in gaps if g >= 10**6]))
for g, i in gaps[:6]:
    print("  %9.3f ms  idx=%7d  prev=%-30s cur=%s"
          % (g / 1e6, i, records[i - 1]["kernel"][:30], records[i]["kernel"][:30]))
print("kernel durations   : median %.2f us, mean %.2f us"
      % (durs[len(durs) // 2] / 1e3, sum(durs) / n / 1e3))

# ---- 2. decode-phase structure --------------------------------------------
first_decode = min(i for i, r in enumerate(records)
                   if r["kernel"] == "g_token_info" and r["grid"] == "4 \u00d7 1 \u00d7 1")
seg = records[first_decode:]
span = seg[-1]["end"] - seg[0]["start"]
busy = sum(r["end"] - r["start"] for r in seg)
seg_gaps = [max(0, seg[i]["start"] - seg[i - 1]["end"]) for i in range(1, len(seg))]
big = sum(g for g in seg_gaps if g >= 10**7)
print("\n== decode phase (rows=4): records %d..%d, %d records ==" % (
    first_decode, n - 1, len(seg)))
print("span               : %.3f ms" % (span / 1e6))
print("recorded busy      : %.3f ms (%.1f%% of span)" % (busy / 1e6, 100.0 * busy / span))
print("recorded gaps      : %.3f ms, of which %.3f ms in the %d gaps >= 10 ms" % (
    sum(seg_gaps) / 1e6, big / 1e6, len([g for g in seg_gaps if g >= 10**7])))
print("app-side decode_s  : 301.0 ms for 16 tokens (49.76 tok/s/session) "
      "=> 18.81 ms per 4-row epoch")

# command boundaries: every command starts with g_token_info; the target
# (verify) commands end with g_head_select + g_spec_accept, the drafter warm
# command is the 17-record g_dsp_* block.
ti = [(i, r["grid"]) for i, r in enumerate(records) if r["kernel"] == "g_token_info"]
runs = []
for i, g in ti:
    if runs and runs[-1][0] == g:
        runs[-1][1].append(i)
    else:
        runs.append((g, [i]))
print("\ng_token_info occurrences: %d (%d distinct consecutive grid runs)"
      % (len(ti), len(runs)))
for g, idxs in runs:
    print("  grid %-14s n=%3d first_idx=%7d" % (g, len(idxs), idxs[0]))

sa = [i for i, r in enumerate(records) if r["kernel"] == "g_spec_accept"]
print("\ng_spec_accept indices and their start-to-start deltas (one per "
      "executed target/verify command):")
prev = None
for i in sa:
    d = "" if prev is None else "  delta=%9.3f ms" % ((records[i]["start"] - prev) / 1e6)
    print("  idx=%7d start=%.0f%s" % (i, records[i]["start"], d))
    prev = records[i]["start"]

# the duplicated 132-record block
from collections import Counter
a = Counter(r["kernel"] for r in records[74783:74915])
b = Counter(r["kernel"] for r in records[74915:75047])
same_dur = sum(1 for x, y in zip(records[74783:74915], records[74915:75047])
               if x["end"] - x["start"] == y["end"] - y["start"])
print("\nblock 74783..74914 (132 rec, ends g_ink_mix2) vs 74915..75046:")
print("  identical kernel multiset: %s ; identical durations in %d/132 pairs"
      % (a == b, same_dur))
print("  -> a partially written record batch for a command whose remaining")
print("     1,833 dispatches were never emitted (profwin reports 13,478 "
      "dropped records ~= 7 whole 1,965-record commands).")
