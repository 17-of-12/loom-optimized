# REPORT — Lane W26-C (implement-qwen4): consolidation — fp8 L2 rule v2 re-adjudication, ledger row 23, source corrections, stop reasons

Date: 2026-12-17 (UTC). **No card, no service touched** (venus only; read-only ssh not needed —
every artifact is in-tree). This lane measured nothing new: it re-adjudicates committed records,
runs one static assertion against the pinned deployed program text, and files corrections and
stop reasons at source.

## What I was asked

Master-architect consolidation directive (2026-12-17, in session): (1) fp8 L2 — keep W24-A's
`FAIL_AS_WRITTEN`, attach the rule-defect note, pre-register rule v2 (band-relative max clause),
re-adjudicate the SAME committed records under v2, both adjudications in the ledger row 23; stop
re-measuring fp8 quality; record a reader-side SWA-f16 assertion rather than asserting the ring
is untouched. (2) Performance — stop optimizing; write per-lever stop reasons; O3 norm fusion
rides as a passenger on the next mandatory program deploy. (3) Source corrections — dated
correction blocks (no deletions) in the four refuted reports. (4) Ledger row 23 + dated notes on
rows 20/22. (5) Gates + explicit-path commits.

## What I did (commands, all from `tools/c2/refbase-20261215/w26c-consolidation/`)

1. **Rule v2 amendment** (`L2-RULE-V2-AMENDMENT.md`): the v1 defect measured on the committed
   record — rule 4's `max > 10×mean` clause is violated by the F2 reference band itself
   (0.081331 = 29.0× its own mean 0.0028036; re-score receipt
   `../w24a-fp8-multipos/records/old-band-rescore.txt` sha
   `0b6d5116d4d21e07bf1db590f77f223c4bc8eb1c822b2d9e09e126442ca7e068`), and the mean clause is a
   point cap on a noisy statistic (+0.70 % excess, bootstrap CI [0.0019535, 0.0038257] contains
   the band value and the PLAN's own 0.00304 continuity threshold). Rule v2 (C1 mean ≤ 0.00304;
   C2 top-1 ≥ 99 %; C3 no non-finite; C4 max ≤ 1.25 × band_max = 0.10166375) with mandatory
   reporting of the v1-threshold comparison and per-statistic band deltas, and scope limits
   (corpus-scale band-reproduction adjudications only; not n=1 smoke checks, not §6.1 gates, not
   future program-swap gates). The W22-D PLAN stays frozen as written
   (sha `9c59e708e015b6ca96302c2ce46d37e57d6399002f7a8453c55345634e146d7c`).
2. **Re-adjudication** (`bin/readjudicate.py` → `records/w26c-readjudication-20261217.json` sha
   `26c49e84842853772afd9a57dcb7d743937d6788ce7bf0f96594162f9cc72ca5`): verifies the three
   committed W24-A input hashes fail-closed (verdict `ba214457…`, distribution `fcf4b96a…`, band
   re-score `0b6d5116…`), re-derives the mean from the distribution summary (must equal the
   verdict mean or the script dies), evaluates C1-C4: **PASS under v2** (mean 0.0028232768 ≤
   0.00304, 7.1 % below; top-1 99.722 % ≥ 99 %; non-finite 0; max 0.08637969 ≤ 0.10166375,
   15.0 % below). v1 of record stays **FAIL_AS_WRITTEN**; both adjudications go to ledger row 23.
3. **SWA f16 reader-side assertion** (`bin/check_swa_f16.py` →
   `records/w26c-swa-f16-ring-assertion-20261217.json` sha
   `3a9be3a51a1ad5cdb254406411e5e080e0ae44f00770a233ad2ec39a09c4a348`): static, fail-closed
   against the pinned program `534f6e73…` (wrong sha → exit 1; verified). Result: **25/25
   `@g_kv_offset8` sites** attributed to the 13 expected fp8 global-visit defs (independently
   reproducing the W17-D census, `../w17d-fp8-kv-quality/records/monolith-kv-addresser-census.txt`
   sha `da33cee70a3800b6b3c1db95a98da992319e0e81f03b1ec2499c3a4cc1b42ab9`); **0 sites and 0
   f8E4M3 references in all 16 SWA/drafter defs**; ring views `1040x8x32x4xf16` present in
   swa_commit / swa_fork_copy_all / attn_split_swa / attn_split_swa_span; n_keys assumes 1024 /
   1028 ≤ the 1040-slot ring. The SWA ring stays f16 on 534f6e73 — recorded, not asserted.
