# SCORE — docs/WALL-TIME-MODEL-20261211.md scored against the tree, 2026-12-11 (L4 enforcement lane)

Every row: the model's falsifiable claim, what the committed record shows, and the verdict in the
campaign vocabulary (`proved_symbolic` / `proved_concrete` / `tested` / `refuted` / `unsupported`
/ `timeout` / `not_attempted`, here compressed to HELD / REFUTED / UNTESTED). Numbers recompute
from the cited records via `lever_axis.py` and `unknowns_check.py` in this directory.

| # | model claim (where) | prediction | what happened (record) | verdict |
|---|---|---|---|---|
| 1 | §6 C1 numeric prediction | median(d)/median(A) = +0.4 %, interval −0.7 % … +1.6 %, ~9/16 pairs positive, P(PASS) ≈ 0.15, predicted verdict FAIL | window ran 2026-12-11 22:30:20Z→23:04:39Z; arm A 16/16 valid, median 143.801 ms/tok, mad_ratio 0.00328 (`apu-c1-20261211/work/results-window/bar-decision.json`); arm B never served — serve rc=4, completion probe RemoteDisconnected, journal `DATA_LOSS(15) gpu.event_wait`, amdgpu coredump, `GPU reset(11) succeeded`, device wedged; gate FAIL (G1/G2/G4 FAIL, G3 PASS) = the plan's DEPLOY-FAILED case; zero B rounds exist | **UNTESTED** — the numeric prediction was never tested; the gate's FAIL is a deploy failure, not a measurement of d. Not a hit. |
| 2 | §4 rank 5: instructions are a guard, never a target; priced once (E45, gfx1201), never on gfx1151 | instruction-axis levers on gfx1151 return null | GGM −18.074 % → −0.03 % pooled (`instr-mix.json`, `RESULT.md`); lds lane all four shapes INCONCLUSIVE within ±0.63 % (`apu-ggu-lds-20261209/REPORT.md`); M16 ×0.74 → gu +0.26 %/−0.48 % vs ×0.79, NEUTRAL (`results.json`); LCP −23.95 % → −0.43 % INCONCLUSIVE (`jobB-card-window.json`); SPL axis 0 → 0 (`emulator-table.json`) | **HELD** — 4/4 gfx1151 closures null; the retired 0.185× factor would have priced −3.3 % against −0.03 % measured |
| 3 | §4 rank 1: bytes + the serving tier predict; the two wins moved bytes | byte levers win | S52: 3 duplicate KV fetches → 1, decode 4×192K 189.294 → 143.398 ms/tok (−24.2 %), 16/16, p = 1.5e-5, shipped (`apu-spanl1-lds-20261203/REPORT.md`, `data/bar-decision.json`); S53: weight family 492,106,752 → 259,275,168 B, composite ×1.2797, SHIP (`apu-rebase-batch-20261206/REPORT.md`) | **HELD** |
| 4 | §4 rank 2: the device time of the kernel you touch is the ceiling on any win | the touched kernel's own time bounds the wall | M16 gu (63.0–63.2 % of chain time) moved +0.26 % (t64 mean) / −0.48 % (t256 mean) against a ×0.79 work cut (`results.json:slots[].per_kernel.gu`) | **HELD** |
| 5 | §4 rank 3: occupancy capped in effect (LCP 37 %→75 % bought −0.43 %); C1 to test the residency route | occupancy doubling ≈ null; C1's 10→16 subgroups/SIMD is the live test | LCP cap datum holds (`jobB-card-window.json`); C1's residency route never measured — arm B wedged the iGPU (row 1) | **HELD (cap) / UNTESTED (C1 route)** |
| 6 | §4 rank 4: dispatches priced and bounded, ≈6.8 ms/step @1K (11 %), ≈1.7 ms @10K (5 %) | a dispatch removal is worth up to the bound | LCP removed 1 of 3 dispatches (`census.json:launches` 3→2); none of it appeared (−0.43 % total, INCONCLUSIVE); no closure has ever measured a dispatch removal in isolation; the bound was never exceeded | **HELD as a bound; the price is UNTESTED** |
| 7 | §4 rank 6: emulator tick span refuted as a cost measure | ticks do not price wall | LCP ERRATUM §3: base reports 1 tick for 2,672–5.4M instructions, par holds 4,097 while instructions grow 64×; SPL: dead workgroup 3.28 ticks @ctx256, 25.0 @ctx1024 vs 2,049 for a live one (`tick-span.json`, recomputed by `lever_axis.py`) | **HELD** |
| 8 | §4 rank 7: L2 hit rate — no usable instrument, one datum, negative | the cache path is unpriced | `HANDOFF-CURRENT.md:36`: `profile.c:633 UNIMPLEMENTED; unsupported GPU profiling data families 0x400`; NTH −5.783 % wrong direction (`verdict.json`) | **HELD** |
| 9 | §1/§3 E45 condition: instructions are priced only when the kernel runs at its deliverable rate | E45's closed form must close | 541 → 621 GB/s (84 % → 97 % of the 640 GB/s peak); −12.9 % identity cell (2.79 → 2.43 ms); 1.508 GB × (1/541 − 1/621) GB⁻¹ = 0.359 ms = the measured 0.36 ms delta (inkling RESULTS.md §45; peak at `docs/DECODE-ATTN-BOTTLENECK.md:58`) | **HELD** |
| 10 | §2 title claim: −18 % instructions bought −0.03 %; +29.7 % instructions bought −24.2 % | the axis moved opposite to the wall in both directions | GGM 14,459,072 → 11,845,696 dispatched (−18.074 %) vs −0.03 % wall; S52 descriptors 1,068 → 1,385 (+29.68 %) vs 189.294 → 143.398 ms/tok (−24.17 % gate statistic) | **HELD** |
| 11 | §3 NTH: a pure cache-path change moved the wall ~190× further than the −18 % instruction cut | 5.783 / 0.03 ≈ 190 | 5.783 / 0.03 = 192.8× (`verdict.json` pooled gain vs GGM pooled median) | **HELD** (arithmetic) |
| 12 | §6 falsifier: a PASS with ≥13/16 would falsify §4's ordering and oblige a qN-only attribution arm | the falsifier is armed | no PASS exists — zero B rounds (row 1) | **UNTESTED** (falsifier did not fire) |
| 13 | §8: "let tonight's C1 window settle whether the 10 → 16 subgroups/SIMD route is worth anything on its own" | the window settles the residency route | the window closed DEPLOY-FAILED before arm B served; the route is unsettled | **REFUTED** as a forward-looking claim — the window settled nothing; the Status section of the model doc corrects the sentence |
| 14 | §5 lever #1 / Status "The new prediction": LDS staging of split_swa + sconv1_swa_kv_prep | point −3.1 % at 127K-class, interval [−5.7 %, −1.1 %] at the pre-registered shape; F1 (|Δ| ≤ 1 % ⇒ lever #1 has no measured support left and ranks below fusion) and F3 (outside interval ⇒ falsified) pre-committed | 2026-12-12 window at the pre-registered 127K-class shape: 16/16 pairs, **−0.27 %** (improvement_pct −0.2705, median ratio 1.0027 vs bar 0.975, arm A 100.930 vs arm B 101.203 ms/tok, 0 suspects). The axis moved on its own priced quantity: deep-shape loop global loads 155,136 → 56,832 (−63.37 %, bit-identical to the 8-page variant's cut), wave-instructions +1.9 %, L1 byte-identical at near and deep, launch ABI unchanged, residency kept at 16 (the 8-page 36,864 B build the prediction inherited took residency 16 → 3 and was re-budgeted to 1 page, `f38d9917…`). **F1 FIRED, F3 FIRED**; F2 (per-kernel device time) not collected by the driver | **REFUTED** (with the number, at the pre-registered shape; the interval that misses stays a miss) |
| 15 | implicit window premise (item 8 concedes): L1-EXACT + 0 compile errors ⇒ the arm loads | a clean program is deployable | two of the last three treatment arms died at load time, after L1 and compile passed: C1 v1 `bbdd8e01` (all 80 call sites in the old launch-ABI order → 200 ABI_DRIFT findings → OOB first completion, `DATA_LOSS(15)`, iGPU wedge) and C2 v1 `b3690433` (0 compile errors, 948 kernels, then registration code 12 "not representable in a portable command schedule", rc 4 after 921.7 s). Instrument now standard: the probe-only rehearsal (C2 v2: ready in 12 s, completion probe 391; SWA1P arm B: ready) | **REFUTED** — loadability is the axis the model does not price; unknown item 9 |
| 16 | the C2 fusion window (PREREG-v2; arm B `3e9165f7`) | census price of a dispatch removal (≈5–11 %); gate: no-regression (median ratio ≤ 1.0) | v1 died at load; v2 loaded and was rehearsed; the 16-pair window is pre-registered and not yet measured | **UNTESTED** — a census bound, not a measurement; the fusion lever is now the rank-1 kernel lever (row 14) |

