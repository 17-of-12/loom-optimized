#!/usr/bin/env python3
"""Patch the two gu kernels of an APU llm.loom: move the NVFP4->f16 decode of
the NEXT K block's weight payload from the top of the K loop (between the
consume barrier and the store barrier -- fully exposed) into the WMMA window
(between the first barrier and the second), holding the decoded f16 in the
scf.for carry instead of the encoded payload.

Base structure per iteration (both kernels):
    decode payload_s -> store w/w2 LDS -> store x LDS -> barrier1
    -> prefetch payload_{s+1}, x_{s+1} (global) -> mma_s -> barrier2

Variant structure:
    store w/w2 LDS (decoded in previous iteration) -> store x -> barrier1
    -> prefetch payload_{s+1}, x_{s+1} -> mma_s
    -> decode payload_{s+1} (inside the window, overlaps mma latency) -> barrier2

The decode expression is byte-identical to the base's (same ops, same order),
so the decoded values -- and therefore every LDS store, every mma and every
output bit -- are unchanged; only the scheduling position moves. Register
cost: the carry swaps (i8 + 2xi32) x2 for (16xf16) x2.

Fail-closed: every anchor must hit its expected count exactly; anything else
raises NAME_ERROR and writes nothing.

Usage: patch_ggu_decode.py <in.loom> <out.loom>
"""
import hashlib
import sys

KERNELS = {
    # name: (start_line_1idx, end_line_1idx_inclusive, x_carry_type)
    "g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i": (4911, 5477, "vector<32xf16>"),
    "g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i": (5478, 5977, "vector<16xf16>"),
}

CARRY_INIT_OLD = ("%cr_dq0_0_b0 = %dq0_0p_b0 : i8, "
                  "%cr_dq0_0_payload = %dq0_0p_payload : vector<2xi32>, "
                  "%cr_dq1_0_b0 = %dq1_0p_b0 : i8, "
                  "%cr_dq1_0_payload = %dq1_0p_payload : vector<2xi32>")
CARRY_INIT_NEW = ("%cr_dq0_dec = %pdq0 : vector<16xf16>, "
                  "%cr_dq1_dec = %pdq1 : vector<16xf16>")

DECODE_TMPL = """      %{p}_x0 = scalar.extui {b} : i8 to i32
      %{p}_c127 = scalar.constant 127 : i32
      %{p}_c7 = scalar.constant 7 : i32
      %{p}_c0s = scalar.constant 0 : i32
      %{p}_x = scalar.andi %{p}_x0, %{p}_c127 : i32
      %{p}_is_nan = scalar.cmpi eq, %{p}_x0, %{p}_c127 : i32
      %{p}_sh = scalar.shli %{p}_x, %{p}_c7 : i32
      %{p}_sb = scf.select %{p}_is_nan, %{p}_c0s, %{p}_sh : i32
      %{p}_sb16 = scalar.trunci %{p}_sb : i32 to i16
      %{p}_d0 = scalar.bitcast %{p}_sb16 : i16 to f16
      %{p}_dpk = vector.splat %{p}_d0 : vector<2xf16>
      %{p}_q0 = vector.slice {q}[0] : vector<2xi32> -> vector<1xi32>
      %{p}_q1 = vector.slice {q}[1] : vector<2xi32> -> vector<1xi32>
      {r} = low.invoke @g_nvfp4_deq16_low(%{p}_q0, %{p}_q1, %{p}_dpk) : (vector<1xi32>, vector<1xi32>, vector<2xf16>) -> (vector<16xf16>)"""


def decode_block(prefix, b0, payload, result):
    return DECODE_TMPL.format(p=prefix, b=b0, q=payload, r=result)


def find_all(body, needle):
    return [i for i, l in enumerate(body) if needle in l]


