# Casper kernel accounting: we are not missing kernels, we are missing their configuration

2026-12-13. Asked whether casper is short of kernels the way the APU was (85 draft-path kernels behind
the reference). Answer: **no — the opposite, and the count is the wrong measure.** Their program and ours
are different codebases, so the useful comparison is capability and configuration.

## The programs

| | ours (casper, `113c95b7`) | theirs (R9700, `loom-fun-staging/…-r9700`, `540ca170`) |
|---|---|---|
| kernels | **135** | **50** |
| funcs | 29 | 61 |
| layout | one `llm.loom`, 5,849,037 B, 83,582 lines | 29 files, `program/kernel/` 5,785 lines, whole source 14,208 lines |
| naming | `g_ink_*`, `g_mv_*`, `g_dsp_*` | `inkling_*` |
| **shared kernel names** | **1** | |

Zero name overlap is the headline: this is **not a fork of our program**. Ours descends from an older
loom-skills generation with per-shape specialisation (`g_mv_q8_0_k2304_t16_q8`, `k3072`, `k9216`, `_r1/_r2/_r32`
— 32 `mv_` kernels alone); theirs parameterises by dtype and row shape (`gemv_q8_0`, `gemv_split_*`,
`gemv_rows_*`, `experts_gate_up_wmma`). Their entire source is **six times smaller** than our one file.

So: 2.7x the kernel count on our side, and no evidence of a missing family. Both builds use WMMA
(ours ~1,170 `wmma|mfma|fragment` occurrences, theirs 19 `wmma_store` + 13 `wmma_bf16` sites across 8 files),
so the "they use matrix cores and we do not" hypothesis is false.

## What we have that they do not

- **Speculative decoding**: 16 `g_dsp_*` kernels (`g_dsp_markov_joint`, `markov_out`, `markov_state`, `tap`,
  `save_frnn`, ...) plus `g_spec_accept` / `g_spec_rows`. Their R9700 program has **zero** `markov` sites and
  no `draft_depth` in any preset — the R9700 reference does not speculate.
- **fp8 KV**: the `kv_prep_store` / `sconv*_kv_prep_store` family (9 kernels). Their R9700 build is f16 (the
  community fork `AddisonJGambhir/loom-inkling2-mini-r9700` is the int8-KV variant of it).
- The sconv fusion family (13 kernels) and the 4-bit head variants (`g_head_mv_*_p40`).

## What they have that we do not — and it is configuration, not kernels

Their `chat-r9700` preset, read from `model.json`:

| field | theirs | ours | note |
|---|---|---|---|
| `context_capacity` | **131,072** | **196,608** | we ask for 50 % more per session |
| `prefill_capacity` | **2,048** | 4,096 | theirs is *smaller* and they still prefill 3,205-3,812 tok/s, so our 4,096 is not the prefill limiter |
| `prefix_cache_capacity` | **16** | **2** | their prefix cache has 16 endpoints; ours has 2 and measured **zero reuse** |
| `checkpoint_capacity` | **4** | unset | explicit pinned endpoints on their side |
| `session_cache_capacity` | **0** (explicitly off) | unset (automatic) | they turned the session cache off deliberately |
| `max_tokens` | 4,096 | 8,192 | |
| `draft_depth` | absent (no drafting) | **2** | our memory goes here instead |
| `--pool_backing` | **fixed** | elastic | their commands pass `--pool_backing=fixed`; we have only ever run elastic |

**That table is the actual answer to the question.** The memory budget goes to different places: we spend it
on 196K context and drafting; they spend it on 16 prefix endpoints and 4 checkpoints, with a 131K context and
no drafting. Their measured 235.1 tok/s aggregate against our 164.36 is therefore not explained by a missing
kernel family — both builds are complete for their own configuration.

## What this means for the next fortnight

Three testable differences, in order of how cheap they are to settle:

1. **`prefix_cache_capacity` 2 -> 16** (theirs), with our probe as the acceptance test. Blocked only by the
   pool budget, and the budget question can be answered by measurement rather than assumption.
2. **`--pool_backing=fixed`** vs elastic on casper. Their published numbers were all taken on fixed; every
   number we have is elastic. If fixed changes per-token commit behaviour, part of the 1.43x sits there and no
   kernel work will find it.
3. **Context 196K vs 131K.** We pay ~50 % more KV per session than they do. If 131K is enough, the difference
   buys back the prefix-cache room and probably the drafting room as well.

None of these is a kernel. Given that our last two kernel designs were refuted and the two attention variants
just measured null, configuration is where the remaining 1.43x most plausibly lives.
