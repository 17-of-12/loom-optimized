# L2 pre-registration amendment (A2–A7) — what W9-B's assessment asked the battery to become

Lane **W10-B** (halogen), work dir `tools/c2/refbase-20261215/w10b-l2-fixes/`, written
2026-12-15. **Status: amendment, registered before any L2 run — no L2 measurement for this
candidate exists and none was run here (no card).** It implements the actionable list W9-B
produced (`../w9b-research/REPORT.md`, items A2–A7) against the two existing registrations:

* `../w7c-porta-l12b/L2-PREREG-DRAFT.md` — the L2 draft (arms, C1–C4, the 0.00304 band, the six
  depths, the instruments, the budget, the promotion rule). **Not edited in place** (W7-C owns
  it); its sha is re-read and re-checked below.
* `../w9c-canary-l2/L2-PREREG-AMENDMENT-canary.md` — the per-input (prompt-group) amendment.
  Also **not edited in place** (W9-C owns it). This file adds two groups to its registry
  (`code`, `prose`) and one cell (`L2.7`) without touching its §4/§6 text.

Like the two files it sits on, this one is **consumed mechanically, not as prose**:
`../w8c-l2-harness/l2battery.py:parse_amendment_a2a6` parses §2–§8 below, `parse_registered_cells`
folds the result into `../w8c-l2-harness/cells.json`, and `--check-cells` fails if this document
is edited without regenerating `cells.json` — the same rule the draft and the W9-C amendment
follow.

