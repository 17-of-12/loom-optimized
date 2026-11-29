# Capacity window — card-exclusive, 2026-11-29

**Question.** With the card carrying no workload beyond our own service, does raising per-row
`context_capacity` and `prefix_cache_capacity` enlarge what the engine will admit? The 8-row capacity
experiment (2026-11-29, `prefix_cache_capacity` 8) had been rolled back on the belief that cap 8 could
not become resident alongside the Qwen co-tenant.

**Method.** Variant deploy docs identical to production except the two fields, installed through a
temporary systemd drop-in, service restarted, `/v1/models` polled until the model appeared, one real
completion requested, then production restored from a trap and verified by program hash.

**A methodology bug came first and produced four false negatives.** The first pass polled
`/v1/models` as soon as it answered HTTP 200, and recorded `models=0` for all four variants — read as
"every change breaks residency". It does not: the endpoint answers before the model is resident, and a
correct poll (`len(data) == 1`, up to 5 minutes) shows residency in **5 s**. Same class of error as
measuring before prefill completes; recorded here because the wrong conclusion would have been
plausible.

**Result (each variant: resident, then a real completion returned).**

| variant | context_capacity | prefix_cache | resident | completion |
|---|---:|---:|---|---|
| production | 196,608 | 2 | yes (baseline) | yes |
| ctx262k-pfx2 | 262,144 | 2 | yes, 5 s | yes |
| ctx196k-pfx8 | 196,608 | 8 | yes, ≤ 5 s | yes |
| ctx262k-pfx4 | 262,144 | 4 | yes | yes |
| ctx393k-pfx2 | **393,216** | 2 | yes, 5 s | yes |

4 × 393,216 = **1,572,864 tokens** of configured capacity, 2× the deployed per-row depth, inside the
28 GiB pool (1.57 M × 16 KiB = 24 GiB).

## Prefix reuse under load (same session, later)

Four DISTINCT ~124K-token heads, each requested twice, measured as time to first token.

| config | round 1 (cold) | round 2 (repeat) | hits |
|---|---|---|---:|
| prefix 2, pool 28 GiB (production) | 42.9 43.2 43.2 43.2 | 43.2 43.2 43.2 43.2 | **0/4** |
| prefix 8, pool 28 GiB | 49.0 43.2 43.2 43.3 | 43.2 43.2 43.4 43.3 | **0/4** |
| prefix 8, pool 56 GiB | — | — | refused, see below |

Single head repeated back-to-back *does* hit: 40.8 s cold → **0.6 s** at both capacities. So the cache
works; what it cannot do is hold four deep heads at once. Four heads × 124K × 16 KiB = 7.9 GiB, and with
four rows reserving 12 GiB of a 28 GiB pool the spare budget covers roughly two, which is why raising the
entry count from 2 to 8 changed nothing. **Prefix retention at depth is bounded by pool bytes, not by
`prefix_cache_capacity`.**

**`memory_bytes=56gib` does not work on this host.** The service starts, reports `ready … models: 1`, then
`/v1/models` is empty and every request returns 503. Elastic-pool backing beyond ~28 GiB is not available
here, so 28 GiB is the practical ceiling and "use every drop of RAM" stops at the card.

## How many deep heads stay warm (same session)

One head, repeated with idle gaps, `parameter_idle_ms=15000`, pool 28 GiB:

| gap before the turn | TTFT |
|---|---:|
| cold | 48.7 s |
| 0 s | 0.6 s |
| 30 s | 6.7 s |
| 60 / 120 / 300 s | 6.7 s |

So a single deep head survives at least five minutes idle, and the warm-turn cost after an idle gap is
**6.7 s**, not the 43 s cold prefill. Two distinct heads: one stays warm (0.6 s), one does not (42.2 s).
Three and four distinct heads: **none** stay warm — every turn pays ~43 s.

That is the number that matters for planning, and it revises the earlier explanation in this file: the
budget is not the whole pool (four rows at 124 K used 7.6 GiB of 28 GiB and still missed), and it is not
`prefix_cache_capacity` (2 and 8 behave identically). It behaves like a small fixed retention budget of
roughly one deep head.

## Cold cost by depth, and a threshold that fooled me (same session)

Four distinct heads, two rounds, at three depths:

| depth per head | KV per head | cold prefill (round 1) | round 2 | retained |
|---|---:|---|---|---|
| 48 K | 0.75 GiB | 12.5–18.5 s | 12.6 s every head | **none** |
| 96 K | 1.5 GiB | 30.4–30.5 s | 30.5 s every head | **none** |
| 124 K | 1.9 GiB | 42.9–43.2 s | 43.2 s every head | **none** |

At 48 K the script's "warm (<15 s)" test reported 4/4 because the **cold** prefill is itself 12.6 s.
The heads were not warm; the threshold could not tell a hit from a miss. Two earlier measurement bugs in
this same file have the same shape — accepting HTTP 200 as residency, and four "concurrent" requests with
different prefixes. The general rule: a probe must have a *separation* it can demonstrate, not a threshold
it assumes.

**What the retention budget actually is:** one deep head, independent of depth (48 K, 96 K, 124 K all
behave the same) and independent of total bytes (4 × 48 K = 3 GiB of a 28 GiB pool still misses) and of
`prefix_cache_capacity` (2 and 8 identical). Additional heads are not retained.

**What a hit is worth:** 0.6 s immediately after a request, 6.7 s after an idle gap of 30 s to 5 min.
So the per-turn cost is 0.6–6.7 s for the one warm head and the full cold prefill for every other:
12.6 s at 48 K, 30.5 s at 96 K, 43 s at 124 K.

**Outage, recorded because it happened.** A ladder run installed a drop-in pointing at a variant doc that
did not exist (`ctx196k-pfx4.json`; the built file was `ctx262k-pfx4.json`). The service crash-looped, and
the restore trap never fired because an outer `timeout` killed the script before its EXIT handler. The
service was down for roughly seven minutes and was restored by hand, then verified: active, one model
resident, program `113c95b7adade76d…`. Two rules earned: check the variant doc exists before installing
it, and trap `EXIT INT TERM` — a trap that only handles EXIT is not a restore.

## What this does not establish. Capacity is an admission ceiling, not an allocation: the pool fills
as tokens arrive, and no deep prefill was run — 393 K tokens per row would take hours, and the deepest
*served* operating point with evidence remains 4 × 124 K (soak) and the 4 × 193,140 capacity
measurement. Cap 8's earlier failure was load- or soak-dependent; residency under load is still
untested here.

**Production state after the window.** Service active, one model resident, program
`113c95b7adade76d…` (verified), original drop-in restored, variant docs left in
`[home]deploy/capwin-*` and `[home]deploy/iso-*` on the card host.
