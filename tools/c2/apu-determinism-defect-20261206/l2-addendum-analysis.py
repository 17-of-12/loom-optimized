#!/usr/bin/env python3
"""CPU-only discriminating analysis of the 2026-12-07 L2 records.

Question: at 180k (and 32k for context), is arm A's cross-rep variation a
tie-break (near-identical reasoning prefixes, divergent later) or an early
path divergence (different reasoning from the start)? And is arm B flat?

Reads the committed records.jsonl from the L2 window; sends nothing.
"""
import json, hashlib, sys, difflib

REC = "/home/user/projects/loom-optimized/tools/c2/apu-rebase-l2-20261207/data/records.jsonl"

rows = {}
with open(REC) as f:
    for line in f:
        r = json.loads(line)
        if r.get("rec") != "graded":
            continue
        rows[(r["arm"], r["depth"], r["key"], r["rep"])] = r

def show(arm, depth, key):
    print(f"\n=== arm {arm} @ {depth} key={key} ===")
    reps = [rows.get((arm, depth, key, i)) for i in (1, 2, 3)]
    for i, r in enumerate(reps, 1):
        if r is None:
            print(f" rep{i}: MISSING")
            continue
        c, rc = r.get("content") or "", r.get("reasoning") or ""
        u = r.get("usage_raw", {})
        print(f" rep{i}: finish={r['finish_reason']:<7} completion_tokens={u.get('completion_tokens')}"
              f" cached={u.get('prompt_tokens_details',{}).get('cached_tokens')}"
              f" len(reasoning)={len(rc)} len(content)={len(c)}")
        print(f"       sha(reasoning[:512])={hashlib.sha256(rc[:512].encode()).hexdigest()[:16]}"
              f" sha(content[:512])={hashlib.sha256(c[:512].encode()).hexdigest()[:16]}")
        print(f"       reasoning[:180]={rc[:180]!r}")
        print(f"       content[:120]={c[:120]!r}")
    # pairwise reasoning prefix comparison
    for a_i in range(3):
        for b_i in range(a_i + 1, 3):
            ra, rb = reps[a_i], reps[b_i]
            if not ra or not rb:
                continue
            xa, xb = ra.get("reasoning") or "", rb.get("reasoning") or ""
            # first difference position
            n = min(len(xa), len(xb))
            fd = next((i for i in range(n) if xa[i] != xb[i]), None)
            print(f" rep{a_i+1} vs rep{b_i+1}: first reasoning char diff at {fd}"
                  f" (len {len(xa)} vs {len(xb)})")
            if fd is not None:
                lo = max(0, fd - 60)
                print(f"    A: ...{xa[lo:fd+60]!r}")
                print(f"    B: ...{xb[lo:fd+60]!r}")

for arm in ("A", "B"):
    for depth in ("180k", "32k", "2k"):
        for key in ("n", "a"):
            show(arm, depth, key)

# Aggregate: which cells have non-identical reasoning across reps, per arm?
print("\n=== summary: cells where the 3 reps' reasoning texts are not all identical ===")
cells = {}
for (arm, depth, key, rep), r in rows.items():
    cells.setdefault((arm, depth, key), {})[rep] = r
for (arm, depth, key), reps in sorted(cells.items()):
    texts = [(reps[i].get("reasoning") or "") for i in sorted(reps) if i in reps]
    toks = [reps[i].get("usage_raw", {}).get("completion_tokens") for i in sorted(reps) if i in reps]
    if len(set(texts)) > 1:
        fd_positions = []
        for a_i in range(len(texts)):
            for b_i in range(a_i + 1, len(texts)):
                xa, xb = texts[a_i], texts[b_i]
                n = min(len(xa), len(xb))
                fd = next((i for i in range(n) if xa[i] != xb[i]), None)
                fd_positions.append(fd if fd is not None else "prefix-equal")
        print(f" {arm} {depth} {key}: completion_tokens={toks} first-diff={fd_positions}")
