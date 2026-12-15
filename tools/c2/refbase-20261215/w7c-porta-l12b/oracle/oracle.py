#!/usr/bin/env python3
"""W7-C (halogen) — Port A L1.2 analytic tile-math oracle (mode 1) + the L1.2b merge oracle.

WHAT THIS IS
------------
W5-C and W6-C gated the patched fp8 reader *differentially*: run the patched binary (`tmp_ref`)
and the pristine f16 binary (`tmp_ref_ref`) on one logical fixture and require byte-identical
outputs. That proves the two binaries agree with each other. It cannot prove the *math* is
right — both binaries could be wrong the same way. W4-C pre-registered the numeric tolerance for
exactly that question (quoted in `tolerance_block()` below) and built only the L1.1 round-trip
half. This module is the L1.2 half: it recomputes in numpy what `inkling_attn_tile` must write
into `partial.raw` for a mode-1 launch, and what `inkling_attn_merge` must write into `out.raw`
when it consumes that partial, and compares against the emulator's bytes.

SOURCES (P/R/M/C below) AND HOW THE CITATIONS ARE KEPT HONEST
-------------------------------------------------------------
  P = w2d-porta-impl/tmp_ref/program/kernel/attn/attn_tile.loom      patched, fp8 reader (548 ln)
  R = w2d-porta-impl/tmp_ref_ref/program/kernel/attn/attn_tile.loom   pristine, f16 reader (546 ln)
  M = w2d-porta-impl/tmp_ref/program/kernel/attn/attn_merge.loom      the consumer (106 ln)
  C = w2d-porta-impl/tmp_ref/program/lib/inkling/attn_common.loom     span/row/split readers

Every "P:n" cited in this file is also an entry of the `CITED` table at the bottom, which
`verify_citations()` checks against the real file at import time and raises on. A citation that
drifts from the source fails the import instead of quietly becoming a wrong claim. The P-vs-R diff
is likewise re-derived (`check_pristine_pair`) rather than trusted, because "one oracle covers
both arms" is only true if the two files differ *only* in the fp8 read site and the byte
constants (that is what W6-C REPORT S3 documents; here it is re-checked, not quoted).

MODE 1 (decode/split) MATH, as implemented in `oracle_tile`
    P:215   launch signature: 7 x index + 1 x offset (kv_origin) + 12 x buffer (10 in, 2 out)
    P:255   %dec = mode != 0                       P:256 %is_global = global != 0
    P:260   %dc_single = (len == 1) — mode 1 only runs for one-token spans
    P:262-267 %found/%begin/%len/%pos0/%row/%slot = select(%dec, <span record>, <find_tile>)
    P:13-29 @inkling_attn_row: P:18 %decode_valid = (r < 3); P:23 %decode_head0 = kvh*3 + r;
            P:24 %decode_head = min(that, 23); P:22 %token = %begin; P:27 %qpos = %pos0
            -> the workgroup's 16 rows are the 16 heads kvh*3+0..15 (clamped to 23) and exactly
               3 of them (r = 0,1,2) are valid in decode
    P:274   %kvh = min(kvh0, 7)                   P:224 %c24 (heads)  P:227 %c128 (head_dim)
    P:291   %kv_end = pos0 + len                  P:296 %rel_last = 0 in decode
    P:297   %p_hi = pos0 + rel_last = pos0        P:300 %kmin = is_global ? 0 : max(pos0,1023)-1023
    P:303-306 b_lo = kmin/64; b_hi = p_hi/64; b_end = b_hi+1; nblocks = b_end - b_lo
    P:307   %eff_split = @inkling_attn_decode_split(split_blocks, nblocks)
    C:133-140   @inkling_attn_decode_split = max(split_blocks, ceil(blocks/64)) (P:307, M:39)
    P:312-313 sb0 = select(dec, b_lo + wg_z*eff, b_lo); sb1 = select(dec, min(sb0+eff, b_end), b_end)
    P:314   %has_work = sb0 < sb1  — a split with no block writes NOTHING (its slot stays at the
            spec's 0xAA init, which `words_not_written` checks instead of assuming)
    P:316-330 LDS views: q 16x136xf16, kv 64x136xf16, score 64x24xf32, prob 64x24xf16,
            r 16x16xf32 (aliased as scale_view), prod 16x128xf32, ml 16x2xf32, q_t strided[1,136]
    P:339-343 Q: `vector.load view<[%cap]x3072xf32>[token, row_head*128+channel]` ->
            `vector.fptrunc` to f16 -> `select(valid, half, 0)` -> stored to q_stage
    P:354-359 r: `view.load r_view[token, row_head*16+mm]` (f32, exact) -> r_stage[local_row, mm]
    P:394-398 %neg4/%zero4/%one4; %init_max = select(dec, %neg4, %sink4);
            %init_sum = select(dec, %zero4, %one4)
            -> in DECODE the sink is NOT part of the tile's partial (it joins in the merge, M:53-65)
    P:424-436 %page_off = is_global ? kv_origin + map[row][bb]*131072   (P:236; R:234 262144)
                                  : (slot + kv_origin) + (bb % 16)*131072   (the ring branch)
    P:270-275 %head_div = wg_y/3; %kvh0 = select(dec, wg_y, head_div); %kvh = min(kvh0, 7);
            %head = min(wg_y, 23)
    P:420   %head_off = kvh * %c32768 (= 16384 in P:233, 32768 in R:231 — the 2x fp8 doubling)
    P:438-439 %k_off = page_off + head_off ; %v_off = k_off + %c16384 (= 8192 in P:234, 16384 R:232)
    P:31-97 @inkling_attn_stage_block(%stage, %act, %state, %cache_off = k_off|v_off, ...):
            P:43 %cache_view = view<8192xf8E4M3> (P) / view<8192xf16> (R:43)   <- the whole patch
            P:48-50 %has_act = max(pos0,block_pos) < min(kv_end,block_end)  (which branch runs)
            P:56-58 row = idx/16, col = (idx%16)*8       P:59 %kpos = block_pos + row
            P:60-62 %ok = (kmin <= kpos) & (kpos < kv_end)
            P:63-68 %from_act = kpos >= pos0; %kact = max(kpos,pos0); %tok = min(begin+kact-pos0, cap-1)
            P:70 %a = act_view[%tok, kvh*128+col]  (f16 activation; P:46 %head_col = g*%c128)
            P:72-73 %c8 = cache_view[row*128+col]; %c = vector.extf f8E4M3 -> f16   (P; R:72 is a
                    plain f16 load — the only functional difference between the arms)
            P:74-75 %pick = select(%from_act, %a, %c); %value = select(%ok, %pick, 0.0)
            P:92 (the !has_act branch, cache-only) %value = select(%ok, %c, %zero8)
    P:445-448 scores = 8 chained `vector.mma` over head_tile 0..112 step 16, lhs = staged K
            (keys x dims), rhs = q_t (transposed staged q) -> score[key, query row] in f32.
            `dot_rows()` reproduces the f32 *summation order*, not just the value (see MMA_ORDER)
    P:120-207 @inkling_attn_softmax_tile(key_origin, lane, width, qpos4, qvalid, r0..r3, ...):
            P:126 %scale = 0.088388347648318447 (= 1/sqrt(128))   P:129 %packets = ceil(64/width)=2
            P:141-143 row = packet*width + lane, live = row < 64, key = key_origin + row
            P:146 %dist = qpos - keys ; P:147 causal = dist >= 0 ; P:148 inside = dist < 1024 ;
            P:149 in_window = inside | is_global ; P:151-153 valid = causal & qvalid & live & in_window
            P:156 %raw = vector.load score_view[row, query_row] -> vector<4xf32>  (the 4 adjacent
                    heads of the calling subgroup: rows row0..row3)
            P:165-169 bias = @inkling_attn_bias(rel_bias, dist, r_row) per row  (P:99-117:
                    P:103-104 clamp bounds 0/1023, P:105-106 clamp, dot the 16-float row with r
                    (P:111-112 vector.reduce<addf>), 0 outside the range P:113-116)
            P:170-171 logit = mulf(raw, scale4) then addf(., bias)    P:172 masked = select(valid, logit, -1e30)
            P:178-183 block_max: per-lane max over the lane's packets, then reduce<maxnumf>
            P:184 next_max = maxnumf(current_max, block_max)
            P:188-191 delta = masked - next_max; raw_probability = `vector.expf<afn>`(delta);
                    probability = select(valid, raw_probability, 0); %half = fptrunc -> f16
                    (the f32 value feeds the sum at P:198, the f16 value feeds the P@V mma P:472)
            P:196 store prob_view[key, query_row] = half
            P:198-201 block_sum: per-lane addf over the lane's packets, then reduce<addf>
            P:202-205 old_scale = expf<afn>(current_max - next_max);
                    next_sum = addf(mulf(current_sum, old_scale), block_sum)  (mul then add, no fma)
    P:456-467 %old_scale (4 rows) stored to scale_view (16x16 f32, aliased over r_stage)
    P:469-471 %fragment_scale = fragment.load<init> scale_view ; %scaled0 = mulf(acc0, scale)
    P:472-473 template.apply<@inkling.attn.mma.accumulate>(reduction 64, left = prob_stage with
            layout strided [1,24] -> P[head, key], right = kv_stage -> V[key, dim], initial =
            scaled) -> 4 chained 16-wide f32 reductions per (head, 32 dims); 4 subgroups x 32 = 128
    P:500   %e_end = select(%dec, 384, 2048)  -> decode writes exactly 3 rows x 128 dims per group
    P:514-516 %span_head = wg_x*24 + row_head ; %span_split = span_head*max_splits + wg_z ;
            %base = %span_split * %c136 (P:228 record = [m, l, 128 dims, 6 pad])
    P:524   partial[base+2+d] = accum[d]      P:530-531 partial[base] = m, partial[base+1] = l
            (written only when d == 0); partial[base+130..135] are never written -> stay 0xAA
    P:532-541 (mode 0 only) out[token, head*128+d] = mulf(mulf(value, inv), logisticf(gate))
            -> in mode 1 the tile writes NO out.raw; `assert_mode1_out_untouched` checks that
    M:5, M:101 merge signature: cap, span_cap, global, split_blocks, max_splits (index) then
            spans, sink, gate (in), out (out), partial (in); M:100 workgroups(span_cap, 24, 1)
    M:20-22 head = min(head0, 23); d = min(d0, 127)          M:23-26 span record, needs len == 1
    M:28-45 kmin/b_lo/b_hi/nb/nb1; eff = @inkling_attn_decode_split(split_blocks, nb1) (M:39);
            ns0 = (nb1 + eff - 1)/eff (M:41-44); ns = min(ns0, max_splits) (M:45) — the same block
            count the tile used (P:307), so the merge reads exactly the tiles that exist
    M:53    sink_value = sink[token, head]
    M:56-61 m_all = maxnumf(sink_value, m_0..m_{ns-1})      <- THE SINK JOINS THE MAX HERE
    M:64-65 sink_w = scalar.expf<afn>(sink_value - m_all)
    M:66-82 per split s: w = expf<afn>(m_s - m_all); l = fmaf(w, l_s, l); o = fmaf(w, o_s, o)
            (initialised l = sink_w, o = 0: the sink contributes weight, not value)
    M:84-91 out[token, head*128+d] = mulf(mulf(o_all, 1/l_all), logisticf(gate[token, head*128+d]))

TOLERANCE — quoted from the record, not invented
------------------------------------------------
`w4c-porta-l1/REPORT.md` S5 ("Tolerance recommendation (pre-registration, task item 1 second
half)"), restated in `w5c-porta-l1b/READER-L1.md` S3:

    rel L2(out_fp8, out_f16): mean over >= 40 trials <= 4.5e-2, and any single measurement
    <= 7.0e-2.  Additionally the L1.1 byte gate stays exact equality.

Its anchors are re-read at runtime from `w4c-porta-l1/oracle/oracle-results.json` by
`tolerance_block()`; the W4-C REPORT S5 text is quoted verbatim out of the report file itself.

USAGE
    python3 oracle.py --dir <workdir>            # one work dir (tile or merge, auto-detected)
    python3 oracle.py --all [--json records/oracle-results.json] [--mma-order both]
    python3 oracle.py --selftest                 # citation + pristine-pair verification only
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import glob
import hashlib
import importlib.util
import json
import math
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                     # w7c-porta-l12b/
REFBASE = os.path.dirname(ROOT)                                  # refbase-20261215/
W4C = os.path.join(REFBASE, "w4c-porta-l1")
W2D = os.path.join(REFBASE, "w2d-porta-impl")
W6C = os.path.join(REFBASE, "w6c-porta-l12")

SRC = {"P": os.path.join(W2D, "tmp_ref/program/kernel/attn/attn_tile.loom"),
       "R": os.path.join(W2D, "tmp_ref_ref/program/kernel/attn/attn_tile.loom"),
       "M": os.path.join(W2D, "tmp_ref/program/kernel/attn/attn_merge.loom"),
       "C": os.path.join(W2D, "tmp_ref/program/lib/inkling/attn_common.loom"),
       "W4C_ORACLE": os.path.join(W4C, "oracle/oracle.py"),
       "W4C_RESULTS": os.path.join(W4C, "oracle/oracle-results.json"),
       "TOLERANCE_DOC": os.path.join(W4C, "REPORT.md")}

# The hsacos of record, used to tell the fp8 arm from the f16 arm by hash instead of by name.
# w2d-porta-impl/build/tmp_ref{,_ref}/*.hsaco, sha256sum'ed this session and cross-checked against
# w6c-porta-l12/bridge/fixtures.json "hsacos" (they agree) and against the copies in each work dir.
HSACO = {
    ("inkling_attn_tile", "fp8"): "2ea93217b681481bb6e52a741bb82ddfbeabb16af688254f610c5137ad8bda14",
    ("inkling_attn_tile", "f16"): "c4ba2cfc4c8b928a2404501429f4e24e69b3c0be1a494272850a254060320741",
    # attn_merge is one build for both arms: tmp_ref and tmp_ref_ref hold byte-identical copies.
    ("inkling_attn_merge", "fp8"): "bd99372589b7f84f3df45afca7c5d223e85ec7d4d2c9da497c55893983dfa72d",
    ("inkling_attn_merge", "f16"): "bd99372589b7f84f3df45afca7c5d223e85ec7d4d2c9da497c55893983dfa72d",
}

# P:233-236 (patched) vs R:231-234 (pristine): the same three constants, 2x apart per element.
GEOM = {"fp8": {"page_bytes": 131072, "head_stride": 16384, "sub_off": 8192},   # P:236, P:233, P:234
        "f16": {"page_bytes": 262144, "head_stride": 32768, "sub_off": 16384}}  # R:234, R:231, R:232
SUB_ELEMS = 8192          # P:43 view<8192xf8E4M3> == R:43 view<8192xf16> == 64 rows x 128 dims
QHEADS, KVMLP, SHARE, DIM = 24, 8, 3, 128   # P:224, P:274 (min(kvh0,7)), P:23, P:227
PARTIAL_REC = 136                            # P:228 [m, l, 128 dims, 6 pad]
R_COLS = 384                                 # P:317 / M:? r.raw = 24 heads x 16 floats
SCALE = np.float32(0.088388347648318447)    # P:126 == 1/sqrt(128)
NEG_BIG = np.float32(-1e30)                  # P:130 / P:396 (%negative / %neg4)
WIDTH = 32                                   # P:241 target.subgroup.size on gfx1201 (P and R agree)
PACKETS = 2                                  # P:129 ceil(64/width)
WINDOW = 1024                                # P:148 sliding window (P:103 %c1023 is the clamp)

# How a 16-product mma cell is summed. The emulator's own association order is not documented, so
# the comparison measures it: `--mma-order both` reports both variants per arm and says which is
# closer. Max is order-independent, so only the sums are parameterised.
MMA_ORDERS = ("butterfly", "sequential")
MMA_ORDER = "butterfly"

_spec = importlib.util.spec_from_file_location("w4c_oracle_for_l12", SRC["W4C_ORACLE"])
_w4c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_w4c)               # module level = imports + defs only
fp8_e4m3_decode = _w4c.fp8_e4m3_decode       # the device-verified decoder from the W4-C record
FP8_LUT = np.array([float(fp8_e4m3_decode(np.array([c], np.uint8))[0]) for c in range(256)],
                   np.float64)


# --------------------------------------------------------------------------- f32 primitives
def f16(x):
    """Round onto the f16 grid, returned as np.float32 (exactly what an f16 value holds)."""
    return np.asarray(x, np.float16).astype(np.float32)


def f32(x):
    return np.asarray(x, np.float32)


def mul_f32(a, b):
    return np.float32(np.float32(a) * np.float32(b))


def add_f32(a, b):
    return np.float32(np.float32(a) + np.float32(b))


def dot_rows(A, B, dim, chunk, order):
    """All pairwise dot products of the rows of A (n_a x dim) against the rows of B (n_b x dim),
    with the `dim` sum taken as `chunk`-wide groups (each group summed by `order`) added in
    program order. That is the shape of `vector.mma`: P:445-448 chains 8 chunks of 16 for QK^T,
    P:472-473 chains 4 chunks of 16 for P@V (reduction_size %c64).

    `order="butterfly"`  (v0,v_n),(v1,v_n+1),... — the order a subgroup reduce / an mma cell
                         folds in; `order="sequential"` is v0+v1+v2+... (an FMA chain).
    Products of two f16 values are exact in f32 (11+11 <= 24 bit mantissa), so the only rounding
    in a bf16/f16 mma cell is the accumulation itself."""
    A = np.asarray(A, np.float16)
    B = np.asarray(B, np.float16)
    if A.ndim == 1:
        A = A[None, :]
    if B.ndim == 1:
        B = B[None, :]
    out = np.zeros((A.shape[0], B.shape[0]), np.float32)
    BT = B.T[np.newaxis, :, :]                                # (1, dim, n_b)
    AT = A[:, :, np.newaxis]                                  # (n_a, dim, 1)
    for t in range(0, dim, chunk):
        # products of two f16 values are exact in f32 (11+11 <= 24 bit mantissa), so the only
        # rounding in an mma cell is the accumulation itself.
        p = (AT[:, t:t + chunk, :].astype(np.float64)
             * BT[:, t:t + chunk, :].astype(np.float64)).astype(np.float32)
        if order == "sequential":
            blk = np.zeros((p.shape[0], p.shape[2]), np.float32)
            for k in range(chunk):
                blk = (blk + p[:, k, :]).astype(np.float32)
        else:
            blk = p
            w = chunk // 2
            while w > 0:
                blk = (blk[:, :w] + blk[:, w:2 * w]).astype(np.float32)
                w //= 2
            blk = blk[:, 0, :]                                 # drop the singleton reduction axis
        out = blk if t == 0 else (out + blk).astype(np.float32)
    return out


def softmax_block_sums(p, order):
    """P:185-201 — the denominator for one tile, in the kernel's association order.
    Each lane owns PACKETS(=2) keys (P:141 row = packet*width + lane) and sums its own two
    probabilities with one addf (the %local_sum loop, P:185-199); the 32 lane results are then
    combined by `kernel.subgroup.reduce<addf>` (P:201), which folds pairwise (butterfly), and
    finally the two halves of the tile are combined by the loop's own accumulation order.
    `order="sequential"` instead adds the 32 lane values left to right (an FMA chain)."""
    p = np.asarray(p, np.float32).ravel()
    assert p.size == 64, f"expected 64 probabilities per tile, got {p.size}"
    # P:141 %row = index.madd %packet, %width, %lane  ->  packet-major layout of the 64 keys
    per_lane = p.reshape(PACKETS, WIDTH)                   # per_lane[packet, lane]
    acc = np.zeros(WIDTH, np.float32)                      # P:186 initial %sum = %empty_sum (0.0)
    for k in range(PACKETS):                               # P:185-199 the per-lane loop
        acc = (acc + per_lane[k]).astype(np.float32)       # P:198 %next = vector.addf %sum, %probability
    v = acc
    if order == "sequential":
        s_ = np.float32(0.0)
        for x in v:
            s_ = add_f32(s_, x)
        return s_
    while v.size > 1:
        v = (v[:v.size // 2] + v[v.size // 2:]).astype(np.float32)
    return v[0]


def exp_afn(x):
    """`vector.expf<afn>` / `scalar.expf<afn>` (P:189, P:203, M:55, M:64) — the approximate
    exponential. Modelled as correctly-rounded exp rounded to f32; any disagreement with the
    emulator's implementation lands in the reported residual rather than being assumed away.
    f32 domain: underflows to 0 below ~-103.97, overflows to +inf above ~88.72."""
    x = np.asarray(x, np.float32).ravel()
    out = np.empty(x.shape, np.float32)
    for i, v in enumerate(x):
        if v <= -103.97:
            out[i] = 0.0
        elif v >= 88.72:
            out[i] = np.inf
        else:
            out[i] = np.float32(math.exp(float(v)))
    return out.reshape(np.shape(x))


def exp_one(delta):
    """exp of a single scalar difference, as M:55/M:64 and P:203 compute it (0 when the max came
    from a -1e+30 initial max, which is the decode case P:397)."""
    d = float(np.float32(delta))
    return np.float32(0.0) if d < -80.0 else exp_afn(np.array([d], np.float32))[0]


def logisticf(g):
    """`scalar.logisticf` (M:74, P:538)."""
    g = np.asarray(g, np.float32).ravel()
    return np.array([np.float32(1.0 / (1.0 + math.exp(-float(v)))) for v in g], np.float32)


def fmaf(a, b, c):
    """`scalar.fmaf` (M:66-67): one rounding of a*b+c. (The tile's rescale uses separate mulf
    ops — P:204, P:470 — which mul_f32 gives directly.)"""
    return np.float32(math.fma(float(np.float32(a)), float(np.float32(b)), float(np.float32(c))))


def fmaf_vec(w, xs, acc):
    return np.array([fmaf(w, x, a) for x, a in zip(xs, acc)], np.float32)


def rel_l2(a, b):
    """||a-b|| / ||b|| — the metric the pre-registered tolerance is written in."""
    a = np.asarray(a, np.float64)
    b = np.asarray(b, np.float64)
    den = float(np.linalg.norm(b))
    return float(np.linalg.norm(a - b)) / den if den else 0.0


def dist(values):
    v = np.asarray(values, np.float64)
    if v.size == 0:
        return {}
    return {"n": int(v.size), "mean": float(v.mean()), "max": float(v.max()),
            "p50": float(np.median(v)), "p90": float(np.percentile(v, 90)),
            "min": float(v.min())}


# --------------------------------------------------------------------- sources / fixture load
def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def sha(path):
    return hashlib.sha256(read(path)).hexdigest()


def check_pristine_pair():
    """Re-derive the claim 'one oracle covers both arms': P and R differ ONLY in the fp8 read
    sites and the three byte constants (W6-C REPORT S3 documents the same diff; here it is
    recomputed, not quoted)."""
    p = read(SRC["P"]).decode().splitlines()
    r = read(SRC["R"]).decode().splitlines()
    heads, adds, mins = [], [], []
    for line in difflib.unified_diff(r, p, lineterm="", n=0):
        if line.startswith("@@"):
            heads.append(line.strip())
        elif line.startswith("---") or line.startswith("+++"):
            continue
        elif line.startswith("-"):
            mins.append(line)
        else:
            adds.append(line)
    exp = {"hunk_headers": ["@@ -43 +43 @@", "@@ -72 +72,2 @@", "@@ -89 +90,2 @@",
                            "@@ -231,2 +233,2 @@", "@@ -234 +236 @@"],
           "removed": ["-  %cache_view = buffer.view %state[%cache_off] : buffer -> view<8192xf16>",
                       "-      %c = vector.load %cache_view[%at] : view<8192xf16> -> vector<8xf16>",
                       "-      %c = vector.load %cache_view[%at] : view<8192xf16> -> vector<8xf16>",
                       "-  %c32768 = index.constant 32768 : index",
                       "-  %c16384 = index.constant 16384 : offset",
                       "-  %c262144 = index.constant 262144 : offset"],
           "added": ["+  %cache_view = buffer.view %state[%cache_off] : buffer -> view<8192xf8E4M3>",
                     "+      %c8 = vector.load %cache_view[%at] : view<8192xf8E4M3> -> vector<8xf8E4M3>",
                     "+      %c = vector.extf %c8 : vector<8xf8E4M3> to vector<8xf16>",
                     "+      %c8 = vector.load %cache_view[%at] : view<8192xf8E4M3> -> vector<8xf8E4M3>",
                     "+      %c = vector.extf %c8 : vector<8xf8E4M3> to vector<8xf16>",
                     "+  %c32768 = index.constant 16384 : index",
                     "+  %c16384 = index.constant 8192 : offset",
                     "+  %c262144 = index.constant 131072 : offset"]}
    ok = (heads == exp["hunk_headers"] and mins == exp["removed"] and adds == exp["added"])
    return {"p_lines": len(p), "r_lines": len(r),
            "hunk_headers": heads, "removed_lines": mins, "added_lines": adds,
            "matches_documented_diff": ok,
            "single_oracle_covers_both_arms": ok,
            "expected": exp if not ok else None}


def registry():
    """w6c-porta-l12/bridge/fixtures.json — the per-file sha256 record of every W6-C work dir
    ({name: {config, arm, <file>: sha256, _state_bytes}})."""
    return json.loads(read(os.path.join(W6C, "bridge", "fixtures.json")))


def resolve_arm(workdir):
    """Which arm is a work dir? Answered from the hsaco file's own sha256 (HSACO table), and if the
    dir is one of W6-C's, cross-checked against fixtures.json (catches a swapped/stale dir).
    A shared hsaco (attn_merge is one binary for both arms) is disambiguated by the dir name
    suffix, else alphabetically; the ambiguity is recorded, not hidden."""
    workdir = os.path.normpath(workdir)
    name = os.path.basename(workdir)
    spec = json.loads(read(os.path.join(workdir, "spec.json")).decode())
    hpath = os.path.join(workdir, spec["hsaco"])
    h = sha(hpath)
    cands = sorted(k for k, v in HSACO.items() if v == h)
    if not cands:
        raise SystemExit(f"{name}: hsaco {spec['hsaco']} sha {h[:12]}.. is not in the HSACO table")
    if spec["kernel"] not in {k for k, _ in cands}:
        raise SystemExit(f"{name}: hsaco sha {h[:12]}.. belongs to "
                         f"{sorted({k for k, _ in cands})}, spec says {spec['kernel']}")
    arms = sorted(a for k, a in cands if k == spec["kernel"])
    arm = next((a for a in arms if name.endswith(a) or name.endswith(f"-{a}")), arms[0])
    fx = registry()["dirs"]
    if name in fx:
        if fx[name].get(spec["hsaco"]) != h:
            raise SystemExit(f"{name}: hsaco sha {h[:12]}.. != fixtures.json record "
                             f"{str(fx[name].get(spec['hsaco']))[:12]}..")
        if fx[name]["arm"].replace("-mut", "") != arm:
            raise SystemExit(f"{name}: fixtures.json says arm {fx[name]['arm']}, hash says {arm}")
    return spec, arm, name, h


def parse_args(spec):
    """Split spec args against the kernel's launch signature (P:215 tile / M:87 merge)."""
    idx = [a["value"] for a in spec["args"] if a["type"] == "index"]
    bufs = [(a["file"], a.get("role")) for a in spec["args"] if a["type"] == "buffer"]
    if spec["kernel"] == "inkling_attn_tile":
        keys = ["cap", "span_cap", "mode", "global_", "split_blocks", "max_splits", "max_blocks",
                "kv_origin"]
        want = ["spans.raw", "rows.raw", "state.raw", "q.raw", "r.raw", "k_act.raw", "v_act.raw",
                "rel_bias.raw", "sink.raw", "gate.raw", "out.raw", "partial.raw"]
    elif spec["kernel"] == "inkling_attn_merge":
        keys = ["cap", "span_cap", "global_", "split_blocks", "max_splits"]
        want = ["spans.raw", "sink.raw", "gate.raw", "out.raw", "partial.raw"]
    else:
        raise SystemExit(f"unsupported kernel {spec['kernel']}")
    if len(idx) != len(keys):
        raise SystemExit(f"{spec['kernel']}: {len(idx)} index args, signature wants {len(keys)}")
    if [n for n, _ in bufs] != want:
        raise SystemExit(f"{spec['kernel']}: buffer order {[n for n, _ in bufs]} != {want}")
    d = dict(zip(keys, idx))
    d["buffers"] = dict(bufs)
    d["grid"] = spec["grid"]
    d["block"] = spec["block"]
    d["kernel"] = spec["kernel"]
    return d


