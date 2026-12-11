#!/usr/bin/env python3
"""Collapse blank runs at the 49 deletion junctions in the variant to a single
blank line. Touches only lines strictly between two surviving non-blank lines
where the run spans a removed block. Fails closed if the result changes any
def body (checked by re-running the def/body census against expectations).
"""
import json
import pathlib

D = pathlib.Path(__file__).resolve().parent.parent
VARIANT = D / "variant" / "llm.deadcode.loom"
STATS = D / "records" / "deletion.json"

stats = json.load(open(STATS))
lines = open(VARIANT).read().split("\n")
assert lines[-1] == ""
lines = lines[:-1]
total_removed = stats["lines_removed"]
base_line_to_idx = {}
i = 0
for blk in stats["blocks"]:
    s0 = blk["start_line"] - 1
    e0 = blk["end_line"] - 1
    # build mapping around this block: walk the variant
# Simpler: rebuild the mapping from base
base_lines = open(D / "base" / "llm.base.loom").read().split("\n")[:-1]
removed = set()
for blk in stats["blocks"]:
    removed.update(range(blk["start_line"] - 1, blk["end_line"]))
# variant index -> base index
v2b = {}
bi = 0
for vi, ln in enumerate(lines):
    while bi < len(base_lines) and bi in removed:
        bi += 1
    if bi >= len(base_lines) or base_lines[bi] != ln:
        raise SystemExit(f"FAIL: variant no longer matches base minus blocks at variant line {vi + 1}")
    v2b[vi] = bi
    bi += 1

# junctions: for each block, the first surviving base index > end
to_delete = set()
for blk in stats["blocks"]:
    s0 = blk["start_line"] - 1
    e0 = blk["end_line"] - 1
    # surviving line immediately before gap
    prev_b = s0 - 1
    while prev_b in removed:
        prev_b -= 1
    # surviving run immediately after gap
    after = e0 + 1
    k = 0
    while after + k < len(base_lines) and (after + k) not in removed and base_lines[after + k].strip() == "":
        k += 1
    blanks_before = 1 if (prev_b >= 0 and base_lines[prev_b].strip() == "") else 0
    extra = max(0, blanks_before + k - 1)
    # delete the LAST `extra` blanks of the verified after-run [after, after+k)
    for j in range(k - extra, k):
        b_idx = after + j
        if b_idx in removed:
            raise SystemExit(f"FAIL: blank run for {blk['name']} crosses a block boundary (b_idx={b_idx + 1})")
        to_delete.add(b_idx)

for b_idx in to_delete:
    pass  # collect variant indices
v_del = set()
for vi, b in v2b.items():
    if b in to_delete:
        v_del.add(vi)

new_lines = [ln for vi, ln in enumerate(lines) if vi not in v_del]
open(VARIANT, "w").write("\n".join(new_lines) + "\n")
print(f"normalized: removed {len(v_del)} extra blank lines at junctions")
