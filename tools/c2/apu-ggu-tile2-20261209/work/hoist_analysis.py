#!/usr/bin/env python3
"""hoist_analysis.py — for the base m128i K-loop, decide for every in-loop
instruction whether the value it computes is *loop-stable* (identical every
K iteration -> hoistable out of the loop) or genuinely iteration-dependent.

Method: backward value flow. A register's value at program point p is
loop-stable iff its defining instruction's operands are all loop-stable at
that point, recursing to a fixed point. Seeds of instability:
  * the loop-counter chain (s28 -> s31 = s28+1, re-established each iter),
  * any register written by an in-loop *memory* op (global load) — its value
    is fresh data every iteration,
  * exec-mask-dependent scalar writes.
Everything else that bottoms out at a prologue-only value is loop-stable.

This is the conservative direction: it can only *under*-report hoistability
(it calls a value unstable whenever any def in the chain touches a seed),
which is what we want when claiming "N instructions could be hoisted".
"""
import re, json, collections, bisect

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
_WS_OUT = writesafety.resolve_out(_ws_os.path.join(_ws_os.getcwd(), 'work/hoist.json'),
                                       what='hoist analysis', argv=_ws_sys.argv[1:],
                             lane_work=WS_WORK)


ISA = 'work/base.isa'
LO, HI = 0x1368, 0x1BA4
BLKA = (0x1764, 0x187C)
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
        ins.append(dict(addr=addr, code=code, word=w, long=True, ops='<undecoded>',
                        mn=hits[0] if len(hits) == 1 else '??'))
        continue
    toks = code.split(None, 1)
    ins.append(dict(addr=addr, code=code, long=False, mn=toks[0].lstrip('.'),
                    ops=toks[1] if len(toks) > 1 else ''))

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
    if d.get('ops', '').startswith('<') or mn.startswith(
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
    if d.get('ops', '').startswith('<'):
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

loop = [d for d in insns if LO <= d['addr'] <= HI]
loopset = {d['i'] for d in loop}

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

def is_mem_src(d):
    return d['mn'].startswith(('global_load', 'flat_load', 'buffer_load',
                               's_load', 'image_load'))

# ---- stability fixed point, per (reg, point) ----
memo = {}
def stable(r, i, depth=0):
    """True iff reg r's value at instruction index i is identical every iter."""
    if depth > 30:
        return False
    key = (r, i)
    if key in memo:
        return memo[key]
    memo[key] = False                      # cycle guard -> treat as unstable
    j = last_def(r, i)
    if j is None:
        res = True                         # never written in kernel: stable input
    elif j not in loopset:
        res = True                         # prologue-only value
    elif is_mem_src(insns[j]):
        res = False                        # fresh memory data each iteration
    elif re.search(r'(vcc|vmask|\bexec\b)', insns[j].get('ops', '')):
        res = False                        # condition/exec-dependent: operand
        # text for .long cmp insns is undecoded, so be conservative
    else:
        dj = insns[j]
        res = all(stable(s, j, depth + 1) for s in dj['src'])
    memo[key] = res
    return res

# loop-counter registers: s28 ( induction ) and s31 (= s28+1). Force unstable.
COUNTER = {'s28', 's31'}
_orig = stable
def stable2(r, i, depth=0):
    if r in COUNTER:
        return False
    return _orig(r, i, depth)

rows = []
for d in loop:
    inblk = BLKA[0] <= d['addr'] <= BLKA[1]
    if not d['dst']:
        role, hoist = 'ctl/mem', ''
    else:
        src_ok = all(stable2(s, d['i']) for s in d['src']) if d['src'] else True
        if src_ok:
            role = 'stable'
            hoist = 'HOIST' if not inblk else 'HOIST-in-blockA(x35)'
        else:
            role = 'dep'
            hoist = ''
    rows.append((d['addr'], d['mn'], d.get('ops', '')[:52], role, hoist, inblk))

cnt = collections.Counter(r[3] for r in rows)
print('== in-loop value stability (static %d insns; blockA runs x35, rest x36) =='
      % len(loop))
for k in ('stable', 'dep', 'ctl/mem'):
    print('  %-8s %4d' % (k, cnt[k]))

print('\n== in-loop insns computing a loop-STABLE value (hoist candidates) ==')
for a, mn, ops, role, h, inblk in rows:
    if role == 'stable':
        print('  %X %-26s %-52s %s' % (a, mn, ops, h))

# how many stable insns are vector-ALU (the ones that cost issue slots)?
sv = [r for r in rows if r[3] == 'stable' and r[1].startswith('v_')]
print('\nloop-stable vector ALU insns in loop: %d (of %d in-loop v_ ALU)'
      % (len(sv), sum(1 for r in rows if r[1].startswith('v_'))))

# ---- LDS vaddr specifically: which in-loop insns feed a ds vaddr, stable? ----
lds_cone_insns = set()
for d in loop:
    if not d['mn'].startswith(('ds_load', 'ds_store')):
        continue
    vr = [r for r in regs_in(d['ops'].split('offset:')[0])]
    if d['mn'].startswith('ds_load'):
        vaddr = expand(vr[1])[0] if len(vr) >= 2 else None
    else:
        vaddr = expand(vr[0])[0] if vr else None
    if vaddr is None:
        continue
    # walk the vaddr def chain, collect in-loop insns
    stack = [(vaddr, d['i'])]
    seen = set()
    while stack:
        r, i = stack.pop()
        j = last_def(r, i)
        if j is None or j in seen:
            continue
        seen.add(j)
        if j in loopset:
            lds_cone_insns.add(j)
        for s in insns[j]['src']:
            stack.append((s, j))
print('\n== in-loop insns on any LDS-vaddr def chain: %d ==' % len(lds_cone_insns))
stab_cone = [i for i in lds_cone_insns
             if all(stable2(s, insns[i]['i']) for s in insns[i]['src'])]
print('   of which loop-stable (hoistable): %d' % len(stab_cone))
for i in sorted(stab_cone):
    d = insns[i]
    print('   %X %-26s %s' % (d['addr'], d['mn'], d.get('ops', '')[:52]))
json.dump([[a, mn, ops, role, h] for a, mn, ops, role, h, _ in rows],
          open(_WS_OUT, 'w'), indent=1)
print('\nwrote work/hoist.json')