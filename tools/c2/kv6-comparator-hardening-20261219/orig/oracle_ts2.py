#!/usr/bin/env python3
"""Independent oracle for the ts2 (g_ink_attention_flash2_ts2) 6-bit reader L1.

Kernel under test: g_ink_attention_flash2_ts2, compiled from
  tools/c2/kv6-apu-port-fix-20261219/out/llm.int6g16.loom
  (sha256 4dd2db5336557a101dfebc1e168cb54cceacb15a72e6c5317d1a3cbaf287f3d5).
Body: kernel_body_ts2.gir (lines 2011-3016 of the fixed program, 1006 lines).

Contract (derived line-by-line from the body; constants cross-checked against
the shared helpers g_kv_offset8 / g_kv_offset8s / g_tile_uniform /
g_tile_adjacent in the fixed program):

  launch(tokens, layer, sliding:i32, context, pool, q, r, rel_bias, sinks,
         gate, info, tiles, origins, arena, out, far_m, far_l, far_end)
  grid [tokens/16, 8, 1], block [192,1,1] (6 waves; 192 = 6*32).

  tiles[0] = listed_count; tiles[1..listed_count] = anchors (TOKEN indices).
  info[t] = (row, pos, live, pad) i32.
  Tile ownership (kernel body lines 80-95):
    first_slot = ((pos_a/16) % 2 == 0)
    continued  = the 16-token tile BEFORE anchor is uniform (same row,
                 consecutive positions, all live) and contiguous (pos-16)
    owner      = first_slot || !continued
    live0      = listed && owner            (workgroups with !live0 write nothing)
  live_cnt = 2 if (first_slot && the tile AFTER anchor is uniform+contiguous) else 1.

  For each (live tile, sub in 0..live_cnt-1):
    first_token = anchor + 16*sub;  pos0 = pos_a + 16*sub
    pos_last    = pos_a + 16*live_cnt - 1
    far_pos = far_end[anchor]
    key_low = (sliding != 0 and pos_a >= 1024) ? pos_a - 1023 : far_pos
    keys = [key_low .. pos_last], processed in 32-key tiles.
  (The kernel assumes key_count >= 1; the fixture keeps far_pos <= pos_last.)

  Each workgroup (x, kv) runs 6 waves; wave w of sub s handles
  head = kv*3 + (w%3), queries first_token + 0..15 (w%3 selects the 16 queries
  via lane_col, the 8 keys via lane_half + 2j).

  Per query token t (position p), head h (kh = h//3):
    Q4 = f16(q[t, h, :128])                      (vector.fptrunc, RNE)
    K4/V4: 6-bit g16 dequant (documented layout, kv6-unpack-proto-20261218):
      u in 0..63 (12 B per (slot, kh, g): low4 bytes 0..7, high2 bytes 8..11)
      K4 = f16(f16(u-32) * f16(scale))           (f16 intermediate, RNE)
      code  (plane, pos): (plane*pool + slot)*768 + kh*96 + g*12  (slot = phys*16+within)
      scale (plane, pos): pool*12288 + (plane*pool + slot)*128 + kh*16 + g*2
      K = plane 2*layer, V = plane 2*layer+1
    score(t, k) = (sum_d K4[k,kh,d]*Q4[d]) * 0.08838834764831843 + RB(t,k)
      (WMMA f16x f16 -> f32 chain: products exact in f32; scale in f32)
    RB(t,k) = sum_d r16[t,h,d]*rb16[p_k...p_t - p_k, d)  if 0 <= dist < 1024
             = sum_d f16(r[t,h,d]) * f16(rb[dist,d]) : 0 otherwise
             (Toeplitz WMMA; rb rows outside [0,1024) are zero-staged,
              body lines 545-560: rb_d = pos_a - tile_first - 31 + [0..63],
              loaded only when rb_d < 1024 unsigned)
    valid(t,k) = (k <= p) && (sliding == 0 || k >= p - 1023)   (body 773-790)
    flash2 online softmax over the 32-key tiles (body 792-985):
      m starts at sink (no far) / mi = max(fm, sink) (far)
      l starts at 1 (no far) / fl*exp(fm-mi) + exp(sink-mi) (far)
      o starts at 0 (no far) / o_in*exp(fm-mi) (far; o_in = out buffer pre-fill)
      per tile: m = max(m, tilemax); alpha = exp(m_old - m_new)
                P = valid ? exp(s - m_new) : 0
                l  = l*alpha + sum(P)          (P in F32, pre-truncation)
                o  = o*alpha + sum_k f16(P[k])*V4[k]   (P truncated to F16)
  NATURAL-LOG softmax throughout: the kernel calls scalar/vector expf<afn>
  (lines 249, 251, 846, 849, 875) with %scale = 0.08838834764831843
  = 1/sqrt(128) -- NOT exp2.
  out[t, h, d] = (o / l) * sigmoid(gate[t, h, d])     (body 988-1005;
               logisticf<afn>; written only for `mine` subs, i.e. live ones)

  The out buffer is [tokens][24][128] f32 contiguous: the kernel's out_view
  (strided [1, 3072]) writes index first_token*3072 + h*128 + d + ql*3072 with
  token = first_token + ql, which is exactly tok*3072 + h*128 + d.

Oracle policy: f64 accumulation of the same mathematical quantities (the f16
operand roundings above are applied exactly; WMMA f32 accumulation order is
insensitive at the pre-registered 1e-2 + 1e-3*|ref| tolerance). exp/sigmoid
in f64 vs the kernel's expf<afn>/logisticf<afn> f32 approximations differ by
~1e-7 relative (the int8/split/q1 arms measured <= 5e-6 on the same class).

Usage:
  oracle_ts2.py <rundir> [--corrupt MODE] [--arena-corrupt nibbleswap]
    MODE in scb|vplane|group0|page0|head  (oracle-side addressing corruption)
    --arena-corrupt nibbleswap: decode a nibble-swapped copy of the arena.
  Writes <rundir>/expected_att.npy (f32, [tokens, 24, 128]).

Library: gen_fixture.py imports decode_arena / far_state for the far arm's
pre-population (the oracle then reads far_m/far_l/att_in back from disk).
"""
import argparse
import json
import os
import sys

