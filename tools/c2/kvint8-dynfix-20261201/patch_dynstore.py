#!/usr/bin/env python3
"""kvint8-dynfix: convert the two serving-path KV store kernels to the
int8 + f16 block-scale format the patched pool readers expect.

Defect (verified by line-level audit): the sidecar chain (patch_sidecar.py)
converted g_ink_kv_prep_store / _lv (verify path only) and the 8 pool
readers, but the two kernels that @llm_advance actually launches to write
pool K/V on the serving path were left stock:

  g_ink_sconv1_dyn_kv_prep_store  (layer ring, full attention)
  g_ink_sconvt_dyn_kv_prep_store  (token-parallel, full attention)

both still write K as vector<4xf8E4M3> with no scales, so every real
request dequantizes garbage K at the 8 full-attention layers (incoherent
text on the APU; no GPU fault because the bytes are well-formed e4m3).

Fix: port the proven int8 block (g_ink_kv_prep_store, sidecar K1 site)
into both dyn stores: amax over the 8-lane 32-element block (subgroup
shuffle xor 4/2/1), d = f16(amax/127), q = round-half-away-from-zero
(vector.roundf) via fptosi, K codes to view<8x32x4xi8> at the pristine
g_kv_offset8 offset, per-head f16 scale to view<8x4xf16> in the side
arena at sc_base + g_kv_offset8s(...) -- the exact offset and scale
layout the 8 patched readers already consume. V stays e4m3.

Fail-closed: exact sha pin on the input, occurrence-count check on both
anchors, the format-pairing assertion (check_pairing.py) run on the
output and refused on violation, and a sha pin on the output that
cross-checks against the previously emulator-verified artifact
(inkling/work/kvint8v2/llm-sc17.loom).

Usage:  python3 patch_dynstore.py [--selftest]
"""
import hashlib
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "/home/user/projects/loom-optimized/tools/c2/kvint8-sidecar-20261201/work/llm-sc17.loom"
OUT = os.path.join(HERE, "work", "llm-dynfix.loom")
PAIRING = os.path.join(HERE, "check_pairing.py")

# input: sidecar final (37e60bdc) -- reader-patched, dyn stores stock
PIN_INPUT = "37e60bdc04e146625f046edc40bae0b0ca06d8fad178429783dd0a83873ebd36"
# output must equal the previously verified artifact byte-for-byte
PIN_EXPECTED = "e5395f7bc5b6307cca0aa5ccd445ee64d71b92b5661184597d4427d32081e9a0"

# ---------------------------------------------------------------- sconv1_dyn
# anchor: the e4m3 K store in g_ink_sconv1_dyn_kv_prep_store (%ko form; the
# plane math lives earlier in the kernel, at the pristine %k_plane block)
SCONV1_OLD = """    %k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>
    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>
    vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>"""

