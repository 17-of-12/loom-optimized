#!/usr/bin/env python3
"""attn_oracle.py -- the split/combine mathematics of the APU attention pair,
written a second time from the kernel bodies, and the single-shot reference
the composition must equal.

Both kernels are modelled from `llm.loom` (c8ab834b..., the deployed APU
program; line numbers are that file's, cross-checked against
lean-kernel:docs/51-DEPLOYED-KERNEL-INDEX-APU.md):

  dense  g_ink_attn_split  (44365-44560) reads the fp8 KV arena through
         g_kv_offset8 at 1,024 B per (plane, slot).
  swa    g_ink_attn_split_swa (42873-42988) reads the GDN ring, f16, 2,048 B
         per ring position, slot = kp % 1040 -- AGENTS trap 49: a different
         memory region, reached by a different addresser.
  both  g_ink_attn_combine (44561-44705) consumes pm/pl/po and writes the
         Q8-quantised decode tensor (int8 groups + (scale, group-sum) pairs).

Arithmetic classes, stated per step (the report repeats this table):

  step                    device                     oracle here
  ----------------------  -------------------------  -----------------------
  key/value decode        f8E4M3/f16 -> f32 (exact)  exact (table / np.float16)
  q scale by 1/sqrt(128)  f32 mul                    exact rational
  q.k over 128 dims       f32 dot (reassoc|contract) EXACT rational sum
  rel_bias dot over 16    f32 dot                    EXACT rational sum
  score                   f32 (3 roundings)          one rounding of the
                                                     exact real number
  exp                     expf (afn) on f32          math.exp on f64
  running max / sum       f32, order = key order     f64 from the f32 scores
  combine                 f32 fma chain              f64
  Q8 quantise             f32 divide + round         f32 divide + rint

So the *scores* are exact, and everything downstream of a score is f64
recomputed from the f32 rounding of that exact score. The device's own score
is one particular f32 arithmetic of the same real number; the residual of that
arithmetic is measured by the SPLIT_MAX step, not assumed.
"""
import math
from fractions import Fraction

import numpy as np

# ------------------------------------------------------------------ constants
# g_ink_attn_split: %scale = 0.08838834764831843 : f32  (= 1/sqrt(128) as f32)
SCALE = float(np.float32(0.08838834764831843))
NEG_INF = float(np.float32(-3.40282347e38))   # %neg_inf in both kernels
C_S = 64          # %cS   -- splits per (token, kv head)
C_EXT = 1024      # %cEXT -- relative-position extent
C_WIN1 = 1023     # %cWIN1
C_RING = 1040     # %cRING (swa)
POS_BYTES_FP8 = 1024      # g_kv_offset8
RING_ELEMS = 1040         # view<1040x8x32x4xf16>
RING_PLANE_BYTES = RING_ELEMS * 8 * 32 * 4 * 2   # 2,129,920
HEAD_DIM = 128
N_QH = 24
N_KH = 8


# ------------------------------------------------------------------ fp8 e4m3
def _f8_table():
    """256 e4m3 (E4M3FN: no inf, 0x7F/0xFF = NaN) -> f32, as the device's
    `vector.extf f8E4M3 to f32` decodes them (finite range saturates at 448)."""
    t = np.zeros(256, dtype=np.float64)
    for b in range(256):
        s = -1.0 if b & 0x80 else 1.0
        e = (b >> 3) & 0xF
        m = b & 0x7
        if e == 0xF and m == 0x7:
            t[b] = float("nan")
        elif e == 0:
            t[b] = s * m * 2.0 ** -9
        else:
            t[b] = s * (1.0 + m / 8.0) * 2.0 ** (e - 7)
    return t


F8 = _f8_table()


def f32(x):
    return float(np.float32(x))


