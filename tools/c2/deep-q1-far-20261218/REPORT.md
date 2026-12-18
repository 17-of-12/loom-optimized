# deep-q1-far-20261218 — CARD-FREE deep-context q1 FAR-shape emulator census (F1)

Date 2026-12-18 (venus, local only). Writes confined to `tools/c2/deep-q1-far-20261218/` and
scratch `tmp/deep-q1-far-20261218/`; no card, no service, no GPU, no git, no edits outside those
dirs (existing-campaign files used read-only; `work/opt2/runs/q1/scaleout/expected.npz` sha re-read
after use, unchanged `69052b29…`).

## What was asked

Shape-correct FAR-dominated q1 fixture (pos_0≈8191, 512 pages, pool≥8192, spans=1, grid
(1,8,64)), compiled from the deployed `out/llm.int8so.loom` (sha `7f5aefe6…`, NOT stale
`17b5011f`), run under the gfx1151 emulator bridge; record rc/sizes/sentinel/wave-instructions/
mix/ticks; compare to the R8 66-page NEAR-dominated census; state instructions/page and
issue-vs-memory from counts; then (time permitting) a one-page scale-8/16 granule design note.

## Facts read

- `work/opt2/REPORT.md`, `work/verify-scaleout/REPORT.md`, `records/l1-reader-int8.json`,
  `records/l1-scaleout.json`, `work/opt2/compile/compile-table.json`, `gen_fixture_q1.py`,
  `oracle_q1.py`, `compare_q1.py`, `run_bridge.sh` + `harness.cpp` (spec schema; file paths opened
  as given → absolute spec paths OK), `MASTER-PLAN.md` §2–3, deployed `out/llm.int8so.loom`
  (q1 body, `@g_gdn_span`, `@g_kv_offset8s`, writer scale stores) and `out/storage.int8.loom`.
- Deployed pins re-read: `out/llm.int8so.loom` = `7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe`, 8,077,502 B ✓; `out/storage.int8.loom` = `8d386b65…` ✓.
- **Premise correction 1:** the task says bridge spec `grid` is `[x,1,1]`. False: the kernel's
  launch config is `workgroups(%spans,8,64) workgroup_size(96,1,1)` and every working reader spec
  (and my run) uses `grid [1,8,64]`, `block [96,1,1]`. Used the verified shape.
- **Premise correction 2:** "scale granule 4 elems" — the actual granule is **one f16 scale per
  32-dim block** (4 blocks per pos/head, `view<16x8x4xf16>`; 64 B/pos/plane). "4" is the block
  count, not an element granule. The design note uses dims.

## What was built (all under the campaign dir)

