#!/usr/bin/env python3
"""oracle.py -- host-side reference for the reduced-shape far chain (arm F).  (rev 2)

    ./oracle.py inputs            --print the derived shape table
    ./oracle.py gen DIR           --write the fixture arrays + expected.npz
    ./oracle.py check RUNDIR KIND --compare RUNDIR's written buffers against the
                                    reference (KIND = far_zero | far | ts2)

REV 2 (REPORT2). Rev 1 mirrored tools/c2/fixtures.py's ts2-family `reference()` onto
every kernel of the chain. That is wrong for `far` in five ways, measured against the
listing of arm_f_small.llm (kernel bodies at :25216 far, :25800 far_zero, :25831 ts2):

  1. far has NO r / rel_bias / sinks / gate / sliding operands at all (its launch
     signature is tokens, layer, context, pool, q, info, tiles, origins, arena, out,
     far_m, far_l, far_end -- :25216). The ts2-family reference's sink init (m = sinks,
     l = 1.0), its rel_bias term and its sigmoid(gate) epilogue describe a kernel that
     does not exist here.
  2. far's keys are the arena rows [0, F) reached through the page map, F =
     ((pos_run_anchor - 1024) / 32) * 32 (:25277-25285), NOT 0..pos_t. With the
     fixture's anchor at 1152, F = 128: far attends 128 keys per query, and
     far_end[t] = 128 for every token -- the value the rev-1 oracle called a bug.
  3. far's scores live in the log2 domain: q is pre-scaled by log2(e)/sqrt(128) =
     0.12751743082459868 (%c2_s) BEFORE the f16 round-trip, and the softmax uses
     vector.exp2f (:25393-25442). m is init -3.0e38, l is init 0 (no sink mass),
     and the running max RATCHETS LAZILY: a 32-key tile's max only raises m when
     it exceeds m by TAU = 8.0 in the log2 domain (%tau_f, :25650-25654) -- a
     hysteresis that keeps the rescale branch rare; (l, o) stay exact because they
     are always normalised at their epoch's m. far_l sums the f32 p (before the
     P->f16 truncation that only the PV mma sees, :25675/:25696).
  4. far's `out` is the UNNORMALISED o (there is no divf/rcp anywhere in far; only
     m_ln = m * ln2 at :25458 and the l fold). ts2 re-normalises after merging.
  5. far_end is per-token run data, not context - tokens: the owner tile's wave
     chain (sub 0..7, arm_f_small.llm:25300-25313) publishes the run's F into each
     16-token slice it covers. Measured directly: probe E3 (all pos 2048 -> 1024
     everywhere), E4 (stride-2 positions -> per-tile staircase 128..352).

ts2 IS the ts2-family kernel: per-(query,key) score = q.K/sqrt(128) + dot(r,
rel_bias[p_q - p_k]) for 0 <= p_q - p_k < 1024 (the lane decode at :26296-26330 gives
dist = p_q - p_k exactly: kpos = base + half + 2*lane, dbase = p_q - base - half,
d_i = dbase - 2i), causal mask p_k <= p_q (no window mask, sliding = 0), sink
pseudo-key merge under far_end[anchor] > 0, keys [far_end, pos_last], and epilogue
out = (o/l) * sigmoid(gate) (logisticf at :26861-26864). Its expected value is the
full-causal reference of tools/c2/fixtures.py -- PROVIDED the chain inputs are real
(rev 1 fed it the NaN poison, which is the all-NaN `out` of the reported failure).
Two rev-1 bugs in att_reference are fixed here: token positions come from the fixture
(info col 1 = 1152..1279), not arange(t); and the key rows go through the page map.

REV 3 (REPORT3) adds the WRITER to the model: `writer_reference` ports g_ink_kv_prep_store
(arm_f_small.llm:23348) -- per (token, kv head): K is scaled by min(qk_thr/(||k||+eps), 1)
and V by rsqrt(mean(k^2)+eps), both f32, then fptrunc to e4m3 and stored at the page-mapped
slot (g_kv_offset8: slot = physical*16 + pos%16, plane_slot = plane*pool + slot, 1024 B/plane).
It also fixes att_reference's caller to pass the fixture's page map (identity keeps REPORT2's
rows bit-identical; the boundary map moves them, and the reference must follow).

Known-unemulated device roundings are the ones fixtures.py lists (P->f16 truncation
before the PV mma, bounded ~5e-4*||V||; fast exp/exp2f <= 2 ulp; wmma f32 accumulation
order), so results are reported as max-abs / max-rel / element counts rather than
pass-fail at an invented tolerance; `n_exact` counts bit-identical elements.
"""

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_inputs as gi                                              # noqa: E402

