# apu-fp8-mma-20261206 — can gfx1151 do the MMA directly from fp8?

**VERDICT: refuted at the silicon level.** gfx1151 (RDNA3.5) has **no fp8/bf8 matrix instruction of
any kind** — no `v_wmma_*_fp8*`, no `v_mfma_*_f8*`, no bf8 WMMA, no fp8 dot (`v_dot4_f32_fp8*`), and
no native fp8 convert. The conversion chain in `g_ink_attention_flash2_far` cannot be deleted by
choosing a better instruction, because on this ISA there is none. The DSL agrees with the silicon:
SDK 0.3.0's own target table gives gfx1151 the bare `wmma_gfx11` matrix profile, its fp8 fragment
layouts are rejected by every AMDGPU target, and its one fp8 compute op (`vector.dot4f8`) is
software-emulated on gfx1151 (worse than the current chain — no matrix unit at all).
Option (b) — f16 arena for the global layers — is the only ranked-alive path to the donor's 43 %,
and the deck arithmetic says it fits (46.691 of 64 GiB committed). Full evidence below.

Date: 2026-12-06 · Box: venus (compile/disassembly only; no GPU, no service, no ssh) ·
Window: `tools/c2/apu-fp8-mma-20261206/` · Predecessor: `apu-far-vgpr-20261205/REPORT.md`.

## 1. Silicon: gfx1151 has no fp8 matrix instruction — `refuted`

Method: fail-closed mnemonic battery with `llvm-mc` (AMD LLVM 22.0.0git,
`/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-mc`), the same toolchain family as
the disassembler. A mnemonic the ISA defines but the subtarget disables prints
`error: instruction not supported on this GPU`; a mnemonic the target accepts fails only at operand
level. Full log: `work/probe-log.txt`.

| mnemonic | gfx1151 | gfx1100 | gfx1200 | gfx1201 |
|---|---|---|---|---|
| `v_wmma_f32_16x16x16_f16` (ours) | PRESENT | PRESENT | PRESENT | PRESENT |
| `v_wmma_bf16_16x16x16_bf16` | PRESENT | — | — | — |
| `v_wmma_f32_16x16x16_fp8_fp8` / `_fp8_bf8` / `_bf8_fp8` / `_bf8_bf8` | **ABSENT** | **ABSENT** | PRESENT | PRESENT |
| `v_wmma_f32_16x16x128_f8f6f4`, `v_wmma_f16_16x16x128_fp8_fp8`, `v_wmma_scale_f32_16x16x128_f8f6f4` | **ABSENT** | **ABSENT** | **ABSENT** | **ABSENT** |
| `v_mfma_f32_16x16x128_f8f6f4`, `v_mfma_f32_16x16x16_f16` | **ABSENT** | **ABSENT** | **ABSENT** | **ABSENT** |
| `v_dot4_f32_fp8_fp8` / `_fp8_bf8` / `_bf8_bf8` | **ABSENT** | — | — | PRESENT |
| `v_cvt_f16_fp8` (native fp8 convert) | **ABSENT** | — | — | — |

Corroborating evidence, independent of the battery:

- **Instruction-class suffixes** in the same binary (`strings llvm-mc | grep V_WMMA`): every fp8/bf8
  WMMA class carries `_gfx12` (the 16x16x16 fp8_fp8/fp8_bf8/bf8_fp8/bf8_bf8 family) or `_gfx1250`
  (all 16x16x32/64/128, f8f6f4 and scale variants); the only gfx11-suffixed WMMA classes are
  f16/bf16, e.g. `V_WMMA_BF16_16X16X16_BF16_twoaddr_w32_gfx11`. The wide-K fp8 variants are gated
  to `gfx1250`, a CPU this LLVM build does not even list (the SDK catalog does: enum value 5).
- **MFMA is CDNA-only**: no `v_mfma_*` of any dtype is supported on any gfx11/gfx12 CPU tested.
- **Our MMA on the target** (from `apu-far-port-20261205/work/far_armf.s:0x3798`):
  `v_wmma_f32_16x16x16_f16 v[214:221], v[189:196], v[1:8], 0 // CC4040D6 1A0203BD`.
