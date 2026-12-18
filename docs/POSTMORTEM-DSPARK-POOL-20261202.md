# POSTMORTEM-DSPARK-POOL-20261202 — DSpark draft_depth 2 at 4×192K: 21.4 GiB of cached deactivated weights (original drafter-state headline retracted)

> **READ THIS FIRST (restated 2026-12-18).** The original headline and "The actual mechanism"
> section below attributed the 21.406 GiB `cached` bucket to drafter state. That attribution is
> **retracted** by the two Correction sections at the end of this page: the bytes were
> **deactivated primary weights** left cached after a failed 4×60K burst that produced 0 tokens
> and never reactivated them. The drafter is the model's **in-model MTP head** (converted GGUF
> ~402 MB, token embeddings and LM head borrowed from the target); its measured serving cost is
> ~0.36 GiB of weights plus ~0.7-1.7 GiB of draft region/state, not 21 GiB. Do not quote the
> original headline or the 21.4 GiB figure as a drafting memory requirement.

Date 2026-12-02. Scope: the card (casper, R9700 gfx1201, `loom-serve-gfx12` :8402) plus a clean gfx1151
reproduction on strix-play. No blame: both were made from the best numbers available at the time.

## What the operators saw

Within days of the 2026-11-30 13:00 deploy (ledger row 10, `draft_depth 2`), the card refused deep rounds:
every request returned HTTP 503 ("model residency is waiting for capacity"), `/v1/status` showed
`registration: failed` with `error.code 8` ("physical pool cannot back model parameters"), and the service
stayed `active`. A `systemctl restart` restored `registration: ready` in about 45 s; the next round ran fine
until the pool filled again. The telemetry read as a capacity problem — committed ~28.6 GiB against the
28 GiB limit, ~23.6 GiB in `retained.cached` — and was recorded as "capacity exhaustion"; the two
investigations that followed chased that reading.

## The actual mechanism

> **The analysis in this section is the original, retracted attribution; kept for the record.**

The deploy enabled DSpark speculative decoding (`draft_depth 2`) on a pool sized for 4×192K at `draft_depth 0`.
The drafter is the model's own MTP block exported standalone
(`dspark-Inkling-2-Mini-Q8_0.gguf`, 402 MB; dflash arch, block_size 8 = anchor + 7 slots, 3 non-causal
layers, sliding-window pattern [1,0,1] w=1024, ctx taps `attn_k_ctx`/`attn_v_ctx [2304,1024]` from target
layers [5,23,41,48], markov_rank 256). With speculation on, every active span keeps drafter state in the
pool, and that state is retained, not released. On a clean host, a 4×60K concurrent burst leaves **21.406 GiB in the pool's `cached` bucket at
depth 2 vs 0.010 GiB at depth 0** (0.052 after the second burst). Over 17.6 GB of weights, the retained
draft state pins the pool at 26.250/26.805 GiB committed against the 28 GiB limit, and the SDK escalates
the resulting refusal into a **terminal `registration: failed` (code 8)** that only a restart clears. Depth
2 also produced zero output tokens on all four burst requests.

## Why it looked like capacity

The startup virtual reservation is nearly identical across depths — 48.067 GiB at d2 vs 47.578 GiB at d0;
the speculation booking itself is only ~0.47 GiB — so pre-registration checks and budget arithmetic could
not see the cost: it only exists after the first speculative burst. The failure signature (code 8, all-503,
restart-only recovery, `retained.cached` full) matches the older resid-20261129 elastic-pool residency
defect, which had a different trigger. Every published capacity number — 772,560 resident tokens
across 4×193,140 at 27.16 GiB, and 121 tok/s aggregate at 4×124K — was measured at `draft_depth 0`; that
is why the pool always looked like it fit.

## Hypotheses tested and refuted (measured; both neutral)

1. **The `--parameter_idle_ms` lever.** resid-20261129 is released by the idle trim, so the drop-in was
   tried with `--parameter_idle_ms=15000` removed; the failure reproduced unchanged on the first burst
   after a clean start — the retention is not idle behaviour.
2. **Reservation sizing.** The speculation startup reservation is only ~0.47 GiB (48.067 vs 47.578 GiB);
   re-budgeting against the booking changed nothing — the cost is runtime retention (21.4 GiB), not booking.
3. **`draft_depth 8` as a lever.** Illegal: `prepare.loom:95` `@require draft_depth <= 7` refuses at prepare with code 3; the valid range is 0 or 1..7, not the 0..15 in `docs/PARAMETER-SPACE.md`.
4. **Speculation slow but safe.** Not at this pool size: depth 2 served 0/4 of the 4×60K burst (0 tokens
   each) and killed the pool; depth 0 served 4/4 twice (0.010 GiB cached) at 18.08–18.32 tok/s at 127K
   (stock anchor 18.18–18.36).

