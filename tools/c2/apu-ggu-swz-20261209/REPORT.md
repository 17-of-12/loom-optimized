# REPORT — apu-ggu-swz-20261209: the k^(r&7) swizzle at W=64, applied and windowed

Task: apply the swizzle the calibrated bank model selected (`DESIGN-SWIZZLE.md`:
W=64, 32,768 B, phys_block = k ^ (r & 7) on every LDS access of
`g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i`), verify it is real in the ISA, pass the
pre-card gates, and run the A/B card window on strix-play. Worktree
`/home/austinsr/wt/swz2`, commits `69dc958` onward (see `git log` for the task chain).

## 1. What I did (commands, in order)

1. **Patch** — `work/patch_ggu_swizzle.py` (fail-closed, per-site row-index table):
   27 sites hit exactly (S1 x-store 4 blocks; S2 w-store 2; S3 w2-store 2; L1 8 x-load
   sites × 2 blocks; L2 16 w-load sites × 2 blocks). Row index taken from each site's
   existing expression (`%x_stage_row`, `%stage_row`, `%wave_row(+%lane_row)`,
   `%wrXX_f`); any count miss aborts. Variant program
   `work/llm.variant-swz64.loom` sha256
   `f12c8bf3c50d7493ae43dfd2ebfe129b8d382a219679077e4f8238e1589e8466`.
   Two fail-closed aborts happened before success (SSA-name collision rv00/rv01; a
   pre-existing `vector.slice` count) — both are the gate working, not defects.
2. **Scoping** — `scripts/loom-kernel-diff.py` base vs variant: **279 defs, 278
   byte-identical, 1 differing** (m128i). The `inv_view` f32 round-trip (1 store + 2
   fragment loads, once per workgroup, 4-block f32 rows) is left linear **by design** —
   writer and reader agree, so it cannot change numerics; enumerated in the patcher's
   site table, not skipped silently.
3. **Compile** — SDK 0.3.0, `--target=amdgpu:gfx1151`, report JSONs in `compile/`.
4. **ISA verify** — `llvm-objdump -d` + `work/isa_xor_check.py` (bounded backward
   dataflow trace of every `ds_load_b128`/`ds_store_b128` vaddr).
5. **Chain gate** — `work/moe_chain.py ../chain both --controls` against the committed
   base fixtures (inputs sha-verified identical, 16/16), 6-kernel compile set in
   `chain-compile/` (5 kernels byte-identical to base, S2 = swz64).
6. **Emulator counters** — `work/run_counters.sh`, chain F1/S2 case, base vs swz64.
7. **Card window** — `window.py` on strix-play (mechanism unchanged from the completed
   apu-ggu-lds window), blocks A1 B1 B2 A2 × 6 rounds, shapes pf12/pf78/dec32/dec132,
   salt-leading prompts, cache abort >1024, pool abort 60 GiB, trap-armed restore.

## 2. What I measured

### 2a. Compile table (the design's tier-8/50 % prediction is REFUTED at this gate)

| arm | LDS B | occ | limiting | VGPR | SGPR | spills | tier (residency) |
|---|---|---|---|---|---|---|---|
| base (W=72) | 36,864 | 37 % | amdgpu.lds | 152 | 40 | 0 | 6 |
| W=64 linear (prev window) | 32,768 | 50 % | amdgpu.lds | 152 | 40 | 0 | 8 |
| **swz64 (this window)** | **32,768** (`independent_tier: 8`, `limiting: false`) | **43 %** | **amdgpu.vgpr (208)** | **208** | 40 | **0** | **7** |

The XOR makes every LDS address lane-dependent; the compiler hoisted the address
arithmetic into registers — 152 + 56 addresses = 208 exactly. Occupancy is 43 %, not
the 50 % the design predicted; the LDS footprint itself is still tier-8 sized.

### 2b. ISA verification (`/home/austinsr/swz2-isa-check.txt`, listing `/home/austinsr/swz2-swz64.isa`)

- Instruction inventory identical to base: 48 `ds_load_b128` + 16 `ds_load_b32` +
  12 `ds_store_b128` + 32 `v_wmma_f32_16x16x16_f16`.
- **56/56** swizzled accesses (48 b128 loads + 8 b128 stores) carry XOR-derived vaddr
  (bounded trace, depth 12, def-index cycle guard). The **4 NO-XOR are exactly the
  `inv_view` drain stores** (left linear by design).
