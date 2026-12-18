# draft-deep-20261218 — draft_depth 0 vs 3 at 4x192K on 7f5aefe6 (RESULT)

**Verdict: LOSS — drafting gives no deep-context uplift.** Pre-registered rule: LOSS if
median(delta) >= +5.0% and >=3/4 pairs positive; here **4/4** pairs are positive, median
delta **+5.877%** (B slower than A), mean A **114.072 ms/tok**
vs B **120.499 ms/tok**. `significant_uplift=false`.

| pair | A (d0) | A ms/tok | B (d3) | B ms/tok | delta (B-A)/A | TTFT p50 s A/B | cached |
|---|---|---|---|---|---|---|---|
| p1 | a1-r1 | 115.723 | b1-r1 | 120.547 | +4.169% | 20.5 / 19.7 | 188413..188416 |
| p2 | a1-r2 | 113.764 | b1-r2 | 120.559 | +5.973% | 20.7 / 20.8 | 188413..188416 |
| p3 | a2-r1 | 112.785 | b2-r1 | 120.285 | +6.650% | 21.2 / 18.6 | 188413..188416 |
| p4 | a2-r2 | 114.016 | b2-r2 | 120.607 | +5.781% | 21.5 / 20.5 | 188413..188416 |

- Rows: A d0 per-row ms/tok range **112.432–128.824**; B d3 **110.144–155.235**; 4/4 rows valid every scored round.
- Validity: all 8 scored rounds valid; cached_tokens 188,413–188,416; finish `length`; completion 256.
- Pool after scored rounds: A committed **32.654 GiB**, cached 0.061 GiB; B committed **40.597 GiB**,
  cached 0.006 GiB (B carries ~7.94 GiB more committed pool). No 21 GiB retention.
- Draft counters: A `draft_proposed_tokens=0`, `draft_accepted_inputs=0`. B exposes
  `draft_accepted_inputs` 31–34 per 1020 decode tokens; `draft_proposed_tokens` is absent from
  schema 2, so **acceptance rate is not computable**; the accepted count is tiny.
- Prefill/warm rounds: 785–797 s cold 4x192K prefill per deploy; scored rounds wall 50–52 s.
- All 4 deploys succeeded (A1 d0 93 commands/2823 kernels; B1/B2 d3 289 commands/4642 kernels;
  A2 d0), no failed requests. Attempt 1 (driver bug before any scored round) archived in
  `attempt1-failed/`; amendment 1 records the fix and production restore.
- Final restore: production arm B (`inkling-apu-pool64-d3-rebased`, draft_depth 3), shas pinned,
  both units active, registration ready, 391 probe PASS (`results/restore.json`).

**Implication.** At 4x192K drafting is ~5.9% slower, not a lever for deep-context speed. Keep d3
only where it is actually measured to win (single-stream 32K/132K); adaptive depth/rows is the
serving-policy path if both regimes must coexist. The deep-context workstream is now the
profile-driven decode optimization, not more draft depth tuning at this shape.
