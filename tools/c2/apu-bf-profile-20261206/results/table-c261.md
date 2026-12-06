### pf8k: 261144 tokens, device busy 289784.8 ms (1.1097 ms/token), request wall 289002.0 ms

| family | dispatches | ms | ms/token | % of busy |
|---|---|---|---|---|
| other | 132322 | 262597.08 | 1.00556 | 90.6 |
| GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 18432 | 19189.39 | 0.07348 | 6.6 |
| producers (norm/residual/row-scale/quant/silu) | 13511 | 7670.39 | 0.02937 | 2.6 |
| matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 6744 | 165.34 | 0.00063 | 0.1 |
| MTP proposals: block + head copy (q8_0/q4_0) | 83 | 102.23 | 0.00039 | 0.0 |
| matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 3324 | 26.59 | 0.00010 | 0.0 |
| embed | 91 | 25.39 | 0.00010 | 0.0 |
| attention (flash + rope + qgate + split/combine) | 64 | 4.06 | 0.00002 | 0.0 |
| prep (load-time, once) | 1 | 3.29 | 0.00001 | 0.0 |
| bookkeeping (token_info, launch counts) | 155 | 0.73 | 0.00000 | 0.0 |
| verify head (bf16 lm_head) | 83 | 0.30 | 0.00000 | 0.0 |