- The missing `v_cvt_f16_fp8` is consistent with the predecessor's finding that the SDK's decode
  plan for fp8→f16 on gfx1151 is `v_bfe_u32` + `v_cvt_f16_f32_e32` + repair selects
  (`apu-far-vgpr-20261205/REPORT.md` §2, 113 low-level ops per chain site).

Scope: `refuted` — opcode absence in the ISA tables of LLVM 22.0.0git and (independently) the
SDK 0.3.0 target catalog, for gfx1151 specifically. A device cannot execute an instruction its ISA
does not define; no card measurement could revive this. Note the asymmetry: **gfx1200/gfx1201
(RDNA4 — casper's test card) does have fp8 WMMA 16x16x16 and fp8 dot4**; the APU service target
(gfx1151) does not. The program's `_rdna4` twins (65 `target(@rdna4)` sites in `llm.s256.loom`)
target the chip family where fp8 MMA exists, but they use the same f16 fragments as everywhere.

## 2. DSL: Loom cannot express fp8 MMA for gfx1151 — `tested` (compiled; diagnostics pasted)

SDK 0.3.0, `/home/austinsr/loom-0.3.0/.venv/lib/python3.14/site-packages/loom` (local install of
the production SDK; the strix-play copy is not needed — same package).

**`vector.mma` is dtype-agnostic at the syntax level** (`dialect/vector/defs.py`, `vector_mma`):

> "The op consumes only the physical lhs, rhs, and init vectors; logical M/N/K shape, fragment
> role, packed storage schema, scales, codebooks, sparse metadata, and other interpretation
> data are carried by vector.fragment facts on those operands. Lowering queries those facts
> without baking target-specific witnesses into the MMA syntax."

Operands: three `VECTOR`s (lhs, rhs, init); constraint `SameType("init", "result")`; examples show
`vector<8xf16>, vector<8xf16>, vector<8xf32>`, `vector<32xi8> … vector<8xi32>`, `vector<6xi32> …
vector<8xf32>`. There is **no `vector.wmma` op and no linalg dialect** — WMMA is an instruction
class flag in the target descriptors (`target/low_descriptors.py`:
`WMMA = "LOOM_LOW_INSTRUCTION_CLASS_FLAG_WMMA"`, plus `SWMMAC`, `MFMA`, `DOT`).

**The fp8 IR spelling exists in the docs** (`vector_fragment_load` example):

> `%rhs = vector.fragment.load<rhs> %b[%k0, %col] shape [%k, %n] … : view<[%K]x[%N]xf8E4M3,
> %storage> -> vector<8xi32>`

and the DSL has one explicit fp8 compute op, `vector.dot4f8` with `FloatDot4F8Kind`
(`fp8bf8`/`bf8fp8`/`fp8fp8`/`bf8bf8`, doc: "packed-storage register dot matching AMDGPU
dot4.f32.fp8/bf8 families"). `f8E4M3` is a first-class scalar type (`scalar_type.py:62`).

**But the target tables exclude gfx1151** (`target/arch/amdgpu/target_info.py`):

> `AMDGPU_MATRIX_FEATURE_PROFILE_WMMA_GFX11: ("wmma_gfx11",)` — one feature, no fp8.
> `gfx115x_processor_info("gfx1151", 0x04A, …)` → `matrix_feature_profile=WMMA_GFX11`.
> `rdna4_processor_info("gfx1200"/"gfx1201")` → `WMMA_GFX12` = `("wmma_gfx12", "swmmac_gfx12")`.
> `WMMA_GFX1250` additionally carries `"wmma_gfx1250_scale_f8f6f4"`.

The SDK does contain fp8 WMMA lowering machinery — constraint bits
`AMDGPU_INSTRUCTION_CONSTRAINT_WMMA_FP8_BF8_K64_SCALE_PREFIX`, `…_K128_SPLIT`,
`…_WMMA_SCALE_ENCODING` — all reachable only through the gfx12/gfx1250 profiles.

**Compile probes** (loom-compile 0.3.0, `--target=amdgpu:<cpu>`, sources+hashes in `work/`,
log in `work/probe-log.txt`):

1. `vector.dot4f8<fp8fp8>` kernel (`probe_dot4f8.llm` cd58ccf0…): **compiles on both targets.**
   On gfx1151 the HSACO (9069484a…) contains **1,142 instructions, zero `v_dot`/`v_wmma`, 16×
   `v_fma_f32`** and a full bit-decode chain (224 `v_and_b32`, 352 `v_cndmask` [192 e32 + 160 e64],
   192 shifts [160 `v_lshlrev` + 32 `v_lshrrev`], 128 `v_or_b32`) — pure emulation, no matrix
   unit. On gfx1201 (0ed897f0…): **4× native `v_dot4_f32_fp8_fp8`**. So the DSL's fp8 path lowers
   natively only where the silicon exists.
2. fp8 fragment MMA (`probe_mma_f8.llm` 4578b4e0…: `vector.fragment.load` from `view<16x16xf8E4M3>`
   → `vector<8xi32>` + `vector.mma`): **rejected on both targets** —
   `error [AMDGPU/023]: … rejected 'vector.fragment.load': source-to-low constraint
   'fragment_memory.target_layout' is not satisfied`. No AMDGPU target in this SDK has an fp8
   fragment target-layout.
3. f16 control (`probe_mma_f16.llm` 9803eeb0…): compiles clean on gfx1151, HSACO (308fd12d…)
   contains the `v_wmma`. On gfx1201 the same *minimal* fragment spelling is rejected by the
   descriptor-set contract (`AMDGPU/021 … processor_features not satisfied (source_bits=0,
   target_bits=128)`) — gfx12 requires richer fragment facts; a side observation, not our target.

**Answer**: the DSL cannot express fp8 MMA *for gfx1151* — not because the IR grammar lacks an
fp8 spelling (it has one), but because no target layout and no matrix profile on any AMDGPU target
in SDK 0.3.0 connects fp8 fragments to `vector.mma`, and on gfx1151 there is no opcode to connect
to anyway. What would have to be added for a chip that *has* the silicon (gfx1200/1201): an fp8
fragment target-layout + a `wmma_gfx12`-profile contraction contract in the SDK's AMDGPU target
tables. That is a **Loom-side change** (SDK target tables are generation-time infrastructure; no
kernel-author-visible knob exists — same conclusion as the predecessor's decode-plan finding).
A kernel author can reach `vector.dot4f8` today, but on gfx1151 it emulates, and emulation of a
4-lane scalar dot is strictly worse than the current decode-to-f16 + WMMA path (it abandons the
matrix unit entirely: 1,142 instructions for 16 products vs the chain's 113 ops/site feeding real
WMMA).

## 3. Options

### (a) keep f16 MMA, restructure the conversion walk — `refuted` (measured by predecessor)

`apu-far-vgpr-20261205/REPORT.md` §3, both candidates compiled with the same SDK/target:
convert-later **256 VGPR** (gate `AMDGPU/052` refused: needs 6 resident waves/SIMD, admits 5),
convert-in-halves **240** (tier unchanged, +2 over the 238 baseline peak path; needed ≤216).
Why they could not work, in the predecessor's measured words: the 38-VGPR delta is **not a movable
live set** — the chain is dead at the allocation peak (`kl1_s1_2`, K-fragment concat); the delta is
MMA-region packing inflation (+22: copy/select/concat) plus allocator overhead (ours +32, donor
+16: "206+32=238, 184+16=200", predecessor REPORT.md §1). Moving the decode later (+18) or splitting it (+89 nodes, peak +2) moves pressure
onto hotter ground. The remaining structural levers (donor-style scratch spill of the carry; LDS
double-buffer) are not IR-expressible (no private scope in Loom IR; best case −8 → ~230, still
>216). Only an SDK change (cheaper decode plan — no selectable knob found — or a spill heuristic)
revives this lane. Not kernel-author reachable.

### (b) f16 arena for the global layers — arithmetic: **fits**, with a premise correction

**The pool has no SWA slots to keep.** The 16 pool planes *are* the 8 global (full-attention)
layer visits and nothing else:

- `storage.loom:51-54`: `%kv_position_bytes = 1024`, `%plane_count = 16`, pool bytes =
  `16 × pool × 1024` = 16,384 B/position (exact: pool64 served `4,194,304 × 16,384 =
  68,719,476,736 B` = 64 GiB, `apu-pool64-20261203/REPORT.md` §1 row 5).
- The 16 planes = 8 KV layers × (K, V): the far kernel has 16 launch sites whose layer args are
  named `%fslot_5`..`%fslot_47` (the 8 global visits) carrying the constants 0..7
  (`arm_f.llm:53272-67221`), and addresses `plane = layer × 2` (`arm_f.llm:25321`).
  `MODEL-GEOMETRY.md` §2: "Full-attention visits are what cost memory … slot list 5, 11, 17, 23,
  29, 35, 41, 47 … 8 global KV applications per token".
- The 40 SWA visits charge no pool: their KV is window-bounded (1,024) ring data — "Sliding layers
  contribute ≤ 40 visits × 1,024 window × 4,096 B = 168 MB total (f16; 84 MB in fp8)"
  (`MODEL-GEOMETRY.md` §2). The SWA prefill twin (`g_ink_attention_flash2_swa`, `arm_f.llm:32565`,
  `target(@rdna3)`) does take `%arena`, but its K/V reads are ring-addressed — `g_gdn_slots`
  ring offsets, `%ring_v_stride = 2,129,920` (= 1,040 slots × 2,048 B fp8 K+V), `%cWIN_mod =
  1040`, `%window = 1024` (`arm_f.llm:32668-32674`) — not the `plane × pool × 1024` pool
  addressing the far kernel uses (`arm_f.llm:25321-25326`). 40 rings × 2,129,920 B ≈ 85 MB fp8,
  ≈ 170 MB f16: workspace-scale, ≤ 0.17 GiB either way.

So "8 global f16 + 40 SWA fp8" collapses to **the whole pool goes f16**: 16,384 → 32,768 B/position.
There is no mixed-dtype split to be had inside the 16-plane arena, and no SWA saving to claim.

At 4 × 196,608 = **786,432 positions** (the deck's full four-session charge):

| term | fp8 (today) | f16 global arena | delta |
|---|---|---|---|
| main pool region | 786,432 × 16,384 B = 12,884,901,888 B = **12.000 GiB** | 786,432 × 32,768 B = 25,769,803,776 B = **24.000 GiB** | **+12.000 GiB** |
| int8-K scale sidecar (16 planes × 64 B/pos, `storage-sc17.loom:3-4`) | 0.750 GiB | eliminated (no int8 codes) | −0.750 GiB |
| SWA ring (outside pool) | ≤ 84 MB | ≤ 168 MB | +84 MB, workspace-scale |

- Committed today **34.691 GiB of 64.0** at 4×192K, cap 16 prefix cache
  (`apu-bfcache-20261205/REPORT.md` §3, identical across B8/BF16/BF24/BF32 arms).
  Option (b): 34.691 + 12.000 = **46.691 GiB gross** / **45.941 GiB net** of the sidecar credit —
  headroom **17.3–18.1 GiB**. The deck fits.
- Position capacity at 64 GiB under f16: 68,719,476,736 / 32,768 = **2,097,152 positions = 2.67×**
  the 786,432 needed; still under the patched `index.assume` ceiling 4,194,304
  (`apu-pool64-20261203`). Deck capacity fields (rows 4, context 196,608) survive unchanged;
  max per-session depth at full pool would be 524,288.
- The sidecar's share of the committed accounting is an open detail (served `pool_limit_bytes`
  counts 16,384 B/pos exactly); bounded at ±0.750 GiB either way.

What option (b) is *not*: a deck field. It is the donor's design — a program-level change (storage
geometry, the `pool × 16384` addressing constants, every global-layer kernel's tile and store path,
the quantization kernels deleted), with a new numerics/equivalence burden (L1/L2 against the f16
program, not the fp8 one). The reason the fp8 fork exists — arena capacity on a 28 GiB card
(917,504 → 1,835,008 tokens, `MODEL-GEOMETRY.md` §2) — **does not bind on the 64 GiB APU deck**
(2.67× headroom even under f16), while the 37 % occupancy tax is measured on the kernel that walks
>99 % of keys at 261k. The trade the port made was right for casper's deck and is not forced here.
The 1M single-session wall returns sooner under f16 (1M context = 32.768 GiB of KV alone at
32 KiB/pos, vs 16.0 GiB under fp8) — a scope limit to state, not a blocker at 4×192K.

The occupancy prize is already measured: the donor's f16 tile path (f16 views, zero extf) compiled
by the same SDK for the same target gives **200/216 VGPR, tier 7, 43 %** vs our 238/240, 37 %
(`apu-far-port-20261205` compile-f reports; predecessor REPORT.md §1).

## 4. Recommendation (ranked)

1. **Option (b), f16 global arena — the only live path to 43 %.** Feasible on the deck arithmetic
   (+12.000 GiB → 46.691 of 64.0). It is a program programme, not a patch: this report does not
   propose the change, only ranks it.
   **Deciding measurement: a strix-play card window** — serve an f16-arena program at 4×192K and
   pass the bfcache repeat-round gate (pool committed ≤ 58 GiB, 4/4 rows cached ≥180k, probe-391).
   The arithmetic says it fits; what arithmetic cannot price is the f16 program's own workspace /
   committed delta (quantization-path removal changes allocations).
   **Compile-only prerequisite, same window series:** compile every f16-arena root and confirm none
   crosses the residency gate (`AMDGPU/052` killed candidate (a) before it could be measured) at the
   new tile shapes.
2. **Option (a) — dead at the IR level** (256/240 vs ≤216 needed; peak-composition analysis).
   Revivable only by an SDK change: a cheaper fp8 decode plan or a donor-style carry-spill
   heuristic. No kernel-author knob exists. Not ranked above (b): even a perfect decode plan
   recovers packing overhead, not the donor's structural 200.
3. **fp8 MMA on gfx1151 — refuted; no measurement can revive it.** The silicon has no opcode, the
   SDK has no target path, and the one fp8 op the DSL exposes emulates worse than today's chain.
   If an fp8-MMA future is wanted, it lives on gfx1200/1201-class chips (where the program's
   `_rdna4` twins already target), not on the APU.

## 5. Claim vocabulary and artifacts

- Silicon absence: `refuted`, scope = LLVM 22.0.0git ISA tables + SDK 0.3.0 target catalog,
  gfx1151 (battery also run on gfx1100/gfx1200/gfx1201 for contrast). Log: `work/probe-log.txt`.
- DSL probes: `tested` — compiled, diagnostics and HSACO hashes pasted above; sources
  `work/probe_{dot4f8,mma_f16,mma_f8}.llm` (cd58ccf0…, 9803eeb0…, 4578b4e0…), HSACOs
  9069484a… / 0ed897f0… / 308fd12d…. Equivalence of probe kernels: `not_attempted` (probes are
  lowering-shape evidence, not numeric claims).
- Donor 200/43 % and candidate 256/240: `tested` by predecessor windows; re-cited, not re-measured.
- Option (b) pool figures: computed from pinned constants (`storage.loom:51-54`,
  `MODEL-GEOMETRY.md` §2, `apu-pool64-20261203` served pool, `apu-bfcache-20261205` committed);
  the committed delta is `unsupported` until the card window measures it.

## Friction
Unclear directions: the task's option (b) says "the 8 global slots could be f16 while the 40 SWA
slots stay fp8" — the pool contains no SWA slots (16 planes = 8 global K/V pairs; SWA KV is a
window-bounded ring outside the arena); I computed the honest version (whole pool f16) and flagged
the premise rather than inventing a split.
Surprising defaults: `llvm-mc`/`llvm-objdump` in the ROCm prefix know `gfx1250`-gated instruction
classes for a CPU the binary does not list; the SDK catalog lists `gfx1250` (enum 5) while the
ROCm LLVM 22 build's CPU table stops at gfx1201 — capability tables and CPU tables disagree by one
generation.
Missing tooling: none beyond what the predecessor reported (no fp8 decode-plan knob; no
IR-private/scratch scope) — both re-cited here because they bound options (a)/(b), not re-discovered.