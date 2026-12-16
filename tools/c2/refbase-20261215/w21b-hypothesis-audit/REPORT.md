# W21-B (implement-halogen) — fresh hypothesis audit after the prefix-cache and H-B exonerations

Lane: W21-B, 2026-12-17. Read-only lane (no card, no service, no drop-in, no git commit).
Question on the card: why is a 33,390-token T=0/seed-7/draft0 session drawn from a repertoire of
3–4 distinct 256-token texts, when the prefix cache (W20-A cap-0) and the relaxed-atomic builder
port (H-B, program `0a080d35…`) have both been exonerated?

Everything below is either a quoted read from a committed file (path:line given for every claim) or
an inference explicitly marked as such. No measurement was taken by this lane.

---

## 1. Headline

1. **The question changed while I was auditing it.** W21-A's depth-bisect records
   (`w21a-depth-bisect/records/w21a-depth-table.md`, `…-fingerprints.json`, `…-verdict-20261216.json`)
   now exist and are the most informative determinism dataset in the repo. Read carefully they say the
   pre-registered axis (depth ≤ 1024 vs > 1024) **was never actually measured**: every arm above 512
   landed 1–2 tokens *above* its target, so the 1024/1025 "straddle" was two arms at 1,026 and 1,027 —
   both on the same side of every candidate boundary.
2. **The observable that carries the signal is the per-session repertoire, not the round
   fingerprint.** At depth 510 each of the 4 sessions produces exactly one text in 4 rounds; at 1,026
   each session produces two texts in a 3:1 split; the repertoire grows with depth (1 → 2 → 2 → 3 → 3
   → 3) and never becomes uniform (a dominant text plus rare alternates). That is the signature of a
   *small* perturbation plus argmax tie-flips, not of gross KV corruption.
