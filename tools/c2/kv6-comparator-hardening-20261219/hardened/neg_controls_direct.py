#!/usr/bin/env python3
"""HARDENED negative-control driver for the kv6 g_ink_attn_direct L1 (audit F3).

Hardened replacement of kv6-reader-direct-20261219/neg_controls.py
(sha256 2cc1242aa6b51e06d9a919c76a33fb053b11fdc45605ac4271f88166e3333312).

F3: the original counted ANY rc != 0 as "failed as designed". This driver
requires rc == 1 AND compare.json exists AND n_over_total > 0 per control;
anything else is BROKEN. A deliberate crash case (staged expected-dir WITHOUT
expected.npz) must classify BROKEN.

Control families unchanged from the original driver (oracle-side corruption
vplane/group0/scb/sink/layer0 + arena nibbleswap), compared against the CLEAN
kernel outputs of the original campaign's runs/r1 and runs/r2_layer1 -- read
here READ-ONLY; every write goes to
kv6-comparator-hardening-20261219/staged/. compare_direct.py is NOT audit-
affected (its non-finite guard is the reference pattern) so the pinned
original copy under orig/ is used, sha recorded.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys

import numpy as np

CAMP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIG = os.path.join(CAMP, "orig")
RUNS = os.path.join(CAMP, "staged", "neg-direct")
DIRECT_CAMP = ("/home/user/projects/loom-optimized/tools/c2/"
               "kv6-reader-direct-20261219")
BASE = os.path.join(DIRECT_CAMP, "runs", "r1")            # read-only
BASE_L1 = os.path.join(DIRECT_CAMP, "runs", "r2_layer1")  # read-only
COMPARE = os.path.join(ORIG, "compare_direct.py")         # audit-unaffected
ORACLE = os.path.join(ORIG, "oracle_direct.py")
INPUTS = ("info.raw", "origins.raw", "q_in.raw", "r_in.raw", "rel_bias.raw",
          "sinks.raw", "gate.raw")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    return p.returncode, (p.stdout + p.stderr)


def stage(name, base):
    d = os.path.join(RUNS, name)
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(d)
    for f in INPUTS + ("manifest.json", "spec.json"):
        shutil.copy2(os.path.join(base, f), os.path.join(d, f))
    shutil.copy2(os.path.join(base, "arena.raw"), os.path.join(d, "arena.raw"))
    return d


def oracle_corrupt(mode, base):
    def prep():
        d = stage("neg_oracle_" + mode, base)
        rc, out = run(["python3", ORACLE, d, "--corrupt", mode])
        assert rc == 0, f"oracle corrupt {mode} failed:\n{out}"
        return d, base
    return prep


def arena_nibbleswap():
    d = stage("neg_arena_nibbleswap", BASE)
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
    rc, out = run(["python3", ORACLE, d])
    assert rc == 0, f"oracle on corrupted arena failed:\n{out}"
    return d, BASE


CONTROLS = {
    "neg_oracle_vplane": oracle_corrupt("vplane", BASE),
    "neg_oracle_group0": oracle_corrupt("group0", BASE),
    "neg_oracle_scb": oracle_corrupt("scb", BASE),
    "neg_oracle_sink": oracle_corrupt("sink", BASE),
    "neg_arena_nibbleswap": arena_nibbleswap,
    "neg_layer_ignored_r2": oracle_corrupt("layer0", BASE_L1),
}


def classify(rc, json_path):
    """F3: AS_DESIGNED only on rc==1 + JSON + n_over>0; anything else BROKEN."""
    if rc != 1 or not os.path.exists(json_path):
        return "BROKEN", None
    try:
        n_over = json.load(open(json_path))["n_over_total"]
    except Exception:
        return "BROKEN", None
    if isinstance(n_over, int) and n_over > 0:
        return "AS_DESIGNED", n_over
    return "BROKEN", n_over


def main():
    os.makedirs(RUNS, exist_ok=True)
    results, all_ok = {}, True
    for name, prep in CONTROLS.items():
        d, base = prep()
        cj = os.path.join(d, "compare.json")
        rc, out = run(["python3", COMPARE, base, "--expected-dir", d, "--json", cj])
        verdict, n_over = classify(rc, cj)
        results[name] = {"compare_rc": rc, "n_over": n_over,
                         "classification": verdict}
        all_ok &= (verdict == "AS_DESIGNED")
        print(f"{name}: rc={rc} n_over={n_over} -> {verdict}")

    # F3 crash probe: expected-dir without expected.npz -> a crash that must
    # NOT count as a discriminating control.
    d = stage("neg_crash_missing_expected", BASE)
    cj = os.path.join(d, "compare.json")
    rc, out = run(["python3", COMPARE, BASE, "--expected-dir", d, "--json", cj])
    verdict, n_over = classify(rc, cj)
    crash_ok = (verdict == "BROKEN")
    results["neg_crash_missing_expected"] = {
        "compare_rc": rc, "n_over": n_over, "classification": verdict,
        "expected_classification": "BROKEN", "crash_probe_ok": crash_ok}
    all_ok &= crash_ok
    print(f"neg_crash_missing_expected: rc={rc} -> {verdict} "
          f"(must be BROKEN: {'ok' if crash_ok else 'PROBE FAILED'})")

    rec = {"campaign": "kv6-comparator-hardening-20261219",
           "driver": os.path.abspath(__file__),
           "comparator": COMPARE, "comparator_sha256": sha256(COMPARE),
           "oracle": ORACLE, "oracle_sha256": sha256(ORACLE),
           "base_readonly": [BASE, BASE_L1],
           "controls": results,
           "all_as_designed": all_ok}
    out_path = os.path.join(CAMP, "records", "neg-controls-direct.json")
    with open(out_path, "w") as f:
        json.dump(rec, f, indent=1)
    print("NEG-CONTROLS direct:", "ALL AS DESIGNED + CRASH PROBE BROKEN" if all_ok else "BROKEN")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())