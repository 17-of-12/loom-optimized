# gate — the publication gate for the benchmark record

`docs/BENCH-RECORD-20261206.md` is a publication: every figure in it is bound to the committed
record that produces it. It is **generated** by `gate/derive.py` and checked by `gate/check.sh`.

    bash gate/check.sh          # derive --check, then research-gate over the repository

## Why

On 2026-12-06 two claims were published into this repository and withdrawn the same day:

- a "3.3x behind" ratio that compared our greedy measurement against the official run's sampled,
  drafted one — a wrong denominator, not wrong arithmetic;
- a claim that speculative decoding explained the remaining gap, refuted within the hour by
  measuring the in-model drafter at depth 2 (46.3 % acceptance, 9 % slower at 32K).

`lean-kernel/scripts/doc-staleness-check.sh` verifies that paths exist and hashes match. It
cannot see either defect. This gate checks the other thing: that a printed number recomputes
from a record, and that the sentence carrying it still exists.

## What is registered

| block | record | numbers |
|---|---|---|
| `roofline` | `bench/roofline-inkling-strix-halo.json` | ceiling / target / stretch for four rows |
| `draft` | `tools/c2/apu-test-tiers-20261206/records/d2_fixed.json` | decode tok/s at depth 0 and 2, acceptance, cost |
| `tiers` | `tools/c2/apu-test-tiers-20261206/records/tier_result.json` | wall time for four request shapes |
| `official` | `tools/c2/apu-official-bench-20261206/records/{summary,concurrency}.csv` | both arms of the official export: prefill, decode, four-stream |
| `m3` / `m3rows` | `tools/c2/apu-determinism-defect-20261206/results/20261207T113201Z/{summary.json,rows.jsonl}` | determinism lane: the dirty-arena control's hash sets, pattern tokens and cold/warm ttft — the M3 refutation on arm B |

The official export is registered **per arm** (`drafted`, `undrafted`) because comparing our
undrafted figure against their drafted one is exactly how the 3x error happened.

## The two directions, both proven by mutation

| mutation | caught by |
|---|---|
| a number typed into the rendered document that no record produces (`999.9`) | research-gate rendering layer: *unregistered number* |
| a record edited without regenerating (`decode_tps` 26.79 → 33.0) | `derive --check`: *DRIFT* |

Run them yourself: edit a value in the record, run `bash gate/check.sh`, and watch it fail.

## Adding a document

1. Add its records to `RECEIPTS` and a `block()` to `derive.py`; derive every number, never
   type one.
2. Render it from `build()`; the document is output, not input.
3. Any numeric token that is not a measurement needs an entry in `REASONS` with a reason, or
   `derive.py` fails by name — exemptions cannot accumulate silently.
