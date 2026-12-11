#!/usr/bin/env python3
"""loop_cone.py — classify every instruction of the base kernel's K-loop.

K-loop: [0x1368, 0x1BA4] (head s_cmp_lt_i32 s28,s24; back-branch s_branch).
Block A (lookahead-guarded, runs 35/36 iters): [0x1764, 0x187C].
Block B (MMA phase): [0x1898, 0x1B80] region.

Method:
  * parse ISA into (addr, mn, dst regs, src regs)
  * seed = vaddr operands of in-loop ds_load/ds_store
  * backward-trace last-def chains (bounded depth) -> LDS address cone
  * same for global_load/global_store address operands -> global cone
  * remaining in-loop vector ALU = data/dequant; report hoistability:
    an in-loop insn is loop-invariant iff no src reg is defined anywhere
    in the loop body and it is not a loop-counter consumer.
"""
import re, json, collections

# --- write-safety (tools/writesafety.py): no driver writes committed evidence --
import os as _ws_os, sys as _ws_sys
_ws_d = _ws_os.path.dirname(_ws_os.path.abspath(__file__))
while _ws_d != _ws_os.path.dirname(_ws_d) and not _ws_os.path.exists(
        _ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    _ws_d = _ws_os.path.dirname(_ws_d)
if not _ws_os.path.exists(_ws_os.path.join(_ws_d, "tools", "writesafety.py")):
    raise SystemExit("WRITESAFETY_MISSING: no tools/writesafety.py above %s" % _ws_d)
_ws_sys.path.insert(0, _ws_os.path.join(_ws_d, "tools"))
import writesafety
WS_WORK = writesafety.lane_work_for(__file__)
# -----------------------------------------------------------------------------
_WS_OUT = writesafety.resolve_out(_ws_os.path.join(_ws_os.getcwd(), 'work/cone.json'),
                                  what='loop cone', argv=_ws_sys.argv[1:],
                                  lane_work=WS_WORK)

ISA = 'work/base.isa'
LO, HI = 0x1368, 0x1BA4
BLKA_LO, BLKA_HI = 0x1764, 0x187C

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
        ins.append(dict(addr=addr, code=code, long=True))
        continue
    toks = code.split(None, 1)
    mn = toks[0].lstrip('.')
    ops = toks[1] if len(toks) > 1 else ''
    ins.append(dict(addr=addr, code=code, mn=mn, ops=ops, long=False))

# resolve the .long words needed for operand analysis (v_cmp/v_pack/v_mul_lo)
TBL = ('/home/austinsr/rocjitsu-venus/src/rocm-systems/emulation/rocjitsu/'
       'lib/rocjitsu/src/rocjitsu/isa/arch/amdgpu/generated/rdna3_5/test_encodings.h')
pat = collections.defaultdict(list)
for ln in open(TBL):
    m = re.search(r'\{"([a-z0-9_]+)", \{(0x[0-9A-F]+)U, (0x[0-9A-F]+)U\}\}', ln)
    if m:
        pat[m.group(1)].append(int(m.group(2), 16))
prev = None
for d in ins:
    if d['long']:
        w = int(d['code'].split()[1], 16)
        hi = w >> 16
        hits = sorted({mn for mn, ps in pat.items() for p in ps if (p >> 16) == hi})
        d['mn'] = hits[0] if len(hits) == 1 else None
        if d['mn'] == 'v_pk_mul_f16':
            d['long'] = False
            d['ops'] = '<v_pk_mul_f16, operands not decoded>'
        elif prev is not None and not prev['long'] and prev.get('mn') == 'v_pk_mul_f16' \
                and (w >> 24) == 0x1A:
            d['lit'] = True
        # unresolved v_cmp/v_pack/v_mul_lo: keep as instruction with unknown ops
        if not d.get('lit'):
            d['long'] = False
            d.setdefault('ops', '<undecoded>')
    prev = d

insns = [d for d in ins if not d.get('lit')]
for d in insns:
    d.setdefault('mn', '??')

# ---------- def/use ----------
def dst_of(d):
    mn = d['mn'] or '??'
    if mn.startswith('ds_') or mn.startswith(('global_', 's_barrier', 's_waitcnt',
            's_branch', 's_cbranch', 's_endpgm', 's_delay_alu', 's_nop', 's_setprio')):
        return []
    ops = d.get('ops', '')
    if ops.startswith('<') or ops == '<undecoded>':
        return []
    head = ops.split(',')[0].strip()
    out = []
    for r in regs_in(head):
        out += expand(r)
    return out

def srcs_of(d):
    ops = d.get('ops', '')
    if ops.startswith('<') or ops == '<undecoded>':
        return []
    parts = [p.strip() for p in ops.split(',')]
    out = []
    for p in parts[1:]:
        for r in regs_in(p):
            out += expand(r)
    return out

for i, d in enumerate(insns):
    d['i'] = i
    d['dst'] = dst_of(d)
    d['src'] = srcs_of(d)

byaddr = {d['addr']: d for d in insns}
defidx = collections.defaultdict(list)
for d in insns:
    for r in d['dst']:
        defidx[r].append(d['i'])
import bisect
def last_def(reg, i):
    lst = defidx.get(reg)
    if not lst:
        return None
    p = bisect.bisect_left(lst, i)
    if p == 0:
        return None
    return lst[p - 1]

# ---------- cones ----------
def cone(seed_addrs, depth=14):
    """seed_addrs: list of (insn_index, reg) to trace backwards."""
    seen = set()
    stack = list(seed_addrs)
    while stack:
        i, reg, d0 = stack.pop()
        if d0 > depth:
            continue
        j = last_def(reg, i)
        if j is None or j in seen:
            continue
        seen.add(j)
        dj = insns[j]
        for s in dj['src']:
            stack.append((j, s, d0 + 1))
    return seen

loop = [d for d in insns if LO <= d['addr'] <= HI]
loopidx = {d['i'] for d in loop}

# LDS vaddr seeds: in-loop ds instructions, vaddr operand
lds_seeds = []
gl_seeds = []
for d in loop:
    if (d['mn'] or '').startswith('ds_load'):
        # ds_load_b128 v[112:115], v18 offset:N  -> vaddr = 2nd operand
        vr = [r for r in regs_in(d['ops'].split('offset:')[0])]
        if len(vr) >= 2:
            lds_seeds.append((d['i'], expand(vr[1])[0], 0))
    elif (d['mn'] or '').startswith('ds_store'):
        # ds_store_b128 v9, v[28:31] offset:N    -> vaddr = 1st operand
        vr = [r for r in regs_in(d['ops'].split('offset:')[0])]
        if vr:
            lds_seeds.append((d['i'], expand(vr[0])[0], 0))
    if (d['mn'] or '').startswith(('global_load', 'global_store')):
        # addr operand: the v reg before the s[..] base
        parts = [p.strip() for p in d['ops'].split(',')]
        vr = []
        for p in parts[1:]:
            if p.startswith('s[') or re.match(r'^s\d', p):
                break
            vr += regs_in(p)
        if vr:
            gl_seeds.append((d['i'], expand(vr[0])[0], 0))

lds_cone = cone(lds_seeds)
gl_cone = cone(gl_seeds)
print('in-loop insns: %d (block A %d, block B+rest %d)'
      % (len(loop), sum(1 for d in loop if BLKA_LO <= d['addr'] <= BLKA_HI),
         sum(1 for d in loop if not (BLKA_LO <= d['addr'] <= BLKA_HI))))
print('LDS vaddr cone (in-loop insns feeding a ds vaddr): %d' % len(lds_cone & loopidx))
print('global addr cone (in-loop): %d' % len(gl_cone & loopidx))
print('LDS cone seeds: %d ds sites; global seeds: %d' % (len(lds_seeds), len(gl_seeds)))

# ---------- loop-invariance ----------
# a reg is loop-defined if any in-loop insn (anywhere in body) defines it
loop_defs = collections.defaultdict(set)
for d in loop:
    for r in d['dst']:
        loop_defs[r].add(d['addr'])
loop_scalar_defs = {r for r in loop_defs if r.startswith('s')}

def invariant(d):
    """True if every source is loop-invariant (not defined in body) and the
    insn itself does not depend on the loop counter chain."""
    for s in d['src']:
        if s in loop_defs:
            return False
    return True

# ---------- classification ----------
def classify(d):
    i = d['i']
    mn = d['mn'] or '??'
    if mn.startswith('v_wmma'):
        return 'MMA'
    if mn.startswith('ds_'):
        return 'LDS'
    if mn.startswith(('global_', 's_load_')):
        return 'global-mem'
    if mn.startswith('s_'):
        return 'scalar-ctl' if mn.startswith(('s_barrier', 's_waitcnt')) \
            or 'branch' in mn or mn in ('s_delay_alu', 's_nop') else 'scalar'
    if i in lds_cone:
        return 'addr-LDS'
    if i in gl_cone:
        return 'addr-global'
    if mn.startswith('v_mov'):
        return 'move'
    return 'data'

cls = collections.Counter()
inv = collections.Counter()
detail = collections.defaultdict(list)
for d in loop:
    c = classify(d)
    cls[c] += 1
    detail[c].append(d)
    if c.startswith('addr'):
        inv[(c, invariant(d))] += 1

print('\n== in-loop classification (static count; x36, block A x35) ==')
for c in ('MMA', 'LDS', 'global-mem', 'addr-LDS', 'addr-global', 'data', 'move',
          'scalar', 'scalar-ctl'):
    if cls[c]:
        print('  %-12s %4d' % (c, cls[c]))
print('\n== address instructions: loop-invariant? ==')
for (c, iv), n in sorted(inv.items()):
    print('  %-12s invariant=%-5s %4d' % (c, iv, n))

print('\n== addr-LDS instructions ==')
for d in sorted(detail['addr-LDS'], key=lambda x: x['addr']):
    print('  %X %-28s %-46s inv=%s' % (d['addr'], d['mn'], d['ops'][:46],
                                        invariant(d)))
print('\n== addr-global instructions ==')
for d in sorted(detail['addr-global'], key=lambda x: x['addr']):
    print('  %X %-28s %-46s inv=%s' % (d['addr'], d['mn'], d['ops'][:46],
                                        invariant(d)))
print('\n== data instructions (in-loop) ==')
for d in sorted(detail['data'], key=lambda x: x['addr']):
    print('  %X %-28s %s' % (d['addr'], d['mn'], d['ops'][:60]))

# distinct ds vaddr registers per iteration and their invariance
vaddr_regs = collections.Counter()
for d in loop:
    if (d['mn'] or '').startswith('ds_load'):
        vr = [r for r in regs_in(d['ops'].split('offset:')[0])]
        if len(vr) >= 2:
            vaddr_regs[expand(vr[1])[0]] += 1
    elif (d['mn'] or '').startswith('ds_store'):
        vr = [r for r in regs_in(d['ops'].split('offset:')[0])]
        if vr:
            vaddr_regs[expand(vr[0])[0]] += 1
print('\n== distinct in-loop ds vaddr registers ==')
for r, n in sorted(vaddr_regs.items()):
    print('  %s used by %2d ds sites; defined-in-loop: %s'
          % (r, n, r in loop_defs))
json.dump(dict(cls=dict(cls), inv={'%s|%s' % k: v for k, v in inv.items()},
               vaddr_regs=dict(vaddr_regs)),
          open(_WS_OUT, 'w'), indent=1)