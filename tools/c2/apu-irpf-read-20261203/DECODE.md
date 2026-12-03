# apu-irpf-read-20261203 — reading `decode4x192k.irpf` (the decode-heavy bundle)

Scope: the second-generation bundle of the same profiling window — the one captured **with**
`queue-events` and `executable-metadata` and a 200 ms flush interval — read end to end on
**venus only**. The single remote action was one `scp` from strix-play. Everything below is
`profile_core::irpf::summarize` / `project::load_input` output or arithmetic on the producer's own
dispatch `start`/`end` ticks; the two derived numbers (step period, KV bandwidth) print the
arithmetic used. Reader: `reader/` in this directory (v0.2.0, `main.rs::family()` now maps all
92 kernel names the bundle carries — `g_ink_attn_split_span_l1` moved from `other` to `attention`).

```sh
sshpass -p '***' scp -o StrictHostKeyChecking=no \
    austinsr@192.168.6.143:apu-prof-20261203/decode4x192k.irpf /tmp/decode4x192k.irpf
$ ls -l /tmp/decode4x192k.irpf && sha256sum /tmp/decode4x192k.irpf
-rw-r----- 1 austinsr austinsr 80061025 Dec  3 13:35 /tmp/decode4x192k.irpf
45739a1f3598a24f976918df669cabadf43c20572f1f05e4dd07dd6bde6f6fa9   # == capture record 45739a1f3598a24f…
RUSTUP_TOOLCHAIN=1.93 cargo build --release --manifest-path tools/c2/apu-irpf-read-20261203/reader/Cargo.toml \
    --target-dir /home/austinsr/irpf-peek/target
./…/irpf-peek /tmp/decode4x192k.irpf tools/c2/apu-irpf-read-20261203/decode_kernels.csv --top 20 --raw
./…/irpf-peek /tmp/decode4x192k.irpf --steps --kv --top 6 --steps-csv tools/c2/apu-irpf-read-20261203/decode_steps.csv
```

## 1. The bundle, and what it actually contains

| field | value | source |
|---|---|---|
| format / header | `HRX native profile · IRPF 2.0`, magic `IRPF` v2.0, header 24 B | raw scan |
| declared length vs file | 80,061,025 B vs 80,061,025 B | raw scan / `ls` |
| finalized / failedSessions | `true` / `[]` | `irpf::summarize` |
| sessions / producer | 1 / `amd-gpu` | `irpf::summarize` |
| dispatch records | **866,090** kept | `dispatchEvents` |
| producer-declared drops | **51,676** (`dispatch-events`, 6 of 432 dispatch chunks flagged `CHUNK_FLAG_TRUNCATED`) | `truncated` + raw scan |
| kept / (kept + dropped) | 866,090 / 917,766 = **94.37 %** ← the "94.4 %" of the capture record | arithmetic |
| queue events | **14,490** (`queue-events` family; counted, not imported — see §5) | `queueEvents` |
| functions / code objects | 184 / 184 (52 in `step4x192k.irpf`) | `functions`, raw scan |
| distinct kernels in records | **92** | `decode_kernels.csv` |
| time axis | raw device ticks, 99,810,000 Hz, origin 111,670,895,843,680; axis 0 → 1,256,656,982,065.9 ns | `Capture` |
| capture span | **1,256.657 s** | `Capture.end - .start` |
| dispatch time / union | 1,250.972 s / 1,250.972 s (**99.55 %** of the span) | §6 |

**The bundle is not only decode.** Its 1,256.657 s span reproduces the whole four-row round
(baseline 1,249.7 s). Only its last **47.461597 s** is the decode phase: `g_ink_attn_split_span_l1`
first runs at t = 1,209,143,419,036.2 ns, and every prefill kernel's `last_end` is
1,208.6–1,209.1 s. Everything before t = 1,209.1 s is the prefill of the four 191,996-token rows.
So all decode answers below are windowed (`--window-anchor`), and the unwindowed per-kernel table
mixes the two regimes.

## 2. Per-kernel table (top 20 of 92; all 92 in `decode_kernels.csv`)

