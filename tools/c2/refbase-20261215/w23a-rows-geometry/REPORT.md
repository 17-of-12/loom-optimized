# REPORT — Lane W23-A (implement-qwen4): determinism follow-ups — rows=2 boundary move + nsess axis

Date: 2026-12-17 (UTC 2026-12-17T00:05:42–00:12:16Z). Card: casper GPU 1 only; production
identity held throughout (`534f6e73…`, `7581042b…`, `7c5804bf…`/`4aa49897…`). Claims `tested`,
one window per arm; records + verdict JSON under `records/`. No git commit (lane dir untracked).

## Pre-registration

`PLAN.md` frozen before staging and before the first card round; only pre-file measurements are
the instrument facts in PLAN §2 (staged shas). Arms per task priority: **A1** rows=2 deck
(`18c0c02b…`, fields `rows 4→2`, `max_sessions 4→2`, diff-verified against the parsed live deck)
@ 2048 exact, N=6, nsess=2; **A2** same deck @ 2049 exact, N=6, nsess=2; **B1** production
rows=4 deck as-is @ 1025 exact, N=6, nsess=1; **B2** as-is @ 1025, N=4, nsess=2. Decision rules,
joint-read table, power notes, stop reasons: PLAN §3–§4. Exact-cut method unchanged from W22-A
(tokenizer `a45fdc4e…`, k = D−15, round-trip asserted; **method identity re-proved**: the
regenerated 1025 cuts are sha-identical to W22-A's pins `f76e7bf6…`/`1054c9b6…`, asserted in
`bin/w23a-cut.py`). Service receipts per distinct text: `/tokenize == D−15` and
`usage.prompt_tokens == D` (accept only `==`) — all exact; achieved `prompt_tokens == D` in all
22/22 round files, `cached_tokens == 0`, 256 tokens, T=0 seed 7, cold restart per round.

**Attempt 1 (invalid, recorded):** the first driver run had two defects — an argv-unpack
ValueError in `cut_verify` (all cut verifications failed, all arms skipped) and a skip-logged-but-
not-skipped fall-through that ran 5 unvalidated B1 rounds. Killed by PID mid-round; production
state checked (active, `7c5804bf…`) before kill; logs kept at `records/attempt-1-driver-defect/`;
its B1 round files excluded from every verdict. Attempt 2 (fixed driver, sha `20b9fd69…`):
22/22 rounds valid, 0 refusals, 387 s total.

## Arms results

| arm | deck | depth (achieved) | nsess | N | distinct FP | repertoire | pairwise | verdict |
|---|---|---|---|---|---|---|---|---|
| A1 | rows=2 (`18c0c02b`) | 2048 | 2 | 6 | **1** | [6] | 15/15 = 100% | **none-observed** |
| A2 | rows=2 (`18c0c02b`) | 2049 | 2 | 6 | **2** | [4,2] | 7/15 = 46.7% | **nondeterministic-observed** |
| B1 | rows=4 as-is | 1025 | 1 | 6 | **1** | [6] | 15/15 = 100% | **none-observed** |
| B2 | rows=4 as-is | 1025 | 2 | 4 | **1** | [4] | 6/6 = 100% | **none-observed** |

A2 fp families: `010c9fb2…` rounds {2,3,5,6}, `02486d15…` rounds {1,4}; **both sessions flip
together within every round** (round-level correlated deviation — same signature class as W22-A's
rows=4@1025). The rows=2 deck was **accepted** (registration ready + needle `17x23 → 391` on it;
program pins unchanged across the swap).

Cross-window forensics:
- **B1's text is byte-identical to the W22-A rows=1-deck deterministic 1025 text**
  (`4628e9541f1a61af9554…`, same cut, same seed, different deck) and appears nowhere in W22-A's
  rows=4@1025 repertoire — one active session computes identically on the rows=1 and rows=4 decks.
