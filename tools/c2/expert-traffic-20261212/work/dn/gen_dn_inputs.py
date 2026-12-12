#!/usr/bin/env python3
"""Deterministic fixtures for the dn kernel (g_ink_moe_dn_nvfp4_w1_k1152_r4) emulator run.
Values: TOKENS=32 (%tokens), N=2304 (%n), EXPERTS=32 (ids[a]=a), EXPERT_BYTES=1492992.
x = 32 x (36x8xi32 q8 1152 B) + 32 x (36x2xf32 scales 288 B) = 46,080 B; y = 32 x 2304 xf32.
Seeds: xq 0xD44, xm 0xE55, w 0xF66. (LCG 1664525/1013904223, top-8 bits.)"""
import json, struct

def prng(seed):
    s = seed & 0xFFFFFFFF
    while True:
        s = (1664525 * s + 1013904223) & 0xFFFFFFFF
        yield s >> 24

def rand_bytes(n, seed):
    g = prng(seed); out = bytearray()
    while len(out) < n:
        out.append(next(g))
    return bytes(out[:n])

TOKENS = 32; N = 2304; EXPERTS = 32; EXPERT_BYTES = 1492992
ids = struct.pack(f"<{TOKENS}i", *range(TOKENS))                          # 128 B
x = rand_bytes(TOKENS * 36 * 8 * 4, 0xD44) + rand_bytes(TOKENS * 36 * 2 * 4, 0xE55)  # 46,080 B
w = rand_bytes(EXPERTS * EXPERT_BYTES, 0xF66)                              # 47,775,744 B
y = b"\x00" * (TOKENS * N * 4)                                             # 294,912 B
for name, data in [("ids.raw", ids), ("x.raw", x), ("w.raw", w), ("y.raw", y)]:
    open(name, "wb").write(data)
    print(name, len(data))
spec = {
    "hsaco": "dn_min.hsaco", "kernel": "g_ink_moe_dn_nvfp4_w1_k1152_r4",
    "grid": [TOKENS, N // 4, 1], "block": [32, 1, 1],
    "args": [{"type": "index", "value": N}, {"type": "index", "value": TOKENS},
             {"type": "buffer", "role": "input", "file": "ids.raw"},
             {"type": "buffer", "role": "input", "file": "x.raw"},
             {"type": "buffer", "role": "input", "file": "w.raw"},
             {"type": "buffer", "role": "output", "file": "y.raw",
              "size_bytes": TOKENS * N * 4, "init": 0}],
}
open("spec.json", "w").write(json.dumps(spec, indent=2) + "\n")
print("spec ok: grid", spec["grid"])
