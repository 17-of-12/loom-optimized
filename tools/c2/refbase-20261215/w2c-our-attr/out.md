# W2-C — dispatch attribution of our program's capture (casper profwin-20261214)

`tools/c2/refbase-20261215/w2c-our-attr/step.irpf` — 8,905,917 B, sha256 `d9471d3807bd730c311daab8146c17b05f0bf8dde736300235b710c6d03b2f6d` → **verified OK**; paged by the ROCprofGUI MCP path into `dispatches.json`: 86,837 records (reader declares 86,837, 13,478 reported dropped ⇒ 100,315 ≈ the ~100,315 the producer wrote). Span 31.260 s, device busy 30.732 s (98.31%), idle 0.528 s.

## 1. Classifier mapping — 91 distinct kernel names in the capture, all 91 mapped (11 families incl. the profiler bookkeeping record), `unclassified_kernels = []`

The reference's family set (`tools/c2/refbase-20261215/h1-capture-attr/analyze.py:FAMILIES` — attention, moe-experts, moe-router, dense-matmul, mix-conv, loop-ctrl, norm, head-sample-embed, prologue, kv-commit) reused name-for-name on our kernels, so the two captures are bucketed identically; the `prior-parity bucket` column is the prior lane's bucket (its own rules re-run per kernel are in §3 and every disagreement is listed in `prior_parity.deviations`).

| family | kernels | launches | busy ms | prior-parity bucket |
|---|---:|---:|---:|---:|
| moe-experts | g_ink_moe_dn_nvfp4_w1_k1152_r4, g_ink_moe_gu_nvfp4_w1_k2304_r4, g_moe_combine, g_moe_combine_sorted_lv, g_moe_dn_q8_0_q8_k1152_r4, g_moe_gdn_nvfp4_k1152_rdna4, g_moe_gdn_q8_0_k1152_rdna4, g_moe_ggu_nvfp4_fused_sc_k2304_rdna4, g_moe_ggu_q8_0_fused_k2304_rdna4, g_moe_gu_q8_0_fused_q8_k2304_r4, g_moe_wscale_lv | 7392 | 11333.771 | moe |
| attention | g16_ink_attn_combine_listed, g16_ink_attn_split_listed, g16_ink_attn_split_listed_swa, g_attention_fallback_list, g_ink_attention_flash2_partial_rdna4, g_ink_attention_flash2_partial_swa_rdna4, g_ink_attention_flash2_swa_rdna4, g_ink_attention_flash2_ts2_rdna4, g_ink_attn_combine_l1, g_ink_attn_combine_l1_merge, g_ink_attn_split_span_l1, g_ink_attn_split_swa_span, g_ink_qr_prep, g_ink_qr_prep_lv | 9537 | 8196.358 | attention |
| dense-matmul | g_gemm_f32_store_rdna4, g_gemm_q8_0_store_m256_rdna4, g_ink_bf16_proj, g_mv_f32_k2304_t4_r1, g_mv_f32_k4608_t4_r1, g_mv_q8_0_k2304_t4_q8, g_mv_q8_0_k2304_t4_q8_r1, g_mv_q8_0_k3072_t4_q8_r1, g_quant_q8, g_row_scale_f16, g_row_scale_f16_live_lv, g_row_scale_f16_tiles | 25990 | 4984.419 | dense/mv |
| mix-conv | g_ink_mix2, g_ink_mix3, g_ink_mix4, g_ink_mix5, g_ink_sconv_dyn_c1024, g_ink_sconv_stat_c1024, g_ink_sconv_stat_c2304, g_ink_sconvt_stat_add_c2304, g_ink_sconvt_stat_add_c2304_lv | 13224 | 2425.321 | norm/other |
| norm | g_dsp_fuse_norm, g_ink_add, g_ink_concat_rms, g_ink_concat_rms_lv, g_ink_rms_norm_plane, g_ink_rms_norm_plane_f16_lv, g_ink_rms_norm_plane_lv, g_ink_rms_norm_q8 | 10993 | 1381.693 | norm/other |
| moe-router | g_ink_moe_topk, g_moe_bucket, g_moe_route_tr_live | 3564 | 1240.149 | moe |
| loop-ctrl | g_ink_ctrl_apply, g_ink_ctrl_apply_pre | 3936 | 901.316 | norm/other |
| kv-commit | g_dsp_kv_store_paged, g_dsp_kv_store_swa, g_ink_kv_prep_store, g_ink_kv_prep_store_swa_cur_lv, g_ink_kv_prep_store_swa_ring, g_ink_sconv_commit_c1024, g_ink_sconv_commit_c2304, g_ink_sconv_commit_cap_c1024, g_ink_sconv_commit_cap_c2304, g_ink_sconv_commit_kv_c1024, g_ink_sconvt_dyn_kv_prep_store, g_ink_sconvt_swa_kv_prep_store, g_ink_swa_commit | 11031 | 143.961 | kv-store/commit |
| prologue | g_dsp_save_frnn, g_ink_copy_buf, g_ink_copy_buf_lv, g_ink_copy_slot, g_ink_copy_slot_lv, g_ink_slot_to_buf, g_ink_slot_to_buf_lv, g_ink_slot_to_slot, g_ink_slot_to_slot_lv, g_ink_swa_fork_copy_all, g_prep_q8_0_q4_0, g_token_info | 833 | 91.244 | norm/other |
| head-sample-embed | g_dfl_tap, g_embed, g_head_mv_t4_q8_p40, g_head_select, g_spec_accept, g_spec_rows | 304 | 33.456 | dense/mv |
| profiler-artifact | __command_launch_counts_0 | 33 | 0.14 | norm/other |

