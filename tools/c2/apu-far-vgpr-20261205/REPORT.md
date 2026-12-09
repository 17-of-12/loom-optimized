# apu-far-vgpr-20261205 — far-kernel occupancy recovery: compile-only candidates

**Task**: recover `g_ink_attention_flash2_far` from 37 % to the donor's 43 % (VGPR 238 → ≤216,
tier 6 → 7). Compile-only, no card. ≥2 fail-closed IR candidates in order (a) convert-later,
(b) convert-in-halves, (c) recompute-addresses.

**Result**: both built candidates **missed**; the target is not reachable by IR edits inside the
candidate family. Measured: baseline 238, (a) 256, (b) 240, needed ≤216. The donor's 200 comes
from two things IR cannot express: the f16 arena (no chain at all) and allocator-materialized
scratch spills of the loop carry.

## 1. What the report says (item 1)

From `apu-far-port-20261205/work/compile-f/f16.g_ink_attention_flash2_far.report.json.gz`
(re-verified by fresh compile here, `cand-base.*`, identical):

- `limiting_resource = amdgpu.vgpr`; `reduction_units_to_next_better_tier = 22` (238 raw − 216;
  **22, not 38** — 38 is the delta vs the donor's 200; 22 is what tier 7 needs).
- Residency row 1: `pool_units 1536` (VGPR/SIMD), `allocation_granularity 24`, `units 238`,
  `rounded_units 240`, `independent_tier 6`, `next_better_tier 7`. Tier 7 needs rounded ≤216
  (1536/7 = 219.4 → granularity 24). LDS 18,944 B → 19,456, tier 16, `limiting false`; SGPR 62 →
  128, tier 16; wave slots not binding.
- Allocation high-water: **ours 238 at `kl1_s1_2`** (K-fragment concat, 8u, base 230),
  `active_storage_lease_blocker_count 9 / _units 36`, assignment blockers 57/210u. **Donor 200 at
  `vl_s1_2_0`**, lease blockers 6/24u, assignment blockers 48/240u. Scheduled peaks: ours 206
  @1596 (50 values), donor 184 @1735 (42). Allocation = peak + overhead: 206+32=238, 184+16=200.
- Peak composition (vgpr origin rows @ peak): ours 206 = `concat qf0` 96u/13v + `block-argument`
  67u/11v + `copy` 16u/2v + `select.mask.b32` 12u + `workgroup.load.u128` 4u + alu 11u; donor 184
  = `concat qf0` 88u/11v + `matrix.wmma` 64u/8v + `workgroup.load` 8u + `global.load nr1` 4u +
  alu ~24u + `block-argument` 1u. Delta +22 = copy +15, select +7, concat +8, donor loads −8, alu
  −2, accumulator attribution +2. **No conversion/fp8 origin at either peak** — chain intermediates are not live at the allocation peak.
- Donor spills (`ref.*`): `materialized_spill_storage 16 / 76 B`, `stores 17 / 80 B`, `reloads 21 / 96 B`. Ours: all zero.

## 2. Where the 38 VGPRs are (item 2)

Listings `far_armf.s` (loop 0x2D44–0x41FC, 865 body instrs, 208 opaque `.long`) / `far_donor.s`
(loop 0x27EC–0x3724); cyclic two-pass liveness upper bound (`live_range.py`).

- **Chains**: 4 `vector.extf` × 113 low-level ops (`source_low`, plan
  `fp8_packed_bf16_decode_repair_zero_subnormal_nan`; no native fp8 cvt on gfx1151 → `v_bfe_u32`
  + `v_cvt_f16_f32_e32`, 192 each in the listing, + repair selects). In-loop: nr0 = b64 load
  **0x30A0** → carry **v64–v67** at 0x3404–0x3420; nr1 = b64 load **0x33AC** → **v68–v71** at
  0x37C0+; both interleaved with the MMA window, all 16 conversions in flight across it.
  **Carry** %r0/%r1 = v64–v71 (8 VGPR f16), live from chain completion to the next iteration's
  `ds_store_b128` at **0x2D7C/0x2D84**.
- **MMA-window liveness** (0x3798–0x41F4): ours **86 regs** vs donor **69** = ~64 Q-fragment
  (loop-invariant) + v64–v67 carry + ~19 chain-input constants in VGPRs (v101,v102,v104,v107,
  v110,v111,v113,v116–v119,v159–v167 — strides/masks the chains consume); donor = 64 Q-fragment + 5 invariants, no carry, no chain.
- **Address arithmetic: recomputed, not cached** — `v_add_co_ci_u32_e64 v11, s4, v189, v185, s4`
  immediately before each b64 load (**0x3098**, **0x3394**); only loop-invariant `%ld_base0` (s4)
  survives. → **candidate (c) is the status quo; zero headroom.**
- **Carry is dead at the peak**: block-argument row @1596 = first_token + a0–a7 + m + l (67u); no
  carry/conversion origin. The chain's cost is *scheduling footprint*: +22 peak packing, +16 overhead residual (32 vs 16).
- **Donor's structural tricks**: (i) f16 arena — `far_ref.llm:273/399` load `view<8xf16>`, zero
  extf; (ii) carry through scratch — `scratch_store_b128 v[36:39] → off 16` at **0x2E90**,
  `scratch_load_b128 → v[72:75]` at **0x3718** (tail, after s_barrier); carry in VGPRs only ~8
  instrs around the back-edge. Allocator policy (17 st/21 ld); Loom IR has no private scope (`buffer.alloca` only `<global>`/`<workgroup>` program-wide).

## 3. Candidates built and measured (item 3)

`compile.sh` (loom-compile 0.3.0, `--target=amdgpu:gfx1151 --format=amdgpu-hsaco --compile-report=details`, timeout 900). Fresh baseline reproduces the port window: 2,160 instrs / 13,712 code B / 238-240 VGPR / 37 % / 2311 nodes.

| variant | patch | VGPR raw/rounded | occ | res/SIMD | to tier 7 | sched peak | nodes | spills |
|---|---|---|---|---|---|---|---|---|
| baseline arm F | — | **238 / 240** | 37 % | 6 | 22 | 206 | 2311 | 0 |
| donor ref | — | 200 / 216 | 43 % | 7 | 0 | 184 | 1991 | 16u/76B |
| **(a) convert-later** | `patch_vgpr_a.py` | **256 — REJECTED** | — | 5 | — | — | — | — |
| **(b) convert-in-halves** | `patch_vgpr_b.py` | **240 / 240** | 37 % | 6 | 24 | 208 | 2400 | 8u/32B |

- **(a) carry fp8, decode at point of use** (`arm_f_a.llm` c1eb0b2d): iter_args →
  `vector<8xf8E4M3>` (4 VGPR vs 8); extf moved into is_k/is_v branches before the consuming
  stores. Gate refused: `error [AMDGPU/052]: … requires at least 6 resident waves per SIMD, but
  final resources admit 5 (SGPRs=56, VGPRs=256, LDS=18944 bytes, limiting resource='amdgpu.vgpr')`.
  **Killed by +18** — the loop head is already a pressure hotspot (K/V staging + address math + fragment loads); the 226-op decode there raises the peak. SGPR 62→56.
- **(b) halved decode** (`arm_f_b.llm` 858b1555): each row → 2×4-element `view<4xf8E4M3>` loads
  at +0/+4 + 2×4-element extf; four `vector<4xf16>` halves carried; `vector.concat<0>` recombines
  at loop head so K-stores and the V-interleave see byte-identical vectors. The packed plan fires
  on 4-element input too: **65 ops × 8 sites = 520 > 452** (130/row > 113), +4 b32 loads → +89
  nodes, peak 206→208, an 8-unit materialized spill (tier unchanged), lease blockers 10/40u. Peak
  composition unchanged (concat 94, block-arg 67, copy 17, select 12) — **confirms the peak is
  MMA-region packing, not chain live set. Killed by +2.**
- **(c)**: status quo (above). Nothing to build.
- **Analyzed, not built — LDS double-buffer, tail store** (carry leaves VGPRs): best case −8u
  (the carry) → ~230, still >216 (carry dead at peak anyway); +18,944 B LDS (residency unverified at that size); pipeline rewrite. Ruled out by arithmetic.

## 4. What I conclude

- The premise's accounting is right (238 vs 200; 240 vs 216 rounded = tier 6 vs 7, one resident
  subgroup) but its remedy is wrong: **the 38 VGPRs are not a movable live set.** The chain is not
  live at the allocation peak; the delta is MMA-region packing inflation (+22: copy/select/concat)
  plus allocator overhead (+16), both from the chain's scheduling footprint. Moving (a: 256) or splitting (b: 240) it moves pressure onto hotter ground.
