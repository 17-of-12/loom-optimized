# Speculative decoding on Inkling-2-Mini: one page for four windows, two hosts and one trap

Written 2026-12-06 because the work existed in four places and a fifth (memory) had lost it. Nothing
below is new measurement; it is an index with the numbers that decide, so the next agent does not
re-derive a week of windows. Every entry names the file that holds its evidence.

## What the drafter is (one paragraph, so this stops being asked)

Inkling-2-Mini ships its own 3-layer block drafter in the checkpoint: `mtp_config` in
`config.json`, `block_size` 8, `markov_rank` 256, `target_layer_ids` [5, 23, 41, 48] as visit
indices across the 48 looped layer visits. `dspark-Inkling-2-Mini-Q8_0.gguf` (402 MB, 54 tensors,
`architecture = dflash`) is that head converted for engines that cannot read the target's
activations -- its token embeddings and LM head are borrowed from the target. It is **not** a
separate draft model and it is not a download we should replace. Card table:
`docs/MODEL-CARD-INKLING2-20261206.md`.

`draft_depth` is how many tokens the drafter proposes per span. The trained block is 8;
`prepare.loom:95` refuses depth > 7 (code 3), and depth 8 was tested and is illegal
(`docs/dspark-draft8-verdict.md`).

## The windows, in order

| date | host | what was run | verdict and numbers | evidence |
|---|---|---|---|---|
| 2026-11-29 | casper | depth ladder A/B/C | **REJECTED** on a dimensional gate defect; the data was still there: A 66.96-68.18, B 86.91-92.66, C 97.77-103.75 aggregate tok/s | `inkling:tools/c2/draft195-20261129/` |
| 2026-11-30 | casper | same ladder, corrected dimensionless G5, 1.72 h | **SHIPPED C** (`draft_depth 2`): A 67.04-69.15, B 87.3-92.92 (acceptance 0.77-0.88), C 98.21-100.12 (acceptance 0.6364); post-deploy 97.52 / 97.10 tok/s against a 65.70 floor | `inkling:tools/c2/draft195b-20261130/RESULTS.md`, ledger row 10 |
| 2026-11-30 | casper | `@publish_epoch` 14-arg fix so acceptance is measurable at all (the 13-arg publisher reported `proposal_count = UINT32_MAX`, permanent legacy schema, acceptance invisible) | fix verified in the 11-30 window: acceptance in band on both arms | ledger row 11, `inkling:tools/c2/draft195b-20261130/RESULTS.md` (deviation G4_METRICS_SCHEMA2) |
| 2026-12-02 | casper + gfx1151 | depth 2 at 4x192K | **trap**: depth 2 retains drafter state in the pool -- 21.406 GiB `retained.cached` after one 4x60K burst versus 0.010 GiB at depth 0, ending in terminal `registration: failed` code 8. Deployment reverted to depth 0 | `docs/POSTMORTEM-DSPARK-POOL-20261202.md`, ledger row 12 |
| 2026-12-02 | strix-play | depth 8 legality and speed at depth | depth 8 illegal; at 127K, depth 0 measured 18.1-18.3 tok/s, i.e. parity, not a loss | `docs/dspark-draft8-verdict.md` |
| 2026-12-06 | strix-play | depth 0 vs depth 2 at 32K, production program BF | **26.79 vs 29.45 tok/s**: 46.3 % acceptance and still 9 % slower at this depth | `tools/c2/apu-test-tiers-20261206/records/d2_fixed.json`, bound in `docs/BENCH-RECORD-20261206.md` |

## What is live now, and how to check rather than trust this page

| host | live setting | why | verify |
|---|---|---|---|
| casper (R9700, 31.5 GiB pool) | `draft_depth 2`, cache 2, rows 4, ctx 196,608 (`/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json`) | the 11-30 window's 1.46x; the 12-02 retention trap was fixed by pinning weights and guarding the pool (rows 13, and `loom-pool-guard.service`), not by dropping the depth | `systemctl show loom-serve-gfx12 -p ExecStart`, then `/v1/metrics` fields `draft_proposed_tokens` and `draft_accepted_inputs` (live reading on 2026-12-06: 3,788 / 10,804 = 35.1 %) |
| strix-play (gfx1151, 64 GiB program bound in a 124.5 GiB GTT box) | `draft_depth 0` (`/home/austinsr/loom-decks/inkling-apu-pool64.json`) | the 2026-12-06 32K measurement above: it costs 9 % at this depth; earlier windows measured +12 % at 2.9K, parity at 127K | same metrics endpoint; a depth-0 deck reports 0/0 |

**Record note**: `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` carries a "serving config" block that is a
snapshot dated 2026-12-02 17:10 UTC, when casper genuinely ran `draft_depth 0`. It is not wrong, but
nothing pointed from it to the live depth-2 deck until 2026-12-06, when a forward pointer to row 13
and to this page was added at that block. A dated snapshot without a forward pointer reads as the
current state -- that is the defect, and it is fixed in the ledger rather than here.

## The one open question, stated so it can be closed

Why the same head pays 1.46x on the R9700 at 4x192K and costs 9 % on the APU at 32K is **not
known**. The candidates are the verify step's batching (the card runs four rows, the APU test ran
one) and the drafter's own kernel cost (`@g_dsp_*`, 45 kernels). One window separates them: the
same deck at depth 0 and 2, four rows at 32K, acceptance counters on both sides. Until that runs,
"enable speculation" is not advice and "speculation explains the gap" is a withdrawn claim.
