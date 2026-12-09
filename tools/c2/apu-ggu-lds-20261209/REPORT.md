# REPORT — apu-ggu-lds-20261209: the gu m128i LDS padding / occupancy trade

## What I was asked

The lead the rejected decode-interleave variant left: `g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i`
is LDS-bound (36,864 B, tier 6, 37 %); −4,096 B reaches tier 8; the 72-wide (+8 f16/row)
padding costs exactly 4,096 B. Drop or reshape the padding → gain tiers → pay the bank
conflicts. One technique, measured; predict before changing; card window only if the
pre-card gates are clean; restore the live d3 deck.

## What I did

1. **Prediction committed before any variant existed** (`PREDICTION.md`, commit `96c0683`):
   LDS layout from the text (3 tiles, padding cols never accessed — addressing-only change);
   ISA-verified access map (48 `ds_load_b128` + 32 wmma + 8 stores/iter; row stride is a
   static immediate, `0x90`); brute-forced bank loads for every width 64-80. Result:
   balanced strides are ≡0/2 (mod 4) in words → W=72 (base) and W=68 (2 accesses/bank,
   ideal); **W=64 concentrates 16 accesses on 4 banks (8× ideal) but is the only width
   under the 32,768 B tier cliff** (4 WG/CU × 32,768 = 128 KiB; base report's
   `reduction_units_to_next_better_tier=4096` agrees). W=68 = 34,816 B → tier 6, no gain.
   The trade space is fully enumerated: drop (tier 8 + 8× contention) or keep/reshape
   (balanced, tier 6); nothing in between gains a tier.
2. **Patcher** `work/patch_ggu_lds.py` (fail-closed, boundary-guarded): variant A `80c25b2f…`
   (W=64), variant B `8ccaee11…` (W=68). `loom-kernel-diff`: 278/279 defs byte-identical,
   exactly m128i differs, constants + view annotations only.
3. **Pre-card gates** (venus, SDK 0.3.0, gfx1151): compile table below; ISA stride receipts
   (base `v_mul_u32_u24 0x90` → A fused `v_lshl_add_u32 …,7,…` → B `0x88`; 32/48/12 counts
   identical); MoE chain harness both variants (9 negative controls each); emulator counters
   (one F1/S2 dispatch per arm).
4. **Card window** (strix-play, `PREREGISTRATION.md` sha-pinned before launch): ABBA 4 blocks
   × 6 rounds × 4 shapes, salt-leading prompts, 96/96 rounds `cached_tokens=0`, pool abort
   60 GiB (peaks 42.5-46.3, never approached), analyzer by script. Arm B = **W=64 only** —
   W=68 is tier- and balance-identical to base, so a card run on it measures noise (stated
   in the preregistration, not measured). 77 min, 0 aborts, final verify all-ok.

## What I measured

Compile (gfx1151, `compile/*.report.json`):

| arm | LDS B | occ | tier→next | VGPR | SGPR | spills | limiting |
|---|---|---|---|---|---|---|---|
| base `0453f540…` | 36,864 | 37 % | 6→8 | 152 | 40 | 0 | amdgpu.lds |
| A W=64 `8396f307…` | **32,768** | **50 %** | **8**→9 | 152 | 40 | 0 | amdgpu.lds |
| B W=68 `540c2121…` | 34,816 | 37 % | 6→8 | 152 | 40 | 0 | amdgpu.lds |

Chain gate (`records/chain-record-{A,B}.json`): both **F1+F2 ACCEPT**, 9/9 controls REFUSE,
inputs sha-identical to the committed base run, **all output files byte-identical**
(A 40/40, B 96/96) — numeric deltas **zero**. Emulator counters: lds/matrix/global/scalar
identical across arms; **A −2.3 % wave_instructions** (14,123,776 vs 14,459,072) — the ×128
stride fuses mul+add into `v_lshl_add_u32` (statically confirmed; bonus, outputs unchanged —
this fired PREDICTION falsifier 4, whose "counters must be equal" was too strong; the
semantic addressing-only claim survived). No bank-conflict counter exists in the emulator.

Card window (`results/decision.json`, 12 adjacent pairs/shape, rel = (A−B)/A, + = variant faster):

| shape | A median | B median | median rel | signs | bar | verdict |
|---|---|---|---|---|---|---|
| pf12 (wall) | 5.098 s | 7.988 s | **−0.5678** | 0/12 | 0.025 | **REFUTED** |
| pf78 (wall) | 42.763 s | 61.588 s | **−0.4403** | 0/12 | 0.025 | **REFUTED** |
| pf-pooled | — | — | **−0.5060** | 0/24 | 0.025 | **REFUTED** |
| dec32 (ms/tok) | 21.22 | 20.63 | +0.0126 | 8/12 | 0.0329 | INCONCLUSIVE |
| dec132 (ms/tok) | 30.46 | 31.16 | −0.0315 | 5/12 | 0.0328 | INCONCLUSIVE |

