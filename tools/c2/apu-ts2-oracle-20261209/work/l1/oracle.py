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

REV 4 (tools/c2/apu-ts2-oracle-20261209, 2026-12-09) fixes `att_reference` to the
STAGED PIPELINE quantity. Rev 2/3's att_reference was one f64 natural-domain softmax
over every key in [0, pos_t), scoring EVERY key (far keys included) as
f16(q) @ f16(k) * (1/sqrt(128)). That is not what the chain computes: the far keys
are scored by the FAR kernel in its own arithmetic (q pre-scaled by log2(e)/sqrt(128)
BEFORE the f16 round-trip, log2-domain scores, the lazy ratchet, the f16-P PV mma)
and reach ts2 only through the STAGED f32 buffers far_m / far_l / out, which ts2
merges (mi = max(far_m, sink, ts2 max); rescale at exp(far_m - mi)). The two
rounding paths differ by ~2 f16 ulps of the pre-scaled q per key, and exp amplifies
that difference wherever the far top and the ts2 top are close: on the fp4v draw
(e8m0 scale bytes, scores ~1e4, one f32 ulp ~1-2e-3) the rev-2 reference was off by
156.16 at the 11 near-degenerate (t, qh) pairs while the device output matched the
pipeline-exact model to 0.1492 over all 393,216 elements
(tools/c2/apu-kv-fp4v-20261209/records/ts2-ref-degeneracy.json). The fix:
att_reference now takes the per-token far key count (far_end, REQUIRED -- the
quantity is undefined without the staged far part, so omitting it is refused, not
degraded) and computes: the far leg as the far kernel's own staged f32 outputs
(far_reference's arithmetic + the f32 staging the program stores/reads), the ts2
leg as the ts2 kernel's own arithmetic (f16(q) f32-accum dot, f32 post-scale
0.08838834764831843, f16 r/f16 rel_bias Toeplitz bias add in f32, f16-P PV mma),
and the exact staged merge. The documented not-emulated device roundings are the
same as before (f32 wmma accumulation order, afn exp/exp2/div/logistic, the f32
ratchet state); everything else is the kernel's own arithmetic. The rev-2 function
is kept as `att_reference_rev2_allkeys` for delta reporting only.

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


# ---------------------------------------------------------- fp4 (f4e2m1) decode
# The e2m1 -> e4m3fn widening is CERTIFIED; this table is COPIED FROM the certificate,
# not re-derived here:
#
#   lean-kernel `tmp/lark/lean/Lark/NumericFormats.lean`
#   sha256 a56d9871e5ca6f3720b468b0ccf8359a0427a3fdb3132990d6a0ebdc6222ae7c
#     theorem widen_lut_range / widen_lut_is_exact (m : Nat) (h : m < 8)
#     theorem widen_exact_range / widen_exact (c : Nat) (h : c < 16)
#     theorem widen_pos_zero : widen 0 = 0x00      theorem widen_neg_zero : widen 8 = 0x80
#     theorem zero_bytes_decode_to_zero            theorem widen_never_nan_range
#
# Its `widenLut` (that file's line 99) is `E2M1_WIDEN_LUT` below; the certificate's
# `widen c` is `widenLut[c & 7] | ((c & 8) << 4)` (line 105-109: magnitude from the
# LUT, sign transferred independently, so code 8 -- the e2m1 `-0` -- widens to `0x80`,
# the e4m3fn `-0`, and no code ever widens to a NaN). Reading that byte with
# `gen_inputs.fp8_e4m3_decode` -- the same e4m3fn table the fp8 arms are scored with --
# is therefore the certified route, and it is the ONLY value route here: an fp4 value
# and its fp8 widening cannot disagree in this harness, because they share one table.
#
# The same eight magnitudes appear twice in the certificate's own header as corroboration
# (the deployed program's NVFP4 decode codebook, `llm.inkling-apu-pool64.loom:401`, which
# enumerates 2x them, and the descriptor-table dequant LUT at `:63947-63948`), and the
# in-repo probed decode `tools/c2/apu-ggu-lds-20261209/work/oracle.py:21` (`E2M1`) holds
# the same 16 values, so `E2M1_VALUES` here is not a new claim either.
#
# WHAT THE CERTIFICATE DOES NOT SAY. It certifies `code -> value`; it says nothing about
# which BYTE OF THE ARENA a code lives in. The layout is a property of the program and is
# read from it (`gen_inputs.kv_addressing`): a position record is
#   K half 528 B = 512 payload (1,024 nibbles, low nibble = the even element) + 8 e8m0
#                  + 8 pad        [scale_group_elements 128 -> one scale per 128-dim head row]
#   V half 576 B = 512 payload + 64 e8m0
#                  [16 values per scale byte; the 64 B x 16 positions of a page are that
#                   page's 1,024-channel V scale table]
# addressed as (pair = plane/2, slot) with %position_bytes 1,104 and %kv_gap 528, so a
# plane's own row is 552 B (528 for K, 576 for V) -- never 1,024 single-byte values, which
# is why the pre-existing `KVH x D` plane model could not represent it.

E2M1_WIDEN_LUT = (0x00, 0x30, 0x38, 0x3C, 0x40, 0x44, 0x48, 0x4C)
E2M1_TO_E4M3FN = tuple(E2M1_WIDEN_LUT[c & 0x7] | ((c & 0x8) << 4) for c in range(16))
E2M1_VALUES = np.array([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0,
                        -0.0, -0.5, -1.0, -1.5, -2.0, -3.0, -4.0, -6.0], np.float64)


