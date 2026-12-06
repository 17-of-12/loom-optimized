# apu-moe-split128-20261205 — split-128 MoE act port: REPORT

Date: 2026-12-06 (graded phases 01:11Z–02:44Z, analysis 03:15Z–03:45Z) · Box: strix-halo (`192.168.6.143`)
Window dir: `tools/c2/apu-moe-split128-20261205` · Plan: `PLAN.md` (gates pre-registered)

## VERDICT: **REJECT** — E fails (max |Δ| 2.15e9 ulp vs the ≤ 2-ulp bar), P misses the F1 bar by 0.103 pp

| gate | result | key numbers |
|---|---|---|
| **E** equivalence | **FAIL** | F1: 98.22 % of 37,748,736 token-space elements bit-exact; 1.78 % differ (98,409 within 1–4 ulp; 573,227 ≥ 5 ulp); max_ulp 2,151,044,903; max_abs 0.173 (F1) / 0.273 (F2); 0 NaNs, 0 zero-sign flips. Bar: max |Δ| ≤ 2 ulp on live elements. |
| **P** performance | **FAIL (F1) / pass (F2)** | Median paired gu-time cut: **F1 9.897 %** (bar ≥ 10 %, miss −0.103 pp), **F2 7.309 %** (bar ≥ 5 %). Sign test both: 100/100 positive, p = 1.58e-30 (the speedup is real; it is just slightly under bar on F1). |
| **S** structural | **PASS** | All invariants green on both fixtures, both arms (pos bijection, rowmap = exact inverse of pos, region↔ids expert match, tile_info/cnt vs host reference, srows bit-exact 65,536/65,536). |

The arm (m128i + s64i split) is **not** a promotion candidate. The result is a recorded miss on
both blocking gates, with the full distributions — per the plan, a failed E "is a result worth
as much as a win": the 44.6 % traffic prediction is *not* what the measurement says the kernel
does numerically, and the time cut (9.90 %) lands 0.10 pp under the pre-registered bar.

---

## 1. Arms and setup

- **Arm A (baseline):** `g_moe_ggu_nvfp4_fused_sc_k2304` — the production gu act kernel, 64-row
  tiles, single kernel, driven by `g_moe_bucket` output.
- **Arm B (port):** `g_moe_ggu_nvfp4_fused_sc_k2304_m128i[%cnt128]` +
  `g_moe_ggu_nvfp4_fused_sc_k2304_s64i[%cnt64]` — the 128-row pair split (even 64-tile pairs →
  m128i; odd remainders → s64i), driven by `g_moe_bucket_pair128` metadata.
