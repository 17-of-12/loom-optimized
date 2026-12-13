# Casper prefix cache: measured zero reuse on the live service (2026-12-13)

Read-only probe against `loom-serve-gfx12` on the live deck
(`deploy-inkling-4x192k-agent.json`, `prefix_cache_capacity: 2`, `draft_depth 2`,
`--memory_bytes=32256mib`). No configuration was changed.

Method: four distinct ~31,000-token prompts, each sent twice in the same order, `max_tokens 8`,
`temperature 0`. TTFT proxied by wall time (prefill dominates at this length).

| request | wall | prompt_tokens | cached_tokens |
|---|---|---|---|
| p1-cold | 7.05 s | 31,221 | **0** |
| p2-cold | 7.07 s | 31,281 | **0** |
| p3-cold | 7.06 s | 31,081 | **0** |
| p4-cold | 7.12 s | 31,221 | **0** |
| p1-repeat | 7.15 s | 31,221 | **0** |
| p2-repeat | 7.15 s | 31,281 | **0** |
| p3-repeat | 7.13 s | 31,081 | **0** |
| p4-repeat | 7.17 s | 31,221 | **0** |

**Every repeat pays full prefill.** 31K tokens in ~7.05 s is 4,428 tok/s of prefill, which is fast; the
point is that it is paid again for an identical prompt. Our own probe 1c measured 0.19 s and 99.98 %
cached tokens at 60 k with cap 8, so the mechanism works when it has room.

## Why: a capacity trade, not a mis-set field

The prefix cache is charged at the same 16,384 B/token as the KV deck, so caching competes directly with
context:

| item | cost |
|---|---|
| one 31K cached prefix | 31,000 x 16,384 B = **0.48 GiB** |
| four (the live `max_sessions`) | **1.93 GiB** |
| one 60K cached prefix (probe 1c's size) | 0.94 GiB |
| spare in the live pool at 4 x 193,001 with drafting | **~1.07 GiB** (30.43 committed of 31.50) |

`prefix_cache_capacity: 2` against a four-session working set is LRU thrash: p3 and p4 evict p1 and p2
before their repeats arrive, so no request finds its own prefix. **Capacity 4, the smallest count that
covers the live working set at this length, needs ~1.9 GiB; the deck has ~1.07 GiB.**

The two things holding the room are both worth more than prefix reuse: `draft_depth 2` (ledger row 10
measured the drafted arm at 1.49x the undrafted median) costs ~2.2 GiB, and the 192K context deck costs the
rest. So the live configuration trades cold repeats for four concurrent 192K sessions with drafting — a
defensible choice that **no record states**.

## What the record must carry

1. The deck's `options.notes` still argue for `prefix_cache_capacity=8`, which is neither the field's value
   nor affordable here. That contradiction is the defect.
2. Under a four-session working set the observed behaviour is **no prefix reuse at all**, so any workflow
   or measurement that assumes warm repeats on casper is wrong. `docs/50` row 127 tracks the question.
3. If prefix reuse is wanted on this host it has to be bought: fewer sessions, shorter context, or
   `draft_depth 0`. State which, and measure it.