Casper had measured the same 21.4 GiB and code 8 on the card earlier the same day; strix-play reproduces it.

## The fix

`draft_depth 0` on the 4×192K deck, checked in as `deploy/deploy-fp8-4x192k-big.draft0.json` (swap into the
drop-in, restart, verify `registration: ready` plus a real completion). There is no legal depth at which
the draft path both pays and survives on a pool sized for 4×192K: the 21.4 GiB retention alone is ~3.5× the
~6 GiB headroom a 4×60K load leaves under the 28 GiB limit. Reconsidering speculation needs a much larger
pool and a fix for the draft path's empty-completion behaviour under concurrency; neither exists in
hrx-loom 0.3.0.

## The detection gap

No existing gate sees the cost, because it is a runtime retention that only appears after the first burst.
What would have caught it in hours:

- **A pool-`cached` delta before/after a representative burst** (4×60K via `tools/c2/burst4.py` on a clean
  host) as part of any change to a draft field. Depth 2 shows 21.4 GiB vs 0.010 GiB in a three-minute test;
  the draft195b window validated depth 2 only on the 2×196,608×64 shape (64-token outputs, two sessions);
  the 4×192K retention was never measured, and the preflight checks pool-geometry strides, not pool charge.
- **Treat a terminal code 8 as a configuration event**: correlate `registration: failed` with the most
  recent deck/drop-in change; the two wrong investigations followed from the signature matching the older
  defect.

## Follow-ups

- Card: swap to `deploy-fp8-4x192k-big.draft0.json`, verify per the ledger's deployment form.
- Records fixed: `docs/PARAMETER-SPACE.md` (0..15 → 0..7, plus the 192K memory consequence),
  `docs/CARD-DEPLOY-CONFIG.md` (draft_depth 0 required at 4×192K), `FINDINGS.md` (correction entry with the
  21.4 vs 0.01 GiB figures and the code-8 escalation).
- Gate (open): pool-`cached` delta step in the drafter preflight / deploy checklist for any draft-field change.
- SDK (upstream, filed separately): a transient capacity refusal must not escalate to a terminal registration
  failure, and retained `cached` bytes must be creditable or evictable — same defect class as resid-20261129.

## Timeline

- 2026-11-23 — Handoff: production runs `draft_depth 0`, 4 rows × 196,608, 28 GiB pool (`docs/HANDOFF-CURRENT.md`).
- pre-11-30 — Published capacity numbers, all at `draft_depth 0`: 772,560 resident tokens across 4×193,140 at 27.16 GiB; 121 tok/s aggregate at 4×124K (`docs/FP8-RESULTS.md`, `docs/STRIX-HALO-DEPLOY.md` §5).
- 2026-11-30 13:00 — draft195b ships arm C: `draft_depth 2` + `prefix_cache_capacity 2` (deploy doc
  `…draft2.json`, ledger row 10); the G5 win (1.4873 vs gate 1.0209) was measured on the 2×196,608×64 shape.
- 2026-12-02 — First recorded card failure (ledger): re-registration fails with code 8 after an agent
  session; restart restores `ready` in ~45 s. Same morning casper measures on the card: depth 2 retains
  21.4 GiB, code 8. The two wrong-hypothesis investigations (`--parameter_idle_ms`, reservation sizing)
  close neutral. Afternoon: clean strix-play reproduction — d8 illegal (code 3), d2 0/4 at 21.406 GiB
  cached → code 8, d0 4/4 twice at 0.010 GiB, 18.08–18.32 tok/s (commit `d3b33ba`,
  `docs/dspark-draft8-verdict.md`).
- 2026-12-02 — This postmortem; `draft_depth 0` is the validated 4×192K configuration.
- 2026-12-02 (17:38–17:52 UTC) — **Production shape (4×190K, rows 4 × 196,608) soaked post-fix on the card:** 4/4 ×2 concurrent bursts in the same server session (no restart) + deep single session 190,059 prompt → 256 tok + shallow sanity; pool committed/peak 27.191 GiB (reproduces the 27.16 GiB draft-0 capacity figure to 0.03), active cached 1.471 GiB after both bursts (row-slab class, no retention growth), `registration: ready` / incarnation 1 throughout, zero fault lines, card VRAM 26.79 → 27.17 GiB (ledger row 12; raw evidence `evidence/prod-soak-4x190k-20261202/`).

## Correction (2026-12-02, later the same day): the 21.4 GiB was deactivated weights, not drafter state

The "actual mechanism" section above attributes the failure to drafter state retained in the pool. **That
attribution is wrong**, and the measurement that refutes it is in this same document's sibling records.

