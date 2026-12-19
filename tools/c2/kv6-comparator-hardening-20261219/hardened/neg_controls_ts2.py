#!/usr/bin/env python3
"""HARDENED negative-control driver for the ts2 6-bit reader L1 (audit F3).

Hardened replacement of kv6-reader-ts2-20261219/neg_controls.py
(sha256 096d98c0fadd496b648af4be6267484b69b877a292018e06e694fbd4fd01a7d5).

F3: the original counted ANY rc != 0 as "failed as designed" (and its docstring
line `verdict = "FAIL" if r.returncode != 0 else "PASS"` is the exact defect).
This driver requires rc == 1 AND compare.json exists AND n_over > 0 per
control; anything else is BROKEN. A deliberate crash case (staged dir WITHOUT
expected_att.npy) must classify BROKEN.

Control families unchanged from the original driver (oracle-side corruption
scb/vplane/group0/page0/head + arena nibbleswap), compared against the CLEAN
kernel outputs of the original campaign's runs/base -- read here READ-ONLY;
every write goes to kv6-comparator-hardening-20261219/staged/. compare_ts2.py
is NOT audit-affected (it already guards both sides) so the pinned original
copy under orig/ is used, sha recorded.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys

CAMP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIG = os.path.join(CAMP, "orig")
RUNS = os.path.join(CAMP, "staged", "neg-ts2")
TS2_CAMP = ("/home/user/projects/loom-optimized/tools/c2/"
            "kv6-reader-ts2-20261219")
BASE = os.path.join(TS2_CAMP, "runs", "base")            # read-only
COMPARE = os.path.join(ORIG, "compare_ts2.py")           # audit-unaffected
ORACLE = os.path.join(ORIG, "oracle_ts2.py")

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


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    return p.returncode, (p.stdout + p.stderr)


def stage(name):
    d = os.path.join(RUNS, name)
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(d)
    for f in INPUTS:                      # full input set + clean kernel output
        shutil.copy2(os.path.join(BASE, f), os.path.join(d, f))
    return d


def classify(rc, json_path):
    """F3: AS_DESIGNED only on rc==1 + JSON + n_over>0; anything else BROKEN."""
    if rc != 1 or not os.path.exists(json_path):
        return "BROKEN", None
    try:
        n_over = json.load(open(json_path))["n_over"]
    except Exception:
        return "BROKEN", None
    if isinstance(n_over, int) and n_over > 0:
        return "AS_DESIGNED", n_over
    return "BROKEN", n_over


def main():
    os.makedirs(RUNS, exist_ok=True)
    ok = True
    results = {}
    for name, flags in CONTROLS:
        d = stage(name)
        r1 = subprocess.run(["python3", ORACLE, d] + flags,
                            capture_output=True, text=True, timeout=900)
        if r1.returncode != 0:
            print(f"{name}: ORACLE ERROR rc={r1.returncode} (BROKEN)")
            ok = False
            results[name] = {"classification": "BROKEN", "reason": "oracle error",
                             "oracle_rc": r1.returncode}
            continue
        cj = os.path.join(d, "compare.json")
        r = subprocess.run(["python3", COMPARE, d], capture_output=True,
                           text=True, timeout=900)
        verdict, n_over = classify(r.returncode, cj)
        ok &= (verdict == "AS_DESIGNED")
        results[name] = {"compare_rc": r.returncode, "n_over": n_over,
                         "classification": verdict}
        print(f"{name}: rc={r.returncode} n_over={n_over} -> {verdict}")

    # F3 crash probe: no expected_att.npy -> a crash that must NOT count.
    d = stage("neg_crash_missing_expected")
    cj = os.path.join(d, "compare.json")
    r = subprocess.run(["python3", COMPARE, d], capture_output=True,
                       text=True, timeout=900)
    verdict, n_over = classify(r.returncode, cj)
    crash_ok = (verdict == "BROKEN")
    results["neg_crash_missing_expected"] = {
        "compare_rc": r.returncode, "n_over": n_over, "classification": verdict,
        "expected_classification": "BROKEN", "crash_probe_ok": crash_ok}
    ok &= crash_ok
    print(f"neg_crash_missing_expected: rc={r.returncode} -> {verdict} "
          f"(must be BROKEN: {'ok' if crash_ok else 'PROBE FAILED'})")

    rec = {"campaign": "kv6-comparator-hardening-20261219",
           "driver": os.path.abspath(__file__),
           "comparator": COMPARE, "comparator_sha256": sha256(COMPARE),
           "oracle": ORACLE, "oracle_sha256": sha256(ORACLE),
           "base_readonly": BASE,
           "controls": results,
           "all_as_designed": ok}
    out_path = os.path.join(CAMP, "records", "neg-controls-ts2.json")
    with open(out_path, "w") as f:
        json.dump(rec, f, indent=1)
    print("NEG-CONTROLS ts2:", "ALL AS DESIGNED + CRASH PROBE BROKEN" if ok else "BROKEN")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())