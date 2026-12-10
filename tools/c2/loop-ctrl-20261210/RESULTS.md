# L3 `loop_ctrl` fusion — results (2026-12-10)

Product of the lane (per `CONTRACT.md`): **a measurement** — per-shape emulator census and a
batch-size rule — plus a byte-identical fused kernel and a rewired variant program. No card.

## Verdict

**The fusion is built, proven byte-identical, and measured: it is never cheaper than the base
3-dispatch chain on any axis, at any t in [1, 63]. The batch-size rule is "no crossover — keep
the base chain for all t < 64."** The bit-identity constraint forces one workgroup per token to
compute all 64 rank rows (Phase B, 320 sequential dotf iterations); the base spreads those rows
over 64 workgroups. The fused kernel's per-WG critical path (18,433 emulator ticks) and its
per-token instruction count (134,050 vs 84,056–142,920) dominate the base chain everywhere, and
the 2-fewer-dispatches-per-plane saving at t=1 does not offset it. A failed fusion, reported as
a measurement (contract §4.3).

## Gates

| # | gate | result | record |
|---|---|---|---|
| 1 | base + fused kernels compile, gfx1151 + gfx1201, register/LDS/occupancy table | **pass** | `records/compile.json` |
| 2 | L1 byte-identical `out` vs staged base chain, t=1 (mv_r1) and t=59 (mv_t4_r1), 3 negative controls | **pass** (0/9,216 and 0/543,744 differing bytes; all controls fire) | `records/l1-gate.json` |
| 3 | per-shape census, sweep t ∈ {1,2,3,4,8,16,32,48,59}, batch-size rule | **pass** (rule: no crossover) | `records/census.json` |
| 4 | variant program rewires the 48 non-gemm q/k/v branches; full-program compile, both targets; product parity | **pass** (t=1 product differs by exactly the concat_rms→fused request swap; t=64 product identical; gfx1201 t64 failure pre-existing and byte-identical to base) | `records/variant-compile.json` |

## The census (per plane, per token, emulator gfx1151, dispatch chains)

| t | base W-instr/tok | base tick span | fused W-instr/tok | fused tick span | W-instr ratio | tick ratio |
|---|---:|---:|---:|---:|---:|---:|
| 1   | 108,008 | 3   | 134,050 | 18,433 | 1.241 | 6,144 |
| 2   | 142,920* | 3   | 134,050 | 18,433 | **0.938** | 6,144 |
| 3   | 103,677 | 3   | 134,050 | 18,433 | 1.293 | 6,144 |
| 4   | 84,056  | 3   | 134,050 | 18,433 | 1.595 | 6,144 |
| 8   | 84,056  | 3   | 134,050 | 18,433 | 1.595 | 6,144 |
| 16  | 84,056  | 5   | 134,050 | 18,433 | 1.595 | 3,687 |
| 32  | 84,056  | 7   | 134,050 | 18,433 | 1.595 | 2,633 |
| 48  | 84,056  | 9   | 134,050 | 18,433 | 1.595 | 2,048 |
| 59  | 85,054  | 11  | 134,050 | 36,866† | 1.576 | 3,352 |

\* base t=2 anomaly: `g_mv_bf16_k4608_t4_r1` pads T=2 up to 4 tokens (4× work for 2 tokens).
† 59 fused workgroups exceed the VM's concurrent-WG residency (≈48); the dispatch takes two
18,433-tick waves.

Global bytes (analytic, per token, per plane): base 1,263,104 B → fused 1,207,296 B, saving
55,808 B (cat 2×18,432 + z 2×256 + cur/msg re-read 18,432; the contract's 55,648 figure is 160 B
off in its arithmetic). The emulator's `families.global` counter counts instructions, not bytes,
so this is a byte-model figure.

**Batch-size rule (contract §4.3):** the smallest t at which fused per-token cost is ≤ base in
**both** metrics — does not exist in [1, 63]. Wave-instr: fused ≤ base only at t=2 (0.938, an
artifact of the base padding anomaly). Tick span: fused/base 2,048–6,144×. → **keep the base
chain for all t < 64; `g_ink_ctrl_fused` is not selected by any rule.**

## Why the fusion loses (measured, not speculative)

1. **WG-parallelism loss.** Base S2 grid is (T, 64): the 64 rank rows live in 64 workgroups, each
   doing one (dotf + subgroup.reduce) per workitem — measured 1 tick/WG. The fused kernel's
   bit-identity constraint (Phase C consumes the 64 gate rows in the same WG) forces grid (T, 1)
   with 64 sequential rows × 5 waves per WG — measured 18,433 ticks/WG. The tick ratio measures
   this serialization, and the parallelism-free wave-instruction metric confirms the verdict
   (fused 134,050/tok ≥ base 84,056–108,008/tok at every t except the t=2 padding artifact).
