# apu-kv-fp4v-20261209 — FP4 KV value path: the pair-record arena is readable

**2026-12-09, this lane (fp4v).** Dispatched to close the half of the fp4
track the predecessor lane named as its next step (its STATUS.md, "Next
step, precisely"): retype the K+V reader sites to fp4 pair-records, apply
the e8m0 scales, halve the intra-record step constants, add the quantizer
and the dequant, and re-run the chain. CPU + emulator only.

## What it produced

| artifact | what it is |
|---|---|
| `work/patch_fp4v.py` | the structural change, applied to `llm.fp4f-final.loom`: the 10 deq16 decode invocations in the attention path (far prologue: K×1 + V×2; far tail: K×1 + V×2; ts2: K×2 + V×2 over p0/p1 — the ten `low.invoke @g_nvfp4_deq16_low` sites at llm.fp4v-own.loom:1359-2221) read the fp4 record halves (512 B payload + e8m0 scale byte) with an e8m0→f16 scale; the writer's intra-record steps halved so K and V are each written once per 1,104 B record |
| `work/out/llm.fp4v-own.loom` | the changed program, sha256 `54d9c8366011fa5fb7d8ac8691222bb16f2466cf83eab8bf3b96aaab858b4ec3` |
| `work/compile-fp4v/*.hsaco` | gfx1151 compiles of the four lane kernels, all `status OK`; `records/compile-fp4v.md` |
| `work/l1/kernel-map.fp4v-own.json` | the lane's kernel map (`value_model: fp4_record`) |
| `work/l1/runs/chain3/fp4v-L7-identity/` | the chain run (layer 7, identity page map — the calibrated shape) |
| `records/chain-fp4v-own.json` | the run record bound: writer score, per-buffer rows, shas, verdicts |
| `work/l1/analyze_ts2_ref.py`, `records/ts2-ref-degeneracy.{json,md}` | the ts2 residual decomposed: pipeline-exact f64 model vs device vs the inherited oracle |

## The measured result

From `records/chain-fp4v-own.json` (run record sha
`498e2244460d438ef6a9fbcfe043163747194f4bbecc4d111ada18eb01ac828b`):

| buffer | n | max_abs | inherited gate | verdict |
|---|---:|---:|---|---|
| writer arena | 11,305,408 | **0** (byte) | byte-exact | **BYTE-EXACT**, sha `31c746bd…` = expected, 256/256 slots |
| far.out | 393,216 | 9.77e-4 | ≤ 5e-2 | within class |
| far.far_m | 3,072 | 1.95e-3 | ≤ 1e-3 | 1.84 f32 ulp of the staged log2 max (see below) |
| far.far_l | 3,072 | 2.12e-4 | ≤ 1e-2 | within class |
| far.far_end | 128 | 0 (128/128 exact) | exact | within class |
| ts2.out | 393,216 | 156.16 | ≤ 5e-3, n>1e-2 == 0 | **not a kernel defect** — reference-model artifact, decomposed below |

Contrast with the predecessor's four fp4 arms (its STATUS.md table): the
best was 43,861 writer diffs over 11.3 M bytes, 100–115/256 slots exact,
240,020 far outliers, 49,152 NaNs, and a non-repeatable writer sha per run
(the 944 B/record double-write race). The value path removes all of it:
one writer sha, zero diffs, zero far outliers, zero NaNs.

## What the ts2.out 156.16 is — checked, not assumed

`analyze_ts2_ref.py` rebuilds the two kernels' own arithmetic in f64 (far:
log2-domain scores, f16 pre-scaled q, lazy ratchet TAU = 8.0; ts2: f32 dot,
f32 post-scale `0.08838834764831843`) plus the exact staged merge
(`mi = max(far_m, sink, ts2 max)`), and compares:

- **device vs pipeline-exact model: max 0.1492** over all 393,216 elements
  (≤0.1% of output magnitude) — the kernel performs the pipeline exactly, to
  f32/f16 device rounding;