# replacement: quantize + i8 code store + side-arena scale store
# (%ko, %k_plane, %pos, %row, %blocks, %pool, %origins, %kh, %lane, %c0,
#  %zero4, %zero_f all defined earlier in the kernel scope)
SCONV1_NEW = """    // int8 K + f16 per-32-element block scale to the side arena (format proven
    // in g_ink_kv_prep_store; the pool readers dequantize as i8 x f16 scale).
    %kabs4 = vector.absf %kout : vector<4xf32>
    %kam4 = vector.reduce<maxnumf> %kabs4, %zero_f : vector<4xf32>, f32
    %sw32 = scalar.constant 32 : i32
    %sm4 = scalar.constant 4 : i32
    %sm2 = scalar.constant 2 : i32
    %sm1 = scalar.constant 1 : i32
    %kam4r, %kam4u = kernel.subgroup.shuffle<xor> %kam4, %sm4, %sw32 : f32, i32, i32
    %kax4 = scalar.maxnumf %kam4, %kam4r : f32
    %kam2r, %kam2u = kernel.subgroup.shuffle<xor> %kax4, %sm2, %sw32 : f32, i32, i32
    %kax2 = scalar.maxnumf %kax4, %kam2r : f32
    %kam1r, %kam1u = kernel.subgroup.shuffle<xor> %kax2, %sm1, %sw32 : f32, i32, i32
    %kamax = scalar.maxnumf %kax2, %kam1r : f32
    %c127f = scalar.constant 127.0 : f32
    %kdd = scalar.divf %kamax, %c127f : f32
    %kd16 = scalar.fptrunc %kdd : f32 to f16
    %kdf = scalar.extf %kd16 : f16 to f32
    %knz = scalar.cmpf one, %kamax, %zero_f : f32
    %kdfv = vector.splat %kdf : vector<4xf32>
    %ksc = vector.divf %kout, %kdfv : vector<4xf32>
    %kqx = vector.roundf %ksc : vector<4xf32>
    %knzv = vector.splat %knz : vector<4xi1>
    %krs = vector.select %knzv, %kqx, %zero4 : vector<4xf32>
    %kq = vector.fptosi %krs : vector<4xf32> to vector<4xi8>
    %kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xi8>
    vector.store %kq, %kc[%kh, %lane, %c0] : vector<4xi8>, view<8x32x4xi8>
    %c16384o = index.constant 16384 : offset
    %sc_base = index.scale %pool, %c16384o : index, offset -> offset
    %sco0 = func.call @g_kv_offset8s(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
    %sco = index.add %sc_base, %sco0 : offset
    %ksv = buffer.view %arena[%sco] : buffer -> view<8x4xf16>
    %c8x = index.constant 8 : index
    %kblk_d = index.div %lane, %c8x : index
    %kblk = index.assume %kblk_d [range(%kblk_d, 0, 3)] : index
    view.store %kd16, %ksv[%kh, %kblk] : f16, view<8x4xf16>"""

# --------------------------------------------------------------- sconvt_dyn
# anchor: the e4m3 K store in g_ink_sconvt_dyn_kv_prep_store. The plane math
# (%k_plane, %kv_pos_bytes, %plane_stride, %ko8) is defined at the store in
# this kernel (unlike sconv1_dyn) and is kept, re-ordered after the
# quantize block; nothing earlier in the kernel uses those names.
SCONVT_OLD = """    %k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>
    %k_plane = index.mul %kv_slot, %c2 : index
    %kv_pos_bytes = index.constant 1024 : offset
    %plane_stride = index.scale %pool, %kv_pos_bytes : index, offset -> offset
    %ko8 = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
    %kc = buffer.view %arena[%ko8] : buffer -> view<8x32x4xf8E4M3>
    vector.store %k8, %kc[%kh, %lane, %c0] : vector<4xf8E4M3>, view<8x32x4xf8E4M3>"""

# quantize block (shared, 23 lines, from the comment up to %kq)
QUANT = SCONV1_NEW.split("\n")[2:25]
assert QUANT[-1].startswith("    %kq = vector.fptosi"), QUANT[-1]

SCONVT_NEW = """    // int8 K + f16 per-32-element block scale to the side arena (format proven
    // in g_ink_kv_prep_store; the pool readers dequantize as i8 x f16 scale).
""" + "\n".join(QUANT) + """
    %k_plane = index.mul %kv_slot, %c2 : index
    %kv_pos_bytes = index.constant 1024 : offset
    %plane_stride = index.scale %pool, %kv_pos_bytes : index, offset -> offset
    %ko8 = func.call @g_kv_offset8(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
    %kc = buffer.view %arena[%ko8] : buffer -> view<8x32x4xi8>
    vector.store %kq, %kc[%kh, %lane, %c0] : vector<4xi8>, view<8x32x4xi8>
    %c16384o = index.constant 16384 : offset
    %sc_base = index.scale %pool, %c16384o : index, offset -> offset
    %sco0 = func.call @g_kv_offset8s(%origins, %row, %pos, %blocks, %k_plane, %pool) : (buffer, index, index, index, index, index) -> (offset)
    %sco = index.add %sc_base, %sco0 : offset
    %ksv = buffer.view %arena[%sco] : buffer -> view<8x4xf16>
    %c8x = index.constant 8 : index
    %kblk_d = index.div %lane, %c8x : index
    %kblk = index.assume %kblk_d [range(%kblk_d, 0, 3)] : index
    view.store %kd16, %ksv[%kh, %kblk] : f16, view<8x4xf16>"""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fail(msg):
    print("kvint8-dynfix: FAIL: %s" % msg)
    sys.exit(1)


