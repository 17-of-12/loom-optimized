# STATUS — apu-ts2-oracle-20261209 (ts2 residual adjudication, CPU only)

**Verdict: the oracle was wrong, not the kernel.** The inherited `att_reference`
(rev-2) scores a different quantity than the chain computes — the same softmax in
exact arithmetic, but through a rounding path the kernels do not implement
(`f16(q)` then scale, natural-domain far scores, no staged far part). The device
output matches a pipeline-exact model of the kernels' own arithmetic to **0.1396**
over all 393,216 fp4v elements (99.66 % within 8 f32 ulps); the 156.16 was a
reference artifact at the 11 near-tie (t,qh) pairs. Full record:
`records/ts2-adjudication.{json,md}`.

Done:
- Step 0 smoke: the lane's `analyze_ts2_ref.py` reproduces 0.1492 / 156.16 / 11 pairs
  on the byte-verified run raws (`records/ts2-ref-degeneracy-repro.json`).
- Step 1: the two expressions written side by side from the program IR
  (records/ts2-adjudication.md) — same quantity in different units in exact
  arithmetic; different values in f16/f32 (the two f16 q roundings, the staged f32
  far buffers), amplified by exp only where the far/ts2 tops are within ~5.
- Step 2: `att_reference` fixed to the kernels' own arithmetic (oracle.py rev-4;
  `far_staged_part`; `far_end` required or refused; rev-2 kept as
  `att_reference_rev2_allkeys` for delta reporting). THRESH **not** retuned.
  - fp8 calibration draw: **PASS** at the fp8-calibrated THRESH (ts2.out 4.40e-4,
    far rows byte-identical to the recorded run, writer byte-exact) — the fix moved
    the draw closer to the device, not away.
  - fp4v draw: out of THRESH's calibration scope → **refused by name**
    (`chain_metric.draw_check`, `CALIBRATION_DRAW_MISMATCH`); no verdict either way.
- Finding: the lane model (`analyze_ts2_ref.py`) has a latent self-key bug
  (`jc = arange(F, p)` vs the kernel's self-inclusive `%causal kpos <= qp`) — a no-op
  on fp4v, fatal on the fp8 draw (3.166 vs 7.4e-4). The rev-4 oracle has the correct
  domain on both draws.
- The ts2 key-domain facts now stated in the oracle docstring: keys [far_end, pos]
  self-inclusive; window lifted at launch sliding = 0 (gen_inputs.py:1015); the bias
  row guard zero-fills for dist ≥ 1024 (keys scored without bias, not excluded);
  the sliding = 1 contract is NOT modeled and is said so.

Not done (out of scope / refused by design):
- No THRESH retuning; no fp4v verdict at THRESH.
- No device work.
- The sliding = 1 window contract is not modeled (no recorded run uses it).

Files: `work/l1/oracle.py` (rev-4), `work/l1/chain_metric.py` (calibration-draw gate),
`work/l1/rescore_fixed_oracle.py` (the re-score), `records/rescore-{fp8,fp4v}.json`,
`records/ts2-adjudication.{json,md}`. Run raws under `work/l1/runs/` (not committed;
byte-identical to the lane's original run in the fp4v worktree, sha-verified in the
adjudication record).
