#!/usr/bin/env python3
"""Byte-traffic accounting instrument for the deployed Inkling decode step.

For a deployment (sessions S, depth d) it attributes the bytes moved per
decode step to: dense weights, active experts, output head, KV (global + SWA
ring), recurrent state (sconv histories), and activations (global scratch).

Every constant below is derived from the deployed program
`evidence/programs/llm.v0.1.2-deployed.loom` (command @llm_advance,
lines 50837-66598). Run `verify_program.py` to re-derive the constants
from the program file and assert they match.

Model summary (per decode step):
  dense       = sum over the 48 visits of dense(block_of_visit)
                -- a looped block's dense set is re-read from DRAM on each
                of its 3 visits (verified against the card calibration:
                counting it once per step underpredicts, per-session
                overpredicts beyond the HW ceiling).
                Shared across sessions (batched spans share the same
                weight matrices; read once per step).
  head        = output projection + loop residual queries + norms, once per
                step, shared across sessions.
  experts     = S x (48 visits x top-8 x per_expert_bytes(block))
                -- no cross-session expert dedup (worst case; the card
                calibration reproduces the measured 575 GB/s only with
                full per-session counting).
  kv          = global KV (8 full visits x 2 planes fp8 x 1024 B/pos) +
                SWA ring (40 swa visits x 2 planes f16 x 2048 B/pos),
                read over the active window, write for the 1 new position.
  recurrent   = sconv short-conv histories: per visit four states (K, V
                c1024 + attn-post, ffn-post c2304, all f32 3-tap =
                79,872 B/visit); t==1 reads+writes each once, t>1 reads
                each twice and writes once (stat/prep + commit).
  activations = global scratch actually touched x2 (write+read).

Calibration anchors (measured, do not re-derive):
  card  (gfx1201 R9700): 4 sessions @ ~124K, 32.1 ms/step,
                         achieved 575 GB/s vs 643 GB/s ceiling.
  APU   (gfx1151 balthasar): 1 session 38.8 ms @ 10K, 141.6 ms @ 126,839;
                            4 @ ~127K = 29.56 tok/s; 8 @ ~1K = 100.2 tok/s.
                            committed-memory slope 15.78 KiB/token.
"""
from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass, field

# --------------------------------------------------------------------------
# Geometry constants (derived from the program; see verify_program.py)
# --------------------------------------------------------------------------

HIDDEN = 2304
KV_HEADS = 8
HEAD_DIM = 128
SLIDING_WINDOW = 1024
SWA_RING_SLOTS = 1040  # 1024 window + 16 guard
EXPERTS_PER_BLOCK = 128
TOP_K = 8
FULL_VISITS = 8        # global-attention visits
SWA_VISITS = 40        # sliding-window visits
TOTAL_VISITS = 48      # 12 blocks x 1 + 12 blocks x 3

# Per-plane KV bytes per position.
GLOBAL_KV_BYTES_PER_POS = KV_HEADS * HEAD_DIM * 1      # fp8 (f8E4M3)
SWA_KV_BYTES_PER_POS = KV_HEADS * HEAD_DIM * 2         # f16
KV_PAGES = 16                    # positions per paged-KV page
PAGE_MAP_ENTRY = 4               # i32 per page per plane

# Recurrent sconv state per visit (f32, 3 taps). Four persistent histories
# per slot: K (c1024, 12,288 B), V (c1024, 12,288 B), attn-post conv AP
# (c2304, 27,648 B), ffn-post conv FP (c2304, 27,648 B). Per-state total
# per visit: t==1 (%single path) each state read+written once (fused
# sconv1_* kernels); t>1 (decode, non-gemm) each state read twice
# (stat/prep_store + commit) and written once (commit).
SCONV_K = 3 * 1024 * 4           # 12,288 B
SCONV_V = 3 * 1024 * 4           # 12,288 B
SCONV_AP = 3 * 2304 * 4          # 27,648 B (off_ap)
SCONV_FP = 3 * 2304 * 4          # 27,648 B (off_fp)
SCONV_STATE_SET = SCONV_K + SCONV_V + SCONV_AP + SCONV_FP   # 79,872 B
SCONV_PER_VISIT_T1 = 2 * SCONV_STATE_SET      # 159,744 B (R 79,872 + W 79,872)
SCONV_PER_VISIT_TM1 = 3 * SCONV_STATE_SET     # 239,616 B (R 159,744 + W 79,872)

