#!/usr/bin/env python3
"""Arithmetic rehearsal of the L2 gate — SYNTHETIC, no card, no measurement.

The lane's verdict is produced by `plan/kl_tail.py --gate` reading two captured npz files.
This script builds two *synthetic* npz pairs in the same shape the capture writes
(`d<position>` rows of 200,064 f32, positions every 512 tokens) and runs the scorer end to
end, so the command chain and the gate arithmetic are known-good before a card minute is
spent — and so a later lane cannot confuse a rehearsal for a result.

Pair 1 (`predicted`): B = A + Gaussian noise on the KV-affected columns, scaled so the
resulting full-vocab KL lands near the additive prediction from the 6-bit pre-screen
(kl_pred(int8-g32) + kl_pred(kv6-g16) = 2.3146e-4 + 1.88896e-3 = 2.120e-3) — the expected
magnitude for a kv6-vs-int8 pair, NOT a result.
Pair 2 (`over-gate`): noise scaled 3x, expected to FAIL the mean gate, so both verdict
branches are exercised.

Every record written here carries `"synthetic": true`.
"""
import json
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CAMPAIGN = os.path.dirname(HERE)
TMP = os.path.join(CAMPAIGN, "tmp", "rehearsal")
OUT = os.path.join(CAMPAIGN, "records", "gate-rehearsal.json")
PY = sys.executable
PADDED, VOCAB = 200064, 200058


N_ROWS = 96  # a 184k capture is 360 rows; 96 keeps the rehearsal light (~75 MB/arm)


def synth(noise, seed):
    rng = np.random.default_rng(seed)
    base = rng.normal(loc=-6.0, scale=2.0, size=(N_ROWS, VOCAB))
    other = base + rng.normal(scale=noise, size=(N_ROWS, VOCAB))
    pad = np.float32(-9.206508489838619e-39).astype(np.float32)
    a = np.concatenate([base, np.full((N_ROWS, PADDED - VOCAB), pad, dtype=np.float64)], axis=1)
    b = np.concatenate([other, np.full((N_ROWS, PADDED - VOCAB), pad, dtype=np.float64)], axis=1)
    return a.astype(np.float32), b.astype(np.float32)


def write(path, rows, positions):
    np.savez_compressed(path, **{f"d{p}": rows[i] for i, p in enumerate(positions)})


def main():
    os.makedirs(TMP, exist_ok=True)
    positions = list(range(1920, 1920 * (N_ROWS + 1), 1920))  # 96 rows, 1,920-token spacing
    out = {"schema": "kv6l2-gate-rehearsal/1", "synthetic": True,
           "note": "synthetic arrays; NOT a measurement of any program. Rehearses the "
                   "scorer + gate arithmetic and both verdict branches only.",
           "pairs": {}}
    cases = {"predicted": 0.065, "over-gate": 0.15}
    for name, noise in cases.items():
        a, b = synth(noise, seed=0x20261219)
        fa = os.path.join(TMP, f"{name}-A.npz")
        fb = os.path.join(TMP, f"{name}-B.npz")
        write(fa, a, positions)
        write(fb, b, positions)
        fo = os.path.join(TMP, f"{name}-scored.json")
        r = subprocess.run([PY, os.path.join(HERE, "kl_tail.py"), "--a", fa, "--b", fb,
                            "--label", name, "--gate", "--json-out", fo],
                           capture_output=True, text=True, timeout=600)
        rec = json.load(open(fo)) if os.path.isfile(fo) else {}
        out["pairs"][name] = {"rc": r.returncode, "stdout": r.stdout, "stderr": r.stderr[-1500:],
                              "kl_mean": (rec.get("stats") or {}).get("kl_mean"),
                              "gate_pass": (rec.get("gate") or {}).get("pass"),
                              "gate_rows": (rec.get("gate") or {}).get("rows")}
    ok = (out["pairs"]["predicted"]["gate_pass"] is True
          and out["pairs"]["over-gate"]["gate_pass"] is False)
    out["verdict"] = "PASS" if ok else "FAIL"
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    for name, p in out["pairs"].items():
        print(f"{name:10s} rc={p['rc']} kl_mean={p['kl_mean']:.6g} gate_pass={p['gate_pass']}")
    print(f"VERDICT {out['verdict']} (both branches exercised) -> {OUT}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())