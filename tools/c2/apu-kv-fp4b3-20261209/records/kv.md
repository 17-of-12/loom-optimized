# kv.md

stage `kv`

input  `llm.fp4f-k.loom` sha256 `c6ea8434f5659f58628454c72904a98aaa1350382f3eb43b3368b8b1693b73a4`
output `llm.fp4f-kv.loom` sha256 `ab16f369644dfd21acf209ffab5febf0693fbd880d90426ca1339018077a01ba`

| metric | value |
|---|---|
| both_view_sites | 4 |
| def_headers_in_program | 324 |
| def_names_in_program | 299 |
| defs_addressing_inline | 12 |
| defs_in_program | 324 |
| defs_touched | 12 |
| encoding_symbols_added | 0 |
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
| g16_ink_attn_split_listed | 55232 | %vc | `8x32x4` | v | table(g16_ink_attn_split_listed) | 2 | `view<8x32x4xi8>` |
| g_ink_attention_flash2_partial | 53126 | %v_cache_p0 | `8x128` | v | table(g_ink_attention_flash2_partial) | 4 | `view<8x128xi8>` |
| g_ink_attention_flash2_partial | 53149 | %v_cache_p1 | `8x128` | v | table(g_ink_attention_flash2_partial) | 4 | `view<8x128xi8>` |
| g_ink_attention_flash2_partial | 53173 | %v_cache_p2 | `8x128` | v | table(g_ink_attention_flash2_partial) | 4 | `view<8x128xi8>` |
| g_ink_attention_flash2_partial | 53919 | %v_cache_p0_pt | `8x128` | v | table(g_ink_attention_flash2_partial) | 2 | `view<8x128xi8>` |
| g_ink_attention_flash2_partial | 53942 | %v_cache_p1_pt | `8x128` | v | table(g_ink_attention_flash2_partial) | 2 | `view<8x128xi8>` |
| g_ink_attention_flash2_partial | 53966 | %v_cache_p2_pt | `8x128` | v | table(g_ink_attention_flash2_partial) | 2 | `view<8x128xi8>` |
| g_ink_attention_flash2_ts2 | 1963 | %v_cache_p0 | `8x128` | v | table(g_ink_attention_flash2_ts2) | 2 | `view<8x128xi8>` |
| g_ink_attention_flash2_ts2 | 1987 | %v_cache_p1 | `8x128` | v | table(g_ink_attention_flash2_ts2) | 2 | `view<8x128xi8>` |
| g_ink_attn_direct | 44789 | %vc | `8x32x4` | v | table(g_ink_attn_direct) | 2 | `view<8x32x4xi8>` |
| g_ink_attn_split | 44501 | %vc | `8x32x4` | v | table(g_ink_attn_split) | 4 | `view<8x32x4xi8>` |
| g_ink_attn_split_span | 44999 | %vc | `8x32x4` | v | table(g_ink_attn_split_span) | 4 | `view<8x32x4xi8>` |
| g_ink_attn_split_span_q1 | 45445 | %vpg_far | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q1) | 2 | `view<8x2x8x16x8xi8>` |
| g_ink_attn_split_span_q1 | 45501 | %vpg_nr | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q1) | 9 | `view<8x2x8x16x8xi8>` |
| g_ink_attn_split_span_q2 | 46119 | %vpg_far | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q2) | 2 | `view<8x2x8x16x8xi8>` |
| g_ink_attn_split_span_q2 | 46205 | %vpg_nr | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q2) | 9 | `view<8x2x8x16x8xi8>` |
| g_ink_attn_split_span_q4 | 47245 | %vpg_far | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q4) | 2 | `view<8x2x8x16x8xi8>` |
| g_ink_attn_split_span_q4 | 47391 | %vpg_nr | `8x2x8x16x8` | v | table(g_ink_attn_split_span_q4) | 9 | `view<8x2x8x16x8xi8>` |
| g_ink_kv_prep_store | 44371 | %vc | `8x32x4` | v | table(g_ink_kv_prep_store) | 2 | `view<8x32x4xi8>` |
| g_ink_kv_prep_store_lv | 107225 | %vc | `8x32x4` | v | table(g_ink_kv_prep_store_lv) | 2 | `view<8x32x4xi8>` |
| g_ink_sconv1_dyn_kv_prep_store | 42483 | %vc | `8x32x4` | v | table(g_ink_sconv1_dyn_kv_prep_store) | 2 | `view<8x32x4xi8>` |

## deferred -- one view serves both planes

| def | line | symbol | shape | classified via | text |
|---|---|---|---|---|---|
| g_ink_attention_flash2_far | 1315 | %lv0_pro | `8` | arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1313 | `%lv0_pro = buffer.view %arena[%la0_pro] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1316 | %lv1_pro | `8` | arith(%la0_pro:arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1313,%ld_d1:table(g_ink_attention_flash2_far))@1314 | `%lv1_pro = buffer.view %arena[%la1_pro] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1443 | %lv0_nxt | `8` | arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1441 | `%lv0_nxt = buffer.view %arena[%la0_nxt] : buffer -> view<8xf8E4M3>` |
| g_ink_attention_flash2_far | 1444 | %lv1_nxt | `8` | arith(%la0_nxt:arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1441,%ld_d1:table(g_ink_attention_flash2_far))@1442 | `%lv1_nxt = buffer.view %arena[%la1_nxt] : buffer -> view<8xf8E4M3>` |
