# apu-profile-deep-20261218 — current-program 4x192K HAL dispatch profile (7f5aefe6)

Card window run after draft-deep-20261218 restored production. It reuses the proven
`apu-profile-20261212` harness (`window.sh`, `capture.py`, shared poller) with the current
deployed program/deck; the first run's only deviation was that the wrapper set `D` rather than
the script's `WD`, so logs/records initially landed in the old campaign directory; the new
bundle and outputs were copied into this directory and the old campaign directory was restored
from the committed tree + its backed-up bundle. The wrapper now sets both `D` and `WD`.

## Pins / window

- Host strix-play (gfx1151, Radeon 8060S, 40 CU); production deck
  `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` sha `6db07d0a…`, current
  program `7f5aefe6…`, storage `8d386b65…`, `draft_depth 3`.
- Profiling flags: `--device_profiling_mode=dispatch-events,executable-metadata,queue-events
  --device_profiling_flush_interval_ms=200 --device_profiling_output=<D>/step4x192k.irpf`.
- Workload: one bounded 4x192K round (`capture.py`, old pinned prompt table, max_tokens 32,
  BENCHMARK-METHOD sampling), round wall **806.553 s**, all 4 requests HTTP 200.
- Bundle: `step4x192k.irpf` sha256 **ebbdc7cc33b90f248a3e13ce1db9148d6560a0429ae4820f5f88176ffacf975d**
  (45 MB; kept on strix, not committed). Probe phase passed and the measure-phase restore verified:
  units byte-identical to snapshot, 0 profiling flags left, program sha `7f5aefe6…`, registration
  ready, completion 391.
- Reader: `irpf-peek` (SDK 0.3.0 format); decode window anchored on
  `g_ink_attn_split_span_q1` (window has 28,558 dispatches, 2,849.483 ms device busy, 85 kernels).

## What the profile says

**Steady-state 4-row decode step (17 steps, 1,281 dispatches each, mean 115.681 ms, range
113.068–119.562 ms):**

| kernel | mean ms/step | % step |
|---|---:|---:|
| `g_ink_attn_split_span_q1` | **72.073** | **62.30%** |
| `g_ink_moe_gu_nvfp4_w1_q8o_k2304_r4` | 13.593 | 11.75% |
| `g_ink_moe_dn_nvfp4_w1_k1152_r4` | 6.280 | 5.43% |
| `g_ink_attn_split_swa_span` | 5.630 | 4.87% |
| `g_moe_gu_q8_0_fused_q8_k2304_r2` | 2.495 | 2.16% |
| `g_head_mv_t4_q8` | 2.280 | 1.97% |
| `g_pmv_q8_0_k2304_t4_q8_r1_m3` | 2.074 | 1.79% |
| `g_pmv_q8_0_k2304_t4_q8_r1_m5` | 1.929 | 1.67% |
| `g_mv_q8_0_k3072_t4_q8_r1` | 1.698 | 1.47% |
| `g_moe_dn_q8_0_q8_k1152_r2` | 1.072 | 0.93% |

Full list: `analysis/steady_step_table.csv` / `steady_report.json` (regenerable with
`python3 analyze_profile.py`). The full decode window has 22 q1-anchor groups; the last 5 have
`g_ink_attn_split_span_q4` real launches (31 launches, 331.86 ms total) and are why the
whole-window q1 share is 47.62% (1,357.06 / 2,849.48 ms); the steady 17-step regime is the
normal decode step and is dominated by q1.

**q1 is at the memory-bandwidth ceiling, not an instruction/occupancy problem.**
- q1 bytes per steady step: 4 rows × 8 global visits × ~192,005 positions × 2 planes ×
  1,088 B (1,024 B int8 codes + 64 B f16 scales) = **13.3697 GB**.
- q1 mean 72.073 ms → **185.7 GB/s**, matching the measured ~184.2 GB/s hot-bandwidth ceiling
  (`docs/WALL-TIME-MODEL-20261211.md`) and saturating the page-read path. q1 grid is
  `384 × 8 × 64`, VGPR 88 / rounded 96, occupancy 100%, LDS 4,352 B, spill 0; F1's separate
  FAR-shape emulator census (`tools/c2/deep-q1-far-20261218/REPORT.md`) shows the FAR loop is
  the dominant page path. More instruction cuts in the FAR loop cannot beat the byte floor.
- Therefore the deep-context fix is **fewer KV bytes per position**, not more q1 codegen work;
  q1 alone is ~72 ms of the ~115.7 ms step, MoE gu+dn is 19.9 ms (17.2%), SWA 5.6 ms.

## Drafting result alongside this profile

`tools/c2/draft-deep-20261218/RESULTS.md`: d3 vs d0 at 4x192K on `7f5aefe6` is **LOSS**
(4/4 pairs slower, median delta +5.877%, A d0 mean 114.072 vs B d3 120.499 ms/tok; d3 pool
committed 40.597 vs 32.654 GiB; draft accepted 31–34 per 1,020 decode tokens). Drafting gives no
deep-context uplift and costs ~6% + ~8 GiB; keep d3 only for the measured single-stream 32K/132K
win unless adaptive depth is built.

## Next lever (pre-screened)

`tools/c2/kv6-prescreen-20261218/REPORT.md` (synthetic-corpus calibrated KL gate 0.0028, same
ratio method as §48):
- **7-bit** symmetric g32: worst KL 9.09e-4 (gate ratio 0.325, PASS all corpora), 960 B/plane-pos
  vs 1,088 (−11.8%), q1 at 185.7 GB/s ~63.5 ms (~8% step cut).
- **6-bit g16** with f16 scales: worst KL 1.89e-3 (gate ratio 0.675, PASS), 896 B/plane-pos
  (−17.6%), q1 ~59.3 ms (~11% step cut); with 1-byte scales it becomes 832 B (−23.5%, q1 ~55 ms)
  but scale precision/lowering is untested.
- **6-bit g32** is marginal (gate ratio 1.080 FAIL); **5-bit** fails 2.9–6.6×; **4-bit** fails
  (§48 NO stands; symmetric-grid 4-bit is 21× rather than p40's 3,314× but still fails).
- Every format needs a real-KV card KL/quality gate before adoption; synthetic pre-screen is
  inference only. Next card-free step: test scale dtype (e4m3/e8m0) and asymmetric K/V bit widths,
  then build the chosen 6/7-bit packer+readers and L1/emulator gate; only then a card window.

## Evidence files

- `results/workload-summary.json`, `results/workload.jsonl`, `results/logs/*`, `results/records/*`
- `analysis/all.stdout.txt`, `all_kernels.csv`, `decode.stdout.txt`, `decode_dispatches.csv`,
  `steady_report.json`, `steady_step_table.csv`
- `run_profile.sh`, `analyze_profile.py`, `PLAN.md`