- 34 `v_xor_b32` survive CSE over 6 AND-7 mask producers.
- **Loop placement (the task's "moved it out of the loop" clause):** the store side
  (27 XORs) is hoisted into the prologue (0x1190–0x125C, before the first ds at
  0x14D4). The load side uses **one** per-wave mask — every row base in this kernel is
  16-aligned, so all row classes reduce to `(lane%16)&7` — with 7 block XORs
  (0x1A10–0x1CC8) **inside** the K-loop region, interleaved with the 48 loads
  (0x1A50–0x1E8C) and the 32 wmma (0x1B3C–0x1F14). The per-load address adds
  re-execute per K step. Physical addresses — hence bank behaviour — are identical
  either way; the instruction cost is real and quantified in 2d.

### 2c. Chain gate (emulator, gfx1151) — `records/chain-record.json`

- Program sha pinned `f12c8bf3…`; harness fixtures sha-identical to the committed base
  run (16/16 inputs).
- **F1: ACCEPT, F2: ACCEPT**; S2 stats identical to base
  (out=13/1149696, bound=0, exact=1113943, max_abs=0.75, cov sat/mid/lin
  10742/206969/931985); S3/S4/S5 likewise (s64i/gdn HSACOs byte-identical to base, so
  their stages are base runs by construction).
- **9/9 controls REFUSE** (F1: N1, N2, N4, N5; F2: N1–N5; all `expect REFUSE → got REFUSE`).
- **142/142 stage output files byte-identical to the committed base run** (both
  fixtures, one pass; the previous window counted 40/40 + 96/96 per variant run).

### 2d. Emulator counters (`counter/{base,swz64}-S2.counters.json`, 144 wg × 8 waves both arms)

| counter | base | swz64 | Δ |
|---|---|---|---|
| wave_instructions | 14,459,072 | 19,181,056 | **+32.7 %** |
| families/vector | 7,383,328 | 11,477,472 | +55.4 % |
| families/control | 1,853,632 | 2,475,712 | +33.6 % |
| families/scalar | 1,168,128 | 1,173,888 | +0.5 % |
| families/matrix (wmma) | 1,327,104 | 1,327,104 | 0 |
| families/lds | 2,343,168 | 2,343,168 | 0 |
| families/global | 383,712 | 383,712 | 0 |
| vgprs | 152 | 208 | +56 |
| wall_seconds_host_sim | 17.01 | 18.05 | host sim time, not a device claim |

+4,099 instr/wave ≈ 114/iteration × 36 K-steps — the per-iteration load-side address
recomputation of 2b. LDS and matrix counts unchanged: same accesses, same wmma.

### 2e. Card window (strix-play, 07:25–08:30 UTC, `results/`)

96/96 rounds ok, **0 aborts** (0 cache violations, pool peak 47.66 of 60 GiB abort,
dmesg clean), final verify ok: both units active, live deck sha `6db07d0a…` unchanged,
live program sha back to `c8ab834b…`, fresh probe answers 391. Pins at launch:
window.py `c1f70c1c…`, PREREG.md `0e9e6f41…` (`results/pins.json`).

Analyzer output (`results/decision.json`, script-computed, no hand reading):

| shape | n | median rel | bar | pos/neg | p_slower | verdict |
|---|---|---|---|---|---|---|
| pf12 | 12 | −0.0076 | 0.025 (base; A1 mad 0.0006) | 0/12 | 0.0002 | INCONCLUSIVE |
| pf78 | 12 | −0.0059 | 0.025 (base; A1 mad 0.0009) | 0/12 | 0.0002 | INCONCLUSIVE |
| **pf-pooled** | **24** | **−0.0074** | — | **0/24** | **2⁻²⁴ ≈ 6e-8** | **INCONCLUSIVE** |
| dec32 (control) | 12 | −0.0182 | 0.10 (raised; A1 mad 0.0512) | 5/7 | 0.387 | INCONCLUSIVE |
| dec132 (control) | 12 | −0.0347 | 0.0317 (raised; A1 mad 0.0158) | 3/9 | 0.073 | INCONCLUSIVE |

0 invalid pairs. Decode text cross-check: 12/12 mismatches on both decode shapes —
service/sampling chaos, same as the previous window (the chain gate proves the kernel
outputs byte-identical, so the text divergence is not the kernel).

Reading, per the pre-registered rule: the prefill direction is statistically real
(24/24 negative, sign p ≈ 6e-8) but the magnitude (−0.74 % median) is **below the 2.5 %
bar**, so the verdict is INCONCLUSIVE — direction consistent, effect too small to ship.
The decode controls behaved like controls: dec132's −3.5 % median (9/12 negative but
p = 0.073) is metric drift on a shape where the patched kernel is not even dispatched,
consistent with trap 21's ~2.5 % within-session repeatability.

