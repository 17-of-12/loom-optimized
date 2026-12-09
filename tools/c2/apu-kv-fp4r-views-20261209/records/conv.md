# conv -- value-path conversions

input  `work/out/llm.fp4r-kv.loom` sha256 `5a40e44ed6fc55bbc9e919c5c1240fffe93089a3941a0d7c12b871f1b587fc86`
output `work/out/llm.fp4r-final.loom` sha256 `ecd90ff41cb6bf6de596e4c9cdf00cb0389b8bef8e818966ff6cc048b222d2cc`

route: vector.bitcast (e2m1 -> e4m3fn exact widening, Lark.NumericFormats)

Lines are line numbers in the output file `work/out/llm.fp4r-final.loom`.

| metric | value |
|---|---|
| carrier_types | 3 |
| conversion_sites | 94 |
| fp8_value_types | 3 |
| loads | 88 |
| stores | 6 |

## conversions

| def | plane | line | op | placement | fp8 type | carrier | cast |
|---|---|---|---|---|---|---|---|
| g16_ink_attn_split_listed | k | 55385 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3` |
| g16_ink_attn_split_listed | v | 55390 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3` |
| g_ink_attention_flash2_partial | k | 53259 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p0_f8e4m3` |
| g_ink_attention_flash2_partial | k | 53284 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p1_f8e4m3` |
| g_ink_attention_flash2_partial | k | 53310 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p2_f8e4m3` |
| g_ink_attention_flash2_partial | k | 54058 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p0_pt_f8e4m3` |
| g_ink_attention_flash2_partial | k | 54058 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p0_pt_f8e4m3_2` |
| g_ink_attention_flash2_partial | k | 54085 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p1_pt_f8e4m3` |
| g_ink_attention_flash2_partial | k | 54085 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p1_pt_f8e4m3_2` |
| g_ink_attention_flash2_partial | k | 54113 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p2_pt_f8e4m3` |
| g_ink_attention_flash2_partial | k | 54113 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p2_pt_f8e4m3_2` |
| g_ink_attention_flash2_partial | v | 53261 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p0_f8e4m3` |
| g_ink_attention_flash2_partial | v | 53286 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p1_f8e4m3` |
| g_ink_attention_flash2_partial | v | 53312 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p2_f8e4m3` |
| g_ink_attention_flash2_partial | v | 54061 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p0_pt_f8e4m3` |
| g_ink_attention_flash2_partial | v | 54061 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p0_pt_f8e4m3_2` |
| g_ink_attention_flash2_partial | v | 54088 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p1_pt_f8e4m3` |
| g_ink_attention_flash2_partial | v | 54088 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p1_pt_f8e4m3_2` |
| g_ink_attention_flash2_partial | v | 54116 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p2_pt_f8e4m3` |
| g_ink_attention_flash2_partial | v | 54116 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p2_pt_f8e4m3_2` |
| g_ink_attention_flash2_ts2 | k | 1970 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p0_f8e4m3` |
| g_ink_attention_flash2_ts2 | v | 1972 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p0_f8e4m3` |
| g_ink_attention_flash2_ts2 | k | 1996 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p1_f8e4m3` |
| g_ink_attention_flash2_ts2 | v | 1998 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p1_f8e4m3` |
| g_ink_attn_direct | k | 44828 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3` |
| g_ink_attn_direct | v | 44833 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3` |
| g_ink_attn_split | k | 44530 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3` |
| g_ink_attn_split | k | 44570 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3_2` |
| g_ink_attn_split | v | 44535 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3` |
| g_ink_attn_split | v | 44575 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3_2` |
| g_ink_attn_split_span | k | 45046 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3` |
| g_ink_attn_split_span | k | 45197 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3_2` |
| g_ink_attn_split_span | v | 45051 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3` |
| g_ink_attn_split_span | v | 45202 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3_2` |
| g_ink_attn_split_span_q1 | k | 45511 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_r_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45565 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45568 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45571 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45574 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45577 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45580 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45583 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45586 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_7_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45514 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_r_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45589 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45592 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45595 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45598 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45601 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45604 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45607 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45610 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_7_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46209 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_r_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46293 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46296 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46299 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46302 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46305 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46308 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46311 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46314 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_7_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46212 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_r_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46317 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46320 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46323 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46326 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46329 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46332 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46335 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46338 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_7_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47359 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_r_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47503 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47506 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47509 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47512 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47515 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47518 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47521 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47524 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_7_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47362 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_r_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47527 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47530 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47533 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47536 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47539 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47542 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47545 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47548 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_7_8_f8e4m3` |
| g_ink_kv_prep_store | k | 44385 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%k8_f8e4m3` |
| g_ink_kv_prep_store | v | 44398 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%v8_f8e4m3` |
| g_ink_kv_prep_store_lv | k | 107379 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%k8_f8e4m3` |
| g_ink_kv_prep_store_lv | v | 107392 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%v8_f8e4m3` |
| g_ink_sconv1_dyn_kv_prep_store | k | 42432 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%k8_f8e4m3` |
| g_ink_sconv1_dyn_kv_prep_store | v | 42502 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%v8_f8e4m3` |
