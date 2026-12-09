# NOTES — apu-gdn-tile-20261209 (CPU + emulator lane)

Task: the other 72-wide padded kernel — `g_moe_gdn_nvfp4_sc_f16o_k1152_m128i`.
(1) Does its LDS padding carry the same cost as the gu m128i kernel's?
(2) Can its tile raise WMMA per staged tile?
CPU + emulator only (gfx1151 for this program's compile; its nvfp4 record dies on gfx1201 with ERR_TARGET_052).

## Step 3 finding — both questions answered, no card window needed

### Q1: yes — the padding carries the same cost, and the trade is already measured on this hardware

The gdn kernel's LDS tile is **byte-identical to the gu tile the ggu-lds lane already put on the card**:

| fact | gdn (this lane) | gu (ggu-lds REPORT/PREDICTION) |
|---|---|---|
| LDS bytes | **36,864** (`compile/base.m128i.report.json`, residency row `amdgpu.lds`) | **36,864** (base arm) |
| row format | 256 rows × 144 B = 72 f16 (64 data + 8 pad) | same — the "72-wide" pattern |
| padding | 4,096 B = 256 × 8 f16 × 2 B | same |
| occupancy | **37 %**, limiting = `amdgpu.lds` | 37 %, limiting = `amdgpu.lds` |
| tier | 6, `reduction_units_to_next_better_tier` = **4,096** → tier 8 | 6, −4,096 B → tier 8 |
| per wave-iter LDS/matrix class | **48** `ds_load_b128` + **32** `v_wmma_16x16x16` + 8.11 `ds_store_b128` (+0.89 `ds_load_b32`) | 48 loads + 32 wmma + 8 stores/iter |
| load skeleton | x: 16 loads {8,24,…,120}+{2312…2424}; w: 32 loads, bands {18432,20736,23040,25344} × 16 B sub-offsets | x: 16 loads {0,16,…,112}+{2304…2416}; w: 32 loads, same 4 bands — gdn = gu **+ 8 B** on x (half-f16 phase) |

The calibrated bank model (`work/bank_model.py`, record `records/bank-model.json`) reproduces the two
measured gu facts — W=72 → 1.0× (2 accesses/bank, balanced, "measured conflict-free"), W=64 → 8.0×
(16 accesses on 4 banks, "measured −50.6 %") — and gdn sits exactly on the W=72 side: same row format,
same 48-load/32-wmma/8-store classes, same 144 B stride (the 8 B x-phase shifts bank windows by 2 u32,
same class). The ggu-lds card window already resolved this exact trade on strix-play: **dropping the
padding is REFUTED — 24/24 prefill pairs slower, median −50.6 %, P ≈ 6e-8** (decode INCONCLUSIVE both
ways). The trade space is fully enumerated there (W=68 balanced but tier-6, no gain; W=66/70 worse both
axes): for gdn the same enumeration applies verbatim — keep the padding; the −4,096 B → tier 8 move is
the wrong remedy, same as for gu.

Evidence: `records/lds-tile-equivalence.json`, `records/bank-model.json`, `records/wave-tiling-traffic.json`,
`work/base-mix-per-iter.txt`, `work/attr_gdn-out.txt` (in-loop site↔mix reconciliation; the 32 in-loop `.long`
slots = the 32 wmma pair slots, residual −32.0000/iter exact), `work/base.isa.rep` (repaired listing, 1,129 slots).

### Q2: the staged tile and its WMMA count are fixed — but the traffic is not, via operand-register reuse

32 `v_wmma_f32_16x16x16_f16` per wave-iteration is not a codegen choice, it is the exact decomposition:
128×128×64 MACs per workgroup-k-iteration ÷ 8 waves ÷ 4,096 MACs/wmma = 32, and the staged tile
(16,384 B x + 16,384 B w + 4,096 B pad = 36,864 B) is exactly one 128×64 × 64×128 k-pair, every MAC of
the k-chunk consumed once. So "WMMA per staged tile" is fixed by the GEMM. What is *not* fixed is the
LDS read traffic per staged tile — measured per workgroup-k-iteration (record `records/wave-tiling-traffic.json`):

| | x (16 load sites) | w (32 load sites) | total | MACs/LDS-B |
|---|---|---|---|---|
| measured | 65,536 B (4.0× staged) | 131,072 B (8.0× staged) | 196,608 B (5.33×) | 5.33 |
| w-operand reuse 2 (needs wave m-band ≥ 32) | 65,536 | 65,536 (4.0×) | 131,072 (3.56×) | 8.0 (−33 %) |
| + x-operand reuse 4 | 32,768 (2.0×) | 65,536 | 98,304 (2.67×) | 10.7 (−50 %) |

The derivation: at the implied x-operand reuse of 2 (one b128 load feeds 2 n-subtiles), the x re-read is
(128/n_w)·(n_w/16)/2 = 4 for *every* wave tiling — tiling-invariant. The w re-read is 8/B-reuse: also
tiling-invariant, *unless* a wave holds ≥ 2 m-subtiles and the wmma lowering reuses the w (B) operand
register across them. The measured factors (x 4×, w 8×, B-reuse 1) fit the 16m×128n-per-wave layout with
x-reuse 2 (also fit 64m×32n with x-reuse 1 — the byte counts cannot distinguish; the gu kernel's listing
structure suggests the former). Under either geometry the current lowering has B-reuse 1, so the lever is
the same: share the B register across the wave's m-subtiles (retessellating the 8 waves to 32m×64n / 4×2
or 64m×32n / 2×4 creates the opportunity if the wave has only one m-subtile), with 32 wmma/wave-iter,
64 accumulator VGPR (8 subtiles × 8 f32) and the 36,864 B stage all unchanged.

