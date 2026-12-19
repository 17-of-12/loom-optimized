#!/usr/bin/env python3
"""Comparator for the ts2 6-bit reader L1. Tolerances UNCHANGED from the
q1/split pre-registration (kv6-reader-q1-20261219/neg_controls.py REPORT
"pre-registered, unchanged for this run"):

    tol = 1e-2 + 1e-3 * |ref|   (per element, ref = f64 oracle output, f32)

Rationale (unchanged): the 6-bit decode chain (u-32 -> f16, x f16s -> f16)
is exact on both sides; the residual is WMMA f32 accumulation order + the
kernel's f32 expf/logisticf vs the oracle's f64 exp2/sigmoid (measured
<= 5e-6 on the int8 and split/q1 arms). 1e-2 + 1e-3|ref| is ~2000x above
measured noise; any addressing/wiring error moves values by O(1).

Also enforces, for the output-initialized arms (base/window): the kernel's
att buffer must not contain the 0x5a5a5a5a sentinel (harness init 90.0f) --
guards the all-tiles-skipped / write-path-not-reached failure mode (q1's
neg_sentinel precedent).

Exit 0 = PASS, 1 = FAIL.
"""
import json
import sys

import numpy as np

SENT = b"\x5a\x5a\x5a\x5a"


def main():
    rundir = sys.argv[1]
    spec = json.load(open(f"{rundir}/spec.json"))
    meta = spec["_meta"]
    tokens = meta["tokens"]
    att_raw = np.fromfile(f"{rundir}/{meta['att_file']}", dtype="<f4")
    expected = np.load(f"{rundir}/expected_att.npy")
    n = tokens * 24 * 128
    assert att_raw.size >= n and expected.size == n, (att_raw.size, expected.size)
    got = att_raw[:n].astype(np.float64).reshape(expected.shape)

    ok = True
    info = {"n": int(n)}

    if meta["att_in"] is None:
        sentinel = att_raw.tobytes().count(SENT)
        info["sentinel_0x5a5a5a5a"] = int(sentinel)
        if sentinel:
            ok = False

    tol = 1e-2 + 1e-3 * np.abs(expected.astype(np.float64))
    n_nan_got = int(np.isnan(got).sum()) + int(np.isinf(got).sum())
    n_nan_exp = int(np.isnan(expected).sum()) + int(np.isinf(expected).sum())
    info["n_nonfinite_got"] = n_nan_got
    info["n_nonfinite_expected"] = n_nan_exp
    if n_nan_got:
        ok = False                      # kernel produced garbage
    if n_nan_exp:
        ok = False                      # degenerate oracle (corrupted control data)

    fin = np.isfinite(got) & np.isfinite(expected.astype(np.float64))
    d = np.abs(got - expected.astype(np.float64))
    d = np.where(fin, d, np.inf)
    over = d > tol
    info["max_abs_delta"] = float(d.max()) if n else 0.0
    info["mean_abs_delta"] = float(d.mean()) if n else 0.0
    info["n_over"] = int(over.sum())
    info["n_checked"] = int(n)
    if over.any():
        ok = False
        idx = np.argwhere(over)
        info["first_over"] = [
            {"att": [int(a) for a in r], "got": float(got[tuple(r)]),
             "expected": float(expected[tuple(r)])}
            for r in idx[:8]]

    info["verdict"] = "PASS" if ok else "FAIL"
    out = f"{rundir}/compare.json"
    with open(out, "w") as f:
        json.dump(info, f, indent=1)
    print(json.dumps(info, indent=1))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
