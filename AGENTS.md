# AGENTS.md — loom-optimized (campaign records for the APU and the card)

Read this before writing a number into a document, and before dispatching a card window.

## 1. The one rule that matters here

**A number that another agent will act on is bound to the record that produces it, or it is not
written.** No exceptions for "obvious" numbers: on 2026-12-06 two claims were published here and
withdrawn the same day — a ratio whose denominator was a different measurement regime, and a claim
refuted within the hour by measuring what it asserted.

```
python3 gate/derive.py           # regenerate registries + the rendered document
python3 gate/derive.py --check   # a record changed without regenerating -> fail
bash gate/check.sh               # both directions, including research-gate
```

The protocol, the record list and the two proven failure directions are `gate/README.md`. A
document is **output**: if a figure is not derived by `gate/derive.py`, it does not go in the table.

## 2. What is already settled — read before re-measuring

| question | file |
|---|---|
| what the model card says (geometry, loop, clips, softcaps, the in-model drafter) | `docs/MODEL-CARD-INKLING2-20261206.md` |
| speculative decoding: four windows, the pool-retention trap, what is live on each host | `docs/DRAFTING-RECORD-20261206.md` |
| why the APU pool is 64 GiB and what raising it costs | `docs/APU-POOL-CEILING-REVISIT-20261206.md` |
| what the official same-hardware benchmark measures, and the two retractions | `docs/OFFICIAL-BENCH-COMPARISON-20261206.md` |
| the lane's targets, budget and stop reasons | `docs/LANE-CHARTER-20261206.md` |
| what a test costs (2K probe 1.5 s, 12K cold 9 s, 126K 106 s, 261K 289 s) | `tools/c2/apu-test-tiers-20261206/NOTES.md` |

## 3. Where evidence goes

`tools/c2/<campaign>-<date>/records/*.json` — committed, before the document that cites them. A
record in `/tmp` on a GPU host is one reboot from gone, and no gate can bind a claim to a file that
does not exist.

## 4. Boundaries

- **One `loom-serve` per device.** A second instance on a held device exits 1 silently, so a card
  window is serialized: stop, serve, measure, restore, verify.
- On casper, GPU 0 is someone else's workload and GPU 1 is the Inkling card. Never touch GPU 0, the
  qwen service, or `casper-gpu-api`. Deployments need the four conditions in
  `lean-kernel/AGENTS.md` §1.
- Never `find /`. Absolute paths only. `timeout` anything that can hang.
- A report that claims a file, hash or record exists pastes the read-back. No fabricated receipts.
- Every report ends with `## Friction` (unclear directions / surprising defaults / missing tooling),
  saying `none` explicitly where nothing applies.
