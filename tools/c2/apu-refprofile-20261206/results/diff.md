# Per-kernel diff — arm A (ours) vs arm B (reference)

arm A: production program `854354a3` (Inkling-attnv2-pool64, f8/bf KV), deck `inkling-apu-pool64` (rows 4, ctx 196,608, prefix cache 16, draft_depth 0).
arm B: reference program `a0c2d09a` (Inkling-2-Mini-Swift, NVFP4+Q8_0, f16 KV, 248 kernel defs), copy of the production deck (name + model.path changed, draft_depth 0).
Same box (strix-play, gfx1151), same request sequence per arm (two warm-ups, pf12 12,023, pf78 78,020, dec32 38,426 x{1,1,8,256}), same profiling flags, temperature 1.0, one serve session per arm, HAL statistics at SIGTERM.

## Session totals (renderer accounting: tokens = sum of served prompt tokens of the successful shape requests; warm-up requests' dispatches stay in busy, excluded from tokens)

| arm | tokens | device busy ms | wall ms | ms/token | kernels |
|---|---|---|---|---|---|
| A (ours) | 243747 | 98844.65 | 94475.0 | 0.4055 | 90 |
| B (reference) | 243747 | 74583.72 | 69527.0 | 0.306 | 394 |

`dropped_records` / `dispatch_function_total` per arm are in `records.jsonl` (the `stats-check` rows); with a non-zero drop the busy totals are lower bounds on both sides (the lean-kernel rule).

## Common kernels: 56 (sorted by |Δ total|; Δ = ours − theirs, positive = we hold more time)

