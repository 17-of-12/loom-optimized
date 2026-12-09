#!/usr/bin/env python3
"""Numeric closure of the 49,152 far/ts2 NaN finding (2026-12-09).

Runs oracle.far_reference on the L7-identity fixture through the host reader
model (reader_planes, the same bytes the far kernel loads) with F = 128 for
the run anchor (1152), and reports the out / far_l / far_m NaN counts.

  * the PRE-fix checkout (fixture scale/pad bytes may carry 0x7F, and the host
    decoder scores 0x7F as a finite value) reproduces the committed run record
    runs/chain3/fp4q2-L7-identity exactly: 49,152 out NaNs, 384 far_l NaNs,
    0 far_m NaNs, heads 12-14, all 128 tokens;
  * the FIXED checkout (0x7F remapped to 0x7E in the fixture, decoder returns
    NaN for 0x7F/0xFF) gives 0 NaNs everywhere.

Usage:  python3 verify_far_nan_closure.py <l1-dir-with-kernel-map>
"""
import json
import os
import sys

import numpy as np

HERE = sys.argv[1] if len(sys.argv) > 1 else "."
sys.path.insert(0, HERE)
os.chdir(HERE)
import gen_inputs as gi
import oracle as orcl


def kernel_map():
    for name in ("kernel-map.fp4q2-main.json", "kernel-map.fp4q2-own.json"):
        p = os.path.join(HERE, name)
        if os.path.exists(p):
            m = json.load(open(p))
            if os.path.exists(m["program"]):
                return m
    raise SystemExit("verify_far_nan_closure: no kernel map with a resolvable program")


def main():
    km = kernel_map()
    sh = gi.shape_table(km["program"], kernels=list(km["kernels"].keys()), layer=7,
                        page_map="identity", kernel_sym=km["kernels"],
                        expect_sha=km["program_sha256"], layout_scope=km["layout_scope"])
    arrays = gi.make_arrays(sh)
    ad = sh["addressing"]
    pool, t = sh["pool"], sh["tokens"]
    F = 128  # far key count for the L7-identity run anchor (1152)

    k16, v16 = orcl.reader_planes(arrays["arena"], pool, 7, 1104, "f8E4M3",
                                  addressing=ad)
    # device-faithful view: the device's f8E4M3->f16 extf decodes 0x7F/0xFF as NaN
    # regardless of what the host decoder of this checkout does
    def device_view(pl):
        out = np.empty((pool, 8, 128), np.uint8)
        for slot in range(pool):
            base = orcl.plane_addr(ad, pl, slot)
            out[slot] = np.asarray(arrays["arena"], np.uint8).reshape(-1)[base:base + 1024].reshape(8, 128)
        return out
    k_raw, v_raw = device_view(14), device_view(15)
    k16d = np.where(np.isin(k_raw, [0x7F, 0xFF]), np.nan, k16)
    v16d = np.where(np.isin(v_raw, [0x7F, 0xFF]), np.nan, v16)
    q = np.asarray(arrays["q"], np.float32)
    page_map = np.asarray(arrays["origins"])[10:10 + sh["blocks"]]
    far_m, far_l, out = orcl.far_reference(q, k16d, v16d, page_map,
                                           np.full(t, F, np.int64), t)
    nan_out = int(np.isnan(out).sum())
    nan_fl = int(np.isnan(far_l).sum())
    nan_fm = int(np.isnan(far_m).sum())
    heads = sorted({h for h in range(24) if np.isnan(out[:, h, :]).any()})
    toks = int(np.any(np.isnan(out), axis=(1, 2)).sum())

    # where the NaN-pattern bytes sit in the carrier rows the kernel reads
    kb = k_raw[:F].copy()
    vb = v_raw[:F].copy()
    k4 = kb[:, 4, :]
    v4 = vb[:, 4, :]

    print("checkout        : %s" % os.path.abspath(HERE))
    print("decode(0x7F)    : %s" % gi.fp8_e4m3_decode(np.uint8(0x7F)))
    print("NaN-pattern bytes in K4 rows: %d, V4 rows: %d (keys 0..%d)"
          % (int(np.isin(k4, [0x7F, 0xFF]).sum()),
             int(np.isin(v4, [0x7F, 0xFF]).sum()), F - 1))
    print("far.out NaNs    : %d / %d   (committed run: 49,152 / 393,216)" % (nan_out, out.size))
    print("far_l NaNs      : %d / %d   (committed run: 384 / 3,072)" % (nan_fl, far_l.size))
    print("far_m NaNs      : %d / %d   (committed run: 0)" % (nan_fm, far_m.size))
    print("NaN q heads     : %s   NaN tokens: %d / %d" % (heads, toks, t))
    if "main" in km["name"]:
        assert nan_out == 0 and nan_fl == 0 and nan_fm == 0, "fixed checkout must be NaN-free"
        print("VERDICT: fixed fixture is NaN-free under the device-faithful decode")
    else:
        assert nan_out == 49152 and nan_fl == 384 and nan_fm == 0 and heads == [12, 13, 14]
        assert toks == 128
        print("VERDICT: pre-fix fixture reproduces the committed run record exactly")


if __name__ == "__main__":
    main()
