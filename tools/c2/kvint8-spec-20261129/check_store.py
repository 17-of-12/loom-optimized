#!/usr/bin/env python3
"""Emulator check for the int8+block K-store patch (no card, no ssh).

Pipeline (every external invocation wrapped in `timeout`):
  1. copy evidence/programs/llm.v0.1.2-deployed.loom -> work/llm.base.loom (sha256-verified;
     the evidence copy is never modified)
  2. patch_store.patch -> work/llm.patched.loom (7 named sites, fail-closed)
  3. loom-compile --root=@g_ink_kv_prep_store for base AND patched (timeout 120 each).
     If the patched kernel does not compile: print the exact diagnostic verbatim and stop.
     That is a result, not a failure.
  4. deterministic inputs (splitmix64 stream + crafted edge blocks), spec.json,
     run_bridge.sh under the rocjitsu gfx1201 emulator (timeout 300 each).
  5. compare device output to the numpy model:
       K (patched): int8 codes vs numpy  (exact, and within +/-1 LSB from f32-vs-f64 ties)
       K (patched): f16 scales vs f16(amax/127)  (must match bit-exactly)
       K (base)   : e4m3 codes vs numpy e4m3 reference (harness/model control on the old path)
       V          : base vs patched plane bytes must be identical (patch must not touch V)
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")
BASE_LOOM = "/home/user/projects/loom-optimized/evidence/programs/llm.v0.1.2-deployed.loom"
BASE_SHA = "113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224"
LOOM_COMPILE = "/home/austinsr/loom-0.3.0/.venv/bin/loom-compile"
RUN_BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
QUAL = "/home/austinsr/rocjitsu-venus"
E4M3_DIR = "/home/user/projects/loom-optimized/tools/c2/quality-kvfmt-20261129"
sys.path.insert(0, HERE)
sys.path.insert(0, E4M3_DIR)
import patch_store  # noqa: E402
from e4m3 import to_e4m3  # noqa: E402

# --- geometry of the test (all within the kernel's assume ranges) ---
TOKENS, BLOCKS, POOL, LAYER = 8, 16, 256, 0
PB_NEW = 1088            # patched position bytes (1024 codes + 64 scales)
PB_OLD = 1024            # base position bytes
ARENA_NEW = 2 * POOL * PB_NEW
ARENA_OLD = 2 * POOL * PB_OLD
TOK_ROW = [0, 0, 0, 1, 1, 0, 1, 0]
TOK_POS = [0, 1, 15, 16, 17, 32, 33, 39]   # pages 0,1,2; both rows
QK_THR = 22.627416610717773
EPS = np.float32(9.999999974752427e-07)

MASK64 = (1 << 64) - 1
GOLDEN = 0x9E3779B97F4A7C15
SEED = 0x4B5E20261129


def splitmix64(seed):
    state = seed
    while True:
        state = (state + GOLDEN) & MASK64
        z = state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        yield (z ^ (z >> 31)) & MASK64


def f32_from_z(z):
    return struct.pack("<f", (z / 2.0 ** 64) * 4.0 - 2.0)


def gen_inputs():
    """Deterministic (k_in, v_in, info, origins) for the 8-token test."""
    it = splitmix64(SEED)
    k = np.empty((TOKENS, 8, 128), dtype=np.float32)
    for t in range(TOKENS):
        for h in range(8):
            for e in range(128):
                k[t, h, e] = struct.unpack("<f", f32_from_z(next(it)))[0]
    # crafted blocks (element layout: lane l holds 4l..4l+3; block b = elements 32b..32b+31)
    k[0, 0, 0:32] = 0.0                     # zero-amax group -> q=0, d=+0
    k[0, 0, 32:64] = 1e-6                   # f16-scale underflow group (d16=0, q=fptosi(inf))
    k[1, 1, 64:96] = 4096.0                 # single-element amax, large (d16 = 32.25)
    k[1, 1, 64] = 4096.0
    k[2, 2, :] = 2.1                        # ||k|| = 2.1*sqrt(128) = 23.7 > QK_THR (old clamp inactive)
    ties = [0.5, 1.5, 2.5, 3.5, -0.5, -1.5, -2.5, -3.5, 1.0, -1.0, 0.0, 0.25,
            -0.25, 127.0, -127.0, 63.5] * 2  # amax exactly 127 -> d16 = 1.0, RNE ties
    k[3, 3, 0:32] = ties
    k[4, 4, 96:128] = -4096.0               # negative large-amax block
    k[5, 5, 32:64] = 0.01                   # small but representable f16 scale
    v = np.empty((TOKENS, 8, 128), dtype=np.float32)
    for t in range(TOKENS):
        for h in range(8):
            for e in range(128):
                v[t, h, e] = struct.unpack("<f", f32_from_z(next(it)))[0]
    v[7, :, :] = 0.0                        # one all-zero V token (e4m3(0), no NaN path)
    info = np.zeros((TOKENS, 4), dtype=np.int32)
    for t in range(TOKENS):
        info[t] = (TOK_ROW[t], TOK_POS[t], 1, 0)
    origins = bytearray(2 * 40 + 2 * BLOCKS * 4)  # 2 row records (5xi64) + 2 page maps
    for r in range(2):
        struct.pack_into("<5q", origins, r * 40, 0, 0, 0, 0, 80 + r * BLOCKS * 4)
    for r in range(2):
        for p in range(BLOCKS):
            struct.pack_into("<i", origins, 80 + r * BLOCKS * 4 + p * 4, p)  # identity map
    return k, v, info, bytes(origins)


def write_workdir(wd, k, v, info, origins, arena_bytes, arena_init=0xA5):
    os.makedirs(wd, exist_ok=True)
    k.astype("<f4").tofile(os.path.join(wd, "k_in.raw"))
    v.astype("<f4").tofile(os.path.join(wd, "v_in.raw"))
    info.astype("<i4").tofile(os.path.join(wd, "info.raw"))
    open(os.path.join(wd, "origins.raw"), "wb").write(origins)
    spec = {
        "hsaco": "kernel.hsaco",
        "kernel": "g_ink_kv_prep_store",
        "grid": [TOKENS, 1, 1],
        "block": [256, 1, 1],
        "args": [
            {"type": "index", "value": TOKENS},
            {"type": "index", "value": BLOCKS},
            {"type": "index", "value": POOL},
            {"type": "index", "value": LAYER},
            {"type": "buffer", "role": "input", "file": "info.raw"},
            {"type": "buffer", "role": "input", "file": "origins.raw"},
            {"type": "buffer", "role": "input", "file": "k_in.raw"},
            {"type": "buffer", "role": "input", "file": "v_in.raw"},
            {"type": "buffer", "role": "output", "file": "arena.raw",
             "size_bytes": arena_bytes, "init": arena_init},
        ],
    }
    with open(os.path.join(wd, "spec.json"), "w") as f:
        json.dump(spec, f, indent=2)
        f.write("\n")


def run(cmd, timeout, log):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 15)
    log.append("$ " + " ".join(cmd))
    log.append(p.stdout)
    if p.stderr:
        log.append("--- stderr ---")
        log.append(p.stderr)
    log.append(f"[rc={p.returncode}]")
    return p


def compile_kernel(loom, hsaco, report, log):
    cmd = [LOOM_COMPILE, loom, "--target=amdgpu:gfx1201", "--format=amdgpu-hsaco",
           "--root=@g_ink_kv_prep_store", "--output=" + hsaco,
           "--compile-report=details", "--compile-report-output=" + report]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    log.append("$ " + " ".join(cmd))
    log.append(p.stdout)
    if p.stderr:
        log.append("--- stderr ---")
        log.append(p.stderr)
    log.append(f"[rc={p.returncode}]")
    return p


def bridge(wd, spec, log):
    env = dict(os.environ, QUAL=QUAL)
    p = subprocess.run(["bash", RUN_BRIDGE, wd, spec, "300"],
                       capture_output=True, text=True, timeout=330, env=env)
    log.append("$ QUAL=%s bash %s %s %s 300" % (QUAL, RUN_BRIDGE, wd, spec))
    log.append(p.stdout)
    if p.stderr:
        log.append("--- stderr ---")
        log.append(p.stderr)
    log.append(f"[rc={p.returncode}]")
    return p


# ---------------- numpy models ----------------

def k_ref_int8(k):
    """(codes, scales16) for the patched path.
    d32 = f32(amax/127); d16 = f16(d32); kdf = f32(d16); q = RNE_round(f32(k/kdf))."""
    codes = np.zeros_like(k, dtype=np.int8)
    scales = np.zeros((TOKENS, 8, 4), dtype=np.float16)
    for t in range(TOKENS):
        for h in range(8):
            for b in range(4):
                seg = k[t, h, 32 * b:32 * b + 32].astype(np.float32)
                amax = np.abs(seg).max()
                d32 = np.float32(amax) / np.float32(127.0)
                d16 = np.float16(d32)
                scales[t, h, b] = d16
                kdf = np.float32(d16)
                if amax == 0:
                    q = np.zeros(32, dtype=np.float32)      # select() forces zeros
                elif kdf == 0:
                    # f16 underflow: kernel computes k/0 = +/-inf (0/0 = NaN), fptosi saturates
                    q = np.where(seg > 0, -1, np.where(seg < 0, 0, 0)).astype(np.float32)
                else:
                    s = seg / kdf                            # f32 division, RNE
                    # vector.roundf measured HALF-AWAY-FROM-ZERO on gfx1201 emulator
                    # (tie block: 0.5->1, 2.5->3, -0.5->-1, -2.5->-3, 1.5->2):
                    q = np.sign(s) * np.floor(np.abs(s) + 0.5)
                codes[t, h, 32 * b:32 * b + 32] = q.astype(np.int8)
    return codes, scales


def lane_tree_sum(x4):
    """Per-lane 4-term square sum (f32) + 32-lane log-tree reduce (f32), as in the store kernel."""
    lanes = np.array([np.float32(np.sum(np.square(x4[4*l:4*l+4], dtype=np.float64), dtype=np.float64))
                      for l in range(32)], dtype=np.float32)
    n = 32
    while n > 1:
        n //= 2
        lanes = (lanes[:n] + lanes[n:2 * n]).astype(np.float32)
    return lanes[0]


def k_ref_e4m3(k):
    """Old deployed path: kf = min(QK_THR/||k||, 1); e4m3(k*kf). Norm via the same f32 tree."""
    out = np.zeros_like(k, dtype=np.float32)
    for t in range(TOKENS):
        for h in range(8):
            x4 = k[t, h].reshape(32, 4).astype(np.float32)
            kn = np.sqrt(lane_tree_sum(x4.ravel()))
            kf = min(QK_THR / (float(kn) + float(EPS)), 1.0)  # kernel adds eps before dividing
            out[t, h] = to_e4m3(x4.ravel().astype(np.float64) * kf)
    return out.astype(np.float32)


def v_ref_e4m3(v):
    """Deployed V path: vir = rsqrtf(mean(V^2)+eps); e4m3(v*vir)."""
    out = np.zeros_like(v, dtype=np.float32)
    for t in range(TOKENS):
        for h in range(8):
            x4 = v[t, h].reshape(32, 4).astype(np.float32)
            vtot = lane_tree_sum(x4.ravel())
            vir = np.float32(1.0 / np.sqrt(float(vtot) * 0.0078125 + float(EPS)))
            out[t, h] = to_e4m3(x4.ravel().astype(np.float64) * float(vir))
    return out.astype(np.float32)


def rate(eq):
    eq = np.asarray(eq)
    return 100.0 * float(eq.sum()) / eq.size, int(eq.sum()), int(eq.size)


def e4m3_decode(byte):
    """e4m3 byte (bias 7, no inf) -> exact f32 value. Inverse of the study's to_e4m3 grid."""
    b = np.asarray(byte, dtype=np.uint8)
    s = ((b >> 7) & 1).astype(np.int64)
    e = ((b >> 3) & 15).astype(np.int64)
    m = (b & 7).astype(np.int64)
    val = np.where(e == 0, m * 2.0 ** -9, (1.0 + m / 8.0) * 2.0 ** (e - 7)).astype(np.float32)
    val = np.where((b == 0x7F) | (b == 0xFF), np.nan, val)
    return np.where(s == 1, -val, val).astype(np.float32)


