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

## Errata 2026-12-11 (evidence loss + record-vs-bytes mismatch)
Full record: records/errata-20261211.json.
- work/compile/ (6 hsacos: base/fused/par x gfx1151/gfx1201) and work/runs/ (16 bridge runs) were never committed; the loopctl2 worktree holding them was deleted 2026-12-11T03:20Z-03:29Z (22:20-22:29 EST Dec 10) in a mass worktree cleanup that also took /home/austinsr/loom (loom-compile SDK venv) and the venus guest harness. The artifacts are unrecoverable (no git object — nothing was ever staged; no disk copy on open-terminal or casper; no btrfs snapshot; no pushed branch). Fingerprint: surviving /home/austinsr/wt carries 2026-12-09 10:34:17 mtimes — it was restored from a Dec 9 snapshot via mtime-preserving copy, not rm -rf'd; the deletion mechanism is unidentified (investigation filed).
- fused-gfx1151: at 2026-12-11 03:20 the on-disk file measured c8c60f2f... — the base-gfx1201 bytes — not the recorded 982fb72c.... The recorded value stands: it is independently corroborated by the L3 record (which carries its own 15:10/15:23 erratum) and by the 4/4 compile-time cross-check above. The artifact was overwritten after verification, same family as the apu-night jobB single-root recompile probe (now committed under tools/c2/apu-night-20261210/work/jobB/).
- What a committed agent can still re-verify: the source .loom modules (committed, sha256 re-verified), the L1 gate verdicts (records/l1-gate.json), the 3-arm census (records/census.json), G1/G2 at t=4/64 (lane commit 4644a0d2). Byte-level hsaco re-verification is blocked until loom-compile is restored (investigation: loom-worktree-mass-deletion-20261211).
- Hygiene: when work/ artifacts ARE the verification path, commit them in the lane commit — recorded shas alone do not survive a mass worktree cleanup.

## L5 fix 2026-12-11: max_subgroups_per_simd null-in-record, 16-on-recompile (investigation 2a4b5ccb)
- Cause: the record's `resources` block was hand-transcribed from raw `--compile-report=details` reports that were never committed, and the transcription dropped the `max_subgroups_per_simd` line — it read null in the record, 16 in every report. Not an SDK defect: the field is populated in `target_resources` of BOTH summary and details reports, with no extra flag or env var, in both the pinned 0.2.0 and the 0.3.0 compiler, host-side only (no serve/device). 1dabaff had repopulated the value; this section commits the ground truth so it cannot drop again.
- Determinism (records/compile-determinism-20261211.json): two full recompiles (3 modules x 2 targets) a minute apart (02:34:01 / 02:35:02 EST), same command, same sources — six HSACO shas byte-identical to each other and to records/compile.json; the six raw report JSONs byte-identical across runs; 0 differences and 0 nulls across all 24 entries x 12 fields; `max_subgroups_per_simd` = 16 in all 24.
- Record path: raw reports + hsacos committed under `records/compile-reports/`; `work/extract_resources.py` derives `records/compile.json` `resources` from them with a fixed 13-field key list, fail-closed on any missing/null field (proven: nulling the field in a report makes `--check` exit 1); the committed record's 14 blocks are byte-unchanged, `resources_source` added.
- Note: the APU-serve venv (`/home/austinsr/loom/.venv`, hrx-loom 0.2.0) named by the record is what ran these compiles; it was listed as deleted in the erratum but is present and its artifacts reproduce the recorded shas byte-for-byte, which is the compiler-identity proof.