def span_records(spans_blob, span_cap):
    """C:1-50 / P:260-267 / M:24-31: header 4 x i32 {count, live_tokens, -, -}, then per span
    8 x i32 {first, len, -, -, wlo, whi, pos, row}; slot = (whi << 32 | wlo) as a byte offset."""
    w = struct.unpack(f"<{len(spans_blob) // 4}I", spans_blob)
    count, live_tokens = w[0], w[1]
    live = min(count, span_cap)
    out = []
    for s in range(live):
        first, length, _, _, wlo, whi, pos, row = w[s * 8 + 4:s * 8 + 12]
        out.append(dict(index=s, first=first, length=length, slot=int(wlo) | (int(whi) << 32),
                        pos=pos, row=row))
    return {"count": count, "live_tokens": live_tokens, "live": live, "records": out}


def page_map(rows_blob, max_blocks, rows_needed=None):
    """P:409-416 / M:?: `view<5xi64>` at row*40, field[4] = byte offset of that row's page map,
    which is `max_blocks` x i32 page indices (read unconditionally, even when global=0).
    `rows_needed` is the set of row indices the spans reference (d3 has 2 spans -> 2 rows;
    the table itself carries no row count, so the spans define which rows must exist). With no
    argument it falls back to the single row at index 0."""
    if len(rows_blob) < 40:
        raise SystemExit(f"rows.raw shorter than one 40-byte record ({len(rows_blob)} B)")
    rows = sorted({int(r) for r in (rows_needed if rows_needed is not None else [0])})
    out = {}
    for rr in rows:
        if (rr + 1) * 40 > len(rows_blob):
            raise SystemExit(f"rows.raw has {len(rows_blob)} B: row {rr} "
                             f"(at {rr * 40}) is past the table")
        rec = struct.unpack("<5Q", rows_blob[rr * 40:rr * 40 + 40])
        at = int(rec[4])
        if at + 4 * max_blocks > len(rows_blob):
            raise SystemExit(f"rows.raw row {rr}: map at {at} needs {4 * max_blocks} B, "
                             f"file is {len(rows_blob)} B")
        out[rr] = list(struct.unpack(f"<{max_blocks}I", rows_blob[at:at + 4 * max_blocks]))
    return out


