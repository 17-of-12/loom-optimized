# apu-rebase-20261206 — rebase half one: fp8-KV onto the REFERENCE Inkling program

> **Half two (2026-12-07) supersedes the program hash below.** The half-one output halved the
> far kernel's plane/page strides but not its intra-position constants; the fix and the full
> verification surface are at the bottom of this file and in
> `records/rebase-program-record-half2.json`. Current program sha256: `0f407ac5...`.

## What this lane produced

- `out/llm.rebase-fp8.loom` — the reference program (8,009,177 B, 110,125 lines, 248 kernel.def,
  sha256 `a0c2d09a...`) with our fp8-E4M3 KV applied. 110,226 lines, sha256
  `f5a4b38894a01e86b8972a8666bf59925c8ce6e6d05eb62b1de157bccd0b0d08`.
- `out/storage.rebase-fp8.loom` — storage fork: `%kv_position_bytes` 2048→1024, geometry[12]
  `%block_bytes` 32768→16384; drafter probes (`%draft_pos_bytes` 2048, `%draft_block_bytes` 32768,
  `%logit_region` 32768) asserted unchanged. sha256 `5133094f...`.
- `gen_rebase_fp8.py` — the patcher. Input identity is sha256-pinned; it refuses any other input.
  `--selftest` runs the transform plus two negative tests (corrupted site, re-apply), both must fail
  closed. They do.
- `records/patch-counts.json`, `records/rebase-program-record.json` — the bound numbers.

## Semantic surface (enumerated from the reference text, not from our fork's names)

13 kernel defs converted:

| group | kernels | change |
|---|---|---|
| writers (3) | `g_ink_sconv1_dyn_kv_prep_store`, `g_ink_kv_prep_store`, `g_ink_kv_prep_store_lv` | `vector.fptrunc` K/V → e4m3, view+store → `view<8x32x4xf8E4M3>`, pos_bytes 1024, `@g_kv_offset8` |
| paged readers (6) | `g_ink_attention_flash2_ts2` (2 sites), `g_ink_attention_flash2_partial` (6), `g_ink_attn_split` (2 blocks), `g_ink_attn_direct` (1), `g_ink_attn_split_span` (2), `g16_ink_attn_split_listed` (1) | e4m3 views/loads + `vector.extf`, pos_bytes 1024, `@g_kv_offset8` |
| inline-paged readers (4) | `g_ink_attention_flash2_far`, `g_ink_attn_split_span_q1/q2/q4` | same + `page_bytes` 32768→16384 |

Norm/clip arithmetic untouched — it is the e4m3 scale (probes asserted per writer: `%qk_thr`
22.627..., `%inv_D` 0.0078125, `%kf` minnumf).

Protected, asserted byte-identical (311/312 defs; `@g_kv_offset` checked as a block): all SWA ring
kernels (ring geometry is launch-supplied; 2048 B/slot), every `g_dsp_*` drafter kernel (draft
region, `%draft_pos_bytes` 2048), all templates. New `@g_kv_offset8` = verbatim `@g_kv_offset`
clone with 1024.

## Evidence

- Compile: 16 kernels (13 converted + 3 drafter controls) on `--target=amdgpu:gfx1151`, all
  status OK, 0 spills. Table in `records/rebase-program-record.json`.
- Drafter ISA byte-identical to builds from the unconverted reference (banner-stripped objdump
  sha256 prefixes): `g_dsp_kv_store_paged` `0ebfb230...`, `g_dsp_attn_split_full` `13864c7d...`,
  `g_dsp_attn_split_full_v2` `64db4f68...`.
- Writer ISA diff (`g_ink_kv_prep_store`): stride shift `s_lshl_b64 ...,11`→`...,10`; store width
  `global_store_b64`×2 → `global_store_b32`×2; e4m3 packing sequence (`v_cndmask` 0x7f clamp +
  `v_perm_b32` + `v_bfi_b32` sign bits) present only in the rebase; instruction count 206→297
  (software e4m3 conversion costs ALU; bytes written halved — same trade the deployed fork took).
- Reader ISA diff (`g_ink_attn_direct`): KV loads narrow (3×b64+4×b32 → 1×b64+6×b32); the ten
  b128 loads (Q path) unchanged.

## Claims

- structure: **proved_symbolic** — 312-def inventory, every converted site counted against the
  spec, fail-closed on any mismatch; artifact `out/llm.rebase-fp8.loom` sha256 `f5a4b388...`.
- compilation: **tested** — 16/16 OK on gfx1151, 0 spills.
- runtime equivalence: **not_attempted** — CPU-only lane; no emulator in SDK 0.3.0 `loom-compile`
  (`--help` has no emul/sim/interp). L2 content-level equivalence needs a card window.

## What did not work