## 2. Segmentation — 45 program instances from 44 `g_embed` anchors (one embed per executed program)

| program | rows (embed grid/256) | instances | intact | launch counts seen | median busy ms | window ms | launches lost | distinct kernels |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| prefill | 4096 | 33 | 23 | 2146,2145 | 915.317 | 34-30196 | 1 | 56 |
| decode-target | 4 | 8 | 8 | 1982,1746 | 21.336 | 30913-31237 | 236 | 50 |
| decode-draft | 4 | 3 | 0 | 132 | 1.17 | 30959-31167 | 0 | 26 |
| fragment | None | 1 | 0 | 4 | 3.053 | 0-0 | 0 | 4 |

### Row proxy (how many activation rows each program serves)

Three independent readings agree, and they are what corrects H1's per-token verdict. (i) `rows = g_embed grid / 256` — the reference's own rule (256 workgroups per activation row). (ii) `g_token_info` carries the program's token count directly in its grid, no /256: 4,096 in every prefill program and 4 in every decode/draft program (file-wide histogram in `head_kernel_grid_histogram`; `g_head_select` always runs a fixed 1,024-wide grid, so it is not row evidence — the tile evidence comes from its name). (iii) the kernel names carry the tile shape — `g_mv_q8_0_k2304_t4_q8_r1`, `g_ink_moe_gu_nvfp4_w1_k2304_r4`, `g_head_mv_t4_q8_p40` in the decode body: t4/r4 = 4 tokens per launch, one per session of the 4-session workload. **Our decode program serves 4 rows per launch, so its step time is shared by 4 tokens.**

| shape | programs | rows total (embed grid/256 × programs) | g_token_info grids | g_head_select grids | t/r tiles in names | vs the window's own token counts |
|---|---:|---:|---:|---:|---:|---:|
| decode-draft | 3 | 12 | 4×3 | - | _4 | the drafter's own 132-launch program, same 4 rows — its work belongs to the drafted step, it does not add tokens |
| decode-target | 8 | 32 | 4×15 | 1,024×8 | _4 | 8 programs × 4 rows = 32 verified rows vs the 64 decode tokens the harness sampled (16 per session); the bundle's decode window (§6) is exactly these 8 target steps plus 3 drafter programs, and with deck draft_depth 2 a target step yields more than one token per row, so the capture holds the whole decode phase rather than a subset of 64 single-token steps |
| prefill | 33 | 135,168 | 4,096×65 4×1 | 1,024×33 | _4 | 33 programs × 4,096 = 135,168 vs the 133,560 prompt tokens the window measured (+1.2%: 33 rounds × 1,024-token chunks × 4 sessions, the tail of each session padded up to a full chunk) |

## 3. (a) Our prefill — 33 prefill programs (23 intact of 33), 70,817 dispatches, 30.555 s busy