| file | sha256 (16) | role |
|---|---|---|
| `gen_fixture_far.py` | `d604e970ce6682c8` | fixture generator; fail-closed geometry asserts |
| `oracle_far.py` | `70c5783a65509277` | f64 oracle, vectorized decode, parameterized geometry |
| `compare_far.py` | `17beb8079727f9` | sentinel + oracle-tolerance comparator (same tolerances as compare_q1.py) |
| `census_analyze.py` | `e3cd6b71d11088` | plugin-log → run-record extractor |
| `spec-far.json` | `a6e698fb51e7d0` | canonical spec, absolute paths (== the run's spec.json) |
| `compile/int8so__g_ink_attn_split_span_q1.hsaco` | `5a417466b92fb5ea` | compiled q1, SDK 0.3.0, gfx1151 |
| `records/run-far.json`, `records/compare-far.json`, `records/census-far.json`, `records/census-analysis.json`, `records/oracle-xcheck.json` | — | records |
| `DESIGN-scale-granularity.md` | — | task-5 design note |

Fixture (`/home/user/projects/loom-optimized/tmp/deep-q1-far-20261218/emu-far/`): tokens=1,
spans=1, layer=0, length=1, **start=8191** (pos_0=8191), row=0, first=0, **pool=8192,
blocks=512** (max slot 8191 < pool), identity page map, seed 20261218, arena
**135,266,304 B** (`9953d24a45202cef…`; codes [0,16 MiB), scales [128 MiB, end) — no alias).
Geometry re-derived fail-closed from the kernel formulas: s_eff=64, n_pages=512, pg_chunk=8,
far_pg_end=448 → **FAR 448 pages (56 splits × 8) / NEAR 64 pages (8 splits × 8) = 87.5% of
page-visits FAR** (R8: 1/66 = 1.5% FAR). Bounded-score design inherited from R8 (codes [-2,2],
scales k/512, k∈[8,31]) — code×scale is f16-exact here (asserted in generator and oracle), so one
f64 oracle is valid for base and scale-out arms alike.

## Command outputs

1. Compile: `timeout 120 /home/austinsr/loom-0.3.0/.venv/bin/loom-compile …/out/llm.int8so.loom
   --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@g_ink_attn_split_span_q1 …` → rc=0;
   hsaco sha **`5a417466b92fb5eac594e3234723b26f70f5525698f8e43ccf5d7df1923b7426`** ==
   compile-table `scaleout:q1` row exactly; resources vgpr 88, sgpr 72, occ 100%, tier 16/16,
   spill 0, limiting max_waves, icount 2461, LDS 4352 B. Stale `17b5011f` not used.
2. Oracle cross-check: proven `work/l1-reader/oracle_q1.py` (unmodified) and `oracle_far.py` on the
   R8 rundir → expected.npz **byte-identical** (sha `69052b29acd1858c…` = the recorded one;
   pm/pl/po max_abs delta 0.0). FAR-fixture oracle: first-triggers 1344 = 24×56 ✓, decode
   exactness k/v True.
3. Bridge: `QUAL=/home/austinsr/rocjitsu-venus PRESET=gfx1151
   HARNESS=/home/austinsr/rocjitsu-venus/guest/harness-gfx1151 timeout 960 bash
   …/run_bridge.sh …/emu-far …/emu-far/spec.json 900` → **rc=0**, stderr verbatim:
   `DEVICE name=AMD Radeon Graphics arch=gfx1151 cus=16 wave=32 lds_kb=64 global_mem_gi=51.5 …`
   `harness: ok kernel=g_ink_attn_split_span_q1 grid=[1,8,64] block=[96,1,1] args=14`.
   Warnings: none. Outputs: pm/pl 6,144 B, po 786,432 B; **0 sentinel words, all finite**.
4. Compare (tolerances pm 1e-3 abs; pl/po 1e-2 abs + 1e-3 rel): **PASS**, n_over 0/0/0;
   max_abs delta pm `1.8576e-08`, pl `3.6203e-05`, po `7.3103e-07`. All 64 splits active
   (inactive-exact check vacuous).
5. Census (dispatch 12, grid [96,8,64] threads, 512 wgs × 3 waves = 1536 waves):
   **wave_instructions 14,119,296**; unique_mnemonics 86; families vector 68.8% / control 16.8% /
   scalar 9.7% / lds 3.6% / global 1.2%; host wall 0.792 s; tick envelope **22,530** simulated
   ticks (per-wg sum 5,767,680) — *not cycles*.

## Measured vs inferred

**Measured** (artifacts: `records/run-far.json`, `records/census-far.json`, plugin-out):
- R8 reference re-parsed from its own log (`work/opt2/runs/q1/scaleout/plugin-out/instruction-mix.log`
  dispatch 11; equals `records/l1-scaleout.json` arms.scaleout): **2,656,560** wave_instructions,
  same hsaco `5a417466…`. Ratio FAR/R8 = **5.3149×** for 7.75× the page-visits (12,288 vs 1,584
  active wave-pages; R8 also has 744 idle waves).
- Per-wave: 9,192.25 (FAR) vs 1,729.53 (R8). Naive per-wave-page: **1,149.03** (FAR, includes
  per-wave overhead amortized over 8 pages) vs R8 naive 1,677.12 (overcounts: includes idle waves).
- Exact per-loop structural fits (two-run linear system, idle waves contribute 0 — fits are exact
  integers): FAR page = LDS-staged path: 16 `ds_load_b64` + 16 `ds_load_u16` + 6 `ds_store_b64`
  (wave0 avg) + 2 `s_barrier` + 6 `global_load_b64`, **0** 16-bit global loads; NEAR page =
  direct-global: 16 `global_load_b64` + 16 `global_load_d16_b16`, 0 LDS. Checks: R8 `ds_load_u16`
  384 = 24 FAR visits × 16; FAR run 172,032 = 10,752 × 16; `global_load_d16_b16` 24,960 = 1,560 × 16
  (R8) and 24,576 = 1,536 × 16 (FAR).
- Largest ALU block per wave-page: i8→f32 software dequant `v_cvt_f32_i32_e32` 128 + `v_bfe_i32`
  96 + `v_ashrrev_i32_e32` 32 = **256 instr/page**; `s_waitcnt` 29.53/wave-page.

**Inferred** (from measured totals, model stated in `records/census-analysis.json`): per-FAR-page
cost band **P_FAR ∈ [1068.49, 1072.24]** wave-instructions (equation 10728·P_F − 24·P_N =
11,462,736; P_N bounded by R8's 1,677.12 naive; band width 0.35%). **Issue-vs-memory verdict from
counts: the FAR loop is issue/ALU-dominated** — vector+scalar = 78.5% of executions vs global 1.2%;
~2.4 KB global bytes per wave-page against ~1,149 instructions.

**Unknown / not claimed:** whether the FAR loop is DRAM-bound on silicon — the emulator has no
cycle, cache or DRAM model (tick span is simulated ticks); `s_waitcnt` is the only stall-side
signal. The fixture's 16 MiB codes region is nothing like a real 192K-context GiB-scale DRAM-resident
arena. Cycles, latency hiding and occupancy-on-silicon: not_attempted (no card in scope).

## Blocker

None. The run completed first try (rc=0, no warnings, oracle PASS). One harness note: the q1
dispatch id shifted 11→12 because the larger arena adds one harness fill/copy dispatch — harness
internal, not kernel behavior.

## Design note (task 5)

`DESIGN-scale-granularity.md` — scale-8/scale-16 granule variants: writer sites (3 kernels, 6 scale
stores + `@g_kv_offset8s`, deployed-file line anchors 42547–42557, 44568–44578, 44622–44625,
108167, 108214, 63), reader sites (q1 block index @45733, views @45814/45915, staging @45841–45849,
LDS @45701/45705, consumers @45858+; q2/q4 same shapes), oracle/generator parameterization,
compile-table + L1 + **granule-mismatch negative control** gates, and the storage.int8.loom
geometry-tuple coupling (capacity: sidecar ×2/×4; regime-specific committed medians must not be
mixed). Not started.

## Friction

- **Unclear directions:** the task's `grid [x,1,1]` and "granule 4 elems" were both wrong against
  the sources; I corrected both from the kernel/fixture rather than following the text (corrections
  above). Everything else matched the tree.
- **Surprising defaults:** none beyond what prior lanes recorded (bridge lock/sink behavior worked
  as documented; absolute spec paths just work).
- **Missing tooling:** `compare_q1.py` hardcodes START=1040 with no CLI override, so any
  non-R8 shape forces a new comparator (`compare_far.py` here); geometry should come from
  spec.json `_meta`. Same for `oracle_q1.py`'s pinned defaults (it does have CLI overrides — fine).

## Pre-existing findings (max 5)

1. l1-reader manifest hsaco pin `17b5011f…` is stale w.r.t. the deployed program (re-confirmed:
   `work/l1-reader/compile/int8__g_ink_attn_split_span_q1.hsaco` still `17b5011f…`); any lane
   reusing `runs/q1/int8/kernel.hsaco` prices the wrong generation. (First flagged in opt2
   REPORT Friction; still unfixed.)
2. The l1-reader note "no ds_read/ds_write in either compiled q1 arm … backend lowered the staged
   LDS path to direct global loads" (`records/l1-reader-int8.json` static_derivation.lds_note) is
   **false for the deployed hsaco `5a417466…`**: the FAR loop measurably uses LDS staging (this
   lane: 172,032 `ds_load_u16`, 21,504 `s_barrier` on FAR pages). It described the older program
   generation; future readers must not assume direct-global for deployed q1.
3. `compare_q1.py` START/NPAGES are module constants (no CLI) — shape-general fixtures silently
   get the wrong geometry checks unless someone notices; prefer reading `spec.json`.
4. Task-premise drift itself: two given facts (grid `[x,1,1]`, granule "4 elems") contradicted the
   pinned sources — worth a standing rule that fixture-affecting task facts get re-derived, as done
   here (fail-closed asserts in `gen_fixture_far.py` make the derivation machine-checked).
5. `work/opt2/records/l1-scaleout.json` records the R8 census but the per-mnemonic mix lives only
   in the run-dir plugin log; this lane re-parsed it. A `--extract` step in the lane tooling
   (like lean-kernel's `extract_counters.py`) would make census comparisons one command.