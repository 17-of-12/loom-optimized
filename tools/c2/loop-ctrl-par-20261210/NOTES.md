# L2 loop-ctrl parallel fusion — NOTES (2026-12-10)

Question: does one-WG-per-token parallelism recover what bit-exactness cost (L3: +26,042 wi/tok, 18,433-tick per-WG span)? Design: P1 = rms (g_ink_concat_rms verbatim, cat to LDS) + row dots (4 items/row x 36 loop-carried dotf<32> chunks) + 4-way combine, one 256-item WG/token; P2 = g_ink_ctrl_apply verbatim; z exchanged through global (same cross-WG exchange the base chain uses, one fewer launch + one fewer cat round-trip).

## Compile (loom-compile, APU-serve venv SDK pin; gfx1151 + gfx1201)
Base/fused modules recompile byte-identical to L3 (4/4 hsaco shas = L3 records: d76587b3…/c8c60f2f…/982fb72c…/6d78b1d4…). K1 g_ink_ctrl_par on gfx1151: 24 sgpr/56 vgpr, 19,520 B LDS, 12/16 subgroups = 75% occupancy (lds-limited), 375 schedule nodes; vs fused 30/145, 38,464 B, 6/16 = 37%, 1,043; vs S2-t4_r1 20/192, 8/16 = 50%. gfx1201: same occupancy classes. (records/compile.json)

## 3-arm census (emulator gfx1151, per token; full table records/census.json)
arm    t=1      t=4/16/64  per-WG span      bytes/tok  launches
base   108,008  84,056     1 (sub-floor)    1,263,104  3
fused  134,050  134,050    18,433 (2 waves at t=64)  1,207,296  1
par    63,928   63,928     4,097 (1 wave, even t=64) 1,226,240  2
par/base = 0.592 (t=1), 0.761 (t≥4); par/fused = 0.477, T-invariant per-token wi in every arm. No crossover in t = 1..64: par is cheapest on wave-instructions at all four shapes (both arms linear in T).
Per-token mix (t≥4): P1 scalar 1,266 / vector 20,232 / lds 2,404 / global 1,258 / control 8,888 = 34,048; S1+S2 = 7,024 / 31,856 / 448 / 3,364 / 11,484 = 54,176. The cat moved global->LDS (global -63%, lds 4.4x).
D1 bound (upstream's literal 64-row grid, one WG per (row,token)): ~64 x (2,672 rms + 3,219 row) ~= 390k wi/tok = 4.6x base — 64x redundant rms per token; that is the term the 64-row grouping removes. Analytic from measured terms, not a run. t=64 row: non-gemm kernels at their boundary; the program takes the gemm branch at t>=64.

## L1 gate (project L1 class; pre-declared max|d| <= 1e-5 on z and out; oracle = staged base chain, same emulator)
t=1 (g_mv_bf16_k4608_r1) and t=16 (t4_r1) both pass (records/l1-gate.json):
- G1 cat byte-identical (0/18,432; 0/294,912) — the rms phase is verbatim; G2 apply byte-identical (K2 is S3, not a reimplementation);
- G3 max|d|: z 4.29e-6 (t=1) / 8.11e-6 (t=16), out 3.16e-6 / 6.20e-6 — margins 2.3x/1.23x (z), 3.2x/1.6x (out); t=16 z margin is thin, gate passes;
- NC1 (w_down byte 12345, an exponent-bit flip -> weight 2.64e37): base teeth 1.41e37 in z; par-vs-base on flipped inputs 4.29e-6 in z, 0.0 in out (tanh saturation) — the ulp-level difference is invisible where saturation makes it so, exactly as it must be; NC2 (cur without the zeroed block): teeth 8.49; par-vs-base 4.29e-6.
Divergence statement (only): down-row dot accumulation grouping — 4 items x 36 loop-carried dotf<32> chunks + 4-way sequential combine, vs base 5 waves x 32 chunks + 5-way sequential combine. All other arithmetic byte-identical (G1/G2 prove it on the emulator).

## Card-window verdict
Worth it. Par is the only arm cheaper than base on every scheduler-independent axis (wi -24% to -41%, bytes -2.9%, one fewer launch) and it does not pay the term that killed the bit-identical fusion (per-WG span 4,097 vs 18,433 = 4.5x shorter; 75% vs 37% occupancy; 1 wave where fused needs 2 at t=64). The tick axis is structurally biased toward base — its 3-12-tick chain span is below the model's own >=16-ticks/op floor — so the emulator cannot veto par on ticks, and on wi (the count the scheduler model does not touch) par wins at every shape. What the card must measure: (a) the 36-iteration loop-carried dotf<32> latency chain under 12/16-subgroup occupancy; (b) 9,216 x 128 B of vector LDS loads per token/plane (cat) — the model has no bank-conflict term. Break-even: par wins if K1's card cost <= base S1+S2; the work count says K1 does 63% of S1+S2's work (34,048/54,176). Unmeasured follow-up lever: 2 WGs/token (rows split) trades +5,344 wi/tok (rms twice) for ~half the critical path.

## Friction
- loom-compile report.json: per-kernel occupancy/resources live in entries[].target_resources; the top-level target_resources is the FIRST kernel only. Undocumented; had to inspect the schema.
- Bridge tick JSON has None fields (wg_span_min/start_tick) on single-wave dispatches; any aggregation must be None-tolerant (cost me a traceback).
- L3's work/compile/ is cleaned up but its record references it; the recorded artifact shas were the only verification path (sufficient — that is how determinism was re-proven).

## Pre-existing findings
- L3 record erratum: the originally recorded fused hsaco hashes were an intermediate 15:10 build; all L3 measurements used the 15:23 build (982fb72c…/6d78b1d4…). The record now carries both.
- The base chain's tick span sits below the emulator's per-op floor at every measured shape: for this kernel family the wi axis is the reliable one; ticks discriminate only between one-WG-per-token designs (F1 vs P1).
- wave_instructions is the throughput plugin's per-dispatch total over all waves, not per-wave.
