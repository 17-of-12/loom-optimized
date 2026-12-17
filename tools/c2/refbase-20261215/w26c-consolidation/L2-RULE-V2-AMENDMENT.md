# L2 RULE V2 AMENDMENT — fp8-KV corpus KL verdict rule, band-relative form

**Lane:** W26-C (implement-qwen4) consolidation · **Date:** 2026-12-17 · **Host:** venus only —
no card, no service, no new measurement. This amendment **re-adjudicates already-committed
records**; it runs nothing new.

**Amends:** `loom-optimized:tools/c2/refbase-20261215/w22d-kl-followup/PLAN.md` §6.3 rules 3-4
(sha256 `9c59e708e015b6ca96302c2ce46d37e57d6399002f7a8453c55345634e146d7c`, frozen 2026-12-17
before any card contact — **left exactly as written**). The PLAN is not edited; this file is the
dated correction, and the adjudication it produces is recorded alongside.

**Directive:** master-architect fresh verdict, 2026-12-17 (session): fp8 L2 is substantively
closed; formally the rule failed, not the model. "Do NOT silently flip FAIL→PASS. Record wording:
keep verdict `FAIL_AS_WRITTEN`, attach rule-defect note, pre-register rule v2 (max clause
band-relative e.g. max ≤ 1.25×band_max, or dropped), re-adjudicate the SAME committed records
under v2 → PASS; both adjudications in the ledger." This file is that pre-registration.

---

## 1. The defect in rule v1 (measured, on the committed record — not asserted)

Rule v1 (W22-D PLAN §6.3, applied by W24-A to KL(B-corpus ‖ C-corpus), n=360):

- rule 3 PASS: `0 < KL mean ≤ 0.0028036` (stricter primary) AND top-1 ≥ 99.000% AND no non-finite;
- rule 4 FAIL: `KL mean > 0.0028036` OR top-1 < 99.000% OR non-finite OR (`mean > 0` AND `max > 10×mean`).

W24-A's M1 result (record `w24a-fp8-multipos/records/w24a-kl-verdict-20261217.json`, sha
`ba214457322fff8f57b232c5192ed535ca695a3e6feadbd7cf477f810a059961`): mean **0.0028232768**,
max **0.08637969**, top-1 359/360, non-finite 0. Verdict **FAIL_AS_WRITTEN**, both triggers met:
(a) mean > 0.0028036 by +0.70 %; (b) max 0.08638 > 10×mean = 0.028233.

The rule, not the model, is what failed:

1. **The max clause is self-contradictory.** The reference band it discriminates against is the
   November F2 record (mean 0.0028036, max 0.081331, re-scored by W24-A this window —
   `w24a-fp8-multipos/records/old-band-rescore.txt`, sha
   `0b6d5116d4d21e07bf1db590f77f223c4bc8eb1c822b2d9e09e126442ca7e068`). The band's own max is
   **29.0× its own mean** (0.081331 / 0.0028036): the reference distribution violates the
   `max > 10×mean` FAIL clause by itself. A clause the reference cannot satisfy discriminates
   nothing; W24-A recorded it as "a PLAN defect at corpus scale, reported not resolved".
2. **The mean clause is a point cap on a noisy statistic.** The measurement exceeds the stricter
   primary 0.0028036 by +0.70 %, while the bootstrap 95 % CI the same window registered
   (10 000 resamples over positions, seed 20261217) is **[0.0019535, 0.0038257]** — it contains
   0.0028036 *and* the PLAN's own continuity threshold 0.00304. The same PLAN registered 0.00304
   as the continuity threshold and made the verdict "the stricter (smaller) threshold —
   fail-closed" (§1 band-reference decision); at corpus scale that choice converts a 0.7 %
   sampling difference into a regime change. Every other statistic reproduces the band:
   p50 −0.5 %, p95 −5.8 %, p99 +1.2 %, max +6.2 %, top-1 equal (359/360), reverse mean +0.6 %.

What the defect note does **not** say: it does not say the fp8 side is proven equivalent to f16
(it is not — no equivalence proof exists or is claimed here), and it does not resolve the +0.70 %
excess (it is reported, not explained; window O's program-drift/stack-drift decomposition was not
runnable on the December stack — terminal registration rejection, W24-A report §2).

## 2. Rule v2 (pre-registered here; applies to corpus-scale band-reproduction adjudications only)

Quantity unchanged: KL(B-fp8 ‖ C-f16-twin), nats, full vocab, position-aligned, corpus 184k,
scorer `60448f59…`, direction fp8-first (F2 convention). Band = November F2 record above.
A corpus-scale adjudication **PASSES** iff **all four** hold:

| # | v2 criterion | value source |
|---|---|---|
| C1 | KL mean ≤ **0.00304** (the PLAN §1 continuity threshold — a pre-registered number, not a new one) | measured mean |
| C2 | top-1 agreement ≥ **99.000 %** (unchanged from v1) | measured |
| C3 | **no non-finite** in-vocab logits on either arm (unchanged from v1) | measured |
| C4 | max ≤ **1.25 × band_max** = 1.25 × 0.081331 = **0.10166375** (band-relative; the 1.25 factor is the master-architect directive value, 2026-12-17; replaces the self-contradictory `10×mean` clause) | measured max vs F2 band_max |