- First patcher draft: `%`-formatting crashed on regex strings ending in `%`; two-line view+load
  pattern for `flash2_far` never matched (the two view lines precede the two load lines); def
  patterns missed 23 kernels without `export(...)` and all 36 `<@sel...>`-prefixed templates —
  caught by the 312-inventory assert, fixed by generic `^(kernel|template|func)\.def.* @name\(`.
- Brief's `fp8_e4m3_encode_rne` premise: **refuted** against the deployed artifact — both programs
  encode via compiler-lowered `vector.fptrunc`/`vector.extf`; no hand-rolled encode function exists
  in either (`grep -w` over the deployed program: 0 hits).
---

# Half two (2026-12-07): the far-kernel intra defect, and the verification surface

## What the brief asked vs what the tree actually needed

The brief named four missing bodies: `g_ink_attn_split_swa`, `g_ink_attn_split_span_q1/_q2/_q4`,
and an rdna4 twin `g_ink_attention_flash2_ts2_rdna4`. Measured against the tree:

- **q1/q2/q4 were already converted** by half one (58 `f8E4M3` sites each, pos_bytes 1024,
  page_bytes 16384; compiled OK on gfx1151: 3938/4874/7846 instructions). They are **token-fused
  span readers** — q1/q2/q4 fuse 1/2/4 consecutive query tokens per span workgroup (16x8 Q layout,
  `vector<8xf32>` per lane, inline page-table KV addressing); the digit is the token count, not a
  KV bit-width. Nothing to convert.
- **`g_ink_attn_split_swa` is f16 by design.** The deployed ground truth (`854354a3...`) keeps the
  whole SWA ring surface f16 (ring writer `fptrunc ... to vector<4xf16>`, ring reader
  `view<1040x8x32x4xf16>`); converting the reader alone would split writer/reader layout. Skipped
  counted in the halving check, never as a failure.
- **The rdna4 twin does not exist in the reference** (0 hits for `rdna4` in `ref/ref.llm.loom`;
  only gemm kernels carry the suffix there). The deployed fork's twin is an 822-line attnv2-
  generation reconstruction, not a mechanical legalization. The reference ts2/partial/far fail on
  gfx1201 with `AMDGPU/023` (`vector.fragment.load` payload layout, 20 sites) **identically in the
  base reference** — an inherited legalization gap, recorded, not portable.
- **What the tree actually needed**: the far kernel's conversion was *structurally wrong*. See below.

## The defect: far-kernel intra-position geometry (found, fixed, control-proven)

`g_ink_attention_flash2_far` is the only converted reader whose **within-position** layout is
explicit byte arithmetic instead of view-type-carried strides. Half one halved `%pos_bytes`
(2048→1024) and `%page_bytes` (32768→16384) but left:

| constant | half-one value | fp8 needs | deployed fork has |
|---|---|---|---|
| `%c256_o` (head stride, `kv_off = kv * c256_o`) | 256 | 128 | 128 (`deployed-fp8-pool64.llm.loom:25361`) |
| `%c16_o` (chunk stride, `kc_off`/`vc_off`) | 16 | 8 | 8 (`:25362`) |
| `%c128_o` (second-load offset, `ld_d1 = select(is_k, c128_o, pos_bytes)`) | 128 | 64 | 64 (`:25363`) |

In the fp8 layout a position is 1024 B = 8 heads x 128 B: heads 4..7 addressed bytes belonging to
the next position, head 7's chunks ran past the position end — the trap-46 layout-split class.
**The gate cannot see it**: every `pos_bytes` agrees at 1024, so `stride_agreement` passes on the
defective output too. The halving check distinguishes them (below).

Fix: `gen_rebase_fp8.py` `far_ops` gained three counted substitutions inside the far body only
(`%c16_o` also occurs in `g_block_starts` for unrelated block arithmetic — untouched), values per
the deployed fork (which keeps the stale names), plus post-probes and five program-wide verify
checks. Selftest: PASS with four negative tests (A corrupted ts2 site, B re-apply, C corrupted far
intra constant, D corrupted q1 page view) — all fail closed. Output diff: exactly 3 lines.

- old program `f5a4b388...` → new program **`0f407ac57e1f41fe7c50f95cf305daf3cd024c64c32042fd4ced666346d567f7`**
  (8,017,435 B, 110,226 lines); storage unchanged `5133094f...`.

## The halving check (`offset-half-check.py`)

