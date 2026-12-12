# C1 (fixtures rebuilt) — window attempt, 2026-12-12T07:31:13Z → 07:37:57Z: **rehearsal failed, stopped before measuring**

**Dispatch:** "Window 2 — C1 repaired … Run `bash tools/c2/c1-fixtures-20261212/work/handoff.sh`.
Note: C1's earlier arm wedged the GPU on an ABI drift; `allocation-check.py` now passes 0 findings on
the staged program, and the rehearsal exists. **If the rehearsal itself fails, stop before
measuring.**"

**Verdict:** the rehearsal failed, so C1 was stopped with **zero measured rounds**. Arm B
(`e47eac5ee9a3c571dbabfddde9b91e0ea3cb9b7dbf338c847780dba5fed735f3`, the repaired merged-layout
program) **loads and registers cleanly but answers the completion probe incorrectly**, so it cannot
be measured as C1's treatment arm. Production was never left broken: every attempt ended with a
verified restore.

## 1. What ran, in order (three attempts, each recorded)

| # | time (Z) | command | outcome |
|---|---|---|---|
| 0 | 07:31:13 | pre-flight: `/home/austinsr/apu-c1relbias-20261212` existed on the box (staged by the c1f lane Dec 11 22:32) with **no `data/`** ⇒ the C1 window had never run there; all 7 files verified byte-identical to this worktree's staging, then archived as `apu-c1relbias-20261212.pre-bench8.20261212T073113Z` | see `box-tree-pre-bench8-20261212.txt` |
| 1 | 07:31:5x | `bash tools/c2/c1-fixtures-20261212/work/handoff.sh` (log `c1/records/g4c1-handoff.out`) | step 0 local gates PASS; **step 1 staging FATAL**: `arm-B program is neither the stale bbdd8e01 pin nor absent; manual review required` |
| 2 | 07:35 (log `c1/records/g4c1-handoff2.out`) | same, after fixing `stage_c1f.sh` to accept an idempotent re-stage (commit `3ef3b86`) | step 1 now FATAL again: `… already exists on the box; refusing to mix two windows' data` — the failed run had itself created the tree, and the guard had no re-run path |
| 3 | 07:36:25→07:37:57 (log `c1/records/g4c1-handoff3.out`) | same, after the second fix (archive a data-less tree instead of refusing) | **staged + verified; step 2 rehearsal FAILED; step 3 window stopped itself; step 4 pulled records + GATE** |

Both fixes are in `tools/c2/c1-fixtures-20261212/work/stage_c1f.sh` (commits `3ef3b86`, and the
tree-archive fix in the same lane). They change no measurement, no pin and no gate: the first lets
the staging accept a package that already carries the pre-registered program `e47eac5e` instead of
only the stale `bbdd8e01`; the second archives a **data-less** existing tree as
`$HOSTDIR.pre-stage.<stamp>` rather than refusing forever, and still refuses if `data/` exists.

## 2. Local gates before touching the box (handoff step 0, log `c1/records/g4c1-handoff3.out`)

```
swa-span-short   g_ink_attn_split_swa_span      ok     ok     NEAR(stable=1.192e-07) pl=EXACT,pm=EXACT,po=EXACT
   PASS=True layout=merged-relbias-65536 n_diff(slab)=154
OVERALL: PASS                                   (12 fixtures: dense-p128 dense-p2048 q1-long q1-short q2-long
                                                 q4-long span-4tok span-far swa-long swa-short swa-span-long swa-span-short)
arm A program sha c8ab834bde52  plan c8ab834bde52  OK
arm B program sha e47eac5ee9a3  plan e47eac5ee9a3  OK
selftest: ALL EXPECTATIONS MET (13 cases)        (gate_c1.py, plan_version 3)
```

## 3. The rehearsal (handoff step 2 = `serve_deck.sh --probe-only` on the arm-B deck) — FAILED

```
[07:36:31Z] guard stopped
[07:36:31Z] probe B: serve_deck.sh --probe-only /home/austinsr/loom-decks/inkling-apu-pool64-c1relbias.json
              inkling-apu-pool64-c1relbias 64gib c1-probe-B
[07:37:06Z] probe B: rc=4 ok=False (35s)
  backups: /home/austinsr/deploy-backups/loom-serve-apu.service.pre-c1-probe-B.20261212T073631Z
           /home/austinsr/deploy-backups/loom-pool-guard-apu.service.pre-c1-probe-B.20261212T073631Z
  --- new serve ExecStart: … --model=/home/austinsr/loom-decks/inkling-apu-pool64-c1relbias.json … --memory_bytes=64gib
  registration=ready after 12.1s (model inkling-apu-pool64-c1relbias; compilation: commands=289 kernels=4642 errors=0)
  ready t=12s
  status ctx/commands/kernels/errors/pool_limit_bytes: 196608 289 4642 0 68719476736
  completion probe: 17 x 23 -> ' User: 23 level: 23 level: 23 level: 23 level: 23 level: 23 level: 23 …'
  FAIL: model did not answer 391
  FAILED-PROBE: reverted to the pre-c1-probe-B units (the arm did not load; the reason is above)
```

