#!/usr/bin/env python3
"""HARDENED negative-control driver for the kv6 q1 L1 differential (audit F3).

Hardened replacement of kv6-reader-q1-20261219/neg_controls.py
(sha256 b5ecfd77d7834a24db0db4108668a06ad8a096a63413b5e24f4f0e832d7e39d1).

F3: the original counted ANY rc != 0 as "failed as designed" -- a crash, an
argparse error or a missing file would have counted as a discriminating
control. This driver requires, per control:
    rc == 1  AND  compare.json exists  AND  sum(oracle_cmp.*.n_over) > 0
(pattern: kv6-reader-listed-20261219/neg_controls.sh:59-64). Anything else is
BROKEN. In addition a deliberate crash case (staged dir WITHOUT expected.npz)
must be classified BROKEN, proving the classifier can tell a crash from a
genuine tolerance failure.

Control families are unchanged from the original driver (oracle-side
addressing corruption scb/vplane/group0/page0/head + arena nibbleswap), all
compared against the CLEAN kernel outputs of the original campaign's
runs/base -- which is read here READ-ONLY; every write goes to
kv6-comparator-hardening-20261219/staged/. The oracle and the comparator are
the pinned copies under orig/ and hardened/ of this campaign.
"""
import json
import os
import shutil
import subprocess
import sys

import numpy as np

CAMP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARD = os.path.join(CAMP, "hardened")
ORIG = os.path.join(CAMP, "orig")
RUNS = os.path.join(CAMP, "staged", "neg-q1")
BASE = ("/home/user/projects/loom-optimized/tools/c2/"
        "kv6-reader-q1-20261219/runs/base")          # read-only
COMPARE = os.path.join(HARD, "compare_q1.py")        # hardened comparator
ORACLE = os.path.join(ORIG, "oracle_q1.py")


def sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    return p.returncode, (p.stdout + p.stderr)


def stage_neg(name):
    d = os.path.join(RUNS, name)
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(d)
    for f in ("spec.json", "q_in.raw", "r_in.raw", "rel_bias.raw"):
        shutil.copy2(os.path.join(BASE, f), os.path.join(d, f))
    for f in ("pm.raw", "pl.raw", "po.raw"):
        shutil.copy2(os.path.join(BASE, f), os.path.join(d, f))
    return d


def oracle_corrupt(mode):
    def prep(d):
        rc, out = run(["python3", ORACLE, BASE, "--corrupt", mode, "--out", d])
        assert rc == 0, f"oracle corrupt {mode} failed:\n{out}"
    return prep


def arena_nibbleswap(d):
    ar = np.fromfile(os.path.join(BASE, "arena.raw"), dtype=np.uint8).copy()
    spec = json.load(open(os.path.join(BASE, "spec.json")))
    pool, nblk = spec["_meta"]["pool"], spec["_meta"]["blocks"]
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
    rc, out = run(["python3", ORACLE, d])
    assert rc == 0, f"oracle on corrupted arena failed:\n{out}"


CONTROLS = {
    "neg_oracle_scb": oracle_corrupt("scb"),
    "neg_oracle_vplane": oracle_corrupt("vplane"),
    "neg_oracle_group0": oracle_corrupt("group0"),
    "neg_oracle_page0": oracle_corrupt("page0"),
    "neg_oracle_head": oracle_corrupt("head"),
    "neg_arena_nibbleswap": arena_nibbleswap,
}


def classify(rc, json_path):
    """F3: AS_DESIGNED only on rc==1 + JSON + n_over>0; anything else BROKEN."""
    if rc != 1 or not os.path.exists(json_path):
        return "BROKEN", None
    try:
        rep = json.load(open(json_path))
        n_over = sum(rep["oracle_cmp"][k]["n_over"] for k in ("pm", "pl", "po"))
    except Exception:
        return "BROKEN", None
    if n_over > 0:
        return "AS_DESIGNED", n_over
    return "BROKEN", n_over


def main():
    os.makedirs(RUNS, exist_ok=True)
    start = json.load(open(os.path.join(BASE, "spec.json")))["_meta"]["start"]
    results, all_ok = {}, True
    for name, prep in CONTROLS.items():
        d = stage_neg(name)
        prep(d)
        cj = os.path.join(d, "compare.json")
        rc, out = run(["python3", COMPARE, d, "--start", str(start), "--json", cj])
        verdict, n_over = classify(rc, cj)
        results[name] = {"compare_rc": rc, "n_over": n_over, "classification": verdict}
        all_ok &= (verdict == "AS_DESIGNED")
        print(f"{name}: rc={rc} n_over={n_over} -> {verdict}")

    # F3 crash probe: no expected.npz -> a crash, which must NOT count as a
    # discriminating control.
    d = stage_neg("neg_crash_missing_expected")
    cj = os.path.join(d, "compare.json")
    rc, out = run(["python3", COMPARE, d, "--start", str(start), "--json", cj])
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
           "base_readonly": BASE,
           "start": start,
           "controls": results,
           "all_as_designed": all_ok}
    out_path = os.path.join(CAMP, "records", "neg-controls-q1.json")
    with open(out_path, "w") as f:
        json.dump(rec, f, indent=1)
    print("NEG-CONTROLS q1:", "ALL AS DESIGNED + CRASH PROBE BROKEN" if all_ok else "BROKEN")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())