# Per-block unique dense weight bytes (non-expert params declared in
# @llm_advance). Source: command.parameter view sizes, grouped by block.
BLOCK_DENSE = {
    0: 30_018_560,
    1: 30_027_776, 2: 30_027_776, 3: 30_027_776, 4: 30_027_776,
    5: 30_359_552,
    6: 39_464_960, 7: 39_464_960, 8: 39_464_960, 9: 39_464_960, 10: 39_464_960,
    11: 39_796_736,
    12: 39_464_960, 13: 39_464_960, 14: 39_464_960, 15: 39_464_960, 16: 39_464_960,
    17: 39_796_736,
    18: 30_027_776, 19: 30_027_776,
    20: 30_027_776, 21: 30_027_776, 22: 30_027_776,
    23: 30_359_552,
}

# Per-block expert bank bytes (gate_up + down + scales), 128 experts.
BLOCK_EXPERT_BANK = {b: 573_309_952 for b in range(24)}
for b in (20, 21, 22, 23):
    BLOCK_EXPERT_BANK[b] = 1_082_916_864

# Visit -> physical block. Visits 0-17 = blk.0-17; 18-29 = blk.6-17;
# 30-41 = blk.6-17; 42-47 = blk.18-23. (Derived from the ffn_gate_up_exps
# parameter declarations in @llm_advance, in order.)
VISIT_BLOCK = (list(range(18)) + list(range(6, 18)) + list(range(6, 18))
               + list(range(18, 24)))
assert len(VISIT_BLOCK) == TOTAL_VISITS

# The 8 full-attention (global KV) visits: 5,11,17,23,29,35,41,47 ->
# blk.5, 11, 17, 11, 17, 11, 17, 23. All other visits are SWA.
FULL_VISIT_IDX = {5, 11, 17, 23, 29, 35, 41, 47}
assert len(FULL_VISIT_IDX) == FULL_VISITS

# Step-level non-block weights read once per step (shared across sessions).
STEP_WEIGHTS = {
    "output.weight": 259_275_168,
    "loop_res_query.weight": 221_184,
    "loop_kv_res_query.weight": 221_184,
    "output_norm.weight": 9_216,
    "output_res_query.weight": 9_216,
    "token_embd_norm.weight": 9_216,
}
EMBEDDING_ROW_BYTES = 2_448   # token_embd row (492,106,752 / 201,024)

# Global scratch actually touched per decode step (buffer.alloca sizes in
# @llm_advance, restricted to rows/elements the step touches; each counted
# once for write and once for read -> ACTIVATION_FACTOR).
SCRATCH_PER_TOKEN = (
    11 * 9_216              # x h hk hv y y2 ffn_inp ctrl_out0/1/2 bank_last
    + 8 * 9_216             # blk_bank (8 slots)
    + 3 * 9_216             # mix_out
    + 3 * 18_432            # msg_attn msg_kv cat
    + 256                   # z_buf
    + 3 * 12_288            # q gate att
    + 4 * 4_096             # k_raw v_raw k_conv v_conv
    + 1_536 + 96 + 128 + 128  # r_buf sink_buf dyn_k dyn_v
    + 2 * 24_576            # pm pl
    + 3_145_728             # po
    + 49_152                # cmb_a
    + 768 + 4 + 4           # cmb_ml flash_tiles fallback_list
    + 6 * 4_608             # h16 h16q hk16 hk16q hv16 hv16q
    + 5 * 8                 # s_h s_hk s_hv s_att s_cat
    + 2 * 6_144             # att16 att16q
    + 9_216                 # cat16
    + 16                    # info
    + 3 * 32                # ids wts pos
    + 2 * 36_864            # act actq
    + 73_728                # ys
    + 512                   # rlogits
)
assert SCRATCH_PER_TOKEN == 3_755_520
SCRATCH_PER_SPAN = 12_504 + 800_256   # partials + logits (vocab 200,064 x f32)
MOE_GROUP_BYTES_PER_ROW = 4_608 + 2_304 + 9_216 + 8  # act_sorted act16 ys_sorted s_rows
SCRATCH_CONST = 512 + 512 + 32_768 + 1_024 + 32_768 + 65_536 + 256  # grp/tile/rowmap/s_rows + fallback_count
ACTIVATION_FACTOR = 2           # write + read


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------

