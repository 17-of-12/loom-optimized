# Why we are under a reference again: we are an older generation of the same generator

2026-12-13. Question: is there another reference `.loom` for the R9700, perhaps the one we originally came
from? Answer: there are **four** published R9700 Loom artifacts, and the important fact is that the reference
we are 1.45x behind is **the current generation of the same loom-skills generator that produced ours**. We are
not being beaten by a different codebase; we are being beaten by the successor of our own.

## The published R9700 Loom references

| source | what it is | status |
|---|---|---|
| `loom-fun-staging/unsloth-Inkling-2-Mini-loom-r9700` | 69 `.loom`, **50 `inkling_*` kernels**, 14,208 lines; REPORT gives 106.4 / 97.6 / 83.1 decode and **235.1 four-stream** | the reference we are measured against |
| `github.com/Geramy/Inkling-2-Mini-loom-serve` | **byte-identical copy** of the above — same 69 paths, `attn_tile.loom` `a320c25bb8b5`, `gemm_q8_0.loom` `75b1a8beb6d6`, `layer.loom` `702cb4145bd8` all match | mirror, MIT |
| `github.com/AddisonJGambhir/loom-inkling2-mini-r9700` | the same stock package with **int8 KV** for 448K context, ~127 tok/s | downstream derivative |
| `github.com/boxwrench/inkling-2-mini-wrench`, `abn.is/.../inkling-2-mini-on-amd/` | third-party measurements of the same class (108 tok/s; 152 tok/s after hand-patching 17 WMMA kernels) | measurements, not packages |

