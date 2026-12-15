#!/usr/bin/env python3
"""W5-B: per-site census of the O1 block (mix/conv/commit) in @llm_verify t4.

For every reachable launch of the 11 census kernels (+ sconv_replay_all for
completeness), prints: line, kernel, grid expr, key scalar args, and the
enclosing '==== step N (phys blk.M, pass P, TYPE, n_blk=K)' header.
"""
import re, sys, collections

path = '/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom'
start, end = 66599, 81623
KERNELS = {'g_ink_mix2', 'g_ink_mix3', 'g_ink_mix4', 'g_ink_mix5', 'g_ink_add',
           'g_ink_sconv_stat_c1024', 'g_ink_sconv_stat_c2304',
           'g_ink_sconv_commit_cap_c1024', 'g_ink_sconv_commit_cap_c2304',
           'g_ink_sconv_dyn_c1024', 'g_ink_kv_prep_store_swa_ring',
           'g_ink_kv_prep_store', 'g_ink_sconv_replay_all',
           'g_dsp_kv_store_swa', 'g_dsp_kv_store_paged'}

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

lines = open(path).read().splitlines()
re_if = re.compile(r'scf\.if %([A-Za-z0-9_]+)')
re_comment = re.compile(r'//.*$')
re_step = re.compile(r'==== (step \d+|Final output head)[^=]*')
re_launch = re.compile(r'^\s*kernel\.launch @(g_[A-Za-z0-9_]+)\[([^\]]*)\]\(([^)]*)\)')

stack = []
cur_step = '(prologue)'
rows = []
for idx in range(start - 1, min(end, len(lines))):
    raw = lines[idx]
    ln = idx + 1
    ms = re_step.search(raw)
    if ms:
        cur_step = ms.group(0).strip('= ').strip()
    line = re_comment.sub('', raw)
    m = re_launch.match(line)
    if m and m.group(1) in KERNELS:
        reachable = True
        for (cond, status) in stack:
            if cond is None: continue
            v = val(cond)
            if v is None: continue
            ok = (status == 'then') if v else (status == 'else')
            if not ok:
                reachable = False
                break
        if reachable:
            rows.append((ln, cur_step, m.group(1), m.group(2), m.group(3)))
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

cnt = collections.Counter()
by_step = collections.defaultdict(collections.Counter)
for (ln, step, k, grid, args) in rows:
    cnt[k] += 1
    by_step[step][k] += 1
print("== totals ==")
for k, n in sorted(cnt.items()):
    print(f"{n:5d}  {k}")
print(f"{sum(cnt.values()):5d}  TOTAL")
print("\n== per-step (unique step shapes) ==")
seen = {}
for (ln, step, k, grid, args) in rows:
    key = tuple(sorted(by_step[step].items()))
    if step not in seen:
        seen[step] = key
        print(f"\n{step}: " + ", ".join(f"{k}x{n}" for k, n in sorted(by_step[step].items())))
print("\n== all sites ==")
for (ln, step, k, grid, args) in rows:
    print(f"{ln}  {k:32s} [{grid}]  ({args})   <- {step}")