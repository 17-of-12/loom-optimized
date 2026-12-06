### pf8k: 243747 tokens, device busy 74583.7 ms (0.3060 ms/token), request wall 69527.0 ms

| family | dispatches | ms | ms/token | % of busy |
|---|---|---|---|---|
| other | 230214 | 61982.25 | 0.25429 | 83.1 |
| GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 10368 | 10056.24 | 0.04126 | 13.5 |
| matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 54584 | 1210.84 | 0.00497 | 1.6 |
| producers (norm/residual/row-scale/quant/silu) | 2714 | 618.79 | 0.00254 | 0.8 |
| MTP proposals: block + head copy (q8_0/q4_0) | 226 | 510.87 | 0.00210 | 0.7 |
| matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 27360 | 122.51 | 0.00050 | 0.2 |
| verify head (bf16 lm_head) | 226 | 37.76 | 0.00015 | 0.1 |
| bookkeeping (token_info, launch counts) | 10306 | 24.10 | 0.00010 | 0.0 |
| embed | 226 | 15.67 | 0.00006 | 0.0 |
| attention (flash + rope + qgate + split/combine) | 36 | 3.67 | 0.00002 | 0.0 |
| prep (load-time, once) | 168 | 1.02 | 0.00000 | 0.0 |

| kernel | family | dispatches | ms | ms/token | % | avg us |
|---|---|---|---|---|---|---|
| g_ink_attention_flash2_far | other | 288 | 13685.65 | 0.05615 | 18.3 | 47519.6 |
| g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i | other | 1584 | 13109.09 | 0.05378 | 17.6 | 8275.9 |
| g_gemm_q8_0_store_m256 | GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 10368 | 10056.24 | 0.04126 | 13.5 | 969.9 |
| g_moe_gdn_nvfp4_sc_f16o_k1152_m128i | other | 1584 | 6357.47 | 0.02608 | 8.5 | 4013.6 |
| g_ink_attention_flash2_swa | other | 1440 | 5099.50 | 0.02092 | 6.8 | 3541.3 |
| g_ink_moe_combine_sconv_add_tiled | other | 1728 | 1859.16 | 0.00763 | 2.5 | 1075.9 |
| g_ink_ctrl_apply_pre | other | 3456 | 1694.26 | 0.00695 | 2.3 | 490.2 |
| g_moe_ggu_nvfp4_fused_sc_f16o_k2304_s64i | other | 1584 | 1640.30 | 0.00673 | 2.2 | 1035.5 |
| g_ink_concat_rms_f16_lv | other | 2592 | 1291.69 | 0.00530 | 1.7 | 498.3 |
| g_ink_attention_flash2_ts2 | other | 288 | 1258.12 | 0.00516 | 1.7 | 4368.5 |
| g_moe_ggu_q8_0_fused_f16o_k2304_m128i | other | 144 | 1218.51 | 0.00500 | 1.6 | 8461.9 |
| g_ink_moe_gu_nvfp4_w1_q8o_k2304_r4 | other | 8360 | 1039.52 | 0.00426 | 1.4 | 124.3 |
| g_moe_gdn_nvfp4_sc_f16o_k1152_s64i | other | 1584 | 984.91 | 0.00404 | 1.3 | 621.8 |
| g_ink_attn_split_span_q1 | other | 1520 | 934.54 | 0.00383 | 1.3 | 614.8 |
| g_ink_rms_norm_plane_f16_lv | other | 3924 | 905.63 | 0.00372 | 1.2 | 230.8 |
| g_mv_q8_0_k2304_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 45120 | 887.51 | 0.00364 | 1.2 | 19.7 |
| g_ink_mix2_q4_lv | other | 864 | 819.49 | 0.00336 | 1.1 | 948.5 |
| g_ink_sconv_add_stat_c2304_tiled | other | 1440 | 812.84 | 0.00333 | 1.1 | 564.5 |
| g_gemm_bf16_store_m128_n64 | other | 3456 | 764.13 | 0.00313 | 1.0 | 221.1 |
| g_ink_qr_prep_lv | other | 1728 | 642.07 | 0.00263 | 0.9 | 371.6 |
| g_row_scale_f16_live_lv | producers (norm/residual/row-scale/quant/silu) | 1728 | 602.89 | 0.00247 | 0.8 | 348.9 |
| g_moe_gdn_q8_0_f16o_k1152_m128i | other | 144 | 585.64 | 0.00240 | 0.8 | 4067.0 |
| g_ink_sconv_kv_swa_tiled | other | 1440 | 553.57 | 0.00227 | 0.7 | 384.4 |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | other | 8360 | 540.69 | 0.00222 | 0.7 | 64.7 |
| g_head_mv_q8 | MTP proposals: block + head copy (q8_0/q4_0) | 226 | 510.87 | 0.00210 | 0.7 | 2260.5 |
| g_ink_mix4_concat_rms_f16_lv | other | 432 | 490.88 | 0.00201 | 0.7 | 1136.3 |
| g_ink_mix3_concat_rms_f16_lv | other | 432 | 417.20 | 0.00171 | 0.6 | 965.7 |
| g_ink_sconv_dyn_c1024 | other | 608 | 402.64 | 0.00165 | 0.5 | 662.2 |
| g_ink_mix5_norm_f16_lv | other | 360 | 317.19 | 0.00130 | 0.4 | 881.1 |
| g_mv_q8_0_k3072_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 9024 | 297.97 | 0.00122 | 0.4 | 33.0 |
| g_ink_mix4_norm_f16_lv | other | 396 | 284.93 | 0.00117 | 0.4 | 719.5 |
| g_ink_bf16_proj_pre | other | 2304 | 267.90 | 0.00110 | 0.4 | 116.3 |
| g_ink_attn_split_swa | other | 7520 | 264.40 | 0.00108 | 0.4 | 35.2 |
| g_ink_attention_flash2_partial | other | 288 | 238.78 | 0.00098 | 0.3 | 829.1 |
| g_moe_ggu_q8_0_fused_f16o_k2304_s64i | other | 144 | 234.84 | 0.00096 | 0.3 | 1630.8 |
| g_ink_mix4 | other | 1808 | 231.33 | 0.00095 | 0.3 | 128.0 |
| g_ink_mix3 | other | 2260 | 229.71 | 0.00094 | 0.3 | 101.6 |
| g_ink_mix3_norm_f16_lv | other | 396 | 220.13 | 0.00090 | 0.3 | 555.9 |
| g_moe_gu_q8_0_fused_q8_k2304_r2 | other | 760 | 172.37 | 0.00071 | 0.2 | 226.8 |
| g_gemm_bf16_store_m256 | other | 1728 | 164.17 | 0.00067 | 0.2 | 95.0 |
| g_ink_mix2_norm_f16_lv | other | 396 | 158.15 | 0.00065 | 0.2 | 399.4 |
| g_moe_gdn_q8_0_f16o_k1152_s64i | other | 144 | 139.02 | 0.00057 | 0.2 | 965.4 |
| g_ink_mix4_q3_lv | other | 108 | 120.53 | 0.00049 | 0.2 | 1116.0 |
| g_ink_attn_combine | other | 9120 | 111.83 | 0.00046 | 0.1 | 12.3 |
| g_moe_bucket_split128i | other | 1728 | 110.26 | 0.00045 | 0.1 | 63.8 |
| g_ink_sconv_stat_c2304_tiled | other | 288 | 108.45 | 0.00044 | 0.1 | 376.6 |
| g_ink_copy_slot_lv | other | 324 | 103.26 | 0.00042 | 0.1 | 318.7 |
| g_ink_mix3_q3_lv | other | 108 | 101.72 | 0.00042 | 0.1 | 941.9 |
| g_ink_moe_topk_lv | other | 1728 | 100.56 | 0.00041 | 0.1 | 58.2 |
| g_ink_mix2 | other | 678 | 90.79 | 0.00037 | 0.1 | 133.9 |
| g_moe_dn_q8_0_q8_k1152_r2 | other | 760 | 86.09 | 0.00035 | 0.1 | 113.3 |
| g_ink_ctrl_apply | other | 18240 | 77.73 | 0.00032 | 0.1 | 4.3 |
| g_mv_bf16_k4608_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 18048 | 74.98 | 0.00031 | 0.1 | 4.2 |
| g_dfl_tap | other | 904 | 70.83 | 0.00029 | 0.1 | 78.4 |
| g_ink_rms_norm_plane_q8f | other | 20710 | 69.90 | 0.00029 | 0.1 | 3.4 |
| g_ink_kv_prep_store_lv | other | 288 | 63.13 | 0.00026 | 0.1 | 219.2 |
| g_ink_attention_flash2_partial_swa | other | 1440 | 58.01 | 0.00024 | 0.1 | 40.3 |
| g_ink_swa_commit | other | 1440 | 45.78 | 0.00019 | 0.1 | 31.8 |
| g_ink_mix5_q3_lv | other | 36 | 44.08 | 0.00018 | 0.1 | 1224.4 |
| g_ink_sconv1_swa_kv_prep_store | other | 7520 | 43.06 | 0.00018 | 0.1 | 5.7 |
| g_ink_moe_topk | other | 9120 | 43.05 | 0.00018 | 0.1 | 4.7 |
| g_ink_qr_prep | other | 9120 | 42.82 | 0.00018 | 0.1 | 4.7 |
| g_mv_bf16_k2304_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 9024 | 41.90 | 0.00017 | 0.1 | 4.6 |
| g_head_select | verify head (bf16 lm_head) | 226 | 37.76 | 0.00015 | 0.1 | 167.1 |
| g_ink_copy_buf_lv | other | 108 | 37.27 | 0.00015 | 0.0 | 345.1 |
| g_ink_moe_combine_sconv_span_add_c2304 | other | 9120 | 35.81 | 0.00015 | 0.0 | 3.9 |
| g_ink_mix5 | other | 226 | 35.00 | 0.00014 | 0.0 | 154.9 |
| g_ink_mix2_q4 | other | 4560 | 34.76 | 0.00014 | 0.0 | 7.6 |
| g_ink_concat_rms | other | 13680 | 31.81 | 0.00013 | 0.0 | 2.3 |
| g_ink_bf16_proj | other | 12160 | 30.83 | 0.00013 | 0.0 | 2.5 |
| g_ink_slot_to_buf_lv | other | 72 | 23.40 | 0.00010 | 0.0 | 325.0 |
| g_ink_sconv1_stat_add_c2304 | other | 7520 | 21.90 | 0.00009 | 0.0 | 2.9 |
| g_ink_mix5_norm_q8f | other | 1900 | 20.22 | 0.00008 | 0.0 | 10.6 |
| g_ink_slot_to_slot_lv | other | 72 | 19.51 | 0.00008 | 0.0 | 271.0 |
| g_ink_mix4_concat_rms | other | 2280 | 18.63 | 0.00008 | 0.0 | 8.2 |
| g_ink_mix4_norm_q8f | other | 2090 | 18.18 | 0.00007 | 0.0 | 8.7 |
| g_ink_mix3_concat_rms | other | 2280 | 16.38 | 0.00007 | 0.0 | 7.2 |
| g_ink_mix3_norm_q8f | other | 2090 | 16.18 | 0.00007 | 0.0 | 7.7 |
| g_quant_q8 | producers (norm/residual/row-scale/quant/silu) | 986 | 15.89 | 0.00007 | 0.0 | 16.1 |
| g_embed | embed | 226 | 15.67 | 0.00006 | 0.0 | 69.3 |
| g_ink_mix2_norm_q8f | other | 2090 | 14.54 | 0.00006 | 0.0 | 7.0 |
| g_mv_q8_0_k2304_pair_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 136 | 13.66 | 0.00006 | 0.0 | 100.4 |
| g_ink_sconv_commit_c2304 | other | 3456 | 10.57 | 0.00004 | 0.0 | 3.1 |
| g_ink_sconv1_dyn_kv_prep_store | other | 1504 | 10.49 | 0.00004 | 0.0 | 7.0 |
| g_ink_rms_norm_plane_lv | other | 36 | 9.59 | 0.00004 | 0.0 | 266.5 |
| g_ink_mix4_q3 | other | 570 | 7.45 | 0.00003 | 0.0 | 13.1 |
| g_ink_sconv_commit_c1024 | other | 3488 | 6.84 | 0.00003 | 0.0 | 2.0 |
| g_mv_q8_0_k3072_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 96 | 6.84 | 0.00003 | 0.0 | 71.2 |
| g_ink_attn_split_swa_span | other | 80 | 6.11 | 0.00003 | 0.0 | 76.3 |
| g_ink_mix3_q3 | other | 570 | 5.67 | 0.00002 | 0.0 | 9.9 |
| g_mv_q8_0_k2304_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 208 | 4.86 | 0.00002 | 0.0 | 23.4 |
| g16_ink_attn_combine_listed | other | 1728 | 4.46 | 0.00002 | 0.0 | 2.6 |
| g_ink_sconv1_stat_c2304 | other | 1504 | 4.21 | 0.00002 | 0.0 | 2.8 |
| g_attention_fallback_list | attention (flash + rope + qgate + split/combine) | 36 | 3.67 | 0.00002 | 0.0 | 101.9 |
| g_mv_bf16_k4608_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 192 | 3.63 | 0.00001 | 0.0 | 18.9 |
| g_ink_mix5_q3 | other | 190 | 2.91 | 0.00001 | 0.0 | 15.3 |
| g_ink_copy_slot | other | 1710 | 2.91 | 0.00001 | 0.0 | 1.7 |
| g_ink_swa_fork_copy_all | other | 226 | 2.66 | 0.00001 | 0.0 | 11.8 |
| g16_ink_attn_split_listed_swa | other | 1440 | 2.49 | 0.00001 | 0.0 | 1.7 |
| g_mv_bf16_k2304_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 96 | 1.99 | 0.00001 | 0.0 | 20.8 |
| g_ink_attn_split_span_q4 | other | 16 | 1.62 | 0.00001 | 0.0 | 101.2 |
| g_ink_sconv_span_kv_prep_swa_ring | other | 80 | 1.55 | 0.00001 | 0.0 | 19.4 |
| g_ink_sconv_span_add_c2304 | other | 80 | 1.52 | 0.00001 | 0.0 | 19.0 |
| g_prep_f32e_bf16c | prep (load-time, once) | 168 | 1.02 | 0.00000 | 0.0 | 6.1 |
| g_ink_copy_buf | other | 570 | 0.84 | 0.00000 | 0.0 | 1.5 |
| g_token_info | bookkeeping (token_info, launch counts) | 226 | 0.78 | 0.00000 | 0.0 | 3.4 |
| g_ink_rms_norm_plane | other | 190 | 0.75 | 0.00000 | 0.0 | 3.9 |
| g_ink_slot_to_slot | other | 380 | 0.74 | 0.00000 | 0.0 | 2.0 |
| g_ink_slot_to_buf | other | 380 | 0.70 | 0.00000 | 0.0 | 1.8 |
| g_ink_far_zero | other | 288 | 0.56 | 0.00000 | 0.0 | 1.9 |
| g16_ink_attn_split_listed | other | 288 | 0.51 | 0.00000 | 0.0 | 1.8 |
| g_ink_sconv_span_c2304 | other | 16 | 0.27 | 0.00000 | 0.0 | 16.9 |
| __command_launch_counts_16 | bookkeeping (token_info, launch counts) | 36 | 0.22 | 0.00000 | 0.0 | 6.1 |
| __command_launch_counts_10 | bookkeeping (token_info, launch counts) | 36 | 0.22 | 0.00000 | 0.0 | 6.0 |
| __command_launch_counts_133 | bookkeeping (token_info, launch counts) | 36 | 0.21 | 0.00000 | 0.0 | 5.8 |
| __command_launch_counts_214 | bookkeeping (token_info, launch counts) | 36 | 0.20 | 0.00000 | 0.0 | 5.5 |
| __command_launch_counts_22 | bookkeeping (token_info, launch counts) | 36 | 0.19 | 0.00000 | 0.0 | 5.4 |
| __command_launch_counts_63 | bookkeeping (token_info, launch counts) | 36 | 0.19 | 0.00000 | 0.0 | 5.4 |
| __command_launch_counts_173 | bookkeeping (token_info, launch counts) | 36 | 0.19 | 0.00000 | 0.0 | 5.3 |
| __command_launch_counts_121 | bookkeeping (token_info, launch counts) | 36 | 0.19 | 0.00000 | 0.0 | 5.3 |
| __command_launch_counts_243 | bookkeeping (token_info, launch counts) | 36 | 0.19 | 0.00000 | 0.0 | 5.3 |
| __command_launch_counts_33 | bookkeeping (token_info, launch counts) | 36 | 0.19 | 0.00000 | 0.0 | 5.2 |
| __command_launch_counts_4 | bookkeeping (token_info, launch counts) | 36 | 0.19 | 0.00000 | 0.0 | 5.2 |
| __command_launch_counts_185 | bookkeeping (token_info, launch counts) | 36 | 0.19 | 0.00000 | 0.0 | 5.2 |
| __command_launch_counts_68 | bookkeeping (token_info, launch counts) | 36 | 0.19 | 0.00000 | 0.0 | 5.2 |
| __command_launch_counts_92 | bookkeeping (token_info, launch counts) | 36 | 0.18 | 0.00000 | 0.0 | 5.1 |
| __command_launch_counts_238 | bookkeeping (token_info, launch counts) | 36 | 0.18 | 0.00000 | 0.0 | 5.1 |
| __command_launch_counts_127 | bookkeeping (token_info, launch counts) | 36 | 0.18 | 0.00000 | 0.0 | 5.1 |
| __command_launch_counts_39 | bookkeeping (token_info, launch counts) | 36 | 0.18 | 0.00000 | 0.0 | 5.1 |
| __command_launch_counts_86 | bookkeeping (token_info, launch counts) | 36 | 0.18 | 0.00000 | 0.0 | 5.0 |
| __command_launch_counts_208 | bookkeeping (token_info, launch counts) | 36 | 0.18 | 0.00000 | 0.0 | 4.9 |
| __command_launch_counts_144 | bookkeeping (token_info, launch counts) | 36 | 0.17 | 0.00000 | 0.0 | 4.9 |
| __command_launch_counts_226 | bookkeeping (token_info, launch counts) | 36 | 0.17 | 0.00000 | 0.0 | 4.8 |
| __command_launch_counts_109 | bookkeeping (token_info, launch counts) | 36 | 0.17 | 0.00000 | 0.0 | 4.8 |
| __command_launch_counts_57 | bookkeeping (token_info, launch counts) | 36 | 0.17 | 0.00000 | 0.0 | 4.8 |
| __command_launch_counts_162 | bookkeeping (token_info, launch counts) | 36 | 0.17 | 0.00000 | 0.0 | 4.7 |
| __command_launch_counts_267 | bookkeeping (token_info, launch counts) | 36 | 0.17 | 0.00000 | 0.0 | 4.6 |
| __command_launch_counts_115 | bookkeeping (token_info, launch counts) | 36 | 0.16 | 0.00000 | 0.0 | 4.6 |
| __command_launch_counts_103 | bookkeeping (token_info, launch counts) | 36 | 0.16 | 0.00000 | 0.0 | 4.5 |
| __command_launch_counts_51 | bookkeeping (token_info, launch counts) | 36 | 0.16 | 0.00000 | 0.0 | 4.5 |
| __command_launch_counts_28 | bookkeeping (token_info, launch counts) | 36 | 0.16 | 0.00000 | 0.0 | 4.4 |
| __command_launch_counts_156 | bookkeeping (token_info, launch counts) | 36 | 0.16 | 0.00000 | 0.0 | 4.4 |
| __command_launch_counts_278 | bookkeeping (token_info, launch counts) | 36 | 0.16 | 0.00000 | 0.0 | 4.4 |
| __command_launch_counts_45 | bookkeeping (token_info, launch counts) | 36 | 0.15 | 0.00000 | 0.0 | 4.3 |
| __command_launch_counts_255 | bookkeeping (token_info, launch counts) | 36 | 0.15 | 0.00000 | 0.0 | 4.3 |
| __command_launch_counts_261 | bookkeeping (token_info, launch counts) | 36 | 0.15 | 0.00000 | 0.0 | 4.2 |
| __command_launch_counts_80 | bookkeeping (token_info, launch counts) | 36 | 0.15 | 0.00000 | 0.0 | 4.2 |
| __command_launch_counts_150 | bookkeeping (token_info, launch counts) | 36 | 0.15 | 0.00000 | 0.0 | 4.2 |
| __command_launch_counts_179 | bookkeeping (token_info, launch counts) | 36 | 0.15 | 0.00000 | 0.0 | 4.1 |
| __command_launch_counts_98 | bookkeeping (token_info, launch counts) | 36 | 0.15 | 0.00000 | 0.0 | 4.1 |
| __command_launch_counts_74 | bookkeeping (token_info, launch counts) | 36 | 0.15 | 0.00000 | 0.0 | 4.1 |
| __command_launch_counts_138 | bookkeeping (token_info, launch counts) | 36 | 0.14 | 0.00000 | 0.0 | 4.0 |
| __command_launch_counts_191 | bookkeeping (token_info, launch counts) | 36 | 0.14 | 0.00000 | 0.0 | 4.0 |
| __command_launch_counts_203 | bookkeeping (token_info, launch counts) | 36 | 0.14 | 0.00000 | 0.0 | 3.9 |
| __command_launch_counts_168 | bookkeeping (token_info, launch counts) | 36 | 0.14 | 0.00000 | 0.0 | 3.9 |
| __command_launch_counts_273 | bookkeeping (token_info, launch counts) | 36 | 0.14 | 0.00000 | 0.0 | 3.9 |
| __command_launch_counts_249 | bookkeeping (token_info, launch counts) | 36 | 0.14 | 0.00000 | 0.0 | 3.8 |
| __command_launch_counts_197 | bookkeeping (token_info, launch counts) | 36 | 0.13 | 0.00000 | 0.0 | 3.7 |
| __command_launch_counts_232 | bookkeeping (token_info, launch counts) | 36 | 0.13 | 0.00000 | 0.0 | 3.7 |
| __command_launch_counts_220 | bookkeeping (token_info, launch counts) | 36 | 0.13 | 0.00000 | 0.0 | 3.7 |
| __command_launch_counts_257 | bookkeeping (token_info, launch counts) | 36 | 0.10 | 0.00000 | 0.0 | 2.7 |
| __command_launch_counts_135 | bookkeeping (token_info, launch counts) | 36 | 0.10 | 0.00000 | 0.0 | 2.7 |
| __command_launch_counts_205 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.6 |
| __command_launch_counts_216 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.5 |
| __command_launch_counts_210 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.5 |
| __command_launch_counts_240 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.5 |
| __command_launch_counts_228 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.5 |
| __command_launch_counts_275 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.5 |
| __command_launch_counts_100 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.5 |
| __command_launch_counts_193 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.5 |
| __command_launch_counts_117 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.5 |
| __command_launch_counts_65 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.4 |
| __command_launch_counts_129 | bookkeeping (token_info, launch counts) | 36 | 0.09 | 0.00000 | 0.0 | 2.4 |
| __command_launch_counts_53 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_123 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_41 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_175 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_59 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_170 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_199 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_222 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_105 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_234 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_82 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_47 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_94 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_187 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_111 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_76 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_181 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_35 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_72 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.3 |
| __command_launch_counts_224 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.2 |
| __command_launch_counts_61 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.2 |
| __command_launch_counts_30 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.2 |
| __command_launch_counts_113 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.2 |
| __command_launch_counts_0 | bookkeeping (token_info, launch counts) | 36 | 0.08 | 0.00000 | 0.0 | 2.1 |
| __command_launch_counts_152 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.1 |
| __command_launch_counts_12 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.1 |
| __command_launch_counts_88 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.1 |
| __command_launch_counts_26 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.1 |
| __command_launch_counts_251 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.1 |
| __command_launch_counts_70 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.1 |
| __command_launch_counts_101 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.1 |
| __command_launch_counts_218 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.1 |
| __command_launch_counts_31 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_140 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_171 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_49 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_245 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_55 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_158 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_212 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_125 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_24 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_37 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_146 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_6 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_107 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_236 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_43 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_164 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_230 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_18 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_81 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_131 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_177 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_119 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_183 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_189 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_276 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_195 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_20 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_201 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_256 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 2.0 |
| __command_launch_counts_163 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.9 |
| __command_launch_counts_148 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.9 |
| __command_launch_counts_9 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.9 |
| __command_launch_counts_262 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.9 |
| __command_launch_counts_97 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.9 |
| __command_launch_counts_207 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.9 |
| __command_launch_counts_71 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.9 |
| __command_launch_counts_167 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.9 |
| __command_launch_counts_242 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.9 |
| __command_launch_counts_67 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.9 |
| __command_launch_counts_263 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_244 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_5 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_73 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_17 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_29 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_169 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_11 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_151 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_87 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_250 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_254 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_69 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_157 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_93 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_139 | bookkeeping (token_info, launch counts) | 36 | 0.07 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_8 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_227 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_14 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_99 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_268 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_145 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_206 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_269 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_259 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_209 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_23 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_75 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_274 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_154 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_247 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_253 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_90 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_78 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_96 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_241 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_217 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_66 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_166 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_84 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_136 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.8 |
| __command_launch_counts_252 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_25 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_42 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_160 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_19 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_83 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_13 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_141 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_192 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_246 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_95 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_260 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_91 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_137 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_142 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_7 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_89 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_149 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_147 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_153 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_165 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_27 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_159 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_248 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_239 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_21 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_77 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_79 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_231 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_1 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_128 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_161 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_15 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_2 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_143 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_155 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_271 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_264 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_85 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_272 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_270 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_265 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.6 |
| __command_launch_counts_3 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.6 |
| __command_launch_counts_266 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.6 |
| __command_launch_counts_178 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.6 |
| __command_launch_counts_132 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.6 |
| __command_launch_counts_50 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.6 |
| __command_launch_counts_118 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.6 |
| g_ink_kv_prep_store | other | 16 | 0.06 | 0.00000 | 0.0 | 3.6 |
| __command_launch_counts_279 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.6 |
| __command_launch_counts_34 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.6 |
| __command_launch_counts_186 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.6 |
| __command_launch_counts_64 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_40 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_122 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_215 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_204 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_174 | bookkeeping (token_info, launch counts) | 36 | 0.06 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_58 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_104 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_180 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_221 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_52 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_46 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_110 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_116 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_233 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_134 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_225 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_258 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_176 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_60 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_102 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_182 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.5 |
| __command_launch_counts_277 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_32 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_211 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_172 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_223 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_62 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_235 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_56 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_196 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_54 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_106 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_38 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_200 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_36 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_130 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_124 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_126 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_190 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_44 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_48 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_194 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_188 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_198 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_229 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_202 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_219 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_184 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_120 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_112 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_213 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_237 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_108 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| __command_launch_counts_114 | bookkeeping (token_info, launch counts) | 36 | 0.05 | 0.00000 | 0.0 | 1.4 |
| g_ink_attn_split_span_q2 | other | 16 | 0.03 | 0.00000 | 0.0 | 2.2 |