| kernel | family | dispatches | ms | ms/token | % | avg us |
|---|---|---|---|---|---|---|
| g_ink_attention_flash2_far | other | 512 | 132082.99 | 0.50579 | 45.6 | 257974.6 |
| g_moe_ggu_nvfp4_fused_sc_k2304 | other | 2816 | 33130.97 | 0.12687 | 11.4 | 11765.3 |
| g_moe_gdn_nvfp4_k1152 | other | 2816 | 20108.05 | 0.07700 | 6.9 | 7140.6 |
| g_gemm_q8_0_store_m256 | GEMM q8_0 (every Q8_0 tensor: trunk attn/ssm_out on mixed K-quants, MTP/head copies) | 18432 | 19189.39 | 0.07348 | 6.6 | 1041.1 |
| g_ink_attention_flash2_swa | other | 2560 | 16734.41 | 0.06408 | 5.8 | 6536.9 |
| g_ink_ctrl_apply_pre | other | 6144 | 6441.95 | 0.02467 | 2.2 | 1048.5 |
| g_ink_bf16_proj | other | 5612 | 5955.12 | 0.02280 | 2.1 | 1061.1 |
| g_moe_combine_sorted_lv | other | 3072 | 5083.67 | 0.01947 | 1.8 | 1654.8 |
| g_row_scale_f16_live_lv | producers (norm/residual/row-scale/quant/silu) | 9216 | 4655.51 | 0.01783 | 1.6 | 505.2 |
| g_ink_concat_rms_lv | other | 6144 | 4435.16 | 0.01698 | 1.5 | 721.9 |
| g_moe_route_tr_live | other | 3072 | 4147.60 | 0.01588 | 1.4 | 1350.1 |
| g_ink_sconv_stat_c1024 | other | 5120 | 3988.27 | 0.01527 | 1.4 | 779.0 |
| g_ink_rms_norm_plane_f16_lv | other | 9728 | 3902.94 | 0.01495 | 1.3 | 401.2 |
| g_ink_attention_flash2_ts2 | other | 512 | 3732.49 | 0.01429 | 1.3 | 7290.0 |
| g_ink_mix2 | other | 5434 | 3690.98 | 0.01413 | 1.3 | 679.2 |
| g_ink_sconvt_stat_add_c2304_lv | other | 5632 | 3530.67 | 0.01352 | 1.2 | 626.9 |
| g_moe_ggu_q8_0_fused_k2304 | other | 256 | 3016.24 | 0.01155 | 1.0 | 11782.2 |
| g_row_scale_f16_tiles | producers (norm/residual/row-scale/quant/silu) | 3072 | 2989.15 | 0.01145 | 1.0 | 973.0 |
| g_ink_mix4 | other | 2982 | 2237.55 | 0.00857 | 0.8 | 750.4 |
| g_moe_gdn_q8_0_k1152 | other | 256 | 1882.28 | 0.00721 | 0.6 | 7352.7 |
| g_ink_mix3 | other | 3180 | 1882.27 | 0.00721 | 0.6 | 591.9 |
| g_gemm_f32_store | other | 6144 | 1621.23 | 0.00621 | 0.6 | 263.9 |
| g_ink_qr_prep_lv | other | 3072 | 1156.35 | 0.00443 | 0.4 | 376.4 |
| g_ink_mix5 | other | 996 | 936.68 | 0.00359 | 0.3 | 940.4 |
| g_ink_kv_prep_store_swa_cur_lv | other | 2560 | 622.48 | 0.00238 | 0.2 | 243.2 |
| g_ink_attention_flash2_partial | other | 512 | 389.08 | 0.00149 | 0.1 | 759.9 |
| g_ink_sconv_stat_c2304 | other | 528 | 293.29 | 0.00112 | 0.1 | 555.5 |
| g_ink_moe_gu_nvfp4_w1_k2304_r4 | other | 1064 | 204.45 | 0.00078 | 0.1 | 192.2 |
| g_ink_copy_slot_lv | other | 576 | 199.38 | 0.00076 | 0.1 | 346.1 |
| g_moe_bucket | other | 3072 | 193.46 | 0.00074 | 0.1 | 63.0 |
| g_dfl_tap | other | 348 | 138.46 | 0.00053 | 0.0 | 397.9 |
| g_ink_moe_dn_nvfp4_w1_k1152_r4 | other | 1064 | 120.34 | 0.00046 | 0.0 | 113.1 |
| g_mv_q8_0_k2304_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 5260 | 104.41 | 0.00040 | 0.0 | 19.8 |
| g_head_mv_q8_p40 | MTP proposals: block + head copy (q8_0/q4_0) | 83 | 102.23 | 0.00039 | 0.0 | 1231.7 |
| g_ink_sconvt_dyn_kv_prep_store | other | 528 | 96.85 | 0.00037 | 0.0 | 183.4 |
| g_ink_swa_commit | other | 2560 | 94.38 | 0.00036 | 0.0 | 36.9 |
| g_ink_attn_split | other | 168 | 89.62 | 0.00034 | 0.0 | 533.4 |
| g_ink_copy_buf_lv | other | 192 | 74.09 | 0.00028 | 0.0 | 385.9 |
| g_ink_attention_flash2_partial_swa | other | 2560 | 46.48 | 0.00018 | 0.0 | 18.2 |
| g_ink_slot_to_buf_lv | other | 128 | 45.83 | 0.00018 | 0.0 | 358.0 |
| g_ink_slot_to_slot_lv | other | 128 | 42.27 | 0.00016 | 0.0 | 330.2 |
| g_mv_q8_0_k3072_q8_r1 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 1044 | 35.35 | 0.00014 | 0.0 | 33.9 |
| g_moe_gu_q8_0_fused_q8_k2304_r4 | other | 76 | 28.87 | 0.00011 | 0.0 | 379.8 |
| g_quant_q8 | producers (norm/residual/row-scale/quant/silu) | 1223 | 25.73 | 0.00010 | 0.0 | 21.0 |
| g_embed | embed | 91 | 25.39 | 0.00010 | 0.0 | 279.0 |
| g_moe_wscale_lv | other | 2816 | 23.79 | 0.00009 | 0.0 | 8.4 |
| g_ink_sconv_commit_c2304 | other | 6336 | 22.55 | 0.00009 | 0.0 | 3.6 |
| g_ink_sconv_commit_c1024 | other | 5120 | 20.60 | 0.00008 | 0.0 | 4.0 |
| g_ink_rms_norm_plane_lv | other | 64 | 19.13 | 0.00007 | 0.0 | 299.0 |
| g_ink_ctrl_apply | other | 2184 | 19.07 | 0.00007 | 0.0 | 8.7 |
| g_ink_attn_split_swa | other | 878 | 16.91 | 0.00006 | 0.0 | 19.3 |
| g_moe_dn_q8_0_q8_k1152_r4 | other | 76 | 14.96 | 0.00006 | 0.0 | 196.8 |
| g_ink_rms_norm_q8 | other | 3584 | 13.80 | 0.00005 | 0.0 | 3.8 |
| g_mv_q8_0_k2304_pair_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 136 | 13.64 | 0.00005 | 0.0 | 100.3 |
| g_mv_f32_k4608_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 1992 | 13.51 | 0.00005 | 0.0 | 6.8 |
| g_mv_f32_k2304_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 1044 | 7.34 | 0.00003 | 0.0 | 7.0 |
| g_mv_q8_0_k3072_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 96 | 7.08 | 0.00003 | 0.0 | 73.8 |
| g_ink_attn_split_swa_span | other | 80 | 6.73 | 0.00003 | 0.0 | 84.1 |
| g_ink_sconv1_stat_add_c2304 | other | 1912 | 6.03 | 0.00002 | 0.0 | 3.2 |
| g_ink_concat_rms | other | 2184 | 5.81 | 0.00002 | 0.0 | 2.7 |
| g_ink_moe_topk | other | 1140 | 5.74 | 0.00002 | 0.0 | 5.0 |
| g_ink_sconv1_swa_kv_prep_store | other | 878 | 5.49 | 0.00002 | 0.0 | 6.2 |
| g_ink_qr_prep | other | 1148 | 5.47 | 0.00002 | 0.0 | 4.8 |
| g_ink_attn_split_span | other | 16 | 5.44 | 0.00002 | 0.0 | 339.9 |
| g16_ink_attn_split_listed_swa | other | 2560 | 5.20 | 0.00002 | 0.0 | 2.0 |
| g_mv_q8_0_k2304_t16_q8 | matvecs q8_0 (trunk Q8_0 tensors on mixed K-quants) | 208 | 4.86 | 0.00002 | 0.0 | 23.4 |
| g16_ink_attn_combine_listed | other | 3072 | 4.75 | 0.00002 | 0.0 | 1.5 |
| g_attention_fallback_list | attention (flash + rope + qgate + split/combine) | 64 | 4.06 | 0.00002 | 0.0 | 63.5 |
| g_ink_attn_combine_l1 | other | 1142 | 3.89 | 0.00001 | 0.0 | 3.4 |
| g_mv_f32_k4608_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 192 | 3.76 | 0.00001 | 0.0 | 19.6 |
| g_prep_q8_0_q4_0 | prep (load-time, once) | 1 | 3.29 | 0.00001 | 0.0 | 3292.0 |
| g_ink_attn_combine_l1_merge | other | 1142 | 3.13 | 0.00001 | 0.0 | 2.7 |
| g_moe_combine | other | 1140 | 3.00 | 0.00001 | 0.0 | 2.6 |
| g_ink_sconv_commit_kv_c1024 | other | 608 | 2.04 | 0.00001 | 0.0 | 3.4 |
| g_mv_f32_k2304_t4_r1 | matvecs, other formats (decode/verify; rows beyond the GEMM tiles) | 96 | 1.97 | 0.00001 | 0.0 | 20.6 |
| g_ink_sconv1_dyn_kv_prep_store | other | 168 | 1.34 | 0.00001 | 0.0 | 8.0 |
| g_ink_sconvt_stat_add_c2304 | other | 176 | 1.15 | 0.00000 | 0.0 | 6.5 |
| g16_ink_attn_split_listed | other | 512 | 1.06 | 0.00000 | 0.0 | 2.1 |
| g_ink_far_zero | other | 512 | 0.79 | 0.00000 | 0.0 | 1.5 |
| g_ink_sconv1_stat_c2304 | other | 176 | 0.52 | 0.00000 | 0.0 | 3.0 |
| g_ink_sconvt_swa_kv_prep_store | other | 80 | 0.49 | 0.00000 | 0.0 | 6.1 |
| g_token_info | bookkeeping (token_info, launch counts) | 91 | 0.44 | 0.00000 | 0.0 | 4.8 |
| g_ink_copy_slot | other | 219 | 0.41 | 0.00000 | 0.0 | 1.9 |
| g_head_select | verify head (bf16 lm_head) | 83 | 0.30 | 0.00000 | 0.0 | 3.6 |
| __command_launch_counts_0 | bookkeeping (token_info, launch counts) | 64 | 0.29 | 0.00000 | 0.0 | 4.5 |
| g_ink_swa_fork_copy_all | other | 91 | 0.23 | 0.00000 | 0.0 | 2.5 |
| g_ink_copy_buf | other | 73 | 0.12 | 0.00000 | 0.0 | 1.6 |
| g_ink_slot_to_buf | other | 46 | 0.10 | 0.00000 | 0.0 | 2.2 |
| g_ink_slot_to_slot | other | 46 | 0.10 | 0.00000 | 0.0 | 2.1 |
| g_ink_rms_norm_plane | other | 19 | 0.08 | 0.00000 | 0.0 | 4.2 |
