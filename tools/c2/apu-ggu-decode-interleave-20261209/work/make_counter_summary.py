#!/usr/bin/env python3
"""Summarise the emulator counter comparison (base vs variant, identical inputs).

The plugin logs are large and stay out of git; this table is the committed summary.
Regenerate with: python3 make_counter_summary.py > counter-comparison.txt
Source: counter/{base,var}-{S2,S3}.counters.json (extract_counters.py output, one
dispatch record each — the gu kernel dispatch under test).
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
COUNTER = os.path.normpath(os.path.join(HERE, "..", "counter"))
FAMILIES = ["scalar", "vector", "matrix", "lds", "global", "control", "other"]


def load(arm, stage):
    p = os.path.join(COUNTER, "%s-%s.counters.json" % (arm, stage))
    with open(p) as fh:
        return json.load(fh)


def main():
    for stage in ("S2", "S3"):
        b, v = load("base", stage), load("var", stage)
        print("===== %s  kernel=%s dispatch base=%s var=%s" %
              (stage, b["kernel"], b["dispatch_id"], v["dispatch_id"]))
        print("  grid base=%s var=%s  workgroups=%s/%s  waves/wg=%s/%s" %
              (b["grid"], v["grid"], b["workgroups"], v["workgroups"],
               b["waves_per_workgroup"], v["waves_per_workgroup"]))
        print("  %-14s %14s %14s %14s" % ("family", "base", "var", "delta"))
        for f in FAMILIES:
            bv, vv = b["families"][f], v["families"][f]
            print("  %-14s %14d %14d %+14d" % (f, bv, vv, vv - bv))
        wi_b, wi_v = b["wave_instructions"], v["wave_instructions"]
        print("  %-14s %14d %14d %+14d (%+.1f%%)" %
              ("wave_instr", wi_b, wi_v, wi_v - wi_b, 100.0 * (wi_v - wi_b) / wi_b))
        print("  sgprs %s/%s  vgprs %s/%s  unique_mnemonics %s/%s" %
              (b["sgprs"], v["sgprs"], b["vgprs"], v["vgprs"],
               b["unique_mnemonics"], v["unique_mnemonics"]))


if __name__ == "__main__":
    main()
