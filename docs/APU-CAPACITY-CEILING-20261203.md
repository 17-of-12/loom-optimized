# APU capacity ceiling: why four 192K agents do not fit, and what would change that

2026-12-03, strix-play (gfx1151, 124.46 GiB GTT, 130.5 GB RAM). Follows the attnv2 promotion
and the first four-session measurements on this box.

## Promotion (done)

`Inkling-attnv2` (`llm.loom 9f9f0426…02343`, `storage.loom 5133094f…` unchanged) is now the APU
production program, serving as `inkling-apu-agent-v2` from
`$HOME/loom-decks/inkling-apu-agent-v2.json`. Verified: registration ready, context 196,608,
pinned, `17×23 → 391`. Basis: 192K A/B, two independent windows, 90 timed requests, arm means
agreeing across windows to ≤ 0.19 % — stock 15.452, int8v3 17.189 (+11.24 %), attnv2 22.046
(**+42.68 %**), attnv2 vs int8 +28.26 %. Effects are 32–125× the within-arm spread. Quality in
the winning arm at 192,023 prompt tokens: needle exact, arithmetic exact.

Honest status: the pre-registered gate returned `VOID_REGIME` in both windows on a regime rule
whose denominator scales with block length (bad-sample counts 0/1/1/2/2/2/1/1/1 over n=14–16);
the co-tenant clause passed on 100 % of 283 samples. An amendment that grades only samples taken
while a timed request is in flight reproduces `SHIP_V2` on both windows at 100 % of qualifying
samples (lowest 2819 MHz against a 2760 floor), but that selector was chosen after seeing the
data, so the promotion rests on the measurement plus a documented post-hoc rule, not on a
certificate. The next window must pre-register the amended rule before its data exists.

## Four concurrent sessions, measured

All prompt sizes measured through `POST /tokenize`; `max_tokens` 32–64 so this is prefill plus a
short decode. Pool 32 GiB, rows 4, context 196,608, `draft_depth 0`.

| shape | result | aggregate | notes |
|---|---|---|---|
| 4 × 47,996 | **4/4** | 55.36 tok/s (13.8/row) | TTFT 157.8 s, pool 26.63 GiB |
| 4 × 95,993 | **4/4** | 36.92 tok/s (9.2/row) | TTFT 406.0 s, pool 28.19 GiB |
| 4 × 98,990 (round 2, same sessions) | **4/4** | — | **TTFT 28.41 s, `cached_tokens` 94,205 = 95.2 %** |
| 4 × 143,993 | **0/4** | — | `code 8`; retry returned 503 "model residency is waiting for capacity" |
| 4 × 191,996 | **0/4** | — | `code 8`, committed 30.63, peak 30.82, cached 25.99 GiB |
| 4 × 191,996 at `--memory_bytes=48gib` | **refused at registration** | — | program-level bound, see below |

Largest four-row shape that worked: **4 × 99,069 tokens**. Warm turns on a shared head are cheap
(28 s against 406 s cold) — the prefix cache does its job at 95 % hit on a 96K session.

## The ceiling is in the program, not the card

`llm.loom` bounds the KV arena with an assumption on `pool_arg`, in positions:

```
g_ink_sconv1_dyn_kv_prep_store   llm.loom:20752   range(%pool_arg, 16, 2097152)
g_ink_sconvt_dyn_kv_prep_store   llm.loom:21826   range(%pool_arg, 16, 2097152)
g_ink_kv_prep_store              llm.loom:23355   range(%pool_arg, 16, 2097152)
g_ink_attn_split                 llm.loom:23428   range(%pool_arg, 16, 2097152)
```

2,097,152 positions × 16,384 B per position (16 planes × 1024 B) = **2^35 B = exactly 32 GiB**.
That is why `--memory_bytes=48gib` cannot even register: the pool geometry is rejected before the
card is asked for anything. The card has 124 GiB; the program only believes in 32.

**Resolved the same day:** the bound was authored conservatism, not arithmetic. Five kernels carry
it (the four above plus `g_ink_kv_prep_store_lv`, which would have refused the build on its own),
while nine others already assume `2,147,483,584`; `@g_kv_offset8` allows 2^27 positions and
`storage.loom` multiplies in i64. Raising all five to `4,194,304` (64 GiB) produced **byte-identical
machine code** across 135 compile roots (HSACO `3259a4828d02402d…` equal on both sides), and
**4 × 191,996 now runs**: 767,984 prompt tokens, charged 41.82 GiB, warm round 2 TTFT 57 s against
1,191 s cold with 97.1 % prefix-cache hits. Production is `inkling-apu-pool64` at `--memory_bytes=64gib`.

The crack: the span variants already carry a much larger bound —

```
g_ink_attn_split_span            llm.loom:23997   range(%pool_arg, 1, 2147483584)
g_ink_attn_split_span_l1         llm.loom:24451   range(%pool_arg, 1, 2147483584)
```

2,147,483,584 = 2^31 − 64, i.e. the bound an index-width limit implies rather than a chosen
arena size. So the program already contains kernels that believe in a far larger pool than the
four kernels that gate registration. Whether the 2^21 bound is load-bearing (index width,
`storage.loom` geometry, a compiled constant in the prepare program) or merely a conservative
assumption inherited from the 32 GiB card is the open question, and it decides whether four 192K
agents are reachable on this box at all.

## What four 192K sessions actually need

