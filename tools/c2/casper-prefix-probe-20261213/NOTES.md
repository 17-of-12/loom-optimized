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

## Second round (same day): the 4,096 ceiling is a separate limit, not thrash

The first round rotated four prompts, so capacity 2 evicting each before its repeat was one explanation.
A second round repeated *the same prompt immediately*, which removes thrash entirely:

| prompt tokens | first | immediate repeat | third |
|---|---|---|---|
| 3,916 | cached 0 | cached **0** | cached 0 |
| 9,330 | cached 0 | cached **4,096** | — |
| 11,961 (turn 1 of a growing chat) | cached 0 | — | — |
| 11,979 (turn 2) | — | cached **4,096** | — |
| 11,997 (turn 3) | — | cached **4,096** | — |
| 12,704 | cached 0 | cached **4,096** | — |
| 15,728 | cached 0 | cached **4,096** | cached 4,096 |

Two facts, and the first corrects this note's earlier framing:

1. **The cache captures at most 4,096 tokens per request**, at every length from 9.3K to 15.7K, on an
   immediate repeat with nothing else competing. That is not thrash; it is a hard ceiling, and it equals
   `prefill_capacity: 4096` exactly — the documented "maximum tokens admitted to one submission across all
   active rows". A 3,916-token prompt caches **nothing**, consistent with capture happening only at
   submission boundaries.
2. Thrash is still real but is a *second* effect: with four rotating 31K prompts every hit was 0, because
   capacity 2 cannot hold a four-session working set.

So the honest current state: **on a growing agent conversation, each turn re-prefills (history − 4,096)
tokens.** At 12K that is 66 % re-work; at 188K it is 98 %. Measured wall time for a turn-2 repeat was
1.69 s against 2.49 s cold — a 32 % saving on a 12K prompt, and it does not grow with the prompt.

## Why the November record disagrees, and why the deck cannot be trusted

`/opt/loom/deploy-fp8-4x192k-big.json` — the deck ledger row 1 says was deployed with
`prefix_cache_capacity: 8` — **carries `2` in that field today**, while its `options.notes` still argue for
8 and cite probe 1c's 99.98 % cached / 0.19 s at 60 k. The live agent deck likewise carries 2. Ledger row 1
records the deploy doc as sha `2521af2f…` with `prefix_cache_capacity: 8`; that file is no longer what is at
that path. Either the value was applied by a drop-in that later changed, or the deck was rebuilt from an
older template and kept the newer notes. This is the trap-44 class precisely: **a label that is not the
shape, in the one file the deployment rule says to read.**

Either way, probe 1c's 99.98 % is not reproducible from any deck on the host today, and today's ceiling is
4,096. The two are not the same configuration.

## Can it be fixed? Two one-field experiments, both reversible

Neither is a code change; both are a deck field, a restart, and this same five-minute probe as the check.

| experiment | change | what it tests | cost if it works |
|---|---|---|---|
| A | `prefill_capacity` 4096 -> 16384 | whether the 4,096 capture ceiling is submission-bounded (the exact coincidence says it is) | larger prefill submissions; prefill batching and fairness across four rows may change |
| B | `prefix_cache_capacity` 2 -> 8 | whether endpoint count raises capture depth as probe 1c's notes imply | up to ~4.0-4.3 GiB at four sessions, against ~1.07 GiB spare in the live pool |

A is the cheaper and more likely lever; B is the one the November record claims was measured. Do them one at
a time, on a scratch deck, with the probe as the acceptance test, and roll back if registration or a
four-session burst refuses.