import numpy as np

QSCALE = float(np.float32(0.08838834764831843))   # kernel %scale, f32
NEG_BIG = -3.0e38                                  # kernel masked score, f32
RB_ROWS = 1024
SENT = b"\x5a\x5a\x5a\x5a"

# ---------------------------------------------------------------------------
# 6-bit g16 code/scale addressing (documented layout; offsets derived above
# from g_kv_offset8 / g_kv_offset8s + the kernel's view bases).
# ---------------------------------------------------------------------------

def code_off(plane, pos, pool, page_map, kh, g, b=0,
             page_override=None, head_override=None, group_override=None):
    page = pos // 16 if page_override is None else page_override
    within = pos % 16
    phys = int(page_map[page])
    slot = phys * 16 + within
    kkh = 0 if head_override is not None else kh
    gg = 0 if group_override is not None else g
    return (plane * pool + slot) * 768 + kkh * 96 + gg * 12 + b


def scale_off(plane, pos, pool, page_map, kh, g, scale_base=None,
              page_override=None, head_override=None, group_override=None):
    page = pos // 16 if page_override is None else page_override
    within = pos % 16
    phys = int(page_map[page])
    slot = phys * 16 + within
    kkh = 0 if head_override is not None else kh
    gg = 0 if group_override is not None else g
    base = pool * 12288 if scale_base is None else scale_base
    return base + (plane * pool + slot) * 128 + kkh * 16 + gg * 2


def unpack_group(b):
    """12 documented-layout bytes -> 16 codes (0..63). Identical to the proven
    decoder in kv6-reader-q1-20261219/gen_fixture_q1.py (pack proven by
    kv6-unpack-proto-20261218)."""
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


