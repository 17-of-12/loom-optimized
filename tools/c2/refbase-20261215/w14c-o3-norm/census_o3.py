#!/usr/bin/env python3
"""W14-C: per-site census of the O3 norm bucket in @llm_verify (decode band)
of the deployed program 534f6e73 (casper-deployed.w8a-combined.loom).

Mirrors w5b-o1-design/site_census.py (same reachability walker, t=4/spans=1
decode regime) but for the norm-family kernels, and records the immediately
preceding/following launch of each site so ordering/race arguments can be
read off the output.

Bands in the deployed file (command.def lines):
  @llm_advance  51450 .. 67709
  @llm_verify   67710 .. 82742   (next command.def @llm_dflash_warm at 82743)
"""
import re, collections, sys

PATH = ('/home/user/projects/loom-optimized/tools/c2/refbase-20261215/'
        'w8a-combined/build/casper-deployed.w8a-combined.loom')
START, END = 67710, 82742  # 1-indexed inclusive band for @llm_verify

NORM_KERNELS = {
    'g_ink_rms_norm_q8',
    'g_ink_rms_norm_plane',
    'g_ink_rms_norm_plane_lv',
    'g_ink_rms_norm_plane_f16',
    'g_ink_rms_norm_plane_f16_lv',
    'g_ink_concat_rms',
    'g_ink_concat_rms_lv',
    'g_dsp_fuse_norm',
    'g_dsp_add_norm',
}
ADD = 'g_ink_add'  # w2c buckets as norm; W4-E excludes it from the 252. Tracked separately.
KERNELS = NORM_KERNELS | {ADD}

t, spans = 4, 1
def val(name):
    tab = {'single': t == 1, 'gemm': t >= 64, 'big': t >= 128,
           'huge': t >= 256 and t % 256 == 0, 'logits_on': False,
           'one_span': spans == 1}
    if name in tab: return tab[name]
    if name.startswith('le4'): return t <= 5
    if name.startswith('le8'): return t <= 9
    if name.startswith('one_per_span'): return t == spans
    if name == 'hq1_le4': return spans <= 4
    if name == 'hq1_le8': return spans <= 8
    return None

lines = open(PATH).read().splitlines()
re_if = re.compile(r'scf\.if %([A-Za-z0-9_]+)')
re_comment = re.compile(r'//.*$')
re_step = re.compile(r'==== (step \d+|Final output head)[^=]*')
re_launch = re.compile(r'^\s*kernel\.launch @(g_[A-Za-z0-9_]+)\[([^\]]*)\]\(([^)]*)\)')

# pass 1: collect every launch site in the band with its reachability stack,
# regardless of kernel, so neighbours can be reported.
sites = []           # (ln, step, kernel, grid, args, reachable, stack_snapshot)
stack = []
cur_step = '(prologue)'
for idx in range(START - 1, min(END, len(lines))):
    raw = lines[idx]
    ln = idx + 1
    ms = re_step.search(raw)
    if ms:
        cur_step = ms.group(0).strip('= ').strip()
    line = re_comment.sub('', raw)
    m = re_launch.match(line)
    if m:
        reachable = True
        for (cond, status) in stack:
            if cond is None: continue
            v = val(cond)
            if v is None: continue
            ok = (status == 'then') if v else (status == 'else')
            if not ok:
                reachable = False
                break
        sites.append((ln, cur_step, m.group(1), m.group(2), m.group(3),
                      reachable, tuple(stack)))
    m_if = re_if.search(line)
    pending_cond = m_if.group(1) if m_if else None
    last_popped = None
    for i, ch in enumerate(line):
        if ch == '{':
            if pending_cond is not None:
                stack.append((pending_cond, 'then')); pending_cond = None
            elif last_popped is not None and 'else' in line[:i]:
                stack.append((last_popped[0], 'else')); last_popped = None
            else:
                stack.append((None, 'neutral')); last_popped = None
        elif ch == '}':
            if stack: last_popped = stack.pop()
    if 'else' not in line: last_popped = None

# neighbours among reachable sites only
reach = [s for s in sites if s[5]]
cnt = collections.Counter()
by_step = collections.defaultdict(collections.Counter)
out = []
for i, (ln, step, k, grid, args, _, stack) in enumerate(reach):
    if k not in KERNELS:
        continue
    cnt[k] += 1
    by_step[step][k] += 1
    prev = reach[i-1][2] if i > 0 else '(band start)'
    nxt = reach[i+1][2] if i + 1 < len(reach) else '(band end)'
    out.append((ln, step, k, grid, args, prev, nxt, stack))

print('== reachable-in-band totals (t=4, spans=1) ==')
tot = 0
for k, n in sorted(cnt.items()):
    print(f'{n:5d}  {k}')
    tot += n
print(f'{tot:5d}  TOTAL (norm-family + g_ink_add)')
print(f'{tot - cnt[ADD]:5d}  norm-family only (W4-E bucket definition)')

print('\n== per-step shapes (unique) ==')
seen = set()
for (ln, step, k, grid, args, prev, nxt, stack) in out:
    key = tuple(sorted(by_step[step].items()))
    if step not in seen:
        seen.add(step)
        print(f'{step}: ' + ', '.join(f'{k}x{n}' for k, n in sorted(by_step[step].items())))

print('\n== all reachable norm sites ==')
for (ln, step, k, grid, args, prev, nxt, stack) in out:
    conds = ','.join(f'{c}:{s}' for (c, s) in stack if c)
    print(f'{ln}  {k:30s} [{grid}]  prev={prev} next={nxt}  <- {step}  cond=[{conds}]')
    print(f'      args=({args})')