1. The measured draft charge is small and was measured before this deployment: `draft195b-20261130`
   reports it as **drafter weights 0.3635 GiB** (the `parameters.*.reserved` delta) plus a **1.50 GiB
   draft region** sized by the *2 x 196,608* target shape, with the pool capacity carved
   **1,835,008 -> 1,468,000** token slots and the region appearing in no byte channel. 1.86 GiB is not 21 GiB.
2. `cached` is not a draft bucket. In the post-fix production soak, the draft-0 baseline reads
   `cached` **19.959 GiB** while `parameters.primary.active` is `false` — the 16.19 GiB of weights held
   after the 15 s `parameter_idle_ms` deactivation, plus row slabs. After a burst that actually serves,
   `cached` falls to **1.211-1.471 GiB** with the weights active again. So `cached` tracks whether the
   weights were deactivated, not whether the drafter ran.
3. In the draft-2 failure the burst returned 0/4 in ~7 s, so the weights were never reactivated and stayed
   in that cache: 21.406 GiB. It is a **symptom of the failed burst**, not its cause.

The leading explanation, to be confirmed rather than assumed: the draft region is sized by
**rows x context**, so a `rows 4` deck at `context_capacity 196608` asks for a region about twice the
1.50 GiB one validated at two sessions, while the four 192K sessions have already committed ~26.8 GiB of
the 28 GiB pool. The region cannot be backed, the SDK answers code 8, and the terminal escalation makes it
permanent. That is a shape mismatch, not retained state.

What survives unchanged from above: the symptom, the terminal escalation, the restart-only recovery, the
refutation of `--parameter_idle_ms`, and the fact that every published capacity number was taken at
`draft_depth 0`.

What does not: the headline. Drafting is not a 21 GiB feature; it is a ~1.9 GiB feature that was validated
at **2 sessions x 196,608**, where it measured **+49 % aggregate (67.0 -> 99.5 tok/s)** and was shipped as
arm C. It was then deployed on a **4-row** deck, which is a shape the window never tested.

## Second correction (2026-12-02, measured): the region tracks context, and the head is a loss on gfx1151

Measured on strix-play (gfx1151, 28 GiB elastic pool, single and dual session at ~100K prompt tokens,
`draft_depth` 0 vs 2). Four arms, warm start, one 100K request per arm, `/metrics` draft counters read
before and after:

| arm | GTT idle | GTT after 100K | decode tok/s | acceptance |
|---|---|---|---|---|
| rows 2, draft 0 | 19,105 MiB | 25,313 MiB | **17.98** (128-token run: 17.73) | — |
| rows 2, draft 2 | 19,820 MiB | 26,540 MiB | **10.29** (128-token run: 10.30) | **0.519** (54 proposed / 28 accepted) |
| rows 4, draft 0 | 19,105 MiB | 25,313 MiB | 17.78 | — |
| rows 4, draft 2 | 19,820 MiB | 26,540 MiB | 10.30 | — |

Two findings, one of which refutes the previous correction:

1. **The draft region is not sized by rows.** Rows 2 and rows 4 are identical to the megabyte, idle and at
   depth. The observed idle delta (+715 MiB) matches `context_capacity x 4096 B` (196,608 x 4,096 B =
   805 MiB) with a little lazily unallocated, so the sizing argument is context, not `rows x context`. The
   earlier "3.0 GiB at rows 4" inference in the first correction is **wrong and is withdrawn**; the
   `draft195b` 1.50 GiB figure at 2 x 196,608 is consistent with a pool argument of two contexts there,
   which is a different geometry, not a contradiction to be resolved here.

2. **On the APU the head is a throughput loss, with real acceptance.** Acceptance is 0.519 at 100K depth
   (0.375 on a trivial prompt), so the drafter is working: 54 proposals, 28 accepted. It still runs decode
   at 10.30 vs 17.73 tok/s single-session (-42 %), and two concurrent 100K sessions aggregate 24.39 vs
   26.85 tok/s (-9 %), with GTT 27,118 vs 25,377 MiB. At depth the verify pass costs more on this device
   than the ~2 tokens per pass it returns. The card's +49 % (`draft195b`) stands as a card measurement; it
   does not transfer to gfx1151.

3. **The 21 GB figure does not reproduce here.** The head's own cost is 0.7 GiB idle and 1.2-1.7 GiB at
   depth. No 21 GiB footprint appears with `draft_depth 2` on this package, and the only draft artifact on
   disk is the 402 MB `dspark-Inkling-2-Mini-Q8_0.gguf`. If 21 GB was observed, it was a different
   artifact or a different package, and that needs its own provenance before it becomes a design
   constraint.
