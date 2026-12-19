# apu-scaleout-mechanism-20261219 — the +8.03 % wall gain against a −4.73 % instruction delta

Card-free analysis (no window, no service, no deploy). Question: row 458 of
`lean-kernel:docs/50-OPEN-ITEMS.md` records that deployed int8 scale_out `7f5aefe6…` measured
**+8.032 % wall** at single-row 139,761 prompt tokens (16 pairs) against `5ade575f…` while q1 wave
instructions fell only **−4.73 %** — "3.2-3.9× what the delta predicts", mechanism unexplained.

Every number below is recomputed from committed artifacts by `derive.py` into
`records/analysis.json` (29 sha256-pinned inputs); `derive.py --check` fails on drift.

## 1. The measurement, restated from the round records

| window | arms (A / B) | shape | n | A / B ms·tok⁻¹ | statistic | stream-matched |
|---|---|---|---:|---:|---|---:|
| `window2` kvint8so | `5ade575f` / `7f5aefe6` | S1, 139,761 tok, 256 out, T=0 | 16 | 23.369 / 21.482 | **+8.022 %** (median of pair gains) | **0/16** |
| `window_rev` | `7f5aefe6` (2nd) / `5ade575f` (1st) | same | 8 | 21.502 / 23.377 | ratio 1.08720 vs 1.08784 | 0/8 |
| `window3` kvint8p1 | `7f5aefe6` / `71703037` (p1) | same | 16 | 21.381 / 21.375 | +0.047 % | **15/16** |
| `window4` kvint8nc | `7f5aefe6` / `bc158bb3` (nc) | S1, 10,936 tok | 16 | 12.525 / 12.476 | +0.064 % | **16/16** |

Three conventions coexist (`arithmetic.statistic_conventions`): window2 is +8.022 % (median of pair
gains), +8.075 % (difference of medians), +8.72 % (median pair ratio); window4 is +0.064 % vs
+0.391 % the same way; the pre-registered statistic is the first. One arm across windows, same shape:
`7f5aefe6` = 21.482 / 21.502 / 21.381 (spread 0.57 %), `5ade575f` = 23.369 / 23.377 (0.03 %).

## 2. The instruction×share account is arithmetically dead

- KV bytes per position per step = **17,408 B** (8 global visits × 2 planes × 1,088 B) — the window2
  plan's own `kv_bytes_per_token`, and `8 × 2 × (1024 + 64)`.
- One S1 step therefore reads **2.43296 GB** of q1 KV. At the only measured rate for this program
  (**185.49 GB/s**, §4) that is **13.116 ms** of a 21.482 ms step ⇒ q1 share **≤ 0.611**.
- Required q1 saving: **1.875 ms** = **14.29 %** of q1 time.
- Required amplification of the −4.734 % instruction delta: **3.02×** at that ceiling share; 2.72× at
  the rows=4 share (0.623); 3.85× at the stale 0.44. Row 458's "3.2-3.9×" is exactly the 0.44-0.54
  band — a *share* choice, not a mechanism datum.
- **Ceiling: 8.02 / 4.734 = 1.69× even if q1 were 100 % of the step.** At the largest admissible
  share the model predicts **−2.89 %** against a measured +8.02 %. No admissible share reproduces
  sign or size: the amplification is not "3× too big", the model is refuted.

Supporting: scale_out changes **no memory site** (`diffs/scaleout-vs-base.diff` adds and removes zero
global/LDS loads or stores; 54 sites replace the f16 dequant chain only), so bytes are identical by
construction, and q4 (occupancy 50→56 %) is **empty** in steady steps (4.7 µs launches).

## 3. The transfer function has already been measured — twice, with matched streams
| window | q1 wave instructions | Δ | `s_barrier` ops/wave-suite | wall |
|---|---:|---:|---:|---:|
| window3 (`71703037`, p1) | 2,656,560 → 2,628,504 | **−1.056 %** | 48 → **48** | **+0.047 %** |
| window4 (`bc158bb3`, nc) | 2,656,560 → 2,123,744 | **−20.057 %** | 48 → **3,168** | **+0.064 %** (10.9K tok) |

