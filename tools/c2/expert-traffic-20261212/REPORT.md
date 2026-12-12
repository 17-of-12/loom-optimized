# Expert-traffic measurement (L2) — 2026-12-12

Task: measure the MoE expert term's real traffic instead of inferring it. The time is measured
(23.499809 ms/step); the bytes were not. Two guesses had already bracketed it: the byte scanner's
7,389,326,336 B/step (→ "impossible" 314.44 GB/s) and the profile lane's 230,916,448 B/step
(→ 9.83 GB/s). **Both were measured special cases of the same parameter** (see §6).

## 1. Shape of the representative dispatch

Step 12 of the 24-step window (`records/step12-expert-dispatches.json`, recomputed from
`analysis-20261212/decode_dispatches.csv`, sha256 `59880f3d…`, sum = 23,499,809.3 ns):

| kernel | n | grid (work items) | WG size | WG count | %n, %tokens | sum (ms) | mean (ns) |
|---|---|---|---|---|---|---|---|
| g_ink_moe_gu_nvfp4_w1_q8o_k2304_r4 | 44 | 8192 × 36 × 1 | 256 × 1 × 1 | 1,152 | 1,152, 32 | 13.412724 | 304,834.6 |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | 44 | 1024 × 576 × 1 | 32 × 1 × 1 | 18,432 | 2,304, 32 | 6.134295 | 139,415.8 |
| g_moe_gu_q8_0_fused_q8_k2304_r2 | 4 | 3072 × 576 × 1 | 96 × 1 × 1 | 18,432 | 1,152, 32 | 2.372227 | 593,056.8 |
| g_moe_dn_q8_0_q8_k1152_r2 | 4 | 2048 × 1152 × 1 | 64 × 1 × 1 | 36,864 | 2,304, 32 | 1.005751 | 251,437.8 |
| g_ink_moe_topk | 48 | 512 × 1 × 1 | 512 × 1 × 1 | 1 | — | 0.235207 | 4,900.1 |
| g_ink_moe_combine_sconv_spancap_add_c2304 | 48 | 1024 × 9 × 1 | 1024 × 1 × 1 | 1 | — | 0.339605 | 7,075.1 |
| **total** | | | | | | **23.499809** | |

`%tokens` = 32 = 4 rows × top-8 expert slots. `%a` = workgroup.x indexes the 32 (row, expert)
pairs; the expert is `w[ids[%a]]` — the expert buffer is indexed by the per-pair expert id, so the
per-dispatch expert demand is `32 × expert_bytes` in the no-overlap case and less when rows share
experts. The ids buffer is **not** in the trace, so the distinct-expert count E is inferred in §5.

Kernel layout (from `llm.loom`, lines 43470–44204 of the reproduce build; the minimal programs in
`work/gu/gu_min.loom`, `work/dn/dn_min.loom` are verbatim extractions):

