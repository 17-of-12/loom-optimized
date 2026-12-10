# ts2 residual adjudication — the oracle was wrong, not the kernel

Lane: `apu-ts2-oracle-20261209` · record: `records/ts2-adjudication.json`

**Question.** The fp4v chain run (re-run on the merged tree, program `54d9c836`,
writeback `31c746bd`) scored `ts2.out` at **156.16** against the inherited
`att_reference`, while the far leg and the writer were clean. Is the oracle wrong or
the kernel wrong?

**Answer.** The oracle was wrong. `att_reference` (rev-2) scores a *different
quantity* than the chain computes: in exact arithmetic it is the same softmax, but in
f16/f32 it rounds through a path the kernels do not implement. The device output
matches a pipeline-exact model of the kernels' own arithmetic to **0.1396** over all
393,216 elements (99.66 % within 8 f32 ulps). The 156.16 is a reference artifact,
concentrated at the 11 (t,qh) pairs whose far/ts2 top scores are close. The kernel is
not wrong.

## Step 0 — smoke

`analyze_ts2_ref.py` re-run on the copied run raws reproduced the lane's figures:
`max|model-device| = 0.14920970142827628`, `max|ref-device| = 156.1607666015625`,
11 pairs (`records/ts2-ref-degeneracy-repro.json`, sha
`2aa0589d…555f8e`). The copied raws are byte-identical to the lane's original run
(all stage inputs, `out.raw` `80ad6f91…`, `arena.raw` `31c746bd…`).

## Step 1 — the two expressions, side by side (from the programs)

**Inherited `att_reference` (rev-2)** — one f64 natural-domain softmax over every key
k in [0, pos_t]:

```
s_k = f16(q)·K_k·(1/√128) + b_k        b_k = r·rel_bias[pos_t−k] for 0 ≤ dist < 1024
mi = max(s, sink);  l = exp(sink−mi) + Σ exp(s_k−mi);  o = Σ exp(s_k−mi)·V_k
out = (o/l)·sigmoid(gate)
```

The far keys [0, far_end) are scored with this **same** expression as the ts2 keys —
they are *not* the far kernel's staged outputs.

**The kernels.** FAR kernel, keys [0, F) (`llm.fp4v-own.loom`, `g_ink_attention_flash2_far`):

```
s2_k = f16( f32(q)·f32(0.12751743082459868) )·K_k     # log2 domain: q pre-scaled by
                                                      # log2(e)/√128 in f32, THEN f16
m = lazy ratchet: 32-key tiles, m0 = −3e38, m ← max(m, tmax) only when tmax > m + 8.0
p_k = exp2(s2_k − m)
STAGED f32:  far_m = f32(f32(m)·f32(ln2)),  far_l = f32(Σp_k),  out = f32(Σ f16(p_k)·V_k)
```

TS2 kernel, keys [F, pos_t] **inclusive of pos_t's own key** (`%causal: kpos ≤ qp`,
self in) (`g_ink_attention_flash2_ts2`):

```
s_k = f32( f16wmma(f16(q), K_k) )·f32(0.08838834764831843) + f32(bias_k)
bias_k = f16wmma(f16(rel_bias[dist]), f16(r)) for 0 ≤ dist ≤ 1023, 0 otherwise
  (the bias row guard %rb_in yields the ZERO row for dist ≥ 1024; keys with
   dist > 1023 are scored WITHOUT bias, not excluded — the window mask
   %winok = %inwin OR %ns is all-true in these runs because the launch passes
   sliding = 0, gen_inputs.py:1015)
merge:  mi = max(far_m, sink, max s_k)
        l  = far_l·exp(far_m−mi) + exp(sink−mi) + Σ exp(s_k−mi)
        o  = out·exp(far_m−mi) + Σ f16(exp(s_k−mi))·V_k
out = (o/l)·sigmoid(gate)
```

