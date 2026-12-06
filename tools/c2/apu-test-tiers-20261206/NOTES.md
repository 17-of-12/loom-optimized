# Test tiers on the APU: what a test costs, and what a "quick" deck actually buys

Measured 2026-12-06 after the reboot, production program BF
`854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360`, prod deck
`inkling-apu-pool64` (rows 4, context 196,608, prefix cache 16). Every number is a wall
clock from `curl`/urllib against `http://192.168.6.143:8402/v1`, `temperature: 0`.

## The table

| what | shape | wall |
|---|---|---|
| probe | 2K prompt, cap 1200 -> content `391` | **1.5 s** |
| smoke, cold | 12,023 tok prompt, cached 0 | **8.9-9.8 s** |
| smoke, warm | 9,625 tok prompt, cached 8,191 | **2.8 s** |
| mid | 38,423 tok prompt, cached 8,192 | **22.6 s** |
| two identical 8K, concurrent | same prompt twice | **4.1 s total** (prefix shared) |
| four distinct 12K, concurrent | rows 4, four different prefixes | **8.42 s total** (6.5-8.4 s each) |
| single row 126K | the pre-registered A/B point | **106 s** |
| single row 261K | deepest single-row point | **289 s** |
| 4x192K soak round | admission + repeat | **~21 min** |
| service restart | deck swap, start -> model listed | **6.2-6.3 s** |

Consequence: a smoke test that exercises the far path (`cFAR_MIN = 1056`, so a prompt over
~1,056 tokens reaches it) costs **9 s cold**, not 289 s. Four of them, in parallel on the
existing 4-row deck, cost one request's time. The deep depths are needed for a *verdict*,
not for "does this build work".

## What a testing-quick deck buys, and what it does not

`deploy/inkling-apu-quick.json` was built and measured: rows 1, 32,768 context, prefix cache
0, no drafting.

- Restart cost is **the same** (6.32 s quick vs 6.20 s prod), because the pool is elastic and
  the program is already prepared. **The quick deck saves no startup time** - the original
  hypothesis for it was wrong, and this is the measurement that says so.
- rows 1 **serialises**: two concurrent 8K requests took 13.2 s (one waited 6.6 s behind the
  other). Concurrency needs rows >= 2. A quick deck that forbids concurrency is slower for
  parallel testing than the production deck, so its only honest use is a *deterministic
  single-stream* test - no admission interaction, no cache churn, no 4-row noise.
- Pool memory is not a lever either: `--pool_backing=elastic` already charges only what is
  used, so "give a test less memory" is not a thing the deck changes. What the deck changes
  is rows, context, cache and drafting, i.e. the *interactions* a short test would otherwise
  pick up.

## Two defects found while measuring

1. **`/v1/models` is empty for several seconds after the journal says ready.** The service
   logs `{"event":"ready","address":"0.0.0.0:8402","models":1}` and then `GET /v1/models`
   returns `{"object":"list","data":[]}` for ~6 s. A health check that asserts HTTP 200 is
   satisfied; one that reads `data[0]` raises `IndexError`. Readiness must be
   "non-empty model list", not "port answers". Cost: one failed test run here.
2. **The repo deck drifted behind the live deck.** `deploy/inkling-apu-pool64.json` carries
   `prefix_cache_capacity: 8`; the live deck carries 16. Serving the repo copy silently
   reverts the cache and changes the repeat rows the admission gate reports. Fixed in the
   same commit as this note.

## One unexplained anomaly, filed not attributed

Two **distinct** approx-9.6K prompts issued concurrently to the 4-row deck took **251.7 s and
251.3 s**, both reporting `cached_tokens` 8191/8192, with empty content at cap 64. Three
subsequent cold prompts of ~12K tokens took 8.9 / 9.15 / 9.82 s with `cached_tokens` 0, and
the four-way concurrent run afterwards took 8.4 s total. So cold prefill at this size is ~9 s
and 251 s is two orders out. Candidate mechanisms, none tested: a same-slot race between two
requests that both report a partial cache hit; an admission wait mis-accounted as inference;
the cached-prefix *extension* path being slow at an 8,192-token epoch boundary. Until it is
attributed, a short parallel test that reports a >10x outlier should be re-run alone before
its number is believed - and any A/B that runs two arms concurrently inherits this risk.
