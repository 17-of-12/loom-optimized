# The R9700 reference does exist — and my earlier claim that it did not was a search defect

2026-12-13. This file corrects a wrong statement I made the same day ("the reference team published no
R9700 build of this model; casper has no denominator"). It does exist, in several places, and the numbers
are close enough to ours to be directly useful.

## The defect

I queried `https://huggingface.co/api/models?author=loom-fun`, got 78 models and three Inkling repos, none
for the R9700, and generalised. The R9700 package lives under **`loom-fun-staging`**, a different org, which
that query cannot see. One `curl` on a guessed URL returned 0 bytes and I read that as absence rather than
as a guess that failed. A single `web_search` for "Inkling-2-Mini Loom R9700 tok/s" returns six independent
published sources. The check cost seconds; the wrong conclusion propagated into an executive brief.

## The reference packages (fetched, shas read)

| repo | sha | date | program |
|---|---|---|---|
| `loom-fun-staging/unsloth-Inkling-2-Mini-loom-r9700` | `7158e348b8ba` | 2026-12-01 | `540ca170082badc9…` |
| `loom-fun/unsloth-Inkling-2-Mini-loom` (APU) | — | 2026-12-03 | `6b96631f3fbb91ed…` |

Both publish a `REPORT.md` with per-metric tables and a roofline; the R9700 report carries **both machines**
in separate sessions of the same program, which is why the two tables below share a row structure.

## R9700 (gfx1201), session 2 of the staging report — the denominator we did not have

| metric | reference (Loom) | llama.cpp | roofline | Loom % of roofline |
|---|---|---|---|---|
| decode tok/s, short prompt | **106.4** | 14.9 | — | — |
| decode tok/s, 2k context | **97.6** | 11.3 | — | — |
| decode tok/s, 32k context | **83.1** | — | — | — |
| prefill tok/s, 1k / 2k / 8k / 16k / 32k | **3,061 / 3,634 / 3,812 / 3,632 / 3,205** | 57.6 / 53.6 / 48.7 / 44.6 / — | — | — |
| 4 streams, aggregate decode tok/s | **235.1** | — | — | — |

Roofline inputs they state: measured read bandwidth **620 GB/s**, 191 TFLOP/s, checkpoint
`Inkling-2-Mini-UD-Q4_K_XL.gguf`, `loom-serve --pool_backing=fixed --workers=8`.

## Strix Halo, same report, same program — and the APU package, which is a different program

| metric | staging report, Strix Halo (`540ca170`) | APU package report (`6b96631f`) |
|---|---|---|
| decode short / 2k / 32k | 45.0 / 42.1 / 35.4 | 71.9 / 61.7 / 51.3 |
| prefill 1k / 2k / 8k / 16k / 32k | 1,118 / 1,285 / 1,329 / 1,259 / 1,110 | 2,225 / 2,519 / 2,694 / 2,550 / 2,420 |
| 4 streams aggregate | 96.8 | 124.3 (drafting off) |

**The reference's own two Strix Halo builds differ by ~1.7x.** So "the reference number" for the APU is a
band, not a point: 96.8 to 124.3 on four-stream. Our 69.85-70.41 is **1.39x behind the older program and
1.78x behind the newer one** — the discrepancy is in which build you compare against, and our records have
been quoting only the higher one.

## Where we actually stand

> **Superseded in part — 2026-12-15 (lane W3-B; the rows below are kept exactly as written).** The
> casper row's `0.699` puts our **4x33,390-token** number (`164.36`, the `attnvar-window-20261213`
> baseline at `--max-new 16`) over the reference's **short-prompt** `c4_steady.py` figure
> (`235.1`, re-measured `229.8` with the same script on 2026-12-14/15). Same harness now measures
> ours at **218.8** vs the reference **229.8** → **0.952**
> (`loom-optimized:tools/c2/refbase-20261215/c4-steady-ours-20261215.json`), and at 4x33K/256 the
> reference's **201.97** aggregate is 3 concurrent streams at 40.69 plus one serialized solo session
> at 80.08 while ours is 4 genuinely concurrent at ~40.97 — a per-stream tie
> (`loom-optimized:tools/c2/refbase-20261215/w2a-ref256-window/REPORT.md`). The casper and prefill
> rows change; the APU rows and the Nov-30 single-stream row are untouched by the correction.

| row | ours | reference | ratio |
|---|---|---|---|
| **casper** 4 streams @ 4x32K, undrafted | **164.36** | **235.1** | **0.699 — 1.43x behind** *(ratio superseded 2026-12-15 — see the note above)* |
| casper single-stream short, drafted (2026-11-30) | 97.5 | 106.4 | 0.916 — 1.09x behind |
| casper prefill, incidental (31K tokens in ~7.05 s) | ~4,428 | 3,205 at 32K | **appears ahead — needs a proper measurement, not an incidental** |
| APU 4 streams @ 4x32K | 69.85-70.41 | 96.8-124.3 | 0.56-0.72 |
| APU prefill 12K | 1,307 | 2,420 (32K) / 2,694 (8K) | 0.48-0.54 |

Two of our rows are stale and must not be quoted until re-measured: APU single-row decode at 32K (we have
17.4 greedy from an old pass against their 51.3 drafted) and APU decode at depth (1.05-1.09x, measured
before the S52 deploy).

## Two corrections to my own reasoning, not just to the facts

1. **"int8 would be neutral-to-worse on the R9700" was wrong in scope.** I priced it as a decode-cost
   question only. On the R9700 the published ecosystem uses it as a **capacity** lever:
   `github.com/AddisonJGambhir/loom-inkling2-mini-r9700` ships int8 KV for **448K context against the stock
   package's ~288K f16 at ~127 tok/s (stock 124)**, i.e. +55 % context for a ~2 % decode cost. That is the
   same trade we make with fp8, and it means our fp8-on-casper choice has a published competitor that is
   doing the same thing by another route.
2. **The reference hit our RDNA4 wall independently.** The APU package's card states the R9700 is
   "not a target of this package, not measured: its attention kernels do not compile for RDNA4 on SDK
   0.3.0". That is the same failure I reproduced today — `g_ink_attention_flash2_far` rejected for
   `gfx1201` on a `vector.fragment.load` layout constraint. It is an SDK limitation, not our bug, and it is
   why their R9700 build is a separate repository with its own kernel set.

## Third-party R9700 results (seen in search, not yet fetched — treat as leads)

`github.com/boxwrench/inkling-2-mini-wrench` (108 tok/s short decode, 0.42 s first token, 0.40 s cached-prefix
TTFT at 32K); `abn.is/void/reports/inkling-2-mini-on-amd/` (152 tok/s and 6,200 prefill after hand-patching
seventeen RDNA4 WMMA kernels); `huggingface.co/blog/ravage382/…` (four agents on one R9700: 4 x 196,608
configured, 772,560 resident, **129-135 tok/s aggregate at ~124K depth**); `llamaperf.com` (90.0 t/s, 4-bit,
one run, engine not stated). The blog's depth figure is the closest published match to our production shape
and is worth fetching in full before the next capacity comparison.
