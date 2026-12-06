### pf8k: 126011 tokens, device busy 106594.1 ms (0.8459 ms/token), request wall 106013.0 ms

| family | dispatches | ms | ms/token | % of busy |
|---|---|---|---|---|
| other | 77660 | 93408.30 | 0.74127 | 87.6 |
| GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 8928 | 9223.52 | 0.07320 | 8.7 |
| producers (norm/residual/row-scale/quant/silu) | 7144 | 3690.92 | 0.02929 | 3.5 |
| matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 6756 | 165.75 | 0.00132 | 0.2 |
| MTP proposals: block + head copy (q8_0/q4_0) | 50 | 60.86 | 0.00048 | 0.1 |
| matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 3334 | 26.19 | 0.00021 | 0.0 |
| embed | 58 | 12.42 | 0.00010 | 0.0 |
| prep (load-time, once) | 1 | 3.31 | 0.00003 | 0.0 |
| attention (flash + rope + qgate + split/combine) | 31 | 2.18 | 0.00002 | 0.0 |
| bookkeeping (token_info, launch counts) | 89 | 0.43 | 0.00000 | 0.0 |
| verify head (bf16 lm_head) | 50 | 0.21 | 0.00000 | 0.0 |

| kernel | family | dispatches | ms | ms/token | % | avg us |
|---|---|---|---|---|---|---|
| g_ink_attention_flash2_far | other | 248 | 30351.95 | 0.24087 | 28.5 | 122386.9 |
| g_moe_ggu_nvfp4_fused_sc_k2304 | other | 1364 | 15982.95 | 0.12684 | 15.0 | 11717.7 |
| g_moe_gdn_nvfp4_k1152 | other | 1364 | 9705.16 | 0.07702 | 9.1 | 7115.2 |
| g_gemm_q8_0_store_m256 | GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 8928 | 9223.52 | 0.07320 | 8.7 | 1033.1 |
| g_ink_attention_flash2_swa | other | 1240 | 7965.37 | 0.06321 | 7.5 | 6423.7 |
| g_ink_ctrl_apply_pre | other | 2976 | 3104.19 | 0.02463 | 2.9 | 1043.1 |
| g_ink_bf16_proj | other | 3502 | 2848.26 | 0.02260 | 2.7 | 813.3 |
| g_moe_combine_sorted_lv | other | 1488 | 2440.66 | 0.01937 | 2.3 | 1640.2 |
| g_row_scale_f16_live_lv | producers (norm/residual/row-scale/quant/silu) | 4464 | 2238.74 | 0.01777 | 2.1 | 501.5 |
| g_ink_concat_rms_lv | other | 2976 | 2125.09 | 0.01686 | 2.0 | 714.1 |
| g_moe_route_tr_live | other | 1488 | 2008.78 | 0.01594 | 1.9 | 1350.0 |
| g_ink_sconv_stat_c1024 | other | 2480 | 1921.10 | 0.01525 | 1.8 | 774.6 |
| g_ink_rms_norm_plane_f16_lv | other | 4712 | 1878.69 | 0.01491 | 1.8 | 398.7 |
| g_ink_attention_flash2_ts2 | other | 248 | 1824.91 | 0.01448 | 1.7 | 7358.5 |
| g_ink_mix2 | other | 3392 | 1788.26 | 0.01419 | 1.7 | 527.2 |
| g_ink_sconvt_stat_add_c2304_lv | other | 2728 | 1694.58 | 0.01345 | 1.6 | 621.2 |
| g_moe_ggu_q8_0_fused_k2304 | other | 124 | 1458.34 | 0.01157 | 1.4 | 11760.8 |
| g_row_scale_f16_tiles | producers (norm/residual/row-scale/quant/silu) | 1488 | 1436.40 | 0.01140 | 1.3 | 965.3 |
| g_ink_mix4 | other | 1864 | 1076.98 | 0.00855 | 1.0 | 577.8 |
| g_moe_gdn_q8_0_k1152 | other | 124 | 910.98 | 0.00723 | 0.9 | 7346.6 |
| g_ink_mix3 | other | 1992 | 907.84 | 0.00720 | 0.9 | 455.7 |
| g_gemm_f32_store | other | 2976 | 772.16 | 0.00613 | 0.7 | 259.5 |
| g_ink_qr_prep_lv | other | 1488 | 556.46 | 0.00442 | 0.5 | 374.0 |
| g_ink_mix5 | other | 600 | 452.18 | 0.00359 | 0.4 | 753.6 |
| g_ink_kv_prep_store_swa_cur_lv | other | 1240 | 293.76 | 0.00233 | 0.3 | 236.9 |
| g_ink_moe_gu_nvfp4_w1_k2304_r4 | other | 1066 | 203.79 | 0.00162 | 0.2 | 191.2 |
| g_ink_attention_flash2_partial | other | 248 | 188.24 | 0.00149 | 0.2 | 759.0 |
| g_ink_sconv_stat_c2304 | other | 264 | 141.30 | 0.00112 | 0.1 | 535.2 |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | other | 1066 | 121.60 | 0.00097 | 0.1 | 114.1 |
| g_mv_q8_0_k2304_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 5270 | 104.43 | 0.00083 | 0.1 | 19.8 |
| g_ink_copy_slot_lv | other | 279 | 96.52 | 0.00077 | 0.1 | 346.0 |
| g_moe_bucket | other | 1488 | 94.44 | 0.00075 | 0.1 | 63.5 |
| g_dfl_tap | other | 216 | 66.99 | 0.00053 | 0.1 | 310.1 |
| g_head_mv_q8_p40 | MTP proposals: block + head copy (q8_0/q4_0) | 50 | 60.86 | 0.00048 | 0.1 | 1217.1 |
| g_ink_sconvt_dyn_kv_prep_store | other | 264 | 46.57 | 0.00037 | 0.0 | 176.4 |
| g_ink_swa_commit | other | 1240 | 44.15 | 0.00035 | 0.0 | 35.6 |
| g_ink_attn_split | other | 168 | 37.61 | 0.00030 | 0.0 | 223.9 |
| g_ink_copy_buf_lv | other | 93 | 35.60 | 0.00028 | 0.0 | 382.8 |
| g_mv_q8_0_k3072_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 1046 | 35.24 | 0.00028 | 0.0 | 33.7 |
| g_moe_gu_q8_0_fused_q8_k2304_r4 | other | 76 | 28.57 | 0.00023 | 0.0 | 375.9 |
| g_ink_attention_flash2_partial_swa | other | 1240 | 27.06 | 0.00021 | 0.0 | 21.8 |
| g_ink_slot_to_buf_lv | other | 62 | 22.36 | 0.00018 | 0.0 | 360.6 |
| g_ink_slot_to_slot_lv | other | 62 | 19.96 | 0.00016 | 0.0 | 322.0 |
| g_ink_ctrl_apply | other | 2192 | 19.26 | 0.00015 | 0.0 | 8.8 |
| g_quant_q8 | producers (norm/residual/row-scale/quant/silu) | 1192 | 15.78 | 0.00013 | 0.0 | 13.2 |
| g_ink_attn_split_swa | other | 879 | 15.54 | 0.00012 | 0.0 | 17.7 |
| g_moe_dn_q8_0_q8_k1152_r4 | other | 76 | 14.89 | 0.00012 | 0.0 | 195.9 |
| g_ink_rms_norm_q8 | other | 3592 | 14.82 | 0.00012 | 0.0 | 4.1 |
| g_mv_q8_0_k2304_pair_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 136 | 13.78 | 0.00011 | 0.0 | 101.3 |
| g_mv_f32_k4608_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 2000 | 13.34 | 0.00011 | 0.0 | 6.7 |
| g_embed | embed | 58 | 12.42 | 0.00010 | 0.0 | 214.1 |
| g_moe_wscale_lv | other | 1364 | 11.41 | 0.00009 | 0.0 | 8.4 |
| g_ink_sconv_commit_c2304 | other | 3168 | 9.66 | 0.00008 | 0.0 | 3.0 |
| g_ink_rms_norm_plane_lv | other | 31 | 9.07 | 0.00007 | 0.0 | 292.6 |
| g_mv_q8_0_k3072_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 96 | 7.24 | 0.00006 | 0.0 | 75.4 |
| g_mv_f32_k2304_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 1046 | 6.87 | 0.00005 | 0.0 | 6.6 |
| g_ink_attn_split_swa_span | other | 80 | 6.70 | 0.00005 | 0.0 | 83.8 |
| g_ink_sconv1_stat_add_c2304 | other | 1916 | 5.98 | 0.00005 | 0.0 | 3.1 |
| g_ink_concat_rms | other | 2192 | 5.81 | 0.00005 | 0.0 | 2.7 |
| g_ink_qr_prep | other | 1150 | 5.63 | 0.00004 | 0.0 | 4.9 |
| g_ink_moe_topk | other | 1142 | 5.60 | 0.00004 | 0.0 | 4.9 |
| g_ink_sconv1_swa_kv_prep_store | other | 879 | 5.46 | 0.00004 | 0.0 | 6.2 |
| g_ink_attn_split_span | other | 16 | 5.43 | 0.00004 | 0.0 | 339.6 |
| g_ink_sconv_commit_c1024 | other | 2480 | 5.32 | 0.00004 | 0.0 | 2.1 |
| g_mv_q8_0_k2304_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 208 | 5.07 | 0.00004 | 0.0 | 24.4 |
| g_mv_f32_k4608_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 192 | 3.98 | 0.00003 | 0.0 | 20.7 |
| g16_ink_attn_split_listed_swa | other | 1240 | 3.98 | 0.00003 | 0.0 | 3.2 |
| g_ink_attn_combine_l1 | other | 1143 | 3.70 | 0.00003 | 0.0 | 3.2 |
| g_ink_attn_combine_l1_merge | other | 1143 | 3.49 | 0.00003 | 0.0 | 3.1 |
| g16_ink_attn_combine_listed | other | 1488 | 3.42 | 0.00003 | 0.0 | 2.3 |
| g_prep_q8_0_q4_0 | prep (load-time, once) | 1 | 3.31 | 0.00003 | 0.0 | 3312.0 |
| g_moe_combine | other | 1142 | 2.87 | 0.00002 | 0.0 | 2.5 |
| g_attention_fallback_list | attention (flash + rope + qgate + split/combine) | 31 | 2.18 | 0.00002 | 0.0 | 70.5 |
| g_mv_f32_k2304_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 96 | 2.01 | 0.00002 | 0.0 | 20.9 |
| g_ink_sconv1_dyn_kv_prep_store | other | 168 | 1.34 | 0.00001 | 0.0 | 8.0 |
| g_ink_sconvt_stat_add_c2304 | other | 176 | 1.17 | 0.00001 | 0.0 | 6.7 |
| g_ink_sconv_commit_kv_c1024 | other | 344 | 1.09 | 0.00001 | 0.0 | 3.2 |
| g16_ink_attn_split_listed | other | 248 | 0.81 | 0.00001 | 0.0 | 3.3 |
| g_ink_sconv1_stat_c2304 | other | 176 | 0.56 | 0.00000 | 0.0 | 3.2 |
| g_ink_sconvt_swa_kv_prep_store | other | 80 | 0.50 | 0.00000 | 0.0 | 6.3 |
| g_ink_far_zero | other | 248 | 0.43 | 0.00000 | 0.0 | 1.7 |
| g_ink_copy_slot | other | 219 | 0.40 | 0.00000 | 0.0 | 1.8 |
| g_token_info | bookkeeping (token_info, launch counts) | 58 | 0.29 | 0.00000 | 0.0 | 5.1 |
| g_head_select | verify head (bf16 lm_head) | 50 | 0.21 | 0.00000 | 0.0 | 4.1 |
| g_ink_swa_fork_copy_all | other | 58 | 0.17 | 0.00000 | 0.0 | 3.0 |
| __command_launch_counts_0 | bookkeeping (token_info, launch counts) | 31 | 0.14 | 0.00000 | 0.0 | 4.5 |
| g_ink_copy_buf | other | 73 | 0.11 | 0.00000 | 0.0 | 1.6 |
| g_ink_slot_to_buf | other | 46 | 0.10 | 0.00000 | 0.0 | 2.1 |
| g_ink_slot_to_slot | other | 46 | 0.09 | 0.00000 | 0.0 | 1.9 |
| g_ink_rms_norm_plane | other | 19 | 0.07 | 0.00000 | 0.0 | 3.9 |
