### pf2k: 7335 tokens, device busy 4880.2 ms (0.6653 ms/token), request wall 4912.1 ms

| family | dispatches | ms | ms/token | % of busy |
|---|---|---|---|---|
| other | 17212 | 4011.00 | 0.54683 | 82.2 |
| GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 864 | 521.43 | 0.07109 | 10.7 |
| producers (norm/residual/row-scale/quant/silu) | 1124 | 236.30 | 0.03222 | 4.8 |
| matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 3157 | 77.64 | 0.01059 | 1.6 |
| MTP proposals: block + head copy (q8_0/q4_0) | 13 | 16.03 | 0.00219 | 0.3 |
| matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 1534 | 12.53 | 0.00171 | 0.3 |
| prep (load-time, once) | 1 | 3.32 | 0.00045 | 0.1 |
| embed | 16 | 1.55 | 0.00021 | 0.0 |
| attention (flash + rope + qgate + split/combine) | 3 | 0.27 | 0.00004 | 0.0 |
| bookkeeping (token_info, launch counts) | 19 | 0.08 | 0.00001 | 0.0 |
| verify head (bf16 lm_head) | 13 | 0.08 | 0.00001 | 0.0 |

| kernel | family | dispatches | ms | ms/token | % | avg us |
|---|---|---|---|---|---|---|
| g_moe_ggu_nvfp4_fused_sc_k2304 | other | 132 | 962.73 | 0.13125 | 19.7 | 7293.4 |
| g_moe_gdn_nvfp4_k1152 | other | 132 | 604.68 | 0.08244 | 12.4 | 4580.9 |
| g_gemm_q8_0_store_m256 | GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 864 | 521.43 | 0.07109 | 10.7 | 603.5 |
| g_ink_attention_flash2_swa | other | 120 | 320.78 | 0.04373 | 6.6 | 2673.2 |
| g_ink_mix2 | other | 863 | 174.98 | 0.02386 | 3.6 | 202.8 |
| g_ink_ctrl_apply_pre | other | 288 | 161.63 | 0.02203 | 3.3 | 561.2 |
| g_row_scale_f16_live_lv | producers (norm/residual/row-scale/quant/silu) | 432 | 147.06 | 0.02005 | 3.0 | 340.4 |
| g_ink_bf16_proj | other | 906 | 145.00 | 0.01977 | 3.0 | 160.0 |
| g_moe_combine_sorted_lv | other | 144 | 144.31 | 0.01967 | 3.0 | 1002.2 |
| g_ink_sconv_stat_c1024 | other | 240 | 124.47 | 0.01697 | 2.6 | 518.6 |
| g_ink_concat_rms_lv | other | 288 | 120.72 | 0.01646 | 2.5 | 419.2 |
| g_moe_route_tr_live | other | 144 | 114.27 | 0.01558 | 2.3 | 793.5 |
| g_ink_mix4 | other | 467 | 106.86 | 0.01457 | 2.2 | 228.8 |
| g_ink_rms_norm_plane_f16_lv | other | 456 | 103.65 | 0.01413 | 2.1 | 227.3 |
| g_ink_sconvt_stat_add_c2304_lv | other | 264 | 100.43 | 0.01369 | 2.1 | 380.4 |
| g_ink_moe_gu_nvfp4_w1_k2304_r4 | other | 495 | 99.30 | 0.01354 | 2.0 | 200.6 |
| g_moe_ggu_q8_0_fused_k2304 | other | 12 | 92.53 | 0.01261 | 1.9 | 7710.4 |
| g_ink_mix3 | other | 516 | 89.53 | 0.01221 | 1.8 | 173.5 |
| g_row_scale_f16_tiles | producers (norm/residual/row-scale/quant/silu) | 144 | 85.62 | 0.01167 | 1.8 | 594.6 |
| g_ink_attention_flash2_ts2 | other | 24 | 71.86 | 0.00980 | 1.5 | 2994.2 |
| g_moe_gdn_q8_0_k1152 | other | 12 | 59.63 | 0.00813 | 1.2 | 4969.5 |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | other | 495 | 59.47 | 0.00811 | 1.2 | 120.1 |
| g_mv_q8_0_k2304_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 2450 | 48.80 | 0.00665 | 1.0 | 19.9 |
| g_ink_mix5 | other | 156 | 44.60 | 0.00608 | 0.9 | 285.9 |
| g_gemm_f32_store | other | 288 | 43.48 | 0.00593 | 0.9 | 151.0 |
| g_ink_attention_flash2_partial_swa | other | 120 | 28.07 | 0.00383 | 0.6 | 233.9 |
| g_ink_qr_prep_lv | other | 144 | 27.17 | 0.00370 | 0.6 | 188.7 |
| g_ink_attention_flash2_far | other | 24 | 18.58 | 0.00253 | 0.4 | 774.2 |
| g_mv_q8_0_k3072_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 487 | 16.35 | 0.00223 | 0.3 | 33.6 |
| g_head_mv_q8_p40 | MTP proposals: block + head copy (q8_0/q4_0) | 13 | 16.03 | 0.00219 | 0.3 | 1232.9 |
| g_moe_gu_q8_0_fused_q8_k2304_r4 | other | 40 | 15.70 | 0.00214 | 0.3 | 392.4 |
| g16_ink_attn_split_listed_swa | other | 120 | 15.42 | 0.00210 | 0.3 | 128.5 |
| g16_ink_attn_combine_listed | other | 144 | 15.03 | 0.00205 | 0.3 | 104.4 |
| g_ink_kv_prep_store_swa_cur_lv | other | 120 | 14.37 | 0.00196 | 0.3 | 119.8 |
| g_ink_attn_split_swa | other | 410 | 12.42 | 0.00169 | 0.3 | 30.3 |
| g_ink_attention_flash2_partial | other | 24 | 11.06 | 0.00151 | 0.2 | 460.7 |
| g_moe_bucket | other | 144 | 9.50 | 0.00130 | 0.2 | 66.0 |
| g_ink_sconv_stat_c2304 | other | 32 | 9.06 | 0.00124 | 0.2 | 283.2 |
| g_ink_ctrl_apply | other | 999 | 8.88 | 0.00121 | 0.2 | 8.9 |
| g_moe_dn_q8_0_q8_k1152_r4 | other | 40 | 7.90 | 0.00108 | 0.2 | 197.5 |
| g_ink_rms_norm_q8 | other | 1667 | 6.59 | 0.00090 | 0.1 | 4.0 |
| g_mv_q8_0_k2304_pair_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 68 | 6.57 | 0.00090 | 0.1 | 96.5 |
| g_dfl_tap | other | 56 | 6.55 | 0.00089 | 0.1 | 116.9 |
| g_mv_f32_k4608_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 903 | 6.31 | 0.00086 | 0.1 | 7.0 |
| g_ink_attn_split | other | 80 | 6.23 | 0.00085 | 0.1 | 77.9 |
| g_ink_copy_slot_lv | other | 27 | 5.94 | 0.00081 | 0.1 | 219.9 |
| g_ink_attn_split_swa_span | other | 40 | 5.38 | 0.00073 | 0.1 | 134.5 |
| g_ink_attn_split_span | other | 8 | 4.16 | 0.00057 | 0.1 | 519.4 |
| g_quant_q8 | producers (norm/residual/row-scale/quant/silu) | 548 | 3.62 | 0.00049 | 0.1 | 6.6 |
| g_mv_q8_0_k3072_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 48 | 3.52 | 0.00048 | 0.1 | 73.3 |
| g_mv_f32_k2304_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 487 | 3.40 | 0.00046 | 0.1 | 7.0 |
| g_prep_q8_0_q4_0 | prep (load-time, once) | 1 | 3.32 | 0.00045 | 0.1 | 3321.0 |
| g16_ink_attn_split_listed | other | 24 | 2.96 | 0.00040 | 0.1 | 123.2 |
| g_ink_sconvt_dyn_kv_prep_store | other | 32 | 2.95 | 0.00040 | 0.1 | 92.3 |
| g_ink_attn_combine_l1 | other | 538 | 2.88 | 0.00039 | 0.1 | 5.4 |
| g_ink_concat_rms | other | 999 | 2.68 | 0.00037 | 0.1 | 2.7 |
| g_ink_moe_topk | other | 535 | 2.68 | 0.00037 | 0.1 | 5.0 |
| g_ink_sconv1_stat_add_c2304 | other | 891 | 2.67 | 0.00036 | 0.1 | 3.0 |
| g_ink_qr_prep | other | 538 | 2.55 | 0.00035 | 0.1 | 4.7 |
| g_ink_sconv1_swa_kv_prep_store | other | 410 | 2.52 | 0.00034 | 0.1 | 6.2 |
| g_ink_copy_buf_lv | other | 9 | 2.42 | 0.00033 | 0.0 | 268.6 |
| g_mv_q8_0_k2304_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 104 | 2.41 | 0.00033 | 0.0 | 23.2 |
| g_ink_swa_commit | other | 120 | 2.13 | 0.00029 | 0.0 | 17.7 |
| g_mv_f32_k4608_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 96 | 1.83 | 0.00025 | 0.0 | 19.1 |
| g_ink_attn_combine_l1_merge | other | 536 | 1.75 | 0.00024 | 0.0 | 3.3 |
| g_moe_combine | other | 535 | 1.59 | 0.00022 | 0.0 | 3.0 |
| g_embed | embed | 16 | 1.55 | 0.00021 | 0.0 | 96.6 |
| g_ink_slot_to_buf_lv | other | 6 | 1.31 | 0.00018 | 0.0 | 218.0 |
| g_moe_wscale_lv | other | 132 | 1.15 | 0.00016 | 0.0 | 8.7 |
| g_ink_slot_to_slot_lv | other | 6 | 1.14 | 0.00016 | 0.0 | 189.8 |
| g_ink_sconv_commit_c2304 | other | 384 | 1.02 | 0.00014 | 0.0 | 2.7 |
| g_mv_f32_k2304_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 48 | 0.99 | 0.00013 | 0.0 | 20.5 |
| g_ink_sconvt_stat_add_c2304 | other | 88 | 0.77 | 0.00010 | 0.0 | 8.7 |
| g_ink_sconv1_dyn_kv_prep_store | other | 80 | 0.65 | 0.00009 | 0.0 | 8.1 |
| g_ink_rms_norm_plane_lv | other | 3 | 0.64 | 0.00009 | 0.0 | 214.1 |
| g_ink_sconv_commit_c1024 | other | 240 | 0.49 | 0.00007 | 0.0 | 2.1 |
| g_attention_fallback_list | attention (flash + rope + qgate + split/combine) | 3 | 0.27 | 0.00004 | 0.0 | 89.2 |
| g_ink_sconvt_swa_kv_prep_store | other | 40 | 0.26 | 0.00004 | 0.0 | 6.5 |
| g_ink_sconv1_stat_c2304 | other | 83 | 0.23 | 0.00003 | 0.0 | 2.8 |
| g_ink_sconv_commit_kv_c1024 | other | 72 | 0.20 | 0.00003 | 0.0 | 2.8 |
| g_ink_copy_slot | other | 104 | 0.19 | 0.00003 | 0.0 | 1.8 |
| g_head_select | verify head (bf16 lm_head) | 13 | 0.08 | 0.00001 | 0.0 | 6.1 |
| g_token_info | bookkeeping (token_info, launch counts) | 16 | 0.07 | 0.00001 | 0.0 | 4.1 |
| g_ink_copy_buf | other | 34 | 0.05 | 0.00001 | 0.0 | 1.6 |
| g_ink_slot_to_slot | other | 21 | 0.04 | 0.00001 | 0.0 | 2.0 |
| g_ink_slot_to_buf | other | 21 | 0.04 | 0.00001 | 0.0 | 2.0 |
| g_ink_rms_norm_plane | other | 10 | 0.04 | 0.00001 | 0.0 | 3.9 |
| g_ink_far_zero | other | 24 | 0.04 | 0.00001 | 0.0 | 1.5 |
| g_ink_swa_fork_copy_all | other | 16 | 0.04 | 0.00001 | 0.0 | 2.3 |
| __command_launch_counts_0 | bookkeeping (token_info, launch counts) | 3 | 0.01 | 0.00000 | 0.0 | 4.8 |