### family table (this lane's 10-family map)
| family | busy ms | % | launches | s / 1K prompt tok |
|---|---:|---:|---:|---:|
| moe-experts | 11280.89 | 36.92 | 6204 | 0.084463 |
| attention | 8132.671 | 26.62 | 7952 | 0.060892 |
| dense-matmul | 4951.137 | 16.2 | 21450 | 0.037071 |
| mix-conv | 2418.531 | 7.92 | 10560 | 0.018108 |
| norm | 1375.879 | 4.5 | 8316 | 0.010302 |
| moe-router | 1238.6 | 4.05 | 3168 | 0.009274 |
| loop-ctrl | 898.575 | 2.94 | 3168 | 0.006728 |
| kv-commit | 140.724 | 0.46 | 9075 | 0.001054 |
| prologue | 88.039 | 0.29 | 660 | 0.000659 |
| head-sample-embed | 29.333 | 0.1 | 231 | 0.00022 |
| profiler-artifact | 0.14 | 0.0 | 33 | 1e-06 |

### prior-parity buckets, derived from this map
| prior-parity bucket (derived from this map) | busy ms | % | launches |
|---|---:|---:|---:|
| moe | 12519.49 | 40.97 | 9372 |
| attention | 8132.671 | 26.62 | 7952 |
| dense/mv | 4980.47 | 16.3 | 21681 |
| norm/other | 4781.164 | 15.65 | 22737 |
| kv-store/commit | 140.724 | 0.46 | 9075 |

### prior-parity buckets, literal re-run of the prior lane's own classifier on this segment (agreement with the published `casper-profwin-20261214/evidence/analysis.json → startup_prefill` numbers, including the same-segment cut, is quantified in §8)
| prior lane's own bucket (literal re-run) | busy ms | % | launches |
|---|---:|---:|---:|
| moe | 12519.49 | 40.97 | 9372 |
| attention | 7876.577 | 25.78 | 6368 |
| norm/other | 7013.427 | 22.95 | 38709 |
| dense/mv | 2986.256 | 9.77 | 13068 |
| kv-store/commit | 158.769 | 0.52 | 3300 |

### top 20 prefill kernels
| kernel | launches | busy ms | µs/call | family |
|---|---:|---:|---:|---:|
| g_moe_ggu_nvfp4_fused_sc_k2304_rdna4 | 1452 | 6180.3859 | 4256.464 | moe-experts |
| g_ink_attention_flash2_ts2_rdna4 | 264 | 4595.5868 | 17407.526 | attention |
| g_moe_gdn_nvfp4_k1152_rdna4 | 1452 | 3306.458 | 2277.175 | moe-experts |
| g_gemm_q8_0_store_m256_rdna4 | 9702 | 2733.0104 | 281.696 | dense-matmul |
| g_ink_attention_flash2_swa_rdna4 | 1320 | 2535.298 | 1920.68 | attention |
| g_moe_route_tr_live | 1584 | 1144.9452 | 722.819 | moe-router |
| g_ink_ctrl_apply_pre | 3168 | 898.5748 | 283.641 | loop-ctrl |
| g_moe_combine_sorted_lv | 1584 | 891.8829 | 563.057 | moe-experts |
| g_row_scale_f16_live_lv | 4752 | 838.018 | 176.351 | dense-matmul |
| g_ink_concat_rms_lv | 3168 | 712.6829 | 224.963 | norm |
| g_ink_mix2 | 2046 | 682.7811 | 333.715 | mix-conv |
| g_ink_rms_norm_plane_f16_lv | 5016 | 628.1744 | 125.234 | norm |
| g_ink_sconvt_stat_add_c2304_lv | 2904 | 576.7339 | 198.6 | mix-conv |
| g_row_scale_f16_tiles | 1584 | 574.8903 | 362.936 | dense-matmul |
| g_ink_bf16_proj | 2112 | 564.811 | 267.429 | dense-matmul |
| g_moe_ggu_q8_0_fused_k2304_rdna4 | 132 | 556.5389 | 4216.204 | moe-experts |
| g_ink_mix4 | 1122 | 406.084 | 361.929 | mix-conv |
| g_ink_mix3 | 1188 | 334.5343 | 281.594 | mix-conv |
| g_ink_attention_flash2_partial_rdna4 | 264 | 328.7791 | 1245.375 | attention |
| g_moe_gdn_q8_0_k1152_rdna4 | 132 | 299.389 | 2268.098 | moe-experts |