- **B2's two session texts equal W22-A's nsess=4@1025 majority-branch texts** (sess0
  `ad60636fee70…` = W22-A sess0 mult 5/6; sess1 `16c21b81a311…` = W22-A sess1 mult 5/6): with 2
  of 4 rows active, compute took the majority branch in all 4 observed rounds; the minority branch
  (W22-A's 1/6 deviations) did not appear.

## Interpretation

1. **The boundary moves with `rows` exactly as `token_capacity/rows`** (PLAN §4 A-rule:
   SUPPORTED). rows=4 → 1024/1025 (W22-A); rows=2 → **2048/2049** (this window). At 2048 the
   1024-token SWA window has long slid, so the A1/A2 split isolates the **per-epoch budget
   crossing** from window-slide — and W22-A already refuted window-slide alone (rows=1@1025 det)
   and single-row epoch-crossing alone (rows=1@4097 det) as sufficient.
2. **The defect needs all deck rows active** (B-rule): at the known-nondet depth 1025 on the
   rows=4 deck, nsess=1 (B1) and nsess=2 (B2) are deterministic while nsess=4 (W22-A) fans out.
   Idle rows suppress the defect; B1 shows single-session compute is untouched by the deck's rows
   field (text identical to the rows=1 deck), B2 shows it lands on the nsess=4 majority branch.
3. **Joint rule consistent with all 8 observations** (W22-A + W23-A): nondeterministic-observed
   iff `depth > token_capacity/rows` **and** `rows ≥ 2` **and** `nsess == rows`. rows=1@4097
   (all-active, budget crossed) stays deterministic ⇒ multi-row geometry required; rows=4 with
   nsess<4 (budget crossed, rows idle) deterministic ⇒ full row occupancy required. Untested
   corners (rows=2@nsess=1, rows=3, nsess=3@rows=4, rows>4): the rule is a **fit, not a theorem**.
4. Power caveat (pre-registered shape): A2 is a direct observation; the three none-observed arms
   borrow the W20-A repertoire (N=6 ≈ 99.997%, N=4 ≈ 99.85%), and A2's observed [4,2] shape
   (deviation in 2/6) implies a none-observed arm sharing that rate would have materially less
   power — in particular **B2 cannot exclude a low-rate deviation at nsess=2** (if the nsess=4
   1/6 rate held, P(0/4) ≈ 0.48); an N≈18 escalation would bound it.
5. Next separation (not run here): W21-B EXP-2 logit hashing (separate lane) to price where the
   2049/1025 perturbation enters; optionally rows=2@nsess=1 to complete the occupancy rule.

## Restore

Window 1: drop-in swapped to rows=2 and restored **byte-identical** (`7c5804bf…` re-checked) from
the sha-verified backup; live deck `7581042b…` never written (rows=2 deck left at its new path,
unreferenced, as evidence); program files never written (anti-tamper at install + mid-window).
Window 2: verify-only. End state: pinned `w20d-restore-verify.sh` (`b8a4e2a2…`, run from
`$STAGE/` — the W22-A path bug fixed) → **VERIFY_FAILS=0**: nine pins == production, ddir exactly
`10-variant.conf 20-stop-timeout.conf`, no stray `.new`, unit active, registration ready, needle
`391` (completion tokens=50 finish=stop); qwen35 inactive/disabled throughout; GPU-1 page faults
85 == W17-A baseline. Independent venus read-back (`records/venus-readback.txt`, separate ssh):
all nine shas == production, unit active, registration ready.

## Friction

**Unclear directions:** none — the task, PLAN and W22-A records named every path and pin.

**Surprising defaults:** (1) B1's text is *byte-identical* to the rows=1 deck's — stronger than
"none-observed": the deck's `rows` field has zero effect on single-session compute at 1025.
(2) The rows=2/max_sessions=2 deck was accepted without complaint (registration + needle), while
the serving contract documents `rows` only in the external model-documents page. (3) `ssh` hangs
until timeout behind a `nohup … &` child even with stdout/stderr redirected (rc=124 both launches)
— harmless (driver ran under `setsid`) but it cost two 25–60 s waits.

**Missing tooling:** (1) `scan_score.py` hard-codes the 4-session shape (known since W22-A); all
W23-A arms needed the generalized `w22a_fp_table.py`. (2) No deck-field validator before install —
field acceptance is only provable by serving; a rejection would have been a stop-and-restore.
(3) The W22-A driver template carried the verify-path bug *and* invited the two new defects this
lane hit (argv plumbing for a variable-length file list; a non-loop skip); drivers-as-templates
keep regenerating defects — a shared, selftested `cut_verify`/`run_block` library would stop that.

## Pre-existing findings (max 5)

1. Attempt-1 driver defects (unpack ValueError; skip fall-through) invalidated 5 production-deck
   B1 rounds that were excluded — `w22a-exact-bisect/bin/w22a-driver.sh` as kept is NOT safely
   reusable for nsess≠4 arms without the `20b9fd69…` fixes.
2. W22-A's verdict `next_separation_pre_registered_recommendation` (a) is now answered: rows=4
   @nsess=1 @1025 is deterministic; its (b) is now answered: rows=2 boundary is 2048/2049.
   Only (c) (W21-B EXP-2 logit hashing) remains open.
3. B2's majority-branch identity with W22-A's nsess=4 repertoire is a new forensic anchor: the
   minority branch is observable only at full row occupancy — a candidate discriminator for the
   mechanism (shared epoch-assembly state vs per-session noise).
4. `w6a_workload.py` runs sessions concurrently (threads); with `max_sessions=2` a 4-prompt file
   would have been a capacity test, not a determinism test — the nsess==deck cap coupling is
   implicit, not documented in the tool.
5. The rows=2 deck file remains on casper at
   `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w23a-rows2.json` (unreferenced,
   sha `18c0c02b…`), same treatment as W22-A's rows=1 deck — accumulating evidence files in a
   production-adjacent directory.
---

## Correction, 2026-12-17 (added by W26-C consolidation; the text above is unchanged)

Interpretation 1's mechanism ("The boundary moves with `rows` exactly as `token_capacity/rows`")
and Interpretation 3's joint rule (`depth > token_capacity/rows` AND `rows ≥ 2` AND
`nsess == rows`) are numerical fits that **survive**, but their per-row-cap reading is a
misreading of `packing.c:15`: `packing.c` contains no division by `row_count` (W24-B §1.2 — the
4096 budget is shared, span 0 filled first; the "1024/row" figure is W19-C's epoch framing
inherited through W22-A, corrected at source 2026-12-17). With nsess == rows — the only regime
the rule claims — "depth > 4096/rows" is arithmetically identical to "nsess·depth > 4096", an
epoch-budget overrun, which supplies the mechanism reading
(`tools/c2/refbase-20261215/w25a-alignment/records/w25a-alignment-verdict-20261217.json` sha
`f972d5983f1cb018af577001e3b49c802034aa7c267b49a3b29624293973f249`: `geometry_rule_W23A`
"SURVIVES all 15 data points … which supplies the mechanism reading"; refined rule
`H_overflow_continuation`: nondet iff nsess == rows ≥ 2 AND nsess·depth > 4096).

