#!/usr/bin/env python3
"""Quality of candidate KV formats for the 4 global-attention layers.

No card, no model, no SDK. Models the deployed store path exactly as the IR defines it
(g_ink_kv_prep_store in 113c95b7):

    kf = min(22.627416610717773 / ||k||, 1)     %qk_thr, read from the program text
    store = vector.fptrunc k*kf : vector<4xf32> to vector<4xf8E4M3>

and two alternatives at the same 1 byte per element:
    int8 with a per-32 symmetric block scale, scale encoded f16  (+2 B per 32 elements = +6.25%)
    e4m3 with a per-32 power-of-two block scale (MXFP8-like; range only, mantissa unchanged)

Metric: |q.k - q.k'| normalised by ||q||*||k||/sqrt(D), the natural scale of a score. The
relative-to-|q.k| metric is also computed by study_relative.py and is misleading: random dot
products cancel, so it reports the cancellation, not the cache.
"""
import numpy as np, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e4m3 import to_e4m3, signed_hadamard

QK_THR = 22.627416610717773
D, BLK = 128, 32
R = signed_hadamard(D, seed=0)
rng = np.random.default_rng(7)

def q_e4m3(k):
    kf = min(QK_THR / np.linalg.norm(k), 1.0)
    return to_e4m3(k * kf) / kf

def q_int8(k, blk=BLK):
    out = np.empty_like(k)
    for b in range(0, D, blk):
        seg = k[b:b + blk]
        s = float(np.float16(np.max(np.abs(seg)) / 127.0))
        out[b:b + blk] = np.round(seg / s) * s if s > 0 else seg
    return out

def q_f16(k):
    return k.astype(np.float16).astype(np.float64)

def make(dist):
    if dist == "gauss":
        return rng.standard_normal(D) / np.sqrt(D)
    if dist == "heavy":
        return rng.standard_t(3, D) / np.sqrt(D)
    if dist == "rogue":
        k = rng.standard_normal(D) / np.sqrt(D)
        k[rng.choice(D, 3, replace=False)] *= 12.0
        return k
    raise SystemExit(dist)

def run(dist, n=4000):
    acc = {c: [] for c in ("f16", "e4m3", "e4m3+rot", "int8", "int8+rot")}
    for _ in range(n):
        k = make(dist); q = rng.standard_normal(D)
        s = np.linalg.norm(q) * np.linalg.norm(k) / np.sqrt(D)
        acc["f16"].append(abs(q @ k - q @ q_f16(k)) / s)
        acc["e4m3"].append(abs(q @ k - q @ q_e4m3(k)) / s)
        acc["int8"].append(abs(q @ k - q @ q_int8(k)) / s)
        kf = min(QK_THR / np.linalg.norm(k), 1.0)          # rotation preserves the norm
        acc["e4m3+rot"].append(abs(q @ k - (R @ q) @ (to_e4m3(kf * (R @ k)) / kf)) / s)
        acc["int8+rot"].append(abs(q @ k - (R @ q) @ q_int8(R @ k)) / s)
    return {c: float(np.mean(v)) for c, v in acc.items()}

if __name__ == "__main__":
    print(f"{'K dist':<8}" + "".join(f"{c:>11}" for c in ("f16", "e4m3", "e4m3+rot", "int8", "int8+rot")))
    for dist in ("gauss", "heavy", "rogue"):
        r = run(dist)
        print(f"{dist:<8}" + "".join(f"{r[c]:>11.4f}" for c in ("f16", "e4m3", "e4m3+rot", "int8", "int8+rot")))
        print(f"{'':<8}  rotation: e4m3 {100*(1-r['e4m3+rot']/r['e4m3']):+5.1f}%  "
              f"int8 {100*(1-r['int8+rot']/r['int8']):+5.1f}%  |  "
              f"int8 vs e4m3 {r['e4m3']/r['int8']:.2f}x better")