- **43 % is unreachable for the fp8-arena kernel by compile-only IR edits in this candidate
  space.** The donor's 200 is bought with the f16 arena (the port deliberately traded occupancy
  for arena capacity — this is that trade showing its price) and allocator scratch-spills IR cannot express (no private scope in Loom IR).
- Real levers, outside this task's scope: (i) SDK — cheaper fp8 decode plan (the
  `_repair_zero_subnormal_nan` repair selects are a substantial share of 113 ops/site; no
  IR-visible knob — key absent from SDK binary/library strings) or a spill heuristic that materializes a donor-style carry spill; (ii) design — accept 37 % for fp8 capacity, or the donor's f16 arena.
- Vocabulary: baseline/donor = `tested` (compiled; reports measured; baseline hsaco
  b7dd6dc7beb9b3be…). (a) = `tested` (rejected at gate; number from gate message). (b) = `tested`
  (compiled; hsaco 7a435f34d3e47ab6…). Equivalence of (a)/(b): `unsupported` — not emulated (L1
  emulator here covers only `g_ink_far_zero`); both by-construction byte-identical (same 8 bytes/row, per-element decode, order-restoring concat) but moot: occupancy dead ends.

## 5. What I could not determine

- Composition of the +32 overhead residual (donor +16) — reports expose high-water lease blockers but not the overhead breakdown; whether chain restructuring could shrink it is unknown (b moved it the wrong way).
- Whether a cheaper fp8 decode plan exists or is selectable (no knob found); whether the 4-element extf's 65-op lowering is per-element identical to the 8-element one (no L1/L2 run — moot for occupancy).
- Whether an IR change could *trigger* donor-style allocator spill — not attempted: voodoo.

## Friction
Unclear directions: the task framing ("find the 38 VGPRs the chain keeps alive") presumes a recoverable live set; measurement shows the chain is dead at the allocation peak — amend the architect's diagnosis before more windows chase live-set rewrites here.
Surprising defaults: loom-compile's AMDGPU/052 residency gate rejects sub-residency artifacts before writing any resource report — fail-closed is right, but a rejected candidate then leaves no pressure data to learn from.
Missing tooling: no IR-level private/scratch scope (blocks reproducing the donor's spill trick); no fp8-decode plan-selection knob; llvm-objdump leaves 208/2,285 loop-region instructions as opaque `.long` (v_pk_mad-family encodings), so listing-based liveness is an upper bound only.