Pool committed at each working shape, with resident weights of 16.55 GiB inside that number:

| shape | tokens in flight | pool committed | minus weights | implied bytes/token |
|---|---|---|---|---|
| 4 × 47,996 | 191,984 | 26.63 GiB | 10.08 GiB | 56.4 KiB |
| 4 × 95,993 | 383,972 | 28.19 GiB | 11.64 GiB | 31.8 KiB |
| 4 × 191,996 (refused) | 767,984 | 30.63 GiB at the gate | — | — |

The implied figure falls steeply with context, which means a large fixed term (workspace, the
SWA ring at 1024 positions per plane, page padding) sits inside the same pool and is being
attributed to the first tokens. **The marginal cost per token is therefore not yet established**,
and any capacity plan that assumes either 16 KiB (geometry) or 56 KiB (first measurement) is
guessing. What is solid: the failure occurs at committed 30.63 GiB against a 32 GiB belief, so
4 × 192K needs *some* tens of GiB more than the program will ever admit, and the card has 92 GiB
of headroom past that. The next step is the accounting, not a bigger number.

Three ways to close it, in order of cost:

1. **Raise `pool_arg`** in the four kernels that bound it (and any prepare/storage constant that
   mirrors it) to 2^22 or to the span variants' bound, recompile, and verify with the emulator L1
   ladder plus a needle. If the bound is conservative, this is a small patch with a large payoff;
   if it is tied to 32-bit offset arithmetic, it is a real kernel change and must be scoped as
   one before anyone promises it.
2. **Cut bytes per token.** The SWA ring and the draft plane are outside the 16-plane pool and
   contribute to the measured 21–27 KiB/token; the int8 variant is *larger* than fp8 (17,408 vs
   16,384 B/position) because of its scale side-arena, so int8 is not a capacity lever here.
3. **Accept 4 × 96K as the agent shape.** Measured working, 36.9 tok/s aggregate, 95 % prefix-cache
   hit on warm turns, 28 s warm TTFT. It is a real 4-agent configuration on a 32 GiB belief.

## Cross-check against the R9700

The card reached 4 × 193,001 at 30.43 GiB with drafting and 28.19 GiB without, at 30.06 GiB of
pool. The APU is failing at 30.63 GiB of a 32 GiB belief with four 192K rows because rows cost
more per token here than the card's arithmetic assumed, and because there is no drafting to pay
for (drafting is a measured loss on gfx1151). Same wall, different distance from it.

## Resolution (2026-12-03, same day): the bound was a belief, and four 192K sessions run now

`tools/c2/apu-pool64-20261203/` answers the open question this document posed and ships the fix.

* **Why 2^21** — (a) conservatism, not (b) arithmetic and not (c) a mirrored constant. The number
  is `32 GiB ÷ 16,384 B/position` written into `index.assume` statements. The count is **five**
  kernels, not four: `g_ink_kv_prep_store_lv` (`llm.loom:83429` attnv2 / `:83329` fp8kv) carries
  the same bound and would have refused the build by itself. `prepare.loom` contains no pool bound
  at all (only `pool != 0`), `storage.loom` computes `pool × 16 KiB` in **i64**, and
  `config.decl @llm.pool` already declares `16 … 2,147,483,584` (`llm.loom:50935`) — the nine
  kernels at `2^31−64` are the ones stating a real index-width bound; the five at `2^21` state an
  arena size. `@g_kv_offset8` (`llm.loom:37`) is the only consumer of `pool` and its own bounds
  (row ≤ 2^31−2, position ≤ 2^20−1, physical page ≤ 2^27−1) allow 2^27 positions — 256× more.
* **The patch** — `llm.loom 9f9f0426…` → `4632583b80b36cfe…`, five lines, and **byte-identical
  machine code**: every kernel of both programs compiled with the server's own SDK (135 roots,
  combined HSACO `3259a4828d02402d…` on both sides). The new package `Inkling-attnv2-pool64` and
  the deck `deploy/inkling-apu-pool64.json` left `Inkling-attnv2` and every other package untouched.
* **The ceiling is now exactly 64 GiB** — `--memory_bytes` maps to `bytes ÷ 16,384`, so the patched
  program's top is `4,194,304 × 16,384 = 68,719,476,736 B`; verified serving at 32 GiB (92 commands,
  1,587 kernels, 0 errors), 48 GiB (51,539,607,552 B) and 64 GiB (68,719,476,736 B), with the
  124K needle and `17×23` recovered at every one of the three sizes.
* **Four 192K sessions run** — the shape that returned `code 8` at 32 GiB: `4 × 191,996` → **4/4**,
  767,984 prompt tokens, 2,048 completion tokens, all `finish_reason=length`, pool committed
  44,899,586,048 B (41.82 GiB) against the old 32 GiB belief, `MemAvailable` never below 74.2 GiB.
  Throughput at that shape is **not** established by this one run (three rows at 5.53 tok/s, one at
  0.667); the claim is "it runs", not "it is fast".
* **The per-token question stays open.** The one thing settled: `committed_bytes` tracks resident
  RAM exactly (Δcommitted 14,428,405,760 B vs ΔMemAvailable 14,047,320 kB during the run), while
  `reserved_bytes` sits 1.36–1.64× above the limit and barely moves — so plan against `committed`,
  and 4 × 191,996 costs ~42 GiB of the box's 124.46 GiB.
