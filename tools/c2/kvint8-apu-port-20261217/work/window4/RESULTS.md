# kvint8nc-short-20261218 — results (arm B opt5 nc bc158bb3 vs arm A production scale_out 7f5aefe6)

## Decision (pre-registered, analyze.py on records/records.jsonl, 103 records, 32 round records)
- S1 single-row SHORT-context decode: pinned 30,000-char prompt (10,936 tokens, prompts/k10.json
  sha256 84e9fec2…55a6), max_tokens 256, T=0, one warm round + one measured round per arm per
  pair, 16 adjacent pairs, order A then B, measured 2026-12-18 13:29:28-13:52:14 UTC on strix-play
  (22.8 min wall, 64 measured/warm requests + 32 serve swaps).
- **VERDICT: NULL** (falsifier a: |median gain| < bar with n >= 16). 10/16 pairs positive.
  A median 12.525 ms/tok (79.84 tok/s), B median 12.476 ms/tok (80.15 tok/s).
  Pre-registered statistic median(d)/median(A) = 0.008/12.525 = **gain +0.064 %** vs bar 1 % -> P1 false;
  sign_pos 10 < k(16)=13 -> P2 false; one-sided p = 0.227249 (exact binom_sf(10,16); the
  analyzer prints the one-sided value only — min(1, 2p) = 0.454498 two-sided is derived here
  from the plan's p_reported rule, not printed by analyze.py).
  Median pair ratio (1 - B/A) = 0.00064. Band [-10 %, +50 %]: inside, so not OUT-OF-BAND.
  Drift small and arm-local: A first/second half 12.485/12.572 ms/tok (+0.70 %), B 12.476/12.473.
- Interpretation: the q1 NEAR-path LDS staging removes 20.06 % of q1 wave instructions
  (work/opt5/REPORT.md) but the card shows no measurable decode gain at the 10,936-token shape;
  the pre-registered risk ("emulator tick-span == base — barrier cost unpriced by the emulator")
  is the live explanation: 2 extra barriers per NEAR iteration serialise the waves and the
  instruction-count saving does not reach wall time. Claim status: **tested** (this window,
  artifact bc158bb3, scope: single-row 10,936-token decode at rows=1 draft_depth 3);
  nothing here extends to long context.

## Per-pair table (measured rounds; decode ms/token)
| pair | A ms/tok | B ms/tok | d ms (A-B) | ratio 1-B/A |
|---|---|---|---|---|
| 1  | 12.449 | 12.441 |  0.008 |  0.00063 |
| 2  | 12.461 | 13.082 | -0.621 | -0.04984 |
| 3  | 12.617 | 12.465 |  0.152 |  0.01207 |
| 4  | 12.508 | 12.539 | -0.031 | -0.00250 |
| 5  | 12.543 | 12.453 |  0.090 |  0.00716 |
| 6  | 12.457 | 12.488 | -0.031 | -0.00251 |
| 7  | 12.461 | 12.672 | -0.211 | -0.01693 |
| 8  | 12.625 | 12.461 |  0.164 |  0.01300 |
| 9  | 12.812 | 12.863 | -0.051 | -0.00396 |
| 10 | 12.504 | 12.496 |  0.008 |  0.00062 |
| 11 | 12.449 | 12.562 | -0.113 | -0.00910 |
| 12 | 12.449 | 12.445 |  0.004 |  0.00031 |
| 13 | 12.863 | 12.637 |  0.227 |  0.01761 |
| 14 | 12.594 | 12.438 |  0.156 |  0.01241 |
| 15 | 12.586 | 12.438 |  0.148 |  0.01179 |
| 16 | 12.559 | 12.449 |  0.109 |  0.00871 |

Pair 2 is the only outlier (B 13.082, -4.98 %); the other 15 pairs span -1.69 % to +1.76 %.

## Gates (records/GATE.txt, analyzer committed in 7b9de5d4 with the G3 pool fix)
- G1_SHA PASS — 32 round records checked; pre-registration 8143724fc32d (2026-12-18T13:29:18Z):
  32 round records, 0 predate it.
- G2_PAIRING PASS — 16 complete valid pairs (16 required); 0 orphan pair indices.
- G3_POOL PASS with values — arm A committed median 23,994,974,208 B, arm B committed median
  23,994,974,208 B (identical: nc is q1-only, same KV bytes/token), 0 B values outside +/-5 %;
  memory_bytes seen 64gib.
- G4_RESTORE PASS — 4 restore/verify-live records at or after the last round 13:51:46Z; 4 verified.

## Restore (no deploy — task rule)
- After pair 16 the EXIT trap restored production deck inkling-apu-pool64-d3-rebased
  (6db07d0a…f07) -> package Inkling-attnv2-pool64, program llm.loom sha256
  7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe (readback pasted in
  run.log 13:52:11-13:52:14Z: "verify-live: PASS (program 7f5aefe6f9d1)", "restore: verify OK 391",
  "already-production OK 7f5aefe6f9d1").
- Independent post-window readback (13:54 UTC, read-only ssh): units loom-serve-apu +
  loom-pool-guard-apu active; /v1/status inkling-apu-pool64-d3-rebased registration=ready;
  program sha 7f5aefe6…; dmesg amdgpu fault-line count 15 = captured baseline 15 (no new faults);
  independent completion probe 17 x 23 -> 391 (usage prompt_tokens 29, completion 45).
- The candidate was NOT deployed (task rule; verdict NULL in any case). Production stays 7f5aefe6.

## Amendments
- None. No pair abort, no ssh-reset recovery, no decision/threshold/prompt/arm-pin change.
  run.sh completed rc=0 on the pre-registered schedule in one pass.

## Candidate artifact (arm B) and pre-registration
- out/llm.int8nc.loom sha256 bc158bb3d6d6b327b080de16a627bf128324a45f7fd11f228070ab07070bc77b,
  8,079,715 B; gen_kvint8_apu.py --opt-variant all_scaleout_nc (kvint8_opt5.py step
  q1_near_lds_nc); compile 13/13 gfx1151 0 failures; q1 VGPR 66/rounded 72, occ 100 %, tier 16,
  spill 0, LDS 4,352 B unchanged; q1 emulator wave instructions 2,656,560 -> 2,123,744 (-20.06 %);
  q1 L1 PASS, outputs bit-identical to base; q2 HSACO byte-identical (scope proof).
  Evidence: work/opt5/REPORT.md, records/l1-patch.json, work/opt5/compile-table.json.
- Deck /home/austinsr/loom-decks/inkling-apu-pool64-int8nc.json sha256
  5810fe3463b483b8bedc0f990f865ff1e9010daf167f1997b607fd517d8463f0; package
  /home/austinsr/models/Inkling-attnv2-pool64-kvint8nc (storage 8d386b65… identical to production).
- Probe-only B (pre-marker): 2026-12-18T13:27:41Z, registration ready 12.1 s
  (commands=289 kernels=4642 errors=0), completion 17 x 23 -> 391, production restored +
  verify-live PASS (probe-B.log; the probe-only serve-correctness record is the version of
  records/serve-correctness-B-bc158bb3d6d6.json in commit 8143724f — the file on disk now holds
  pair-16's B serve record, same arm+sha key).
- Protocol commit 8143724fc32d664f44ea48ab6de839b9a73bc654 (2026-12-18T13:29:18Z);
  marker commit 3425e1116a1e47eb23e2141107e3803e557ea23f (PRECOMMIT.json).