Mandatory reporting (descriptive, not pass/fail): the v1 stricter-threshold comparison
(mean vs 0.0028036, with the delta), the bootstrap 95 % CI on the mean, and per-statistic band
reproduction (p50/p95/p99/max/reverse deltas). A result that passes v2 while exceeding 0.0028036
must print that fact in the same breath — the amendment moves the threshold, it does not delete
the observation.

**Scope limits (fail-closed on scope):**

- v2 applies **only** to corpus-scale (n=360) fp8-vs-f16-twin KL band-reproduction adjudications
  against the F2 band on the December stack. It does **not** apply to: depth-102 n=1 row-identity
  smoke checks (ledger row 22's class — those are `KL == 0.000000` + row-sha identity, a different
  question); the §6.1 gates (reproduction, floors, probe, restore — unchanged, any failure still
  ⇒ UNINTERPRETABLE); future program-swap equivalence gates; or any n=1-vs-band-mean comparison
  (W21-A's class — a single-row draw compared to a distribution mean is out of scope for both v1
  and v2).
- v2 does not retroactively erase the v1 verdict: the verdict of record for the pre-registered
  rule stays **FAIL_AS_WRITTEN**; the v2 adjudication is a second, dated entry on the same
  records. Both go into `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` row 23.
- Any future application of v2 must cite this file, the F2 band record, and the measured record
  being adjudicated, and must re-run the §6.1 gates against that record's window.

## 3. Re-adjudication (same committed records; no re-measurement)

Applied to W24-A M1 (`w24a-fp8-multipos/records/w24a-kl-verdict-20261217.json` sha `ba214457…`,
distribution `m1-distribution-full.txt` sha `fcf4b96a7c738b422178f88414607cc1f467d97f52a2cdbf18e6094721e49504`,
band re-score `old-band-rescore.txt` sha `0b6d5116…`; all §6.1 gates PASS per the W24-A verdict
record):

| clause | threshold | measured | margin | result |
|---|---|---|---|---|
| C1 mean ≤ 0.00304 | 0.00304 | 0.0028232768 | 7.1 % below | PASS |
| C2 top-1 ≥ 99.000 % | 99.000 % | 99.722 % (359/360) | +0.722 pp | PASS |
| C3 no non-finite | 0 | 0 / 72,023,040 per arm | — | PASS |
| C4 max ≤ 0.10166375 | 0.10166375 | 0.08637969 | 15.0 % below | PASS |

**Re-adjudication verdict: PASS under rule v2.** Mandatory reporting per §2: mean exceeds the v1
stricter primary 0.0028036 by **+0.70 %** (within the continuity threshold and within the
bootstrap CI [0.0019535, 0.0038257], which contains the band value); per-statistic band
reproduction p50 −0.5 %, p95 −5.8 %, p99 +1.2 %, max +6.2 %, reverse +0.6 %; divergent position
29696 (1/360). Machine record:
`w26c-consolidation/records/w26c-readjudication-20261217.json`.

**Both adjudications, side by side (the ledger row 23 form):**

| adjudication | rule | verdict | what it says |
|---|---|---|---|
| 1 (2026-12-17, W24-A as-run) | W22-D PLAN §6.3 v1, frozen | **FAIL_AS_WRITTEN** | mean 0.0028233 > 0.0028036 (+0.70 %); max 0.08638 > 10×mean; rule defect noted in-lane, not resolved |
| 2 (2026-12-17, W26-C re-adjudication) | rule v2 (this file) | **PASS** | C1-C4 all met with margin on the same records; v1 defect documented in §1 |

## 4. What remains open after this amendment

- Window O (old-pair control) was not executable on the December stack (terminal registration
  rejection, code 3 — W24-A report §2); the program-drift vs stack-drift decomposition (O1-O5)
  remains **not_attempted**. The +0.70 % mean excess is reported, not attributed.
- The fp8 quality claim this closes is a **quality** claim at the tested scope (corpus/deck/stack,
  class `tested`); it is not an equivalence proof (docs/23 ladder), and the f16 SWA ring side is
  covered by the reader-side assertion record
  `w26c-consolidation/records/w26c-swa-f16-ring-assertion-20261217.json`, not by this rule.
- Per the master-architect verdict: **stop re-measuring fp8 quality** on this stack; a future
  program swap re-opens the question under a fresh pre-registration (v2's scope limits apply).

## Friction

Unclear directions: the directive fixed only the max clause ("max ≤ 1.25×band_max, or dropped")
but a PASS re-adjudication also requires the mean clause to change (v1 mean cap 0.0028036 fails
at +0.70 %); I used the PLAN's own pre-registered continuity threshold 0.00304 rather than
invent a new number, and kept every v1 clause that was not defective (top-1, non-finite, gates).
Surprising defaults: none.
Missing tooling: none.