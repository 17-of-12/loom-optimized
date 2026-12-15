# W10-B — L2 battery fixes (halogen): A2, A3, A4, A5, A6 (+ the A6-adjacent A7 block)

Date 2026-12-15. Input: `../w9b-research/REPORT.md` items A2–A7 — the actionable list the Canary
L2 assessment produced. Output: `L2-PREREG-AMENDMENT-A2A6.md` (the registration), the two corpora
A4 asked for, and the changes to `../w8c-l2-harness/l2battery.py` that make those registrations
mechanical rather than prose. Nothing in the amendment is hand-typed where it could be derived;
where a field could not be derived it is named as derived-from-what in the document.

## What each item became

| item | the complaint | what the lane shipped | where it is enforced | how it was checked |
|---|---|---|---|---|
| A2 | C1 was a boolean `0.0`; a single replicate count was read as "no drift" | C1 is now a recorded A-vs-A distribution per depth (`kl_full_mean/p50/p99/max`, `top1_agree_pct`, `kl_full_sd`) plus the candidate's distance from it in sigma; the old boolean survives as `c1.boolean` | `l2battery.py:c1_for_cell` + `pick_c1_floor` + `C1_DISTRIBUTION_RULE`; amendment §2 | `--selftest`: supplied floor → `MEASURED`/`verified_via=supplied`; a floor registered for depth 8183 refused on a depth-102 cell (`DEPTH_MISMATCH`); zero-spread floor → `z_sigma: null` (an undefined z is not reported as 0); the unmeasured row still reads `pending_measurement`, never `0.0` |
| A3 | the >512-token cells had no registered budget, yet still emitted verdicts | every cell now carries a `scoring_state` (+ reason); `blocked_no_budget` and `diagnostic_only` cells stop emitting pass/fail but keep the number as `measured_verdict` | `l2battery.py:SCORING_STATE_VERDICTS`, applied in `score_cell`; amendment §3 | `--selftest`: a `blocked_no_budget` cell yields `SCORING_STATE_BLOCKED_NO_BUDGET` while `measured_verdict` preserves what the numbers alone said |
| A4 | one corpus per cell — code, tool-call and prose were never separated | corpora `code` (built from the pinned `kl-entropy.txt` by `corpora/build_code_corpus.py`, which refuses if the source hash moves) and `prose` (extracted from W9-C's `plain_qa.json`), 2 seeds × 3 groups at the cheapest interpretable depth (102) in a new cell `L2.7`, scored by the same KL + C3 instruments | amendment §4–§6; `parse_amendment_a2a6` → `cells.json → prompt_groups / group_budgets / cells`; `group_cell_matrix` now scores only the groups a cell registers | `--check-cells` regenerates and matches; `--groups --markdown` renders the 7 × 4 matrix (`L2.7 | 102 | code, prose, tool_call all run`, the six draft cells unchanged, `—` where a cell never registered a group) |
| A5 | C3 was a registered measurement that could be silently skipped | `c3_for_cell` returns a fingerprint or states why none exists (`C3_MISSING`, `C3_PREREQUISITE_MISSING`), and can take the fingerprint from a prerequisite cell | `l2battery.py:c3_for_cell`; amendment §7 | `--selftest`: a cell whose observations carry no `text_sha8` reports `C3_PREREQUISITE_MISSING` instead of buying the window; with a supplied fingerprint it reports its own state (`C3_MISSING`) |
| A6 | KL was reported without knowing what the capture patch itself did to the logits | per-package exactness gates (`E1` on `porta_fp8_impl` at depth 102, byte-equality bar; `E2` on `porta_f16_ref9700`) loadable from `records/exactness.json`; a FAIL blocks the cell, names the gate, and marks the KL unadmitted (`kl_unadmitted`) instead of deleting it | `l2battery.py:exactness_for`, `EXACTNESS_BAR_RULE`, `ARM_PACKAGE`; amendment §8 | `--selftest`: a FAIL gate yields `EXACTNESS_GATE_FAIL` naming E1; a PASS gate adds no reason, so the verdict comes from the instrument and A3 |
| A7 | the L1 summary quoted a number whose operands were a different pair of tensors | `l1_summary_measurement()` regenerates the block from `../w7c-porta-l12b/records/oracle-results-all-arms.json` — 15 rows (13 `rel_l2_acc`, 2 `rel_l2_out`), min mean `1.061550e-08`, max max `6.101212e-08`, 5.87–6.63 orders inside `mean_max = 0.045`, and the `fp8` vs `f16` section quotes the record's own `tolerance.byte_gate` | amendment §9; `l1_summary_measurement()`; `--selftest` requires every §9 figure to be a number in that record | selftest A7 check (fails if §9's numbers move without the record moving) |

