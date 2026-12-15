#!/usr/bin/env python3
"""W5-B: static reachability walk of command bodies in casper-deployed.loom.

Tracks scf.if/else via brace depth (the IR's indentation is inconsistent),
evaluates config-derived conditions for a chosen regime, and counts
kernel.launch / template.apply sites reachable in that regime.

Regimes:
  t1 : t==1, spans==1 (single-token decode)
  t4 : t==4, spans==1 (4-row speculative verify step)
Conditions: single=(t==1); gemm=(t>=64); big=(t>=128); huge=(t>=256 and t%256==0);
le4*=(t<=4|5); le8*=(t<=8|9); one_span=(spans==1); one_per_span*=(t==spans);
hq1_le4/le8=(spans<=4|8); logits_on=false.
Usage: band_walk.py <file.loom> <start_line> <end_line> [t1|t4] [-v]
"""
import re, sys, collections

def make_eval(regime):
    t = 1 if regime == 't1' else 4
    spans = 1
    table = {
        'single': t == 1, 'gemm': t >= 64, 'big': t >= 128,
        'huge': t >= 256 and t % 256 == 0, 'logits_on': False,
        'one_span': spans == 1,
    }
    def val(name):
        if name in table:
            return table[name]
        if name.startswith('le4'):
            return t <= 5
        if name.startswith('le8'):
            return t <= 9
        if name.startswith('one_per_span'):
            return t == spans
        if name == 'hq1_le4':
            return spans <= 4
        if name == 'hq1_le8':
            return spans <= 8
        return None
    return val

path, start, end, regime = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
verbose = '-v' in sys.argv
val = make_eval(regime)

re_if = re.compile(r'scf\.if %([A-Za-z0-9_]+)')
re_launch = re.compile(r'^\s*(kernel\.launch|template\.apply)\s*<*@?([A-Za-z0-9_@]+)')
re_comment = re.compile(r'//.*$')

lines = open(path).read().splitlines()
stack = []  # (cond or None, 'then'|'else'|'neutral')
counts = collections.Counter()
sites = collections.defaultdict(list)
unknown_conds = collections.Counter()

for idx in range(start - 1, min(end, len(lines))):
    raw = lines[idx]
    ln = idx + 1
    line = re_comment.sub('', raw)
    m = re_launch.match(line)
    if m:
        name = m.group(2).lstrip('@')
        reachable = True
        for (cond, status) in stack:
            if cond is None:
                continue
            v = val(cond)
            if v is None:
                unknown_conds[cond] += 1
                continue
            ok = (status == 'then') if v else (status == 'else')
            if not ok:
                reachable = False
                break
        if reachable:
            counts[name] += 1
            sites[name].append(ln)
        else:
            counts['UNREACHABLE:' + name] += 1
    # brace scan
    m_if = re_if.search(line)
    pending_cond = m_if.group(1) if m_if else None
    last_popped = None
    for i, ch in enumerate(line):
        if ch == '{':
            if pending_cond is not None:
                stack.append((pending_cond, 'then'))
                pending_cond = None
            elif last_popped is not None and 'else' in line[:i]:
                cond = last_popped[0]
                stack.append((cond, 'else'))
                last_popped = None
            else:
                stack.append((None, 'neutral'))
                last_popped = None
        elif ch == '}':
            if stack:
                last_popped = stack.pop()
    # a '}' not followed by 'else {' on this line must clear last_popped
    if 'else' not in line and last_popped is not None:
        last_popped = None

print(f"== regime {regime}: reachable launch sites in {path}:{start}-{end} ==")
for name, n in sorted(counts.items()):
    print(f"{n:5d}  {name}")
if unknown_conds:
    print("\n== unknown (data-derived) guards on reachable sites ==")
    for u, n in sorted(unknown_conds.items()):
        print(f"{n:5d}  {u}")
if verbose:
    print("\n== sites ==")
    for name in sorted(sites):
        print(f"{name}: {sites[name]}")