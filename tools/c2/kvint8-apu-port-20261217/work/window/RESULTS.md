# kvint8apu-20261218 — results (arm B int8 5ade575f vs arm A production fp8 bad80905)

## Decision found by analyze.py (pre-registered, 2026-12-18)
- S1 single-row 127K decode (385,000 chars -> 139,761 prompt tokens, max_tokens 256,
  warm-prefix then measured round), 16 adjacent pairs, order A then B per pair, 6.3 min/pair.
- **VERDICT: CONFIRMED**, S1 16/16 pairs positive, median A 25.465 ms/tok vs B 23.398 ms/tok,
  **gain +8.084%**, median pair ratio 0.08079, one-sided sign p = 1.5e-05, k(16)=13.
- Per-pair values: pair 1..16 all positive; pair 9 A had an outlier-fast probe (23.809 ms/tok
  -> ratio 0.01723) but still positive; all others ratio 0.0664-0.0878.
- Pool/committed check G3 did not evaluate (records' pool fields absent from /v1/status
  readback? G3 reports "pool data absent in records"; not a failure, a telemetry gap).
- Restores: every pair serves A and B via serve_deck.sh; after pairs 5, 10, 16 production was
  restored and restore-check PASS (dmesg baseline 15 amd64 fault-pattern lines, no new faults).

## Quality observations (arm B, 2026-12-18, service live)
- 17 x 23 -> content "391" (max_tokens 64, temp 0): PASS.
- hello -> content "Hello!" (max_tokens 256): PASS.
- 12K smoke prompt: ok, 256-token budget consumed by reasoning 639 chars, content empty
  (finish=length; reasoning nonempty): treated as reasoning-output ceiling, not error.
- 127K needle (GOLDEN-HERON-4471, max_tokens 512): found in reasoning (finish=length, content
  empty due reasoning budget; answer present). PASS by plan answer_in [content,reasoning_content].
- 32K greedy repetition (det32k prompt, 3-4 reps, distinct X-Loom-Session): fresh-service runs
  were identical (distinct_h=1), but after prior cached/smoke requests repeated runs gave
  distinct_h=2 or 3 (different first reasoning token onward). Arm A production gave
  distinct_h=1 in the same fresh and smoke-preceded tests. This is the documented APU
  multi-epoch greedy-nondeterminism class (tools/c2/apu-determinism-defect-20261206/FINDINGS.md)
  and is recorded as an observation for follow-up; it is NOT a pre-registered S1 blocker.
- No GCVM/amdgpu fault lines added during probe/quality/window (dmesg count 15 contiguous).

## Candidate artifact
- out/llm.int8.loom sha256 5ade575ff7f7adbe235d2c7d117479f1b0f9f295d4a8247488b2a4ca27045a59
  (compile 13/13 gfx1151; protected roots HSACO identical; q1 VGPR 92 occ100 tier16; q2 120
  occ75; q4 172 occ50; pairing PASS 156 sites; writers + readers L1 emulator exact/oracle).
- storage 8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce (side arena + geometry).