# ------------------------------------------------------------------ addressing
def kv_offset8(page_map, row, position, blocks, plane, pool):
    """g_kv_offset8 in exact integer algebra (llm.loom:37-65)."""
    phys = int(page_map[position // 16])
    slot = phys * 16 + position % 16
    return (plane * pool + slot) * POS_BYTES_FP8


def gdn_at_fork(start32, fork):
    """g_gdn_slots: at_fork = (start == fork); reader = read if at_fork else write."""
    return int(start32) == int(fork)


# ------------------------------------------------------------------ partition
def plan_from(nk_min, nk_all, s_eff_cap=C_S, transpose_stride=False):
    """The split partition from (nk_min, nk_all).

    For the t==1 kernels nk_min == nk_all == n_keys. For the 4-token span
    kernels s_eff comes from the FIRST token's n_keys ("%nk_min") and the chunk
    length from the span's last position ("%n_keys = pos_last - wlo_0 + 1"),
    and every token is then masked to its own range inside the loop.
    """
    s_eff = min((nk_min + 7) // 8, s_eff_cap)
    chunk = (nk_all + s_eff - 1) // s_eff
    out = []
    for sp in range(s_eff):
        st = min(sp if transpose_stride else sp * chunk, nk_all)
        en = min(st + chunk, nk_all)
        out.append((st, en))
    return s_eff, chunk, out


def split_plan(n_keys, s_eff_cap=C_S, transpose_stride=False):
    """(s_eff, chunk, [(st, en)]) -- the split partition, both kernels.

        %s_need = (n_keys + 7) / 8 ;  %s_eff = min(s_need, 64)
        %chunk  = (n_keys + s_eff - 1) / s_eff
        st = min(sp*chunk, n_keys) ; en = min(st + chunk, n_keys)

    `transpose_stride` is the SECOND negative control: the start index is
    computed with the stride and the split id transposed -- st = min(sp, ...)
    instead of st = min(sp*chunk, ...). s_eff and chunk stay right, so the
    partition still covers at most n_keys keys per split, but the windows
    overlap instead of tiling: the wrong-stride class of bug.
    """
    return plan_from(n_keys, n_keys, s_eff_cap, transpose_stride)


class Row:
    """Everything one (token, query head) sees: the exact scores per key
    position (as f32) and the V vector per key position.

    `w_low`/`pos` are this token's own valid key range. `base` is where the
    split plan's offsets are measured from, and it is not always w_low: the
    4-token span kernels (`g_ink_attn_split_swa_span`, `..._span`) compute one
    partition from the span's first token and mask every other token with
    `wlo_j <= kp <= pos_j` inside the loop.
    """

    def __init__(self, w_low, pos, s32, v128, base=None):
        self.w_low = w_low
        self.pos = pos
        self.s32 = s32        # f32 score for key kp = w_low + j
        self.v128 = v128      # f32 V per key
        self.base = w_low if base is None else base

    def n_keys(self):
        return len(self.s32)


# ------------------------------------------------------------------ scores
def f32_parts(x):
    """x (a python float that is exactly an f32) -> (M, e) with x = M * 2**e,
    M an integer, exactly."""
    bits = np.float32(x).view(np.uint32) if hasattr(np.float32(x), "view") else None
    bits = int(np.array([x], dtype=np.float32).view(np.uint32)[0])
    sign = -1 if bits >> 31 else 1
    exp = (bits >> 23) & 0xFF
    man = bits & 0x7FFFFF
    if exp == 0:
        return sign * man, -149
    return sign * (man | (1 << 23)), exp - 127 - 23


def exact_dot_f32(a, b):
    """sum(a_i*b_i) as an exact Fraction; a_i, b_i are f32 values, so each
    product is exact in integers and the sum is exact in a big integer."""
    prods = []
    for x, y in zip(a, b):
        if x == 0.0 or y == 0.0:
            continue
        mx, ex = f32_parts(float(x))
        my, ey = f32_parts(float(y))
        prods.append((mx * my, ex + ey))
    if not prods:
        return Fraction(0)
    emin = min(e for _, e in prods)
    tot = 0
    for m, e in prods:
        tot += m << (e - emin)
    if emin >= 0:
        return Fraction(tot << emin)
    return Fraction(tot, 1 << -emin)


def frac_to_f32(fr):
    """Correctly round a Fraction to the nearest f32 (checked, one step)."""
    v = float(fr)                    # int/int true division: correctly rounded
    c = np.float32(v)
    if math.isinf(c) or math.isnan(c):
        return float(c)
    if Fraction(float(c)) == fr:
        return float(c)
    lo = np.nextafter(c, np.float32(-np.inf))
    hi = np.nextafter(c, np.float32(np.inf))
    cands = sorted((abs(Fraction(float(x)) - fr), float(x)) for x in (lo, c, hi))
    return cands[0][1]


def score_fraction(q128, k128, r16, bias16):
    """s = sum_d q4[d]*k[d] + (bias16 is not None ? sum_j r[j]*bias[j] : 0),
    q4 = f32(q * SCALE) -- the kernel's %q4, exactly."""
    q4 = [f32(x * SCALE) for x in q128]
    fr = exact_dot_f32(q4, k128)
    if bias16 is not None:
        fr += exact_dot_f32(r16, bias16)
    return fr


def score_to_f32(q128, k128, r16, bias16):
    """The exact score, correctly rounded once to f32.

    The device is not this: it rounds the 128-term dot to f32, rounds the
    16-term dot to f32 and adds them in f32 -- three roundings. The oracle's
    single rounding of the exact real number is the reference; the device's
    extra roundings are part of the residual the SPLIT_MAX step measures.
    """
    return frac_to_f32(score_fraction(q128, k128, r16, bias16))


# ------------------------------------------------------------------ split
def split_reference(rows, drop_max_rescale=False, transpose_stride=False,
                    round_partials=True, plans=None):
    """The split kernel's (m, l, o) per (token, head, split), recomputed.

    Returns pm[t][hd][sp], pl[t][hd][sp], po[t][hd][sp][dim] as nested lists.

    `drop_max_rescale` is the FIRST negative control: the online-softmax
    rescale `l *= exp(m_old-m_new); acc *= exp(m_old-m_new)` is dropped, so a
    split reports the sum of its own exp(s - m_final) without carrying the
    earlier keys through the running max. The final m is still right; l and o
    are not. That is the classic split-softmax bug.

    `plans`, when given, is plans[t] = (s_eff, chunk, [(st, en)]) in
    base-relative coordinates -- the span kernels use one partition for every
    token of the span, derived from the first token's n_keys, and mask each
    token to its own key range inside the loop.
    """
    T = len(rows)
    pm = [[[0.0] * C_S for _ in range(N_QH)] for _ in range(T)]
    pl = [[[0.0] * C_S for _ in range(N_QH)] for _ in range(T)]
    po = [[[[0.0] * HEAD_DIM for _ in range(C_S)] for _ in range(N_QH)]
          for _ in range(T)]
    for t in range(T):
        for hd in range(N_QH):
            row = rows[t][hd]
            nk = row.n_keys()
            if plans is None:
                s_eff, chunk, plan = split_plan(
                    nk, transpose_stride=transpose_stride)
            else:
                s_eff, chunk, plan = plans[t]
            for sp in range(C_S):
                if sp >= s_eff:
                    pm[t][hd][sp] = NEG_INF
                    pl[t][hd][sp] = 0.0
                    continue
                st, en = plan[sp]
                # absolute key range of this split, masked to this token's own
                # valid keys -- the span twins' `val_j = kp <= pos_j && kp >= wlo_j`
                lo = max(row.base + st, row.w_low)
                hi = min(row.base + en, row.pos + 1)
                if lo >= hi:
                    pm[t][hd][sp] = NEG_INF
                    pl[t][hd][sp] = 0.0
                    continue
                s = row.s32[lo - row.w_low:hi - row.w_low]
                l = 0.0
                acc = [0.0] * HEAD_DIM
                m_run = NEG_INF
                for j, sk in enumerate(s):
                    m_new = m_run if m_run > sk else sk
                    if not drop_max_rescale and m_run != m_new:
                        a = math.exp(m_run - m_new)
                        l = l * a
                        acc = [x * a for x in acc]
                    p = math.exp(sk - m_new)
                    l += p
                    v = row.v128[lo - row.w_low + j]
                    acc = [ai + p * vi for ai, vi in zip(acc, v)]
                    m_run = m_new
                if round_partials:      # the device stores f32 partials
                    pm[t][hd][sp] = f32(m_run)
                    pl[t][hd][sp] = f32(l)
                    po[t][hd][sp] = [f32(x) for x in acc]
                else:
                    pm[t][hd][sp] = m_run
                    pl[t][hd][sp] = l
                    po[t][hd][sp] = list(acc)
    return pm, pl, po


# ------------------------------------------------------------------ combine
def logistic(x):
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def combine_reference(pm_t, pl_t, po_t, sink, gate128, s_eff, omit_sink=False):
    """g_ink_attn_combine, f64, from partials.

        mx = max(sink, pm[0..s_eff))
        d  = exp(sink-mx) + sum_s pl[s]*exp(pm[s]-mx)
        a  = sum_s po[s]*exp(pm[s]-mx)
        res = (a/d) * sigmoid(gate)

    `omit_sink` drops the sink term from the denominator; used only by the
    third control, which mutates the *reference* to isolate the composed step.
    """
    mx = pm_t[0] if s_eff else NEG_INF
    for s in range(1, s_eff):
        if pm_t[s] > mx:
            mx = pm_t[s]
    if not omit_sink and sink > mx:
        mx = sink
    d = 0.0 if omit_sink else math.exp(sink - mx)
    a = [0.0] * HEAD_DIM
    for s in range(s_eff):
        w = math.exp(pm_t[s] - mx)
        d += pl_t[s] * w
        o = po_t[s]
        a = [ai + oi * w for ai, oi in zip(a, o)]
    inv = 1.0 / d if d != 0.0 else float("inf")
    att = [ai * inv for ai in a]
    res = [att[i] * logistic(gate128[i]) for i in range(HEAD_DIM)]
    return att, res


def single_shot_reference(row, sink, gate128, omit_sink=False):
    """The property the composition must have: ONE softmax over all of the
    row's keys, plus the sink as a zero-value entry. No splits, no partials.

    `omit_sink` is the THIRD negative control and mutates the reference only,
    so the split and combine steps must still pass.
    """
    s = row.s32
    mx = max(max(s), sink)
    d = 0.0 if omit_sink else math.exp(sink - mx)
    a = [0.0] * HEAD_DIM
    for j, sk in enumerate(s):
        w = math.exp(sk - mx)
        d += w
        v = row.v128[j]
        a = [ai + w * vi for ai, vi in zip(a, v)]
    inv = 1.0 / d
    att = [ai * inv for ai in a]
    return [att[i] * logistic(gate128[i]) for i in range(HEAD_DIM)]


# ------------------------------------------------------------------ quantise
def quantise(res128):
    """The combine kernel's Q8 tail, in the kernel's own form.

    Per 8-lane group (32 dims): amax = max|res| over the group; d = amax/127
    (f32); q = rint(res/d) as int8, all-zero when amax <= 0. The *stored*
    scale is fptrunc(d) -> f16 -> f32, so dequantising with the stored scale
    carries one extra f16 rounding. Returns (q[128], [(d_f32, d_f16_f32)]*4).
    """
    q = [0] * HEAD_DIM
    d_out = []
    for g in range(4):
        lo, hi = 32 * g, 32 * g + 32
        amax = max(abs(x) for x in res128[lo:hi])
        if not (amax > 0.0):
            d_out.append((0.0, 0.0))
            continue
        d = f32(amax / f32(127.0))
        if d == 0.0:            # amax denormal: the kernel would divide by 0
            d_out.append((0.0, 0.0))
            continue
        for i in range(lo, hi):
            sc = f32(res128[i] / d)
            r = float(np.rint(sc))
            r = min(127.0, max(-128.0, r))
            q[i] = int(r)
        d_out.append((d, float(np.float16(d))))
    return q, d_out


def dequantise(q, d_out):
    out = []
    for g in range(4):
        for i in range(32 * g, 32 * g + 32):
            out.append(q[i] * d_out[g][1])
    return out