Imports the gate (`arena-geometry-check.py`) as a module — `parse_program` + `analyze` (inlines
`@g_kv_offset`/`@g_kv_offset8` with each caller's arguments), `Deck.caps()` — never re-derives.
Defs are paired by their ordered sequence of `buffer.view %arena[%X]` lines (the conversion splits
some load lines, so line indices do not pair; view names and dims do); offsets resolve with a
prefix analyze per view line so reassigned vars (`%ko`/`%vo` x2 in `g_ink_attn_split`,
`g_ink_attn_split_span`) bind to the assignment in force at that line. GDN state views
(`view<3x8x32x4xf32>`, `@g_gdn_slots`) are not KV: skipped counted (4).

Post-fix result (`records/offset-half-check.json`), deck rows=4 context=196608 memory=64 GiB,
layer ≤ 7 (plane < 16):

| check | result |
|---|---|
| paged-KV arena accesses across the 13 converted defs | 50 |
| pointwise `off16 == 2*off8` exactly (seeded leaves; booleans `is_k`/`ld_use_p1`/... enumerated over every assignment) | **50/50** |
| interval `off16.hi == 2*off8.hi` + last byte inside arena | **32/32** in bounds |
| inherited-reach sites (reference assumes: layer 0..47 → plane 94; uncappable `%kv_slot_arg`) | 18 — relation holds at every one, f16 twin exactly 2x |

Negative control (`records/offset-half-check-control.json`): the **pre-fix** output `f5a4b388`
**fails** — all 4 far views break the relation (pointwise e.g. `off16 55,079,807,536 != 2*off8
27,540,074,032`; interval off by exactly the un-halved `kv*256`/`chunk*16` terms), the other 12
defs pass (46/50). The check certifies the fix and would have caught the defect.

## Gate + registry

| pair | verdict | stride_agreement | kv max_offset | record |
|---|---|---|---|---|
| rebase pre-fix `f5a4b388` + rebase storage | refuse OUT_OF_BOUNDS | **pass** | 408,223,235,072 (margin −339,503,758,336) | `records/gate-prefix-pair.json` |
| rebase post-fix `0f407ac5` + rebase storage | refuse OUT_OF_BOUNDS | **pass** | 408,223,235,072 (identical — the fix does not move the reach) | `records/gate-fixed-pair.json` |
| reference `a0c2d09a` + reference storage | refuse OUT_OF_BOUNDS | — | 3,264,577,828,864 (exactly 8.0x the fp8 reach — the f16 stride ratio) | `records/gate-ref-pair.json` |

Draft region in bounds on both sides (margin +33,957,054,464). The OUT_OF_BOUNDS is **inherited**:
the reference's paged readers admit layer 0..47 (plane 94) against a 16-plane declaration; the fp8
reach is 8x better but not in bounds, and the deployed program with this same storage is registered
`refuse` under `bf-4x196k`. Registry entry added: `lean-kernel:scripts/arena-pairs.json`
`apu-rebase-fp8`, `expect: refuse:OUT_OF_BOUNDS`, verified with
`--registry <temp containing only the entry> --pairs` → `OK apu-rebase-fp8 refuse (OUT_OF_BOUNDS)`.
The brief asked for a `pass` expectation; the registry's own contract forbids recording one — the
`f16-arena-converted` entry was itself re-triaged from `pass` to `refuse:OUT_OF_BOUNDS` when its
verdict source proved broken. The conversion's positive properties (stride_agreement pass; 50/50
exact 2:1 offsets) are recorded in the entry note and the halving-check records instead.

## Compile matrix (both targets, both programs, 16 roots)

`records/compile-matrix.json` (+ HSACOs/reports under `records/compile-matrix/`):

- **gfx1151**: all 16 roots OK on base and converted, 0 spills everywhere. Far after the fix:
  2160 instructions (was 2165), vgpr 238, sgpr 62, lds 18944, occupancy 37%, limiting `amdgpu.vgpr`.
- **gfx1201**: `flash2_ts2`, `flash2_partial`, `flash2_far` fail **identically on base and
  converted** — `AMDGPU/023` `vector.fragment.load` payload layout, 20 sites each: the fragment-tile
  path is a gfx1201 legalization gap in the reference, not introduced by the conversion. The
  deployed fork solved it with attnv2-generation twins that do not port to the reference ts2.
- Control: `swa`, `swa_span`, `g_dsp_kv_store_paged` byte-identical base vs converted; ts2
  recompiled after the fix and byte-identical to its stored HSACO (`2e7f8752...`) — the other 12
  converted roots' sources are unchanged.

## Claims (half two)

- structure: **proved_symbolic** — patcher inventory + counted sites; half-two diff exactly 3 lines
  in the far body; 4 negative selftests fail closed.
- offset halving: **proved_symbolic** — 50/50 arena accesses at exactly 2:1 under the gate's own
  model; negative control fails the pre-fix output. L1-emulator/content-level runtime equivalence:
  **not_attempted** (CPU-only lane; needs a card window).
- compilation: **tested** — gfx1151 16/16 both sides 0 spills; gfx1201 13/16, 3 inherited failures.
- arena bounds: **refuted** — the pair cannot be certified in bounds; inherited, recorded as the
  registry expectation, not weakened.