@dataclass
class Term:
    name: str
    read: int = 0
    write: int = 0
    note: str = ""

    @property
    def total(self) -> int:
        return self.read + self.write


@dataclass
class Breakdown:
    sessions: int
    depth: int
    tokens: int
    terms: list[Term] = field(default_factory=list)

    def add(self, name: str, read: int, write: int = 0, note: str = "") -> Term:
        t = Term(name, read, write, note)
        self.terms.append(t)
        return t

    def term(self, name: str) -> Term:
        for t in self.terms:
            if t.name == name:
                return t
        raise KeyError(name)

    @property
    def total(self) -> int:
        return sum(t.total for t in self.terms)

    def bandwidth_gbs(self, step_ms: float) -> float:
        return self.total / (step_ms * 1e-3) / 1e9


def compute(sessions: int, depth: int, tokens_per_span: int = 1) -> Breakdown:
    """Byte traffic for one decode step: `sessions` spans, depth `depth`."""
    assert sessions >= 1 and depth >= 1 and tokens_per_span >= 1
    t = sessions * tokens_per_span
    d = depth
    b = Breakdown(sessions=sessions, depth=depth, tokens=t)

    # -- dense weights: per visit (with loop multiplicity), shared across S
    dense = 0
    for v in range(TOTAL_VISITS):
        dense += BLOCK_DENSE[VISIT_BLOCK[v]]
    b.add("dense", dense, note="48 visits x block dense, read per visit; "
         "shared across sessions")

    # -- head: output projection + loop residual queries + norms, per step
    head = sum(STEP_WEIGHTS.values()) + sessions * EMBEDDING_ROW_BYTES
    b.add("head", head, note="output lm_head + loop res queries + norms + "
         "new-token embedding rows")

    # -- active experts: per session, per visit, top-8 of the block bank
    exp_per_session = 0
    for v in range(TOTAL_VISITS):
        blk = VISIT_BLOCK[v]
        exp_per_session += TOP_K * (BLOCK_EXPERT_BANK[blk] // EXPERTS_PER_BLOCK)
    b.add("experts", sessions * exp_per_session,
          note=f"{exp_per_session:,} B/session (44 nvfp4 + 4 q8 expert "
               f"visits x top-8); no cross-session dedup")

    # -- KV: global (full history, fp8) + SWA ring (window-capped, f16)
    g_read = sessions * FULL_VISITS * 2 * GLOBAL_KV_BYTES_PER_POS * d
    g_pagemap = sessions * FULL_VISITS * 2 * math.ceil(d / KV_PAGES) * PAGE_MAP_ENTRY
    g_write = sessions * (FULL_VISITS * 2 * GLOBAL_KV_BYTES_PER_POS
                          + FULL_VISITS * 2 * PAGE_MAP_ENTRY / KV_PAGES)
    w = min(d, SLIDING_WINDOW)
    s_read = sessions * SWA_VISITS * 2 * SWA_KV_BYTES_PER_POS * w
    s_write = sessions * SWA_VISITS * 2 * SWA_KV_BYTES_PER_POS
    b.add("kv", g_read + g_pagemap + s_read,
          int(g_write) + s_write,
          note=f"global {FULL_VISITS}x2 planes fp8 x depth + pagemap; SWA "
               f"{SWA_VISITS}x2 planes f16 x window(min(d,{SLIDING_WINDOW}))")

    # -- recurrent state: sconv histories, per session per visit
    if t == 1:
        rec_r = rec_w = TOTAL_VISITS * sessions * SCONV_STATE_SET
    else:
        rec_r = TOTAL_VISITS * sessions * 2 * SCONV_STATE_SET
        rec_w = TOTAL_VISITS * sessions * SCONV_STATE_SET
    b.add("recurrent", rec_r, rec_w,
          note=f"sconv K+V c1024 + AP/FP c2304 histories per visit "
               f"({'t==1: 1R+1W per state' if t == 1 else 't>1: 2R+1W per state'})")

    # -- activations: global scratch touched x (write+read)
    act = ACTIVATION_FACTOR * (
        t * SCRATCH_PER_TOKEN
        + sessions * SCRATCH_PER_SPAN
        + t * TOP_K * MOE_GROUP_BYTES_PER_ROW
        + SCRATCH_CONST
    )
    b.add("activations", act // 2, act // 2,
          note="decode scratch buffers (po 3MiB/tok dominant) x2")

    return b


# --------------------------------------------------------------------------
# Selftest: internal consistency
# --------------------------------------------------------------------------

def selftest() -> int:
    failures = []

    def check(label: str, cond: bool, detail: str = ""):
        status = "ok" if cond else "FAIL"
        print(f"  [{status}] {label}" + (f" — {detail}" if detail and not cond else ""))
        if not cond:
            failures.append(label)

    print("selftest: internal consistency")

    # 1. sum of terms equals total (integer-exact, no rounding loss)
    bd = compute(4, 124_434)
    check("sum(terms) == total", sum(t.total for t in bd.terms) == bd.total)
    # every term is even-split or explicitly split; totals are integers
    check("all term byte counts are integers", all(t.total == t.read + t.write
          for t in bd.terms))

    # 2. doubling depth changes ONLY the kv term; delta(total) == delta(kv)
    d0, d1 = 124_434, 248_868
    a, c = compute(4, d0), compute(4, d1)
    same = all(a.term(n).total == c.term(n).total
               for n in ("dense", "head", "experts", "recurrent", "activations"))
    check("doubling depth leaves dense/head/experts/recurrent/activations unchanged", same)
    check("doubling depth changes only kv", a.total - c.total
          == a.term("kv").total - c.term("kv").total)
    # global KV doubles; SWA (window-capped) does not move once past window
    deep = compute(1, 2 * SLIDING_WINDOW)
    deeper = compute(1, 4 * SLIDING_WINDOW)
    kv_delta = deeper.term("kv").total - deep.term("kv").total
    expected = (FULL_VISITS * 2 * GLOBAL_KV_BYTES_PER_POS * 2 * SLIDING_WINDOW
                + FULL_VISITS * 2 * (2 * SLIDING_WINDOW // KV_PAGES) * PAGE_MAP_ENTRY)
    check("past the window, kv growth is exactly the global-KV growth",
          kv_delta == expected, f"{kv_delta} != {expected}")
    # below the window, kv read grows linearly with depth
    lo = compute(1, SLIDING_WINDOW // 2)
    hi = compute(1, SLIDING_WINDOW)
    lin = (hi.term("kv").total - lo.term("kv").total)
    exp_lin = ((FULL_VISITS * 2 * GLOBAL_KV_BYTES_PER_POS
                + SWA_VISITS * 2 * SWA_KV_BYTES_PER_POS) * SLIDING_WINDOW // 2
               + FULL_VISITS * 2 * (SLIDING_WINDOW // 2 // KV_PAGES) * PAGE_MAP_ENTRY)
    check("below the window, kv read grows linearly in depth", lin == exp_lin,
          f"{lin} != {exp_lin}")

    # 3. doubling sessions: kv x2, recurrent x2, experts x2, activations x2,
    #    dense x1, head unchanged except embedding rows
    a2, a4 = compute(2, 124_434), compute(4, 124_434)
    for name in ("kv", "recurrent", "experts"):
        check(f"doubling sessions doubles {name}",
              a4.term(name).total == 2 * a2.term(name).total)
    check("doubling sessions leaves dense unchanged",
          a4.term("dense").total == a2.term("dense").total)
    head_delta = a4.term("head").total - a2.term("head").total
    check("doubling sessions adds only embedding rows to head",
          head_delta == 2 * EMBEDDING_ROW_BYTES, f"{head_delta}")

    # 4. structural invariants
    check("48 visits = 8 global + 40 SWA",
          len(FULL_VISIT_IDX) == FULL_VISITS and
          TOTAL_VISITS - len(FULL_VISIT_IDX) == SWA_VISITS)
    check("visit multiplicity: 12 blocks x3 + 12 x1",
          sum(1 for v in VISIT_BLOCK if v in range(6, 18)) == 36 and
          len(VISIT_BLOCK) == 48)
    check("per-step dense equals unique-dense + 2x looped-dense",
          sum(BLOCK_DENSE[VISIT_BLOCK[v]] for v in range(TOTAL_VISITS))
          == sum(BLOCK_DENSE.values())
             + 2 * sum(BLOCK_DENSE[b] for b in range(6, 18)))
    check("expert per-expert sizes",
          BLOCK_EXPERT_BANK[0] // 128 == 4_478_984
          and BLOCK_EXPERT_BANK[20] // 128 == 8_460_288)
    # unique weight footprint (incl. full embedding table) matches the
    # deployed package: 16.1910 GiB
    uniq = (sum(BLOCK_DENSE.values())
            + sum(BLOCK_EXPERT_BANK.values())
            + sum(STEP_WEIGHTS.values())
            + 492_106_752)   # token_embd full table (201,024 x 2,448)
    check("unique decode-step weights == 16.1910 GiB package (exact)",
          uniq == 17_384_949_152, f"{uniq:,} vs 17,384,949,152")

    # 5. committed-memory slope cross-check: per-token persistent growth
    #    (global KV write + amortized pagemap) vs measured 15.78 KiB/token
    per_tok = FULL_VISITS * 2 * GLOBAL_KV_BYTES_PER_POS \
        + FULL_VISITS * 2 * PAGE_MAP_ENTRY / KV_PAGES
    meas = 15.78 * 1024
    check("persistent per-token growth within 3% of measured 15.78 KiB",
          abs(per_tok - meas) / meas < 0.03,
          f"model {per_tok:.1f} B vs measured {meas:.1f} B")

    if failures:
        print(f"\nSELFTEST FAILED: {len(failures)} check(s): {failures}")
        return 1
    print("\nSELFTEST PASSED")
    return 0


# --------------------------------------------------------------------------
# Calibration
# --------------------------------------------------------------------------

# (label, sessions, depth, step_ms, measured_gbs or None, machine)
OPERATING_POINTS = [
    ("card  4 x 124K   ", 4, 124_434, 32.1, 575.0, "R9700 gfx1201"),
    ("apu   1 x 10K    ", 1, 10_000, 38.8, None, "balthasar gfx1151"),
    ("apu   1 x 127K   ", 1, 126_839, 141.6, None, "balthasar gfx1151"),
    ("apu   4 x 127K   ", 4, 127_000, 4 / 29.56 * 1000, None, "balthasar gfx1151"),
    ("apu   8 x 1K     ", 8, 1_000, 8 / 100.2 * 1000, None, "balthasar gfx1151"),
]

APU_PEAK_GBS = 240.0      # balthasar measured peak (STRIX-HALO-BALTHASAR.md)
APU_EFFECTIVE_RANGE = (165.0, 197.0)  # measured effective BW (lm_head anchor)
CARD_CEILING_GBS = 643.0


def calibrate(quiet: bool = False) -> int:
    print("calibration: model bytes vs measured step time")
    print()
    hdr = (f"{'point':<18}{'S':>2} {'depth':>8} {'ms/step':>9} "
           f"{'model GB':>9} {'implied GB/s':>13} {'meas GB/s':>12} "
           f"{'resid vs meas':>14}")
    print(hdr)
    print("-" * len(hdr))
    for label, s, d, ms, meas, _ in OPERATING_POINTS:
        bd = compute(s, d)
        gbs = bd.bandwidth_gbs(ms)
        if meas is not None:
            resid = 100.0 * (gbs - meas) / meas
            meas_s = f"{meas:.0f}"
            resid_s = f"{resid:+.1f}%"
        else:
            # APU: compare implied BW against the measured anchors
            lo, hi = APU_EFFECTIVE_RANGE
            if gbs > APU_PEAK_GBS:
                resid_s = f"IMPOSSIBLE >peak"
            elif gbs > hi:
                resid_s = f"{100*(gbs-hi)/hi:+.0f}% vs {hi:.0f} (peak-ok)"
            else:
                resid_s = (f"{100*(gbs-hi)/hi:+.0f}% vs {hi:.0f} "
                           f"anchor -> compute share")
            meas_s = f"{lo:.0f}-{hi:.0f}"
        if quiet:
            continue
        print(f"{label}{s:>2} {d:>8,} {ms:>9.1f} {bd.total/1e9:>9.2f} "
              f"{gbs:>13.1f} {meas_s:>12} {resid_s}")
    if not quiet:
        print()
        # committed-memory slope cross-check (persistent per-token growth)
        per_tok = (FULL_VISITS * 2 * GLOBAL_KV_BYTES_PER_POS
                   + FULL_VISITS * 2 * PAGE_MAP_ENTRY / KV_PAGES)
        meas = 15.78 * 1024
        print(f"committed-memory slope: model {per_tok/1024:.2f} KiB/token "
              f"(global KV write + pagemap) vs measured 15.78 KiB/token "
              f"({100*(per_tok-meas)/meas:+.1f}%) -- SWA ring + sconv are "
              f"fixed-size, so only global KV grows")
        # term table for the card anchor
        bd = compute(*OPERATING_POINTS[0][1:3])
        tot = bd.total
        print("\ncard 4x124K term table (GiB per step):")
        for t in bd.terms:
            print(f"  {t.name:<12} {t.total/2**30:>8.3f} GiB  "
                  f"({100*t.total/tot:5.1f}%)  r={t.read/2**30:.3f} w={t.write/2**30:.3f}")
        gbs = bd.bandwidth_gbs(32.1)
        print(f"  {'total':<12} {tot/2**30:>8.3f} GiB  -> {gbs:.1f} GB/s "
              f"vs 575 measured ({100*(gbs-575)/575:+.2f}%), "
              f"ceiling 643 GB/s ({100*(643-gbs)/643:.0f}% headroom)")
        # model-predicted step times at anchor bandwidths
        print("\nmodel-predicted step times (model bytes / anchor BW):")
        for label, s, d, ms, meas, _ in OPERATING_POINTS:
            bd = compute(s, d)
            if meas is not None:
                anchor = 575.0
            else:
                anchor = 197.0  # top of measured APU effective range
            pred = bd.total / (anchor * 1e9) * 1000
            print(f"  {label} predicted {pred:7.1f} ms @ {anchor:.0f} GB/s, "
                  f"measured {ms:7.1f} ms ({100*(ms-pred)/pred:+.0f}% "
                  f"time overhead)")
        print("\nAPU: implied BW below the 165-197 GB/s anchor range means the")
        print("measured step time carries a compute share (gfx1151 has no")
        print("native NVFP4 path: e4m3 software conversion) -- see")
        print("docs/STRIX-HALO-BALTHASAR.md. The 8x1K point lands in the")
        print("weight-streaming regime (~230 GB/s), consistent with the")
        print("~250 GB/s effective figure measured at shallow depth.")
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--selftest", action="store_true", help="run consistency selftest")
    p.add_argument("--calibrate", action="store_true", help="calibrate vs measured points")
    p.add_argument("--verify-program", metavar="PATH",
                   help="re-derive constants from the .loom program and check")
    p.add_argument("--report", nargs=3, metavar=("SESSIONS", "DEPTH", "STEP_MS"),
                   help="print the term table for one operating point")
    p.add_argument("--bw", type=float, default=None,
                   help="measured GB/s to compare against (with --report)")
    args = p.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.calibrate:
        return calibrate()
    if args.verify_program:
        import verify_program
        return verify_program.verify(args.verify_program)
    if args.report:
        s, d, ms = int(args.report[0]), int(args.report[1]), float(args.report[2])
        bd = compute(s, d)
        for t in bd.terms:
            print(f"  {t.name:<12} {t.total/2**30:>8.3f} GiB  "
                  f"r={t.read/2**30:.3f} w={t.write/2**30:.3f}  {t.note}")
        gbs = bd.bandwidth_gbs(ms)
        line = f"  {'total':<12} {bd.total/2**30:>8.3f} GiB  -> {gbs:.1f} GB/s at {ms} ms/step"
        if args.bw:
            line += f"  (measured {args.bw:.0f}: {100*(gbs-args.bw)/args.bw:+.2f}%)"
        print(line)
        return 0
    p.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
