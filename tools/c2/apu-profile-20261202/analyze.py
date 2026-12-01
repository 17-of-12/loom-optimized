#!/usr/bin/env python3
"""Diff two HAL dispatch tables (SIGTERM dumps) and derive per-step / per-epoch kernel costs.

Usage: analyze.py TAG A.log B.log [--decode-steps 256] [--epochs A_E B_E]
T_A (server A): 2 pings + 1 new request (E_a epochs, D_a decode steps)
T_B (server B): 2 pings + 1 new request + 1 cached request (same E_a, + D_b decode steps)
T_B - T_A = cached-reprefill overhead O + D_b decode steps  (pings & R1 cancel)
"""
import re, sys, json

def parse(path):
    t = {}
    for line in open(path):
        m = re.search(r'dispatch (\S+)\s+count=(\d+) total=([\d.]+) (ms|us|ns|s)', line)
        if m:
            name, cnt, val, unit = m.groups()
            ms = float(val) * {"ms":1, "us":1e-3, "ns":1e-6, "s":1000}[unit]
            t[name] = (int(cnt), ms)
    return t

def main():
    args = sys.argv[1:]
    tag = args[0]; la, lb = args[1], args[2]
    D = 256
    for a in args[3:]:
        if a.startswith("--decode-steps"): D = int(args[args.index(a)+1])
    A, B = parse(la), parse(lb)
    rows = []
    for k in B:
        bc, bt = B[k]
        ac, at = A.get(k, (0, 0.0))
        dc, dt = bc - ac, bt - at
        if dc == 0 and abs(dt) < 1e-9: continue
        rows.append((k, ac, bc, dc, at, bt, dt))
    total_dt = sum(r[6] for r in rows)
    print(f"== {tag}: T_B - T_A over D={D} decode steps (+ cached re-prefill)")
    print(f"   total delta device time: {total_dt:.3f} ms -> {total_dt/D*1000:.1f} us/step incl. overhead")
    print(f"{'kernel':48s} {'cA':>5s} {'cB':>5s} {'dc':>5s} {'dms':>10s} {'us/step':>9s}  class")
    out = []
    for k, ac, bc, dc, at, bt, dt in sorted(rows, key=lambda r: -r[6]):
        # class: dc == D*k => k launches/step; dc small => cached-prefill overhead
        cls = ""
        per_step = dt / D
        if dc > 0 and dc % D == 0:
            cls = f"decode x{dc//D}/step"
        elif dc > 0 and dc <= 2*D*0.01:
            cls = "O(cached-prefill)"
        elif dc < 0:
            cls = "negative?!"
        else:
            cls = f"mixed dc={dc}"
        print(f"{k:48s} {ac:5d} {bc:5d} {dc:5d} {dt:10.3f} {per_step*1000:9.2f}  {cls}")
        out.append(dict(k=k, cA=ac, cB=bc, dc=dc, dms=round(dt,4), us_per_step=round(per_step*1000,3), cls=cls))
    json.dump(dict(tag=tag, D=D, total_ms=round(total_dt,3), rows=out), open(f"diff-{tag}.json","w"), indent=1)

if __name__ == "__main__":
    main()
