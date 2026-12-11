#!/usr/bin/env python3
"""instr_attr.py — attribute the base m128i kernel's instructions.

Inputs:
  work/base.isa            llvm-objdump -d of compile/base.m128i.hsaco
                           (sha 0453f540... = committed base, gfx1151, SDK 0.3.0)
  work/base-instr-mix.json emulator instruction-mix record (dynamic, per mnemonic)
  rdna3_5 test_encodings.h decoder table (resolves the 80 .long words;
                           16 of them are verified v_pk_mul_f16 literals)

Outputs: static histogram per emulator family; in/out-of-K-loop split;
dynamic reconciliation (36 iters); address-cone classification; hoistable count.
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
_WS_OUT = writesafety.resolve_out(_ws_os.path.join(_ws_os.getcwd(), 'work/counts.json'),
                                       what='instruction attribution', argv=_ws_sys.argv[1:],
                             lane_work=WS_WORK)


ISA = 'work/base.isa'
MIX = 'work/base-instr-mix.json'
TBL = ('/home/austinsr/rocjitsu-venus/src/rocm-systems/emulation/rocjitsu/'
       'lib/rocjitsu/src/rocjitsu/isa/arch/amdgpu/generated/rdna3_5/test_encodings.h')
LO, HI = 0x1368, 0x1BA4          # K-loop: head s_cmp_lt_i32, back-branch s_branch
ITERS = 36                        # k2304 / 64; confirmed by s_cmp_lt_i32 37/wave

def base_mn(mn):
    return mn.replace('_e32', '').replace('_e64', '').split(' :: ')[0]

def family(mn):
    if mn.startswith('v_wmma'):
        return 'matrix'
    if mn.startswith('ds_'):
        return 'lds'
    if mn.startswith(('global_', 'flat_', 'buffer_', 's_load_')):
        return 'global'
    if mn.startswith('v_'):
        return 'vector'
    if mn.startswith('s_'):
        if mn.startswith(('s_barrier', 's_waitcnt')) or 'branch' in mn \
                or mn in ('s_endpgm', 's_delay_alu', 's_nop'):
            return 'control'
        return 'scalar'
    return 'other'

# ---------- decoder table ----------
pat = collections.defaultdict(list)
for ln in open(TBL):
    m = re.search(r'\{"([a-z0-9_]+)", \{(0x[0-9A-F]+)U, (0x[0-9A-F]+)U\}\}', ln)
    if m:
        pat[m.group(1)].append(int(m.group(2), 16))

def resolve_long(w):
    hi = w >> 16
    return sorted({mn for mn, ps in pat.items() for p in ps if (p >> 16) == hi})

# ---------- parse ISA ----------
ins = []
for ln in open(ISA):
    m = re.search(r'// ([0-9A-F]+):', ln)
    if not m:
        continue
    addr = int(m.group(1), 16)
    code = ln.split('//')[0].strip()
    if code.startswith('.long'):
        ins.append(dict(addr=addr, code=code, word=int(code.split()[1], 16),
                        kind='long'))
    else:
        toks = code.split()
        ins.append(dict(addr=addr, code=code, mn=toks[0].lstrip('.') if toks else '??',
                        kind='insn'))

# resolve .long words; a 0x1Axxxx word directly after a v_pk_mul_f16 word is
# that instruction's literal (alternation verified), not an instruction.
prev = None
for d in ins:
    if d['kind'] == 'long':
        hits = resolve_long(d['word'])
        d['mn'] = hits[0] if len(hits) == 1 else None
        if d['mn'] == 'v_pk_mul_f16':
            d['kind'] = 'insn'
        elif prev is not None and prev.get('kind') == 'insn' \
                and prev.get('mn') == 'v_pk_mul_f16' and (d['word'] >> 24) == 0x1A:
            d['kind'] = 'lit'
        else:
            d['kind'] = 'long'
    prev = d

insns = [d for d in ins if d['kind'] == 'insn']
unresolved = [d for d in ins if d['kind'] == 'long']

# ---------- static counts ----------
stat = collections.Counter(base_mn(d['mn']) for d in insns)

mix = json.load(open(MIX))
dyn = mix['mnemonics']
dynmn = collections.Counter()
dynfam = collections.Counter()
for mn, d in dyn.items():
    dynmn[base_mn(mn)] += d['executions']
    dynfam[d['family']] += d['executions']

# family of every static mnemonic: emulator's own classification where it has
# one, prefix rule otherwise (only for mnemonics never executed).
static_fam_of = {}
for mn in stat:
    hit = [d['family'] for kmn, d in dyn.items() if base_mn(kmn) == mn]
    static_fam_of[mn] = hit[0] if hit else family(mn)

# ---------- classifier validation ----------
print('== classifier validation (distinct mnemonics per family) ==')
emul_sets = collections.defaultdict(set)
for mn, d in dyn.items():
    emul_sets[d['family']].add(base_mn(mn))
stat_sets = collections.defaultdict(set)
for mn, f in static_fam_of.items():
    stat_sets[f].add(mn)
for f in ('scalar', 'vector', 'matrix', 'lds', 'global', 'control'):
    print('  emulator %-8s %2d   static %2d' % (f, len(emul_sets[f]), len(stat_sets[f])))
    for lbl, s in (('emul-not-static', emul_sets[f] - stat_sets[f]),
                   ('static-not-emul', stat_sets[f] - emul_sets[f])):
        if s:
            print('    %s: %s' % (lbl, sorted(s)))

# ---------- in/out of loop ----------
inl = [d for d in insns if LO <= d['addr'] <= HI]
outl = [d for d in insns if not (LO <= d['addr'] <= HI)]
print('\n== static counts ==')
print('total insns %d (in-loop %d, out %d); literal words excluded %d; '
      'unresolved .long %d' % (len(insns), len(inl), len(outl),
                                sum(1 for d in ins if d['kind'] == 'lit'),
                                len(unresolved)))
if unresolved:
    print('  unresolved:', [(hex(d['addr']), hex(d['word'])) for d in unresolved])

# ---------- dynamic reconciliation ----------
print('\n== dynamic reconciliation (model: %d*in + out*1) vs emulator ==' % ITERS)
inmn = collections.Counter(base_mn(d['mn']) for d in inl)
outmn = collections.Counter(base_mn(d['mn']) for d in outl)
bad = []
for mn in sorted(set(inmn) | set(outmn)):
    pred = ITERS * inmn[mn] + outmn[mn]
    act = dynmn.get(mn, 0)
    if pred != act:
        bad.append((mn, inmn[mn], outmn[mn], pred, act))
for mn, i, o, p, a in bad:
    print('  %-24s in=%2d out=%2d pred=%7d act=%7d  d=%+d' % (mn, i, o, p, a, a - p))
print('  reconciling exactly: %d/%d mnemonics'
      % (len(set(inmn) | set(outmn)) - len(bad), len(set(inmn) | set(outmn))))

# ---------- family histogram ----------
print('\n== histogram per family ==')
print('%-9s %7s %7s %6s %12s %12s' % ('family', 'static', 'in-loop', 'x36+out',
                                       'dyn model', 'emulator'))
tot = collections.Counter()
for f in ('vector', 'scalar', 'lds', 'global', 'matrix', 'control'):
    s = sum(v for mn, v in stat.items() if static_fam_of[mn] == f)
    i = sum(1 for d in inl if static_fam_of[base_mn(d['mn'])] == f)
    o = sum(1 for d in outl if static_fam_of[base_mn(d['mn'])] == f)
    dm = ITERS * i + o
    for k, v in (('s', s), ('i', i), ('o', o), ('dm', dm), ('e', dynfam[f])):
        tot[k] += v
    print('%-9s %7d %7d %6d %12d %12d' % (f, s, i, o, dm, dynfam[f]))
print('%-9s %7d %7d %6d %12d %12d' % ('TOTAL', tot['s'], tot['i'], tot['o'],
                                       tot['dm'], mix['wave_instructions']))
print('per-wave: model %.2f  emulator %.2f' % (tot['dm'] / 1152.0,
      mix['wave_instructions'] / 1152.0))

json.dump(dict(inmn=dict(inmn), outmn=dict(outmn), stat=dict(stat),
               static_fam_of=static_fam_of),
          open(_WS_OUT, 'w'), indent=1)
print('\nwrote work/counts.json')