## 3. What I conclude

1. **The swizzle is applied and real** — `tested`: 27/27 sites patched fail-closed,
   56/56 swizzled LDS accesses XOR-derived in the ISA, chain outputs 142/142
   byte-identical to base (emulator, fixture scope). Scope: emulator + fixtures, not
   the service; ≥8k-context reasoning text is not reproducible on this service by
   measurement (AGENTS addendum), and this window makes no numerics claim beyond that.
2. **The design's tier-8/50 % prediction is refuted at the compile gate** — the XOR
   addressing costs 56 VGPRs (152 → 208), flipping the limiting resource to VGPR:
   tier 7, 43 % occupancy. The LDS footprint is still 32,768 B (independent_tier 8),
   but the tier is unreachable as compiled. `tested` (compile reports, static).
3. **The reachable variant is net-negative on prefill** — 24/24 pairs slower, median
   −0.74 %, sign p ≈ 6e-8, magnitude below bar → INCONCLUSIVE per PREREG. The +16 %
   resident-wave gain did not convert; the +33 % wave-instruction cost (emulator
   counters, §2d) slightly outweighs it. `tested` (card, A/B/B/A, 12 pairs/shape).
4. **This is not a refutation of the bank model.** Banks are conflict-free on both
   arms by construction (ISA-verified); the model's 1.00x prediction is untouched.
   What failed is the *occupancy lever*: at 12K/78K the gu kernel is not
   wave-count-limited in a way +16 % waves can exploit, and the instruction cost is
   real. Per PREREG §2's classification: the occupancy gain does not convert against
   the instruction cost.
5. **SHIP verdict: no.** The swizzle as designed does not ship — no gain, consistently
   slightly negative, and the tier-8 form the design targeted is unreachable as
   compiled. The previous window's −50.6 % (W=64 linear, 8x bank contention) stands as
   the bank-effect measurement; this window's −0.7 % is the occupancy-vs-instruction
   net with banks held fixed.

## 4. What I could not determine

- **The occupancy/instruction-cost split.** The two terms moved together (+16 % waves,
  +33 % instructions); no single-kernel window varies one alone. A form with the same
  swizzle but fewer in-loop address computations is not expressible as an IR-level
  change I could justify under "the design is settled" — the compiler's register
  allocation is not directly steerable from Loom IR.
- **Device-side bank conflicts.** The emulator gives no bank counters and no profiler in
  the stack sees LDS conflicts on this dispatch (docs/45). Conflict-free is proved by
  construction + ISA only (`tested` statically; `not_attempted` on device counters).
- **Any decode effect.** The controls are under-powered by construction (bars raised to
  3.2 %/10 % by the mad rule); dec132's −3.5 % is drift, not signal, and the design
  predicts no decode effect anyway (m128i not dispatched at t < 64).

## Friction

Unclear directions:   the task line "Restore the d3…" arrived truncated; I read it as
   restore-the-live-d3-deck-state, which the driver satisfies (the live deck is never
   modified, only read to render the variant deck; final verify re-checks its sha and
   probe391).
Surprising defaults:  the compiler hoisted all 56 swizzled addresses into VGPRs
   (152 → 208) and silently dropped the design's tier-8 residency to tier 7 — only the
   pre-card compile gate caught it; the design doc's "1.00x, tier 8" line has no
   register-cost term. Also: `moe_chain.py` treats any unknown argv as a workdir —
   `--help` ran a full default chain and overwrote the previous window's
   chain-record.json (restored via git; see findings).
Missing tooling:      no LDS bank-conflict counter anywhere in the stack (emulator or
   docs/45 profilers) — conflict-free is provable only by construction + ISA here; and
   `loom-compile` reports no per-iteration placement, so the in-loop-vs-hoisted answer
   took a manual ISA dataflow trace plus the dynamic counter delta.

## Pre-existing findings

1. `moe_chain.py` has no argv validation — `--help` (or any stray token) is taken as a
   workdir path and the run proceeds, overwriting `records/chain-record.json` —
   `apu-ggu-lds-20261209/work/moe_chain.py` — restored this session via git checkout;
   still unfixed.
2. `analyze.py`'s docstring header still names `apu-ggu-decode-interleave-20261209`,
   two windows back — `apu-ggu-lds-20261209/analyze.py` — stale name propagated
   through copies; fixed only in this window's copy.
3. dec32's A1 mad_ratio was 0.0512 (bar raised to the 0.10 cap) while prefill's was
   0.0006–0.0009 — the 32K decode metric is ~50x noisier than prefill on this service;
   any future window using dec32 as a *signal* shape (not control) should budget for it.
