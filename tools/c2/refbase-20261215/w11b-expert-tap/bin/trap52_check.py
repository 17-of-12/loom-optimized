#!/usr/bin/env python3
"""W11-B trap-52 static check for the expert-tap package.

Trap 52 (C1 lane, 2026-12-10): any new allocation referenced by the program MUST be
declared in storage.loom or the service GPU-resets. The failure mode was a new
`buffer.alloca<global>` scratch slab in llm.loom with no matching @allocation in
storage.loom. This checker fails closed unless ALL hold:

  1. llm.expert-tap.loom introduces NO new `buffer.alloca<global>` vs pristine
     (the tap kernel is a pure copy; it allocates nothing).
  2. storage.expert-tap.loom has the same number of @allocation calls as pristine
     (no new allocation ids), and slot 0 is declared feedback_bytes + 1048576.
  3. Geometry: the largest byte the tap program can name in slot 0 is
       tail + (spans_max - 1) * 8192 + 8192,  tail = max(maximum*36864, span_capacity*4)
     with maximum = window deck context capacity and spans_max = ceil(context_capacity /
     prefill_capacity); this must fit inside the declared slot-0 size.
  4. The tap launch sites (48) all pass %features (slot 0) as the dump buffer and no
     other buffer.
"""
import re
import sys

WORK = "/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w11b-expert-tap/work"
CONTEXT_CAPACITY = 196608   # window deck (pre-registered in PLAN.md)
PREFILL_CAPACITY = 4096
TAP_ROW = 8192
TAP_EXT = 1048576

def read(p):
    with open(p) as f:
        return f.read()

fails = []

# 1. no new global scratch in llm
base = read(f"{WORK}/base.llm.loom")
tap = read(f"{WORK}/llm.expert-tap.loom")
b_g = re.findall(r"buffer\.alloca<global>[^\n]*", base)
t_g = re.findall(r"buffer\.alloca<global>[^\n]*", tap)
if len(t_g) != len(b_g):
    fails.append(f"llm: buffer.alloca<global> count {len(b_g)} -> {len(t_g)} (trap 52)")
else:
    print(f"OK llm: buffer.alloca<global> count unchanged ({len(b_g)})")

# 2. storage: allocation count unchanged, slot 0 extended by TAP_EXT
b_s = read(f"{WORK}/base.storage.loom")
t_s = read(f"{WORK}/storage.expert-tap.loom")
b_n = b_s.count("func.call @allocation(")
t_n = t_s.count("func.call @allocation(")
if b_n != t_n:
    fails.append(f"storage: @allocation count {b_n} -> {t_n}")
else:
    print(f"OK storage: @allocation count unchanged ({b_n})")
if "%slot0_tap_total = scalar.addi %feedback_bytes, %tap_ext" not in t_s:
    fails.append("storage: slot-0 extension not found")
else:
    print(f"OK storage: slot-0 = feedback_bytes + {TAP_EXT}")

# 3. geometry
tail = max(CONTEXT_CAPACITY * 36864, PREFILL_CAPACITY * 4)
spans_max = -(-CONTEXT_CAPACITY // PREFILL_CAPACITY)
max_offset = tail + (spans_max - 1) * TAP_ROW + TAP_ROW
declared = tail + TAP_EXT
if max_offset > declared:
    fails.append(f"geometry: max tap offset {max_offset} > declared slot-0 {declared}")
else:
    print(f"OK geometry: tail={tail}, spans_max={spans_max}, max_offset={max_offset} <= declared={declared} (margin {declared - max_offset} B)")

# 4. tap launch sites pass %features
sites = re.findall(r"kernel\.launch @g_ink_expert_tap\[%c1\]\(([^)]*)\)", tap)
if len(sites) != 48:
    fails.append(f"llm: {len(sites)} tap launch sites, expected 48")
else:
    bad = [s for s in sites if not s.endswith("%ids, %tap_tail, %features")]
    if bad:
        fails.append(f"llm: {len(bad)} tap launches not passing %features, e.g. {bad[0]}")
    else:
        print("OK llm: 48 tap launch sites, all dump to %features (slot 0)")

if fails:
    for f in fails:
        print("FAIL-CLOSED:", f)
    sys.exit(1)
print("trap52_check: PASS")