def patch_body(body, kern, xtype):
    n = lambda s: len(find_all(body, s))  # noqa: E731
    # ---- anchor assertions (fail closed) ----
    assert n("scf.yield %live_") == 1, "YIELD_COUNT"
    assert n("kernel.barrier") == 3, "BARRIER_COUNT"
    assert n("_x0 = scalar.extui %cr_dq") == 2, "DECODE_COUNT"
    assert n("low.invoke @g_nvfp4_deq16_low") == 2, "INVOKE_COUNT"
    assert n("vector.store %dq0_0,") == 1, "STORE0_COUNT"
    assert n("vector.store %dq1_0,") == 1, "STORE1_COUNT"
    assert n("_0p_payload = vector.load") == 2, "PROLOGUE_PAYLOAD_COUNT"
    assert n("scf.for %step =") == 1, "FOR_COUNT"
    assert n(CARRY_INIT_OLD) == 1, "CARRY_INIT_COUNT"
    res_old = ("i8, vector<2xi32>, i8, vector<2xi32>, %s" % xtype)
    res_new = ("vector<16xf16>, vector<16xf16>, %s" % xtype)
    # the result-type string occurs in the header and in the yield: exactly 2
    assert n(res_old) == 2, "RESULT_TYPE_COUNT"

    yi = find_all(body, "scf.yield %live_")[0]
    assert "kernel.barrier<workgroup>" in body[yi - 1], "BARRIER_BEFORE_YIELD"

    # ---- 1. loop header: carry init + result type ----
    hi = find_all(body, "scf.for %step =")[0]
    body[hi] = body[hi].replace(CARRY_INIT_OLD, CARRY_INIT_NEW)
    body[hi] = body[hi].replace(res_old, res_new)
    # result-binding list on the left shrinks by 2 (the two payload carries
    # become the two decoded carries; x carry stays): 5 %unused -> 3
    un_old = "%unused_0, %unused_1, %unused_2, %unused_3, %unused_4 = scf.for"
    un_new = "%unused_0, %unused_1, %unused_2 = scf.for"
    assert body[hi].count(un_old) == 1, "UNUSED_LIST"
    body[hi] = body[hi].replace(un_old, un_new)

    # ---- 2. delete the two loop-head decode blocks (14 lines each) ----
    dec_starts = find_all(body, "_x0 = scalar.extui %cr_dq")
    assert len(dec_starts) == 2, "DECODE_COUNT2"
    # remove in reverse order; each block is exactly 14 lines ending with the
    # low.invoke line
    for s in reversed(dec_starts):
        assert "low.invoke @g_nvfp4_deq16_low" in body[s + 13], "DECODE_BLOCK_SHAPE"
        assert all("%dq" in body[s + k] or "%cr_dq" in body[s + k]
                   for k in range(14)), "DECODE_BLOCK_CONTENT"
        del body[s:s + 14]

    # ---- 3. rewire the stores to the carried decoded values ----
    for i, l in enumerate(body):
        if "vector.store %dq0_0," in l:
            body[i] = l.replace("vector.store %dq0_0,", "vector.store %cr_dq0_dec,")
        elif "vector.store %dq1_0," in l:
            body[i] = l.replace("vector.store %dq1_0,", "vector.store %cr_dq1_dec,")

    # ---- 4. prologue: decode payload_0 right after the w2 payload load ----
    pi = find_all(body, "%dq1_0p_payload = vector.load")[0]
    body[pi + 1:pi + 1] = [
        decode_block("pd0", "%dq0_0p_b0", "%dq0_0p_payload", "%pdq0"),
        decode_block("pd1", "%dq1_0p_b0", "%dq1_0p_payload", "%pdq1"),
    ]

    # ---- 5. in-window decode: insert before the barrier that precedes the
    #         yield (the consume barrier), i.e. inside the WMMA window ----
    yi = find_all(body, "scf.yield %live_")[0]
    assert "kernel.barrier<workgroup>" in body[yi - 1], "BARRIER_BEFORE_YIELD2"
    body[yi - 1:yi - 1] = [
        decode_block("nd0", "%dq0_0n_b0", "%dq0_0n_payload", "%ndq0"),
        decode_block("nd1", "%dq1_0n_b0", "%dq1_0n_payload", "%ndq1"),
    ]
    yi += 2  # two list entries inserted above (each holds 14 lines)

    # ---- 6. new yield ----
    y = body[yi]
    y = y.replace("%dq0_0n_b0, %dq0_0n_payload, %dq1_0n_b0, %dq1_0n_payload, %x_rawn",
                  "%ndq0, %ndq1, %x_rawn")
    y = y.replace(res_old, res_new)
    assert "%ndq0, %ndq1, %x_rawn" in y and res_new in y, "YIELD_REWRITE"
    body[yi] = y

    # ---- post-assertions: no dangling references ----
    joined = "\n".join(body)
    for dead in ("%cr_dq0_0_b0", "%cr_dq0_0_payload", "%cr_dq1_0_b0",
                 "%cr_dq1_0_payload", "%dq0_0_x0", "%dq1_0_x0"):
        assert dead not in joined, "DANGLING " + dead
    assert joined.count("low.invoke @g_nvfp4_deq16_low") == 4, "INVOKE_COUNT_FINAL"
    return body


def main():
    src, dst = sys.argv[1], sys.argv[2]
    text = open(src).read()
    lines = text.split("\n")
    out = list(lines)
    # patch in reverse line order so earlier line numbers stay valid
    for kern, (a, b, xtype) in sorted(KERNELS.items(), key=lambda kv: -kv[1][0]):
        # sanity: the def line names this kernel
        assert ('kernel.def export("%s")' % kern) in lines[a - 1], "DEF_LINE " + kern
        body = lines[a - 1:b]
        nb = patch_body(body, kern, xtype)
        out[a - 1:b] = nb
        print("%s: %d -> %d lines" % (kern, len(body), len(nb)))
    open(dst, "w").write("\n".join(out))
    for p in (src, dst):
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        print("sha256 %s %s" % (h[:16], p))


if __name__ == "__main__":
    main()