### the 33 prefill programs (busy ms rises 797.9 → 1,062.6 ms across the ramp)
| # | launches | rows | busy ms | start ms | integrity | launches lost |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 2146 | 4096 | 797.85 | 33.9 | holey | 0 |
| 2 | 2146 | 4096 | 803.064 | 842.5 | holey | 0 |
| 3 | 2146 | 4096 | 803.413 | 1656.6 | intact | 0 |
| 4 | 2146 | 4096 | 798.076 | 2469.5 | intact | 0 |
| 5 | 2146 | 4096 | 842.092 | 3277.0 | intact | 0 |
| 6 | 2146 | 4096 | 842.668 | 4128.7 | holey | 0 |
| 7 | 2146 | 4096 | 843.763 | 4981.5 | intact | 0 |
| 8 | 2146 | 4096 | 842.541 | 5834.8 | intact | 0 |
| 9 | 2146 | 4096 | 878.276 | 6686.8 | holey | 0 |
| 10 | 2146 | 4096 | 878.283 | 7575.0 | holey | 0 |
| 11 | 2146 | 4096 | 878.925 | 8463.3 | intact | 0 |
| 12 | 2146 | 4096 | 877.267 | 9351.9 | intact | 0 |
| 13 | 2146 | 4096 | 914.792 | 10238.6 | intact | 0 |
| 14 | 2146 | 4096 | 913.855 | 11163.1 | holey | 0 |
| 15 | 2146 | 4096 | 915.317 | 12087.0 | intact | 0 |
| 16 | 2146 | 4096 | 914.279 | 13012.0 | intact | 0 |
| 17 | 2146 | 4096 | 952.688 | 13935.8 | intact | 0 |
| 18 | 2146 | 4096 | 950.572 | 14898.1 | holey | 0 |
| 19 | 2146 | 4096 | 952.959 | 15858.9 | intact | 0 |
| 20 | 2146 | 4096 | 951.488 | 16821.5 | intact | 0 |
| 21 | 2146 | 4096 | 986.916 | 17782.4 | intact | 0 |
| 22 | 2146 | 4096 | 986.903 | 18778.9 | holey | 0 |
| 23 | 2146 | 4096 | 988.218 | 19775.9 | intact | 0 |
| 24 | 2146 | 4096 | 987.692 | 20773.8 | intact | 0 |
| 25 | 2146 | 4096 | 1024.793 | 21771.0 | intact | 0 |
| 26 | 2146 | 4096 | 1024.035 | 22805.6 | holey | 0 |
| 27 | 2146 | 4096 | 1024.99 | 23840.1 | intact | 0 |
| 28 | 2146 | 4096 | 1025.859 | 24874.9 | intact | 0 |
| 29 | 2146 | 4096 | 1060.666 | 25910.4 | intact | 0 |
| 30 | 2146 | 4096 | 1061.591 | 26980.8 | holey | 0 |
| 31 | 2146 | 4096 | 1062.574 | 28052.7 | intact | 0 |
| 32 | 2146 | 4096 | 1061.455 | 29125.2 | intact | 0 |
| 33 | 2145 | 4096 | 706.66 | 30196.2 | intact | 1 |

## 4. (b) Our decode steps
| launches | rows | record range | busy ms | span ms | busy % | step type | distinct kernels | integrity |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1982 | 4 | 70821-72803 | 21.65 | 23.56 | 91.89 | clean | 50 | intact |
| 1982 | 4 | 72803-74785 | 21.066 | 22.951 | 91.79 | drafted | 50 | intact |
| 1982 | 4 | 74917-76899 | 21.051 | 22.865 | 92.07 | clean | 50 | intact |
| 1982 | 4 | 76899-78881 | 21.336 | 23.157 | 92.14 | drafted | 50 | intact |
| 1982 | 4 | 79013-80995 | 21.731 | 23.629 | 91.97 | clean | 50 | intact |
| 1982 | 4 | 80995-82977 | 21.432 | 23.22 | 92.3 | drafted | 50 | intact |
| 1982 | 4 | 83109-85091 | 21.336 | 23.476 | 90.88 | clean | 50 | intact |
| 1746 | 4 | 85091-86837 | 21.111 | 22.508 | 93.79 | clean | 45 | intact |

### all 8 target programs together (15,620 dispatches, 170.712 ms busy, 5.335 ms/token at 4 rows per program)
| family | busy ms | % | launches |
|---|---:|---:|---:|
| attention | 62.904 | 36.85 | 1536 |
| moe-experts | 51.334 | 30.07 | 1152 |
| dense-matmul | 32.411 | 18.99 | 4432 |
| mix-conv | 6.632 | 3.88 | 2592 |
| norm | 5.723 | 3.35 | 2632 |
| head-sample-embed | 4.112 | 2.41 | 70 |
| kv-commit | 3.145 | 1.84 | 1896 |
| loop-ctrl | 2.741 | 1.61 | 768 |
| moe-router | 1.502 | 0.88 | 384 |
| prologue | 0.208 | 0.12 | 158 |