| kernel | ours total ms | theirs total ms | Δ total ms | ours count | theirs count | ours avg us | theirs avg us | Δ avg us |
|---|---|---|---|---|---|---|---|---|
| g_ink_attention_flash2_swa | 8269.83 | 5099.50 | +3170.34 | 1440 | 1440 | 5742.9 | 3541.3 | +2201.6 |
| g_ink_bf16_proj | 3007.55 | 30.83 | +2976.72 | 11456 | 12160 | 262.5 | 2.5 | +260.0 |
| g_ink_mix2 | 1942.84 | 90.79 | +1852.05 | 11098 | 678 | 175.1 | 133.9 | +41.2 |
| g_row_scale_f16_live_lv | 2388.66 | 602.89 | +1785.77 | 5184 | 1728 | 460.8 | 348.9 | +111.9 |
| g_ink_ctrl_apply_pre | 3289.84 | 1694.26 | +1595.58 | 3456 | 3456 | 951.9 | 490.2 | +461.7 |
| g_ink_attention_flash2_far | 14794.24 | 13685.65 | +1108.59 | 288 | 288 | 51368.9 | 47519.6 | +3849.3 |
| g_ink_rms_norm_plane_f16_lv | 1980.72 | 905.63 | +1075.09 | 5472 | 3924 | 362.0 | 230.8 | +131.2 |
| g_ink_mix4 | 1192.31 | 231.34 | +960.97 | 6086 | 1808 | 195.9 | 128.0 | +68.0 |
| g_head_select | 817.45 | 37.76 | +779.69 | 179 | 226 | 4566.8 | 167.1 | +4399.7 |
| g_ink_mix3 | 1000.65 | 229.71 | +770.94 | 6444 | 2260 | 155.3 | 101.6 | +53.6 |
| g_ink_attention_flash2_ts2 | 1888.20 | 1258.12 | +630.08 | 288 | 288 | 6556.2 | 4368.5 | +2187.8 |
| g_ink_mix5 | 496.61 | 35.00 | +461.60 | 2148 | 226 | 231.2 | 154.9 | +76.3 |
| g_gemm_q8_0_store_m256 | 9728.78 | 10056.24 | -327.46 | 10368 | 10368 | 938.3 | 969.9 | -31.6 |
| g_mv_q8_0_k2304_q8_r1 | 674.18 | 887.51 | -213.32 | 33840 | 45120 | 19.9 | 19.7 | +0.3 |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | 419.66 | 540.69 | -121.03 | 6292 | 8360 | 66.7 | 64.7 | +2.0 |
| g_ink_attention_flash2_partial | 345.53 | 238.78 | +106.75 | 288 | 288 | 1199.8 | 829.1 | +370.6 |
| g_ink_attn_split_swa | 181.34 | 264.40 | -83.07 | 5640 | 7520 | 32.2 | 35.2 | -3.0 |
| g_mv_q8_0_k3072_q8_r1 | 224.43 | 297.97 | -73.54 | 6768 | 9024 | 33.2 | 33.0 | +0.1 |
| g_ink_qr_prep_lv | 588.82 | 642.07 | -53.25 | 1728 | 1728 | 340.8 | 371.6 | -30.8 |
| g_quant_q8 | 42.63 | 15.89 | +26.74 | 7043 | 986 | 6.1 | 16.1 | -10.1 |
| g_ink_sconv1_stat_add_c2304 | 40.77 | 21.90 | +18.87 | 12408 | 7520 | 3.3 | 2.9 | +0.4 |
| g_ink_ctrl_apply | 95.71 | 77.72 | +17.98 | 13728 | 18240 | 7.0 | 4.3 | +2.7 |
| g_ink_attention_flash2_partial_swa | 73.96 | 58.01 | +15.95 | 1440 | 1440 | 51.4 | 40.3 | +11.1 |
| g_ink_qr_prep | 34.46 | 42.82 | -8.36 | 6864 | 9120 | 5.0 | 4.7 | +0.3 |
| g_ink_moe_topk | 35.39 | 43.05 | -7.65 | 6864 | 9120 | 5.2 | 4.7 | +0.4 |
| g_ink_sconv1_swa_kv_prep_store | 36.71 | 43.06 | -6.35 | 5640 | 7520 | 6.5 | 5.7 | +0.8 |
| g16_ink_attn_split_listed_swa | 8.30 | 2.49 | +5.82 | 1440 | 1440 | 5.8 | 1.7 | +4.0 |
| g_ink_concat_rms | 37.05 | 31.81 | +5.24 | 13728 | 13680 | 2.7 | 2.3 | +0.4 |
| g_ink_sconv_commit_c2304 | 12.54 | 10.57 | +1.97 | 3648 | 3456 | 3.4 | 3.1 | +0.4 |
| g_ink_slot_to_slot_lv | 21.24 | 19.51 | +1.73 | 72 | 72 | 295.0 | 271.0 | +24.0 |
| g16_ink_attn_split_listed | 1.68 | 0.52 | +1.16 | 288 | 288 | 5.8 | 1.8 | +4.0 |
| g_ink_sconv1_dyn_kv_prep_store | 9.38 | 10.49 | -1.12 | 1128 | 1504 | 8.3 | 7.0 | +1.3 |
| g_attention_fallback_list | 2.62 | 3.67 | -1.04 | 36 | 36 | 72.9 | 101.9 | -29.0 |
| g_ink_swa_commit | 46.59 | 45.78 | +0.80 | 1440 | 1440 | 32.4 | 31.8 | +0.6 |
| g_ink_attn_split_swa_span | 6.75 | 6.11 | +0.65 | 80 | 80 | 84.4 | 76.3 | +8.1 |
| g_mv_q8_0_k3072_t16_q8 | 7.40 | 6.84 | +0.57 | 96 | 96 | 77.1 | 71.2 | +5.9 |
| g16_ink_attn_combine_listed | 5.01 | 4.46 | +0.55 | 1728 | 1728 | 2.9 | 2.6 | +0.3 |
| g_embed | 16.13 | 15.67 | +0.46 | 179 | 226 | 90.1 | 69.3 | +20.8 |
| g_ink_copy_buf_lv | 37.60 | 37.27 | +0.33 | 108 | 108 | 348.2 | 345.1 | +3.1 |
| g_ink_copy_slot | 2.57 | 2.91 | -0.33 | 1287 | 1710 | 2.0 | 1.7 | +0.3 |
| g_ink_sconv_commit_c1024 | 6.51 | 6.84 | -0.32 | 2880 | 3488 | 2.3 | 2.0 | +0.3 |
| g_dfl_tap | 71.14 | 70.83 | +0.31 | 716 | 904 | 99.4 | 78.4 | +21.0 |
| g_mv_q8_0_k2304_pair_t16_q8 | 13.90 | 13.66 | +0.24 | 136 | 136 | 102.2 | 100.4 | +1.8 |
| g_ink_sconv1_stat_c2304 | 3.99 | 4.21 | -0.22 | 1128 | 1504 | 3.5 | 2.8 | +0.7 |
| g_ink_slot_to_buf_lv | 23.21 | 23.40 | -0.20 | 72 | 72 | 322.3 | 325.0 | -2.7 |
| g_ink_rms_norm_plane | 0.55 | 0.75 | -0.19 | 143 | 190 | 3.9 | 3.9 | -0.1 |
| g_mv_q8_0_k2304_t16_q8 | 5.02 | 4.86 | +0.16 | 208 | 208 | 24.1 | 23.4 | +0.8 |
| g_ink_swa_fork_copy_all | 2.82 | 2.66 | +0.16 | 179 | 226 | 15.7 | 11.8 | +4.0 |
| g_ink_slot_to_slot | 0.61 | 0.74 | -0.14 | 286 | 380 | 2.1 | 2.0 | +0.2 |
| g_ink_copy_buf | 0.71 | 0.84 | -0.12 | 429 | 570 | 1.7 | 1.5 | +0.2 |
| __command_launch_counts_0 | 0.17 | 0.08 | +0.09 | 36 | 36 | 4.6 | 2.1 | +2.5 |
| g_ink_rms_norm_plane_lv | 9.52 | 9.59 | -0.08 | 36 | 36 | 264.4 | 266.5 | -2.1 |
| g_ink_slot_to_buf | 0.63 | 0.70 | -0.07 | 286 | 380 | 2.2 | 1.8 | +0.4 |
| g_ink_far_zero | 0.50 | 0.56 | -0.06 | 288 | 288 | 1.7 | 1.9 | -0.2 |
| g_ink_copy_slot_lv | 103.32 | 103.26 | +0.06 | 324 | 324 | 318.9 | 318.7 | +0.2 |
| g_token_info | 0.74 | 0.78 | -0.04 | 179 | 226 | 4.2 | 3.4 | +0.7 |

