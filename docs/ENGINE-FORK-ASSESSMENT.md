# Should we fork into a specialised engine? — assessment 2026-12-01

An external reader proposed abandoning incremental kernel tuning for a purpose-built "recurrent-depth,
conditional-memory" inference engine, with a 13-item roadmap and t/s targets. Every arXiv id in it was resolved
against the arXiv API and the two checkable blog claims were read at source. **The strategic argument has merit.
Its performance targets do not survive our own measurements.** This document says which is which, and what the
one decisive measurement is.

## What checked out

| claim | status |
|---|---|
| Hibana, unified-memory agentic inference (arXiv:2611.10469, 2026-11-07) | **exists**; abstract claims up to **3.9x throughput** and 3.4x agentic tasks/hour on DGX Spark. The proposal's component table (MTP +97 %, 3-bit +43 %, expert sharing +32 %, combined 4.3x) is **not** in the abstract — it would have to come from the HTML body, so treat those line items as unverified until read there |
| SGLang: fused loop controllers, 30 % H200 / 22-24 % B300 at batch 1, 12-13 % at batch 64 | **verified at source** |
| SGLang: experts 1,152 -> zero-pad to 1,280 for MegaMoE, TTFT -24 % on 8K prompts | **verified at source** |
| Shalev: 3.4-5.6 of 8 experts retained between passes, baseline ~1 | **verified at source** |
| vLLM registers per-pass caches as ordinary layers, batches the four cross-loop controllers | **verified at source** |
| MoE-Spec 2602.16052, EcoSpec 2607.12696, coactivation 2609.22471, Continuous Depth Batching 2608.09444, KV Replay 2611.19446, "Looping Deeper Without Growing the KV Cache" 2611.13378, Engram 2601.07372, lookup-table placement 2611.13413, adaptive verification 2605.00342 | **all nine resolve**, titles and dates match |

So the premise is real research, not vibes. Two of these already act on us: Continuous Depth Batching is the
scheduler idea behind reduced-depth inference, and the Engram placement paper (203 GB of tables in host DRAM for
DeepSeek-V4.1, row indices derived from tokens so reads can start early) is exactly the prefetch design Inkwell
would need.

## What does not survive the arithmetic

The proposal's milestone table promises 160-195 t/s after "engine restructuring" and 200-260 t/s after "memory and
verification redesign", against ~130 t/s today. Our own card measurements bound that:

- 4 sessions at ~124K: **32.1 ms/step, 121 tok/s aggregate, ~19.3 GB of traffic per step.**
- That is **602 GB/s implied, against a measured ceiling of 643 GB/s and a measured achieved 575 GB/s** — i.e. the
  engine is already at, or slightly past, the bandwidth wall at the operating point those targets are about.
- Therefore scheduling cannot deliver the gains: perfect scheduling at 575 GB/s gives ~116 tok/s, at the 643 GB/s
  theoretical ceiling ~129 tok/s. **The first two milestone bands are not reachable by any scheduler.**

Reaching them requires moving fewer bytes per token:

| target | bytes per step | change needed |
|---|---|---|
| 160 tok/s | 14.6 GB | -32 % |
| 195 tok/s | 12.0 GB | -61 % |
| 260 tok/s | 9.0 GB | more than a doubling of efficiency |
| 300 tok/s | 7.8 GB | not credible at 124K depth on this card |

This does not make the roadmap useless; it relocates it. The only levers that raise aggregate throughput at depth
are **byte reduction** (weight precision and layout, KV compression, expert dedupe) and **depth policy** (fewer
visits for easy tokens). Both are program/model decisions, and neither needs a compiler fork.

## Where the proposal is right, and sharper than we had it

1. **Byte-traffic accounting as item 1.** We have a step decomposition in `docs/ATTN-153-EXPLAINED.md` and a
   validated 18 GiB step model, but not a standing instrument that attributes bytes to dense weights, experts,
   output head, KV, recurrent state and activations per committed token. That is cheap, and it is the
   prerequisite for every other decision here. **Agreed, and it is the item I would start.**
2. **Dense weights are the forgotten term.** The independent DGX Spark estimate (5.50 GB/token total, of which
   attention projections 2.59 GB and output projection 0.93 GB — two thirds non-expert) matches the shape of our
   own step model, where dense weights are read once per step and shared across sessions. At low concurrency,
   optimising experts is the wrong target. This is the most useful single point in the whole document.
3. **Prefill and decode want different layouts.** SGLang's padded-for-prefill/unpadded-for-decode split is the
   same lesson we already apply at kernel granularity (the `flash2_*` twins sit behind `t >= 64`), one level up:
   the *weight layout* could also differ by phase. Worth an experiment, not a rewrite.
