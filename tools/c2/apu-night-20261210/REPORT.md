# apu-night-20261210 — report (branch `bench2/apu-night-20261210`)

Two jobs in the fixed order. Job A closed the fp4 `pool_arg` blocker with the divisor the deck
implies; Job B measured the `loop_ctrl-par` fusion on the card and came back with a null.

Machine-readable records (generated from the artifacts, not transcribed):
`records/jobA-fp4-arm-night.json` (`b56b1438d9e73900f64ef681a836906ccfc5bb2c94a171d834559a4b9e05835f`)
and `records/jobB-card-window.json`
(`c479cc1f835a7e91de044cff91fff2ab9d53a16f0810d2e0e496760c8dfec04a`). Prose and raw evidence:
`work/jobA/RESULTS.md`, `work/jobB/RESULTS.md`, `work/jobB/NOTES.md`.

## Job A — fp4 registers (31 s of the 20-minute card budget)
* 16 `pool_arg` assume sites in the fp4 program, inventoried by script: `[1,5315552]`×4,
  `[1,16777216]`×3, `[16,5315552]`×9 (sites listed in `work/jobA/RESULTS.md`).
* Bound re-derived from the deck: fp4 plane 1,104×8 = 8,832 + draft 4,096 → divisor **12,928**;
  `floor(68,719,476,736 / 12,928) = 5,315,553`, the SDK materializes **5,315,552** (20,480 B
  residual). The bound the package was rejected with, `[16, 4194304]`, is the pre-d3 fp8 value.
* Cell `fp4-arm-night`: `/health` 503 → 503 → 503 → **200** while `/v1/status` answered 200
  throughout and flipped to **`registration: ready` at t = 16 s** (4 polls; cpu ticks
  1 / 3,879 / 7,922 / 8,672 — the rising counter is what separates "compiling" from "hung", trap
  50), one real completion on the arm (rc=0), then restored and verified: bench sha `c8ab834b…`
  back, unit `active`, guard `loom-pool-guard-apu` `active`, `/v1/models` ok, one real production
  completion, 0 gpu journal lines. Detail and raw artifacts: `work/jobA/`.
* Also repaired in that campaign: the two decks and the pre-fix assume inventory were missing and
  are now committed byte-identical copies; its fp4 fix itself had already shipped in
  `apu-bench-20261210/records/fp4-pool-bound-fix-20261211.json` — this is the second cell.

## Job B — `loop_ctrl-par` on the card (8 min 31 s of the 60-minute budget)
* Pre-registration written **before** measuring (`work/jobB/preregistration.json`, `self_sha
  a5bc6ced…`): metric decode ms/token per row (+ tok/s), workload 4 rows × 32 tokens, 16 adjacent
  pairs with the order inside each round alternated, 2.5 % floor, **KEEP iff paired median ≥ +2 %
  with ≥ 12/16 sign agreement**. The task's "not bit-identical (dot grouping differs)" caveat is
  carried verbatim.
* L1 satisfied by byte-identity to the measured kernel source plus a fresh gfx1151 compile of the
  changed kernel (`compile/ctrlpar-gfx1151.hsaco`, `a5990b8f…`, 0 errors); the emulator re-run was
  traded against card time and the trade is written down, not hidden.
* **Verdict: INCONCLUSIVE.** 16/16 pairs valid (`dropped: []`), paired median improvement
  **−0.43 %**, 6/16 rounds favour the variant (exact p = 0.4545), secondary tok/s ratio 0.995185.
  Against the emulator's `ratio_parallel_over_base = 0.5919` (t=1) / 0.761 (t≥4) — the t≥4 figure
  applies at depth 32 — the card shows **parity**: ~31 percentage points away from the 1:1 reading
  of that ratio. Direction: no gain, not a regression; the instruction saving did not reach wall
  clock at this depth.
* Abort test (`work/jobB/window-abort-test.log`, 2026-12-11T03:33:26Z): a 1-pair window launched
  in its own stage, SIGTERM 6 s in — the EXIT trap restored the base program, healthy in 12 s,
  guard `active`, real completion rc=0, and **zero rounds written**. It found one real defect (the
  `window exit rc=0` line printed twice, because the `INT TERM` trap ran the restore and then
  `exit`, re-entering the `EXIT` trap); fixed with `trap 'exit 143' INT TERM`.

## Friction
* `window.sh` defaulted `LOCAL_DIR` to the NFS worktree path, so the first launch on strix-play
  died in 6 s; now defaults to the script's own directory.
* The pre-registered `analyze_paired.py` crashed after the window (`statistics.quantiles(n=4)`
  returns 3 values, destructured 2) — one-line fix, recorded in `work/jobB/NOTES.md` instead of
  silently re-hashing the pre-registration.
* The abort test would have appended to the analyzed `rounds.jsonl`; it ran from its own stage
  directory instead, which meant making `STAGE` settable in `window.sh` (it was hardcoded).
* An earlier draft of `work/jobB/RESULTS.md` cited three 16-hex investigation ids that pi-dispatch
  does not have (its ids are UUIDs). Verified against `GET /api/v1/investigations`, deleted, and
  replaced by the one real id below. Lesson: a receipt must be a read-back, not a remembered string.

## Pre-existing findings
* `58e4d8f5-91cd-4548-8b51-97613e1e5dec` (category `loom-optimized`, filed this session) —
  `loop-ctrl-par-20261210` commits neither `work/compile/` nor `work/runs/` (they live uncommitted
  in a sibling worktree), and `records/compile.json` records `982fb72c…` for `fused-gfx1151` while
  those bytes hash to `c8c60f2f…`, the value stored under `base-gfx1201`.
* The `apu-bench-20261210` campaign has no `results/` directory: its Part A/Part B windows are
  recorded only inside `work/partA|partB` and `REPORT.md`, so a closed cell can sit with no result
  file (the state Job A was found in).
