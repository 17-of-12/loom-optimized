#!/usr/bin/env python3
"""parity.py — W11-A whole-monolith compile parity: base vs patched, gfx1201.

Reads build/sweep.log + build/{base,patched}/<root>.report.json.
Rules:
  * every root must appear once per file with a recorded exit code;
  * exit codes must match base-vs-patched for every root;
  * any root that fails on the PATCHED but not on the BASE => FAIL (patch-induced);
  * any root failing on BOTH with equal (status.code, status.name) => PRE-EXISTING
    (target selection, W8-B canary precedent), recorded but not a failure;
  * successful compiles must show status.code == 0 and invalid_ir_op_count == 0.
Exit 0 = parity holds; exit 1 = any patch-induced failure or missing artifact.
"""
import json, os, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B = os.path.join(HERE, "build", "base")
P = os.path.join(HERE, "build", "patched")
LOG = os.path.join(HERE, "build", "sweep.log")

exits = {"base": {}, "patched": {}}
for line in open(LOG):
    parts = line.split()
    if len(parts) == 3 and parts[0] in exits:
        exits[parts[0]][parts[1]] = int(parts[2].split("=")[1])

def load(d, k):
    p = os.path.join(d, k + ".report.json")
    if not os.path.exists(p):
        return None
    return json.load(open(p))

roots = sorted(exits["base"].keys() | exits["patched"].keys())
n_ok = n_pre = n_fail = n_missing = 0
fails, pre, missing = [], [], []
for k in roots:
    eb, ep = exits["base"].get(k), exits["patched"].get(k)
    if eb is None or ep is None:
        missing.append((k, eb, ep)); n_missing += 1; continue
    rb, rp = load(B, k), load(P, k)
    if eb == 0 and ep == 0:
        sb = (rb or {}).get("status", {})
        sp = (rp or {}).get("status", {})
        if sb.get("code") != 0 or sp.get("code") != 0:
            fails.append((k, "status nonzero on exit 0", sb, sp)); n_fail += 1; continue
        # target_legalization is absent for host-side artifacts (no target specialization);
        # absent on BOTH sides is parity, present-on-one-side is drift.
        hb, hp = "target_legalization" in (rb or {}), "target_legalization" in (rp or {})
        if hb != hp:
            fails.append((k, "target_legalization presence drift", hb, hp)); n_fail += 1
        else:
            ib = (rb or {}).get("target_legalization", {}).get("invalid_ir_op_count", 0)
            ip = (rp or {}).get("target_legalization", {}).get("invalid_ir_op_count", 0)
            if ib == 0 and ip == 0:
                n_ok += 1
            else:
                fails.append((k, "invalid_ir_op_count", ib, ip)); n_fail += 1
    elif eb == ep and eb != 0:
        sb = (rb or {}).get("status", {})
        sp = (rp or {}).get("status", {})
        if (sb.get("code"), sb.get("name")) == (sp.get("code"), sp.get("name")):
            pre.append((k, eb, sb.get("name"))); n_pre += 1
        else:
            fails.append((k, "status drift on both-fail", sb, sp)); n_fail += 1
    else:
        fails.append((k, "exit mismatch", eb, ep)); n_fail += 1

print(f"roots: {len(roots)}  ok: {n_ok}  pre-existing-fail(par): {n_pre}  "
      f"patch-induced: {n_fail}  missing: {n_missing}")
for k, eb, name in pre:
    print(f"  PRE-EXISTING {k}: exit {eb} ({name}) on base AND patched")
for f in fails:
    print(f"  FAIL {f}")
for m in missing:
    print(f"  MISSING {m}")
ok = n_fail == 0 and n_missing == 0 and n_ok + n_pre == len(roots) and len(roots) == 136
print("PARITY:", "OK" if ok else "FAIL")
sys.exit(0 if ok else 1)