# kvint8p1-20261218 — window 3 report

- Plan: `plan.json` (window kvint8p1-20261218, prereg-v2, amendment-1 doc-text-only), precommit
  `cb9b78976bdbb221dbb6faa59057a6fdfbdab9c2` (2026-12-18T10:28:09Z), marker commit `02bfedb3`,
  amendment commit `e82b94f7`.
- Arms: A = live production scale_out int8 `7f5aefe6f9d1…` (package `Inkling-attnv2-pool64`, deck
  `inkling-apu-pool64-d3-rebased`, sha `6db07d0a…`, 64gib, storage `8d386b65…`);
  B = p1 candidate `71703037531c…` (scale_out + q1 FAR pdepth 3→1, deck
  `inkling-apu-pool64-int8p1`, sha `4d35217c…`, 64gib, same storage). p1 was NOT deployed.
- Measurement: S1 single-row 127K (139,761 prompt tokens, max_tokens 256), 16 adjacent pairs,
  A then B, warm prefix + measured round; driver.py + byte-copied analyze.py (s52 primitives).
  103 records, 32 round records, measured 10:28-11:39 UTC. Analysis: `records/GATE.txt`.
- **VERDICT: NULL** — planned bar 1%, k(16)=13. A median 21.381 ms/tok, B median 21.375 ms/tok,
  gain +0.047% (d median +0.010 ms), one-sided p = 0.40181, sign 9+/6−/1 tie, drift ≤0.041 ms.
  Per-pair gains −2.104%..+0.856% (only pair 14 outside ±0.9%). Falsifier a_null fired.
- **p1 NOT PROMOTED. Production remains 7f5aefe6** (scale_out int8, window2 CONFIRMED +8.032%).
- Gates: G1_SHA PASS (0/32 rounds predate precommit); G2_PAIRING PASS (16/16, 0 orphan);
  G3_POOL PASS **with values** after the amendment-2 analyzer fix (arm A committed median
  27,081,981,952 B, arm B 27,081,981,952 B, 0 B values outside +/-5 %; it had read "pool data
  absent from round records", the flat-vs-nested key bug shared with window2);
  G4_RESTORE PASS (4 restore/verify-live records ≥ last round, 4 verified).
- Restore: trap at 11:39:18Z served the frozen production deck, registration ready 0.3 s,
  verify-live PASS `7f5aefe6f9d1…`, probe 391, verify-only pass 11:39:37Z. Closeout ssh
  read-back: llm `7f5aefe6…` / storage `8d386b65…` / deck `6db07d0a…` all exact, units
  active/active, /v1/models `inkling-apu-pool64-d3-rebased`, 17x23 -> '391', dmesg faults 15
  (= baseline 15; restore records carry dmesg_not_worse_than_baseline=true).
- Static evidence for B (work/opt4/REPORT.md): q1 wave instr 2,656,560 -> 2,628,504 (−1.06%),
  L1 PASS bit-identical outputs, compile gates VGPR 88/occ100/tier16/spill0, recompile-
  deterministic. The measured NULL says the −1.06% FAR-loop instruction cut is below the
  decode-speed noise floor at this shape (FAR loop ~3 executions vs ~1,560 NEAR iterations).

## Friction
Unclear directions: none — the window ran the pre-registered schedule without deviation.
Surprising defaults: (1) run.sh's trap logs "state not finalized; emergency rollback engaged"
even on a clean rc=0 run — driver.py's ExitPath.finalize is not invoked for the `pair` phase and
write_state("final") exists only on the RESTORE-FAILED path, so state.json never exists on the
happy path (window2's trap logged the identical line; the restore path is idempotent and the
outcome was double-verified, but the alarming message on success is misleading); (2) every warm
round is rejected (cached=0, ttft ~91 s > 65.1 s) in all three windows — the warm request is by
construction the cold one; measured rounds are unaffected (wall ~7 s) but the warm records are
dead weight in the verdict path.
Missing tooling: driver does not write a final state marker on a clean schedule completion, so
the trap cannot distinguish "finished, restore anyway" from "died mid-window"; G3 pool fields are
absent from round records (telemetry gap carried over from window2, gate passes on absence).

## Pre-existing findings
- `work/window/run.sh:114` still lacks `--series S1` in its pair loop (fixed only in window2/3
  copies); window1 was run manually around it.
- Warm-round validity check (cached ≥ prompt_tokens AND ttft ≤ first_seconds) can never pass for
  the warm request itself at 127K: 32/32 warm records invalid in window3, 32/33 in window2,
  31/32 in window1. Pre-registered first_seconds 65.1 s is the conservative anchor; measured
  cold ttft is ~91 s on this service.
- l1-reader manifest pins an older `kernel.hsaco` (`17b5011f…`) than deployed production;
  two baseline program shas (`adf6f0d0…`, `0d5b2b20…`) in l1-opt-variants vs l1-reader-int8
  (carried from window2 report).
- `compare_q1.py` tolerances are absolute-dominated (pl/po 1e-2 abs vs values ~0.1-0.3).
- Deployed `all` variant carries known +2.41% executed-instruction cost on q1 fixture (prior opt
  report); scale_out removes it (window2).
- `q1_far_sharepos` was a codegen no-op yet remains in the deployed program source.
- `analyze.py --selftest` is half-broken since the s52 copy, identically in window2 and
  window3 (byte-identical code region, verified by diff): part (1) passes — the s52 prior
  window's records reproduce its published PASS verdict with 0 result mismatches (re-run
  2026-12-18); part (2)'s synthetic cases used to crash `KeyError: 'service'` because neither this
  window's nor window2's plan.json carries a `service` section — the same read also made G3_POOL
  pass by absence on real records (it looked for flat `committed` keys while driver.py writes the
  /v1/status snapshot nested under `retained`). Fixed post-window (this window's amendment-2 /
  window2's amendment-3, one shared patched file, md5 `7e55b4f7d8ddb25c83e2681fe9bc38d9`): the
  pool reader now parses both shapes, `_production_sha()` falls back to `arms.A.program_sha256`,
  the synthetic windows take their row count and arm values from the plan, and the G3 rules have
  their own fixtures, so `--selftest` now prints `SELFTEST: ALL EXPECTATIONS MET` in both windows
  and this window's G3 reports 27,081,981,952 B committed on both arms (verdict unchanged).
  Also `PRIOR_WINDOW_DEFAULT` (analyze.py:571) points at `work/apu-spanl1-lds-20261203` (does not
  exist); the real tree `tools/c2/apu-spanl1-lds-20261203` works via `--prior-window` — left
  as-is, it costs nothing but still misleads a bare `--selftest`. Remaining, left alone because it
  is the decision rule itself: `verdict_prereg` hardcodes the NULL threshold at 2.5 % while this
  plan pre-registers `a_null` at 1 % — the measured +0.047 % reads NULL under either.
