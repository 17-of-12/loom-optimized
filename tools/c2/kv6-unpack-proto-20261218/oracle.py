#!/usr/bin/env python3
"""oracle.py — independent 6-bit g16 bit-plane pack/unpack oracle for the kv6
micro-prototype (campaign kv6-unpack-proto-20261218).

Layout (16-dim group = 12 bytes, 4-byte aligned at group offset g*12):
  bytes 0..7  low4 nibbles:  byte i (i=0..7): low nibble = code i, high nibble = code i+8
  bytes 8..11 high2 bits:    byte j (j=0..3): bits[1:0]=code j, bits[3:2]=code j+4,
                             bits[5:4]=code j+8, bits[7:6]=code j+12   (little-endian)
  decode: u = low4 | (high2 << 4); value = (u - 32) * f32(f16_scale)
  encode: q = clamp(round(v / d), -31, 31); u = q + 32; d = f16(amax/31)

This implementation is deliberately independent of the Loom kernel: it works on
numpy arrays and struct-packed bytes, never on the kernel's IR.

Subcommands:
  gen <workdir> <case>    write inputs + spec.json for one case
  check <workdir> <case>  compare kernel output against the oracle expectation
                          (exit 0 = expected verdict for the case)

Cases:
  decode            g_kv6_decode          8 heads x 32 positions x 8 groups
  block32           g_kv6_decode_block32  same inputs, same expectation
  kv8               g_kv8_decode          int8 control, same scales/out layout
  pack              g_kv6_pack            round-trip: values -> u/packed/scales
  pack_tie          g_kv6_pack            rounding-tie probe (informational)
  neg_nibbleswap    corrupted input: the two nibbles of every low4 byte swapped
  neg_byteflip      corrupted input: one low-nibble byte of group 0 flipped
  neg_layoutswap    wrong layout: high2 plane stored first (bytes 0..3), low4 after
"""
import argparse
import json
import os
import sys

import numpy as np

HEADS = 8
POSITIONS = 32
GROUPS_PER_PH = 8
N_GROUPS = HEADS * POSITIONS * GROUPS_PER_PH  # 2048
SEED = 20261218

# ---------------------------------------------------------------- layout ----

def pack_group(u: np.ndarray) -> bytes:
    """u: 16 uint8 codes (0..63) -> the 12 layout bytes."""
    assert u.shape == (16,) and u.min() >= 0 and u.max() <= 63
    low4 = u & 0x0F
    high2 = (u >> 4) & 0x03
    out = bytearray(12)
    for i in range(8):
        out[i] = int(low4[i]) | (int(low4[i + 8]) << 4)
    for j in range(4):
        out[8 + j] = int(high2[j]) | (int(high2[j + 4]) << 2) | \
                      (int(high2[j + 8]) << 4) | (int(high2[j + 12]) << 6)
    return bytes(out)


def unpack_group(b: bytes) -> np.ndarray:
    """The 12 layout bytes -> 16 codes. Independent inverse of pack_group."""
    assert len(b) == 12
    u = np.zeros(16, dtype=np.uint8)
    for i in range(8):
        u[i] = b[i] & 0x0F
        u[i + 8] = (b[i] >> 4) & 0x0F
    for j in range(4):
        u[j] |= ((b[8 + j] >> 0) & 0x03) << 4
        u[j + 4] |= ((b[8 + j] >> 2) & 0x03) << 4
        u[j + 8] |= ((b[8 + j] >> 4) & 0x03) << 4
        u[j + 12] |= ((b[8 + j] >> 6) & 0x03) << 4
    return u


def decode_values(u: np.ndarray, d16: np.float16) -> np.ndarray:
    """value = (u - 32) * f32(d16), all in f32 (IEEE, matches the kernel path
    uitofp -> subf 32.0 -> mulf extf(d16))."""
    d32 = np.float32(d16)
    return (u.astype(np.float32) - np.float32(32.0)) * d32


# ------------------------------------------------------------- generators ----