|||
|---|---|
| amends | w7c-porta-l12b/L2-PREREG-DRAFT.md §5 (C1, C3), §6 (the cell matrix), §7 (verdict rules); w9c-canary-l2/L2-PREREG-AMENDMENT-canary.md §4 (group registry), §5 (cell × group matrix), §6 (per-group budgets), §7 (R1–R5) |
| draft_sha256 | c680a5e09c5ebbe97bd794a607d2abb97eaf53b2727b22ac7b327f2dcd584716 (re-hashed by parse_registered_cells; the header check fails if the draft has moved) |
| w9c_amendment_sha256 | ac6349b357bae665584355b629895b62b9ccf7405eff341e59f7927e2c94ed80 (re-hashed; must equal cells.json → amendment_sha256) |
| code amended | ../w8c-l2-harness/l2battery.py, sha before 45924f5516df2ff6211ba3040fb487afbf392315d9753be7991cf9caa06dfaa3, after 07789c5ac3d43c350675c6c1312ea3d36a1f17b6fe688a0dbea6256158a3f07e (the l2battery_sha_after row below is checked against the file's own hash at runtime) |
| new corpora | corpora/code.json (sha 50802259dcae8b618f58b304d3ea1b963b3cca6527b88f6c8ae778103d295323), corpora/prose.json (sha e3333a679821a1a2ef4876fe929a173426f0c587fc885e039f785d5ed89cc7f8), corpora/build_code_corpus.py (the deterministic slicer — code.json is a slice of a corpus this repo already hashes) |
| source | ../w9b-research/REPORT.md items A2–A7, and the paper behind them: arXiv:2612.19731 — https://arxiv.org/abs/2612.19731 (methodology items: declared quality budget with a derived threshold, input-class grid, per-input reporting, in-sample vs held-out, **noise floor in sigma**, behavioural metric, **instrument exactness gate** before patch results) |

---

## 1. Registration header

| field | value |
|---|---|
| lane | W10-B (halogen) |
| date | 2026-12-15 |
| amends | `w7c-porta-l12b/L2-PREREG-DRAFT.md`; `w9c-canary-l2/L2-PREREG-AMENDMENT-canary.md` |
| draft_sha256 | `c680a5e09c5ebbe97bd794a607d2abb97eaf53b2727b22ac7b327f2dcd584716` |
| w9c_amendment_sha256 | `ac6349b357bae665584355b629895b62b9ccf7405eff341e59f7927e2c94ed80` |
| l2battery_sha_before | `45924f5516df2ff6211ba3040fb487afbf392315d9753be7991cf9caa06dfaa3` |
| l2battery_sha_after | `07789c5ac3d43c350675c6c1312ea3d36a1f17b6fe688a0dbea6256158a3f07e` |
| source | ../w9b-research/REPORT.md (A2–A7); arXiv:2612.19731 |
| scope | A2 C1 noise floor, A3 the >512-token budget gap, A4 an input-class canary cell, A5 C3 registration, A6 the instrument exactness gate, A7 the L1 summary correction |

---

## 2. A2 — C1 becomes a recorded A-vs-A distribution (per depth), not a boolean 0.0

W9-B A2: *"change C1 from boolean 0.0 to a recorded A-vs-A distribution (mean/p50/p99/max, top-1)
per depth and report KL(A,B) distance from it in sigma"* — the paper's own noise-floor rule
(arXiv:2612.19731: a threshold derived from a measured κ, "derived and logged, never typed").
The draft's C1 is a boolean read two ways: `KL(A,A) = 0.0` must hold, and a control measured with
fewer replicates than registered is `UNINTERPRETABLE` (the D-A failure mode). A single 0.0 tells a
reader nothing about how far a candidate's KL(A,B) sits from the instrument's own spread.

The registered replacement, per cell: the cell records the **A-vs-A distribution** for its depth —
`kl_full_mean`, `kl_full_p50`, `kl_full_p99`, `kl_full_max`, `top1_agree_pct` and the row-level
`kl_full_sd` computed from two captures of the *same* arm (`kl_stats` on the pair, so it is the
same math as every other KL in the battery) — plus `distance`, the candidate's KL(A,B) expressed in
sigma of that distribution (`z = (KL(A,B) − floor_mean) / floor_sd`, plus `above_floor_max`).
The pre-A2 boolean survives verbatim as the derived field `c1.boolean` (`c1` + `verdict`, PASS iff
one distinct output over the registered replicates), because retiring it silently would move the
meaning of a field the draft registered.

| cell | depths | floor source | floor status | rule |
|---|---|---|---|---|
| L2.1 | 102 | none on this program generation — draft §8 item 2: "No A-vs-A noise floor has been recorded for the KL instrument on *this* program generation"; the 0.0 on record is the chat package's (23 §"What is missing") | pending_measurement | record the boolean and PENDING_MEASUREMENT; the sigma distance is null until a paired capture exists — an unmeasured floor is never treated as 0.0 |
| L2.2 | 4090, 4096, 4097, 4100 | byte-space A-vs-A exists (w6b: P(two runs agree) ≈ 4.8 % at 32k; promptset.a0c2d09a 40 gen / 1 distinct, promptset.854354a3 63 gen / 3 distinct); the KL-space floor does not exist at these depths | pending_measurement | C1 is byte-only here, so the boolean is the measurement and the KL distribution stays pending; the byte repertoire is still reported per channel (F3) |
| L2.3 | 8183 | none (23 §"Measured floor (2)": at 8,183 every A-vs-A pair diverges) | pending_measurement | the sigma distance is null; §7 already refuses a verdict at this depth and A3 now registers why |
| L2.4 | 15990 | none (all three pairs diverge at 15,990) | pending_measurement | as L2.3 |
| L2.5 | 31996 | none (9/10 pairs diverge at 31,996) | pending_measurement | as L2.3 |
| L2.6 | 179996 | none; the one no-flip case is a single pair, not a distribution | pending_measurement | as L2.3, and the cell is diagnostic-only anyway (§3) |
| L2.7 | 102 | none yet — the new A4 cell is the cheapest place to *produce* one: two seeds per arm per corpus, and the first arm-A-vs-arm-A and arm-B-vs-B pairs recorded in records/c1-floors.json | pending_measurement | the A4 cell is the floor's intended source: its 2-seed captures are the first A-vs-A pairs its depths will ever have |

Recording path (registered, so a measurement has somewhere to land and a format): the harness
reads `w10b-l2-fixes/records/c1-floors.json` (or `--c1-floor FILE`) in the shape
`{"by_group": {"<group>": {"ref": <capture>, "cand": <capture>}}}` for a pair to compute, or
`{"by_group": {"<group>": {…stats…}}}` for a precomputed set; `l2battery.py:c1_distribution()`
computes it and `c1_for_cell()` reports it. A supplied floor is labelled `verified_via:
"supplied"`, a registered-but-unmeasured row is `PENDING_MEASUREMENT`, and neither is presented as
a measured 0.0 (the PINNED rule: say *how* a value was obtained, not only *that* it was).

---

## 3. A3 — the >512-token budget gap, registered per cell

W9-B A3: *"the pass-band 0.00304 is refused above 512 tokens (`l2battery.py:REFUSED_OUT_OF_RANGE`)
so L2.3–L2.6 cannot be scored: either register a budget that survives >512 tokens (derived from a
measured A-vs-A floor at a ≥8192 depth — cannot be measured here) or mark those cells as
blocked/diagnostic in the registry and document why."*

The first option needs a card: the band is a *measurement*, `KL_mean` at the 512-token epoch on
the 184k corpus (23 §"Correction, 2026-12-10"), and §7 of the draft forbids rescaling it, so a
budget at 8,183+ has to be derived from an A-vs-A floor at that depth (draft §8 item 2 — the
identical missing instrument A2 registers). This lane has no card, so the second option is
registered here, per cell, and becomes a field of the registry instead of a code comment.

| cell | depths | registered budget | scoring state | reason |
|---|---|---|---|---|
| L2.1 | 102 | 0.00304 (C2, applicable — the depth the band was measured at) | scorable | the band was measured at this epoch, so the cell is scoreable end to end |
| L2.2 | 4090, 4096, 4097, 4100 | none applicable — C2 is a KL band and this cell registers byte compare only | scorable_c1_only | the cell has never been scored on C2; its verdict comes from C1/C3, so the missing KL budget blocks nothing |
| L2.3 | 8183 | none — REFUSED_OUT_OF_RANGE | blocked_no_budget | the only registered band is a 512-token-epoch measurement and §7 rule 4 forbids rescaling it; a ≥8192 budget needs an A-vs-A floor at that depth (draft §8 item 2), which needs a card |
| L2.4 | 15990 | none — REFUSED_OUT_OF_RANGE | blocked_no_budget | as L2.3 |
| L2.5 | 31996 | none — REFUSED_OUT_OF_RANGE | blocked_no_budget | as L2.3 (and the cell's own instrument is missing for the r9700 layout — that answer outranks this one) |
| L2.6 | 179996 | none — REFUSED_OUT_OF_RANGE | diagnostic_only | the draft already registers L2.6 as a window diagnostic, not a gate; with no budget it stays a diagnostic that reports and never passes |
| L2.7 | 102 | 0.00304 (C2, applicable) | scorable | the A4 canary cell sits at the epoch the band was measured at, which is why the canary is placed there |

`l2battery.py:score_cell` now reads the cell's `scoring_state`: `blocked_no_budget` and
`diagnostic_only` are *registration* answers, so they are reported as the cell's verdict
(`BLOCKED` / `DIAGNOSTIC_ONLY`) and a KL measured at such a depth is attached but can never
produce a PASS. A higher-ranked answer still outranks it (a cell with no instrument at all reports
`IMPOSSIBLE`, and L2.6's own `gated: false` still yields `DIAGNOSTIC_ONLY`).

---

## 4. A4 — new corpora (`code`, `prose`)

W9-B A4: *"add an input-class canary cell at the cheapest interpretable depth: ≥3 structurally
different corpora (code / tool-call / prose) × 2 seeds, scored by the same KL + C3 fingerprint."*
`tool_call` is already registered (`../w9c-canary-l2/corpora/tool_call.json`, sha
`bccfa574e67219b49bb65ca37df2d099a85f9b220069d3248e69e4aaf6a93d0c`) and is reused unchanged; the
two missing classes are added here, so W9-C §8 A-3 ("code / multilingual / reasoning-traces
corpora … Not added here because an unhashed dataset slice cannot be registered") closes for
`code` and `prose`.

| group | corpus | sha256 | chars | est_tokens | source |
|---|---|---|---|---|---|
| code | `tools/c2/refbase-20261215/w10b-l2-fixes/corpora/code.json` | `50802259dcae8b618f58b304d3ea1b963b3cca6527b88f6c8ae778103d295323` | 3072 | 997 | constructed (W10-B): four consecutive 768-character slices of tools/c2/kl-capture-corpus/kl-entropy.txt (corpora/build_code_corpus.py, which refuses if the source's sha is not the pinned one) — the file is pygments.lexers.pascal, i.e. Python source, which is what the code class needs and is also the corpus W9-C registered as plain_qa's prose stratum |
| prose | `tools/c2/refbase-20261215/w10b-l2-fixes/corpora/prose.json` | `e3333a679821a1a2ef4876fe929a173426f0c587fc885e039f785d5ed89cc7f8` | 2503 | 812 | constructed (W10-B): four authored passages, literal text, no RNG, ASCII-only (so byte count and character count agree and the registered size does not depend on the basis); the paper's prose strata are WikiText-2/PG-19 and no WikiText slice is hashed here |

The `code` corpus is a *slice of a corpus this repo already pins* rather than text copied out of a
dataset, for exactly the reason the W9-C amendment declined to invent one: an unhashed slice cannot
be re-verified, and `--check-cells` can only refuse a change to a number it can recompute. The
incidental defect this exposes — `kl-entropy.txt` is Python source but the W9-C amendment §4
describes it as prose and files it under `plain_qa` — is recorded in Friction, not patched in
W9-C's file (that file is theirs; the correction belongs to its owner).

## 5. A4 — the input-class canary cell (`L2.7`)

The cheapest depth at which *all three* groups can be measured is 102 tokens: `code` (997 est.
tokens) and `prose` (812) fill it, `tool_call` (1,099) fills it, and it is the only depth where the
registered C2 band applies (draft §5). The cell is `L2.7` — a new id, because L2.1–L2.6 belong to
the draft's §6 and this row is registered by this amendment, not by it.

| cell | depth (prompt tokens) | groups | regime | instrument | n replicates | cost |
|---|---|---|---|---|---|---|
| L2.7 | **102** | code, prose, tool_call | < one epoch → byte-equality stands (W9-B A4 input-class canary) | token/KL capture **and** byte compare; C1 required; C3 fingerprint | 3 corpora × 2 seeds | ~6 card-min (3 groups × 2 seeds × 2 arms at 102) |

Seeds are registered as `2` per (arm, group) — the paper's grid uses three seeds and calls them
non-independent ("the three seeds of a cell are not independent"), and W9-B asked for two. The
replicate rule stays R4's (per (cell, group)), the functional rule stays R5's (arm B must yield a
parseable tool call for `tool_call` to score at all), and each group is scored by the *same*
instruments as any other: the KL set and the C3 fingerprint, with the C1 boolean/distribution pair
from §2.

The full 7-cell × 4-group matrix is not restated here: it is derived (`l2battery.py --groups
--markdown`, also written to `cells.json → group_cell_matrix`), and W9-C's §5 is the section this
row extends. A parsed section holds exactly one table — `_a2a6_table` reads the first table under
each heading and width-checks it — so pasting a second, derived table next to the registered one
would either be checked twice or quietly replace the registered rows.
---

## 6. A4 — per-group budgets for the new groups (`code`, `prose`)

No new threshold either: the two new groups inherit the draft's registered band exactly as
`plain_qa` and `tool_call` do, and the table is the one `l2battery.py:parse_amendment_a2a6`
merges into `cells.json → group_budgets` (W9-C's own §6 stays the source for the two groups it
registered — this section adds rows, it does not restate theirs).

| group | metric | budget | source |
|---|---|---|---|
| code | `kl_full_mean` | `0.00304` | draft §5 C2 (23 §Correction 2026-12-10), applied per group — the band is applicable at L2.7's depth because 102 ≤ the 512-token epoch it was measured at |
| code | tail set (kl_full_p99, kl_full_max, top-1, top-5, RMS Δp, non-finite) | reported, no new number | draft §5 rule 2 |
| prose | `kl_full_mean` | `0.00304` | draft §5 C2, applied per group |
| prose | tail set (kl_full_p99, kl_full_max, top-1, top-5, RMS Δp, non-finite) | reported, no new number | draft §5 rule 2 |

## 7. A5 — C3 (variant-set fingerprint) registered as a parallel measurement

W9-B A5: *"promote C3 (variant-set fingerprint) from `[addition]` to a registered parallel
measurement before the ≥8192 cells."* The draft carries C3 as `[addition]` ("Offered as an
**addition**; the pre-registered route stays C1+C2") while §7's own order of operations already
says to run it before buying the ≥8,192 cells because it is "cheaper and sharper than KL". An
offered measurement that the scoring path does not compute is the same defect class as a threshold
nobody reads: `c3_fingerprint()` existed and was never part of a cell verdict.

| cell | depths | C3 role | rule |
|---|---|---|---|
| L2.1 | 102 | parallel | every arm's generations are fingerprinted and the fingerprint is part of the cell record next to the KL and C1 (a PASS with no C3 is a C3_MISSING cell, not a pass) |
| L2.2 | 4090, 4096, 4097, 4100 | parallel | the byte cell's whole instrument is the output set, so its fingerprint is its measurement, and the 4-depth scan is exactly where a repertoire change is visible |
| L2.3 | 8183 | prerequisite | the cell may not be bought until a C3 fingerprint exists for the arm pair at a shallower registered cell (--c3-prereq FILE supplies it); a missing prerequisite is a reason, not a pass |
| L2.4 | 15990 | prerequisite | as L2.3 |
| L2.5 | 31996 | prerequisite | as L2.3 |
| L2.6 | 179996 | prerequisite | as L2.3 (the cell itself stays diagnostic-only) |
| L2.7 | 102 | parallel | the A4 canary's registered scoring pair is "the same KL + C3 fingerprint", so C3 is required on every one of its three groups |

`score_cell` computes `c3` from the cell's own `c3.role`: `parallel` → the fingerprint of the
cells' scored generations (`c3_fingerprint`), or `C3_MISSING` when there are none; `prerequisite`
→ `MET` with the supplied record attached, or `C3_PREREQUISITE_MISSING`. `C3_MISSING` and
`C3_PREREQUISITE_MISSING` enter the verdict ladder at `UNINTERPRETABLE` — the same rank the draft
uses for "a registered check that did not run", which is never booked as a pass.

---

## 8. A6 — the instrument exactness gate

W9-B A6: *"register an instrument exactness gate (patched vs unpatched package logits at depth 102
to a stated bar) before any captured KL is admitted."* The draft already makes the instrument a
first-class worry (§4's identity rule, §8 item 1: `kl-patch-seq.py` "has **never** been run on a
variant program"), but nothing gates a KL on it, so a candidate could be scored with a capture
patch whose own effect on the logits was never measured.

| gate | package | depth | comparison | bar | status | source |
|---|---|---|---|---|---|---|
| E1 | `porta_fp8_impl` | 102 | arm A (the fp8 KV candidate): capture-patched tmp_ref logits vs unpatched tmp_ref logits, same prompt set | byte equality: rel_l2(patched, unpatched) == 0.0, max_abs_delta_logit == 0.0, identical rows/vocab, top-1 agreement 100 % | unrun | w9b A6 + draft §4 (both arms must carry an identical capture patch, "or the comparison measures the patch") |
| E2 | `porta_f16_ref9700` | 102 | arm B (the pristine f16 reference): capture-patched tmp_ref_ref logits vs unpatched tmp_ref_ref logits, same prompt set | byte equality (as E1) | unrun | w9b A6 + draft §4 (kl_build.sh's identity enforcement) |
| E3 | `d_a_reference` | 102 | the published D-A program the determinism lane scored: capture-patched D-A logits vs the D-A logits the w6b lane scored | byte equality (as E1); a non-zero diff is expected to be quantified, not averaged away, per compare_kl_sets' two-hash rule | unrun | w9b A6 + w6b-determinism/REPORT.md |
| E4 | `inkling_fp8kv_seq` | 102 | the aarch64 sequence capture package that exists: its exported logits vs the gem package's, same prompt set | byte equality (as E1) — this pair is the only one whose binaries are on record, so it is the one a lane can run first | unrun | w9b A6 + tools/c2/kl-capture-corpus/meta.json |

**How it is checked and recorded.** `l2battery.py:exactness_check(patched, unpatched)` loads both
captures (`load_logits`, the formats this lane has produced) and records
`rel_l2(patched, unpatched)`, `max_abs_delta_logit`, `rows`/`vocab` on both sides,
`top1_agree_pct` and `byte_equal`, and the verdict (PASS iff byte-equal). **Every number names its
two operands**, because A7 exists precisely for numbers that did not. A lane records the gate as
`--exactness-gate FILE` (a `{package: {depth: record}}` map, or an inline
`{"patched_logits": …, "unpatched_logits": …}` pair which the harness computes), and
`score_cell` then applies:

* gate **PASS** → the cell's captured KL is `admitted: true`;
* gate **FAIL** → the KL is `admitted: false`, moved to `kl_unadmitted`, and the cell's verdict is
  `BLOCKED` with `EXACTNESS_GATE_FAIL` (a measurement made with an unproven instrument is not a
  measurement);
* gate **unrun / unregistered** → the KL is reported with `provisional: true`. Measurements taken
  before this registration are labelled, not voided: voiding them retroactively would change the
  meaning of records their own lanes signed, and re-running them under the gate is the fix.

---

## 9. A7 — the L1 summary correction

W9-B A7: *"correct the L1 summary in the L2 draft (1e-8 is rel_l2(model, emulator) per slot;
fp8-vs-f16 is byte-equality by fixture construction)"* — the same defect class A6 fixes for the
gate: a number quoted without naming its operands (23 §Correction 2026-12-10 and M1's stale hash
are the two recorded instances of it in this repo).

| field | what the draft says | corrected statement | source |
|---|---|---|---|
| l1_summary | "L1 evidence for arm A (the rung this candidate has cleared) is this work dir: records/oracle-results-all-arms.json — 15 graded runs, every graded statistic 3–6 orders of magnitude inside the registered L1 tolerance" | L1 for arm A is rel_l2(model, emulator) per graded slot — rel_l2_acc for the 13 tile arms and rel_l2_out for the 2 merge arms, mean 1.061550e-08 … max 6.101212e-08 over the 15 graded rows, i.e. 5.97 to 6.63 orders of magnitude inside the registered mean_max 4.5e-2, not "3–6". The registered quantity is rel L2(out_fp8, out_f16); the fp8-vs-f16 equivalence at L1.1 is **byte equality by fixture construction** (f16[i] == decode(fp8[i]); the record's tolerance.byte_gate: "exact equality between the fp8 and f16 arms (L1.1)"), and the six paired work dirs (d1, d2, d2b, d3, r1, m1) do carry byte-identical rel_l2 blocks for their fp8 and f16 arms while the three -fp8-mut mutation controls differ from their own fp8 rows as designed. So L1 grades the oracle and the emulator against each other; it says nothing measurable about what e4m3 does to the next-token distribution, and that is exactly the gap L2 exists to close | `w7c-porta-l12b/REPORT.md` §"Results — all 15 graded runs" and `w7c-porta-l12b/records/oracle-results-all-arms.json` (sha `01211f834e770fee00e7c564cb29955a271305a775db320da5243f59bc8821ef`), both re-read by `l2battery.py:l1_summary_measurement()` |

The corrected text is *derived*, not authored-then-forgotten: `l2battery.py:l1_summary_measurement()`
re-reads the record, recomputes the range and the pair-equality claim, and the selftest refuses the
build if a number in this section is not a number in the record (the AGENTS.md rule: a figure that
is not derived does not go in the table). The record's own `tolerance.scope_note` already admits the
reuse ("W7-C applies the same numbers to rel L2(analytic, emulator) per output vector … recorded in
REPORT.md as a first extension of the registration, not a re-registration") — this section turns
that admission into a registered statement.

---

## 10. The rules (formal)

* **R6 (A2) — C1 is a distribution, not a boolean.** A cell's C1 record carries the recorded
  A-vs-A distribution for its depth (`kl_full_mean`/`p50`/`p99`/`max`, `top1_agree_pct`,
  `kl_full_sd`) and the candidate's distance from it in sigma; the pre-A2 boolean is kept as the
  derived field `boolean`. A depth whose floor has not been measured reports `PENDING_MEASUREMENT`
  and never borrows another depth's floor or the chat package's 0.0.
* **R7 (A3) — a cell with no applicable budget cannot be scored.** A cell's registered
  `scoring_state` (`scorable` / `scorable_c1_only` / `blocked_no_budget` / `diagnostic_only`)
  decides whether a verdict is available at all; a measurement taken at a `blocked_no_budget`
  depth is reported and can never be a PASS. A budget for ≥8192 exists only once the floor it is
  derived from is measured, and that needs a card.
* **R8 (A5) — C3 is a registered measurement, not an offer.** Each cell registers a `c3.role`
  (`parallel` or `prerequisite`); `parallel` cells report the fingerprint of their own generations
  or `C3_MISSING`, `prerequisite` cells report `MET` with the supplied record or
  `C3_PREREQUISITE_MISSING`, and both missing forms rank at `UNINTERPRETABLE` — the draft's own
  rank for a registered check that did not run.
* **R9 (A6) — instrument exactness precedes KL.** A cell's KL is `admitted` only with a passing
  exactness record for its package at the registered depth; a failing gate blocks the cell, a
  missing one marks the KL `provisional`, and every number in the gate record names both operands.
* **R10 (A7) — a number names its operands.** Any `rel_l2` quoted in an L2 document states the two
  things it compares and its basis (measured vs constructed-by-fixture), and the L2 summary text is
  regenerated from the record that produced the number rather than edited.

## 11. Commands (the window this lane used)

```
cd tools/c2/refbase-20261215/w8c-l2-harness
python3 l2battery.py --selftest                       # must stay PASS (79 checks before this
                                                       # amendment, 102 with it — every new check
                                                       # is listed in §2–§9)
python3 l2battery.py --check-cells                    # now also checks amendment_a2a6_sha256
python3 l2battery.py --groups [--markdown]            # 4 groups, the 7-cell derived matrix
python3 l2battery.py --cell L2.7 --dry-run            # the A4 canary: code + prose + tool_call
python3 l2battery.py --cell L2.7 --execute --url http://HOST:PORT --arm B \
    --tool-call-audit captured_tool_calls.json \
    --c1-floor    ../w10b-l2-fixes/records/c1-floors.json \
    --exactness-gate ../w10b-l2-fixes/records/exactness.json \
    --logits-by-group groups.json
python3 l2battery.py --write-cells                    # regenerate cells.json after any edit here
python3 l2battery.py --sync-amendment-header          # only the header: records this file's hash
                                                       # into §1 (also run by --write-cells)
```

---

## Friction

*Unclear directions*
* A4 says "≥3 structurally different corpora (code / tool-call / prose)" while the repo's only
  registered prose corpus (`kl-entropy.txt`) is Python source. `code` was sliced from it (so the
  slice inherits a hash nobody has to trust) and `prose` was authored; the wording conflict in
  W9-C's §4 is reported rather than edited in W9-C's file.
* A3 offers "register a budget" *or* "mark blocked"; only the second is possible without a card,
  and the first still needs one. Registered as a per-cell state so the chosen branch is a field,
  not a sentence.

*Surprising defaults*
* `cells.json` derived exactly two groups from exactly one amendment and `parse_amendment` refused
  any other set (`sorted(groups) != ["plain_qa","tool_call"] → raise`). Two registrations now
  contribute groups, so cell→group membership had to become an explicit field
  (`registered_groups`) instead of "all registered groups" — otherwise adding `code`/`prose` would
  have silently added two groups to L2.1–L2.6.
* The draft's cell-row grammar (`n replicates`) only understood `N arms × M` and `N depths × M`;
  `3 corpora × 2 seeds` needed the grammar extended rather than the row retyped.
* `verdict` had one meaning per cell. With A2/A3/A5/A6 four rules can now each answer for it, so
  the ranking is explicit (registration answer → instrument answer → group answer) and each
  contributor stays visible in the record instead of being overwritten.

*Missing tooling*
* Still no tokenizer accessor (W9-C §8 A-1): every depth gate is a token count estimated from one
  measured bytes/token pair, and the new corpora inherit that estimate.
* No way to *produce* a measured A-vs-A KL floor or an exactness record without a card, so §2 and
  §7 register their formats and their `pending` rows but the battery cannot yet be filled; the
  selftest exercises both paths on synthetic captures, which proves the code, not the value.
* The W9-C header field `6217dbd1f645a9c39bf948842d7a2e463d66ef5761b224f73d0e53e14eff229f` pattern (a sha of a file the document itself cannot
  know while it is being written) is replaced here by a runtime check: `l2battery_sha_after` is
  compared against `sha256(__file__)`, so a stale claim fails the selftest instead of ageing
  quietly.
