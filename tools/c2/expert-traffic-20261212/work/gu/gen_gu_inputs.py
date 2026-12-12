#!/usr/bin/env python3
"""Deterministic fixtures for the gu expert kernel under the rocjitsu emulator.

Shape = one 4-row step of the APU trace (step 12, grid 8192x36x1 work items):
  n=1152 (FE), tokens=32 = 4 rows x top-8, experts 128 (ids[a]=a -> 32 distinct).

Layouts (from g_ink_moe_gu_nvfp4_w1_q8o_k2304_r4 in
/home/user/projects/inkling/tmp/reproduce/apu/llm.loom, lines 43470-43972):
  ids : tokens x i32                                  (128 B)
  x   : xrows x 72 x 8 x i32  +  xrows x 72 x 2 x f32 (9216 + 2304 B)
  w   : experts x 2,985,984 B nvfp4 (gate 1492992 + up 1492992) (95,551,488 B)
  gus : 128 x f32                                      (512 B)
  y   : q_i8 tokens x 36 x 32 i8 @0,
        q_m  tokens x 36 x 2 f32 @ tokens x 1152      (65536 B alloc, init 0)
"""
import json, struct, sys

WORK = sys.argv[1]
TOKENS = 32
XROWS = TOKENS // 8
EXPERTS = 32            # ids[a] = a, a in [0,32); w sized to cover experts 0..31
EXPERT_BYTES = 2985984
N = 1152

def prng(seed):
    state = seed & 0xFFFFFFFF
    while True:
        state = (1664525 * state + 1013904223) & 0xFFFFFFFF
        yield state >> 24  # top byte, 0..255

def rand_bytes(n, seed):
    g = prng(seed)
    out = bytearray()
    while len(out) < n:
        out.append(next(g))
    return bytes(out[:n])

ids = struct.pack("<32i", *range(TOKENS))
x = rand_bytes(XROWS * 72 * 8 * 4, 0xA11) + rand_bytes(XROWS * 72 * 2 * 4, 0xB22)
w = rand_bytes(EXPERTS * EXPERT_BYTES, 0xC33)
gus = struct.pack("<128f", *(1.0 + (i % 7) * 0.25 for i in range(128)))
y = b"\x00" * 65536

for name, data in [("ids.raw", ids), ("x.raw", x), ("w.raw", w), ("gus.raw", gus), ("y.raw", y)]:
    open(f"{WORK}/{name}", "wb").write(data)
    print(f"{name}: {len(data)} B")

spec = {
    "hsaco": "gu_min.hsaco",
    "kernel": "g_ink_moe_gu_nvfp4_w1_q8o_k2304_r4",
    "grid": [TOKENS, N // 32, 1],   # workgroups: 32 pairs x 36 row-groups (trace: 8192x36x1 work items)
    "block": [256, 1, 1],
    "args": [
        {"type": "index", "value": N},
        {"type": "index", "value": TOKENS},
        {"type": "buffer", "role": "input", "file": "ids.raw"},
        {"type": "buffer", "role": "input", "file": "x.raw"},
        {"type": "buffer", "role": "input", "file": "w.raw"},
        {"type": "buffer", "role": "input", "file": "gus.raw"},
        {"type": "buffer", "role": "output", "file": "y.raw", "size_bytes": 65536, "init": 0},
    ],
}
open(f"{WORK}/spec.json", "w").write(json.dumps(spec, indent=2) + "\n")
print("spec.json written")
