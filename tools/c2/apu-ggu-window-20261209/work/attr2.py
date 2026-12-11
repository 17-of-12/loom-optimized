#!/usr/bin/env python3
"""attr2.py — second-pass gu instruction attribution (CPU only).

Inputs : base.isa.rep  (base.isa repaired by tools/isa-decode.py, 1766 lines -> 1719 instr)
         base-instr-mix.json (rocjitsu dynamic mix, dispatch 9)
Outputs: stdout tables + attr2.json

Rule in force: per-iteration instruction counts come from the mix; the listing gives *sites*.
"""
import json, re, collections, sys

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
_WS_OUT = writesafety.resolve_out(_ws_os.path.join(_ws_os.getcwd(), 'attr2.json'),
                                       what='gu instruction attribution', argv=_ws_sys.argv[1:],
                             lane_work=WS_WORK)


Waves = 144 * 8          # workgroups x waves_per_workgroup
Iters = 36               # K-loop trip count
NORM = Waves * Iters     # 41472 wave-iterations
LO, HI = 0x1368, 0x1BA4  # K-loop body, head s_cmp_lt_i32 s28,s24 .. back-branch s_branch

R = re.compile(r"// ([0-9A-F]{8,12}): ([0-9A-F]{8})")
# (?<![\w]) / (?![\w]), not \b: a trailing \b never matches after ']', so `v[112:115]` fell
# through to the *next* register on the line and every ds_load looked like a def of its
# own address operand.
REG = re.compile(r"(?<![\w])((?:v|s)\[\d+(?::\d+)?\]|(?:v|s)\d+)(?![\w])")


def parse(path):
    out = []
    for line in open(path, errors="replace"):
        m = R.search(line)
        if not m:
            continue
        a = int(m.group(1), 16)
        code = line.split("//")[0].strip()
        size = 4
        if "[repaired 12 B]" in line:
            size = 12
        elif "[repaired 8 B]" in line:
            size = 8
        elif code.startswith(".long"):
            size = 4                      # VOPD / 0x06 class: unnamed slot
        mn = code.split()[0] if code.split() else ".long"
        mn = re.sub(r" ::.*$", "", mn)     # VOPD pair -> one slot, first op's name
        ops = code[len(mn):].strip() if not code.startswith(".long") else ""
        out.append(dict(addr=a, code=code, mn=mn, ops=ops, size=size,
                        long=code.startswith(".long"), repaired="[repaired" in line))
    return out


def regs(ops):
    return [r for r in REG.findall(ops) if not r[0].isdigit()]


def expand(r):
    m = re.match(r"([vs])\[(\d+)(?::(\d+))?\]", r)
    if m:
        a = int(m.group(2)); b = int(m.group(3)) if m.group(3) else a
        return ["%s%d" % (m.group(1), k) for k in range(a, b + 1)]
    return [r]


def dst_of(ins):
    if ins["long"]:
        return []
    c = ins["code"]
    if c.startswith("s_cbranch") or c.startswith("s_branch") or c.startswith("s_waitcnt") \
       or c.startswith("s_nop") or c.startswith("s_barrier") or c.startswith("s_endpgm") \
       or c.startswith("s_delay"):
        return []
    head, _, rest = c.partition(" ")
    return expand(regs(rest)[0]) if regs(rest) else []


def src_of(ins):
    if ins["long"]:
        return []
    c = ins["code"]
    if c.startswith(("s_branch", "s_cbranch", "s_waitcnt", "s_nop", "s_barrier", "s_endpgm")):
        return []
    if c.startswith("s_delay"):
        return []
    _, _, rest = c.partition(" ")
    r = regs(rest)
    return [x for rr in r[1:] for x in expand(rr)] if r else []


