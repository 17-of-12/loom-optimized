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
**4 × 191,996 now runs**: 767,984 prompt tokens, charged ~~41.82 GiB~~ (that number belongs to the
48 GiB run and includes 30.47 GiB of other sessions' KV already resident; the measured cost of the
same shape on a freshly restarted server is 37,114,957,824 B = 34.57 GiB — see the last section),
warm round 2 TTFT 57 s against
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
guessing. *(Superseded 2026-12-03 10:37Z: the marginal cost was then measured by class — see "The
definitive four-agent measurement" at the end — and this derived column is one of the numbers it
corrects: folding `workspace` and other sessions' cached lineages into a per-token figure is what
produced 56.4 / 31.8 KiB.)* What is solid: the failure occurs at committed 30.63 GiB against a 32 GiB belief, so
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
  0.667); the claim is "it runs", not "it is fast". *(That 44,899,586,048 B figure is the
  `apu-pool64-20261203/burst/status-head192p64-after.json` `pool_after`: its `parameters` term is
  16,208,967,680 B, only 0.43 GiB above the fresh-restart baseline, so 30.47 GiB of its `retained`
  was other sessions' KV. The controlled figure for this shape is 37,114,957,824 B = 34.57 GiB, and
  the 0.667 row was a timed-out `max_tokens 1` probe that took 948 s — not a measurement.)*
* **The per-token question — answered later the same day.** `tools/c2/apu-4x192k-bench-20261203/`
  measured five resident states in one window against a **fresh-restart baseline of 201,326,592 B**
  and split the pool classes instead of folding them: `retained − parameters − storage − workspace`
  per context token = **19,166 / 19,189 / 19,171 / 19,202 / 18,537 B/token** (M = 1 cold, M = 4 cold
  peak, M = 4 cold after, M = 4 warm, M = 5) — **≈ 19.2 KiB/token**, spread 3.4 %. Not 16 KiB/token
  (the geometric figure, 17 % low) and not the 21.3–27.6 KiB/token `apu-concurrency-20261203`
  published (its numerator carried the workspace and other sessions' lineages). The one thing that
  stays exactly as written is `limit_bytes = 68,719,476,736` — reproduced in 12/12 status
  snapshots; the "`committed_bytes` tracks resident RAM exactly" pairing does not survive a fresh
  restart, where `committed` is 0.19 GiB while GTT already holds 26.72 GiB.

## The definitive four-agent measurement (2026-12-03 10:03Z – 10:37Z)

`tools/c2/apu-4x192k-bench-20261203/` — gate (`gate4x192k.py`, G1–G6) committed 09:54:48Z,
**before any request**; verdict **PASS**. The protocol and the answer, not only the answer:

| measurement | value |
|---|---|
| one session, cold, 191,971 tokens, fresh restart | **21.629 tok/s**, TTFT 269.795 s |
| four sessions, cold, 767,959 tokens, fresh restart | **21.359 tok/s aggregate** (5.131 / 5.408 / 5.404 / 5.416 per row), TTFT p50 1,207.632 s, wall 1,303.08 s |
| **M = 4 vs M = 1 at the same depth** | **0.9875×** |
| one session with four others resident (r3 probe) | 21.541 tok/s, TTFT 264.581 s (−0.4 % vs the cold single) |
| warm round (own history + 2,000 tokens) | 21.320 tok/s, TTFT 57.225 s, `cached` 188,413–188,416 (97.1 %) |
| pool at the four-row moment | params 17,384,951,808 · storage 151,379,968 · workspace 4,842,323,968 · **retained 37,114,957,824** (limit 68,719,476,736), `active_requests 4` |
| memory | `MemAvailable` trough 78,235,404 kB (74.611 GiB), 409 samples at 5 s, 0 sampler errors |
| health | 12/12 status bodies `registration: ready`, zero `code 8`, zero 503, two restarts (6.2 s / 8.2 s to ready) |

Two things this document left open, now closed:

1. **Batching buys no throughput at 192K on this box.** `aggregate(M=4) / aggregate(M=1) = 0.9875`;
   per-row rate 21.629/4 ≈ 5.41 single-session vs 5.34 measured mean. Decode at this depth is
   KV-bandwidth-bound — four rows share the bandwidth instead of adding to it. "Four agents on one
   APU" is an isolation-and-scheduling claim (4 sessions for the throughput of 1, at 4.5× the TTFT),
   not a throughput claim. It also confirms the 192K A/B's single-session figure (22.046) to within
   1.9 % from an independent driver.
2. **The 97.1 % warm hit is per-session lineage caching, not a shared head.** The `head192p64`
   window attributed its identical `cached_tokens` to a shared 189,996-token head; this window's
   four r1 prompts are four different seeds (three byte-identical to the strings `apu-concurrency`
   and the pool64 burst recorded) and reproduce the same 97.1 %, while a fresh fifth session reports
   `cached 0`. Identical cached numbers across two window shapes are explained by per-session
   caching plus the 2,015-token page-rounding gap — no shared-content hypothesis needed.
3. **`max_tokens 1` is not a cheap probe**: 269.8 s and 23.58 s of wall for one session's prefill +
   one token, and 1,207.6 s / 99.4 s for a four-row round. The 948 s "0.667 tok/s" row in `pool64`
   and the "minutes per measurement" friction line are this cost, now priced.
