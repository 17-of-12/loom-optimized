# window4 REPORT — kvint8nc-short-20261218 (opt5 nc bc158bb3 vs production 7f5aefe6, K10 short context)

## What I was asked
Pre-registered SHORT-context (K10, 10,936 tokens) A/B of the opt5 nc candidate `bc158bb3` vs
production scale_out `7f5aefe6` on strix-play: probe-only B first, commit the protocol, commit a
PRECOMMIT marker, run 16 adjacent pairs under the marker, verify gates, restore production,
write RESULTS/REPORT, commit. No deploy; never touch production state beyond the window's own
swap/restore; no fabricated receipts.

## What I did (commands; all in /home/user/projects/loom-optimized/tools/c2/kvint8-apu-port-20261217/work/window4/)
1. Preflight (read-only): box sha256sums — production llm.loom `7f5aefe6…dbe`, storage `8d386b65…`;
   candidate llm.loom `bc158bb3…77b`; decks `6db07d0a…f07` (prod) / `5810fe34…63f0` (nc); units
   loom-serve-apu + loom-pool-guard-apu active; /v1/models lists `inkling-apu-pool64-d3-rebased`
   registration=ready; one loom-serve on the box; no other run.sh/driver.py anywhere.
2. `python3 driver.py --mode ssh preflight` -> PASS (80 plan checks, both arms verified on box), rc=0.
3. `timeout 600 python3 driver.py --mode ssh serve --what B --probe-only` -> rc=0, 36 s,
   registration ready 12.1 s (commands=289 kernels=4642 errors=0), probe `17 x 23 -> 391`,
   production restored + `verify-live: PASS (program 7f5aefe6f9d1)` (probe-B.log;
   records/serve-correctness-B-bc158bb3d6d6.json). plan.json arm B `artifacts.verified` updated,
   arm B status `probe-verified`; `--plan-check` re-run: 80/80 pass.
4. Protocol commit `8143724fc32d664f44ea48ab6de839b9a73bc654` (2026-12-18T13:29:18Z, 60 files:
   out/llm.int8nc.loom, kvint8_opt5.py, gen_kvint8_apu.py, kvint8_opt.py, records/l1-patch.json,
   records/l1-compile.json, records/compile-logs/ (19 nc-recompile logs), work/opt5/{REPORT.md,
   apply_opt5.py,records/,compile-table.json}, work/deploy/inkling-apu-pool64-int8nc.json,
   work/window4/, .gitignore += work/opt5/{compile,runs,variants,__pycache__}/ + work/window4/{__pycache__,data}/).
   Transient records (records.jsonl, GATE.txt, plan-check.json) removed before staging;
   23 MB work/opt5/variants NOT committed (gitignored).
5. PRECOMMIT.json (precommit 8143724f…, committed_utc 2026-12-18T13:29:18Z, note names the
   13:27:41Z probe) committed separately as marker `3425e1116a1e47eb23e2141107e3803e557ea23f`.
6. Verified records/ held only the serve-correctness record + no state/baseline/plan_commit, then
   `nohup setsid bash run.sh --pairs 16 > window-run.stdout.log 2>&1 &` (pid 3651267). Polled
   run.log/records.jsonl every ~5 min; no CPU-heavy local work during the window; no other
   strix contact except the driver. Completed rc=0, 13:29:28-13:52:14Z (22.8 min), 103 records.
7. Post-window read-only ssh: dmesg amdgpu fault count 15 = baseline 15; units active; program
   sha 7f5aefe6…; /v1/status ready; independent completion probe -> `391`.

## What I measured (records/GATE.txt, analyze.py prereg-v2; pasted)
- 16/16 complete valid pairs, 0 orphans; 32 measured rounds, 0 predate the marker.
- A median 12.525 ms/tok (79.84 tok/s); B median 12.476 ms/tok (80.15 tok/s).
- Pre-registered statistic median(d)/median(A) = 0.008/12.525 = **+0.064 %** vs bar 1 % -> P1 false.
- Sign: 10 positive / 6 negative / 0 ties < k(16)=13 -> P2 false; one-sided p = 0.227249.
- Median pair ratio 0.00064; band [-10 %, +50 %] -> inside. Drift: A 12.485->12.572 (+0.70 %),
  B 12.476->12.473. Only outlier: pair 2 (B 13.082, -4.98 %); other 15 pairs -1.69 %..+1.76 %.