### the step both prior lanes quote — 1982 launches, drafted step
(`casper-profwin-20261214/evidence/analysis.json → decode_steps` lists a 1,982-launch step at record 80,974 with 21.432 ms busy; the target program below is that program and reproduces its busy time to the microsecond. Its `span_ms` differs from theirs (23.22 vs 23.19 ms) because they cut on `g_head_select` and this lane cuts on `g_embed`. The drafter program that follows it makes it the 2,114-dispatch drafted step of the same file.)

step = records 80995..82977, 1982 launches, 4 rows, busy 21.432 ms, span 23.220 ms, busy/span 92.3% ⇒ **5.358 ms per decode token** (4 rows)

| family | busy ms | % | launches |
|---|---:|---:|---:|
| attention | 7.844 | 36.6 | 192 |
| moe-experts | 6.477 | 30.22 | 144 |
| dense-matmul | 4.052 | 18.9 | 554 |
| mix-conv | 0.863 | 4.03 | 336 |
| norm | 0.727 | 3.39 | 340 |
| head-sample-embed | 0.525 | 2.45 | 9 |
| kv-commit | 0.388 | 1.81 | 243 |
| loop-ctrl | 0.342 | 1.6 | 96 |
| moe-router | 0.187 | 0.87 | 48 |
| prologue | 0.026 | 0.12 | 20 |

| prior-parity bucket (derived from this map) | busy ms | % | launches |
|---|---:|---:|---:|
| attention | 7.844 | 36.6 | 192 |
| moe | 6.665 | 31.1 | 192 |
| dense/mv | 4.577 | 21.36 | 563 |
| norm/other | 1.959 | 9.14 | 792 |
| kv-store/commit | 0.388 | 1.81 | 243 |

| prior lane's own bucket (literal re-run) | busy ms | % | launches |
|---|---:|---:|---:|
| attention | 7.679 | 35.83 | 144 |
| moe | 6.665 | 31.1 | 192 |
| dense/mv | 4.337 | 20.23 | 495 |
| norm/other | 2.649 | 12.36 | 1099 |
| kv-store/commit | 0.103 | 0.48 | 52 |

#### top 20 kernels of that step
| kernel | launches | busy ms | µs/call | family |
|---|---:|---:|---:|---:|
| g_ink_attn_split_span_l1 | 8 | 5.2152 | 651.895 | attention |
| g_ink_moe_gu_nvfp4_w1_k2304_r4 | 44 | 3.742 | 85.046 | moe-experts |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | 44 | 2.1486 | 48.832 | moe-experts |
| g_mv_q8_0_k2304_t4_q8_r1 | 240 | 2.1459 | 8.941 | dense-matmul |
| g_ink_attn_split_swa_span | 40 | 1.989 | 49.724 | attention |
| g_mv_q8_0_k3072_t4_q8_r1 | 48 | 0.6845 | 14.26 | dense-matmul |
| g_head_mv_t4_q8_p40 | 1 | 0.5006 | 500.6 | head-sample-embed |
| g_ink_rms_norm_q8 | 152 | 0.4434 | 2.917 | norm |
| g_mv_f32_k4608_t4_r1 | 96 | 0.4138 | 4.311 | dense-matmul |
| g_moe_gu_q8_0_fused_q8_k2304_r4 | 4 | 0.3463 | 86.58 | moe-experts |
| g_ink_ctrl_apply | 96 | 0.3425 | 3.567 | loop-ctrl |
| g_ink_attn_combine_l1 | 48 | 0.3416 | 7.117 | attention |
| g_quant_q8 | 52 | 0.2928 | 5.631 | dense-matmul |
| g_mv_f32_k2304_t4_r1 | 48 | 0.2412 | 5.025 | dense-matmul |
| g_ink_bf16_proj | 64 | 0.2255 | 3.524 | dense-matmul |
| g_ink_sconv_stat_c2304 | 96 | 0.2159 | 2.249 | mix-conv |
| g_ink_concat_rms | 96 | 0.1946 | 2.027 | norm |
| g_moe_dn_q8_0_q8_k1152_r4 | 4 | 0.1883 | 47.08 | moe-experts |
| g_ink_moe_topk | 48 | 0.1871 | 3.897 | moe-router |
| g_ink_sconv_stat_c1024 | 80 | 0.1724 | 2.155 | mix-conv |

