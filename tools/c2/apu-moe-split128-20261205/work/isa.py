#!/usr/bin/env python3
"""isa.py LISTING.lst [...] — opcode histogram of llvm-objdump -d output.
Buckets: MMA (mfma/wmma), VALU (v_*), SALU (s_*), global_* / buffer_* memory,
ds_* (LDS), other.  Prints the MMA mnemonic breakdown too.
"""
import re, sys, collections
INSN = re.compile(r'^\t?([a-zA-Z][\w.]*)\s')
def hist(p):
    ops = collections.Counter()
    for ln in open(p, errors="replace"):
        if ln.startswith((' ', 'D', '0', '\n')) and not ln.startswith('\t'):
            continue
        m = INSN.match(ln)
        if m: ops[m.group(1)] += 1
    return ops
def cls(o):
    if re.search(r'mfma|wmma|smfmac', o): return 'MMA'
    if o.startswith('v_'): return 'VALU'
    if o.startswith('s_'): return 'SALU'
    if o.startswith('global_'): return 'global_mem'
    if o.startswith('buffer_'): return 'buffer_mem'
    if o.startswith('ds_'): return 'LDS_ds'
    return 'other'
for p in sys.argv[1:]:
    o = hist(p); c = collections.Counter()
    for k, v in o.items(): c[cls(k)] += v
    print(f"{p}\ttotal={sum(o.values())}\t" +
          " ".join(f"{k}={c.get(k,0)}" for k in ['MMA','VALU','SALU','global_mem','buffer_mem','LDS_ds','other']))
    mmas = {k: v for k, v in o.items() if cls(k) == 'MMA'}
    print("    mma: " + (", ".join(f"{k}:{v}" for k, v in sorted(mmas.items(), key=lambda x: -x[1])[:6]) or "none"))