| kernel | family | n | total ms | mean ms | p50 ms | max ms | share |
|---|---|---|---|---|---|---|---|
| g_ink_attention_flash2_ts2 | attention | 1504 | 721236.230 | 479.545 | 464.466 | 1236.536 | 57.65 % |
| g_moe_ggu_nvfp4_fused_sc_k2304 | moe | 8272 | 96833.798 | 11.706 | 11.743 | 12.459 | 7.74 % |
| g_moe_gdn_nvfp4_k1152 | moe | 8272 | 58250.919 | 7.042 | 7.060 | 7.655 | 4.66 % |
| g_gemm_q8_0_store_m256 | prefill_gemm | 54144 | 54045.307 | 0.998 | 0.770 | 1.812 | 4.32 % |
| g_ink_attention_flash2_swa | attention | 7520 | 46765.924 | 6.219 | 6.238 | 7.165 | 3.74 % |
| **g_ink_attn_split_span_l1** | **attention** | **2032** | **35135.560** | **17.291** | **17.270** | **18.241** | **2.81 %** |
| g_ink_attention_flash2_partial | attention | 1504 | 25837.309 | 17.179 | 17.223 | 37.285 | 2.07 % |
| g_ink_ctrl_apply_pre | other | 18048 | 18616.115 | 1.031 | 1.032 | 1.371 | 1.49 % |
| g_ink_bf16_proj | prefill_gemm | 29346 | 17291.966 | 0.589 | 0.006 | 3.057 | 1.38 % |
| g_moe_combine_sorted_lv | combine | 9024 | 14844.758 | 1.645 | 1.648 | 1.969 | 1.19 % |
| g16_ink_attn_split_listed | attention | 1504 | 13633.982 | 9.065 | 8.827 | 35.873 | 1.09 % |
| g_row_scale_f16_live_lv | quantize | 27072 | 13145.754 | 0.486 | 0.555 | 0.776 | 1.05 % |
| g_ink_concat_rms_lv | norm_conv | 18048 | 12865.957 | 0.713 | 0.713 | 0.967 | 1.03 % |
| g_moe_route_tr_live | moe | 9024 | 11963.485 | 1.326 | 1.331 | 1.501 | 0.96 % |
| g_ink_sconv_stat_c1024 | norm_conv | 15040 | 11716.815 | 0.779 | 0.791 | 1.121 | 0.94 % |
| g_ink_rms_norm_plane_f16_lv | norm_conv | 28576 | 11390.740 | 0.399 | 0.387 | 0.623 | 0.91 % |
| g_ink_mix2 | prefill_gemm | 28428 | 10799.489 | 0.380 | 0.004 | 1.877 | 0.86 % |
| g_ink_sconvt_stat_add_c2304_lv | norm_conv | 16544 | 10262.486 | 0.620 | 0.622 | 0.954 | 0.82 % |
| g_moe_ggu_q8_0_fused_k2304 | moe | 752 | 8844.951 | 11.762 | 11.776 | 12.292 | 0.71 % |
| g_row_scale_f16_tiles | quantize | 9024 | 8670.796 | 0.961 | 0.959 | 1.310 | 0.69 % |

Family rollup (whole capture, all 92 kernels — `decode_kernels.csv`):
attention 40,249 rec / 846,731.210 ms / **67.69 %** · moe 83,332 / 188,080.450 ms / 15.03 % ·
prefill_gemm 167,542 / 101,592.828 ms / 8.12 % · norm_conv 296,483 / 53,482.399 ms / 4.28 % ·
quantize 49,540 / 21,973.016 ms / 1.76 % · other 54,048 / 20,370.380 ms / 1.63 % ·
combine 57,014 / 15,213.167 ms / 1.22 % · gemv 116,784 / 2,194.809 ms / 0.18 % ·
lm_head 910 / 1,332.598 ms / 0.11 % · metadata (`__command_launch_counts_0`) 188 / 0.819 ms / 0.00 %.

## 3. `span_l1` vs the flash2 prefill attention (the two regimes, separated)

