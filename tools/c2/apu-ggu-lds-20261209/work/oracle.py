#!/usr/bin/env python3
"""Independent host oracle for the Inkling APU MoE chain (c8ab834b program).

Everything here is derived from the Loom source (kernel bodies read line by
line) and the device-probed constants (probe_decode.py D1/D2/D3). It shares
no code with the device path. Arithmetic policy per operation is stated in
the docstring of each function; the chain gate (moe_chain.py) binds each
comparison to one of: exact, f32-rounding-mirrored, or tolerance-banded.

Probe provenance (runs in probe_decode.py, this tree):
  D1: payload element k <-> byte 4+(k&7) of the 16-element sub-block, low
      nibble for k<8, high nibble for k>=8. P(1)=128.0 at scale byte 120.
  D2: P(n) = e2m1(n)*256 as f16: [0,128,256,384,512,768,1024,1536,
      -0,-128,-256,-384,-512,-768,-1024,-1536].
  D3: S(b) = f16 bits (b&0x7F)<<7, S(127)=0; decode = f16_mul(P[n], S(b)),
      verified at b in {0,1,64,120,126,127} (zero, subnormal, normal).
"""
import numpy as np

# ---------------------------------------------------------------- decode ----
E2M1 = np.array([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0,
                 -0.0, -0.5, -1.0, -1.5, -2.0, -3.0, -4.0, -6.0], dtype=np.float64)
# P[n]: probed f16 values (D2). Stored as float32 (f16 values are exact there).
P = (E2M1 * 256.0).astype(np.float16).astype(np.float32)


def s_scale(b):
    """S(b): scale byte -> f16 scale, as f32. Bit-exact per D3."""
    b = int(b)
    if b == 127:
        return 0.0
    bits = (b & 0x7F) << 7
    return float(np.frombuffer(np.array([bits], dtype=np.uint16).tobytes(),
                               dtype=np.float16)[0])


def decode_block(payload, scale_bytes):
    """Decode one 36-byte weight block (4 scale bytes + 32 payload bytes =
    64 elements) to 64 f16 values (as float32).

    payload: bytes-like of length 32; scale_bytes: bytes-like of length 4.
    Element k of sub-block s (k in [0,64)): sub = k//16, within = k%16;
    nibble at payload byte sub*8 + (within & 7), high if within >= 8.
    f16 multiply P*S is RNE (v_pk_mul_f16 model, verified D3).
    """
    payload = np.frombuffer(bytes(payload), dtype=np.uint8)
    out = np.empty(64, dtype=np.float32)
    for s in range(4):
        S = s_scale(scale_bytes[s])
        sub = payload[s * 8:(s + 1) * 8]
        for within in range(16):
            b = int(sub[within & 7])
            nib = ((b >> 4) & 0xF) if within >= 8 else (b & 0xF)
            # f16 multiply of two f16 values: exact product, RNE to f16
            prod = np.float16(P[nib]) * np.float16(S)
            out[s * 16 + within] = float(prod)
    return out


