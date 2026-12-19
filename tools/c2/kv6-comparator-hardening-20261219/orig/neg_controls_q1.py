#!/usr/bin/env python3
"""Negative controls for the kv6 q1 L1 differential — each must FAIL.

Two families, both compared against the CLEAN kernel outputs of runs/base:

1. oracle-side addressing corruption (oracle_q1.py --corrupt MODE): the oracle's
   own scale-base / plane / group / page / head indices are remapped; expected
   values change; the comparison against the clean kernel output must FAIL.
   Modes: scb, vplane, group0, page0, head.
2. arena-side bit-layout corruption (nibbleswap): every low4-plane byte (bytes
   0..7 of every 12-byte group) gets its two nibbles swapped — the exact
   corruption kv6-unpack-proto-20261218 used as neg_nibbleswap. The oracle
   decodes the corrupted arena per the documented layout; the comparison must
   FAIL (it proves the fixture/oracle pair discriminates a wrong bit layout).

Each control builds runs/neg_<name>/ = corrupted expected.npz + copies of the
clean pm/pl/po.raw, then runs compare_q1.py, which must exit non-zero.
"""
import json
import os
import shutil
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(ROOT, "runs")
BASE = os.path.join(RUNS, "base")


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return p.returncode, (p.stdout + p.stderr)


def stage_neg(name, prepare_expected):
    """prepare_expected( negdir ) builds the corrupted expected.npz in negdir."""
    d = os.path.join(RUNS, name)
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(d)
    # inputs the oracle reads (arena may be the corrupted copy)
    for f in ("spec.json", "q_in.raw", "r_in.raw", "rel_bias.raw"):
        shutil.copy2(os.path.join(BASE, f), os.path.join(d, f))
    prepare_expected(d)
    # clean kernel outputs + clean arena copy for the record
    for f in ("pm.raw", "pl.raw", "po.raw"):
        shutil.copy2(os.path.join(BASE, f), os.path.join(d, f))
    return d


def oracle_corrupt(mode):
    def prep(d):
        # oracle reads the run dir positionally; point it at base, write to negdir
        rc, out = run(["python3", os.path.join(ROOT, "oracle_q1.py"), BASE,
                       "--corrupt", mode, "--out", d])
        assert rc == 0, f"oracle corrupt {mode} failed:\n{out}"
    return prep


def arena_nibbleswap(d):
    ar = np.fromfile(os.path.join(BASE, "arena.raw"), dtype=np.uint8).copy()
    spec = json.load(open(os.path.join(BASE, "spec.json")))
    pool, nblk = spec["_meta"]["pool"], spec["_meta"]["blocks"]
    # every group's low4 bytes: offsets page_base + code_in_page(pos,kh,g) + 0..7
    lp = np.arange(16)
    si, hf = lp // 2, lp % 2
    offs = []
    for plane in range(2):
        for page in range(nblk):
            cb = plane * pool * 768 + page * 12288
            o = (si[:, None, None, None] * 1536 + hf[:, None, None, None] * 768
                 + np.arange(8)[None, :, None, None] * 96
                 + np.arange(8)[None, None, :, None] * 12)
            offs.append(cb + o.reshape(-1))
    idx = np.concatenate(offs).ravel()
    b = ar[idx].astype(np.uint16)
    ar[idx] = (((b >> 4) & 0xF) | ((b & 0xF) << 4)).astype(np.uint8)
    ar.tofile(os.path.join(d, "arena.raw"))
    rc, out = run(["python3", os.path.join(ROOT, "oracle_q1.py"), d])
    assert rc == 0, f"oracle on corrupted arena failed:\n{out}"


CONTROLS = {
    "neg_oracle_scb": oracle_corrupt("scb"),
    "neg_oracle_vplane": oracle_corrupt("vplane"),
    "neg_oracle_group0": oracle_corrupt("group0"),
    "neg_oracle_page0": oracle_corrupt("page0"),
    "neg_oracle_head": oracle_corrupt("head"),
    "neg_arena_nibbleswap": arena_nibbleswap,
}


def main():
    results = {}
    all_as_designed = True
    for name, prep in CONTROLS.items():
        d = stage_neg(name, prep)
        start = json.load(open(os.path.join(BASE, "spec.json")))["_meta"]["start"]
        rc, out = run(["python3", os.path.join(ROOT, "compare_q1.py"), d,
                       "--start", str(start), "--json", os.path.join(d, "compare.json")])
        failed = rc != 0
        results[name] = {"compare_rc": rc, "failed_as_designed": failed}
        all_as_designed &= failed
        print(f"{name}: compare rc={rc} -> {'FAIL as designed (good)' if failed else 'PASS (BAD: oracle blind?)'}")
    with open(os.path.join(RUNS, "neg_controls.json"), "w") as f:
        json.dump({"all_failed_as_designed": all_as_designed, "controls": results}, f, indent=1)
    print("NEG CONTROLS:", "ALL FAIL AS DESIGNED" if all_as_designed else "SOMETHING PASSED — INVESTIGATE")
    return 0 if all_as_designed else 1


if __name__ == "__main__":
    sys.exit(main())