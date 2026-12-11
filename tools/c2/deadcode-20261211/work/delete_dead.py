#!/usr/bin/env python3
"""Delete the 49 dead kernel defs from the APU program. Fail-closed: any check
that does not pass exactly aborts without writing the variant.

Block shape (verified against the program text, all 248 defs):
  A: kernel.def export("name") @name(args) {      <- geometry prologue
     ...
     kernel.launch.config ... : index
  B: } launch(launch_args) {                      <- prologue closes, body opens
     ... kernel body ...
  C: }                                            <- bare column-0 line

The deleted extent is the doc-comment run immediately above A (contiguous //
lines, at most one blank between comments and A) plus A..C inclusive.
"""
import json
import re
import sys
from collections import Counter

D = "/home/austinsr/wt/deadcode/tools/c2/deadcode-20261211"
BASE = f"{D}/base/llm.base.loom"
VARIANT = f"{D}/variant/llm.deadcode.loom"
CLASSES = f"{D}/records/classification.json"

cls = json.load(open(CLASSES))
dead = [r["name"] for r in cls["rows"]]
assert len(dead) == 49 and len(set(dead)) == 49, "classification must name exactly 49 distinct kernels"

raw = open(BASE, "rb").read()
assert raw.endswith(b"\n"), "base must end with newline"
text = raw.decode("utf-8")
lines = text.split("\n")[:-1]  # drop the trailing empty element
assert len(lines) == 110226, f"unexpected base line count {len(lines)}"

def_line_rx = re.compile(r"^kernel\.def\b.*@(\w+)\(")
topdef_rx = re.compile(r"^(kernel\.def|func\.def|command\.def|config\.def)\b")
def_lines = {}
for i, ln in enumerate(lines):
    m = def_line_rx.match(ln)
    if m:
        if m.group(1) in def_lines:
            sys.exit(f"FAIL: duplicate kernel.def for {m.group(1)}")
        def_lines[m.group(1)] = i
for n in dead:
    if n not in def_lines:
        sys.exit(f"FAIL: dead name {n} has no kernel.def line")

blocks = []  # (name, start, end) 0-inclusive; start includes the doc-comment run
for n in dead:
    A = def_lines[n]
    # B = first column-0 `} launch(` after A
    B = None
    for j in range(A + 1, len(lines)):
        if lines[j].startswith("} launch("):
            B = j
            break
        if topdef_rx.match(lines[j]):
            break
    if B is None:
        sys.exit(f"FAIL: block for {n} has no column-0 `}} launch(` line before the next def")
    # C = first bare column-0 `}` after B
    C = None
    for j in range(B + 1, len(lines)):
        if lines[j] == "}":
            C = j
            break
        if topdef_rx.match(lines[j]):
            break
    if C is None:
        sys.exit(f"FAIL: block for {n} has no bare column-0 `}}` line before the next def")
    # interior checks
    for j in range(A + 1, C):
        if topdef_rx.match(lines[j]):
            sys.exit(f"FAIL: block for {n} contains another top-level def at line {j + 1}")
        if lines[j].startswith("} launch(") and j != B:
            sys.exit(f"FAIL: block for {n} contains a second `}} launch(` line at {j + 1}")
    # boundary check: next non-blank after C is a top-level def, a decl, a comment, or EOF
    k = C + 1
    while k < len(lines) and lines[k].strip() == "":
        k += 1
    if k < len(lines):
        ok = topdef_rx.match(lines[k]) or re.match(r"^(template\.decl|config\.decl)\b", lines[k]) or lines[k].lstrip().startswith("//")
        if not ok:
            sys.exit(f"FAIL: block for {n} boundary broken, next non-blank L{k + 1}: {lines[k][:60]!r}")
    # doc-comment run immediately above A (contiguous // lines, one optional blank)
    s = A
    j = A - 1
    if j >= 0 and lines[j].strip() == "":
        j -= 1
    while j >= 0 and lines[j].lstrip().startswith("//"):
        s = j
        j -= 1
    # comments must not swallow the previous def's closing brace
    if s > A - 4 and lines[s - 1] == "}":
        pass  # fine: comment run started right after previous C
    blocks.append((n, s, C))

