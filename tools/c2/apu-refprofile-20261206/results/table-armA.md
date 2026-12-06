### pf8k: 243747 tokens, device busy 98844.7 ms (0.4055 ms/token), request wall 94475.0 ms

| family | dispatches | ms | ms/token | % of busy |
|---|---|---|---|---|
| other | 217562 | 83028.50 | 0.34063 | 84.0 |
| GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 10368 | 9728.78 | 0.03991 | 9.8 |
| producers (norm/residual/row-scale/quant/silu) | 13955 | 3959.11 | 0.01624 | 4.0 |
| matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 41048 | 924.94 | 0.00379 | 0.9 |
| verify head (bf16 lm_head) | 179 | 817.45 | 0.00335 | 0.8 |
| MTP proposals: block + head copy (q8_0/q4_0) | 179 | 220.56 | 0.00090 | 0.2 |
| matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 20592 | 142.33 | 0.00058 | 0.1 |
| embed | 179 | 16.13 | 0.00007 | 0.0 |
| prep (load-time, once) | 1 | 3.32 | 0.00001 | 0.0 |
| attention (flash + rope + qgate + split/combine) | 36 | 2.62 | 0.00001 | 0.0 |
| bookkeeping (token_info, launch counts) | 215 | 0.91 | 0.00000 | 0.0 |

