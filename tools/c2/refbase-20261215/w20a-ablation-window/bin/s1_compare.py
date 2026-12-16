#!/usr/bin/env python3
"""W20-A S1 no-regression comparison (RUN-SHEET W18-B §7.3, ADDENDUM D7).

Acceptance: per-session 4-tuples of sha256(content + NUL + reason) identical
between the production and patched programs, same deck, rounds 1..3 each.
Writes records/s1-compare.json; exit 0 identical, 1 mismatch.
W15-A's 4a06f06d... fingerprint is a cross-window reference only, not a gate.
"""
import hashlib, json, sys

W = sys.argv[1] if len(sys.argv) > 1 else "/home/austinsr/w20a-20261216T202445Z"

def fps(path):
    d = json.load(open(path))
    rows = sorted(d["rows"], key=lambda r: r["session"])
    return [hashlib.sha256((r["content"] + "\x00" + r["reason"]).encode()).hexdigest()
            for r in rows]

out = {"rounds": [], "all_identical": True}
ok = True
for r in (1, 2, 3):
    p = fps("%s/s1/s1p_%d.json" % (W, r))
    b = fps("%s/s1/s1b_%d.json" % (W, r))
    same = p == b
    ok = ok and same
    out["rounds"].append({"round": r, "identical": same, "production": p, "patched": b})
out["all_identical"] = ok
json.dump(out, open("%s/records/s1-compare.json" % W, "w"), indent=1)
print("S1_IDENTICAL" if ok else "S1_MISMATCH")
sys.exit(0 if ok else 1)