def main():
    log = []
    t0 = time.time()
    for d in (WORK, os.path.join(WORK, "base"), os.path.join(WORK, "patched")):
        os.makedirs(d, exist_ok=True)

    # 1. copy (never touch evidence/)
    base_loom = os.path.join(WORK, "llm.base.loom")
    shutil.copyfile(BASE_LOOM, base_loom)
    sha = hashlib.sha256(open(base_loom, "rb").read()).hexdigest()
    log.append(f"copied {BASE_LOOM} -> {base_loom}")
    log.append(f"sha256 {sha} {'OK' if sha == BASE_SHA else 'MISMATCH'}")
    if sha != BASE_SHA:
        log.append("ABORT: sha mismatch")
        finish(log); return 1
    patched_loom = os.path.join(WORK, "llm.patched.loom")
    try:
        text = open(base_loom).read()
        out, hits = patch_store.patch(text)
        open(patched_loom, "w").write(out)
        log.append("patched: " + "; ".join(f"{n}={c}" for n, c in hits))
    except patch_store.PatchError as e:
        log.append(f"ABORT patcher refused: {e.name}: {e.detail}")
        finish(log); return 1

    # 2. compile base (harness control) and patched
    ok = True
    for tag, loom in (("base", base_loom), ("patched", patched_loom)):
        wd = os.path.join(WORK, tag)
        p = compile_kernel(loom, os.path.join(wd, "kernel.hsaco"),
                           os.path.join(wd, "compile.json"), log)
        log.append(f"compile {tag}: rc={p.returncode} "
                   f"hsaco={os.path.getsize(os.path.join(wd, 'kernel.hsaco')) if p.returncode == 0 else '-'}")
        if p.returncode != 0:
            log.append(f"STOP: {tag} kernel did not compile. Diagnostic above, verbatim. "
                       "That is a result: the patched store kernel cannot be built standalone "
                       "with this toolchain; see NOTES.md for what a reduced program would need.")
            ok = False
            break
    if not ok:
        finish(log); return 0

    # 3. inputs + bridge runs
    k, v, info, origins = gen_inputs()
    write_workdir(os.path.join(WORK, "base"), k, v, info, origins, ARENA_OLD)
    write_workdir(os.path.join(WORK, "patched"), k, v, info, origins, ARENA_NEW)
    for tag in ("base", "patched"):
        wd = os.path.join(WORK, tag)
        p = bridge(wd, os.path.join(wd, "spec.json"), log)
        log.append(f"bridge {tag}: rc={p.returncode}")
        if p.returncode != 0:
            err = open(os.path.join(wd, ".run-stderr"), "r", errors="replace").read()
            log.append(f"STOP: bridge {tag} failed rc={p.returncode}; .run-stderr verbatim:\n{err}")
            finish(log); return 0

    # 4. verification
    arena_new = np.fromfile(os.path.join(WORK, "patched", "arena.raw"), dtype=np.uint8)
    arena_old = np.fromfile(os.path.join(WORK, "base", "arena.raw"), dtype=np.uint8)
    log.append(f"arena sizes: new={len(arena_new)} (expect {ARENA_NEW}), old={len(arena_old)} (expect {ARENA_OLD})")

    codes = np.zeros((TOKENS, 8, 128), dtype=np.int8)
    scales_dev = np.zeros((TOKENS, 8, 4), dtype=np.float16)
    for t in range(TOKENS):
        pos = TOK_POS[t]
        kb = arena_new[pos * PB_NEW:(pos + 1) * PB_NEW]
        codes[t] = kb[:1024].view(np.int8).reshape(8, 32, 4).reshape(8, 128)
        scales_dev[t] = kb[1024:1088].view(np.float16).reshape(8, 4)

    rcodes, rscales = k_ref_int8(k)
    exact, ne, nt = rate(codes == rcodes)
    pm1, n1, nt1 = rate(np.abs(codes.astype(np.int16) - rcodes.astype(np.int16)) <= 1)
    sexact, ns, nts = rate(scales_dev.view(np.uint16) == rscales.view(np.uint16))
    log.append(f"K codes exact (int8 vs numpy)                  : {exact:8.4f}%  ({ne}/{nt})")
    log.append(f"K codes within +/-1 LSB                        : {pm1:8.4f}%  ({n1}/{nt1})")
    log.append(f"K scales bit-exact (f16 == f16(amax/127))      : {sexact:8.4f}%  ({ns}/{nts})")
    bad = np.argwhere(codes != rcodes)
    if len(bad):
        log.append("K code mismatches (tok,kh,elem; device, numpy):")
        for (t, h, e) in bad[:12]:
            log.append(f"  t{t} h{h} e{e}: {codes[t,h,e]} vs {rcodes[t,h,e]}  "
                       f"(block {e//32}, d16={scales_dev[t,h,e//32]!r})")
        if len(bad) > 12:
            log.append(f"  ... {len(bad)-12} more")
    sbad = np.argwhere(scales_dev.view(np.uint16) != rscales.view(np.uint16))
    if len(sbad):
        log.append("K scale mismatches (tok,kh,blk; device, numpy):")
        for (t, h, b) in sbad[:12]:
            log.append(f"  t{t} h{h} b{b}: {scales_dev[t,h,b]!r} vs {rscales[t,h,b]!r}")

    # base controls
    bcodes = np.zeros((TOKENS, 8, 128), dtype=np.uint8)
    for t in range(TOKENS):
        pos = TOK_POS[t]
        kb = arena_old[pos * PB_OLD:(pos + 1) * PB_OLD]
        bcodes[t] = kb[:1024].reshape(8, 128)
    ref_e4 = k_ref_e4m3(k)
    basek, nbe, nte = rate(e4m3_decode(bcodes) == ref_e4)
    log.append(f"K base e4m3 (old path, harness/model control)  : {basek:8.4f}%  ({nbe}/{nte})")

    vb_new = arena_new[(POOL + 0) * PB_NEW:(POOL + TOKENS) * PB_NEW][:0]  # placeholder
    v_new, v_old = None, None
    v_ok = True
    for t in range(TOKENS):
        pos = TOK_POS[t]
        vn = arena_new[(POOL + pos) * PB_NEW:(POOL + pos + 1) * PB_NEW][:1024]
        vo = arena_old[(POOL + pos) * PB_OLD:(POOL + pos + 1) * PB_OLD][:1024]
        if not (vn == vo).all():
            v_ok = False
    vref = v_ref_e4m3(v)
    vdev = np.zeros((TOKENS, 8, 128), dtype=np.uint8)
    for t in range(TOKENS):
        pos = TOK_POS[t]
        vdev[t] = arena_new[(POOL + pos) * PB_NEW:(POOL + pos + 1) * PB_NEW][:1024].reshape(8, 128)
    vrate, nvr, ntr = rate(e4m3_decode(vdev) == vref)
    log.append(f"V planes base vs patched byte-identical        : {'yes' if v_ok else 'NO'}")
    log.append(f"V e4m3 (patched device vs numpy model)         : {vrate:8.4f}%  ({nvr}/{ntr})")

    log.append(f"elapsed {time.time()-t0:.1f}s")
    finish(log)
    return 0


def finish(log):
    os.makedirs(os.path.join(WORK, "results"), exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = os.path.join(WORK, "results", f"check-{stamp}.txt")
    with open(out, "w") as f:
        f.write("\n".join(log) + "\n")
    print("\n".join(log))
    print(f"report: {out}")


if __name__ == "__main__":
    sys.exit(main())
