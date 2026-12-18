# Speculative decoding on Inkling-2-Mini: one page for four windows, two hosts and one trap

Written 2026-12-06 because the work existed in four places and a fifth (memory) had lost it. Nothing
below is new measurement; it is an index with the numbers that decide, so the next agent does not
re-derive a week of windows. Every entry names the file that holds its evidence.

**Corrected 2026-12-18:** the drafter is the model's *in-model* MTP head (bundled into the checkpoint),
not a separate draft model to budget as another model's VRAM; the 21.406 GiB "drafter state" figure
from the 2026-12-02 burst was retracted (it was deactivated primary weights left cached after a
failed burst); and both hosts' live settings changed after 2026-12-06. Read the corrections below
before quoting any older row.

## What the drafter is (one paragraph, so this stops being asked)

Inkling-2-Mini ships its own 3-layer block drafter **in the checkpoint**: `mtp_config` in
`config.json`, `block_size` 8, `markov_rank` 256, `target_layer_ids` [5, 23, 41, 48] as visit
indices across the 48 looped layer visits. `dspark-Inkling-2-Mini-Q8_0.gguf` (402 MB, 54 tensors,
`architecture = dflash`; the live Swift package carries the equivalent
`dspark-Inkling-2-Mini-Swift-q8.gguf`, 390,348,672 B) is that head converted for engines that cannot
read the target's activations -- its token embeddings and LM head are borrowed from the target. It
is **not** a separate draft model, not a sidecar model download, and not a download we should
replace. Card table: `docs/MODEL-CARD-INKLING2-20261206.md`.

**What it costs in memory:** the head is ~0.4 GiB of weights (402 MB / 390 MB file) plus a draft
region/state measured at ~0.7 GiB idle and ~1.2-1.7 GiB at depth in the 100K single/dual test
(`docs/POSTMORTEM-DSPARK-POOL-20261202.md` §Second correction). The **21.406 GiB** `retained.cached`
seen after the 2026-12-02 depth-2 4×60K burst was **not** drafter state: the burst returned 0
tokens, never reactivated the primary weights, and those deactivated weights sat in the pool cache.
The postmortem's two Correction sections retract the drafter-state attribution; do not quote a
21 GiB drafting memory requirement.

`draft_depth` is how many tokens the drafter proposes per span. The trained block is 8;
`prepare.loom:95` refuses depth > 7 (code 3), and depth 8 was tested and is illegal
(`docs/dspark-draft8-verdict.md`).

## The windows, in order

