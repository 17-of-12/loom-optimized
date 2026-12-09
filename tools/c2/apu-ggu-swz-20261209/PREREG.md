# PREREG — apu-ggu-swz-20261209: the k^(r&7) swizzle at W=64 on the APU card

Window driver: `window.py` (adapted unchanged in mechanism from
`apu-ggu-lds-20261209/window.py`, whose window completed 96/96 rounds with 0 aborts).
Analyzer: `analyze.py` (same committed analyzer: 12 adjacent pairs per shape,
script-computed bar and sign test — no means of means, no hand reading).

## 1. Arms and pins

| | A (base) | B (swizzle) |
|---|---|---|
| program | live `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | `f12c8bf3c50d7493ae43dfd2ebfe129b8d382a219679077e4f8238e1589e8466` (`work/llm.variant-swz64.loom`) |
| m128i HSACO | `0453f54053981038dbc725bd4f0007daa4c5919e297facc031655a88dc282bfe` | `73579797f6671efb87b88dc407fb774e3ff9f8d6b1899924907870a81842e086` |
| m128i LDS | 36,864 B (W=72), tier 6, 37 % occ, 152 VGPR, limiting = amdgpu.lds | 32,768 B (W=64), **independent_tier 8 but limiting = amdgpu.vgpr: 208 VGPR, tier 7, 43 % occ, 0 spills** |
| bank behaviour | conflict-free (measured, previous window) | conflict-free by construction: phys_block = k ^ (r & 7), verified in ISA (§3) |
| deck | `~/loom-decks/inkling-apu-pool64-d3-rebased.json` (live, unchanged) | rendered from live deck, name/model.path only |

Both arms run the same live service mechanism on strix-play: unit argv with `--model`
replaced, units stopped per block, trap-armed restore, per-block program-sha verification
on the box before any scored round.

## 2. Design deviation — stated before the window, from the compile, not from hope

The settled design (`apu-ggu-lds-20261209/DESIGN-SWIZZLE.md`) predicted the swizzled
kernel lands at **tier 8 / 50 %** with all three access classes at 1.00x. The pre-card
compile gate **refutes the 50 %/tier-8 half**: the XOR makes every LDS address
lane-dependent and loop-invariant, and the compiler hoisted all 56 swizzled addresses
into registers — VGPR 152 → **208** (exactly 152 + 56), limiting resource
amdgpu.lds → **amdgpu.vgpr**, occupancy 50 % → **43 %**, residency tier 8 → **7**,
0 spills. The LDS footprint itself is still 32,768 B (`independent_tier: 8`,
`limiting: false` in the report).

The bank-behaviour half of the design stands: the swizzle is applied and conflict-free
(§3). The window therefore tests a **smaller, cleaner hypothesis than the design
intended**:

> H1: at fixed conflict-free bank behaviour (both arms), B's +16 % resident waves
> (37 % → 43 %) produces a measurable **prefill** gain in the gu kernel's share of
> throughput. Predicted direction: positive on pf12/pf78.

Predictions, per shape:

- **pf12, pf78** (t ≥ 64, m128i path): H1 signal. Gain bounded by the gu kernel's
  Amdahl share of prefill; the previous window measured the *bank* effect alone
  (W=64 linear, 8x contention) at median −50.6 %, 24/24 pairs. This window holds
  banks fixed and moves occupancy only.
- **dec32, dec132** (t < 64: split/combine family only, m128i not dispatched):
  **null controls**. Any sign-test verdict here is service chaos, not kernel effect;
  the analyzer reports it, the report reads it as a control.

If pf medians come out ≤ −bar with ≥9/12 negatives: REFUTED — and the refutation is
*not* the bank model (banks are identical by construction on both arms); it would mean
the occupancy gain does not convert, i.e. the gu kernel at these shapes is not
wave-count-limited. State that class explicitly in the report.

## 3. Pre-card gates (status at write time; final numbers pasted in REPORT.md)

1. **Patcher fail-closed**: 27/27 sites hit exactly
   (S1 x-store 4 blocks, S2 w-store 2, S3 w2-store 2, L1 8 x-load sites × 2 blocks,
   L2 16 w-load sites × 2 blocks); row index identified per site from the existing
   index expression (`%x_stage_row`, `%stage_row`, `%wave_row(+%lane_row)`,
   `%wrXX_f`); any miss aborts. `work/patch_ggu_swizzle.py`.
2. **Scoping**: `loom-kernel-diff` base vs variant: 279 defs, **278 byte-identical,
   1 differing** (m128i). The `inv_view` f32 round-trip (1 store + 2 fragment loads,
   once per workgroup, 4-block f32 rows) is left **linear by design** — enumerated,
   not skipped silently; it is self-contained (writer and reader agree) so it cannot
   change numerics.
3. **ISA check** (`work/isa_xor_check.py`, bounded backward dataflow trace):
   **56/56** `ds_load_b128`+`ds_store_b128` swizzled accesses carry XOR-derived vaddr;
   the 4 NO-XOR are exactly the inv_view drain stores. 34 `v_xor_b32` survive CSE over
   6 AND-7 mask producers. The address arithmetic is loop-invariant and was **hoisted
   out of the K-step loop** (the XOR cluster sits at 0x1190–0x125C, before the loop);
   nothing was folded away. Bank behaviour depends on the per-access physical address,
   not on where the arithmetic executes — hoisting does not change the answer, and is
   stated here because the task asked for it.
4. **Chain gate** (emulator, gfx1151, fixtures sha-identical to the committed base run):
   F1+F2 both ACCEPT, 9/9 controls REFUSE, all stage outputs **byte-identical to the
   base run** (previous window: A 40/40, B 96/96 files). S2 emulator stats must equal
   base's (observed mid-run: out=13/1149696 exact=1113943 max_abs=0.75, identical).
5. **Emulator counters**: base vs swz64, one dispatch each, identical inputs (chain
   F1/S2 case), fresh plugin-out per arm (`work/run_counters.sh`, adapted).

## 4. Window protocol (mechanism unchanged from the completed lds window)

- Blocks **A1 B1 B2 A2**, 6 rounds each; shapes pf12 (12K), pf78 (78K), dec32 (32K,
  256 tok), dec132 (132K, 256 tok); salt **leads** the prompt
  (`Reference marker <block> <shape> <round> qz7x4m. `), scored round with
  `cached_tokens > 1024` aborts the window (cache defect); pool abort at
  **60 GiB** committed of 64; HardwareFault (GCVM/page-fault/dmesg) hard-stops, no retry.
- Pairs per shape: (A1_r, B1_r) and (B2_r, A2_r), r = 1..6 → **12 adjacent pairs**;
  the two pair types have opposite temporal order so monotonic drift cancels.
- Decision by `analyze.py` only: bar 0.025 base, raise-only on A1 mad_ratio
  (trigger 0.0125, cap 0.10); PASS/REFUTED need median ≥ bar (or ≤ −bar) **and**
  ≥9/12 same-sign **and** exact one-sided binomial p ≤ 0.0161; else INCONCLUSIVE.
- Restore: EXIT/signal trap restores both units; final verify re-checks unit state,
  `/v1/models`, live program sha == `c8ab834b…`, probe391, dmesg. The d3 deck is
  never modified; the variant runs from a staged copy (`~/models/Inkling-attnv2-pool64-swz64`).
- Deadline 200 min; per-request timeout 1800 s.

## 5. What is proved where

- Equivalence: **L2 content-level at depth** — chain byte-identity is emulator-side,
  fixture-scoped, and does not cover service sampling or ≥8k-context reasoning text.
  The card window measures performance only; it makes no numerics claim beyond
  finish_reason/usage sanity and the probe.
- Bank behaviour: conflict-free is **by construction + ISA-verified**, not card-measured
  (the emulator gives no bank counters; a card profiler that sees LDS conflicts on this
  dispatch is not in the stack — docs/45).
- The occupancy numbers are compile-time facts (report JSONs), `tested` on the device
  only in the sense that the window runs the compiled code objects.