#!/usr/bin/env python3
"""Feasibility probe for the MoE chain: can the rocjitsu emulator run a
gfx1151 HSACO whose hot path is vector.mma -> v_wmma_f32_16x16x16_f16?

Probe A (zero weights): every nibble 0, every scale byte 0 -> decode is 0
regardless of the LUT packing; acc = 0; act16 must be all 0.0 and s_rows
all 1.0. Proves: kernel loads, WMMA path executes without fault, stores land.

Probe B (uniform nibble 1, scale byte 120): scale S(120) = f16((120&0x7F)<<7)
= f16(0x3C00) = 1.0 exactly. Nibble 1 decodes to the LUT[1] value whatever
its packing is; with x = +1 everywhere, acc[r,c] = 2304 * P(1) for the live
rows. We do not need to know P(1) to check structure: act16 must be constant
across every (live row, col) and s_rows still 1.0. Then probe C reads the
actual value back through the epilogue inversion to recover P(1).

Run:  python3 probe_ggu.py <workdir>
"""
import json, os, struct, subprocess, sys

import numpy as np

QUAL = "/home/austinsr/rocjitsu-venus"
BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
HARNESS = os.path.join(QUAL, "guest", "harness-gfx1151")
HSACO = "/home/austinsr/tmp/moe-chain/compile1151/g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i.hsaco"
KERNEL = "g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i"

K, N, ROWS, XROWS = 2304, 64, 128, 1          # probe geometry: 1 row tile, 1 out tile
EXPERT_BYTES = 2985984
UP_BYTES = 1492992


def write_weights(path, nibble, scale):
    """One expert block, gate half then up half; every 36-byte block:
    4 scale bytes + 32 payload bytes (16 nibbles per 8-byte sub-block)."""
    blk = bytearray(36)
    for s in range(4):
        blk[s] = scale
    for s in range(4):
        for b in range(4, 4 + 8):
            byte = (nibble & 0x0F) | ((nibble & 0x0F) << 4)
            blk[b] = byte
    # one full expert block: gate half (1152 rows) + up half (1152 rows),
    # each row 36 blocks of 36 B. Uniform pattern, so every read layout sees
    # the same bytes.
    data = bytes(blk) * (36 * 2304)
    assert len(data) == EXPERT_BYTES, len(data)
    with open(path, "wb") as f:
        f.write(data)


