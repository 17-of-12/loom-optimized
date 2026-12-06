### pf8k: 27246 tokens, device busy 16949.6 ms (0.6221 ms/token), request wall 17091.3 ms

| family | dispatches | ms | ms/token | % of busy |
|---|---|---|---|---|
| other | 26967 | 14063.38 | 0.51616 | 83.0 |
| GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 2592 | 1990.33 | 0.07305 | 11.7 |
| producers (norm/residual/row-scale/quant/silu) | 2270 | 775.70 | 0.02847 | 4.6 |
| matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 3080 | 76.60 | 0.00281 | 0.5 |
| MTP proposals: block + head copy (q8_0/q4_0) | 19 | 23.74 | 0.00087 | 0.1 |
| matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 1530 | 12.25 | 0.00045 | 0.1 |
| embed | 21 | 3.36 | 0.00012 | 0.0 |
| prep (load-time, once) | 1 | 3.33 | 0.00012 | 0.0 |
| attention (flash + rope + qgate + split/combine) | 9 | 0.63 | 0.00002 | 0.0 |
| bookkeeping (token_info, launch counts) | 30 | 0.14 | 0.00001 | 0.0 |
| verify head (bf16 lm_head) | 19 | 0.11 | 0.00000 | 0.0 |

| kernel | family | dispatches | ms | ms/token | % | avg us |
|---|---|---|---|---|---|---|
| g_moe_ggu_nvfp4_fused_sc_k2304 | other | 396 | 3577.85 | 0.13132 | 21.1 | 9035.0 |
| g_moe_gdn_nvfp4_k1152 | other | 396 | 2171.95 | 0.07972 | 12.8 | 5484.7 |
| g_gemm_q8_0_store_m256 | GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 2592 | 1990.33 | 0.07305 | 11.7 | 767.9 |
| g_ink_attention_flash2_swa | other | 360 | 1520.93 | 0.05582 | 9.0 | 4224.8 |
| g_ink_ctrl_apply_pre | other | 864 | 661.14 | 0.02427 | 3.9 | 765.2 |
| g_ink_bf16_proj | other | 1273 | 574.27 | 0.02108 | 3.4 | 451.1 |
| g_moe_combine_sorted_lv | other | 432 | 530.41 | 0.01947 | 3.1 | 1227.8 |
| g_row_scale_f16_live_lv | producers (norm/residual/row-scale/quant/silu) | 1296 | 463.95 | 0.01703 | 2.7 | 358.0 |
| g_ink_concat_rms_lv | other | 864 | 458.28 | 0.01682 | 2.7 | 530.4 |
| g_moe_route_tr_live | other | 432 | 424.91 | 0.01560 | 2.5 | 983.6 |
| g_ink_rms_norm_plane_f16_lv | other | 1368 | 399.72 | 0.01467 | 2.4 | 292.2 |
| g_ink_sconv_stat_c1024 | other | 720 | 397.55 | 0.01459 | 2.3 | 552.1 |
| g_ink_attention_flash2_far | other | 72 | 372.39 | 0.01367 | 2.2 | 5172.1 |
| g_ink_mix2 | other | 1227 | 369.42 | 0.01356 | 2.2 | 301.1 |
| g_ink_sconvt_stat_add_c2304_lv | other | 792 | 354.32 | 0.01300 | 2.1 | 447.4 |
| g_ink_attention_flash2_ts2 | other | 72 | 348.18 | 0.01278 | 2.1 | 4835.8 |
| g_moe_ggu_q8_0_fused_k2304 | other | 36 | 339.69 | 0.01247 | 2.0 | 9435.9 |
| g_row_scale_f16_tiles | producers (norm/residual/row-scale/quant/silu) | 432 | 306.97 | 0.01127 | 1.8 | 710.6 |
| g_ink_mix4 | other | 671 | 235.49 | 0.00864 | 1.4 | 351.0 |
| g_moe_gdn_q8_0_k1152 | other | 36 | 210.48 | 0.00773 | 1.2 | 5846.6 |
| g_ink_mix3 | other | 720 | 196.32 | 0.00721 | 1.2 | 272.7 |
| g_gemm_f32_store | other | 864 | 180.23 | 0.00661 | 1.1 | 208.6 |
| g_ink_qr_prep_lv | other | 432 | 120.54 | 0.00442 | 0.7 | 279.0 |
| g_ink_mix5 | other | 228 | 100.00 | 0.00367 | 0.6 | 438.6 |
| g_ink_moe_gu_nvfp4_w1_k2304_r4 | other | 483 | 97.54 | 0.00358 | 0.6 | 201.9 |
| g_ink_kv_prep_store_swa_cur_lv | other | 360 | 60.52 | 0.00222 | 0.4 | 168.1 |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | other | 483 | 58.91 | 0.00216 | 0.3 | 122.0 |
| g_mv_q8_0_k2304_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 2385 | 47.95 | 0.00176 | 0.3 | 20.1 |
| g_ink_attention_flash2_partial | other | 72 | 35.98 | 0.00132 | 0.2 | 499.7 |
| g_ink_attention_flash2_partial_swa | other | 360 | 32.73 | 0.00120 | 0.2 | 90.9 |
| g_ink_sconv_stat_c2304 | other | 80 | 29.51 | 0.00108 | 0.2 | 368.8 |
| g_head_mv_q8_p40 | MTP proposals: block + head copy (q8_0/q4_0) | 19 | 23.74 | 0.00087 | 0.1 | 1249.4 |
| g_ink_copy_slot_lv | other | 81 | 21.33 | 0.00078 | 0.1 | 263.3 |
| g_moe_bucket | other | 432 | 19.85 | 0.00073 | 0.1 | 45.9 |
| g_mv_q8_0_k3072_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 475 | 16.00 | 0.00059 | 0.1 | 33.7 |
| g_moe_gu_q8_0_fused_q8_k2304_r4 | other | 40 | 15.78 | 0.00058 | 0.1 | 394.4 |
| g_dfl_tap | other | 79 | 13.88 | 0.00051 | 0.1 | 175.7 |
| g_ink_attn_split_swa | other | 398 | 12.27 | 0.00045 | 0.1 | 30.8 |
| g_ink_attn_split | other | 78 | 10.91 | 0.00040 | 0.1 | 139.9 |
| g_ink_sconvt_dyn_kv_prep_store | other | 80 | 10.84 | 0.00040 | 0.1 | 135.5 |
| g_ink_swa_commit | other | 360 | 10.36 | 0.00038 | 0.1 | 28.8 |
| g_ink_ctrl_apply | other | 1007 | 8.99 | 0.00033 | 0.1 | 8.9 |
| g_moe_dn_q8_0_q8_k1152_r4 | other | 40 | 8.09 | 0.00030 | 0.0 | 202.2 |
| g_ink_copy_buf_lv | other | 27 | 7.38 | 0.00027 | 0.0 | 273.1 |
| g_ink_rms_norm_q8 | other | 1642 | 6.87 | 0.00025 | 0.0 | 4.2 |
| g_mv_q8_0_k2304_pair_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 68 | 6.63 | 0.00024 | 0.0 | 97.6 |
| g_mv_f32_k4608_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 911 | 6.14 | 0.00023 | 0.0 | 6.7 |
| g_ink_attn_split_swa_span | other | 40 | 5.44 | 0.00020 | 0.0 | 136.1 |
| g_ink_swa_fork_copy_all | other | 21 | 5.25 | 0.00019 | 0.0 | 249.8 |
| g_quant_q8 | producers (norm/residual/row-scale/quant/silu) | 542 | 4.78 | 0.00018 | 0.0 | 8.8 |
| g_ink_slot_to_buf_lv | other | 18 | 4.62 | 0.00017 | 0.0 | 256.6 |
| g_ink_slot_to_slot_lv | other | 18 | 4.18 | 0.00015 | 0.0 | 232.1 |
| g_ink_attn_split_span | other | 8 | 4.14 | 0.00015 | 0.0 | 517.9 |
| g_mv_q8_0_k3072_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 48 | 3.56 | 0.00013 | 0.0 | 74.1 |
| g_embed | embed | 21 | 3.36 | 0.00012 | 0.0 | 160.0 |
| g_prep_q8_0_q4_0 | prep (load-time, once) | 1 | 3.33 | 0.00012 | 0.0 | 3334.0 |
| g_mv_f32_k2304_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 475 | 3.25 | 0.00012 | 0.0 | 6.8 |
| g_ink_sconv_commit_c2304 | other | 960 | 3.03 | 0.00011 | 0.0 | 3.2 |
| g_ink_attn_combine_l1 | other | 524 | 2.89 | 0.00011 | 0.0 | 5.5 |
| g_ink_sconv1_stat_add_c2304 | other | 870 | 2.79 | 0.00010 | 0.0 | 3.2 |
| g_ink_concat_rms | other | 1007 | 2.65 | 0.00010 | 0.0 | 2.6 |
| g_ink_moe_topk | other | 523 | 2.59 | 0.00009 | 0.0 | 4.9 |
| g_ink_qr_prep | other | 525 | 2.57 | 0.00009 | 0.0 | 4.9 |
| g_mv_q8_0_k2304_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 104 | 2.46 | 0.00009 | 0.0 | 23.6 |
| g_moe_wscale_lv | other | 396 | 2.43 | 0.00009 | 0.0 | 6.1 |
| g_ink_sconv1_swa_kv_prep_store | other | 398 | 2.40 | 0.00009 | 0.0 | 6.0 |
| g_ink_sconv_commit_c1024 | other | 720 | 2.13 | 0.00008 | 0.0 | 3.0 |
| g_ink_rms_norm_plane_lv | other | 9 | 1.92 | 0.00007 | 0.0 | 212.9 |
| g_mv_f32_k4608_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 96 | 1.87 | 0.00007 | 0.0 | 19.5 |
| g_moe_combine | other | 523 | 1.66 | 0.00006 | 0.0 | 3.2 |
| g16_ink_attn_split_listed_swa | other | 360 | 1.65 | 0.00006 | 0.0 | 4.6 |
| g_ink_attn_combine_l1_merge | other | 523 | 1.48 | 0.00005 | 0.0 | 2.8 |
| g_mv_f32_k2304_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 48 | 1.00 | 0.00004 | 0.0 | 20.8 |
| g16_ink_attn_combine_listed | other | 432 | 0.89 | 0.00003 | 0.0 | 2.0 |
| g_attention_fallback_list | attention (flash + rope + qgate + split/combine) | 9 | 0.63 | 0.00002 | 0.0 | 70.2 |
| g_ink_sconvt_stat_add_c2304 | other | 88 | 0.63 | 0.00002 | 0.0 | 7.1 |
| g_ink_sconv1_dyn_kv_prep_store | other | 78 | 0.62 | 0.00002 | 0.0 | 7.9 |
| g_ink_sconv_commit_kv_c1024 | other | 120 | 0.36 | 0.00001 | 0.0 | 3.0 |
| g16_ink_attn_split_listed | other | 72 | 0.35 | 0.00001 | 0.0 | 4.9 |
| g_ink_sconvt_swa_kv_prep_store | other | 40 | 0.25 | 0.00001 | 0.0 | 6.3 |
| g_ink_sconv1_stat_c2304 | other | 80 | 0.25 | 0.00001 | 0.0 | 3.1 |
| g_ink_copy_slot | other | 100 | 0.19 | 0.00001 | 0.0 | 1.9 |
| g_head_select | verify head (bf16 lm_head) | 19 | 0.11 | 0.00000 | 0.0 | 5.7 |
| g_ink_far_zero | other | 72 | 0.10 | 0.00000 | 0.0 | 1.4 |
| g_token_info | bookkeeping (token_info, launch counts) | 21 | 0.10 | 0.00000 | 0.0 | 4.6 |
| g_ink_copy_buf | other | 33 | 0.05 | 0.00000 | 0.0 | 1.6 |
| g_ink_slot_to_buf | other | 21 | 0.05 | 0.00000 | 0.0 | 2.2 |
| __command_launch_counts_0 | bookkeeping (token_info, launch counts) | 9 | 0.04 | 0.00000 | 0.0 | 4.6 |
| g_ink_slot_to_slot | other | 21 | 0.04 | 0.00000 | 0.0 | 2.0 |
| g_ink_rms_norm_plane | other | 10 | 0.04 | 0.00000 | 0.0 | 3.8 |
