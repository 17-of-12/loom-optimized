#!/usr/bin/env python3
"""Negative controls for the ts2 6-bit reader L1 (each MUST FAIL).

Same control set as kv6-reader-q1-20261219 (oracle-side addressing/scale
corruptions + nibble-swap arena), adapted: there is no scale-region-vs-code
cross-plane control because ts2 has no cross-plane scale read (scale base is
a single pool*12288 region shared by both planes, as derived from the body).

Run against runs/base (the clean kernel output):
  1. neg_oracle_scb     : oracle reads scale tiles from base pool*12288+2
                          (2-byte misaligned) instead of pool*12288 -- wrong
                          scale_base. (Base 0 would read f16 from raw code
                          bytes and is degenerate NaN; the comparator also
                          fails on non-finite values.)
  2. neg_oracle_vplane  : oracle decodes V from plane 0 (K) -- wrong V plane.
  3. neg_oracle_group0  : oracle decodes every (pos,kh) group from group 0 --
                          wrong g offset.
  4. neg_oracle_page0   : oracle decodes every position from page 0 -- wrong
                          page/slot offset.
  5. neg_oracle_head    : oracle decodes every kv head from head 0 -- wrong
                          kh offset.
  6. neg_nibbleswap     : oracle decodes a nibble-swapped copy of the arena --
                          corrupted code data.

Any of them PASSING would mean the oracle cannot detect that corruption class
and the L1 comparison would be unsound.
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(HERE, "runs")

CONTROLS = [
    ("neg_oracle_scb", ["--corrupt", "scb"]),
    ("neg_oracle_vplane", ["--corrupt", "vplane"]),
    ("neg_oracle_group0", ["--corrupt", "group0"]),
    ("neg_oracle_page0", ["--corrupt", "page0"]),
    ("neg_oracle_head", ["--corrupt", "head"]),
    ("neg_nibbleswap", ["--arena-corrupt", "nibbleswap"]),
]

INPUTS = ["spec.json", "arena.raw", "q.raw", "r.raw", "rb.raw", "sinks.raw",
          "gate.raw", "info.raw", "tiles.raw", "origins.raw", "far_m.raw",
          "far_l.raw", "far_end.raw", "att.raw"]


def main():
    src = os.path.join(RUNS, "base")
    ok = True
    results = {}
    for name, flags in CONTROLS:
        d = os.path.join(RUNS, name)
        os.makedirs(d, exist_ok=True)
        for f in INPUTS:                      # full input set + clean kernel output
            shutil.copy(os.path.join(src, f), os.path.join(d, f))
        r1 = subprocess.run([sys.executable, os.path.join(HERE, "oracle_ts2.py"),
                             d] + flags)
        if r1.returncode != 0:
            print(f"{name}: ORACLE ERROR rc={r1.returncode} (BAD)")
            ok = False
            results[name] = {"as_designed": False, "reason": "oracle error"}
            continue
        r = subprocess.run([sys.executable, os.path.join(HERE, "compare_ts2.py"), d])
        verdict = "FAIL" if r.returncode != 0 else "PASS"
        good = r.returncode != 0
        ok = ok and good
        results[name] = {"verdict": verdict, "as_designed": good,
                         "rc": r.returncode}
        print(f"{name}: compare rc={r.returncode} -> "
              f"{'FAIL as designed (good)' if good else 'PASS (BAD: control ineffective)'}")
    import json
    with open(os.path.join(HERE, "logs", "neg_controls.json"), "w") as f:
        json.dump(results, f, indent=1)
    print("NEG-CONTROLS:", "ALL AS DESIGNED" if ok else "BROKEN")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
