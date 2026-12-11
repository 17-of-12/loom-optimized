#!/usr/bin/env python3
"""pool_bound.py DECK PROGRAM [--kernel NAME] [--draft-bytes N] [--memory-bytes S]

Job A step 2 — re-derive the %pool_arg bound from the deck instead of copying the number
out of a TARGET/059, then check every assume in the program against it.

Rule (measured on five registration-only cells, tools/c2/apu-bench-20261210 Part A):

    pool = floor(pool_budget_bytes / bytes_per_pool_index)
    bytes_per_pool_index = plane_bytes + draft_plane_bytes          (NOT %block_bytes)

  * pool_budget_bytes comes from the deck / the unit's --memory_bytes (64gib = 2^36);
  * plane_bytes comes from the PROGRAM itself: the constants inside the kernel body that
    declares the assume (%pos_bytes x the plane count, cross-checked against %page_bytes);
  * draft_plane_bytes comes from --draft-bytes (default 2048 x 2 draft planes = 4096, the
    draft cache that the d3 deck's draft_depth 3 adds — see the Part A ledger).

For every distinct assume bound the script prints whether it covers the derived pool;
an assume whose upper bound is below it is exactly the TARGET/059 shape ("requires range
[16, 4194304] but known facts prove range [5315552, 5315552]").
"""
import argparse
import json
import os
import re
import sys

UNITS = {"kib": 1024, "mib": 1024 ** 2, "gib": 1024 ** 3, "tib": 1024 ** 4}
MEM = re.compile(r"^(\d+)\s*(kib|mib|gib|tib)$", re.I)
KIND = re.compile(r'^\s*(?:func\.def|kernel\.def|func\.decl|kernel\.decl)\b'
                  r'(?:\s*export\("(?P<exp>[^"]+)"\))?\s*(?:@?(?P<name>[A-Za-z0-9_.]+))?')
CONST = re.compile(r"^\s*%(?P<n>[A-Za-z0-9_]+)\s*=\s*(?:index|scalar)\.constant\s+"
                   r"(?P<v>\d+)\s*:\s*(?:offset|index)\s*$")
ASSUME = re.compile(r"^\s*(?:%(?P<dst>[A-Za-z0-9_]+)\s*=\s*)?"
                    r"(?:index|scalar|vector)\.assume\s+(?P<src>%[A-Za-z0-9_]+)"
                    r"(?:\s*\([^)]*\))?\s*\[(?P<cons>[^\]]*)\]")
RANGE = re.compile(r"range\(\s*%(?P<idx>[A-Za-z0-9_]+)\s*,\s*(?P<lo>-?\d+)\s*,\s*(?P<hi>-?\d+)\s*\)")


