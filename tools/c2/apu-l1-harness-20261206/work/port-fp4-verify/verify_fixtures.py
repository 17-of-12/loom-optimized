#!/usr/bin/env python3
"""Host-side verification of the fp4 pair_record port into the shared L1 harness
(tools/c2/apu-l1-harness-20261206/work/). Run from the loom-optimized checkout:

    python3 tools/c2/apu-l1-harness-20261206/work/port-fp4-verify/verify_fixtures.py

Checks (2026-12-09, all PASS; see the .log files in this directory):
  1. behaviour-preservation on the fp8 reference map (rebase-fp8-honest, c8ab834b):
     every make_arrays fixture is value-identical to the pre-port (d02af03) harness;
     16/18 arrays are byte-identical, k_plane/v_plane are value-identical with a
     dtype change f16 -> f32 (every consumer casts to f64; e4m3 values are exact
     in both).
  2. fp4 fixture build on the fp4f program (dc22eaf7, the issue's failure case):
     no ARENA_ROW_MODEL refusal, no reshape ValueError; pair_record addressing
     parsed from the program's own @g_kv_offset8; arena 11,305,408 B; k/v planes
     (1280, 8, 128) f16 finite; oracle fp4_record decode finite; record
     encode/decode round-trip within the e2m1 bound (including the K-pad fix).
  3. clean REFUSEs (never a traceback): plane-major row-model disagreement and an
     unknown pos_bytes both die with the REFUSE message; the pre-port harness
     fails the fp4 program (element disagreement).
  4. e2m1/e8m0 decode units: widen LUT vs the Lean-certified E2M1_VALUES, 0xFF
     scale refusal, out-of-range e2m1 code refusal, encode/decode row round-trip
     within 0.25*scale.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import traceback

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.dirname(HERE)                       # .../apu-l1-harness-20261206/work
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))
OLD_REV = os.environ.get("L1_OLD_REV", "d02af03")  # the commit before the port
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


def load(mod, path):
    spec = importlib.util.spec_from_file_location(mod, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[mod] = m
    spec.loader.exec_module(m)
    return m


# ---- new modules (the ported shared harness)
gi_new = load("gen_inputs", os.path.join(WORK, "gen_inputs.py"))
orcl_new = load("oracle", os.path.join(WORK, "oracle.py"))

# ---- pre-port gen_inputs, extracted from git (module-level imports are stdlib+numpy
# only, so it loads standalone)
old = tempfile.mkdtemp(prefix="l1old")
with open(os.path.join(old, "gen_inputs.py"), "wb") as f:
    f.write(subprocess.run(
        ["git", "-C", REPO, "show",
         "%s:tools/c2/apu-l1-harness-20261206/work/gen_inputs.py" % OLD_REV],
        check=True, stdout=subprocess.PIPE).stdout)
gi_old = load("gen_inputs_old", os.path.join(old, "gen_inputs.py"))


def table(gi, m, layer=7):
    return gi.shape_table(m["program"], kernels=tuple(m["kernels"]), layer=layer,
                          page_map="identity", kernel_sym=m["kernels"],
                          expect_sha=m["program_sha256"],
                          layout_scope=m.get("layout_scope", "program"))


def shas(arrays):
    out = {}
    for k, v in arrays.items():
        a = np.asarray(v)
        out[k] = (a.shape, str(a.dtype), hashlib.sha256(a.tobytes()).hexdigest())
    return out


def values_eq(a, b):
    a, b = np.asarray(a), np.asarray(b)
    if a.shape != b.shape:
        return False
    if a.dtype == b.dtype:
        return a.tobytes() == b.tobytes()
    if np.issubdtype(a.dtype, np.floating) or np.issubdtype(b.dtype, np.floating):
        return bool(np.array_equal(a.astype(np.float64), b.astype(np.float64),
                                   equal_nan=True))
    return bool(np.array_equal(a, b))


ref = json.load(open(REF_MAP))
# pin the program to the committed copy in this checkout (the map's own path is a
# worktree path; shape_table re-verifies the sha against expect_sha)
ref["program"] = os.path.join(REPO, "tools", "c2", "apu-rebase-20261206",
                              "out", "llm.rebase-fp8.honest.loom")
fp4 = json.load(open(FP4_MAP))
fp4["program"] = FP4_PROGRAM

# ============ 1. fp8 behaviour preservation (old vs new) ============
try:
    sh_old = table(gi_old, ref)
    arr_old = gi_old.make_arrays(sh_old)
    old_ok = True
except Exception:
    old_ok = False
    traceback.print_exc()
sh_new = table(gi_new, ref)
arr_new = gi_new.make_arrays(sh_new)
ho, hn = shas(arr_old) if old_ok else {}, shas(arr_new)
common = sorted(set(ho) & set(hn))
byte_same = [k for k in common if ho[k] == hn[k]]
val_same = all(values_eq(arr_old[k], arr_new[k]) for k in common)
dtype_diff = [k for k in common if ho[k][1] != hn[k][1]]
check("fp8.old_runs", old_ok)
check("fp8.same_keys", set(ho) == set(hn),
      "old-only=%r new-only=%r" % (sorted(set(ho) - set(hn)), sorted(set(hn) - set(ho))))
check("fp8.fixtures_values_identical", val_same,
      "mismatched=%r" % [k for k in common if not values_eq(arr_old[k], arr_new[k])])
check("fp8.dtype_change_only_planes", set(dtype_diff) <= {"k_plane", "v_plane"},
      "dtype_changed=%r byte_same=%d/%d" % (dtype_diff, len(byte_same), len(common)))
check("fp8.arena_shape", hn["arena"][0] == (16 * 1280, 1024), str(hn["arena"][:1]))
check("fp8.addressing_model", sh_new["addressing"]["model"] == "plane_major",
      sh_new["addressing"]["model"])
check("fp8.arena_bytes", gi_new.arena_bytes(sh_new) == 16 * 1280 * 1024,
      str(gi_new.arena_bytes(sh_new)))

# ============ 2. fp4 fixture build (the issue's failure case) ============
try:
    sh4 = table(gi_new, fp4)
    arr4 = gi_new.make_arrays(sh4)
    fp4_ok, fp4_err = True, ""
except Exception as e:
    fp4_ok, fp4_err = False, "%s: %s" % (type(e).__name__, e)
    traceback.print_exc()
check("fp4.builds", fp4_ok, fp4_err)
if fp4_ok:
    ad = sh4["addressing"]
    h = ad["plane"]["k"]
    check("fp4.addressing_model", ad["model"] == "pair_record", ad["model"])
    check("fp4.pos_bytes", ad["pos_bytes"] == 1104, str(ad["pos_bytes"]))
    check("fp4.arena_size", arr4["arena"].size == 11305408, str(arr4["arena"].size))
    check("fp4.k_plane", arr4["k_plane"].shape == (1280, 8, 128)
          and np.isfinite(arr4["k_plane"]).all(), str(arr4["k_plane"].shape))
    check("fp4.v_plane", arr4["v_plane"].shape == (1280, 8, 128)
          and np.isfinite(arr4["v_plane"]).all(), str(arr4["v_plane"].shape))
    views = orcl_new.arena_views(arr4["arena"].tobytes(), 1280, 7, sh4)
    fr = views["fp4_record"]
    check("fp4.fp4_record_finite",
          np.isfinite(fr["k"]).all() and np.isfinite(fr["v"]).all())
    rec0 = arr4["arena"][0:ad["pos_bytes"]]
    k0 = orcl_new.fp4_decode_row(rec0[0:h["payload"]],
                                 rec0[h["payload"]:h["payload"] + h["scale"]],
                                 h["group"])
    check("fp4.record_decode_finite", np.isfinite(k0).all() and k0.size == 1024,
          "size=%d" % k0.size)
    scales = np.asarray(rec0[h["payload"]:h["payload"] + h["scale"]], np.uint8)
    check("fp4.scale_bytes_valid", bool(((scales >= 120) & (scales <= 135)).all()),
          str(scales.tolist()))
    kbase = orcl_new.plane_addr(ad, 2 * 7, 0)
    vbase = orcl_new.plane_addr(ad, 2 * 7 + 1, 0)
    check("fp4.plane_addr_v", vbase - kbase == 528 and kbase == 7 * 1280 * 1104,
          "kbase=%d vbase=%d" % (kbase, vbase))
    # full record round-trip through the encode + decode pair (the K-pad fix)
    rng2 = np.random.default_rng(1234)
    kv = (rng2.standard_normal((8, 128)) * 3).astype(np.float16)
    rec, kd, vd = orcl_new.fp4_record_bytes(kv, kv, ad)
    drec = orcl_new.fp4_record_decode(rec, ad, None)
    check("fp4record.size", rec.size == 1104, str(rec.size))
    check("fp4record.pad_zero",
          bool((np.asarray(rec, np.uint8)[520:528] == 0).all()),
          str(np.asarray(rec, np.uint8)[520:528].tolist()))
    check("fp4record.decode_matches",
          np.array_equal(drec[0], kd) and np.array_equal(drec[1], vd))
    rec_scales = np.array([orcl_new.e8m0_to_float(int(b))
                           for b in np.asarray(rec, np.uint8)[512:520]])
    kbound = 0.25 * float(rec_scales.max()) + 1e-4
    kerr = float(np.abs(kd.astype(np.float32)
                        - kv.ravel().astype(np.float32)).max())
    check("fp4record.quant_error", kerr <= kbound,
          "err=%.4f bound=%.4f" % (kerr, kbound))

# ============ 3. clean REFUSEs, never a traceback ============
def capture_die(fn):
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        try:
            fn()
        except SystemExit as e:
            return buf.getvalue().strip() or str(e).strip()
    return None


ref_prog = ref["program"]
m1 = capture_die(lambda: gi_new.kv_addressing(ref_prog, pool=1280, pos_bytes=1024,
                                              element="f16"))
check("refuse.row_model_clean", m1 is not None and "ARENA_ROW_MODEL" in m1
      and "REFUSE" in m1, repr(m1))
m2 = capture_die(lambda: gi_new.kv_addressing(fp4["program"], pool=1280,
                                              pos_bytes=1024, element="f8E4M3"))
check("refuse.unknown_posbytes_clean", m2 is not None and "ARENA_ADDRESSING" in m2
      and "REFUSE" in m2, repr(m2))
old_fp4_fail = capture_die(lambda: table(gi_old, fp4))
if old_fp4_fail is None:
    try:
        table(gi_old, fp4)
        old_fp4_fail = "NO-ERROR (unexpected)"
    except SystemExit:
        old_fp4_fail = "exit (unexpected)"
    except Exception as e:
        old_fp4_fail = "EXC %s: %s" % (type(e).__name__, e)
check("refuse.old_code_failed_on_fp4", old_fp4_fail is not None
      and ("REFUSE" in str(old_fp4_fail) or "EXC" in str(old_fp4_fail)),
      repr(old_fp4_fail))

# ============ 4. e2m1/e8m0 units ============
vals = orcl_new.E2M1_VALUES
wide = [orcl_new.e2m1_widen_bytes(np.uint8(c))[0] for c in range(16)]
dec = orcl_new.gi.fp8_e4m3_decode(np.asarray(wide, np.uint8)).astype(np.float64)
check("e2m1.widen_matches_values", bool(np.array_equal(dec, vals)),
      str(dec.tolist()))
check("e8m0.unit", orcl_new.e8m0_to_float(127) == 1.0
      and orcl_new.e8m0_to_float(135) == 256.0)
r = capture_die(lambda: orcl_new.e8m0_to_float(0xFF))
check("e8m0.nan_refused", r is not None and "REFUSE" in r, repr(r))
r = capture_die(lambda: orcl_new.e2m1_widen_bytes(np.uint8(16)))
check("e2m1.range_refused", r is not None and "REFUSE" in r, repr(r))
rng = np.random.default_rng(42)
x = (rng.standard_normal(1024) * 4).astype(np.float16)
pay, scales = orcl_new.fp4_encode_row(x, 128)
check("fp4row.payload", pay.size == 512 and scales.size == 8,
      "%d/%d" % (pay.size, scales.size))
back = orcl_new.fp4_decode_row(pay, scales, 128)
d = np.abs(back.astype(np.float32) - x.astype(np.float32))
err = float(d.max())
smax = float(max(orcl_new.e8m0_to_float(int(s)) for s in scales))
worst = int(np.argmax(d))
check("fp4row.roundtrip", err <= 0.25 * smax + 1e-4,
      "max_err=%.4f bound=%.4f scales=%r x[%d]=%s"
      % (err, 0.25 * smax, scales.tolist(), worst, float(x[worst])))

print()
print("RESULT:", "ALL PASS" if not FAIL else "FAILURES: %r" % FAIL)
sys.exit(1 if FAIL else 0)
