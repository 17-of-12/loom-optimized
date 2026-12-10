# STATUS — apu-kv-fp4v-cal-20261210 (L1 closure for the fp4 KV arm, format-changing draw)

**Verdict: the fp4v arm is in draw and passes L1 at its own derived, per-format
calibration — not at the fp8 THRESH, which does not cover a format-changing arm.**

Closes the in-draw gap left by `apu-ts2-oracle-20261209/records/rescore-fp4v.json`,
whose `draw_gate` refused by name (`CALIBRATION_DRAW_MISMATCH`: THRESH is calibrated
on the fp8 draw) and therefore issued no verdict (`verdicts_at_thresh: {}`).

## Rule (documented in the record; the gate enforces it, nothing is tuned)

The fp8 THRESH does not transfer to a format-changing arm by construction: the fp4v
draw's e8m0 scale bytes put the scores at ~1.8e4 (one f32 ulp ~2e-3) while the
format's own quantization granularity is 512 in the arena's value units — a different
device-rounding floor than the fp8 margins were measured against. Instead of retuning,
the fp4v tolerance is **one quantization step of the format at the observed magnitude,
expressed in the units the oracle compares in**:

    step(plane) = 2^(b-127) * delta(|v_obs| / 2^(b-127))

b = the e8m0 byte of the block holding the plane's observed max |v_obs|, read from the
run's own writeback arena; delta = the gap to the adjacent magnitude in the certified
e2m1 table {0, 1/2, 1, 3/2, 2, 3, 4, 6} (oracle.E2M1_VALUES, the Lean-certified widen
table). For this draw: b = 135 (scale 256), |v_obs| = 1536 = 6 x 256, delta = 2
(both planes) → **step = 512** in K and in V units. ts2.out and far.out are
(sigmoid-gated) weighted (un)sums of V, so 512 is directly their comparison unit
(observed max|out| 1471.25 <= max|V| 1536). far_m gets the score-unit step
step_K * max|f16(q)| * ts2_SCALE32 = 512 x 31.140625 x 0.0883883461356163 =
1409.2637907862663 (q is authored N(0, 6^2) by the fixture, gen_inputs QA_SCALE = 6.0).
far_l has no format step in normalizer units; it is checked against its staged f32
accumulation-order class (all elements <= 4096 f32 ulps — the diagnostic's existing
class, not a tuned number; observed max = 55.5 ulps). far_end stays integral-exact;
the writer stays byte-exact (the one leg where bit-equality IS the metric).

A record is **in draw** for the fp4v draw iff its draw identity — the same five fields
the fp8 gate compares (`chain_metric.draw_check`): program_sha256, writeback_sha256,
layer, tokens, context, pool — equals the documented fp4v draw (program
`54d9c836…b4ec3`, writeback `31c746bd…d9c`, L7, 128/1280/1280, name `fp4v`), AND its
thresholds reproduce from the arena bytes under the formula above (the gate
recomputes them; a record carrying a retuned threshold is refused by name), AND its
raw numbers and verdicts reproduce from the run raws against oracle.py rev-4
(sha 5a533f44…17851, imported verbatim, unmodified).

## Results (fresh smoke run on the APU, this worktree)

- Smoke: writer **BYTE-EXACT**, n_diff 0, writeback sha256 `31c746bd…d9c` reproduced,
  256/256 slots, decoded_max_abs 0.0; all four stages rc 0; reader residuals identical
  to the adjudicated record (ts2.out 0.1396484375).
- Step fractions: ts2.out max_abs / step_V = **2.7275e-4 of one f4 step** (mean_abs
  7.38e-6; 53 elements over 1e-2, all at the adjudicated near-tie pairs; NaN pattern
  clean); far.out 1.91e-6; far.m 1.39e-6; far_l 55.5 f32 ulps; far_end 128/128 exact.
- Verdicts at the derived thresholds: **writer BYTE-EXACT, far PASS, ts2 ACCEPT**.
- The unchanged fp8 calibration gate still REFUSES this same record by name
  (CALIBRATION_DRAW_MISMATCH) — correct: the fp8 THRESH does not cover this draw.
- Negative test: a copy of the record with ts2.out threshold loosened to 513.0 is
  refused `THRESHOLD_NOT_DERIVED` (exit 1); the gate passes the record as-is (exit 0).
- Regeneration is idempotent: `python3 work/rescore_fp4v_calibrated.py` reproduces the
  record byte-identical (sha256 `516c76b8…5b3`).

## Files

- `records/rescore-fp4v-calibrated.json` — the calibrated record (derivation + inputs,
  raw numbers per buffer, step fractions, verdicts, both gate outputs).
- `work/rescore_fp4v_calibrated.py` — regenerates the record from the run raws +
  oracle rev-4 + the formula.
- `work/gate_fp4v_calibrated.py` — runs the draw gate against the record by name
  (fp8 gate refusal + fp4v in-draw + threshold reproduction + verdict reproduction).
- `work/kernel-map.fp4v-own.json` — kernel map (fp4cal worktree paths).
- `work/l1/runs/chain3/fp4v-L7-identity/` — the smoke run (results JSON + logs
  committed; the .raw buffers live here, uncommitted — same convention as the ts2
  lane, whose run raws were likewise not committed; the record binds the arena by
  sha256 and carries the recomputed raw numbers).

Boundaries honoured: no card, no service, no deploy; oracle.py and the ts2 lane's
records untouched; no threshold loosened (the fp4v tolerance is derived from the
format's own quantization step and the gate recomputes it).