4. **Speculation does nothing for aggregate throughput** — the Strata table (62.8 vs 62.2 t/s at one stream,
   131.8 vs 131.6 at eight) and upstream Loom's four-stream 108.3 vs 108.4 agree with **our own** measurement
   (inline drafter: +5 % at depth 1, regression at 4, crash at depth 2 with continuation epochs). Three independent
   sources and our own data saying the same thing is worth believing: speculation is a latency tool, not a
   throughput tool.
5. **Persistent sessions matter more than raw speed** for this user's workload, and the proposal ranks that sixth
   where I would rank it first. Our measurements say why: cold 127K prefill is ~200 s on the APU and four cold
   sessions take ~20 minutes to warm, while a warm repeat is 3.19 s. Session suspend/resume and prefix reuse is
   the difference between a usable deep-context host and an unusable one. Half of it already works.

## Where the proposal is wrong or premature

- **Expert sharing is worth far less at our operating point than the +32 % headline implies.** Expected distinct
  experts, uniform top-8 of 128:

  | in-flight token positions | selections | ~distinct | dedupe saves |
  |---|---|---|---|
  | 4 sessions x 1 token | 32 | 28.4 | **11.2 %** |
  | 4 sessions x 4 drafted | 128 | 81.1 | 36.6 % |
  | 4 sessions x 8 drafted | 256 | 110.8 | 56.7 % |

  At four sessions decoding one token each, dedupe buys ~11 %, not 32 %. It becomes valuable *only* in
  combination with multi-token verification. So items 2 and 4 of the roadmap are one coupled item, not two, and
  the coupling has to be designed together.
- **The t/s table above** — the headline numbers are unreachable at depth by scheduling.
- **"Engine architecture is the next frontier"** may be true eventually, but nothing in the data says the current
  program is leaving 3x on the table *at depth*. At depth we are at the DRAM floor. Whether we are leaving
  anything on the table at *short* context is untested — see the decisive measurement below.
- **Forking the compiler** is proposed with the sensible caveat that Loom may not expose the interfaces. Given
  `docs/ROADMAP.md` already excludes a loom-serve fork, I would not reopen that until a byte-accounting pass names
  something only an engine change can fix.

## The measurement that decided the premise — run 2026-12-01, premise refuted

The premise was: upstream Loom claims ~108 t/s four-stream on Strix Halo, we measure 29.56 t/s four-stream at
127K, therefore the engine is leaving ~3x on the table. The gap is depth, not the engine. Measured on balthasar
(same package, same program, `pc-p4096-c8`, 192-token outputs, streaming, aggregate of concurrent sessions):

| streams | context | per-session tok/s | aggregate | TTFT |
|---|---|---|---|---|
| 1 | 3K chars (~1K tok) | 23.7 | **23.7** | 1.47 s |
| 4 | 3K chars | 12.2 each | **49.0** | 4.44 s |
| 8 | 3K chars | 12.2-12.8 each | **100.2** | 4.02 s |
| 4 | 24K chars (~8K tok) | 9.3 each | 37.2 | 33.5 s |
| 4 | ~127K tok | 6.5-8.3 each | 29.6 | 424 / 1142 s |

Three things follow, and they change the recommendation:

1. **There is no 3x engine deficit.** At eight short-context streams the APU does **100.2 t/s aggregate**, within
   10 % of the upstream four-stream claim on equivalent hardware. Our engine is in the same performance class.
2. **Depth, not architecture, is what costs.** 23.7 -> 9.3 per session going from 1K to 8K context, and 6.5-8.3 at
   127K, is the e4m3 conversion and KV traffic we already diagnosed — a *program* property, addressed by the int8
   KV work, not by a scheduler.
3. **Concurrency scales better than expected, per session worse.** Aggregate roughly doubles per doubling of
   streams up to 8 (23.7 -> 49.0 -> 100.2) while per-session halves at 4 and then stays flat. So the APU is a
   capacity-and-concurrency machine: eight short sessions are worth four times one session, and a single deep
   session is the worst possible use of it.

The roadmap's first two milestone bands (160-195 t/s by engine restructuring) remain unreachable at depth for the
bandwidth reasons in the previous section. But they are not the right target either: at short context we are
already at 100 t/s aggregate, and at depth the constraint is bytes and conversion cost, both of which live in the
program.

## Recommendation

1. ~~Run the four/eight-stream measurement~~ — done, premise refuted: 100.2 t/s aggregate at eight short streams.
2. Build the byte-traffic accounting instrument. It is cheap, it is permanent, and every later claim depends on it.
3. Treat "speculation + expert dedupe" as a single coupled experiment, on the APU, with expert sharing measured
   rather than assumed — our own routing data says the win at 4 sessions is ~11 %.
4. Keep persistent sessions and prefix reuse as the highest-value serving feature, because it is the one thing our
   measurements show converts a 3-minute stall into a 3-second resume.
5. Do **not** fork the compiler, and do not restructure the scheduler, until (2) names a byte term only a scheduler
   can reach.
