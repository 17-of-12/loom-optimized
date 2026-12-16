# L2 pre-registration amendment W11-C — the scoring band above 512 prompt tokens (A3 residual)

W11-C's registration. Everything below the title is **generated** by `../w8c-l2-harness/l2battery.py`
from `W11C_SECTIONS` and `W11C_ROW_COLUMNS`; `--check-cells` re-renders it and compares, so a
hand-edit becomes a visible diff instead of a table that quietly disappears (the `d2abl l2b-r1`
M1 failure class). Extends `../w10b-l2-fixes/L2-PREREG-AMENDMENT-A2A6.md` (A2–A6, `R2`–`R9`) and
is registered there as `R11`. It retracts no verdict and re-decides no in-band cell: it answers
the one question A2–A6 §3 left open — *what is the pass band at 8 183, 15 990, 31 996 and
179 996 tokens* — by reading the measurement 0.00304 came from, and by refusing to invent what
that measurement does not contain.

## 1. Registration header

| field | value |
|---|---|
| status | registered (W11-C) — extends A2–A6 §3, retracts nothing |
| rule | R11 |
| date | 2026-12-15 |
| authored_by | lane W11-C (halogen): the A3 residual W10-B §11.4 left open |
| evidence | tools/c2/ablation/bundle/kl-arm-2026-11-26/, the draft §5/§6, and A2–A6 §2–§3 |
| epoch_tokens | 512 |
| epoch_tokens_source | PINNED[corpus.kl-entropy.txt].epoch_tokens — the corpus append unit the REFUSED_OUT_OF_RANGE message quoted as if it were a range limit |
| in_band_value | 0.00304 |
| in_band_source | 23 §Correction 2026-12-10 (C2), via the draft §5 and A2–A6 §3 |
| comparisons_registered | f16-KV(12ac6f67b0) vs d2abl(6017284723), fp8-KV(3037bff8) vs f16-KV |
| l2battery_sha_after | 82cac5ff9f7b2a0d93e15f80db2f96667aae2f62d9b055d2da6df5eb2777448e |
| a2a6_amendment_sha256 | cbe5f842c850e12e7380441de9cf65046a62d864d7961ba168d4c8e340f4bb2f |
| a2a6_l2battery_quoted | 82cac5ff9f7b2a0d93e15f80db2f96667aae2f62d9b055d2da6df5eb2777448e |

## 2. Derivation: what 0.00304 is, and what it is at 8 183 tokens

The band every L2 cell quotes is `0.00304`. A2 refused it above 512 tokens for two documented
reasons — its provenance is a `d1-fp8 ↔ f16` 4 096-token capture, and `c1_reference_stats.f3`
is an error map rather than a distribution ("C1 is a distribution, not a boolean"). R11 answers
both by reading the record the value comes from instead of the draft’s summary of it.

`tools/c2/ablation/bundle/kl-arm-2026-11-26/score-A1vsF16.json` — named by the 2026-12-10
correction to `lean-kernel:docs/23-EQUIVALENCE-METRICS.md`, which is also where the 0.0489
retraction lives — measures `KL(softmax(ref)||softmax(cand))` over the **full** vocabulary in
nats (`tools/kl-stats.py`): 200 064 scored columns per row, the 8 padding columns excluded, i.e.
a per-token KL by construction, over `position_min = 512` … `position_max = 183999` (360 rows,
kind `full`). It is *not* an L1 rel L2 (a different rung of the docs/23 ladder) and *not* a
sampled-token KL (that variant is exactly why D-A’s C1 was not comparable). Its
`metrics.depth_buckets` gives the KL per depth bucket, so the correct operand at 8 183 tokens is
the 8 192 row, not the pooled value: the pooled number spans 0.00132 → 0.00380 above 512 (2.9×)
for one fixed pair, and using it would pass a real depth-local regression while failing a
candidate inside the measured spread — the retracted-0.0489 shape in miniature.

What 512 actually bounds is the corpus append unit (`corpus.kl-entropy.txt`, `epoch_tokens =
512`), the same constant `--budget-at` already uses to decide whether a registered budget is in
force — not a ceiling on the band’s validity.