| kernel | family | dispatches | ms | ms/token | % | avg us |
|---|---|---|---|---|---|---|
| g_moe_ggu_nvfp4_fused_sc_k2304 | other | 1584 | 16510.26 | 0.06774 | 16.7 | 10423.1 |
| g_ink_attention_flash2_far | other | 288 | 14794.24 | 0.06070 | 15.0 | 51368.9 |
| g_moe_gdn_nvfp4_k1152 | other | 1584 | 9983.51 | 0.04096 | 10.1 | 6302.7 |
| g_gemm_q8_0_store_m256 | GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 10368 | 9728.78 | 0.03991 | 9.8 | 938.3 |
| g_ink_attention_flash2_swa | other | 1440 | 8269.83 | 0.03393 | 8.4 | 5742.9 |
| g_ink_ctrl_apply_pre | other | 3456 | 3289.84 | 0.01350 | 3.3 | 951.9 |
| g_ink_bf16_proj | other | 11456 | 3007.55 | 0.01234 | 3.0 | 262.5 |
| g_moe_combine_sorted_lv | other | 1728 | 2621.07 | 0.01075 | 2.7 | 1516.8 |
| g_row_scale_f16_live_lv | producers (norm/residual/row-scale/quant/silu) | 5184 | 2388.66 | 0.00980 | 2.4 | 460.8 |
| g_ink_concat_rms_lv | other | 3456 | 2256.03 | 0.00926 | 2.3 | 652.8 |
| g_moe_route_tr_live | other | 1728 | 2113.98 | 0.00867 | 2.1 | 1223.4 |
| g_ink_sconv_stat_c1024 | other | 2880 | 2026.07 | 0.00831 | 2.0 | 703.5 |
| g_ink_rms_norm_plane_f16_lv | other | 5472 | 1980.72 | 0.00813 | 2.0 | 362.0 |
| g_ink_mix2 | other | 11098 | 1942.84 | 0.00797 | 2.0 | 175.1 |
| g_ink_attention_flash2_ts2 | other | 288 | 1888.20 | 0.00775 | 1.9 | 6556.3 |
| g_ink_sconvt_stat_add_c2304_lv | other | 3168 | 1784.39 | 0.00732 | 1.8 | 563.3 |
| g_row_scale_f16_tiles | producers (norm/residual/row-scale/quant/silu) | 1728 | 1527.82 | 0.00627 | 1.5 | 884.2 |
| g_moe_ggu_q8_0_fused_k2304 | other | 144 | 1509.03 | 0.00619 | 1.5 | 10479.4 |
| g_ink_mix4 | other | 6086 | 1192.31 | 0.00489 | 1.2 | 195.9 |
| g_ink_mix3 | other | 6444 | 1000.65 | 0.00411 | 1.0 | 155.3 |
| g_moe_gdn_q8_0_k1152 | other | 144 | 947.75 | 0.00389 | 1.0 | 6581.6 |
| g_gemm_f32_store | other | 3456 | 821.81 | 0.00337 | 0.8 | 237.8 |
| g_head_select | verify head (bf16 lm_head) | 179 | 817.45 | 0.00335 | 0.8 | 4566.8 |
| g_ink_moe_gu_nvfp4_w1_k2304_r4 | other | 6292 | 797.89 | 0.00327 | 0.8 | 126.8 |
| g_mv_q8_0_k2304_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 33840 | 674.18 | 0.00277 | 0.7 | 19.9 |
| g_ink_qr_prep_lv | other | 1728 | 588.82 | 0.00242 | 0.6 | 340.8 |
| g_ink_attn_split | other | 1128 | 533.40 | 0.00219 | 0.5 | 472.9 |
| g_ink_mix5 | other | 2148 | 496.61 | 0.00204 | 0.5 | 231.2 |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | other | 6292 | 419.66 | 0.00172 | 0.4 | 66.7 |
| g_ink_attention_flash2_partial | other | 288 | 345.53 | 0.00142 | 0.3 | 1199.8 |
| g_ink_kv_prep_store_swa_cur_lv | other | 1440 | 309.35 | 0.00127 | 0.3 | 214.8 |
| g_mv_q8_0_k3072_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 6768 | 224.43 | 0.00092 | 0.2 | 33.2 |
| g_head_mv_q8_p40 | MTP proposals: block + head copy (q8_0/q4_0) | 179 | 220.56 | 0.00090 | 0.2 | 1232.2 |
| g_ink_attn_split_swa | other | 5640 | 181.34 | 0.00074 | 0.2 | 32.2 |
| g_ink_sconv_stat_c2304 | other | 304 | 147.06 | 0.00060 | 0.1 | 483.7 |
| g_moe_gu_q8_0_fused_q8_k2304_r4 | other | 572 | 132.18 | 0.00054 | 0.1 | 231.1 |
| g_ink_copy_slot_lv | other | 324 | 103.32 | 0.00042 | 0.1 | 318.9 |
| g_moe_bucket | other | 1728 | 100.23 | 0.00041 | 0.1 | 58.0 |
| g_ink_rms_norm_q8 | other | 21736 | 95.73 | 0.00039 | 0.1 | 4.4 |
| g_ink_ctrl_apply | other | 13728 | 95.71 | 0.00039 | 0.1 | 7.0 |
| g_mv_f32_k4608_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 13536 | 90.55 | 0.00037 | 0.1 | 6.7 |
| g_ink_attention_flash2_partial_swa | other | 1440 | 73.96 | 0.00030 | 0.1 | 51.4 |
| g_dfl_tap | other | 716 | 71.14 | 0.00029 | 0.1 | 99.4 |
| g_moe_dn_q8_0_q8_k1152_r4 | other | 572 | 66.09 | 0.00027 | 0.1 | 115.6 |
| g_ink_sconvt_dyn_kv_prep_store | other | 304 | 50.24 | 0.00021 | 0.1 | 165.2 |
| g_ink_swa_commit | other | 1440 | 46.59 | 0.00019 | 0.0 | 32.4 |
| g_mv_f32_k2304_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 6768 | 45.91 | 0.00019 | 0.0 | 6.8 |
| g_quant_q8 | producers (norm/residual/row-scale/quant/silu) | 7043 | 42.63 | 0.00017 | 0.0 | 6.1 |
| g_ink_sconv1_stat_add_c2304 | other | 12408 | 40.77 | 0.00017 | 0.0 | 3.3 |
| g_ink_attn_combine_l1 | other | 6864 | 40.68 | 0.00017 | 0.0 | 5.9 |
| g_ink_copy_buf_lv | other | 108 | 37.60 | 0.00015 | 0.0 | 348.2 |
| g_ink_concat_rms | other | 13728 | 37.05 | 0.00015 | 0.0 | 2.7 |
| g_ink_sconv1_swa_kv_prep_store | other | 5640 | 36.71 | 0.00015 | 0.0 | 6.5 |
| g_ink_moe_topk | other | 6864 | 35.39 | 0.00015 | 0.0 | 5.2 |
| g_ink_qr_prep | other | 6864 | 34.46 | 0.00014 | 0.0 | 5.0 |
| g_ink_slot_to_buf_lv | other | 72 | 23.21 | 0.00010 | 0.0 | 322.3 |
| g_ink_slot_to_slot_lv | other | 72 | 21.24 | 0.00009 | 0.0 | 295.0 |
| g_ink_attn_combine_l1_merge | other | 6864 | 19.94 | 0.00008 | 0.0 | 2.9 |
| g_embed | embed | 179 | 16.13 | 0.00007 | 0.0 | 90.1 |
| g_moe_combine | other | 6864 | 14.54 | 0.00006 | 0.0 | 2.1 |
| g_mv_q8_0_k2304_pair_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 136 | 13.90 | 0.00006 | 0.0 | 102.2 |
| g_ink_sconv_commit_c2304 | other | 3648 | 12.54 | 0.00005 | 0.0 | 3.4 |
| g_moe_wscale_lv | other | 1584 | 11.86 | 0.00005 | 0.0 | 7.5 |
| g_ink_rms_norm_plane_lv | other | 36 | 9.52 | 0.00004 | 0.0 | 264.4 |
| g_ink_sconv1_dyn_kv_prep_store | other | 1128 | 9.38 | 0.00004 | 0.0 | 8.3 |
| g16_ink_attn_split_listed_swa | other | 1440 | 8.30 | 0.00003 | 0.0 | 5.8 |
| g_mv_q8_0_k3072_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 96 | 7.40 | 0.00003 | 0.0 | 77.1 |
| g_ink_attn_split_swa_span | other | 80 | 6.75 | 0.00003 | 0.0 | 84.4 |
| g_ink_sconv_commit_c1024 | other | 2880 | 6.51 | 0.00003 | 0.0 | 2.3 |
| g_ink_attn_split_span | other | 16 | 5.18 | 0.00002 | 0.0 | 323.9 |
| g_mv_q8_0_k2304_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 208 | 5.02 | 0.00002 | 0.0 | 24.1 |
| g16_ink_attn_combine_listed | other | 1728 | 5.01 | 0.00002 | 0.0 | 2.9 |
| g_ink_sconv1_stat_c2304 | other | 1128 | 3.99 | 0.00002 | 0.0 | 3.5 |
| g_mv_f32_k4608_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 192 | 3.85 | 0.00002 | 0.0 | 20.1 |
| g_prep_q8_0_q4_0 | prep (load-time, once) | 1 | 3.32 | 0.00001 | 0.0 | 3318.0 |
| g_ink_swa_fork_copy_all | other | 179 | 2.82 | 0.00001 | 0.0 | 15.7 |
| g_attention_fallback_list | attention (flash + rope + qgate + split/combine) | 36 | 2.62 | 0.00001 | 0.0 | 72.9 |
| g_ink_copy_slot | other | 1287 | 2.57 | 0.00001 | 0.0 | 2.0 |
| g_mv_f32_k2304_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 96 | 2.02 | 0.00001 | 0.0 | 21.1 |
| g16_ink_attn_split_listed | other | 288 | 1.68 | 0.00001 | 0.0 | 5.8 |
| g_ink_sconv_commit_kv_c1024 | other | 384 | 1.20 | 0.00000 | 0.0 | 3.1 |
| g_ink_sconvt_stat_add_c2304 | other | 176 | 1.17 | 0.00000 | 0.0 | 6.7 |
| g_token_info | bookkeeping (token_info, launch counts) | 179 | 0.74 | 0.00000 | 0.0 | 4.1 |
| g_ink_copy_buf | other | 429 | 0.71 | 0.00000 | 0.0 | 1.7 |
| g_ink_slot_to_buf | other | 286 | 0.63 | 0.00000 | 0.0 | 2.2 |
| g_ink_slot_to_slot | other | 286 | 0.61 | 0.00000 | 0.0 | 2.1 |
| g_ink_rms_norm_plane | other | 143 | 0.55 | 0.00000 | 0.0 | 3.9 |
| g_ink_sconvt_swa_kv_prep_store | other | 80 | 0.50 | 0.00000 | 0.0 | 6.3 |
| g_ink_far_zero | other | 288 | 0.50 | 0.00000 | 0.0 | 1.7 |
| __command_launch_counts_0 | bookkeeping (token_info, launch counts) | 36 | 0.17 | 0.00000 | 0.0 | 4.6 |
