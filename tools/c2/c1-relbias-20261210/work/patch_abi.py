#!/usr/bin/env python3
"""C1 ABI fix: move the rel-bias slab off the read-only rel_bias weight table
onto a scratch buffer that the command programs allocate and that per-block
producer launches fill before the span-family attention kernels read it.

Transforms programs/variant.loom (in place; keeps variant-l1.loom as backup):

1. 7 span-family attention kernels: add launch param `%slab: buffer` after
   `%rel_bias: buffer`; the slab view now points at %slab[0] instead of
   %rel_bias[65536].
2. 2 producer kernels (g_ink_attn_rel_slab{,_log2}): 5th param renamed
   %rel_bias -> %slab; slab view now at offset 0.
3. @llm_advance and @llm_verify:
   - allocate %slab (t * 98304 bytes) next to %r_buf;
   - in each of the 48 layer blocks that launches the span family, insert one
     producer launch (log2 variant for the 8 qN blocks) immediately before the
     first span-family launch of the block;
   - append the %slab argument (+ its buffer type) to every span-family launch.

The flash2 / g16 attention kernels are untouched: they still compute the
in-loop bias dot from the rel_bias weight table.
"""
import re
import shutil
import sys

D = "/home/austinsr/wt/c1/tools/c2/c1-relbias-20261210"
PATH = f"{D}/programs/variant.loom"

ATTN = [
    "g_ink_attn_split",
    "g_ink_attn_split_span",
    "g_ink_attn_split_span_q1",
    "g_ink_attn_split_span_q2",
    "g_ink_attn_split_span_q4",
    "g_ink_attn_split_swa",
    "g_ink_attn_split_swa_span",
]
PRODUCERS = ["g_ink_attn_rel_slab", "g_ink_attn_rel_slab_log2"]
TARGETS = ATTN  # launch names to patch (all 7; 5 have live sites)

src = open(PATH).read()
lines = src.split("\n")
n0 = len(lines)
report = []

# ---------------------------------------------------------------- Part 1a
# kernel launch signatures
for i, l in enumerate(lines):
    if not l.startswith("} launch("):
        continue
    if "%rel_bias: buffer" not in l:
        continue
    # find which kernel this signature belongs to
    name = None
    for j in range(i, max(i - 80, 0), -1):
        m = re.search(r'kernel\.def export\("([a-z0-9_]+)"\)', lines[j])
        if m:
            name = m.group(1)
            break
    if name in ATTN:
        lines[i] = l.replace("%rel_bias: buffer", "%rel_bias: buffer, %slab: buffer", 1)
        report.append(f"sig {name}: + %slab: buffer")
    elif name in PRODUCERS:
        lines[i] = l.replace("%table: buffer, %rel_bias: buffer", "%table: buffer, %slab: buffer", 1)
        report.append(f"sig {name}: %rel_bias -> %slab")
    else:
        report.append(f"UNEXPECTED sig owner {name} at line {i + 1} - left alone")

# ---------------------------------------------------------------- Part 1b
# slab views + cslab_base constants
for i, l in enumerate(lines):
    if "buffer.view %rel_bias[%cslab_base]" in l:
        lines[i] = l.replace("buffer.view %rel_bias[%cslab_base]", "buffer.view %slab[%zero]")
    elif l.strip() == "%cslab_base = index.constant 65536 : offset":
        lines[i] = None  # delete

lines = [l for l in lines if l is not None]

# ---------------------------------------------------------------- Part 2
# command wiring
def cmd_range(name):
    for i, l in enumerate(lines):
        if re.match(rf"command\.def.*@{name}\(", l):
            start = i
            break
    else:
        raise SystemExit(f"command.def @{name} not found")
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("command.def "):
            return start, j
    return start, len(lines)

SLAB_ALLOC = [
    "  %slab_bytes = index.constant 98304 : offset",
    "  %slab_size = index.scale %t, %slab_bytes : index, offset -> offset",
    "  %slab = buffer.alloca<global> align(256) %slab_size : buffer",
]

for cname in ["llm_advance", "llm_verify"]:
    cs, ce = cmd_range(cname)
    seg = lines[cs:ce]

    # 2a. slab allocation after %r_buf allocation
    hit = [k for k, l in enumerate(seg)
           if l.strip() == "%r_buf = buffer.alloca<global> align(256) %r_size : buffer"]
    assert len(hit) == 1, (cname, "r_buf alloc", len(hit))
    ins = hit[0] + 1
    for k, t in enumerate(SLAB_ALLOC):
        seg.insert(ins + k, t)
    report.append(f"{cname}: slab alloc after r_buf")

    # 2b. blocks
    rb = [(k, m.group(1)) for k, l in enumerate(seg)
          if (m := re.search(r"(%rbias_\d+) = command\.parameter", l))]
    assert len(rb) == 48, (cname, "rbias blocks", len(rb))
    target_re = re.compile(
        r"kernel\.launch @(?:"
        r"g_ink_attn_split_span_q[124]"
        r"|g_ink_attn_split_swa_span"
        r"|g_ink_attn_split_swa"
        r"|g_ink_attn_split_span"
        r"|g_ink_attn_split"
        r")\["
    )
    qn_re = re.compile(r"kernel\.launch @g_ink_attn_split_span_q[124]\[")
    n_prod = 0
    for b in range(len(rb) - 1, -1, -1):  # reverse: splices keep earlier indices valid
        k0, var = rb[b]
        k1 = rb[b + 1][0] if b + 1 < len(rb) else len(seg)
        block = seg[k0:k1]
        tl = [i for i, l in enumerate(block) if target_re.search(l)]
        if not tl:
            continue
        assert not (target_re.search(block[0]) or False)
        has_qn = any(qn_re.search(block[i]) for i in tl)
        prod = "g_ink_attn_rel_slab_log2" if has_qn else "g_ink_attn_rel_slab"
        first = tl[0]
        ind = block[first][: len(block[first]) - len(block[first].lstrip())]
        prod_line = (
            f"{ind}kernel.launch @{prod}[%t]"
            f"(%t, %info, %r_buf, {var}, %slab) : [index]"
            f"(index, buffer, buffer, view<65536xi8>, buffer)"
        )
        block.insert(first, prod_line)
        n_prod += 1
        # append %slab to every target launch in this block
        for i in tl:
            i += 1  # after insertion
            l = block[i]
            assert ") :" in l, (cname, b, l)
            l = l.replace(") :", ", %slab) :", 1)
            assert l.rstrip().endswith(")"), (cname, b, l)
            l = l.rstrip()[:-1] + ", buffer)"
            block[i] = l
        seg[k0:k1] = block

    lines[cs:ce] = seg
    report.append(f"{cname}: {n_prod} producer launches, target sites patched")

out = [l for l in lines if l is not None]
import os
if not os.path.exists(f"{D}/programs/variant-l1.loom"):
    shutil.copyfile(PATH, f"{D}/programs/variant-l1.loom")
open(PATH, "w").write("\n".join(out))
print(f"lines {n0} -> {len(out)} (+{len(out) - n0})")
for r in report:
    print(" ", r)
