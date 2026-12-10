# apu-gdn-reuse-20261209 — the operand-reuse arm, built and measured (CPU + emulator, no card)

**Verdict up front: the lever is CLOSED.** The 32m/64m arm the falsifier asked for is already the
deployed kernel, and its `ds_load_b128` = 995,328 is the *floor* at 32 `v_wmma` per wave-iteration —
the registered targets (≤ 663,552 / ≤ 497,664) are unreachable because they count one LDS load per
mma operand while Loom's `vector.mma` operands are `vector<16xf16>` = 32 B/lane and always cost two
`ds_load_b128`. A second, different binary (16m × 128n) measures exactly the number its tiling
predicts, which confirms the law and therefore closes the lever.

Lane: medium, CPU + emulator only (no card window — the gu lane holds it). Worktree
`/home/austinsr/wt/gdn2` at `c8ca3ba`, campaign copied forward from
`tools/c2/apu-gdn-tile-20261209`.

## Step 0 — SMOKE (reproduced, 9 s)

```
PRESET=gfx1151 HARNESS=/home/austinsr/rocjitsu-venus/guest/harness-gfx1151 \
  bash /home/user/projects/lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_bridge.sh \
  <worktree>/tools/c2/apu-gdn-reuse-20261209/runs/base <spec.json> 1800
2026-12-09T23:50:07Z -> 2026-12-09T23:50:16Z  rc=0
```

`ds_load_b128` = **995,328**, `v_wmma_f32_16x16x16_f16` = 663,552, dispatch 7, grid 4608×8×1,
144 workgroups, 8 waves/workgroup, 50 unique mnemonics. The extracted dict is **byte-identical** to
the inherited `records/counter/base-instr-mix.json` (`runs/base/base-smoke.counters.json`,
`matches_recorded_base: true`). The y buffer hash is unchanged by the run
(`465e4d40…d4918c` before and after). No STOP.

## Step 1 — PREDICTION (written before the variant existed) → `PREDICTION.md`

Two arms predicted, then committed (`6cc86f9`) before `compile/variant.m16n128.hsaco` existed:

* **Arm R, the registered 32m × 64n arm** — 48 `ds_load_b128`/iteration → 995,328; matrix 663,552;
  LDS 36,864 B; falsifier CLOSED.
* **Arm C, 16m × 128n** — 72/iteration → 1,492,992; matrix 663,552 exact; lds family 1,678,464;
  global 252,000 ± 900; vector 2.94–3.06 M; scalar ±5 %; control unchanged; total 6.95–7.15 M;
  VGPR 168–200; y byte-identical to the base except the named 4,096 B dead-row window.

## The thing the task did not expect, found before any IR was written

The 32m/64m arm **already exists** — it *is* the measured base arm:

* `work/base-kernel.loom` (lines 3251–3709 of `llm.loom`) defines
  `wave_row_group = subgroup/2`, `wave_col_group = subgroup%2`, `wave_row = 32·wave_row_group`,
  `wave_cols = 64` → 4 row-groups × 2 col-groups, **32 m × 64 n per wave**, 2 m-subtiles ×
  4 n-subtiles, 32 wmma/wave-iter, 64 accumulator VGPR, 36,864 B stage — the tiling the falsifier
  names.
* Proof it is the measured binary: recompiling it (loom-compile 0.3.0,
  `--target=amdgpu:gfx1151 --format=amdgpu-hsaco`) reproduces `compile/base.m128i.hsaco`
  (`98a64c13…b15a3ed`) **byte-for-byte**; the emulator on that hsaco reproduces the recorded
  counters exactly (Step 0).
* `work/operand_reuse.py` turns the "is the w register actually shared?" question into a
  mechanical check on the repaired listing: **all 32** wmma sites resolved; **every** A operand and
  **every** B operand is filled by exactly **2** `ds_load_b128`; 8 A definitions each used by
  4 wmma (A reuse 4 — exists), 16 B definitions each used by **2** wmma (B reuse 2, not 8).
  8×2 + 16×2 = 48 sites = 995,328 executions exactly. `records/operand-reuse.json`.
  The lever's premise ("w reuse 8×→4×") is off by the 2-m-subtile reality *and* by the
  2-loads-per-value reality: the 8× in the record counts columns, the truth at 32m×64n is 2.

## Steps 2–4 — Arm C built, and it measures what its tiling predicts

`work/gen_variant_m16.py` → `work/variant-kernel.loom` (533 lines, kernel name unchanged so
`llm.loom`'s launcher still resolves; 32 `vector.mma`; 32 `vector.load %w_stage_view` vs the base's
16; staging, barriers, `scf.for` carrier set and LDS layout untouched) → spliced into
`work/variant.loom` → `compile/variant.m16n128.hsaco`
(`5808d8c7eabb39d727548b7a946a6730dbdc2dd9c49367bf57b619fa841451ad`, 13,320 B, 5,881 bytes differ
from the base — a real second binary).