**The distinction that matters.** The program *loads*: registration reaches `ready` in 12.1 s with
`commands=289 kernels=4642 errors=0`, `/v1/status` reports ctx 196608 / 289 / 4642 / 0 errors and
`pool_limit_bytes=68719476736` (64 GiB, the same as production). What fails is the **answer**: the
fixed probe `"What is 17 x 23? Reply with only the number."` at temperature 0 returned
`" User: 23 level: 23 level: 23 …"` — the arm-A/production program answers `391` on the same deck
shape, the same pool size and the same probe. So the repaired arm B is servable but **not correct at
serve time**, exactly the class of defect the rehearsal contract exists to catch (compile and L1
passed; the serve probe is the first thing that exercises the whole model).

Two things were ruled out before blaming the program:

* the deck/model.json chain — `stage_c1f.sh` step 3 diffed the arm-B package against the production
  package and printed `package verified identical to production apart from the program file`; the
  written deck hashes `b975eddc816b414a26827ca8163a44089b487d2d0d480abc9734fbc498db6d5d` and points
  at `/home/austinsr/models/Inkling-attnv2-pool64-c1relbias/model.json`;
* the copy of the program — the file already on the box (before any bench8 staging, archived in
  §1 row 0) and the file in `programs/variant-l1.loom` both hash `e47eac5ee9a3…`, equal to the
  pre-registered `records/pre-registration-20261212.json` value.

The second probe (run_window_c1.sh's own, 07:37:42Z, `rc=4`) reproduced the identical result.

## 4. The window itself stopped, as designed, and the gate says so honestly

```
[window 2026-12-12T07:37:06Z] === apu-spanl1-lds window start (pid 2044872, 2026-12-12T07:37:06Z) ===
[window 2026-12-12T07:37:06Z] preflight / snapshot
[window 2026-12-12T07:37:07Z] probe B (load rehearsal …)
[window 2026-12-12T07:37:42Z] probe B FAILED - the treatment arm cannot load; window stops before spending card time
[window 2026-12-12T07:37:57Z] RESTORE PATH (window exit=1)
[window 2026-12-12T07:37:57Z] restore verified (serve_deck.sh path)
[window 2026-12-12T07:37:57Z] GATE
```

`GATE.txt` (plan_version 3): `verdict: FAIL · [FAIL] G1_PLAN · [PASS] G2_VALIDITY ·
[PASS] G3_PAIRING · [PASS] G4_BAR · arm A: 0 valid rounds · arm B: 0 valid rounds ·
bar: fixed 0.025 (arm A has 0 valid rounds; variance not reported)` with
`G1: round A01…A16, B01…B16 absent (no record at all)` — the correct verdict for a window that
measured nothing, not a measurement verdict. **The pre-registered wall-time prediction (FAIL,
`median(d)/median(A) = +0.4 %`, interval −0.7 %…+1.6 %, ~9/16 positive) is therefore untested**: the
window never produced the pairs that would falsify it. Full pull committed in the C1 campaign dir:
`tools/c2/c1-fixtures-20261212/work/results-window/` (`GATE.txt`, `rounds.jsonl`, `window.log`,
`restore/`).

## 5. Restore verification after the failed attempt

| check | value |
|---|---|
| `data/restore/shas.txt` (snapshot taken 07:37:06Z) | serve `7f0f25a92c6322e24eea81bd6f770e9a8bd4e1ac1bdb7c0d9ab1c010106c4ff5`, guard `f874e066d64e…`, production deck `6db07d0a50da…` — the pinned set from the C2 window's own restore |
| restore record | `rec=restore rc` all-ok, `program_sha256=c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`, `deck_sha256=6db07d0a50da…`, `memory_bytes=64gib`, `units_active=[active, active]` |
| live re-check by hand (07:4x Z) | `systemctl is-active` → `active`, `active`; `ExecStart=…--model=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json … --memory_bytes=64gib`; `/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom` → `c8ab834bde52a74fa30e…`; `/v1/models` → `inkling-apu-pool64-d3-rebased`; **one real completion** (`17 x 23`, temp 0) → `391` |

## 6. What C1 needs next (not done here — the dispatch says stop)

The dispatch's contract is "if the rehearsal itself fails, stop before measuring", so nothing was
measured and no arm-B data exists. For the C1 lane to move, the arm-B program needs a
serve-correctness step before pre-registration (a `391`-style probe on the treatment deck, or the
full multi-turn gate), because L1 + compile demonstrably do not detect this class. Filed as a
pi-dispatch investigation so it survives this session.
