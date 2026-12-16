#!/usr/bin/env python3
"""W22-D: per-position KL distribution of the OLD fp8/f16 band record (venus-only).

Inputs (verified shas):
  kl-a1.npz        e9a43ff7... == kl-ent-fp8.npz (fp8 arm capture; 3037bff8 == Nov-22 fp8 arm
                   numerically on this corpus — see W22-D feasibility report)
  kl-f16-fresh.npz 46ca61a7... == kl-ent-f16.npz (f16 arm capture; Nov-22 f16 arm, C=64)
Scorer math mirrors inkling:tools/kl-stats.py (60448f59...) exactly: full-vocab f64 KL,
softmax over all 200064 cols including the -inf pad (kl-stats does not mask the pad in
the 'full' quantity).
"""
import numpy as np

def load(p):
    z = np.load(p)
    keys = sorted(z.files, key=lambda k: int(k[1:]))
    return np.stack([z[k].astype(np.float64) for k in keys]), np.array([int(k[1:]) for k in keys])

fp8, p = load("/home/austinsr/kl-arm/build/kl-a1.npz")
f16, p2 = load("/home/austinsr/kl-arm/build/kl-f16-fresh.npz")
assert (p == p2).all()

def lsm(x):
    m = x.max(1, keepdims=True); s = x - m
    return s - np.log(np.exp(s).sum(1, keepdims=True))

Pf, P16 = lsm(fp8), lsm(f16)
kl_fp8_f16 = (np.exp(Pf) * (Pf - P16)).sum(1)   # KL(fp8 || f16)  — Nov-26 direction
kl_f16_fp8 = (np.exp(P16) * (P16 - Pf)).sum(1)  # KL(f16 || fp8)  — Nov-22 band direction (0.00304)
same = (fp8.argmax(1) == f16.argmax(1))

print("n =", len(p), "positions", p.min(), "..", p.max())
for name, kl in (("KL(fp8||f16) [Nov-26 dir, 0.0028036]", kl_fp8_f16),
                 ("KL(f16||fp8) [Nov-22 band dir, 0.0030427]", kl_f16_fp8)):
    print(f"\n{name}")
    print(f"  mean {kl.mean():.7f}  median {np.median(kl):.3e}  p95 {np.percentile(kl,95):.6f}"
          f"  p99 {np.percentile(kl,99):.6f}  max {kl.max():.6f}")
    for obs in (0.004956, 0.005522):
        rank = (kl < obs).sum()
        print(f"  W21-A n=1 value {obs}: positions below it = {rank}/{len(kl)}"
              f"  (percentile {100*rank/len(kl):.1f});  P(KL > obs) = {(kl > obs).mean()*100:.2f}%")

print("\ntop-1 agreement:", same.sum(), "/", len(same))

# depth profile: old record KL by position bucket
print("\ndepth profile (KL(fp8||f16)):")
edges = [0, 512, 1024, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144]
for lo, hi in zip(edges[:-1], edges[1:]):
    m = (p >= lo) & (p < hi)
    if m.sum():
        print(f"  [{lo:>6},{hi:>6}): n={m.sum():3d}  mean {kl_fp8_f16[m].mean():.6f}"
              f"  median {np.median(kl_fp8_f16[m]):.3e}  max {kl_fp8_f16[m].max():.6f}"
              f"  top1 {same[m].mean()*100:.1f}%")

# shallowest positions individually
print("\nshallowest 12 positions (pos, KL(fp8||f16), KL(f16||fp8), top1):")
for i in np.argsort(p)[:12]:
    print(f"  {p[i]:>7}  {kl_fp8_f16[i]:.3e}  {kl_f16_fp8[i]:.3e}  {same[i]}")

# the W21-A depth-102 observation in context
print("\nW21-A depth-102 n=1: KL(B-fp8||C-f16)=0.004956, KL(C||B)=0.005522, top-1 0/1")
print("old record's position-512 row (nearest available depth): KL",
      f"{kl_fp8_f16[p==512][0]:.3e} / {kl_f16_fp8[p==512][0]:.3e}, top1 {same[p==512][0]}")