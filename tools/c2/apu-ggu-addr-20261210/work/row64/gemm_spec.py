#!/usr/bin/env python3
"""Deterministic bridge spec + inputs for g_gemm_bf16_store_m128_n64 (line 64).

Kernel signature: (%rows: index, %n: index, %k: index, %x: f16[rows,k],
%scales: f32[rows,2], %w: bf16[n,k], %y: f32[rows,n] out).
Grid (rows/128, n/64, 1), block (256,1,1).
Sizes: rows=256, n=64, k=128.
Seed fixed; inputs written once, shared by base and W=64 variant arms.
"""
import json, os, sys

# --- write-safety (tools/writesafety.py): no driver writes committed evidence --
import os as _ws_os, sys as _ws_sys
_ws_d = _ws_os.path.dirname(_ws_os.path.abspath(__file__))
while _ws_d != _ws_os.path.dirname(_ws_d) and not _ws_os.path.exists(
        _ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    _ws_d = _ws_os.path.dirname(_ws_d)
if not _ws_os.path.exists(_ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    raise SystemExit("WRITESAFETY_MISSING: no tools/writesafety.py above %s" % _ws_d)
_ws_sys.path.insert(0, _ws_os.path.join(_ws_d, "tools"))
import writesafety
WS_WORK = writesafety.lane_work_for(__file__)
# -----------------------------------------------------------------------------
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

# Early guard: the refusal must cost nothing, so it fires before the run,
# not at the write site at the end of it.
writesafety.refuse_if_tracked(os.path.join(HERE, "spec.json"), what='row64 gemm spec', force="--force" in sys.argv)
SEED = 20261210
ROWS, N, K = 256, 64, 128

rng = np.random.default_rng(SEED)
x = (rng.standard_normal((ROWS, K)) * 0.5).astype(np.float16)
scales = np.stack([np.full(ROWS, 0.5, np.float32), np.full(ROWS, 0.5, np.float32)], axis=1)
# bf16 = f32 truncated to 16-bit mantissa (high 16 bits of the f32 pattern);
# stored as raw bytes (the bridge has no bf16 dtype; the kernel views 2-byte elements)
wbf = (rng.standard_normal((N, K)) * 0.25).astype(np.float32).view(np.uint32)
wbf = ((wbf >> 16) << 16).view(np.float32).astype(np.float16)  # f16 holds the bf16 pattern 1:1
wraw = wbf.view(np.uint16).tobytes()

x.tofile(os.path.join(HERE, "x.raw"))
scales.tofile(os.path.join(HERE, "scales.raw"))
open(os.path.join(HERE, "w.raw"), "wb").write(wraw)
np.zeros((ROWS, N), np.float32).tofile(os.path.join(HERE, "y.raw"))

spec = {
    "kernel": "g_gemm_bf16_store_m128_n64",
    "grid": [ROWS // 128, N // 64, 1],
    "block": [256, 1, 1],
    "args": [
        {"type": "index", "value": ROWS},
        {"type": "index", "value": N},
        {"type": "index", "value": K},
        {"type": "buffer", "name": "x", "role": "input", "file": "x.raw", "size_bytes": x.nbytes, "dtype": "f16"},
        {"type": "buffer", "name": "scales", "role": "input", "file": "scales.raw", "size_bytes": scales.nbytes, "dtype": "f32"},
        {"type": "buffer", "name": "w", "role": "input", "file": "w.raw", "size_bytes": len(wraw), "dtype": "u8"},
        {"type": "buffer", "name": "y", "role": "rw", "file": "y.raw", "size_bytes": ROWS * N * 4, "dtype": "f32"},
    ],
    "hsaco": "g_gemm_bf16_store_m128_n64.hsaco",
}
writesafety.safe_write(os.path.join(HERE, "spec.json"),
        json.dumps(spec, indent=2), what="row64 gemm spec",
        force="--force" in sys.argv)
print("spec written:", {k: os.path.join(HERE, f) for k, f in
      [("x", "x.raw"), ("scales", "scales.raw"), ("w", "w.raw"), ("y", "y.raw")]})
print("x", x.shape, x.nbytes, "w", (N, K), len(wraw), "y", (ROWS, N))
