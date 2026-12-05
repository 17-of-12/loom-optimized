# apu-moe-split128-20261205 — MoE gu split-128: transplant, compile table, equivalence, dn audit

Date: 2026-12-05. Host: venus (builds/compiles only; no card window, no serve swap, no ssh).
Inputs (pins verified before any edit):
`tools/c2/apu-prefill-gemm-20261203/work/ours.llm` sha256
`4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`;
`…/ref.llm` sha256 `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5`.
Output: `work/patched.llm` sha256
`2c8338842f9f2ca708b5fcf9facc199754538e3f40f246648935ab516a35254d`, 5,974,663 B.
Generator: `gen_split128.py` sha256
`4f215c8cee97228d14a2dcaa9e52c4611108a65a0f992e2371a63b63c06edab6`.

## 1. Donor mechanics (task item 1)

**`g_moe_bucket_split128i` (ref.llm:65571)** — a workgroup-per-bucket splitter: 128 lanes,
one expert each; histogram → `tiles_e` → exclusive scans produce a compacted list of
**128-row tiles** (`cnt128`-bounded grid) and a list of **64-row remainder tiles**
(the unpaired last tile of every odd-tile expert, `cnt64`-bounded). Its `rowmap`/`pos`
scatter is the same expert-major 64-row layout ours uses; the split is purely in the
*tile list* the gu kernels walk.