| kernel | grid | n | total ms | mean ms | min ms | max ms | window (ns) | regime |
|---|---|---|---|---|---|---|---|---|
| g_ink_attn_split_span_l1 | 384 × 8 × 256 | 2024 | 35,064.508 | 17.324362 | 13.537 | 18.241 | 1,209,143,419,036.2 → 1,256,495,648,281.7 | decode, 4 rows |
| g_ink_attn_split_span_l1 | 192 × 8 × 256 | 8 | 71.052 | 8.881500 | 8.781 | 9.022 | 1,256,505,523,725.1 → 1,256,605,015,840.1 | decode, 2 rows |
| **g_ink_attn_split_span_l1 (all)** | | **2032** | **35,135.560** | **17.291122** | 8.781 | 18.241 | | **2.81 % of capture** |
| g_ink_attention_flash2_ts2 | 49152 × 8 × 1 | 1504 | 721,236.230 | 479.545 | 9.012 | 1236.536 | 5,591,920,459 → 1,209,044,403,948 | prefill |
| g_ink_attention_flash2_swa | 24576 × 8 × 1 | 7520 | 46,765.924 | 6.219 | 3.328 | 7.165 | 5,385,080,583 → 1,208,618,214,227 | prefill |
| g_ink_attention_flash2_partial | 98304 × 8 × 1 | 1504 | 25,837.309 | 17.179 | 0.041 | 37.285 | 5,601,213,716 → 1,209,078,875,363 | prefill |
| g16_ink_attn_split_listed | (not recorded) | 1504 | 13,633.982 | 9.065 | 0.005 | 35.873 | 5,601,886,715 → 1,209,111,791,865 | prefill |
| g_ink_attention_flash2_partial_swa | 98304 × 8 × 1 | 7520 | 1,856.220 | 0.247 | 0.046 | 0.352 | 5,389,953,642 → … | prefill |
| g16_ink_attn_split_listed_swa | (not recorded) | 7520 | 681.318 | 0.091 | 0.004 | 0.196 | 5,390,192,416 → … | prefill |
| g_attention_fallback_list | 256 × 1 × 1 | 188 | 10.702 | 0.057 | 0.053 | 0.305 | 5,375,226,741 → … | prefill |
| g_ink_attn_split_span / _swa / _swa_span | 96/192 × 8 × … | 797 | 42.169 | | | | 10,110,079 → 137,765,224 | t≤1 → 0.14 s (single-row warm-up) |

* `span_l1` = **2,032 dispatches, 35,135.560 ms, mean 17.291122 ms = 2.81 %** of the capture's
  dispatch time, and **74.0 %** of the decode-phase wall time (35.136 s of 47.462 s).
* The 8 launches per step at grid_x 384 = 4 rows × 96 lanes confirms the audited grid
  (SPAN_L1.md §3, `workgroups(spans, 8, 256)`); the single 192 (2-row) group is the tail step.
* The two regimes never coexist: prefill attention ends at 1,209.111 s, `span_l1` starts
  31.6 ms later. Attributing the 57.65 %-share `flash2_ts2` (mean 479.5 ms, max 1.236 s) to
  "decode" would be wrong — it is 8 × 188 prefill-chunk launches (8 full-attention layers ×
  188 chunks; `g_attention_fallback_list` 188 and `g16_ink_attn_split_listed` 1504 = 8 × 188).

## 4. One four-row decode step (reconstructed from the timestamps)

`--steps --anchor g_ink_attn_split_span_l1`: the anchor's inter-start series is periodic with
k = **8** (normalised MAD, best candidates `8:0.0145`, 16:0.0180, 24:0.0183, 56:0.0175,
64:0.0174 — i.e. 8 and its multiples), and 2,032 / 8 = **254 steps** (253 with 4-row launches,
1 with 2-row).

| measure | value | vs expectation |
|---|---|---|
| anchor dispatches per step | 8 (= the 8 full-attention slots, SPAN_L1.md §3) | 8 ✓ |
| dispatch records per step | mean 1730.3, p50 1731, max 1731 (tail step 1,555) | — |
| step period p50 / mean | **187.594349 ms** / 187.201995 ms (min 157.868, p90 189.617, max 191.296) | **192.7 ms → −5.106 ms (−2.650 %)** |
| window span ÷ steps | 47,461.596804 ms / 254 = 187.595244 ms | same |
| summed dispatch duration per step | mean **185.576108 ms**, p50 186.327963, max 189.737541 | 98.9 % of the period |
| intra-step inter-dispatch gap | 439,244 samples: mean 740.2 ns, p50 601.1 ns, max 1,379,260.6 ns | — |
| gap from a step's last end to the next step's first start | mean 610.2 ns, p50 601.1 ns, max 641.2 ns | the queue never idles between steps |

Step 127 of 254 (`decode_steps.csv` row 127): start 1,232,859,735,968.3, end 1,233,048,615,208.9,
span 188.879241 ms, 1,731 records, summed 187.596834 ms, **99.32 % busy**. Its 8 `span_l1` launches:

```
start 1232859735968.3 end 1232876802474.7 dur 17.066506 ms grid 384 × 8 × 256   (layer slot 0)
start 1232882038062.3 end 1232899762017.8 dur 17.723956 ms grid 384 × 8 × 256   (1)
start 1232904941939.7 end 1232922260925.8 dur 17.318986 ms grid 384 × 8 × 256   (2)
start 1232927704188.0 end 1232944905630.7 dur 17.201443 ms grid 384 × 8 × 256   (3)
start 1232950586544.4 end 1232967844173.9 dur 17.257629 ms grid 384 × 8 × 256   (4)
start 1232973662228.2 end 1232990832972.6 dur 17.170744 ms grid 384 × 8 × 256   (5)
start 1232997138753.6 end 1233014434695.9 dur 17.295942 ms grid 384 × 8 × 256   (6)
start 1233020849363.8 end 1233038115569.6 dur 17.266206 ms grid 384 × 8 × 256   (7)
```
and its composition (top): `span_l1` 8 rec / 138.301413 ms, `g_ink_moe_gu_nvfp4_w1_k2304_r4` 44 /
14.659854, `g_ink_moe_dn_nvfp4_w1_k1152_r4` 44 / 6.891855, `g_ink_attn_split_swa_span` 40 /
6.015670, `g_mv_q8_0_k2304_t4_q8_r1` 240 / 5.267368, `g_head_select` 1 / 2.972768,
`g_moe_gu_q8_0_fused_q8_k2304_r4` 4 / 2.281535, `g_mv_q8_0_k3072_t4_q8_r1` 48 / 1.711652,
`g_head_mv_t4_q8_p40` 1 / 1.281996, `g_ink_attn_combine_l1` 48 / 0.828855, `g_ink_ctrl_apply` 96 /
0.788378 … (1,731 records in total).

## 5. The money question — is `span_l1` the whole step?

Model (given, and equal to the audited geometry in SPAN_L1.md §3/§5): one four-row step visits the
8 full-attention layers and reads, per row, 191,971 positions × 2,048 B (K plane + V plane,
1,024 B each) → **1,572,626,432 B per dispatch**, ×8 = **12,581,011,456 B per step unique**;
×3 duplicate fetches (the 3 waves issue byte-identical addresses) = **37,743,034,368 B per step**.

```
measured span_l1 time, four-row step      138.328975 ms   (8 × 17.291122 ms mean; step 127: 138.301413)
unique bytes / that time       12,581,011,456 / 0.138328975 s  =  90.95 GB/s     (tool: 90.775 GB/s mixed)
×3 duplicate bytes / that time 37,743,034,368 / 0.138328975 s  = 272.85 GB/s     (tool: 272.326)
unique bytes / measured period 12,581,011,456 / 0.187594349 s  =  67.06 GB/s
unique bytes / expected period 12,581,011,456 / 0.192700000 s  =  65.29 GB/s   ← the 65 GB/s figure, exactly
```

**Answer: no — `span_l1` is not "the whole 45.9 ms", and 65 GB/s is not a measurement of it.**

