# PREDICTION — the gu m128i LDS padding / occupancy trade (written before any variant exists)

Date: 2026-12-09 (UTC). Program: `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`
(the live APU program; local copy `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`).
Kernel: `g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i`, `llm.loom:4911-5477`.
Lead: `apu-ggu-decode-interleave-20261209/REPORT.md` — LDS-bound at 37 % / tier 6,
36,864 B, `-4,096 B` reaches tier 8, the 72-wide (+8 f16/row) padding consumes exactly 4,096 B.

## 1. The LDS layout, from the text

Three workgroup allocas (`llm.loom:4979-4987`), all `align(16)`:

| tile | alloca | view | bytes | data cols | padding cols |
|---|---|---|---|---|---|
| `x_stage` | `%x_bytes = 18432` | `128x72xf16` | 18,432 | 0-63 (k-block) | 64-71 (+8 f16 = 16 B/row) |
| `w_stage` | `%w_bytes = 9216` | `64x72xf16` | 9,216 | 0-63 | 64-71 |
| `w2_stage` | `%w_bytes` (same) | `64x72xf16` | 9,216 | 0-63 | 64-71 |

Total 36,864 B; padding = 16 B/row × (128+64+64) rows = **4,096 B exactly** (the lead's figure).
Tile offsets in the ISA: x@0, w@18432, w2@27648 (ds_load/ds_store immediates).

**The padding columns are never accessed.** Stores write cols 0-63 only (x: lane pair writes
row `wi/2`, cols `(wi%2)*32 .. +31`; w/w2: lane writes row `wi/4`, cols `(wi%4)*16 .. +15`);
loads read cols `fk..fk+15`, `fk ∈ {0,16,32,48}` → max col 63. The padding is a pure spacer:
its only function is to shift each successive row's start bank. Removing it is
addressing-only; no value changes.

## 2. What the accesses are (ISA-verified, `compile/base.*.hsaco`, gfx1151)

Loop body (one K step, 36 iterations; loop = ISA `0x1368→0x1BA4`, the back-branch
targets +0x368): **32 `v_wmma_f32_16x16x16_f16` + 48 `ds_load_b128` + 8
`ds_store_b128` + 2 `s_barrier`**. The kernel's 12th-... the remaining 4 ds_store_b128
(v3, x_stage offsets 0-48) are the post-loop epilogue drain (the pipeline stores tile
s+1 at the top of iteration s+1). Per-iteration bytes: x 64 B/lane + w 32 + w2 32 =
128 B/lane × 256 lanes = 32 KiB = the three tiles exactly.

- 16 loads from `x_stage` (LHS fragments): base reg v19 = `(v0 & 15)*0x90 + v20` — the
  per-lane row offset is `(lane%16) × 144 B`; immediates 0..112 and 2304..2416 (the
  second row group is +16 rows = +2304 B ✓). 16 distinct addresses/instruction
  (rows `wave_row..+15`, 4-way lane multicast).
- 32 loads from `w_stage`/`w2_stage` (RHS): v18-based; immediates
  18432+{0..112}, 20736+{0..112}, 27648+{0..112}, 29952+{0..112}
  (= stage base + C∈{0,16} rows×144 + fk∈{0..48}×2 B, in 16 B halves). Same
  16-distinct-address structure (rows `wave_col+C+lane%16`).
- **`0x90` = 144 = the base row stride is a static immediate.** Variants must move it
  to `0x80` (128 B) or `0x88` (136 B) — a static receipt that the patch landed.

Per load instruction: 16 distinct addresses × 16 B = 4 consecutive 4-B words each =
64 word-accesses over 32 banks. Per x-store instruction: 64 distinct addresses × 4
words = 256 word-accesses. (4-lane identical addresses are multicast; they add no
conflict.)

## 3. Bank model and the prediction (gfx1151: 32 banks × 4 B)

Row stride in words = W/2 (W = tile width in f16). Brute-forced every column phase c
and every W in [64,80] (script in this directory's history; table below is the result):

| W (f16) | stride (words) | max word-accesses/bank, loads | vs ideal 2 | LDS total B | WGs/CU (128 KiB model) | tier |
|---|---|---|---|---|---|---|
| 64 (variant A) | 32 ≡ 0 | **16** (on 4 banks; 28 banks idle) | **8×** | 32,768 | 4 | **8 (50 %)** |
| 66 | 33 ≡ 1 | 4 | 2× | 33,792 | 3 | 6 |
| 68 (variant B) | 34 ≡ 2 | **2 = ideal** | 1× | 34,816 | 3 | 6 (unchanged) |
| 70 | 35 ≡ 3 | 3 | 1.5× | 35,840 | 3 | 6 |
| 72 (base) | 36 ≡ 4 | **2 = ideal** | 1× | 36,864 | 3 | 6 (37 %) |
| 76 / 80 | 38 / 40 | 2 / 4 | 1× / 2× | larger | 3 | 6 |

x-tile stores (64 addrs/instr): W=64 → max 32/bank (ideal 8, **4×**); W=68 and W=72 →
max 8 = ideal, balanced.

**Predictions, stated before the change:**

1. **Variant A (W=64, unpadded)** reaches **tier 8 / 50 %** (4 WGs/CU; the tool's cliff
   is exactly 32,768 B = 131,072/4, and the base report's `reduction_units_to_next_better_tier
   = 4096` agrees). It pays **8× per-bank concentration on all 48 tile loads and 4× on the
   x stores** — every tile load serializes onto 4 banks where the base spreads evenly
   over 32. Net effect on the card is the measurement: +33 % resident waves vs up to 8×
   LDS-read contention. The emulator cannot answer this (no bank-conflict counter —
   established in the decode-interleave pre-registration §1); the card is the only oracle.
2. **Variant B (W=68)** is **balance-preserving** (stride ≡ 2 mod 4 → 16 distinct even
   start residues → every 4-word window contains exactly two, each hit once → 2/bank,
   identical to base) and **tier-neutral** (34,816 B → 3 WGs/CU → tier 6). It cannot
   reach tier 8: the cliff is exactly 32,768 B, and no balanced stride in [64,72] lands
   under it (balanced means stride ≡ 0 or 2 mod 4; 32 words = W 64 is the only one that
   saves the full 4,096 B; W 68 saves only 2,048 B). B's role is the control: it isolates
   "reshape within the balanced class" (predicted inert on the card) from "lose conflict
   avoidance" (A). B is pre-card-only; the card window tests A, the only tier-changing
   candidate.
3. The trade space is therefore **fully enumerated**: drop (A: tier 8 + 8× contention) or
   keep/reshape (base/B: balanced, tier 6). There is no middle option that gains a tier.

**Falsifiers (pre-card, all checked before any card time):**
- compile report of A on gfx1151 must show LDS 32,768 B, tier 8, occupancy 50 %; B must
  show 34,816 B, tier 6. Anything else refutes the residency model above and the window
  design is revisited.
- variant ISAs must show the row-stride immediate moved 0x90 → 0x80 (A) / 0x88 (B).
- s64i and every other kernel's HSACO must be byte-identical base vs variants (patch
  scoping receipt).
- MoE chain gate: outputs byte-identical base vs each variant (addressing-only change);
  any numeric delta refutes "padding is inert".
- wavefront-instruction counters equal across arms (same instruction stream, different
  addresses) — a delta would mean the compiler rescheduled something and the claim
  "addressing-only" is false.

## 4. Why the window is shaped as it is

One technique, one card question: does tier 6→8 outweigh the predicted contention? The
window therefore carries **arm B = variant A (W=64)** against base, ABBA, 4 blocks, the
decode-interleave protocol verbatim (salt-leading prompts, `cached_tokens > 1024` abort,
pool abort 60 GiB, script-computed verdict, trap-armed restore). W=68 does not go on the
card: it cannot change occupancy and is balance-identical to base — a card run on it
would measure noise, and saying so is cheaper than measuring it.

## 5. Notes / corrections to the lead's framing

- The lead says "32 wmma + 48 ds_load/iter" — confirmed; the per-iteration store count
  is **8** ds_store_b128 (x: 4 via v9; w/w2: 2+2 via v25), with 4 more (v3) in the
  epilogue drain — 12 static in the kernel, 8 per iteration. Loads dominate 48:8.
- The base's balance is not an accident of taste: stride 36 words ≡ 4 mod 32 gives a
  4-bank shift per row, and 8 rows cover all 32 banks. That is the classic +8-f16 padding
  and the brute force confirms it is optimal-in-class (max/bank = ideal for every W ≡ 0
  or 2 mod 4 in range).
## 6. Postscript — what the pre-card gates said (2026-12-09, after the variants existed)

- Compile: A (W=64) → **32,768 B, tier 8, 50 %**; B (W=68) → **34,816 B, tier 6** (both
  as predicted; VGPR 152 / SGPR 40 / spills 0 unchanged everywhere; s64i from variant A
  byte-identical to the base pin `566d6a4a…`).
- ISA: base `v_mul_u32_u24 0x90` (×144); A `v_lshl_add_u32 …,7,…` (fused ×128+base —
  the compiler removed an instruction per address site); B `v_mul_u32_u24 0x88` (×136).
  32 wmma / 48 ds_load_b128 / 12 ds_store_b128 identical in all three.
- Chain gate: both variants F1+F2 ACCEPT, 9/9 controls REFUSE, **all output files
  byte-identical** to the committed base run (A: 40/40; B: 96/96) — numeric deltas zero.
- Emulator counters: lds/matrix/global/scalar identical across arms. **Falsifier 4 fired
  in part**: A's wave_instructions are −2.3 % (14,123,776 vs 14,459,072), not equal —
  mechanism identified statically before reading the counters' sign as anything but a
  bonus: the ×128 stride fuses mul+add into `v_lshl_add_u32`. The *semantic* claim
  ("addressing-only") survived — outputs byte-identical — but the falsifier as written
  ("a delta refutes addressing-only") was too strong: the delta is a consequence of the
  addressing change itself, in the compiler's favor. W=68: counters identical to base
  (×136 cannot fuse), as the stride analysis implies.