3. **Program audit result:** I walked the prefill attention, MoE and SWA-ring addressing in the
   deployed program (`w8a-combined/build/casper-deployed.w8a-combined.loom`) and found **no defect
   that explains the draft0 fanout** — the producer/consumer pairs I checked are consistent, and the
   "undersized" prefill scratch is deliberate and commented. One genuine latent defect-class surfaced
   in a *dormant* family (the drafter's ring modulus), plus one measurement observation worth filing.
4. **Recommended next experiment is one card-run that separates the two surviving mechanisms**
   (multi-epoch assembly vs window/ring addressing) at a cost of minutes: the same depths on a
   **rows=1** deck, where a 1,025-token prompt is single-epoch but the window still slides. Detail in
   §6. No depth-only experiment can separate them, because at `prefill_capacity 4096 / rows 4` the
   epoch boundary and the 1,024 window boundary are the *same integer*.

---

## 2. The measurement that changed the question

From `w21a-depth-bisect/records/w21a-depth-verdict-20261216.json` (`results_per_depth`) and
`w21a-depth-fingerprints.json` (`per_session_families`), plus `w21a-depth-table.md`:

| target depth | **achieved** prompt_tokens | rounds | round-FPs | per-session repertoires (multiplicities) | verdict in record |
|---|---|---|---|---|---|
| 512 | **510** | 4 | 1 | 1, 1, 1, 1 | none-observed |
| 1024 | **1,026** | 4 | 4 | 2, 2, 2, 2 | nondeterministic-observed |
| 1025 | **1,027** | 4 | 3 | 1, 2, 2, 2 | nondeterministic-observed |
| 2048 | **2,050** | 4 | 4 | 1, 2, 3, 3 | nondeterministic-observed |
| 4096 | **4,097** | 4 | 4 | 3, 4, 3, 2 | nondeterministic-observed |
| 8192 | **8,193** | 4 | 3 | 2, 3, 2, 3 | nondeterministic-observed |
| 33390 | 33,390 | 6 | 5 | 3, 3, 3, 3 | nondeterministic-observed |

Three things follow, and they are the substance of this report.

**(a) The claimed straddle was not measured.** `PLAN.md` §2 frames the 1024 and 1025 arms as
"boundary, single-epoch side" and "boundary, first multi-epoch token". The probe search produced
1,026 and 1,027 tokens. With `prefill_capacity 4096` and 4 rows (W19-C `packing.c:15`, quoted in that
same PLAN: 4 × 1,024 tokens per epoch) *both* numbers are multi-epoch, and both are > the 1,024
window. The experiment therefore tested **nothing in (510, 1,026)** — the exact interval where the two
surviving mechanisms predict their onset. The 512 arm (510 tokens) is the only single-epoch arm, and it
is deterministic. Consistent with hypothesis H, unproven for H, and the cheapest gap in the program to
close.

**(b) Determinism is a property of the prompt, not only of the depth.** At 1,027 and 2,050 the record
says "session 0 identical 4/4" while sessions 1–3 diverge; at 1,026 *all four* sessions diverge; at
4,097 session 1 gives four different texts in four rounds while session 3 gives 3:1. Same deck, same
restart protocol, same seed — different behaviour per prompt. Any single-cause story must survive this:
a mechanism keyed only on depth or on row index cannot make session 0 deterministic at 2,050 and
non-deterministic at 1,026.

**(c) The fanout is biased, not uniform.** `[3,1]`, `[2,2]`, `[4,1,1]`, `[2,1,1]` — a dominant text
plus one or two rare alternates. A wrong-page or garbage KV read would give an essentially uniform
spread (4 rounds → 4 texts), which is observed only once (4,097 / session 1 → `[1,1,1,1]`). The
biased pattern matches the W15-A "near-tie / KL 0.000000" line of work: a tiny logit perturbation flips
the argmax only where two candidates are within ~1 ULP of each other, so the output set is
{dominant continuation, one or two alternates}, and the number of alternates grows with the number of
decode steps in which a tie exists. That count grows slowly with prompt depth (2 at 1,026, 3 at
33,390) exactly as the data shows. Inference, and it is testable (§6, EXP-2).

---

## 3. Hypothesis ledger after this audit

| # | hypothesis | status | what keeps it alive | what is against it | falsifiable test |
|---|---|---|---|---|---|
| H1 | **multi-epoch prefill-state assembly** (W7-D root cause / M1: `epoch_plan.c` → `model.c` → `state.c`) | **alive** | only arm below the epoch budget (510) is deterministic; W7-D found and fixed a real defect of this class; H-A staleness documented by W16-B | W16-B showed `diff_slot` 0/207 and `at_fork` true only at first-publish, i.e. the mechanism is *inert* outside COW, which cap-0 forbids | **rows=1 deck at depth 1,025** (single epoch, 4,096-row budget) — if deterministic, H1 confirmed; if it fans out, H1 is not the (only) cause |
| H2 | **SWA window/ring addressing** (window 1,024 vs ring 1,040; `min(length,1024)` clamp) | **alive** | window starts sliding at the first token at position 1,024, i.e. the same integer as the epoch boundary; the fanout onset lies in (510, 1,026] | program is internally consistent (§5 rows 1–4); a pure addressing error should not be biased toward one output | same run as H1 (rows=1 at 1,025 still slides the window) — the two hypotheses are separated by *that* single arm, not by more depths |
| H3 | prefix cache | exonerated (W20-A cap-0: 13 distinct) | — | — | — |
| H4 | relaxed-atomic builder (H-B, `0a080d35…`) | refuted as *the* fix (W20-A: 16 distinct) | the count *changed* 14 → 16 while S1 was byte-identical (`4a06f06d…`) — a program edit changed the fanout count without changing the short-context output | families are shared across arms (`97381798…`, `6cf3969e…`, `861089a4…`, `dddf3b53…`), which argues the perturbation source was not in the edited code | none available cheaply; note it as an open inconsistency, not a lead |
| H5 | `g_moe_bucket` scatter atomics (:43522/:43585) | parked, asserted value-neutral (W6-B C2) | they are the only relaxed atomics left in the H-B build | W6-B's neutrality argument holds arithmetically (row value is independent of the row *index*), and W5/W6 measured the same fanout on pristine `113c95b7` | dump `rowmap`/`pos` twice in one process and diff — cheap, on-card, settles neutrality in the *strong* sense |
| H6 | the fusions | ruled out (W5/W6 on pristine `113c95b7`) | — | — | — |
| H7 | drafter | ruled out as cause (draft0 in every failing arm) | — | see §5 row 5: the drafter family carries a real latent addressing defect that would corrupt its own KV at position ≥ 1,024 | when the drafter is re-enabled (`draft_depth 2`), the fanout should get *worse* than the draft0 baseline |
| H8 | **measurement frame** — the metric conflates "compute varied" with "argmax flipped into an attractor" | **alive** | §2(b)/(c): biased repertoires, prompt-dependent determinism | — | **EXP-2**: enable the opt-in logits readback (`@g_logits_export`, `casper-deployed.w8a-combined.loom:67697-67701`) and hash the *logit vectors* instead of the 256-token text |

---

## 4. Why more depth arms are the wrong purchase

`PLAN.md` spent card time on 1024/1025/2048/4096/8192 and got one bit (single-epoch deterministic,
multi-epoch not). The remaining hypotheses are co-located on the number line (both trigger at exactly
1,024 tokens) so *depth* has no remaining discriminating power; **deck geometry** does, because only
one of the two mechanisms depends on `rows`/`prefill_capacity`:

* a 1,025-token prompt on a **rows=4 / prefill_capacity 4096** deck → 2 epochs, window slides;
* a 1,025-token prompt on a **rows=1 / prefill_capacity 4096** deck → 1 epoch, window still slides.

One arm at one depth on the second deck decides between H1 and H2. Everything else (deeper depths, more
reps) refines a curve nobody disputes.

---

## 5. Program audit performed this session

Deployed program read: `tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom`
(plus `w10a-deploy/evidence/preflight-inputs/{control,storage}.loom`). Each row is a check I ran and
its result, not an impression.

| # | check | evidence | result |
|---|---|---|---|
| 1 | SWA ring modulus consistency across the model family | `:21223-21224` (`g_ink_sconv1_swa_kv_prep_store`), `:21774/21793` (`g_ink_kv_prep_store_swa_ring`), `:21904-21929` (`g_ink_swa_commit`), `:21993-21994`, `:23133-23137` (`g_ink_attn_split_swa`), `:25389/25512` (`g_ink_attn_split_swa_span`) all use `cRING = 1040`; window constants are `cWIN = 1024` / `cWIN1 = 1023` | **consistent** — every `g_ink_*` writer and reader agrees on `% 1040`; the 16-entry guard band (1,040 vs a 1,024 window) is deliberate |
| 2 | `g_ink_swa_commit` span clamp | `:21904-21911`: `n_keep = min(length, cWIN=1024)`, `drop = length - n_keep`, ring slot `rp = (first+drop+idx) % 1040` | correct; note the semantic: a span longer than 1,024 keeps only its **last** 1,024 keys in the ring, older keys are dropped without republishing |
| 3 | split-K producer vs combiner split-count agreement | full pair `:24032`, `:24600`, `:25054`: `cS = 256`, `s_need = (nk+7)/8`, `s_eff = min(s_need, cS)`; swa pair `:23047`, `:25356`: `cS = 32`, `s_need = (nk+31)/32`, `s_eff = min(s_need, cS)`; workgroup index assume `range(%sp_id, 0, 255)` | **consistent** — the swa config (`dim[3] = 32` × 32 keys) exactly tiles the 1,024-key window, and the combiner reads exactly the slots the producer wrote (`s_lo < s_eff`), so no read of an unwritten partial |
| 4 | prefill scratch sizing (looked like an OOB write) | `:51542-51558`: `// Decode split-K scratch (only sized for t < 64; 1 token dummy on prefill!)`, `%t_dec = scf.select %gemm, %c1, %t`, `%pm_bytes 24576`, `%po_bytes 3145728`, `%cmb_a`, `%cmb_ml` scaled by `%t_dec` | **not a bug** — on the prefill branch (`scf.if %gemm`) neither `@g_ink_attn_split_swa(_span)` nor `@g_ink_attn_combine_l1` is launched, so the 1-token dummy allocations are never indexed; the prefill branch launches the flash2 pair + `@g16_ink_attn_split_listed_swa[%fallback_count]` + `@g16_ink_attn_combine_listed[%fallback_count]`, whose grid and read-set are both driven by the same `%fallback_list`/`%fallback_count` (self-consistent protocol) |
| 5 | **drafter ring modulus** | `:41465/41477` `g_dsp_kv_store_swa`: `cWIN = 1024`, `rp = pos % 1024`; `:41973/41998/42042` `g_dsp_attn_split_swa`: `cWIN = 1024`, `far = anchor_pos > 1024`, `rp = kp % 1024` | **latent defect-class**: the `g_dsp_*` family uses a 1,024-entry ring while every `g_ink_*` kernel uses 1,040. Each family is internally consistent (its store and its reader agree), so this is a defect only if a plane is shared across families or if a 1,024-period ring is asked to hold a longer window. The family is dormant at `draft_depth 0`, so it cannot cause the observed fanout; it *is* a real thing to fix before the drafter is re-enabled (H7) |
| 6 | `@encode_state` record → row projection | `w10a-deploy/evidence/preflight-inputs/control.loom:2459-2487`: `%records = view<[%length]x4xi64>`, `%rows = view<[%capacity]x5xi64>`, copies record `[0]→row[0]` (read slot), `[1]→row[1]` (write slot), `[3]→row[3]` (position) and **never writes `row[2]` or `row[4]`** | confirms W7-D/M1's shape: the field the program reads as the KV-map base (`@g_kv_offset8` reads `rows[row,4]`) is *not* republished by the encode path — it comes from the seeded origins blob. Also confirms the inertness W16-B measured (the read/write-slot fork mechanism can only differ on a COW, which cap-0 forbids) |

---

## 6. Pre-registration (if this lane is asked to continue on a card)

**EXP-1 — the geometry separator (answers H1 vs H2).** Deck `rows=1, prefill_capacity 4096,
context_capacity ≥ 4096, draft_depth 0, cache disabled`. Rounds: 4 × depth 1,025 (cut with the probe
search, record achieved tokens) and 4 × depth 1,024. Predictions:
* H1 true, H2 incidental → 1,024 deterministic **and** 1,025 deterministic (single epoch).
* H2 true → 1,025 non-deterministic while 1,024 stays deterministic.
* Both true → any non-determinism at 1,024 (which would also falsify the "row budget = capacity/rows"
  model of W19-C).

**EXP-2 — the metric fix (answers H8 and sharpens everything else).** Same deck, `llm.logits` on
(`@g_logits_export`, program `:67697-67701`; the comment there states the opt-in costs nothing when
off: "folded away unless the card config sets llm.logits (default stages are identical without it)").
Hash the last-row logit vector per round instead of the 256-token text. If the logits are bit-identical
across rounds while the text varies, the compute is deterministic and the variance is pure
tie-breaking — which would retire a whole class of "find the race" lanes. If the logits take 2–3
distinct hashes, the fanout is genuine compute variance and the fingerprint families become a
tractable, countable object.

**EXP-3 — H5 in one command, no card.** Dump `@g_moe_bucket`'s `rowmap` and `pos` buffers twice inside
one process and diff. Two lines of output settle the "value-neutral" claim in the strong sense instead
of by argument.

---

## 7. Also observed (filed, not fixed)

`w21a-depth-bisect/records/w21a-depth-verdict-20261216.json` records achieved prompt lengths 510/1,026/
1,027/2,050/4,097/8,193 against targets 512/1,024/1,025/2,048/4,096/8,192. The two arms that the
pre-registration called a straddle of 1,024 are both 1,026 and 1,027. Filed as an investigation
(probe-search cut resolution) so the next plan sizes its cuts exactly and states achieved lengths as
part of the arm identity, rather than the target.

## Friction

* **Pre-registration vs achieved values.** The PLAN states the arms as exact depths; the record carries
  different achieved lengths, and the difference is what invalidated the 1,024/1,025 comparison. Plans
  that name a threshold should require the *achieved* token count in the arm identity (filed).
* **The round-level fingerprint metric throws away the useful half.** `distinct_fingerprints` over
  combined per-round files is what the table reports; the per-session repertoires (the actual
  determinism measurement, in `per_session_families`) are only in the JSON. The headline metric and the
  real measurement disagree in informativeness; the table should carry the per-session repertoires.
* **No card access in this lane** (by design), so §6 is a proposal rather than a result; nothing here
  was measured.
* Otherwise none: all files named in the task were present at the paths given, and `recall` recovered
  the earlier reads (lines 51542-51558, 21883-21929, 2459-2487) without re-deriving them.
