| definition | first line | stride 1024→1104 | %plane_stride split | →%pair_stride | →%kv_gap | page 16384→17664 | pass-through refs | addresser tail |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `g_kv_offset8` | 41 | 1 | 0 | 0 | 0 | 0 | 0 | yes |
| `g_ink_attention_flash2_far` | 1144 | 1 | 1 | 1 | 1 | 1 | 7 | — |
| `g_ink_attention_flash2_ts2` | 1745 | 1 | 1 | 0 | 2 | 0 | 0 | — |
| `g_ink_sconv1_dyn_kv_prep_store` | 42328 | 1 | 1 | 0 | 1 | 0 | 0 | — |
| `g_ink_kv_prep_store` | 44330 | 1 | 1 | 0 | 1 | 0 | 0 | — |
| `g_ink_attn_split` | 44448 | 1 | 1 | 0 | 2 | 0 | 2 | — |
| `g_ink_attn_direct` | 44759 | 1 | 1 | 0 | 1 | 0 | 0 | — |
| `g_ink_attn_split_span` | 44869 | 1 | 1 | 0 | 2 | 0 | 2 | — |
| `g_ink_attn_split_span_q1` | 45348 | 1 | 1 | 1 | 2 | 1 | 2 | — |
| `g_ink_attn_split_span_q2` | 46012 | 1 | 1 | 1 | 2 | 1 | 2 | — |
| `g_ink_attn_split_span_q4` | 47091 | 1 | 1 | 1 | 2 | 1 | 2 | — |
| `g_ink_attention_flash2_partial` | 52925 | 1 | 1 | 0 | 6 | 0 | 0 | — |
| `g16_ink_attn_split_listed` | 55196 | 1 | 1 | 0 | 1 | 0 | 0 | — |
| `g_ink_kv_prep_store_lv` | 107178 | 1 | 1 | 0 | 1 | 0 | 0 | — |
| **total (14 defs)** | | **14** | **13** | **4** | **24** | **4** | **17** | **1** |
