# draft-deep-20261218 — draft_depth 0 vs 3 at 4x192K on the current Inkling program

Pre-registered before any request in this window. Machine form: `plan.json`.

## Question

Does drafting (`draft_depth 3`) give a **significant decode uplift** over `draft_depth 0` on the
current deployed program `7f5aefe6` at the production 4x192K shape? If not, the next workstream is
fixing deep-context decode itself.

## Arms and pins

Host: strix-play (`192.168.6.143`, gfx1151 Radeon 8060S, 40 CU, 124.5 GiB GTT).

| | arm A (control) | arm B (treatment; current production) |
|---|---|---|
| model id | `inkling-apu-pool64` | `inkling-apu-pool64-d3-rebased` |
| deck | `/home/austinsr/loom-decks/inkling-apu-pool64.json` | `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` |
| deck sha256 | `890fbb841b699166…` | `6db07d0a50da0eb1…` |
| draft_depth | 0 | 3 |

Same package `/home/austinsr/models/Inkling-attnv2-pool64`:
- `program/llm.loom` sha256 `7f5aefe6f9d12452…`
- `program/storage.loom` sha256 `8d386b65e7f3d79a…`

The decks differ only in `name`, `definition.draft_depth` and the non-executed `options.notes`.
Prompts: `/home/austinsr/prompts-4x192k.json` sha256 `348e6536cc51c57b…` (4 prompts, ~191,996 tokens each).

## Protocol

Sampling throughout: `temperature 1.0, top_p 1.0, top_k 20, min_p 0.0, seed 1234` (BENCHMARK-METHOD).

Four deploys in counterbalanced order: **A1, B1, B2, A2**. Each deploy:
1. one uncounted warm round (`max_tokens 8`) on the 4 prompts, to populate the per-process prefix cache;
2. two scored rounds (`max_tokens 256`) on the same 4 prompts with fresh session ids.

Pairs:
- p1 = A `a1-r1` vs B `b1-r1`
- p2 = A `a1-r2` vs B `b1-r2`
- p3 = A `a2-r1` vs B `b2-r1`
- p4 = A `a2-r2` vs B `b2-r2`

A scored round is valid iff every row: ok, finish in `{stop,length}`, `usage.cached >= 180000`,
`ttft_s <= 120.0`, `usage.completion == 256`. Round value is the median over 4 rows of
`1000 * gen_s / completion_tokens`, recomputed from the rows by `analyze.py`.

## Verdict rule

`delta_pct = (B_ms - A_ms) / A_ms * 100`. Negative means d3 is faster; `uplift_pct = -delta_pct`.

- **GAIN**: median(delta_pct) <= -5.0 and at least 3/4 pairs negative -> significant uplift from drafting.
- **LOSS**: median(delta_pct) >= +5.0 and at least 3/4 pairs positive -> drafting significantly slower.
- **NEUTRAL**: otherwise (mixed signs or effect below 5%) -> not a significant uplift.
- **INVALID**: any pair invalid/incomplete; no verdict substituted.

This window does not edit the production deck; a LOSS/NEUTRAL launches the deep-context decode
workstream instead.

## Safety / restore

Production at window start is arm B (`draft_depth 3`). Every deploy goes through the staged
`serve_deck.sh` (`77b18b7c…`) with `--memory_bytes=64gib`. The driver's `finally` block restores
arm B (retrying once on failure), then verifies program/storage/deck hashes, both units active,
`/v1/models` registration ready, and the `17 x 23 -> 391` probe; `restore.json` records the result.
Only `loom-serve-apu` and `loom-pool-guard-apu` are restarted; no program/storage/package edits.

## Evidence

Driver writes `requests.jsonl`, `status-*.json(.meta.json)`, `metrics-*.txt`, `serve-*.log`,
`restore.json`, `DONE` to `/home/austinsr/draft-deep-20261218/` on strix-play. `analyze.py` is the only
interpreter; its selftest (GAIN/LOSS/NEUTRAL/INVALID) passes before card contact.

## Amendment 1 (2026-12-18, before any scored round)

Attempt 1 deploy A1 completed, its uncounted warm round finished, then the driver raised
`TypeError: write() argument must be str, not None` in the after-round metrics fetch because
`settle_fetch()` returns `(result, None)` and the driver unpacked it as `(obs, raw)`. No scored
round was recorded. Fixed to use `settle_fetch(...)[0]` for `metrics_observations` and
`save_status`; driver sha updated in `plan.json`; attempt-1 files archived under
`attempt1-failed/`. Production was restored to arm B and verified (shas, units, registration,
391 probe). No protocol, validity, threshold, prompt or pin changed.
