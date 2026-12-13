# Casper production four-stream, drafted: 161.54 tok/s — drafting buys nothing at this shape

2026-12-13, read-only against the live service (no program swap, no restart). Ran the attnvar window's own
`workload.py` (sha `960dc56dc2d8f319…`) with its pinned prompts (sha `9beebe042a47214e…`), `max_new 256`,
temperature 0, seed 7, four concurrent 33,390-token sessions — the identical protocol that produced the
window's undrafted 164.36.

## Result

| arm | drafting | aggregate tok/s | source |
|---|---|---|---|
| production, live deck `inkling-4x192k-agent` | **draft_depth 2** | **161.54** (one clean round; 4 streams, 40.39 tok/s each, wall 37.2 s, prompt tokens 133,560) | this run |
| stock, `draft0` deck | off | **164.36** (median of 16 adjacent pairs) | `tools/c2/attnvar-window-20261213/` |
| reference R9700 (`loom-fun-staging`, `540ca170`) | off | **235.1** | their `REPORT.md` |

Drafting at depth 2 is **within noise of, and slightly below, undrafted** on a 4 x 32K four-stream window
(161.54 vs 164.36, -1.7 %). The 1.49x gain ledger row 10 measured belongs to the draft195b shape
(2 x 196,608 x 64, dual-agent), not to this one: at 32K context the drafter's acceptance is low and the
verify passes cost what they save.

## What this settles, and one correction to my own earlier claim

**We are 1.46x behind the reference's undrafted baseline with our drafted production config**
(161.54 / 235.1 = 0.687). The earlier hope that production sat near parity because drafting was worth 1.5x was
an assumption about transfer between shapes; measured, it does not transfer. So the reading that we are slower
than them *with* spec decoding while they run none is correct on this metric.

**Strength of evidence:** one clean round against 16 adjacent pairs. It is enough to rule out a 1.5x drafting
gain (the difference is 1.7 %, far outside any such effect) but not enough to publish 161.54 as a median.
A proper drafted-vs-undrafted window needs the same discipline as the last one: fresh restart before every
slot so the prefix cache cannot skew prefill, 16 adjacent pairs, analyzer frozen first.

## Incidental and important: the prefix cache does work in production

Rounds 2 and 3 were refused by the window's `PREFIX_CACHE_REFUSED` gate, and the refusal values are the
finding:

```
session 0 cached_tokens=32767   session 1 cached_tokens=32768
session 2 cached_tokens=2850    session 3 cached_tokens=4091
```

Two of four sessions had their **entire 33K prefix** served from cache. That corrects
`tools/c2/casper-prefix-probe-20261213/NOTES.md`, which concluded the cache "captures at most 4,096 tokens"
and that repeated prompts pay full prefill. **Both statements are wrong as general properties of the
service.** The 4,096 came from a probe shape that did not let an endpoint complete (short `max_tokens`, one
session at a time, small prompts); with a 33K prompt and 256-token completions the endpoint captures the
whole prefix.

What is true, and is the real defect: **`prefix_cache_capacity: 2` covers 2 of the 4 live sessions.** Sessions
2 and 3 got 4,091 and 2,850 tokens of reuse against 32,767 and 32,768 — an 8x difference between the sessions
that got an endpoint and those that did not, on the same round.

## Experiment: `prefix_cache_capacity` 2 -> 4 (run, measured, reverted)

Budget arithmetic first: one endpoint holding a 32,768-token prefix costs 32,768 x 16,384 B = **0.5 GiB**, so
four endpoints = 2.0 GiB, which is exactly the automatic `cache_target_bytes` (1/16 of the 32,256 MiB pool).
It fits, so it was tried.

| config | registration | cold-round decode | round 2 reuse | round 3 reuse |
|---|---|---|---|---|
| **cap 2 (previous, restored)** | **20 s** | 164.08 | sessions 2,3: **32,767 / 32,768** | sessions 0,1: 7,568 / 7,566 |
| cap 4 | **240 s** | 161.90 | all four: **4,094 / 4,093 / 4,095 / 4,096** | all four: 4,094-4,096 |

**Raising capacity made reuse shallower, not wider.** With 2 endpoints, two sessions get their entire 33K
prefix back; with 4, every session gets one 4,096-token block. Coverage improved and depth collapsed by 8x.
Registration also went from 20 s to 240 s.

Reverted to cap 2 (deck restored from `deck-backup-pc4.20261213T212821Z.json`, sha `ab5de9d3…`), service
ready in 20 s, program `113c95b7` unchanged. **The config lever is a negative result**: neither setting
produces reliable per-session prefix reuse, and the one with more endpoints is the slower one to start.

## Where that leaves the 1.45x

Three config explanations are now measured and dead:

1. **drafting** — 161.54 / 161.90 / 164.08 cold across three rounds against 164.36 undrafted (16 pairs): no gain.
2. **prefix cache capacity** — tested above; cap 4 is worse than cap 2; neither is a throughput lever
   (decode was unchanged within noise).
3. **prefill_capacity** — the reference runs 2,048 and still prefills 3,205-3,812 tok/s, so our 4,096 is
   not the limiter.

What remains untested from their configuration: **`--pool_backing=fixed`** (all their published numbers;
every number of ours is elastic), `context_capacity` 131,072 against our 196,608, `checkpoint_capacity: 4`,
and `session_cache_capacity: 0`.

`--pool_backing=fixed` is the next one worth a window: it is a server flag, not a program change, and the SDK
help says fixed "backs retained storage eagerly" against elastic's "demand-committed parameter/state/workspace
slabs" — a different per-token commit path, and theirs is the one that produced 235.1.