def e2m1_widen_bytes(codes):
    """e2m1 codes (0..15) -> the certified e4m3fn bytes (the certificate's `widen`)."""
    c = np.asarray(codes, np.uint8).ravel()
    if c.size and not bool((c < 16).all()):
        raise SystemExit("oracle: REFUSE e2m1 code %r outside 0..15"
                         % int(c[c >= 16][0]))
    return np.asarray(E2M1_TO_E4M3FN, np.uint8)[c]


def e2m1_decode(codes):
    """e2m1 codes -> values, through the certified widening (no second value table)."""
    return gi.fp8_e4m3_decode(e2m1_widen_bytes(codes))


def fp4_unpack(payload):
    """Packed f4e2m1 payload bytes -> 2N values. Element 2i is the LOW nibble of byte i,
    element 2i+1 the HIGH nibble (`gen_f4e2m1_pair_storage.py:12` `little_endian_nibbles`,
    the same rule the probed decode in `apu-ggu-lds-20261209/work/oracle.py:232` uses)."""
    p = np.frombuffer(bytes(bytearray(np.asarray(payload, np.uint8).ravel())), np.uint8)
    codes = np.empty(p.size * 2, np.uint8)
    codes[0::2] = p & 0x0F
    codes[1::2] = (p >> 4) & 0x0F
    return e2m1_decode(codes)


def e8m0_to_float(b):
    """An e8m0 scale byte -> its value (2^(b-127)). `0xFF` is the fp8e4m3fn NaN and has
    no value, so it refuses rather than silently becoming 1.0 (the fp4q quantiser refuses
    it too: `tools/c2/apu-kv-fp4q-20261208/work/fp4_quant.py:40-43`)."""
    b = int(b)
    if b == 0xFF:
        raise SystemExit("oracle: REFUSE e8m0 scale byte 0xFF (NaN in fp8e4m3fn)")
    return float(np.float32(2.0) ** np.float32(b - 127))


def e8m0_for_scale(scale):
    """The e8m0 byte for a block: exponent = ceil(log2(|scale|)) (the fp4q rule,
    `fp4_quant.py:31-35` `e8m0_scale_bits_for_amax` -- round the exponent UP so no value
    in the block saturates), +127 bias, 127 for a zero block."""
    s = float(scale)
    if not np.isfinite(s):
        raise SystemExit("oracle: REFUSE non-finite scale %r" % s)
    if s <= 0.0:
        return 127
    exponent = int(np.ceil(np.log2(s)))
    if not -127 <= exponent <= 127:
        raise SystemExit("oracle: REFUSE e8m0 exponent %d outside [-127,127]" % exponent)
    return exponent + 127


def e2m1_nearest(x):
    """The e2m1 code whose value is nearest to `x` (ties to the even code) -- the encode
    direction. `x` must already be divided by the block's e8m0 scale, so |x| <= 6."""
    x = float(x)
    if not np.isfinite(x):
        raise SystemExit("oracle: REFUSE non-finite fp4 operand %r" % x)
    d = np.abs(E2M1_VALUES - x)
    best = float(d.min())
    cands = np.flatnonzero(d <= best + 1e-12)
    code = int(min(cands, key=lambda c: (c & 1, c))) if len(cands) > 1 else int(cands[0])
    return code


def fp4_group(values, group_elems):
    """One fp4 block -> (e2m1 codes, scale_byte, decoded values). `values` has exactly
    `group_elems` elements; the scale byte is chosen from the block's amax and then READ
    BACK, so the values returned are the ones the record actually stores."""
    v = np.asarray(values, np.float16).ravel()
    if v.size != int(group_elems):
        raise SystemExit("oracle: REFUSE block of %d values, the layout says %d"
                         % (v.size, group_elems))
    scale_byte = e8m0_for_scale(np.max(np.abs(v))) if v.size else 127
    scale = np.float32(e8m0_to_float(scale_byte))
    codes = np.asarray([e2m1_nearest(float(np.float32(x) / scale)) for x in v], np.uint8)
    stored = (E2M1_VALUES[codes]).astype(np.float32) * scale
    return codes, scale_byte, stored.astype(np.float16)


