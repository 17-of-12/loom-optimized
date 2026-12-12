# c1-fixtures-20261212 — the repaired C1 arm: L1 fixtures + arm B packaging

L2 follow-up to `c1-relbias-20261210` (closed DEPLOY-FAILED: arm B program `bbdd8e01`
wedged the iGPU on a launch-ABI drift — docs/50 row 116). This campaign rebuilds the L1
fixtures for the **repaired** program `e47eac5e` (rel-bias slab merged into the `%rel_bias`
buffer at offset 65,536 instead of a separate `%slab` buffer) and re-packages arm B.
No card, no service, no deploy.

## What is here

| path | what |
|---|---|
| `programs/base.loom` | production program `c8ab834b` (arm A, unchanged) |
| `programs/variant-l1.loom` | the repaired C1 program `e47eac5e` (from the c1 worktree; passes `allocation-check.py`, 0 findings) |
| `work/hsaco/variant/*.hsaco` | 9 kernels + producers recompiled from `e47eac5e` (loom-compile 0.3.0 venv, `--format=amdgpu-hsaco --target=amdgpu:gfx1151`); toolchain proven by reproducing the registered base sha `01d92965…` bit-exactly |
| `work/fixtures/<shape>/{base,variant}` | the 12 registered shapes in the **merged** layout: variant `rel_bias.raw = table(65536) ++ slab`; attention spec drops the separate `slab` input; producer output `slab.raw` is `65536 + slab_bytes` with the kernel writing at offset 65536 (head stays the init sentinel). Base arm unchanged (table-only `rel_bias.raw`, base HSACOs stay) |
| `work/check_l1.py` | dual-layout checker. **Layout is detected from the producer output file's size**: `slab_bytes` → offset 0 (old layout), `65536 + slab_bytes` → offset 65536 (merged). Chosen over a fixture field because it is self-describing in the very file the producer writes; the manifest still records the layout for humans. In the merged layout the checker additionally verifies the fixture's static `rel_bias` tail against the golden and that the producer left `[0,65536)` sentinel-clean |
| `work/run_l1.sh` | the 36-run emulator matrix (12 shapes × base / producer / variant) |
| `work/window/` | plan **v3** (arm B re-pinned to `e47eac5e`; verbatim wall-time prediction; rehearsal contract) + the L4 window scripts (`spanwin_c1.py` with `--phase probe`, `run_window_c1.sh` with the in-window probe, `gate_c1.py`) |
| `work/stage_c1f.sh` | staging: fresh box tree `$HOME/apu-c1relbias-20261212` (20261210 tree keeps its DEPLOY-FAILED records), in-place replacement of the stale arm-B program (verified byte-identical package otherwise), re-derived arm-B deck, sha verification. Files only — no service |
| `work/handoff.sh` | the one-command handoff: local gates → stage → **rehearsal (probe-only arm-B load, ~5 min, no measured rounds; L4 fix for docs/50 row 116)** → window → pull |
| `records/l1-matrix-20261212.json` | the matrix: 12/12 PASS, pm/pl/po EXACT, producer slab NEAR(stable ≤ 2.697e-07 ≤ 4e-6), n_diff per shape identical to the old matrix |
| `records/allocation-check-20261212.json` | allocation-check on the package's program: PASS, 0 findings |
| `records/pre-registration-20261212.json` | arm B sha `e47eac5e` recorded **before any serve**, with the verbatim FAIL prediction |
| `records/serve-correctness-20261212.json` | the C0 serve-correctness result for `e47eac5e`: **FAILED** (probe rc=4, answers ` User: 23 level: 23 ...` instead of 391; registration ready, 289 commands / 4642 kernels / 0 errors). With this record the handoff's C0 gate fails closed (KNOWN-NOT-SERVABLE) until the program is fixed and a PASS record for the same sha (or a re-pin) exists |

## Results (2026-12-12)

- L1 matrix (repaired program, merged fixtures): **12/12 PASS**; every `pm/pl/po` diff
  **EXACT**; producer slab `NEAR(stable=1.06e-07 … 2.70e-07)`; 0 sentinel violations in the
  producer output head; n_diff per shape identical to the old-matrix values (the merged
  producer writes the same bias dots, at the new offset).
- Dual-layout checker regression: re-run on the old 20261210 fixtures it reproduces the old
  verdicts exactly (OVERALL PASS, layout detected `old-separate-slab`).
- `allocation-check.py` on `e47eac5e`: **PASS, 0 findings** (232 kernels, 6 commands,
  326 allocas, 3093 command params, 9057 launch sites).
- Arm B staged on strix-play: program sha on box = `e47eac5e…`; production untouched
  (`c8ab834b` live). The old window tree and its records are preserved.

## State / next (2026-12-12 evening)