- **device vs the inherited `att_reference`: max 156.16**, and the whole
  residual sits on 11 (t, qh) pairs whose far top and ts2 top are within
  5.4 of each other: `att_reference` scores the far keys with
  `f16(q)@k/√128` in f64 while the far kernel staged them through
  `f16(q·log2e/√128)@k·ln2` — a ±2.8 score difference at score magnitude
  ~10⁴, i.e. a 16.3× far-weight ratio at (t=34, qh=2), where the staged far
  part legitimately carries 17.7% of the merged weight.

The same mechanism, in one ulp, explains far.far_m: this draw's e8m0 scale
bytes make scores ~10⁴, where one f32 ulp is 1–2×10⁻³; every one of the
3,072 staged values is within 1.84 ulp of the f64 model. The inherited
`THRESH` was calibrated on the fp8 draw (scores ~500, ulp ~6×10⁻⁵, good arms
8.12e-4); it is a property of the draw, and the gate's discrimination
(layout-split bugs fail by 616×–10⁴×) is untouched — the writer here is
byte-exact, so no addressing error is masked.

## What that settles, and what it does not

1. **The pair-record arena is readable — the lane's deliverable.** The
   writers store it byte-exact; far and ts2 decode it through the deq16
   path; the merged attention output equals the pipeline's own arithmetic to
   device rounding.
2. **The chain's ts2.out and far.far_m legs are red against the inherited
   fp8-calibrated thresholds on this draw, and no kernel implementing this
   pipeline can pass them on this draw** — the device-vs-model 0.1492
   already exceeds 5e-3 at (34,2) because the top-2 gap there is 1.729.
3. **Not settled here:** whether `THRESH` is re-calibrated for
   pair-record arms, or `att_reference` given a pipeline-exact far leg.
   The harness norm is explicit on both sides: chain-gate.py says the
   oracle is not changed to absorb rounding ("a change would silently
   move every existing L1 baseline"), and the THRESH block itself says
   "Do NOT retune these to make an arm pass; a failing arm is a
   finding." This lane's finding is that the failure is a property of
   the draw, fully accounted for in
   `records/ts2-ref-degeneracy.json`; the retune-or-accept judgment is
   the orchestrator's.

## Next step, precisely

Adjudicate the gate calibration on the `ts2-ref-degeneracy` record: either
(a) accept the fp4v arm on the byte-exact writer + within-class far +
pipeline-exact model match, or (b) re-calibrate the two legs for
pair-record draws (e.g. threshold against the pipeline-exact reference
`analyze_ts2_ref.py` already builds), with the re-calibration itself
calibrated on a control battery as the THRESH block requires. No further
kernel work is indicated by any measurement in this lane: the decode sites
are verified, the writer is byte-exact, and the residual has a fully
accounted cause.

## Reproducing

```bash
cd tools/c2/apu-kv-fp4v-20261209/work/l1
python3 analyze_ts2_ref.py          # rewrites records/ts2-ref-degeneracy.json
# the chain run itself: work/l1/chain3.py with kernel-map.fp4v-own.json
# (emulator; see work/l1/chain3.py --help for the exact flags)
```

## Friction

- **The worktree's git link died mid-lane.** `/home/austinsr/wt/fp4v/.git`
  pointed at a gitdir that no longer existed (`.git/worktrees/fp4v` was
  gone); `git status` was a fatal until the metadata was reconstructed
  (gitdir/HEAD/commondir/logs + `git read-tree`, HEAD = d02af03, verified
  by a clean `git status` against the lane directory). Whatever pruned the
  worktree entry will prune it again — the worktree needs re-adding from a
  live main checkout if it happens.
- **The lane's harness copy carries uncommitted deltas** over the 104a78b
  port (the gen_inputs scale-pad fix, oracle/chain3 `value_model=fp4_record`
  support). They live only in this lane's `work/l1`; if fp4-record arms
  multiply, they belong in `apu-l1-harness-20261206`.
- **The inherited `THRESH` is draw-calibrated without saying so.** The
  far_m/ts2 legs silently assume fp8-magnitude scores. A one-line comment in
  `chain_metric.py` naming the draw the thresholds were fit on would have
  saved this lane a full day of looking for a kernel bug.