### the drafted step — target program 80995 (1982 launches) + the drafter program that follows it (132 launches) = 2114 dispatches
(the prior lane cut this step from the `g_head_select` anchor and got 2,114 dispatches / 22.56 ms busy / 69.7 ms span; the embed-anchored cut below is the whole target program + the whole drafter program, and differs by 0.100 ms)
step = records 80995..83109, 2114 launches, 4 rows, busy 22.660 ms, span 69.787 ms ⇒ **5.665 ms per decode token** (4 rows)

| family | busy ms | % | launches |
|---|---:|---:|---:|
| attention | 8.082 | 35.66 | 208 |
| moe-experts | 7.038 | 31.06 | 156 |
| dense-matmul | 4.343 | 19.16 | 590 |
| mix-conv | 0.915 | 4.04 | 360 |
| norm | 0.758 | 3.34 | 355 |
| head-sample-embed | 0.529 | 2.34 | 10 |
| kv-commit | 0.419 | 1.85 | 263 |
| loop-ctrl | 0.342 | 1.51 | 96 |
| moe-router | 0.203 | 0.89 | 52 |
| prologue | 0.031 | 0.14 | 24 |

| prior-parity bucket (derived from this map) | busy ms | % | launches |
|---|---:|---:|---:|
| attention | 8.082 | 35.66 | 208 |
| moe | 7.241 | 31.95 | 208 |
| dense/mv | 4.872 | 21.5 | 600 |
| norm/other | 2.047 | 9.03 | 835 |
| kv-store/commit | 0.419 | 1.85 | 263 |

| prior lane's own bucket (literal re-run) | busy ms | % | launches |
|---|---:|---:|---:|
| attention | 7.903 | 34.87 | 156 |
| moe | 7.241 | 31.95 | 208 |
| dense/mv | 4.618 | 20.38 | 529 |
| norm/other | 2.787 | 12.3 | 1164 |
| kv-store/commit | 0.112 | 0.49 | 57 |

#### top 20 kernels of the drafted step
| kernel | launches | busy ms | µs/call | family |
|---|---:|---:|---:|---:|
| g_ink_attn_split_span_l1 | 8 | 5.2152 | 651.895 | attention |
| g_ink_moe_gu_nvfp4_w1_k2304_r4 | 48 | 4.0721 | 84.835 | moe-experts |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | 48 | 2.375 | 49.478 | moe-experts |
| g_mv_q8_0_k2304_t4_q8_r1 | 260 | 2.3228 | 8.934 | dense-matmul |
| g_ink_attn_split_swa_span | 44 | 2.1872 | 49.708 | attention |
| g_mv_q8_0_k3072_t4_q8_r1 | 52 | 0.742 | 14.27 | dense-matmul |
| g_head_mv_t4_q8_p40 | 1 | 0.5006 | 500.6 | head-sample-embed |
| g_ink_rms_norm_q8 | 160 | 0.4682 | 2.926 | norm |
| g_mv_f32_k4608_t4_r1 | 96 | 0.4138 | 4.311 | dense-matmul |
| g_ink_attn_combine_l1 | 52 | 0.3559 | 6.844 | attention |
| g_moe_gu_q8_0_fused_q8_k2304_r4 | 4 | 0.3463 | 86.58 | moe-experts |
| g_ink_ctrl_apply | 96 | 0.3425 | 3.567 | loop-ctrl |
| g_quant_q8 | 56 | 0.3147 | 5.619 | dense-matmul |
| g_mv_f32_k2304_t4_r1 | 52 | 0.2614 | 5.027 | dense-matmul |
| g_ink_bf16_proj | 68 | 0.2402 | 3.533 | dense-matmul |
| g_ink_sconv_stat_c2304 | 104 | 0.2346 | 2.256 | mix-conv |
| g_ink_moe_topk | 52 | 0.2028 | 3.899 | moe-router |
| g_ink_concat_rms | 96 | 0.1946 | 2.027 | norm |
| g_ink_sconv_stat_c1024 | 88 | 0.1898 | 2.156 | mix-conv |
| g_moe_dn_q8_0_q8_k1152_r4 | 4 | 0.1883 | 47.08 | moe-experts |

