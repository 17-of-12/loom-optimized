### dec: 400 tokens, device busy 5803.7 ms (14.5092 ms/token), request wall 9463.0 ms

| family | dispatches | ms | ms/token | % of busy |
|---|---|---|---|---|
| other | 275075 | 3627.23 | 9.06807 | 62.5 |
| matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 72460 | 1617.26 | 4.04314 | 27.9 |
| MTP proposals: block + head copy (q8_0/q4_0) | 195 | 240.58 | 0.60146 | 4.1 |
| matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 35008 | 239.73 | 0.59932 | 4.1 |
| producers (norm/residual/row-scale/quant/silu) | 12408 | 56.64 | 0.14161 | 1.0 |
| GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 288 | 14.84 | 0.03709 | 0.3 |
| prep (load-time, once) | 1 | 3.31 | 0.00828 | 0.1 |
| embed | 289 | 1.73 | 0.00432 | 0.0 |
| verify head (bf16 lm_head) | 195 | 1.30 | 0.00325 | 0.0 |
| bookkeeping (token_info, launch counts) | 290 | 1.03 | 0.00258 | 0.0 |
| attention (flash + rope + qgate + split/combine) | 1 | 0.02 | 0.00004 | 0.0 |

| kernel | family | dispatches | ms | ms/token | % | avg us |
|---|---|---|---|---|---|---|
| g_ink_moe_gu_nvfp4_w1_k2304_r4 | other | 11245 | 1357.17 | 3.39293 | 23.4 | 120.7 |
| g_mv_q8_0_k2304_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 60095 | 1197.40 | 2.99349 | 20.6 | 19.9 |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | other | 11245 | 693.24 | 1.73309 | 11.9 | 61.6 |
| g_mv_q8_0_k3072_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 11925 | 394.94 | 0.98734 | 6.8 | 33.1 |
| g_head_mv_q8_p40 | MTP proposals: block + head copy (q8_0/q4_0) | 195 | 240.58 | 0.60146 | 4.1 | 1233.8 |
| g_ink_attn_split_swa | other | 10017 | 218.78 | 0.54694 | 3.8 | 21.8 |
| g_moe_gu_q8_0_fused_q8_k2304_r4 | other | 776 | 174.35 | 0.43587 | 3.0 | 224.7 |
| g_ink_rms_norm_q8 | other | 37790 | 154.94 | 0.38736 | 2.7 | 4.1 |
| g_ink_ctrl_apply | other | 22987 | 154.84 | 0.38710 | 2.7 | 6.7 |
| g_mv_f32_k4608_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 22795 | 150.96 | 0.37740 | 2.6 | 6.6 |
| g_moe_dn_q8_0_q8_k1152_r4 | other | 776 | 86.82 | 0.21704 | 1.5 | 111.9 |
| g_mv_f32_k2304_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 11925 | 82.95 | 0.20738 | 1.4 | 7.0 |
| g_ink_sconv1_stat_add_c2304 | other | 21846 | 64.39 | 0.16098 | 1.1 | 2.9 |
| g_ink_moe_topk | other | 12021 | 61.83 | 0.15457 | 1.1 | 5.1 |
| g_ink_sconv1_swa_kv_prep_store | other | 10017 | 59.80 | 0.14950 | 1.0 | 6.0 |
| g_ink_concat_rms | other | 22987 | 57.63 | 0.14408 | 1.0 | 2.5 |
| g_ink_qr_prep | other | 12115 | 55.88 | 0.13970 | 1.0 | 4.6 |
| g_quant_q8 | producers (norm/residual/row-scale/quant/silu) | 12216 | 55.38 | 0.13846 | 1.0 | 4.5 |
| g_ink_mix4 | other | 8583 | 52.57 | 0.13143 | 0.9 | 6.1 |
| g_ink_bf16_proj | other | 16031 | 50.49 | 0.12621 | 0.9 | 3.1 |
| g_moe_ggu_nvfp4_fused_sc_k2304 | other | 44 | 46.20 | 0.11550 | 0.8 | 1050.0 |
| g_ink_mix2 | other | 15539 | 45.33 | 0.11332 | 0.8 | 2.9 |
| g_ink_mix3 | other | 9264 | 43.36 | 0.10841 | 0.7 | 4.7 |
| g_ink_attn_combine_l1_merge | other | 12022 | 34.07 | 0.08517 | 0.6 | 2.8 |
| g_ink_attn_split | other | 1910 | 33.85 | 0.08464 | 0.6 | 17.7 |
| g_moe_gdn_nvfp4_k1152 | other | 44 | 32.82 | 0.08204 | 0.6 | 745.9 |
| g_ink_attn_combine_l1 | other | 12023 | 22.96 | 0.05739 | 0.4 | 1.9 |
| g_moe_combine | other | 12021 | 19.08 | 0.04770 | 0.3 | 1.6 |
| g_ink_mix5 | other | 2340 | 17.14 | 0.04284 | 0.3 | 7.3 |
| g_ink_sconv1_dyn_kv_prep_store | other | 1910 | 15.27 | 0.03816 | 0.3 | 8.0 |
| g_gemm_q8_0_store | GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 288 | 14.84 | 0.03709 | 0.3 | 51.5 |
| g_mv_q8_0_k2304_pair_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 136 | 13.05 | 0.03263 | 0.2 | 96.0 |
| g_gemm_f32_store | other | 96 | 9.21 | 0.02303 | 0.2 | 96.0 |
| g_ink_attn_split_swa_span | other | 80 | 8.60 | 0.02150 | 0.1 | 107.5 |
| g_moe_ggu_q8_0_fused_k2304 | other | 4 | 8.41 | 0.02103 | 0.1 | 2102.5 |
| g_mv_q8_0_k3072_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 96 | 7.04 | 0.01761 | 0.1 | 73.4 |
| g_ink_attn_split_span | other | 16 | 6.97 | 0.01742 | 0.1 | 435.4 |
| g_ink_sconv1_stat_c2304 | other | 2004 | 6.35 | 0.01588 | 0.1 | 3.2 |
| g_moe_route_tr_live | other | 48 | 5.19 | 0.01298 | 0.1 | 108.1 |
| g_moe_gdn_q8_0_k1152 | other | 4 | 4.99 | 0.01248 | 0.1 | 1248.0 |
| g_mv_q8_0_k2304_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 208 | 4.83 | 0.01208 | 0.1 | 23.2 |
| g_ink_copy_slot | other | 2308 | 3.91 | 0.00978 | 0.1 | 1.7 |
| g_mv_f32_k4608_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 192 | 3.85 | 0.00962 | 0.1 | 20.0 |
| g_prep_q8_0_q4_0 | prep (load-time, once) | 1 | 3.31 | 0.00828 | 0.1 | 3311.0 |
| g_ink_ctrl_apply_pre | other | 96 | 2.43 | 0.00607 | 0.0 | 25.3 |
| g_ink_attention_flash2_partial_swa | other | 40 | 2.18 | 0.00545 | 0.0 | 54.5 |
| g_mv_f32_k2304_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 96 | 1.97 | 0.00492 | 0.0 | 20.5 |
| g_dfl_tap | other | 967 | 1.87 | 0.00468 | 0.0 | 1.9 |
| g_ink_attention_flash2_swa | other | 40 | 1.83 | 0.00457 | 0.0 | 45.7 |
| g_embed | embed | 289 | 1.73 | 0.00432 | 0.0 | 6.0 |
| g_head_select | verify head (bf16 lm_head) | 195 | 1.30 | 0.00325 | 0.0 | 6.7 |
| g_ink_sconvt_stat_add_c2304 | other | 176 | 1.15 | 0.00288 | 0.0 | 6.6 |
| g_ink_copy_buf | other | 769 | 1.03 | 0.00258 | 0.0 | 1.3 |
| g_token_info | bookkeeping (token_info, launch counts) | 289 | 1.03 | 0.00257 | 0.0 | 3.6 |
| g_ink_slot_to_buf | other | 481 | 0.98 | 0.00245 | 0.0 | 2.0 |
| g_moe_combine_sorted_lv | other | 48 | 0.97 | 0.00243 | 0.0 | 20.2 |
| g_ink_slot_to_slot | other | 481 | 0.93 | 0.00231 | 0.0 | 1.9 |
| g_ink_swa_fork_copy_all | other | 289 | 0.92 | 0.00230 | 0.0 | 3.2 |
| g_row_scale_f16_tiles | producers (norm/residual/row-scale/quant/silu) | 48 | 0.86 | 0.00216 | 0.0 | 18.0 |
| g_ink_rms_norm_plane | other | 194 | 0.85 | 0.00212 | 0.0 | 4.4 |
| g_ink_sconv_commit_c2304 | other | 288 | 0.60 | 0.00149 | 0.0 | 2.1 |
| g_ink_sconvt_stat_add_c2304_lv | other | 88 | 0.59 | 0.00148 | 0.0 | 6.7 |
| g_ink_rms_norm_plane_f16_lv | other | 152 | 0.49 | 0.00122 | 0.0 | 3.2 |
| g_ink_sconvt_swa_kv_prep_store | other | 80 | 0.49 | 0.00121 | 0.0 | 6.1 |
| g_ink_attention_flash2_partial | other | 8 | 0.42 | 0.00105 | 0.0 | 52.7 |
| g_row_scale_f16_live_lv | producers (norm/residual/row-scale/quant/silu) | 144 | 0.40 | 0.00099 | 0.0 | 2.8 |
| g_ink_attention_flash2_ts2 | other | 8 | 0.38 | 0.00096 | 0.0 | 48.1 |
| g_ink_concat_rms_lv | other | 96 | 0.34 | 0.00086 | 0.0 | 3.6 |
| g_ink_sconv_stat_c1024 | other | 80 | 0.28 | 0.00070 | 0.0 | 3.5 |
| g_ink_sconv_commit_kv_c1024 | other | 104 | 0.27 | 0.00068 | 0.0 | 2.6 |
| g_ink_swa_commit | other | 40 | 0.27 | 0.00067 | 0.0 | 6.7 |
| g_ink_qr_prep_lv | other | 48 | 0.24 | 0.00059 | 0.0 | 4.9 |
| g_moe_bucket | other | 48 | 0.23 | 0.00057 | 0.0 | 4.7 |
| g_ink_sconvt_dyn_kv_prep_store | other | 24 | 0.20 | 0.00050 | 0.0 | 8.3 |
| g16_ink_attn_split_listed_swa | other | 40 | 0.15 | 0.00037 | 0.0 | 3.7 |
| g_ink_sconv_commit_c1024 | other | 80 | 0.14 | 0.00034 | 0.0 | 1.7 |
| g_ink_sconv_stat_c2304 | other | 24 | 0.13 | 0.00032 | 0.0 | 5.4 |
| g16_ink_attn_combine_listed | other | 48 | 0.12 | 0.00031 | 0.0 | 2.6 |
| g_ink_kv_prep_store_swa_cur_lv | other | 40 | 0.10 | 0.00025 | 0.0 | 2.5 |
| g_moe_wscale_lv | other | 44 | 0.08 | 0.00020 | 0.0 | 1.8 |
| g_ink_attention_flash2_far | other | 8 | 0.04 | 0.00011 | 0.0 | 5.4 |
| g16_ink_attn_split_listed | other | 8 | 0.03 | 0.00007 | 0.0 | 3.7 |
| g_ink_copy_slot_lv | other | 9 | 0.03 | 0.00007 | 0.0 | 3.2 |
| g_attention_fallback_list | attention (flash + rope + qgate + split/combine) | 1 | 0.02 | 0.00004 | 0.0 | 15.8 |
| g_ink_far_zero | other | 8 | 0.01 | 0.00003 | 0.0 | 1.4 |
| g_ink_slot_to_buf_lv | other | 2 | 0.01 | 0.00002 | 0.0 | 4.0 |
| g_ink_slot_to_slot_lv | other | 2 | 0.01 | 0.00002 | 0.0 | 3.5 |
| g_ink_copy_buf_lv | other | 3 | 0.01 | 0.00002 | 0.0 | 2.0 |
| __command_launch_counts_0 | bookkeeping (token_info, launch counts) | 1 | 0.01 | 0.00001 | 0.0 | 5.1 |
| g_ink_rms_norm_plane_lv | other | 1 | 0.00 | 0.00001 | 0.0 | 3.7 |
