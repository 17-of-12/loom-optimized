#!/usr/bin/env python3
"""Row-64 bank model (g_gemm_bf16_store_m128_n64, g_moe_gdn_nvfp4_sc_f16o_k1152_m128i).

Same model as apu-ggu-lds-20261209/work/bank_model.py (calibrated to the two measured
facts of gu: W=72 -> 1.0x, W=64 -> 8.0x on the 16-row x2-lane load class), with the
access classes taken from the ISA-verified loops of the two row-64 kernels:

gemm K-loop [0x1300,0x17a4): 32 ds_load_b128 + 6 ds_store_b128 + 16 wmma + 2 barrier
  - 16 x-fragment loads: rows wave_row+{0..15} (2 groups +0/+16 rows), 1 4-word block,
    offsets {0..112, 2304..2416} -> class load16
  - 16 w loads: rows wave_col+{0,16}+{0..15}, 1 block, offsets 18432+{0..112, 2304..2416} -> load16
  - 4 x stores: rows wi/2 (128 rows), blocks {j, j+4} -> class xstore
  - 2 w stores: rows wi/4 (64 rows), blocks {h, 2+h, 4+h, 6+h} -> class wstore

gdn K-loop [0x129c,0x19f8): 48 ds_load_b128 + 8 ds_store_b128 + 32 wmma + 2 barrier
  - 16 x-fragment loads: load16 (as gemm)
  - 32 w loads: rows wave_col+{0,16,32,48}+{0..15}, 1 block -> load16
  - 4 x stores: xstore (as gemm)
  - 4 w stores: rows wi/2 (128 rows), blocks {j, j+4} (wc0_0 = +0 f16, wc0_1 = +16 f16;
    w_per_row=2) -> xstore class (same structure as the x stores)

Row stride in words = W/2 (W = tile width in f16). Base layout, no swizzle.
"""
BANKS = 32


def hits_for(rows, blocks, W, swz=lambda r, k: k):
    words = W // 2
    h = [0] * BANKS
    for r in rows:
        for k in blocks:
            start = (swz(r, k) * 4 + r * words) % BANKS
            for w in range(4):
                h[(start + w) % BANKS] += 1
    nwords = len(rows) * len(blocks) * 4
    return max(h) / (nwords / BANKS)


def load16(W):
    worst = 0
    for r0 in (0, 16, 32, 48, 64, 80, 96, 112):
        for k in range(8):
            worst = max(worst, hits_for(range(r0, r0 + 16), [k], W))
    return worst


def xstore(W):
    worst = 0
    for r0 in (0, 16, 32, 48, 64, 80, 96, 112):
        for j in range(4):
            worst = max(worst, hits_for(range(r0, r0 + 16), [j, j + 4], W))
    return worst


def wstore(W):
    worst = 0
    for r0 in (0, 8, 16, 24, 32, 40, 48, 56):
        for half in (0, 1):
            worst = max(worst, hits_for(range(r0, r0 + 8), [half, half + 2, half + 4, half + 6], W))
    return worst


if __name__ == "__main__":
    for W in (64, 66, 68, 70, 72):
        g = {"load16": round(load16(W), 2), "xstore": round(xstore(W), 2), "wstore": round(wstore(W), 2)}
        print(f"W={W}: gemm worst {max(g.values()):.2f}x  gdn worst {max(g['load16'], g['xstore']):.2f}x   {g}")