2. **Occupancy.** Fused: 152 VGPR + 38,912 B LDS → 6/16 subgroups (37%, LDS-limited) vs base
   kernels 8–16/16 (compile report; no bank-conflict term in that model).
3. **Upstream comparison.** llama.cpp keeps the win because its two-kernel split (256-thr down
   block + 160-thr up block) preserves (token, group) block parallelism and uses *new* (non-
   bit-identical) accumulation. Our bit-identity single-kernel design does not. A future parallel
   fused design (64-row WG grid, cross-WG gate exchange) could recover the byte saving but would
   need a second dispatch or an LDS-free cross-WG scheme — a new lane, not this one.

## What was verified, with the evidence

- **L1 byte-identity** at t=1 (9,216 B) and t=59 (543,744 B): `sha256(out_ref) ==
  sha256(out_fused)` (`973de693…`, `b2b3a3f9…`); negative controls: W_down bit-flip → 8,213 /
  495,509 bytes differ; pairwise combine → 827 / 52,144 differ; cur-zero-row0 guard path →
  mutated chain ≡ fused (0 diff), both ≠ original. `records/l1-gate.json`, artifacts
  `work/chains/{t1,t59}/`.
- **Tick calibration** (single-WG probes): barriers and LDS traffic free (1 tick), subgroup
  reduce 16/iter, loop-carried dotf 48/iter, zero-start dotf+reduce 16/iter; the fused 18,433
  decomposes against these primitives with Phase B's 320 dotf iterations dominant.
  `work/chains/tickcal/`, `records/census.json`.
- **Variant parity:** 792 launch sites removed / 144 added, exactly one per (layer, plane) on
  the non-gemm branch (all of concat_rms, mv_r1/mv_t4/mv_t4_r1, apply, apply_lv on that branch;
  FFN plane and %gemm branch untouched); fresh request-dump comparison: t=1 product = base −
  concat_rms request + fused request (50/51 other request sources identical; remaining blob byte
  deltas are 2-byte module-handle shifts), t=64 product strings-text-identical (0 diff).
  `records/variant-compile.json`, `work/{fbase,fvar}-{t1,t64}/`.
- **Compile matrix:** variant full program compiles 51/51 (t1) and 649/649 (t64) requests on
  gfx1151, 51/51 on gfx1201; gfx1201 t64 fails 0/649 with the **pre-existing**
  `g_ink_attention_flash2_far` vector.mma/fragment rejection, byte-identical to the base's
  failure (not introduced by the variant). Fused-kernel hsaco recompiles byte-identical
  (gfx1151 `982fb72c…`, gfx1201 `6d78b1d4…`) — the L1-verified artifacts.

## Artifacts

- kernel: `work/kernels/ctrl_fused.kern.loom` (`63415e6d…`); program: `work/llm_ctrl_fused.loom`
  (`c5140886…`); generator: `work/make_ctrl_fused.py` (`2c64960e…`); base program
  `/home/user/projects/inkling/tmp/reproduce/apu/llm.loom` (`c8ab834b…`).
- hsaco: `work/compile/{base,fused}-{gfx1151,gfx1201}.hsaco` (+ `recheck-fused-*` fresh
  recompiles); reports `work/compile/*.report.json`.
- census: `work/chains/sweep.json`, `work/chains/{t1,t59}/result.json`,
  `work/chains/tickcal/`.
- variant build harness: `work/compile_variant/variant_build{,.c}`; products
  `work/compile/{vf,f-b,f-v,f-bt64,f-vt64}*.art0`; request dumps `work/{fbase,fvar}-{t1,t64}/`.
- records: `records/{compile,l1-gate,census,variant-compile}.json`.

## Friction

- The contract's apply_lv site count (96) and global-bytes figure (55,648 B) are both wrong by a
  small margin (actual 72; 55,808 B) — the non-gemm branch is plane-asymmetric for apply_lv.
  Both corrected in the records.
- `VARIANT_DUMP_REQUESTS` in `variant_build.c` silently no-ops when the directory does not exist
  (`if (!f) continue;`); cost a re-run. Worth a fail-closed mkdir in the harness.
- Request blobs embed 2-byte module handles that differ between base and variant even for
  identical kernel sources; the `strings`-text multiset (not raw blob multiset) is the stable
  comparison, and the first-`g_`-string per blob is **not** the export name (leading source
  comments win) — the fused request's census name is `g_ink_concat_rms` (its Phase A comment).
  A small extractor in `work/compile_variant/` would prevent re-deriving this.
- The tick model's per-kernel absolute values for the base mv kernels (1 tick/WG) sit far below
  the model's own calibrated per-op floor (≥16 ticks/op) — plausible because the base parallelizes
  rows over WGs (one dotf+reduce per WG), but worth a model sanity probe if the tick metric is
  ever used as a wall-time proxy.
