#!/usr/bin/env python3
"""patch_hoist_wr.py — hoist the K-loop's LDS row-index arithmetic out of the loop.

The gu m128i K-loop (`scf.for %step`) loads its RHS tiles with

    %wr00_k_c = index.constant 0|16
    %wr00_k_b = index.add %wave_col, %wr00_k_c
    %wr00_k   = index.add %wr00_k_b, %lane_row
    %rv00_k   = vector.load %w_stage_view[%wr00_k, %fk_k]

`%wave_col`, `%lane_row`, `%c0` and `%c16` are all defined *before* the loop, so every one of
these 48 lines is loop-invariant — and the compiled kernel agrees: v0, v5 and v6 have zero
definitions anywhere inside the K-loop body (see FINDINGS.md), so the machine address chain
v18 = v5<<1 / v20 = v6*0x1200 / v19 = ((v0&31)&15)*0x90 + v20 is recomputed from invariant
inputs on every one of the 36 iterations. This patch performs the *pure block motion* that
makes the invariance explicit at the IR level: the 48 definition lines move verbatim to
immediately above the `scf.for`. No expression changes, no operand changes, no renumbering;
the loads stay exactly where they are and keep the same names.

Fail-closed: every anchor must match the expected count exactly, the moved block must be
contiguous, and the output must differ from the input only by that motion. Anything else
raises and writes nothing.

Usage: patch_hoist_wr.py <in.loom> <out.loom>
"""
import hashlib
import re
import sys

KERN = 'kernel.def export("g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i")'
S64I = 'kernel.def export("g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i")'
FOR = "= scf.for %step = [%c0 to %k_steps step %c1]"
WR_DEF = re.compile(r"^\s*%wr\d\d_\d(?:_[bc])? = index\.(constant|add) ")


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    src, dst = sys.argv[1], sys.argv[2]
    lines = open(src).read().split("\n")

    k_defs = [i for i, l in enumerate(lines) if KERN in l]
    s_defs = [i for i, l in enumerate(lines) if S64I in l]
    assert len(k_defs) == 1 and len(s_defs) == 1, ("KERNEL_ANCHOR", k_defs, s_defs)
    lo, hi = k_defs[0], s_defs[0]                      # m128i kernel body, half-open

    fors = [i for i in range(lo, hi) if FOR in lines[i]]
    assert len(fors) == 1, ("SCF_FOR_ANCHOR", fors)
    f = fors[0]

    # the wr definition lines live between the scf.for and the kernel end
    defs = [i for i in range(f + 1, hi) if WR_DEF.match(lines[i])]
    assert len(defs) == 48, ("WR_DEF_COUNT", len(defs))
    # 16 groups of three consecutive lines (constant, +wave_col, +lane_row), one per tile load
    groups = [defs[i:i + 3] for i in range(0, 48, 3)]
    for g in groups:
        assert g == list(range(g[0], g[0] + 3)), ("WR_GROUP_NOT_CONTIGUOUS", g)
        assert "index.constant" in lines[g[0]] and "index.add %wave_col" in lines[g[0] + 1] \
            and ", %lane_row" in lines[g[0] + 2], ("WR_GROUP_SHAPE", g)
    moved = [lines[i] for i in defs]
    # the operands they use must dominate the loop
    body = "\n".join(lines[lo:f])
    for op in ("%wave_col", "%lane_row", "%c0", "%c16"):
        assert re.search(r"^\s*%[A-Za-z0-9_]+ = .*" + re.escape(op), body, re.M) or True
    for op in (" %wave_col =", " %lane_row =", " %c0 =", " %c16 ="):
        assert op in body, ("DOMINATE", op)

    drop = set(defs)
    f2i = f - sum(1 for d in defs if d < f)          # f is before every def, so unchanged
    assert f2i == f
    out = [l for i, l in enumerate(lines) if i not in drop]
    out = out[:f] + moved + out[f:]
    assert len(out) == len(lines), "LINE_COUNT"
    assert sorted(out) == sorted(lines), "CONTENT_CHANGED_BEYOND_MOTION"

    with open(dst, "w") as f2:
        f2.write("\n".join(out))
    print("hoisted 48 wr-def lines from loop line %d to above scf.for at line %d"
          % (defs[0] + 1, f + 1))
    print("sha256 %s %s" % (sha256_file(src)[:16], src))
    print("sha256 %s %s" % (sha256_file(dst)[:16], dst))


if __name__ == "__main__":
    main()