| date | host | what was run | verdict and numbers | evidence |
|---|---|---|---|---|
| 2026-11-29 | casper | depth ladder A/B/C | **REJECTED** on a dimensional gate defect; the data was still there: A 66.96-68.18, B 86.91-92.66, C 97.77-103.75 aggregate tok/s | `inkling:tools/c2/draft195-20261129/` |
| 2026-11-30 | casper | same ladder, corrected dimensionless G5, 1.72 h | **SHIPPED C** (`draft_depth 2`): A 67.04-69.15, B 87.3-92.92 (acceptance 0.77-0.88), C 98.21-100.12 (acceptance 0.6364); post-deploy 97.52 / 97.10 tok/s against a 65.70 floor | `inkling:tools/c2/draft195b-20261130/RESULTS.md`, ledger row 10 |
| 2026-11-30 | casper | `@publish_epoch` 14-arg fix so acceptance is measurable at all (the 13-arg publisher reported `proposal_count = UINT32_MAX`, permanent legacy schema, acceptance invisible) | fix verified in the 11-30 window: acceptance in band on both arms | ledger row 11, `inkling:tools/c2/draft195b-20261130/RESULTS.md` (deviation G4_METRICS_SCHEMA2) |
| 2026-12-02 | casper + gfx1151 | depth 2 at 4x192K | **burst failed (code 8)**: 4×60K burst at d2 returned 0 tokens and left 21.406 GiB `cached` vs 0.010 GiB at d0; terminal `registration: failed` code 8. **Attribution retracted later the same day:** the 21.406 GiB was deactivated primary weights left cached because the burst never reactivated them — not drafter state. Do not quote 21 GiB as draft cost. | `docs/POSTMORTEM-DSPARK-POOL-20261202.md` (both Correction sections), `docs/dspark-draft8-verdict.md`, ledger row 12 |
| 2026-12-02 | strix-play | depth 8 legality and speed at depth | depth 8 illegal; at 127K, depth 0 measured 18.1-18.3 tok/s, i.e. parity, not a loss | `docs/dspark-draft8-verdict.md` |
| 2026-12-06 | strix-play | depth 0 vs depth 2 at 32K, **old pre-rebase BF program 854354a3** | **26.79 vs 29.45 tok/s**: 46.3 % acceptance and still 9 % slower at this depth; superseded under trap 47b by the 2026-12-07 rebased-program row below | `tools/c2/apu-test-tiers-20261206/records/d2_fixed.json`, bound in `docs/BENCH-RECORD-20261206.md` |
| 2026-12-07 | strix-play | **rebased program `c8ab834b…`**, depth 0 vs depth 3, D32/D132 single stream | **SHIP, composite 1.2737**: D32 35.98 -> 45.86 tok/s (**+19.8 %**), D132 25.83 -> 35.0 tok/s (**+35.4 %**); 4/4 blocks, 8/8 records, 0 voids; no 4×192K shape run | `tools/c2/apu-deployed-d3-decode-20261207/REPORT.md` |
| 2026-12-08 | strix-play | d3 capacity/liveness at 4×60K, 6 rounds × 4 sessions | **ADMIT**: max committed 28.847 GiB vs registered 48.0, `cached` 0.047 -> 3.327 GiB and flat rounds 3-6, 0 guard restarts, no code 8; d3 adopted (ledger row 18) | `tools/c2/apu-d3-exhaustion-20261208/` |
| 2026-12-16 | casper | rows=4 draft gate / PASS_DRAFT0 window | at rows=4 the SDK's `rows>1` draft gate suppresses proposals, so `draft_depth 2` issued 32,512 proposals / 0 accepted and cost +2.7 % wall (16/16 pairs, median rT 0.9730); casper live deck moved `draft_depth 2 -> 0` (ledger row 21); drafter alive at rows=1 (acceptance 0.7624) | `tools/c2/refbase-20261215/w17a-draft-ab/REPORT.md`, `w17b-gate-forensics/REPORT.md`, ledger row 21 |
| 2026-12-18 | strix-play | current int8 scale_out `7f5aefe6` at 4×192K, d3 deck, two soak rounds | **PASS**: medians 117.57 / 117.61 ms/tok per stream (~8.5 tok/s each, ~32.7 tok/s aggregate); `cached` 0.006 / 0.051 GiB, committed 40.6 / 57.0 GiB under the 64 GiB limit — no 21 GiB retention. **Paired d0 arm added later the same day (next row): LOSS, d3 ~5.9% slower**; acceptance counters were not captured by the soak. | `tools/c2/kvint8-apu-port-20261217/records/soak-int8so-20261218.json` |
| 2026-12-18 | strix-play | current int8 scale_out `7f5aefe6`, 4×192K paired d0 vs d3 (4 pairs, cached decode) | **LOSS, no deep-context uplift**: A d0 mean 114.072 ms/tok vs B d3 120.499 ms/tok; 4/4 pairs positive, median delta +5.877%; d3 pool committed 40.597 vs 32.654 GiB; draft accepted 31–34 per 1,020 decode tokens (proposed denominator absent). Keep d3 only where measured to win (single-stream 32K/132K); adaptive depth open. | `tools/c2/draft-deep-20261218/RESULTS.md` |

## What is live now, and how to check rather than trust this page

| host | live setting | why | verify |
|---|---|---|---|
| casper (R9700, 31.5 GiB pool) | `draft_depth 0`, rows 4, ctx 196,608 (`/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json`, sha `7581042b…`) | ledger row 21 (2026-12-16): the rows>1 draft gate turns drafting off at rows=4, so d2 was pure cost; the earlier `draft_depth 2` was NOT retained for a 21 GiB requirement | `systemctl show loom-serve-gfx12 -p ExecStart`; deck `draft_depth`; `/metrics` draft counters (d0 reports 0/0) |
| strix-play (gfx1151, 64 GiB pool in a 124.5 GiB GTT box) | `draft_depth 3` (`/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json`, sha `6db07d0a…`; package `Inkling-attnv2-pool64`; current program `7f5aefe6…`) | ledger row 18 (2026-12-08), after the 2026-12-07 rebased-program d3 WIN (+19.8 % D32 / +35.4 % D132) and the 2026-12-08 d3 exhaustion ADMIT | deck `draft_depth`; `/metrics` schema `2` with `draft_accepted_inputs` (schema 2 omits `draft_proposed_tokens`, so acceptance *rate* is not computable from the SDK scrape; 2026-12-18 probe showed `draft_accepted_inputs 146`) |

## Open questions, stated so they can be closed

- **4×192K on the current program — RESOLVED (2026-12-18):** paired d0 vs d3 on `7f5aefe6`
  (`tools/c2/draft-deep-20261218/RESULTS.md`) is **LOSS**: d3 is 4/4 pairs slower, median delta
  +5.877% (A d0 mean 114.072 vs B d3 120.499 ms/tok), d3 pool committed 40.597 vs 32.654 GiB,
  draft accepted 31–34 per 1,020 decode tokens (proposed denominator absent). Drafting gives no
  deep-context uplift; it remains a single-stream 32K/132K win.
- **Acceptance denominator:** `/metrics` schema 2 exports `draft_accepted_inputs` but not
  `draft_proposed_tokens`; testing acceptance at depth needs an explicit proposed counter or an
  output/step-level derivation, not a fabricated rate.
- **Adaptive depth:** the reference package's adaptive d1<->d3 is the shape to chase if d3 pays at
  single-stream 32K/132K but not at 4×192K. It is a deck/serving policy on the same in-model head,
  not a separate model load.
