#!/usr/bin/env python3
"""parity.py — W12-B gfx1201 compile parity: base = casper-deployed.w11a-det.loom
(the file this lane patches) vs patched = casper-deployed.w12b-cov.loom.

Strict rules (any violation => exit 1):
  1. every root in build/roots.txt has exactly one recorded exit code per side;
  2. exit codes match base vs patched for every root (a patched-only failure is
     patch-induced; the W8-B canary precedent — roots that fail identically on the pristine
     base are pre-existing target selection and are recorded, not failed);
  3. for roots that compile on both sides: status.code == 0 on both,
     target_legalization present on both sides or absent on both (presence drift = fail),
     invalid_ir_op_count == 0 on both;
  4. BYTE PARITY: the emitted .hsaco must be byte-identical to the base artifact for every
     root except the roots the patch edits. The expected changed set is
     EXPECTED_CHANGED; the observed set must equal it exactly (this catches a patch that
     silently changes codegen somewhere other than the edited kernel).
"""

import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B = os.path.join(HERE, "build", "base")
P = os.path.join(HERE, "build", "patched")
LOG = os.path.join(HERE, "build", "sweep.log")
ROOTS = os.path.join(HERE, "build", "roots.txt")

EXPECTED_CHANGED = {"g_ink_swa_fork_copy_all"}


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def fail(msg):
    print(f"FAIL: {msg}")
    sys.exit(1)


roots = [r.strip() for r in open(ROOTS) if r.strip()]
exits = {"base": {}, "patched": {}}
for line in open(LOG):
    parts = line.split()
    if len(parts) == 3 and parts[0] in exits and parts[2].startswith("exit="):
        if parts[1] in exits[parts[0]]:
            fail(f"duplicate sweep entry for {parts[0]} {parts[1]}")
        exits[parts[0]][parts[1]] = int(parts[2].split("=")[1])

def report(d, k):
    p = os.path.join(d, f"{k}.report.json")
    return json.load(open(p)) if os.path.exists(p) else None

n_ok = n_pre = 0
changed = set()
for k in roots:
    if k not in exits["base"]:
        fail(f"{k}: no base exit code in sweep.log")
    if k not in exits["patched"]:
        fail(f"{k}: no patched exit code in sweep.log")
    eb, ep = exits["base"][k], exits["patched"][k]
    if eb != ep:
        fail(f"{k}: exit mismatch base={eb} patched={ep}")
    rb, rp = report(B, k), report(P, k)
    if eb == 0 and ep == 0:
        for side, r in (("base", rb), ("patched", rp)):
            if r is None:
                fail(f"{k}: missing {side} report.json despite exit 0")
            if r.get("status", {}).get("code") != 0:
                fail(f"{k}: {side} status.code != 0 on exit 0 ({r.get('status')})")
        hb, hp = "target_legalization" in rb, "target_legalization" in rp
        if hb != hp:
            fail(f"{k}: target_legalization presence drift base={hb} patched={hp}")
        for side, r in (("base", rb), ("patched", rp)):
            n = r.get("target_legalization", {}).get("invalid_ir_op_count", 0)
            if n != 0:
                fail(f"{k}: {side} invalid_ir_op_count={n}, want 0")
        n_ok += 1
        hb_file, hp_file = os.path.join(B, f"{k}.hsaco"), os.path.join(P, f"{k}.hsaco")
        if os.path.exists(hb_file) != os.path.exists(hp_file):
            fail(f"{k}: hsaco exists on one side only")
        if os.path.exists(hb_file) and sha(hb_file) != sha(hp_file):
            changed.add(k)
    elif eb != 0:
        if rb is None or rp is None:
            fail(f"{k}: pre-existing failure but a report.json is missing")
        sb, sp = rb.get("status", {}), rp.get("status", {})
        if (sb.get("code"), sb.get("name")) != (sp.get("code"), sp.get("name")):
            fail(f"{k}: status drift on both-fail base={sb} patched={sp}")
        n_pre += 1
        print(f"  PRE-EXISTING {k}: exit {eb} ({sb.get('name')}) on base AND patched")

if changed != EXPECTED_CHANGED:
    fail(f"hsaco byte-diff set {sorted(changed)} != expected {sorted(EXPECTED_CHANGED)}")

print(f"roots {len(roots)}  compiled-both {n_ok}  pre-existing-parity {n_pre}")
print(f"hsaco byte-diff set {sorted(changed)} == expected {sorted(EXPECTED_CHANGED)}")
print("PARITY: OK")