**Same quantity in different units?** In exact arithmetic, yes: the log2-domain score
is the natural-domain score × log2(e), and the staged merge `(far_m, far_l, out)` with
the rescale `exp(far_m−mi)` is the exact online-softmax identity — the staged pipeline
computes the same softmax as the one-pass formula. In f16/f32 they are **not** the
same value:

1. **Two different f16 roundings of q**: the oracle does `f16(q)` then scales; the far
   kernel does `f16(f32(q)·log2e/√128)`. On the far keys the two roundings disagree by
   ~2 f16 ulps of the pre-scaled q — ~±2.8 in score units at this draw's e8m0
   scale-byte magnitudes (the lane record's `shift` column).
2. **The staged f32 buffers**: the kernel's far part reaches ts2 as f32
   `far_m/far_l/out`; the oracle bypasses them and re-scores the far keys from raw
   K/V in natural domain.

**Why 156.** Where the far top and ts2 top are far apart, the far block's weight
`exp(far_m−mi)` is tiny and all of the above is invisible (the fp8 draw: 8.4e-4).
Where the two tops are within ~5 — the 11 pairs — the far block's weight is O(1), and
a ±2.8 score difference is a ~16× weight difference at exp: the output is dominated
by **which value block wins** (far V vs ts2 V), hence 156.16 at (34,2), 48.22 at
(74,0), 1.61 at (47,4).

## Step 2 — the fix, and the re-score

`att_reference` was fixed to the kernels' own arithmetic (oracle.py rev-4, sha
`5a533f44…851`): the far leg as the far kernel's own staged f32 outputs
(`far_staged_part`: log2 domain, the f16 pre-scale, the lazy ratchet, the f32
staging), the ts2 leg as the ts2 kernel's own arithmetic (f16(q) f32-accum dot, f32
post-scale, f32 bias add with the zero-row guard, keys [F, p] self-inclusive), the
exact staged merge. `far_end` is **required** — a caller that omits it would silently
get the old quantity, so it refuses. The rev-2 function is kept as
`att_reference_rev2_allkeys` for delta reporting only. **THRESH was not retuned**
(`chain_metric.py` sha `1f20d18c…dff`; the fp8-calibration fact is now stated in the
threshold comment and enforced by a draw gate, `draw_check` — see below).

Re-scored from the saved run raws (`rescore_fixed_oracle.py`, sha
`d3a71565…efa`):

| row | fp8 calibration draw (program `c8ab834b`, writeback `f9bc4af6`) | verdict at THRESH |
|---|---|---|
| ts2.out | **4.396e-4** (n_gt_1e-2 = 0) — the recorded run's rev-2 row was 8.426e-4 | **PASS** |
| far.out | 1.466e-2 — byte-identical to the recorded run | **PASS** |
| far_m | 3.815e-6 — identical to the recorded run | **PASS** |
| far_l | 5.493e-4 — identical to the recorded run | **PASS** |
| far_end | 128/128 exact — identical to the recorded run | **PASS** |
| writer | BYTE-EXACT 20971520/20971520 | **PASS** |

The fix did not move the calibration draw — it is closer to the device than the old
oracle (4.4e-4 vs 8.4e-4), and the far rows are bit-identical to the recorded run
(`runs/chain3/rebase-fp8-honest-L7-identity-copy/chain3_results.json`).

| row | fp4v draw (program `54d9c836`, writeback `31c746bd`) |
|---|---|
| ts2.out vs **fixed** oracle | **0.1396** (53 elements > 1e-2, all in the 11 pairs) |
| ts2.out vs rev-2 oracle | 156.1608 (reproduced exactly) |
| far.out / far_m / far_l / far_end | 9.766e-4 / 1.953e-3 / 2.117e-4 / 128 exact (identical to the recorded run) |
| writer | BYTE-EXACT 11305408/11305408 |

The 0.1396 residual is the documented not-emulated device-rounding class (f32 wmma
accumulation order, afn exp/div roundings, the f32 ratchet state) at this draw's
score magnitudes ~1e4 — the same class the lane model's 0.1492 is.

