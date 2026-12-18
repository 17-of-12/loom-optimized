# kvint8p1-20261218 — results (arm B p1 candidate 71703037 vs arm A production scale_out 7f5aefe6)

## Decision (pre-registered, analyze.py on records/records.jsonl, 103 records, 32 round records)
- S1 single-row 127K decode (385,000 chars -> 139,761 prompt tokens, max_tokens 256, warm prefix then
  measured round), 16 adjacent pairs, order A then B, measured 2026-12-18 10:28-11:39 UTC on strix-play.
- Precommit `cb9b78976bdbb221dbb6faa59057a6fdfbdab9c2` (2026-12-18T10:28:09Z); 0 round records predate it.
- **VERDICT: NULL** (falsifier a_null: |median gain| < 1% with n >= 16). P1 false, P2 false.
  A median 21.381 ms/tok, B median 21.375 ms/tok, **gain +0.047%** (median d +0.010 ms,
  median pair ratio 0.00047), one-sided sign p = 0.40181 (two-sided 0.80362), k(16)=13, bar 1%.
  Sign: 9 positive, 6 negative, 1 tie — sign_pos 9 < k 13 (the pre-registered NO-SIGN condition
  also holds; analyze.py's verdict is NULL, the a_null falsifier).
  Drift small: A first/second half 21.391/21.371, B 21.375/21.416.
- **p1 (q1 FAR pipeline depth 3->1) is NOT PROMOTED. Production stays 7f5aefe6.**
- Per-pair (GATE.txt table, A ms/tok / B ms/tok / d ms / gain):

| pair | A ms/tok | B ms/tok | d ms | gain |
|---|---|---|---|---|
| 1 | 21.469 | 21.395 | +0.074 | +0.345% |
| 2 | 21.375 | 21.375 | 0.000 | 0.000% (tie) |
| 3 | 21.387 | 21.340 | +0.047 | +0.220% |
| 4 | 21.379 | 21.434 | -0.055 | -0.257% |
| 5 | 21.504 | 21.320 | +0.184 | +0.856% |
| 6 | 21.383 | 21.363 | +0.020 | +0.094% |
| 7 | 21.395 | 21.383 | +0.012 | +0.056% |
| 8 | 21.484 | 21.375 | +0.109 | +0.507% |
| 9 | 21.371 | 21.363 | +0.008 | +0.037% |
| 10 | 21.504 | 21.508 | -0.004 | -0.019% |
| 11 | 21.379 | 21.461 | -0.082 | -0.384% |
| 12 | 21.371 | 21.508 | -0.137 | -0.640% |
| 13 | 21.402 | 21.336 | +0.066 | +0.310% |
| 14 | 21.352 | 21.801 | -0.449 | -2.104% (outlier B round) |
| 15 | 21.359 | 21.371 | -0.012 | -0.055% |
| 16 | 21.359 | 21.340 | +0.020 | +0.091% |

  Per-pair gains span -2.104% .. +0.856%; every pair except 14 is inside +/-0.9%. The window's
  measurement floor is ~0.05 ms/tok of pair-to-pair noise on a ~21.4 ms/tok base (0.23%); the
  pre-registered +1..+2% prediction sits below the detectable band at this noise level with n=16.
- Gates (records/GATE.txt): G1_SHA PASS (32 round records, 0 predate precommit); G2_PAIRING PASS
  (16 complete valid pairs of 16 required, 0 orphan); G3_POOL **PASS with values** — arm A committed
  median 27,081,981,952 B, arm B committed median 27,081,981,952 B, 0 B values outside the
  pre-registered +/-5 %, memory_bytes seen 64gib — the value the amended measurement_geometry predicts
  for both arms at 17,408 B/token on the same storage. The gate had read "pool data absent" (the
  flat-vs-nested key bug fixed post-window in amendment-2 and in the shared analyze.py); the pre-fix
  gate file is archived at records/GATE-pre-g3fix-20261218.txt and every other line of
  records/GATE.txt, including the VERDICT line, is byte-identical to it;
  G4_RESTORE PASS (4 restore/verify-live records at/after last round 11:39:05Z, 4 verified).

## Candidate under test (arm B)
- p1 = opt4 V-P1: q1 FAR loop `%sp_pdepth = index.constant 3` -> `1`, one site on top of the
  deployed scale_out program. Source sha `71703037531c75f4276c9b09962e4cc4f9d6a68aca32f4dcbe95c39b0436872c`,
  hsaco `0e9142c2779a9e1d…`, 8,077,502 B; storage unchanged `8d386b65…`.
- Static evidence (work/opt4/REPORT.md): q1 emulator wave instructions 2,656,560 -> 2,628,504
  (-1.06%), s_delay_alu 187,304 -> 178,040, VGPR 88/rounded96 occ100 tier16 spill0 LDS 4,352,
  L1 PASS with bit-identical outputs (pm/pl/po hashes equal to base). Recompile-deterministic.
- Quick correctness: serve-correctness probes per serve, 17x23 -> 391 on every serve of both arms
  (records/serve-correctness-{A,B}-*.json); no quality battery in this marginal window (plan: S1 only).

## Interpretation
- The -1.06% dynamic instruction reduction in the q1 FAR loop does not surface as a decode-speed
  difference at the 127K single-row shape: median +0.047% (p=0.40 one-sided), sign 9/6/1. The FAR
  loop is ~3 executions per dispatch against ~1,560 NEAR page iterations (opt4 mix analysis), so a
  1% q1 instruction cut is bounded well below the 1% bar at this shape by construction.
- Recorded stop reason: NULL (a_null). p1 remains a valid compile+L1 artifact but has no measured
  end-to-end gain; do not deploy. The opt4 LDS-staging lever (~15% q1 scale-path instruction upside)
  is unaffected by this result but stays unpriced without a card window of its own.

## Amendments (no decision-rule, threshold, prompt, arm-pin or validity-rule change)
- amendment-1 (2026-12-18T10:35:15Z, commit e82b94f7): documentation text correction only — the
  copied plan's S1 shape string, restore_steps, G4/G5 text and measurement_geometry text still
  carried window2 arm names; corrected to 7f5aefe6 vs 71703037. Prompts, arms, pins, statistic,
  thresholds, validity and decision rule unchanged.
- amendment-2 (2026-12-18T12:41:53Z, post-window, analyzer input parsing only): `analyze.py`'s
  `pool_committed()` read only the flat `committed` / `committed_bytes` pool keys while driver.py
  records the /v1/status snapshot nested (`pool_after.retained.committed_bytes`), so G3_POOL passed
  by absence on every real record; `--selftest` part (2) also crashed `KeyError: 'service'`. The
  analyzer is now byte-identical to the patched window2 copy (md5 `7e55b4f7d8ddb25c83e2681fe9bc38d9`)
  and reports `SELFTEST: ALL EXPECTATIONS MET`. Re-running it on this window's untouched records
  yields the G3 values quoted above; the verdict and all other gate lines are unchanged.

## Restore (every exit path; verified)
- run.sh pair loop completed 16/16 (rc=0, 11:39:15Z); EXIT trap fired 11:39:18Z and ran the
  restore path ("state not finalized; emergency rollback engaged" — see Pre-existing findings;
  window2's trap logged the same line on its clean rc=0 exit): serve_deck with the frozen
  production deck, poll-registration ready in 0.3 s (commands=289 kernels=4642 errors=0),
  verify-live PASS program `7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe`,
  probe 17x23 -> 391, second verify-only pass at 11:39:37Z.
- Closeout read-back (2026-12-18 11:40-11:42 UTC, ssh, read-only): llm.loom `7f5aefe6…` (exact match),
  storage.loom `8d386b65…` (exact match), deck `6db07d0a…` (exact match),
  `systemctl is-active loom-serve-apu loom-pool-guard-apu` -> active/active,
  /v1/models id `inkling-apu-pool64-d3-rebased`, completion 17x23 -> '391',
  dmesg amdgpu fault count 15 (= baseline). Post-soak re-read 12:09:48Z: llm.loom still
  `7f5aefe6…`, both units active (the 4x192K soak modified nothing on disk).
- Baseline at init (records/baseline.json): dmesg amdgpu fault count 15; no new faults attributed
  to this window in the closeout reads.