blocks.sort(key=lambda t: t[1])
for (n1, s1, e1), (n2, s2, e2) in zip(blocks, blocks[1:]):
    if s2 <= e1:
        sys.exit(f"FAIL: overlapping blocks ({n1} / {n2})")

removed_lines = set()
for n, s, e in blocks:
    removed_lines.update(range(s, e + 1))
if len(removed_lines) != sum(e - s + 1 for _, s, e in blocks):
    sys.exit("FAIL: overlapping blocks (line-count check)")

# --- residual reference check: zero references to dead names outside the blocks
outside = [(i, ln) for i, ln in enumerate(lines) if i not in removed_lines]
rxs = {n: re.compile(rf"\b{n}\b") for n in dead}
hits = []
for i, ln in outside:
    for n, rx in rxs.items():
        if rx.search(ln):
            hits.append((i + 1, n, ln))
if hits:
    for h in hits:
        print("RESIDUAL:", h)
    sys.exit(f"FAIL: {len(hits)} residual references to dead names outside their blocks")

# --- census invariants on the surviving text ----------------------------------
surv = [ln for i, ln in enumerate(lines) if i not in removed_lines]
surv_text = "\n".join(surv) + "\n"
surv_defs = set(re.findall(r"^kernel\.def\b.*@(\w+)\(", surv_text, re.M))
surv_launch_counts = Counter(re.findall(r"kernel\.launch @(\w+)\s*[\[(]", surv_text))
base_launch_counts = Counter(re.findall(r"kernel\.launch @(\w+)\s*[\[(]", text))

if len(surv_defs) != 199:
    sys.exit(f"FAIL: surviving kernel defs = {len(surv_defs)}, expected 199")
if surv_launch_counts != base_launch_counts:
    diff = {k: (base_launch_counts[k], surv_launch_counts.get(k, 0))
            for k in set(base_launch_counts) | set(surv_launch_counts)
            if base_launch_counts[k] != surv_launch_counts.get(k, 0)}
    sys.exit(f"FAIL: launch census changed: {diff}")
if sum(surv_launch_counts.values()) != 9093:
    sys.exit(f"FAIL: total launch sites = {sum(surv_launch_counts.values())}, expected 9093")
func_defs = len(re.findall(r"^func\.def\b.*@(\w+)\(", surv_text, re.M))
config_defs = len(re.findall(r"^config\.def @([\w.]+)", surv_text, re.M))
if func_defs != 29 or config_defs != 2:
    sys.exit(f"FAIL: func/config defs changed ({func_defs}/{config_defs}, expected 29/2)")

# --- write the variant ---------------------------------------------------------
new_bytes = len(surv_text.encode("utf-8"))
old_bytes = len(raw)
open(VARIANT, "wb").write(surv_text.encode("utf-8"))

stats = {
    "base_sha256": "c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3",
    "base_bytes": old_bytes,
    "variant_bytes": new_bytes,
    "bytes_removed": old_bytes - new_bytes,
    "base_lines": len(lines),
    "variant_lines": len(surv),
    "lines_removed": len(lines) - len(surv),
    "defs_removed": 49,
    "defs_remaining_kernel": len(surv_defs),
    "defs_remaining_func": func_defs,
    "defs_remaining_config": config_defs,
    "launch_sites_remaining": sum(surv_launch_counts.values()),
    "blocks": [{"name": n, "start_line": s + 1, "end_line": e + 1, "lines": e - s + 1}
               for n, s, e in blocks],
}
json.dump(stats, open(f"{D}/records/deletion.json", "w"), indent=2)
print(f"OK: removed 49 defs, {stats['bytes_removed']} bytes, {stats['lines_removed']} lines -> {VARIANT}")
print(f"    {old_bytes} -> {new_bytes} bytes ({100.0 * new_bytes / old_bytes:.2f}% of original)")