- **gu**: rows_per = 32 → 36 row-groups of 32 output rows; 8 subgroups (256 lanes) × 4 rows each;
  per (pair): N = 1,152 rows, each row = gate side (K = 2,304) + up side (K = 2,304), nvfp4
  (4-bit + e4m3/16). Row = 2 × (1,152 B packed + 144 B scale) = **2,592 B**; expert =
  1,152 × 2,592 = **2,985,984 B** (the kernel's `%expert_bytes`). Output is int8 (q8o).
- **dn**: rows_per = 4 → 576 row-groups; 1 subgroup of 32; per (pair): N = 2,304 rows ×
  (K = 1,152 4-bit = 576 B + 72 scale, loaded as 18 blocks × 36 B) = **648 B/row**; expert =
  2,304 × 648 = **1,492,992 B**. Output is f32.
- **x** (gu input) row = 2,880 B (2,304 B h16q + 576 B scales); it is loaded **once per
  subgroup, per row-group WG** → re-read 36 × 8 = 288 times per (pair, dispatch).
- **x** (dn input = gu output) row = 1,440 B; re-read 576 times per (pair, dispatch).

## 2. What the kernel actually loads — rocjitsu gfx1151 emulator

Compiled the two kernels from the same IR (`loom-compile --target=amdgpu:gfx1151`,
`work/{gu,dn}/*.hsaco`, sha256s in the records) and ran the instruction-mix plugin at the exact
trace grids (full runs in `work/gu/runfull`, `work/dn/rundn`; gu also at 1 WG in `work/gu/run1wg`).

Gu (1,152 WG), per-workgroup dynamic wavefront instruction counts (full-grid ÷ 1,152 — exactly
linear, 1-WG run matches to the instruction):

| mnemonic | exec/WG | lane pattern | bytes/WG |
|---|---|---|---|
| global_load_b64 | 320 = 10 sites × 4 it × 8 waves | 8 full-wave (32 lanes) + 2 half-wave (16 lanes) per iter | 73,728 |
| global_load_u8 | 320 | same | 9,216 |
| global_load_b128 | 40 = 5 sites × 8 waves | 4 full + 1 half-wave | 18,432 |
| global_load_b32 | 40 | 4 full + 1 half-wave | 4,608 |
| s_load_b256 / b64 / b32 | 8 / 8 / 24 | scalar, once per wave | 352 + 48 (ids+gus) |
| ds_store_b32 / ds_load_b32 | 32 / 1 | lane-0 exchange / sg0 readback | (LDS) |
| global_store_b8 / b32 | 1 / 2 | sg0: int8 out + 2 scales | 40 |

**Per-WG: 82,944 B expert weights + 23,040 B x re-read + 64 B ids/gus** = exactly the static
derivation (32 rows × 2,592 B + 8 × 2,880 B). Per dispatch: **95,551,488 B weights +
26,542,080 B x** (weights = 32 × 2,985,984, i.e. the full expert per (pair) — the 36 row-groups
tile all 1,152 rows).

Dn (18,432 WG, 1 wave/WG), per WG: b64 12, u8 12, b128 3, b32 3, gstore_b32 4 → **2,592 B weights
+ 1,440 B x** per WG (4 rows × 648 B; x re-read once per row-group WG). Per dispatch:
**47,775,744 B weights + 26,542,080 B x** (weights = 32 × 1,492,992).

Deviation emulator vs static byte model: **0 bytes** on every family. Records:
`records/emulator-gu.json`, `records/emulator-dn.json` (hsaco/IR/spec sha256s, exec model ==
measured check).

q8 layers (4 each, 14.4 % of the step time) were not emulated; from their IR constants
(`row_bytes` 2,448/1,224, `expert_bytes` 5,640,192/2,820,096, rows 1,152/2,304): gu expert
5,640,192 B + dn expert 2,820,096 B = **8,460,288 B per (pair)**, same x re-reads (≈53.1 MB per
dispatch each). Marked as static-IR estimates in `records/byte-model.json`.

## 3. Per-step traffic (issued = what the load instructions demand)

| term | bytes/step |
|---|---|
| expert weights, 44 nvfp4 × 32 pairs × 4,478,976 B | 6,306,398,208 |
| expert weights, 4 q8 × 32 pairs × 8,460,288 B | 1,082,916,864 |
| x re-reads (gu+dn nvfp4 2 × 44 × 26.54 MB; q8 2 × 4 × 53.08 MB) | 2,760,376,320 |
| y stores (dn f32 44 × 9.44 MB, rest est.) | ≈ 415 MB+ |
| **issued total** | **≈ 9.8 GB/step** |

The x rows are 92 KB + 92 KB of **distinct** data per step re-read up to 576× — only
L2/L3-cached can keep them off DRAM (and must, see §5).

## 4. The two old guesses, identified

- **Byte scanner 7,389,326,336 B** = 4 rows × 48 layers × 8 slots × 4,810,759 B, where
  4,810,759 = (44 × 4,478,976 + 4 × 8,460,288)/48 to the byte — i.e. the **E = 32 (no cross-row
  dedup) weights-only** model. My computed E=32 weights total: 7,389,315,072 B (0.00015 % apart,
  their 4,478,984 vs 4,478,976 rounding). It was never "physically wrong" as bytes; 314 GB/s was
  only impossible as *DRAM* traffic because issued ≠ DRAM (x re-reads are cached, and E < 32).
- **Profile lane 230,916,448 B** = 44 × 4,478,984 + 4 × 8,460,288 — i.e. the **E = 1** model
  (one expert per layer, full cross-row dedup). It is the lower bound, off by ≈ 24× from the
  measured-time solution.

The true DRAM traffic is `E × 230,916,448 B + ~0.5 GB stores`, with E = distinct experts per
layer, E ∈ [8, 32].

## 5. Two ways and the verdict

Measured 23.499809 ms (recorded), Strix Halo gfx1151 streaming peak **228 GB/s measured / 256
spec** (loom-roofline strix-halo preset), same kernel family measured at **202–218 GB/s** elsewhere
on this APU (loom-kb inkling2 long-context).

1. **Issued way:** 9.8 GB / 23.5 ms = 417 GB/s > 228 peak ⇒ ≥ 55 % of issued loads are
   cache-served (the x re-reads, 2.76 GB of the 9.8 GB).
2. **DRAM way:** 23.499809 ms × 228 GB/s = 5.358 GB is the total-DRAM ceiling, so
   E ≤ (5.358 − 0.5 stores) GB / 0.2309 GB = **E ≤ 21**. The other side: E = 8 (the 1.5–2 GB
   hypothesis) would need only ≈ 9–11 ms for this term (1.85 GB at 200–228 GB/s + 2–5 ms compute
   floor from the 24.6 GFLOP/step) and would require 79 GB/s effective — 35 % of peak — for
   kernels whose sibling runs measure 202–218 GB/s. **Ruled out.**
   Self-consistent solution: **E ≈ 19–21 distinct experts/layer, DRAM ≈ 4.4–5.3 GB/step,
   effective ≈ 185–225 GB/s = 81–99 % of the 228 GB/s streaming peak.**

**Verdict: at the wall** — not "far from the wall". The 23.5 ms expert term is, within ~15 %,
the time to stream ~4.5–5.2 GB of expert weights at ~200–225 GB/s, and the same kernels
demonstrably stream at 202–218 GB/s on this device. Nothing to gain from bandwidth on this term.
The levers are byte-reduction: (a) better expert quantization (nvfp4 4-bit is already the floor
used here); (b) cross-row dedup — with E ≈ 20 of 32 slots, ~37 % of the per-layer expert slots
re-read an expert already resident for that layer; a per-layer shared-expert schedule would save
that fraction of the weight traffic directly.

**Uncertainties (stated):** E itself is not in the trace (ids buffer unrecorded) — it is bounded
by the measured time + the device's measured streaming peak and pinned by the same-kernel
202–218 GB/s evidence to 19–21. The ~0.5 GB of y stores is an estimate (dn f32 exact, q8
stores estimated). The compute floor (2–5 ms) is a FLOP estimate, not measured.

## Files

- `records/step12-expert-dispatches.json` — step-12 per-kernel dispatch stats (recomputed)
- `records/emulator-gu.json`, `records/emulator-dn.json` — emulator runs, exec model == measured
- `records/byte-model.json` — per-WG/dispatch/step byte model, E sweep, bounds, verdict
- `work/{gu,dn}/*` — extracted IR, HSACOs, specs, run dirs (`run1wg`, `runfull`, `rundn`)
- source trace: `tools/c2/apu-profile-20261212/analysis/decode_dispatches.csv` (sha256 in records)
- source IR: `projects/inkling/tmp/reproduce/apu/llm.loom` (gu 43470–43974, dn 43975–44204,
  q8 gu 66962+, q8 dn 66614–66749)

## Friction

- The `decode_dispatches.csv` `id` column is `dispatch-events:NNN`, not an integer — every
  script that does `int(r["id"])` silently parses zero rows (my first pass produced an empty
  record without erroring).
- The rocjitsu instruction-mix plugin counts **wavefront executions per dispatch**, not bytes and
  not lane-executions: bytes require the lane pattern (full-wave vs half-wave sites), which is only
  recoverable from the IR/asm. The raw `exec × width` column undercounts by up to 32× — a trap for
  anyone quoting "load count × width" naively.
- `loom-compile` of a 500-line extracted kernel needs the transitive helper funcs hoisted by hand
  (`g_ue4m3_to_f32`); no `--root` transitive closure. The q8 kernels call three more helpers
  (`g_q8_0_icodes`, `g_nvfp4_icodes`, `g_store_row`), which is what kept them out of the emulator
  this round.
- The 24-step window's q8 layers run ~22× slower than the same grid elsewhere in the trace
  (593 µs vs 26 µs per dispatch) — unexplained by shape; it is consistent with expert DRAM
  streaming in this window (E=32 q8 gives 152 GB/s gu, 358 dn — dn then also constrains E ≤ 17).
  Worth a look if the q8 layers get optimized.