So: the tile cannot raise WMMA per staged tile (it is at the arithmetic ceiling), but the same staged
tile can be read 33–50 % less per iteration if the wmma lowering is allowed to share operand registers
across sub-tiles — a register-lowering change, not a tile/occupancy change. Unverified on this lane:
it needs a patched build + venus counters. Falsifier (pre-registered in the record): `ds_load_b128`
must fall from 995,328 to ≤ 663,552 (B-reuse only) / ≤ 497,664 (both); if the lowering does not share
operand registers, the traffic is tiling-invariant and the lever is closed.

A separate unexploited lever on this trade is the XOR-swizzle alternative (conflict-free at any width — the
swizzle candidates in `records/bank-model.json` are 1.0× at W=64). That is the open item recorded by the
ggu-lds lane ("Open: permutation") and belongs to the `apu-ggu-swz-20261209` lane, not this one.

## State

- Worktree: `/home/austinsr/wt/gdn` (from loom-optimized HEAD).
- Emulator run: F1/S4 chain (`/home/austinsr/wt/lds-chain-A/F1/S4`, grid 18×8, 144 WGs), dispatch 7,
  6,523,776 wave-instructions, `records/counter/base-instr-mix.json` + `base-counters.json`.
- Open follow-up (out of this lane's CPU+emulator scope): the B-operand-reuse lever in Q2 — patched
  build + venus counters, falsifier in `records/wave-tiling-traffic.json`.
- No card window planned or run (task scope: CPU + emulator only).

## Friction

- hsdis labels two in-loop VALU slots `v_cndmask_b32_e64`, but `v_cndmask_b32_e64` does not exist in the
  rdna3_5 opcode set — the emulator decodes that table slot as `v_cndmask_b32_e32` (VOP2). Any per-lane
  simulation must use the emulator's decode, not the hsdis mnemonic (this blocked a clean lane-address
  simulator; the bank conclusion instead rests on the calibrated model + skeleton equivalence).
- The ABI puts `k` (1152) at PD +0x10, and the prologue does `s_load_b32 s10, s[4:5], s6` off that value:
  the emulator zero-fills the low address, so the guard reads 0 and all 8 y-workgroups continue. On real
  hardware this path is undefined — harmless here only because the emulator never faults. Noted so a
  future sim does not "fix" it and get different addresses.
- `work/patch_ggu_lds.py` (inherited from the gu lane) is gu-specific and unused here.
