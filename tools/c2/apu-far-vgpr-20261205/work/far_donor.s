
/home/user/projects/loom-optimized/tools/c2/apu-far-port-20261205/work/compile-f/ref.g_ink_attention_flash2_far.hsaco:	file format elf64-amdgpu

Disassembly of section .text:

0000000000001000 <g_ink_attention_flash2_far>:
	s_load_b256 s[8:15], s[0:1], 0x10                          // 000000001000: F40C0200 F8000010
	s_mov_b32 s4, 0                                            // 000000001008: BE840080
	s_cmp_eq_i32 s4, s4                                        // 00000000100C: BF000404
	s_mov_b32 s5, 1                                            // 000000001010: BE850081
	s_mov_b32 s6, 0                                            // 000000001014: BE860080
	s_mov_b32 s7, 1                                            // 000000001018: BE870081
	s_load_b64 s[16:17], s[0:1], null                          // 00000000101C: F4040400 F8000000
	s_mov_b32 s18, 16                                          // 000000001024: BE920090
	s_waitcnt lgkmcnt(0)                                       // 000000001028: BF89FC07
	s_load_b32 s19, s[12:13], null                             // 00000000102C: F40004C6 F8000000
	s_load_b32 s20, s[0:1], 0xc                                // 000000001034: F4000500 F800000C
	s_load_b64 s[22:23], s[0:1], 0x50                          // 00000000103C: F4040580 F8000050
	s_load_b256 s[24:31], s[0:1], 0x30                         // 000000001044: F40C0600 F8000030
	s_cselect_b32 s0, s7, s6                                   // 00000000104C: 98000607
	s_mov_b32 s1, 8                                            // 000000001050: BE810088
	s_mov_b32 s21, 0x400                                       // 000000001054: BE9500FF 00000400
	s_mov_b32 s32, 0x420                                       // 00000000105C: BEA000FF 00000420
	s_waitcnt lgkmcnt(0)                                       // 000000001064: BF89FC07
	s_cmp_lt_u32 s2, s19                                       // 000000001068: BF0A1302
	s_delay_alu instid0(SALU_CYCLE_1)                          // 00000000106C: BF870009
	s_cselect_b32 s5, s5, s4                                   // 000000001070: 98050405
	s_lshl_b32 s2, s2, 2                                       // 000000001074: 84028202
	s_load_b32 s19, s[12:13], s2 offset:0x4                    // 000000001078: F40004C6 04000004
	s_cmp_lg_i32 s5, 0                                         // 000000001080: BF018005
	s_waitcnt lgkmcnt(0)                                       // 000000001084: BF89FC07
	v_mov_b32_e32 v1, s19                                      // 000000001088: 7E020213
	v_mov_b32_e32 v2, v0                                       // 00000000108C: 7E040300
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000001090: BF870092
	v_readlane_b32 s2, v1, 0                                   // 000000001094: D7600002 00010101
	s_cselect_b32 s2, s2, s4                                   // 00000000109C: 98020402
	s_lshl_b32 s12, s2, 4                                      // 0000000010A0: 840C8402
	s_load_b32 s13, s[10:11], s12                              // 0000000010A4: F4000345 18000000
	s_lshl_b32 s12, s2, 4                                      // 0000000010AC: 840C8402
	s_load_b32 s19, s[10:11], s12 offset:0x4                   // 0000000010B0: F40004C5 18000004
	s_waitcnt lgkmcnt(0)                                       // 0000000010B8: BF89FC07
	v_mov_b32_e32 v0, s13                                      // 0000000010BC: 7E00020D
	s_delay_alu instid0(VALU_DEP_1) | instskip(SKIP_1) | instid1(VALU_DEP_1)// 0000000010C0: BF8700A1
	v_readlane_b32 s12, v0, 0                                  // 0000000010C4: D760000C 00010100
	v_mov_b32_e32 v0, s19                                      // 0000000010CC: 7E000213
	v_readlane_b32 s13, v0, 0                                  // 0000000010D0: D760000D 00010100
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000010D8: BF870001
	s_lshr_b32 s19, s13, 4                                     // 0000000010DC: 8513840D
	s_and_b32 s33, s19, 7                                      // 0000000010E0: 8B218713
	s_and_b32 s19, s19, 1                                      // 0000000010E4: 8B138113
	s_cmp_eq_i32 s33, s4                                       // 0000000010E8: BF000421
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000010EC: BF870009
	s_cselect_b32 s34, s7, s6                                  // 0000000010F0: 98220607
	s_cmp_eq_i32 s19, s4                                       // 0000000010F4: BF000413
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000010F8: BF870009
	s_cselect_b32 s19, s7, s6                                  // 0000000010FC: 98130607
	s_lshl_b32 s35, s2, 4                                      // 000000001100: 84238402
	s_cmp_ge_u32 s2, s18                                       // 000000001104: BF091202
	s_load_b32 s36, s[10:11], s35                              // 000000001108: F4000905 46000000
	s_cselect_b32 s37, s18, s4                                 // 000000001110: 98250412
	s_sub_u32 s37, s2, s37                                     // 000000001114: 80A52502
	s_cmp_lt_u32 s37, s16                                      // 000000001118: BF0A1025
	s_load_b32 s38, s[10:11], s35 offset:0x4                   // 00000000111C: F4000985 46000004
	s_cselect_b32 s35, s7, s6                                  // 000000001124: 98230607
	s_cmp_lg_i32 s35, 0                                        // 000000001128: BF018023
	s_delay_alu instid0(SALU_CYCLE_1)                          // 00000000112C: BF870009
	s_cselect_b32 s37, s37, s2                                 // 000000001130: 98250225
	s_lshl_b32 s39, s37, 4                                     // 000000001134: 84278425
	s_load_b32 s40, s[10:11], s39                              // 000000001138: F4000A05 4E000000
	s_load_b32 s41, s[10:11], s39 offset:0x4                   // 000000001140: F4000A45 4E000004
	s_waitcnt lgkmcnt(0)                                       // 000000001148: BF89FC07
	s_mov_b32 s39, s4                                          // 00000000114C: BEA70004
	s_mov_b32 s42, s0                                          // 000000001150: BEAA0000
	s_cmp_lt_i32 s39, s18                                      // 000000001154: BF041227
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001158: BF870009
	s_cbranch_scc0 48                                          // 00000000115C: BFA10030 <g_ink_attention_flash2_far+0x220>
	s_add_u32 s43, s37, s39                                    // 000000001160: 802B2725
	s_cmp_lt_u32 s43, s16                                      // 000000001164: BF0A102B
	s_mov_b32 s44, s10                                         // 000000001168: BEAC000A
	v_mov_b32_e32 v0, 0                                        // 00000000116C: 7E000280
	s_cselect_b32 s45, s43, s37                                // 000000001170: 982D252B
	s_lshl_b32 s45, s45, 4                                     // 000000001174: 842D842D
	s_add_u32 s46, s44, s45                                    // 000000001178: 802E2D2C
	s_mov_b32 s48, s11                                         // 00000000117C: BEB0000B
	s_addc_u32 s47, s48, 0                                     // 000000001180: 822F8030
	s_add_u32 s50, s44, s45                                    // 000000001184: 80322D2C
	s_addc_u32 s51, s48, 0                                     // 000000001188: 82338030
	s_add_u32 s44, s44, s45                                    // 00000000118C: 802C2D2C
	global_load_b32 v1, v0, s[46:47]                           // 000000001190: DC520000 012E0000
	global_load_b32 v3, v0, s[50:51] offset:4                  // 000000001198: DC520004 03320000
	s_addc_u32 s45, s48, 0                                     // 0000000011A0: 822D8030
	global_load_b32 v0, v0, s[44:45] offset:8                  // 0000000011A4: DC520008 002C0000
	s_add_u32 s44, s41, s39                                    // 0000000011AC: 802C2729
	s_mov_b64 s[46:47], exec                                   // 0000000011B0: BEAE017E
	s_waitcnt vmcnt(2)                                         // 0000000011B4: BF890BF7
	.long 0xd4420030                                           // 0000000011B8: D4420030
	v_cndmask_b32_e32 v0, v1, v40, vcc_lo                      // 0000000011BC: 02005101
	s_waitcnt vmcnt(1)                                         // 0000000011C0: BF8907F7
	.long 0xd442002c                                           // 0000000011C4: D442002C
	v_cndmask_b32_e32 v0, v3, v44, vcc_lo                      // 0000000011C8: 02005903
	s_waitcnt vmcnt(0)                                         // 0000000011CC: BF8903F7
	.long 0xd4450032                                           // 0000000011D0: D4450032
	v_cndmask_b32_e32 v0, v0, v128, vcc_lo                     // 0000000011D4: 02010100
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_3)      // 0000000011D8: BF870182
	s_and_b64 s[44:45], s[48:49], s[44:45]                     // 0000000011DC: 8BAC2C30
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000011E0: BF870001
	s_and_b64 s[44:45], s[44:45], s[50:51]                     // 0000000011E4: 8BAC322C
	s_cmp_lt_u32 s43, s16                                      // 0000000011E8: BF0A102B
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000011EC: BF870009
	s_cselect_b32 s44, s44, s6                                 // 0000000011F0: 982C062C
	s_cmp_lt_u32 s43, s16                                      // 0000000011F4: BF0A102B
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000011F8: BF870009
	s_cselect_b32 s43, s45, s6                                 // 0000000011FC: 982B062D
	s_cmp_lg_i32 s42, 0                                        // 000000001200: BF01802A
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001204: BF870009
	s_cselect_b32 s42, s44, s6                                 // 000000001208: 982A062C
	s_cselect_b32 s43, s43, s6                                 // 00000000120C: 982B062B
	s_add_u32 s39, s39, 1                                      // 000000001210: 80278127
	s_and_b64 s[42:43], s[42:43], s[46:47]                     // 000000001214: 8BAA2E2A
	s_cselect_b32 s42, s7, s6                                  // 000000001218: 982A0607
	s_branch 65485                                             // 00000000121C: BFA0FFCD <g_ink_attention_flash2_far+0x154>
	s_mov_b32 s37, -16                                         // 000000001220: BEA500D0
	s_add_u32 s37, s38, s37                                    // 000000001224: 80252526
	s_cmp_eq_i32 s40, s36                                      // 000000001228: BF002428
	s_delay_alu instid0(SALU_CYCLE_1)                          // 00000000122C: BF870009
	s_cselect_b32 s36, s7, s6                                  // 000000001230: 98240607
	s_cmp_eq_i32 s41, s37                                      // 000000001234: BF002529
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001238: BF870009
	s_cselect_b32 s37, s7, s6                                  // 00000000123C: 98250607
	s_and_b32 s35, s42, s35                                    // 000000001240: 8B23232A
	s_cmp_lg_i32 s35, 0                                        // 000000001244: BF018023
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001248: BF870009
	s_cselect_b32 s35, s7, s6                                  // 00000000124C: 98230607
	s_and_b32 s35, s35, s36                                    // 000000001250: 8B232423
	s_cmp_lg_i32 s35, 0                                        // 000000001254: BF018023
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001258: BF870009
	s_cselect_b32 s35, s7, s6                                  // 00000000125C: 98230607
	s_and_b32 s35, s35, s37                                    // 000000001260: 8B232523
	s_cmp_lg_i32 s35, 0                                        // 000000001264: BF018023
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001268: BF870009
	s_cselect_b32 s35, s7, s6                                  // 00000000126C: 98230607
	s_xor_b32 s35, s35, s0                                     // 000000001270: 8D230023
	s_cmp_lg_i32 s35, 0                                        // 000000001274: BF018023
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001278: BF870009
	s_cselect_b32 s35, s7, s6                                  // 00000000127C: 98230607
	s_and_b32 s19, s35, s19                                    // 000000001280: 8B131323
	s_cmp_lg_i32 s19, 0                                        // 000000001284: BF018013
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001288: BF870009
	s_cselect_b32 s19, s7, s6                                  // 00000000128C: 98130607
	s_or_b32 s19, s34, s19                                     // 000000001290: 8C131322
	s_cmp_lg_i32 s19, 0                                        // 000000001294: BF018013
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001298: BF870009
	s_cselect_b32 s19, s7, s6                                  // 00000000129C: 98130607
	s_cmp_ge_u32 s13, s32                                      // 0000000012A0: BF09200D
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000012A4: BF870009
	s_cselect_b32 s32, s7, s6                                  // 0000000012A8: 98200607
	s_and_b32 s5, s5, s19                                      // 0000000012AC: 8B051305
	s_cmp_lg_i32 s5, 0                                         // 0000000012B0: BF018005
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000012B4: BF870009
	s_cselect_b32 s5, s7, s6                                   // 0000000012B8: 98050607
	s_and_b32 s5, s5, s32                                      // 0000000012BC: 8B052005
	s_cmp_lg_i32 s5, 0                                         // 0000000012C0: BF018005
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000012C4: BF870009
	s_cbranch_scc0 2596                                        // 0000000012C8: BFA10A24 <g_ink_attention_flash2_far+0x2b5c>
	s_sub_u32 s5, s13, s21                                     // 0000000012CC: 8085150D
	s_lshr_b32 s5, s5, 5                                       // 0000000012D0: 85058505
	s_sub_u32 s13, s5, 1                                       // 0000000012D4: 808D8105
	s_lshl_b32 s19, s5, 5                                      // 0000000012D8: 84138505
	s_sub_u32 s1, s1, s33                                      // 0000000012DC: 80812101
	v_lshrrev_b32_e32 v0, 5, v2                                // 0000000012E0: 32000485
	v_and_b32_e32 v1, 31, v2                                   // 0000000012E4: 3602049F
	v_mov_b32_e32 v3, s2                                       // 0000000012E8: 7E060202
	s_mov_b64 s[32:33], exec                                   // 0000000012EC: BEA0017E
	s_delay_alu instid0(VALU_DEP_3) | instskip(NEXT) | instid1(VALU_DEP_3)// 0000000012F0: BF870193
	.long 0xd72d0000                                           // 0000000012F4: D72D0000
	v_cndmask_b32_e32 v0, v0, v255, vcc_lo                     // 0000000012F8: 0201FF00
	.long 0x55555556                                           // 0000000012FC: 55555556
	v_lshrrev_b32_e32 v1, 4, v1                                // 000000001300: 32020284
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 000000001304: BF870112
	.long 0xd4490022                                           // 000000001308: D4490022
	v_cndmask_b32_e32 v0, v0, v1, vcc_lo                       // 00000000130C: 02000300
	.long 0xd4450024                                           // 000000001310: D4450024
	v_cndmask_b32_e32 v0, v1, v128, vcc_lo                     // 000000001314: 02010101
	s_delay_alu instid0(VALU_DEP_2)                            // 000000001318: BF870002
	s_and_b64 s[32:33], s[34:35], s[32:33]                     // 00000000131C: 8BA02022
	s_cselect_b32 s1, s7, s6                                   // 000000001320: 98010607
	s_waitcnt lgkmcnt(0)                                       // 000000001324: BF89FC07
	s_mov_b32 s2, s1                                           // 000000001328: BE820001
	v_mov_b32_e32 v0, v3                                       // 00000000132C: 7E000303
	s_mov_b32 s1, s4                                           // 000000001330: BE810004
	v_lshrrev_b32_e32 v1, 5, v2                                // 000000001334: 32020485
	s_mov_b64 s[32:33], exec                                   // 000000001338: BEA0017E
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 00000000133C: BF870091
	.long 0xd72d0001                                           // 000000001340: D72D0001
	v_cndmask_b32_e32 v0, v1, v255, vcc_lo                     // 000000001344: 0201FF01
	.long 0x55555556                                           // 000000001348: 55555556
	.long 0xd4410022                                           // 00000000134C: D4410022
	v_cndmask_b32_e32 v1, s1, v1, vcc_lo                       // 000000001350: 02020201
	s_delay_alu instid0(VALU_DEP_1)                            // 000000001354: BF870001
	s_and_b64 s[32:33], s[34:35], s[32:33]                     // 000000001358: 8BA02022
	s_cbranch_scc0 84                                          // 00000000135C: BFA10054 <g_ink_attention_flash2_far+0x4b0>
	v_add_nc_u32_e32 v1, 16, v0                                // 000000001360: 4A020090
	v_lshlrev_b32_e32 v4, 4, v0                                // 000000001364: 30080084
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_1)// 000000001368: BF8700C2
	.long 0xd4490020                                           // 00000000136C: D4490020
	v_cndmask_b32_e32 v0, v1, v16, vcc_lo                      // 000000001370: 02002101
	global_load_b32 v5, v4, s[10:11]                           // 000000001374: DC520000 050A0004
	global_load_b32 v4, v4, s[10:11] offset:4                  // 00000000137C: DC520004 040A0004
	v_cndmask_b32_e64 v0, v0, v1, s32                          // 000000001384: D5010000 00820300
	v_lshlrev_b32_e32 v6, 4, v0                                // 00000000138C: 300C0084
	global_load_b32 v7, v6, s[10:11]                           // 000000001390: DC520000 070A0006
	global_load_b32 v6, v6, s[10:11] offset:4                  // 000000001398: DC520004 060A0006
	s_waitcnt vmcnt(0)                                         // 0000000013A0: BF8903F7
	s_mov_b32 s21, s4                                          // 0000000013A4: BE950004
	s_mov_b32 s34, s0                                          // 0000000013A8: BEA20000
	s_cmp_lt_i32 s21, s18                                      // 0000000013AC: BF041215
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000013B0: BF870009
	s_cbranch_scc0 38                                          // 0000000013B4: BFA10026 <g_ink_attention_flash2_far+0x450>
	v_add_nc_u32_e32 v8, s21, v0                               // 0000000013B8: 4A100015
	v_add_nc_u32_e32 v9, s21, v6                               // 0000000013BC: 4A120C15
	s_mov_b64 s[38:39], exec                                   // 0000000013C0: BEA6017E
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000013C4: BF870092
	.long 0xd4490028                                           // 0000000013C8: D4490028
	v_cndmask_b32_e32 v0, v8, v16, vcc_lo                      // 0000000013CC: 02002108
	v_cndmask_b32_e64 v8, v0, v8, s40                          // 0000000013D0: D5010008 00A21100
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000013D8: BF870001
	v_lshlrev_b32_e32 v8, 4, v8                                // 0000000013DC: 30101084
	global_load_b32 v10, v8, s[10:11]                          // 0000000013E0: DC520000 0A0A0008
	global_load_b32 v11, v8, s[10:11] offset:4                 // 0000000013E8: DC520004 0B0A0008
	global_load_b32 v8, v8, s[10:11] offset:8                  // 0000000013F0: DC520008 080A0008
	s_waitcnt vmcnt(2)                                         // 0000000013F8: BF890BF7
	.long 0xd442002a                                           // 0000000013FC: D442002A
	v_cndmask_b32_e32 v1, v10, v7, vcc_lo                      // 000000001400: 02020F0A
	s_waitcnt vmcnt(1)                                         // 000000001404: BF8907F7
	.long 0xd442002c                                           // 000000001408: D442002C
	v_cndmask_b32_e32 v1, v11, v9, vcc_lo                      // 00000000140C: 0202130B
	s_waitcnt vmcnt(0)                                         // 000000001410: BF8903F7
	.long 0xd445002e                                           // 000000001414: D445002E
	v_cndmask_b32_e32 v0, v8, v128, vcc_lo                     // 000000001418: 02010108
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_3)      // 00000000141C: BF870182
	s_and_b64 s[42:43], s[42:43], s[44:45]                     // 000000001420: 8BAA2C2A
	s_delay_alu instid0(VALU_DEP_1)                            // 000000001424: BF870001
	s_and_b64 s[42:43], s[42:43], s[46:47]                     // 000000001428: 8BAA2E2A
	s_and_b64 s[40:41], s[42:43], s[40:41]                     // 00000000142C: 8BA8282A
	s_cmp_lg_i32 s34, 0                                        // 000000001430: BF018022
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001434: BF870009
	s_cselect_b32 s34, s40, s6                                 // 000000001438: 98220628
	s_cselect_b32 s35, s41, s6                                 // 00000000143C: 98230629
	s_add_u32 s21, s21, 1                                      // 000000001440: 80158115
	s_and_b64 s[34:35], s[34:35], s[38:39]                     // 000000001444: 8BA22622
	s_cselect_b32 s34, s7, s6                                  // 000000001448: 98220607
	s_branch 65495                                             // 00000000144C: BFA0FFD7 <g_ink_attention_flash2_far+0x3ac>
	v_add_nc_u32_e32 v0, 16, v4                                // 000000001450: 4A000890
	.long 0xd4420026                                           // 000000001454: D4420026
	v_cndmask_b32_e32 v1, v7, v5, vcc_lo                       // 000000001458: 02020B07
	s_cmp_lg_i32 s34, 0                                        // 00000000145C: BF018022
	s_mov_b64 s[34:35], exec                                   // 000000001460: BEA2017E
	s_cselect_b32 s40, s32, s6                                 // 000000001464: 98280620
	s_delay_alu instid0(VALU_DEP_2)                            // 000000001468: BF870002
	.long 0xd442002a                                           // 00000000146C: D442002A
	v_cndmask_b32_e32 v1, v6, v0, vcc_lo                       // 000000001470: 02020106
	s_cselect_b32 s41, s33, s6                                 // 000000001474: 98290621
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000001478: BF870092
	s_and_b64 s[38:39], s[40:41], s[38:39]                     // 00000000147C: 8BA62628
	s_and_b64 s[38:39], s[38:39], s[42:43]                     // 000000001480: 8BA62A26
	s_cmp_lg_i32 s2, 0                                         // 000000001484: BF018002
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001488: BF870009
	s_cselect_b32 s38, s38, s6                                 // 00000000148C: 98260626
	s_cselect_b32 s39, s39, s6                                 // 000000001490: 98270627
	s_and_b64 s[32:33], s[38:39], s[32:33]                     // 000000001494: 8BA02026
	v_cndmask_b32_e64 v0, v3, v1, s32                          // 000000001498: D5010000 00820303
	s_add_u32 s1, s1, 1                                        // 0000000014A0: 80018101
	s_and_b64 s[32:33], s[32:33], s[34:35]                     // 0000000014A4: 8BA02220
	s_cselect_b32 s2, s7, s6                                   // 0000000014A8: 98020607
	s_branch 65441                                             // 0000000014AC: BFA0FFA1 <g_ink_attention_flash2_far+0x334>
	s_mov_b32 s0, 0x800                                        // 0000000014B0: BE8000FF 00000800
	s_lshl_b32 s1, s17, 1                                      // 0000000014B8: 84018111
	s_mul_i32 s0, s20, s0                                      // 0000000014BC: 96000014
	s_mul_hi_u32 s6, s20, 0x800                                // 0000000014C0: 9686FF14 00000800
	s_mul_hi_u32 s7, s1, s0                                    // 0000000014C8: 96870001
	s_mul_i32 s10, s1, s6                                      // 0000000014CC: 960A0601
	s_add_u32 s7, s7, s10                                      // 0000000014D0: 80070A07
	s_mul_i32 s1, s1, s0                                       // 0000000014D4: 96010001
	v_mov_b32_e32 v1, 0                                        // 0000000014D8: 7E020280
	s_add_u32 s0, s1, s0                                       // 0000000014DC: 80000001
	s_addc_u32 s6, s7, s6                                      // 0000000014E0: 82060607
	s_mul_i32 s10, s12, 40                                     // 0000000014E4: 960AA80C
	s_mul_hi_u32 s11, s12, 40                                  // 0000000014E8: 968BFF0C 00000028
	s_add_u32 s10, s14, s10                                    // 0000000014F0: 800A0A0E
	s_addc_u32 s11, s15, s11                                   // 0000000014F4: 820B0B0F
	global_load_b64 v[4:5], v1, s[10:11] offset:32             // 0000000014F8: DC560020 040A0001
	s_mov_b32 s10, 0x100                                       // 000000001500: BE8A00FF 00000100
	s_mul_i32 s10, s3, s10                                     // 000000001508: 960A0A03
	s_mov_b32 s11, 0x600                                       // 00000000150C: BE8B00FF 00000600
	s_mul_i32 s11, s3, s11                                     // 000000001514: 960B0B03
	s_mov_b32 s12, 0x8000                                      // 000000001518: BE8C00FF 00008000
	s_waitcnt vmcnt(0)                                         // 000000001520: BF8903F7
	ds_bpermute_b32 v3, v1, v4                                 // 000000001524: DACC0000 03000401
	s_waitcnt lgkmcnt(0)                                       // 00000000152C: BF89FC07
	scratch_store_b32 off, v3, off offset:68                   // 000000001530: DC690044 007C0300
	ds_bpermute_b32 v1, v1, v5                                 // 000000001538: DACC0000 01000501
	v_lshrrev_b32_e32 v3, 5, v2                                // 000000001540: 32060485
	v_mov_b32_e32 v4, s1                                       // 000000001544: 7E080201
	v_mov_b32_e32 v5, s0                                       // 000000001548: 7E0A0200
	v_mov_b32_e32 v6, s7                                       // 00000000154C: 7E0C0207
	v_mov_b32_e32 v7, s6                                       // 000000001550: 7E0E0206
	.long 0xd4490000                                           // 000000001554: D4490000
	v_cndmask_b32_e32 v0, v3, v136, vcc_lo                     // 000000001558: 02011103
	v_lshrrev_b32_e32 v3, 5, v2                                // 00000000155C: 32060485
	v_and_b32_e32 v8, 31, v2                                   // 000000001560: 3610049F
	v_and_b32_e32 v9, 31, v2                                   // 000000001564: 3612049F
	v_lshrrev_b32_e32 v10, 5, v2                               // 000000001568: 32140485
	v_cndmask_b32_e64 v4, v5, v4, s0                           // 00000000156C: D5010004 00020905
	v_cndmask_b32_e64 v5, v7, v6, s0                           // 000000001574: D5010005 00020D07
	v_lshrrev_b32_e32 v6, 5, v2                                // 00000000157C: 320C0485
	v_min_i32_e32 v3, 7, v3                                    // 000000001580: 22060687
	v_and_b32_e32 v7, 3, v8                                    // 000000001584: 360E1083
	v_and_b32_e32 v8, 15, v9                                   // 000000001588: 3610128F
	v_mov_b32_e32 v9, 8                                        // 00000000158C: 7E120288
	v_lshrrev_b32_e32 v11, 5, v2                               // 000000001590: 32160485
	s_delay_alu instid0(VALU_DEP_1) | instskip(SKIP_2) | instid1(VALU_DEP_1)// 000000001594: BF8700B1
	.long 0xd72d000b                                           // 000000001598: D72D000B
	v_cndmask_b32_e32 v0, v11, v255, vcc_lo                    // 00000000159C: 0201FF0B
	.long 0x55555556                                           // 0000000015A0: 55555556
	v_mov_b32_e32 v12, 0x80                                    // 0000000015A4: 7E1802FF 00000080
	v_and_b32_e32 v13, 31, v2                                  // 0000000015AC: 361A049F
	v_and_b32_e32 v13, 15, v13                                 // 0000000015B0: 361A1A8F
	s_delay_alu instid0(VALU_DEP_3)                            // 0000000015B4: BF870003
	v_cndmask_b32_e64 v12, 0x800, v12, s0                      // 0000000015B8: D501000C 000218FF 00000800
	s_mov_b64 s[6:7], exec                                     // 0000000015C4: BE86017E
	scratch_store_b32 off, v4, off offset:56                   // 0000000015C8: DC690038 007C0400
	scratch_store_b32 off, v5, off offset:52                   // 0000000015D0: DC690034 007C0500
	v_lshl_add_u32 v4, v3, 2, v7                               // 0000000015D8: D6460004 041D0503
	v_and_b32_e32 v5, 7, v8                                    // 0000000015E0: 360A1087
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 0000000015E4: BF870112
	v_and_b32_e32 v4, 15, v4                                   // 0000000015E8: 3608088F
	v_lshlrev_b32_e32 v5, 1, v5                                // 0000000015EC: 300A0A81
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 0000000015F0: BF870112
	.long 0xd72c0004                                           // 0000000015F4: D72C0004
	v_cndmask_b32_e32 v0, v4, v255, vcc_lo                     // 0000000015F8: 0201FF04
	.long 0x00000800                                           // 0000000015FC: 00000800
	.long 0xd72c0005                                           // 000000001600: D72C0005
	v_cndmask_b32_e32 v0, v5, v255, vcc_lo                     // 000000001604: 0201FF05
	.long 0x00000800                                           // 000000001608: 00000800
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 00000000160C: BF870112
	v_add_nc_u32_e32 v4, s10, v4                               // 000000001610: 4A08080A
	v_add_nc_u32_e32 v5, s10, v5                               // 000000001614: 4A0A0A0A
	v_lshrrev_b32_e32 v7, 5, v2                                // 000000001618: 320E0485
	s_delay_alu instid0(VALU_DEP_1)                            // 00000000161C: BF870001
	v_sub_nc_u32_e32 v7, v7, v9                                // 000000001620: 4C0E1307
	.long 0xd44e0010                                           // 000000001624: D44E0010
	v_cndmask_b32_e32 v0, v10, v136, vcc_lo                    // 000000001628: 0201110A
	.long 0xd4490014                                           // 00000000162C: D4490014
	v_cndmask_b32_e32 v0, v6, v144, vcc_lo                     // 000000001630: 02012106
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000001634: BF870101
	s_and_b64 s[16:17], s[16:17], s[20:21]                     // 000000001638: 8B901410
	s_xor_b64 s[6:7], s[0:1], s[6:7]                           // 00000000163C: 8D860600
	s_delay_alu instid0(VALU_DEP_3) | instskip(SKIP_1) | instid1(VALU_DEP_1)// 000000001640: BF8700A3
	v_cndmask_b32_e64 v6, 0, v7, s16                           // 000000001644: D5010006 00420E80
	.long 0xd44e0014                                           // 00000000164C: D44E0014
	v_cndmask_b32_e32 v0, v3, v132, vcc_lo                     // 000000001650: 02010903
	s_and_b64 s[20:21], s[0:1], s[20:21]                       // 000000001654: 8B941400
	v_and_b32_e32 v3, 31, v2                                   // 000000001658: 3606049F
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 00000000165C: BF870091
	v_lshrrev_b32_e32 v3, 2, v3                                // 000000001660: 32060682
	.long 0xd72c0003                                           // 000000001664: D72C0003
	v_cndmask_b32_e32 v0, v3, v144, vcc_lo                     // 000000001668: 02012103
	s_delay_alu instid0(VALU_DEP_1) | instskip(SKIP_1) | instid1(VALU_DEP_1)// 00000000166C: BF8700A1
	v_add_nc_u32_e32 v3, v4, v3                                // 000000001670: 4A060704
	v_and_b32_e32 v4, 31, v2                                   // 000000001674: 3608049F
	v_and_b32_e32 v4, 15, v4                                   // 000000001678: 3608088F
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 00000000167C: BF870091
	.long 0xd44e0020                                           // 000000001680: D44E0020
	v_cndmask_b32_e32 v0, v4, v136, vcc_lo                     // 000000001684: 02011104
	s_and_b64 s[6:7], s[6:7], s[32:33]                         // 000000001688: 8B862006
	s_or_b64 s[6:7], s[20:21], s[6:7]                          // 00000000168C: 8C860614
	s_add_u32 s20, s8, s11                                     // 000000001690: 80140B08
	s_addc_u32 s21, s9, 0                                      // 000000001694: 82158009
	s_add_u32 s32, s8, s11                                     // 000000001698: 80200B08
	s_addc_u32 s33, s9, 0                                      // 00000000169C: 82218009
	s_add_u32 s34, s8, s11                                     // 0000000016A0: 80220B08
	s_addc_u32 s35, s9, 0                                      // 0000000016A4: 82238009
	s_add_u32 s38, s8, s11                                     // 0000000016A8: 80260B08
	s_addc_u32 s39, s9, 0                                      // 0000000016AC: 82278009
	s_add_u32 s40, s8, s11                                     // 0000000016B0: 80280B08
	s_addc_u32 s41, s9, 0                                      // 0000000016B4: 82298009
	s_add_u32 s42, s8, s11                                     // 0000000016B8: 802A0B08
	s_addc_u32 s43, s9, 0                                      // 0000000016BC: 822B8009
	s_add_u32 s44, s8, s11                                     // 0000000016C0: 802C0B08
	s_addc_u32 s45, s9, 0                                      // 0000000016C4: 822D8009
	s_add_u32 s8, s8, s11                                      // 0000000016C8: 80080B08
	s_addc_u32 s9, s9, 0                                       // 0000000016CC: 82098009
	v_and_b32_e32 v4, 31, v2                                   // 0000000016D0: 3608049F
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000016D4: BF870091
	v_lshrrev_b32_e32 v4, 4, v4                                // 0000000016D8: 32080884
	v_lshl_add_u32 v4, v6, 1, v4                               // 0000000016DC: D6460004 04110306
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000016E4: BF870091
	.long 0xd72c0004                                           // 0000000016E8: D72C0004
	v_cndmask_b32_e32 v0, v4, v144, vcc_lo                     // 0000000016EC: 02012104
	v_add_nc_u32_e32 v4, v5, v4                                // 0000000016F0: 4A080905
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000016F4: BF870001
	v_cndmask_b32_e64 v3, v4, v3, s0                           // 0000000016F8: D5010003 00020704
	scratch_store_b32 off, v3, off offset:60                   // 000000001700: DC69003C 007C0300
	scratch_store_b32 off, v12, off offset:64                  // 000000001708: DC690040 007C0C00
	v_mov_b32_e32 v3, s15                                      // 000000001710: 7E06020F
	v_lshl_add_u32 v4, v11, 1, v11                             // 000000001714: D6460004 042D030B
	v_lshrrev_b32_e32 v5, 5, v2                                // 00000000171C: 320A0485
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000001720: BF870101
	v_sub_nc_u32_e32 v4, v5, v4                                // 000000001724: 4C080905
	v_add_nc_u32_e32 v5, v0, v13                               // 000000001728: 4A0A1B00
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 00000000172C: BF870101
	v_mad_u32_u24 v4, v5, 24, v4                               // 000000001730: D60B0004 0411FF05 00000018
	s_delay_alu instid0(VALU_DEP_1)                            // 00000000173C: BF870001
	v_lshlrev_b32_e32 v4, 9, v4                                // 000000001740: 30080889
	global_load_b128 v[8:11], v4, s[20:21]                     // 000000001744: DC5E0000 08140004
	global_load_b128 v[12:15], v4, s[20:21] offset:16          // 00000000174C: DC5E0010 0C140004
	global_load_b128 v[16:19], v4, s[20:21] offset:32          // 000000001754: DC5E0020 10140004
	global_load_b128 v[20:23], v4, s[20:21] offset:48          // 00000000175C: DC5E0030 14140004
	global_load_b128 v[24:27], v4, s[32:33] offset:64          // 000000001764: DC5E0040 18200004
	global_load_b128 v[28:31], v4, s[32:33] offset:80          // 00000000176C: DC5E0050 1C200004
	global_load_b128 v[32:35], v4, s[32:33] offset:96          // 000000001774: DC5E0060 20200004
	global_load_b128 v[36:39], v4, s[32:33] offset:112         // 00000000177C: DC5E0070 24200004
	global_load_b128 v[40:43], v4, s[34:35] offset:128         // 000000001784: DC5E0080 28220004
	global_load_b128 v[44:47], v4, s[34:35] offset:144         // 00000000178C: DC5E0090 2C220004
	global_load_b128 v[48:51], v4, s[34:35] offset:160         // 000000001794: DC5E00A0 30220004
	global_load_b128 v[52:55], v4, s[34:35] offset:176         // 00000000179C: DC5E00B0 34220004
	global_load_b128 v[56:59], v4, s[38:39] offset:192         // 0000000017A4: DC5E00C0 38260004
	global_load_b128 v[60:63], v4, s[38:39] offset:208         // 0000000017AC: DC5E00D0 3C260004
	global_load_b128 v[64:67], v4, s[38:39] offset:224         // 0000000017B4: DC5E00E0 40260004
	global_load_b128 v[68:71], v4, s[38:39] offset:240         // 0000000017BC: DC5E00F0 44260004
	global_load_b128 v[72:75], v4, s[40:41] offset:256         // 0000000017C4: DC5E0100 48280004
	global_load_b128 v[76:79], v4, s[40:41] offset:272         // 0000000017CC: DC5E0110 4C280004
	global_load_b128 v[80:83], v4, s[40:41] offset:288         // 0000000017D4: DC5E0120 50280004
	global_load_b128 v[84:87], v4, s[40:41] offset:304         // 0000000017DC: DC5E0130 54280004
	global_load_b128 v[88:91], v4, s[42:43] offset:320         // 0000000017E4: DC5E0140 582A0004
	global_load_b128 v[92:95], v4, s[42:43] offset:336         // 0000000017EC: DC5E0150 5C2A0004
	global_load_b128 v[96:99], v4, s[42:43] offset:352         // 0000000017F4: DC5E0160 602A0004
	global_load_b128 v[100:103], v4, s[42:43] offset:368       // 0000000017FC: DC5E0170 642A0004
	global_load_b128 v[104:107], v4, s[44:45] offset:384       // 000000001804: DC5E0180 682C0004
	global_load_b128 v[108:111], v4, s[44:45] offset:400       // 00000000180C: DC5E0190 6C2C0004
	global_load_b128 v[112:115], v4, s[44:45] offset:416       // 000000001814: DC5E01A0 702C0004
	global_load_b128 v[116:119], v4, s[44:45] offset:432       // 00000000181C: DC5E01B0 742C0004
	global_load_b128 v[120:123], v4, s[8:9] offset:448         // 000000001824: DC5E01C0 78080004
	global_load_b128 v[124:127], v4, s[8:9] offset:464         // 00000000182C: DC5E01D0 7C080004
	global_load_b128 v[128:131], v4, s[8:9] offset:480         // 000000001834: DC5E01E0 80080004
	global_load_b128 v[4:7], v4, s[8:9] offset:496             // 00000000183C: DC5E01F0 04080004
	s_waitcnt vmcnt(31)                                        // 000000001844: BF897FF7
	v_mul_f32_e32 v8, 0x3e0293ee, v8                           // 000000001848: 101010FF 3E0293EE
	v_mul_f32_e32 v9, 0x3e0293ee, v9                           // 000000001850: 101212FF 3E0293EE
	v_mul_f32_e32 v10, 0x3e0293ee, v10                         // 000000001858: 101414FF 3E0293EE
	v_mul_f32_e32 v11, 0x3e0293ee, v11                         // 000000001860: 101616FF 3E0293EE
	s_waitcnt vmcnt(30)                                        // 000000001868: BF897BF7
	v_mul_f32_e32 v12, 0x3e0293ee, v12                         // 00000000186C: 101818FF 3E0293EE
	v_cvt_f16_f32_e32 v8.l, v8                                 // 000000001874: 7E101508
	v_cvt_f16_f32_e32 v9.l, v9                                 // 000000001878: 7E121509
	v_cvt_f16_f32_e32 v10.l, v10                               // 00000000187C: 7E14150A
	v_mul_f32_e32 v13, 0x3e0293ee, v13                         // 000000001880: 101A1AFF 3E0293EE
	v_mul_f32_e32 v14, 0x3e0293ee, v14                         // 000000001888: 101C1CFF 3E0293EE
	v_bfe_u32 v8, v8, 0, 16                                    // 000000001890: D6100008 02410108
	v_bfe_u32 v9, v9, 0, 16                                    // 000000001898: D6100009 02410109
	v_bfe_u32 v10, v10, 0, 16                                  // 0000000018A0: D610000A 0241010A
	v_mul_f32_e32 v15, 0x3e0293ee, v15                         // 0000000018A8: 101E1EFF 3E0293EE
	s_waitcnt vmcnt(29)                                        // 0000000018B0: BF8977F7
	v_mul_f32_e32 v16, 0x3e0293ee, v16                         // 0000000018B4: 102020FF 3E0293EE
	v_mul_f32_e32 v17, 0x3e0293ee, v17                         // 0000000018BC: 102222FF 3E0293EE
	v_mul_f32_e32 v18, 0x3e0293ee, v18                         // 0000000018C4: 102424FF 3E0293EE
	v_mul_f32_e32 v19, 0x3e0293ee, v19                         // 0000000018CC: 102626FF 3E0293EE
	s_waitcnt vmcnt(28)                                        // 0000000018D4: BF8973F7
	v_mul_f32_e32 v20, 0x3e0293ee, v20                         // 0000000018D8: 102828FF 3E0293EE
	v_mul_f32_e32 v21, 0x3e0293ee, v21                         // 0000000018E0: 102A2AFF 3E0293EE
	v_mul_f32_e32 v22, 0x3e0293ee, v22                         // 0000000018E8: 102C2CFF 3E0293EE
	v_mul_f32_e32 v23, 0x3e0293ee, v23                         // 0000000018F0: 102E2EFF 3E0293EE
	s_waitcnt vmcnt(27)                                        // 0000000018F8: BF896FF7
	v_mul_f32_e32 v24, 0x3e0293ee, v24                         // 0000000018FC: 103030FF 3E0293EE
	v_mul_f32_e32 v25, 0x3e0293ee, v25                         // 000000001904: 103232FF 3E0293EE
	v_mul_f32_e32 v26, 0x3e0293ee, v26                         // 00000000190C: 103434FF 3E0293EE
	v_mul_f32_e32 v27, 0x3e0293ee, v27                         // 000000001914: 103636FF 3E0293EE
	s_waitcnt vmcnt(26)                                        // 00000000191C: BF896BF7
	v_mul_f32_e32 v28, 0x3e0293ee, v28                         // 000000001920: 103838FF 3E0293EE
	v_mul_f32_e32 v29, 0x3e0293ee, v29                         // 000000001928: 103A3AFF 3E0293EE
	v_mul_f32_e32 v30, 0x3e0293ee, v30                         // 000000001930: 103C3CFF 3E0293EE
	v_mul_f32_e32 v31, 0x3e0293ee, v31                         // 000000001938: 103E3EFF 3E0293EE
	s_waitcnt vmcnt(25)                                        // 000000001940: BF8967F7
	v_mul_f32_e32 v32, 0x3e0293ee, v32                         // 000000001944: 104040FF 3E0293EE
	v_mul_f32_e32 v33, 0x3e0293ee, v33                         // 00000000194C: 104242FF 3E0293EE
	v_mul_f32_e32 v34, 0x3e0293ee, v34                         // 000000001954: 104444FF 3E0293EE
	v_mul_f32_e32 v35, 0x3e0293ee, v35                         // 00000000195C: 104646FF 3E0293EE
	s_waitcnt vmcnt(24)                                        // 000000001964: BF8963F7
	v_mul_f32_e32 v36, 0x3e0293ee, v36                         // 000000001968: 104848FF 3E0293EE
	v_mul_f32_e32 v37, 0x3e0293ee, v37                         // 000000001970: 104A4AFF 3E0293EE
	v_mul_f32_e32 v38, 0x3e0293ee, v38                         // 000000001978: 104C4CFF 3E0293EE
	v_mul_f32_e32 v39, 0x3e0293ee, v39                         // 000000001980: 104E4EFF 3E0293EE
	v_cvt_f16_f32_e32 v11.l, v11                               // 000000001988: 7E16150B
	v_cvt_f16_f32_e32 v12.l, v12                               // 00000000198C: 7E18150C
	v_cvt_f16_f32_e32 v13.l, v13                               // 000000001990: 7E1A150D
	v_cvt_f16_f32_e32 v14.l, v14                               // 000000001994: 7E1C150E
	v_cvt_f16_f32_e32 v15.l, v15                               // 000000001998: 7E1E150F
	v_cvt_f16_f32_e32 v16.l, v16                               // 00000000199C: 7E201510
	v_cvt_f16_f32_e32 v17.l, v17                               // 0000000019A0: 7E221511
	v_cvt_f16_f32_e32 v18.l, v18                               // 0000000019A4: 7E241512
	v_cvt_f16_f32_e32 v19.l, v19                               // 0000000019A8: 7E261513
	v_cvt_f16_f32_e32 v20.l, v20                               // 0000000019AC: 7E281514
	v_cvt_f16_f32_e32 v21.l, v21                               // 0000000019B0: 7E2A1515
	v_cvt_f16_f32_e32 v22.l, v22                               // 0000000019B4: 7E2C1516
	v_cvt_f16_f32_e32 v23.l, v23                               // 0000000019B8: 7E2E1517
	v_cvt_f16_f32_e32 v24.l, v24                               // 0000000019BC: 7E301518
	v_cvt_f16_f32_e32 v25.l, v25                               // 0000000019C0: 7E321519
	v_bfe_u32 v11, v11, 0, 16                                  // 0000000019C4: D610000B 0241010B
	v_cvt_f16_f32_e32 v26.l, v26                               // 0000000019CC: 7E34151A
	v_bfe_u32 v12, v12, 0, 16                                  // 0000000019D0: D610000C 0241010C
	v_cvt_f16_f32_e32 v27.l, v27                               // 0000000019D8: 7E36151B
	v_bfe_u32 v13, v13, 0, 16                                  // 0000000019DC: D610000D 0241010D
	v_bfe_u32 v14, v14, 0, 16                                  // 0000000019E4: D610000E 0241010E
	v_cvt_f16_f32_e32 v28.l, v28                               // 0000000019EC: 7E38151C
	v_bfe_u32 v15, v15, 0, 16                                  // 0000000019F0: D610000F 0241010F
	v_bfe_u32 v16, v16, 0, 16                                  // 0000000019F8: D6100010 02410110
	v_cvt_f16_f32_e32 v29.l, v29                               // 000000001A00: 7E3A151D
	v_bfe_u32 v17, v17, 0, 16                                  // 000000001A04: D6100011 02410111
	v_bfe_u32 v18, v18, 0, 16                                  // 000000001A0C: D6100012 02410112
	v_cvt_f16_f32_e32 v30.l, v30                               // 000000001A14: 7E3C151E
	v_bfe_u32 v19, v19, 0, 16                                  // 000000001A18: D6100013 02410113
	v_bfe_u32 v20, v20, 0, 16                                  // 000000001A20: D6100014 02410114
	v_cvt_f16_f32_e32 v31.l, v31                               // 000000001A28: 7E3E151F
	v_bfe_u32 v21, v21, 0, 16                                  // 000000001A2C: D6100015 02410115
	v_bfe_u32 v22, v22, 0, 16                                  // 000000001A34: D6100016 02410116
	v_cvt_f16_f32_e32 v32.l, v32                               // 000000001A3C: 7E401520
	v_bfe_u32 v23, v23, 0, 16                                  // 000000001A40: D6100017 02410117
	v_bfe_u32 v24, v24, 0, 16                                  // 000000001A48: D6100018 02410118
	v_cvt_f16_f32_e32 v33.l, v33                               // 000000001A50: 7E421521
	v_bfe_u32 v25, v25, 0, 16                                  // 000000001A54: D6100019 02410119
	v_bfe_u32 v26, v26, 0, 16                                  // 000000001A5C: D610001A 0241011A
	v_cvt_f16_f32_e32 v34.l, v34                               // 000000001A64: 7E441522
	v_bfe_u32 v27, v27, 0, 16                                  // 000000001A68: D610001B 0241011B
	v_bfe_u32 v28, v28, 0, 16                                  // 000000001A70: D610001C 0241011C
	v_cvt_f16_f32_e32 v35.l, v35                               // 000000001A78: 7E461523
	v_bfe_u32 v29, v29, 0, 16                                  // 000000001A7C: D610001D 0241011D
	v_bfe_u32 v30, v30, 0, 16                                  // 000000001A84: D610001E 0241011E
	v_cvt_f16_f32_e32 v36.l, v36                               // 000000001A8C: 7E481524
	v_bfe_u32 v31, v31, 0, 16                                  // 000000001A90: D610001F 0241011F
	v_bfe_u32 v32, v32, 0, 16                                  // 000000001A98: D6100020 02410120
	v_cvt_f16_f32_e32 v37.l, v37                               // 000000001AA0: 7E4A1525
	v_bfe_u32 v33, v33, 0, 16                                  // 000000001AA4: D6100021 02410121
	v_bfe_u32 v34, v34, 0, 16                                  // 000000001AAC: D6100022 02410122
	v_cvt_f16_f32_e32 v38.l, v38                               // 000000001AB4: 7E4C1526
	v_bfe_u32 v35, v35, 0, 16                                  // 000000001AB8: D6100023 02410123
	v_bfe_u32 v36, v36, 0, 16                                  // 000000001AC0: D6100024 02410124
	v_cvt_f16_f32_e32 v39.l, v39                               // 000000001AC8: 7E4E1527
	v_bfe_u32 v37, v37, 0, 16                                  // 000000001ACC: D6100025 02410125
	v_bfe_u32 v38, v38, 0, 16                                  // 000000001AD4: D6100026 02410126
	s_waitcnt vmcnt(23)                                        // 000000001ADC: BF895FF7
	v_mul_f32_e32 v40, 0x3e0293ee, v40                         // 000000001AE0: 105050FF 3E0293EE
	v_mul_f32_e32 v41, 0x3e0293ee, v41                         // 000000001AE8: 105252FF 3E0293EE
	v_mul_f32_e32 v42, 0x3e0293ee, v42                         // 000000001AF0: 105454FF 3E0293EE
	v_mul_f32_e32 v43, 0x3e0293ee, v43                         // 000000001AF8: 105656FF 3E0293EE
	s_waitcnt vmcnt(22)                                        // 000000001B00: BF895BF7
	v_mul_f32_e32 v44, 0x3e0293ee, v44                         // 000000001B04: 105858FF 3E0293EE
	v_mul_f32_e32 v45, 0x3e0293ee, v45                         // 000000001B0C: 105A5AFF 3E0293EE
	v_mul_f32_e32 v46, 0x3e0293ee, v46                         // 000000001B14: 105C5CFF 3E0293EE
	v_mul_f32_e32 v47, 0x3e0293ee, v47                         // 000000001B1C: 105E5EFF 3E0293EE
	s_waitcnt vmcnt(21)                                        // 000000001B24: BF8957F7
	v_mul_f32_e32 v48, 0x3e0293ee, v48                         // 000000001B28: 106060FF 3E0293EE
	v_mul_f32_e32 v49, 0x3e0293ee, v49                         // 000000001B30: 106262FF 3E0293EE
	v_mul_f32_e32 v50, 0x3e0293ee, v50                         // 000000001B38: 106464FF 3E0293EE
	v_mul_f32_e32 v51, 0x3e0293ee, v51                         // 000000001B40: 106666FF 3E0293EE
	s_waitcnt vmcnt(20)                                        // 000000001B48: BF8953F7
	v_mul_f32_e32 v52, 0x3e0293ee, v52                         // 000000001B4C: 106868FF 3E0293EE
	v_mul_f32_e32 v53, 0x3e0293ee, v53                         // 000000001B54: 106A6AFF 3E0293EE
	v_mul_f32_e32 v54, 0x3e0293ee, v54                         // 000000001B5C: 106C6CFF 3E0293EE
	v_mul_f32_e32 v55, 0x3e0293ee, v55                         // 000000001B64: 106E6EFF 3E0293EE
	v_cvt_f16_f32_e32 v40.l, v40                               // 000000001B6C: 7E501528
	v_bfe_u32 v39, v39, 0, 16                                  // 000000001B70: D6100027 02410127
	v_lshl_add_u32 v138, v13, 16, v12                          // 000000001B78: D646008A 0431210D
	v_cvt_f16_f32_e32 v12.l, v41                               // 000000001B80: 7E181529
	v_lshl_add_u32 v139, v15, 16, v14                          // 000000001B84: D646008B 0439210F
	v_cvt_f16_f32_e32 v13.l, v42                               // 000000001B8C: 7E1A152A
	v_bfe_u32 v14, v40, 0, 16                                  // 000000001B90: D610000E 02410128
	v_cvt_f16_f32_e32 v15.l, v43                               // 000000001B98: 7E1E152B
	v_bfe_u32 v12, v12, 0, 16                                  // 000000001B9C: D610000C 0241010C
	v_lshl_add_u32 v140, v17, 16, v16                          // 000000001BA4: D646008C 04412111
	v_cvt_f16_f32_e32 v16.l, v44                               // 000000001BAC: 7E20152C
	v_bfe_u32 v13, v13, 0, 16                                  // 000000001BB0: D610000D 0241010D
	v_cvt_f16_f32_e32 v17.l, v45                               // 000000001BB8: 7E22152D
	v_bfe_u32 v15, v15, 0, 16                                  // 000000001BBC: D610000F 0241010F
	v_lshl_add_u32 v141, v19, 16, v18                          // 000000001BC4: D646008D 04492113
	v_cvt_f16_f32_e32 v18.l, v46                               // 000000001BCC: 7E24152E
	v_bfe_u32 v16, v16, 0, 16                                  // 000000001BD0: D6100010 02410110
	v_cvt_f16_f32_e32 v19.l, v47                               // 000000001BD8: 7E26152F
	v_bfe_u32 v17, v17, 0, 16                                  // 000000001BDC: D6100011 02410111
	v_lshl_add_u32 v142, v21, 16, v20                          // 000000001BE4: D646008E 04512115
	v_cvt_f16_f32_e32 v20.l, v48                               // 000000001BEC: 7E281530
	v_bfe_u32 v18, v18, 0, 16                                  // 000000001BF0: D6100012 02410112
	v_cvt_f16_f32_e32 v21.l, v49                               // 000000001BF8: 7E2A1531
	v_bfe_u32 v19, v19, 0, 16                                  // 000000001BFC: D6100013 02410113
	v_lshl_add_u32 v143, v23, 16, v22                          // 000000001C04: D646008F 04592117
	v_cvt_f16_f32_e32 v22.l, v50                               // 000000001C0C: 7E2C1532
	v_bfe_u32 v20, v20, 0, 16                                  // 000000001C10: D6100014 02410114
	v_cvt_f16_f32_e32 v23.l, v51                               // 000000001C18: 7E2E1533
	v_bfe_u32 v21, v21, 0, 16                                  // 000000001C1C: D6100015 02410115
	v_lshl_add_u32 v24, v25, 16, v24                           // 000000001C24: D6460018 04612119
	v_cvt_f16_f32_e32 v41.l, v52                               // 000000001C2C: 7E521534
	v_bfe_u32 v22, v22, 0, 16                                  // 000000001C30: D6100016 02410116
	v_cvt_f16_f32_e32 v40.l, v53                               // 000000001C38: 7E501535
	v_bfe_u32 v23, v23, 0, 16                                  // 000000001C3C: D6100017 02410117
	v_lshl_add_u32 v25, v27, 16, v26                           // 000000001C44: D6460019 0469211B
	v_cvt_f16_f32_e32 v42.l, v54                               // 000000001C4C: 7E541536
	v_bfe_u32 v132, v41, 0, 16                                 // 000000001C50: D6100084 02410129
	v_cvt_f16_f32_e32 v41.l, v55                               // 000000001C58: 7E521537
	v_bfe_u32 v40, v40, 0, 16                                  // 000000001C5C: D6100028 02410128
	v_lshl_add_u32 v26, v29, 16, v28                           // 000000001C64: D646001A 0471211D
	s_waitcnt vmcnt(19)                                        // 000000001C6C: BF894FF7
	v_mul_f32_e32 v28, 0x3e0293ee, v56                         // 000000001C70: 103870FF 3E0293EE
	v_mul_f32_e32 v29, 0x3e0293ee, v57                         // 000000001C78: 103A72FF 3E0293EE
	v_mul_f32_e32 v43, 0x3e0293ee, v58                         // 000000001C80: 105674FF 3E0293EE
	v_mul_f32_e32 v44, 0x3e0293ee, v59                         // 000000001C88: 105876FF 3E0293EE
	s_waitcnt vmcnt(18)                                        // 000000001C90: BF894BF7
	v_mul_f32_e32 v45, 0x3e0293ee, v60                         // 000000001C94: 105A78FF 3E0293EE
	v_mul_f32_e32 v46, 0x3e0293ee, v61                         // 000000001C9C: 105C7AFF 3E0293EE
	v_mul_f32_e32 v47, 0x3e0293ee, v62                         // 000000001CA4: 105E7CFF 3E0293EE
	v_mul_f32_e32 v48, 0x3e0293ee, v63                         // 000000001CAC: 10607EFF 3E0293EE
	s_waitcnt vmcnt(17)                                        // 000000001CB4: BF8947F7
	v_mul_f32_e32 v49, 0x3e0293ee, v64                         // 000000001CB8: 106280FF 3E0293EE
	v_mul_f32_e32 v50, 0x3e0293ee, v65                         // 000000001CC0: 106482FF 3E0293EE
	v_mul_f32_e32 v51, 0x3e0293ee, v66                         // 000000001CC8: 106684FF 3E0293EE
	v_mul_f32_e32 v52, 0x3e0293ee, v67                         // 000000001CD0: 106886FF 3E0293EE
	s_waitcnt vmcnt(16)                                        // 000000001CD8: BF8943F7
	v_mul_f32_e32 v53, 0x3e0293ee, v68                         // 000000001CDC: 106A88FF 3E0293EE
	v_mul_f32_e32 v54, 0x3e0293ee, v69                         // 000000001CE4: 106C8AFF 3E0293EE
	v_mul_f32_e32 v55, 0x3e0293ee, v70                         // 000000001CEC: 106E8CFF 3E0293EE
	v_mul_f32_e32 v56, 0x3e0293ee, v71                         // 000000001CF4: 10708EFF 3E0293EE
	v_cvt_f16_f32_e32 v28.l, v28                               // 000000001CFC: 7E38151C
	v_bfe_u32 v42, v42, 0, 16                                  // 000000001D00: D610002A 0241012A
	v_cvt_f16_f32_e32 v29.l, v29                               // 000000001D08: 7E3A151D
	v_bfe_u32 v41, v41, 0, 16                                  // 000000001D0C: D6100029 02410129
	v_lshl_add_u32 v27, v31, 16, v30                           // 000000001D14: D646001B 0479211F
	v_cvt_f16_f32_e32 v30.l, v43                               // 000000001D1C: 7E3C152B
	v_bfe_u32 v43, v28, 0, 16                                  // 000000001D20: D610002B 0241011C
	v_cvt_f16_f32_e32 v31.l, v44                               // 000000001D28: 7E3E152C
	v_bfe_u32 v44, v29, 0, 16                                  // 000000001D2C: D610002C 0241011D
	v_lshl_add_u32 v28, v33, 16, v32                           // 000000001D34: D646001C 04812121
	v_cvt_f16_f32_e32 v32.l, v45                               // 000000001D3C: 7E40152D
	v_bfe_u32 v45, v30, 0, 16                                  // 000000001D40: D610002D 0241011E
	v_cvt_f16_f32_e32 v33.l, v46                               // 000000001D48: 7E42152E
	v_bfe_u32 v46, v31, 0, 16                                  // 000000001D4C: D610002E 0241011F
	v_lshl_add_u32 v29, v35, 16, v34                           // 000000001D54: D646001D 04892123
	v_cvt_f16_f32_e32 v34.l, v47                               // 000000001D5C: 7E44152F
	v_bfe_u32 v32, v32, 0, 16                                  // 000000001D60: D6100020 02410120
	v_cvt_f16_f32_e32 v35.l, v48                               // 000000001D68: 7E461530
	v_bfe_u32 v33, v33, 0, 16                                  // 000000001D6C: D6100021 02410121
	v_lshl_add_u32 v30, v37, 16, v36                           // 000000001D74: D646001E 04912125
	v_cvt_f16_f32_e32 v36.l, v49                               // 000000001D7C: 7E481531
	v_bfe_u32 v34, v34, 0, 16                                  // 000000001D80: D6100022 02410122
	v_cvt_f16_f32_e32 v37.l, v50                               // 000000001D88: 7E4A1532
	v_bfe_u32 v35, v35, 0, 16                                  // 000000001D8C: D6100023 02410123
	v_lshl_add_u32 v31, v39, 16, v38                           // 000000001D94: D646001F 04992127
	v_bfe_u32 v36, v36, 0, 16                                  // 000000001D9C: D6100024 02410124
	v_cvt_f16_f32_e32 v38.l, v51                               // 000000001DA4: 7E4C1533
	v_bfe_u32 v37, v37, 0, 16                                  // 000000001DA8: D6100025 02410125
	v_lshl_add_u32 v48, v12, 16, v14                           // 000000001DB0: D6460030 0439210C
	v_cvt_f16_f32_e32 v12.l, v52                               // 000000001DB8: 7E181534
	v_lshl_add_u32 v49, v15, 16, v13                           // 000000001DBC: D6460031 0435210F
	v_cvt_f16_f32_e32 v13.l, v53                               // 000000001DC4: 7E1A1535
	v_bfe_u32 v14, v38, 0, 16                                  // 000000001DC8: D610000E 02410126
	v_cvt_f16_f32_e32 v15.l, v54                               // 000000001DD0: 7E1E1536
	v_bfe_u32 v12, v12, 0, 16                                  // 000000001DD4: D610000C 0241010C
	v_lshl_add_u32 v50, v17, 16, v16                           // 000000001DDC: D6460032 04412111
	v_cvt_f16_f32_e32 v16.l, v55                               // 000000001DE4: 7E201537
	v_bfe_u32 v13, v13, 0, 16                                  // 000000001DE8: D610000D 0241010D
	v_cvt_f16_f32_e32 v17.l, v56                               // 000000001DF0: 7E221538
	v_bfe_u32 v15, v15, 0, 16                                  // 000000001DF4: D610000F 0241010F
	v_lshl_add_u32 v51, v19, 16, v18                           // 000000001DFC: D6460033 04492113
	s_waitcnt vmcnt(15)                                        // 000000001E04: BF893FF7
	v_mul_f32_e32 v18, 0x3e0293ee, v72                         // 000000001E08: 102490FF 3E0293EE
	v_mul_f32_e32 v19, 0x3e0293ee, v73                         // 000000001E10: 102692FF 3E0293EE
	v_mul_f32_e32 v38, 0x3e0293ee, v74                         // 000000001E18: 104C94FF 3E0293EE
	v_mul_f32_e32 v39, 0x3e0293ee, v75                         // 000000001E20: 104E96FF 3E0293EE
	s_waitcnt vmcnt(14)                                        // 000000001E28: BF893BF7
	v_mul_f32_e32 v47, 0x3e0293ee, v76                         // 000000001E2C: 105E98FF 3E0293EE
	v_mul_f32_e32 v133, 0x3e0293ee, v77                        // 000000001E34: 110A9AFF 3E0293EE
	v_mul_f32_e32 v134, 0x3e0293ee, v78                        // 000000001E3C: 110C9CFF 3E0293EE
	v_mul_f32_e32 v135, 0x3e0293ee, v79                        // 000000001E44: 110E9EFF 3E0293EE
	s_waitcnt vmcnt(13)                                        // 000000001E4C: BF8937F7
	v_mul_f32_e32 v136, 0x3e0293ee, v80                        // 000000001E50: 1110A0FF 3E0293EE
	v_mul_f32_e32 v56, 0x3e0293ee, v81                         // 000000001E58: 1070A2FF 3E0293EE
	v_mul_f32_e32 v57, 0x3e0293ee, v82                         // 000000001E60: 1072A4FF 3E0293EE
	v_mul_f32_e32 v58, 0x3e0293ee, v83                         // 000000001E68: 1074A6FF 3E0293EE
	s_waitcnt vmcnt(12)                                        // 000000001E70: BF8933F7
	v_mul_f32_e32 v59, 0x3e0293ee, v84                         // 000000001E74: 1076A8FF 3E0293EE
	v_mul_f32_e32 v60, 0x3e0293ee, v85                         // 000000001E7C: 1078AAFF 3E0293EE
	v_mul_f32_e32 v61, 0x3e0293ee, v86                         // 000000001E84: 107AACFF 3E0293EE
	v_mul_f32_e32 v62, 0x3e0293ee, v87                         // 000000001E8C: 107CAEFF 3E0293EE
	v_cvt_f16_f32_e32 v18.l, v18                               // 000000001E94: 7E241512
	v_bfe_u32 v16, v16, 0, 16                                  // 000000001E98: D6100010 02410110
	v_cvt_f16_f32_e32 v19.l, v19                               // 000000001EA0: 7E261513
	v_bfe_u32 v17, v17, 0, 16                                  // 000000001EA4: D6100011 02410111
	v_lshl_add_u32 v52, v21, 16, v20                           // 000000001EAC: D6460034 04512115
	v_cvt_f16_f32_e32 v20.l, v38                               // 000000001EB4: 7E281526
	v_bfe_u32 v18, v18, 0, 16                                  // 000000001EB8: D6100012 02410112
	v_cvt_f16_f32_e32 v21.l, v39                               // 000000001EC0: 7E2A1527
	v_bfe_u32 v19, v19, 0, 16                                  // 000000001EC4: D6100013 02410113
	v_lshl_add_u32 v53, v23, 16, v22                           // 000000001ECC: D6460035 04592117
	v_cvt_f16_f32_e32 v22.l, v47                               // 000000001ED4: 7E2C152F
	v_bfe_u32 v20, v20, 0, 16                                  // 000000001ED8: D6100014 02410114
	v_cvt_f16_f32_e32 v23.l, v133                              // 000000001EE0: 7E2E1585
	v_bfe_u32 v21, v21, 0, 16                                  // 000000001EE4: D6100015 02410115
	v_lshl_add_u32 v54, v40, 16, v132                          // 000000001EEC: D6460036 06112128
	v_cvt_f16_f32_e32 v38.l, v134                              // 000000001EF4: 7E4C1586
	v_bfe_u32 v22, v22, 0, 16                                  // 000000001EF8: D6100016 02410116
	v_cvt_f16_f32_e32 v39.l, v135                              // 000000001F00: 7E4E1587
	v_bfe_u32 v23, v23, 0, 16                                  // 000000001F04: D6100017 02410117
	v_lshl_add_u32 v55, v41, 16, v42                           // 000000001F0C: D6460037 04A92129
	v_bfe_u32 v38, v38, 0, 16                                  // 000000001F14: D6100026 02410126
	v_cvt_f16_f32_e32 v40.l, v136                              // 000000001F1C: 7E501588
	v_bfe_u32 v39, v39, 0, 16                                  // 000000001F20: D6100027 02410127
	v_lshl_add_u32 v64, v44, 16, v43                           // 000000001F28: D6460040 04AD212C
	v_cvt_f16_f32_e32 v41.l, v56                               // 000000001F30: 7E521538
	v_lshl_add_u32 v65, v46, 16, v45                           // 000000001F34: D6460041 04B5212E
	v_cvt_f16_f32_e32 v42.l, v57                               // 000000001F3C: 7E541539
	v_bfe_u32 v40, v40, 0, 16                                  // 000000001F40: D6100028 02410128
	v_cvt_f16_f32_e32 v43.l, v58                               // 000000001F48: 7E56153A
	v_bfe_u32 v41, v41, 0, 16                                  // 000000001F4C: D6100029 02410129
	v_lshl_add_u32 v66, v33, 16, v32                           // 000000001F54: D6460042 04812121
	v_cvt_f16_f32_e32 v32.l, v59                               // 000000001F5C: 7E40153B
	v_bfe_u32 v33, v42, 0, 16                                  // 000000001F60: D6100021 0241012A
	v_cvt_f16_f32_e32 v42.l, v60                               // 000000001F68: 7E54153C
	v_bfe_u32 v43, v43, 0, 16                                  // 000000001F6C: D610002B 0241012B
	v_lshl_add_u32 v67, v35, 16, v34                           // 000000001F74: D6460043 04892123
	v_cvt_f16_f32_e32 v34.l, v61                               // 000000001F7C: 7E44153D
	v_bfe_u32 v32, v32, 0, 16                                  // 000000001F80: D6100020 02410120
	v_cvt_f16_f32_e32 v35.l, v62                               // 000000001F88: 7E46153E
	v_bfe_u32 v42, v42, 0, 16                                  // 000000001F8C: D610002A 0241012A
	v_lshl_add_u32 v68, v37, 16, v36                           // 000000001F94: D6460044 04912125
	s_waitcnt vmcnt(11)                                        // 000000001F9C: BF892FF7
	v_mul_f32_e32 v36, 0x3e0293ee, v88                         // 000000001FA0: 1048B0FF 3E0293EE
	v_mul_f32_e32 v37, 0x3e0293ee, v89                         // 000000001FA8: 104AB2FF 3E0293EE
	v_mul_f32_e32 v44, 0x3e0293ee, v90                         // 000000001FB0: 1058B4FF 3E0293EE
	v_mul_f32_e32 v45, 0x3e0293ee, v91                         // 000000001FB8: 105AB6FF 3E0293EE
	s_waitcnt vmcnt(10)                                        // 000000001FC0: BF892BF7
	v_mul_f32_e32 v46, 0x3e0293ee, v92                         // 000000001FC4: 105CB8FF 3E0293EE
	v_mul_f32_e32 v47, 0x3e0293ee, v93                         // 000000001FCC: 105EBAFF 3E0293EE
	v_mul_f32_e32 v56, 0x3e0293ee, v94                         // 000000001FD4: 1070BCFF 3E0293EE
	v_mul_f32_e32 v57, 0x3e0293ee, v95                         // 000000001FDC: 1072BEFF 3E0293EE
	s_waitcnt vmcnt(9)                                         // 000000001FE4: BF8927F7
	v_mul_f32_e32 v58, 0x3e0293ee, v96                         // 000000001FE8: 1074C0FF 3E0293EE
	v_mul_f32_e32 v59, 0x3e0293ee, v97                         // 000000001FF0: 1076C2FF 3E0293EE
	v_mul_f32_e32 v60, 0x3e0293ee, v98                         // 000000001FF8: 1078C4FF 3E0293EE
	v_mul_f32_e32 v61, 0x3e0293ee, v99                         // 000000002000: 107AC6FF 3E0293EE
	s_waitcnt vmcnt(8)                                         // 000000002008: BF8923F7
	v_mul_f32_e32 v62, 0x3e0293ee, v100                        // 00000000200C: 107CC8FF 3E0293EE
	v_mul_f32_e32 v63, 0x3e0293ee, v101                        // 000000002014: 107ECAFF 3E0293EE
	v_mul_f32_e32 v133, 0x3e0293ee, v102                       // 00000000201C: 110ACCFF 3E0293EE
	v_mul_f32_e32 v132, 0x3e0293ee, v103                       // 000000002024: 1108CEFF 3E0293EE
	v_cvt_f16_f32_e32 v36.l, v36                               // 00000000202C: 7E481524
	v_bfe_u32 v34, v34, 0, 16                                  // 000000002030: D6100022 02410122
	v_cvt_f16_f32_e32 v37.l, v37                               // 000000002038: 7E4A1525
	v_bfe_u32 v35, v35, 0, 16                                  // 00000000203C: D6100023 02410123
	v_lshl_add_u32 v69, v12, 16, v14                           // 000000002044: D6460045 0439210C
	v_cvt_f16_f32_e32 v12.l, v44                               // 00000000204C: 7E18152C
	v_bfe_u32 v14, v36, 0, 16                                  // 000000002050: D610000E 02410124
	v_cvt_f16_f32_e32 v36.l, v45                               // 000000002058: 7E48152D
	v_bfe_u32 v37, v37, 0, 16                                  // 00000000205C: D6100025 02410125
	v_lshl_add_u32 v70, v15, 16, v13                           // 000000002064: D6460046 0435210F
	v_cvt_f16_f32_e32 v13.l, v46                               // 00000000206C: 7E1A152E
	v_bfe_u32 v12, v12, 0, 16                                  // 000000002070: D610000C 0241010C
	v_cvt_f16_f32_e32 v15.l, v47                               // 000000002078: 7E1E152F
	v_bfe_u32 v36, v36, 0, 16                                  // 00000000207C: D6100024 02410124
	v_lshl_add_u32 v71, v17, 16, v16                           // 000000002084: D6460047 04412111
	v_bfe_u32 v13, v13, 0, 16                                  // 00000000208C: D610000D 0241010D
	v_cvt_f16_f32_e32 v16.l, v56                               // 000000002094: 7E201538
	v_bfe_u32 v15, v15, 0, 16                                  // 000000002098: D610000F 0241010F
	v_lshl_add_u32 v56, v19, 16, v18                           // 0000000020A0: D6460038 04492113
	v_cvt_f16_f32_e32 v17.l, v57                               // 0000000020A8: 7E221539
	v_lshl_add_u32 v57, v21, 16, v20                           // 0000000020AC: D6460039 04512115
	v_cvt_f16_f32_e32 v18.l, v58                               // 0000000020B4: 7E24153A
	v_bfe_u32 v16, v16, 0, 16                                  // 0000000020B8: D6100010 02410110
	v_cvt_f16_f32_e32 v19.l, v59                               // 0000000020C0: 7E26153B
	v_bfe_u32 v17, v17, 0, 16                                  // 0000000020C4: D6100011 02410111
	v_lshl_add_u32 v58, v23, 16, v22                           // 0000000020CC: D646003A 04592117
	v_cvt_f16_f32_e32 v20.l, v60                               // 0000000020D4: 7E28153C
	v_bfe_u32 v18, v18, 0, 16                                  // 0000000020D8: D6100012 02410112
	v_cvt_f16_f32_e32 v21.l, v61                               // 0000000020E0: 7E2A153D
	v_bfe_u32 v19, v19, 0, 16                                  // 0000000020E4: D6100013 02410113
	v_lshl_add_u32 v59, v39, 16, v38                           // 0000000020EC: D646003B 04992127
	v_cvt_f16_f32_e32 v22.l, v62                               // 0000000020F4: 7E2C153E
	v_bfe_u32 v20, v20, 0, 16                                  // 0000000020F8: D6100014 02410114
	v_cvt_f16_f32_e32 v23.l, v63                               // 000000002100: 7E2E153F
	v_bfe_u32 v21, v21, 0, 16                                  // 000000002104: D6100015 02410115
	v_lshl_add_u32 v60, v41, 16, v40                           // 00000000210C: D646003C 04A12129
	v_cvt_f16_f32_e32 v38.l, v133                              // 000000002114: 7E4C1585
	v_bfe_u32 v22, v22, 0, 16                                  // 000000002118: D6100016 02410116
	v_cvt_f16_f32_e32 v39.l, v132                              // 000000002120: 7E4E1584
	v_bfe_u32 v23, v23, 0, 16                                  // 000000002124: D6100017 02410117
	v_lshl_add_u32 v61, v43, 16, v33                           // 00000000212C: D646003D 0485212B
	s_waitcnt vmcnt(7)                                         // 000000002134: BF891FF7
	v_mul_f32_e32 v33, 0x3e0293ee, v104                        // 000000002138: 1042D0FF 3E0293EE
	v_mul_f32_e32 v40, 0x3e0293ee, v105                        // 000000002140: 1050D2FF 3E0293EE
	v_mul_f32_e32 v41, 0x3e0293ee, v106                        // 000000002148: 1052D4FF 3E0293EE
	v_mul_f32_e32 v43, 0x3e0293ee, v107                        // 000000002150: 1056D6FF 3E0293EE
	s_waitcnt vmcnt(6)                                         // 000000002158: BF891BF7
	v_mul_f32_e32 v44, 0x3e0293ee, v108                        // 00000000215C: 1058D8FF 3E0293EE
	v_mul_f32_e32 v45, 0x3e0293ee, v109                        // 000000002164: 105ADAFF 3E0293EE
	v_mul_f32_e32 v46, 0x3e0293ee, v110                        // 00000000216C: 105CDCFF 3E0293EE
	v_mul_f32_e32 v47, 0x3e0293ee, v111                        // 000000002174: 105EDEFF 3E0293EE
	s_waitcnt vmcnt(5)                                         // 00000000217C: BF8917F7
	v_mul_f32_e32 v132, 0x3e0293ee, v112                       // 000000002180: 1108E0FF 3E0293EE
	v_mul_f32_e32 v133, 0x3e0293ee, v113                       // 000000002188: 110AE2FF 3E0293EE
	v_mul_f32_e32 v72, 0x3e0293ee, v114                        // 000000002190: 1090E4FF 3E0293EE
	v_mul_f32_e32 v73, 0x3e0293ee, v115                        // 000000002198: 1092E6FF 3E0293EE
	s_waitcnt vmcnt(4)                                         // 0000000021A0: BF8913F7
	v_mul_f32_e32 v74, 0x3e0293ee, v116                        // 0000000021A4: 1094E8FF 3E0293EE
	v_mul_f32_e32 v75, 0x3e0293ee, v117                        // 0000000021AC: 1096EAFF 3E0293EE
	v_mul_f32_e32 v76, 0x3e0293ee, v118                        // 0000000021B4: 1098ECFF 3E0293EE
	v_mul_f32_e32 v77, 0x3e0293ee, v119                        // 0000000021BC: 109AEEFF 3E0293EE
	v_cvt_f16_f32_e32 v33.l, v33                               // 0000000021C4: 7E421521
	v_bfe_u32 v38, v38, 0, 16                                  // 0000000021C8: D6100026 02410126
	v_cvt_f16_f32_e32 v40.l, v40                               // 0000000021D0: 7E501528
	v_bfe_u32 v39, v39, 0, 16                                  // 0000000021D4: D6100027 02410127
	v_lshl_add_u32 v62, v42, 16, v32                           // 0000000021DC: D646003E 0481212A
	v_cvt_f16_f32_e32 v32.l, v41                               // 0000000021E4: 7E401529
	v_bfe_u32 v33, v33, 0, 16                                  // 0000000021E8: D6100021 02410121
	v_cvt_f16_f32_e32 v41.l, v43                               // 0000000021F0: 7E52152B
	v_bfe_u32 v40, v40, 0, 16                                  // 0000000021F4: D6100028 02410128
	v_lshl_add_u32 v63, v35, 16, v34                           // 0000000021FC: D646003F 04892123
	v_bfe_u32 v32, v32, 0, 16                                  // 000000002204: D6100020 02410120
	v_cvt_f16_f32_e32 v34.l, v44                               // 00000000220C: 7E44152C
	v_bfe_u32 v35, v41, 0, 16                                  // 000000002210: D6100023 02410129
	v_lshl_add_u32 v80, v37, 16, v14                           // 000000002218: D6460050 04392125
	v_cvt_f16_f32_e32 v14.l, v45                               // 000000002220: 7E1C152D
	v_lshl_add_u32 v81, v36, 16, v12                           // 000000002224: D6460051 04312124
	v_cvt_f16_f32_e32 v12.l, v46                               // 00000000222C: 7E18152E
	v_bfe_u32 v34, v34, 0, 16                                  // 000000002230: D6100022 02410122
	v_cvt_f16_f32_e32 v36.l, v47                               // 000000002238: 7E48152F
	v_bfe_u32 v14, v14, 0, 16                                  // 00000000223C: D610000E 0241010E
	v_lshl_add_u32 v82, v15, 16, v13                           // 000000002244: D6460052 0435210F
	v_cvt_f16_f32_e32 v13.l, v132                              // 00000000224C: 7E1A1584
	v_bfe_u32 v12, v12, 0, 16                                  // 000000002250: D610000C 0241010C
	v_cvt_f16_f32_e32 v15.l, v133                              // 000000002258: 7E1E1585
	v_bfe_u32 v36, v36, 0, 16                                  // 00000000225C: D6100024 02410124
	v_lshl_add_u32 v83, v17, 16, v16                           // 000000002264: D6460053 04412111
	v_cvt_f16_f32_e32 v16.l, v72                               // 00000000226C: 7E201548
	v_bfe_u32 v13, v13, 0, 16                                  // 000000002270: D610000D 0241010D
	v_cvt_f16_f32_e32 v17.l, v73                               // 000000002278: 7E221549
	v_bfe_u32 v15, v15, 0, 16                                  // 00000000227C: D610000F 0241010F
	v_lshl_add_u32 v84, v19, 16, v18                           // 000000002284: D6460054 04492113
	v_cvt_f16_f32_e32 v18.l, v74                               // 00000000228C: 7E24154A
	v_bfe_u32 v16, v16, 0, 16                                  // 000000002290: D6100010 02410110
	v_cvt_f16_f32_e32 v19.l, v75                               // 000000002298: 7E26154B
	v_bfe_u32 v17, v17, 0, 16                                  // 00000000229C: D6100011 02410111
	v_lshl_add_u32 v85, v21, 16, v20                           // 0000000022A4: D6460055 04512115
	v_cvt_f16_f32_e32 v20.l, v76                               // 0000000022AC: 7E28154C
	v_bfe_u32 v18, v18, 0, 16                                  // 0000000022B0: D6100012 02410112
	v_cvt_f16_f32_e32 v21.l, v77                               // 0000000022B8: 7E2A154D
	v_bfe_u32 v19, v19, 0, 16                                  // 0000000022BC: D6100013 02410113
	v_lshl_add_u32 v86, v23, 16, v22                           // 0000000022C4: D6460056 04592117
	s_waitcnt vmcnt(3)                                         // 0000000022CC: BF890FF7
	v_mul_f32_e32 v22, 0x3e0293ee, v120                        // 0000000022D0: 102CF0FF 3E0293EE
	v_mul_f32_e32 v23, 0x3e0293ee, v121                        // 0000000022D8: 102EF2FF 3E0293EE
	v_mul_f32_e32 v37, 0x3e0293ee, v122                        // 0000000022E0: 104AF4FF 3E0293EE
	v_mul_f32_e32 v41, 0x3e0293ee, v123                        // 0000000022E8: 1052F6FF 3E0293EE
	s_waitcnt vmcnt(2)                                         // 0000000022F0: BF890BF7
	v_mul_f32_e32 v42, 0x3e0293ee, v124                        // 0000000022F4: 1054F8FF 3E0293EE
	v_mul_f32_e32 v43, 0x3e0293ee, v125                        // 0000000022FC: 1056FAFF 3E0293EE
	v_mul_f32_e32 v44, 0x3e0293ee, v126                        // 000000002304: 1058FCFF 3E0293EE
	v_mul_f32_e32 v45, 0x3e0293ee, v127                        // 00000000230C: 105AFEFF 3E0293EE
	s_waitcnt vmcnt(1)                                         // 000000002314: BF8907F7
	v_mul_f32_e32 v46, 0x3e0293ee, v128                        // 000000002318: 105D00FF 3E0293EE
	v_mul_f32_e32 v47, 0x3e0293ee, v129                        // 000000002320: 105F02FF 3E0293EE
	v_mul_f32_e32 v72, 0x3e0293ee, v130                        // 000000002328: 109104FF 3E0293EE
	v_mul_f32_e32 v73, 0x3e0293ee, v131                        // 000000002330: 109306FF 3E0293EE
	s_waitcnt vmcnt(0)                                         // 000000002338: BF8903F7
	v_mul_f32_e32 v4, 0x3e0293ee, v4                           // 00000000233C: 100808FF 3E0293EE
	v_mul_f32_e32 v5, 0x3e0293ee, v5                           // 000000002344: 100A0AFF 3E0293EE
	v_mul_f32_e32 v6, 0x3e0293ee, v6                           // 00000000234C: 100C0CFF 3E0293EE
	v_mul_f32_e32 v7, 0x3e0293ee, v7                           // 000000002354: 100E0EFF 3E0293EE
	v_cvt_f16_f32_e32 v22.l, v22                               // 00000000235C: 7E2C1516
	v_bfe_u32 v20, v20, 0, 16                                  // 000000002360: D6100014 02410114
	v_cvt_f16_f32_e32 v23.l, v23                               // 000000002368: 7E2E1517
	v_bfe_u32 v21, v21, 0, 16                                  // 00000000236C: D6100015 02410115
	v_lshl_add_u32 v87, v39, 16, v38                           // 000000002374: D6460057 04992127
	v_bfe_u32 v22, v22, 0, 16                                  // 00000000237C: D6100016 02410116
	v_cvt_f16_f32_e32 v37.l, v37                               // 000000002384: 7E4A1525
	v_bfe_u32 v23, v23, 0, 16                                  // 000000002388: D6100017 02410117
	v_lshl_add_u32 v40, v40, 16, v33                           // 000000002390: D6460028 04852128
	v_cvt_f16_f32_e32 v33.l, v41                               // 000000002398: 7E421529
	v_lshl_add_u32 v41, v35, 16, v32                           // 00000000239C: D6460029 04812123
	v_cvt_f16_f32_e32 v32.l, v42                               // 0000000023A4: 7E40152A
	v_bfe_u32 v35, v37, 0, 16                                  // 0000000023A8: D6100023 02410125
	v_cvt_f16_f32_e32 v37.l, v43                               // 0000000023B0: 7E4A152B
	v_bfe_u32 v33, v33, 0, 16                                  // 0000000023B4: D6100021 02410121
	v_lshl_add_u32 v42, v14, 16, v34                           // 0000000023BC: D646002A 0489210E
	v_cvt_f16_f32_e32 v14.l, v44                               // 0000000023C4: 7E1C152C
	v_bfe_u32 v32, v32, 0, 16                                  // 0000000023C8: D6100020 02410120
	v_cvt_f16_f32_e32 v34.l, v45                               // 0000000023D0: 7E44152D
	v_bfe_u32 v37, v37, 0, 16                                  // 0000000023D4: D6100025 02410125
	v_lshl_add_u32 v43, v36, 16, v12                           // 0000000023DC: D646002B 04312124
	v_cvt_f16_f32_e32 v12.l, v46                               // 0000000023E4: 7E18152E
	v_bfe_u32 v14, v14, 0, 16                                  // 0000000023E8: D610000E 0241010E
	v_cvt_f16_f32_e32 v36.l, v47                               // 0000000023F0: 7E48152F
	v_bfe_u32 v34, v34, 0, 16                                  // 0000000023F4: D6100022 02410122
	v_lshl_add_u32 v44, v15, 16, v13                           // 0000000023FC: D646002C 0435210F
	v_cvt_f16_f32_e32 v13.l, v72                               // 000000002404: 7E1A1548
	v_bfe_u32 v12, v12, 0, 16                                  // 000000002408: D610000C 0241010C
	v_cvt_f16_f32_e32 v15.l, v73                               // 000000002410: 7E1E1549
	v_bfe_u32 v36, v36, 0, 16                                  // 000000002414: D6100024 02410124
	v_lshl_add_u32 v45, v17, 16, v16                           // 00000000241C: D646002D 04412111
	v_cvt_f16_f32_e32 v4.l, v4                                 // 000000002424: 7E081504
	v_bfe_u32 v13, v13, 0, 16                                  // 000000002428: D610000D 0241010D
	v_cvt_f16_f32_e32 v5.l, v5                                 // 000000002430: 7E0A1505
	v_bfe_u32 v15, v15, 0, 16                                  // 000000002434: D610000F 0241010F
	v_lshl_add_u32 v46, v19, 16, v18                           // 00000000243C: D646002E 04492113
	v_cvt_f16_f32_e32 v6.l, v6                                 // 000000002444: 7E0C1506
	v_bfe_u32 v4, v4, 0, 16                                    // 000000002448: D6100004 02410104
	v_cvt_f16_f32_e32 v7.l, v7                                 // 000000002450: 7E0E1507
	v_bfe_u32 v5, v5, 0, 16                                    // 000000002454: D6100005 02410105
	v_lshl_add_u32 v47, v21, 16, v20                           // 00000000245C: D646002F 04512115
	v_bfe_u32 v6, v6, 0, 16                                    // 000000002464: D6100006 02410106
	v_lshl_add_u32 v16, v23, 16, v22                           // 00000000246C: D6460010 04592117
	v_lshl_add_u32 v17, v33, 16, v35                           // 000000002474: D6460011 048D2121
	v_lshl_add_u32 v18, v37, 16, v32                           // 00000000247C: D6460012 04812125
	v_lshl_add_u32 v19, v34, 16, v14                           // 000000002484: D6460013 04392122
	v_lshl_add_u32 v20, v36, 16, v12                           // 00000000248C: D6460014 04312124
	v_lshl_add_u32 v21, v15, 16, v13                           // 000000002494: D6460015 0435210F
	v_lshl_add_u32 v22, v5, 16, v4                             // 00000000249C: D6460016 04112105
	v_bfe_u32 v4, v7, 0, 16                                    // 0000000024A4: D6100004 02410107
	scratch_store_b32 off, v8, off offset:44                   // 0000000024AC: DC69002C 007C0800
	v_lshl_add_u32 v23, v4, 16, v6                             // 0000000024B4: D6460017 04192104
	scratch_store_b32 off, v9, off offset:48                   // 0000000024BC: DC690030 007C0900
	v_mov_b32_e32 v8, 0                                        // 0000000024C4: 7E100280
	v_mov_b32_e32 v5, 0xff61b1e6                               // 0000000024C8: 7E0A02FF FF61B1E6
	scratch_load_b32 v4, off, off offset:48                    // 0000000024D0: DC510030 047C0000
	scratch_load_b32 v6, off, off offset:44                    // 0000000024D8: DC51002C 067C0000
	scratch_store_b32 off, v10, off offset:40                  // 0000000024E0: DC690028 007C0A00
	s_waitcnt vmcnt(0)                                         // 0000000024E8: BF8903F7
	v_lshl_add_u32 v136, v4, 16, v6                            // 0000000024EC: D6460088 04192104
	scratch_load_b32 v4, off, off offset:68                    // 0000000024F4: DC510044 047C0000
	scratch_load_b32 v6, off, off offset:40                    // 0000000024FC: DC510028 067C0000
	s_waitcnt vmcnt(1)                                         // 000000002504: BF8907F7
	.long 0xd700080a                                           // 000000002508: D700080A
	v_cndmask_b32_e32 v1, s14, v4, vcc_lo                      // 00000000250C: 0202080E
	s_waitcnt vmcnt(0)                                         // 000000002510: BF8903F7
	v_lshl_add_u32 v137, v11, 16, v6                           // 000000002514: D6460089 0419210B
	s_waitcnt lgkmcnt(0)                                       // 00000000251C: BF89FC07
	s_delay_alu instid0(VALU_DEP_2)                            // 000000002520: BF870002
	v_add_co_ci_u32_e64 v11, s8, v3, v1, s8                    // 000000002524: D520080B 00220303
	s_delay_alu instid0(VALU_DEP_1)                            // 00000000252C: BF870001
	v_mov_b32_e32 v6, v10                                      // 000000002530: 7E0C030A
	v_mov_b32_e32 v7, v11                                      // 000000002534: 7E0E030B
	global_load_b32 v3, v[10:11], off                          // 000000002538: DC520000 037C000A
	global_load_b32 v4, v[6:7], off offset:4                   // 000000002540: DC520004 047C0006
	s_waitcnt vmcnt(1)                                         // 000000002548: BF8907F7
	scratch_store_b32 off, v3, off offset:36                   // 00000000254C: DC690024 007C0300
	s_waitcnt vmcnt(0)                                         // 000000002554: BF8903F7
	scratch_store_b32 off, v4, off offset:32                   // 000000002558: DC690020 007C0400
	scratch_load_b32 v3, off, off offset:36                    // 000000002560: DC510024 037C0000
	s_waitcnt vmcnt(0)                                         // 000000002568: BF8903F7
	v_readlane_b32 s8, v3, 0                                   // 00000000256C: D7600008 00010103
	scratch_load_b32 v3, off, off offset:32                    // 000000002574: DC510020 037C0000
	s_mul_i32 s9, s8, s12                                      // 00000000257C: 96090C08
	s_mul_hi_u32 s8, s8, 0x8000                                // 000000002580: 9688FF08 00008000
	s_waitcnt vmcnt(0)                                         // 000000002588: BF8903F7
	v_readlane_b32 s10, v3, 0                                  // 00000000258C: D760000A 00010103
	scratch_load_b32 v3, off, off offset:56                    // 000000002594: DC510038 037C0000
	v_cndmask_b32_e64 v4, 0, 4, s36                            // 00000000259C: D5010004 009108FF 00000000
	v_cndmask_b32_e64 v6, 3, 7, s36                            // 0000000025A8: D5010006 00910EFF 00000003
	v_cndmask_b32_e64 v7, 6, 2, s36                            // 0000000025B4: D5010007 009104FF 00000006
	v_mov_b32_e32 v9, s25                                      // 0000000025C0: 7E120219
	s_mul_i32 s11, s10, s12                                    // 0000000025C4: 960B0C0A
	v_mov_b32_e32 v10, s11                                     // 0000000025C8: 7E14020B
	v_mov_b32_e32 v11, s9                                      // 0000000025CC: 7E160209
	v_mov_b32_e32 v12, 0                                       // 0000000025D0: 7E180280
	s_mul_hi_u32 s9, s10, 0x8000                               // 0000000025D4: 9689FF0A 00008000
	v_mov_b32_e32 v13, s9                                      // 0000000025DC: 7E1A0209
	v_mov_b32_e32 v14, s8                                      // 0000000025E0: 7E1C0208
	s_delay_alu instid0(VALU_DEP_4)                            // 0000000025E4: BF870004
	v_cndmask_b32_e64 v10, v11, v10, s6                        // 0000000025E8: D501000A 001A150B
	v_cndmask_b32_e64 v11, 7, 3, s36                           // 0000000025F0: D501000B 009106FF 00000007
	v_cndmask_b32_e64 v15, 1, 5, s36                           // 0000000025FC: D501000F 00910AFF 00000001
	v_cndmask_b32_e64 v32, 2, 6, s36                           // 000000002608: D5010020 00910CFF 00000002
	v_cndmask_b32_e64 v13, v14, v13, s6                        // 000000002614: D501000D 001A1B0E
	v_cndmask_b32_e64 v14, 4, 0, s36                           // 00000000261C: D501000E 009100FF 00000004
	v_cndmask_b32_e64 v33, 5, 1, s36                           // 000000002628: D5010021 009102FF 00000005
	s_waitcnt vmcnt(0)                                         // 000000002634: BF8903F7
	.long 0xd7000803                                           // 000000002638: D7000803
	v_cndmask_b32_e32 v1, s24, v3, vcc_lo                      // 00000000263C: 02020618
	scratch_load_b32 v34, off, off offset:60                   // 000000002640: DC51003C 227C0000
	scratch_load_b32 v35, off, off offset:52                   // 000000002648: DC510034 237C0000
	scratch_load_b32 v36, off, off offset:64                   // 000000002650: DC510040 247C0000
	s_waitcnt vmcnt(2)                                         // 000000002658: BF890BF7
	.long 0xd7000a03                                           // 00000000265C: D7000A03
	v_cndmask_b32_e32 v1, v3, v34, vcc_lo                      // 000000002660: 02024503
	s_waitcnt vmcnt(1)                                         // 000000002664: BF8907F7
	v_add_co_ci_u32_e64 v9, s8, v9, v35, s8                    // 000000002668: D5200809 00224709
	scratch_store_b32 off, v4, off offset:72                   // 000000002670: DC690048 007C0400
	s_waitcnt vmcnt(0)                                         // 000000002678: BF8903F7
	.long 0xd7000804                                           // 00000000267C: D7000804
	v_cndmask_b32_e32 v1, v3, v36, vcc_lo                      // 000000002680: 02024903
	v_add_co_ci_u32_e64 v9, s10, v9, v12, s10                  // 000000002684: D5200A09 002A1909
	.long 0xd7000a22                                           // 00000000268C: D7000A22
	v_cndmask_b32_e32 v1, v3, v10, vcc_lo                      // 000000002690: 02021503
	s_delay_alu instid0(VALU_DEP_3) | instskip(NEXT) | instid1(VALU_DEP_3)// 000000002694: BF870193
	.long 0xd7001424                                           // 000000002698: D7001424
	v_cndmask_b32_e32 v1, v4, v10, vcc_lo                      // 00000000269C: 02021504
	v_add_co_ci_u32_e64 v3, s8, v9, v12, s8                    // 0000000026A0: D5200803 00221909
	s_delay_alu instid0(VALU_DEP_3)                            // 0000000026A8: BF870003
	v_add_co_ci_u32_e64 v35, s8, v9, v13, s10                  // 0000000026AC: D5200823 002A1B09
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_3)      // 0000000026B4: BF870182
	v_add_co_ci_u32_e64 v37, s8, v3, v13, s20                  // 0000000026B8: D5200825 00521B03
	global_load_b128 v[72:75], v[34:35], off                   // 0000000026C0: DC5E0000 487C0022
	global_load_b128 v[36:39], v[36:37], off                   // 0000000026C8: DC5E0000 247C0024
	scratch_store_b32 off, v6, off offset:80                   // 0000000026D0: DC690050 007C0600
	scratch_store_b32 off, v7, off offset:84                   // 0000000026D8: DC690054 007C0700
	scratch_store_b32 off, v11, off offset:76                  // 0000000026E0: DC69004C 007C0B00
	s_waitcnt vmcnt(0)                                         // 0000000026E8: BF8903F7
	v_mov_b32_e32 v88, v8                                      // 0000000026EC: 7EB00308
	v_mov_b32_e32 v89, v8                                      // 0000000026F0: 7EB20308
	v_mov_b32_e32 v90, v8                                      // 0000000026F4: 7EB40308
	v_mov_b32_e32 v91, v8                                      // 0000000026F8: 7EB60308
	v_mov_b32_e32 v92, v8                                      // 0000000026FC: 7EB80308
	v_mov_b32_e32 v93, v8                                      // 000000002700: 7EBA0308
	v_mov_b32_e32 v94, v8                                      // 000000002704: 7EBC0308
	v_mov_b32_e32 v95, v8                                      // 000000002708: 7EBE0308
	v_mov_b32_e32 v96, v8                                      // 00000000270C: 7EC00308
	v_mov_b32_e32 v97, v8                                      // 000000002710: 7EC20308
	v_mov_b32_e32 v98, v8                                      // 000000002714: 7EC40308
	v_mov_b32_e32 v99, v8                                      // 000000002718: 7EC60308
	v_mov_b32_e32 v100, v8                                     // 00000000271C: 7EC80308
	v_mov_b32_e32 v101, v8                                     // 000000002720: 7ECA0308
	v_mov_b32_e32 v102, v8                                     // 000000002724: 7ECC0308
	v_mov_b32_e32 v103, v8                                     // 000000002728: 7ECE0308
	v_mov_b32_e32 v104, v8                                     // 00000000272C: 7ED00308
	v_mov_b32_e32 v105, v8                                     // 000000002730: 7ED20308
	v_mov_b32_e32 v106, v8                                     // 000000002734: 7ED40308
	v_mov_b32_e32 v107, v8                                     // 000000002738: 7ED60308
	v_mov_b32_e32 v108, v8                                     // 00000000273C: 7ED80308
	v_mov_b32_e32 v109, v8                                     // 000000002740: 7EDA0308
	v_mov_b32_e32 v110, v8                                     // 000000002744: 7EDC0308
	v_mov_b32_e32 v111, v8                                     // 000000002748: 7EDE0308
	v_mov_b32_e32 v112, v8                                     // 00000000274C: 7EE00308
	v_mov_b32_e32 v113, v8                                     // 000000002750: 7EE20308
	v_mov_b32_e32 v114, v8                                     // 000000002754: 7EE40308
	v_mov_b32_e32 v115, v8                                     // 000000002758: 7EE60308
	v_mov_b32_e32 v116, v8                                     // 00000000275C: 7EE80308
	v_mov_b32_e32 v117, v8                                     // 000000002760: 7EEA0308
	v_mov_b32_e32 v118, v8                                     // 000000002764: 7EEC0308
	v_mov_b32_e32 v119, v8                                     // 000000002768: 7EEE0308
	v_mov_b32_e32 v120, v8                                     // 00000000276C: 7EF00308
	v_mov_b32_e32 v121, v8                                     // 000000002770: 7EF20308
	v_mov_b32_e32 v122, v8                                     // 000000002774: 7EF40308
	v_mov_b32_e32 v123, v8                                     // 000000002778: 7EF60308
	v_mov_b32_e32 v124, v8                                     // 00000000277C: 7EF80308
	v_mov_b32_e32 v125, v8                                     // 000000002780: 7EFA0308
	v_mov_b32_e32 v126, v8                                     // 000000002784: 7EFC0308
	v_mov_b32_e32 v127, v8                                     // 000000002788: 7EFE0308
	v_mov_b32_e32 v128, v8                                     // 00000000278C: 7F000308
	v_mov_b32_e32 v129, v8                                     // 000000002790: 7F020308
	v_mov_b32_e32 v130, v8                                     // 000000002794: 7F040308
	v_mov_b32_e32 v131, v8                                     // 000000002798: 7F060308
	v_mov_b32_e32 v132, v8                                     // 00000000279C: 7F080308
	v_mov_b32_e32 v133, v8                                     // 0000000027A0: 7F0A0308
	v_mov_b32_e32 v134, v8                                     // 0000000027A4: 7F0C0308
	v_mov_b32_e32 v135, v8                                     // 0000000027A8: 7F0E0308
	v_mov_b32_e32 v144, v8                                     // 0000000027AC: 7F200308
	v_mov_b32_e32 v145, v8                                     // 0000000027B0: 7F220308
	v_mov_b32_e32 v146, v8                                     // 0000000027B4: 7F240308
	v_mov_b32_e32 v147, v8                                     // 0000000027B8: 7F260308
	v_mov_b32_e32 v148, v8                                     // 0000000027BC: 7F280308
	v_mov_b32_e32 v149, v8                                     // 0000000027C0: 7F2A0308
	v_mov_b32_e32 v150, v8                                     // 0000000027C4: 7F2C0308
	v_mov_b32_e32 v151, v8                                     // 0000000027C8: 7F2E0308
	v_mov_b32_e32 v152, v8                                     // 0000000027CC: 7F300308
	v_mov_b32_e32 v153, v8                                     // 0000000027D0: 7F320308
	v_mov_b32_e32 v154, v8                                     // 0000000027D4: 7F340308
	v_mov_b32_e32 v155, v8                                     // 0000000027D8: 7F360308
	v_mov_b32_e32 v156, v8                                     // 0000000027DC: 7F380308
	v_mov_b32_e32 v157, v8                                     // 0000000027E0: 7F3A0308
	v_mov_b32_e32 v158, v8                                     // 0000000027E4: 7F3C0308
	v_mov_b32_e32 v159, v8                                     // 0000000027E8: 7F3E0308
	s_cmp_lt_i32 s4, s5                                        // 0000000027EC: BF040504
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000027F0: BF870009
	s_cbranch_scc0 972                                         // 0000000027F4: BFA103CC <g_ink_attention_flash2_far+0x2728>
	s_mov_b64 s[8:9], exec                                     // 0000000027F8: BE88017E
	s_and_b64 s[10:11], s[0:1], s[8:9]                         // 0000000027FC: 8B8A0800
	s_cbranch_scc0 23                                          // 000000002800: BFA10017 <g_ink_attention_flash2_far+0x1860>
	v_and_b32_e32 v3, 31, v2                                   // 000000002804: 3606049F
	s_delay_alu instid0(VALU_DEP_1)                            // 000000002808: BF870001
	v_lshrrev_b32_e32 v3, 2, v3                                // 00000000280C: 32060682
	v_lshrrev_b32_e32 v4, 5, v2                                // 000000002810: 32080485
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000002814: BF870101
	v_mad_u32_u24 v3, v4, 0x44, v3                             // 000000002818: D60B0003 040DFF04 00000044
	v_and_b32_e32 v4, 31, v2                                   // 000000002824: 3608049F
	s_delay_alu instid0(VALU_DEP_1)                            // 000000002828: BF870001
	v_and_b32_e32 v4, 3, v4                                    // 00000000282C: 36080883
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_3)      // 000000002830: BF870181
	v_mad_u32_u24 v3, v4, 17, v3                               // 000000002834: D60B0003 040DFF04 00000011
	s_delay_alu instid0(VALU_DEP_1)                            // 000000002840: BF870001
	v_lshlrev_b32_e32 v3, 4, v3                                // 000000002844: 30060684
	s_waitcnt vmcnt(0)                                         // 000000002848: BF8903F7
	ds_store_b128 v3, v[72:75]                                 // 00000000284C: DB7C0000 00004803
	ds_store_b128 v3, v[36:39] offset:128                      // 000000002854: DB7C0080 00002403
	s_branch 164                                               // 00000000285C: BFA000A4 <g_ink_attention_flash2_far+0x1af0>
	s_and_b64 s[8:9], s[16:17], s[8:9]                         // 000000002860: 8B880810
	s_cbranch_scc0 162                                         // 000000002864: BFA100A2 <g_ink_attention_flash2_far+0x1af0>
	v_mov_b32_e32 v3, 8                                        // 000000002868: 7E060288
	v_lshrrev_b32_e32 v4, 5, v2                                // 00000000286C: 32080485
	s_waitcnt vmcnt(0)                                         // 000000002870: BF8903F7
	v_perm_b32 v6, v72, v36, 0x1000504                         // 000000002874: D6440006 03FE4948 01000504
	v_perm_b32 v7, v74, v38, 0x1000504                         // 000000002880: D6440007 03FE4D4A 01000504
	v_perm_b32 v9, v72, v36, 0x3020706                         // 00000000288C: D6440009 03FE4948 03020706
	v_perm_b32 v10, v74, v38, 0x3020706                        // 000000002898: D644000A 03FE4D4A 03020706
	v_sub_nc_u32_e32 v3, v4, v3                                // 0000000028A4: 4C060704
	v_perm_b32 v4, v73, v37, 0x1000504                         // 0000000028A8: D6440004 03FE4B49 01000504
	v_cndmask_b32_e64 v11, v6, v7, s36                         // 0000000028B4: D501000B 00920F06
	v_perm_b32 v12, v75, v39, 0x1000504                        // 0000000028BC: D644000C 03FE4F4B 01000504
	v_cndmask_b32_e64 v13, v9, v10, s36                        // 0000000028C8: D501000D 00921509
	v_cndmask_b32_e64 v6, v7, v6, s36                          // 0000000028D0: D5010006 00920D07
	v_cndmask_b32_e64 v7, v10, v9, s36                         // 0000000028D8: D5010007 0092130A
	v_cndmask_b32_e64 v3, 0, v3, s16                           // 0000000028E0: D5010003 00420680
	v_and_b32_e32 v9, 31, v2                                   // 0000000028E8: 3612049F
	v_cndmask_b32_e64 v10, v4, v12, s36                        // 0000000028EC: D501000A 00921904
	v_perm_b32 v34, v73, v37, 0x3020706                        // 0000000028F4: D6440022 03FE4B49 03020706
	v_perm_b32 v35, v75, v39, 0x3020706                        // 000000002900: D6440023 03FE4F4B 03020706
	v_cndmask_b32_e64 v4, v12, v4, s36                         // 00000000290C: D5010004 0092090C
	v_and_b32_e32 v9, 15, v9                                   // 000000002914: 3612128F
	s_delay_alu instid0(VALU_DEP_3) | instid1(VALU_DEP_4)      // 000000002918: BF870203
	v_cndmask_b32_e64 v12, v34, v35, s36                       // 00000000291C: D501000C 00924722
	v_cndmask_b32_e64 v34, v35, v34, s36                       // 000000002924: D5010022 00924523
	s_delay_alu instid0(VALU_DEP_3)                            // 00000000292C: BF870003
	v_mad_u32_u24 v3, v3, 0x140, v9                            // 000000002930: D60B0003 0425FF03 00000140
	s_waitcnt_vscnt null, 0x0                                  // 00000000293C: BC7C0000
	scratch_load_b32 v9, off, off offset:72                    // 000000002940: DC510048 097C0000
	scratch_load_b32 v35, off, off offset:80                   // 000000002948: DC510050 237C0000
	scratch_load_b32 v36, off, off offset:84                   // 000000002950: DC510054 247C0000
	scratch_load_b32 v37, off, off offset:76                   // 000000002958: DC51004C 257C0000
	v_mad_u32_u24 v38, v15, 20, v3                             // 000000002960: D60B0026 040DFF0F 00000014
	v_and_b32_e32 v39, 31, v2                                  // 00000000296C: 364E049F
	v_mad_u32_u24 v72, v32, 20, v3                             // 000000002970: D60B0048 040DFF20 00000014
	v_and_b32_e32 v73, 31, v2                                  // 00000000297C: 3692049F
	v_mad_u32_u24 v74, v14, 20, v3                             // 000000002980: D60B004A 040DFF0E 00000014
	v_and_b32_e32 v75, 31, v2                                  // 00000000298C: 3696049F
	v_lshrrev_b32_e32 v39, 4, v39                              // 000000002990: 324E4E84
	v_mad_u32_u24 v76, v33, 20, v3                             // 000000002994: D60B004C 040DFF21 00000014
	v_lshrrev_b32_e32 v73, 4, v73                              // 0000000029A0: 32929284
	v_and_b32_e32 v77, 31, v2                                  // 0000000029A4: 369A049F
	v_lshrrev_b32_e32 v75, 4, v75                              // 0000000029A8: 32969684
	v_mad_u32_u24 v38, v39, 0xa0, v38                          // 0000000029AC: D60B0026 0499FF27 000000A0
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 0000000029B8: BF870214
	v_mad_u32_u24 v39, v73, 0xa0, v72                          // 0000000029BC: D60B0027 0521FF49 000000A0
	v_lshrrev_b32_e32 v72, 4, v77                              // 0000000029C8: 32909A84
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 0000000029CC: BF870214
	v_mad_u32_u24 v73, v75, 0xa0, v74                          // 0000000029D0: D60B0049 0529FF4B 000000A0
	v_lshlrev_b32_e32 v38, 2, v38                              // 0000000029DC: 304C4C82
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 0000000029E0: BF870214
	v_lshlrev_b32_e32 v39, 2, v39                              // 0000000029E4: 304E4E82
	v_mad_u32_u24 v72, v72, 0xa0, v76                          // 0000000029E8: D60B0048 0531FF48 000000A0
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_2)// 0000000029F4: BF870114
	v_lshlrev_b32_e32 v73, 2, v73                              // 0000000029F8: 30929282
	v_lshlrev_b32_e32 v72, 2, v72                              // 0000000029FC: 30909082
	s_waitcnt vmcnt(3)                                         // 000000002A00: BF890FF7
	v_mad_u32_u24 v9, v9, 20, v3                               // 000000002A04: D60B0009 040DFF09 00000014
	v_and_b32_e32 v74, 31, v2                                  // 000000002A10: 3694049F
	s_waitcnt vmcnt(2)                                         // 000000002A14: BF890BF7
	v_mad_u32_u24 v35, v35, 20, v3                             // 000000002A18: D60B0023 040DFF23 00000014
	v_and_b32_e32 v75, 31, v2                                  // 000000002A24: 3696049F
	s_waitcnt vmcnt(1)                                         // 000000002A28: BF8907F7
	v_mad_u32_u24 v36, v36, 20, v3                             // 000000002A2C: D60B0024 040DFF24 00000014
	v_and_b32_e32 v76, 31, v2                                  // 000000002A38: 3698049F
	v_lshrrev_b32_e32 v74, 4, v74                              // 000000002A3C: 32949484
	s_waitcnt vmcnt(0)                                         // 000000002A40: BF8903F7
	v_mad_u32_u24 v3, v37, 20, v3                              // 000000002A44: D60B0003 040DFF25 00000014
	v_lshrrev_b32_e32 v37, 4, v75                              // 000000002A50: 324A9684
	v_and_b32_e32 v75, 31, v2                                  // 000000002A54: 3696049F
	v_lshrrev_b32_e32 v76, 4, v76                              // 000000002A58: 32989884
	v_mad_u32_u24 v9, v74, 0xa0, v9                            // 000000002A5C: D60B0009 0425FF4A 000000A0
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000002A68: BF870214
	v_mad_u32_u24 v35, v37, 0xa0, v35                          // 000000002A6C: D60B0023 048DFF25 000000A0
	v_lshrrev_b32_e32 v37, 4, v75                              // 000000002A78: 324A9684
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000002A7C: BF870214
	v_mad_u32_u24 v36, v76, 0xa0, v36                          // 000000002A80: D60B0024 0491FF4C 000000A0
	v_lshlrev_b32_e32 v9, 2, v9                                // 000000002A8C: 30121282
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000002A90: BF870214
	v_lshlrev_b32_e32 v35, 2, v35                              // 000000002A94: 30464682
	v_mad_u32_u24 v3, v37, 0xa0, v3                            // 000000002A98: D60B0003 040DFF25 000000A0
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_1) | instid1(VALU_DEP_2)// 000000002AA4: BF870124
	v_lshlrev_b32_e32 v36, 2, v36                              // 000000002AA8: 30484882
	ds_store_b32 v9, v11 offset:8704                           // 000000002AAC: D8342200 00000B09
	v_lshlrev_b32_e32 v3, 2, v3                                // 000000002AB4: 30060682
	ds_store_b32 v38, v13 offset:8704                          // 000000002AB8: D8342200 00000D26
	ds_store_b32 v39, v10 offset:8704                          // 000000002AC0: D8342200 00000A27
	ds_store_b32 v35, v12 offset:8704                          // 000000002AC8: D8342200 00000C23
	ds_store_b32 v73, v6 offset:8704                           // 000000002AD0: D8342200 00000649
	ds_store_b32 v72, v7 offset:8704                           // 000000002AD8: D8342200 00000748
	ds_store_b32 v36, v4 offset:8704                           // 000000002AE0: D8342200 00000424
	ds_store_b32 v3, v34 offset:8704                           // 000000002AE8: D8342200 00002203
	s_waitcnt lgkmcnt(0)                                       // 000000002AF0: BF89FC07
	s_barrier                                                  // 000000002AF4: BFBD0000
	s_add_u32 s4, s4, 1                                        // 000000002AF8: 80048104
	s_min_i32 s8, s4, s13                                      // 000000002AFC: 89080D04
	v_mov_b32_e32 v3, s8                                       // 000000002B00: 7E060208
	s_waitcnt_vscnt null, 0x0                                  // 000000002B04: BC7C0000
	scratch_load_b32 v4, off, off offset:68                    // 000000002B08: DC510044 047C0000
	v_mov_b32_e32 v6, s15                                      // 000000002B10: 7E0C020F
	v_lshlrev_b32_e32 v7, 3, v3                                // 000000002B14: 300E0683
	v_lshrrev_b32_e32 v3, 29, v3                               // 000000002B18: 3206069D
	s_waitcnt vmcnt(0)                                         // 000000002B1C: BF8903F7
	.long 0xd7000804                                           // 000000002B20: D7000804
	v_cndmask_b32_e32 v1, s14, v4, vcc_lo                      // 000000002B24: 0202080E
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_4)      // 000000002B28: BF870201
	v_add_co_ci_u32_e64 v6, s8, v6, v1, s8                     // 000000002B2C: D5200806 00220306
	s_delay_alu instid0(VALU_DEP_4)                            // 000000002B34: BF870004
	.long 0xd700080a                                           // 000000002B38: D700080A
	v_cndmask_b32_e32 v1, v4, v7, vcc_lo                       // 000000002B3C: 02020F04
	s_nop 3                                                    // 000000002B40: BF800003
	v_add_co_ci_u32_e64 v11, s8, v6, v3, s8                    // 000000002B44: D520080B 00220706
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000002B4C: BF870101
	v_mov_b32_e32 v6, v10                                      // 000000002B50: 7E0C030A
	v_mov_b32_e32 v7, v11                                      // 000000002B54: 7E0E030B
	global_load_b32 v3, v[10:11], off                          // 000000002B58: DC520000 037C000A
	global_load_b32 v4, v[6:7], off offset:4                   // 000000002B60: DC520004 047C0006
	s_waitcnt vmcnt(1)                                         // 000000002B68: BF8907F7
	v_readlane_b32 s8, v3, 0                                   // 000000002B6C: D7600008 00010103
	s_waitcnt vmcnt(0)                                         // 000000002B74: BF8903F7
	v_readlane_b32 s9, v4, 0                                   // 000000002B78: D7600009 00010104
	scratch_load_b32 v3, off, off offset:56                    // 000000002B80: DC510038 037C0000
	v_mov_b32_e32 v4, s25                                      // 000000002B88: 7E080219
	v_mov_b32_e32 v6, 0                                        // 000000002B8C: 7E0C0280
	s_mul_i32 s10, s8, s12                                     // 000000002B90: 960A0C08
	s_mul_i32 s11, s9, s12                                     // 000000002B94: 960B0C09
	v_mov_b32_e32 v7, s11                                      // 000000002B98: 7E0E020B
	v_mov_b32_e32 v9, s10                                      // 000000002B9C: 7E12020A
	s_mul_hi_u32 s8, s8, 0x8000                                // 000000002BA0: 9688FF08 00008000
	s_mul_hi_u32 s9, s9, 0x8000                                // 000000002BA8: 9689FF09 00008000
	v_mov_b32_e32 v10, s9                                      // 000000002BB0: 7E140209
	v_mov_b32_e32 v11, s8                                      // 000000002BB4: 7E160208
	s_delay_alu instid0(VALU_DEP_3) | instid1(VALU_DEP_4)      // 000000002BB8: BF870203
	v_cndmask_b32_e64 v7, v9, v7, s6                           // 000000002BBC: D5010007 001A0F09
	v_and_b32_e32 v9, 31, v2                                   // 000000002BC4: 3612049F
	s_delay_alu instid0(VALU_DEP_3) | instid1(VALU_DEP_4)      // 000000002BC8: BF870203
	v_cndmask_b32_e64 v10, v11, v10, s6                        // 000000002BCC: D501000A 001A150B
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000002BD4: BF870092
	v_and_b32_e32 v9, 15, v9                                   // 000000002BD8: 3612128F
	v_mul_u32_u24_e32 v9, 0x110, v9                            // 000000002BDC: 161212FF 00000110
	ds_load_b128 v[72:75], v9                                  // 000000002BE4: DBFC0000 48000009
	ds_load_b128 v[76:79], v9 offset:16                        // 000000002BEC: DBFC0010 4C000009
	ds_load_b128 v[160:163], v9 offset:4352                    // 000000002BF4: DBFC1100 A0000009
	ds_load_b128 v[164:167], v9 offset:4368                    // 000000002BFC: DBFC1110 A4000009
	s_waitcnt lgkmcnt(2)                                       // 000000002C04: BF89FC27
	v_wmma_f32_16x16x16_f16 v[168:175], v[72:79], v[136:143], 0// 000000002C08: CC4040A8 1A031148
	ds_load_b128 v[72:75], v9 offset:32                        // 000000002C10: DBFC0020 48000009
	s_waitcnt lgkmcnt(1)                                       // 000000002C18: BF89FC17
	v_wmma_f32_16x16x16_f16 v[176:183], v[160:167], v[136:143], 0// 000000002C1C: CC4040B0 1A0311A0
	ds_load_b128 v[76:79], v9 offset:48                        // 000000002C24: DBFC0030 4C000009
	ds_load_b128 v[160:163], v9 offset:4384                    // 000000002C2C: DBFC1120 A0000009
	ds_load_b128 v[164:167], v9 offset:4400                    // 000000002C34: DBFC1130 A4000009
	ds_load_b128 v[184:187], v9 offset:64                      // 000000002C3C: DBFC0040 B8000009
	ds_load_b128 v[188:191], v9 offset:80                      // 000000002C44: DBFC0050 BC000009
	s_waitcnt lgkmcnt(4)                                       // 000000002C4C: BF89FC47
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 000000002C50: BF870142
	v_wmma_f32_16x16x16_f16 v[168:175], v[72:79], v[24:31], v[168:175]// 000000002C54: CC4040A8 1EA23148
	ds_load_b128 v[72:75], v9 offset:4416                      // 000000002C5C: DBFC1140 48000009
	ds_load_b128 v[76:79], v9 offset:4432                      // 000000002C64: DBFC1150 4C000009
	s_waitcnt lgkmcnt(4)                                       // 000000002C6C: BF89FC47
	v_wmma_f32_16x16x16_f16 v[176:183], v[160:167], v[24:31], v[176:183]// 000000002C70: CC4040B0 1EC231A0
	ds_load_b128 v[160:163], v9 offset:96                      // 000000002C78: DBFC0060 A0000009
	ds_load_b128 v[164:167], v9 offset:112                     // 000000002C80: DBFC0070 A4000009
	s_waitcnt lgkmcnt(4)                                       // 000000002C88: BF89FC47
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 000000002C8C: BF870142
	v_wmma_f32_16x16x16_f16 v[168:175], v[184:191], v[48:55], v[168:175]// 000000002C90: CC4040A8 1EA261B8
	ds_load_b128 v[184:187], v9 offset:4448                    // 000000002C98: DBFC1160 B8000009
	ds_load_b128 v[188:191], v9 offset:4464                    // 000000002CA0: DBFC1170 BC000009
	s_waitcnt lgkmcnt(4)                                       // 000000002CA8: BF89FC47
	v_wmma_f32_16x16x16_f16 v[176:183], v[72:79], v[48:55], v[176:183]// 000000002CAC: CC4040B0 1EC26148
	ds_load_b128 v[72:75], v9 offset:128                       // 000000002CB4: DBFC0080 48000009
	ds_load_b128 v[76:79], v9 offset:144                       // 000000002CBC: DBFC0090 4C000009
	s_waitcnt lgkmcnt(4)                                       // 000000002CC4: BF89FC47
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 000000002CC8: BF870142
	v_wmma_f32_16x16x16_f16 v[168:175], v[160:167], v[64:71], v[168:175]// 000000002CCC: CC4040A8 1EA281A0
	ds_load_b128 v[160:163], v9 offset:4480                    // 000000002CD4: DBFC1180 A0000009
	ds_load_b128 v[164:167], v9 offset:4496                    // 000000002CDC: DBFC1190 A4000009
	s_waitcnt lgkmcnt(4)                                       // 000000002CE4: BF89FC47
	v_wmma_f32_16x16x16_f16 v[176:183], v[184:191], v[64:71], v[176:183]// 000000002CE8: CC4040B0 1EC281B8
	ds_load_b128 v[184:187], v9 offset:160                     // 000000002CF0: DBFC00A0 B8000009
	ds_load_b128 v[188:191], v9 offset:176                     // 000000002CF8: DBFC00B0 BC000009
	s_waitcnt lgkmcnt(4)                                       // 000000002D00: BF89FC47
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 000000002D04: BF870142
	v_wmma_f32_16x16x16_f16 v[168:175], v[72:79], v[56:63], v[168:175]// 000000002D08: CC4040A8 1EA27148
	ds_load_b128 v[72:75], v9 offset:4512                      // 000000002D10: DBFC11A0 48000009
	ds_load_b128 v[76:79], v9 offset:4528                      // 000000002D18: DBFC11B0 4C000009
	s_waitcnt lgkmcnt(4)                                       // 000000002D20: BF89FC47
	v_wmma_f32_16x16x16_f16 v[176:183], v[160:167], v[56:63], v[176:183]// 000000002D24: CC4040B0 1EC271A0
	ds_load_b128 v[160:163], v9 offset:192                     // 000000002D2C: DBFC00C0 A0000009
	ds_load_b128 v[164:167], v9 offset:208                     // 000000002D34: DBFC00D0 A4000009
	s_waitcnt lgkmcnt(4)                                       // 000000002D3C: BF89FC47
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 000000002D40: BF870142
	v_wmma_f32_16x16x16_f16 v[168:175], v[184:191], v[80:87], v[168:175]// 000000002D44: CC4040A8 1EA2A1B8
	ds_load_b128 v[184:187], v9 offset:4544                    // 000000002D4C: DBFC11C0 B8000009
	ds_load_b128 v[188:191], v9 offset:4560                    // 000000002D54: DBFC11D0 BC000009
	s_waitcnt lgkmcnt(4)                                       // 000000002D5C: BF89FC47
	v_wmma_f32_16x16x16_f16 v[176:183], v[72:79], v[80:87], v[176:183]// 000000002D60: CC4040B0 1EC2A148
	ds_load_b128 v[72:75], v9 offset:224                       // 000000002D68: DBFC00E0 48000009
	ds_load_b128 v[76:79], v9 offset:240                       // 000000002D70: DBFC00F0 4C000009
	s_waitcnt lgkmcnt(4)                                       // 000000002D78: BF89FC47
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 000000002D7C: BF870142
	v_wmma_f32_16x16x16_f16 v[168:175], v[160:167], v[40:47], v[168:175]// 000000002D80: CC4040A8 1EA251A0
	ds_load_b128 v[160:163], v9 offset:4576                    // 000000002D88: DBFC11E0 A0000009
	ds_load_b128 v[164:167], v9 offset:4592                    // 000000002D90: DBFC11F0 A4000009
	s_waitcnt lgkmcnt(4)                                       // 000000002D98: BF89FC47
	v_wmma_f32_16x16x16_f16 v[176:183], v[184:191], v[40:47], v[176:183]// 000000002D9C: CC4040B0 1EC251B8
	s_waitcnt lgkmcnt(2)                                       // 000000002DA4: BF89FC27
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_1) | instid1(VALU_DEP_2)// 000000002DA8: BF870122
	v_wmma_f32_16x16x16_f16 v[168:175], v[72:79], v[16:23], v[168:175]// 000000002DAC: CC4040A8 1EA22148
	s_waitcnt lgkmcnt(0)                                       // 000000002DB4: BF89FC07
	v_wmma_f32_16x16x16_f16 v[176:183], v[160:167], v[16:23], v[176:183]// 000000002DB8: CC4040B0 1EC221A0
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000002DC0: BF870092
	v_max_f32_e32 v9, 0xff61b1e6, v168                         // 000000002DC4: 201350FF FF61B1E6
	v_max_f32_e32 v9, v9, v169                                 // 000000002DCC: 20135309
	s_delay_alu instid0(VALU_DEP_3)                            // 000000002DD0: BF870003
	v_max_f32_e32 v12, 0xff61b1e6, v176                        // 000000002DD4: 201960FF FF61B1E6
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000002DDC: BF870101
	v_dual_max_f32 v9, v9, v170 :: v_dual_max_f32 v12, v12, v177// 000000002DE0: CA955509 090D630C
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000002DE8: BF870091
	v_dual_max_f32 v9, v9, v171 :: v_dual_max_f32 v12, v12, v178// 000000002DEC: CA955709 090D650C
	v_dual_max_f32 v9, v9, v172 :: v_dual_max_f32 v12, v12, v179// 000000002DF4: CA955909 090D670C
	s_waitcnt vmcnt(0)                                         // 000000002DFC: BF8903F7
	.long 0xd7000803                                           // 000000002E00: D7000803
	v_cndmask_b32_e32 v1, s24, v3, vcc_lo                      // 000000002E04: 02020618
	scratch_load_b32 v11, off, off offset:60                   // 000000002E08: DC51003C 0B7C0000
	scratch_load_b32 v13, off, off offset:52                   // 000000002E10: DC510034 0D7C0000
	v_dual_max_f32 v12, v12, v180 :: v_dual_max_f32 v9, v9, v173// 000000002E18: CA95690C 0C095B09
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000002E20: BF870091
	v_dual_max_f32 v12, v12, v181 :: v_dual_max_f32 v9, v9, v174// 000000002E24: CA956B0C 0C095D09
	v_dual_max_f32 v12, v12, v182 :: v_dual_max_f32 v9, v9, v175// 000000002E2C: CA956D0C 0C095F09
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000002E34: BF870091
	v_max_f32_e32 v12, v12, v183                               // 000000002E38: 20196F0C
	v_dual_max_f32 v9, v9, v9 :: v_dual_max_f32 v12, v12, v12  // 000000002E3C: CA941309 090C190C
	s_delay_alu instid0(VALU_DEP_1) | instskip(SKIP_4) | instid1(VALU_DEP_2)// 000000002E44: BF870151
	v_max_f32_e32 v12, v9, v12                                 // 000000002E48: 20181909
	s_waitcnt vmcnt(1)                                         // 000000002E4C: BF8907F7
	.long 0xd7000a03                                           // 000000002E50: D7000A03
	v_cndmask_b32_e32 v1, v3, v11, vcc_lo                      // 000000002E54: 02021703
	s_waitcnt vmcnt(0)                                         // 000000002E58: BF8903F7
	v_add_co_ci_u32_e64 v4, s8, v4, v13, s8                    // 000000002E5C: D5200804 00221B04
	.long 0xd7000822                                           // 000000002E64: D7000822
	v_cndmask_b32_e32 v1, v3, v7, vcc_lo                       // 000000002E68: 02020F03
	s_delay_alu instid0(VALU_DEP_2)                            // 000000002E6C: BF870002
	v_add_co_ci_u32_e64 v4, s10, v4, v6, s10                   // 000000002E70: D5200A04 002A0D04
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000002E78: BF870101
	v_add_co_ci_u32_e64 v35, s8, v4, v10, s8                   // 000000002E7C: D5200823 00221504
	global_load_b128 v[36:39], v[34:35], off                   // 000000002E84: DC5E0000 247C0022
	s_waitcnt vmcnt(0)                                         // 000000002E8C: BF8903F7
	scratch_store_b128 off, v[36:39], off offset:16            // 000000002E90: DC750010 007C2400
	scratch_load_b32 v9, off, off offset:64                    // 000000002E98: DC510040 097C0000
	s_waitcnt vmcnt(0)                                         // 000000002EA0: BF8903F7
	.long 0xd7000803                                           // 000000002EA4: D7000803
	v_cndmask_b32_e32 v1, v3, v9, vcc_lo                       // 000000002EA8: 02021303
	s_delay_alu instid0(VALU_DEP_1)                            // 000000002EAC: BF870001
	v_add_co_ci_u32_e64 v4, s8, v4, v6, s8                     // 000000002EB0: D5200804 00220D04
	.long 0xd7000806                                           // 000000002EB8: D7000806
	v_cndmask_b32_e32 v1, v3, v7, vcc_lo                       // 000000002EBC: 02020F03
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000002EC0: BF870101
	v_add_co_ci_u32_e64 v7, s8, v4, v10, s8                    // 000000002EC4: D5200807 00221504
	global_load_b128 v[36:39], v[6:7], off                     // 000000002ECC: DC5E0000 247C0006
	ds_swizzle_b32 v3, v12 offset:swizzle(SWAP,16)             // 000000002ED4: D8D4401F 0300000C
	v_dual_max_f32 v4, v12, v12 :: v_dual_max_f32 v7, v5, v5   // 000000002EDC: CA94190C 04060B05
	v_add_f32_e32 v6, 0x41000000, v5                           // 000000002EE4: 060C0AFF 41000000
	s_mov_b64 s[8:9], exec                                     // 000000002EEC: BE88017E
	s_waitcnt lgkmcnt(0)                                       // 000000002EF0: BF89FC07
	v_max_f32_e32 v3, v3, v3                                   // 000000002EF4: 20060703
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_3)      // 000000002EF8: BF870181
	v_max_f32_e32 v3, v4, v3                                   // 000000002EFC: 20060704
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000002F00: BF870211
	v_max_f32_e32 v4, v3, v3                                   // 000000002F04: 20080703
	.long 0xd414000a                                           // 000000002F08: D414000A
	v_cndmask_b32_e32 v1, v3, v6, vcc_lo                       // 000000002F0C: 02020D03
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 000000002F10: BF870112
	v_max_f32_e32 v3, v7, v4                                   // 000000002F14: 20060907
	s_and_b64 s[8:9], s[10:11], s[8:9]                         // 000000002F18: 8B88080A
	s_cmp_lg_i32 s8, 0                                         // 000000002F1C: BF018008
	s_delay_alu instid0(VALU_DEP_1)                            // 000000002F20: BF870001
	v_cndmask_b32_e64 v3, v5, v3, s10                          // 000000002F24: D5010003 002A0705
	s_cbranch_scc0 71                                          // 000000002F2C: BFA10047 <g_ink_attention_flash2_far+0x204c>
	v_sub_f32_e32 v4, v5, v3                                   // 000000002F30: 08080705
	v_exp_f32_e32 v5, v4                                       // 000000002F34: 7E0A4B04
	s_waitcnt_depctr depctr_hold_cnt(0) depctr_sa_sdst(0) depctr_va_vdst(0) depctr_va_sdst(0) depctr_va_ssrc(0) depctr_va_vcc(0) depctr_vm_vsrc(0)// 000000002F38: BF880000
	v_mul_f32_e32 v4, v8, v5                                   // 000000002F3C: 10080B08
	v_mul_f32_e32 v88, v88, v5                                 // 000000002F40: 10B00B58
	v_mul_f32_e32 v89, v89, v5                                 // 000000002F44: 10B20B59
	v_mul_f32_e32 v90, v90, v5                                 // 000000002F48: 10B40B5A
	v_mul_f32_e32 v91, v91, v5                                 // 000000002F4C: 10B60B5B
	v_mul_f32_e32 v92, v92, v5                                 // 000000002F50: 10B80B5C
	scratch_store_b32 off, v4, off                             // 000000002F54: DC690000 007C0400
	v_mul_f32_e32 v93, v93, v5                                 // 000000002F5C: 10BA0B5D
	v_mul_f32_e32 v94, v94, v5                                 // 000000002F60: 10BC0B5E
	v_mul_f32_e32 v95, v95, v5                                 // 000000002F64: 10BE0B5F
	v_mul_f32_e32 v96, v96, v5                                 // 000000002F68: 10C00B60
	v_mul_f32_e32 v97, v97, v5                                 // 000000002F6C: 10C20B61
	v_mul_f32_e32 v98, v98, v5                                 // 000000002F70: 10C40B62
	v_mul_f32_e32 v99, v99, v5                                 // 000000002F74: 10C60B63
	v_mul_f32_e32 v100, v100, v5                               // 000000002F78: 10C80B64
	v_mul_f32_e32 v101, v101, v5                               // 000000002F7C: 10CA0B65
	v_mul_f32_e32 v102, v102, v5                               // 000000002F80: 10CC0B66
	v_mul_f32_e32 v103, v103, v5                               // 000000002F84: 10CE0B67
	v_mul_f32_e32 v104, v104, v5                               // 000000002F88: 10D00B68
	v_mul_f32_e32 v105, v105, v5                               // 000000002F8C: 10D20B69
	v_mul_f32_e32 v106, v106, v5                               // 000000002F90: 10D40B6A
	v_mul_f32_e32 v107, v107, v5                               // 000000002F94: 10D60B6B
	v_mul_f32_e32 v108, v108, v5                               // 000000002F98: 10D80B6C
	v_mul_f32_e32 v109, v109, v5                               // 000000002F9C: 10DA0B6D
	v_mul_f32_e32 v110, v110, v5                               // 000000002FA0: 10DC0B6E
	v_mul_f32_e32 v111, v111, v5                               // 000000002FA4: 10DE0B6F
	v_mul_f32_e32 v112, v112, v5                               // 000000002FA8: 10E00B70
	v_mul_f32_e32 v113, v113, v5                               // 000000002FAC: 10E20B71
	v_mul_f32_e32 v114, v114, v5                               // 000000002FB0: 10E40B72
	v_mul_f32_e32 v115, v115, v5                               // 000000002FB4: 10E60B73
	v_mul_f32_e32 v116, v116, v5                               // 000000002FB8: 10E80B74
	v_mul_f32_e32 v117, v117, v5                               // 000000002FBC: 10EA0B75
	v_mul_f32_e32 v118, v118, v5                               // 000000002FC0: 10EC0B76
	v_mul_f32_e32 v119, v119, v5                               // 000000002FC4: 10EE0B77
	v_mul_f32_e32 v120, v120, v5                               // 000000002FC8: 10F00B78
	v_mul_f32_e32 v121, v121, v5                               // 000000002FCC: 10F20B79
	v_mul_f32_e32 v122, v122, v5                               // 000000002FD0: 10F40B7A
	v_mul_f32_e32 v123, v123, v5                               // 000000002FD4: 10F60B7B
	v_mul_f32_e32 v124, v124, v5                               // 000000002FD8: 10F80B7C
	v_mul_f32_e32 v125, v125, v5                               // 000000002FDC: 10FA0B7D
	v_mul_f32_e32 v126, v126, v5                               // 000000002FE0: 10FC0B7E
	v_mul_f32_e32 v127, v127, v5                               // 000000002FE4: 10FE0B7F
	v_mul_f32_e32 v128, v128, v5                               // 000000002FE8: 11000B80
	v_mul_f32_e32 v129, v129, v5                               // 000000002FEC: 11020B81
	v_mul_f32_e32 v130, v130, v5                               // 000000002FF0: 11040B82
	v_mul_f32_e32 v131, v131, v5                               // 000000002FF4: 11060B83
	v_mul_f32_e32 v132, v132, v5                               // 000000002FF8: 11080B84
	v_mul_f32_e32 v133, v133, v5                               // 000000002FFC: 110A0B85
	v_mul_f32_e32 v134, v134, v5                               // 000000003000: 110C0B86
	v_mul_f32_e32 v135, v135, v5                               // 000000003004: 110E0B87
	v_mul_f32_e32 v144, v144, v5                               // 000000003008: 11200B90
	v_mul_f32_e32 v145, v145, v5                               // 00000000300C: 11220B91
	v_mul_f32_e32 v146, v146, v5                               // 000000003010: 11240B92
	v_mul_f32_e32 v147, v147, v5                               // 000000003014: 11260B93
	v_mul_f32_e32 v148, v148, v5                               // 000000003018: 11280B94
	v_mul_f32_e32 v149, v149, v5                               // 00000000301C: 112A0B95
	v_mul_f32_e32 v150, v150, v5                               // 000000003020: 112C0B96
	v_mul_f32_e32 v151, v151, v5                               // 000000003024: 112E0B97
	v_mul_f32_e32 v152, v152, v5                               // 000000003028: 11300B98
	v_mul_f32_e32 v153, v153, v5                               // 00000000302C: 11320B99
	v_mul_f32_e32 v154, v154, v5                               // 000000003030: 11340B9A
	v_mul_f32_e32 v155, v155, v5                               // 000000003034: 11360B9B
	v_mul_f32_e32 v156, v156, v5                               // 000000003038: 11380B9C
	v_mul_f32_e32 v157, v157, v5                               // 00000000303C: 113A0B9D
	v_mul_f32_e32 v158, v158, v5                               // 000000003040: 113C0B9E
	v_mul_f32_e32 v159, v159, v5                               // 000000003044: 113E0B9F
	s_branch 2                                                 // 000000003048: BFA00002 <g_ink_attention_flash2_far+0x2054>
	scratch_store_b32 off, v8, off                             // 00000000304C: DC690000 007C0800
	v_sub_f32_e32 v4, v168, v3                                 // 000000003054: 080807A8
	v_sub_f32_e32 v5, v169, v3                                 // 000000003058: 080A07A9
	v_sub_f32_e32 v6, v170, v3                                 // 00000000305C: 080C07AA
	v_sub_f32_e32 v7, v171, v3                                 // 000000003060: 080E07AB
	v_sub_f32_e32 v8, v172, v3                                 // 000000003064: 081007AC
	v_exp_f32_e32 v4, v4                                       // 000000003068: 7E084B04
	v_exp_f32_e32 v5, v5                                       // 00000000306C: 7E0A4B05
	v_exp_f32_e32 v6, v6                                       // 000000003070: 7E0C4B06
	v_exp_f32_e32 v7, v7                                       // 000000003074: 7E0E4B07
	v_sub_f32_e32 v9, v173, v3                                 // 000000003078: 081207AD
	v_exp_f32_e32 v8, v8                                       // 00000000307C: 7E104B08
	v_sub_f32_e32 v10, v174, v3                                // 000000003080: 081407AE
	v_sub_f32_e32 v11, v175, v3                                // 000000003084: 081607AF
	v_add_f32_e32 v12, 0, v4                                   // 000000003088: 061808FF 00000000
	v_exp_f32_e32 v9, v9                                       // 000000003090: 7E124B09
	v_exp_f32_e32 v10, v10                                     // 000000003094: 7E144B0A
	v_exp_f32_e32 v11, v11                                     // 000000003098: 7E164B0B
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 00000000309C: BF870091
	v_add_f32_e32 v12, v12, v5                                 // 0000000030A0: 06180B0C
	v_add_f32_e32 v12, v12, v6                                 // 0000000030A4: 06180D0C
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000030A8: BF870091
	v_add_f32_e32 v12, v12, v7                                 // 0000000030AC: 06180F0C
	v_add_f32_e32 v12, v12, v8                                 // 0000000030B0: 0618110C
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000030B4: BF870091
	v_add_f32_e32 v12, v12, v9                                 // 0000000030B8: 0618130C
	v_add_f32_e32 v12, v12, v10                                // 0000000030BC: 0618150C
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000030C0: BF870001
	v_add_f32_e32 v12, v12, v11                                // 0000000030C4: 0618170C
	ds_swizzle_b32 v13, v4 offset:swizzle(SWAP,16)             // 0000000030C8: D8D4401F 0D000004
	ds_swizzle_b32 v34, v5 offset:swizzle(SWAP,16)             // 0000000030D0: D8D4401F 22000005
	ds_swizzle_b32 v35, v6 offset:swizzle(SWAP,16)             // 0000000030D8: D8D4401F 23000006
	ds_swizzle_b32 v72, v7 offset:swizzle(SWAP,16)             // 0000000030E0: D8D4401F 48000007
	ds_swizzle_b32 v73, v8 offset:swizzle(SWAP,16)             // 0000000030E8: D8D4401F 49000008
	ds_swizzle_b32 v74, v9 offset:swizzle(SWAP,16)             // 0000000030F0: D8D4401F 4A000009
	ds_swizzle_b32 v75, v10 offset:swizzle(SWAP,16)            // 0000000030F8: D8D4401F 4B00000A
	ds_swizzle_b32 v76, v11 offset:swizzle(SWAP,16)            // 000000003100: D8D4401F 4C00000B
	v_sub_f32_e32 v77, v176, v3                                // 000000003108: 089A07B0
	v_sub_f32_e32 v78, v177, v3                                // 00000000310C: 089C07B1
	v_sub_f32_e32 v79, v178, v3                                // 000000003110: 089E07B2
	v_sub_f32_e32 v160, v179, v3                               // 000000003114: 094007B3
	v_sub_f32_e32 v161, v180, v3                               // 000000003118: 094207B4
	v_exp_f32_e32 v77, v77                                     // 00000000311C: 7E9A4B4D
	v_exp_f32_e32 v78, v78                                     // 000000003120: 7E9C4B4E
	v_sub_f32_e32 v162, v181, v3                               // 000000003124: 094407B5
	s_waitcnt lgkmcnt(7)                                       // 000000003128: BF89FC77
	v_cndmask_b32_e64 v163, v4, v13, s36                       // 00000000312C: D50100A3 00921B04
	v_cndmask_b32_e64 v4, v13, v4, s36                         // 000000003134: D5010004 0092090D
	s_waitcnt lgkmcnt(6)                                       // 00000000313C: BF89FC67
	v_cndmask_b32_e64 v13, v5, v34, s36                        // 000000003140: D501000D 00924505
	v_cndmask_b32_e64 v5, v34, v5, s36                         // 000000003148: D5010005 00920B22
	s_waitcnt lgkmcnt(5)                                       // 000000003150: BF89FC57
	v_cndmask_b32_e64 v34, v6, v35, s36                        // 000000003154: D5010022 00924706
	v_cndmask_b32_e64 v6, v35, v6, s36                         // 00000000315C: D5010006 00920D23
	s_waitcnt lgkmcnt(4)                                       // 000000003164: BF89FC47
	v_cndmask_b32_e64 v35, v7, v72, s36                        // 000000003168: D5010023 00929107
	v_cndmask_b32_e64 v7, v72, v7, s36                         // 000000003170: D5010007 00920F48
	s_waitcnt lgkmcnt(3)                                       // 000000003178: BF89FC37
	v_cndmask_b32_e64 v72, v8, v73, s36                        // 00000000317C: D5010048 00929308
	v_cndmask_b32_e64 v8, v73, v8, s36                         // 000000003184: D5010008 00921149
	s_waitcnt lgkmcnt(2)                                       // 00000000318C: BF89FC27
	v_cndmask_b32_e64 v73, v9, v74, s36                        // 000000003190: D5010049 00929509
	v_cndmask_b32_e64 v9, v74, v9, s36                         // 000000003198: D5010009 0092134A
	s_waitcnt lgkmcnt(1)                                       // 0000000031A0: BF89FC17
	v_cndmask_b32_e64 v74, v10, v75, s36                       // 0000000031A4: D501004A 0092970A
	v_cndmask_b32_e64 v10, v75, v10, s36                       // 0000000031AC: D501000A 0092154B
	s_waitcnt lgkmcnt(0)                                       // 0000000031B4: BF89FC07
	v_cndmask_b32_e64 v75, v11, v76, s36                       // 0000000031B8: D501004B 0092990B
	v_cndmask_b32_e64 v11, v76, v11, s36                       // 0000000031C0: D501000B 0092174C
	v_cvt_f16_f32_e32 v76.l, v163                              // 0000000031C8: 7E9815A3
	v_cvt_f16_f32_e32 v4.l, v4                                 // 0000000031CC: 7E081504
	v_cvt_f16_f32_e32 v13.l, v13                               // 0000000031D0: 7E1A150D
	v_cvt_f16_f32_e32 v5.l, v5                                 // 0000000031D4: 7E0A1505
	v_cvt_f16_f32_e32 v34.l, v34                               // 0000000031D8: 7E441522
	v_cvt_f16_f32_e32 v6.l, v6                                 // 0000000031DC: 7E0C1506
	v_cvt_f16_f32_e32 v35.l, v35                               // 0000000031E0: 7E461523
	v_cvt_f16_f32_e32 v7.l, v7                                 // 0000000031E4: 7E0E1507
	v_cvt_f16_f32_e32 v72.l, v72                               // 0000000031E8: 7E901548
	v_cvt_f16_f32_e32 v8.l, v8                                 // 0000000031EC: 7E101508
	v_cvt_f16_f32_e32 v73.l, v73                               // 0000000031F0: 7E921549
	v_cvt_f16_f32_e32 v9.l, v9                                 // 0000000031F4: 7E121509
	v_cvt_f16_f32_e32 v74.l, v74                               // 0000000031F8: 7E94154A
	v_cvt_f16_f32_e32 v10.l, v10                               // 0000000031FC: 7E14150A
	v_cvt_f16_f32_e32 v75.l, v75                               // 000000003200: 7E96154B
	v_cvt_f16_f32_e32 v11.l, v11                               // 000000003204: 7E16150B
	v_bfe_u32 v76, v76, 0, 16                                  // 000000003208: D610004C 0241014C
	v_and_b32_e32 v163, 31, v2                                 // 000000003210: 3746049F
	v_sub_f32_e32 v164, v182, v3                               // 000000003214: 094807B6
	v_sub_f32_e32 v165, v183, v3                               // 000000003218: 094A07B7
	v_exp_f32_e32 v79, v79                                     // 00000000321C: 7E9E4B4F
	v_exp_f32_e32 v160, v160                                   // 000000003220: 7F404BA0
	v_exp_f32_e32 v161, v161                                   // 000000003224: 7F424BA1
	s_delay_alu instid0(VALU_DEP_3) | instskip(SKIP_4) | instid1(VALU_DEP_4)// 000000003228: BF870253
	v_and_b32_e32 v163, 15, v163                               // 00000000322C: 3747468F
	v_exp_f32_e32 v162, v162                                   // 000000003230: 7F444BA2
	v_bfe_u32 v4, v4, 0, 16                                    // 000000003234: D6100004 02410104
	v_bfe_u32 v13, v13, 0, 16                                  // 00000000323C: D610000D 0241010D
	v_bfe_u32 v5, v5, 0, 16                                    // 000000003244: D6100005 02410105
	v_mul_u32_u24_e32 v163, 0x50, v163                         // 00000000324C: 174746FF 00000050
	v_bfe_u32 v34, v34, 0, 16                                  // 000000003254: D6100022 02410122
	v_lshl_add_u32 v168, v4, 16, v76                           // 00000000325C: D64600A8 05312104
	v_bfe_u32 v4, v6, 0, 16                                    // 000000003264: D6100004 02410106
	v_lshl_add_u32 v169, v5, 16, v13                           // 00000000326C: D64600A9 04352105
	ds_load_b128 v[176:179], v163 offset:8704                  // 000000003274: DBFC2200 B00000A3
	v_bfe_u32 v5, v35, 0, 16                                   // 00000000327C: D6100005 02410123
	v_bfe_u32 v6, v7, 0, 16                                    // 000000003284: D6100006 02410107
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_3) | instid1(VALU_DEP_4)// 00000000328C: BF870244
	v_lshl_add_u32 v170, v4, 16, v34                           // 000000003290: D64600AA 04892104
	ds_load_b128 v[180:183], v163 offset:8720                  // 000000003298: DBFC2210 B40000A3
	v_bfe_u32 v4, v72, 0, 16                                   // 0000000032A0: D6100004 02410148
	v_bfe_u32 v7, v8, 0, 16                                    // 0000000032A8: D6100007 02410108
	v_lshl_add_u32 v171, v6, 16, v5                            // 0000000032B0: D64600AB 04152106
	ds_load_b128 v[184:187], v163 offset:9984                  // 0000000032B8: DBFC2700 B80000A3
	v_bfe_u32 v5, v73, 0, 16                                   // 0000000032C0: D6100005 02410149
	v_bfe_u32 v6, v9, 0, 16                                    // 0000000032C8: D6100006 02410109
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_3) | instid1(VALU_DEP_4)// 0000000032D0: BF870244
	v_lshl_add_u32 v172, v7, 16, v4                            // 0000000032D4: D64600AC 04112107
	ds_load_b128 v[188:191], v163 offset:10000                 // 0000000032DC: DBFC2710 BC0000A3
	v_bfe_u32 v4, v74, 0, 16                                   // 0000000032E4: D6100004 0241014A
	v_bfe_u32 v7, v10, 0, 16                                   // 0000000032EC: D6100007 0241010A
	v_lshl_add_u32 v173, v6, 16, v5                            // 0000000032F4: D64600AD 04152106
	ds_load_b128 v[192:195], v163 offset:11264                 // 0000000032FC: DBFC2C00 C00000A3
	v_bfe_u32 v5, v75, 0, 16                                   // 000000003304: D6100005 0241014B
	v_bfe_u32 v6, v11, 0, 16                                   // 00000000330C: D6100006 0241010B
	s_delay_alu instid0(VALU_DEP_4)                            // 000000003314: BF870004
	v_lshl_add_u32 v174, v7, 16, v4                            // 000000003318: D64600AE 04112107
	ds_load_b128 v[196:199], v163 offset:11280                 // 000000003320: DBFC2C10 C40000A3
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_3)      // 000000003328: BF870182
	v_lshl_add_u32 v175, v6, 16, v5                            // 00000000332C: D64600AF 04152106
	s_waitcnt lgkmcnt(4)                                       // 000000003334: BF89FC47
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000003338: BF870101
	v_wmma_f32_16x16x16_f16 v[88:95], v[176:183], v[168:175], v[88:95]// 00000000333C: CC404058 1D6351B0
	ds_load_b128 v[176:179], v163 offset:12544                 // 000000003344: DBFC3100 B00000A3
	s_waitcnt lgkmcnt(3)                                       // 00000000334C: BF89FC37
	v_wmma_f32_16x16x16_f16 v[96:103], v[184:191], v[168:175], v[96:103]// 000000003350: CC404060 1D8351B8
	v_exp_f32_e32 v4, v164                                     // 000000003358: 7E084BA4
	s_waitcnt lgkmcnt(1)                                       // 00000000335C: BF89FC17
	v_wmma_f32_16x16x16_f16 v[104:111], v[192:199], v[168:175], v[104:111]// 000000003360: CC404068 1DA351C0
	ds_load_b128 v[180:183], v163 offset:12560                 // 000000003368: DBFC3110 B40000A3
	v_add_f32_e32 v5, 0, v77                                   // 000000003370: 060A9AFF 00000000
	v_exp_f32_e32 v6, v165                                     // 000000003378: 7E0C4BA5
	ds_load_b128 v[184:187], v163 offset:13824                 // 00000000337C: DBFC3600 B80000A3
	s_delay_alu instid0(VALU_DEP_1) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 000000003384: BF870141
	v_add_f32_e32 v5, v5, v78                                  // 000000003388: 060A9D05
	s_waitcnt lgkmcnt(1)                                       // 00000000338C: BF89FC17
	v_wmma_f32_16x16x16_f16 v[112:119], v[176:183], v[168:175], v[112:119]// 000000003390: CC404070 1DC351B0
	ds_load_b128 v[188:191], v163 offset:13840                 // 000000003398: DBFC3610 BC0000A3
	v_add_f32_e32 v5, v5, v79                                  // 0000000033A0: 060A9F05
	ds_load_b128 v[176:179], v163 offset:15104                 // 0000000033A4: DBFC3B00 B00000A3
	s_delay_alu instid0(VALU_DEP_1) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 0000000033AC: BF870141
	v_add_f32_e32 v5, v5, v160                                 // 0000000033B0: 060B4105
	ds_load_b128 v[180:183], v163 offset:15120                 // 0000000033B4: DBFC3B10 B40000A3
	s_waitcnt lgkmcnt(2)                                       // 0000000033BC: BF89FC27
	v_wmma_f32_16x16x16_f16 v[120:127], v[184:191], v[168:175], v[120:127]// 0000000033C0: CC404078 1DE351B8
	v_add_f32_e32 v5, v5, v161                                 // 0000000033C8: 060B4305
	ds_load_b128 v[184:187], v163 offset:16384                 // 0000000033CC: DBFC4000 B80000A3
	s_waitcnt lgkmcnt(1)                                       // 0000000033D4: BF89FC17
	v_wmma_f32_16x16x16_f16 v[128:135], v[176:183], v[168:175], v[128:135]// 0000000033D8: CC404080 1E0351B0
	ds_load_b128 v[188:191], v163 offset:16400                 // 0000000033E0: DBFC4010 BC0000A3
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_1) | instid1(VALU_DEP_1)// 0000000033E8: BF8700A2
	v_add_f32_e32 v5, v5, v162                                 // 0000000033EC: 060B4505
	ds_load_b128 v[176:179], v163 offset:17664                 // 0000000033F0: DBFC4500 B00000A3
	v_add_f32_e32 v5, v5, v4                                   // 0000000033F8: 060A0905
	s_waitcnt lgkmcnt(1)                                       // 0000000033FC: BF89FC17
	v_wmma_f32_16x16x16_f16 v[144:151], v[184:191], v[168:175], v[144:151]// 000000003400: CC404090 1E4351B8
	ds_load_b128 v[180:183], v163 offset:17680                 // 000000003408: DBFC4510 B40000A3
	s_delay_alu instid0(VALU_DEP_2)                            // 000000003410: BF870002
	v_add_f32_e32 v5, v5, v6                                   // 000000003414: 060A0D05
	s_waitcnt lgkmcnt(0)                                       // 000000003418: BF89FC07
	v_wmma_f32_16x16x16_f16 v[152:159], v[176:183], v[168:175], v[152:159]// 00000000341C: CC404098 1E6351B0
	ds_swizzle_b32 v7, v77 offset:swizzle(SWAP,16)             // 000000003424: D8D4401F 0700004D
	ds_swizzle_b32 v8, v78 offset:swizzle(SWAP,16)             // 00000000342C: D8D4401F 0800004E
	ds_swizzle_b32 v9, v79 offset:swizzle(SWAP,16)             // 000000003434: D8D4401F 0900004F
	ds_swizzle_b32 v10, v160 offset:swizzle(SWAP,16)           // 00000000343C: D8D4401F 0A0000A0
	ds_swizzle_b32 v11, v161 offset:swizzle(SWAP,16)           // 000000003444: D8D4401F 0B0000A1
	ds_swizzle_b32 v13, v162 offset:swizzle(SWAP,16)           // 00000000344C: D8D4401F 0D0000A2
	ds_swizzle_b32 v34, v4 offset:swizzle(SWAP,16)             // 000000003454: D8D4401F 22000004
	ds_swizzle_b32 v35, v6 offset:swizzle(SWAP,16)             // 00000000345C: D8D4401F 23000006
	s_waitcnt lgkmcnt(7)                                       // 000000003464: BF89FC77
	v_cndmask_b32_e64 v72, v77, v7, s36                        // 000000003468: D5010048 00920F4D
	v_cndmask_b32_e64 v7, v7, v77, s36                         // 000000003470: D5010007 00929B07
	s_waitcnt lgkmcnt(6)                                       // 000000003478: BF89FC67
	v_cndmask_b32_e64 v73, v78, v8, s36                        // 00000000347C: D5010049 0092114E
	v_cndmask_b32_e64 v8, v8, v78, s36                         // 000000003484: D5010008 00929D08
	s_waitcnt lgkmcnt(5)                                       // 00000000348C: BF89FC57
	v_cndmask_b32_e64 v74, v79, v9, s36                        // 000000003490: D501004A 0092134F
	v_cndmask_b32_e64 v9, v9, v79, s36                         // 000000003498: D5010009 00929F09
	s_waitcnt lgkmcnt(4)                                       // 0000000034A0: BF89FC47
	v_cndmask_b32_e64 v75, v160, v10, s36                      // 0000000034A4: D501004B 009215A0
	v_cndmask_b32_e64 v10, v10, v160, s36                      // 0000000034AC: D501000A 0093410A
	s_waitcnt lgkmcnt(3)                                       // 0000000034B4: BF89FC37
	v_cndmask_b32_e64 v76, v161, v11, s36                      // 0000000034B8: D501004C 009217A1
	v_cndmask_b32_e64 v11, v11, v161, s36                      // 0000000034C0: D501000B 0093430B
	s_waitcnt lgkmcnt(2)                                       // 0000000034C8: BF89FC27
	v_cndmask_b32_e64 v77, v162, v13, s36                      // 0000000034CC: D501004D 00921BA2
	v_cndmask_b32_e64 v13, v13, v162, s36                      // 0000000034D4: D501000D 0093450D
	s_waitcnt lgkmcnt(1)                                       // 0000000034DC: BF89FC17
	v_cndmask_b32_e64 v78, v4, v34, s36                        // 0000000034E0: D501004E 00924504
	v_cndmask_b32_e64 v4, v34, v4, s36                         // 0000000034E8: D5010004 00920922
	s_waitcnt lgkmcnt(0)                                       // 0000000034F0: BF89FC07
	v_cndmask_b32_e64 v34, v6, v35, s36                        // 0000000034F4: D5010022 00924706
	v_cndmask_b32_e64 v6, v35, v6, s36                         // 0000000034FC: D5010006 00920D23
	v_cvt_f16_f32_e32 v35.l, v72                               // 000000003504: 7E461548
	v_cvt_f16_f32_e32 v7.l, v7                                 // 000000003508: 7E0E1507
	v_cvt_f16_f32_e32 v72.l, v73                               // 00000000350C: 7E901549
	v_cvt_f16_f32_e32 v8.l, v8                                 // 000000003510: 7E101508
	v_cvt_f16_f32_e32 v73.l, v74                               // 000000003514: 7E92154A
	v_cvt_f16_f32_e32 v9.l, v9                                 // 000000003518: 7E121509
	v_cvt_f16_f32_e32 v74.l, v75                               // 00000000351C: 7E94154B
	v_cvt_f16_f32_e32 v10.l, v10                               // 000000003520: 7E14150A
	v_cvt_f16_f32_e32 v75.l, v76                               // 000000003524: 7E96154C
	v_cvt_f16_f32_e32 v11.l, v11                               // 000000003528: 7E16150B
	v_cvt_f16_f32_e32 v76.l, v77                               // 00000000352C: 7E98154D
	v_cvt_f16_f32_e32 v13.l, v13                               // 000000003530: 7E1A150D
	v_cvt_f16_f32_e32 v77.l, v78                               // 000000003534: 7E9A154E
	v_cvt_f16_f32_e32 v4.l, v4                                 // 000000003538: 7E081504
	v_cvt_f16_f32_e32 v34.l, v34                               // 00000000353C: 7E441522
	v_cvt_f16_f32_e32 v6.l, v6                                 // 000000003540: 7E0C1506
	v_bfe_u32 v35, v35, 0, 16                                  // 000000003544: D6100023 02410123
	ds_load_b128 v[168:171], v163 offset:8736                  // 00000000354C: DBFC2220 A80000A3
	v_bfe_u32 v7, v7, 0, 16                                    // 000000003554: D6100007 02410107
	v_bfe_u32 v72, v72, 0, 16                                  // 00000000355C: D6100048 02410148
	v_bfe_u32 v8, v8, 0, 16                                    // 000000003564: D6100008 02410108
	ds_load_b128 v[172:175], v163 offset:8752                  // 00000000356C: DBFC2230 AC0000A3
	v_bfe_u32 v73, v73, 0, 16                                  // 000000003574: D6100049 02410149
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_2) | instid1(VALU_DEP_4)// 00000000357C: BF870234
	v_lshl_add_u32 v176, v7, 16, v35                           // 000000003580: D64600B0 048D2107
	v_bfe_u32 v7, v9, 0, 16                                    // 000000003588: D6100007 02410109
	ds_load_b128 v[184:187], v163 offset:10016                 // 000000003590: DBFC2720 B80000A3
	v_lshl_add_u32 v177, v8, 16, v72                           // 000000003598: D64600B1 05212108
	v_bfe_u32 v8, v74, 0, 16                                   // 0000000035A0: D6100008 0241014A
	v_bfe_u32 v9, v10, 0, 16                                   // 0000000035A8: D6100009 0241010A
	ds_load_b128 v[188:191], v163 offset:10032                 // 0000000035B0: DBFC2730 BC0000A3
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_3) | instid1(VALU_DEP_4)// 0000000035B8: BF870244
	v_lshl_add_u32 v178, v7, 16, v73                           // 0000000035BC: D64600B2 05252107
	v_bfe_u32 v7, v75, 0, 16                                   // 0000000035C4: D6100007 0241014B
	v_bfe_u32 v10, v11, 0, 16                                  // 0000000035CC: D610000A 0241010B
	ds_load_b128 v[192:195], v163 offset:11296                 // 0000000035D4: DBFC2C20 C00000A3
	v_lshl_add_u32 v179, v9, 16, v8                            // 0000000035DC: D64600B3 04212109
	v_bfe_u32 v8, v76, 0, 16                                   // 0000000035E4: D6100008 0241014C
	v_bfe_u32 v9, v13, 0, 16                                   // 0000000035EC: D6100009 0241010D
	ds_load_b128 v[196:199], v163 offset:11312                 // 0000000035F4: DBFC2C30 C40000A3
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_3) | instid1(VALU_DEP_4)// 0000000035FC: BF870244
	v_lshl_add_u32 v180, v10, 16, v7                           // 000000003600: D64600B4 041D210A
	v_bfe_u32 v7, v77, 0, 16                                   // 000000003608: D6100007 0241014D
	v_bfe_u32 v4, v4, 0, 16                                    // 000000003610: D6100004 02410104
	ds_load_b128 v[72:75], v163 offset:12576                   // 000000003618: DBFC3120 480000A3
	v_lshl_add_u32 v181, v9, 16, v8                            // 000000003620: D64600B5 04212109
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_3)      // 000000003628: BF870182
	v_lshl_add_u32 v182, v4, 16, v7                            // 00000000362C: D64600B6 041D2104
	ds_load_b128 v[76:79], v163 offset:12592                   // 000000003634: DBFC3130 4C0000A3
	v_add_f32_e32 v4, v12, v5                                  // 00000000363C: 06080B0C
	v_bfe_u32 v5, v34, 0, 16                                   // 000000003640: D6100005 02410122
	v_bfe_u32 v6, v6, 0, 16                                    // 000000003648: D6100006 02410106
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000003650: BF870101
	v_lshl_add_u32 v183, v6, 16, v5                            // 000000003654: D64600B7 04152106
	s_waitcnt lgkmcnt(6)                                       // 00000000365C: BF89FC67
	s_delay_alu instid0(VALU_DEP_1)                            // 000000003660: BF870001
	v_wmma_f32_16x16x16_f16 v[88:95], v[168:175], v[176:183], v[88:95]// 000000003664: CC404058 1D6361A8
	s_waitcnt_vscnt null, 0x0                                  // 00000000366C: BC7C0000
	scratch_load_b32 v5, off, off                              // 000000003670: DC510000 057C0000
	ds_load_b128 v[168:171], v163 offset:13856                 // 000000003678: DBFC3620 A80000A3
	s_waitcnt lgkmcnt(5)                                       // 000000003680: BF89FC57
	v_wmma_f32_16x16x16_f16 v[96:103], v[184:191], v[176:183], v[96:103]// 000000003684: CC404060 1D8361B8
	s_waitcnt lgkmcnt(3)                                       // 00000000368C: BF89FC37
	v_wmma_f32_16x16x16_f16 v[104:111], v[192:199], v[176:183], v[104:111]// 000000003690: CC404068 1DA361C0
	ds_load_b128 v[172:175], v163 offset:13872                 // 000000003698: DBFC3630 AC0000A3
	s_waitcnt lgkmcnt(2)                                       // 0000000036A0: BF89FC27
	v_wmma_f32_16x16x16_f16 v[112:119], v[72:79], v[176:183], v[112:119]// 0000000036A4: CC404070 1DC36148
	ds_load_b128 v[72:75], v163 offset:15136                   // 0000000036AC: DBFC3B20 480000A3
	s_waitcnt lgkmcnt(1)                                       // 0000000036B4: BF89FC17
	v_wmma_f32_16x16x16_f16 v[120:127], v[168:175], v[176:183], v[120:127]// 0000000036B8: CC404078 1DE361A8
	ds_load_b128 v[76:79], v163 offset:15152                   // 0000000036C0: DBFC3B30 4C0000A3
	ds_load_b128 v[168:171], v163 offset:16416                 // 0000000036C8: DBFC4020 A80000A3
	s_waitcnt lgkmcnt(1)                                       // 0000000036D0: BF89FC17
	v_wmma_f32_16x16x16_f16 v[128:135], v[72:79], v[176:183], v[128:135]// 0000000036D4: CC404080 1E036148
	ds_load_b128 v[172:175], v163 offset:16432                 // 0000000036DC: DBFC4030 AC0000A3
	ds_load_b128 v[72:75], v163 offset:17696                   // 0000000036E4: DBFC4520 480000A3
	s_waitcnt lgkmcnt(1)                                       // 0000000036EC: BF89FC17
	v_wmma_f32_16x16x16_f16 v[144:151], v[168:175], v[176:183], v[144:151]// 0000000036F0: CC404090 1E4361A8
	ds_load_b128 v[76:79], v163 offset:17712                   // 0000000036F8: DBFC4530 4C0000A3
	s_waitcnt lgkmcnt(0)                                       // 000000003700: BF89FC07
	v_wmma_f32_16x16x16_f16 v[152:159], v[72:79], v[176:183], v[152:159]// 000000003704: CC404098 1E636148
	s_waitcnt vmcnt(0)                                         // 00000000370C: BF8903F7
	v_add_f32_e32 v8, v5, v4                                   // 000000003710: 06100905
	s_barrier                                                  // 000000003714: BFBD0000
	scratch_load_b128 v[72:75], off, off offset:16             // 000000003718: DC5D0010 487C0000
	v_mov_b32_e32 v5, v3                                       // 000000003720: 7E0A0303
	s_branch 64561                                             // 000000003724: BFA0FC31 <g_ink_attention_flash2_far+0x17ec>
	s_cmp_lg_i32 s2, 0                                         // 000000003728: BF018002
	s_delay_alu instid0(SALU_CYCLE_1)                          // 00000000372C: BF870009
	s_cbranch_scc0 266                                         // 000000003730: BFA1010A <g_ink_attention_flash2_far+0x2b5c>
	ds_swizzle_b32 v1, v8 offset:swizzle(SWAP,16)              // 000000003734: D8D4401F 01000008
	v_and_b32_e32 v3, 31, v2                                   // 00000000373C: 3606049F
	v_mul_f32_e32 v4, 0x3f317218, v5                           // 000000003740: 10080AFF 3F317218
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_2) | instid1(VALU_DEP_2)// 000000003748: BF870132
	v_lshrrev_b32_e32 v3, 4, v3                                // 00000000374C: 32060684
	s_waitcnt lgkmcnt(0)                                       // 000000003750: BF89FC07
	v_add_f32_e32 v1, v8, v1                                   // 000000003754: 06020308
	.long 0xd4420000                                           // 000000003758: D4420000
	v_cndmask_b32_e32 v0, v3, v128, vcc_lo                     // 00000000375C: 02010103
	s_delay_alu instid0(VALU_DEP_1)                            // 000000003760: BF870001
	s_and_saveexec_b64 s[0:1], s[0:1]                          // 000000003764: BE802100
	s_cbranch_scc0 58                                          // 000000003768: BFA1003A <g_ink_attention_flash2_far+0x2854>
	v_and_b32_e32 v3, 31, v2                                   // 00000000376C: 3606049F
	s_mul_i32 s2, s3, 12                                       // 000000003770: 96028C03
	s_add_u32 s4, s28, s2                                      // 000000003774: 8004021C
	s_addc_u32 s5, s29, 0                                      // 000000003778: 8205801D
	s_add_u32 s6, s30, s2                                      // 00000000377C: 8006021E
	s_delay_alu instid0(VALU_DEP_1)                            // 000000003780: BF870001
	v_and_b32_e32 v3, 15, v3                                   // 000000003784: 3606068F
	s_addc_u32 s7, s31, 0                                      // 000000003788: 8207801F
	v_lshrrev_b32_e32 v5, 5, v2                                // 00000000378C: 320A0485
	s_mov_b64 s[8:9], exec                                     // 000000003790: BE88017E
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_1) | instid1(VALU_DEP_3)// 000000003794: BF8701A2
	v_add_nc_u32_e32 v3, v0, v3                                // 000000003798: 4A060700
	v_lshrrev_b32_e32 v6, 5, v2                                // 00000000379C: 320C0485
	.long 0xd72d0005                                           // 0000000037A0: D72D0005
	v_cndmask_b32_e32 v0, v5, v255, vcc_lo                     // 0000000037A4: 0201FF05
	.long 0x55555556                                           // 0000000037A8: 55555556
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 0000000037AC: BF870112
	.long 0xd72d0006                                           // 0000000037B0: D72D0006
	v_cndmask_b32_e32 v0, v6, v255, vcc_lo                     // 0000000037B4: 0201FF06
	.long 0x55555556                                           // 0000000037B8: 55555556
	v_lshl_add_u32 v5, v5, 1, v5                               // 0000000037BC: D6460005 04150305
	v_lshrrev_b32_e32 v7, 5, v2                                // 0000000037C4: 320E0485
	s_delay_alu instid0(VALU_DEP_3)                            // 0000000037C8: BF870003
	v_lshl_add_u32 v6, v6, 1, v6                               // 0000000037CC: D6460006 04190306
	v_lshrrev_b32_e32 v8, 5, v2                                // 0000000037D4: 32100485
	s_delay_alu instid0(VALU_DEP_3) | instid1(VALU_DEP_4)      // 0000000037D8: BF870203
	v_sub_nc_u32_e32 v5, v7, v5                                // 0000000037DC: 4C0A0B07
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_3)      // 0000000037E0: BF870182
	v_sub_nc_u32_e32 v6, v8, v6                                // 0000000037E4: 4C0C0D08
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 0000000037E8: BF870112
	v_mad_u32_u24 v5, s3, 3, v5                                // 0000000037EC: D60B0005 0415FE03 00000003
	v_mad_u32_u24 v3, v3, 24, v6                               // 0000000037F8: D60B0003 0419FF03 00000018
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 000000003804: BF870112
	.long 0xd442000a                                           // 000000003808: D442000A
	v_cndmask_b32_e32 v0, v5, v128, vcc_lo                     // 00000000380C: 02010105
	v_lshlrev_b32_e32 v3, 2, v3                                // 000000003810: 30060682
	s_delay_alu instid0(VALU_DEP_2)                            // 000000003814: BF870002
	s_and_b64 s[8:9], s[10:11], s[8:9]                         // 000000003818: 8B88080A
	global_store_b32 v3, v4, s[4:5]                            // 00000000381C: DC6A0000 00040403
	global_store_b32 v3, v1, s[6:7]                            // 000000003824: DC6A0000 00060103
	s_cbranch_scc0 9                                           // 00000000382C: BFA10009 <g_ink_attention_flash2_far+0x2854>
	v_and_b32_e32 v1, 31, v2                                   // 000000003830: 3602049F
	v_mov_b32_e32 v3, s19                                      // 000000003834: 7E060213
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000003838: BF870092
	v_and_b32_e32 v1, 15, v1                                   // 00000000383C: 3602028F
	v_add_nc_u32_e32 v1, v0, v1                                // 000000003840: 4A020300
	s_delay_alu instid0(VALU_DEP_1)                            // 000000003844: BF870001
	v_lshlrev_b32_e32 v1, 2, v1                                // 000000003848: 30020282
	global_store_b32 v1, v3, s[22:23]                          // 00000000384C: DC6A0000 00160301
	s_mov_b64 exec, s[0:1]                                     // 000000003854: BEFE0100
	v_lshrrev_b32_e32 v1, 5, v2                                // 000000003858: 32020485
	v_and_b32_e32 v3, 31, v2                                   // 00000000385C: 3606049F
	.long 0xd72c0000                                           // 000000003860: D72C0000
	v_cndmask_b32_e32 v0, v0, v255, vcc_lo                     // 000000003864: 0201FF00
	.long 0x00003000                                           // 000000003868: 00003000
	s_mov_b32 s0, 0x600                                        // 00000000386C: BE8000FF 00000600
	s_mul_i32 s0, s3, s0                                       // 000000003874: 96000003
	s_delay_alu instid0(VALU_DEP_3) | instskip(NEXT) | instid1(VALU_DEP_3)// 000000003878: BF870193
	.long 0xd72d0001                                           // 00000000387C: D72D0001
	v_cndmask_b32_e32 v0, v1, v255, vcc_lo                     // 000000003880: 0201FF01
	.long 0x55555556                                           // 000000003884: 55555556
	v_and_b32_e32 v4, 15, v3                                   // 000000003888: 3608068F
	v_lshrrev_b32_e32 v3, 4, v3                                // 00000000388C: 32060684
	s_add_u32 s2, s26, s0                                      // 000000003890: 8002001A
	s_addc_u32 s3, s27, 0                                      // 000000003894: 8203801B
	s_delay_alu instid0(VALU_DEP_3) | instskip(SKIP_1) | instid1(VALU_DEP_4)// 000000003898: BF870223
	v_lshl_add_u32 v1, v1, 1, v1                               // 00000000389C: D6460001 04050301
	v_lshrrev_b32_e32 v2, 5, v2                                // 0000000038A4: 32040485
	v_mul_u32_u24_e32 v4, 0x3000, v4                           // 0000000038A8: 160808FF 00003000
	s_add_u32 s1, s0, 64                                       // 0000000038B0: 8001C000
	s_add_u32 s4, s26, s1                                      // 0000000038B4: 8004011A
	s_addc_u32 s5, s27, 0                                      // 0000000038B8: 8205801B
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_3)      // 0000000038BC: BF870182
	v_sub_nc_u32_e32 v1, v2, v1                                // 0000000038C0: 4C020302
	s_mov_b32 s1, 0x80                                         // 0000000038C4: BE8100FF 00000080
	s_add_u32 s1, s0, s1                                       // 0000000038CC: 80010100
	s_add_u32 s6, s26, s1                                      // 0000000038D0: 8006011A
	s_addc_u32 s7, s27, 0                                      // 0000000038D4: 8207801B
	s_delay_alu instid0(VALU_DEP_1) | instskip(SKIP_4) | instid1(VALU_DEP_1)// 0000000038D8: BF8700D1
	v_lshlrev_b32_e32 v1, 9, v1                                // 0000000038DC: 30020289
	s_mov_b32 s1, 0xc0                                         // 0000000038E0: BE8100FF 000000C0
	s_add_u32 s1, s0, s1                                       // 0000000038E8: 80010100
	s_add_u32 s8, s26, s1                                      // 0000000038EC: 8008011A
	s_addc_u32 s9, s27, 0                                      // 0000000038F0: 8209801B
	v_add_nc_u32_e32 v0, v1, v0                                // 0000000038F4: 4A000101
	s_mov_b32 s1, 0x100                                        // 0000000038F8: BE8100FF 00000100
	s_add_u32 s1, s0, s1                                       // 000000003900: 80010100
	s_add_u32 s10, s26, s1                                     // 000000003904: 800A011A
	s_addc_u32 s11, s27, 0                                     // 000000003908: 820B801B
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_4)      // 00000000390C: BF870201
	v_add_nc_u32_e32 v0, v0, v4                                // 000000003910: 4A000900
	s_mov_b32 s1, 0x140                                        // 000000003914: BE8100FF 00000140
	s_add_u32 s1, s0, s1                                       // 00000000391C: 80010100
	s_add_u32 s12, s26, s1                                     // 000000003920: 800C011A
	s_addc_u32 s13, s27, 0                                     // 000000003924: 820D801B
	s_delay_alu instid0(VALU_DEP_1)                            // 000000003928: BF870001
	v_lshl_add_u32 v0, v3, 2, v0                               // 00000000392C: D6460000 04010503
	s_mov_b32 s1, 0x180                                        // 000000003934: BE8100FF 00000180
	s_add_u32 s1, s0, s1                                       // 00000000393C: 80010100
	s_add_u32 s14, s26, s1                                     // 000000003940: 800E011A
	s_addc_u32 s15, s27, 0                                     // 000000003944: 820F801B
	global_store_b32 v0, v88, s[2:3]                           // 000000003948: DC6A0000 00025800
	s_mov_b32 s1, 0x1c0                                        // 000000003950: BE8100FF 000001C0
	s_add_u32 s0, s0, s1                                       // 000000003958: 80000100
	s_add_u32 s0, s26, s0                                      // 00000000395C: 8000001A
	s_addc_u32 s1, s27, 0                                      // 000000003960: 8201801B
	global_store_b32 v0, v89, s[2:3] offset:8                  // 000000003964: DC6A0008 00025900
	global_store_b32 v0, v90, s[2:3] offset:16                 // 00000000396C: DC6A0010 00025A00
	global_store_b32 v0, v91, s[2:3] offset:24                 // 000000003974: DC6A0018 00025B00
	global_store_b32 v0, v92, s[2:3] offset:32                 // 00000000397C: DC6A0020 00025C00
	global_store_b32 v0, v93, s[2:3] offset:40                 // 000000003984: DC6A0028 00025D00
	global_store_b32 v0, v94, s[2:3] offset:48                 // 00000000398C: DC6A0030 00025E00
	global_store_b32 v0, v95, s[2:3] offset:56                 // 000000003994: DC6A0038 00025F00
	global_store_b32 v0, v96, s[4:5]                           // 00000000399C: DC6A0000 00046000
	global_store_b32 v0, v97, s[4:5] offset:8                  // 0000000039A4: DC6A0008 00046100
	global_store_b32 v0, v98, s[4:5] offset:16                 // 0000000039AC: DC6A0010 00046200
	global_store_b32 v0, v99, s[4:5] offset:24                 // 0000000039B4: DC6A0018 00046300
	global_store_b32 v0, v100, s[4:5] offset:32                // 0000000039BC: DC6A0020 00046400
	global_store_b32 v0, v101, s[4:5] offset:40                // 0000000039C4: DC6A0028 00046500
	global_store_b32 v0, v102, s[4:5] offset:48                // 0000000039CC: DC6A0030 00046600
	global_store_b32 v0, v103, s[4:5] offset:56                // 0000000039D4: DC6A0038 00046700
	global_store_b32 v0, v104, s[6:7]                          // 0000000039DC: DC6A0000 00066800
	global_store_b32 v0, v105, s[6:7] offset:8                 // 0000000039E4: DC6A0008 00066900
	global_store_b32 v0, v106, s[6:7] offset:16                // 0000000039EC: DC6A0010 00066A00
	global_store_b32 v0, v107, s[6:7] offset:24                // 0000000039F4: DC6A0018 00066B00
	global_store_b32 v0, v108, s[6:7] offset:32                // 0000000039FC: DC6A0020 00066C00
	global_store_b32 v0, v109, s[6:7] offset:40                // 000000003A04: DC6A0028 00066D00
	global_store_b32 v0, v110, s[6:7] offset:48                // 000000003A0C: DC6A0030 00066E00
	global_store_b32 v0, v111, s[6:7] offset:56                // 000000003A14: DC6A0038 00066F00
	global_store_b32 v0, v112, s[8:9]                          // 000000003A1C: DC6A0000 00087000
	global_store_b32 v0, v113, s[8:9] offset:8                 // 000000003A24: DC6A0008 00087100
	global_store_b32 v0, v114, s[8:9] offset:16                // 000000003A2C: DC6A0010 00087200
	global_store_b32 v0, v115, s[8:9] offset:24                // 000000003A34: DC6A0018 00087300
	global_store_b32 v0, v116, s[8:9] offset:32                // 000000003A3C: DC6A0020 00087400
	global_store_b32 v0, v117, s[8:9] offset:40                // 000000003A44: DC6A0028 00087500
	global_store_b32 v0, v118, s[8:9] offset:48                // 000000003A4C: DC6A0030 00087600
	global_store_b32 v0, v119, s[8:9] offset:56                // 000000003A54: DC6A0038 00087700
	global_store_b32 v0, v120, s[10:11]                        // 000000003A5C: DC6A0000 000A7800
	global_store_b32 v0, v121, s[10:11] offset:8               // 000000003A64: DC6A0008 000A7900
	global_store_b32 v0, v122, s[10:11] offset:16              // 000000003A6C: DC6A0010 000A7A00
	global_store_b32 v0, v123, s[10:11] offset:24              // 000000003A74: DC6A0018 000A7B00
	global_store_b32 v0, v124, s[10:11] offset:32              // 000000003A7C: DC6A0020 000A7C00
	global_store_b32 v0, v125, s[10:11] offset:40              // 000000003A84: DC6A0028 000A7D00
	global_store_b32 v0, v126, s[10:11] offset:48              // 000000003A8C: DC6A0030 000A7E00
	global_store_b32 v0, v127, s[10:11] offset:56              // 000000003A94: DC6A0038 000A7F00
	global_store_b32 v0, v128, s[12:13]                        // 000000003A9C: DC6A0000 000C8000
	global_store_b32 v0, v129, s[12:13] offset:8               // 000000003AA4: DC6A0008 000C8100
	global_store_b32 v0, v130, s[12:13] offset:16              // 000000003AAC: DC6A0010 000C8200
	global_store_b32 v0, v131, s[12:13] offset:24              // 000000003AB4: DC6A0018 000C8300
	global_store_b32 v0, v132, s[12:13] offset:32              // 000000003ABC: DC6A0020 000C8400
	global_store_b32 v0, v133, s[12:13] offset:40              // 000000003AC4: DC6A0028 000C8500
	global_store_b32 v0, v134, s[12:13] offset:48              // 000000003ACC: DC6A0030 000C8600
	global_store_b32 v0, v135, s[12:13] offset:56              // 000000003AD4: DC6A0038 000C8700
	global_store_b32 v0, v144, s[14:15]                        // 000000003ADC: DC6A0000 000E9000
	global_store_b32 v0, v145, s[14:15] offset:8               // 000000003AE4: DC6A0008 000E9100
	global_store_b32 v0, v146, s[14:15] offset:16              // 000000003AEC: DC6A0010 000E9200
	global_store_b32 v0, v147, s[14:15] offset:24              // 000000003AF4: DC6A0018 000E9300
	global_store_b32 v0, v148, s[14:15] offset:32              // 000000003AFC: DC6A0020 000E9400
	global_store_b32 v0, v149, s[14:15] offset:40              // 000000003B04: DC6A0028 000E9500
	global_store_b32 v0, v150, s[14:15] offset:48              // 000000003B0C: DC6A0030 000E9600
	global_store_b32 v0, v151, s[14:15] offset:56              // 000000003B14: DC6A0038 000E9700
	global_store_b32 v0, v152, s[0:1]                          // 000000003B1C: DC6A0000 00009800
	global_store_b32 v0, v153, s[0:1] offset:8                 // 000000003B24: DC6A0008 00009900
	global_store_b32 v0, v154, s[0:1] offset:16                // 000000003B2C: DC6A0010 00009A00
	global_store_b32 v0, v155, s[0:1] offset:24                // 000000003B34: DC6A0018 00009B00
	global_store_b32 v0, v156, s[0:1] offset:32                // 000000003B3C: DC6A0020 00009C00
	global_store_b32 v0, v157, s[0:1] offset:40                // 000000003B44: DC6A0028 00009D00
	global_store_b32 v0, v158, s[0:1] offset:48                // 000000003B4C: DC6A0030 00009E00
	global_store_b32 v0, v159, s[0:1] offset:56                // 000000003B54: DC6A0038 00009F00
	s_waitcnt_vscnt null, 0x0                                  // 000000003B5C: BC7C0000
	s_endpgm                                                   // 000000003B60: BFB00000