D, QH, KVH = 128, 24, 8
SCALE = 1.0 / np.sqrt(D)                    # ts2's %scale = 0.08838834764831843
NEG_BIG = -3.0e38                           # %neg_big, both kernels
LOG2E_OVER_SQRT128 = 0.12751743082459868    # far's %c2_s
LN2 = 0.6931471805599453                    # far's %ln2_f
FAR_MIN = 1056                              # far's %cFAR_MIN
EXT = 1024                                  # far's %cEXT
TS = 8                                      # far's %cTS (owner supercluster)

# g_ink_kv_prep_store's own f32 constants (arm_f_small.llm:23368-23372)
W_EPS = np.float32("9.999999974752427e-07")    # %eps
W_QK_THR = np.float32("22.627416610717773")    # %qk_thr
W_INV_D = np.float32("0.0078125")              # %inv_D = 1/128


# ------------------------------------------------------- program predicate models
# Faithful ports of the program's own inline helpers (arm_f_small.llm:51390-51530),
# used to predict far_end from (info, tiles) without running anything.

def tile_uniform(info, first, tokens):
    """g_tile_uniform: all 16 tokens of [first, first+16) in range, same row as
    `first`, positions consecutive from info[first,1], live (col 2 != 0)."""
    row0, pos0 = int(info[first, 0]), int(info[first, 1])
    for i in range(16):
        tv = first + i
        if tv >= tokens:
            return False
        if int(info[tv, 0]) != row0:
            return False
        if int(info[tv, 1]) != pos0 + i:
            return False
        if int(info[tv, 2]) == 0:
            return False
    return True


def tile_adjacent(info, first, back, tokens):
    """g_tile_adjacent: the tile before (back) / after `first` is uniform, same row,
    and its first position is pos(first) -+ 16. `first` < 16 can never be adjacent
    backwards (the kernel clamps `other` to `first` itself, whose position is not
    pos(first) - 16)."""
    row0, pos0 = int(info[first, 0]), int(info[first, 1])
    step = 16 if first >= 16 else 0
    other = first - step if back else first + 16
    in_range = other < tokens
    other_c = other if in_range else first
    uni = tile_uniform(info, other_c, tokens)
    row_u = int(info[other_c, 0])
    pos_u = int(info[other_c, 1])
    pos_want = pos0 - 16 if back else pos0 + 16
    return bool(uni and in_range and row_u == row0 and pos_u == pos_want)


def tile_starts(info, token, tokens):
    """g_tile_starts: the 16-token tile at `token` is uniform and starts at a
    position that is a multiple of 16."""
    if token + 16 > tokens:
        return False
    return tile_uniform(info, token, tokens) and int(info[token, 1]) % 16 == 0


def program_tile_list(info, tokens):
    """What @g_attention_fallback_list writes into `tiles` for this info: word 0 =
    the count, then each tile-start token in order (verified against the compiled
    kernel by probe_fallback.py for the base shape)."""
    starts = [t for t in range(tokens) if tile_starts(info, t, tokens)]
    tiles = np.zeros(tokens, np.int32)
    tiles[0] = len(starts)
    tiles[1:1 + len(starts)] = starts
    return tiles