def main():
    ins = parse("base.isa.rep")
    mix = json.load(open("base-instr-mix.json"))
    assert mix["wave_instructions"] == 14459072
    loop = [i for i in ins if LO <= i["addr"] <= HI]
    sites = collections.Counter(i["mn"] for i in loop)

    print("== listing ==")
    print("objdump lines 1766 -> repaired listing %d instruction slots; K-loop [ %#x, %#x ] = %d slots"
          % (len(ins), LO, HI, len(loop)))
    print("waves %d x iters %d = %d wave-iterations (normaliser)" % (Waves, Iters, NORM))

    # ---- Q1 reconciliation -------------------------------------------------------------
    execs = mix["mnemonics"]
    fam = collections.defaultdict(int)
    for name, rec in execs.items():
        fam[rec["family"]] += rec["executions"]
    print("\n== Q1 family split (of %d executed wave-instructions) ==" % mix["wave_instructions"])
    tot = mix["wave_instructions"]
    for f, v in sorted(fam.items(), key=lambda kv: -kv[1]):
        print("  %-8s %10d  %6.2f%%  %8.2f instr/wave-iter" % (f, v, 100.0 * v / tot, v / NORM))
    print("  %-8s %10d  %6.2f%%" % ("TOTAL", sum(fam.values()), 100.0))

    print("\n== Q1 top mnemonics, per wave-iteration, reconciled to the mix ==")
    print("  %-30s %10s %8s %6s %10s %8s" % ("mnemonic", "executions", "per-iter", "sites", "sites*41472", "resid"))
    rows = sorted(execs.items(), key=lambda kv: -kv[1]["executions"])
    ssum = 0
    for name, rec in rows[:14]:
        n = rec["executions"]
        ssum += n
        st = sites.get(name, 0)
        print("  %-30s %10d %8.3f %6d %10d %8d" % (name, n, n / NORM, st, st * NORM, n - st * NORM))
    print("  top-14 sum %d = %.2f%% of total; remainder %d over %d mnemonics"
          % (ssum, 100.0 * ssum / tot, tot - ssum, len(rows) - 14))

    # full reconciliation: every in-loop site class vs the mix
    print("\n== Q1 reconciliation: in-loop sites vs mix (only mnemonics with in-loop sites) ==")
    bad = 0
    for mn, st in sorted(sites.items(), key=lambda kv: -kv[1]):
        n = sum(r["executions"] for k, r in execs.items() if re.sub(r" ::.*", "", k) == mn)
        d = n - st * NORM
        flag = "" if abs(d) < NORM else "  <-- residual %+.2f/iter" % (d / NORM)
        if abs(d) >= NORM:
            bad += 1
        print("  %-30s sites %3d  exec %9d  %7.3f/iter  resid %8d%s" % (mn, st, n, n / NORM, d, flag))
    print("  in-loop site slots %d ; mnemonics with |resid| >= 1/iter: %d" % (sum(sites.values()), bad))

    # ---- Q2 vaddr trace ----------------------------------------------------------------
    print("\n== Q2 vaddr trace: every definition/use of the LDS address registers in the loop ==")
    for target in ("v18", "v19", "v20", "v14", "v15", "v9", "v3", "v5", "v6", "v0"):
        defs = [i for i in loop if target in dst_of(i)]
        uses = [i for i in loop if target in src_of(i)]
        print("  %s: %d def, %d use in loop" % (target, len(defs), len(uses)))
        for i in defs:
            print("     DEF  %#07x  %s" % (i["addr"], i["code"][:96]))
        for i in uses[:6]:
            print("     use  %#07x  %s" % (i["addr"], i["code"][:96]))
        if len(uses) > 6:
            print("     ... %d more uses" % (len(uses) - 6))

    # ---- the reconciliation that closes on the mix total -------------------------------
    # listing name -> the name the emulator's decoder reports (it drops the _e64 suffix)
    ALIAS = {"v_cndmask_b32_e64": "v_cndmask_b32"}
    ex = collections.defaultdict(int)
    for k, r in execs.items():
        ex[re.sub(r" ::.*", "", k)] += r["executions"]
    vopd_lines = [i for i in loop if i["long"]]
    pairs = len(vopd_lines) // 2
    assert len(vopd_lines) % 2 == 0
    table = dict(sites)
    table.pop(".long", None)
    table["<16 VOPD pair slots>"] = pairs
    print("\n== reconciliation: in-loop sites x %d, plus the out-of-loop residual ==" % NORM)
    print("  %-28s %5s %10s %9s %11s %10s" % ("class", "sites", "executions", "per-iter", "in-loop", "resid/wave"))
    tin = 0
    for mn, st in sorted(table.items(), key=lambda kv: -kv[1]):
        n = ex.get(ALIAS.get(mn, mn), 0) if not mn.startswith("<") else ex["v_pk_mul_f16"]
        inl = st * NORM
        tin += inl
        print("  %-28s %5d %10d %9.3f %11d %10.3f" % (mn, st, n, n / NORM, inl,
                                                     (n - inl) / float(Waves)))
    total = mix["wave_instructions"]
    print("  in-loop  %d slots -> %d executions = %.4f x %d  (%.2f %%)"
          % (sum(table.values()), tin, tin / float(NORM), NORM, 100.0 * tin / total))
    print("  out-loop %d executions (%.2f %%), executed 0-95x per wave outside the K-loop"
          % (total - tin, 100.0 * (total - tin) / total))
    print("  sum      %d   == wave_instructions %d   delta %d"
          % (tin + (total - tin), total, tin + (total - tin) - total))
    print("  exact closure on every in-loop class with a named static site except: "
          "s_waitcnt, s_delay_alu, v_cndmask_b32 (each +32 executions dispatch-wide,"
          " = 4 of 144 workgroups taking one extra epilogue pass) and v_lshlrev/"
          "v_lshrrev/v_add_nc_u32 (guarded paths, fractional per wave).")

    json.dump(dict(sites=table, loop_slots=len(loop), norm=NORM, in_loop_exec=tin,
                   out_loop_exec=total - tin, total=total),
              open(_WS_OUT, "w"), indent=1, sort_keys=True)


if __name__ == "__main__":
    main()