## Kernels only in arm A (ours): 34 (sorted by total)

| kernel | count | total ms | avg us | ms/token |
|---|---|---|---|---|
| g_moe_ggu_nvfp4_fused_sc_k2304 | 1584 | 16510.26 | 10423.1 | 0.06774 |
| g_moe_gdn_nvfp4_k1152 | 1584 | 9983.51 | 6302.7 | 0.04096 |
| g_moe_combine_sorted_lv | 1728 | 2621.07 | 1516.8 | 0.01075 |
| g_ink_concat_rms_lv | 3456 | 2256.03 | 652.8 | 0.00926 |
| g_moe_route_tr_live | 1728 | 2113.98 | 1223.4 | 0.00867 |
| g_ink_sconv_stat_c1024 | 2880 | 2026.07 | 703.5 | 0.00831 |
| g_ink_sconvt_stat_add_c2304_lv | 3168 | 1784.39 | 563.3 | 0.00732 |
| g_row_scale_f16_tiles | 1728 | 1527.82 | 884.2 | 0.00627 |
| g_moe_ggu_q8_0_fused_k2304 | 144 | 1509.03 | 10479.4 | 0.00619 |
| g_moe_gdn_q8_0_k1152 | 144 | 947.75 | 6581.6 | 0.00389 |
| g_gemm_f32_store | 3456 | 821.81 | 237.8 | 0.00337 |
| g_ink_moe_gu_nvfp4_w1_k2304_r4 | 6292 | 797.89 | 126.8 | 0.00327 |
| g_ink_attn_split | 1128 | 533.40 | 472.9 | 0.00219 |
| g_ink_kv_prep_store_swa_cur_lv | 1440 | 309.35 | 214.8 | 0.00127 |
| g_head_mv_q8_p40 | 179 | 220.56 | 1232.2 | 0.00090 |
| g_ink_sconv_stat_c2304 | 304 | 147.06 | 483.7 | 0.00060 |
| g_moe_gu_q8_0_fused_q8_k2304_r4 | 572 | 132.18 | 231.1 | 0.00054 |
| g_moe_bucket | 1728 | 100.23 | 58.0 | 0.00041 |
| g_ink_rms_norm_q8 | 21736 | 95.73 | 4.4 | 0.00039 |
| g_mv_f32_k4608_r1 | 13536 | 90.55 | 6.7 | 0.00037 |
| g_moe_dn_q8_0_q8_k1152_r4 | 572 | 66.09 | 115.6 | 0.00027 |
| g_ink_sconvt_dyn_kv_prep_store | 304 | 50.24 | 165.2 | 0.00021 |
| g_mv_f32_k2304_r1 | 6768 | 45.91 | 6.8 | 0.00019 |
| g_ink_attn_combine_l1 | 6864 | 40.68 | 5.9 | 0.00017 |
| g_ink_attn_combine_l1_merge | 6864 | 19.94 | 2.9 | 0.00008 |
| g_moe_combine | 6864 | 14.54 | 2.1 | 0.00006 |
| g_moe_wscale_lv | 1584 | 11.86 | 7.5 | 0.00005 |
| g_ink_attn_split_span | 16 | 5.18 | 323.9 | 0.00002 |
| g_mv_f32_k4608_t4_r1 | 192 | 3.85 | 20.1 | 0.00002 |
| g_prep_q8_0_q4_0 | 1 | 3.32 | 3318.0 | 0.00001 |
| g_mv_f32_k2304_t4_r1 | 96 | 2.02 | 21.1 | 0.00001 |
| g_ink_sconv_commit_kv_c1024 | 384 | 1.20 | 3.1 | 0.00000 |
| g_ink_sconvt_stat_add_c2304 | 176 | 1.17 | 6.7 | 0.00000 |
| g_ink_sconvt_swa_kv_prep_store | 80 | 0.50 | 6.3 | 0.00000 |

