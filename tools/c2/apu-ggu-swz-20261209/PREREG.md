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
(§3). **Amendment, before the window runs, from the pre-card emulator counters:** the
swizzle also carries an **instruction cost**. The store-side address arithmetic (27
XORs) is hoisted into the prologue; the load side uses one per-wave mask (every row
base in this kernel is 16-aligned, so all row classes reduce to `(lane%16)&7`) with 7
block XORs **inside the K-loop region**, and the per-load address adds re-execute per
K step. Measured on the emulator (chain F1/S2 dispatch, identical inputs, 144 wg × 8
waves): wave_instructions **14,459,072 → 19,181,056 (+32.7%)**, vector family
**+55.4%**, control +33.6%; matrix (wmma) and lds family counts **unchanged**; the
+4,099 instr/wave ≈ 114/iteration × 36 K-steps matches the per-iteration address
recomputation. The physical addresses — hence bank behaviour — are identical either
way; hoisting/rematerialisation changes instruction count, not where data lands.

The window therefore tests a hypothesis with **two competing terms**, not one:

> H1: at fixed conflict-free bank behaviour (both arms), B's +16 % resident waves
> (37 % → 43 %) is weighed against B's +33 % wave-instruction cost in the gu kernel.
> The net direction is **not predicted** — it is the measurement. If the gu kernel at
> these shapes is wave/latency-limited, B wins; if it is issue-limited, B loses.

Predictions, per shape:

- **pf12, pf78** (t ≥ 64, m128i path): H1 signal — the net of occupancy gain vs
  instruction cost. Bounded above by the gu kernel's Amdahl share of prefill; the
  previous window measured the *bank* effect alone (W=64 linear, 8x contention) at
  median −50.6 %, 24/24 pairs. This window holds banks fixed and moves occupancy and
  instruction count together.
- **dec32, dec132** (t < 64: split/combine family only, m128i not dispatched):
  **null controls**. Any sign-test verdict here is service chaos, not kernel effect;
  the analyzer reports it, the report reads it as a control.

If pf medians come out ≤ −bar with ≥9/12 negatives: REFUTED — the refutation is *not*
the bank model (banks are identical by construction on both arms); it would mean the
occupancy gain does not convert against the instruction cost, i.e. the gu kernel at
these shapes is issue-limited, not wave-limited. State that class explicitly in the
report. If pf medians come out ≥ +bar with ≥9/12 positives: the occupancy conversion
wins and the instruction cost is acceptable — a SHIP-relevant result despite the
deviation from the design's tier-8 prediction.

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
   6 AND-7 mask producers. Structure (address-ordered): the 8 swizzled stores and their
   27 XORs sit in the prologue (0x1190–0x125C, before the first ds at 0x14D4); the 48
   b128 loads sit in the K-loop region (0x1A50–0x1E8C, interleaved with the 32 wmma at
   0x1B3C–0x1F14) and their mask (0x19EC) + 7 block XORs (0x1A10–0x1CC8) are **inside**
   that region — the load-side address adds re-execute per K step. Bank behaviour is
   unaffected by where the arithmetic executes (the physical address per access is the
   same); the instruction cost is real and is quantified by the emulator counters (5),
   which the task's "moved it out of the loop, say so" clause requires me to report:
   part of the swizzle arithmetic is in the loop, and it costs +32.7 % wave instructions.
4. **Chain gate** (emulator, gfx1151, fixtures sha-identical to the committed base run):
   F1+F2 both ACCEPT, 9/9 controls REFUSE, **142/142 stage output files byte-identical
   to the committed base run** (previous window counted per variant run: A 40/40,
   B 96/96; this run covers both fixtures in one pass). S2 emulator stats equal base's
   (out=13/1149696 exact=1113943 max_abs=0.75, identical coverage).
5. **Emulator counters** (`counter/{base,swz64}-S2.counters.json`, chain F1/S2 case,
   144 wg × 8 waves both arms): wave_instructions **+32.7 %**, vector +55.4 %,
   control +33.6 %, scalar +0.5 %; **matrix and lds families unchanged**; vgprs
   152 → 208 (matches the compile report); wall_seconds_host_sim 17.01 → 18.05 (host
   simulation time, not a device claim).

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