# kv7.md

stage `kv`

input  `k7.loom` sha256 `cbcb9c228933a3b1d4527d4848d9c68551decab0a953fe4e3fab97f8272fabca`
output `kv7.loom` sha256 `057d540b5aeb23714a8365030cd43bd6e01915454aea3a2152760d9f87b371e1`

| metric | value |
|---|---|
| both_view_sites | 4 |
| def_headers_in_program | 324 |
| def_names_in_program | 299 |
| defs_in_program | 324 |
| defs_touched | 12 |
| encoding_symbols_added | 36 |
| fp8_view_sites | 25 |
| k_view_sites | 0 |
| lines_changed | 67 |
| retyped_this_stage | 21 |
| unclassified_sites | 0 |
| v_view_sites | 21 |
| value_conversions_recorded | 44 |
| value_types_distinct | 3 |

## retyped view sites

| def | line | symbol | shape | plane | classified via | lines | new view type |
|---|---|---|---|---|---|---|---|
| g16_ink_attn_split_listed | 55298 | %vc | `8x32x4` | v | table(g16_ink_attn_split_listed) | 2 | `view<8x32x4 x i8, %g16_ink_attn_split_listed_f4v_storage>` |
| g_ink_attention_flash2_partial | 53186 | %v_cache_p0 | `8x128` | v | table(g_ink_attention_flash2_partial) | 4 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4v_storage>` |
| g_ink_attention_flash2_partial | 53209 | %v_cache_p1 | `8x128` | v | table(g_ink_attention_flash2_partial) | 4 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4v_storage>` |
| g_ink_attention_flash2_partial | 53233 | %v_cache_p2 | `8x128` | v | table(g_ink_attention_flash2_partial) | 4 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4v_storage>` |
| g_ink_attention_flash2_partial | 53979 | %v_cache_p0_pt | `8x128` | v | table(g_ink_attention_flash2_partial) | 2 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4v_storage>` |
| g_ink_attention_flash2_partial | 54002 | %v_cache_p1_pt | `8x128` | v | table(g_ink_attention_flash2_partial) | 2 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4v_storage>` |
| g_ink_attention_flash2_partial | 54026 | %v_cache_p2_pt | `8x128` | v | table(g_ink_attention_flash2_partial) | 2 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4v_storage>` |
| g_ink_attention_flash2_ts2 | 1969 | %v_cache_p0 | `8x128` | v | table(g_ink_attention_flash2_ts2) | 2 | `view<8x128 x i8, %g_ink_attention_flash2_ts2_f4v_storage>` |
| g_ink_attention_flash2_ts2 | 1993 | %v_cache_p1 | `8x128` | v | table(g_ink_attention_flash2_ts2) | 2 | `view<8x128 x i8, %g_ink_attention_flash2_ts2_f4v_storage>` |
| g_ink_attn_direct | 44819 | %vc | `8x32x4` | v | table(g_ink_attn_direct) | 2 | `view<8x32x4 x i8, %g_ink_attn_direct_f4v_storage>` |
| g_ink_attn_split | 44525 | %vc | `8x32x4` | v | table(g_ink_attn_split) | 4 | `view<8x32x4 x i8, %g_ink_attn_split_f4v_storage>` |
| g_ink_attn_split_span | 45035 | %vc | `8x32x4` | v | table(g_ink_attn_split_span) | 4 | `view<8x32x4 x i8, %g_ink_attn_split_span_f4v_storage>` |
| g_ink_attn_split_span_q1 | 45487 | %vpg_far | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q1) | 2 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q1_f4v_storage>` |
| g_ink_attn_split_span_q1 | 45543 | %vpg_nr | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q1) | 9 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q1_f4v_storage>` |
| g_ink_attn_split_span_q2 | 46167 | %vpg_far | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q2) | 2 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q2_f4v_storage>` |
| g_ink_attn_split_span_q2 | 46253 | %vpg_nr | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q2) | 9 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q2_f4v_storage>` |
| g_ink_attn_split_span_q4 | 47299 | %vpg_far | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q4) | 2 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q4_f4v_storage>` |
| g_ink_attn_split_span_q4 | 47445 | %vpg_nr | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q4) | 9 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q4_f4v_storage>` |
| g_ink_kv_prep_store | 44389 | %vc | `8x32x4` | v | table(g_ink_kv_prep_store) | 2 | `view<8x32x4 x i8, %g_ink_kv_prep_store_f4v_storage>` |
| g_ink_kv_prep_store_lv | 107297 | %vc | `8x32x4` | v | table(g_ink_kv_prep_store_lv) | 2 | `view<8x32x4 x i8, %g_ink_kv_prep_store_lv_f4v_storage>` |
| g_ink_sconv1_dyn_kv_prep_store | 42495 | %vc | `8x32x4` | v | table(g_ink_sconv1_dyn_kv_prep_store) | 2 | `view<8x32x4 x i8, %g_ink_sconv1_dyn_kv_prep_store_f4v_storage>` |

## deferred -- one view serves both planes

| def | line | symbol | shape | classified via | text |
|---|---|---|---|---|---|
| g_ink_attention_flash2_far | 1315 | %lv0_pro | `8` | arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1313 | `%lv0_pro = buffer.view %arena[%la0_pro] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1316 | %lv1_pro | `8` | arith(%la0_pro:arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1313,%ld_d1:table(g_ink_attention_flash2_far))@1314 | `%lv1_pro = buffer.view %arena[%la1_pro] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1443 | %lv0_nxt | `8` | arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1441 | `%lv0_nxt = buffer.view %arena[%la0_nxt] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1444 | %lv1_nxt | `8` | arith(%la0_nxt:arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1441,%ld_d1:table(g_ink_attention_flash2_far))@1442 | `%lv1_nxt = buffer.view %arena[%la1_nxt] : buffer -> view<8xf8E4M3>` |