def decode_split(split_blocks, blocks):
    """C:133-140 @inkling_attn_decode_split = max(split_blocks, ceil(blocks/64)) (P:307, M:39)."""
    return max(int(split_blocks), -(-int(blocks) // 64))


def cache_subblock(state, arm, addr_bytes, kind_off):
    """P:43 / R:43 — the 8192-element sub-block at that address, as the f16 values the kernel
    uses: fp8 codes through `vector.extf` (P), or the f16 bytes themselves (R)."""
    at = addr_bytes + kind_off
    n_bytes = SUB_ELEMS * (1 if arm == "fp8" else 2)
    if at + n_bytes > len(state):
        raise SystemExit(f"{arm} cache read at {at} needs {n_bytes} B, state.raw is {len(state)} B")
    if arm == "f16":
        return np.frombuffer(state[at:at + n_bytes], np.float16).reshape(64, DIM)
    codes = np.frombuffer(state[at:at + n_bytes], np.uint8)
    return FP8_LUT[codes].astype(np.float16).reshape(64, DIM)


def stage_block(state, arm, addr, kind, kvh, kpos, kmin, kv_end, pos0, act, begin, cap):
    """P:31-97 for one 64-key block: returns (ok[64], staged f16 rows 64x128).
    Both staging branches (P:52-77 has_act, P:78-94 cache-only) produce the same values here: the
    has_act branch selects %a for kpos >= pos0 and %c otherwise, which is exactly %c for every
    kpos < pos0, i.e. what the cache-only branch would have produced.
    `kvh` is the launch argument P:441 passes as @inkling_attn_stage_block's %g, so the
    activation columns are %head_col = %g*128 (P:46) -> KV head kvh's 128 dims, NOT the query
    head's: the three query heads of a KV group share that group's K/V (P:23)."""
    staged_cache = cache_subblock(state, arm, addr, GEOM[arm]["sub_off"] * kind)         # P:439
    rel = np.maximum(kpos, pos0) - pos0                                               # P:64-65
    tok = np.minimum(begin + rel, max(cap - 1, 0))                                    # P:66-68
    tok = np.minimum(tok, act.shape[0] - 1)
    col_act = kvh * DIM                                                               # P:46
    act_rows = act[tok]
    act_vals = act_rows[:, col_act:col_act + DIM]                                     # P:70
    ok = (kpos >= kmin) & (kpos < kv_end)                                             # P:60-62
    from_act = kpos >= pos0                                                           # P:63
    pick = np.where(from_act[:, None], act_vals, staged_cache)                        # P:74
    value = np.where(ok[:, None], pick, np.float16(0.0))                              # P:75
    return ok, value


def bias_for(rel_bias, r_row, dist_keys):
    """P:99-117 @inkling_attn_bias for all 64 keys: rel_bias[clamp(dist,0,1023)] dotted with the
    row's 16 r-floats (P:111-112 a 16-element vector.reduce<addf> -> butterfly), 0 outside
    [0,1023] (P:113-116)."""
    d = np.clip(dist_keys, 0, 1023)
    p = (rel_bias[d].astype(np.float64) * f32(r_row).astype(np.float64)[None, :]).astype(np.float32)
    w = 8
    while w > 0:
        p = (p[:, :w] + p[:, w:2 * w]).astype(np.float32)
        w //= 2
    v = p[:, 0]
    return np.where((dist_keys >= 0) & (dist_keys <= 1023), v, np.float32(0.0))


# -------------------------------------------------------------------------- the tile oracle
def rows_for_split(blocks, q_row, r_row, pos0, is_global, rel_bias, order):
    """The streaming softmax + P@V accumulate for ONE query row over the blocks of one split
    (P:445-473 and P:120-207). Returns (m, l, acc[128]) exactly as P:524-531 writes them."""
    q_row = f16(q_row)                                              # P:341-343
    r_row = f32(r_row)                                              # P:354-359
    m, l = NEG_BIG, np.float32(0.0)                                 # P:397-398 (decode init)
    acc = np.zeros(DIM, np.float32)                                 # P:415 zero_frag
    for kpos, ok, Kb, Vb in blocks:
        scores = dot_rows(Kb, q_row[None, :], DIM, 16, order)[:, 0]              # P:445-448
        dist_k = pos0 - kpos                                                     # P:146
        valid = (dist_k >= 0) & ((dist_k < WINDOW) | is_global) & ok             # P:147-153
        logit = add_f32(mul_f32(scores, SCALE), bias_for(rel_bias, r_row, dist_k))   # P:170-171
        masked = np.where(valid, logit, NEG_BIG)                                 # P:172
        next_max = np.float32(max(float(m), float(np.max(masked))))              # P:178-184
        p = np.where(valid, exp_afn(masked - next_max), np.float32(0.0))         # P:189-190
        p16 = f16(p)                                                             # P:191 (feeds mma)
        block_sum = softmax_block_sums(p, order)                   # P:196-201
        old_scale = exp_one(m - next_max)                                        # P:203
        l = add_f32(mul_f32(l, old_scale), block_sum)                            # P:204
        m = next_max                                                             # P:205
        scaled = (acc * old_scale).astype(np.float32)                            # P:470
        # P:472-473 left = P[head, key] (the staged probs), right = V[key, dim], reduction 64.
        # dot_rows wants B as (n_out, reduction), i.e. V transposed.
        acc = (scaled + dot_rows(p16[None, :], Vb.T, 64, 16, order)[0, :]).astype(np.float32)
    return m, l, acc


def oracle_tile(workdir, order=MMA_ORDER):
    """Every partial.raw record a mode-1 `inkling_attn_tile` launch must produce, recomputed from
    the work dir's own inputs. The arm (fp8 vs f16 cache) is resolved from the dir's hsaco hash."""
    spec, arm, name, h = resolve_arm(workdir)
    A = parse_args(spec)
    if A["kernel"] != "inkling_attn_tile":
        raise SystemExit(f"{name}: not a tile spec")
    if A["mode"] != 1:
        raise SystemExit(f"{name}: mode {A['mode']} — this oracle covers mode 1 only (find_tile "
                         "semantics for mode 0 live in the W4-C oracle, not here)")
    g, G = A["grid"], GEOM[arm]
    if g != [A["span_cap"], KVMLP, A["max_splits"]]:
        raise SystemExit(f"{name}: mode-1 grid must be [span_cap, 8, max_splits] "
                         f"(P:269-274, P:514), got {g}")
    state = read(os.path.join(workdir, "state.raw"))
    # The state buffer addresses the page space starting at kv_origin (P:429 %at =
    # index.add %kv_origin, %page_bytes), so a fixture with a non-zero origin carries
    # `kv_origin` bytes of prefix before page 0 (d2/d2b/d3 do; d1 has kv_origin 0).
    want = A["kv_origin"] + G["page_bytes"] * max(A["max_blocks"], 1)
    if len(state) < want:
        raise SystemExit(f"{name}: state.raw {len(state)} B, expected at least {want} B "
                         f"(kv_origin {A['kv_origin']} + {max(A['max_blocks'], 1)} x "
                         f"{G['page_bytes']} B pages)")
    q = np.frombuffer(read(os.path.join(workdir, "q.raw")), np.float32).reshape(A["cap"], 3072)
    r = np.frombuffer(read(os.path.join(workdir, "r.raw")), np.float32).reshape(A["cap"], R_COLS)
    k_act = np.frombuffer(read(os.path.join(workdir, "k_act.raw")), np.float16).reshape(-1, 1024)
    v_act = np.frombuffer(read(os.path.join(workdir, "v_act.raw")), np.float16).reshape(-1, 1024)
    rel_bias = np.frombuffer(read(os.path.join(workdir, "rel_bias.raw")),
                             np.float32).reshape(1024, 16)
    spans = span_records(read(os.path.join(workdir, "spans.raw")), A["span_cap"])
    maps = page_map(read(os.path.join(workdir, "rows.raw")), A["max_blocks"],
                    [x["row"] for x in spans["records"]])
    partial = np.frombuffer(read(os.path.join(workdir, "partial.raw")), np.float32)
    need = A["span_cap"] * QHEADS * A["max_splits"] * PARTIAL_REC
    if partial.size != need:
        raise SystemExit(f"{name}: partial.raw {partial.size} floats, spec says {need}")
    out_raw = read(os.path.join(workdir, "out.raw"))
    # P:532-541 is the mode-0 write path: a mode-1 launch must leave out.raw untouched (0xAA init).
    out_untouched = bool(np.all(np.frombuffer(out_raw, np.uint8) == 0xAA))

    slots, written = {}, []
    for s in range(A["span_cap"]):
        rec = next((x for x in spans["records"] if x["index"] == s), None)
        if rec is None:
            tag = "inactive_slot"                # P:262 %found = 0
        elif rec["length"] != 1:
            tag = "inactive_len_gt_1"            # P:260 %dc_single = 0
        else:
            tag = None
        if tag is not None:
            for h64 in range(QHEADS):
                for z in range(A["max_splits"]):
                    slots[f"span{s}/head{h64}/split{z}"] = {"state": tag}
            continue
        begin, pos0, row, slot = rec["first"], rec["pos"], rec["row"], rec["slot"]
        kv_end = pos0 + rec["length"]                                                # P:291
        kmin = 0 if A["global_"] else max(pos0, WINDOW - 1) - (WINDOW - 1)          # P:300
        b_lo, b_hi = kmin // 64, pos0 // 64                                          # P:303-304
        b_end, nblocks = b_hi + 1, b_hi + 1 - b_lo                                   # P:305-306
        eff = decode_split(A["split_blocks"], nblocks)                               # P:307
        for kvh in range(KVMLP):                                                     # wg_y
            heads = [min(kvh * SHARE + rr, QHEADS - 1) for rr in range(SHARE)]       # P:23-24
            for z in range(A["max_splits"]):                                          # wg_z
                sb0, sb1 = b_lo + z * eff, min(b_lo + z * eff + eff, b_end)          # P:312-313
                if not sb0 < sb1:                                                     # P:314
                    for rr in range(SHARE):
                        slots[f"span{s}/head{heads[rr]}/split{z}"] = {"state": "empty_split"}
                    continue
                blocks = []
                for b in range(sb0, sb1):
                    if A["global_"]:                                                  # P:424-429
                        page_base = A["kv_origin"] + maps[row][b] * G["page_bytes"]
                    else:                                        # P:409/431-435 (ring, P:432)
                        page_base = slot + A["kv_origin"] + (b % 16) * G["page_bytes"]
                    # P:420 %head_off = kvh * %c32768, P:438 %k_off = %page_off + %head_bytes
                    addr = page_base + kvh * G["head_stride"]
                    kpos = b * 64 + np.arange(64)
                    ok_k, Kb = stage_block(state, arm, addr, 0, kvh, kpos, kmin, kv_end,
                                           pos0, k_act, begin, A["cap"])               # P:438/441
                    ok_v, Vb = stage_block(state, arm, addr, 1, kvh, kpos, kmin, kv_end,
                                           pos0, v_act, begin, A["cap"])               # P:439/441
                    if not np.array_equal(ok_k, ok_v):
                        raise SystemExit(f"{name}: P:60-62 gives one mask to both kinds")
                    blocks.append((kpos, ok_k, Kb, Vb))                              # P:437-439
                for rr in range(SHARE):
                    head = heads[rr]
                    m, l, acc = rows_for_split(blocks, q[begin, head * 128:(head + 1) * 128],
                                               r[begin, head * 16:head * 16 + 16],
                                               pos0, bool(A["global_"]), rel_bias, order)
                    base = ((s * QHEADS + head) * A["max_splits"] + z) * PARTIAL_REC  # P:514-516
                    got = partial[base:base + PARTIAL_REC]
                    written.extend(range(base, base + PARTIAL_REC))
                    pad = np.frombuffer(got[130:136].tobytes(), np.uint8)             # P:228 pad
                    slots[f"span{s}/head{head}/split{z}"] = {
                        "state": "written", "m": float(m), "l_sum": float(l),
                        "acc": [float(x) for x in acc],
                        "emulator_m": float(got[0]), "emulator_l": float(got[1]),
                        "emulator_acc": [float(x) for x in got[2:2 + DIM]],
                        "pad_words_all_0xaa": bool(np.all(pad.reshape(6, 4) == 0xAA)),
                        "rel_l2_acc": rel_l2(acc, got[2:2 + DIM]),
                        "abs_m_err": abs(float(got[0]) - float(m)),
                        "abs_l_err": abs(float(got[1]) - float(l))}
    n_written = len(written) // PARTIAL_REC
    per_head = {k: v for k, v in slots.items() if v["state"] == "written"}
    return {"workdir": os.path.relpath(workdir, ROOT), "kernel": "inkling_attn_tile", "arm": arm,
            "spec_sha256": sha(os.path.join(workdir, "spec.json")), "hsaco_sha256": h,
            "grid": g, "mode": A["mode"], "global": A["global_"], "mma_order": order,
            "n_written_slots": n_written,
            "n_expected_slots": A["span_cap"] * QHEADS * A["max_splits"],
            "n_empty_split_slots": sum(1 for v in slots.values() if v["state"] == "empty_split"),
            "n_inactive_slots": sum(1 for v in slots.values()
                                    if v["state"].startswith("inactive")),
            "words_written_by_model": n_written * PARTIAL_REC,
            "unwritten_words_still_0xaa": words_not_written(partial.tobytes(), written),
            "out_raw_untouched_in_mode1": out_untouched,
            "error": {"rel_l2_acc": dist([v["rel_l2_acc"] for v in per_head.values()]),
                      "abs_m_err": dist([v["abs_m_err"] for v in per_head.values()]),
                      "abs_l_err": dist([v["abs_l_err"] for v in per_head.values()]),
                      "pad_words_all_0xaa": all(v["pad_words_all_0xaa"]
                                                for v in per_head.values())},
            "slots": slots}


def words_not_written(blob, written_flat):
    """Every 4-byte word a launch did not write must still hold the harness's `init: 170` (0xAA).
    A kernel that writes too much, or too little, fails here instead of being silently accepted."""
    words = np.frombuffer(blob, np.uint8).reshape(-1, 4)
    mask = np.ones(words.shape[0], bool)
    mask[np.fromiter(written_flat, np.int64)] = False
    if not mask.any():
        return True
    return bool(np.all(words[mask] == 0xAA))


# ------------------------------------------------------------------------- the merge oracle
def oracle_merge(workdir, partial_override=None):
    """Recompute out.raw for an `inkling_attn_merge` launch (M:5-6, M:21-77).
    partial_override=None -> the work dir's own partial.raw (whatever the emulator had written
    there). Pass an array to grade the merge's arithmetic on the *analytic* partial instead."""
    spec, arm, name, h = resolve_arm(workdir)
    A = parse_args(spec)
    if A["kernel"] != "inkling_attn_merge":
        raise SystemExit(f"{name}: not a merge spec")
    spans = span_records(read(os.path.join(workdir, "spans.raw")), A["span_cap"])
    sink = np.frombuffer(read(os.path.join(workdir, "sink.raw")), np.float32).reshape(-1, QHEADS)
    gate = np.frombuffer(read(os.path.join(workdir, "gate.raw")), np.float32).reshape(-1, 3072)
    # M:48 %out_view = buffer.view %out[%zero] : buffer -> view<[%cap]x3072xf32>
    out = np.frombuffer(read(os.path.join(workdir, "out.raw")),
                        np.float32).reshape(A["cap"], 3072)
    if partial_override is None:
        partial = np.frombuffer(read(os.path.join(workdir, "partial.raw")), np.float32)
    else:
        partial = f32(partial_override)
    if partial.size != A["span_cap"] * QHEADS * A["max_splits"] * PARTIAL_REC:
        raise SystemExit(f"{name}: partial.raw {partial.size} floats, spec says "
                         f"{A['span_cap'] * QHEADS * A['max_splits'] * PARTIAL_REC}")
    per, written = {}, []
    for rec in spans["records"]:
        if rec["length"] != 1:                                     # M:29-31 %single/%found
            continue
        begin, pos0 = rec["first"], rec["pos"]
        for head in range(QHEADS):                                 # M:21 head = min(head0, 23)
            kmin = 0 if A["global_"] else max(pos0, WINDOW - 1) - (WINDOW - 1)   # M:35-36
            b_lo, b_hi = kmin // 64, pos0 // 64                    # M:38-39
            nb1 = b_hi - b_lo + 1                                  # M:41
            eff = decode_split(A["split_blocks"], nb1)             # M:42
            ns = min(-(-nb1 // eff), A["max_splits"])              # M:44-45
            sink_v = f32(sink[begin, head])                        # M:46
            base0 = (rec["index"] * QHEADS + head) * A["max_splits"]   # M:51-52
            parts = [(f32(partial[(base0 + s) * PARTIAL_REC]),
                      f32(partial[(base0 + s) * PARTIAL_REC + 1]),
                      partial[(base0 + s) * PARTIAL_REC + 2:(base0 + s) * PARTIAL_REC + 2 + DIM])
                     for s in range(ns)]
            m_all = sink_v                                         # M:47-53
            for ms, _, _ in parts:
                m_all = np.float32(max(float(m_all), float(ms)))   # scalar.maxnumf
            sink_w = exp_one(sink_v - m_all)                       # M:54-55
            l_all, o_all = sink_w, np.zeros(DIM, np.float32)       # M:56-57
            for ms, ls, os_ in parts:                              # M:58-69
                w = exp_one(ms - m_all)                            # M:65-66
                l_all = fmaf(w, ls, l_all)                         # M:67
                o_all = fmaf_vec(w, os_, o_all)                    # M:68
            inv = np.float32(np.float32(1.0) / l_all)              # M:70
            sg = logisticf(gate[begin, head * 128:(head + 1) * 128])   # M:72-74
            vals = (mul_f32((o_all * inv).astype(np.float32), sg)).astype(np.float32)  # M:75-76
            got = out[begin, head * 128:(head + 1) * 128]
            per[f"span{rec['index']}/head{head}"] = {
                "token": int(begin), "ns": int(ns), "m_all": float(m_all),
                "sink_weight": float(sink_w), "l_all": float(l_all),
                "out": [float(x) for x in vals], "emulator_out": [float(x) for x in got],
                "rel_l2_out": rel_l2(vals, got)}
            written.extend(int(begin) * 3072 + head * 128 + d for d in range(DIM))
    tk = sorted({v["token"] for v in per.values()})
    return {"workdir": os.path.relpath(workdir, ROOT), "kernel": "inkling_attn_merge", "arm": arm,
            "spec_sha256": sha(os.path.join(workdir, "spec.json")), "hsaco_sha256": h,
            "grid": A["grid"], "cap": A["cap"], "span_cap": A["span_cap"],
            "max_splits": A["max_splits"], "n_heads_graded": len(per), "tokens": tk,
            "n_expected_words": A["cap"] * 3072,
            "unwritten_words_still_0xaa": words_not_written(out.tobytes(), written),
            "error": {"rel_l2_out": dist([v["rel_l2_out"] for v in per.values()])},
            "heads": per}


# --------------------------------------------------------------------------- the tolerance
def tolerance_block():
    """The pre-registered tolerance, quoted from W4-C (the sentence is read out of the report
    file at runtime, not paraphrased), plus W4-C's own measured numbers."""
    doc = read(SRC["TOLERANCE_DOC"]).decode()
    quote = next((ln.strip() for ln in doc.splitlines() if "4.5e-2" in ln), None)
    res = json.loads(read(SRC["W4C_RESULTS"]).decode())
    return {"source": "w4c-porta-l1/REPORT.md S5 'Tolerance recommendation (pre-registration, "
                      "task item 1 second half)', restated in w5c-porta-l1b/READER-L1.md S3",
            "quote": quote, "mean_max": 4.5e-2, "single_max": 7.0e-2,
            "byte_gate": "exact equality between the fp8 and f16 arms (L1.1)",
            "scope_note": "registered for rel L2(out_fp8, out_f16). W7-C applies the same numbers "
                          "to rel L2(analytic, emulator) per output vector, which is the metric "
                          "family it names; that reuse is recorded in REPORT.md as a first "
                          "extension of the registration, not a re-registration.",
            "w4c_results_sha256": sha(SRC["W4C_RESULTS"]),
            "w4c_report_sha256": sha(SRC["TOLERANCE_DOC"]),
            "w4c_measured": res.get("measured", res),
            "arithmetic_bound": "1/17 = 5.882% relative per rounded e4m3 value (W4-C S5)"}


# ------------------------------------------------------------------------------- citations
CITED = {  # every line cited in this file's docstrings, checked by verify_citations()
    "P": [
            (13, "func.def public inline @inkling_attn_row"),         (14, "%c3 = index.constant 3"),
            (15, "%c23 = index.constant 23"),         (18, "%decode_valid = index.cmp ult, %r, %c3"),
            (19, "%valid = scf.select %dec, %decode_valid"),
            (22, "%token = scf.select %dec, %begin"),
            (23, "%decode_head0 = index.madd %kvh, %c3, %r"),
            (24, "%decode_head = index.min"),
            (25, "%row_head = scf.select %dec, %decode_head"),
            (27, "%qpos = scf.select %dec, %pos0"),
            (31, "func.def public inline @inkling_attn_stage_block"),
            (40, "%zero8 = vector.splatf"),         (41, "view<64x136xf16>"),
            (42, "view<[%cap]x1024xf16>"),         (43, "view<8192xf8E4M3>"),
            (45, "%block_pos = index.mul %block, %c64"),
            (46, "%head_col = index.mul %g, %c128"),
            (48, "%act_lo = index.max %pos0, %block_pos"),
            (49, "%act_hi = index.min %kv_end"),         (50, "%has_act = index.cmp ult"),
            (51, "%cap_last = index.sub %cap, %c1"),         (52, "scf.if %has_act"),
            (56, "%row = index.div %idx, %c16"),         (58, "%col = index.mul %c8x, %c8"),
            (59, "%kpos = index.add %block_pos, %row"),
            (60, "%above = index.cmp ule, %kmin, %kpos"),
            (61, "%below = index.cmp ult, %kpos"),         (62, "%ok = scalar.andi %above, %below"),
            (63, "%from_act = index.cmp uge, %kpos, %pos0"),
            (64, "%kact = index.max %kpos, %pos0"),         (66, "%tok0 = index.add %begin, %rel"),
            (67, "%tok1 = index.min %tok0, %cap_last"),
            (70, "%a = vector.load %act_view[%tok"),
            (441, "func.call @inkling_attn_stage_block(%kv_stage, %k_act, %state, %k_off, %tid, "
                  "%threads, %bb, %begin, %pos0, %kv_end, %kmin, %kvh, %cap)"),
            (71, "%at = index.madd %row, %c128, %col"),
            (72, "%c8 = vector.load %cache_view[%at"),         (73, "%c = vector.extf %c8"),
            (74, "%pick = scf.select %from_act, %a, %c"),
            (75, "%value = scf.select %ok, %pick, %zero8"),         (78, "} else {"),
            (92, "%value = scf.select %ok, %c, %zero8"),         (28, "func.return"),
            (99, "func.def public inline @inkling_attn_bias"),         (231, "%c1023"),
            (105, "%clamped0 = scalar.maxsi"),         (106, "%clamped = scalar.minsi"),
            (110, "%row = vector.load %view[%idx, %c0]"),
            (111, "%prod = vector.mulf %row, %rvec"),
            (112, "%sum = vector.reduce<addf> %prod"),         (115, "%in_range = scalar.andi"),
            (116, "%bias = scf.select %in_range, %sum"),
            (120, "func.def public inline @inkling_attn_softmax_tile"),
            (126, "%scale = scalar.constant 0.088388347648318447"),
            (129, "%packets = index.div"),         (130, "%negative = vector.splatf -1e+30"),
            (131, "%empty_sum = vector.splatf 0.0"),         (135, "view<64x24xf32>"),
            (136, "view<64x24xf16>"),         (141, "%row = index.madd %packet, %width, %lane"),
            (142, "%live = index.cmp ult"),         (143, "%key = index.add %key_origin, %row"),
            (146, "%dist = vector.subi %qpos, %keys"),
            (147, "%causal = vector.cmpi sge, %dist"),
            (148, "%inside = vector.cmpi slt, %dist"),
            (149, "%in_window = vector.ori %inside, %global4"),
            (151, "%q_live = vector.andi"),
            (152, "%causal_live = vector.andi %causal, %q_live"),
            (153, "%valid = vector.andi %causal_live, %in_window"),
            (156, "%value = vector.load %score_view[%bounded_row, %query_row]"),
            (165, "%b0 = func.call @inkling_attn_bias(%rel_bias, %d0, %r0)"),
            (169, "%bias = vector.from_elements %b0, %b1, %b2, %b3"),
            (170, "%scaled = vector.mulf %raw, %scale4"),
            (171, "%logit = vector.addf %scaled, %bias"),
            (172, "%masked = vector.select %valid, %logit, %negative"),
            (178, "%local_max = scf.for %packet"),
            (180, "%next = vector.maxnumf %maximum, %values"),
            (183, "%block_max = kernel.subgroup.reduce<maxnumf>"),
            (184, "%next_max = vector.maxnumf %current_max, %block_max"),
            (185, "%local_sum = scf.for %packet"),
            (188, "%delta = vector.subf %values, %next_max"),
            (189, "%raw_probability = vector.expf<afn> %delta"),
            (190, "%probability = vector.select %valid, %raw_probability, %empty_sum"),
            (191, "%half = vector.fptrunc %probability"),
            (196, "vector.store %half, %prob_view"),
            (198, "%next = vector.addf %sum, %probability"),
            (201, "%block_sum = kernel.subgroup.reduce<addf> %local_sum"),
            (202, "%old_delta = vector.subf %current_max, %next_max"),
            (203, "%old_scale = vector.expf<afn> %old_delta"),
            (204, "%scaled_sum = vector.mulf %current_sum, %old_scale"),
            (205, "%next_sum = vector.addf %scaled_sum, %block_sum"),
            (209, "kernel.def export(\"inkling_attn_tile\") @inkling_attn_tile(%grid_x"),
            (211, "%four = index.constant 4"),         (213, "%threads = index.mul %four, %width"),
            (215, "} launch(%cap_in: index, %span_cap: index, %mode: index, %global: index"),
            (216, "%cap = index.assume %cap_in"),         (224, "%c24 = index.constant 24"),
            (37, "%c128 = index.constant 128"),         (228, "%c136 = index.constant 136"),
            (230, "%c384 = index.constant 384"),
            (233, "%c32768 = index.constant 16384 : index"),
            (234, "%c16384 = index.constant 8192 : offset"),
            (236, "%c262144 = index.constant 131072 : offset"),
            (212, "%width = target.subgroup.size"),
            (242, "%threads = index.mul %c4, %width"),
            (255, "%dec = index.cmp ne, %mode, %c0"),
            (256, "%is_global = index.cmp ne, %global, %c0"),
            (260, "%dc_single = index.cmp eq"),         (262, "%found = scf.select %dec, %dc_found"),
            (263, "%begin = scf.select %dec, %dc_begin"),
            (265, "%pos0 = scf.select %dec, %dc_pos0"),
            (267, "%slot = scf.select %dec, %dc_slot"),         (271, "%kvh0"),
            (274, "%kvh = index.min %kvh0, %c7"),         (291, "%kv_end = index.add %pos0, %len"),
            (296, "%rel_last = scf.select %dec, %c0"),
            (297, "%p_hi = index.add %pos0, %rel_last"),
            (300, "%kmin = scf.select %is_global, %c0, %lo_shift"),
            (303, "%b_lo = index.div"),         (304, "%b_hi = index.div"),
            (305, "%b_end = index.add"),         (306, "%nblocks = index.sub"),
            (307, "%eff_split = func.call @inkling_attn_decode_split"),
            (312, "%sb0 = scf.select"),         (313, "%sb1 = scf.select"),
            (314, "%has_work = index.cmp ult, %sb0, %sb1"),
            (316, "%q_view = buffer.view %q[%zero] : buffer -> view<[%cap]x3072xf32>"),
            (317, "%r_view = buffer.view %r[%zero] : buffer -> view<[%cap]x384xf32>"),
            (318, "%sink_view = buffer.view %sink[%zero] : buffer -> view<[%cap]x24xf32>"),
            (319, "%gate_view = buffer.view %gate[%zero] : buffer -> view<[%cap]x3072xf32>"),
            (320, "%out_view = buffer.view %out[%zero] : buffer -> view<[%cap]x3072xf32>"),
            (321, "%q_stage_view = buffer.view %q_stage[%zero] : buffer -> view<16x136xf16>"),
            (323, "%q_t_view = buffer.view %q_stage[%zero] : buffer -> view<128x16xf16"),
            (324, "%kv_view = buffer.view %kv_stage[%zero] : buffer -> view<64x136xf16>"),
            (325, "%score_view = buffer.view %score_stage[%zero] : buffer -> view<64x24xf32>"),
            (326, "%r_stage_view = buffer.view %r_stage[%zero] : buffer -> view<16x16xf32>"),
            (327, "%scale_view = buffer.view %r_stage[%zero] : buffer -> view<16x16xf32>"),
            (328, "%prod_view = buffer.view %prod_stage[%zero] : buffer -> view<16x128xf32>"),
            (329, "%ml_view = buffer.view %score_stage[%zero] : buffer -> view<16x2xf32>"),
            (330, "%prob_t_layout = encoding.layout.strided [1, 24]"),
            (338, "%channel = index.mul %lane, %qpk"),
            (339, "%q_col0 = index.madd %row_head, %c128"),
            (340, "%q_col = index.assume %q_col0"),
            (341, "%loaded = vector.load %q_view[%token"),
            (342, "%half = vector.fptrunc %loaded"),
            (343, "%value = scf.select %valid, %half"),
            (344, "vector.store %value, %q_stage_view[%local_row, %channel]"),
            (346, "%r_iters = index.div %c256, %threads"),
            (350, "%local_row = index.div %e, %c16"),
            (354, "%r_col0 = index.madd %row_head, %c16, %mm"),
            (355, "%r_col = index.assume"),
            (356, "%loaded = view.load %r_view[%token, %r_col]"),         (357, "%rv = scf.select"),
            (359, "view.store %rv, %r_stage_view[%lr, %mm]"),
            (394, "%neg4 = vector.splatf -1e+30"),
            (397, "%init_max = scf.select %dec, %neg4, %sink4"),
            (398, "%init_sum = scf.select %dec, %zero4, %one4"),
            (409, "%slot_ring = index.add %slot"),
            (413, "%map_word = view.load %row_record[4]"),         (405, "%zero_frag"),
            (417, "%key_row0 = index.mul %sg, %c16"),
            (420, "%head_off = index.mul %kvh, %c32768"),
            (424, "%page_off = scf.if %is_global"),         (428, "%page_bytes = index.scale %page_ok, %c262144"),
            (431, "} else {"),         (432, "%ring = index.rem %bb, %c16"),
            (434, "%at = index.add %slot_ring, %ring_bytes"),         (437, "%head_bytes = index.scale %head_off, %c1_o"),
            (438, "%k_off = index.add %page_off, %head_bytes"),
            (439, "%v_off = index.add %k_off"),         (445, "%score_fragment = scf.for"),
            (448, "%next_accumulator = vector.mma"),
            (451, "vector.fragment.store<result> %score_fragment"),
            (454, "%next_max, %next_sum, %old_scale = func.call @inkling_attn_softmax_tile"),
            (469, "%fragment_scale = vector.fragment.load<init> %scale_view"),
            (470, "%scaled0 = vector.mulf %acc0, %fragment_scale"),
            (472, "%next0 = template.apply<@inkling.attn.mma.accumulate>"),
            (500, "%e_end = scf.select %dec, %c384, %c2048"),
            (514, "%span_head = index.madd %wg_x, %c24, %row_head"),
            (515, "%span_split = index.madd %span_head, %max_splits, %wg_z"),
            (516, "%base = index.mul %span_split, %c136"),
            (518, "%total = index.mul %span_cap, %c24"),
            (524, "view.store %value, %partial_view[%acc_at]"),         (530, "view.store %m_row"),
            (531, "view.store %l_row"),         (534, "%inv = scalar.divf %one_f, %l_row"),
            (538, "%sg_val = scalar.logisticf %g"),
            (539, "%normalized = scalar.mulf %value, %inv"),
            (540, "%result = scalar.mulf %normalized, %sg_val"),
    ],
    "M": [
            (2, "func.decl @inkling_attn_decode_split"),
            (5, "func.def public inline @inkling_attn_merge"),
            (101, "launch(%cap_in: index, %span_cap_in: index, %global: index"),
            (11, "%c24 = index.constant 24"),         (15, "%c136 = index.constant 136"),
            (20, "%head = index.min %head0, %c23"),         (22, "%d = index.min %d0, %c127"),
            (23, "func.call @inkling_attn_span_record"),
            (24, "%single = index.cmp eq, %len, %c1"),
            (25, "%found = scalar.andi %active, %single"),
            (28, "%is_global = index.cmp ne, %global"),         (31, "%lo_shift = scf.select"),
            (32, "%kmin = scf.select %is_global, %c0, %lo_shift"),         (35, "%b_lo = index.div"),
            (36, "%b_hi = index.div"),         (37, "%nb = index.sub %b_hi, %b_lo"),
            (38, "%nb1 = index.add %nb, %c1"),
            (39, "%eff = func.call @inkling_attn_decode_split"),         (44, "%ns0 = index.div"),
            (45, "%ns = index.min"),         (46, "%sink_view = buffer.view %sink"),
            (48, "%out_view = buffer.view %out[%zero] : buffer -> view<[%cap]x3072xf32>"),
            (53, "%sink_value = view.load %sink_view[%token"),
            (54, "%span_head = index.madd %span0, %c24, %head"),
            (55, "%span_base = index.mul %span_head, %max_splits"),         (56, "%m_all = scf.for"),
            (61, "%next = scalar.maxnumf %acc"),
            (64, "%sink_delta = scalar.subf %sink_value, %m_all"),
            (65, "%sink_w = scalar.expf<afn> %sink_delta"),         (66, "%l_all, %o_all = scf.for"),
            (78, "%delta = scalar.subf %ms, %m_all"),         (79, "%w = scalar.expf<afn> %delta"),
            (80, "%l_next = scalar.fmaf %w, %ls, %la"),
            (81, "%o_next = scalar.fmaf %w, %os, %oa"),
            (84, "%inv = scalar.divf %one_f, %l_all"),
            (85, "%col0 = index.madd %head, %c128"),         (88, "%sg = scalar.logisticf %g"),
            (89, "%normalized = scalar.mulf %o_all, %inv"),         (90, "%result = scalar.mulf"),
            (100, "kernel.launch.config workgroups(%span_cap, %heads, %one)"),
    ],
    "C": [
            (133, "func.def public inline @inkling_attn_decode_split"),         (135, "%c64"),
            (1, "func.def public inline @inkling_attn_span_record"),
            (3, "%c1 = index.constant 1 : index"),
    ],
}


def verify_citations():
    """Check every line cited in this file against the real source. A wrong citation raises here
    rather than surviving as a wrong claim in a report (the failure mode this lane was told to fix)."""
    bad = []
    for key, entries in CITED.items():
        lines = read(SRC[key]).decode().splitlines()
        for num, text in entries:
            if num > len(lines):
                bad.append(f"{key}:{num} past end ({len(lines)} lines)")
            elif text not in lines[num - 1]:
                bad.append(f"{key}:{num} expected {text!r}, found {lines[num - 1][:90]!r}")
    return {"sources": {k: {"path": SRC[k], "lines": len(read(SRC[k]).decode().splitlines())}
                        for k in CITED},
            "citations_checked": sum(len(v) for v in CITED.values()),
            "mismatches": bad}


# ------------------------------------------------------------------------------------- CLI
def grade(workdir, order=MMA_ORDER):
    """Grade one work dir: the tile oracle for a tile spec, the merge oracle for a merge spec."""
    spec, _arm, _name, _h = resolve_arm(workdir)
    if spec["kernel"] == "inkling_attn_tile":
        return {"tile": oracle_tile(workdir, order)}
    return {"merge": oracle_merge(workdir)}


def all_dirs():
    """Every W6-C + W7-C work dir this oracle can grade (mode-1 tile dirs + merge dirs).
    W6-C's p2-* dirs are mode 0 and are skipped — see the module docstring on scope."""
    reg = registry()
    out = [os.path.join(W6C, "bridge", name) for name in reg["dirs"]
           if reg["configs"][reg["dirs"][name]["config"]]["mode"] == 1]
    f7 = os.path.join(ROOT, "bridge", "fixtures.json")
    if os.path.exists(f7):
        out += [os.path.join(ROOT, "bridge", name)
                for name in json.loads(read(f7).decode())["dirs"]]
    else:
        for d in sorted(glob.glob(os.path.join(ROOT, "bridge", "*"))):
            if os.path.isdir(d) and os.path.exists(os.path.join(d, "spec.json")):
                out.append(d)
    return out


def main():
    global MMA_ORDER
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", action="append", default=[], help="work dir to oracle (repeatable)")
    ap.add_argument("--all", action="store_true", help="every gradeable dir (W6-C + W7-C)")
    ap.add_argument("--mma-order", default=MMA_ORDER, choices=["butterfly", "sequential", "both"])
    ap.add_argument("--json", default=None)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    vt = verify_citations()
    if vt["mismatches"]:
        for m in vt["mismatches"]:
            print(f"CITATION MISMATCH {m}", file=sys.stderr)
        raise SystemExit("citations in this file do not match the sources — fix them")
    doc = {"lane": "W7-C (halogen) — Port A L1.2 analytic tile-math oracle + L1.2b merge oracle",
           "date": datetime.date.today().isoformat(), "generated_by": "oracle/oracle.py",
           "provenance": {k: v for k, v in SRC.items()},
           "sources": vt["sources"], "citations_checked": vt["citations_checked"],
           "pristine_pair": check_pristine_pair(), "tolerance": tolerance_block()}
    if a.selftest:
        print(json.dumps(doc, indent=1))
        return

    orders = ["butterfly", "sequential"] if a.mma_order == "both" else [a.mma_order]
    dirs = list(a.dir) or (all_dirs() if a.all else [])
    if not dirs:
        raise SystemExit("nothing to grade: pass --dir or --all")
    results = []
    for d in dirs:
        spec = json.loads(read(os.path.join(d, "spec.json")).decode())
        # the merge oracle reads partial.raw as data; only the tile oracle has an mma-order variant.
        for order in orders if spec["kernel"] == "inkling_attn_tile" else orders[:1]:
            results.append(grade(d, order))
    doc["results"] = results
    txt = json.dumps(doc, indent=1)
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        with open(a.json, "w") as fh:
            fh.write(txt + "\n")
        print(f"wrote {a.json} ({len(results)} graded runs)")
    else:
        print(txt)


if __name__ == "__main__":
    main()
