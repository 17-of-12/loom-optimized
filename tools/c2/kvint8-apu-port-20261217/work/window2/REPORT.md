# kvint8so-20261218 — window 2 report

- Plan: `plan.json` (window kvint8so-20261218, prereg-v1-scaleout with amendments 1-2), precommit
  `25ce1bba15f7a898a4ef56038ddf56a3e14d9e00` (2026-12-18T09:11:39Z), marker commit
  `14d80fbe83b6e87352fa2a912856e1d1b3670787`.
- Arms: A = live production int8 KV `5ade575ff7f7…` (package `Inkling-attnv2-pool64`, deck
  `inkling-apu-pool64-d3-rebased`, sha `6db07d0a…`, 64gib); B = scale_out int8 `7f5aefe6f9d1…`
  (package `Inkling-attnv2-pool64-kvint8so`, deck `inkling-apu-pool64-int8so`, sha `db1dfcce…`, 64gib).
- Measurement: S1 single-row 127K, 16 adjacent pairs, A then B; warm prefix + measured decode; driver
  `driver.py` + byte-copied analyzer `analyze.py` (s52 decision primitives). 111 records, 32 round
  records; analysis output `records/GATE-int8so-20261218.txt`.
- Verdict: CONFIRMED, 16/16 positive, median A 23.369 ms/tok, B 21.482 ms/tok, gain +8.032%
  (median pair ratio 0.08022), one-sided p=1.5e-05, bar 1%. Gates G1/G2/G4 PASS; G3 PASS **with
  values** after the amendment-3 analyzer fix (arm A and arm B committed median 27,081,981,952 B,
  0 B values outside +/-5 %; it had reported "pool data absent in the records available so far");
- Restore: final rollback at 10:26:14Z, serve_deck OK, registration ready 0.3 s, verify-live PASS
  program 5ade575ff7f7, probe 391, units active, dmesg faults 15 baseline.
- Amendments: amendment-1 fixed run.sh missing `--series S1` before any valid measured round;
  amendment-2 handled transient ssh reset aborting pair 8 before B (orphan A archived/removed,
  resumed pairs 8..16, no decision-rule change).
- Candidate provenance: `work/opt2/REPORT.md` (transform `kvint8_scaleout.py`, L1 q1 PASS, q1 wave
  instructions 2,788,584 -> 2,656,560, compile table `work/opt2/records/compile-table.json`);
  generator `gen_kvint8_apu.py --opt-variant all_scaleout` reproduces `out/llm.int8so.loom` exactly
  (sha 7f5aefe6…); storage unchanged 8d386b65…; full gen compile 13/13, 0 failures, q1 LDS 4352.

## Friction
Unclear directions: none.
Surprising defaults: run.sh's pre-registered pair command omitted `--series S1` and failed pair 1
before any measured round; ssh transport had a transient connection reset at pair 8 that also broke
the emergency restore; driver treats ssh error text as a sha mismatch (`got: kex_exchange...`).
Missing tooling: no automatic retry on ssh transport errors in driver.Box; a pair abort leaves orphan
round records that must be archived/filtered manually.

## Pre-existing findings
- `work/window/run.sh:114` still lacks `--series S1` in its pair loop (window1 was run manually); same
  defect fixed only in window2 amendment-1.
- `work/l1-reader` manifest pins an older `kernel.hsaco` (`17b5011f…`) than deployed 5ade575f; two
  baseline program shas (`adf6f0d0…`, `0d5b2b20…`) in l1-opt-variants vs l1-reader-int8.
- `compare_q1.py` tolerances are absolute-dominated (pl/po 1e-2 abs vs values ~0.1-0.3).
- Deployed `all` variant carries known +2.41% executed-instruction cost on q1 fixture (prior opt
  report); scale_out removes it.
- `q1_far_sharepos` was a codegen no-op yet remains in the deployed program source.
- `analyze.py` (this window's copy and window3's are byte-identical, both ported from
  `work/s52-q011t-v2-20261212/`) read pool data only from flat `committed` / `committed_bytes`
  keys while `driver.py` writes the /v1/status snapshot nested under `retained`, so G3_POOL passed
  by absence on every real record; its `--selftest` part (2) also crashed with `KeyError:
  'service'` because prereg-v2 plans have no `service` section. Both fixed post-window (this
  window's amendment-3 / window3's amendment-2, one patched file, md5 `7e55b4f7d8ddb25c83e2681fe9bc38d9`,
  now `SELFTEST: ALL EXPECTATIONS MET`); the verdicts in both windows are unchanged. One
  residual left as-is because it is the decision rule itself: `verdict_prereg` hardcodes the NULL
  threshold at 2.5 % while both plans pre-register `a_null` at 1 % — window2's +8.032 % (CONFIRMED)
  and window3's +0.047 % (NULL) read the same verdict under either threshold.
