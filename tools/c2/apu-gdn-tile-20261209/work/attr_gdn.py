#!/usr/bin/env python3
"""attr_gdn.py — instruction attribution for g_moe_gdn_nvfp4_sc_f16o_k1152_m128i (CPU only).

Same rule as the ggu-instr lane attr2.py: per-iteration instruction counts come from the
EMULATOR's dynamic mix; the objdump listing (repaired by tools/isa-decode.py) gives *sites*.

gdn geometry (this kernel, this dispatch):
  grid [18, 8, 1] (x = 18 n-tiles of 128, y = 8 row-tiles of 128 rows), block [256,1,1]
  => 144 workgroups x 8 waves = 1152 waves
  K-loop trip count = 1152 k-cols / 64 per iter = 18
  normaliser = 144 * 8 * 18 = 20736 wave-iterations

K-loop cone from the repaired listing:
  head  0x129C  s_cmp_lt_i32 s0, s10          (k-counter compare)
  exit  0x12A4  s_cbranch_scc0 469 -> 0x1A08  (epilogue)
  back  0x19F8  s_branch 65064 -> 0x129C      (back-branch)
  nested guards: 0x16A0 s_cbranch_scc0 -> 0x16E4, 0x16FC s_cbranch_scc0 -> 0x19EC
  (the scf.if wave_live guard for the partial last row-tile; F1: tile 8 has 16 live rows)
"""
import collections
import json
import re
import sys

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
_WS_OUT = writesafety.resolve_out(_ws_os.path.join(_ws_os.getcwd(), 'attr_gdn.json'),
                                       what='gdn instruction attribution', argv=_ws_sys.argv[1:],
                             lane_work=WS_WORK)


sys.path.insert(0, ".")
from attr2 import parse  # same listing parser (address // code, repaired sizes)

Waves = 144 * 8          # workgroups x waves_per_workgroup
Iters = 18               # K-loop trip count (1152 / 64)
NORM = Waves * Iters     # 20736 wave-iterations
LO, HI = 0x129C, 0x19F8  # K-loop body, head .. back-branch (inclusive)


def main():
    ins = parse("base.isa.rep")
    mix = json.load(open("base-instr-mix.json"))
    assert mix["wave_instructions"] == 6523776, mix["wave_instructions"]
    assert mix["unique_mnemonics"] == 50
    loop = [i for i in ins if LO <= i["addr"] <= HI]
    sites = collections.Counter(i["mn"] for i in loop)

    print("== listing ==")
    print("repaired listing %d slots; K-loop [ %#x, %#x ] = %d slots"
          % (len(ins), LO, HI, len(loop)))
    print("waves %d x iters %d = %d wave-iterations (normaliser)" % (Waves, Iters, NORM))

    # ---- Q1 family split --------------------------------------------------------------
    execs = mix["mnemonics"]
    fam = collections.defaultdict(int)
    for name, rec in execs.items():
        fam[rec["family"]] += rec["executions"]
    print("\n== Q1 family split (of %d executed wave-instructions) ==" % mix["wave_instructions"])
    tot = mix["wave_instructions"]
    for f, v in sorted(fam.items(), key=lambda kv: -kv[1]):
        print("  %-8s %10d  %6.2f%%  %8.2f instr/wave-iter" % (f, v, 100.0 * v / tot, v / NORM))
    print("  %-8s %10d  %6.2f%%" % ("TOTAL", sum(fam.values()), 100.0))

    # ---- Q1 reconciliation: in-loop sites vs the dynamic mix --------------------------
    print("\n== Q1 reconciliation: in-loop sites vs mix ==")
    ex = collections.defaultdict(int)
    for k, r in execs.items():
        ex[re.sub(r" ::.*", "", k)] += r["executions"]
    ALIAS = {"v_cndmask_b32_e64": "v_cndmask_b32"}
    bad = 0
    for mn, st in sorted(sites.items(), key=lambda kv: -kv[1]):
        n = ex.get(ALIAS.get(mn, mn), 0)
        d = n - st * NORM
        flag = "" if abs(d) < NORM else "  <-- residual %+.4f/iter" % (d / NORM)
        if abs(d) >= NORM:
            bad += 1
        print("  %-30s sites %3d  exec %9d  %8.4f/iter  resid %9d%s" % (mn, st, n, n / NORM, d, flag))
    print("  in-loop site slots %d; mnemonics with |resid| >= 1/iter: %d" % (sum(sites.values()), bad))

    # ---- undecoded .long slots in the loop (VOPD pairs / 0x06 class) -------------------
    longlines = [i for i in loop if i["long"]]
    print("\n== .long slots in loop: %d ==" % len(longlines))
    for i in longlines[:6]:
        print("  %#07x  %s" % (i["addr"], i["code"][:80]))
    if len(longlines) > 6:
        print("  ... %d more" % (len(longlines) - 6))

    # ---- closure -----------------------------------------------------------------------
    table = dict(sites)
    table.pop(".long", None)
    tin = 0
    for mn, st in table.items():
        tin += st * NORM
    print("\n== closure ==")
    print("  named in-loop slots %d -> %d executions (%.4f/iter of %.4f total)"
          % (sum(table.values()), tin, tin / NORM, tot / NORM))
    print("  out-of-loop + undecoded: %d executions (%.2f%% of total)"
          % (tot - tin, 100.0 * (tot - tin) / tot))

    json.dump(dict(sites=table, loop_slots=len(loop), long_slots=len(longlines),
                   norm=NORM, in_loop_exec_named=tin, out_loop_exec=tot - tin, total=tot),
              open(_WS_OUT, "w"), indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