The alignment mechanism W24-B proposed next (§2 C1, `multiple_of(t,16)` on multi-span epochs) is
refuted, and with it any alignment reading of this lane's boundary: W25-A A4 (rows=4 depth 1028,
raw sum 4112) is nondeterministic with a 16-aligned primary epoch, while A1/A2 (non-16 raw sums
4092/4094, inside budget) are deterministic (same verdict record); and the submitted epoch token
count is the catalog capacity (power of two), never the raw row sum, so the nondeterministic
arms' primary epochs are 16-aligned by construction (W25-B §3-§4;
`tools/c2/refbase-20261215/w25b-c1-contract/records/w25b-contract-matrix-20261217.json` sha
`315d3ef651cb072c4dbbc4a86c994b4dc684803752571234be20b0d06296191b`).

W24-B's pre-existing finding 2 ("the joint rule is contradicted by W22-A's own arms": rows=1@1025,
rows=1@4097, rows=2@2048) is resolved by the refined rule: the two rows=1 arms fall outside its
scope (rows ≥ 2 required), and rows=2@2048 does not overrun the shared 4096 budget (2 × 2048 =
4096, no continuation epoch) — all three measured deterministic, as the refined rule predicts.

Unaffected: the B1/B2 forensic identities (B1 == the rows=1 deck's 1025 text; B2 == the nsess=4
majority-branch texts), the rows=2 boundary 2048/2049, the power caveats, and the restore
receipts.
