# conv -- value-path conversions

input  `work/out/llm.fp4f-kv.loom` sha256 `ab16f369644dfd21acf209ffab5febf0693fbd880d90426ca1339018077a01ba`
output `work/out/llm.fp4f-final.loom` sha256 `dc22eaf78f55c354145f5422353a2135e0b067e90e3ad20c36be450e84d85206`

route: vector.bitcast (e2m1 -> e4m3fn exact widening, Lark.NumericFormats)

Lines are line numbers in the output file `work/out/llm.fp4f-final.loom`.

| metric | value |
|---|---|
| carrier_types | 3 |
| conversion_sites | 88 |
| fp8_value_types | 3 |
| loads | 82 |
| stores | 6 |

## conversions

| def | plane | line | op | placement | fp8 type | carrier | cast |
|---|---|---|---|---|---|---|---|
| g16_ink_attn_split_listed | k | 55313 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3` |
| g16_ink_attn_split_listed | v | 55318 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3` |
| g_ink_attention_flash2_partial | k | 53199 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p0_f8e4m3` |
| g_ink_attention_flash2_partial | v | 53201 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p0_f8e4m3` |
| g_ink_attention_flash2_partial | k | 53224 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p1_f8e4m3` |
| g_ink_attention_flash2_partial | v | 53226 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p1_f8e4m3` |
| g_ink_attention_flash2_partial | k | 53250 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p2_f8e4m3` |
| g_ink_attention_flash2_partial | v | 53252 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p2_f8e4m3` |
| g_ink_attention_flash2_partial | k | 53998 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p0_pt_f8e4m3` |
| g_ink_attention_flash2_partial | v | 54000 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p0_pt_f8e4m3` |
| g_ink_attention_flash2_partial | k | 54023 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p1_pt_f8e4m3` |
| g_ink_attention_flash2_partial | v | 54025 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p1_pt_f8e4m3` |
| g_ink_attention_flash2_partial | k | 54049 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p2_pt_f8e4m3` |
| g_ink_attention_flash2_partial | v | 54051 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p2_pt_f8e4m3` |
| g_ink_attention_flash2_ts2 | k | 1964 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p0_f8e4m3` |
| g_ink_attention_flash2_ts2 | v | 1966 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p0_f8e4m3` |
| g_ink_attention_flash2_ts2 | k | 1990 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%kh8_p1_f8e4m3` |
| g_ink_attention_flash2_ts2 | v | 1992 | load | after | `vector<16xf8E4M3>` | `vector<16 x i8>` | `%vh8_p1_f8e4m3` |
| g_ink_attn_direct | k | 44798 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3` |
| g_ink_attn_direct | v | 44803 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3` |
| g_ink_attn_split | k | 44506 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3` |
| g_ink_attn_split | v | 44511 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3` |
| g_ink_attn_split | k | 44546 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3_2` |
| g_ink_attn_split | v | 44551 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3_2` |
| g_ink_attn_split_span | k | 45010 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3` |
| g_ink_attn_split_span | v | 45015 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3` |
| g_ink_attn_split_span | k | 45161 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%kh8_f8e4m3_2` |
| g_ink_attn_split_span | v | 45166 | load | after | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%vh8_f8e4m3_2` |
| g_ink_attn_split_span_q1 | k | 45469 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_r_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45472 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_r_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45523 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45526 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45529 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45532 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45535 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45538 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45541 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q1 | k | 45544 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_7_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45547 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45550 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45553 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45556 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45559 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45562 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45565 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q1 | v | 45568 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_7_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46161 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_r_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46164 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_r_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46245 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46248 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46251 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46254 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46257 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46260 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46263 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q2 | k | 46266 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_7_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46269 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46272 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46275 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46278 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46281 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46284 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46287 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q2 | v | 46290 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_7_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47305 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_r_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47308 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_r_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47449 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47452 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47455 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47458 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47461 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47464 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47467 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q4 | k | 47470 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%kh_nr_7_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47473 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_0_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47476 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_1_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47479 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_2_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47482 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_3_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47485 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_4_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47488 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_5_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47491 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_6_8_f8e4m3` |
| g_ink_attn_split_span_q4 | v | 47494 | load | after | `vector<8xf8E4M3>` | `vector<8 x i8>` | `%vh_nr_7_8_f8e4m3` |
| g_ink_kv_prep_store | k | 44367 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%k8_f8e4m3` |
| g_ink_kv_prep_store | v | 44380 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%v8_f8e4m3` |
| g_ink_kv_prep_store_lv | k | 107301 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%k8_f8e4m3` |
| g_ink_kv_prep_store_lv | v | 107314 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%v8_f8e4m3` |
| g_ink_sconv1_dyn_kv_prep_store | k | 42420 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%k8_f8e4m3` |
| g_ink_sconv1_dyn_kv_prep_store | v | 42490 | store | before | `vector<4xf8E4M3>` | `vector<4 x i8>` | `%v8_f8e4m3` |
