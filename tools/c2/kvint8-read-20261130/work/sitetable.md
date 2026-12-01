| g_ink_attn_split | def L23465 (store-patched) / L23465 (read-patched) |
| g_ink_attn_split.%pos_bytes | L23548 `index.constant 1024` | L23548 `index.constant 1088` + preamble L23549-23552 |
| g_ink_attn_split.offset | L23574 `g_kv_offset8` | L23578 `g_kv_offset8i` (x1) |
| g_ink_attn_split.K-unit-2 | L23583, 23621 (3 lines: view/load/extf) | L23587, 23631 (9 lines each: view/load/sitofp/mul) |
| g_ink_attn_split_span | def L24033 (store-patched) / L24049 (read-patched) |
| g_ink_attn_split_span.%pos_bytes | L24083 `index.constant 1024` | L24099 `index.constant 1088` + preamble L24100-24103 |
| g_ink_attn_split_span.offset | L24183 `g_kv_offset8` | L24203 `g_kv_offset8i` (x1) |
| g_ink_attn_split_span.K-unit-2 | L24195, 24344 (3 lines: view/load/extf) | L24215, 24370 (9 lines each: view/load/sitofp/mul) |
| g_ink_attn_split_span_l1 | def L24487 (store-patched) / L24519 (read-patched) |
| g_ink_attn_split_span_l1.%pos_bytes | L24533 `index.constant 1024` | L24565 `index.constant 1088` + preamble L24566-24569 |
| g_ink_attn_split_span_l1.offset | L24581 `g_kv_offset8` | L24617 `g_kv_offset8i` (x1) |
| g_ink_attn_split_span_l1.K-unit-1 | L24593 (3 lines: view/load/extf) | L24629, 24808 (9 lines each: view/load/sitofp/mul) |
| g_ink_attn_split_span_l1.K-unit-1 | L24742 (3 lines: view/load/extf) | L24808 (9 lines each: view/load/sitofp/mul) |
| g_ink_attn_split_span_l1.4way-loads | L24650-24657 (8 lines) | L24692-24699 |
| g_ink_attn_split_span_l1.4way-extf | L24670-24673 (4 extf lines) | L24712-24739 (28 lines) |
| g16_ink_attn_split_listed | def L31619 (store-patched) / L31843 (read-patched) |
| g16_ink_attn_split_listed.%pos_bytes | L31700 `index.constant 1024` | L31924 `index.constant 1088` + preamble L31925-31928 |
| g16_ink_attn_split_listed.offset | L31711 `g_kv_offset8` | L31939 `g_kv_offset8i` (x1) |
| g16_ink_attn_split_listed.K-unit-1 | L31712 (3 lines: view/load/extf) | L31940 (9 lines each: view/load/sitofp/mul) |
| rdna3) export | def L25155 / L25227 |
| rdna3) export.%pos_bytes | L25279 `index.constant 1024` | L25351 `index.constant 1088` + preamble L25352-25353 |
| rdna3) export.offset | L25407, 25431 | L25481, 25514 (x2) |
| rdna3) export.p0 | view L25409, load L25411, extf L25413 | view L25483, load L25485, extf L25487 (10 lines) |
| rdna3) export.p1 | view L25433, load L25435, extf L25437 | view L25516, load L25518, extf L25520 (10 lines) |
| rdna4) export | def L26198 / L26290 |
| rdna4) export.%pos_bytes | L26333 `index.constant 1024` | L26425 `index.constant 1088` + preamble L26426-26427 |
| rdna4) export.offset | L26461, 26485 | L26555, 26588 (x2) |
| rdna4) export.p0 | view L26463, load L26465, extf L26467 | view L26557, load L26559, extf L26561 (10 lines) |
| rdna4) export.p1 | view L26487, load L26489, extf L26491 | view L26590, load L26592, extf L26594 (10 lines) |
| rdna3) export | def L27212 / L27324 |
| rdna3) export.%pos_bytes | L27352 `index.constant 1024` | L27464 `index.constant 1088` + preamble L27465-27466 |
| rdna3) export.offset | L27505, 27528, 27552, 28265, 28288, 28312 | L27619, 27651, 27684, 28406, 28438, 28471 (x6) |
| rdna3) export.p0 | view L27507, load L27509, extf L27511 | view L27621, load L27623, extf L27625 (10 lines) |
| rdna3) export.p1 | view L27530, load L27532, extf L27534 | view L27653, load L27655, extf L27657 (10 lines) |
| rdna3) export.p2 | view L27554, load L27556, extf L27558 | view L27686, load L27688, extf L27690 (10 lines) |
| rdna3) export.p0_pt | view L28267, load L28269, extf L28271 | view L28408, load L28410, extf L28412 (10 lines) |
| rdna3) export.p1_pt | view L28290, load L28292, extf L28294 | view L28440, load L28442, extf L28444 (10 lines) |
| rdna3) export.p2_pt | view L28314, load L28316, extf L28318 | view L28473, load L28475, extf L28477 (10 lines) |
| rdna4) export | def L29449 / L29617 |
| rdna4) export.%pos_bytes | L29600 `index.constant 1024` | L29768 `index.constant 1088` + preamble L29769-29770 |
| rdna4) export.offset | L29753, 29776, 29800, 30473, 30496, 30520 | L29923, 29955, 29988, 30670, 30702, 30735 (x6) |
| rdna4) export.p0 | view L29755, load L29757, extf L29759 | view L29925, load L29927, extf L29929 (10 lines) |
| rdna4) export.p1 | view L29778, load L29780, extf L29782 | view L29957, load L29959, extf L29961 (10 lines) |
| rdna4) export.p2 | view L29802, load L29804, extf L29806 | view L29990, load L29992, extf L29994 (10 lines) |
| rdna4) export.p0_pt | view L30475, load L30477, extf L30479 | view L30672, load L30674, extf L30676 (10 lines) |
| rdna4) export.p1_pt | view L30498, load L30500, extf L30502 | view L30704, load L30706, extf L30708 (10 lines) |
| rdna4) export.p2_pt | view L30522, load L30524, extf L30526 | view L30737, load L30739, extf L30741 (10 lines) |