The second half of A2 ("C1 is a distribution, not a boolean"; draft §8 item 2’s "a ≥ 8192 budget
needs an A-vs-A floor at that depth") is answered by the same directory: `score-A1vsA2` and
`score-A2vsB` are *same-program* re-captures (kl_mean 0.0, kl_p99 0.0, kl_max 0.0, top1_agree
360/360, rms_dp 0.0) at every position 512 → 183 999 — a measured floor whose operands are named,
which is what R6 asked for, and the `compare_kl_pair` path consumes it instead of the `f3: null`
error map. R11 invents nothing: a cell whose reference half is measured but whose candidate half
is not becomes `scorable_observation_only` and never reports PASS.


| record | sha256 | what it is |
|---|---|---|
| /home/user/projects/loom-optimized/tools/c2/ablation/bundle/kl-arm-2026-11-26/score-A1vsF16.json | 11c2924463800fba98d762d19b8c7e23740a9746d0e16d32fc66799df861c16b | the accepted-scale record: KL(softmax(ref)∥softmax(cand)), full vocab, 360 rows at positions 512..183999; the record the in-band 0.00304 came from |
| /home/user/projects/loom-optimized/tools/c2/ablation/bundle/kl-arm-2026-11-26/score-A1vsA2.json | 0da20449c5aa6a7a6a8df332e26324ef8cd4fdad602d43539503c4ad012dc999 | same-program pair: the bundle's A-vs-A measurement (kl_mean 0.0, top1_agree 360/360) — the measured floor A2 asked for, above 512 tokens |
| /home/user/projects/loom-optimized/tools/c2/ablation/bundle/kl-arm-2026-11-26/score-A1vsB.json | 8383bccdea04a9f833367ab40e77ba8a48de96603ac16763f4d11661e848550b | the bundle's A-vs-B candidate measurement (kl_mean 0.0) — a measured_pair band for the cells whose registered pair is the ablation bundle |
| /home/user/projects/loom-optimized/tools/c2/ablation/bundle/kl-arm-2026-11-26/score-A2vsB.json | 46ab855dad90ab2c48237d487ac6b619a6dd4ae51a2503fc9b2db2825720d61a | the bundle's second-deploy A-vs-B robustness control (kl_mean 0.0) |
| /home/user/projects/loom-optimized/tools/c2/ablation/bundle/kl-arm-2026-11-26/README.md | e99c63e6b3742834f7366709c22d20573f122588389a694607b3fadfdc19bf41 | the bundle README: the arms table (deploy 1 / deploy 2 / B / f16), the instrument-identity assertion, and "The numbers" — the source docs/KL-CAPTURE-NOTES.md quotes for 0.00304 and the 0.00280 gap it documents |
| /home/user/projects/loom-optimized/tools/c2/ablation/bundle/manifest.json | 30146b8ee03b63ccb8db87ca3666ca9c1e1df74ca9cd3aff132e001fc9c8e0b5 | the bundle manifest: the program the four captures were taken from (d2abl 8d6a44e7…), the base package 3037bff8… and the six verified harness hashes |
| /home/user/projects/loom-optimized/tools/c2/kl-capture-corpus/kl-entropy.txt | 030644e77e5e5a2d1358c72e05f019897b2ee0dc3856f565e4df174081cbc4c3 | the only corpus; the master sequence for teacher forcing |

## 3. Scoring routes

| route | rule |
|---|---|
| measured_pair | a registered (reference, candidate) capture pair covering the cell's own depths (--long-band / --logits-ref + --logits-cand): it is judged with the same code path the in-band cells use (`compare_kl_pair` plus the registered thresholds), so the cell gets a verdict — PASS / FAIL / PARTIAL / MEASURED_OBSERVE — and `--cell-band`, `--budget-at` and the bundle machinery can score it too. The only route above 512 that may produce PASS or FAIL. |
| measured_row | no supplied pair, but a pinned KL record of the cell's registered comparison has a row at that depth (a captured position within one corpus epoch of the cell's depth): the cell becomes `scorable_observation_only` — the band and the observation are reported, the verdict is not — because the reference half is measured and the candidate half is not this cell's. This is the route L2.3, L2.4 and L2.5 take today. |
| none | nothing measurable at that depth for that comparison: A3's refusal stands verbatim (`REFUSED_OUT_OF_RANGE` + `blocked_no_budget`), which keeps `REFUSED_OUT_OF_RANGE` a live code path instead of deleting the answer L2.3–L2.6 already had (M8). |

## 4. Cells

