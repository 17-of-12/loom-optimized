#!/usr/bin/env python3
"""check_w14c_l1.py — W14-C L1 differential gate: base vs fused, byte-exact.

Reads the 9 bridge run workdirs under build/l1/runs/ and asserts:
  scenario A (shared weight ws): baseA_p{0,1,2} outP/qP == fused_c3 outP/qP
  scenario B (per-plane weights): baseB_p{0,1,2} outP/qP == fused_c3w outP/qP
                                        == fused_p3 outP/qP
Plus liveness checks: outputs not all-0xA5 (kernel wrote them), token-0 q
codes all zero (amax==0 -> nz-forced-zero path), meta d==0 for token 0.
Writes records/l1-equivalence.json.
"""
import hashlib
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
L1 = os.path.join(HERE, "build", "l1")
RUNS = os.path.join(L1, "runs")
TOKENS = 8
X_BYTES = TOKENS * 2304 * 4
Q_BYTES = TOKENS * 72 * 8 * 4 + TOKENS * 72 * 2 * 4


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read(name, arm):
    p = os.path.join(RUNS, arm, name)
    assert os.path.exists(p), f"missing {p}"
    with open(p, "rb") as f:
        return f.read()


fails = []
rows = []


def cmp_buf(label, a, b):
    ok = a == b
    if not ok:
        # first differing byte
        n = min(len(a), len(b))
        i = next((k for k in range(n) if a[k] != b[k]), n)
        fails.append(f"{label}: differ at byte {i} (len {len(a)} vs {len(b)})")
    rows.append({"check": label, "identical": ok,
                 "sha_a": hashlib.sha256(a).hexdigest()[:16],
                 "sha_b": hashlib.sha256(b).hexdigest()[:16]})


for p in range(3):
    for kind, fn in [("out", f"out{p}.raw"), ("q", f"q{p}.raw")]:
        base_a = read(fn, f"baseA_p{p}")
        fus = read(fn, "fused_c3")
        cmp_buf(f"scenarioA_plane{p}_{kind}: baseA_p{p} vs fused_c3", base_a, fus)
        base_b = read(fn, f"baseB_p{p}")
        cmp_buf(f"scenarioB_plane{p}_{kind}: baseB_p{p} vs fused_c3w", base_b, read(fn, "fused_c3w"))
        cmp_buf(f"scenarioB_plane{p}_{kind}: baseB_p{p} vs fused_p3", base_b, read(fn, "fused_p3"))

# deployed single-plane mode (208 verify-band sites) as second ground truth for plane 0
for kind, fn in [("out", "out0.raw"), ("q", "q0.raw")]:
    cmp_buf(f"singlemode_plane0_{kind}: base1_p0 vs fused_c3",
            read(fn, "base1_p0"), read(fn, "fused_c3"))

# liveness: no output may be the untouched 0xA5 fill
for arm in ["base1_p0", "baseA_p0", "baseA_p1", "baseA_p2", "baseB_p0",
            "fused_c3", "fused_c3w", "fused_p3"]:
    for fn in [f for f in os.listdir(os.path.join(RUNS, arm)) if f.endswith(".raw")
               and f.startswith(("out", "q"))]:
        data = read(fn, arm)
        if data == b"\xA5" * len(data):
            fails.append(f"liveness: {arm}/{fn} is all-0xA5 (kernel wrote nothing)")

# token-0 edge: amax==0 -> q codes zero, meta d==0, sum_q==0
META_OFF = TOKENS * 2304  # m_off = tokens * 2304 bytes (codes region first)
for arm in ["base1_p0", "baseA_p0", "fused_c3", "fused_c3w", "fused_p3"]:
    q = read("q0.raw", arm)
    codes = struct.unpack("<576i", q[: 72 * 8 * 4])
    if any(c != 0 for c in codes):
        fails.append(f"edge: {arm} token-0 q codes not all zero")
    meta = struct.unpack("<144f", q[META_OFF:META_OFF + 72 * 2 * 4])
    for g in range(72):
        d, sq = meta[2 * g], meta[2 * g + 1]
        if d != 0.0 or sq != 0.0:
            fails.append(f"edge: {arm} token-0 group {g}: d={d} sum_q={sq}")

# record
rec = {
    "lane": "W14-C",
    "kind": "L1 emulator differential (rocjitsu gfx1201 bridge, venus)",
    "date": "2026-12-16",
    "tokens": TOKENS,
    "shape": "8 tokens x 576 x 4 f32 per plane, 3 planes; 72 q8 groups/token",
    "inputs": "splitmix64 streams, per-plane seeds; crafted rows: t0 all-zero "
              "(amax=0/nz path), t1 1e-6 (f16-subnormal d edge), t2 single 4096 "
              "amax, t3 negative, t4-7 stream [-2,2)",
    "hsaco_sha256": {
        "base_q8_assume": sha(os.path.join(L1, "base_q8_assume.hsaco")),
        "g_ink_rms_norm_q8_c3": sha(os.path.join(HERE, "build", "new", "g_ink_rms_norm_q8_c3.hsaco")),
        "g_ink_rms_norm_q8_c3w": sha(os.path.join(HERE, "build", "new", "g_ink_rms_norm_q8_c3w.hsaco")),
        "g_ink_rms_norm_q8_p3": sha(os.path.join(HERE, "build", "new", "g_ink_rms_norm_q8_p3.hsaco")),
    },
    "checks": rows,
    "n_checks": len(rows),
    "n_fail": len(fails),
    "fails": fails,
    "verdict": "IDENTICAL" if not fails else "MISMATCH",
}
os.makedirs(os.path.join(HERE, "records"), exist_ok=True)
out = os.path.join(HERE, "records", "l1-equivalence.json")
with open(out, "w") as f:
    json.dump(rec, f, indent=2)
    f.write("\n")
print(f"checks={len(rows)} fails={len(fails)} verdict={rec['verdict']}")
print("record:", out)
if fails:
    for x in fails[:10]:
        print("FAIL:", x)
    sys.exit(1)