#!/usr/bin/env python3
"""Probe D: recover the NVFP4 decode mapping and value table through gdn's
linear epilogue (no softcap): ys[prow,c] = f16(acc * s_rows[prow,1] * gus).

D1 (position -> k mapping): act row r (r<16) is one-hot at k=r; weight row c
    (c<16) carries a single nibble of value 1 at position pos(c):
        c even -> low  nibble of byte 4 + c/2
        c odd  -> high nibble of byte 4 + (c-1)/2
    Then ys[r,c] = P(1) iff r == pi(pos(c)), else 0. Reading the nonzero row
    per column recovers pi for the 16 sub-block-0 payload positions, and the
    nonzero value is P(1) at scale byte 120 (S = f16(0x3C00) = 1.0).

D2 (value table): act row 0 one-hot at the k that D1 maps from a known
    position; weight row c carries nibble value (c mod 16) at that position.
    ys[0,c] = P(c mod 16): the full 16-entry table at S = 1.0.

D3 (scale model): nibble 1 at the D1 position, scale byte b in {0,1,64,120,
    126,127}: ys = f16(P(1) * S(b)) checks S(b) = f16((b&0x7F)<<7), b==127->0,
    including the subnormal/zero cases.

Run:  python3 probe_decode.py <workdir>
"""
import json, os, shutil, subprocess, sys

import numpy as np

QUAL = "/home/austinsr/rocjitsu-venus"
BRIDGE = "/home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh"
HARNESS = os.path.join(QUAL, "guest", "harness-gfx1151")
HSACO = "/home/austinsr/tmp/moe-chain/compile1151/g_moe_gdn_nvfp4_sc_f16o_k1152_m128i.hsaco"
KERNEL = "g_moe_gdn_nvfp4_sc_f16o_k1152_m128i"

ROWS, K, N, XROWS = 128, 1152, 2304, 128
EXPERT_BYTES = 1492992
SCALE = 120


def pos_byte_lowhigh(c):
    """D1 position layout: c even -> low nibble of byte 4+c/2;
    c odd -> high nibble of byte 4+(c-1)/2."""
    if c % 2 == 0:
        return 4 + c // 2, "lo"
    return 4 + (c - 1) // 2, "hi"


def set_nibble(blk36, byte_pos, high, value):
    if high:
        blk36[byte_pos] = (blk36[byte_pos] & 0x0F) | ((value & 0x0F) << 4)
    else:
        blk36[byte_pos] = (blk36[byte_pos] & 0xF0) | (value & 0x0F)


def build_weights(rows_spec):
    """rows_spec: dict row_index -> list of (byte_pos, high, value) within
    block 0; every other byte of the expert block is 0 except block-0 scale
    bytes which are SCALE."""
    out = bytearray(EXPERT_BYTES)
    for c, nibbles in rows_spec.items():
        base = c * 648                       # row_bytes = 18 blocks * 36 B
        blk = out[base:base + 36]
        for s in range(4):
            blk[s] = SCALE
        for byte_pos, high, value in nibbles:
            set_nibble(blk, byte_pos, high, value)
        out[base:base + 36] = blk
    return bytes(out)