Both are stream-matched (identical greedy continuation ⇒ MoE routing, acceptance and token count
matched by construction) and both are NULL; a 3× amplification would need ~3 % wall from p1's cut and
~60 % from nc's. Measured: 0.05 % and 0.06 %.

Neither is instruction-only — p1 also changes FAR prefetch depth (an MLP lever), nc multiplies
barrier ops 66× — so each is an *upper bound on transfer*, not a calibration. That suffices for the
claim here: nothing in the campaign supports a >1 transfer, and the scale_out sites change neither
barriers, nor LDS (4,352 B), nor VGPR tier (88/96, occupancy 100 % both arms), nor bytes.

## 4. The one HAL profile is the wrong arm, the wrong regime, and cannot be scaled

`apu-profile-deep-20261218` is a `dispatch-events` capture of **`7f5aefe6`, i.e. arm B**, at
**rows=4 × ~192 K**. Recomputed from `analysis/decode_dispatches.csv` (18 steady steps against the
source's 17; medians agree to 0.05 %):

- **8 q1 dispatches per step** (the 8 global layer visits of 48; the other 40 are SWA at a 1024
  window), **9.01 ms each**, 72.08 ms/step = **62.34 %** of a 115.63 ms step, queue gaps 0.74 %;
  13.3697 GB/step ÷ 72.08 ms = **185.49 GB/s** (the source prints 185.7, 0.1 % apart).
- Steady kernels are the `_r4`/`_r2` (rows>1) family; `_r1` variants plus productive drafting run at
  rows=1, so scaling this capture to S1 **overshoots** (13.12 + 45.7/4 = 24.5 ms vs 21.482 measured):
  the S1 q1 share is bounded, not measured. The bundle itself stayed on strix (45 MB, not
  committed); the committed `analysis/decode_dispatches.csv` is what this record reads. **No capture
  of `5ade575f` exists** — 11 `.irpf` files are committed in this tree, none from this campaign, and
  `lean-kernel` carries none — so row 458's missing number is still missing for one of the two arms.

## 5. The confound: every pair compares two different continuations

Each arm is deterministic (`5ade575f` produced reasoning sha `05d0080e…` in 16/16 and 8/8 rounds,
`7f5aefe6` produced `77e0ada6…` every round), and **the two streams differ in every pair**. The 16
"pairs" are 16 repeated timings of one stream pair: n_eff = 1 for anything stream-dependent, and
p = 1.5e-05 quantifies timing repeatability, not arm independence. Reversal reproduces the ratio but
replays the same two shas, so order counterbalancing cannot address this axis.

Quantified: at rows=1 drafting is active, ms/tok = per-iteration / (1 + k_accepted); with equal
per-iteration cost **(1+k_B) = (A/B)(1+k_A)**: k_A = 0.30 ⇒ k_B = 0.414; k_A = 0.35 ⇒ k_B = 0.469.
A shift of **~0.11 accepted drafts per token** — an ordinary difference between two 256-token greedy
continuations — reproduces the whole 8.7 % with zero code effect. `k` is in **no committed record** (no
round record carries an acceptance field; the captured `/v1/status` has no such counter). Second
candidate: different expert ids per token — same byte count, different DRAM locality on a shared
unified-memory part; also unmeasured.

## 6. Verdict — **unresolved**

- The instruction×share account is **refuted**: arithmetically (§2) and empirically (§3).
- The mechanism is not "amplification of a 4.73 % cut". It is either a code effect invisible to
  instruction counts (achieved-bandwidth/MLP on q1 at rows=1 — the q1-only story needs **216.4 GB/s**,
  +16.7 % over the measured 185.49) or a stream-correlated confound never measured. What stands:
  `5ade575f` is reproducibly **8.7 % slower on the stream it itself produces**, in both serve orders,
  with 0.03-0.57 % cross-window spread — a property of the pair (program, its own continuation), not
  of the code delta alone.

## 7. The one measurement that settles it

**One window: S1/139,761-token paired `dispatch-events` capture of both arms, one prompt.** A capture
yields all three missing numbers at once: q1 ms/token per arm; decode iterations per round (⇒
accepted drafts per token = 256/n_iter − 1, which prices the acceptance account directly); and the
non-q1 device sum per arm. Flags as in the deep profile:
`--device_profiling_mode=dispatch-events,executable-metadata,queue-events
--device_profiling_flush_interval_ms=200` (`executable-traces` is UNIMPLEMENTED on 0.3.0).

Pre-registered decision rule: iterations/token within 1 % *and* q1 ms/token differing ≥10 % ⇒
bandwidth-efficiency account live; iterations differing ~8 % ⇒ acceptance is the whole effect and the
wall claim must be restated as stream-conditional.

Cost and discipline: 2 serves, 2 captures, 2 warm rounds (~7 s decode each with a cached prefix;
ttft 0.749 s measured) — **~20 min wall**, ~50 MB per bundle kept on strix, not committed. One
`loom-serve` per device, serialized: stop `loom-serve-apu`, serve A, capture, serve B, capture,
restore production (`7f5aefe6`, deck `6db07d0a`, storage `8d386b65`), then verify the program-sha
read-back, `registration: ready`, a 391 completion probe and dmesg fault count == baseline.

## 8. Limits

Emulator evidence is admissible as counts only: the gfx1151 tick span moved **−0.96 %** against a
measured +8.03 % wall, and the FAR census (`deep-q1-far-20261218`) calls the loop issue/ALU-dominated
*on counts* (78.5 % vector+scalar vs 1.2 % global; 2 `s_barrier` per FAR page) while declining to
claim anything about cycles or DRAM. The two views of one kernel therefore disagree on whether it is
issue- or byte-bound at rows=4, and both are for the wrong regime (the census is a 16 MiB fixture, not
a GiB-scale arena). Nothing here re-measures the card. This record is campaign-local: no figure is in
`gate/measurements.json`, so none may enter a verdict-bearing document without a gate entry (§9b).

## Friction
Unclear directions:   the brief's "3.2-3.9× amplification" reproduces only from the stale 0.44-0.54
                      share; with the measured 0.623 it is 2.72×, and any admissible share refutes
                      the model (§2). I report all three and name the statistic.
Surprising defaults:  window2's arm A is `5ade575f` and arm B is `7f5aefe6`, so the profile we have
                      (`apu-profile-deep`) is of window2's **candidate**, not its control — "the
                      deployed program" is one generation late. `work/opt4/REPORT.md` also labels
                      its own base as scale_out; without its note, 2,656,560 reads as `5ade575f`.
Missing tooling:      no harness field carries draft acceptance; the only route is a capture plus
                      `completion_tokens / n_iterations`. `compare_p1.json` / `compare_nc.json` hold
                      comparator results only, so instruction *and barrier* deltas had to be read
                      from `mix_table.json`.

## Pre-existing findings
- `work/opt2/REPORT.md` recommends its candidate for "a pre-registered APU window (decode, 4×33K
  family)"; `plan.json` ran S1 139,761 tokens, and no 4×33K follow-up exists.
- Round records in all four windows carry no acceptance, iteration or per-kernel field, so every
  window's mechanism question is unanswerable from its own record.
- `apu-profile-deep-20261218/REPORT.md` reports 17 steady steps; the committed CSV yields 18 by that
  anchor's own rule (0.05 % on the medians, no verdict change). `work/window3/records` has one round
  whose stream differs from the other 15 (`dcf5963b`): the "deterministic" arm is not perfectly
  deterministic across rounds.