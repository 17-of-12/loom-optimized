### dec: 400 tokens, device busy 5580.2 ms (13.9504 ms/token), request wall 9478.0 ms

| family | dispatches | ms | ms/token | % of busy |
|---|---|---|---|---|
| other | 268201 | 3471.30 | 8.67825 | 62.2 |
| matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 70742 | 1569.27 | 3.92318 | 28.1 |
| MTP proposals: block + head copy (q8_0/q4_0) | 190 | 234.50 | 0.58624 | 4.2 |
| matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 34146 | 228.75 | 0.57189 | 4.1 |
| producers (norm/residual/row-scale/quant/silu) | 12107 | 53.97 | 0.13491 | 1.0 |
| GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 288 | 14.99 | 0.03747 | 0.3 |
| prep (load-time, once) | 1 | 3.32 | 0.00830 | 0.1 |
| embed | 282 | 1.77 | 0.00442 | 0.0 |
| verify head (bf16 lm_head) | 190 | 1.20 | 0.00299 | 0.0 |
| bookkeeping (token_info, launch counts) | 283 | 1.04 | 0.00259 | 0.0 |
| attention (flash + rope + qgate + split/combine) | 1 | 0.08 | 0.00019 | 0.0 |

| kernel | family | dispatches | ms | ms/token | % | avg us |
|---|---|---|---|---|---|---|
| g_ink_moe_gu_nvfp4_w1_k2304_r4 | other | 10969 | 1287.39 | 3.21849 | 23.1 | 117.4 |
| g_mv_q8_0_k2304_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 58845 | 1170.41 | 2.92604 | 21.0 | 19.9 |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | other | 10969 | 651.31 | 1.62826 | 11.7 | 59.4 |
| g_mv_q8_0_k3072_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 11677 | 386.00 | 0.96499 | 6.9 | 33.1 |
| g_head_mv_q8_p40 | MTP proposals: block + head copy (q8_0/q4_0) | 190 | 234.50 | 0.58624 | 4.2 | 1234.2 |
| g_ink_attn_split_swa | other | 9808 | 212.61 | 0.53152 | 3.8 | 21.7 |
| g_moe_gu_q8_0_fused_q8_k2304_r4 | other | 756 | 164.56 | 0.41140 | 2.9 | 217.7 |
| g_ink_ctrl_apply | other | 22421 | 148.78 | 0.37195 | 2.7 | 6.6 |
| g_mv_f32_k4608_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 22325 | 148.13 | 0.37032 | 2.7 | 6.6 |
| g_ink_rms_norm_q8 | other | 36860 | 147.01 | 0.36752 | 2.6 | 4.0 |
| g_moe_dn_q8_0_q8_k1152_r4 | other | 756 | 81.06 | 0.20265 | 1.5 | 107.2 |
| g_mv_f32_k2304_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 11677 | 77.74 | 0.19436 | 1.4 | 6.7 |
| g_ink_sconv1_stat_add_c2304 | other | 21392 | 66.28 | 0.16570 | 1.2 | 3.1 |
| g_ink_sconv1_swa_kv_prep_store | other | 9808 | 61.04 | 0.15261 | 1.1 | 6.2 |
| g_ink_moe_topk | other | 11725 | 59.96 | 0.14989 | 1.1 | 5.1 |
| g_ink_qr_prep | other | 11817 | 56.62 | 0.14156 | 1.0 | 4.8 |
| g_ink_concat_rms | other | 22421 | 56.09 | 0.14024 | 1.0 | 2.5 |
| g_quant_q8 | producers (norm/residual/row-scale/quant/silu) | 11915 | 52.69 | 0.13172 | 0.9 | 4.4 |
| g_ink_bf16_proj | other | 15637 | 52.07 | 0.13017 | 0.9 | 3.3 |
| g_ink_mix4 | other | 8375 | 51.91 | 0.12976 | 0.9 | 6.2 |
| g_moe_ggu_nvfp4_fused_sc_k2304 | other | 44 | 45.94 | 0.11485 | 0.8 | 1044.1 |
| g_ink_mix3 | other | 9036 | 45.21 | 0.11302 | 0.8 | 5.0 |
| g_ink_mix2 | other | 15159 | 43.97 | 0.10992 | 0.8 | 2.9 |
| g_ink_attn_split | other | 1870 | 33.81 | 0.08452 | 0.6 | 18.1 |
| g_moe_gdn_nvfp4_k1152 | other | 44 | 32.65 | 0.08161 | 0.6 | 741.9 |
| g_ink_attn_combine_l1_merge | other | 11725 | 30.73 | 0.07682 | 0.6 | 2.6 |
| g_ink_attn_combine_l1 | other | 11726 | 26.37 | 0.06593 | 0.5 | 2.2 |
| g_moe_combine | other | 11725 | 17.24 | 0.04310 | 0.3 | 1.5 |
| g_ink_mix5 | other | 2280 | 15.41 | 0.03851 | 0.3 | 6.8 |
| g_ink_sconv1_dyn_kv_prep_store | other | 1870 | 15.23 | 0.03808 | 0.3 | 8.1 |
| g_gemm_q8_0_store | GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 288 | 14.99 | 0.03747 | 0.3 | 52.0 |
| g_gemm_f32_store | other | 96 | 9.27 | 0.02317 | 0.2 | 96.5 |
| g_moe_ggu_q8_0_fused_k2304 | other | 4 | 8.60 | 0.02151 | 0.2 | 2151.0 |
| g_mv_q8_0_k2304_pair_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 68 | 6.84 | 0.01709 | 0.1 | 100.5 |
| g_ink_sconv1_stat_c2304 | other | 1962 | 6.33 | 0.01583 | 0.1 | 3.2 |
| g_ink_attn_split_swa_span | other | 40 | 5.45 | 0.01362 | 0.1 | 136.2 |
| g_moe_gdn_q8_0_k1152 | other | 4 | 5.17 | 0.01292 | 0.1 | 1292.5 |
| g_moe_route_tr_live | other | 48 | 4.93 | 0.01234 | 0.1 | 102.8 |
| g_ink_attn_split_span | other | 8 | 4.09 | 0.01023 | 0.1 | 511.5 |
| g_ink_copy_slot | other | 2251 | 4.02 | 0.01005 | 0.1 | 1.8 |
| g_mv_q8_0_k3072_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 48 | 3.57 | 0.00891 | 0.1 | 74.3 |
| g_prep_q8_0_q4_0 | prep (load-time, once) | 1 | 3.32 | 0.00830 | 0.1 | 3319.0 |
| g_ink_ctrl_apply_pre | other | 96 | 2.63 | 0.00658 | 0.0 | 27.4 |
| g_mv_q8_0_k2304_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 104 | 2.46 | 0.00615 | 0.0 | 23.7 |
| g_ink_attention_flash2_partial_swa | other | 40 | 2.17 | 0.00543 | 0.0 | 54.4 |
| g_dfl_tap | other | 943 | 1.90 | 0.00475 | 0.0 | 2.0 |
| g_mv_f32_k4608_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 96 | 1.88 | 0.00471 | 0.0 | 19.6 |
| g_ink_attention_flash2_swa | other | 40 | 1.84 | 0.00460 | 0.0 | 46.0 |
| g_embed | embed | 282 | 1.77 | 0.00442 | 0.0 | 6.3 |
| g_ink_copy_buf | other | 750 | 1.20 | 0.00299 | 0.0 | 1.6 |
| g_head_select | verify head (bf16 lm_head) | 190 | 1.20 | 0.00299 | 0.0 | 6.3 |
| g_token_info | bookkeeping (token_info, launch counts) | 282 | 1.03 | 0.00258 | 0.0 | 3.7 |
| g_mv_f32_k2304_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 48 | 1.00 | 0.00250 | 0.0 | 20.8 |
| g_moe_combine_sorted_lv | other | 48 | 0.99 | 0.00247 | 0.0 | 20.6 |
| g_ink_slot_to_slot | other | 469 | 0.98 | 0.00245 | 0.0 | 2.1 |
| g_ink_slot_to_buf | other | 469 | 0.98 | 0.00245 | 0.0 | 2.1 |
| g_ink_swa_fork_copy_all | other | 282 | 0.89 | 0.00221 | 0.0 | 3.1 |
| g_row_scale_f16_tiles | producers (norm/residual/row-scale/quant/silu) | 48 | 0.84 | 0.00209 | 0.0 | 17.4 |
| g_ink_sconvt_stat_add_c2304 | other | 88 | 0.78 | 0.00195 | 0.0 | 8.9 |
| g_ink_rms_norm_plane | other | 189 | 0.74 | 0.00186 | 0.0 | 3.9 |
| g_ink_sconvt_stat_add_c2304_lv | other | 88 | 0.58 | 0.00145 | 0.0 | 6.6 |
| g_ink_rms_norm_plane_f16_lv | other | 152 | 0.48 | 0.00120 | 0.0 | 3.2 |
| g_row_scale_f16_live_lv | producers (norm/residual/row-scale/quant/silu) | 144 | 0.44 | 0.00110 | 0.0 | 3.1 |
| g_ink_attention_flash2_partial | other | 8 | 0.43 | 0.00107 | 0.0 | 53.5 |
| g_ink_sconv_commit_c2304 | other | 192 | 0.39 | 0.00098 | 0.0 | 2.0 |
| g_ink_attention_flash2_ts2 | other | 8 | 0.38 | 0.00096 | 0.0 | 47.8 |
| g_ink_concat_rms_lv | other | 96 | 0.34 | 0.00084 | 0.0 | 3.5 |
| g_ink_qr_prep_lv | other | 48 | 0.31 | 0.00079 | 0.0 | 6.5 |
| g_ink_sconv_stat_c1024 | other | 80 | 0.30 | 0.00074 | 0.0 | 3.7 |
| g_ink_swa_commit | other | 40 | 0.27 | 0.00068 | 0.0 | 6.8 |
| g_ink_sconvt_swa_kv_prep_store | other | 40 | 0.25 | 0.00064 | 0.0 | 6.4 |
| g_moe_bucket | other | 48 | 0.24 | 0.00059 | 0.0 | 4.9 |
| g_ink_sconv_commit_c1024 | other | 80 | 0.15 | 0.00037 | 0.0 | 1.9 |
| g16_ink_attn_split_listed_swa | other | 40 | 0.15 | 0.00037 | 0.0 | 3.7 |
| g_ink_sconv_commit_kv_c1024 | other | 56 | 0.15 | 0.00036 | 0.0 | 2.6 |
| g_ink_sconvt_dyn_kv_prep_store | other | 16 | 0.14 | 0.00034 | 0.0 | 8.5 |
| g16_ink_attn_combine_listed | other | 48 | 0.12 | 0.00031 | 0.0 | 2.6 |
| g_ink_sconv_stat_c2304 | other | 16 | 0.10 | 0.00024 | 0.0 | 6.1 |
| g_ink_kv_prep_store_swa_cur_lv | other | 40 | 0.09 | 0.00024 | 0.0 | 2.4 |
| g_moe_wscale_lv | other | 44 | 0.09 | 0.00023 | 0.0 | 2.1 |
| g_attention_fallback_list | attention (flash + rope + qgate + split/combine) | 1 | 0.08 | 0.00019 | 0.0 | 77.0 |
| g_ink_attention_flash2_far | other | 8 | 0.04 | 0.00011 | 0.0 | 5.3 |
| g16_ink_attn_split_listed | other | 8 | 0.03 | 0.00008 | 0.0 | 3.8 |
| g_ink_copy_slot_lv | other | 9 | 0.03 | 0.00007 | 0.0 | 3.3 |
| g_ink_far_zero | other | 8 | 0.01 | 0.00003 | 0.0 | 1.5 |
| g_ink_copy_buf_lv | other | 3 | 0.01 | 0.00003 | 0.0 | 3.8 |
| g_ink_slot_to_buf_lv | other | 2 | 0.01 | 0.00002 | 0.0 | 4.0 |
| g_ink_slot_to_slot_lv | other | 2 | 0.01 | 0.00002 | 0.0 | 3.7 |
| __command_launch_counts_0 | bookkeeping (token_info, launch counts) | 1 | 0.01 | 0.00001 | 0.0 | 5.0 |
| g_ink_rms_norm_plane_lv | other | 1 | 0.00 | 0.00001 | 0.0 | 3.6 |