- **VERDICT: NULL** (falsifier a). Gates: G1 PASS, G2 PASS, G3 PASS with values (A and B committed
  median both 23,994,974,208 B — identical, nc is q1-only; 0 outside +/-5 %; 64gib), G4 PASS
  (4 restore/verify-live records after last round, 4 verified).
- Restore: production deck 6db07d0a… -> program 7f5aefe6…; run.log 13:52:13Z `verify-live: PASS
  (program 7f5aefe6f9d1)`, `restore: verify OK 391`, `already-production OK 7f5aefe6f9d1`;
  independent probe 391 at 13:54 UTC. **Not deployed** (task rule; NULL anyway).

## What I conclude
- `tested` (scope: single-row 10,936-token decode, rows=1, draft_depth 3, artifact bc158bb3 vs
  7f5aefe6, artifact hash pair pinned in RESULTS.md): the nc candidate's -20.06 % q1 wave
  instruction count does **not** convert into measurable decode gain at this shape — +0.064 %
  median, p=0.227. The opt5 REPORT's flagged risk is the standing explanation: the emulator
  tick-span was unchanged by the patch (barrier cost unpriced), and on the card the 2 extra
  barriers/NEAR iteration absorb the instruction saving. Do not deploy nc on this evidence;
  the candidate is q1-scope only and no long-context claim exists either way.
- The pre-registration worked as designed: bar 1 % + k(16)=13 sign test, evaluated by the
  committed analyzer on committed bytes, no amendments, no aborts.

## What I could not determine
- Why the barrier cost eats the win at 10.9K but (untested) might not at 127K/4x192K: no
  per-dispatch timing was taken in this window (task scope). A dispatch-events capture on a
  scratch serve would answer it; not attempted here.
- Whether the pair-2 outlier (-4.98 %) is a real transient or measurement noise: n=1 per pair,
  the pre-registered median statistic is insensitive to it either way.

## Friction
Unclear directions: none — the task statement matched the tree at every pin I checked.
Surprising defaults: run.sh's EXIT trap printed "state not finalized; emergency rollback
engaged" on a **clean rc=0 completion** — nothing in driver.py ever writes state.json final=true
(write_state is called only on RESTORE-FAILED, inherited from s52/window2); the trap's restore is
idempotent and verified, so the outcome is correct, but the scary line is normal on every green
window (filed below).
Missing tooling: none.

## Pre-existing findings
1. `write_state()` never called on success paths — driver.py:330 defines it, only :860
   (RESTORE-FAILED) calls it; every clean window trips run.sh's "emergency rollback" trap line
   (safe: restore idempotent + verified, but misleading). State: unfixed, inherited from
   s52-window-20261212 (window2/window3 records show the same absence of state.json).
2. plan.json measurement.schedule prose still describes S2/S3 stages ("stage 1 S1 pairs 1-4 + S3
   pairs 1-4; …") although series S2/S3 were removed from this window's plan — stale prose in an
   otherwise S1-only plan; plan-check passes and run.sh only runs S1. State: left as-is.
3. records/plan-check.json is regenerated by --plan-check but no run.sh step runs it; the
   committed tree carries the driver's own preflight instead. Cosmetic. State: left as-is.
4. The serve-correctness record file is keyed by arm + program sha, so the last serve of an arm
   overwrites the earlier one: window4's probe-only B record (13:27:41Z) was replaced on disk by
   pair-16's B serve record (13:51:31Z) — the probe version survives only in git history
   (8143724f) and probe-B.log. s52-lineage behavior (window2's records show the same naming).
   State: left as-is.