| metric | predicted | measured | verdict |
|---|---|---|---|
| `ds_load_b128` sites in binary | 72 | **72** | exact |
| `ds_load_b128` executions | 1,492,992 | **1,469,664** | −1.56 % (iteration count, see gaps) |
| `v_wmma` sites / executions | 32 / 663,552 | 32 / **653,184** | sites exact |
| `ds_load_b128 ÷ v_wmma` | 2.25 (= 72/32) | **2.250000** | exact — the law confirmed at a second point |
| (base for contrast) | 1.5 (= 48/32) | **1.500000** | exact |
| `ds_store_b128` | 168,192 | 168,192 | exact |
| lds family | 1,678,464 | 1,647,072 | −1.9 % |
| global family | 252,864 (±900) | **252,864** | exact |
| vector family | 2.94–3.06 M | 2,976,552 | in band (−0.76 %) |
| scalar family | 608 k–673 k | 633,600 | in band (−1.1 %) |
| control family | unchanged 785,664 | **1,081,080** | **miss** (+295,416; `s_waitcnt` 401,472 → 694,404) |
| total wave instructions | 6.95–7.15 M | **7,244,352** | +1.3 % over band (the control miss) |
| VGPR | 168–200 | **144** (base 152) | **miss**, and in the opposite direction |
| y vs base (L1) | byte-identical | **byte-identical** (`465e4d40…d4918c`, `cmp` = 0 bytes) | pass |

Full record: `records/variant-m16n128.json`; counters `runs/variant/instr-mix.json`; run log
`runs/variant/.run-stdout` (`OK kernel=… grid=18,8,1 block=256,1,1`, rc 0, 9 s); listing
`work/variant.isa`, `work/variant.isa.rep` (1,131 slots).

### Where the prediction was wrong, and why

1. **Execution count per site.** Both families divide by exactly 20,412 executions per site in the
   variant but 20,736 in the base (−1.56 %). I inherited 20,736 from the base instead of deriving it
   from the variant's own live-wave set. The variant legitimately changes which waves are live
   (in tile 7 only 1 of 8 row-groups is live, vs 2 of 8 in the base's tiling), and the base's own
   number already showed that no wavefront skips its loop body — so my model of
   `iterations = f(tiling)` is wrong even though the site count is exactly right. Because the two
   families divide by the *same* number, this cannot invalidate the site-count law that the
   falsifier hinges on; it means the "iterations" field is not tiling-invariant and the next report
   must derive it, not inherit it.
2. **`s_waitcnt` / control family.** 8 LDS loads per k-step instead of 4 costs 292,932 extra
   `s_waitcnt` (+73 %). I predicted the control family unchanged. Any future LDS-traffic lever must
   price the wait schedule, not just the loads.
3. **VGPR.** I predicted register pressure would rise (72 operand registers live per k-step vs 48);
   the allocator ended at 144 (base 152) by packing more into VOPD/dual pairs
   (`v_dual_mul_f32` 93,312 → 105,984, `v_mul_f32_e32` 34,560 → 9,216). Live-range reasoning from
   the IR is not a reliable VGPR predictor on this backend; measure it.
4. **`ds_load_b32`** 9,216 vs predicted 17,280 — same root cause as (1).

## Answer to the registered falsifier

> patched build + venus counters, `ds_load_b128` 995,328 → ≤ 663,552 (w reuse 8×→4×) or ≤ 497,664
> (with x reuse 2→4), else the lever is closed.

The patched build exists and was measured twice: at 32m×64n (995,328, the deployed arm) and at
16m×128n (1,469,664, the arm the record's own table believed was deployed). Neither reaches either
threshold; the 16m×128n arm is 78 % *worse*. **Lever: CLOSED.** gdn's LDS read traffic cannot be
cut by operand sharing at any tiling that keeps 32 wmma per wave-iteration, because each operand
value costs 2 `ds_load_b128` and 32 wmma needs `m_w + n_w ≥ 6` operand values per k-step. The
remaining levers on that 36,864 B stage are the ones the gu lane already refuted (padding removal,
−50.6 %, p ≈ 6e-8) and the tier-6→tier-8 ceiling (4,096 B short), not tiling.

## Friction

1. **The task assumed the arm had to be created; it already existed.** Nothing in
   `records/wave-tiling-traffic.json` recorded the deployed kernel's actual tiling (32m × 64n), so
   the falsifier asked to "build" a tiling that was already measured, and its candidate table listed
   16m × 128n as the row that "the base is 1 m-subtile per wave" implies. Fix: a falsifier should
   carry the source-level tiling it measured (`work/base-kernel.loom` lines 57–64), not just a count.
   Cost: I spent the first ~40 min re-deriving from the IR what the record could have stated.
2. **`run_bridge.sh` writes plugin logs to the shared `$GUEST/plugin-out`**, so a second run in the
   same session overwrites the first arm's evidence unless it is copied out per run. The base arm's
   copy existed only as `runs/base/plugin-out-smoke/` (an odd name inherited from the parent lane)
   and the fresh run replaced the shared log. Fix: the bridge should take a per-run output dir, or the
   lane convention should be `runs/<arm>/plugin-out/` (which is what I used for the variant).
3. **`isa-decode.py --mix` requires a single-record JSON**, not the multi-line `instruction-mix.log`
   the bridge produces, and the failure mode is a Python `JSONDecodeError` rather than a message. I
   had to write `runs/variant/instr-mix.json` first. Fix: accept the log (take the record matching the
   isa's kernel) or say so in `--help`.
4. **No `compile/…report.json` for the variant** — the base arm had `base.m128i.report.json`, but the
   plain `--output=` invocation for the variant produced none, so VGPR/SGPR for the variant came from
   the emulator's counters instead of the compiler report. Not blocking; noted so the next lane
   reproduces the base's invocation (or documents how the report is produced).