Pooled sign test P(24/24 | null) = 2⁻²⁴ ≈ 6e-8. Bars: prefill base 0.025 (A1 mad_ratio
0.0013/0.0011); decode raised 0.0329/0.0328 (A1 mad_ratio 0.0165/0.0164, raise-only rule).
Per-arm spread < 1 % on prefill across all 24 rounds/arm. Cross-check (recorded, not gating):
decode text sha mismatch 23/24 pairs — unattributable (same open item as decode-interleave;
the chain gate proves byte-identical emulator outputs, so this is service/sampling chaos at
T=1.0, not a kernel-output difference the fixtures could see).

## What I conclude

- **The variant is refuted on prefill, unanimously**: `tested`, strix-play, live d3 deck,
  `80c25b2f…` vs `c8ab834b…`: 24/24 pairs slower, median −50.6 % (pf12 −56.8 %, pf78
  −44.0 %), p ≈ 6e-8. Decode rates: no effect (both INCONCLUSIVE).
- **The named mechanism held**: dropping the padding buys tier 6→8 (+33 % resident waves)
  and loses conflict-free LDS access on all 48 tile loads/iter (8× per-bank concentration,
  predicted pre-change). End-to-end +44-57 % prefill with the gu family at 15-21 % of
  prefill busy (decode-interleave prereg) implies the gu kernel ran ≈3.7-3.9× slower —
  consistent with 8× load-side serialization Amdahl-bounded by the kernel's non-LDS work.
- **The +8-f16 padding is worth 44-57 % of prefill time on this kernel.** The compile
  report's "LDS-bound, −4,096 B → tier 8" is a correct resource diagnosis and the wrong
  remedy: the residency model has no bank-conflict term, and occupancy is not this
  kernel's binding constraint. No deployment; do not re-attempt without new evidence.
- **The reshape space is closed pre-card**: W=68 is balance-identical and tier-identical
  to base (34,816 B, 2,048 B short of the cliff, unreachable by any balanced stride);
  W=66/70 are 2×/1.5× contention and also tier 6. Drop-or-keep is the whole trade.

## What I could not determine

- **Per-kernel card attribution** of the −50 %: end-to-end walls only (docs/45 stack needs
  a separate instrumented window). The mechanism is ISA + emulator + end-to-end supported,
  not card-proved at kernel granularity.
- **The 23/24 decode-text mismatches**: no within-arm text control in this design; the
  decode-interleave window's 24/24 remains equally unattributed.
- Whether the ×128 shift-fusion bonus (−2.3 % wave instr) would matter for any variant
  that survives the contention cost — none does.

## Friction

Unclear directions: the brief's variant-B examples ("40-wide or 68-wide") — 40-wide cannot
hold a 64-f16 row; picked 68 from the access pattern (the unique balanced stride < 72) and
proved it tier-neutral, so it got no card arm.
Surprising defaults: the compiler fuses ×128 mul+add into one `v_lshl_add_u32` — an
"addressing-neutral" change was not instruction-neutral (−2.3 % wave instr, in the
variant's favor); my own falsifier caught it and the prediction doc records the correction.
Missing tooling: no bank-conflict counter in the emulator (confirmed again) — this trade is
only resolvable on a card; no per-kernel card timing without a separate instrumented window.

## Pre-existing findings

1. The 72-wide +8-f16 padding pattern also exists in `g_gemm_bf16_store_m128_n64`
   (`llm.loom:779`) and `g_moe_gdn_nvfp4_sc_f16o_k1152_m128i` (`:3251`) — the same
   trade enumeration applies to them; unexplored, and this window's result predicts the
   same refutation if their padding is load-bearing.
2. s64i sibling: 27,648 B, already tier 8 (50 %); dropping its padding (→23,552 B) might
   reach a higher tier — untested and, per this window, likely harmful; recorded so the
   "reduce LDS" hint is not inherited for it.
3. The compile report's residency section cannot express this trade (no bank-conflict
   term): it printed "−4,096 B → tier 8" as an improvement for a change that costs 50 %
   of prefill — a doc-shaped trap for the next agent.
4. Decode-text cross-check mismatch (23/24 here, 24/24 in decode-interleave) remains
   unattributable — no within-arm text control in the window machinery.
5. strix-play now retains two inert staged variant packages (`Inkling-attnv2-pool64-gguil`,
   `Inkling-attnv2-pool64-lds64`, ~18 GB each) + decks; deletion pending orchestrator.

## What this closes, and the one thing it leaves open

**Closed:** the padding/occupancy trade. The padding is worth **44-57 % of prefill time**; without it the
gu kernel is 50.6 % slower end to end. The reshape space is also closed pre-card: W=68 is
balance-identical to the base (2 accesses/bank, ideal) but still 34,816 B and still tier 6 — 2,048 B
short of the 32,768 cliff — and W=66/70 are worse on both axes. Drop-or-keep is the whole trade; keep wins.

**Open:** permutation. The base's padding is doing conflict avoidance *by stride*. The untested
alternative — the other half of AMD's "LDS padding versus permutation" — is an XOR swizzle on the
physical address, which is conflict-free at **any** tile size and would therefore let a 32,768 B tile
reach tier 8 without paying the conflict cost that produced this refutation. That is the next
experiment this window creates, and it is a different mechanism, not a different width.

