#!/usr/bin/env python3
"""Generate the L1 writer fixtures (kvint8-apu-port-20261217, gfx1151).

Program under test: `out/llm.int8.loom`
sha256 0d5b2b20ab20bad0f54e117bca3ce5e820ba93e244d8ff74e7895a8433532436
kernel  g_ink_kv_prep_store  (verify path, draft_depth 3)
hsaco   g_ink_kv_prep_store.int8.hsaco
sha256 067c1989335f95dbcb85a8299958f89de59ba577462b4de9642ca16b9b8eb034
(from `records/l1-compile.json`; `run_l1_writer.sh` re-verifies both shas).

Arms -- every pool size, block count, row/pos pair and layer comes from the
historical campaign specs (p16 / p26 / p1087), so the addressing under test is
the addressing the program really uses:

  arm  program  pool  blocks  page mapping                rows (row,pos)
  A    int8       16       1  [5]                         (0,5)
  B    int8       64       2  [1,0]                       (0,3),(1,35)
  C    int8     1088      68  [3,4,4,4,4,4,0,5,5,...62]  (i, 17i+3) i<68
  D    fp8        16       1  [5]                         (0,5)   <- not here

Arm D runs the base fp8 program (`.../s52-restore-20261212/programs/
patched.loom`, sha bad80905...).  Its V path stores f8E4M3 codes rather than
i8 codes and that branch is not implemented in `oracle.py`, so this generator
emits the three int8 arms only; see `records/l1-writer-int8.json`.

Each arm directory gets the full bridge input set --

  spec.json    info.raw    origins.raw    k_in.raw    v_in.raw    expected.json

`k_in.raw` / `v_in.raw` are `[tokens]x8x32x4xf32` (the kernel's own view type,
L44479 / L44546), i.e. all eight KV heads of every token, so every one of the
1024 K codes and 1024 V codes of a pool position is predicted and checked, not
only the head the header would fill.  `expected.json` holds the predicted code
bytes, scale bytes and per-site prediction for every token of the arm.

Every value written into k_in/v_in is `f32(f16(d16) * code)` and
`oracle.BlockSpec` refuses to build a block whose product is not exact, so the
f32 -> i8 conversions and the f32 -> f16 conversions in the kernel are exact on
these fixtures.  `oracle.py` checks that rule on import (`--selftest`).

Usage:  gen_fixture.py [--arm A|B|C|all] [--root DIR]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle as o                                   # noqa: E402

WORK = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.join(WORK, "fixtures")
POISON = 0xA5

# ---------------------------------------------------------------------------
# Test rows.  `cg(lo, hi)` is the code generator of the proven harness
# (inkling/work/kvint8v2/dispatch-check/NOTES.md §9.3): the ascending range
# from lo to hi, repeated and truncated to the 32 codes of one block, so the
# block's max magnitude is exactly `hi` and the written scale is exactly
# f16(hi * d16 / 127) -> f16(d16) for the positive rows.
# ---------------------------------------------------------------------------
def cg(lo: int, hi: int) -> list[int]:
    vals = list(range(lo, hi + 1)) if lo != hi else [lo]
    while len(vals) < 32:
        vals = vals + vals
    return vals[:32]


# (§9.3 int8 code table) the eight normal-scale d16 patterns the spec lists.
D_ROWS: list[tuple[str, int, list[int]]] = [
    ("D1", 0x6980, cg(0, 0)),        # 120.0, all codes zero (the empty block)
    ("D2", 0x2980, cg(0, 1)),        #  0.0288, codes 0/1
    ("D3", 0x0A80, cg(0, 2)),        #  1.75e-3
    ("D4", 0x0580, cg(0, 3)),        #  2.70e-4
    ("D5", 0x02C0, cg(0, 4)),        #  3.41e-5
    ("D6", 0x0160, cg(0, 5)),        #  2.38e-6  -> needs the f8E4M3 branch
    ("D7", 0x00B0, cg(0, 6)),        #  1.04e-6  -> needs the f8E4M3 branch
    ("D8", 0x0058, cg(0, 7)),        #  4.00e-7  -> needs the f8E4M3 branch
]
# (§9.2 amax/dmax table) the seven normal rows plus the 5-bit-mantissa row that
# only tests the rounding.  All eight are i8-safe, so arm A and arm C use them.
F_ROWS: list[tuple[str, int, list[int]]] = [
    ("F1", 0x6980, cg(0, 7)),        # 120.0     rows 0..7
    ("F2", 0x2980, cg(0, 15)),       # 0.0288    rows 0..15
    ("F3", 0x6B7F, cg(127, 127)),    # 65504->... the one non-generator row
]


def rows_for(side: str) -> list[tuple[str, int, list[int]]]:
    return D_ROWS if side == "k" else D_ROWS[1:] + F_ROWS


def head_prediction(values: np.ndarray, side: str = "k") -> tuple[bytes, bytes, int, int]:
    """(codes 128 B, scales 8 B, n_exact, n_ambiguous) for one head's f32 values.

    Folds the K normalization (`k_norm_candidates`: L44514 sqrt + L44517 clamp,
    whose candidate set can hold several f32 values) with each of the head's
    four blocks (`block_quantize`: L44519 mul, L44521..35 amax, L44536 d16,
    L44542..45 select/div/round/fptosi).  Any slot with more than one possible
    byte is emitted as 0xEE and counted ambiguous -- never guessed.
    """
    norms, _cert = (o.k_norm_candidates(values) if side == "k"
                    else o.v_norm_candidates(values))   # (32,4) -> candidates
    codes, scales = bytearray(), bytearray()
    n_exact = n_amb = 0
    for g in range(4):
        cb, sb, _r, nx, na = o.block_quantize(values[g * 8:(g + 1) * 8], norms)
        codes += cb
        scales += sb
        n_exact += nx
        n_amb += na
    return bytes(codes), bytes(scales), n_exact, n_amb


def head_f32(bits: int, codes: list[int]) -> np.ndarray:
    """(32,4) f32 of one head from ONE row: the row under test (its 32 codes =
    8 blocks x 4 elements) fills group 0 and the all-zero row fills groups 1..3,
    so the only thing that varies between the heads of a token is the pair under
    test.  `BlockSpec` refuses any code/scale pair whose f32 product is inexact,
    which is what keeps the prediction single-valued."""
    rows = list(o.BlockSpec("gen", bits, codes[:32]).values().tolist())
    zero = o.BlockSpec("zero", 0x0000, [0] * 32).values().tolist()
    for _g in range(1, 4):
        rows.extend(zero)
    return np.array(rows, dtype=np.float32)


# ---------------------------------------------------------------------------
# Arms
# ---------------------------------------------------------------------------
ARMS = {
    "A": dict(program="int8", pool=96, blocks=1, mapping=[5],
              rows=[(0, 5)], layer=2),
    "B": dict(program="int8", pool=64, blocks=4, mapping=[1, 3, 0, 2],
              rows=[(0, 3), (1, 35), (2, 51)], layer=4),
    "C": dict(program="int8", pool=1088, blocks=68,
              # unique permutation of all 68 physical pages (any alias would make
              # tokens 1..2 overwrite each other and the final arena order-dependent)
              mapping=[(i + 5) % 68 for i in range(68)],
              rows=[(i, 16 * i + 3) for i in range(68)], layer=6),
}


def token_heads(arm_id: str, t: int) -> tuple[list, list]:
    """(8 K rows, 8 V rows) for one token: rotate the tables per token so every
    arm covers all rows and no two tokens of an arm are identical."""
    ksrc, vsrc = rows_for("k"), rows_for("v")
    k = [ksrc[(t + h) % len(ksrc)] for h in range(8)]
    v = [vsrc[(2 * t + h) % len(vsrc)] for h in range(8)]
    return k, v


def build_arm(arm_id: str, root: str) -> dict:
    arm = ARMS[arm_id]
    prog = o.PROGRAMS[arm["program"]]
    n = len(arm["rows"])
    d = os.path.join(root, arm_id)
    os.makedirs(d, exist_ok=True)

    # kernel reads info as view<[tokens]x4xi32>: [row, pos, live, unused]
    info = np.zeros((n, 4), dtype=np.int32)
    k_in = np.zeros((n, 8, 32, 4), dtype=np.float32)
    v_in = np.zeros((n, 8, 32, 4), dtype=np.float32)
    expect = []
    for t, (row, pos) in enumerate(arm["rows"]):
        info[t, 0], info[t, 1], info[t, 2] = row, pos, 1
        krows, vrows = token_heads(arm_id, t)
        k_head_vals = [head_f32(b, c) for _, b, c in krows]
        v_head_vals = [head_f32(b, c) for _, b, c in vrows]
        k_in[t] = np.array(k_head_vals, dtype=np.float32)
        v_in[t] = np.array(v_head_vals, dtype=np.float32)
        offs = o.derive_offsets(arm["pool"], arm["layer"], pos, arm["blocks"],
                                arm["mapping"])
        for side, vals in (("k", k_head_vals), ("v", v_head_vals)):
            codes, scales, nx, na = b"", b"", 0, 0
            for hv in vals:
                cb, sb, a, b2 = head_prediction(np.array(hv, dtype=np.float32), side)
                codes += cb
                scales += sb
                nx += a
                na += b2
            expect.append(dict(
                token=t, row=row, pos=pos, side=side,
                plane=offs["k_plane"] if side == "k" else offs["v_plane"],
                base=offs["ko"] if side == "k" else offs["vo"],
                scale_base=offs["k_scale"] if side == "k" else offs["v_scale"],
                n_exact=nx, n_ambiguous=na,
                codes_hex=codes.hex(), scales_hex=scales.hex()))
    # ---- the four input files + the poison arena the bridge writes back
    paths = {}
    for name, arr in (("info", info), ("k_in", k_in), ("v_in", v_in)):
        p = os.path.join(d, f"{name}.raw")
        arr.tofile(p)
        paths[name] = (p, hashlib.sha256(open(p, "rb").read()).hexdigest())
    # @g_kv_offset8: one 40-B record (5xi64) per row; entry 4 = map byte offset;
    # map at that offset is [blocks]xi32.  All rows share one map at 40*n.
    map_off = 40 * n
    origins = b"".join(struct.pack("<5q", 0, 0, 0, 0, map_off) for _ in range(n))
    origins += struct.pack(f"<{arm['blocks']}i", *arm["mapping"])
    p = os.path.join(d, "origins.raw")
    open(p, "wb").write(origins)
    paths["origins"] = (p, hashlib.sha256(origins).hexdigest())

    arena_bytes = arm["pool"] * (o.CODE_PAGE_BYTES + o.SCALE_PAGE_BYTES)
    spec = dict(
        task="kvint8-apu-port-20261217 L1 writer/store exactness",
        arm=arm_id, program=prog["path"], program_sha256=prog["sha256"],
        kernel=prog["kernel"], program_line=prog["line"],
        kernel_body_sha256=prog["body_sha256"],
        hsaco=prog["hsaco"], hsaco_sha256=prog["hsaco_sha256"],
        pool=arm["pool"], blocks=arm["blocks"], layer=arm["layer"],
        mapping=arm["mapping"], rows=[list(r) for r in arm["rows"]],
        grid=[n, 1, 1], block=[256, 1, 1],
        poison=POISON, arena_bytes=arena_bytes,
        args=[
            dict(kind="index", role="tokens", value=n),
            dict(kind="index", role="blocks", value=arm["blocks"]),
            dict(kind="index", role="pool", value=arm["pool"]),
            dict(kind="index", role="layer", value=arm["layer"]),
            dict(kind="buffer", role="info", file=f"{d}/info.raw",
                 sha256=paths["info"][1], content="info", mode="in"),
            dict(kind="buffer", role="origins", file=f"{d}/origins.raw",
                 sha256=paths["origins"][1], content="origins", mode="in"),
            dict(kind="buffer", role="k_in", file=f"{d}/k_in.raw",
                 sha256=paths["k_in"][1], content="k_in", mode="in"),
            dict(kind="buffer", role="v_in", file=f"{d}/v_in.raw",
                 sha256=paths["v_in"][1], content="v_in", mode="in"),
            dict(kind="buffer", role="arena", content="poison",
                 size=arena_bytes, mode="rw"),
        ],
        outputs=[dict(role="arena", file=f"{d}/arena.out.raw", content="arena")],
    )
    json.dump(spec, open(os.path.join(d, "spec.json"), "w"), indent=1)
    json.dump(dict(arm=arm_id, program_sha256=prog["sha256"],
                   hsaco_sha256=prog["hsaco_sha256"], pool=arm["pool"],
                   blocks=arm["blocks"], layer=arm["layer"],
                   arena_bytes=arena_bytes, poison=POISON,
                   expected_sha256=hashlib.sha256(
                       "".join(e["codes_hex"] + e["scales_hex"]
                               for e in expect).encode()).hexdigest(),
                   tokens=expect),
              open(os.path.join(d, "expected.json"), "w"), indent=1)
    return dict(arm=arm_id, dir=d,
                spec_sha256=hashlib.sha256(open(os.path.join(d, "spec.json"), "rb")
                                           .read()).hexdigest())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="all", help="A|B|C|all")
    ap.add_argument("--root", default=DEFAULT_ROOT)
    a = ap.parse_args()
    wanted = list(ARMS) if a.arm == "all" else [a.arm.upper()]
    bad = [w for w in wanted if w not in ARMS]
    if bad:
        raise SystemExit(f"unknown arm(s) {bad}; known: {sorted(ARMS)}")
    out = [build_arm(w, a.root) for w in wanted]
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