def run_F_model(info, tiles, tokens):
    """far_end as far (running after far_zero) must have written it.

    The far kernel launches one workgroup per 16-token tile; a workgroup stores only
    when live0 = listed && owner && pos_a >= cFAR_MIN, where
      owner = (pos_a/16 % 8 == 0) || (!cont_prev && pos_a/16 % 2 == 0)
    (:25263-25271). Inside, wave `sub` runs the contiguous-tile chain from the anchor
    (:25303-25313) and its store is gated by the chain's final ok (%mine): sub s
    covers tokens [anchor + 16 s, +16) iff s < 8 - pos_a/16 % 8 AND the chain held
    for s steps. Every covered token gets the RUN's F = ((pos_a - 1024)/32)*32.
    Uncovered tokens keep what far_zero wrote (0 in a chain; the caller decides).

    Returns (far_end_expected (tokens,) i32 with 0 for uncovered, covered mask)."""
    far_end = np.zeros(tokens, np.int32)
    covered = np.zeros(tokens, bool)
    count = int(tiles[0])
    for k in range(tokens // 16):
        if k >= count:
            continue                                  # not listed
        anchor = int(tiles[1 + k])
        pos_a = int(info[anchor, 1])
        cont_prev = tile_adjacent(info, anchor, True, tokens)
        starts_run = not cont_prev
        pos_tile = pos_a // 16
        owner = (pos_tile % TS == 0) or (starts_run and pos_tile % 2 == 0)
        if not owner or pos_a < FAR_MIN:
            continue                                  # not live0: far never stores
        F = ((pos_a - EXT) // 32) * 32
        max_sub = TS - pos_tile % TS
        # chain length L: how many forward steps stay adjacent and in range
        L, cur = 0, anchor
        while cur + 16 < tokens and tile_adjacent(info, cur, False, tokens):
            cur += 16
            L += 1
        for s in range(TS):
            if s >= max_sub or s > L:
                continue                              # %mine false for this wave
            ft = anchor + 16 * s
            far_end[ft:ft + 16] = F
            covered[ft:ft + 16] = True
    return far_end, covered


# ---------------------------------------------------------------- the references

def far_reference(q, k_f16, v_f16, page_map, F_per_token, t):
    """far's own outputs, in the kernel's own terms.

    Per (token, head): keys are the arena rows [0, F) reached through the page map
    (page p -> rows map[p]*16 .. map[p]*16+15), scores are the log2-domain
    q'.K with q' = f16(q * log2(e)/sqrt(128)) -- the pre-scale BEFORE the f16
    round-trip is what the device does (:25393-25442).

    The running max is NOT a strict max: the loop ratchets m only when a 32-key
    tile's max exceeds m by TAU = 8.0 (log2 domain) -- `%mt = m + tau_f;
    %mv = tmax > mt; %mn = select(mv, max(m, tmax), m)` (:25650-25654). That is a
    hysteresis that keeps the rescale branch rare; the softmax stays exact because
    (l, o) are always normalised at the m of their epoch (shift invariance), and
    ts2 re-normalises at mi = max(far_m, sinks) when it merges. Measured: E0's
    far_m for heads whose strict max differs from the lazy max (e.g. head 1:
    strict 13.5341, lazy 8.1000) matches the lazy value to 6 decimals, and
    far_l/out match at that lazy m (head 1: l 81.5897 both ways).

    far_m = m * ln2, far_l = l, out = o UNNORMALISED. Tokens with F <= 0 are never
    written by far: they keep the staged poison (NaN), which is what the check
    compares against."""
    qd = (q.reshape(t, QH, D) * LOG2E_OVER_SQRT128).astype(np.float16).astype(np.float64)
    kk = k_f16.reshape(k_f16.shape[0], KVH, D).astype(np.float64)
    vv = v_f16.reshape(v_f16.shape[0], KVH, D).astype(np.float64)
    far_m = np.full((t, QH), np.nan, np.float32)
    far_l = np.full((t, QH), np.nan, np.float32)
    out = np.full((t, QH, D), np.nan, np.float32)
    pool = kk.shape[0]
    TAU = 8.0
    for tok in range(t):
        F = int(F_per_token[tok])
        if F <= 0:
            continue
        rows = np.concatenate([np.arange(int(page_map[p]) * 16,
                                         int(page_map[p]) * 16 + 16)
                               for p in range(F // 16)])
        if rows.max() >= pool:
            raise SystemExit("oracle: REFUSE page map reaches row %d >= pool %d"
                             % (rows.max(), pool))
        for kv in range(KVH):
            sc2 = kk[rows, kv] @ qd[tok, kv * 3:(kv * 3 + 3)].T      # (F, 3)
            for j in range(3):
                h = kv * 3 + j
                s = sc2[:, j]
                # lazy ratchet over 32-key tiles, exactly as the loop does it
                m = NEG_BIG
                for kt in range(0, F, 32):
                    tmax = s[kt:kt + 32].max()
                    if tmax > m + TAU:
                        m = max(m, tmax)
                e = np.exp2(s - m)
                far_m[tok, h] = np.float32(m * LN2)
                # far_l is the sum of the f32 p (:25675 %ls = reduce<addf> %p,
                # BEFORE the fptrunc); only the PV mma sees the f16 P (:25696).
                far_l[tok, h] = np.float32(e.sum())
                out[tok, h] = (e.astype(np.float16).astype(np.float64)
                               @ vv[rows, kv]).astype(np.float32)
    return far_m, far_l, out


def att_reference(q, r, rb, sinks, gate, k_f16, v_f16, t, pos, page_map=None):
    """ts2's expected `out`: float64 online softmax over the full causal key set.

    This is the merged result: ts2's keys [far_end, pos_last] union far's keys
    [0, far_end) is [0, pos_t], and every far key has p_q - p_k >= 1025 (far_end <=
    pos_anchor - 1024, q >= pos_anchor), so the rel_bias term -- applied by ts2 only
    to its own keys, and by this reference to keys with 0 <= dist < 1024 -- never
    touches a far key either way. `pos` are the fixture's absolute positions (info
    col 1); rev 1 used arange(t) and so scored the wrong mask and the wrong bias
    distances. page_map (optional) maps a key position's page to its arena rows --
    REPORT3 passes the fixture's map (identity keeps REPORT2's rows bit-identical;
    the boundary map moves them and the reference must follow)."""
    ctx = k_f16.shape[0]
    qd = q.reshape(t, QH, D).astype(np.float16).astype(np.float64)
    rd = r.reshape(t, QH, 16).astype(np.float64)
    sk = sinks.reshape(t, QH).astype(np.float64)
    gd = gate.reshape(t, QH, D).astype(np.float64)
    kk = k_f16.reshape(ctx, KVH, D).astype(np.float64)
    vv = v_f16.reshape(ctx, KVH, D).astype(np.float64)
    if page_map is not None:
        rows_of = lambda kp: int(page_map[kp // 16]) * 16 + kp % 16   # noqa: E731
    else:
        rows_of = lambda kp: kp                                            # noqa: E731
    out = np.zeros((t, QH, D), np.float64)
    p = np.asarray(pos).reshape(t, 1).astype(np.int64)
    ckey = 4096
    for h in range(QH):
        kv = h // 3
        m = sk[:, h].copy()[:, None]
        l = np.ones((t, 1))
        o = np.zeros((t, D))
        for kc in range(0, ctx, ckey):
            je = min(kc + ckey, ctx)
            jc = np.arange(kc, je)
            krows = np.array([rows_of(int(x)) for x in jc])
            sc = (qd[:, h] @ kk[krows, kv].T) * SCALE
            dist = p - jc
            sel = (dist >= 0) & (dist < 1024)
            if sel.any():
                rbi = np.where(sel, dist, 0)
                sc = sc + np.where(sel, np.einsum("cd,ckd->ck", rd[:, h], rb[rbi]), 0.0)
            sc = np.where(jc[None, :] <= p, sc, NEG_BIG)
            m_new = np.maximum(m, sc.max(axis=1, keepdims=True))
            alpha = np.exp(m - m_new)
            ec = np.exp(sc - m_new)
            l = l * alpha + ec.sum(axis=1, keepdims=True)
            o = o * alpha + ec @ vv[krows, kv]
            m = m_new
        out[:, h] = (o / l) * (1.0 / (1.0 + np.exp(-gd[:, h])))
    return out.astype(np.float32)


# ---------------------------------------------------------------- expectations

def expectations(sh=None, arrays=None, kinds=None, chained=True):
    """{(kind, buffer): array} -- what each kernel must have written after a run.

    `chained` says whether far_zero ran ahead of far (the pipeline order): an
    uncovered far_end entry then reads back 0 (far_zero's), not the -1 poison.
    far_m/far_l/out are NaN for uncovered tokens either way: far never writes them
    and the staged poison survives."""
    sh = sh or gi.shape_table()
    arrays = arrays if arrays is not None else gi.make_arrays(sh)
    kinds = tuple(kinds) if kinds else tuple(sh["kernels"])
    t = sh["tokens"]
    out = {}

    def shaped(name, shape):
        a = arrays.get(name)
        if a is None or a.size != int(np.prod(shape)):
            return None
        return np.asarray(a).reshape(shape)

    if "far_zero" in kinds and "far_end" in arrays:
        # far_zero's contract: far_end[t] = 0 for every token (arm_f_small.llm:25800);
        # the fixture poisons it with 0xff and the run must overwrite every entry.
        out[("far_zero", "far_end")] = np.zeros(t, np.int32)

    info = shaped("info", (t, 4))
    tiles = shaped("tiles", (t,))
    k_f16 = arrays.get("k_plane")
    v_f16 = arrays.get("v_plane")
    if info is None or tiles is None or k_f16 is None or v_f16 is None:
        return out
    page_map = np.asarray(arrays["origins"])[10:10 + sh["blocks"]]

    if "far" in kinds:
        far_end_exp, covered = run_F_model(info, tiles, t)
        if not chained:
            far_end_exp = np.where(covered, far_end_exp, -1).astype(np.int32)
        q = shaped("q", (t, QH, D))
        if q is None:
            return out
        far_m, far_l, o = far_reference(q, k_f16, v_f16, page_map, far_end_exp, t)
        out[("far", "far_end")] = far_end_exp
        out[("far", "far_m")] = far_m
        out[("far", "far_l")] = far_l
        out[("far", "out")] = o.reshape(t, QH * D)

    if "ts2" in kinds:
        q = shaped("q", (t, QH, D))
        r = shaped("r", (t, QH, 16))
        rb = shaped("rel_bias", (1024, 16))
        sinks = shaped("sinks", (t, QH))
        gate = shaped("gate", (t, QH, D))
        if all(x is not None for x in (q, r, rb, sinks, gate)):
            pos = arrays.get("pos")
            if pos is None:
                pos = gi.context_pos(sh)
            att = att_reference(q, r, rb, sinks, gate, k_f16, v_f16, t, pos,
                                page_map=page_map)
            out[("ts2", "out")] = att.reshape(t, QH * D)
    return out


# ------------------------------------------------------- the writer (REPORT3)

def _map_origin(origins, row):
    """The page-map origin (bytes) the kernel reads from the origins record `row`.

    g_kv_offset8 reads record `row` at byte 40*row, word 8 (bytes +32..+39) as an i64 --
    the same two i32 words the fixture writes (record 0: arr[8] = 40). Read it the way
    the kernel reads it, not the way we happen to have stored it."""
    o = np.asarray(origins)
    b = 40 * int(row) + 32
    lo, hi = int(o[b // 4]), int(o[b // 4 + 1])
    return lo | (hi << 32)


def writer_reference(k_in, v_in, info, origins, sh, pos_bytes=1024):
    """What g_ink_kv_prep_store must have stored: {(plane, slot): (k_row, v_row)}.

    The port of arm_f_small.llm:23348-23400, in the kernel's own f32 terms:
      live   = info[tok, 2] != 0
      slot   = physical*16 + pos%16,  physical = page_map[pos//16]   (g_kv_offset8)
      k_row  = e4m3( k0 * min(qk_thr/(sqrt(sum k0^2) + eps), 1) )    per kv head
      v_row  = e4m3( v0 * rsqrt(sum v0^2 / 128 + eps) )
    stored at plane 2*layer (K) and 2*layer+1 (V), 1024 B rows (8 heads x 128 dims).
    The dot/reduce accumulation order inside the device (per-lane dot4 + subgroup tree)
    is not reproducible bit-exactly on the host; the f32 residual is ~1e-7 relative and
    the e4m3 quantisation absorbs it except at rounding boundaries -- the byte counts in
    the run record say how many, they are reported, not assumed zero."""
    t = sh["tokens"]
    pool, layer = sh["pool"], sh["layer"]
    blocks = sh["blocks"]
    page_map = np.asarray(origins)[10:10 + blocks]
    overlay = {}
    for tok in range(t):
        if int(info[tok, 2]) == 0:
            continue
        row, pos = int(info[tok, 0]), int(info[tok, 1])
        physical = int(page_map[pos // 16])
        slot = physical * 16 + pos % 16
        if slot >= pool:
            raise SystemExit("oracle: REFUSE page map slot %d >= pool %d" % (slot, pool))
        k0 = np.asarray(k_in[tok], np.float32).reshape(KVH, D)
        v0 = np.asarray(v_in[tok], np.float32).reshape(KVH, D)
        # per-head norms: the device reduces inside each subgroup (one kv head per
        # subgroup), so the dot is per head -- axis=1, not the whole token
        ktot = np.sum(k0 * k0, dtype=np.float32, axis=1)          # (KVH,)
        kn = np.sqrt(ktot.astype(np.float32), dtype=np.float32) + W_EPS
        kf = np.minimum(W_QK_THR / kn.astype(np.float32), np.float32(1.0))
        k8 = gi.fp8_e4m3_encode_rne((k0 * kf[:, None]).astype(np.float32))
        vtot = np.sum(v0 * v0, dtype=np.float32, axis=1)          # (KVH,)
        vvr = (vtot.astype(np.float32) * W_INV_D) + W_EPS
        vir = np.float32(1.0) / np.sqrt(vvr.astype(np.float32), dtype=np.float32)
        v8 = gi.fp8_e4m3_encode_rne((v0 * vir[:, None]).astype(np.float32))
        overlay[(2 * layer, slot)] = k8.reshape(KVH * D).astype(np.uint8)
        overlay[(2 * layer + 1, slot)] = v8.reshape(KVH * D).astype(np.uint8)
    return overlay


def expected_arena(base, overlay, pool, pos_bytes):
    """The full arena the writer must have left: the fixture base with the overlay placed."""
    out = np.array(base, np.uint8).reshape(-1)
    for (plane, slot), row in overlay.items():
        off = (plane * pool + slot) * pos_bytes
        out[off:off + pos_bytes] = row
    return out


def reader_planes(arena_raw, pool, layer, pos_bytes, elem):
    """(k, v) as the READER views them: planes 2*layer / 2*layer+1 decoded at the
    reader's own pos_bytes and element type. For the fp8 kernels elem = f8E4M3
    (1024 B planes); for the f16 variant's readers elem = f16 (2048 B planes)."""
    if isinstance(arena_raw, (bytes, bytearray, memoryview)):
        raw = np.frombuffer(bytes(arena_raw), np.uint8)
    else:
        raw = np.asarray(arena_raw, np.uint8)
    raw = raw.reshape(-1)
    need = (2 * layer + 2) * pool * pos_bytes
    if raw.size < need:
        raise SystemExit("oracle: REFUSE arena %d bytes < reader's %d" % (raw.size, need))
    if elem == "f8E4M3":
        k = gi.fp8_e4m3_decode(raw[2 * layer * pool * pos_bytes:
                                    (2 * layer + 1) * pool * pos_bytes])
        v = gi.fp8_e4m3_decode(raw[(2 * layer + 1) * pool * pos_bytes:
                                    (2 * layer + 2) * pool * pos_bytes])
    elif elem == "f16":
        k = np.frombuffer(raw[2 * layer * pool * pos_bytes:
                              (2 * layer + 1) * pool * pos_bytes].tobytes(), np.float16)
        v = np.frombuffer(raw[(2 * layer + 1) * pool * pos_bytes:
                              (2 * layer + 2) * pool * pos_bytes].tobytes(), np.float16)
    else:
        raise SystemExit("oracle: REFUSE unknown arena element %r" % elem)
    return k.reshape(pool, KVH, D), v.reshape(pool, KVH, D)


def score_raw(raw, expected):
    """Byte-level score of a written buffer against its expectation."""
    a = np.frombuffer(bytes(raw), np.uint8)
    e = np.asarray(expected, np.uint8).reshape(-1)
    if a.size != e.size:
        raise SystemExit("oracle: REFUSE score_raw size %d != %d" % (a.size, e.size))
    diff = a != e
    return {"n": int(a.size), "n_exact": int((~diff).sum()), "n_diff": int(diff.sum()),
            "max_byte_delta": int(np.abs(a.astype(np.int32) - e.astype(np.int32)).max())
            if diff.any() else 0}


def compare(actual, expected):
    a = np.asarray(actual, np.float64).ravel()
    e = np.asarray(expected, np.float64).ravel()
    if a.shape != e.shape:
        raise SystemExit("oracle: REFUSE shape %s != expected %s" % (a.shape, e.shape))
    abs_err = np.abs(a - e)
    denom = np.maximum(np.abs(e), 1e-6)
    nan_e = np.isnan(e)
    return {"n": int(a.size),
            "n_exact": int((a == e).sum()),
            "n_expected_nan": int(nan_e.sum()),
            "n_got_nan_where_expected_number": int((np.isnan(a) & ~nan_e).sum()),
            "n_got_number_where_expected_nan": int(((~np.isnan(a)) & nan_e).sum()),
            "max_abs": float(abs_err[~nan_e].max()) if (~nan_e).any() else 0.0,
            "mean_abs": float(abs_err[~nan_e].mean()) if (~nan_e).any() else 0.0,
            "max_rel": float((abs_err / denom)[~nan_e].max()) if (~nan_e).any() else 0.0,
            "n_over_1e-3": int((abs_err[~nan_e] > 1e-3).sum()),
            "n_over_1e-2": int((abs_err[~nan_e] > 1e-2).sum())}


def check(rundir, kind, chained=True):
    """Compare the buffers `rundir` holds for step `kind` against the reference."""
    spec_p = os.path.join(rundir, "spec.json")
    if not os.path.exists(spec_p):
        raise SystemExit("oracle: no spec.json in %s" % rundir)
    spec = json.load(open(spec_p))
    meta = spec["_meta"]
    sh = gi.shape_table(meta["program"],
                        tokens=meta["shape"]["tokens"],
                        context=meta["shape"]["context"],
                        pool=meta["shape"]["pool"],
                        expect_sha=meta["program_sha256"],
                        command=meta["shape"].get("command", "llm_advance"))
    arrays = gi.make_arrays(sh)
    exp = expectations(sh, arrays, kinds=(kind,), chained=chained)
    rows = []
    for a in spec["args"]:
        if a["type"] != "buffer" or a["role"] not in ("output", "rw"):
            continue
        p = os.path.join(rundir, os.path.basename(a["file"]))
        if not os.path.exists(p):
            rows.append({"buffer": a["name"], "error": "missing %s" % p})
            continue
        raw = open(p, "rb").read()
        if len(raw) != a["size_bytes"]:
            rows.append({"buffer": a["name"],
                         "error": "size %d != spec %d" % (len(raw), a["size_bytes"])})
            continue
        key = (kind, a["name"])
        if key not in exp:
            rows.append({"buffer": a["name"],
                         "error": "no expectation for %s:%s" % key})
            continue
        e = np.asarray(exp[key])
        dt = np.dtype(e.dtype)
        got = np.frombuffer(raw, dtype=dt, count=e.size)
        rows.append(dict({"buffer": a["name"], "dtype": dt.name,
                          "sha256": gi.sha256_file(p)}, **compare(got, e)))
    if not rows:
        raise SystemExit("oracle: no written buffers found in %s" % rundir)
    print(json.dumps({"rundir": os.path.abspath(rundir), "kind": kind,
                      "kernel": spec["kernel"], "rows": rows}, indent=2))
    return rows


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "inputs"
    if cmd == "inputs":
        print(json.dumps(gi.shape_table(), indent=2))
        return 0
    if cmd == "gen":
        out = argv[2]
        os.makedirs(out, exist_ok=True)
        sh = gi.shape_table()
        arrays = gi.make_arrays(sh)
        exp = expectations(sh, arrays)
        np.savez_compressed(os.path.join(out, "expected.npz"),
                            **{k.replace(":", "_"): np.asarray(v) for k, v in exp.items()})
        np.savez_compressed(os.path.join(out, "inputs.npz"),
                            **{k: np.asarray(v) for k, v in arrays.items()})
        with open(os.path.join(out, "shape.json"), "w") as f:
            json.dump(sh, f, indent=2)
            f.write("\n")
        print("wrote %s (%d input arrays, %d expectations)"
              % (out, len(arrays), len(exp)))
        return 0
    if cmd == "check":
        chained = "--unchained" not in argv
        return 0 if check(argv[2], argv[3], chained=chained) is not None else 1
    raise SystemExit("usage: oracle.py {inputs|gen DIR|check RUNDIR KIND [--unchained]}")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