The window ATTEMPT of 2026-12-12T07:31Z stopped at the rehearsal with 0 measured rounds:
arm B `e47eac5e` registers cleanly (ready, 289/4642/0 errors) but answers the 17 x 23
completion probe as ` User: 23 level: 23 ...` instead of 391, so it is **not servable**
(`records/serve-correctness-20261212.json`, full record
`tools/c2/apu-two-20261212/c1/records/rehearsal-20261212.md`). The L4 C0 gate now
enforces this mechanically: `handoff.sh` step 0 runs
`tools/c2/windowlib/verify_pre_registration.py` and refuses to spend card time while the
newest serve-correctness record for the pinned sha is FAILED (or absent).

Next, in order:
1. fix the program. Bounded review done (in the serve-correctness record):
   compile surface is not anomalous (289 commands / 4642 kernels / 0 errors — same
   command count as the previous arm B, 4644 kernels); the defect is numeric. Prime
   suspect: the merged producer→reader slab binding — L1 passes because the fixture
   harness wires the producer's output file directly as the reader input, so a
   spec-level buffer-binding mismatch is invisible to the fixture matrix. Diff the
   merged attention/producer specs for what the reader source buffer resolves to vs
   where the producer writes the slab at serve time.
2. rebuild, re-run L1 + allocation-check, stage, and run the probe-only serve on the
   box; only a PASS writes the new serve-correctness record (same sha or a re-pin).
3. `bash tools/c2/c1-fixtures-20261212/work/handoff.sh` — it re-gates (C0 + L1 + shas +
   selftest), re-stages, rehearses again, and only then runs the 16-pair window.

Prediction to be falsified: **FAIL**,
`median(d)/median(A) = +0.4 %`, interval −0.7 % … +1.6 %, ~9/16 pairs positive
(`docs/WALL-TIME-MODEL-20261211.md` §6, verbatim in the pre-registration).

## Payload provenance (2026-12-12, investigation fix)

The L1 fixture **payload bytes** (`.raw` inputs/outputs, per-fixture `kernel.hsaco`,
`golden/slab_golden.raw`) were never tracked in git — only the manifests/specs/logs and
the derived records. They lived only in the `c1f` worktree
(`/home/austinsr/wt/c1f`, branch `c1/fixtures-20261212`), which was **pruned on
2026-12-12**, destroying the untracked bytes. Additionally, `check_l1.py` and
`run_l1.sh` hard-coded that worktree path, so the L1 gate run from any other checkout
silently checked the c1f tree (and would die with a raw `FileNotFoundError` once the
c1f path disappeared).

Fixed this date:

1. `work/check_l1.py` + `work/run_l1.sh` now resolve the campaign dir from their own
   file location (the checkout they belong to); `C1F_D`/`C1F_FIX`/`C1F_RES` still
   override. `check_l1.py` gained a preflight that lists every missing payload file and
   exits 2 (fail closed) instead of a traceback, and refuses to PASS an empty shape set.
2. `records/payload-shas-20261212.json` — sha256 manifest of the payload bytes:
   8 of the 12 shapes were **recovered** from `/tmp/c1cost/fixtures` (a separate
cost-analysis scratch tree on the repo host); for those, every recovered file carries
   size+sha256 plus a provenance flag (`verified-input` / `campaign-hsaco` where the
   bytes match the tracked manifests' pre-registered shas; `c1cost-*` where the c1cost
   copy differs or no campaign sha exists, with `campaign_sha256` recorded beside it).
3. Durable copy of the recovered 8-shape tree:
   `/home/open-terminal/backups/loom-c1-fixtures-20261212-payloads.tar` (1.84 GB raw
tar, sha256 in the manifest). Too large to track in git.

Verification: re-running `check_l1.py` over the recovered bytes reproduces the committed
matrix field-for-field for all 8 shapes (slab `n_diff`/`max_abs`/`max_stable_rel`/
`worst`/`worst_stable`, diff verdicts, run logs, base-output non-sentinel counts — 0
mismatches vs `work/results-l1/*.json`).

**Lost, unrecoverable on the estate:** `dense-p128`, `dense-p2048`, `span-4tok`,
`span-far` (no copy in any worktree, /tmp, or on the APU box 192.168.6.143). Their
committed records (`records/l1-matrix-20261212.json`, `work/results-l1/*.json`) stand
as the evidence. **Consequence for the handoff:** its 12-shape L1 gate now fails closed
with a named missing-file list until those 4 shapes are regenerated
(`run_l1.sh` on a gfx1151 emulator host, variant hsaco recompiled from
`programs/variant-l1.loom` per `work/hsaco/variant/shas.json`). The pre-registered
gate is deliberately unchanged — do not narrow the shape list to "make the handoff
run".