def decode_weights(buf, n_rows, row_bytes, expert_off=0):
    """Decode `n_rows` weight rows starting at byte `expert_off` of buffer
    `buf` (bytes-like). Each row: row_bytes/36 blocks of 64 elements.
    Returns (n_rows, row_bytes/36*64) float32 array of decoded f16 values.

    Vectorised form of decode_block; the element mapping and the f16 scale
    bit trick are the D1/D3-probed ones.
    """
    blocks_per_row = row_bytes // 36
    total_blocks = n_rows * blocks_per_row
    raw = np.frombuffer(bytes(buf), dtype=np.uint8)
    blk = np.arange(total_blocks)
    starts = (expert_off + (blk // blocks_per_row) * row_bytes
              + (blk % blocks_per_row) * 36)
    scales = raw[starts[:, None] + np.arange(4)[None, :]]           # (B,4)
    payload = raw[starts[:, None] + 4 + np.arange(32)[None, :]]     # (B,32)
    sb = scales.astype(np.uint16)
    bits = np.where(sb == 127, 0, (sb & 0x7F) << 7).astype(np.uint16)
    S = bits.view(np.float16).astype(np.float32)                    # (B,4)
    within = np.arange(16)
    cols = np.arange(4)[:, None] * 8 + (within[None, :] & 7)        # (4,16)
    bytes_at = payload[:, cols]                                     # (B,4,16)
    high = within[None, :] >= 8
    nib = np.where(high, (bytes_at >> 4) & 0xF, bytes_at & 0xF)
    dec = P[nib].astype(np.float16) * S[:, :, None].astype(np.float16)
    return dec.reshape(n_rows, blocks_per_row * 64).astype(np.float32)


# ------------------------------------------------------------- primitives ----
def logistic_f32(x):
    """True sigmoid, computed in f64 and rounded to f32 (nearest true value).
    The device uses the AFN approximate logistic; the gate bands the
    difference (measured, REPORT)."""
    x = np.asarray(x, dtype=np.float64)
    with np.errstate(over="ignore"):
        return (1.0 / (1.0 + np.exp(-x))).astype(np.float32)


def gemm_acc_f32(x_f16, w_dec_f32):
    """acc = x @ w^T with the device's f32 accumulation approximated by an
    exact f64 sum rounded once to f32.

    Justification: every product is f16*f16 (22-bit, exact in f64); a sum of
    2304 such terms needs <= 34 bits, exact in f64. The device chains f32
    additions (144 sequential steps per output); the difference is
    accumulation noise, bounded by the gate band and measured per run.
    Returns float32."""
    acc = np.asarray(x_f16, dtype=np.float64) @ np.asarray(w_dec_f32, dtype=np.float64).T
    return acc.astype(np.float32)


# ---------------------------------------------------------------- topk ------
def topk_oracle(logits, bias, live, use_dn_scale=0, dn_scale=None):
    """Oracle for g_ink_moe_topk_lv (llm.loom:107059).

    Per token (live only): prob_e = logistic(lgt_e) (AFN on device);
    score = prob + bias (f32); 8 rounds of (max score, min index wins);
    winner's score replaced by -FLT_MAX; wts[tok,r] = prob_r/(sum probs +
    1e-20) * 8.0 (* dn_scale[e] when use_dn_scale). ids[tok,r] = winner.
    Dead tokens: no writes (caller keeps sentinels).

    Comparison policy: ids EXACT (fixture guarantees score separation >=
    1e-3 except deliberate exact ties, which any deterministic function
    preserves); wts tolerance-banded (AFN logistic error, measured).
    Returns (ids [t,8] int32 with -1 for dead, wts [t,8] f32, probs [t,128]).
    """
    t, E = logits.shape
    assert E == 128
    ids = np.full((t, 8), -1, dtype=np.int32)
    wts = np.zeros((t, 8), dtype=np.float32)
    probs = logistic_f32(logits.astype(np.float64)).astype(np.float32)
    REMOVED = np.float32(-3.40282347e+38)
    for tok in range(t):
        if not live[tok]:
            continue
        sc = (probs[tok].astype(np.float64) + bias.astype(np.float64)).astype(np.float32)
        total = np.float32(0.0)
        for r in range(8):
            best = sc.max()
            winner = int(np.nonzero(sc == best)[0].min())   # minsi tie-break
            ids[tok, r] = winner
            total = np.float32(total + probs[tok, winner])
            sc[winner] = REMOVED
        wsum = np.float32(total + np.float32(1e-20))
        for r in range(8):
            e = int(ids[tok, r])
            wn = np.float32(probs[tok, e] / wsum)
            wns = np.float32(wn * np.float32(8.0))
            if use_dn_scale:
                wts[tok, r] = np.float32(wns * dn_scale[e])
            else:
                wts[tok, r] = wns
    return ids, wts, probs


# --------------------------------------------------------------- split ------
def split_oracle(ids, live, max_tiles):
    """Oracle for g_moe_bucket_split128i (llm.loom:65672) - structural,
    order-invariant. The within-bucket rowmap order depends on the LDS
    atomic cursor schedule, which the oracle does not model; the gate
    checks the invariants that are schedule-independent:

    - counts per expert c_e (live assignments only, id clamped to [0,127])
    - per expert: full128 = c>>7, rem = c&127; rem in [1,64] -> one 64-tile;
      rem in [65,127] -> one extra partial 128-tile (rem rows); rem 0 -> none
    - 128 tiles laid out in ascending expert order (exclusive scan), rows:
      all 128 except a partial last tile; unused tiles (-1, 0) to max_tiles
    - 64 tiles likewise (ascending expert, rem rows), unused (-1, 0) to 128
    - split_meta = [tot128*128, tot64]; cnt128/cnt64 totals
    - rowmap: per-expert region holds exactly that expert's live assignment
      indices (multiset equality); holes after partial tiles and unused
      64-tile tails are -1; pos[a] = row or -1 for dead.

    Returns a dict of expected structures for the gate to check against
    device output (the gate does the multiset work)."""
    t = ids.shape[0]
    counts = np.zeros(128, dtype=np.int64)
    assign = {e: [] for e in range(128)}
    for tok in range(t):
        if not live[tok]:
            continue
        for s in range(8):
            e = min(max(int(ids[tok, s]), 0), 127)
            counts[e] += 1
            assign[e].append(tok * 8 + s)
    b128 = np.zeros(128, dtype=np.int64)
    b64 = np.zeros(128, dtype=np.int64)
    cut = np.zeros(128, dtype=np.int64)
    tile_rows = []          # (expert, rows) per 128 tile, ascending
    tile64 = []             # (expert, rem) per 64 tile, ascending
    for e in range(128):
        c = int(counts[e])
        full, rem = c >> 7, c & 127
        has64 = 0 < rem <= 64
        tail = 1 if rem > 64 else 0
        b128[e] = full + tail
        b64[e] = 1 if has64 else 0
        cut[e] = full * 128 if has64 else c
        for j in range(full + tail):
            first = j * 128
            remaining = cut[e] - first
            tile_rows.append((e, 128 if remaining >= 128 else remaining))
        if has64:
            tile64.append((e, rem))
    tot128 = int(b128.sum())
    tot64 = int(b64.sum())
    base128 = np.concatenate([[0], np.cumsum(b128)[:-1]])
    base64 = np.concatenate([[0], np.cumsum(b64)[:-1]])
    return dict(counts=counts, assign=assign, tile_rows=tile_rows, tile64=tile64,
                tot128=tot128, tot64=tot64, base64_row=tot128 * 128,
                base128=base128, base64=base64, cut=cut, max_tiles=max_tiles)


def decode_weights_e8m0(buf, n_rows, row_bytes, expert_off=0):
    """CONTROL-ONLY decode: the scale model the task brief assumed
    (per-block e8m0, S(b) = 2^(b-127), no 127->0 rule, f64 product).
    This is the model the D3 probe REFUTED; it exists so the chain gate can
    be shown to reject it (negative control N4). Not used for scoring."""
    blocks_per_row = row_bytes // 36
    total_blocks = n_rows * blocks_per_row
    raw = np.frombuffer(bytes(buf), dtype=np.uint8)
    blk = np.arange(total_blocks)
    starts = (expert_off + (blk // blocks_per_row) * row_bytes
              + (blk % blocks_per_row) * 36)
    scales = raw[starts[:, None] + np.arange(4)[None, :]].astype(np.float64)
    payload = raw[starts[:, None] + 4 + np.arange(32)[None, :]]
    S = np.power(2.0, scales - 127.0)                        # (B,4)
    within = np.arange(16)
    cols = np.arange(4)[:, None] * 8 + (within[None, :] & 7)
    bytes_at = payload[:, cols]
    high = within[None, :] >= 8
    nib = np.where(high, (bytes_at >> 4) & 0xF, bytes_at & 0xF)
    dec = (E2M1[nib] * S[:, :, None]).astype(np.float16)
    return dec.reshape(n_rows, blocks_per_row * 64).astype(np.float32)


# ------------------------------------------------------- ggu / gdn ----------
def ggu_tile_oracle(x_f16_rows, s_h_inv_per_row, gus_e, w_gate_dec, w_up_dec):
    """act16 values for one 128- or 64-row tile of one expert.

    x_f16_rows: (R, 2304) f16 input activations (h16[token] per row, from
      rowmap; dead rows -> zeros, matching the device's gx_valid select).
    s_h_inv_per_row: (R,) f32 inverse scales (s_h[token,1]).
    gus_e: f32 expert gate/up scale (m_gus[expert]).
    w_gate_dec, w_up_dec: (1152, 2304) decoded weights for this expert's
      gate half and up half (decode_weights output).
    Returns (act16_f32, g, u) where g/u are the pre-softcap gate/up values
    (for region coverage). Policy: GEMM tolerance-banded (f64-exact vs
    device f32 chain, measured); every epilogue step mirrors the device's
    f32 RNE sequence (llm.loom:5361-5410) except the two logistics, which
    are the true sigmoid rounded to f32 (device: AFN approximation, banded);
    the f16 store is exact RNE.
    """
    R = x_f16_rows.shape[0]
    out = np.empty((R, 1152), dtype=np.float32)
    gs = np.empty((R, 1152), dtype=np.float32)
    us = np.empty((R, 1152), dtype=np.float32)
    gus_e = np.float32(gus_e)
    inv_col = np.asarray(s_h_inv_per_row, dtype=np.float32)[:, None]
    for c0 in range(0, 1152, 64):
        cols = slice(c0, c0 + 64)
        acc_g = gemm_acc_f32(x_f16_rows, w_gate_dec[cols, :])
        acc_u = gemm_acc_f32(x_f16_rows, w_up_dec[cols, :])
        g = (np.float32(acc_g * inv_col) * gus_e).astype(np.float32)
        u = (np.float32(acc_u * inv_col) * gus_e).astype(np.float32)
        gs[:, cols] = g
        us[:, cols] = u
        # gate softcap 4.0: gb = 4 * (2*logistic(g*0.5) - 1); gact = gb*logistic(g)
        g2 = (g * np.float32(0.5)).astype(np.float32)
        gb = (np.float32(4.0) * ((logistic_f32(g2) * np.float32(2.0)) - np.float32(1.0))).astype(np.float32)
        gact = (gb * logistic_f32(g)).astype(np.float32)
        # up softcap 25.0: uact = 25 * (2*logistic(u*0.08) - 1)
        u2 = (u * np.float32(0.08)).astype(np.float32)
        uact = (np.float32(25.0) * ((logistic_f32(u2) * np.float32(2.0)) - np.float32(1.0))).astype(np.float32)
        out[:, cols] = (gact * uact).astype(np.float32)
    act16 = out.astype(np.float16)
    return act16.astype(np.float32), gs, us


def gdn_tile_oracle(act_in_f16, s_rows_inv_per_row, gus_e, w_dn_dec):
    """ys_sorted values for one tile of one expert (gdn, llm.loom:3251).

    ys = f16( (acc * inv) * gus ), acc = act_in @ w_dn^T (k=1152, n=2304);
    no softcap (linear epilogue). act_in_f16: (R, 1152). Returns ys (R,2304)
    f16 values as float32.
    """
    R = act_in_f16.shape[0]
    out = np.empty((R, 2304), dtype=np.float32)
    for c0 in range(0, 2304, 128):
        cols = slice(c0, c0 + 128)
        acc = gemm_acc_f32(act_in_f16, w_dn_dec[cols, :])
        for r in range(R):
            v = np.float32(np.float32(acc[r, :]) * s_rows_inv_per_row[r]) * gus_e
            out[r, cols] = v.astype(np.float32)
    return out.astype(np.float16).astype(np.float32)
