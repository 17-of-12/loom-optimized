"""Does rotation help the KV cache we actually ship?

Two caches are modelled exactly as g_ink_kv_prep_store builds them:
  kf = min(22.6274166 / ||k||, 1)            (the store's only scalar, from the IR)
  store = e4m3(k * kf)                        (vector.fptrunc to f8E4M3)
and one alternative with the same byte cost per element:
  int8 with a per-32-element block scale, scale = amax/127 (fp16-encoded, 2 B / 32 elems)

For each the dot product q.k is compared against the f32 reference, with and without a fixed
signed Hadamard applied to BOTH q and k (the identity dot(Rq,Rk) = q.k).
K distributions: the outlier structure reported for LLM KV caches is heavy-tailed; we sweep it.
"""
import numpy as np, sys
sys.path.insert(0, '/home/austinsr/krot')
from e4m3 import to_e4m3, signed_hadamard

rng = np.random.default_rng(7)
D, QK_THR, BLK = 128, 22.627416610717773, 32
R = signed_hadamard(D, seed=0)          # fixed, orthogonal, same for q and k

def quant_e4m3(k):
    kf = min(QK_THR / np.linalg.norm(k), 1.0)
    return to_e4m3(k * kf) / kf          # dequantised back to the same units

def quant_int8_block(k, blk=BLK):
    out = np.empty_like(k)
    for b in range(0, D, blk):
        seg = k[b:b+blk]
        s = np.max(np.abs(seg)) / 127.0
        s = np.float16(s).astype(np.float64) if s > 0 else s
        out[b:b+blk] = (np.round(seg / s) * s) if s > 0 else seg
    return out

def rel_err(q, k, quant):
    ref = q @ k
    got = q @ quant(k)
    return abs(got - ref) / (abs(ref) + 1e-30)

def run(dist, n=4000, tail=0.0):
    errs = {k: [] for k in ("e4m3", "e4m3+rot", "int8", "int8+rot")}
    for _ in range(n):
        if dist == "gauss":
            k = rng.standard_normal(D) / np.sqrt(D)
        elif dist == "heavy":                      # student-t: rare large channels
            k = rng.standard_t(3, D) / np.sqrt(D)
        elif dist == "rogue":                      # a few channels dominate
            k = rng.standard_normal(D) / np.sqrt(D)
            k[rng.choice(D, 3, replace=False)] *= 12.0
        else:
            raise SystemExit(dist)
        q = rng.standard_normal(D)
        errs["e4m3"].append(rel_err(q, k, quant_e4m3))
        errs["int8"].append(rel_err(q, k, quant_int8_block))
        kf = min(QK_THR / np.linalg.norm(k), 1.0)   # rotation preserves the norm
        errs["e4m3+rot"].append(rel_err(R @ q, kf * (R @ k), lambda x: to_e4m3(x) / kf))
        errs["int8+rot"].append(rel_err(R @ q, R @ k, quant_int8_block))
    return {c: (np.mean(v), np.percentile(v, 99)) for c, v in errs.items()}

print(f"{'K distribution':<16} {'cache':<10} {'mean |Δq·k|/|q·k|':>18} {'p99':>9}")
for dist in ("gauss", "heavy", "rogue"):
    res = run(dist)
    for c in ("e4m3", "e4m3+rot", "int8", "int8+rot"):
        m, p = res[c]
        print(f"{dist:<16} {c:<10} {m:>18.5f} {p:>9.4f}")
    e0, e1 = res["e4m3"][0], res["e4m3+rot"][0]
    i0, i1 = res["int8"][0], res["int8+rot"][0]
    print(f"{'':<16} {'rot gives':<10} e4m3 {100*(1-e1/e0):+6.1f}%   int8 {100*(1-i1/i0):+6.1f}%\n")
