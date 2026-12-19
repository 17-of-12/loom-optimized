# kv6 comparator hardening — 6-bit L1 comparators (2026-12-19)

Hardens and re-verifies the NaN-blind 6-bit L1 comparators named by
`kv6-l1-audit-20261219` without altering any existing campaign. Read-only w.r.t.
every source campaign; all writes are inside `tools/c2/kv6-comparator-hardening-20261219/`.
No card, no strix/casper, no service, no commit. Pins: fixed program
`kv6-apu-port-fix-20261219/out/llm.int6g16.loom` sha `4dd2db5336557a10…` (re-hashed,
matches the task pin); chain-prefix program `87abb5f9c89bdc70…` (re-hashed).
Machine-readable: `records/{clean-arm-rerun,selftest,neg-controls-q1,neg-controls-direct,
neg-controls-ts2,scope-check,pins}.json`.

## 1. What was asked
Audit findings say 4 comparators are NaN-blind and the reader-l1 lineage has a wrong
`pl` tolerance and no negative control. Harden them in a new dir, keep tolerances
pre-registered (no weakening), re-run the affected clean arms + corruption controls
against the same fixture outputs, and say whether the original PASS records stand.

## 2. Exact NaN-blind list (verified, not assumed)
`records/sanity.json` live probes: rc=0 PASS on a NaN expected cell for **reader-l1
`compare_l1.py`, q1 `compare_q1.py`, span `compare.py`, dspfull `compare_dspfull.py`**.
The chain campaign's `work/compare_l1.py` is byte-identical to reader-l1's
(both sha `567ad7ce…`, re-hashed here), so it inherits the defect — 5 files, 4 distinct
comparators. All four hardened; `orig/` holds verbatim copies with `SHA256SUMS.orig`.

## 3. Fixes implemented (hardened/ ← orig/), with citations
| fix | file | original defect (path:line) | hardened behaviour |
|---|---|---|---|
| F1 NaN-blind | `compare_l1.py` | `compare_l1.py:77` `bad = delta > bound` | `bad = nonfinite \| (delta > bound)`, nonfinite over delta/ref/got (pattern `compare_direct.py:76`) |
| F2 wrong `pl` bound | `compare_l1.py` | `compare_l1.py:87` `tol(…,1e-3,0.0,1e-3)` = flat 2e-3 | documented `1e-3*max(1,\|ref\|)` (authority `kvint8-…/compare_l1.py:92-93`); **not relaxed** — tighter for \|ref\|<1, looser only for \|ref\|>2 |
| F12 poison-only guard | `compare_l1.py` | poison counts unwritten 0x5a5a5a5a only | explicit `nonfinite_cells` folded into PASS predicate |
| NaN-blind (q1) | `compare_q1.py` | `over = delta > tol`, no guard | nonfinite over kernel/oracle/delta; per-class `n_nonfinite` |
| F5 expected-side NaN (span) | `compare_span.py` | `compare.py:91` `np.isnan(got)` kernel-only | both sides fail-closed; kernel guard extended NaN→non-finite |
| F4 poison not gated (span) | `compare_span.py` | `compare.py:92` recorded, never `fail \|=|` | `fail \|= any(poison.values())` |
| F5 expected-side NaN (dspfull) | `compare_dspfull.py` | `compare_dspfull.py:67` kernel-only count | expected side counted + gated |
| F3 rc-only neg drivers | `neg_controls_{q1,direct,ts2}.py` | `neg_controls_q1.py:103`, `neg_controls_direct.py:113` `failed = rc != 0`; `neg_controls_ts2.py:67` `verdict = "FAIL" if r.returncode != 0` | require `rc==1` **and** JSON **and** `n_over>0` (pattern `listed/neg_controls.sh:34-36`); crash case must classify BROKEN |

Tolerances are unchanged everywhere except F2, which restores the *documented* form the
records already quote (`l1-reader-split-6bit.json:tolerances.pl` = `1e-3*max(1,|ref|)`);
no threshold was raised to make anything pass.

## 4. Re-run — clean arms (same fixture outputs, staged copies; sources read-only)
`hardened/rerun_clean_arms.py` → `records/clean-arm-rerun.json`. Original comparator
re-run reproduces each record; hardened comparator re-run on the same bytes:

| arm | record verdict | orig rc/verdict | hardened rc/verdict | F2 pl flips |
|---|---|---|---|---|
| reader-l1 r1 (format) | PASS | 0 PASS | 0 PASS | 0 / 1152 cells |
| chain C1_5A / C1_A5 | PASS | 0 PASS | 0 PASS | 0 / 48 |
| chain C2_5A / C2_A5 | PASS | 0 PASS | 0 PASS | 0 / 1920 |
| q1 base/sensK/sensV/sensF/short | PASS | 0 PASS | 0 PASS | n/a |
| span span_r1 / swa_span_r1 | PASS | 0 PASS | 0 PASS | n/a |
| dspfull r1 | PASS | 0 PASS | 0 PASS | n/a |
| reader-l1 r1 kernel-model (RETRACTED, not a check) | FAIL by design | 1 FAIL (149641 over) | 1 FAIL (149642 over) | 1 / 1152 |

**Zero clean-arm verdict changes. Zero F2 tolerance flips on any clean arm.** The single
flip is on the retracted kernel-model artifact, which FAILs under both bounds.