- **Fixtures:** F1 (4096 tokens × 8 slots, uniform multinomial routing, 128 experts × 2304 K ×
  1152×2 outputs) and F2 (adversarial 64-tile parity). Weights: 36 B groups per 16-value block
  with the production nvfp4 layout the kernel reads (4 B ue4m3 scales ‖ 32 B code bytes; see
  §7, finding 3, for the fixture generator's docstring discrepancy).
- **Measurement:** loom-benchmark `dispatch_complete`, `--batch-size=32 --profile-final-batch`,
  R = 100 strictly alternating (A,B) device invocations per fixture (σ_d from the pilot was
  5.3 % / 6.9 % of the mean → R stayed 100), graded statistic = median of paired relative
  differences + exact two-sided sign test.

## 2. Pilot (ungraded, pre-registered addendum)

Ran clean after two harness fixes (scalar-config wrapper fallback for the buffer-workload
rejection on m128i/s64i — launch bodies byte-identical to verbatim, sha256 in the PLAN addendum;
and the `ti64s` reference fix `lastoff = (base+tiles-1)*64`). Pilot device p50s (F1, R = 10):
gu 12.46–13.30 ms, m128i 10.40–10.62 ms, s64i 1.33–1.39 ms, pair128 chain pooled 1.60–1.70 ms —
already within a few percent of the graded medians (no drift between pilot and graded phases).

## 3. Gate S — PASS (with one harness fix found and corrected this session)

`gate.py`'s original `host_invariants` misread `rowmap` values as **expert ids**. Kernel
semantics (gu base, patched.llm): `rowmap[prow]` holds the token-**slot** id
(a; token = a // 8 indexes x and scales) — rowmap is the **inverse of pos**:
`rowmap[pos[a]] == a` for all 32,768 slots, `−1` on padding rows; the expert per tile row comes
from `tile_info`. Rewritten invariants (pos bijection, rowmap-inverse-of-pos, per-expert
tile-region ↔ fixture-ids match, counts, tile_info/cnt vs host reference) now pass **16/16** on
both arms and both fixtures. `pos_agreement_frac` A-vs-B = 0.955 (in-expert row assignment uses
relaxed atomics; the 4.5 % disagreement is expected, not a defect). `srows` (row-scale dump):
bit-exact, 65,536/65,536, both fixtures. This fix matters for E: the token-space comparison
only makes sense on a verified pos/rowmap mapping, and that mapping is now independently
confirmed.

## 4. Gate E — FAIL (recorded with full distribution)

Comparison: arm A vs arm B `act_sorted` in **token space** (slot a → row via each arm's own
pos), 37,748,736 f32 elements per fixture. Both arms re-run independently and verified
**byte-identical across fresh invocations** (dumps moved aside, re-benchmarked, `cmp` clean) —
the differences below are kernel-to-kernel, not run-to-run.

| | F1 | F2 |
|---|---|---|
| bit-exact elements | 100,224 (0.266 % of rows whole; **98.22 % of all elements**) | 76,032 (**98.21 % of all elements**) |
| differing elements | 671,636 (1.78 %) | 671,636 (1.78 %) |
| ulp 1 / 2 / 3 / 4 | 30,807 / 12,555 / 43,448 / 11,599 (98,409 total, 0.26 %) | 30,462 / 12,838 / 43,146 / 11,656 |
| ulp ≥ 5 | 573,227 (1.52 %) | 573,048 |
| max_ulp | 2,151,044,903 | 2,156,522,836 |
| max_abs_delta | 0.17298 | 0.27323 |
| NaN / zero-sign flips | 0 / 0 | 0 / 0 |

**Band structure (pos-corrected, F1):** |y| < 1e-3: 1.47 % differ; 1e-3 ≤ |y| < 99
(“knee” band, ≈ 1.2 % of all elements): **83–84 % differ** (typically 1–4 ulp); 99 ≤ |y|:
0.46 % differ. The output distribution is bimodal (≈ 50 % of elements |y| < 1e-3, ≈ 39 % at
|y| ≥ 99) because the fixture's effective weight scale drives the pre-epilogue g/u to
|g|, |u| ~ O(50–100): the AFN epilogue `4·tanh(g)·σ(g) · 25·tanh(0.08u)` is numerically flat
for |g| ≳ 10 (tanh/σ round to exact 1.0 in f32) and near-zero for g ≪ 0 — so the two arms agree
bit-exactly in the flat regions and diverge (1–4 ulp, amplified by the epilogue derivative)
through the knee. The ≥ 5-ulp tail is dominated by elements with |Δ| ≤ 0.005 (560,521 of
573,227 on F1); only **12,706 elements (0.034 %)** exceed |Δ| 0.005, up to 0.173/0.273
(≤ 0.6 % relative on O(10–75) values), concentrated in specific output columns
(206–215 recur as the worst).

**Mechanism status:** not a functional mismatch — per-slot armA/armB ratios are exactly 1.0
(median over all 4096 tokens; zero within-token spread); no NaNs; no sign flips; deterministic.
The two kernels share the exact dequant code path in the check module (`g_nvfp4_values16` +
`g_ue4m3_to_f16` inline helpers, integer codebook [0,1,2,3,4,6,8,12]×2 paired with the 2⁻¹
compensating scale decode) — the divergence is in the GEMM accumulation/rounding paths of the
two kernel structures (128-row 2-kernel split + separate LDS staging vs the 64-row single
kernel), i.e. genuine last-bit differences, not a decode or harness artifact. A host reference
reproduction was attempted under all six decode variants (2 scale decodes × 2 nibble orderings)
and could not reproduce either arm's absolute values — the production codebook/scale pairing
(§7 finding 3) means "standard nvfp4" host math is the wrong model; a probe-kernel window is the
right next step (investigation filed).

**Verdict under the pre-registered bar** (max |Δ| ≤ 2 ulp on live elements): FAIL by orders of
magnitude on max_ulp, though 99.74 % of elements are within 4 ulp. Whether a relaxed bar
(1–4 ulp bulk + no sign flips + |Δ|_max ≤ 0.3, plus a production soak) is appropriate for this
port is a reviewer decision — the plan's bar, as written, is missed and REJECT stands.

## 5. Gate P — FAIL on F1, pass on F2

| fixture | median paired cut | mean | σ_d / mean | sign test | bar | result |
|---|---|---|---|---|---|---|
| F1 | **9.897 %** | 9.898 % | 5.33 % | 100/100 pos, p = 1.58e-30 | ≥ 10 % | **FAIL (−0.103 pp)** |
| F2 | **7.309 %** | 7.296 % | 6.92 % | 100/100 pos, p = 1.58e-30 | ≥ 5 % | pass |

Device p50s: F1 gu 13.2958 ms vs m128i+s64i 10.5810 + 1.3897 = 11.9707 ms; F2 13.8788 ms vs
10.2000 + 2.6592 = 12.8592 ms. The split is consistently faster on every one of the 100 pairs
per fixture; the F1 median misses the bar by 0.10 percentage points.

## 6. Per-kernel times and implied per-dispatch traffic

Device p50 (medians over the graded invocations; bucket kernels N = 10):

| kernel | F1 | F2 |
|---|---|---|
| gu (arm A act) | 13.2958 ms | 13.8788 ms |
| m128i (arm B, even pairs) | 10.5810 ms | 10.2000 ms |
| s64i (arm B, odd remainders) | 1.3897 ms | 2.6592 ms |
| **arm B act total** | **11.9707 ms (−9.9 %)** | **12.8592 ms (−7.3 %)** |
| bucket (`g_moe_bucket`, per dispatch) | 47.6 µs | 49.2 µs |
| bucket_pair128 (per dispatch) | 48.6 µs | 50.7 µs |
| pair128 chain (64 dispatches, pooled) | 3.3197 ms | 6.1880 ms |

Implied effective traffic (plan-model bytes ÷ measured time; 1 GiB = 2³⁰ B):

| arm / fixture | model traffic | measured | implied BW |
|---|---|---|---|
| F1 gu | 1.596 GiB | 13.2958 ms | **128.9 GB/s** |
| F1 pair (m128i+s64i) | 0.884 GiB | 11.9707 ms | **79.3 GB/s** |
| F2 gu | 1.727 GiB | 13.8788 ms | **133.6 GB/s** |
| F2 pair | 1.032 GiB | 12.8592 ms | **86.2 GB/s** |

The split arm moves **40.3–44.6 % less weight traffic** (as the model predicted) but runs each
kernel at a *lower* effective bandwidth (79–86 vs 129–134 GB/s — the 128-row tile kernel and the
serialized m128i→s64i chain leave more on the table), which is why the time cut (9.9 %/7.3 %)
is far below the traffic cut (44.6 %/40.3 %). Closing that gap (concurrent m128i ∥ s64i in
production, and/or a more bandwidth-efficient 128-row kernel) is where the remaining ~35 points
of the traffic model live.

## 7. Whole-round implication

Per the plan's formula: MoE is ≈ 40 % of dispatch time in a 192K round (dn/combine unchanged,
excluded). Measured MoE-phase cut (gu+bucketA vs m128i+s64i+bucketB):

| fixture | MoE-phase base | MoE-phase new | phase cut | **e2e prefill-dispatch saving** |
|---|---|---|---|---|
| F1 | 13.3434 ms | 12.0193 ms | 9.923 % | **≈ 3.97 %** |
| F2 | 13.9279 ms | 12.9099 ms | 7.309 % | **≈ 2.92 %** |

**Is it worth a serve window? No, under the pre-registered rules.** The plan's serve-window
criterion is "the pre-registered bar (≥ 10 % F1 median) holds" — it does not (9.897 %), and E
fails regardless. Standing caveat: production runs the pair concurrently; these measured spans
are the serialized upper bound, so the *production* e2e saving would be somewhat better than
3.97 % — but the bar decision is made on the pre-registered measurement, not a retroactively
argued one. A serve A/B remains the right tool *for the next window* if the reviewer relaxes the
E bar (§4) and/or the concurrency gap is closed first.

## 8. Service restore and verification (window end-state)

- `loom-serve-apu` + `loom-pool-guard-apu` restarted; registration `ready` in 9.0 s,
  0 compile errors.
- Readback program sha256 `854354a3579fe000…` (size 5,909,119) — the production program,
  unchanged (no swap happened in this window).
- 391 probe (`What is 17 x 23?`) → `391` ✓.

## 9. Harness fixes made in-window (all committed)

1. `card/gate.py` — `host_invariants` rewritten: rowmap is the inverse of pos (slot ids), not
   an expert-id array; expert consistency now checked via tile-region ↔ fixture ids. This is
   what turned S from a false-FAIL to a verified PASS.
2. `card/gate.py` — whole-round formula: arm B act term now uses the split metric
   (m128i + s64i), matching Gate P; the previous fallback wrongly substituted the `pair` case's
   **pooled 64-dispatch median** (3.32 ms) as if it were a span, understating arm B by ~9 ms.
3. `card/runner.py` — `phase_perkernel` extracted profile rows under the wrong key
   (`event == "profile.replay"` vs the real `row == "profile_replay"`), so all 80 perkernel
   records had `dispatch_timing: null`; records re-patched from the saved raw jsonl (no
   re-benchmarking needed) and the key fixed for future runs.
4. Earlier session commits (see git log under this window): phase signatures, module positional
   arg, check-dialect exact tensor annotations, s64i launch tile list, per-arm mat dump copy,
   ti64s reference fix, scalar-config wrappers + host-baked cnt literals.

## 10. Investigations filed

1. **E-tail mechanism + bar question** — 1.78 % of token-space elements differ between gu and
   the m128i/s64i split (98,409 within 1–4 ulp; 573,227 ≥ 5 ulp, of which 12,706 exceed
   |Δ| 0.005, max 0.273; 0 sign flips; deterministic both arms). Dequant path is shared
   (`g_nvfp4_values16`/`g_ue4m3_to_f16`); divergence is in the accumulation/rounding paths.
   Needs a probe kernel (isolated g/u dump) to attribute the 1–4-ulp floor and the ≥ 5-ulp tail,
   and a reviewer decision on whether the 2-ulp bar is the right one for a restructured kernel.
2. **Fixture generator layout/docstring discrepancy** — `gen_fixtures.py` writes each 36 B
   group as *32 B codes ‖ 4 B scales* and masks the scale bytes at offset +32..+35
   (`& 0x7E`), but the production kernel (both arms) reads *4 B scales ‖ 32 B codes*: the bytes
   the kernel decodes as scales are the fixture's **unmasked** code bytes (0x7F → the kernel's
   NaN→0 rule). Harmless for the arm-vs-arm comparison (both arms read identical bytes) and
   harmless for the traffic/timing gates, but any host-side absolute-value reasoning (including
   this window's reference attempts) is invalid under it, and the generated "scale" domain is
   not the documented `randbyte & 0x7E`.

## 11. What the next window should do

- If the port is pursued: close the bandwidth gap first (production concurrency m128i ∥ s64i is
  the standing caveat; the serialized chain is what costs the F1 margin), then re-run Gate P —
  the F1 miss is 0.103 pp and σ_d is 5.3 %, so one more fixture pair or a concurrency fix
  plausibly crosses the bar.
- Resolve the E bar question with the probe kernel (investigation 1) *before* spending a serve
  window on an arm whose equivalence is only "1–4 ulp on 99.74 %".
- Fix `gen_fixtures.py` to the kernel's layout (scales first, masked at offset 0..3) so host
  references become valid (investigation 2).