## Kernels only in arm B (reference): 338 (sorted by total)

| kernel | count | total ms | avg us | ms/token |
|---|---|---|---|---|
| g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i | 1584 | 13109.09 | 8275.9 | 0.05378 |
| g_moe_gdn_nvfp4_sc_f16o_k1152_m128i | 1584 | 6357.47 | 4013.6 | 0.02608 |
| g_ink_moe_combine_sconv_add_tiled | 1728 | 1859.16 | 1075.9 | 0.00763 |
| g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i | 1584 | 1640.30 | 1035.5 | 0.00673 |
| g_ink_concat_rms_f16_lv | 2592 | 1291.69 | 498.3 | 0.00530 |
| g_moe_ggu_q8_0_fused_f16o_k2304_m128i | 144 | 1218.51 | 8461.9 | 0.00500 |
| g_ink_moe_gu_nvfp4_w1_q8o_k2304_r4 | 8360 | 1039.52 | 124.3 | 0.00426 |
| g_moe_gdn_nvfp4_sc_f16o_k1152_s64i | 1584 | 984.91 | 621.8 | 0.00404 |
| g_ink_attn_split_span_q1 | 1520 | 934.54 | 614.8 | 0.00383 |
| g_ink_mix2_q4_lv | 864 | 819.49 | 948.5 | 0.00336 |
| g_ink_sconv_add_stat_c2304_tiled | 1440 | 812.84 | 564.5 | 0.00333 |
| g_gemm_bf16_store_m128_n64 | 3456 | 764.13 | 221.1 | 0.00313 |
| g_moe_gdn_q8_0_f16o_k1152_m128i | 144 | 585.64 | 4067.0 | 0.00240 |
| g_ink_sconv_kv_swa_tiled | 1440 | 553.57 | 384.4 | 0.00227 |
| g_head_mv_q8 | 226 | 510.88 | 2260.5 | 0.00210 |
| g_ink_mix4_concat_rms_f16_lv | 432 | 490.88 | 1136.3 | 0.00201 |
| g_ink_mix3_concat_rms_f16_lv | 432 | 417.20 | 965.7 | 0.00171 |
| g_ink_sconv_dyn_c1024 | 608 | 402.64 | 662.2 | 0.00165 |
| g_ink_mix5_norm_f16_lv | 360 | 317.19 | 881.1 | 0.00130 |
| g_ink_mix4_norm_f16_lv | 396 | 284.93 | 719.5 | 0.00117 |
| g_ink_bf16_proj_pre | 2304 | 267.90 | 116.3 | 0.00110 |
| g_moe_ggu_q8_0_fused_f16o_k2304_s64i | 144 | 234.84 | 1630.8 | 0.00096 |
| g_ink_mix3_norm_f16_lv | 396 | 220.13 | 555.9 | 0.00090 |
| g_moe_gu_q8_0_fused_q8_k2304_r2 | 760 | 172.37 | 226.8 | 0.00071 |
| g_gemm_bf16_store_m256 | 1728 | 164.17 | 95.0 | 0.00067 |
| g_ink_mix2_norm_f16_lv | 396 | 158.15 | 399.4 | 0.00065 |
| g_moe_gdn_q8_0_f16o_k1152_s64i | 144 | 139.02 | 965.4 | 0.00057 |
| g_ink_mix4_q3_lv | 108 | 120.53 | 1116.0 | 0.00049 |
| g_ink_attn_combine | 9120 | 111.83 | 12.3 | 0.00046 |
| g_moe_bucket_split128i | 1728 | 110.26 | 63.8 | 0.00045 |
| g_ink_sconv_stat_c2304_tiled | 288 | 108.45 | 376.6 | 0.00044 |
| g_ink_mix3_q3_lv | 108 | 101.72 | 941.9 | 0.00042 |
| g_ink_moe_topk_lv | 1728 | 100.56 | 58.2 | 0.00041 |
| g_moe_dn_q8_0_q8_k1152_r2 | 760 | 86.09 | 113.3 | 0.00035 |
| g_mv_bf16_k4608_r1 | 18048 | 74.98 | 4.2 | 0.00031 |
| g_ink_rms_norm_plane_q8f | 20710 | 69.90 | 3.4 | 0.00029 |
| g_ink_kv_prep_store_lv | 288 | 63.13 | 219.2 | 0.00026 |
| g_ink_mix5_q3_lv | 36 | 44.08 | 1224.4 | 0.00018 |
| g_mv_bf16_k2304_r1 | 9024 | 41.90 | 4.6 | 0.00017 |
| g_ink_moe_combine_sconv_span_add_c2304 | 9120 | 35.81 | 3.9 | 0.00015 |
| g_ink_mix2_q4 | 4560 | 34.76 | 7.6 | 0.00014 |
| g_ink_mix5_norm_q8f | 1900 | 20.22 | 10.6 | 0.00008 |
| g_ink_mix4_concat_rms | 2280 | 18.63 | 8.2 | 0.00008 |
| g_ink_mix4_norm_q8f | 2090 | 18.18 | 8.7 | 0.00007 |
| g_ink_mix3_concat_rms | 2280 | 16.38 | 7.2 | 0.00007 |
| g_ink_mix3_norm_q8f | 2090 | 16.18 | 7.7 | 0.00007 |
| g_ink_mix2_norm_q8f | 2090 | 14.54 | 7.0 | 0.00006 |
| g_ink_mix4_q3 | 570 | 7.45 | 13.1 | 0.00003 |
| g_ink_mix3_q3 | 570 | 5.67 | 9.9 | 0.00002 |
| g_mv_bf16_k4608_t4_r1 | 192 | 3.63 | 18.9 | 0.00001 |
| g_ink_mix5_q3 | 190 | 2.91 | 15.3 | 0.00001 |
| g_mv_bf16_k2304_t4_r1 | 96 | 1.99 | 20.8 | 0.00001 |
| g_ink_attn_split_span_q4 | 16 | 1.62 | 101.2 | 0.00001 |
| g_ink_sconv_span_kv_prep_swa_ring | 80 | 1.55 | 19.4 | 0.00001 |
| g_ink_sconv_span_add_c2304 | 80 | 1.52 | 19.0 | 0.00001 |
| g_prep_f32e_bf16c | 168 | 1.02 | 6.1 | 0.00000 |
| g_ink_sconv_span_c2304 | 16 | 0.27 | 16.9 | 0.00000 |
| __command_launch_counts_16 | 36 | 0.22 | 6.1 | 0.00000 |
| __command_launch_counts_10 | 36 | 0.21 | 6.0 | 0.00000 |
| __command_launch_counts_133 | 36 | 0.21 | 5.8 | 0.00000 |
| __command_launch_counts_214 | 36 | 0.20 | 5.5 | 0.00000 |
| __command_launch_counts_22 | 36 | 0.20 | 5.4 | 0.00000 |
| __command_launch_counts_63 | 36 | 0.19 | 5.4 | 0.00000 |
| __command_launch_counts_173 | 36 | 0.19 | 5.4 | 0.00000 |
| __command_launch_counts_121 | 36 | 0.19 | 5.3 | 0.00000 |
| __command_launch_counts_243 | 36 | 0.19 | 5.2 | 0.00000 |
| __command_launch_counts_33 | 36 | 0.19 | 5.2 | 0.00000 |
| __command_launch_counts_4 | 36 | 0.19 | 5.2 | 0.00000 |
| __command_launch_counts_68 | 36 | 0.19 | 5.2 | 0.00000 |
| __command_launch_counts_185 | 36 | 0.19 | 5.2 | 0.00000 |
| __command_launch_counts_92 | 36 | 0.18 | 5.1 | 0.00000 |
| __command_launch_counts_238 | 36 | 0.18 | 5.1 | 0.00000 |
| __command_launch_counts_127 | 36 | 0.18 | 5.1 | 0.00000 |
| __command_launch_counts_39 | 36 | 0.18 | 5.1 | 0.00000 |
| __command_launch_counts_86 | 36 | 0.18 | 5.0 | 0.00000 |
| __command_launch_counts_208 | 36 | 0.18 | 4.9 | 0.00000 |
| __command_launch_counts_226 | 36 | 0.17 | 4.9 | 0.00000 |
| __command_launch_counts_144 | 36 | 0.17 | 4.9 | 0.00000 |
| __command_launch_counts_109 | 36 | 0.17 | 4.8 | 0.00000 |
| __command_launch_counts_57 | 36 | 0.17 | 4.8 | 0.00000 |
| __command_launch_counts_162 | 36 | 0.17 | 4.7 | 0.00000 |
| __command_launch_counts_267 | 36 | 0.17 | 4.6 | 0.00000 |
| __command_launch_counts_115 | 36 | 0.17 | 4.6 | 0.00000 |
| __command_launch_counts_103 | 36 | 0.16 | 4.5 | 0.00000 |
| __command_launch_counts_51 | 36 | 0.16 | 4.5 | 0.00000 |
| __command_launch_counts_156 | 36 | 0.16 | 4.4 | 0.00000 |
| __command_launch_counts_28 | 36 | 0.16 | 4.4 | 0.00000 |
| __command_launch_counts_278 | 36 | 0.16 | 4.4 | 0.00000 |
| __command_launch_counts_45 | 36 | 0.15 | 4.3 | 0.00000 |
| __command_launch_counts_255 | 36 | 0.15 | 4.2 | 0.00000 |
| __command_launch_counts_261 | 36 | 0.15 | 4.2 | 0.00000 |
| __command_launch_counts_80 | 36 | 0.15 | 4.2 | 0.00000 |
| __command_launch_counts_150 | 36 | 0.15 | 4.2 | 0.00000 |
| __command_launch_counts_98 | 36 | 0.15 | 4.1 | 0.00000 |
| __command_launch_counts_179 | 36 | 0.15 | 4.1 | 0.00000 |
| __command_launch_counts_74 | 36 | 0.15 | 4.1 | 0.00000 |
| __command_launch_counts_138 | 36 | 0.14 | 4.0 | 0.00000 |
| __command_launch_counts_191 | 36 | 0.14 | 4.0 | 0.00000 |
| __command_launch_counts_168 | 36 | 0.14 | 3.9 | 0.00000 |
| __command_launch_counts_203 | 36 | 0.14 | 3.9 | 0.00000 |
| __command_launch_counts_273 | 36 | 0.14 | 3.9 | 0.00000 |
| __command_launch_counts_249 | 36 | 0.14 | 3.8 | 0.00000 |
| __command_launch_counts_197 | 36 | 0.13 | 3.7 | 0.00000 |
| __command_launch_counts_232 | 36 | 0.13 | 3.7 | 0.00000 |
| __command_launch_counts_220 | 36 | 0.13 | 3.7 | 0.00000 |
| __command_launch_counts_257 | 36 | 0.10 | 2.7 | 0.00000 |
| __command_launch_counts_135 | 36 | 0.10 | 2.7 | 0.00000 |
| __command_launch_counts_205 | 36 | 0.09 | 2.6 | 0.00000 |
| __command_launch_counts_210 | 36 | 0.09 | 2.5 | 0.00000 |
| __command_launch_counts_216 | 36 | 0.09 | 2.5 | 0.00000 |
| __command_launch_counts_240 | 36 | 0.09 | 2.5 | 0.00000 |
| __command_launch_counts_193 | 36 | 0.09 | 2.5 | 0.00000 |
| __command_launch_counts_228 | 36 | 0.09 | 2.5 | 0.00000 |
| __command_launch_counts_275 | 36 | 0.09 | 2.5 | 0.00000 |
| __command_launch_counts_100 | 36 | 0.09 | 2.5 | 0.00000 |
| __command_launch_counts_117 | 36 | 0.09 | 2.4 | 0.00000 |
| __command_launch_counts_65 | 36 | 0.09 | 2.4 | 0.00000 |
| __command_launch_counts_129 | 36 | 0.09 | 2.4 | 0.00000 |
| __command_launch_counts_41 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_53 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_59 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_170 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_175 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_123 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_199 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_105 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_82 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_47 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_234 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_222 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_76 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_35 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_111 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_187 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_94 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_181 | 36 | 0.08 | 2.3 | 0.00000 |
| __command_launch_counts_72 | 36 | 0.08 | 2.2 | 0.00000 |
| __command_launch_counts_224 | 36 | 0.08 | 2.2 | 0.00000 |
| __command_launch_counts_30 | 36 | 0.08 | 2.2 | 0.00000 |
| __command_launch_counts_61 | 36 | 0.08 | 2.2 | 0.00000 |
| __command_launch_counts_113 | 36 | 0.08 | 2.2 | 0.00000 |
| __command_launch_counts_12 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_152 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_101 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_171 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_88 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_49 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_70 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_26 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_218 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_31 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_140 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_251 | 36 | 0.07 | 2.1 | 0.00000 |
| __command_launch_counts_158 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_24 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_236 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_43 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_6 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_230 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_37 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_245 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_125 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_164 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_55 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_146 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_107 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_212 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_177 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_195 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_276 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_183 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_119 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_189 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_81 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_18 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_131 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_201 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_20 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_256 | 36 | 0.07 | 2.0 | 0.00000 |
| __command_launch_counts_163 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_148 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_207 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_262 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_9 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_97 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_167 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_242 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_263 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_67 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_71 | 36 | 0.07 | 1.9 | 0.00000 |
| __command_launch_counts_17 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_244 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_5 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_11 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_73 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_151 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_169 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_29 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_87 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_14 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_254 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_139 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_93 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_250 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_227 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_99 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_8 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_157 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_69 | 36 | 0.07 | 1.8 | 0.00000 |
| __command_launch_counts_217 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_268 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_253 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_247 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_75 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_96 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_206 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_241 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_259 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_23 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_209 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_269 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_90 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_274 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_154 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_78 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_145 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_166 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_66 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_42 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_252 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_19 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_84 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_25 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_160 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_136 | 36 | 0.06 | 1.8 | 0.00000 |
| __command_launch_counts_95 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_141 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_142 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_260 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_91 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_13 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_137 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_83 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_192 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_246 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_155 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_15 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_165 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_21 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_161 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_7 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_128 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_231 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_1 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_79 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_153 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_77 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_149 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_159 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_248 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_27 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_2 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_89 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_239 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_147 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_143 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_272 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_271 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_270 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_85 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_264 | 36 | 0.06 | 1.7 | 0.00000 |
| __command_launch_counts_3 | 36 | 0.06 | 1.6 | 0.00000 |
| __command_launch_counts_265 | 36 | 0.06 | 1.6 | 0.00000 |
| __command_launch_counts_266 | 36 | 0.06 | 1.6 | 0.00000 |
| __command_launch_counts_50 | 36 | 0.06 | 1.6 | 0.00000 |
| __command_launch_counts_178 | 36 | 0.06 | 1.6 | 0.00000 |
| __command_launch_counts_132 | 36 | 0.06 | 1.6 | 0.00000 |
| g_ink_kv_prep_store | 16 | 0.06 | 3.6 | 0.00000 |
| __command_launch_counts_34 | 36 | 0.06 | 1.6 | 0.00000 |
| __command_launch_counts_118 | 36 | 0.06 | 1.6 | 0.00000 |
| __command_launch_counts_279 | 36 | 0.06 | 1.6 | 0.00000 |
| __command_launch_counts_64 | 36 | 0.06 | 1.6 | 0.00000 |
| __command_launch_counts_186 | 36 | 0.06 | 1.6 | 0.00000 |
| __command_launch_counts_180 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_40 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_215 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_52 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_221 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_58 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_204 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_104 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_174 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_122 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_46 | 36 | 0.06 | 1.5 | 0.00000 |
| __command_launch_counts_134 | 36 | 0.05 | 1.5 | 0.00000 |
| __command_launch_counts_225 | 36 | 0.05 | 1.5 | 0.00000 |
| __command_launch_counts_110 | 36 | 0.05 | 1.5 | 0.00000 |
| __command_launch_counts_116 | 36 | 0.05 | 1.5 | 0.00000 |
| __command_launch_counts_233 | 36 | 0.05 | 1.5 | 0.00000 |
| __command_launch_counts_60 | 36 | 0.05 | 1.5 | 0.00000 |
| __command_launch_counts_258 | 36 | 0.05 | 1.5 | 0.00000 |
| __command_launch_counts_176 | 36 | 0.05 | 1.5 | 0.00000 |
| __command_launch_counts_44 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_62 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_124 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_48 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_182 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_36 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_32 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_102 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_56 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_190 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_196 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_106 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_54 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_126 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_200 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_223 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_235 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_277 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_172 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_38 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_130 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_211 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_184 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_112 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_229 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_198 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_120 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_202 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_219 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_114 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_108 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_194 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_237 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_213 | 36 | 0.05 | 1.4 | 0.00000 |
| __command_launch_counts_188 | 36 | 0.05 | 1.4 | 0.00000 |
| g_ink_attn_split_span_q2 | 16 | 0.04 | 2.2 | 0.00000 |