## 5. Discrimination self-test (the check that never existed)
`hardened/selftest_discrimination.py` → `records/selftest.json`. One corrupted cell per
case; hardened must FAIL, clean must PASS. **20/20 ok.**

| comparator | clean | expected NaN | expected +Inf | expected offset | kernel NaN |
|---|---|---|---|---|---|
| l1 (reader-l1/chain) | 0 PASS | orig 0 → **hard 1** | orig 0 → **hard 1** | 1 → 1 | orig 0 → **hard 1** |
| q1 | 0 PASS | orig 0 → **hard 1** | 1 → 1 | 1 → 1 | orig 0 → **hard 1** |
| span | 0 PASS | orig 0 → **hard 1** | orig 0 → **hard 1** | 1 → 1 | 1 → 1 |
| dspfull | 0 PASS | orig 0 → **hard 1** | orig 0 → **hard 1** | 1 → 1 | 1 → 1 |

New measurement beyond the audit: the original blindness is **not NaN-specific** — where
the bound is proportional to |ref| (l1/span/dspfull), `+Inf` gives `bound=Inf` and
`Inf > Inf` is False, so those originals are blind to +Inf expectations too (rc=0 here).
q1's flat 1e-3 pm bound catches it. The hardened guard is uniform over all non-finite
values on both sides. (span/dspfull kernel-NaN: original FAILs via its kernel guard with
n_over=0; hardened FAILs with n_over=1 — same verdict, counted evidence.)

## 6. Corruption controls re-run (F3), same fixtures, hardened drivers
`records/neg-controls-{q1,direct,ts2}.json`. Every control `rc=1` **and** `n_over>0`:
q1 6/6 (n_over 81802–102960), direct 6/6 (846–6144), ts2 6/6 (48111–297762). Each
driver's deliberate crash case (missing expected file) returns rc=1 but **no JSON/n_over**
and is classified **BROKEN** — the old `rc!=0` logic would have scored it as a passing
control. The F3 defect was latent, not realised: the original artifacts already carried
`n_over>0`, so no published control verdict was vacuous.

## 7. Scope — no writes outside this campaign
`records/scope-check.json`: every original comparator/driver re-hashes to its campaign
value; **0 files newer than campaign start inside any of the 11 source campaigns**. The
200 files newer on the tree live entirely in `kv6-final-candidate`, `kv6-l2-box-extension`
and `kv6-reader-q2q4-oracle` — campaigns this task never opened (concurrent lanes).

## 8. Conclusion
**The original PASS records stand.** After fixing the NaN guards, the expected-side
guards, the poison gate and the `pl` tolerance to the documented form, every clean arm
still PASSes on the same bytes, the corruption controls still fail-as-designed with value
evidence, and the hardened comparators now fail on a single corrupted cell. Claim:
**tested** (L1 emulator outputs, gfx1151 fixture, scope = the arms above; artifact shas in
`records/pins.json`). No equivalence beyond L1 is claimed; F6 (q2/q4 numeric oracle) and
F9 (`g_dsp_attn_split_full_v2` L1) remain open and are **not** addressed here.

## 9. Could not determine
- Whether the flat-2e-3 `pl` code ever masked a real violation on an *earlier* fixture —
  the current clean arms have max pl delta 9.5e-7 (reader-l1; chain arms ≤ 1.5e-6), far
  below both bounds (floor 1e-3), so the question is moot for these artifacts (F2 flip
  count 0 answers it for today's data).
- F6/F9 correctness gaps (out of scope for this hardening task).

## Friction
Unclear directions: "4 comparators" vs the audit's 4-blind + 1 byte-identical chain copy —
I hardened all 5 files and said so (§2) rather than picking a count.
Surprising defaults: the original blindness extends to `+Inf` on bound∝|ref| comparators,
not just NaN; measured, not assumed (§5).
Missing tooling: none — the audit's suggested 20-line fail-closed selftest is exactly what
§5 adds; I built it here instead of patching the audit tree.

## Pre-existing findings
1. `compare_listed.py`/`compare_partial.py`/`compare_direct.py`/`compare_ts2.py` already
   guard non-finite — the four hardened files were the stragglers; a shared comparator
   library would prevent the next copy from regressing.
2. F6 (q2/q4 no numeric oracle) and F9 (`_v2` launched, unL1'd) untouched — still open.
3. `kv6-reader-l1` has no negative-control fixture of its own; this campaign ports the
   control *logic* but the reader-l1 arm itself still has no in-campaign control.

## 10. Adopted in place (2026-12-19 housekeeping sweep)
The hardened comparators were copied over the source campaign comparators after the
clean-arm re-run showed zero verdict changes and the 20/20 discrimination self-test passed:
`kv6-reader-l1-20261219/compare_l1.py`, `kv6-reader-q1-20261219/compare_q1.py`,
`kv6-reader-span-20261219/compare.py`, `kv6-reader-dspfull-20261219/compare_dspfull.py`, and the
two byte-identical chain copies `kv6-chain-writer-reader-20261219/work/compare_l1.py` and
`kv6-chain-writer-q1-20261219/work/compare_q1.py`. Canonical originals remain under `orig/`
with `SHA256SUMS.orig`; the hardened files are the tracked source in `hardened/`.

This closes the adoption half of `lean-kernel:docs/50` row 468; the int8 `compare_q1.py`
tolerance-design item (row 449) remains open.