def fp4_encode_row(values, group_elems):
    """A K/V row (KVH x D values) -> (packed payload bytes, the row's e8m0 bytes, the
    values the record stores). `group_elems` values share one scale byte, so
    `len(values) % group_elems == 0` and the payload is `len(values) // 2` bytes."""
    v = np.asarray(values, np.float16).ravel()
    n, g = v.size, int(group_elems)
    if g <= 0 or n % g:
        raise SystemExit("oracle: REFUSE %d values not a multiple of group %d" % (n, g))
    codes, scales = [], []
    for i in range(n // g):
        c, s, _ = fp4_group(v[i * g:(i + 1) * g], g)
        codes.append(c)
        scales.append(s)
    codes = np.concatenate(codes) if codes else np.zeros(0, np.uint8)
    payload = codes[0::2] | (codes[1::2] << 4)
    return payload, np.asarray(scales, np.uint8)


def fp4_decode_row(payload, scale_bytes, group_elems):
    """The read side of `fp4_encode_row`: packed payload + the row's e8m0 bytes -> the
    scaled values, vectorised. THIS is the host decode the fp4f lane was missing."""
    v = fp4_unpack(payload)
    s = np.asarray(np.asarray(scale_bytes, np.uint8).ravel(), np.uint8)
    if int(s.size) * int(group_elems) != v.size:
        raise SystemExit("oracle: REFUSE payload %d values vs %d scale bytes x %d elems"
                         % (v.size, s.size, group_elems))
    scales = np.asarray([e8m0_to_float(b) for b in s], np.float32)
    return (v.astype(np.float32) * np.repeat(scales, int(group_elems))).astype(np.float16)


# ---------------------------------------------------- the fp4 record (1,104 bytes)
def fp4_record_bytes(k_values, v_values, addressing):
    """(record_bytes, k_values_stored, v_values_stored) for one position record.

    `addressing` is the program's own layout (`gen_inputs.kv_addressing` -- the shape
    comes from the program, never from a constant here). The K half's payload and scales
    are encoded from `k_values`, the V half's from `v_values`, and the two halves are
    placed at `plane.k.off` / `plane.v.off`; the `e2m1_nearest` quantisation means
    `k_values_stored` is what the record really holds (the fp8 carrier's round-trip
    residual is reported by `compare`, never assumed away).
    """
    ad = addressing
    k, v = ad["plane"]["k"], ad["plane"]["v"]
    kp, ks = fp4_encode_row(k_values, k["group"])
    vp, vs = fp4_encode_row(v_values, v["group"])
    if kp.size != k["payload"] or vp.size != v["payload"]:
        raise SystemExit("oracle: REFUSE payload sizes %d/%d, the layout says %d/%d"
                         % (kp.size, vp.size, k["payload"], v["payload"]))
    rec = np.zeros(ad["pos_bytes"], np.uint8)
    rec[k["off"]:k["off"] + k["payload"]] = kp
    rec[k["off"] + k["payload"]:k["off"] + k["bytes"]] = _padded(ks, k["bytes"] - k["payload"])
    rec[v["off"]:v["off"] + v["payload"]] = vp
    rec[v["off"] + v["payload"]:v["off"] + v["bytes"]] = _padded(vs, v["bytes"] - v["payload"])
    return rec, fp4_decode_row(kp, ks, k["group"]), fp4_decode_row(vp, vs, v["group"])


def _padded(scale_bytes, n):
    """The scale table as `n` bytes: the encoding's own bytes when it has exactly n, else
    zero-padded to n (the K half's alignment pad -- the layout's `k pad = 8`)."""
    s = np.asarray(scale_bytes, np.uint8).ravel()
    if s.size == n:
        return s
    if s.size > n:
        raise SystemExit("oracle: REFUSE %d scale bytes, the layout has room for %d"
                         % (s.size, n))
    return np.concatenate([s, np.zeros(n - s.size, np.uint8)])


def fp4_record_decode(record, addressing, plane=None):
    """(k_row, v_row) as the fp4 layout says, from one position record.

    With `plane` given, only that plane's half is decoded and returned as `(row, None)` --
    a caller that knows which plane it asked for must not pay for the other one.
    """
    ad = addressing
    r = np.frombuffer(bytes(bytearray(np.asarray(record, np.uint8).ravel())), np.uint8)
    if r.size != ad["pos_bytes"]:
        raise SystemExit("oracle: REFUSE record %d B, the layout says %d"
                         % (r.size, ad["pos_bytes"]))

    def half(name):
        h = ad["plane"][name]
        return fp4_decode_row(r[h["off"]:h["off"] + h["payload"]],
                              r[h["off"] + h["payload"]:h["off"] + h["payload"] + h["scale"]],
                              h["group"])

    if plane is None:
        return half("k"), half("v")
    name = plane if isinstance(plane, str) else ("k" if int(plane) % 2 == 0 else "v")
    if name not in ("k", "v"):
        raise SystemExit("oracle: REFUSE plane %r (want 'k', 'v' or a plane number)" % (plane,))
    return half(name), None


def random_record(rng, addressing):
    """A random but VALID position record (the fp4 sibling of the fp8 path's
    `randint(0,255)` planes): random payload nibbles and random e8m0 scale bytes drawn
    from 120..135, because `0xFF` has no value (see `e8m0_to_float`) and a fixture that
    cannot be decoded would turn a scoring run into a refusal."""
    k, v = addressing["plane"]["k"], addressing["plane"]["v"]
    rec = np.zeros(addressing["pos_bytes"], np.uint8)
    for h in (k, v):
        rec[h["off"]:h["off"] + h["payload"]] = rng.integers(0, 256, h["payload"],
                                                             dtype=np.uint8)
        rec[h["off"] + h["payload"]:h["off"] + h["bytes"]] = \
            rng.integers(120, 136, h["bytes"] - h["payload"], dtype=np.uint8)
    return rec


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


# The ts2 kernel's own f32 score constants (the program's literals, both arms):
SCALE32 = np.float32("0.08838834764831843")    # ts2 %scale (1/sqrt(128) in f32)
LN232 = np.float32("0.6931471805599453")       # far %ln2_f
TAU_F = 8.0                                    # far %tau_f (lazy-ratchet, log2 units)


def far_staged_part(q_far_f16, k_rows, v_rows):
    """The far kernel's staged outputs (far_m, far_l, out) as f32, for one (t, qh).

    The port of the far kernel's own arithmetic (far_reference's contract, plus the
    f32 staging the program stores and ts2 reads back):
      q_far_f16  (D,) the pre-scaled f16 q = f16(f32(q) * f32(0.12751743082459868))
      k_rows/v_rows  (F, D) f16 values, the far keys in key order
      s2      = f16 wmma dot (f32 accum; the accumulation ORDER is not emulated --
                the documented device-rounding class)
      m       = lazy ratchet: 32-key tiles, m0 = -3e38, m <- max(m, tmax) only when
                tmax > m + 8.0 (log2 units) -- %tau_f hysteresis
      p_i     = exp2(s2_i - m);  l = sum p_i;  o = f16(p_i) @ v_i  (the PV mma sees
                the f16 P; far_l sums the p before that truncation)
      staged  = the f32 the far kernel writes: far_m = f32(f32(m) * f32(ln2)),
                far_l = f32(l), out = f32(o)
    """
    s2 = k_rows @ q_far_f16                                      # (F,) f64
    m = NEG_BIG
    for kt in range(0, s2.size, 32):
        tmax = float(s2[kt:kt + 32].max())
        if tmax > m + TAU_F:
            m = max(m, tmax)
    e = np.exp2(s2 - m)
    far_m = float(np.float32(float(np.float32(m)) * LN232))
    far_l = float(np.float32(e.sum()))
    o = (e.astype(np.float16).astype(np.float64) @ v_rows)
    return far_m, far_l, np.float32(o).astype(np.float64)


def att_reference(q, r, rb, sinks, gate, k_f16, v_f16, t, pos, page_map=None,
                  far_end=None):
    """ts2's expected `out`: the STAGED PIPELINE quantity (rev 4).

    ts2 does not score the far keys: it merges the far kernel's staged f32 outputs
    (far_m/far_l/out) with the keys it scores itself. Per (token t, head h),
    kv = h // 3, F = far_end[t], p = pos[t] (the fixture's absolute positions,
    info col 1). The window (%inwin, kpos >= p_q - 1023) is LIFTED in the recorded
    runs: the launch passes sliding = 0 (gen_inputs.py:1015), so %winok = %inwin OR
    %ns is all-true and no key is masked. The window's only surviving effect is the
    BIAS ROW GUARD: an rb row is loaded only for 0 <= dist < 1024, the else branch
    yields the zero row (ts2 IR: %rb_in / %zero16h) -- keys with dist >= 1024 are
    scored WITHOUT bias, not excluded. So:

      far leg   (F > 0 only; the kernel's %has_far_init = far_pos > 0)
                rows [0, F) through the page map; far_staged_part(q, k, v) above.
      ts2 leg   keys [F, p] inclusive of p's own key (%causal kpos <= qp, self in):
                st = f32( f16wmma(f16(q), k) * f32(0.08838834764831843)
                          + f32( bias ) )
                bias = f16wmma(f16(rel_bias[dist]), f16(r)) for 0 <= dist <= 1023,
                0 otherwise (the row guard above), dist = p - kpos.
                Every key in [F, p] participates; nothing is -3e38-masked in the
                sliding = 0 runs.
      merge     mi = max(far_m, sink, max st)   (no far: max(sink, max st))
                l  = far_l*exp(far_m-mi) + exp(sink-mi) + sum exp(st_i-mi)
                o  = out*exp(far_m-mi) + sum f16(exp(st_i-mi)) * v_i
      epilogue  out = (o / l) * sigmoid(gate)         (%inv_l divf, logisticf)

    NOTE (sliding = 1 runs, not in this campaign): with sliding = 1 and pos >= 1024
    the window IS active: keys kpos < p - 1023 are -3e38-masked out of the softmax
    and the tile loop starts at p - 1023. att_reference as written scores the
    sliding = 0 contract and would be wrong for such a run; extending it requires
    the sliding flag per token, which the recorded fixtures do not carry.

    far_end: (t,) int, the per-token far key count the far kernel staged
    (run_F_model's answer; far_zero's 0 / the -1 poison both mean F = 0). REQUIRED:
    the quantity is undefined without the staged far part, and a caller that omitted
    it would silently get the rev-2 all-keys softmax -- a different quantity -- so
    that is refused, not degraded.

    The not-emulated device roundings are the documented set (oracle.py header):
    the f32 wmma accumulation ORDER (the dots are taken exact in f64 over the f16
    values), the afn exp/exp2/div/logistic roundings (taken in f64), and the f32
    ratchet state. Everything else -- the two f16 q roundings, the f32 post-scale
    and bias add, the f16 r/rel_bias bias mma, the f16-P PV mma, the f32 staging --
    is the kernels' own arithmetic, so a correct device run matches this reference
    to the documented class, at any score magnitude.

    `pos` are the fixture's absolute positions (info col 1); rev 1 used arange(t)
    and so scored the wrong mask and the wrong bias distances. page_map (optional)
    maps a key position's page to its arena rows -- REPORT3 passes the fixture's map
    (identity keeps REPORT2's rows bit-identical; the boundary map moves them and
    the reference must follow)."""
    if far_end is None:
        raise SystemExit("oracle: REFUSE att_reference without far_end (ts2's out is "
                         "defined only against the staged far part; the rev-2 all-keys "
                         "softmax is att_reference_rev2_allkeys, for delta reporting)")
    F_arr = np.asarray(far_end, np.int64)
    if F_arr.ndim == 0:
        F_arr = np.full(t, int(F_arr), np.int64)
    F_arr = F_arr.reshape(-1)
    if F_arr.size != t:
        raise SystemExit("oracle: REFUSE far_end of %d entries for %d tokens"
                         % (F_arr.size, t))
    ctx = k_f16.shape[0]
    qd = q.reshape(t, QH, D).astype(np.float16).astype(np.float64)
    # the far leg's q: f32 pre-scale, THEN the f16 round-trip (the program's order)
    qd_f = (q.reshape(t, QH, D).astype(np.float32)
            * np.float32(LOG2E_OVER_SQRT128)).astype(np.float16).astype(np.float64)
    rd16 = r.reshape(t, QH, 16).astype(np.float16).astype(np.float64)
    sk = sinks.reshape(t, QH).astype(np.float64)
    gd = gate.reshape(t, QH, D).astype(np.float64)
    kk = k_f16.reshape(ctx, KVH, D).astype(np.float64)
    vv = v_f16.reshape(ctx, KVH, D).astype(np.float64)
    rb16 = np.asarray(rb).reshape(1024, 16).astype(np.float16).astype(np.float64)
    if rb16.shape[0] < 1024:
        raise SystemExit("oracle: REFUSE rel_bias of %d rows, the table is 1024 x 16"
                         % rb16.shape[0])
    if page_map is not None:
        rows_of = lambda kp: int(page_map[kp // 16]) * 16 + kp % 16   # noqa: E731
    else:
        rows_of = lambda kp: kp                                            # noqa: E731
    out = np.zeros((t, QH, D), np.float64)
    p = np.asarray(pos).reshape(t, 1).astype(np.int64)
    for h in range(QH):
        kv = h // 3
        for tok in range(t):
            Ft = int(max(0, F_arr[tok]))
            pt = int(p[tok, 0])
            if Ft > 0 and (Ft % 32 or Ft > pt):
                raise SystemExit("oracle: REFUSE far_end %d for token %d (pos %d): the "
                                 "far key count must be a positive 32-multiple <= pos"
                                 % (int(F_arr[tok]), tok, pt))
            # ---- far leg: the far kernel's staged (f32) part
            if Ft > 0:
                far_rows = np.array([rows_of(int(x)) for x in range(Ft)])
                if far_rows.max() >= ctx:
                    raise SystemExit("oracle: REFUSE far key row %d >= ctx %d"
                                     % (int(far_rows.max()), ctx))
                far_m_st, far_l_st, o_st = far_staged_part(
                    qd_f[tok, h], kk[far_rows, kv], vv[far_rows, kv])
            # ---- ts2 leg: keys [Ft, pt] inclusive (self key in; sliding = 0, so
            # no window mask: every key in the tile domain is valid)
            jc = np.arange(Ft, pt + 1)
            krows = np.array([rows_of(int(x)) for x in jc])
            if krows.max() >= ctx:
                raise SystemExit("oracle: REFUSE key row %d >= ctx %d for token %d"
                                 % (int(krows.max()), ctx, tok))
            dot = kk[krows, kv] @ qd[tok, h]                       # (n,) f64 over f16
            st32 = dot.astype(np.float32) * SCALE32                # f32 post-scale
            dist = pt - jc
            bias_ok = (jc <= pt) & (dist <= 1023)                  # the bias row guard
            if bias_ok.any():
                # the Toeplitz bias: f16 wmma dot (f16(rel_bias[dist]), f16(r)),
                # added in f32 after the post-scale (the program's sc_rb); the
                # row guard yields the ZERO row for dist >= 1024, so those keys
                # are scored without bias, not excluded
                bias = rb16[dist[bias_ok]] @ rd16[tok, h]          # f64 over f16
                st32 = st32.copy()
                st32[bias_ok] = st32[bias_ok] + bias.astype(np.float32)
            st = st32.astype(np.float64)
            m_ts2 = float(st.max())
            # ---- merge (shift-invariant: the final mi subsumes the tile rescales)
            mi = max((far_m_st if Ft > 0 else NEG_BIG), float(sk[tok, h]), m_ts2)
            e_ts2 = np.exp(st - mi)
            l = np.exp(float(sk[tok, h]) - mi) + float(e_ts2.sum())
            o = e_ts2.astype(np.float16).astype(np.float64) @ vv[krows, kv]
            if Ft > 0:
                a = float(np.exp(far_m_st - mi))
                l = far_l_st * a + l
                o = np.asarray(o_st, np.float64) * a + o
            out[tok, h] = (o / l) * (1.0 / (1.0 + np.exp(-gd[tok, h])))
    return out.astype(np.float32)


def att_reference_rev2_allkeys(q, r, rb, sinks, gate, k_f16, v_f16, t, pos, page_map=None):
    """The rev-2/3 att_reference, kept for DELTA REPORTING ONLY -- do not score with
    it. One f64 natural-domain softmax over every key in [0, pos_t), every key scored
    f16(q) @ f16(k) * (1/sqrt(128)): it scores the far keys through a different f16
    rounding path than the far kernel uses (f16(q) vs f16(q*log2e/sqrt128), natural
    vs log2 domain), which is the 156.16 fp4v ts2.out residual (rev 4 header)."""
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

    # far_end is needed by both the far stage (its own output) and the ts2 stage
    # (the staged far part it merges), so compute it once whenever either is asked.
    if "far" in kinds or "ts2" in kinds:
        far_end_exp, covered = run_F_model(info, tiles, t)
        if not chained:
            far_end_exp = np.where(covered, far_end_exp, -1).astype(np.int32)

    if "far" in kinds:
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
                                page_map=page_map, far_end=far_end_exp)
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


def writer_reference(k_in, v_in, info, origins, sh, pos_bytes=1024, addressing=None,
                     value_model=None):
    """What g_ink_kv_prep_store must have stored: {(plane, slot): row_bytes}.

    The port of arm_f_small.llm:23348-23400, in the kernel's own f32 terms:
      live   = info[tok, 2] != 0
      slot   = physical*16 + pos%16,  physical = page_map[pos//16]   (g_kv_offset8)
      k_row  = e4m3( k0 * min(qk_thr/(sqrt(sum k0^2) + eps), 1) )    per kv head
      v_row  = e4m3( v0 * rsqrt(sum v0^2 / 128 + eps) )
    stored at plane 2*layer (K) and 2*layer+1 (V), 1024 B rows (8 heads x 128 dims) --
    and WHERE those rows go, plus how many bytes a plane's row is, is `carrier_row_for`
    (the fp8 program stores the rows as the plane rows; the retyped fp4 program stores
    the same fp8 values through the record layout, which is where the mixed-element
    defect is named). With `value_model="fp4_record"` (the fp4 value path) the kernel
    quantizes the f16 values to e2m1 + an e8m0 scale byte per the layout: the rows are
    the two halves of one `fp4_record_bytes` record (528 B K / 576 B V), and the
    reference IS the record, because that is what the kernel stores.
    The dot/reduce accumulation order inside the device (per-lane dot4 + subgroup tree)
    is not reproducible bit-exactly on the host; the f32 residual is ~1e-7 relative and
    the quantisation absorbs it except at rounding boundaries -- the byte counts in the
    run record say how many, they are reported, not assumed zero."""
    t = sh["tokens"]
    pool, layer = sh["pool"], sh["layer"]
    blocks = sh["blocks"]
    ad = addressing if addressing is not None else gi.addressing_of(sh=sh)
    if value_model == "fp4_record" and ad["model"] != "pair_record":
        raise SystemExit("oracle: REFUSE value_model fp4_record on a %s arena"
                         % ad["model"])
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
        kvals = (k0 * kf[:, None]).astype(np.float16)
        vtot = np.sum(v0 * v0, dtype=np.float32, axis=1)          # (KVH,)
        vvr = (vtot.astype(np.float32) * W_INV_D) + W_EPS
        vir = np.float32(1.0) / np.sqrt(vvr.astype(np.float32), dtype=np.float32)
        vvals = (v0 * vir[:, None]).astype(np.float16)
        if value_model == "fp4_record":
            rec, _, _ = fp4_record_bytes(kvals, vvals, ad)
            hk, hv = ad["plane"]["k"], ad["plane"]["v"]
            overlay[(2 * layer, slot)] = rec[hk["off"]:hk["off"] + hk["bytes"]]
            overlay[(2 * layer + 1, slot)] = rec[hv["off"]:hv["off"] + hv["bytes"]]
            continue
        k8 = gi.fp8_e4m3_encode_rne(kvals.astype(np.float32))
        v8 = gi.fp8_e4m3_encode_rne(vvals.astype(np.float32))
        overlay[(2 * layer, slot)] = carrier_row_for(k8, "k", sh, ad)
        overlay[(2 * layer + 1, slot)] = carrier_row_for(v8, "v", sh, ad)
    return overlay


def half(ad, which):
    """One half of a position record, named either way: 'k'/'v' or a plane number (even
    planes are K, odd are V). A plane-major arena is described by the same table -- every
    plane is its own row at off 0, `bytes` = pos_bytes -- which is what
    `gen_inputs.kv_addressing` builds for the fp8/f16 programs, so both models have one
    accessor and neither branch in this file re-derives a row size."""
    if isinstance(which, str):
        key = which.lower()
        if key not in ("k", "v"):
            raise SystemExit("oracle: REFUSE half %r (want 'k', 'v' or a plane number)"
                             % which)
        return ad["plane"][key]
    return ad["plane"]["k" if int(which) % 2 == 0 else "v"]


def plane_of(ad, plane):
    """The half a plane number addresses -- `half` spelled the way `plane_addr` reads."""
    return half(ad, plane)


def plane_addr(ad, plane, slot):
    """The byte offset of one (plane, slot) row, from the program's own addresser:
      plane_major  (plane * pool + slot) * row_bytes          (the pre-fp4f rule, unchanged)
      pair_record  (plane // 2 * pool + slot) * pos_bytes + half_off
    which is verbatim `@g_kv_offset8`'s `%pair = index.div %plane, %c2` then
    `%pair_slot = index.madd %pair, %pool, %slot`, `%bytes = index.scale %pair_slot,
    %position_bytes` (+ `%kv_gap` for the V half)."""
    if ad["model"] == "plane_major":
        return (int(plane) * ad["pool"] + int(slot)) * ad["row_bytes"]
    return ((int(plane) // 2) * ad["pool"] + int(slot)) * ad["pos_bytes"] \
        + plane_of(ad, plane)["off"]


def carrier_row_for(fp8_row, plane, sh, addressing=None):
    """The bytes the store puts at one plane's address, from the fp8-encoded row.

    plane_major (any fp8/f16 program, the reference at c8ab834b): the row IS the fp8
    encoding and is `row_bytes` long -- byte-for-byte the pre-fp4f behaviour.

    pair_record (the fp4 programs): the retyped store writes the SAME fp8 carrier through
    a `view<8x32x4 x i8>` (1,024 B) at the fp4 plane address, because one view cannot
    carry an fp4 payload and an e8m0 scale table at once -- the `both`-plane sites the
    fp4b patcher defers. The layout's own bytes for that row are `fp4_record_bytes(...)`;
    `arena_views` reports both answers instead of picking one silently.
    """
    row = np.asarray(fp8_row, np.uint8).ravel()
    ad = addressing if addressing is not None else gi.addressing_of(sh=sh)
    h = plane_of(ad, plane)
    if ad["model"] == "plane_major" and row.size != h["bytes"]:
        raise SystemExit("oracle: REFUSE plane row %d B, the addressing says %d"
                         % (row.size, h["bytes"]))
    if ad["model"] == "pair_record" and row.size > h["carrier"]:
        raise SystemExit("oracle: REFUSE carrier row %d B > the program's widest view %d B"
                         % (row.size, h["carrier"]))
    return row                                   # what the program actually stores


def arena_views(arena_raw, pool, layer, sh, addressing=None):
    """Every host answer for one layer's K/V, keyed by the model that produced it.

    The fp4f retype leaves an fp8 carrier sitting on fp4 addresses, so "what does this
    arena hold" has two answers and a scored run must say which one it scored: `carrier`
    is what the reader kernels load (their element type is what `reader_planes` decodes),
    `fp4_record` is what the layout says those bytes mean. Only the first feeds the
    attention references; the second is reported so the mixed-element cost is measured.
    """
    ad = addressing if addressing is not None else gi.addressing_of(sh=sh)
    raw = (np.frombuffer(bytes(arena_raw), np.uint8)
           if isinstance(arena_raw, (bytes, bytearray, memoryview))
           else np.asarray(arena_raw, np.uint8)).reshape(-1)
    if ad["model"] == "plane_major":
        k, v = reader_planes(raw, pool, layer, ad["row_bytes"], ad["element"])
        return {"carrier": {"k": k, "v": v}}
    return {"fp4_record": {"k": _half_decode(raw, ad, 2 * int(layer)),
                           "v": _half_decode(raw, ad, 2 * int(layer) + 1)},
            "carrier": {"k": _carrier_half(raw, ad, 2 * int(layer), ad["element"]),
                        "v": _carrier_half(raw, ad, 2 * int(layer) + 1, ad["element"])}}


def _carrier_half(raw, ad, plane, elem, carrier=None):
    """One plane as (pool, KVH, D) read through the program's widest view (the carrier):
    the bytes the store wrote, decoded with the element type that view names. The width
    is `half.carrier` -- the addressing's own number (pos_bytes for plane_major, the
    1,024 B fp8 carrier for a pair-record plane) -- unless the caller passes one."""
    h = half(ad, plane)
    width = int(carrier) if carrier is not None else int(h["carrier"])
    out = np.empty((ad["pool"], KVH, D), np.float16)
    for slot in range(ad["pool"]):
        base = plane_addr(ad, plane, slot)
        if base + width > raw.size:
            raise SystemExit("oracle: REFUSE arena %d B short of the carrier at %d (%d)"
                             % (raw.size, base, width))
        if elem in ("i8", "f8E4M3"):
            if width != KVH * D:
                raise SystemExit("oracle: REFUSE a %d-byte fp8 carrier, a plane holds "
                                 "KVH x D = %d values" % (width, KVH * D))
            out[slot] = gi.fp8_e4m3_decode(raw[base:base + width]).reshape(KVH, D)
        elif elem == "f16":
            out[slot] = np.frombuffer(raw[base:base + width].tobytes(),
                                      np.float16).reshape(KVH, D)
        else:
            raise SystemExit("oracle: REFUSE carrier element %r" % elem)
    return out


def _half_decode(raw, ad, plane):
    """(pool, KVH, D) for one plane, every slot's half decoded through the fp4 layout --
    the payload + scale table the layout puts there, not the kernel's widest view. For an
    fp4 plane the two answers are 512 B of payload (1,024 elements) and a 1,024 B fp8
    carrier at the same address, and which one a kernel touches is the mixed-element
    question `arena_views` reports, not something this function may guess."""
    h = plane_of(ad, plane)
    out = np.empty((ad["pool"], KVH, D), np.float16)
    for slot in range(ad["pool"]):
        base = plane_addr(ad, plane, slot)
        if base + h["bytes"] > raw.size:
            raise SystemExit("oracle: REFUSE arena %d B short of the half at %d"
                             % (raw.size, base))
        out[slot] = fp4_decode_row(raw[base:base + h["payload"]],
                                   raw[base + h["payload"]:base + h["payload"] + h["scale"]],
                                   h["group"]).reshape(KVH, D)
    return out

def expected_arena(base, overlay, pool, pos_bytes, addressing=None):
    """The full arena the writer must have left: the fixture base with the overlay placed.

    `addressing` is the program's arena addressing (`gen_inputs.kv_addressing`); when the
    caller has it it is authoritative, otherwise the legacy plane-major rule
    ((plane * pool + slot) * pos_bytes) is used, which is what every pre-fp4 program's
    addresser computes. A row is written at its own length, not at pos_bytes: for the
    pair-record layout a plane's carrier (1,024 B) is longer than its half of the record
    (528 B K / 576 B V), so the two are not the same number and only the row length is
    right for both models. Entries are applied in ascending offset order so a later
    write's bytes win over an earlier one's -- which for the pair layout reproduces
    exactly the byte the hardware leaves (the V store is the second of the kernel's two
    stores, and a neighbouring slot's K store overwrites the spill)."""
    ad = addressing if addressing is not None else gi.addressing_of(pos_bytes=pos_bytes,
                                                                      pool=pool)
    out = np.array(base, np.uint8).reshape(-1)
    rows = {}
    for (plane, slot), row in overlay.items():
        rows[plane_addr(ad, plane, slot)] = np.asarray(row, np.uint8).ravel()
    for off in sorted(rows):
        row = rows[off]
        if off + row.size > out.size:
            raise SystemExit("oracle: REFUSE row at %d + %d B past arena end %d"
                             % (off, row.size, out.size))
        out[off:off + row.size] = row
    return out


def half_row_decode(row, plane, addressing):
    """The values one plane's record half holds: the payload nibbles decoded through
    the layout's scale table -- what a value-path reader (deq16 + e8m0) sees at that
    half. The K row is 528 B (512 payload + 8 scale + 8 pad); the V row 576 B
    (512 payload + 64 scale); only the layout's named bytes are read."""
    ad = addressing
    h = plane_of(ad, plane)
    r = np.asarray(row, np.uint8).ravel()
    if r.size != h["bytes"]:
        raise SystemExit("oracle: REFUSE half row %d B, the layout says %d"
                         % (r.size, h["bytes"]))
    return fp4_decode_row(r[:h["payload"]],
                          r[h["payload"]:h["payload"] + h["scale"]],
                          h["group"]).reshape(KVH, D)


def reader_planes(arena_raw, pool, layer, pos_bytes, elem, addressing=None,
                  value_model=None):
    """(k, v) as the READER views them: the bytes the reader kernel at `layer` loads,
    decoded with `elem` -- the element type the program's own views name (f8E4M3 for the
    fp8 and fp4f kernels, f16 for the f16 variant; an `i8` carrier decodes as the e4m3
    pattern the program's own `vector.bitcast vector<4xf8E4M3> to vector<4xi8>` declares).

    For a pair-record (fp4) arena the row comes from `plane_addr` and its width from the
    addressing, and the answer is the `carrier` view (`_carrier_half`) -- what the kernel
    actually loads -- while the layout's own reading of those same bytes lives in
    `arena_views()['fp4_record']`. With `value_model="fp4_record"` the reader kernels
    decode the record halves themselves (deq16 + e8m0), so that layout reading is what
    the kernel loads and it is the answer returned. The `else` branch keeps the pre-fp4f
    plane arithmetic ((2*layer+1) planes of pos_bytes) byte-for-byte."""
    if isinstance(arena_raw, (bytes, bytearray, memoryview)):
        raw = np.frombuffer(bytes(arena_raw), np.uint8)
    else:
        raw = np.asarray(arena_raw, np.uint8)
    raw = raw.reshape(-1)
    ad = addressing if addressing is not None else gi.addressing_of(pos_bytes=pos_bytes,
                                                                      pool=pool)
    if ad["model"] == "pair_record":
        if value_model == "fp4_record":
            return (_half_decode(raw, ad, 2 * int(layer)),
                    _half_decode(raw, ad, 2 * int(layer) + 1))
        return (_carrier_half(raw, ad, 2 * int(layer), elem),
                _carrier_half(raw, ad, 2 * int(layer) + 1, elem))
    need = (2 * int(layer) + 2) * int(pool) * int(pos_bytes)
    if raw.size < need:
        raise SystemExit("oracle: REFUSE arena %d bytes < reader's %d" % (raw.size, need))
    if elem == "f8E4M3":
        k = gi.fp8_e4m3_decode(raw[2 * int(layer) * int(pool) * int(pos_bytes):
                                    (2 * int(layer) + 1) * int(pool) * int(pos_bytes)])
        v = gi.fp8_e4m3_decode(raw[(2 * int(layer) + 1) * int(pool) * int(pos_bytes):
                                    (2 * int(layer) + 2) * int(pool) * int(pos_bytes)])
    elif elem == "f16":
        k = np.frombuffer(raw[2 * int(layer) * int(pool) * int(pos_bytes):
                              (2 * int(layer) + 1) * int(pool) * int(pos_bytes)].tobytes(),
                          np.float16)
        v = np.frombuffer(raw[(2 * int(layer) + 1) * int(pool) * int(pos_bytes):
                              (2 * int(layer) + 2) * int(pool) * int(pos_bytes)].tobytes(),
                          np.float16)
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
