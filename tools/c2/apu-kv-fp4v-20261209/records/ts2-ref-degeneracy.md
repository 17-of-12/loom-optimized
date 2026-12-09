# ts2-ref-degeneracy — the fp4v ts2.out gate failure is a reference-model artifact

**2026-12-09, this lane.** Every number below is produced by
`work/l1/analyze_ts2_ref.py` (committed, rerunnable) against the
`fp4v-L7-identity` run record (`records/chain-fp4v-own.json`) and lands in
`records/ts2-ref-degeneracy.json`. Nothing is retyped from a transcript.

## Claim

The fp4v kernel set is **correct**: the device's `ts2.out` matches, over all
393,216 elements, a float64 model that performs the two kernels' own arithmetic
and merge exactly, to **max 0.1492** (≤0.1% of output magnitudes, which are
tens-to-hundreds on this fixture). The chain's ts2.out gate (max_abs ≤ 5e-3,
n_gt_1e-2 == 0, inherited from `chain_metric.THRESH`) is refused at
**156.1608 / 357** — and that residual is not device rounding: it is the
inherited `oracle.att_reference` scoring the far keys with a *different f16
rounding path* than the far kernel uses, amplified by `exp` at the 11
near-degenerate (t, qh) pairs this fixture draw contains.

## The two score roundings, from the program itself

| stage | q form | dot | scale | domain |
|---|---|---|---|---|
| `far` (prologue + tail) | `f16(q·log2(e)/√128)` — pre-scaled, f16-rounded | f16 wmma | ×`ln2` on the staged max | log2 |
| `ts2` (p0/p1, both halves) | `f16(q)` — unscaled | f16 wmma, f32 accumulator | f32 `0.08838834764831843` after the dot | natural |

`att_reference` (oracle.py) scores **every** key [0, pos) as
`f16(q) @ f16(k) × (1/√128)` in float64. It is mathematically equal to the
pipeline's merged result only where the two roundings coincide — they differ
by up to ~2 f16 ulps of the pre-scaled q per key, i.e. **~1–4 absolute on
scores of magnitude ~10⁴** on this draw. The merge is shift-invariant in
exact arithmetic, so the far part enters at `far_m = m_lazy·ln2` and the whole
disagreement is `exp` of that difference wherever the far top and the ts2 top
are close.

## The 11 pairs (all from `records/ts2-ref-degeneracy.json`)

| t | qh | err vs ref | err vs pipeline-exact model | \|far_m − ts2max\| | far-rounding shift |
|---:|---:|---:|---:|---:|---:|
| 34 | 2 | **156.1608** | 0.1492 | **1.729** | +2.790 |
| 74 | 0 | **48.2213** | 0.0164 | **2.762** | −2.799 |
| 47 | 4 | 1.6134 | 0.0040 | 5.387 | +0.312 |
| 117 | 2 | 0.1074 | 0.0514 | 1059.580 | −0.178 |
| 20 | 20 | 0.0992 | 0.0001 | 9.429 | −1.010 |
| 20 | 5 | 0.0266 | 0.0001 | 9.794 | +0.579 |
| 71 | 2 | 0.0163 | 0.0140 | 2658.407 | −0.915 |
| 18 | 17 | 0.0161 | 0.0263 | 3296.423 | +0.461 |
| 125 | 4 | 0.0161 | 0.0101 | 4384.472 | +0.135 |
| 31 | 9 | 0.0054 | 0.0075 | 3109.243 | +1.914 |
| 42 | 22 | 0.0033 | 0.0032 | 2821.835 | +1.069 |

The three worst rows are exactly the three pairs whose far top and ts2 top
are within 6: there the two tops carry comparable weight (relative weight of
the lower top: `exp(−1.729)` = 0.18, `exp(−2.762)` = 0.063, `exp(−5.387)` =
0.0046), so a ±2.8 score difference between roundings is a ~16× / ~4× / ~1.1×
weight ratio on V values of magnitude ±400. At (t=34, qh=2) the reference's
far weight is 0.0109 where the staged far part carries 0.1774 (16.3×); at
(t=74, qh=0) the mirror image: the reference's ts2-top weight is 0.0038
where the device carries 0.0633 (16.6×). The remaining eight rows are small
top-2 gaps *within* the ts2 key set (far weight negligible there) —
device-vs-model ≤ 0.051, i.e. f32 dot jitter at scores ~7–11 k.

## far_m, the same mechanism in one ulp

The far.far_m gate (≤1e-3) is refused at 1.953e-3 = 2⁻⁹: with this draw's
scores ~10⁴ the staged log2 max sits at ~1.4–1.8×10⁴, where **one f32 ulp is
1–2×10⁻³** (in the fp8 draw, scores ~500, one ulp is ~6×10⁻⁵).
`analyze_ts2_ref.py` checks every one of the 3072 staged values against the
f64 model: max deviation 1.513e-3 = **1.84 ulp** of `f32(m_lazy)`; 356/3072
differ by > ½ ulp. Rounding of the staged max, not a value error.

## Why the gate looked fine before

`chain_metric.THRESH` was calibrated on the fp8-draw controls (good arms
8.12e-4 / 8.43e-4, 5.9–6.2× margin). That draw's K values are e4m3 bytes
(≤448, no independent scale exponent) → scores ~500 → f32/f16 score jitter
~0.01–0.05 → no near-degenerate top-2 survives to be amplified. This draw's
e8m0 scale bytes are uniform on [120, 135] → K values up to 6·2⁸ = 1536 →
scores ~10⁴ → absolute f32 jitter ~1–4 → 11 degenerate pairs among 3072.
The threshold is a property of the *draw*, not of the pipeline. The gate's
discrimination property (layout-split bugs fail by 616×–10⁴×, per the
chain-gate docstring) is untouched: a wrong addressing still corrupts values
by orders of magnitude, and the writer here is byte-exact.

## What this does and does not settle

- **Settles:** the pair-record arena is readable. The writer stores it
  byte-exact (11,305,408/11,305,408, sha `31c746bd…`), the far and ts2
  kernels decode it through `g_nvfp4_deq16_low` + e8m0 scales, and the merged
  output equals the pipeline's own arithmetic to device rounding (0.1492
  max, 0.1%).
- **Does not settle:** whether `THRESH` should be re-calibrated for
  pair-record arms, or `att_reference` given a pipeline-exact far leg.
  The harness norm is explicit (chain-gate.py docstring): *"the oracle is
  NOT changed to absorb this (a change would silently move every existing
  L1 baseline)"* — so this lane records and stops, and leaves that
  judgment to the orchestrator.

## Reproducing

```bash
cd tools/c2/apu-kv-fp4v-20261209/work/l1
python3 analyze_ts2_ref.py            # rewrites records/ts2-ref-degeneracy.json
```

## Friction

- none on the measurement itself. One harness wrinkle worth noting: the
  lane's `work/l1` copy of the harness carries three local deltas over the
  104a78b port (the 104a78b gen_inputs scale-pad fix is superseded here,
  plus the oracle/chain3 `value_model=fp4_record` support) — those deltas
  are uncommitted only in this worktree's lane copy; if the fp4-record row
  model is to serve more arms they belong in `apu-l1-harness-20261206`.