### the drafter program itself (3 programs × 132 launches each, 1.182 ms busy per program = 0.2954 ms per drafted row)
| family | busy ms | % | launches |
|---|---:|---:|---:|
| moe-experts | 1.547 | 43.63 | 36 |
| dense-matmul | 0.871 | 24.56 | 108 |
| attention | 0.712 | 20.08 | 48 |
| mix-conv | 0.158 | 4.46 | 72 |
| kv-commit | 0.092 | 2.59 | 60 |
| norm | 0.091 | 2.57 | 45 |
| moe-router | 0.048 | 1.35 | 12 |
| prologue | 0.016 | 0.45 | 12 |
| head-sample-embed | 0.011 | 0.31 | 3 |

## 5. (c) Side by side with the reference (same families, same workloads)
### prefill — same 4x33K workload: ours 133,560 prompt tokens in 30.555 s (33 programs) vs reference 133,560 prompt tokens in 39.728 s (71/72 programs)
| family | ours ms | ours % | ours s/1K tok | ref ms | ref % | ref s/1K tok |
|---|---:|---:|---:|---:|---:|---:|
| moe-experts | 11280.89 | 36.92 | 0.084463 | 14087.028 | 35.46 | 0.105473 |
| attention | 8132.671 | 26.62 | 0.060892 | 13803.6 | 34.75 | 0.103351 |
| dense-matmul | 4951.137 | 16.2 | 0.037071 | 6022.993 | 15.16 | 0.045096 |
| mix-conv | 2418.531 | 7.92 | 0.018108 | 2381.72 | 6.0 | 0.017833 |
| norm | 1375.879 | 4.5 | 0.010302 | 335.64 | 0.84 | 0.002513 |
| moe-router | 1238.6 | 4.05 | 0.009274 | 1039.003 | 2.62 | 0.007779 |
| loop-ctrl | 898.575 | 2.94 | 0.006728 | 2024.791 | 5.1 | 0.01516 |
| kv-commit | 140.724 | 0.46 | 0.001054 | 0.121 | 0.0 | 1e-06 |
| prologue | 88.039 | 0.29 | 0.000659 | 30.786 | 0.08 | 0.000231 |
| head-sample-embed | 29.333 | 0.1 | 0.00022 | 1.924 | 0.0 | 1.4e-05 |
| profiler-artifact | 0.14 | 0.0 | 1e-06 | 0 | 0.0 | 0.0 |

### decode step — 4 rows per step on both sides
| family | ours ms | ours % | ours ms/token | ref ms | ref % | ref ms/token |
|---|---:|---:|---:|---:|---:|---:|
| attention | 7.844 | 36.6 | 1.961 | 9.651 | 42.78 | 2.4127 |
| moe-experts | 6.477 | 30.22 | 1.6193 | 8.909 | 39.49 | 2.2273 |
| dense-matmul | 4.052 | 18.9 | 1.013 | 1.539 | 6.82 | 0.3847 |
| mix-conv | 0.863 | 4.03 | 0.2157 | 0.948 | 4.2 | 0.237 |
| norm | 0.727 | 3.39 | 0.1817 | 0.094 | 0.42 | 0.0235 |
| head-sample-embed | 0.525 | 2.45 | 0.1313 | 0.018 | 0.08 | 0.0045 |
| kv-commit | 0.388 | 1.81 | 0.097 | 0.002 | 0.01 | 0.0005 |
| loop-ctrl | 0.342 | 1.6 | 0.0855 | 0.786 | 3.48 | 0.1965 |
| moe-router | 0.187 | 0.87 | 0.0467 | 0.608 | 2.69 | 0.152 |
| prologue | 0.026 | 0.12 | 0.0065 | 0.005 | 0.02 | 0.0013 |

## 6. (d) TTFT decomposition (our capture)
| stage | value |
|---|---:|
| workload | 4 sessions × 33,390 prompt tokens, 16 tokens each, temperature 0, seed 7 (tmp/profwin-20261214/summary.json, prompts_sha 9beebe04…) |
| service start / instance ready / workload start | 22:29:14Z / 22:29:23Z / 22:29:23Z |
| submit → first dispatch | 0.000 s by construction (capture t0 is the first dispatch); driver log resolution ⇒ < 1 s |
| prefill window | wall 30.879 s, device busy 30.555 s (98.95%), idle 0.324 s |
| prefill → decode gap | 0.000001 s |
| decode window | wall 0.347 s, device busy 0.174 s (8 target + 3 draft programs) |
| reported TTFT / full | 37.208 s / 37.5095 s |
| capture | span 31.260 s, busy 30.732 s (98.31%), idle 0.528 s |
| reference same window | TTFT 29.84 s ×3, 40.10 s ×1; phase B wall 39.745 s busy 39.374 s (99.07%) |