## The C1 row, stated plainly

The model was written before the window ran and predicted FAIL with a number (+0.4 %). The window
ran, arm A completed, and arm B never served: the variant program `bbdd8e01a197…` — L1 EXACT at
12/12 shapes, 0 compile errors — wedged the iGPU on serve (`DATA_LOSS(15)` at `gpu.event_wait`,
amdgpu coredump, GPU reset, device wedged but recovered). The gate returned FAIL, which is the
plan's DEPLOY-FAILED case, not a measurement of `median(d)/median(A)`. **The numeric prediction is
UNTESTED. It stays untested; no one may quote the gate's FAIL as a confirmation of +0.4 %.**

## What the scripts caught

* `lever_axis.py` over the seven lanes: GGM, M16 and LCP each quote an instruction delta as
  a wall prediction with no E45 statement → wall prediction REFUSED, expected null, observed null —
  the four nulls (with SPL's axis-moved-0) would all have been flagged before the card window was
  bought. NTH is flagged as the axis the model does not price (rank 7): it moved the wall −5.78 %
  in the wrong direction with no instrument that could have seen it coming. As of 2026-12-12 two
  more lanes join: **SWA1P** — the measured rank-1 prediction, flagged **PREDICTION REFUTED**
  (observed −0.2705 % outside the pre-committed [−5.7 %, −1.1 %] interval; F1 + F3 fired as
  pre-registered) — and **C2V2** — the load-gated fusion window, flagged on **loadability**,
  the axis the model does not price (v1 died at registration with code 12; v2 passed the
  probe-only rehearsal; the 16-pair window is pending). All seven verify against their records;
  all seven flag.
* `unknowns_check.py`: all nine unknowns items accurate against the tree (1–7 as before; 8 the
  C1 arm-B wedge, root cause since named — the launch-ABI drift of `apu-swastage-20261211` job 1,
  the repaired arm `e47eac5e` staged and pre-registered but not yet windowed; 9 loadability, with
  its instrument and change classes). Two completeness legs, both green: the C1 DEPLOY-FAILED
  outcome and the SWA1P REFUTED outcome are both absorbed in the model doc's Status section.

## The new prediction (LDS staging, §5 lever #1)

From the model's own arithmetic (record `lds-staging-prediction-20261211.json`, every input cited):

* **Point: −3.1 % wall at 127K-class decode; −1.3 % at 192K-class decode** (the S52 window shape).
* **Interval: −1.1 % to −5.7 %** across the two anchor shapes (lower = 192K slow arm, split_swa
  only; upper = 127K fast arm, both kernels fully cut).
* **Bar consequence:** at the 2.5 % bar every shipped window uses, a 192K-shape window does not
  pass on this arithmetic (max −2.16 %); a 127K-shape window passes only with the fast wall arm
  and the full V2-class cut. The bench lane should measure at 127K-class shapes or pre-register a
  lower bar, or the lever reads as a null at 192K by arithmetic alone.
* **Falsifiers:** F1 |Δ| ≤ 1 % at either shape → transfer failed, lever #1 ranks below fusion;
  F2 split_swa device time moves < −20 % while wall moves ≥2.5 % → bytes-tier mechanism did not
  fire, predictor 1 needs the E45 precondition for staging too; F3 paired median outside
  [−5.7 %, −1.1 %] → the arithmetic is wrong; F4 staging below the bar while fusion lands at its
  census-priced bound → ranks 1 and 4 invert.
### Verdict (2026-12-12): REFUTED, with the number

Row 14. The bench lane ran the pre-registered 127K-class shape and measured **−0.27 %**
(16/16 pairs, ratio 1.0027, bar 0.975) against the point −3.1 % / interval [−5.7 %, −1.1 %].
Both pre-committed falsifiers fired (F1: |Δ| = 0.27 % ≤ 1 %; F3: −0.27 % outside the
interval). F2 (per-kernel device time) was not collected by the driver; the attribution of
the null stays open. Consequences are the pre-committed ones: the re-rank 2–5 in the model
doc's Status section (the new #1 is the fusion lever, former #4, by price — census 5–11 %,
L1 5/5, window pending — not by measurement), and the shape rule for future windows stated
there (windows are shaped by the arithmetic before they are bought: a window-bounded lever's
effect shrinks with context, so it is tested at the smallest context that proxies the
deployed regime — and a window at the deployed 192K-class shape was under-powered by
construction, the lever's best case −2.16 % below the fixed 2.5 % bar).