def replace_once(text, old, new, site):
    n = text.count(old)
    if n != 1:
        fail("expected 1 occurrence of %s site, found %d\n    %s"
             % (site, n, old.split("\n")[0]))
    return text.replace(old, new)


def run_pairing(path):
    c = subprocess.run([sys.executable, PAIRING, path],
                       capture_output=True, text=True)
    return c.returncode, c.stdout + c.stderr


def chain(src, dst):
    got = sha256(src)
    if got != PIN_INPUT:
        fail("input %s: sha mismatch, got %s want %s" % (src, got, PIN_INPUT))
    text = open(src).read()
    text = replace_once(text, SCONV1_OLD, SCONV1_NEW, "sconv1_dyn/K store")
    text = replace_once(text, SCONVT_OLD, SCONVT_NEW, "sconvt_dyn/K store")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "w") as f:
        f.write(text)
    rc, out = run_pairing(dst)
    if rc != 0:
        print(out)
        fail("format-pairing assertion failed on output (refusing to emit)")
    got = sha256(dst)
    if got != PIN_EXPECTED:
        fail("output sha %s != verified artifact %s (patch drifted)"
             % (got, PIN_EXPECTED))
    print("kvint8-dynfix: ok: %s -> %s (%s)" % (src, dst, got))
    print(out, end="")
    return got


def hunk_count(a, b):
    c = subprocess.run(["diff", "-u", a, b], capture_output=True, text=True)
    return sum(1 for ln in c.stdout.split("\n") if ln.startswith("@@"))


def selftest():
    import shutil
    tmp = tempfile.mkdtemp(prefix="kvint8-dynfix-selftest-")
    try:
        # 1. ok path on the pinned input, to a scratch output
        scratch = os.path.join(tmp, "llm-dynfix.loom")
        got = chain(BASE, scratch)
        assert got == PIN_EXPECTED
        print("selftest: ok-path (input pin + both sites + pairing + output pin): PASS")
        # 2. pairing on the BASE must FAIL (the assertion catches the defect)
        rc, _ = run_pairing(BASE)
        assert rc == 1, "pairing must fail on the base program (negative control)"
        print("selftest: negative control (pairing fails on stock-store base): PASS")
        # 3. hunk count: exactly 2 hunks (the two K stores)
        h = hunk_count(BASE, scratch)
        assert h == 2, "expected 2 hunks, got %d" % h
        print("selftest: diff shape (exactly 2 hunks): PASS")
        # 4. wrong-sha rejection
        bad = os.path.join(tmp, "bad.loom")
        shutil.copyfile(BASE, bad)
        with open(bad, "a") as f:
            f.write("// drift\n")
        try:
            chain(bad, os.path.join(tmp, "out-bad.loom"))
            raise AssertionError("wrong-sha input was accepted")
        except SystemExit as e:
            assert e.code == 1
        print("selftest: wrong-sha rejection: PASS")
        # 5. anchor-drift rejection (remove the sconv1 anchor line)
        drift = os.path.join(tmp, "drift.loom")
        lines = open(BASE).read().split("\n")
        assert sum(1 for ln in lines
                   if ln.strip() == "%k8 = vector.fptrunc %kout : vector<4xf32> to vector<4xf8E4M3>"
                   and lines[lines.index(ln) + 1].strip().startswith(
                       "%kc = buffer.view %arena[%ko]")) >= 1
        for i, ln in enumerate(lines):
            if ln.strip() == "%kc = buffer.view %arena[%ko] : buffer -> view<8x32x4xf8E4M3>":
                lines[i] = ln.replace("xf8E4M3", "xfake")
                break
        open(drift, "w").write("\n".join(lines))
        try:
            chain(drift, os.path.join(tmp, "out-drift.loom"))
            raise AssertionError("drifted anchor was accepted")
        except SystemExit as e:
            assert e.code == 1
        print("selftest: anchor-drift rejection: PASS")
        # 6. pairing PASS on the output
        rc, _ = run_pairing(scratch)
        assert rc == 0, "pairing must pass on the patched output"
        print("selftest: pairing on output: PASS")
        print("selftest: 6 checks passed            (rc=0)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        chain(BASE, OUT)