**m128i bulk kernel (ref.llm:4876)** — same fused gate/up nvfp4 GEMM body as our
`g_moe_ggu_nvfp4_fused_sc_k2304` (ours.llm:44366) but **128 rows per tile** instead of 64:
`%row_tile_count = rows/128`, two-sub-row wave mapping (epilogue stores at
`[%wave_row]`/`[%wave_row1]` × `[%oc00]`/`[%oc01]`), 32 static
`v_wmma_f32_16x16x16_f16` (2× the current kernel's 16, one per 16×16 output-tile pass),
weight block (2,985,984 B/expert) staged through
**36,864 B LDS** (vs 27,648 B at 64 rows) per tile pass. Weight reuse: one block pass
serves 128 rows instead of 64 → the number of block passes per expert drops from
`tiles_e` to `floor(tiles_e/2)` (+1 remainder pass).

**s64i remainder (ref.llm:5443)** — our exact tile shape (64-row tile, 16 WMMA,
27,648 B LDS, 104 VGPR), walking only the remainder-tile list.

**Concurrency (ref.llm:67963-67964)** — the two launches sit inside one
`command.concurrent { … }` block: the runtime dispatches both kernels back-to-back on
the same queue; they overlap wherever resources allow (m128i at 37 % occupancy leaves
SIMD/LDS headroom for s64i's 50 %-occupancy waves).

**Traffic identity (proved by case analysis, machine-checked t ∈ [0, 20000]):**
passes per expert under pairing = `floor(t/2) + (t mod 2) = ceil(t/2)` — for **every**
count this equals the reference split128i's read count. We therefore get the reference's
traffic reduction without changing the row layout (below).

## 2. Adaptation (what the generator does, and why the layout is untouched)

The reference's gu writes `act16` (f16) + `scales_out` (live mask) and its downstream
(`row_scale`, `dn`) consume the reference's **compacted** tile layout. Ours writes f32
`act_sorted` and three downstream kernels consume the **legacy 64-tile** `tile_info`/
`rowmap`/`pos`. Compacting the layout would force rewrites of `g_row_scale_f16_tiles`,
`g_ink_moe_dn_nvfp4_w1_k1152_r4` and `combine_sorted_lv` — and would smuggle a layout
change into a speed arm.

**Chosen adaptation — legacy-layout-preserving split:** `g_moe_bucket_pair128` is a clone
of `g_moe_bucket` whose legacy writes are kept **byte-identical** (receipt:
`work/layout_identity.diff`, empty diff after stripping the generator's additions; the
clone differs only in its def header, launch signature and additive stores to four new
buffers) and which additionally emits:

- `tile_info128[p] = (expert, rows, row_off, 0)` for each pair of adjacent legacy 64-tiles
  of the same expert, `cnt128[0] = Σ floor(tiles_e/2)`;
- `tile_info64s[q] = (expert, rows, row_off, 0)` for each odd-last tile, `cnt64[0] = Σ (tiles_e mod 2)`.

The transplanted kernels read `row_off` from field 2 of these lists (3-line edit each,
replacing `row_group*128` / `sm_base + row_group*64`), so **every act_sorted write lands
at exactly the legacy tile offset** — `row_scale`, `dn`, `combine` see the same buffers
in the same layout, and the f32 ABI is preserved end to end.

f32-ABI edits to the donors (each marker checked exactly-once by the generator):
rename (no `f16o`); `%scales_out`/`%split_meta` removed from launch signatures; the
`scales_out` live-mask store block deleted; `y_view` `128x64xf16`→`128x64xf32` /
`64x64xf16`→`64x64xf32`; `tile_offset` scale 2→4; fragment stores retyped (4 + 2 sites);
m128i `%cnt` grid bound 512→640 (our Σpairs ≤ 576 under the tokens ≤ 8192 contract the
clone inherits: Σtiles ≤ floor(8·8192/64) + 128 = 1152);
helper `@g_nvfp4_deq16_low` + its target token `@t_nvfp4_gfx11 {subgroup_size = 32}`
transplanted verbatim (the first compile attempt failed on the missing token — verbatim
proof the transplant needs it; the failure is recorded in `work/run_compiles.log` history
and was the cause of all three root FAILs in the first pass).

The glu activation chain (4.0/0.5/25.0/0.08/2.0/1.0), inverse-scale stage, wave/MMA
mapping and k-pinning (2304) are the donors', unchanged. The 8 q8_0 gu sites
(`template.apply<@sel13_…>`, fed by the untouched `g_moe_bucket`) are passed through.

**Fail-closed generator** (`gen_split128.py`): input sha pins, donor anchor uniqueness +
boundary checks, every edit marker exactly-once, site counts (96 bucket launches =
88 nvfp4 + 8 q8_0; 2 alloca clusters), name-collision checks, 15 post-checks. Refusal
demonstrated (`work/selftest.log`, exit 0):

```
refused  case input.ours_sha: input.ours_sha
refused  case rewire.unexpected_bucket_successor: rewire.unexpected_bucket_successor:line 51391
refused  case m128i.cnt_bound: m128i.cnt_bound: marker found 0 times, expected 1
selftest: PASS
```

(case 2 corrupts the first sel10 site's type list; case 3 edits the m128i donor's cnt
bound **inside the m128i range only** — the marker occurs 4× in ref.llm, so a naive
corruption tests the wrong gate; both bypass the sha gate in memory so the *specific*
gate is what fires. No output file is written on refusal.)

## 3. Compile table (task item 3)

SDK 0.3.0 `loom-compile --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@<kernel>
--compile-report=details` (the apu-moe-20261204 chain, reused verbatim). Report fields:
`emission.instruction_count`, `static_instruction_mix.*`, `residency_constraints`,
`target_resources.occupancy_percent`, `allocation.spill_count`, `wait_plan.*`.

| kernel | instr | VALU | WMMA | VGPR | SGPR | LDS B | occ % | limiting | spills | wait act/drain | hsaco B |
|---|---|---|---|---|---|---|---|---|---|---|---|
| current s64 (ours) | 1043 | 719 | 16 | 104 | 34 | 27,648 | 50 | lds | 0 | 42/16 | 13,304 |
| **m128i (transplanted)** | 1630 | 1150 | 32 | 152 | 36 | 36,864 | 37 | lds | 0 | 54/17 | 17,416 |
| ref m128i donor (f16o) | 1702 | 1292 | 32 | 152 | 40 | 36,864 | 37 | lds | 0 | 39/16 | — |
| **s64i (transplanted)** | 987 | 651 | 16 | 104 | 36 | 27,648 | 50 | lds | 0 | 43/17 | 13,320 |
| ref s64i donor (f16o) | 1035 | 725 | 16 | 104 | 38 | 27,648 | 50 | lds | 0 | 36/16 | — |
| bucket_pair128 (new) | 634 | 325 | 0 | 17 | 34 | 2,240 (→3,072) | 100 | max_waves | 0 | 41/39 | 9,192 |

ISA histograms (`llvm-objdump -d --mcpu=gfx1151` + `isa.py`, LLVM 22.0.0git):
current 1043 total (MMA 16, VALU 758, SALU 179, global 32, LDS 58); m128i 1614
(MMA 32, VALU 1172, SALU 282, global 52, LDS 76); s64i 971 (MMA 16, VALU 656, SALU 209,
global 32, LDS 58); pair128 634 (MMA 0, VALU 329, SALU 250, global 22, LDS 33).
(The report's VALU and objdump's differ by counting stage — both pasted, provenance labeled.)

**Transplant vs donor equivalence:** every resource matches the donor twin exactly
(VGPR 152/104, LDS 36,864/27,648, occupancy 37 %/50 %, WMMA 32/16, spills 0); our f32
epilogue + row_off loads make the kernels **smaller** than the f16o donors
(−72/−48 instructions, −142/−74 VALU). The one real delta: `wait_plan` actions
54/43 vs donor 39/36 (+15/+7) — the `row_off` indirection (one dependent scalar load
before the weight gather) replaces the donor's pure arithmetic `row_group*128`. That is
the price of layout preservation; whether it matters is what the bench decides.

**Pre-gates:** no spills anywhere ✓. Occupancy: s64i = current = 50 % ✓; m128i 37 % is
the donor's own compiled occupancy (ref report: 37 %) — donor-inherent, not a transplant
regression; read as an absolute cross-kernel gate the split design would "fail" by
construction, which is why PLAN.md states the gate per-kernel-vs-donor. LDS: s64i =
27,648 B = the current kernel's tier ✓; m128i 36,864 B = the donor's footprint, and it
crosses the 32,769 B cliff named in the current report's `unique_limiting_resource` —
stated, not hidden; it is the reference design's own choice.

**Whole-program compile:** refused by the tool, twice, verbatim:
- unrooted: `error [COMPILE/REQUEST]: unrooted module has mixed default entry categories; select roots explicitly`
- command roots: `error [COMPILE/REQUEST]: command-program roots require loomc_cmd_program_product_build`
  (no such transaction is exposed by loom-compile 0.3.0; `--help=all` has no cmd/product flag).

  Whole-module **elaboration** is nevertheless receipted: every `--root` compile elaborates
  the entire 5.97 MB module — proven when the missing `@t_nvfp4_gfx11` token (in a helper
  unrelated to the root) failed all three roots at once
  (`work/run_compiles.log`, first pass). The four successful kernel compiles + three
  sibling compiles are therefore whole-program elaboration receipts for `patched.llm`.

**Sibling identity (acceptance):** compiled from both programs, hsaco sha256 prefixes:
`g_row_scale_f16_tiles` `86352484e8be262d`, `g_ink_moe_dn_nvfp4_w1_k1152_r4`
`b64fcfbe92e53a0b`, `g_moe_bucket` `7e7621dbf3a15464` — **byte-identical** patched vs
ours for everything not touched.

## 4. Equivalence / L1 (task item 5)

**Proved on venus (proved_symbolic):**
- Layout identity: pair128's legacy write sequence is line-identical to `g_moe_bucket`
  (`work/layout_identity.diff`, empty; sha256 `6f81416d7ca01de3…`). Downstream consumers
  see identical buffers — corroborated by the byte-identical sibling hsaco above.
- Tile-coverage identity: pairs cover legacy tiles `{0 … 2⌊t/2⌋−1}`, remainder covers
  `t−1` when t odd; union = `{0 … t−1}`, disjoint, for both parities; `row_off` =
  legacy tile index × 64 → act_sorted write offsets are exactly the legacy ones.
- Traffic identity: `floor(t/2) + (t mod 2) = ceil(t/2)` for t ∈ [0, 20000] (asserted).

**Not proved on venus (unsupported → deferred to the pre-registered fixture):**
- Numerical bit-equality of `act_sorted` old-vs-new. It hinges on whether the donor's
  `g_nvfp4_deq16_low` (packed-f16 asm) is bit-identical to our `g_ue4m3_to_f16` + table
  lookup over the finite domain (nibble 0–15 × scale byte 0–255). The donor's LUT pool
  (`0x58, 0x5C, 0x5E, …`) is not our set of f16 high bytes and could not be decoded
  offline with confidence.
- The emulator cannot settle it here, with receipts: (i) `--target=amdgpu:gfx1201` on our
  kernel → `Specialize this function to a compatible target or revise its authored target
  requirement` (kernels are authored `target(@rdna3)`); (ii) the bridge harness is built
  `--offload-arch=gfx1201` (loom-bridge README) — a gfx1151 HSACO does not run on it;
  (iii) `--format=vm` yields a 16-byte `IREEVM` empty header (xxd receipt,
  `/tmp/probe.vm`, `/tmp/probe2.vm`). Gate **E** in PLAN.md carries this to the window.

Claim vocabulary: layout/traffic/coverage = `proved_symbolic`; act_sorted numerics =
`not_attempted` on venus (no valid emulator path; no card window authorized); compile
table = `tested` (compiled, disassembled, report-extracted) on gfx1151 target only.

## 5. Plan (task item 4)

Pre-registered in `PLAN.md`: interleaved kernel A/B bench, frozen routing fixtures F1
(uniform, seed 20261205) + F2 (adversarial parity), R = 100 alternating pairs, predicted
40–50 % weight-traffic reduction per dispatch (1.60 → 0.88 GiB median, uniform),
MDE ≤ 0.56 % at σ_d ≤ 2 %, gates E/P/S and the promotion rule. No card window was run.

## 6. dn audit (task item 6) — `g_ink_moe_dn_nvfp4_w1_k1152_r4` (the "gdn", 13.4 % of step)

**Go/no-go: NO-GO for the same split.** Structure (ours.llm:23030-23258):

- Grid `workgroups(%tokens, %n/4)` — **slot-parallel**, one 32-lane workgroup per
  (assignment slot, 4-output-column group). There is **no tile walk and no `tiles_e`
  loop**: zero references to `tile_info`/`rowmap`/`barrier`/LDS staging in the body
  (grep count 0 over 23037-23258); weights are read by direct `buffer.view %w[...]`
  global loads (6 view sites), no LDS fill at all.
- Per slot the expert's dn block (1,492,992 B = half the gu block) is streamed **once in
  total**, sliced across the 576 column-group workgroups (2,592 B each). The 4× re-stream
  mechanism gu suffers — the same block re-staged into LDS once per 64-row tile — does
  not exist here; there is no per-tile duplication for pairing to halve.
- What differs: dn's cross-slot reuse (count_e slots × 1 block, expert-major order) is
  served by cache, not LDS staging. A 128-row bulk kernel has no donor analogue (the
  reference splits only gu), and mapping dn's r4 column split onto 128-row tiles would be
  a redesign (slot batching), not a transplant — out of scope for this arm and it would
  confound the gu A/B.
- Interaction check: dn consumes `%x` (quantised act) + `%ids`, produced from `act_sorted`
  by `row_scale` — layout preserved, so dn's input is bit-identical between arms; its
  hsaco is byte-identical (§3). If dn's 13.4 % ever needs the same treatment, the lever
  is slot batching with a measured cache-miss profile first — a separate task.

## Friction

Unclear directions: task item 3's pre-gate "no occupancy regression" cannot be read
absolutely across a split design (m128i is 37 % vs current 50 % **by donor design**);
resolved by reading it per-kernel-vs-donor-twin and stating the absolute delta here.
Surprising defaults: loom-compile 0.3.0 refuses both unrooted compiles (mixed entry
categories) and command-root compiles (transaction not exposed) — "whole-program compile"
has no single-artifact form for this module; the per-root elaboration side-effect is the
only whole-module receipt available. Missing tooling: no emulator path for gfx11-authored
kernels with amdgpu-asm helpers (gfx1201 ISA mismatch + empty VM artifact), so L1
numerics for WMMA+asm kernels are structurally unavailable on venus — every such arm
carries its equivalence gate to the window.