def decode_arena(arena, pool, page_map, max_pos, corrupt=None):
    """Decode K4/V4 f64 [2][max_pos+1][8][128] from the arena bytes.

    f16 double rounding exactly as the kernel: f16(f16(u-32) * f16s).
    corrupt in {None, 'scb', 'vplane', 'group0', 'page0', 'head'} remaps the
    oracle's own addressing (negative controls). 'scb' shifts the scale base
    by 2 bytes (pool*12288 + 2) -- a misaligned tile read; base 0 would read
    f16 from raw code bytes and is degenerate (mostly NaN), which a tolerance
    compare cannot distinguish."""
    kh = np.arange(8)
    out = np.zeros((2, max_pos + 1, 8, 128), dtype=np.float64)
    for plane in range(2):
        for pos in range(max_pos + 1):
            for h in range(8):
                for g in range(8):
                    cb = code_off(plane, pos, pool, page_map, h, g,
                                  page_override=0 if corrupt == "page0" else None,
                                  head_override=0 if corrupt == "head" else None,
                                  group_override=0 if corrupt == "group0" else None)
                    u = unpack_group(arena[cb:cb + 12])
                    sb = scale_off(plane, pos, pool, page_map, h, g,
                                   scale_base=pool * 12288 + 2 if corrupt == "scb" else None,
                                   page_override=0 if corrupt == "page0" else None,
                                   head_override=0 if corrupt == "head" else None,
                                   group_override=0 if corrupt == "group0" else None)
                    if corrupt == "scb":
                        sb = sb % (arena.size - 2)   # wrap the misaligned tail
                    s = np.frombuffer(arena[sb:sb + 2].tobytes(), dtype="<f2")[0]
                    if corrupt == "scb" and not np.isfinite(float(s)):
                        s = np.float16(1.0)   # keep the control degenerate-but-finite
                    qv = np.float16(u.astype(np.int16) - 32)
                    val = (qv * np.float16(s)).astype(np.float64)
                    out[plane, pos, h, g * 16:(g + 1) * 16] = val
    if corrupt == "vplane":
        out[1] = out[0]
    return out


def nibble_swap_arena(arena, pool, nblocks):
    """Swap the two nibbles of low4 bytes 0..7 of every 12-byte group, both
    planes, all pages (the neg_nibbleswap corruption of kv6-unpack-proto)."""
    ar = arena.copy()
    lp = np.arange(16)
    si, hf = lp // 2, lp % 2
    for plane in range(2):
        for page in range(nblocks):
            cb = plane * pool * 768 + page * 12288
            o = (si[:, None, None, None] * 1536 + hf[:, None, None, None] * 768
                 + np.arange(8)[None, :, None, None] * 96
                 + np.arange(8)[None, None, :, None] * 12)
            idx = cb + o.reshape(-1)
            b = ar[idx].astype(np.uint16)
            ar[idx] = (((b >> 4) & 0xF) | ((b & 0xF) << 4)).astype(np.uint8)
    return ar


# ---------------------------------------------------------------------------
# Tile geometry (independent re-derivation of the body's ownership rules).
# ---------------------------------------------------------------------------

def tile_uniform(info, tokens, first):
    row0 = int(info[first, 0])
    pos0 = int(info[first, 1])
    for i in range(16):
        t = first + i
        if t >= tokens:
            return False
        if int(info[t, 0]) != row0 or int(info[t, 1]) != pos0 + i or int(info[t, 2]) == 0:
            return False
    return True


def tile_adjacent(info, tokens, first, back):
    other = (first - 16) if (back and first >= 16) else first if back else first + 16
    if other >= tokens:
        return False
    if not tile_uniform(info, tokens, other):
        return False
    want = int(info[first, 1]) - 16 if back else int(info[first, 1]) + 16
    return (int(info[other, 0]) == int(info[first, 0])
            and int(info[other, 1]) == want)


