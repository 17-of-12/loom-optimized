#!/usr/bin/env python3
"""Launch census for the MoE route pair. For each launch site of
g_ink_moe_topk / g_ink_moe_topk_lv / g_moe_bucket_split128i, walk upward
through the `scf.if %gemm` guard chain and record, for each enclosing
guard, whether the site is in its then- or else-branch. A site in the
else-branch of a gemm guard is live only for the decode path (t<64);
in the then-branch, live only for the gemm path (t>=64).
Deterministic; reads the APU program only."""
import json, re, collections

P = "/home/user/projects/inkling/tmp/reproduce/apu/llm.loom"
TARGETS = ["g_ink_moe_topk", "g_ink_moe_topk_lv", "g_moe_bucket_split128i"]
lines = open(P).read().splitlines()

def enclosing(cand, i):
    """cand = line index of `scf.if %gemm {`, i = site line index (exclusive end).
    Returns 'then' | 'else' | None (if closed before the site)."""
    acc = 1
    in_else = False
    for k in range(cand + 1, i):
        s = lines[k].strip()
        if s.startswith("} else {") and acc == 1:
            in_else = True
            continue
        acc += lines[k].count("{") - lines[k].count("}")
        if acc <= 0:
            return None
    return "else" if in_else else "then"

def guard_chain(i):
    out = []
    line = i
    while line > 0:
        cand = None
        for j in range(line - 1, -1, -1):
            s = lines[j].strip()
            if s == "scf.if %gemm {":
                cand = j
                break
            if s.startswith("command") or s.startswith("kernel.def"):
                return out
        if cand is None:
            return out
        b = enclosing(cand, i)
        line = cand
        if b is not None:
            out.append((cand + 1, b))
    return out

sites = []
for i, ln in enumerate(lines):
    m = re.match(r'\s*kernel\.launch @(\w+)\[', ln)
    if m and m.group(1) in TARGETS:
        sites.append((m.group(1), i))

byk = collections.defaultdict(collections.Counter)
rows = []
for k, i in sites:
    chain = guard_chain(i)
    key = " > ".join(f"L{l}({b})" for l, b in reversed(chain)) or "(no gemm guard)"
    byk[k][key] += 1
    rows.append({"kernel": k, "line": i + 1, "chain": key})

out = {}
for k in TARGETS:
    out[k] = {"total_sites": sum(byk[k].values()), "by_chain": dict(byk[k])}
json.dump(out, open("launch-census.json", "w"), indent=1)
json.dump(rows, open("launch-sites.json", "w"), indent=0)
for k in TARGETS:
    print(k, out[k]["total_sites"])
    for key, c in sorted(out[k]["by_chain"].items()):
        print("   ", c, key)