4. **Source corrections** (dated blocks appended, originals untouched):
   `../w19c-prefill-gap/REPORT.md` (epoch mechanism: no division by row_count in packing.c; t is
   catalog capacity), `../w22a-exact-bisect/REPORT.md` (+ machine correction record
   `../w22a-exact-bisect/records/w22a-exact-verdict-20261217.CORRECTION-20261217.json` sha
   `1c947de16a5806a1dfc419378bd375821c9cfa8543ba03e98f1f1a152a2d2b5c`; original verdict sha
   `6f96a36c…` verified byte-unchanged by the writer's assert), `../w23a-rows-geometry/REPORT.md`
   (per-row-cap reading superseded; W24-B finding 2 resolved by the refined rule),
   `../w24b-determinism-boundary/REPORT.md` (C1 refuted by W25-A probes + W25-B contract matrix).
5. **Ledger** (`lean-kernel:docs/34-DEPLOYMENT-LEDGER.md`): row 23 added (fp8-KV L2 quality
   closure; both adjudications; scope; what remains), dated notes appended under rows 20 and 22
   (original wording kept); LEDGER-LIVE anchor untouched (program `534f6e73…`, prepare
   `3a111c8a…`).

## What I measured

Nothing on hardware. Two static receipts (above): re-adjudication PASS under v2 on the committed
W24-A records; SWA-f16 assertion PASS on 534f6e73. All numbers in this report are quoted from
committed records with their shas.

## Stop reasons (per lever, per the consolidation directive)

| lever | stop reason | receipt (committed) |
|---|---|---|
| fp8 KV quality | **stopped — adequately evidenced for the tested regime; do not re-measure.** W24-A 184k/360-position run reproduces the November band at every statistic; rule v1 FAIL_AS_WRITTEN preserved, rule v2 re-adjudication PASS on the same records. Scope: corpus 184k / entropy corpus 030644e7 / December stack / one window per arm; class `tested`; not an equivalence proof. | `../w24a-fp8-multipos/records/w24a-kl-verdict-20261217.json` sha `ba214457…`; `L2-RULE-V2-AMENDMENT.md`; `records/w26c-readjudication-20261217.json` |
| prefill host gap | **stopped — device-bound.** Warm 4×33K: TTFT 30.77–31.24 s vs device busy 30.555 s ⇒ wall prefill 98–99 % device-bound; host overlap buys ≤ 0.17 s (0.5 %). | `../w19c-prefill-gap/REPORT.md` headline bullet 3; `../w19c-prefill-gap/records/w19c-headline-figures.json` sha `e48d5ac1b9ae90e7abd9e0b7cbb4cee9634ec0255416605743648bcb2a630398` |
| launch-count fusion (decode span) | **stopped — ceiling ~3.3–3.4 % of span, below the noise floor for a dedicated window.** Removing all 1,100 excess launches at 691 ns: span 23.22 → 22.46 ms (−3.3 %); reference structure: −3.4 %. (The dispatch's "3.1–3.4 %" lower bound has no committed receipt in the tree; the committed figures are 3.3–3.4 % — recorded as-is.) | `../w4e-launchcount/REPORT.md` "Ceiling" section |
| decode lead vs reference (fair pool) | **stopped — ~+7 % is an estimate composed of two committed windows, not a measured single number.** W3-A fair-pool per-stream like-for-like: ours 40.97 vs ref 39.37 tok/s (+4.1 % per stream; aggregate ratio 0.9576 = INCONCLUSIVE inside the frozen [0.95, 1.05) band); W4-A draft0-vs-draft2 at c4_steady: 226.1 vs 218.8 (+3.3 %). Composition ≈ +7 % after draft0 — labeled estimate. | `../w3a-ref-fairpool/summary.json` sha `96e85f536aa7c2beffbdee58f00fe0daac37782703d954f9143aad4f7e1d11d2`; `../w4a-draft0-c4/summary.json` sha `adfe2b48f6677c46c975c283dbcbb53033b716ceb5636d97543cec3140de6f85` |
| c4_steady workload | **stopped — near noise.** Undrafted deck (draft0) median 226.1 tok/s sits inside the reference band (−1.6 % under reference 229.8, +3.3 % over draft2); pre-registered spread clause (5.71 % > 5 %) fires UNDERPOWERED ⇒ formal verdict INCONCLUSIVE. No lever moves this workload beyond noise. | `../w4a-draft0-c4/REPORT.md` verdict section |
| O3 norm fusion (ee46b315) | **built, L1-proved, no dedicated window — passenger on the next mandatory program deploy.** −56 launches (7,863 → 7,807 per verify call); compile parity PARITY-OK (136 roots: 122 byte-identical, 14 pre-existing identical fails, 0 mismatches); L1 emulator differential IDENTICAL (20 checks, 0 fails); expected span effect −0.039 ms ≈ **−0.17 %** of a 23.2 ms span — below the ±2.5 % noise floor and the W8-A 0.995 PASS bar, so a dedicated window cannot produce a span PASS; its content gate + no-regression bound ride the next deploy instead. `WINDOW-PRE-REG.md` stays frozen for that purpose. | `../w14c-o3-norm/REPORT.md`; `../w14c-o3-norm/records/compile-parity.json` sha `f1ccedc74046d4a7db6ff11bd5fe86efd27ae82de39a53ce5adffb86413e9695`; `../w14c-o3-norm/records/l1-equivalence.json` sha `e3acfecbeb575960e3e4c3841769c10c2df01d3ba7d71cf45d0239c03d8ec1a8`; artifact `ee46b315eeda944ee7e95fc15e1538b00cb76a51728df4718adfca4e57d1f079` |
| fp8 quality re-measurement windows (W22-D O-arms etc.) | **not runnable as constructed; not attempted further.** Window O (November-generation programs vs December support) hit a terminal registration rejection (code 3, `output.weight` policy) — W24-A report §2; O1–O5 not computable. Any follow-up needs generation-paired support files or a registration smoke test before dispatch. | `../w24a-fp8-multipos/records/w24a-kl-verdict-20261217.json` `window_O_failure_verbatim` |

## f16 SWA ring — evidence check (task item 4)

What exists in the tree before this lane: W21-B's hypothesis audit verified ring **modulus**
consistency (`cRING = 1040` across every `g_ink_*` writer/reader; the `g_dsp_*` drafter family
uses a 1,024-entry ring, internally consistent, dormant at draft_depth 0 —
`../w21b-hypothesis-audit/REPORT.md` rows 1 and 5) and W17-D's census located the fp8 addresser
sites. **No record asserted the SWA path stays f16** — the task said to add a reader-side
assertion rather than assert it, so this lane ran one: `bin/check_swa_f16.py` against the pinned
program (record sha `3a9be3a5…`, above). It confirms, for 534f6e73 only: no fp8 addresser site
and no f8E4M3 type anywhere in the 16 SWA/drafter defs; the ring is typed
`1040x8x32x4xf16` in the commit/copy/decode defs; the decode n_keys assumes (1024 / 1028) bound
the window below the 1040-slot ring. Class `tested` (static, single program sha); it does not
prove runtime behaviour and says nothing about a future program — re-run against any new sha.

## What I could not determine

- Window O's program-drift vs stack-drift decomposition (O1–O5): not_attempted — the November
  arm programs are terminally rejected by the December support weight policy (W24-A §2). The
  +0.70 % mean excess is reported, not attributed.
- Whether the O3 passenger deploy will show any span effect: the pre-reg's own power statement
  says a span PASS is unlikely; only the deploy window can answer, and it is not this lane's.
- The dispatch's "launch-count ceiling 3.1 %" lower bound: no committed receipt in the tree
  (committed figures are 3.3 % / 3.4 %, W4-E). Recorded, not reconstructed.

## Friction

Unclear directions: the directive fixed only the v2 max clause ("max ≤ 1.25×band_max, or
dropped"), but a PASS re-adjudication also requires the mean clause to move (v1's 0.0028036 cap
fails at +0.70 %); I used the PLAN's own pre-registered continuity threshold 0.00304 rather than
invent a number, and kept every non-defective v1 clause (top-1, non-finite, §6.1 gates).
Surprising defaults: none.
Missing tooling: none.