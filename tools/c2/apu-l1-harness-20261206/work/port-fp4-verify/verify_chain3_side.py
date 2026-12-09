#!/usr/bin/env python3
"""Mirror chain3.py's host-side calls verbatim for both kernel maps, proving the
ported driver (shape table -> make_arrays -> writer_reference -> run_F_model ->
kernel_geometry -> stage_bound -> check_spec -> expected_arena) completes for the
fp8 reference and the fp4 program before the device stage.

Run from the loom-optimized checkout:

    python3 tools/c2/apu-l1-harness-20261206/work/port-fp4-verify/verify_chain3_side.py

The device stage itself cannot run on the 2026-12-09 host that built this:
the rocm-prefix libhsa-runtime64.so.1 picked up a GLIBC_2.38 requirement while
the host is Debian 12 (glibc 2.36), so run_bridge.sh fails at the writer stage
with rc=1 "GLIBC_2.38 not found" (see the 13:24Z worktree attempt). The last
successful device runs of exactly this harness set pre-date that breakage:
fp4q A arm (08:28Z, main checkout, writer 11,258,587/11,305,408 exact, far and
ts2 within tolerance, R arm byte-exact) and the ref arm on the shared harness
(2026-12-06).
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.dirname(HERE)                       # .../apu-l1-harness-20261206/work
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))
sys.path.insert(0, WORK)
import gen_inputs as gi
import oracle as orcl
import bounds as bnd

REF_MAP = os.path.join(REPO, "tools", "c2", "apu-rebase-20261206",
                       "kernel-map.l1.json")
FP4_MAP = os.path.join(REPO, "tools", "c2", "apu-kv-fp4q-20261209", "work",
                       "l1", "kernel-map.fp4q2-own.json")
FP4_PROGRAM = os.path.join(REPO, "tools", "c2", "apu-kv-fp4q-20261209", "work",
                           "out", "llm.fp4f-final.loom")

FAIL = []


def check(name, cond, detail=""):
    print("%s %s %s" % ("PASS" if cond else "FAIL", name, detail))
    if not cond:
        FAIL.append(name)


def host_side(path, program):
    m = json.load(open(path))
    m["program"] = program
    sh = gi.shape_table(m["program"], kernels=tuple(m["kernels"]), layer=7,
                        page_map="identity", kernel_sym=m["kernels"],
                        expect_sha=m["program_sha256"],
                        layout_scope=m.get("layout_scope", "program"))
    arrays = gi.make_arrays(sh)
    overlay = orcl.writer_reference(arrays["k_in"], arrays["v_in"], arrays["info"],
                                    arrays["origins"], sh)
    far_end_exp, covered = orcl.run_F_model(arrays["info"], arrays["tiles"],
                                            sh["tokens"])
    far_max_f = int(far_end_exp.max())
    geoms = {k: bnd.kernel_geometry(sh["program"], s)
             for k, s in m["kernels"].items()
             if k in ("kv_prep_store", "far", "ts2")}
    bound_w = bnd.stage_bound("kv_prep_store", sh, arrays["origins"],
                              geoms["kv_prep_store"])
    pb_w = geoms["kv_prep_store"]["pos_bytes"]
    expected = orcl.expected_arena(arrays["arena"], overlay, sh["pool"], pb_w,
                                   addressing=sh.get("addressing"))
    arena_size = gi.arena_bytes(sh)

    def verdict(sym, bound):
        spec = {"kernel": sym, "args": [{"type": "buffer", "name": "arena",
                                         "size_bytes": arena_size}]}
        return bnd.check_spec(spec, bound)

    vw = verdict(m["kernels"]["kv_prep_store"], bound_w)
    vr = {k: verdict(m["kernels"][k],
                     bnd.stage_bound(k, sh, arrays["origins"], geoms[k],
                                     far_max_f=far_max_f))
          for k in ("far", "ts2")}
    return sh, arrays, overlay, geoms, bound_w, vw, expected, vr, far_max_f


ref_prog = os.path.join(REPO, "tools", "c2", "apu-rebase-20261206", "out",
                        "llm.rebase-fp8.honest.loom")
sh, arrays, overlay, geoms, bw, vw, exp, vr, fmax = host_side(REF_MAP, ref_prog)
check("ref.writer_bound_pass", vw.get("verdict") == "pass",
      "model=%s verdict=%s max_offset=%s"
      % (vw.get("model"), vw.get("verdict"), vw.get("max_offset")))
check("ref.writer_bound_plane_major", bw.get("model") == "plane_major",
      str(bw.get("model")))
check("ref.expected_arena_bytes", exp.size == 16 * 1280 * 1024, str(exp.size))
check("ref.overlay_slots", len(overlay) // 2 == sh["tokens"], str(len(overlay) // 2))
check("ref.far_ts2_bounds_pass",
      all(v.get("verdict") == "pass" for v in vr.values()),
      str({k: v.get("verdict") for k, v in vr.items()}))

sh4, a4, ov4, g4, bw4, vw4, exp4, vr4, fmax4 = host_side(FP4_MAP, FP4_PROGRAM)
check("fp4.writer_bound_pass", vw4.get("verdict") == "pass",
      "model=%s verdict=%s" % (vw4.get("model"), vw4.get("verdict")))
check("fp4.writer_bound_pair_record", bw4.get("model") == "pair_record",
      str(bw4.get("model")))
check("fp4.writer_bound_max_offset", vw4.get("max_offset") == 11305407,
      str(vw4.get("max_offset")))
check("fp4.expected_arena_bytes", exp4.size == 11305408, str(exp4.size))
check("fp4.overlay_slots", len(ov4) // 2 == sh4["tokens"], str(len(ov4) // 2))
check("fp4.far_ts2_bounds_pass",
      all(v.get("verdict") == "pass" for v in vr4.values()),
      str({k: v.get("verdict") for k, v in vr4.items()}))
check("fp4.far_max_f_sane", 0 <= fmax4 < 1280, str(fmax4))

print()
print("RESULT:", "ALL PASS" if not FAIL else "FAILURES: %r" % FAIL)
sys.exit(1 if FAIL else 0)