def per_definition(path):
    """{kernel_name: {'line': n, 'consts': {...}, 'pool_arg': [(lo,hi), ...]}}"""
    out, cur = {}, None
    with open(path, "r", errors="replace") as fh:
        for ln, line in enumerate(fh, 1):
            k = KIND.match(line)
            if k and (k.group("name") or k.group("exp")):
                name = k.group("exp") or k.group("name")
                cur = out.setdefault(name, {"line": ln, "consts": {}, "pool_arg": []})
                continue
            if cur is None:
                continue
            c = CONST.match(line)
            if c and c.group("n") not in cur["consts"]:
                cur["consts"][c.group("n")] = int(c.group("v"))
            a = ASSUME.match(line)
            if a:
                for r in RANGE.finditer(a.group("cons")):
                    if r.group("idx") == "pool_arg":
                        cur["pool_arg"].append((int(r.group("lo")), int(r.group("hi"))))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deck")
    ap.add_argument("program")
    ap.add_argument("--kernel", default=None,
                    help="kernel whose constants define the geometry "
                         "(default: the first kernel that assumes on %%pool_arg)")
    ap.add_argument("--draft-bytes", type=int, default=2048 * 2,
                    help="bytes the deck's draft cache costs per pool index (default 2048x2)")
    ap.add_argument("--planes", type=int, default=None,
                    help="KV plane count; default page_bytes//pos_bytes when that divides")
    ap.add_argument("--plane-bytes", type=int, default=None,
                    help="override plane_bytes outright")
    ap.add_argument("--ledger", default=None,
                    help="Part A ledger (records/partA-divisor.json) to cross-check the pool "
                         "the SDK actually materialized for this deck+budget")
    ap.add_argument("--memory-bytes", default=None,
                    help="override the budget (e.g. 32gib); default: deck option else 64gib")
    a = ap.parse_args()

    d = json.load(open(a.deck))
    mem = a.memory_bytes or (d.get("definition", {}).get("options", {}) or {}).get("memory_bytes") \
        or "64gib"
    m = MEM.match(mem)
    budget = int(m.group(1)) * UNITS[m.group(2).lower()]
    dfn = d.get("definition", {})
    print(f"deck            {a.deck}")
    print(f"  name          {d.get('name')}")
    print(f"  rows {dfn.get('rows')}  context_capacity {dfn.get('context_capacity')}  "
          f"prefill_capacity {dfn.get('prefill_capacity')}  draft_depth {dfn.get('draft_depth')}")
    print(f"  memory_bytes  {mem} = {budget} bytes  ({m.group(1)} {m.group(2)} "
          f"= {int(m.group(1))} x 1024^{list(UNITS).index(m.group(2).lower())+1})")
    print(f"program         {a.program}")

    defs = per_definition(a.program)
    name = a.kernel or next((k for k, v in defs.items() if v["pool_arg"]), None)
    if name is None:
        sys.exit(f"pool_bound: no kernel with a %pool_arg assume in {a.program}")
    k = defs[name]
    pos = k["consts"].get("pos_bytes", k["consts"].get("position_bytes"))
    page = k["consts"].get("page_bytes")
    print(f"kernel          {name} (line {k['line']})")
    print(f"  constants     pos_bytes/position_bytes={pos} page_bytes={page} "
          f"block_bytes={k['consts'].get('block_bytes')}")
    print(f"  pool_arg assumes in this kernel: "
          + ", ".join(f"[{lo},{hi}]" for lo, hi in k["pool_arg"]))
    if pos is None:
        sys.exit(f"pool_bound: kernel {name} declares no %pos_bytes/%position_bytes constant; "
                 "pass --kernel for a kernel that does")
    if a.plane_bytes is not None:
        planes, plane_bytes, src = a.planes, a.plane_bytes, "--plane-bytes"
    else:
        planes = a.planes or (page // pos if page and page % pos == 0 else None)
        if planes is None:
            sys.exit(f"pool_bound: cannot infer the plane count for {name} "
                     f"(pos_bytes={pos}, page_bytes={page}); pass --planes or --plane-bytes")
        plane_bytes, src = pos * planes, f"{pos} x {planes} planes"
    relation = "page_bytes == plane_bytes" if page == plane_bytes else \
        f"page_bytes={page} is {page // pos if page and page % pos == 0 else '?'} positions " \
        f"while the pool is indexed per position over {planes} planes"
    print(f"  plane_bytes   {src} = {plane_bytes}  (%page_bytes={page}, "
          f"%block_bytes={k['consts'].get('block_bytes')}; {relation})")
    print(f"  draft         {a.draft_bytes} bytes (the deck's draft cache, draft_depth "
          f"{dfn.get('draft_depth')})")
    divisor = plane_bytes + a.draft_bytes
    pool = budget // divisor
    exact = pool * divisor
    print(f"  DIVISOR       bytes_per_pool_index = plane_bytes + draft_plane_bytes "
          f"= {plane_bytes} + {a.draft_bytes} = {divisor}")
    print(f"  POOL          floor({budget} / {divisor}) = {pool}  "
          f"(pool x divisor = {exact} = budget - {budget - exact})")

    # The SDK's own number, if we have the measurement for this (deck, budget).
    ledger_path = a.ledger
    if ledger_path is None:
        guess = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "..", "..", "apu-bench-20261210", "records", "partA-divisor.json")
        ledger_path = guess if os.path.exists(guess) else None
    proven = None
    if ledger_path:
        led = json.load(open(ledger_path))
        want_name = d.get("name") or os.path.splitext(os.path.basename(a.deck))[0]
        for c in led.get("cells", []):
            cell_deck = os.path.splitext(os.path.basename(c.get("deck", "")))[0]
            if c.get("memory_bytes") == mem and cell_deck in (os.path.basename(a.deck)
                                                              .replace(".json", ""), want_name):
                proven = c.get("proven_pool_arg")
                break
    if proven is not None:
        assert proven * divisor <= budget, "ledger pool x divisor exceeds the budget"
        print(f"  SDK-PROVEN    {proven}  ({proven} x {divisor} = {proven * divisor} "
              f"= budget - {budget - proven * divisor}; the materializer keeps that residual, "
              f"so the pool it materializes is {pool - proven} below the naive floor — "
              f"Part A records this residual as upstream's rounding)")
    else:
        print("  SDK-PROVEN    not available for this (deck, budget); using the naive floor")
    effective = proven if proven is not None else pool
    pool = effective

    hist = {}
    for v in defs.values():
        for b in v["pool_arg"]:
            hist[b] = hist.get(b, 0) + 1
    print(f"program-wide assume histogram: "
          + ", ".join(f"[{lo},{hi}]x{n}" for (lo, hi), n in sorted(hist.items())))
    for (lo, hi), n in sorted(hist.items()):
        ok = hi >= pool
        print(f"  [{lo},{hi}] x{n}: {'covers' if ok else 'BELOW the derived pool -> TARGET/059'}"
              f" ({'ok' if ok else f'{pool} > {hi}'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