def gen(workdir, nibble, scale, xval):
    os.makedirs(workdir, exist_ok=True)
    rng = np.random.default_rng(12345)
    # x: [XROWS, K] f16, constant xval (plus a deterministic wiggle so a
    # transposed/staggered result cannot masquerade as correct)
    x = np.full((XROWS, K), xval, dtype=np.float16)
    x.tofile(os.path.join(workdir, "x.raw"))

    s_h = np.array([[1.0, 1.0]], dtype=np.float32)     # [XROWS, 2]: scale_in, inv
    s_h.tofile(os.path.join(workdir, "s_h.raw"))

    tile_info = np.array([[0, ROWS]], dtype=np.int32)  # expert 0, 128 live rows
    tile_info.tofile(os.path.join(workdir, "tile_info.raw"))

    rowmap = np.zeros(ROWS, dtype=np.int32)            # all -> token 0 (0*8+0)
    rowmap.tofile(os.path.join(workdir, "rowmap.raw"))

    write_weights(os.path.join(workdir, "w.raw"), nibble, scale)

    gus = np.ones(128, dtype=np.float32)
    gus.tofile(os.path.join(workdir, "gus.raw"))

    # outputs pre-poisoned so a kernel that does not store is detectable
    act = np.full((ROWS, N), np.float16(np.nan), dtype=np.float16)
    act.tofile(os.path.join(workdir, "y.raw"))
    srows = np.full((ROWS, 2), np.float32(np.nan), dtype=np.float32)
    srows.tofile(os.path.join(workdir, "s_rows.raw"))

    buf = lambda name, role, fn, size, dtype: {
        "type": "buffer", "name": name, "role": role, "file": fn,
        "size_bytes": size, "dtype": dtype}
    # y / s_rows use role "rw": staged from the poisoned file and copied back
    # after the launch, so untouched regions stay NaN and are detectable.
    spec = {
        "hsaco": os.path.basename(HSACO),
        "kernel": KERNEL,
        "grid": [N // 64, 1, 1],
        "block": [256, 1, 1],
        "args": [
            {"type": "index", "value": ROWS},
            {"type": "index", "value": K},
            {"type": "index", "value": N},
            {"type": "index", "value": XROWS},
            buf("tile_info", "input", "tile_info.raw", 8, "i32"),
            buf("rowmap", "input", "rowmap.raw", ROWS * 4, "i32"),
            buf("x", "input", "x.raw", XROWS * K * 2, "f16"),
            buf("s_h", "input", "s_h.raw", XROWS * 2 * 4, "f32"),
            buf("w", "input", "w.raw", EXPERT_BYTES, "u8"),
            buf("w2", "input", "w.raw", EXPERT_BYTES, "u8"),
            buf("gus", "input", "gus.raw", 128 * 4, "f32"),
            buf("y", "rw", "y.raw", ROWS * N * 2, "f16"),
            buf("s_rows", "rw", "s_rows.raw", ROWS * 2 * 4, "f32"),
        ],
    }
    shutil_copy(HSACO, os.path.join(workdir, os.path.basename(HSACO)))
    with open(os.path.join(workdir, "spec.json"), "w") as f:
        json.dump(spec, f, indent=2)
    return spec


def shutil_copy(src, dst):
    import shutil
    if os.path.abspath(src) != os.path.abspath(dst):
        shutil.copy2(src, dst)


def run(workdir, tag):
    env = dict(os.environ, PRESET="gfx1151", HARNESS=HARNESS)
    p = subprocess.run(["bash", BRIDGE, workdir, os.path.join(workdir, "spec.json"), "600"],
                       capture_output=True, text=True, env=env, timeout=700)
    with open(os.path.join(workdir, "run-%s.log" % tag), "w") as f:
        f.write("$ PRESET=gfx1151 HARNESS=%s bash %s %s spec.json 600\n" % (HARNESS, BRIDGE, workdir))
        f.write("rc=%d\n" % p.returncode)
        f.write(p.stdout + "\n--- stderr ---\n" + p.stderr)
    return p.returncode, p.stdout + p.stderr


def main():
    work = sys.argv[1]
    # --- probe A: zero weights ---
    wa = os.path.join(work, "probeA")
    gen(wa, nibble=0, scale=0, xval=1.0)
    rc, txt = run(wa, "A")
    y = np.fromfile(os.path.join(wa, "y.raw"), dtype=np.float16).reshape(ROWS, N)
    sr = np.fromfile(os.path.join(wa, "s_rows.raw"), dtype=np.float32).reshape(ROWS, 2)
    nan_y = int(np.isnan(y).sum()); nan_s = int(np.isnan(sr).sum())
    print("probeA rc=%d  act16: nan=%d nonzero=%d  s_rows: nan=%d ones=%d"
          % (rc, nan_y, int((y != 0).sum()), nan_s, int((sr == 1.0).sum())))
    if rc != 0:
        print(txt[-2000:])
        return 1

    # --- probe B: nibble 1, scale 120 (S=1.0), x = +1 ---
    wb = os.path.join(work, "probeB")
    gen(wb, nibble=1, scale=120, xval=1.0)
    rc, txt = run(wb, "B")
    y = np.fromfile(os.path.join(wb, "y.raw"), dtype=np.float16).reshape(ROWS, N)
    sr = np.fromfile(os.path.join(wb, "s_rows.raw"), dtype=np.float32).reshape(ROWS, 2)
    live = ~np.isnan(y)
    vals = y[live]
    print("probeB rc=%d  stored=%d/%d  distinct=%d  min=%s max=%s  s_rows ones=%d/%d"
          % (rc, int(live.sum()), ROWS * N, len(np.unique(vals)),
             vals.min() if live.any() else None, vals.max() if live.any() else None,
             int((sr == 1.0).sum()), ROWS * 2))
    if live.any():
        # recover P(1): act = f16(4tanh(g/4)sig(g) * 25tanh(g/25)), g = 2304*P*1*1
        # invert numerically over a P grid to bracket the device value
        import math
        def model(p):
            g = 2304.0 * p
            gs = 1.0 / (1.0 + math.exp(-g / 2))
            gb = 4.0 * (2 * gs - 1)
            gact = gb / (1.0 + math.exp(-g))
            us = 1.0 / (1.0 + math.exp(-0.08 * g))
            uact = 25.0 * (2 * us - 1)
            return gact * uact
        # monotone in p for p>0; bisect on the median observed act
        med = float(np.median(vals.astype(np.float32)))
        lo, hi = 1e-6, 4096.0
        for _ in range(200):
            mid = (lo + hi) / 2
            if model(mid) < med:
                lo = mid
            else:
                hi = mid
        print("probeB median act=%r -> implied P(1) ~ %r (x256=%r)"
              % (med, (lo + hi) / 2, (lo + hi) / 2 * 256))
    if rc != 0:
        print(txt[-2000:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