## Files

* `L2-PREREG-AMENDMENT-A2A6.md` — the registration (A2–A7), now the source `cells.json` is built from.
* `corpora/code.json` (`50802259dcae8b61…`, 997 est. tokens), `corpora/prose.json`
  (`e3333a679821a1a2…`, 812 est. tokens), `corpora/build_code_corpus.py` — the builder, kept
  because a corpus whose provenance is not reproducible is a transcription with a hash on it.
* `../w8c-l2-harness/l2battery.py` — the harness changes above; `--sync-amendment-header` added
  (`e201d2ba3dac7177…`, the hash the amendment's §1 records and `check_a2a6_headers` verifies).
* `../w8c-l2-harness/cells.json` — regenerated from the draft + W9-C's amendment + this one
  (`c30a0cdd84150e67…`).
* `records/` — still empty: A2's floors and A6's gate results are *registered slots* here; the
  numbers need a card window, and the lane does not fabricate them.

## Verification

```
tools/c2/refbase-20261215/w8c-l2-harness$ python3 l2battery.py --selftest   → SELFTEST: PASS (102 checks)
tools/c2/refbase-20261215/w8c-l2-harness$ python3 l2battery.py --check-cells → cells.json matches … (sha c680a5e09c5e…)
tools/c2/refbase-20261215/w8c-l2-harness$ python3 l2battery.py --groups --markdown → the 7 × 4 matrix
repo root$ bash gate/check.sh → "derive: registries and rendering match the records",
                                 "no blocking defect" (5 review_required claims, 5 waived — pre-existing)
```

The pre-amendment check count (79) was not remembered: it was measured by running the `HEAD`
revision of `l2battery.py` out of a scratch copy in the same directory, which is what `--selftest`
reported before this work — 79 → 102, both PASS.

## Friction

1. **`l2battery_sha_after` is unknowable before the edit it describes.** The W9-C amendment shipped
   `SHA_AFTER_PLACEHOLDER` and never filled it in; every subsequent edit to the harness then fails
   `check_a2a6_headers` and the value gets patched by hand, which is how a recorded hash becomes
   a fictional one (and one regex pass over "all 64-hex strings" in the document nearly overwrote
   the draft hash with it). Fixed in code: `--sync-amendment-header` derives the field from the
   file that is reading it, `--write-cells` runs it first, and the pre-edit hash is left alone as
   history.
2. **A parsed section can hold exactly one table.** `_a2a6_table` reads the first table under each
   heading and width-checks it, so pasting the *derived* cell × group matrix next to the registered
   L2.7 row made the parser read a 6-column row against a 7-column schema. Kept the section
   single-table and pointed §5 at `--groups --markdown` instead of duplicating the table.
3. **The `arm` column in the W7-C record says only `fp8` or `f16`.** The mutation controls are
   distinguishable only by the work-dir suffix (`d1-fp8-mut`), so deriving an arm from the column
   folds each control onto its baseline and silently loses all three. Documented at the call site.
4. **The dispatch preamble belongs to another project.** It asked for `./bin/test` and a
   pi-dispatch restart; this repo has neither — its gates are `gate/check.sh` and the harness
   selftest, which is what this report runs.
