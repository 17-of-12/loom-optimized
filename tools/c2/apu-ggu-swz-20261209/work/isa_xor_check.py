#!/usr/bin/env python3
"""isa_xor_check.py LISTING.isa — for every ds_load_b128 / ds_store_b128 in the
disassembly, trace the vaddr register backwards (bounded depth) and report
whether the address carries an XOR (v_xor_b32) or a folded XOR form, and which
immediate/register it XORs with. Also reports the mask producers (andi with 7).

Usage: python3 isa_xor_check.py LISTING.isa
"""
import re
import sys
from collections import defaultdict

def parse(path):
    insns = []          # (addr, mnemonic, operands)
    for ln in open(path, errors="replace"):
        ln = ln.rstrip("\n")
        addr = None
        if "//" in ln:
            code, cmt = ln.split("//", 1)
            m = re.match(r'\s*([0-9A-F]+):', cmt.strip())
            if m:
                addr = m.group(1)
        else:
            code = ln
        m = re.match(r'^\s*\.?([a-z_][a-z0-9_.]*)\s+(.*)$', code)
        if not m:
            continue
        insns.append((addr or "", m.group(1), m.group(2).strip()))
    return insns


def defs_of(mn, ops):
    """destination register list for an instruction"""
    if mn.startswith("ds_"):
        return []
    if mn.startswith(("v_", "s_")):
        head = ops.split(",")[0].strip().split("[")[0].strip()
        return [head]
    return []


def main():
    insns = parse(sys.argv[1])
    # last def of each register before index i: build map reg -> list of (idx, mn, ops)
    defidx = defaultdict(list)
    for i, (addr, mn, ops) in enumerate(insns):
        for d in defs_of(mn, ops):
            d = d.split(":")[0].strip()
            defidx[d].append(i)
    import bisect

    def last_def(reg, i):
        lst = defidx.get(reg)
        if not lst:
            return None
        p = bisect.bisect_left(lst, i)
        if p == 0:
            return None
        return lst[p - 1]

    def trace(reg, i, depth=0, visited=()):
        """returns (has_xor, desc) for how reg's value was formed at insn i.
        visited = def-indices already expanded in this chain (in-place register
        rewrites mean the same reg can legitimately appear several times)."""
        if depth > 12:
            return (False, "depth")
        j = last_def(reg, i)
        if j is None:
            return (False, "undef/input")
        if j in visited:
            return (False, "cycle")
        visited = visited + (j,)
        addr, mn, ops = insns[j]
        if mn in ("v_xor_b32_e32", "v_xor_b32_e64", "v_xor_b32", "v_bcnde", "v_bcnde_b32"):
            return (True, "%s %s @%s" % (mn, ops, addr))
        if mn.startswith("v_and_b32") and re.search(r',\s*7\b', ops):
            # mask producer (r & 7): the swizzle's mask; not itself an XOR
            return (False, "mask(and7) %s @%s" % (ops, addr))
        parts = [p.strip() for p in ops.split(",")]
        sources = parts[1:] if len(parts) > 1 else []   # parts[0] is the destination
        results = []
        masks = []
        for o in sources:
            for o2 in re.findall(r'[vs]\d+(?::\d+)?', o):
                hx, d = trace(o2.split(":")[0], j, depth + 1, visited)
                if hx:
                    results.append("%s<-%s" % (o2, d))
                elif d.startswith("mask(and7)"):
                    masks.append("%s<-%s" % (o2, d))
        if results:
            return (True, "%s %s @%s via %s" % (mn, ops, addr, "; ".join(results[:2])))
        if masks:
            return ("mask", "%s %s @%s via %s (k=0 path: phys=mask, no XOR needed)" % (mn, ops, addr, "; ".join(masks[:2])))
        return (False, "%s %s @%s" % (mn, ops, addr))

    n = 0
    xor_n = 0
    mask_n = 0
    rows = []
    for i, (addr, mn, ops) in enumerate(insns):
        if mn not in ("ds_load_b128", "ds_store_b128"):
            continue
        n += 1
        # vaddr operand: for ds_load_b128 v[x:y], vN [offset:X] -> vaddr is the vN
        m = re.search(r'ds_(?:load|store)_b128\s+(?:v\[[\d:]+\]|v\d+)\s*,\s*(v\d+)(?::v\d+)?(?:\s+offset:(\d+))?', ops)
        # more robust: take the LAST bare vN before optional offset
        toks = ops.replace("[", " [").split()
        vaddr = None
        off = None
        for t_i, t in enumerate(toks):
            if re.fullmatch(r'v\d+', t):
                vaddr = t
            mm = re.fullmatch(r'offset:(\d+)', t)
            if mm:
                off = int(mm.group(1))
        # the vaddr register is the one that is not the data dest/src vector:
        # ds_load: v[dst], vaddr [offset]; ds_store: vaddr, v[src]
        cand = re.findall(r'(?<![\w:])(v\d+)(?![\w:])', ops)
        if mn == "ds_load_b128":
            vaddr = cand[-1] if cand else None
        else:
            vaddr = cand[0] if cand else None
        hx, desc = trace(vaddr, i) if vaddr else (False, "no vaddr parsed")
        if hx is True:
            xor_n += 1
        elif hx == "mask":
            mask_n += 1
        rows.append((addr, mn, ops.strip(), "XOR" if hx is True else ("MASK" if hx == "mask" else "NO-XOR"), desc[:130]))
    print("ds_load_b128 + ds_store_b128: %d, xor-derived vaddr: %d, mask-only (k=0): %d" % (n, xor_n, mask_n))
    for r in rows:
        print("%-10s %-14s %-46s %-7s %s" % r)
    # mask producers
    print("\nAND-7 (mask) producers:")
    for i, (addr, mn, ops) in enumerate(insns):
        if mn.startswith("v_and_b32") and re.search(r',\s*7\b', ops):
            print("  %s %s" % (addr, ops))


if __name__ == "__main__":
    main()
