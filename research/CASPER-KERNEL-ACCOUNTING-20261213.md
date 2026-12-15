# Casper kernel accounting: we are not missing kernels, we are missing their configuration

2026-12-13. Asked whether casper is short of kernels the way the APU was (85 draft-path kernels behind
the reference). Answer: **no — the opposite, and the count is the wrong measure.** Their program and ours
are different codebases, so the useful comparison is capability and configuration.

> **Superseded in part — 2026-12-15 (lane W3-B, records correction pass; nothing below deleted).**
> The `1.43x` / `164.36 vs 235.1` pairing this file quotes in three places is a **cross-harness**
> ratio: `235.1` (and `229.8`, the reference re-measured with the same script on 2026-12-14/15) is
> `loom-benchmark`'s short-prompt `c4_steady.py` number, while `164.36` is the
> 4x33,390-token `attnvar-window-20261213` baseline at `--max-new 16`.
> Same-harness numbers now exist and are committed:
> our `c4_steady` **218.8** vs the reference **229.8** → **0.952**
> (`loom-optimized:tools/c2/refbase-20261215/c4-steady-ours-20261215.json`; the `220.6` this
> project's AGENTS used to quote is one of that run's three warmup passes), and at 4x33K/256 the
> reference's **201.97** aggregate is 3 concurrent streams at 40.69 plus one **serialized** solo
> session at 80.08 while our `164.36` is 4 genuinely concurrent streams at ~40.97 — per-stream
> decode is a tie (40.69 vs 40.97, −0.7 %)
> (`loom-optimized:tools/c2/refbase-20261215/w2a-ref256-window/REPORT.md`). Same workload, prefill:
> ours **30.555 s** device-busy vs the reference's **39.728 s**
> (`loom-optimized:tools/c2/refbase-20261215/w2c-our-attr/REPORT.md`). The file's actual thesis —
> the kernel count is the wrong measure, the difference is configuration — is untouched; what is
> retracted is the `0.699` ratio derived by putting a short-prompt reference number over a
> 33K-token one.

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
kernel family — both builds are complete for their own configuration. *(this pairing is superseded
2026-12-15 — see the note at the top)*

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

## The 164.36 is undrafted — and the configuration we serve is not

The window's own PLAN (`tools/c2/attnvar-window-20261213/PLAN.md:32-37`) says it plainly: every arm,
including stock, ran on the **`draft_depth 0`** deck (`deploy-fp8-4x192k-big.draft0.json`, sha `50b7453c`),
"so every arm — including the stock arm — runs undrafted. The production service is found under the drafted
`inkling-4x192k-agent` deck". The reference's R9700 table is likewise **drafting off**: their presets carry no
`draft_depth`, and their APU four-stream row is explicitly labelled "(drafting off)".

So the 1.43x is **undrafted against undrafted** — like-for-like, and our drafting is not in that number at all.
"Speculative decoding and still slower" is not what the data says.

What the data does say is more uncomfortable:

| row | drafting | ours | theirs | ratio |
|---|---|---|---|---|
| casper 4 streams @ 4x32K | **both off** | 164.36 | 235.1 | 0.699 *(superseded 2026-12-15 — see the note at the top: two harnesses; same-script 218.8 / 229.8 = 0.952)* |
| casper single-stream short | ours on (Nov-30), theirs off | 97.5 | 106.4 | 0.916 |
| APU 4 streams @ 4x32K | both off | 69.85-70.41 | 124.3 | 0.56-0.60 |
| APU single-row decode at depth | both on | — | — | 1.05-1.09x behind |

**Our undrafted baseline is 1.4-1.8x behind. Our drafted baseline is close to parity.** Drafting is not a
bonus on top of a competitive kernel set; it is currently doing the work that would otherwise show as a gap.

And the consequence for reporting: **we have never measured our own production four-stream.** The live service
runs `draft_depth 2`; ledger row 10 measured the drafted arm at **1.49x** the undrafted median on the
draft195b shape. If that transfers to a 4x32K four-stream window, production throughput is ~164 x 1.4-1.5 =
**230-245 tok/s**, i.e. roughly their undrafted 235 — while we hold 196,608 context per session against their
131,072.

That transfer is an assumption, not a result. It is also the single cheapest measurement on the board: run the
same 16-adjacent-pair protocol on the **live drafted deck** with no swap at all, and we learn whether
production is at parity or 1.4x behind. Quoting 164.36 as "our four-stream number" answers a question about a
configuration we do not serve.