**Limits.** Timestamps are raw device ticks (100 MHz) reduced to ns; the reader states that only relative timing inside the capture is meaningful, so an absolute submit timestamp cannot be read from the bundle: t=0 IS the first dispatch. The submit→first-dispatch gap is therefore 0 by construction and its real value has to come from the driver log (service start 22:29:14Z, instance ready and workload start both 22:29:23Z ⇒ 9 s of service start before the workload, ~0 s from submit to first dispatch). The bundle's span (31.260 s) is 6.25 s shorter than the harness wall (37.5 s mean full_s): the harness clock and the device tick clock are not the same clock, and the response streaming + harness accounting after the last dispatch is not in the bundle. Every TTFT number here is the device-side share. The capture is TRUNCATED (13,478 records dropped by the producer): every dropped dispatch hides a duration, so measured idle is a lower bound inside the prefill window and the decode window only contains 8 of the ~16 target programs the 16-token workload needed. The deck's draft/verify bookkeeping (the 45 ms host gap that precedes several drafter programs) is visible as gaps between dispatches, not as durations.

## 7. Verdict correction (the 3.8× / 4.7× claims in H1 §6)
| item | value |
|---|---:|
| ours_rows_per_decode_step | 4 |
| reference_rows_per_decode_step | 4 |
| ours_ms_per_decode_token | 5.358 |
| reference_ms_per_decode_token | 5.6395 |
| ratio_reference_over_ours | 1.0525 |
| h1_claimed | the reference is ~3.8× cheaper per decode token (5.64 vs 21.43 ms/token) |
| corrected | ours 5.358 ms/token vs reference 5.639 ms/token — the reference is 5.3% more expensive per token, not 3.8× cheaper; the 3.8× came from dividing the reference's 4-row step time by 4 and ours by 1 |
| aggregate_throughput | {'ours_tok_s': 199.0869, 'reference_tok_s': 238.72, 'ratio_reference_over_ours': 1.1991, 'h1_claimed': '~4.7× per token on the aggregate metric', 'corrected': '1.20× — 4.7× is 238.72 (reference 4-stream aggregate) ÷ 49.76 (our per-stream rate)'} |

## 8. Cross-checks
```json
{
 "family_ns_sum_equals_prefill_segment_ns": {
  "families_ns": 30554519473,
  "segment_ns": 30554519473,
  "equal": true
 },
 "all_family_launches_equal_record_count": {
  "launches_in_map": 86837,
  "records_paged": 86837,
  "equal": true
 },
 "program_partition_covers_every_record": {
  "records_in_programs": 86837,
  "records_paged": 86837,
  "equal": true
 },
 "unclassified_kernels": [],
 "all_family_launches_plus_decode_equal_record_count": {
  "prefill_launches": 70817,
  "fragment_launches": 4,
  "decode_launches": 16016,
  "records_paged": 86837,
  "equal": true
 },
 "prior_classifier_reproduces_their_published_prefill": {
  "segment": "rows[:70801] \u2014 their own startup_prefill segment, their launch count reproduced exactly",
  "this_lane_s": {
   "attention": 7.876648435,
   "dense/mv": 2.985327242,
   "kv-store/commit": 0.158684245,
   "moe": 12.519490176,
   "norm/other": 7.015143055
  },
  "published_s": {
   "attention": 7.876648599999973,
   "dense/mv": 2.985327559999983,
   "kv-store/commit": 0.1586843200000173,
   "moe": 12.519490399999988,
   "norm/other": 7.015144000000104
  },
  "buckets_identical": true,
  "max_rel_diff": 4.726365989264087e-07,
  "note": "the bucket set is identical and every bucket agrees to <1e-6 relative; the residual (1.7 ms over 30.6 s, 5.6e-8) is the difference between their paged copy of the bundle and ours, not a classification difference"
 },
 "prior_classifier_on_this_lanes_prefill_segment": {
  "segment": "the 33 prefill programs (70817 dispatches, 16 more than their cut)",
  "this_lane_s": {
   "dense/mv": 2.986256322,
   "norm/other": 7.013427215,
   "kv-store/commit": 0.158768765,
   "attention": 7.876576995,
   "moe": 12.519490176
  },
  "published_for_their_segment_s": {
   "norm/other": 7.015144000000104,
   "dense/mv": 2.985327559999983,
   "kv-store/commit": 0.1586843200000173,
   "attention": 7.876648599999973,
   "moe": 12.519490399999988
  }
 },
 "bundle_sha_verified": true
}
```
