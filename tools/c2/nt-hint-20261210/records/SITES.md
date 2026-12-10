# nvfp4 weight-load site table — program `113c95b7adad`

Source: `/home/austinsr/wt/nt/tools/c2/nt-hint-20261210/work/base/llm.loom`. Produced by `work/sites.py`; full data in `records/sites.json`.

## Dispatch (verbatim from the program)

* `%t = @llm.tokens`
* `%single = index.cmp eq, %t, %c1`
* `%gemm = index.cmp uge, %t, %c64`
* `%big = index.cmp uge, %t, %c128`
* `%huge = index.cmp uge, %t, %c256`

t = token-rows in the step; single = t==1, gemm = t>=64 (big = t>=128, huge = t>=256). A 4-row decode step is t=4: it takes neither the single-token path nor the generated gemm path, so it runs the authored *_r4 kernels.

## Parser checks

```
declarations               272
duplicate_names_collapsed  0
by_kind                    {'func.def': 29, 'kernel.def': 164, 'template.decl': 24, 'template.def': 48, 'command.def': 5, 'config.def': 2}
declared_kernels           164
```

## Kernel table

Columns: `sites own` = load ops written in the kernel body; `sites inlined` =
including loads that reach the kernel through inlined `func.def` callees (the
nvfp4 dequant helpers are where the authored kernels' weight loads live);
`B/load op` = static byte width of the widest load the kernel issues per operand;
`weight B per launch` = bytes the kernel reads per instantiation (weight + scale
operands only, summed over its inlined load ops); `t-ranges` and `operands` come
from the kernel's call sites in the command body.

| kernel | target | sites own | sites inlined | B/load op | weight B per launch | t-ranges | operands (example instantiation) |
|---|---|---:|---:|---:|---:|---|---|
| `g16_ink_attn_combine_listed` | - | 10 | 10 | 16 | 0 | t>=64 | - |
| `g16_ink_attn_split_listed` | - | 10 | 12 | 64 | 64 | t>=64 | %q, blk.11.attn_rel_bias.weight, blk.17.attn_rel_bias.weight, blk.5.attn_rel_bias.weight |
| `g16_ink_attn_split_listed_swa` | - | 13 | 21 | 64 | 64 | t>=64 | %header, %q, blk.0.attn_rel_bias.weight, blk.1.attn_rel_bias.weight, blk.2.attn_rel_bias.weight, blk.3.attn_rel_bias.weight |
| `g_attention_fallback_list` | - | 5 | 37 | 4 | 0 | t>=64 | - |
| `g_dfl_tap` | - | 1 | 1 | 128 | 0 | unreachable | %h, %x |
| `g_dsp_add_norm` | - | 3 | 3 | 128 | 128 | unreachable | %x, %y, blk.0.ffn_norm.weight, blk.1.attn_norm.weight, blk.1.ffn_norm.weight, blk.2.attn_norm.weight |
| `g_dsp_attn_combine` | - | 4 | 4 | 16 | 0 | unreachable | - |
| `g_dsp_attn_split_full` | - | 10 | 17 | 16 | 0 | unreachable | %header, %k, %q, %v |
| `g_dsp_attn_split_swa` | - | 10 | 15 | 16 | 0 | unreachable | %header, %k, %q, %v |
| `g_dsp_embed` | - | 4 | 6 | 128 | 384 | unreachable | %anchor_ids, blk.0.attn_norm.weight, mask_embd.weight, token_embd_norm.weight |
| `g_dsp_fuse_norm` | - | 9 | 9 | 128 | 144 | unreachable | blk.0.dflare_norm.weight, blk.1.dflare_norm.weight, blk.2.dflare_norm.weight, dspark_fuse.weight |
| `g_dsp_kv_store_paged` | - | 15 | 17 | 8 | 16 | unreachable | %k, %v, blk.1.attn_k_ctx_norm.weight |
| `g_dsp_kv_store_swa` | - | 15 | 15 | 4 | 16 | unreachable | %k, %v, blk.0.attn_k_ctx_norm.weight, blk.2.attn_k_ctx_norm.weight |
| `g_dsp_markov_joint` | - | 12 | 12 | 4 | 0 | unreachable | %h, joint_proj.weight, markov_w1.weight |
| `g_dsp_markov_out` | - | 4 | 4 | 4 | 0 | unreachable | %h, dspark_hidden_out.weight |
| `g_dsp_markov_state` | - | 4 | 4 | 4 | 0 | unreachable | - |
| `g_dsp_prepare` | - | 7 | 7 | 4 | 0 | unreachable | - |
| `g_dsp_qk_rope` | - | 18 | 18 | 4 | 32 | unreachable | %k, %q, blk.0.attn_k_norm.weight, blk.0.attn_q_norm.weight, blk.1.attn_k_norm.weight, blk.1.attn_q_norm.weight |
| `g_dsp_save_frnn` | - | 13 | 13 | 128 | 144 | unreachable | dspark_fuse.weight, dspark_norm.weight |
| `g_dsp_step_commit` | - | 4 | 4 | 4 | 0 | unreachable | %slots |
| `g_dsp_zero_state` | - | 0 | 0 | 0 | 0 | unreachable | - |
| `g_embed` | - | 2 | 4 | 128 | 128 | unreachable | token_embd_norm.weight |
| `g_gemm_f32_store` | @rdna3 | 13 | 13 | 64 | 0 | unreachable | %w_stage |
| `g_gemm_f32_store_rdna4` | @rdna4 | 5 | 5 | 64 | 0 | unreachable | - |
| `g_gemm_q8_0_store` | @rdna3 | 14 | 14 | 32 | 0 | unreachable | %w_stage |
| `g_gemm_q8_0_store_m128` | @rdna3 | 29 | 29 | 64 | 0 | unreachable | %w_stage |
| `g_gemm_q8_0_store_m128_rdna4` | @rdna4 | 13 | 13 | 64 | 0 | unreachable | - |
| `g_gemm_q8_0_store_m256` | @rdna3 | 30 | 30 | 64 | 0 | unreachable | %w_stage |
| `g_gemm_q8_0_store_m256_rdna4` | @rdna4 | 14 | 14 | 64 | 0 | unreachable | - |
| `g_gemm_q8_0_store_rdna4` | @rdna4 | 6 | 6 | 32 | 0 | unreachable | - |
| `g_gemm_q8_0_swiglu` | @rdna3 | 24 | 24 | 32 | 0 | unreachable | %w2_stage, %w_stage |
| `g_gemm_q8_0_swiglu_m128` | @rdna3 | 29 | 29 | 64 | 0 | unreachable | %w2_stage, %w_stage |
| `g_gemm_q8_0_swiglu_m128_rdna4` | @rdna4 | 13 | 13 | 64 | 0 | unreachable | - |
| `g_gemm_q8_0_swiglu_m256` | @rdna3 | 30 | 30 | 64 | 0 | unreachable | %w_stage, %wsel |
| `g_gemm_q8_0_swiglu_m256_rdna4` | @rdna4 | 14 | 14 | 64 | 0 | unreachable | %wsel |
| `g_gemm_q8_0_swiglu_rdna4` | @rdna4 | 8 | 8 | 32 | 0 | unreachable | - |
| `g_head_mv_q8` | - | 7 | 9 | 32 | 0 | unreachable | - |
| `g_head_mv_q8_p40` | - | 7 | 9 | 32 | 0 | unreachable | %hq1, %hq2, %hq3 |
| `g_head_mv_t16_q8` | - | 130 | 132 | 32 | 0 | unreachable | - |
| `g_head_mv_t16_q8_p40` | - | 130 | 132 | 32 | 0 | unreachable | %hq1, %hq2, %hq3 |
| `g_head_mv_t4_q8` | - | 22 | 24 | 32 | 0 | unreachable | - |
| `g_head_mv_t4_q8_p40` | - | 22 | 24 | 32 | 0 | unreachable | %hq1, %hq2, %hq3 |
| `g_head_mv_t8_q8` | - | 42 | 44 | 32 | 0 | unreachable | - |
| `g_head_mv_t8_q8_p40` | - | 42 | 44 | 32 | 0 | unreachable | %hq1, %hq2, %hq3 |
| `g_head_select` | - | 18 | 18 | 4 | 0 | unreachable | %vlogits, %vpartials |
| `g_ink_add` | - | 2 | 2 | 16 | 0 | t!=1 | %x, %y2 |
| `g_ink_add_lv` | - | 3 | 3 | 16 | 0 | unreachable | - |
| `g_ink_attention_flash2_partial` | @rdna3 | 128 | 140 | 64 | 0 | unreachable | - |
| `g_ink_attention_flash2_partial_rdna4` | @rdna4 | 128 | 140 | 64 | 0 | unreachable | - |
| `g_ink_attention_flash2_partial_swa` | @rdna3 | 141 | 149 | 64 | 0 | unreachable | %header |
| `g_ink_attention_flash2_partial_swa_rdna4` | @rdna4 | 141 | 149 | 64 | 0 | unreachable | %header |
| `g_ink_attention_flash2_swa` | @rdna3 | 71 | 79 | 64 | 0 | unreachable | %header |
| `g_ink_attention_flash2_swa_rdna4` | @rdna4 | 71 | 79 | 64 | 0 | unreachable | %header |
| `g_ink_attention_flash2_ts2` | @rdna3 | 34 | 52 | 64 | 0 | unreachable | - |
| `g_ink_attention_flash2_ts2_rdna4` | @rdna4 | 34 | 52 | 64 | 0 | unreachable | - |
| `g_ink_attn_combine` | - | 7 | 7 | 16 | 0 | unreachable | - |
| `g_ink_attn_combine_l1` | - | 5 | 5 | 16 | 0 | t<64 | - |
| `g_ink_attn_combine_l1_merge` | - | 6 | 6 | 16 | 0 | t<64 | - |
| `g_ink_attn_split` | - | 10 | 12 | 64 | 64 | t<64, t=1 | %q, blk.11.attn_rel_bias.weight, blk.17.attn_rel_bias.weight, blk.5.attn_rel_bias.weight |
| `g_ink_attn_split_span` | - | 16 | 23 | 64 | 256 | t!=1, t<64 | %header, %q, blk.11.attn_rel_bias.weight, blk.17.attn_rel_bias.weight, blk.5.attn_rel_bias.weight |
| `g_ink_attn_split_span_l1` | - | 15 | 22 | 64 | 64 | t!=1, t<64 | %header, %q, blk.11.attn_rel_bias.weight, blk.17.attn_rel_bias.weight, blk.5.attn_rel_bias.weight |
| `g_ink_attn_split_swa` | - | 8 | 16 | 64 | 64 | t<64, t=1 | %header, %q, blk.0.attn_rel_bias.weight, blk.1.attn_rel_bias.weight, blk.2.attn_rel_bias.weight, blk.3.attn_rel_bias.weight |
| `g_ink_attn_split_swa_span` | - | 14 | 22 | 64 | 256 | t!=1, t<64 | %header, %q, blk.0.attn_rel_bias.weight, blk.1.attn_rel_bias.weight, blk.2.attn_rel_bias.weight, blk.3.attn_rel_bias.weight |
| `g_ink_bf16_proj` | - | 3 | 3 | 128 | 0 | unreachable | %h, blk.0.attn_sink_proj.weight, blk.1.attn_sink_proj.weight, blk.2.attn_sink_proj.weight, blk.3.attn_sink_proj.weight, blk.4.attn_sink_proj.weight |
| `g_ink_concat_rms` | - | 4 | 4 | 16 | 0 | t<64 | - |
| `g_ink_concat_rms_lv` | - | 5 | 5 | 16 | 0 | t>=64 | - |
| `g_ink_copy_buf` | - | 1 | 1 | 16 | 0 | t<64 | %h, %x |
| `g_ink_copy_buf_lv` | - | 2 | 2 | 16 | 0 | t>=64 | %h, %x |
| `g_ink_copy_slot` | - | 1 | 1 | 16 | 0 | t<64 | %x |
| `g_ink_copy_slot_lv` | - | 2 | 2 | 16 | 0 | t>=64 | %x |
| `g_ink_ctrl_apply` | - | 8 | 8 | 128 | 512 | t<64 | blk.6.loop_attn_forget.weight, blk.6.loop_attn_gain.weight, blk.6.loop_k_forget.weight, blk.6.loop_k_gain.weight, blk.6.loop_mlp_forget.weight, blk.6.loop_mlp_gain.weight |
| `g_ink_ctrl_apply_pre` | - | 9 | 9 | 128 | 512 | t>=64 | blk.6.loop_attn_forget.weight, blk.6.loop_attn_gain.weight, blk.6.loop_k_forget.weight, blk.6.loop_k_gain.weight, blk.6.loop_mlp_forget.weight, blk.6.loop_mlp_gain.weight |
| `g_ink_kv_prep_store` | - | 5 | 7 | 16 | 0 | t!=1 | %k_conv, %v_conv |
| `g_ink_kv_prep_store_lv` | - | 6 | 8 | 16 | 0 | unreachable | - |
| `g_ink_kv_prep_store_swa_cur` | - | 3 | 3 | 16 | 0 | t>=64 | %k_conv, %v_conv |
| `g_ink_kv_prep_store_swa_cur_lv` | - | 4 | 4 | 16 | 0 | t>=64 | %k_conv, %v_conv |
| `g_ink_kv_prep_store_swa_ring` | - | 5 | 13 | 16 | 0 | t!=1, t<64 | %header, %k_conv, %v_conv |
| `g_ink_mix2` | - | 9 | 9 | 16 | 48 | unreachable | %x, blk.0.ffn_res_query.weight, blk.1.attn_res_query.weight, blk.1.ffn_res_query.weight, blk.2.attn_res_query.weight, blk.2.ffn_res_query.weight |
| `g_ink_mix3` | - | 12 | 12 | 16 | 48 | unreachable | %x, blk.6.ffn_res_query.weight, blk.7.attn_res_query.weight, blk.7.ffn_res_query.weight, blk.8.attn_res_query.weight, blk.8.ffn_res_query.weight |
| `g_ink_mix4` | - | 15 | 15 | 16 | 48 | unreachable | %x, blk.12.ffn_res_query.weight, blk.13.attn_res_query.weight, blk.13.ffn_res_query.weight, blk.14.attn_res_query.weight, blk.14.ffn_res_query.weight |
| `g_ink_mix5` | - | 18 | 18 | 16 | 48 | unreachable | %x, blk.18.ffn_res_query.weight, blk.19.attn_res_query.weight, blk.19.ffn_res_query.weight, blk.20.attn_res_query.weight, blk.20.ffn_res_query.weight |
| `g_ink_moe_dn_nvfp4_w1_k1152_r4` | - | 13 | 13 | 16 | 27 | t<64 | %actq, blk.0.ffn_down_exps.weight, blk.1.ffn_down_exps.weight, blk.2.ffn_down_exps.weight, blk.3.ffn_down_exps.weight, blk.4.ffn_down_exps.weight |
| `g_ink_moe_gu_nvfp4_w1_k2304_r4` | - | 32 | 32 | 16 | 94 | t<64 | %h16q, blk.0.ffn_gate_up_exps.scale, blk.0.ffn_gate_up_exps.weight, blk.1.ffn_gate_up_exps.scale, blk.1.ffn_gate_up_exps.weight, blk.2.ffn_gate_up_exps.scale |
| `g_ink_moe_topk` | - | 3 | 3 | 4 | 8 | t<64 | blk.0.exp_probs_b.bias, blk.0.ffn_down_exps.scale, blk.1.exp_probs_b.bias, blk.1.ffn_down_exps.scale, blk.2.exp_probs_b.bias, blk.2.ffn_down_exps.scale |
| `g_ink_qr_prep` | - | 6 | 6 | 16 | 20 | t<64 | %q, blk.0.attn_q_clip.weight, blk.0.attn_rel_clip.weight, blk.1.attn_q_clip.weight, blk.1.attn_rel_clip.weight, blk.2.attn_q_clip.weight |
| `g_ink_qr_prep_lv` | - | 7 | 7 | 16 | 20 | t>=64 | %q, blk.0.attn_q_clip.weight, blk.0.attn_rel_clip.weight, blk.1.attn_q_clip.weight, blk.1.attn_rel_clip.weight, blk.2.attn_q_clip.weight |
| `g_ink_rms_norm_plane` | - | 3 | 3 | 16 | 16 | t<64 | output_norm.weight |
| `g_ink_rms_norm_plane_f16` | - | 7 | 7 | 16 | 48 | t>=64 | %x, blk.0.attn_norm.weight, blk.0.ffn_norm.weight, blk.1.attn_norm.weight, blk.1.ffn_norm.weight, blk.2.attn_norm.weight |
| `g_ink_rms_norm_plane_f16_lv` | - | 8 | 8 | 16 | 48 | t>=64 | %x, blk.0.attn_norm.weight, blk.0.ffn_norm.weight, blk.1.attn_norm.weight, blk.1.ffn_norm.weight, blk.2.attn_norm.weight |
| `g_ink_rms_norm_plane_lv` | - | 4 | 4 | 16 | 16 | t>=64 | output_norm.weight |
| `g_ink_rms_norm_q8` | - | 3 | 3 | 16 | 16 | t<64 | %x, blk.0.attn_norm.weight, blk.0.ffn_norm.weight, blk.1.attn_norm.weight, blk.1.ffn_norm.weight, blk.2.attn_norm.weight |
| `g_ink_sconv1_dyn_kv_prep_store` | - | 51 | 64 | 16 | 128 | t=1 | %header, %k_raw, %v_raw, blk.11.attn_k_conv.weight, blk.11.attn_v_conv.weight, blk.17.attn_k_conv.weight |
| `g_ink_sconv1_stat_add_c2304` | - | 11 | 19 | 8 | 16 | t=1 | %header, %x, %y, blk.0.ffn_post_conv.weight, blk.1.attn_post_conv.weight, blk.1.ffn_post_conv.weight |
| `g_ink_sconv1_stat_c2304` | - | 10 | 18 | 8 | 16 | t=1 | %header, %y, blk.0.attn_post_conv.weight, blk.12.attn_post_conv.weight, blk.6.attn_post_conv.weight |
| `g_ink_sconv1_swa_kv_prep_store` | - | 43 | 57 | 16 | 128 | t<64, t=1 | %header, %k_raw, %v_raw, blk.0.attn_k_conv.weight, blk.0.attn_v_conv.weight, blk.1.attn_k_conv.weight |
| `g_ink_sconv_commit_c1024` | - | 6 | 14 | 8 | 0 | t>=64 | %header, %k_raw, %v_raw |
| `g_ink_sconv_commit_c2304` | - | 6 | 14 | 8 | 0 | t!=1 | %header, %y |
| `g_ink_sconv_commit_cap_c1024` | - | 8 | 16 | 8 | 0 | t!=1, t<64, t>=64 | %header, %k_raw, %v_raw |
| `g_ink_sconv_commit_cap_c2304` | - | 8 | 16 | 8 | 0 | t!=1 | %header, %y |
| `g_ink_sconv_commit_kv_c1024` | - | 12 | 28 | 8 | 0 | t!=1, t<64 | %header, %v_raw |
| `g_ink_sconv_dyn_c1024` | - | 18 | 26 | 8 | 16 | t!=1 | %header, %k_raw, %v_raw, blk.11.attn_k_conv.weight, blk.11.attn_v_conv.weight, blk.17.attn_k_conv.weight |
| `g_ink_sconv_replay_all` | - | 6 | 14 | 8 | 0 | unreachable | %header |
| `g_ink_sconv_stat_c1024` | - | 14 | 22 | 8 | 16 | t!=1, t<64, t>=64 | %header, %k_raw, %v_raw, blk.0.attn_k_conv.weight, blk.0.attn_v_conv.weight, blk.1.attn_k_conv.weight |
| `g_ink_sconv_stat_c2304` | - | 14 | 22 | 8 | 16 | t!=1 | %header, %y, blk.0.attn_post_conv.weight, blk.12.attn_post_conv.weight, blk.6.attn_post_conv.weight |
| `g_ink_sconvt_dyn_kv_prep_store` | - | 57 | 70 | 16 | 128 | t!=1 | %header, %k_raw, %v_raw, blk.11.attn_k_conv.weight, blk.11.attn_v_conv.weight, blk.17.attn_k_conv.weight |
| `g_ink_sconvt_stat_add_c2304` | - | 16 | 24 | 8 | 16 | t!=1, t<64 | %header, %x, %y, blk.0.ffn_post_conv.weight, blk.1.attn_post_conv.weight, blk.1.ffn_post_conv.weight |
| `g_ink_sconvt_stat_add_c2304_lv` | - | 15 | 23 | 8 | 16 | t!=1, t>=64 | %header, %x, %y, blk.0.ffn_post_conv.weight, blk.1.attn_post_conv.weight, blk.1.ffn_post_conv.weight |
| `g_ink_sconvt_swa_kv_prep_store` | - | 49 | 63 | 16 | 128 | t!=1, t<64 | %header, %k_raw, %v_raw, blk.0.attn_k_conv.weight, blk.0.attn_v_conv.weight, blk.1.attn_k_conv.weight |
| `g_ink_slot_to_buf` | - | 1 | 1 | 16 | 0 | t<64 | - |
| `g_ink_slot_to_buf_lv` | - | 2 | 2 | 16 | 0 | t>=64 | - |
| `g_ink_slot_to_slot` | - | 1 | 1 | 16 | 0 | t<64 | - |
| `g_ink_slot_to_slot_lv` | - | 2 | 2 | 16 | 0 | t>=64 | - |
| `g_ink_swa_commit` | - | 2 | 10 | 8 | 0 | t>=64 | %header |
| `g_ink_swa_fork_copy_all` | - | 5 | 10 | 8 | 0 | unreachable | %header |
| `g_logits_export` | - | 4 | 4 | 4 | 0 | unreachable | - |
| `g_moe_bucket` | - | 5 | 5 | 4 | 0 | t>=64 | - |
| `g_moe_combine` | - | 16 | 16 | 4 | 0 | t<64 | %wts, %ys |
| `g_moe_combine_sorted` | - | 24 | 24 | 4 | 0 | t>=64 | %wts, %ys_sorted |
| `g_moe_combine_sorted_lv` | - | 25 | 25 | 4 | 0 | t>=64 | %wts, %ys_sorted |
| `g_moe_dn_q8_0_q8_k1152_r4` | - | 4 | 7 | 32 | 0 | t<64 | %actq, %y_view |
| `g_moe_gdn_nvfp4_k1152` | @rdna3 | 18 | 18 | 32 | 0 | unreachable | %w_stage |
| `g_moe_gdn_nvfp4_k1152_rdna4` | @rdna4 | 10 | 10 | 32 | 0 | unreachable | - |
| `g_moe_gdn_q8_0_k1152` | @rdna3 | 18 | 18 | 32 | 0 | unreachable | %w_stage |
| `g_moe_gdn_q8_0_k1152_rdna4` | @rdna4 | 10 | 10 | 32 | 0 | unreachable | - |
| `g_moe_ggu_nvfp4_fused_sc_k2304` | @rdna3 | 33 | 33 | 32 | 0 | unreachable | %w2_stage, %w_stage |
| `g_moe_ggu_nvfp4_fused_sc_k2304_rdna4` | @rdna4 | 17 | 17 | 32 | 0 | unreachable | - |
| `g_moe_ggu_q8_0_fused_k2304` | @rdna3 | 32 | 32 | 32 | 0 | unreachable | %w2_stage, %w_stage |
| `g_moe_ggu_q8_0_fused_k2304_rdna4` | @rdna4 | 16 | 16 | 32 | 0 | unreachable | - |
| `g_moe_gu_q8_0_fused_q8_k2304_r4` | - | 5 | 10 | 32 | 0 | t<64 | %h16q, %y_view |
| `g_moe_route_tr_live` | - | 18 | 18 | 128 | 32 | t>=64 | %h, %xs, blk.0.exp_probs_b.bias, blk.0.ffn_gate_inp.weight, blk.1.exp_probs_b.bias, blk.1.ffn_gate_inp.weight |
| `g_moe_wscale` | - | 3 | 3 | 4 | 4 | t>=64 | %wts, blk.0.ffn_down_exps.scale, blk.1.ffn_down_exps.scale, blk.2.ffn_down_exps.scale, blk.3.ffn_down_exps.scale, blk.4.ffn_down_exps.scale |
| `g_moe_wscale_lv` | - | 4 | 4 | 4 | 4 | t>=64 | %wts, blk.0.ffn_down_exps.scale, blk.1.ffn_down_exps.scale, blk.2.ffn_down_exps.scale, blk.3.ffn_down_exps.scale, blk.4.ffn_down_exps.scale |
| `g_mv_f32_k2304_r1` | - | 2 | 4 | 128 | 0 | t<64, t=1 | %h, %view, %y_view |
| `g_mv_f32_k2304_t4_r1` | - | 5 | 7 | 128 | 0 | t!=1, t<64 | %h, %view, %y_view |
| `g_mv_f32_k4608_r1` | - | 2 | 4 | 128 | 0 | t<64, t=1 | %view, %y_view |
| `g_mv_f32_k4608_t4_r1` | - | 5 | 7 | 128 | 0 | t!=1, t<64 | %view, %y_view |
| `g_mv_q8_0_k2304_pair_t16_q8` | - | 34 | 40 | 32 | 0 | t<64 | %h16q, %y_view |
| `g_mv_q8_0_k2304_pair_t8_q8` | - | 18 | 24 | 32 | 0 | t<64 | %h16q, %y_view |
| `g_mv_q8_0_k2304_q8` | - | 3 | 6 | 32 | 0 | t<64, t=1 | %y_view |
| `g_mv_q8_0_k2304_q8_r1` | - | 3 | 6 | 32 | 0 | t<64, t=1 | %h16q, %y_view |
| `g_mv_q8_0_k2304_swiglu_q8` | - | 4 | 9 | 32 | 0 | t<64, t=1 | %h16q, %y_view |
| `g_mv_q8_0_k2304_swiglu_t16_q8` | - | 34 | 39 | 32 | 0 | t!=1, t<64 | %h16q, %y_view |
| `g_mv_q8_0_k2304_swiglu_t4_q8` | - | 10 | 15 | 32 | 0 | t!=1, t<64 | %h16q, %y_view |
| `g_mv_q8_0_k2304_swiglu_t8_q8` | - | 18 | 23 | 32 | 0 | t!=1, t<64 | %h16q, %y_view |
| `g_mv_q8_0_k2304_t16_q8` | - | 33 | 36 | 32 | 0 | t!=1, t<64 | %h16q, %hk16q, %y_view |
| `g_mv_q8_0_k2304_t4_q8` | - | 9 | 12 | 32 | 0 | t!=1, t<64 | %y_view |
| `g_mv_q8_0_k2304_t4_q8_r1` | - | 9 | 12 | 32 | 0 | t!=1, t<64 | %h16q, %y_view |
| `g_mv_q8_0_k2304_t8_q8` | - | 17 | 20 | 32 | 0 | t!=1, t<64 | %h16q, %hk16q, %y_view |
| `g_mv_q8_0_k3072_q8_r1` | - | 3 | 6 | 32 | 0 | t<64, t=1 | %y_view |
| `g_mv_q8_0_k3072_t16_q8` | - | 33 | 36 | 32 | 0 | t!=1, t<64 | %y_view |
| `g_mv_q8_0_k3072_t4_q8_r1` | - | 9 | 12 | 32 | 0 | t!=1, t<64 | %y_view |
| `g_mv_q8_0_k3072_t8_q8` | - | 17 | 20 | 32 | 0 | t!=1, t<64 | %y_view |
| `g_mv_q8_0_k9216_q8_r2` | - | 3 | 6 | 32 | 0 | t<64, t=1 | %y_view |
| `g_mv_q8_0_k9216_t16_q8_r32` | - | 33 | 36 | 32 | 0 | t!=1, t<64 | %y_view |
| `g_mv_q8_0_k9216_t4_q8_r2` | - | 9 | 12 | 32 | 0 | t!=1, t<64 | %y_view |
| `g_mv_q8_0_k9216_t8_q8` | - | 17 | 20 | 32 | 0 | t!=1, t<64 | %y_view |
| `g_prep_q8_0_q4_0` | - | 2 | 2 | 32 | 0 | unreachable | %input |
| `g_quant_q8` | - | 1 | 1 | 128 | 0 | t<64 | %act |
| `g_row_scale_f16` | - | 2 | 2 | 16 | 0 | t>=64 | - |
| `g_row_scale_f16_live_lv` | - | 4 | 4 | 16 | 0 | t>=64 | - |
| `g_row_scale_f16_tiles` | - | 4 | 4 | 16 | 0 | t>=64 | %act_sorted, %tile_info |
| `g_spec_accept` | - | 11 | 11 | 4 | 0 | unreachable | - |
| `g_spec_rows` | - | 5 | 5 | 4 | 0 | unreachable | - |
| `g_token_info` | - | 5 | 5 | 4 | 0 | unreachable | - |

## What the variant must cover


Kernels that carry nvfp4 weight bytes, split by the token-count range in which
the program launches them (bytes = weight+scale bytes per launch x instantiations):

| range | kernels | weight B | share |
|---|---:|---:|---:|
| 1<t<64 / t=1 (decode) | 2 | 10,648 | 100.0% |
| t>=64 (prefill) | 0 | 0 | 0.0% |
| other/unreachable | 4 | 0 | 0.0% |

**Decision:** the NT variant marks every load site in the kernels labelled `yes`
in the nvfp4 column above — the full nvfp4 weight operand set (all instantiations,
decode and prefill paths alike), so no weight load can be left in the cache while
another is marked non-temporal, and the HSACO diff is exactly the cache policy.

Weight-only marking is deliberate: activation/KV/metadata loads keep their
default policy because the K-cache is re-read every step and must stay resident;
marking it would defeat the purpose of the experiment.
