# Step 1–2 — tile arithmetic and the written prediction

Written **2026-12-09T14:57Z**, before `work/variant-kernel.loom` existed and before any variant
compile. The base arm was re-measured at **2026-12-09T14:52:59Z → 14:53:18Z**
(`runs-base/bridge7.log`, `counter/base.counters.json`, private copy of the plugin output in
`counter/plugin-out-base/`) and reproduces the published baseline exactly: 14,459,072
wave-instructions over 144 workgroups × 8 waves, dispatch_id 9.

Predecessor documents, both read before this lane started:
`tools/c2/apu-ggu-instr-20261209/PREFILL-SPACE-CLOSED.md` (the named lever: *"a different tile
shape that raises work per load"* — this lane is that lever) and
`tools/c2/apu-ggu-instr-20261209/FINDINGS.md` / `work/counts.json` / `work/attr2.json` (the
per-iteration slot census). `LDS-BUDGET.md` in this directory records the Step-5 wall that shapes
which variant is legal.

## Step 1 — the arithmetic

**Shapes.** `staged_bytes(M,N,K) = 2·(M + G·N)·(K+8)` with `G = 2` gemms (gate + up) sharing the
A-tile, and `v_wmma per wave per iteration = (M/64)·(N/32)·G·(K/16)` for the 256-thread / 8-wave
family grid (4 row-groups × 2 col-groups, each wave owning `M/4` rows × `N/2` cols). Verified
against the deployed kernel: 36,864 B staged and 32 v_wmma per iteration, both measured
(`work/base-kernel.loom`, `counter/base.counters.json`). The full shape table and the 4,096 B
shortfall for the two-K-tile shape are in `LDS-BUDGET.md`; the variant chosen is **M=128, N=128,
K=64 → 55,296 B, 64 v_wmma per iteration** (the largest legal shape that reaches 64; the
M=256/N=64 twin is byte-identical in cost and also 64, but doubles the x path and leaves the
weight path alone — see §"why this shape" below).

**Where the 312 in-loop slots come from** (`work/counts.json`, in-loop column = executed slots per
iteration per wave; `work/attr2.json` holds the per-mnemonic site table):

| family | in-loop slots | the IR constructs that own them |
|---|---|---|
| vector | 148 | 2 × `low.invoke @g_nvfp4_deq16_low` (fp4 dequant: 16 `v_pk_mul_f16`, 18 `v_cndmask_b32`, 10 `v_or_b32`, 5 `v_lshrrev_b32`, part of the 25 `v_mov_b32`), 16 × `vector.fragment<rhs>` assembly (24 `v_perm_b32`), x/w/w2 address math (13 `v_lshlrev_b32`, 22 `v_and_b32`, `v_mad_u32_u24` 5) |
| lds | 56 | 24 LDS vector loads → **48** `ds_load_b128` (8 lhs fragments + 16 rhs fragments, 2 × 16 B each) and 3 LDS stores → **8** `ds_store_b128` (x 64 B, w 32 B, w2 32 B) |
| control | 42 | 23 `s_waitcnt` (one per ~2.7 memory ops), 3 `s_branch`, 3 `s_cbranch_scc0`, 10 `s_delay_alu`, 2 `s_barrier` |
| matrix | 32 | 32 `v_wmma_f32_16x16x16_f16` — 1:1 with the 32 `vector.mma` in the loop body |
| scalar | 26 | `s_add_u32` 9, `s_addc_u32` 4, `s_mov_b32` 5, 2 × `global_load_b64`-adjacent moves, `s_mul_i32` 3 |
| global | 8 | 4 `global_load_b128` (the 64 B x prefetch), 2 `global_load_b64` (the two dq payloads), 2 `global_load_u8` (the two nvfp4 block-scale bytes) |
| **total** | **312** | |

The **byte rule** the compiler applies (validated on the base, and the reason the padded-row
layout is charged per row): an LDS access costs `ceil(bytes/16)` `ds_*_b128` slots — a
`vector<16xf16>` load = 2, a `vector<32xf16>` store = 4. 24 loads × 2 + 3 sites → 8 stores
= 56 ✓ matches the census exactly. The **matrix rule** is 1:1 with `vector.mma` ✓ 32 = 32. Those
two rules are exact; everything else is scaled from the construct counts.

## Step 2 — the prediction

Normalizer, named: **executed instruction slots per v_wmma executed by a wave** (in-loop). Secondary
cross-check: **total dispatched wave-instructions for the S2 dispatch**, which the two arms cover
identically (both compute rows 0–1023 × cols 0–1151 of the same activation buffer).

| quantity | base | variant (M=128, N=128, K=64) | basis |
|---|---|---|---|
| v_wmma per wave-iteration | 32 | **64** | exact (formula above) |
| `matrix` | 32 | **64** | exact, 1:1 with `vector.mma` |
| `lds` | 56 | **92** | exact by the byte rule: 40 loads (8 lhs + 32 rhs) × 2 = 80; stores 4 (x) + 4 (w) + 4 (w2) = 12 |
| `vector` | 148 | **~250** (±25) | dequant 2 → 4 invocations (16 → 32 `v_pk_mul_f16` and the accompanying and/or/cndmask block), rhs fragment assembly 16 → 32 sites (24 → 48 `v_perm_b32`), x address math unchanged, w/w2 offset math +6 |
| `scalar` | 26 | **~30** | +4 (4 extra weight-offset definitions) |
| `control` | 42 | **~56** (±8) | `s_waitcnt` scales with memory ops: 62 → 100 accesses ⇒ 23 → ~37; branches/delay unchanged |
| `global` | 8 | **12** | x 4 unchanged + dq payloads 2 → 4 + block-scale `global_load_u8` 2 → 4 |
| **in-loop total** | **312** | **~504** (470–540) | |
| **slots per v_wmma** | **9.75** | **~7.9** (−19 %) | 504 / 64 |
| out-of-loop per wave | 1,390 | **~2,780** | epilogue doubles: 4 → 8 `vector.fragment.store<result>` blocks, swiglu math 1,133 → ~2,266 `vector` |
| per-wave total (36 iters + epilogue) | 12,622 | **~20,924** | 1.658× the slots for 2× the work ⇒ **0.83× per unit work** |
| S2 dispatch total | 14,459,072 | **~12.05 M** (11.4–12.9 M) | 72 workgroups × 8 waves × 20,924 ⇒ **−16.6 %** (range −11 % … −21 %) |

**Falsification, fixed now.** The lever *works* if the compiled variant's in-loop slots land at
≤ 560 (⇒ ≤ 8.75 slots per v_wmma). It is *refuted* at ≥ 624 in-loop (an exact doubling would mean
the compiler found no sharing at all), and *outright refuted* if in-loop-per-v_wmma ≥ 9.75. Between
561 and 623 the gain is real but smaller than predicted and the vector-family scaling model is the
thing that was wrong. A variant that fails to compile at 55,296 B would contradict
`probe/p55296.hsaco`, so it is not an expected outcome.

**Correctness gate for the variant** (so a slot win cannot be bought with wrong math): the variant
keeps the base's tile at K=64 and its accumulation order per output element is unchanged, so its
`act16.raw` must be **byte-identical** to the base run's `act16.raw` over the rows its grid touches
(rows 0–1023 × 1,152 cols = 2,359,296 B, sha256 recorded in `counter/`). Anything else and the
variant is a different computation, not a bigger tile.

## Why M=128/N=128 and not M=256/N=64 (identical cost, identical 64 v_wmma)

Both fit 55,296 B and both yield 64 v_wmma per iteration. M=128/N=128 leaves the **entire x path**
of the deployed kernel byte-identical — the 8 prefetched `vector.load`s of `vector<32xf16>`, the
`%x_stage_view[128x72xf16]` geometry, `%x_stage_row = workitem/2` and the whole loop-carried x
plumbing — and doubles only the weight axis (`%tn` 64 → 128, two 16-value column groups per weight
row instead of one, 4 rhs fragments per k-step instead of 2, 8 epilogue store blocks instead of 4).
M=256/N=64 instead keeps the weight path whole but rewrites the x prefetch (1 load of
`vector<32xf16>` per thread → 2), the row geometry (`%c128` → `%c256`, `%row_tile_count`,
`%wave_row` range 0–96 → 0–192, the `rowmap` views and the 128-thread `writer` predicate) and
`%inv_view[128x16xf32]` → `[256x16xf32]`. The N-axis edit touches fewer semantics that can silently
disagree with the reference kernel, so it is the one built.
