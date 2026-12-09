# k7.md

stage `k`

input  `llm.f4e2m1-pair-kv.loom` sha256 `26b5ff49f44029bfe9210170ddc5140ffbc247f5ae92dab936684a87988e799c`
output `k7.loom` sha256 `cbcb9c228933a3b1d4527d4848d9c68551decab0a953fe4e3fab97f8272fabca`

| metric | value |
|---|---|
| both_view_sites | 4 |
| def_headers_in_program | 324 |
| def_names_in_program | 299 |
| defs_in_program | 324 |
| defs_touched | 12 |
| encoding_symbols_added | 36 |
| fp8_view_sites | 46 |
| k_view_sites | 21 |
| lines_changed | 67 |
| retyped_this_stage | 21 |
| unclassified_sites | 0 |
| v_view_sites | 21 |
| value_conversions_recorded | 44 |
| value_types_distinct | 3 |

## retyped view sites

| def | line | symbol | shape | plane | classified via | lines | new view type |
|---|---|---|---|---|---|---|---|
| g16_ink_attn_split_listed | 55261 | %kc | `8x32x4` | k | table(g16_ink_attn_split_listed) | 2 | `view<8x32x4 x i8, %g16_ink_attn_split_listed_f4k_storage>` |
| g_ink_attention_flash2_partial | 53155 | %k_cache_p0 | `8x128` | k | table(g_ink_attention_flash2_partial) | 4 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4k_storage>` |
| g_ink_attention_flash2_partial | 53178 | %k_cache_p1 | `8x128` | k | table(g_ink_attention_flash2_partial) | 4 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4k_storage>` |
| g_ink_attention_flash2_partial | 53202 | %k_cache_p2 | `8x128` | k | table(g_ink_attention_flash2_partial) | 4 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4k_storage>` |
| g_ink_attention_flash2_partial | 53948 | %k_cache_p0_pt | `8x128` | k | table(g_ink_attention_flash2_partial) | 2 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4k_storage>` |
| g_ink_attention_flash2_partial | 53971 | %k_cache_p1_pt | `8x128` | k | table(g_ink_attention_flash2_partial) | 2 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4k_storage>` |
| g_ink_attention_flash2_partial | 53995 | %k_cache_p2_pt | `8x128` | k | table(g_ink_attention_flash2_partial) | 2 | `view<8x128 x i8, %g_ink_attention_flash2_partial_f4k_storage>` |
| g_ink_attention_flash2_ts2 | 1965 | %k_cache_p0 | `8x128` | k | table(g_ink_attention_flash2_ts2) | 2 | `view<8x128 x i8, %g_ink_attention_flash2_ts2_f4k_storage>` |
| g_ink_attention_flash2_ts2 | 1989 | %k_cache_p1 | `8x128` | k | table(g_ink_attention_flash2_ts2) | 2 | `view<8x128 x i8, %g_ink_attention_flash2_ts2_f4k_storage>` |
| g_ink_attn_direct | 44800 | %kc | `8x32x4` | k | table(g_ink_attn_direct) | 2 | `view<8x32x4 x i8, %g_ink_attn_direct_f4k_storage>` |
| g_ink_attn_split | 44509 | %kc | `8x32x4` | k | table(g_ink_attn_split) | 4 | `view<8x32x4 x i8, %g_ink_attn_split_f4k_storage>` |
| g_ink_attn_split_span | 45013 | %kc | `8x32x4` | k | table(g_ink_attn_split_span) | 4 | `view<8x32x4 x i8, %g_ink_attn_split_span_f4k_storage>` |
| g_ink_attn_split_span_q1 | 45465 | %kpg_far | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q1) | 2 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q1_f4k_storage>` |
| g_ink_attn_split_span_q1 | 45521 | %kpg_nr | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q1) | 9 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q1_f4k_storage>` |
| g_ink_attn_split_span_q2 | 46142 | %kpg_far | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q2) | 2 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q2_f4k_storage>` |
| g_ink_attn_split_span_q2 | 46228 | %kpg_nr | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q2) | 9 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q2_f4k_storage>` |
| g_ink_attn_split_span_q4 | 47271 | %kpg_far | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q4) | 2 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q4_f4k_storage>` |
| g_ink_attn_split_span_q4 | 47417 | %kpg_nr | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q4) | 9 | `view<8x2x8x16x8 x i8, %g_ink_attn_split_span_q4_f4k_storage>` |
| g_ink_kv_prep_store | 44368 | %kc | `8x32x4` | k | table(g_ink_kv_prep_store) | 2 | `view<8x32x4 x i8, %g_ink_kv_prep_store_f4k_storage>` |
| g_ink_kv_prep_store_lv | 107249 | %kc | `8x32x4` | k | table(g_ink_kv_prep_store_lv) | 2 | `view<8x32x4 x i8, %g_ink_kv_prep_store_lv_f4k_storage>` |
| g_ink_sconv1_dyn_kv_prep_store | 42420 | %kc | `8x32x4` | k | table(g_ink_sconv1_dyn_kv_prep_store) | 2 | `view<8x32x4 x i8, %g_ink_sconv1_dyn_kv_prep_store_f4k_storage>` |

## deferred -- one view serves both planes

| def | line | symbol | shape | classified via | text |
|---|---|---|---|---|---|
| g_ink_attention_flash2_far | 1315 | %lv0_pro | `8` | arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1313 | `%lv0_pro = buffer.view %arena[%la0_pro] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1316 | %lv1_pro | `8` | arith(%la0_pro:arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1313,%ld_d1:table(g_ink_attention_flash2_far))@1314 | `%lv1_pro = buffer.view %arena[%la1_pro] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1443 | %lv0_nxt | `8` | arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1441 | `%lv0_nxt = buffer.view %arena[%la0_nxt] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1444 | %lv1_nxt | `8` | arith(%la0_nxt:arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1441,%ld_d1:table(g_ink_attention_flash2_far))@1442 | `%lv1_nxt = buffer.view %arena[%la1_nxt] : buffer -> view<8xf8E4M3>` |