def run_case(work, tag, act, weights, extra_note=""):
    wd = os.path.join(work, tag)
    os.makedirs(wd, exist_ok=True)
    act.astype(np.float16).tofile(os.path.join(wd, "act16.raw"))
    np.ones((ROWS, 2), dtype=np.float32).tofile(os.path.join(wd, "s_rows.raw"))
    np.array([[0, ROWS]], dtype=np.int32).tofile(os.path.join(wd, "tile_info.raw"))
    np.zeros(ROWS, dtype=np.int32).tofile(os.path.join(wd, "rowmap.raw"))
    with open(os.path.join(wd, "w.raw"), "wb") as f:
        f.write(weights)
    g = np.zeros(128, dtype=np.float32); g[0] = 1.0
    g.tofile(os.path.join(wd, "gus.raw"))
    np.full((ROWS, N), np.float16(np.nan), dtype=np.float16).tofile(os.path.join(wd, "ys.raw"))
    if not os.path.exists(os.path.join(wd, os.path.basename(HSACO))):
        shutil.copy2(HSACO, os.path.join(wd, os.path.basename(HSACO)))
    buf = lambda name, role, fn, size, dtype: {
        "type": "buffer", "name": name, "role": role, "file": fn,
        "size_bytes": size, "dtype": dtype}
    spec = {
        "hsaco": os.path.basename(HSACO), "kernel": KERNEL,
        "grid": [N // 128, 1, 1], "block": [256, 1, 1],
        "args": [
            {"type": "index", "value": ROWS}, {"type": "index", "value": K},
            {"type": "index", "value": N}, {"type": "index", "value": XROWS},
            buf("tile_info", "input", "tile_info.raw", 8, "i32"),
            buf("rowmap", "input", "rowmap.raw", ROWS * 4, "i32"),
            buf("x", "input", "act16.raw", ROWS * K * 2, "f16"),
            buf("scales", "input", "s_rows.raw", ROWS * 2 * 4, "f32"),
            buf("w", "input", "w.raw", EXPERT_BYTES, "u8"),
            buf("gus", "input", "gus.raw", 128 * 4, "f32"),
            buf("y", "rw", "ys.raw", ROWS * N * 2, "f16"),
        ],
    }
    with open(os.path.join(wd, "spec.json"), "w") as f:
        json.dump(spec, f, indent=2)
    env = dict(os.environ, PRESET="gfx1151", HARNESS=HARNESS)
    p = subprocess.run(["bash", BRIDGE, wd, os.path.join(wd, "spec.json"), "600"],
                       capture_output=True, text=True, env=env, timeout=700)
    with open(os.path.join(wd, "run.log"), "w") as f:
        f.write("$ PRESET=gfx1151 HARNESS=%s bash %s %s spec.json 600\n%s\n" %
                (HARNESS, BRIDGE, wd, extra_note))
        f.write("rc=%d\n%s\n--- stderr ---\n%s" % (p.returncode, p.stdout, p.stderr))
    if p.returncode != 0:
        print("%s rc=%d\n%s" % (tag, p.returncode, (p.stdout + p.stderr)[-1500:]))
        return None
    return np.fromfile(os.path.join(wd, "ys.raw"), dtype=np.float16).reshape(ROWS, N)


def main():
    work = sys.argv[1]

    # ---- D1: position -> k mapping -------------------------------------
    act = np.zeros((ROWS, K), dtype=np.float16)
    for r in range(16):
        act[r, r] = np.float16(1.0)
    spec_rows = {}
    for c in range(16):
        bp, hl = pos_byte_lowhigh(c)
        spec_rows[c] = [(bp, hl == "hi", 1)]
    ys = run_case(work, "D1", act, build_weights(spec_rows))
    if ys is None:
        return 1
    col0 = ys[:, :128].astype(np.float32)
    pi = {}
    p1 = None
    print("D1: position -> k mapping (nonzero row per column):")
    for c in range(16):
        bp, hl = pos_byte_lowhigh(c)
        col = col0[:, c]
        nz = np.nonzero(col)[0]
        if len(nz) == 1:
            pi[(bp, hl)] = int(nz[0])
            p1 = float(col[nz[0]])
            print("  byte %2d %s (c=%2d) -> k=%3d   value=%r" % (bp, hl, c, nz[0], p1))
        else:
            print("  byte %2d %s (c=%2d) -> nonzero rows %s  ** unexpected **"
                  % (bp, hl, c, nz[:8]))
            return 1
    # check the rest of row 0 is zero and rows>=16 zero
    rest = ys[16:].astype(np.float32)
    print("  rows 16..127 all zero:", bool((rest == 0).all()))
    print("  P(1) at S=1.0:", p1)

    # ---- D2: value table at the position feeding k=0 --------------------
    pos_for_k0 = [pos for pos, k in pi.items() if k == 0]
    if len(pos_for_k0) != 1:
        print("D2: cannot locate the position feeding k=0:", pos_for_k0)
        return 1
    bp0, hl0 = pos_for_k0[0]
    act = np.zeros((ROWS, K), dtype=np.float16)
    act[0, 0] = np.float16(1.0)
    spec_rows = {c: [(bp0, hl0 == "hi", c % 16)] for c in range(256)}
    ys = run_case(work, "D2", act, build_weights(spec_rows))
    if ys is None:
        return 1
    row0 = ys[0, :256].astype(np.float32)
    table = {}
    print("D2: value table P(v) at S=1.0 (position byte %d %s, act one-hot k=0):"
          % (bp0, hl0))
    for v in range(16):
        cols = np.arange(256) % 16 == v
        u = np.unique(row0[cols])
        table[v] = float(u[0]) if len(u) == 1 else None
        print("  P(%2d) = %r%s" % (v, table[v], "" if len(u) == 1 else "  ** non-constant %s **" % u[:6]))
    print("  rows 1..127 all zero:", bool((ys[1:].astype(np.float32) == 0).all()))

    # ---- D3: scale model ------------------------------------------------
    print("D3: scale model check (nibble 1, P(1)=%r):" % p1)
    def S_model(b):
        if b == 127:
            return np.float16(0.0)
        bits = (b & 0x7F) << 7
        return np.frombuffer(np.array([bits], dtype=np.uint16).tobytes(), dtype=np.float16)[0]
    for b in (0, 1, 64, 120, 126, 127):
        act = np.zeros((ROWS, K), dtype=np.float16)
        act[0, 0] = np.float16(1.0)
        # weight row 0 only: nibble 1 at pos_for_k0, all block-0 scale bytes = b
        weights = bytearray(build_weights({0: [(bp0, hl0 == "hi", 1)]}))
        for s in range(4):
            weights[s] = b
        ys = run_case(work, "D3_b%d" % b, act, bytes(weights))
        if ys is None:
            return 1
        got = float(ys[0, 0])
        want = np.float16(np.float32(p1) * np.float32(S_model(b)))
        print("  b=%3d: got=%r  model f16(P*S)=%r  match=%s"
              % (b, got, float(want), got == float(want)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
