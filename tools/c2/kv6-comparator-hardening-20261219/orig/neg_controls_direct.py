#!/usr/bin/env python3
"""Negative controls for the kv6 g_ink_attn_direct L1 differential — each must FAIL.

Two families, all compared against the CLEAN kernel output of the arm they
belong to (runs/r1 layer 0 unless stated):

1. oracle-side corruption (oracle_direct.py --corrupt MODE): vplane (V read
   from the K plane), group0 (scale of group g+1), scb (scale base 0), sink
   (sinks read from hd+1). The expected values change; the comparison must FAIL.
2. arena-side bit-layout corruption (nibbleswap): every low4 byte (bytes 0..7 of
   every 12-byte group) gets its two nibbles swapped - the same corruption
   kv6-unpack-proto-20261218 used as neg_nibbleswap. The oracle decodes the
   corrupted arena per the documented layout; the comparison must FAIL.

Plus neg_layer_ignored_r2: the layer-1 arm's arena decoded as planes 0/1 (empty
-> all-zero KV, i.e. a reader that ignores the %layer argument) against the
layer-1 kernel output. It must FAIL, which is what makes the layer-1 arm mean
something.

Each control stages runs/neg_<name>/ (corrupted expected.npz) and runs
compare_direct.py against that arm's clean output with --expected-dir, which
must exit non-zero.
"""
import json
import os
import shutil
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(ROOT, "runs")
BASE = os.path.join(RUNS, "r1")
INPUTS = ("info.raw", "origins.raw", "q_in.raw", "r_in.raw", "rel_bias.raw",
          "sinks.raw", "gate.raw")
BASE = os.environ.get("NEG_BASE", os.path.join(RUNS, "r1"))   # controls run against the layer-0 arm


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    return p.returncode, (p.stdout + p.stderr)


def stage(name, arena=None, base=None):
    base = base or BASE
    d = os.path.join(RUNS, name)
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(d)
    for f in INPUTS + ("manifest.json", "spec.json"):
        shutil.copy2(os.path.join(base, f), os.path.join(d, f))
    shutil.copy2(os.path.join(base, "arena.raw"), os.path.join(d, "arena.raw"))
    if arena is not None:                      # replace with the corrupted arena
        np.asarray(arena, dtype=np.uint8).tofile(os.path.join(d, "arena.raw"))
    return d


def oracle_corrupt(mode, base=None):
    def prep():
        d = stage("neg_oracle_" + mode, base=base)
        rc, out = run(["python3", os.path.join(ROOT, "oracle_direct.py"), d, "--corrupt", mode])
        assert rc == 0, f"oracle corrupt {mode} failed:\n{out}"
        return d, (base or BASE)
    return prep


def arena_nibbleswap():
    d = stage("neg_arena_nibbleswap")
    ar = np.fromfile(os.path.join(d, "arena.raw"), dtype=np.uint8).copy()
    spec = json.load(open(os.path.join(BASE, "spec.json")))
    meta = spec["_meta"]
    pool, nblk = meta["pool"], meta["blocks"]
    base_plane = meta["base_plane"]
    offs = []
    for p in range(2):
        plane = base_plane + p
        for page in range(nblk):               # identity map: slot = page*16 + within
            cb = (plane * pool + page * 16) * 768
            o = (np.arange(16)[:, None, None, None] * 768      # position in page
                 + np.arange(8)[None, :, None, None] * 96      # kv head
                 + np.arange(8)[None, None, :, None] * 12      # group
                 + np.arange(8)[None, None, None, :])          # low4 bytes 0..7
            offs.append(cb + o.reshape(-1))
    idx = np.concatenate(offs).ravel()
    b = ar[idx].astype(np.uint16)
    ar[idx] = (((b >> 4) & 0xF) | ((b & 0xF) << 4)).astype(np.uint8)
    np.asarray(ar, dtype=np.uint8).tofile(os.path.join(d, "arena.raw"))
    rc, out = run(["python3", os.path.join(ROOT, "oracle_direct.py"), d])
    assert rc == 0, f"oracle on corrupted arena failed:\n{out}"
    return d, BASE


CONTROLS = {
    "neg_oracle_vplane": oracle_corrupt("vplane"),
    "neg_oracle_group0": oracle_corrupt("group0"),
    "neg_oracle_scb": oracle_corrupt("scb"),
    "neg_oracle_sink": oracle_corrupt("sink"),
    "neg_arena_nibbleswap": arena_nibbleswap,
    # the layer-1 arm is only meaningful if the kernel must read planes 2/3:
    # decode r2_layer1's arena as planes 0/1 (empty -> all-zero KV) and compare
    # against the layer-1 kernel output. Must FAIL.
    "neg_layer_ignored_r2": oracle_corrupt("layer0", base=os.path.join(RUNS, "r2_layer1")),
}


def main():
    results, all_as_designed = {}, True
    for name, prep in CONTROLS.items():
        d, base = prep()
        rc, out = run(["python3", os.path.join(ROOT, "compare_direct.py"), base,
                       "--expected-dir", d, "--json", os.path.join(d, "compare.json")])
        failed = rc != 0
        n_over = None
        try:
            n_over = json.load(open(os.path.join(d, "compare.json")))["n_over_total"]
        except Exception:
            pass
        results[name] = {"compare_rc": rc, "n_over_total": n_over,
                         "failed_as_designed": failed}
        all_as_designed &= failed
        print(f"{name}: compare rc={rc} n_over={n_over} -> "
              f"{'FAIL as designed (good)' if failed else 'PASS (BAD: oracle blind?)'}")
    with open(os.path.join(RUNS, "neg_controls.json"), "w") as f:
        json.dump({"all_failed_as_designed": all_as_designed, "controls": results}, f, indent=1)
    print("NEG CONTROLS:", "ALL FAIL AS DESIGNED" if all_as_designed else "SOMETHING PASSED — INVESTIGATE")
    return 0 if all_as_designed else 1


if __name__ == "__main__":
    sys.exit(main())