1. `span_l1` alone is **138.33 ms** of the 187.59 ms step period (**73.7 %** of the wall, 74.5 % of
   the step's 185.58 ms of dispatch time). The scaling window's **45.9 ms of dispatch time per
   step is 3.0× too small** to be the step's real dispatch time: even this one kernel is 138.33 ms,
   and the full 1,731-launch step sums to 185.58 ms — i.e. the step is 98.9 % packed, with 601 ns
   median between launches. The 45.9 ms came from the earlier 4,096-of-426,074-record bundle; this
   capture says there is no idle time in a decode step to recover.
2. **65 GB/s is exactly `unique KV bytes ÷ step period`** (12.581 GB / 0.1927 s = 65.29). It is a
   bookkeeping number over the whole period, not this kernel's bandwidth: `span_l1`'s own effective
   bandwidth is **90.95 GB/s** (1.40× the figure) and the ×3 request rate would need **272.85 GB/s**,
   above the part of the machine any single kernel can reach — consistent with SPAN_L1.md §5, which
   already classified the 2 redundant fetches per 128 B line as cache (merged/L1) traffic, not DRAM.
   So the 65 GB/s figure is *not* sliceable to `span_l1`: slicing it to the kernel would give 65 GB/s
   × (138.33/192.7) = 46.86 GB/s — while the kernel itself provably moves 90.95 GB/s.
3. Consequence for the LDS patch (`bbd1589a…`, 3 fetches → 1): it cannot save DRAM bytes it never
   fetched (the duplicates are L1 hits) — its ceiling is the removed `vmcnt(0)` drains and issue
   slots, not bandwidth. `span_l1` at 138.3 ms is the only ≥ 70 % term in a decode step; everything
   else in the step is 47.3 ms across 1,723 other launches.

## 6. Queues — one queue, and the rows cannot interleave

```
type family                        records   payload_B   dropped  trunc  queues  stream_ids  ordinals
2    dispatch-events                   432    76,215,920    51,676      6       1          1  0
2    queue-events                      458     1,506,960         0      0       2          2  0,4
2    queues                              5           120         0      0       5          5  0,1,2,3,4
2    executable-code-objects           184     2,043,952         0      0       1          1  none
2    executable-code-object-loads      184         7,360         0      0       1          1  none
2    executable-functions              184        15,445         0      0       1          1  none
2    executables                       184         7,360         0      0       1          1  none
2    command-buffers                     6           288         0      0       1          1  none
2    devices                             2            80         0      0       1          1  none
1/3  session                        1 + 1             0         0      0       —          —  —
```

* **All 866,090 dispatch records are on one queue** (`HRX queue 0`; 432 dispatch chunks, all with
  queue_ordinal 0; 1 command-buffer stream). The device's queue table lists 5 queues (0–4) and the
  `queue-events` family carries records on **two** (0 and 4) — 14,490 queue events — but only queue
  0 ever received work in this capture.
* **Serialise, not interleave — and it is structural.** 0 overlapping pairs over 866,090 records
  (union == sum == 1,250,971,674,471.6 ns), so nothing ever ran concurrently with anything. At four
  rows the model does not even *have* per-row attention launches: the launch geometry encodes the
  batch in `grid_x` (384 = 4 rows × 96 lanes), so one `span_l1` launch serves all four rows. There
  is no per-row queue to interleave.
  Adjacent step boundaries (ns): 1,232,671,797,224.7 → 1,232,859,735,968.3 → 1,233,048,615,208.9 →
  next …, each gap 601.1 ns; `queue-events` sub-record timestamps are not importable
  (profile-core counts that family only), so the admission-side view is limited to the count.

## 7. Gaps: what is not a dispatch

* span 1,256,656.982 ms, dispatched 1,250,971.674 ms, union 1,250,971.674 ms → **not a dispatch:
  5,685.308 ms = 0.4524 % of the span**.
* 866,089 gaps: min 561.1 ns, p1 561.1, p50 601.1, p90 641.2, p99 681.3, max 4,307,255,475.4 ns.
  Distribution: < 1 µs 865,498 gaps (532.1 ms, 9.36 % of idle) · < 10 µs 115 · < 100 µs 15 ·
  < 1 ms 430 (145.7 ms) · < 10 ms 22 (68.7 ms) · < 100 ms 4 (66.1 ms) · < 1 s 4 (564.9 ms) ·
  **≥ 1 s: 1 gap of 4,307,255,475.4 ns (4.307 s) = 75.76 % of all idle**, between
  `g_ink_qr_prep` (end 1,067,912,423.6 ns) and `g_token_info` (start 5,375,167,899.0 ns).
  The 4 next-largest (147.8 / 147.0 / 146.2 / 124.0 ms) all sit at the same place: the
  single-row warm-up at t ≤ 0.14 s ending at 1.07 s, then the 4-row round starting at 5.38 s.
* 32 busy bursts; the largest (14.939 s → 237.059 s, 125,611 records, 222.022 s busy) and
  5 more of 176.2/148.0/135.7/129.9 s are prefill phases; the decode phase is the tail burst at
  1,209.14–1,256.61 s (47.46 s).
* **Caveat:** the capture covers 1,256.657 s of a round that itself is mostly prefill, and the
  producer dropped 51,676 records. Dispatch-side gaps therefore describe the *queue's* idleness
  (0.45 %), not the host-side submission latency of the round; and 75.8 % of even that idleness is
  one 4.3 s hole at the very start, so the decode phase itself has essentially no slack (601 ns
  between launches).

## 8. What this changes (see also the task report)

1. Any "decode" number taken from this bundle unwindowed is a prefill number — window on
   `g_ink_attn_split_span_l1` (the reader now does: `--window-anchor`).
2. The step model: 1,731 launches and 185.58 ms of device time per four-row step at 187.6 ms
   period, not 45.9 ms. Nothing in the step is launch-bound.
3. `span_l1` at 138.33 ms/step is 73.7 % of the step; its own bandwidth is 90.95 GB/s unique.
   65 GB/s is a bytes÷period bookkeeping figure and cannot be attributed to this kernel.
