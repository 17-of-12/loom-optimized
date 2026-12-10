#!/usr/bin/env python3
"""vaddr_chains.py — for every in-loop ds_/global_ memory op, trace the def
chain of its vaddr register and print it, marking (a) in-loop nodes,
(b) nodes that read the loop counter s28/s31, (c) nodes that are in-loop
memory loads (fresh data). This answers directly: does the base kernel
recompute addresses per K-step, and if so, from what?"""
import re, collections, bisect

ISA = 'work/base.isa'
LO, HI = 0x1368, 0x1BA4
TBL = ('/home/austinsr/rocjitsu-venus/src/rocm-systems/emulation/rocjitsu/'
       'lib/rocjitsu/src/rocjitsu/isa/arch/amdgpu/generated/rdna3_5/'
       'test_encodings.h')
pat = collections.defaultdict(list)
for ln in open(TBL):
    m = re.search(r'\{"([a-z0-9_]+)", \{(0x[0-9A-F]+)U, (0x[0-9A-F]+)U\}\}', ln)
    if m:
        pat[m.group(1)].append(int(m.group(2), 16))

def regs_in(ops):
    return re.findall(r'\b((?:v|s)(?:\d+|\[\d+(?::\d+)?\]))(?![\w])', ops)
def expand(r):
    mm = re.match(r'(v|s)\[(\d+):(?:(\d+))?\]', r)
    if mm:
        a = int(mm.group(2)); b = int(mm.group(3)) if mm.group(3) else a
        return ['%s%d' % (mm.group(1), k) for k in range(a, b + 1)]
    return [r]

ins = []
for ln in open(ISA):
    m = re.search(r'// ([0-9A-F]+):', ln)
    if not m:
        continue
    addr = int(m.group(1), 16)
    code = ln.split('//')[0].strip()
    if code.startswith('.long'):
        w = int(code.split()[1], 16)
        hits = sorted({mn for mn, ps in pat.items()
                       for p in ps if (p >> 16) == (w >> 16)})
        ins.append(dict(addr=addr, code=code, word=w, long=True,
                        ops='<undecoded>', mn=hits[0] if len(hits) == 1 else '??'))
        continue
    toks = code.split(None, 1)
    ins.append(dict(addr=addr, code=code, long=False,
                    mn=toks[0].lstrip('.'), ops=toks[1] if len(toks) > 1 else ''))
prev = None
for d in ins:
    if d['long'] and d['mn'] == 'v_pk_mul_f16':
        d['ops'] = '<undecoded>'
    if d['long'] and prev is not None and not prev['long'] \
            and prev['mn'] == 'v_pk_mul_f16' and d.get('word', 0) >> 24 == 0x1A:
        d['lit'] = True
    prev = d
insns = [d for d in ins if not d.get('lit')]

def dst_of(d):
    mn = d['mn']
    if d['ops'].startswith('<') or mn.startswith(
            ('ds_', 'global_', 'flat_', 'buffer_', 's_barrier', 's_waitcnt',
             's_branch', 's_cbranch', 's_endpgm', 's_delay_alu', 's_nop',
             's_setprio')) or 'branch' in mn:
        return []
    head = d['ops'].split(',')[0].strip()
    out = []
    for r in regs_in(head):
        out += expand(r)
    return out
def srcs_of(d):
    if d['ops'].startswith('<'):
        return []
    out = []
    for p in [p.strip() for p in d['ops'].split(',')][1:]:
        for r in regs_in(p):
            out += expand(r)
    return out
for i, d in enumerate(insns):
    d['i'] = i
    d['dst'] = dst_of(d)
    d['src'] = srcs_of(d)

defidx = collections.defaultdict(list)
for d in insns:
    for r in d['dst']:
        defidx[r].append(d['i'])
def last_def(reg, i):
    lst = defidx.get(reg)
    if not lst:
        return None
    p = bisect.bisect_left(lst, i)
    return lst[p - 1] if p > 0 else None

COUNTER = {'s28', 's31'}
def reads_counter(d):
    return any(s in COUNTER for s in d['src'])
def is_memload(d):
    return d['mn'].startswith(('global_load', 'flat_load', 'buffer_load',
                               's_load', 'image_load'))

# collect in-loop memory ops and their vaddr regs
memops = []
for d in insns:
    if not (LO <= d['addr'] <= HI):
        continue
    if d['mn'].startswith('ds_load'):
        vr = [expand(r)[0] for r in regs_in(d['ops'].split('offset:')[0])]
        if len(vr) >= 2:
            memops.append((d, vr[1], 'load'))
    elif d['mn'].startswith('ds_store'):
        vr = [expand(r)[0] for r in regs_in(d['ops'].split('offset:')[0])]
        if vr:
            memops.append((d, vr[0], 'store'))
    elif d['mn'].startswith('global_load') or d['mn'].startswith('global_store'):
        # vaddr is usually the last reg operand for global; find it
        vr = []
        for p in [p.strip() for p in d['ops'].split(',')]:
            for r in regs_in(p):
                vr += expand(r)
        # global_load vdst, vaddr[, off]; global_store vaddr, vdata
        if d['mn'].startswith('global_load') and len(vr) >= 2:
            memops.append((d, vr[-1], 'gload'))
        elif d['mn'].startswith('global_store') and vr:
            memops.append((d, vr[0], 'gstore'))

print('== in-loop memory ops: %d ==' % len(memops))
# group by vaddr reg
byreg = collections.defaultdict(list)
for d, vr, kind in memops:
    byreg[(vr, kind)].append(d)

for (vr, kind), ds in sorted(byreg.items(), key=lambda kv: -len(kv[1])):
    print('\n### vaddr %s (%s)  used by %d ops, e.g. %s'
          % (vr, kind, len(ds), ','.join('%X' % d['addr'] for d in ds[:4])))
    # trace chain from the first memop's program point
    d0 = ds[0]
    seen = set()
    chain = []
    stack = [(vr, d0['i'])]
    while stack:
        r, i = stack.pop()
        j = last_def(r, i)
        if j is None or j in seen:
            continue
        seen.add(j)
        dj = insns[j]
        tag = ''
        if LO <= dj['addr'] <= HI:
            tag += '[LOOP]'
        if reads_counter(dj):
            tag += '[CNT]'
        if is_memload(dj):
            tag += '[MEM]'
        chain.append((dj['addr'], dj['mn'], dj['ops'][:48], tag))
        for s in dj['src']:
            stack.append((s, j))
    for a, mn, ops, tag in sorted(chain):
        print('    %X %-24s %-48s %s' % (a, mn, ops, tag))
    nloop = sum(1 for c in chain if '[LOOP]' in c[3])
    ncnt = sum(1 for c in chain if '[CNT]' in c[3])
    nmem = sum(1 for c in chain if '[MEM]' in c[3])
    print('    -> chain: %d insns, %d in-loop, %d read-counter, %d are-mem-loads'
          % (len(chain), nloop, ncnt, nmem))