## Concentration of the difference (common kernels only)

Σ positive Δ (we hold more, common kernels): **17373.99 ms** · Σ negative Δ (they hold more): **-897.97 ms** · net: **+16476.02 ms**

| top-N kernels | share of Σ positive Δ |
|---|---|
| 1 | 18.2% |
| 2 | 35.4% |
| 3 | 46.0% |
| 5 | 65.5% |
| 10 | 92.5% |
| 20 | 100.0% |
| 34 | 100.0% |

4 kernels carry ≥50% of the positive difference.

8 kernels carry ≥80% of the positive difference.

10 kernels carry ≥90% of the positive difference.

## Where each arm's time sits (context)

| ours (arm A) top-20 by total | ms | | theirs (arm B) top-20 by total | ms |
|---|---|---|---|---|
| g_moe_ggu_nvfp4_fused_sc_k2304 | 16510.3 | | g_ink_attention_flash2_far | 13685.6 |
| g_ink_attention_flash2_far | 14794.2 | | g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i | 13109.1 |
| g_moe_gdn_nvfp4_k1152 | 9983.5 | | g_gemm_q8_0_store_m256 | 10056.2 |
| g_gemm_q8_0_store_m256 | 9728.8 | | g_moe_gdn_nvfp4_sc_f16o_k1152_m128i | 6357.5 |
| g_ink_attention_flash2_swa | 8269.8 | | g_ink_attention_flash2_swa | 5099.5 |
| g_ink_ctrl_apply_pre | 3289.8 | | g_ink_moe_combine_sconv_add_tiled | 1859.2 |
| g_ink_bf16_proj | 3007.6 | | g_ink_ctrl_apply_pre | 1694.3 |
| g_moe_combine_sorted_lv | 2621.1 | | g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i | 1640.3 |
| g_row_scale_f16_live_lv | 2388.7 | | g_ink_concat_rms_f16_lv | 1291.7 |
| g_ink_concat_rms_lv | 2256.0 | | g_ink_attention_flash2_ts2 | 1258.1 |
| g_moe_route_tr_live | 2114.0 | | g_moe_ggu_q8_0_fused_f16o_k2304_m128i | 1218.5 |
| g_ink_sconv_stat_c1024 | 2026.1 | | g_ink_moe_gu_nvfp4_w1_q8o_k2304_r4 | 1039.5 |
| g_ink_rms_norm_plane_f16_lv | 1980.7 | | g_moe_gdn_nvfp4_sc_f16o_k1152_s64i | 984.9 |
| g_ink_mix2 | 1942.8 | | g_ink_attn_split_span_q1 | 934.5 |
| g_ink_attention_flash2_ts2 | 1888.2 | | g_ink_rms_norm_plane_f16_lv | 905.6 |
| g_ink_sconvt_stat_add_c2304_lv | 1784.4 | | g_mv_q8_0_k2304_q8_r1 | 887.5 |
| g_row_scale_f16_tiles | 1527.8 | | g_ink_mix2_q4_lv | 819.5 |
| g_moe_ggu_q8_0_fused_k2304 | 1509.0 | | g_ink_sconv_add_stat_c2304_tiled | 812.8 |
| g_ink_mix4 | 1192.3 | | g_gemm_bf16_store_m128_n64 | 764.1 |
| g_ink_mix3 | 1000.6 | | g_ink_qr_prep_lv | 642.1 |