**The fp4v draw gets no verdict at THRESH, by design.** THRESH's margins were
calibrated on the fp8 draw, where e4m3 values cap scores at ~500 and one f32 ulp is
~6e-5; on the fp4v draw the e8m0 scale bytes make scores ~1e4 where one f32 ulp is
1–2e-3, and the device-rounding floor sits above the fp8-calibrated margins (ts2.out
0.1396 > 5e-3, and far_m 1.953e-3 > 1e-3) even against the pipeline-exact oracle.
`chain_metric.draw_check` now refuses out-of-draw records **by name**
(`REFUSE: CALIBRATION_DRAW_MISMATCH: program_sha256=… writeback_sha256=…`) instead of
issuing a verdict either way — retuning THRESH to make the fp4v arm pass is what the
task forbids, and the refusal makes the refusal the record.

### The 11 pairs (fp4v draw)

| t | qh | gap far/ts2 | err rev-2 | err lane model | err fixed oracle |
|---|---|---|---|---|---|
| 34 | 2 | 1.729 | **156.1608** | 0.1492 | **0.139648** |
| 74 | 0 | 2.762 | 48.2213 | 0.0164 | 0.000061 |
| 47 | 4 | 5.387 | 1.6134 | 0.0040 | 0.000061 |
| 117 | 2 | 1059.6 | 0.1074 | 0.0514 | 0.000092 |
| 20 | 20 | 9.429 | 0.0992 | 0.0001 | 0.000061 |
| 20 | 5 | 9.794 | 0.0266 | 0.0001 | 0.000061 |
| 71 | 2 | 2658.4 | 0.0163 | 0.0140 | 0.014694 |
| 18 | 17 | 3296.4 | 0.0161 | 0.0263 | 0.000122 |
| 125 | 4 | 4384.5 | 0.0161 | 0.0101 | 0.000031 |
| 31 | 9 | 3109.2 | 0.0054 | 0.0075 | 0.005737 |
| 42 | 22 | 2821.8 | 0.0033 | 0.0032 | 0.000061 |

The three near-tie pairs (gap ≤ 5.4) carry the entire 156.16 and it collapses under
the fixed oracle; the other eight are the device-rounding floor under both oracles.

## Finding — the lane model has a latent key-domain bug

`analyze_ts2_ref.py`'s pipeline model uses `jc = np.arange(F, p)`, which **excludes
pos_t's own key**; the ts2 kernel includes it (`%causal: kpos ≤ qp`, self in — verified
in the IR, and empirically: including the self key is essential on the fp8 draw,
lane-structure model without it: 3.1658 vs with it: 7.41e-4, while on the fp4v draw it
is a no-op because the self key's score is far from the top there). The lane's 0.1492
is a slightly mis-specified model that happened to be right on fp4v. The rev-4
`att_reference` has the correct domain and is the tighter fit on both draws.

## What this lane did not do

- No THRESH retuning; no fp4v verdict at THRESH (out of calibration, refused by name).
- No device work (CPU only, as scoped); the run raws are the orchestrator's re-run,
  byte-verified against the lane's original.
- The sliding-1 contract (window active, tile loop starts at p−1023) is **not**
  modeled by `att_reference` — the recorded runs all launch with sliding = 0, and the
  docstring says so rather than pretending to cover it.

## Friction

- The lane record's headline (0.1492 device match) was reproducible, but its model had
  a latent self-key bug that is fatal on the fp8 draw (3.17 vs 0.00074). A model that
  is "verified" on one draw should state its key-domain assumptions explicitly; the
  fix now does.
- `chain_metric.THRESH` said nothing about which draw calibrated it; the fp4v friction
  flagged this, and the fix adds the named calibration draw plus the `draw_check`
  refusal so an out-of-draw record can't produce a verdict that looks like a kernel
  finding.
- `oracle.reader_planes` returns a flat view for the pair-record path but a reshaped
  one for the plane-major path — callers have to know which; one rescore script debug
  cycle was spent on it.