Also in the search hits: **`github.com/17-of-12/loom-optimized`** — our own published repo ("a single 32 GB
Radeon AI PRO R9700… combines FP8 KV caching, RDNA4-specific attention optimizations, kernel fusion…"). So we
are one of the published artifacts too, in the older lineage.

## The lineage, and the thing that probably costs us the 1.45x

Ours: `g_ink_*` names, **135 kernels**, one 83,582-line `llm.loom`.
Theirs: `inkling_*` names, **50 kernels**, 29 files, 14,208 lines — **6x less source for the same model**.

Both were produced by `github.com/loom-fun/loom-skills`; theirs is the current generation. The concrete
mechanical difference visible in their source and absent in ours:

| helper | theirs | ours |
|---|---|---|
| `wmma_load_input8_clamped` | **9** | 0 |
| `wmma_store1` | **9** | 0 |
| `wmma_store` | 28 | 0 |
| `wmma_load` | 9 | 0 |

Ours reaches the matrix cores through `vector.fragment.load` / `vector.fragment.store` — the exact construct
that **rejects on gfx1201**: when I compiled our `g_ink_attention_flash2_far` for `amdgpu:gfx1201` today it
failed with `AMDGPU/023 … source-to-low constraint 'fragment_memory.payload_layout' is not satisfied`. The
`abn.is` report says moving to SDK 0.3.0 on this card required "fixing seventeen RDNA 4 WMMA kernels in its IR
by hand, first to clear an `AMDGPU/023` JIT" error. Their `wmma_*_clamped` / `wmma_store1` helpers look exactly
like the survivors of that repair.

So the plausible mechanism for the 1.45x is not a tuning difference in one kernel: **their MoE and attention
GEMMs are hand-repaired RDNA4 WMMA kernels; ours reach the matrix units through a path the RDNA4 backend
rejects, so what actually runs on casper is the part of our build that does not use it.**

## Also relevant, and it is a bug in our backing mode

`loom-fun/loom-skills` issue **#1938** (2026-12-04, open): *"Split attention loads V of masked keys past the
row's end: NaN output after an elastic weight eviction"* — the starter kit's `g_attention_split` paged path and
`multi_token_split` load K/V for masked keys, and the failure appears **after an elastic weight eviction**. We
run `--pool_backing=elastic`. That is worth reading before any correctness claim about our split-attention path
on a long-lived service.

## What I recommend

1. **Treat the current loom-skills generation as the base, not a competitor.** Ours is a hand-patched
   November build; theirs is 6x less source with a repaired RDNA4 WMMA path. Porting one kernel at a time into
   our monolith is the expensive direction.
2. **Before that, confirm the mechanism with one compile**: build our `experts_gate_up` / attention GEMM for
   `gfx1201` and see whether it lowers to WMMA at all, or falls back. That is a ten-minute check and it decides
   whether the 1.45x is matrix-core access or something cheaper.
3. **Read loom-skills #1938** against our split path while it is in front of us.

## Correcting the lineage, and the real finding

We are **not** the authors of the Inkling Loom support. The original gfx1201 package is still on casper at
`/opt/loom/Inkling-2-Mini-gfx12/program/llm.loom` — `10d92c99…`, 6,024,883 B, mtime **2026-11-21** — and our
deployed program is its **descendant**:

| | original `10d92c99` (Nov 21) | deployed `113c95b7` (Nov 28) |
|---|---|---|
| defs / kernels | 204 / 174 | 195 / 164 |
| shared | 185 (164 byte-identical, 21 modified) | |
| only in the original | **19** — 4 `g_gemm_f32_store_m{128,256}[_rdna4]` kernels, `g_ink_attn_direct`, `g_head_mv[_t4]`, `g_ink_mix`, `g_moe_dn_nvfp4_q8_k1152_r4`, … | |
| only in ours | 10 — `g_ink_attn_split_span_l1`, `g_ink_attn_combine_l1[_merge]`, `g_kv_offset8`, the `sconvt_*` store family | |

Same `g_ink_*` / `g_moe_*` naming, so both are loom-skills output; ours is that output *after* our patching
(moe_pad, T1 combine, conv fusions, 4-bit head, SWA s32, normquant, and the kernels we added or dropped).

## The matrix-core question, answered — and it is not something we broke

Compiled the same kernel names out of both programs, `--target=amdgpu:gfx1201`, reading
`static_instruction_mix` from the compile report:

| kernel | original `10d92c99` | ours `113c95b7` |
|---|---|---|
| `g_moe_gu_q8_0_fused_q8_k2304_r4` | 384 insns, **wmma 0, matrix 0** | 384 insns, **wmma 0, matrix 0** |
| `g_moe_dn_nvfp4_q8_k1152_r4` | 349 insns, **wmma 0, matrix 0** | (dropped from our build) |
| `g_ink_attn_split` | 480 insns, **wmma 0, matrix 0** | 476 insns, **wmma 0, matrix 0** |
| `g_ink_attn_split_span_l1` | (not in the original) | 769 insns, **wmma 0, matrix 0** |

**Neither build emits a single matrix instruction on gfx1201.** The MoE gate/up and attention kernels run on
the vector ALU in both. So the WMMA gap is not a regression we introduced — it predates our first commit to
this program.

## Which makes the 1.45x a generation gap in the upstream generator

- **Our lineage** (loom-skills, 2026-11-21 → our patches): no RDNA4 WMMA path at all.
- **The reference** (`loom-fun-staging/…-r9700`, 2026-12-01, `inkling_*`): `inkling_dense_mm_wmma_load_input8_clamped`
  and `…_store1` helpers wrapping 30 `vector.fragment.load` / 3 `vector.fragment.store` sites, plus dedicated
  `experts/gate_up_wmma`, `experts/down_wmma`, `dense/gemm_bf16_wmma`, `attn_matrix` kernels.

`abn.is` dates the repair to the 0.3.0 move and reports 152 tok/s after hand-fixing seventeen RDNA4 WMMA
kernels. That work landed in the generator between our generation and theirs.

**Consequence:** no amount of tuning our non-matrix kernels closes a 1.45x on a matrix-shaped model. The
decision is whether to regenerate on the December generation or to port its WMMA path into our build — and
that is a rewrite-scale choice, not another lane.

**Positive control still owed:** that their program actually emits WMMA on gfx1201. Their kernels are link
fragments and do not compile standalone (`FAILED_PRECONDITION`), so the control requires registering their
package — which is also the only way to measure 235.1 on our own card. The checkpoint they need is already on
the box: `/opt/loom/Inkling-2-Mini/parameter/Inkling-2-Mini-UD-Q4_K_XL.gguf`.