def live_tiles(info, tiles, tokens):
    """-> list of (anchor, pos_a, live_cnt) for the live workgroups, in tile order."""
    listed = int(tiles[0])
    out = []
    for x in range(min(listed, tokens // 16)):
        anchor = int(tiles[x + 1])
        pos_a = int(info[anchor, 1])
        first_slot = (pos_a // 16) % 2 == 0
        continued = tile_adjacent(info, tokens, anchor, True)
        owner = first_slot or (not continued)
        if not owner:
            continue
        live_cnt = 2 if (first_slot and tile_adjacent(info, tokens, anchor, False)) else 1
        out.append((anchor, pos_a, live_cnt))
    return out


# ---------------------------------------------------------------------------
# Attention (exact math, f64 accumulation; f16 operand roundings applied).
# ---------------------------------------------------------------------------

def far_state(K4, V4, q, r, rb, sinks, tokens, positions, far_pos):
    """Pre-compute the far pass state over keys [0, far_pos) (causal per query):
    returns (fm, fl, oin) f32 arrays [tokens, 24], [tokens, 24], [tokens, 24, 128].
    No sink term (the kernel adds the sink at combine time, body 245-253)."""
    q16 = q.astype(np.float16).astype(np.float64)          # f16(q_raw)
    r16 = r.astype(np.float16).astype(np.float64)
    rb16 = rb.astype(np.float16).astype(np.float64)        # [1024, 16]
    pos = np.asarray(positions, dtype=np.int64)
    fm = np.full((tokens, 24), -3.0e38, dtype=np.float64)
    fl = np.zeros((tokens, 24), dtype=np.float64)
    oin = np.zeros((tokens, 24, 128), dtype=np.float64)
    for h in range(24):
        kh = h // 3
        # keys 0..far_pos-1 (all positions >= 0); causal mask per query
        ks = np.arange(0, far_pos, dtype=np.int64)
        K4k = K4[ks, kh, :]                                # [nk, 128]
        V4k = V4[ks, kh, :]
        qk = q16[:, h, :] @ K4k.T                            # [t, nk]
        s = qk * QSCALE
        dist = pos[:, None] - ks[None, :]
        ok = (dist >= 0) & (dist < RB_ROWS)
        gath = rb16[np.clip(dist, 0, RB_ROWS - 1)]           # [t, nk, 16]
        s = s + np.einsum("qd,qkd->qk", r16[:, h, :], gath) * ok
        valid = ks[None, :] <= pos[:, None]
        m = np.where(valid, s, -3.0e38).max(axis=1)
        has = valid.any(axis=1)
        P = np.where(valid, np.exp(s - m[:, None]), 0.0)
        fm[:, h] = np.where(has, m, -3.0e38)
        fl[:, h] = P.sum(axis=1)
        oin[:, h, :] = np.einsum("qk,kd->qd", P, V4k)
    return (fm.astype(np.float32), fl.astype(np.float32), oin.astype(np.float32))


def attention_out(K4, V4, q, r, rb, sinks, gate, tokens, positions, sliding,
                  live, far_pos, far_m=None, far_l=None, o_in=None):
    """Expected att [tokens, 24, 128] f32. live = [(anchor, pos_a, live_cnt), ...]
    (exactly the workgroups the kernel computes, per the ownership rules)."""
    q16 = q.astype(np.float16).astype(np.float64)
    r16 = r.astype(np.float16).astype(np.float64)
    rb16 = rb.astype(np.float16).astype(np.float64)
    sink = sinks.astype(np.float64)
    pos = np.asarray(positions, dtype=np.int64)
    att = np.zeros((tokens, 24, 128), dtype=np.float64)
    has_far = far_pos > 0
    for (anchor, pos_a, live_cnt) in live:
        for sub in range(live_cnt):
            first_token = anchor + 16 * sub
            pos_last = pos_a + 16 * live_cnt - 1
            key_low = (pos_a - 1023) if (sliding != 0 and pos_a >= 1024) else far_pos
            ks = np.arange(key_low, pos_last + 1, dtype=np.int64)
            for h in range(24):
                kh = h // 3
                qtok = slice(first_token, first_token + 16)
                if ks.size:
                    K4k = K4[ks, kh, :]
                    V4k = V4[ks, kh, :]
                    s = (q16[qtok, h, :] @ K4k.T) * QSCALE
                    dist = pos[qtok][:, None] - ks[None, :]
                    ok = (dist >= 0) & (dist < RB_ROWS)
                    gath = rb16[np.clip(dist, 0, RB_ROWS - 1)]
                    s = s + np.einsum("qd,qkd->qk", r16[qtok, h, :], gath) * ok
                    valid = ((ks[None, :] <= pos[qtok][:, None])
                             & ((sliding == 0) | (ks[None, :] >= pos[qtok][:, None] - 1023)))
                else:
                    V4k = np.zeros((0, 128))
                    s = np.zeros((16, 0))
                    valid = np.zeros((16, 0), dtype=bool)
                # init (kernel body 233-262): far -> (mi, fl*af+bs, o_in*af)
                #                          else -> (sink, 1, 0)
                if has_far:
                    fm = far_m[qtok, h].astype(np.float64)
                    fl = far_l[qtok, h].astype(np.float64)
                    mi = np.maximum(fm, sink[qtok, h])
                    m0, l0 = mi, fl * np.exp(fm - mi) + np.exp(sink[qtok, h] - mi)
                    o0 = o_in[qtok, h, :].astype(np.float64) * np.exp(fm - mi)[:, None]
                else:
                    m0 = sink[qtok, h]
                    l0 = np.full(16, 1.0)
                    o0 = np.zeros((16, 128))
                # running max over the near keys (exact: order-independent;
                # invalid keys masked to -3e38 exactly as the kernel's %neg_v)
                tmax = np.where(valid, s, -3.0e38).max(axis=1) if ks.size else -3.0e38
                m = np.maximum(m0, tmax)
                P32 = np.where(valid, np.exp(s - m[:, None]), 0.0) if ks.size else np.zeros((16, 0))
                P16 = P32.astype(np.float16).astype(np.float64) if ks.size else np.zeros((16, 0))
                alpha = np.exp(m0 - m)
                l = l0 * alpha + P32.sum(axis=1)
                o = o0 * alpha[:, None] + (np.einsum("qk,kd->qd", P16, V4k) if ks.size else np.zeros((16, 128)))
                out = o / l[:, None] * (1.0 / (1.0 + np.exp(-gate[qtok, h, :].astype(np.float64))))
                att[qtok, h, :] = out
    return att.astype(np.float32)


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def run(rundir, corrupt=None, arena_corrupt=None):
    spec = json.load(open(os.path.join(rundir, "spec.json")))
    meta = spec["_meta"]
    pool, tokens = meta["pool"], meta["tokens"]
    blocks = meta["blocks"]
    sliding = meta["sliding"]
    far_pos = meta["far_pos"]
    positions = np.asarray(meta["positions"], dtype=np.int64)
    max_pos = int(positions.max())

    arena = np.fromfile(os.path.join(rundir, "arena.raw"), dtype=np.uint8)
    if arena_corrupt == "nibbleswap":
        arena = nibble_swap_arena(arena, pool, blocks)
    with open(os.path.join(rundir, "origins.raw"), "rb") as f:
        ob = f.read()
    header = np.frombuffer(ob[:40], dtype=np.int64)
    map_origin = int(header[4])                # 5xi64 header, records[4]
    page_map = np.frombuffer(ob, dtype=np.int32, offset=map_origin, count=blocks)

    info = np.fromfile(os.path.join(rundir, "info.raw"), dtype=np.int32).reshape(tokens, 4)
    tiles = np.fromfile(os.path.join(rundir, "tiles.raw"), dtype=np.int32)
    q = np.fromfile(os.path.join(rundir, "q.raw"), dtype="<f4").reshape(tokens, 24, 128)
    r = np.fromfile(os.path.join(rundir, "r.raw"), dtype="<f4").reshape(tokens, 24, 16)
    rb = np.fromfile(os.path.join(rundir, "rb.raw"), dtype="<f4").reshape(RB_ROWS, 16)
    sinks = np.fromfile(os.path.join(rundir, "sinks.raw"), dtype="<f4").reshape(tokens, 24)
    gate = np.fromfile(os.path.join(rundir, "gate.raw"), dtype="<f4").reshape(tokens, 24, 128)
    far_m = np.fromfile(os.path.join(rundir, "far_m.raw"), dtype="<f4").reshape(tokens, 24)
    far_l = np.fromfile(os.path.join(rundir, "far_l.raw"), dtype="<f4").reshape(tokens, 24)

    K4V4 = decode_arena(arena, pool, page_map, max_pos, corrupt=corrupt)
    K4, V4 = K4V4[0], K4V4[1]
    live = live_tiles(info, tiles, tokens)
    o_in = (np.fromfile(os.path.join(rundir, meta["att_in"]), dtype="<f4")
            .reshape(tokens, 24, 128)) if far_pos > 0 else None
    att = attention_out(K4, V4, q, r, rb, sinks, gate, tokens, positions, sliding,
                        live, far_pos, far_m, far_l, o_in)
    np.save(os.path.join(rundir, "expected_att.npy"), att)
    # coverage sanity: every token must be owned by exactly one live (tile, sub)
    owned = np.zeros(tokens, dtype=int)
    for (a, _, lc) in live:
        owned[a:a + 16 * lc] += 1
    assert (owned == 1).all(), f"token ownership not exactly-once: {(owned != 1).nonzero()[0]}"
    print(f"oracle: tokens={tokens} pool={pool} blocks={blocks} sliding={sliding} "
          f"far_pos={far_pos} max_pos={max_pos} live_tiles={len(live)} "
          f"corrupt={corrupt} arena_corrupt={arena_corrupt}")
    return att


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rundir")
    ap.add_argument("--corrupt", default=None,
                    choices=[None, "scb", "vplane", "group0", "page0", "head"])
    ap.add_argument("--arena-corrupt", default=None, choices=[None, "nibbleswap"])
    a = ap.parse_args()
    run(a.rundir, corrupt=a.corrupt, arena_corrupt=a.arena_corrupt)


if __name__ == "__main__":
    main()
