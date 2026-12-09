# the eight both-plane sites in `g_ink_attention_flash2_far`

program `llm.fp4f-final.loom` (sha256 `dc22eaf78f55`), kernel.def lines 1043-1635

## the addresser the sites use

far calls no `@g_kv_offset*` (`calls_g_kv_offset8: 0` in the fp4b patch's site table for this kernel.def); the def spells the addresser inline:

```
pos_bytes    = 1104   (the pair record)     page_bytes   = 17664   (16 x 1,104)
pair_half    = 552   (record / 2)          kv_gap       = 528   (the K half)
k_plane_off  = k_plane * pair_stride      -> (pair*pool)*1,104  (k_plane = 2*layer)
v_plane_off  = k_plane_off + kv_gap       -> the V half of the same record
c256_o = 128   c16_o = 8   c128_o = 64   (the fp8 byte steps inside one plane)
```
## the sites

| line | symbol | address operand | consumer |
|---|---|---|---|

| 1315 | `%lv0_pro` | `%la0_pro` (select of the K and V arms) | `%pr0_8 = vector.load %lv0_pro[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>` |
| 1316 | `%lv1_pro` | `%la1_pro` (select of the K and V arms) | `%pr1_8 = vector.load %lv1_pro[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>` |
| 1443 | `%lv0_nxt` | `%la0_nxt` (select of the K and V arms) | `%nr0_8 = vector.load %lv0_nxt[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>` |
| 1444 | `%lv1_nxt` | `%la1_nxt` (select of the K and V arms) | `%nr1_8 = vector.load %lv1_nxt[%c0] : view<8xf8E4M3> -> vector<8xf8E4M3>` |

`via` (the retype's own derivation of `both`): arith(%ld_base0:arith(%ld_plane_off:select(%k_plane_off:table(g_ink_attention_flash2_far),%v_plane_off:table(g_ink_attention_flash2_far))@1224,%ld_bo0:select(%k_bo0:name(%k_bo0)@1203,%v_bo0:name(%v_bo0)@1221)@1226)@1227)@1313

## the arithmetic

| quantity | bytes |
|---|---:|

| K half (512 payload + 8 e8m0 + 8 pad) | 528 |
| V half (512 payload + 64 e8m0) | 576 |
| record (K + V) | 1104 |
| one `view<8xf8E4M3>` (8 fp8 values = 16 fp4 nibbles) | 8 |
| K plane's own fp8 carrier, at record+0 | 1024 |
|  ... ends 496 B past the K half, inside V's payload | 1024 |
| V plane's own fp8 carrier, at record+528 | 1024 |
|  ... ends 448 B past the RECORD (the next token's K half) | 1552 |
| two fp8 carriers minus the record | 944 |
| far's K arm reaches (max over kv 0..7, l_d4 0..7, +64) | 1024 |
| far's V second load address, record+528+1,104 | 1632 |

**Verdict: ONE VIEW CANNOT CARRY BOTH PLANES** -- the layout needs two views per site; the K/V select moves from the offset to the value.

cross-checked against `work/l1/gen_inputs.kv_addressing`: K 528 B / V 576 B, carriers 1024 / 1024

## the change written to `llm.fp4b3-far2v.loom`

```  %la0k_pro = index.add %ldk_base0, %psel_pro : offset
  %la1k_pro = index.add %la0k_pro, %c128_o : offset
  %la0v_pro = index.add %ldv_base0, %psel_pro : offset
  %la1v_pro = index.add %la0v_pro, %pos_bytes : offset
  %lv0k_pro = buffer.view %arena[%la0k_pro] : buffer -> view<8xi8>
  %lv1k_pro = buffer.view %arena[%la1k_pro] : buffer -> view<8xi8>
  %lv0v_pro = buffer.view %arena[%la0v_pro] : buffer -> view<8xi8>
  %lv1v_pro = buffer.view %arena[%la1v_pro] : buffer -> view<8xi8>
  %pr0k = vector.load %lv0k_pro[%c0] : view<8xi8> -> vector<8 x i8>
  %pr1k = vector.load %lv1k_pro[%c0] : view<8xi8> -> vector<8 x i8>
  %pr0v = vector.load %lv0v_pro[%c0] : view<8xi8> -> vector<8 x i8>
  %pr1v = vector.load %lv1v_pro[%c0] : view<8xi8> -> vector<8 x i8>
  %pr0c = scf.select %is_k, %pr0k, %pr0v : vector<8 x i8>
  %pr1c = scf.select %is_k, %pr1k, %pr1v : vector<8 x i8>
  %pr0_8 = vector.bitcast %pr0c : vector<8 x i8> to vector<8xf8E4M3>
  %pr1_8 = vector.bitcast %pr1c : vector<8 x i8> to vector<8xf8E4M3>
  %pr0 = vector.extf %pr0_8 : vector<8xf8E4M3> to vector<8xf16>
  %pr1 = vector.extf %pr1_8 : vector<8xf8E4M3> to vector<8xf16>```