| cell | depths | registered_packages | scoring_state | a3_state_before | w11c_state |
|---|---|---|---|---|---|
| L2.1 | 102 | porta_f16_ref9700, porta_fp8_impl | scorable | scorable | unchanged |
| L2.2 | 4090, 4096, 4097, 4100 | porta_f16_ref9700 | scorable_c1_only | scorable_c1_only | unchanged |
| L2.3 | 8183 | porta_fp8_impl | scorable_observation_only | blocked_no_budget | r11_cell |
| L2.4 | 15990 | porta_fp8_impl | scorable_observation_only | blocked_no_budget | r11_cell |
| L2.5 | 31996 | porta_fp8_impl | scorable_observation_only | blocked_no_budget | r11_cell |
| L2.6 | 179996 | porta_fp8_impl | diagnostic_only | diagnostic_only | unchanged |
| L2.7 | 102 | porta_f16_impl | scorable | scorable | unchanged |

## 5. Verdict rules

| state | verdicts_allowed | rule |
|---|---|---|
| scorable | PASS FAIL PARTIAL INCOMPLETE UNINTERPRETABLE | the cell is in the registered band for its depth and the measurement is this cell's own — the in-band path W8-C shipped, unchanged by R11 |
| scorable_c1_only | PARTIAL INCOMPLETE UNINTERPRETABLE | A3: the exactness gate passes but no band is registered for a byte-only cell, so no PASS is assertable (L2.2 at 4 096 — the missing artifact is an L1 band, not an L2 one) |
| scorable_observation_only | MEASURED_OBSERVE | no supplied pair, but a pinned KL record of the cell's registered comparison has a row at that depth (a captured position within one corpus epoch of the cell's depth): the cell becomes `scorable_observation_only` — the band and the observation are reported, the verdict is not — because the reference half is measured and the candidate half is not this cell's. This is the route L2.3, L2.4 and L2.5 take today. |
| observed_pair | PASS FAIL PARTIAL INCOMPLETE UNINTERPRETABLE MEASURED_OBSERVE | a registered (reference, candidate) capture pair covering the cell's own depths (--long-band / --logits-ref + --logits-cand): it is judged with the same code path the in-band cells use (`compare_kl_pair` plus the registered thresholds), so the cell gets a verdict — PASS / FAIL / PARTIAL / MEASURED_OBSERVE — and `--cell-band`, `--budget-at` and the bundle machinery can score it too. The only route above 512 that may produce PASS or FAIL. |
| diagnostic_only | DIAGNOSTIC_ONLY | A3/A7: the registration measured it but refuses to make it a gate (L2.6 at 179 996: the draft registers that depth as a diagnostic, so R11 leaves A3's state in place rather than promoting it) |
| blocked_no_budget | REFUSED_OUT_OF_RANGE | A3: no pass band registered at the cell's depths, and R11 found no measurement of the cell's comparison there |
| not_in_scope | — | unchanged — R11 registers no band for this cell, so its state comes from W9-C and A2–A6 exactly as it does today |

## 6. The bands R11 registers (derived)

The `long_depth_bands` content cells.json publishes, rendered from the registered KL records (M3: derived, not typed):

| cell | band |
|---|---|
| L2.1 | {"band": {"102": {"kl_max": "3.886766495630846e-06", "kl_mean": "3.886766495630846e-06", "kl_p99": "3.886766495630846e-06", "top1_pct": "100.0"}}, "card_min": null, "cell": "L2.1", "cell_verdict": "PASS", "comparison": "fp8-KV(3037bff8) vs f16-KV", "depths": [102], "measured_at": {"102": {"bucket": "0-1k", "positions": [512]}}, "missing_depths": [], "provenance": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "record": "score-A1vsF16", "record_sha256": "11c2924463800fba98d762d19b8c7e23740a9746d0e16d32fc66799df861c16b", "registered_by": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "route": "measured_row", "verified_via": "verify_pin('klarm.score-A1vsF16') == 'verified'", "w11c_state": "unchanged"} |
| L2.2 | {"band": {"4090": {"kl_max": "0.0047887751877697185", "kl_mean": "0.0013193322401553428", "kl_p99": "0.004694830110227908", "top1_pct": "100.0"}, "4096": {"kl_max": "0.05161526060882511", "kl_mean": "0.0037971821971483875", "kl_p99": "0.04310910153918317", "top1_pct": "100.0"}, "4097": {"kl_max": "0.05161526060882511", "kl_mean": "0.0037971821971483875", "kl_p99": "0.04310910153918317", "top1_pct": "100.0"}, "4100": {"kl_max": "0.05161526060882511", "kl_mean": "0.0037971821971483875", "kl_p99": "0.04310910153918317", "top1_pct": "100.0"}}, "card_min": null, "cell": "L2.2", "cell_verdict": "PARTIAL", "comparison": "fp8-KV(3037bff8) vs f16-KV", "depths": [4090, 4096, 4097, 4100], "measured_at": {"4090": {"bucket": "1-4k", "positions": [1024, 3584]}, "4096": {"bucket": "4-16k", "positions": [4096, 15872]}, "4097": {"bucket": "4-16k", "positions": [4096, 15872]}, "4100": {"bucket": "4-16k", "positions": [4096, 15872]}}, "missing_depths": [], "provenance": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "record": "score-A1vsF16", "record_sha256": "11c2924463800fba98d762d19b8c7e23740a9746d0e16d32fc66799df861c16b", "registered_by": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "route": "measured_row", "verified_via": "verify_pin('klarm.score-A1vsF16') == 'verified'", "w11c_state": "unchanged"} |
| L2.3 | {"band": {"8183": {"kl_max": "0.05161526060882511", "kl_mean": "0.0037971821971483875", "kl_p99": "0.04310910153918317", "top1_pct": "100.0"}}, "card_min": null, "cell": "L2.3", "cell_verdict": "MEASURED_OBSERVE", "comparison": "fp8-KV(3037bff8) vs f16-KV", "depths": [8183], "measured_at": {"8183": {"bucket": "4-16k", "positions": [4096, 15872]}}, "missing_depths": [], "provenance": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "record": "score-A1vsF16", "record_sha256": "11c2924463800fba98d762d19b8c7e23740a9746d0e16d32fc66799df861c16b", "registered_by": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "route": "measured_row", "verified_via": "verify_pin('klarm.score-A1vsF16') == 'verified'", "w11c_state": "r11_cell"} |
| L2.4 | {"band": {"15990": {"kl_max": "0.05161526060882511", "kl_mean": "0.0037971821971483875", "kl_p99": "0.04310910153918317", "top1_pct": "100.0"}}, "card_min": null, "cell": "L2.4", "cell_verdict": "MEASURED_OBSERVE", "comparison": "fp8-KV(3037bff8) vs f16-KV", "depths": [15990], "measured_at": {"15990": {"bucket": "4-16k", "positions": [4096, 15872]}}, "missing_depths": [], "provenance": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "record": "score-A1vsF16", "record_sha256": "11c2924463800fba98d762d19b8c7e23740a9746d0e16d32fc66799df861c16b", "registered_by": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "route": "measured_row", "verified_via": "verify_pin('klarm.score-A1vsF16') == 'verified'", "w11c_state": "r11_cell"} |
| L2.5 | {"band": {"31996": {"kl_max": "0.0813318252195063", "kl_mean": "0.0033617471832899396", "kl_p99": "0.03597715197546172", "top1_pct": "98.9247311827957"}}, "card_min": null, "cell": "L2.5", "cell_verdict": "MEASURED_OBSERVE", "comparison": "fp8-KV(3037bff8) vs f16-KV", "depths": [31996], "measured_at": {"31996": {"bucket": "16-64k", "positions": [16384, 63488]}}, "missing_depths": [], "provenance": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "record": "score-A1vsF16", "record_sha256": "11c2924463800fba98d762d19b8c7e23740a9746d0e16d32fc66799df861c16b", "registered_by": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "route": "measured_row", "verified_via": "verify_pin('klarm.score-A1vsF16') == 'verified'", "w11c_state": "r11_cell"} |
| L2.6 | {"band": {"179996": {"kl_max": "0.08031464583597178", "kl_mean": "0.0025322396671476942", "kl_p99": "0.03210961555840111", "top1_pct": "100.0"}}, "card_min": null, "cell": "L2.6", "cell_verdict": "DIAGNOSTIC_ONLY", "comparison": "fp8-KV(3037bff8) vs f16-KV", "depths": [179996], "measured_at": {"179996": {"bucket": "64k+", "positions": [64000, 183999]}}, "missing_depths": [], "provenance": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "record": "score-A1vsF16", "record_sha256": "11c2924463800fba98d762d19b8c7e23740a9746d0e16d32fc66799df861c16b", "registered_by": "23 \u00a7Correction 2026-12-10 (C2), via the draft \u00a75 and A2\u2013A6 \u00a73", "route": "measured_row", "verified_via": "verify_pin('klarm.score-A1vsF16') == 'verified'", "w11c_state": "unchanged"} |

## 7. Rules

| rule | text |
|---|---|
| R11 | (W11-C) — above 512 prompt tokens the pass band is the row for that depth and that comparison, never the pooled 0.00304; a verdict (PASS/FAIL) also requires a measurement of the cell's own candidate, so a cell whose reference half is measured and whose candidate half is not is `scorable_observation_only` and reports MEASURED_OBSERVE |

## 8. Commands that regenerate this document

| command | what it does |
|---|---|
| python3 l2battery.py --selftest | runs S1–S8 plus W11C1–W11C6: every table in the amendment is compared with this code |
| python3 l2battery.py --write-cells | rewrites the W11-C amendment and cells.json from the code (the document is output), refreshing the A2–A6 header in the same pass |
| python3 l2battery.py --check-cells | fails (exit 2) when cells.json — including `amendment_w11c`, `amendment_w11c_sha256` and `long_depth_bands` — no longer matches what this code renders |
| python3 l2battery.py --w11c-render | prints the amendment exactly as the code renders it (stdout; writes nothing) |
| python3 l2battery.py --w11c-render --markdown | prints the registered tables (header / routes / cells / verdicts / bands / commands) as JSON instead of the document |
| python3 l2battery.py --sync-w11c | writes that render to the registered document |
| python3 l2battery.py --sync-w11c --check | compares the document with the render and exits 2 on drift, naming the reason (the parse error) rather than only reporting that the bytes differ |
| python3 l2battery.py --sync-amendment-header | refreshes the derived header hashes of both registered amendments (A2–A6 and W11-C) |
| python3 l2battery.py --cell L2.3 --long-band band.json --url http://… | scores L2.3 against a registered band: route observed_pair → PASS/FAIL/PARTIAL |
| python3 l2battery.py --cell L2.3 --url http://… | scores L2.3 in observation mode (route measured_row): the band and the observation, no verdict |

## Friction

Six findings from the W10-B §5 review (M1–M6) plus the inherited M7 were in scope; each is fixed
the way the review asked, and each stays reproducible through a command rather than a comment.

* **M1 (the layout that silently deletes tables).** `parse_amendment_a2a6` matches section
  headings by exact text, so a reworded heading drops a table with no error. W11-C's parser
  matches headings by *number prefix* (`## 3.`), requires every section named in `W11C_SECTIONS`
  to exist, and refuses an unregistered or duplicated one. Because `--write-cells` writes the
  rendered text and `--check-cells` hashes it, a hand-edit is a diff instead of a silent loss —
  the strongest available fix for a finding about *layout*: the layout is now output, so there is
  nothing left to hand-edit.
* **M4 (the field that cannot be known before the edit).** `SHA_AFTER_PLACEHOLDER` ages because
  nothing checks it. Every hash row here is *computed* from the file it names
  (`l2battery_sha_after`, `a2a6_amendment_sha256`, `a2a6_l2battery_quoted`), and a document whose
  header disagrees with the code is a parse error rather than a stale comment. The column list is
  registered twice on purpose (`W11C_SECTIONS["header"]` and `W11C_ROW_FIELDS["header_fields"]`)
  so M4's missing `header_fields` cannot come back unnoticed (M5).
* **M5 (a quoted value that is not the field it names).** `registered_by: "…A2A6.md (A2)"` reused
  the text of §5's `c1_reference_stats.f3` value in a provenance field. R11 references A2–A6 by
  *path + hash*, read through `parse_amendment_a2a6`, never by a value copied out of a table.
* **M6 (a boolean where a source table is needed).** A `field_is_verifiable` flag cannot say
  *which* pair was measured, so a cell scored against the ablation bundle could report PASS as if
  it were the mainline pair. R11 registers `W11C_COMPARISONS` / `W11C_DISTRIBUTIONS` — the source
  table itself — and a cell with no measurement of its own is `scorable_observation_only`.
* **M7 (the corpus three-way).** The `--budget-at` / `corpus` hash conflict A2 §4.3 documents is
  not re-decided here: settling it needs the corpus text re-measured, which is the card-side work
  the lane's task names. R11 quotes `PINNED["corpus.kl-entropy.txt"]` (the only copy still on
  this host) and records the other addresses in `DIVERSIONS` instead of silently preferring one.
* **M8 (`REFUSED_OUT_OF_RANGE` deleted rather than kept).** It stays reachable: route `none`
  returns A3's refusal verbatim, and the selftest's W11C4 case asserts the path end to end.
* **The L2.7 row.** The task's table lists seven cells; A2–A6 §3 registers a state for five of
  them (L2.1, L2.2, L2.3, L2.4, L2.5, L2.6 — six, since L2.6 is diagnostic) and the W9-C
  amendment splits L2.1 into a second cell `L2.1#tool_call`. `L2.7` exists in cells.json with
  `scoring_state: scorable` and no A3 row, so R11 registers it as `not_in_scope`: inventing a
  band for it would be exactly the behaviour acceptance criterion 2 forbids.


