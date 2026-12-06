# apu-rebase-20261206 — rebase half one: fp8-KV onto the REFERENCE Inkling program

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