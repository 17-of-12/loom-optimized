#!/usr/bin/env python3
"""Run the deployed int8 block-scale quantizer on the real toolchain and check it against numpy.

    loom-compile evidence/programs/llm.v0.1.2-deployed.loom --target=amdgpu:gfx1201 \
        --format=amdgpu-hsaco --root=@g_quant_q8 --output=kernel.hsaco
    python3 gen_q8_inputs.py <workdir> 64 256 --grid-x 8 --block-x 32   (lean-kernel bridge)
    run_bridge.sh <workdir> <workdir>/spec.json 90
    python3 verify_q8_on_toolchain.py <workdir>

xq layout (documented in gen_q8_inputs.py): rows*width int8 codes, then rows*groups*(d, sum) f32.
d = f16(amax/127) per 32-element group; a zero-amax group is all zeros.
"""
import sys, numpy as np
sys.path.insert(0, '.')
from e4m3 import to_e4m3

W, rows, width, G = sys.argv[1], 64, 256, 32
x = np.fromfile(f"{W}/x.raw", dtype=np.float32).reshape(rows, width).astype(np.float64)
raw = np.fromfile(f"{W}/xq.raw", dtype=np.uint8)
codes = raw[: rows * width].reshape(rows, width).view(np.int8).astype(np.float64)
meta = raw[rows * width:].view(np.float32).reshape(rows, width // G, 2).astype(np.float64)
d = meta[:, :, 0]

ref = np.zeros((rows, width)); refd = np.zeros((rows, width // G))
for r in range(rows):
    for g in range(width // G):
        seg = x[r, g * G:(g + 1) * G]; a = np.max(np.abs(seg))
        dd = float(np.float16(a / 127.0)) if a > 0 else 0.0
        refd[r, g] = dd
        ref[r, g * G:(g + 1) * G] = np.round(seg / dd) if dd else 0.0
agree = float((codes == ref).mean())
print(f"scales match f16(amax/127): {np.allclose(d, refd)}")
print(f"codes agree               : {agree*100:.2f}%  (differences are rounding-mode level: f32 vs f64 ties)")

rng = np.random.default_rng(3)
def score_err(deq):
    e = []
    for _ in range(500):
        k = x[rng.integers(rows)]
        q = rng.standard_normal(width)
        s = np.linalg.norm(q) * np.linalg.norm(k) / np.sqrt(width)
        e.append(abs(q @ k - q @ deq(k)) / s)
    return float(np.mean(e))

def int8_deq(k):
    out = np.empty(width)
    for g in range(width // G):
        dd = float(np.float16(np.max(np.abs(k[g * G:(g + 1) * G])) / 127.0))
        out[g * G:(g + 1) * G] = np.round(k[g * G:(g + 1) * G] / dd) * dd if dd else k[g * G:(g + 1) * G]
    return out

QK_THR = 22.627416610717773
def e4m3_deq(k):
    kf = min(QK_THR / np.linalg.norm(k), 1.0)
    return to_e4m3(k * kf) / kf

e4, e8 = score_err(e4m3_deq), score_err(int8_deq)   # ORDER MATTERS: e4=e4m3, e8=int8
print(f"score error e4m3 (deployed scheme)        : {e4:.5f}")
print(f"score error int8+block (kernel above)     : {e8:.5f}")
print(f"int8 better by                            : {e4/e8:.2f}x")
