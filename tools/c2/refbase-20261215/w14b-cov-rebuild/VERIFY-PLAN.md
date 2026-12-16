# VERIFY-PLAN.md — W14-B (amendment A1 to the `records[2]` contract)

Lane W14-B, 2026-12-16. Pre-registers how `casper-deployed.w14b-cov.loom`
(`aec0ddcdce860a51e45c1858f469408f8bc5885ad87487f51173aa57b33ccc4d`) gets tested, on the model of
`../w11a-determinism-a/VERIFY-PLAN.md` (`347db088045a8ebee7d0213012f4268d857b97aeeb23a8a28dfb4118e5b7be6f`).
Gates G-A1.1 and G-A1.2 are **already executed** by this lane; G-A1.3…G-A1.8 need a card window.
A pass requires **all** gates; one failed gate leaves the lane open. The verification agent writes
`## Result` into this file and into `REPORT.md`; the executor writes nothing there.

| gate | status | command / procedure | pass condition |
|---|---|---|---|
| **G-A1.1** artifact reproducibility | **done** | `python3 bin/mkw14b.py` (twice) then `sha256sum casper-deployed.w14b-cov.loom` | the artifact is byte-identical across runs and equals `aec0ddcd…`; the patcher's input pins (base `ff1433…`, W8-A base `534f6e73…`) are re-checked and it aborts on any change |
| **G-A1.2** gfx1201 compile parity | **done** | `./bin/compile-all.sh` (332 compiles) then `python3 bin/parity.py` | 166 roots compared; `PARITY: OK`; 0 roots changed outside the derived affected set; `build/parity.txt` recorded |
| G-A1.3 patch round-trip | **done** | `./bin/compile-all.sh --verify` | applying `w14b-cov.patch` to the base reproduces the artifact byte-for-byte |
| G-A1.4 interface stability | **done** (by construction, in `bin/mkw14b.py`) | the patcher compares the `func.def`/`kernel.def`/`func.specialize` header lines of both edited blocks between base and artifact | byte-identical headers — contract §4 requires readers to be unchanged in interface |
| G-A1.5 service start with the artifact | pending | stop the W11-A instance → put the artifact at the unit's program path, pin its sha256 → start → `GET /health` (or the unit's readiness probe) | ready within the SDK's normal cold-start window; no new log lines vs the W11-A instance's baseline |
| G-A1.6 determinism battery D1–D4 | pending | the campaign battery (33k-token corpus, ≥100 prompts × 2 runs, fresh restart between sets, as in W7-D/W6-B) | 100 % repeat-equality; W7-D measured ~95 % disagreement across restarts pre-fix, so this is the gate that decides the lane |
| G-A1.7 fingerprint / golden-token check | pending | the `w8a` fingerprint set (the artifact chain W8-A documented) | ≥ W11-A's own result for the same set (W8-A's artifact is 24/99 — never 100/100 on this base); a *drop* is a fail |
| G-A1.8 restore | pending | restore `../w8a-combined/build/casper-deployed.w8a-combined.loom` (`534f6e73…`) as the pinned program and re-check the pin + health | exactly the base bytes are serving afterwards |

## Procedure (executor, single run)

```bash
LANE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w14b-cov-rebuild
BASE=/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom

# G-A1.1 / G-A1.2 / G-A1.3 (already run; re-run in ~2 min)
cd "$LANE" && python3 bin/mkw14b.py && ./bin/compile-all.sh && python3 bin/parity.py

# G-A1.5 … G-A1.8 (card window — the campaign's serve procedure, per-device rule: one loom-serve per device)
#   stop instance → install "$LANE/casper-deployed.w14b-cov.loom" → start → health
#   run D1-D4 (G-A1.6) and the fingerprint set (G-A1.7)
#   restore "$BASE" (G-A1.8) and re-check the pin
```

## What each gate would prove, and what it cannot

* **G-A1.1…G-A1.4** (done) prove the artifact is exactly the base plus the two documented hunks and
  that the compiler still produces the same code everywhere the patch does not reach. They prove
  **nothing** about served behaviour — that is G-A1.6/G-A1.7.
* **G-A1.6** is the gate the contract exists for. Expected outcome if the contract is honoured by a
  host that stamps the field: repeat-equality 100 %. With the current host (which does **not** stamp
  it, see `REBUILD-FEASIBILITY.md`), `cov` stays 0, `covers` never fires, and the program is
  bit-for-bit W11-A's behaviour — so **G-A1.6 on today's host cannot distinguish W14-B from W11-A**.
  Pre-registering this avoids the classic false positive: a pass here with a non-stamping host
  confirms "no regression", not "the H-A defect is closed".
* **G-A1.7** compares against the best number ever recorded on this base (24/99, W8-A) rather than
  against 100/100, which has never been achieved here. A drop vs 24/99 fails the lane.
* **G-A1.8** is the safety gate; it must be executed even if G-A1.6 or G-A1.7 fails.

## Evidence to attach on a pass

1. `build/parity.txt` (already committed).
2. The service log of the G-A1.5 instance, and the pin file before/after.
3. The D1–D4 corpus outputs (hash per prompt per run).
4. The fingerprint comparison table vs the 24/99 reference.
5. `sha256sum` of the restored base artifact.

## Friction

1. **G-A1.6 cannot be passed *by this change* on today's host** (pre-registered above): the field
   needs the 4-line host stamp or a `func.specialize` for the fork branch to be exercised. Stating
   this before running is what keeps the result honest.
2. **No documented D1–D4 runner in this tree.** W7-D/W6-B ran it; `w8a-combined/bin/` has
   `run_window.sh`/`w6a_workload.py` but there is one command (`./bin/test`) to point at in the
   campaign's `bin/`.