def random_scales(rng: np.random.Generator, n: int) -> np.ndarray:
    """Mixed f16 scale distribution: log-uniform normals plus edge specials.
    Exponents computed in f32 and capped so the f16 cast can never overflow
    to inf (inf scales would make 0*d NaN and the bit-exact gate payload-
    dependent); 2^15.99 -> 65460 -> f16 65472, finite."""
    s = np.zeros(n, dtype=np.float16)
    k = max(1, n // 4)
    e = rng.uniform(-14.0, 15.99, size=n - k)
    s[:n - k] = np.float16(np.exp2(e.astype(np.float32)))
    specials = np.array([0.0, 65504.0, 2.0 ** -24, 2.0 ** -14, 1.0, -0.0],
                        dtype=np.float16)
    s[n - k:] = rng.choice(specials, size=k)
    return s


def structured_groups(rng: np.random.Generator):
    """The first 64 groups: edge cases. Returns (u[64,16], scales[64])."""
    u = np.zeros((64, 16), dtype=np.uint8)
    scales = np.zeros(64, dtype=np.float16)
    u[0] = 32;  scales[0] = np.float16(1.0)            # zero group
    u[1] = 63;  scales[1] = np.float16(2.0) ** -10     # all max-positive
    u[2] = 1;   scales[2] = np.float16(2.0) ** -10     # all min code (-31)
    u[3] = 0;   scales[3] = np.float16(1.5)            # u=0 (q=-32): decodable, never packed
    u[4] = rng.integers(0, 64, 16); scales[4] = np.float16(0.0)   # zero scale
    u[5] = rng.integers(0, 64, 16); scales[5] = np.float16(65504.0)  # max f16
    u[6] = rng.integers(0, 64, 16); scales[6] = np.float16(2.0 ** -24)  # min subnormal
    u[7] = np.array([0, 63] * 8, dtype=np.uint8); scales[7] = np.float16(2.0 ** -14)  # min normal
    for g in range(8, 64):
        u[g] = rng.integers(0, 64, 16)
        scales[g] = random_scales(rng, 1)[0]
    return u, scales


def gen_decode_inputs(workdir: str):
    rng = np.random.default_rng(SEED)
    u, scales = structured_groups(rng)
    rest_u = rng.integers(0, 64, size=(N_GROUPS - 64, 16)).astype(np.uint8)
    rest_s = random_scales(rng, N_GROUPS - 64)
    u = np.vstack([u, rest_u])
    scales = np.concatenate([scales, rest_s])

    packed = bytearray()
    expected = np.zeros((N_GROUPS, 16), dtype=np.float32)
    for g in range(N_GROUPS):
        packed += pack_group(u[g])
        expected[g] = decode_values(u[g], scales[g])
    assert len(packed) == N_GROUPS * 12

    os.makedirs(workdir, exist_ok=True)
    with open(os.path.join(workdir, "packed.raw"), "wb") as f:
        f.write(bytes(packed))
    with open(os.path.join(workdir, "scales.raw"), "wb") as f:
        f.write(scales.tobytes())  # f16 LE, 2 B per group
    expected.astype("<f4").tofile(os.path.join(workdir, "expected_out.raw"))
    # int8 control shares the same scales and output layout
    codes = rng.integers(-128, 128, size=(N_GROUPS, 16)).astype(np.int8)
    codes.tofile(os.path.join(workdir, "codes.raw"))
    exp8 = codes.astype(np.float32) * scales.astype(np.float32)[:, None]
    exp8.astype("<f4").tofile(os.path.join(workdir, "expected_out8.raw"))
    return u, scales


def gen_pack_inputs(workdir: str, tie: bool):
    """Round-trip inputs. Non-tie groups pick one element at +-31*s (so amax
    is exactly 31*s and d16 = s exactly) and the rest at odd multiples of s/8
    (never a .5 rounding tie). The tie case uses exact .5 multiples."""
    rng = np.random.default_rng(SEED + (777 if tie else 0))
    n_groups = 8 if tie else N_GROUPS
    if tie:
        HEADS_T, POS_T = 1, 1
    else:
        HEADS_T, POS_T = HEADS, POSITIONS

    values = np.zeros((n_groups, 16), dtype=np.float32)
    u_exp = np.zeros((n_groups, 16), dtype=np.uint8)
    s_exp = np.zeros(n_groups, dtype=np.float16)
    if tie:
        # group 0: the rounding-mode probe. v/s in {+-0.5, +-2.5, +-1.5, +-3.5,
        # 0.25, 0.75, 1.25, 4, 8, 31}: the +-0.5 and +-2.5 lanes distinguish
        # round-half-to-even (0, 2, -2, 4) from round-half-away (1, 3, -3, 4... -4).
        s0 = np.float16(0.25)
        s32 = np.float32(s0)
        vals = [0.5, -0.5, 2.5, -2.5, 1.5, -1.5, 3.5, 0.25, 0.75, 0.0,
                4.0, -4.0, 8.0, 1.25, -1.25, 31.0]
        values[0] = np.array(vals, dtype=np.float32) * s32
        s_exp[0] = s0
        q = np.rint(np.array(vals, dtype=np.float32))  # half-to-even expectation
        q = np.clip(q, -31, 31).astype(np.int8)
        u_exp[0] = (q.astype(np.int16) + 32).astype(np.uint8)
        for g in range(1, 8):
            s = random_scales(rng, 1)[0]
            sd = np.float32(s)
            if s == 0:
                # zero scale: kernel derives +0.0 (amax >= 0), denom -> 1.0, codes 32
                s_exp[g] = np.float16(0.0)
                u_exp[g] = 32
                continue
            s_exp[g] = s
            j = rng.integers(0, 124, 15)
            v = (2 * j + 1).astype(np.float32) / 8.0 * sd
            v = v * rng.choice([-1.0, 1.0], 15).astype(np.float32)
            values[g, :15] = v
            values[g, 15] = np.float32(31.0) * sd
            q = np.rint(np.concatenate([v / sd, [31.0]]))
            q = np.clip(q, -31, 31).astype(np.int8)
            u_exp[g] = (q.astype(np.int16) + 32).astype(np.uint8)
    else:
        for g in range(n_groups):
            s = random_scales(rng, 1)[0]
            sd = np.float32(s)
            if s == 0:
                # zero-scale group: kernel denom -> 1.0, values 0 -> codes 0,
                # and the DERIVED scale is +0.0 (amax >= 0), not the input -0.0
                values[g] = 0.0
                s_exp[g] = np.float16(0.0)
                u_exp[g] = 32
                continue
            s_exp[g] = s
            j = rng.integers(0, 124, 15)
            v = (2 * j + 1).astype(np.float32) / 8.0 * sd
            v = v * rng.choice([-1.0, 1.0], 15).astype(np.float32)
            values[g, :15] = v
            values[g, 15] = np.float32(31.0) * sd
            q = np.rint(np.concatenate([v / sd, [31.0]]))
            q = np.clip(q, -31, 31).astype(np.int8)
            u_exp[g] = (q.astype(np.int16) + 32).astype(np.uint8)

    packed = bytearray()
    for g in range(n_groups):
        packed += pack_group(u_exp[g])
    os.makedirs(workdir, exist_ok=True)
    values.astype("<f4").tofile(os.path.join(workdir, "values_in.raw"))
    with open(os.path.join(workdir, "packed_expected.raw"), "wb") as f:
        f.write(bytes(packed))
    with open(os.path.join(workdir, "scales_expected.raw"), "wb") as f:
        f.write(s_exp.tobytes())
    u_exp.astype(np.int8).tofile(os.path.join(workdir, "udbg_expected.raw"))
    return HEADS_T, POS_T


def write_spec(workdir: str, case: str, kernel: str, hsaco_name: str,
               heads: int, positions: int, block_x: int, args: list):
    spec = {
        "hsaco": os.path.abspath(os.path.join(workdir, hsaco_name)),
        "kernel": kernel,
        "grid": [heads, positions, 1],
        "block": [block_x, 1, 1],
        "args": args,
    }
    with open(os.path.join(workdir, "spec.json"), "w") as f:
        json.dump(spec, f, indent=2)


def idx(v):
    return {"type": "index", "value": v}


def buf(role, file, size=None, init=None):
    d = {"type": "buffer", "role": role, "file": file}
    if size is not None:
        d["size_bytes"] = size
    if init is not None:
        d["init"] = init
    return d


OUT_BYTES = N_GROUPS * 16 * 4          # 131072
PACKED_BYTES = N_GROUPS * 12           # 24576
SCALES_BYTES = N_GROUPS * 2            # 4096
UDBG_BYTES = N_GROUPS * 16             # 32768
CODES_BYTES = N_GROUPS * 16            # 32768


def gen(workdir: str, case: str, hsaco_dir: str):
    if case in ("decode", "block32", "kv8", "neg_nibbleswap", "neg_byteflip",
                "neg_layoutswap"):
        u, scales = gen_decode_inputs(workdir)
        if case == "neg_nibbleswap":
            b = bytearray(open(os.path.join(workdir, "packed.raw"), "rb").read())
            for g in range(N_GROUPS):
                for i in range(8):
                    o = g * 12 + i
                    b[o] = ((b[o] & 0x0F) << 4) | ((b[o] >> 4) & 0x0F)
            open(os.path.join(workdir, "packed.raw"), "wb").write(bytes(b))
        elif case == "neg_byteflip":
            b = bytearray(open(os.path.join(workdir, "packed.raw"), "rb").read())
            b[5] ^= 0x0F  # group 0, byte 5: low nibble of code 5 and high of code 13
            open(os.path.join(workdir, "packed.raw"), "wb").write(bytes(b))
        elif case == "neg_layoutswap":
            # wrong-but-plausible layout: high2 plane first (4 B), low4 after (8 B)
            b = bytearray(open(os.path.join(workdir, "packed.raw"), "rb").read())
            for g in range(N_GROUPS):
                o = g * 12
                grp = bytes(b[o:o + 12])
                b[o:o + 12] = grp[8:12] + grp[0:8]
            open(os.path.join(workdir, "packed.raw"), "wb").write(bytes(b))
        hsaco = {"decode": "g_kv6_decode.hsaco",
                 "block32": "g_kv6_decode_block32.hsaco",
                 "kv8": "g_kv8_decode.hsaco",
                 "neg_nibbleswap": "g_kv6_decode.hsaco",
                 "neg_byteflip": "g_kv6_decode.hsaco",
                 "neg_layoutswap": "g_kv6_decode.hsaco"}[case]
        kernel = {"decode": "g_kv6_decode", "block32": "g_kv6_decode_block32",
                  "kv8": "g_kv8_decode",
                  "neg_nibbleswap": "g_kv6_decode", "neg_byteflip": "g_kv6_decode",
                  "neg_layoutswap": "g_kv6_decode"}[case]
        block_x = 4 if case == "block32" else 8
        if case == "kv8":
            # gen_decode_inputs already wrote codes.raw + expected_out8.raw
            # (same deterministic seed stream); scales.raw likewise.
            write_spec(workdir, case, "g_kv8_decode", "g_kv8_decode.hsaco",
                       HEADS, POSITIONS, 8,
                       [idx(HEADS), idx(POSITIONS),
                        buf("input", "codes.raw"),
                        buf("input", "scales.raw"),
                        buf("output", "out.raw", OUT_BYTES, 0xAA)])
        else:
            write_spec(workdir, case, kernel, hsaco, HEADS, POSITIONS, block_x,
                       [idx(HEADS), idx(POSITIONS),
                        buf("input", "packed.raw"),
                        buf("input", "scales.raw"),
                        buf("output", "out.raw", OUT_BYTES, 0xAA)])
    elif case in ("pack", "pack_tie"):
        heads_t, pos_t = gen_pack_inputs(workdir, tie=(case == "pack_tie"))
        ng = heads_t * pos_t * GROUPS_PER_PH
        packed_b = ng * 12
        scales_b = ng * 2
        udbg_b = ng * 16
        write_spec(workdir, case, "g_kv6_pack", "g_kv6_pack.hsaco",
                   heads_t, pos_t, 8,
                   [idx(heads_t), idx(pos_t),
                    buf("input", "values_in.raw"),
                    buf("output", "packed.raw", packed_b, 0xAA),
                    buf("output", "scales.raw", scales_b, 0xAA),
                    buf("output", "udbg.raw", udbg_b, 0xAA)])
    else:
        raise SystemExit(f"oracle: unknown case '{case}'")


# ---------------------------------------------------------------- checker ----

def check(workdir: str, case: str):
    p = lambda name: os.path.join(workdir, name)
    fails = []

    def read_f32(name):
        return np.fromfile(p(name), dtype="<f4")

    if case in ("decode", "block32", "neg_nibbleswap", "neg_byteflip",
                "neg_layoutswap"):
        got = read_f32("out.raw")
        exp = read_f32("expected_out.raw")
        assert got.size == exp.size == N_GROUPS * 16, (got.size, exp.size)
        bad = np.nonzero(got.view(np.uint32) != exp.view(np.uint32))[0]
        ok = bad.size == 0
        ngroups_bad = len(np.unique(bad // 16)) if bad.size else 0
        verdict = "PASS" if ok else "FAIL"
        print(f"[{case}] {verdict}: {got.size} f32 values, "
              f"{ngroups_bad} / {N_GROUPS} groups mismatched "
              f"({bad.size} values; bit-exact f32)")
        if bad.size:
            g0 = bad[0] // 16
            c0 = bad[0] % 16
            print(f"  first mismatch: group {g0} code {c0}: "
                  f"got {got[bad[0]]!r} expected {exp[bad[0]]!r}")
            shown = 0
            for idx_ in bad[:16]:
                g, c = idx_ // 16, idx_ % 16
                print(f"    g{g} c{c}: got {got[idx_]:.9g} exp {exp[idx_]:.9g}")
                shown += 1
            if not ok and case.startswith("neg_"):
                print(f"  (negative control: mismatch IS the expected outcome)")
                return 0
            return 1
        if case.startswith("neg_"):
            print(f"  (negative control UNEXPECTEDLY matched -- oracle is blind)")
            return 1
        return 0
    elif case == "kv8":
        got = read_f32("out.raw")
        exp = read_f32("expected_out8.raw")
        assert got.size == exp.size == N_GROUPS * 16
        bad = np.nonzero(got.view(np.uint32) != exp.view(np.uint32))[0]
        ok = bad.size == 0
        ngroups_bad = len(np.unique(bad // 16)) if bad.size else 0
        print(f"[kv8] {'PASS' if ok else 'FAIL'}: {got.size} f32 values, "
              f"{ngroups_bad} / {N_GROUPS} groups mismatched "
              f"({bad.size} values; bit-exact f32)")
        if bad.size:
            idx_ = bad[0]
            print(f"  first mismatch: group {idx_ // 16} code {idx_ % 16}: "
                  f"got {got[idx_]!r} expected {exp[idx_]!r}")
            return 1
        return 0
    elif case in ("pack", "pack_tie"):
        ng = 8 if case == "pack_tie" else N_GROUPS
        # udbg: i8 codes
        ugot = np.fromfile(p("udbg.raw"), dtype=np.int8)
        uexp = np.fromfile(p("udbg_expected.raw"), dtype=np.int8)
        assert ugot.size == uexp.size == ng * 16
        ubad = np.nonzero(ugot.view(np.uint8) != uexp.view(np.uint8))[0]
        # scales: f16
        sgot = np.frombuffer(open(p("scales.raw"), "rb").read(), dtype="<f2")
        sexp = np.frombuffer(open(p("scales_expected.raw"), "rb").read(), dtype="<f2")
        assert sgot.size == sexp.size == ng
        sbad = np.nonzero(sgot.view(np.uint16) != sexp.view(np.uint16))[0]
        # packed: 12 B per group, byte-exact
        pgot = open(p("packed.raw"), "rb").read()
        pexp = open(p("packed_expected.raw"), "rb").read()
        assert len(pgot) == len(pexp) == ng * 12
        pbad = np.nonzero(np.frombuffer(pgot, dtype=np.uint8) !=
                          np.frombuffer(pexp, dtype=np.uint8))[0]
        ok = ubad.size == 0 and sbad.size == 0 and pbad.size == 0
        ngbad = len(np.unique(ubad // 16)) if ubad.size else 0
        print(f"[{case}] {'PASS' if ok else 'FAIL'}: udbg {ugot.size} codes "
              f"({ngbad} / {ng} groups bad, {ubad.size} codes), scales "
              f"{sgot.size} f16 ({sbad.size} bad), packed {len(pgot)} B "
              f"({pbad.size} bytes bad)")
        if ubad.size:
            for idx_ in ubad[:12]:
                g, c = idx_ // 16, idx_ % 16
                print(f"  udbg g{g} c{c}: got {ugot[idx_]} exp {uexp[idx_]}")
        if sbad.size:
            for idx_ in sbad[:8]:
                print(f"  scale g{idx_}: got {sgot[idx_]!r} exp {sexp[idx_]!r}")
        if case == "pack_tie" and ubad.size == 0:
            print("  tie probe: roundevenf matched round-half-to-even on gfx1151")
        return 0 if ok else 1
    raise SystemExit(f"oracle: unknown case '{case}'")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["gen", "check"])
    ap.add_argument("workdir")
    ap.add_argument("case")
    ap.add_argument("--hsaco-dir", default=".")
    a = ap.parse_args()
    if a.mode == "gen":
        gen(a.workdir, a.case, a.hsaco_dir)
        print(f"oracle: gen {a.case} -> {a.workdir}")
    else:
        sys.exit(check(a.workdir, a.case))


if __name__ == "__main__":
    main()