# window_rev — reversed-order counterbalance window kvint8so-rev-20261218 (2026-12-18)

Task: falsify or confirm window2's +8.032% scale_out gain by serving the SAME two arms in REVERSED
order (B=old int8 5ade575f first, A=production scale_out 7f5aefe6 second), same 127K prompt,
8 adjacent pairs, on strix-play; leave production 7f5aefe6 live.

## Verdict: REAL — the direction survived the reversal
- 8/8 pairs A<B (min pair ratio B/A 1.07479, pair 8); median B/A = 23.377/21.502 = **1.08811**;
  exact one-sided p = 1/256 = **0.003906**. Pre-registered rule (in plan.json before any measured
  round, committed 6a598d87 at 12:17:57Z): REAL iff median(B)/median(A) > 1.04 AND a_wins >= 7.
- Cross-window: window2 (A-then-B) old/new 1.08784 vs this window (B-then-A) 1.08720 — 0.06% apart;
  arm medians reproduce within 0.034%/0.093%. No order/thermal bias in window2.

| pair | A (7f5a) | B (5ade) | B/A |
|---|---|---|---|
| 1 | 21.500 | 23.246 | 1.08121 |
| 2 | 21.633 | 23.852 | 1.10256 |
| 3 | 21.543 | 23.629 | 1.09683 |
| 4 | 21.484 | 23.379 | 1.08818 |
| 5 | 21.504 | 23.332 | 1.08501 |
| 6 | 21.484 | 23.375 | 1.08800 |
| 7 | 21.488 | 23.840 | 1.10943 |
| 8 | 21.676 | 23.297 | 1.07479 |

(ms/tok, single-row 127K decode, 139,761-token prompt, 12:18-12:54Z; records/REVERSAL-STATS.json)

## How it was run
- window_rev/ = byte-identical copies of window2 driver/analyze/commonbd/run.sh/serve_deck.sh/
  windowlib + the 8 window2 prompt files (re-validated by driver.py --prompt-check, 8/8);
  new make_plan_rev.py derives plan.json from window2's (arms_order B-first, window kvint8so-rev-
  20261218, pre-registered REAL/ORDER-SUSPECT verdict); reversal_stats.py = pre-registered verdict.
  driver.py patch: one hardcode window2->window_rev (prompt-check path).
- Protocol commit 6a598d87 (12:17:57Z, after probe-only B PASSED 12:17:44Z: ready 15.1s, 391,
  production restored, verify-live PASS); PRECOMMIT anchor 6a598d87 in marker commit 5c4352ad.
- init (dmesg baseline 15) -> preflight PASS (80 checks) -> capture -> run.sh --pairs 8, rc=0,
  36 min, 16 measured rounds all valid, every G1 read-back equals the arm pin. **No amendments**
  (contrast window2, which needed two).
- Gates (records/GATE.txt): G1 PASS (0 rounds predate precommit), G2 PASS (8/8, 0 orphans),
  G3 PASS (flat-key reader gap; cross-checked PASS with values via the G3-fixed analyzer — see caveats), G4 PASS (4 verified restore records after last round).
- Restore: trap "already-production OK 7f5aefe6f9d1" + verify-live PASS; independent ssh read-back:
  llm 7f5aefe6, unit 7f0f25a9, active/active, ready, probe 391, dmesg 15 = baseline.

## What I could not determine / caveats
- G3 pool fields absent from the frozen analyzer's view (flat-key reader vs nested retained data).
  Cross-checked with another agent's amendment-3 G3-fixed analyzer (window2 working tree, run
  read-only against a scratch copy): both arms committed median 27,081,981,952 B, 0 values outside
  +/-5% -> G3 PASS with values (records/G3-crosscheck-g3fixed.txt). Frozen GATE.txt stays official.
- The byte-copy analyzer's prereg VERDICT line says NO-SIGN for this window: its vocabulary assumes
  A=control-slower (gain positive = A wins); reversed mapping makes sign_neg=8 the winner signature.
  Expected and pre-documented in the plan; not this window's acceptance criterion.
- k_for(8)=9 in analyze.py (byte-copy, unchanged): P(X>=8|8)=0.0039 already passes the 0.01 bar,
  so the true minimum k is 8; affects only the analyzer's P2 for n<16. Pre-registered rule here is
  a_wins>=7, which 8/8 satisfies either way.
- Window3's "state final after probe-only" finding does not apply: this driver's cmd_init does not
  set measurement_state_final (verified by reading driver.py; the trap path was the clean one).

## Friction
- Unclear directions: the task's falsifier line ("ratio < 1.04 or pairs <=4/8") and its verdict
  rule ("a_wins>=7") leave a_wins in {5,6} unclassified; I treated the binary REAL/ORDER-SUSPECT
  verdict rule as binding and recorded both texts verbatim in the plan. Moot here (8/8). Also the
  task asked whether cmd_pair reads plan.get('arms_order', {}).get('order', ...) — verified it reads
  the TOP-LEVEL arms_order dict (driver.py:1141) while manifest/order-source/abort-test read
  measurement.pairing.arms_order; I set both.
- Surprising defaults: (1) run.sh's trap logs "state not finalized; emergency rollback engaged" even
  on a clean rc=0 (window3 finding, reproduced); (2) run.sh double-logs every run.log line (tee -a +
  subshell redirect); (3) run.sh's pre-trap analyze renders GATE.txt BEFORE the trap writes the
  restore records — window-run.stdout.log therefore shows "G4 FAIL / VERDICT: FAIL-GATES"; the
  on-disk GATE.txt (trap's post-restore analyze) is the authoritative PASS. Anyone reading only the
  stdout log will see a false FAIL; (4) git committer timestamps are local-offset; TZ=UTC does not
  propagate into git log --date=format, so the first PRECOMMIT anchor carried an EST time tagged Z
  (commit 7b408e4c) — amended to the correct 12:17:57Z in 5c4352ad after python conversion.
- Missing tooling: none new; window3's findings stand (no machine-readable final-state marker;
  G3 pool telemetry gap).

## Pre-existing findings (<=5, byte-copied files not modified)
1. run.sh: trap emergency-rollback message fires on clean runs (state never finalized) — window3.
2. run.sh: pre-trap analyze writes GATE.txt with G4 FAIL before restore records exist; the trap's
   post-restore analyze is the authoritative one (window-run.stdout.log vs records/GATE.txt).
3. analyze.py: k_for(n) off-by-one for n<16 (returns n+1; k(8)=9 though k=8 already passes 0.01);
   n=16 uses the plan's hardcoded 13.
4. Warm rounds are structurally invalid (cached=0, ttft ~91s > 65.1): all 16 warm records here, as
   in window3 (32/32).
5. analyze.py (byte-copy s52): pool_committed() reads flat pool keys only while driver records the
   nested retained.committed_bytes — G3 passes by absence (fixed by another agent's amendment-3 in
   the window2/3 working trees; cross-check receipt in this window's records/G3-crosscheck-g3fixed.txt).