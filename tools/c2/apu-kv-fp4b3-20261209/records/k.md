# k.md

stage `k`

input  `llm.f4e2m1-pair-kv.loom` sha256 `26b5ff49f44029bfe9210170ddc5140ffbc247f5ae92dab936684a87988e799c`
output `llm.fp4f-k.loom` sha256 `c6ea8434f5659f58628454c72904a98aaa1350382f3eb43b3368b8b1693b73a4`

| metric | value |
|---|---|
| both_view_sites | 4 |
| def_headers_in_program | 324 |
| def_names_in_program | 299 |
| defs_addressing_inline | 12 |
| defs_in_program | 324 |
| defs_touched | 12 |
| encoding_symbols_added | 0 |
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
| g16_ink_attn_split_listed | 55228 | %kc | `8x32x4` | k | table(g16_ink_attn_split_listed) | 2 | `view<8x32x4xi8>` |
| g_ink_attention_flash2_partial | 53125 | %k_cache_p0 | `8x128` | k | table(g_ink_attention_flash2_partial) | 4 | `view<8x128xi8>` |
| g_ink_attention_flash2_partial | 53148 | %k_cache_p1 | `8x128` | k | table(g_ink_attention_flash2_partial) | 4 | `view<8x128xi8>` |
| g_ink_attention_flash2_partial | 53172 | %k_cache_p2 | `8x128` | k | table(g_ink_attention_flash2_partial) | 4 | `view<8x128xi8>` |
| g_ink_attention_flash2_partial | 53918 | %k_cache_p0_pt | `8x128` | k | table(g_ink_attention_flash2_partial) | 2 | `view<8x128xi8>` |
| g_ink_attention_flash2_partial | 53941 | %k_cache_p1_pt | `8x128` | k | table(g_ink_attention_flash2_partial) | 2 | `view<8x128xi8>` |
| g_ink_attention_flash2_partial | 53965 | %k_cache_p2_pt | `8x128` | k | table(g_ink_attention_flash2_partial) | 2 | `view<8x128xi8>` |
| g_ink_attention_flash2_ts2 | 1962 | %k_cache_p0 | `8x128` | k | table(g_ink_attention_flash2_ts2) | 2 | `view<8x128xi8>` |
| g_ink_attention_flash2_ts2 | 1986 | %k_cache_p1 | `8x128` | k | table(g_ink_attention_flash2_ts2) | 2 | `view<8x128xi8>` |
| g_ink_attn_direct | 44785 | %kc | `8x32x4` | k | table(g_ink_attn_direct) | 2 | `view<8x32x4xi8>` |
| g_ink_attn_split | 44497 | %kc | `8x32x4` | k | table(g_ink_attn_split) | 4 | `view<8x32x4xi8>` |
| g_ink_attn_split_span | 44995 | %kc | `8x32x4` | k | table(g_ink_attn_split_span) | 4 | `view<8x32x4xi8>` |
| g_ink_attn_split_span_q1 | 45444 | %kpg_far | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q1) | 2 | `view<8x2x8x16x8xi8>` |
| g_ink_attn_split_span_q1 | 45500 | %kpg_nr | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q1) | 9 | `view<8x2x8x16x8xi8>` |
| g_ink_attn_split_span_q2 | 46118 | %kpg_far | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q2) | 2 | `view<8x2x8x16x8xi8>` |
| g_ink_attn_split_span_q2 | 46204 | %kpg_nr | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q2) | 9 | `view<8x2x8x16x8xi8>` |
| g_ink_attn_split_span_q4 | 47244 | %kpg_far | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q4) | 2 | `view<8x2x8x16x8xi8>` |
| g_ink_attn_split_span_q4 | 47390 | %kpg_nr | `8x2x8x16x8` | k | table(g_ink_attn_split_span_q4) | 9 | `view<8x2x8x16x8xi8>` |
| g_ink_kv_prep_store | 44359 | %kc | `8x32x4` | k | table(g_ink_kv_prep_store) | 2 | `view<8x32x4xi8>` |
| g_ink_kv_prep_store_lv | 107213 | %kc | `8x32x4` | k | table(g_ink_kv_prep_store_lv) | 2 | `view<8x32x4xi8>` |
| g_ink_sconv1_dyn_kv_prep_store | 42414 | %kc | `8x32x4` | k | table(g_ink_sconv1_dyn_kv_prep_store) | 2 | `view<8x32x4xi8>` |

## deferred -- one view serves both planes

| def | line | symbol | shape | classified via | text |
|---|---|---|---|---|---|
| g_ink_attention_flash2_far | 1315 | %lv0_pro | `8` | arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1313 | `%lv0_pro = buffer.view %arena[%la0_pro] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1316 | %lv1_pro | `8` | arith(%la0_pro:arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1313,%ld_d1:table(g_ink_attention_flash2_far))@1314 | `%lv1_pro = buffer.view %arena[%la1_pro] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1443 | %lv0_nxt | `8` | arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1441 | `%lv0_nxt = buffer.view %arena[%la0_nxt] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1444 | %lv1_nxt | `8` | arith(%la0_nxt:arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1441,%ld_d1:table(g_ink_attention_flash2_far))@1442 | `%lv1_nxt = buffer.view %arena[%la1_nxt] : buffer -> view<8xf8E4M3>` |
