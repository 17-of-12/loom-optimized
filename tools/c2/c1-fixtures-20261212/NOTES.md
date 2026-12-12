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

## State / next

The handoff is ready: `bash tools/c2/c1-fixtures-20261212/work/handoff.sh` (next session,
needs the card). It re-gates locally, re-stages, runs the probe-only rehearsal (~5 min),
and only then runs the 16-pair window. Prediction to be falsified: **FAIL**,
`median(d)/median(A) = +0.4 %`, interval −0.7 % … +1.6 %, ~9/16 pairs positive
(`docs/WALL-TIME-MODEL-20261211.md` §6, verbatim in the pre-registration).
