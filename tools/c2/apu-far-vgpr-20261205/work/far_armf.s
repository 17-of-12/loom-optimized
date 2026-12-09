
/home/user/projects/loom-optimized/tools/c2/apu-far-port-20261205/work/compile-f/f16.g_ink_attention_flash2_far.hsaco:	file format elf64-amdgpu

Disassembly of section .text:

0000000000001000 <g_ink_attention_flash2_far>:
	s_load_b256 s[4:11], s[0:1], 0x10                          // 000000001000: F40C0100 F8000010
	s_mov_b32 s61, 0                                           // 000000001008: BEBD0080
	s_cmp_eq_i32 s61, s61                                      // 00000000100C: BF003D3D
	s_mov_b32 s60, 1                                           // 000000001010: BEBC0081
	s_mov_b32 s59, 0                                           // 000000001014: BEBB0080
	s_mov_b32 s58, 1                                           // 000000001018: BEBA0081
	s_load_b64 s[12:13], s[0:1], null                          // 00000000101C: F4040300 F8000000
	s_mov_b32 s57, 16                                          // 000000001024: BEB90090
	s_waitcnt lgkmcnt(0)                                       // 000000001028: BF89FC07
	s_load_b32 s56, s[8:9], null                               // 00000000102C: F4000E04 F8000000
	s_load_b32 s55, s[0:1], 0xc                                // 000000001034: F4000DC0 F800000C
	s_load_b64 s[14:15], s[0:1], 0x50                          // 00000000103C: F4040380 F8000050
	s_load_b256 s[16:23], s[0:1], 0x30                         // 000000001044: F40C0400 F8000030
	s_cselect_b32 s54, s58, s59                                // 00000000104C: 98363B3A
	s_mov_b32 s53, 8                                           // 000000001050: BEB50088
	s_mov_b32 s52, 0x400                                       // 000000001054: BEB400FF 00000400
	s_mov_b32 s51, 0x420                                       // 00000000105C: BEB300FF 00000420
	s_waitcnt lgkmcnt(0)                                       // 000000001064: BF89FC07
	s_cmp_lt_u32 s2, s56                                       // 000000001068: BF0A3802
	s_delay_alu instid0(SALU_CYCLE_1)                          // 00000000106C: BF870009
	s_cselect_b32 s60, s60, s61                                // 000000001070: 983C3D3C
	s_lshl_b32 s50, s2, 2                                      // 000000001074: 84328202
	s_load_b32 s49, s[8:9], s50 offset:0x4                     // 000000001078: F4000C44 64000004
	s_cmp_lg_i32 s60, 0                                        // 000000001080: BF01803C
	s_waitcnt lgkmcnt(0)                                       // 000000001084: BF89FC07
	v_mov_b32_e32 v1, s49                                      // 000000001088: 7E020231
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 00000000108C: BF870091
	v_readlane_b32 s50, v1, 0                                  // 000000001090: D7600032 00010101
	s_cselect_b32 s50, s50, s61                                // 000000001098: 98323D32
	s_lshl_b32 s48, s50, 4                                     // 00000000109C: 84308432
	s_load_b32 s47, s[6:7], s48                                // 0000000010A0: F4000BC3 60000000
	s_lshl_b32 s48, s50, 4                                     // 0000000010A8: 84308432
	s_load_b32 s46, s[6:7], s48 offset:0x4                     // 0000000010AC: F4000B83 60000004
	s_waitcnt lgkmcnt(0)                                       // 0000000010B4: BF89FC07
	v_mov_b32_e32 v1, s47                                      // 0000000010B8: 7E02022F
	s_delay_alu instid0(VALU_DEP_1) | instskip(SKIP_1) | instid1(VALU_DEP_1)// 0000000010BC: BF8700A1
	v_readlane_b32 s48, v1, 0                                  // 0000000010C0: D7600030 00010101
	v_mov_b32_e32 v1, s46                                      // 0000000010C8: 7E02022E
	v_readlane_b32 s45, v1, 0                                  // 0000000010CC: D760002D 00010101
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000010D4: BF870001
	s_lshr_b32 s44, s45, 4                                     // 0000000010D8: 852C842D
	s_and_b32 s43, s44, 7                                      // 0000000010DC: 8B2B872C
	s_and_b32 s44, s44, 1                                      // 0000000010E0: 8B2C812C
	s_cmp_eq_i32 s43, s61                                      // 0000000010E4: BF003D2B
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000010E8: BF870009
	s_cselect_b32 s42, s58, s59                                // 0000000010EC: 982A3B3A
	s_cmp_eq_i32 s44, s61                                      // 0000000010F0: BF003D2C
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000010F4: BF870009
	s_cselect_b32 s44, s58, s59                                // 0000000010F8: 982C3B3A
	s_lshl_b32 s41, s50, 4                                     // 0000000010FC: 84298432
	s_cmp_ge_u32 s50, s57                                      // 000000001100: BF093932
	s_load_b32 s40, s[6:7], s41                                // 000000001104: F4000A03 52000000
	s_cselect_b32 s39, s57, s61                                // 00000000110C: 98273D39
	s_sub_u32 s39, s50, s39                                    // 000000001110: 80A72732
	s_cmp_lt_u32 s39, s12                                      // 000000001114: BF0A0C27
	s_load_b32 s38, s[6:7], s41 offset:0x4                     // 000000001118: F4000983 52000004
	s_cselect_b32 s41, s58, s59                                // 000000001120: 98293B3A
	s_cmp_lg_i32 s41, 0                                        // 000000001124: BF018029
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001128: BF870009
	s_cselect_b32 s39, s39, s50                                // 00000000112C: 98273227
	s_lshl_b32 s37, s39, 4                                     // 000000001130: 84258427
	s_load_b32 s36, s[6:7], s37                                // 000000001134: F4000903 4A000000
	s_load_b32 s35, s[6:7], s37 offset:0x4                     // 00000000113C: F40008C3 4A000004
	s_waitcnt lgkmcnt(0)                                       // 000000001144: BF89FC07
	s_mov_b32 s56, s61                                         // 000000001148: BEB8003D
	s_mov_b32 s49, s54                                         // 00000000114C: BEB10036
	s_cmp_lt_i32 s56, s57                                      // 000000001150: BF043938
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001154: BF870009
	s_cbranch_scc0 48                                          // 000000001158: BFA10030 <g_ink_attention_flash2_far+0x21c>
	s_add_u32 s47, s39, s56                                    // 00000000115C: 802F3827
	s_cmp_lt_u32 s47, s12                                      // 000000001160: BF0A0C2F
	s_mov_b32 s46, s6                                          // 000000001164: BEAE0006
	v_mov_b32_e32 v1, 0                                        // 000000001168: 7E020280
	s_cselect_b32 s37, s47, s39                                // 00000000116C: 9825272F
	s_lshl_b32 s37, s37, 4                                     // 000000001170: 84258425
	s_add_u32 s0, s46, s37                                     // 000000001174: 8000252E
	s_mov_b32 s34, s7                                          // 000000001178: BEA20007
	s_addc_u32 s1, s34, 0                                      // 00000000117C: 82018022
	s_add_u32 s8, s46, s37                                     // 000000001180: 8008252E
	s_addc_u32 s9, s34, 0                                      // 000000001184: 82098022
	s_add_u32 s24, s46, s37                                    // 000000001188: 8018252E
	global_load_b32 v2, v1, s[0:1]                             // 00000000118C: DC520000 02000001
	global_load_b32 v3, v1, s[8:9] offset:4                    // 000000001194: DC520004 03080001
	s_addc_u32 s25, s34, 0                                     // 00000000119C: 82198022
	global_load_b32 v1, v1, s[24:25] offset:8                  // 0000000011A0: DC520008 01180001
	s_add_u32 s46, s35, s56                                    // 0000000011A8: 802E3823
	s_mov_b64 s[0:1], exec                                     // 0000000011AC: BE80017E
	s_waitcnt vmcnt(2)                                         // 0000000011B0: BF890BF7
	.long 0xd4420008                                           // 0000000011B4: D4420008
	v_cndmask_b32_e32 v0, v2, v36, vcc_lo                      // 0000000011B8: 02004902
	s_waitcnt vmcnt(1)                                         // 0000000011BC: BF8907F7
	.long 0xd4420018                                           // 0000000011C0: D4420018
	v_cndmask_b32_e32 v0, v3, v46, vcc_lo                      // 0000000011C4: 02005D03
	s_waitcnt vmcnt(0)                                         // 0000000011C8: BF8903F7
	.long 0xd445001a                                           // 0000000011CC: D445001A
	v_cndmask_b32_e32 v0, v1, v128, vcc_lo                     // 0000000011D0: 02010101
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_3)      // 0000000011D4: BF870182
	s_and_b64 s[8:9], s[8:9], s[24:25]                         // 0000000011D8: 8B881808
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000011DC: BF870001
	s_and_b64 s[8:9], s[8:9], s[26:27]                         // 0000000011E0: 8B881A08
	s_cmp_lt_u32 s47, s12                                      // 0000000011E4: BF0A0C2F
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000011E8: BF870009
	s_cselect_b32 s46, s8, s59                                 // 0000000011EC: 982E3B08
	s_cmp_lt_u32 s47, s12                                      // 0000000011F0: BF0A0C2F
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000011F4: BF870009
	s_cselect_b32 s47, s9, s59                                 // 0000000011F8: 982F3B09
	s_cmp_lg_i32 s49, 0                                        // 0000000011FC: BF018031
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001200: BF870009
	s_cselect_b32 s8, s46, s59                                 // 000000001204: 98083B2E
	s_cselect_b32 s9, s47, s59                                 // 000000001208: 98093B2F
	s_add_u32 s56, s56, 1                                      // 00000000120C: 80388138
	s_and_b64 s[0:1], s[8:9], s[0:1]                           // 000000001210: 8B800008
	s_cselect_b32 s49, s58, s59                                // 000000001214: 98313B3A
	s_branch 65485                                             // 000000001218: BFA0FFCD <g_ink_attention_flash2_far+0x150>
	s_mov_b32 s56, -16                                         // 00000000121C: BEB800D0
	s_add_u32 s56, s38, s56                                    // 000000001220: 80383826
	s_cmp_eq_i32 s36, s40                                      // 000000001224: BF002824
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001228: BF870009
	s_cselect_b32 s47, s58, s59                                // 00000000122C: 982F3B3A
	s_cmp_eq_i32 s35, s56                                      // 000000001230: BF003823
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001234: BF870009
	s_cselect_b32 s56, s58, s59                                // 000000001238: 98383B3A
	s_and_b32 s49, s49, s41                                    // 00000000123C: 8B312931
	s_cmp_lg_i32 s49, 0                                        // 000000001240: BF018031
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001244: BF870009
	s_cselect_b32 s49, s58, s59                                // 000000001248: 98313B3A
	s_and_b32 s49, s49, s47                                    // 00000000124C: 8B312F31
	s_cmp_lg_i32 s49, 0                                        // 000000001250: BF018031
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001254: BF870009
	s_cselect_b32 s49, s58, s59                                // 000000001258: 98313B3A
	s_and_b32 s56, s49, s56                                    // 00000000125C: 8B383831
	s_cmp_lg_i32 s56, 0                                        // 000000001260: BF018038
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001264: BF870009
	s_cselect_b32 s56, s58, s59                                // 000000001268: 98383B3A
	s_xor_b32 s56, s56, s54                                    // 00000000126C: 8D383638
	s_cmp_lg_i32 s56, 0                                        // 000000001270: BF018038
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001274: BF870009
	s_cselect_b32 s56, s58, s59                                // 000000001278: 98383B3A
	s_and_b32 s56, s56, s44                                    // 00000000127C: 8B382C38
	s_cmp_lg_i32 s56, 0                                        // 000000001280: BF018038
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001284: BF870009
	s_cselect_b32 s56, s58, s59                                // 000000001288: 98383B3A
	s_or_b32 s56, s42, s56                                     // 00000000128C: 8C38382A
	s_cmp_lg_i32 s56, 0                                        // 000000001290: BF018038
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001294: BF870009
	s_cselect_b32 s56, s58, s59                                // 000000001298: 98383B3A
	s_cmp_ge_u32 s45, s51                                      // 00000000129C: BF09332D
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000012A0: BF870009
	s_cselect_b32 s51, s58, s59                                // 0000000012A4: 98333B3A
	s_and_b32 s60, s60, s56                                    // 0000000012A8: 8B3C383C
	s_cmp_lg_i32 s60, 0                                        // 0000000012AC: BF01803C
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000012B0: BF870009
	s_cselect_b32 s60, s58, s59                                // 0000000012B4: 983C3B3A
	s_and_b32 s60, s60, s51                                    // 0000000012B8: 8B3C333C
	s_cmp_lg_i32 s60, 0                                        // 0000000012BC: BF01803C
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000012C0: BF870009
	s_cbranch_scc0 3248                                        // 0000000012C4: BFA10CB0 <g_ink_attention_flash2_far+0x3588>
	v_lshrrev_b32_e32 v119, 5, v0                              // 0000000012C8: 32EE0085
	v_and_b32_e32 v118, 31, v0                                 // 0000000012CC: 36EC009F
	s_sub_u32 s60, s45, s52                                    // 0000000012D0: 80BC342D
	s_lshr_b32 s60, s60, 5                                     // 0000000012D4: 853C853C
	s_sub_u32 s56, s60, 1                                      // 0000000012D8: 80B8813C
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 0000000012DC: BF870112
	.long 0xd72d0001                                           // 0000000012E0: D72D0001
	v_cndmask_b32_e32 v0, v119, v255, vcc_lo                   // 0000000012E4: 0201FF77
	.long 0x55555556                                           // 0000000012E8: 55555556
	v_lshrrev_b32_e32 v117, 4, v118                            // 0000000012EC: 32EAEC84
	s_lshl_b32 s52, s60, 5                                     // 0000000012F0: 8434853C
	s_sub_u32 s53, s53, s43                                    // 0000000012F4: 80B52B35
	v_mov_b32_e32 v2, s50                                      // 0000000012F8: 7E040232
	s_delay_alu instid0(VALU_DEP_3)                            // 0000000012FC: BF870003
	v_lshl_add_u32 v3, v1, 1, v1                               // 000000001300: D6460003 04050301
	.long 0xd4490000                                           // 000000001308: D4490000
	v_cndmask_b32_e32 v0, v1, v53, vcc_lo                      // 00000000130C: 02006B01
	v_and_b32_e32 v116, 15, v118                               // 000000001310: 36E8EC8F
	.long 0xd4450008                                           // 000000001314: D4450008
	v_cndmask_b32_e32 v0, v117, v128, vcc_lo                   // 000000001318: 02010175
	s_mov_b64 s[24:25], exec                                   // 00000000131C: BE98017E
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000001320: BF870214
	v_sub_nc_u32_e32 v115, v119, v3                            // 000000001324: 4CE60777
	s_and_b64 s[0:1], s[0:1], s[24:25]                         // 000000001328: 8B801800
	s_cselect_b32 s53, s58, s59                                // 00000000132C: 98353B3A
	s_waitcnt lgkmcnt(0)                                       // 000000001330: BF89FC07
	s_mov_b32 s51, s53                                         // 000000001334: BEB30035
	v_mov_b32_e32 v114, v2                                     // 000000001338: 7EE40302
	s_mov_b32 s53, s61                                         // 00000000133C: BEB5003D
	.long 0xd4410000                                           // 000000001340: D4410000
	v_cndmask_b32_e32 v1, s53, v1, vcc_lo                      // 000000001344: 02020235
	s_mov_b64 s[24:25], exec                                   // 000000001348: BE98017E
	s_delay_alu instid0(VALU_DEP_1)                            // 00000000134C: BF870001
	s_and_b64 s[0:1], s[0:1], s[24:25]                         // 000000001350: 8B801800
	s_cbranch_scc0 84                                          // 000000001354: BFA10054 <g_ink_attention_flash2_far+0x4a8>
	v_add_nc_u32_e32 v3, 16, v114                              // 000000001358: 4A06E490
	v_lshlrev_b32_e32 v4, 4, v114                              // 00000000135C: 3008E484
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_1)// 000000001360: BF8700C2
	.long 0xd4490000                                           // 000000001364: D4490000
	v_cndmask_b32_e32 v0, v3, v12, vcc_lo                      // 000000001368: 02001903
	global_load_b32 v5, v4, s[6:7]                             // 00000000136C: DC520000 05060004
	global_load_b32 v4, v4, s[6:7] offset:4                    // 000000001374: DC520004 04060004
	v_cndmask_b32_e64 v6, v114, v3, s0                         // 00000000137C: D5010006 00020772
	v_lshlrev_b32_e32 v7, 4, v6                                // 000000001384: 300E0C84
	global_load_b32 v8, v7, s[6:7]                             // 000000001388: DC520000 08060007
	global_load_b32 v7, v7, s[6:7] offset:4                    // 000000001390: DC520004 07060007
	s_waitcnt vmcnt(0)                                         // 000000001398: BF8903F7
	s_mov_b32 s50, s61                                         // 00000000139C: BEB2003D
	s_mov_b32 s49, s54                                         // 0000000013A0: BEB10036
	s_cmp_lt_i32 s50, s57                                      // 0000000013A4: BF043932
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000013A8: BF870009
	s_cbranch_scc0 38                                          // 0000000013AC: BFA10026 <g_ink_attention_flash2_far+0x448>
	v_add_nc_u32_e32 v9, s50, v6                               // 0000000013B0: 4A120C32
	v_add_nc_u32_e32 v10, s50, v7                              // 0000000013B4: 4A140E32
	s_mov_b64 s[24:25], exec                                   // 0000000013B8: BE98017E
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000013BC: BF870092
	.long 0xd449001a                                           // 0000000013C0: D449001A
	v_cndmask_b32_e32 v0, v9, v12, vcc_lo                      // 0000000013C4: 02001909
	v_cndmask_b32_e64 v9, v6, v9, s26                          // 0000000013C8: D5010009 006A1306
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000013D0: BF870001
	v_lshlrev_b32_e32 v9, 4, v9                                // 0000000013D4: 30121284
	global_load_b32 v11, v9, s[6:7]                            // 0000000013D8: DC520000 0B060009
	global_load_b32 v12, v9, s[6:7] offset:4                   // 0000000013E0: DC520004 0C060009
	global_load_b32 v9, v9, s[6:7] offset:8                    // 0000000013E8: DC520008 09060009
	s_waitcnt vmcnt(2)                                         // 0000000013F0: BF890BF7
	.long 0xd442001c                                           // 0000000013F4: D442001C
	v_cndmask_b32_e32 v1, v11, v8, vcc_lo                      // 0000000013F8: 0202110B
	s_waitcnt vmcnt(1)                                         // 0000000013FC: BF8907F7
	.long 0xd442001e                                           // 000000001400: D442001E
	v_cndmask_b32_e32 v1, v12, v10, vcc_lo                     // 000000001404: 0202150C
	s_waitcnt vmcnt(0)                                         // 000000001408: BF8903F7
	.long 0xd4450020                                           // 00000000140C: D4450020
	v_cndmask_b32_e32 v0, v9, v128, vcc_lo                     // 000000001410: 02010109
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_3)      // 000000001414: BF870182
	s_and_b64 s[28:29], s[28:29], s[30:31]                     // 000000001418: 8B9C1E1C
	s_delay_alu instid0(VALU_DEP_1)                            // 00000000141C: BF870001
	s_and_b64 s[28:29], s[28:29], s[32:33]                     // 000000001420: 8B9C201C
	s_and_b64 s[26:27], s[28:29], s[26:27]                     // 000000001424: 8B9A1A1C
	s_cmp_lg_i32 s49, 0                                        // 000000001428: BF018031
	s_delay_alu instid0(SALU_CYCLE_1)                          // 00000000142C: BF870009
	s_cselect_b32 s26, s26, s59                                // 000000001430: 981A3B1A
	s_cselect_b32 s27, s27, s59                                // 000000001434: 981B3B1B
	s_add_u32 s50, s50, 1                                      // 000000001438: 80328132
	s_and_b64 s[24:25], s[26:27], s[24:25]                     // 00000000143C: 8B98181A
	s_cselect_b32 s49, s58, s59                                // 000000001440: 98313B3A
	s_branch 65495                                             // 000000001444: BFA0FFD7 <g_ink_attention_flash2_far+0x3a4>
	v_add_nc_u32_e32 v4, 16, v4                                // 000000001448: 4A080890
	.long 0xd4420018                                           // 00000000144C: D4420018
	v_cndmask_b32_e32 v1, v8, v5, vcc_lo                       // 000000001450: 02020B08
	s_cmp_lg_i32 s49, 0                                        // 000000001454: BF018031
	s_mov_b64 s[26:27], exec                                   // 000000001458: BE9A017E
	s_cselect_b32 s28, s0, s59                                 // 00000000145C: 981C3B00
	s_delay_alu instid0(VALU_DEP_2)                            // 000000001460: BF870002
	.long 0xd442001e                                           // 000000001464: D442001E
	v_cndmask_b32_e32 v1, v7, v4, vcc_lo                       // 000000001468: 02020907
	s_cselect_b32 s29, s1, s59                                 // 00000000146C: 981D3B01
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000001470: BF870092
	s_and_b64 s[24:25], s[28:29], s[24:25]                     // 000000001474: 8B98181C
	s_and_b64 s[24:25], s[24:25], s[30:31]                     // 000000001478: 8B981E18
	s_cmp_lg_i32 s51, 0                                        // 00000000147C: BF018033
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000001480: BF870009
	s_cselect_b32 s24, s24, s59                                // 000000001484: 98183B18
	s_cselect_b32 s25, s25, s59                                // 000000001488: 98193B19
	s_and_b64 s[0:1], s[24:25], s[0:1]                         // 00000000148C: 8B800018
	v_cndmask_b32_e64 v114, v2, v3, s0                         // 000000001490: D5010072 00020702
	s_add_u32 s53, s53, 1                                      // 000000001498: 80358135
	s_and_b64 s[0:1], s[0:1], s[26:27]                         // 00000000149C: 8B801A00
	s_cselect_b32 s51, s58, s59                                // 0000000014A0: 98333B3A
	s_branch 65446                                             // 0000000014A4: BFA0FFA6 <g_ink_attention_flash2_far+0x340>
	s_mov_b32 s59, 0x400                                       // 0000000014A8: BEBB00FF 00000400
	s_lshl_b32 s58, s13, 1                                     // 0000000014B0: 843A810D
	s_mul_i32 s59, s55, s59                                    // 0000000014B4: 963B3B37
	s_mul_hi_u32 s57, s55, 0x400                               // 0000000014B8: 96B9FF37 00000400
	s_mul_hi_u32 s55, s58, s59                                 // 0000000014C0: 96B73B3A
	s_mul_i32 s54, s58, s57                                    // 0000000014C4: 9636393A
	s_add_u32 s55, s55, s54                                    // 0000000014C8: 80373637
	s_mul_i32 s58, s58, s59                                    // 0000000014CC: 963A3B3A
	v_dual_mov_b32 v113, 0 :: v_dual_add_nc_u32 v112, v114, v116// 0000000014D0: CA200080 7170E972
	s_add_u32 s59, s58, s59                                    // 0000000014D8: 803B3B3A
	s_addc_u32 s57, s55, s57                                   // 0000000014DC: 82393937
	s_mul_i32 s54, s48, 40                                     // 0000000014E0: 9636A830
	s_mul_hi_u32 s53, s48, 40                                  // 0000000014E4: 96B5FF30 00000028
	s_add_u32 s0, s10, s54                                     // 0000000014EC: 8000360A
	s_addc_u32 s1, s11, s53                                    // 0000000014F0: 8201350B
	global_load_b64 v[1:2], v113, s[0:1] offset:32             // 0000000014F4: DC560020 01000071
	s_mov_b32 s54, 0x600                                       // 0000000014FC: BEB600FF 00000600
	s_mul_i32 s54, s3, s54                                     // 000000001504: 96363603
	s_mov_b32 s53, 0x80                                        // 000000001508: BEB500FF 00000080
	s_mul_i32 s53, s3, s53                                     // 000000001510: 96353503
	s_mov_b32 s50, 0x4000                                      // 000000001514: BEB200FF 00004000
	s_mov_b32 s49, 0xfff8fff8                                  // 00000000151C: BEB100FF FFF8FFF8
	s_mov_b32 s48, 0x7f897f89                                  // 000000001524: BEB000FF 7F897F89
	s_mov_b32 s47, 0x100010                                    // 00000000152C: BEAF00FF 00100010
	s_waitcnt vmcnt(0)                                         // 000000001534: BF8903F7
	ds_bpermute_b32 v111, v113, v1                             // 000000001538: DACC0000 6F000171
	ds_bpermute_b32 v113, v113, v2                             // 000000001540: DACC0000 71000271
	v_min_i32_e32 v110, 7, v119                                // 000000001548: 22DCEE87
	.long 0xd44e0000                                           // 00000000154C: D44E0000
	v_cndmask_b32_e32 v0, v119, v136, vcc_lo                   // 000000001550: 02011177
	.long 0xd4490006                                           // 000000001554: D4490006
	v_cndmask_b32_e32 v0, v119, v144, vcc_lo                   // 000000001558: 02012177
	.long 0xd449000c                                           // 00000000155C: D449000C
	v_cndmask_b32_e32 v0, v119, v136, vcc_lo                   // 000000001560: 02011177
	.long 0xd44e0018                                           // 000000001564: D44E0018
	v_cndmask_b32_e32 v0, v116, v136, vcc_lo                   // 000000001568: 02011174
	.long 0xd44e001a                                           // 00000000156C: D44E001A
	v_cndmask_b32_e32 v0, v110, v132, vcc_lo                   // 000000001570: 0201096E
	s_mov_b64 s[28:29], exec                                   // 000000001574: BE9C017E
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_3)// 000000001578: BF870194
	s_and_b64 s[0:1], s[0:1], s[6:7]                           // 00000000157C: 8B800600
	s_xor_b64 s[6:7], s[12:13], s[28:29]                       // 000000001580: 8D861C0C
	v_mad_u32_u24 v1, v112, 24, v115                           // 000000001584: D60B0001 05CDFF70 00000018
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_3)// 000000001590: BF870192
	s_and_b64 s[26:27], s[12:13], s[26:27]                     // 000000001594: 8B9A1A0C
	s_and_b64 s[6:7], s[6:7], s[24:25]                         // 000000001598: 8B861806
	s_or_b64 s[6:7], s[26:27], s[6:7]                          // 00000000159C: 8C86061A
	s_add_u32 s24, s4, s54                                     // 0000000015A0: 80183604
	s_addc_u32 s25, s5, 0                                      // 0000000015A4: 82198005
	s_add_u32 s26, s4, s54                                     // 0000000015A8: 801A3604
	s_addc_u32 s27, s5, 0                                      // 0000000015AC: 821B8005
	s_add_u32 s28, s4, s54                                     // 0000000015B0: 801C3604
	s_addc_u32 s29, s5, 0                                      // 0000000015B4: 821D8005
	s_add_u32 s30, s4, s54                                     // 0000000015B8: 801E3604
	s_addc_u32 s31, s5, 0                                      // 0000000015BC: 821F8005
	s_add_u32 s32, s4, s54                                     // 0000000015C0: 80203604
	s_addc_u32 s33, s5, 0                                      // 0000000015C4: 82218005
	s_add_u32 s34, s4, s54                                     // 0000000015C8: 80223604
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000015CC: BF870001
	v_lshlrev_b32_e32 v109, 9, v1                              // 0000000015D0: 30DA0289
	s_addc_u32 s35, s5, 0                                      // 0000000015D4: 82238005
	s_add_u32 s36, s4, s54                                     // 0000000015D8: 80243604
	s_addc_u32 s37, s5, 0                                      // 0000000015DC: 82258005
	v_mov_b32_e32 v108, s11                                    // 0000000015E0: 7ED8020B
	global_load_b128 v[1:4], v109, s[24:25]                    // 0000000015E4: DC5E0000 0118006D
	global_load_b128 v[5:8], v109, s[24:25] offset:16          // 0000000015EC: DC5E0010 0518006D
	global_load_b128 v[9:12], v109, s[24:25] offset:32         // 0000000015F4: DC5E0020 0918006D
	global_load_b128 v[13:16], v109, s[24:25] offset:48        // 0000000015FC: DC5E0030 0D18006D
	v_and_b32_e32 v107, 3, v118                                // 000000001604: 36D6EC83
	v_mov_b32_e32 v106, 8                                      // 000000001608: 7ED40288
	v_and_b32_e32 v105, 7, v116                                // 00000000160C: 36D2E887
	v_lshrrev_b32_e32 v118, 2, v118                            // 000000001610: 32ECEC82
	v_mov_b32_e32 v104, s58                                    // 000000001614: 7ED0023A
	v_lshl_add_u32 v110, v110, 2, v107                         // 000000001618: D646006E 05AD056E
	v_sub_nc_u32_e32 v106, v119, v106                          // 000000001620: 4CD4D577
	v_lshlrev_b32_e32 v105, 1, v105                            // 000000001624: 30D2D281
	.long 0xd72c0067                                           // 000000001628: D72C0067
	v_cndmask_b32_e32 v0, v118, v136, vcc_lo                   // 00000000162C: 02011176
	v_mov_b32_e32 v102, s59                                    // 000000001630: 7ECC023B
	v_and_b32_e32 v110, 15, v110                               // 000000001634: 36DCDC8F
	v_cndmask_b32_e64 v106, 0, v106, s0                        // 000000001638: D501006A 0002D480
	.long 0xd72c0069                                           // 000000001640: D72C0069
	v_cndmask_b32_e32 v0, v105, v255, vcc_lo                   // 000000001644: 0201FF69
	.long 0x00000400                                           // 000000001648: 00000400
	v_mov_b32_e32 v101, s55                                    // 00000000164C: 7ECA0237
	v_mov_b32_e32 v100, s57                                    // 000000001650: 7EC80239
	.long 0xd72c006e                                           // 000000001654: D72C006E
	v_cndmask_b32_e32 v0, v110, v255, vcc_lo                   // 000000001658: 0201FF6E
	.long 0x00000400                                           // 00000000165C: 00000400
	v_lshl_add_u32 v106, v106, 1, v117                         // 000000001660: D646006A 05D5036A
	v_add_nc_u32_e32 v105, s53, v105                           // 000000001668: 4AD2D235
	v_cndmask_b32_e64 v104, v102, v104, s12                    // 00000000166C: D5010068 0032D166
	v_cndmask_b32_e64 v102, v100, v101, s12                    // 000000001674: D5010066 0032CB64
	v_add_nc_u32_e32 v110, s53, v110                           // 00000000167C: 4ADCDC35
	.long 0xd72c006a                                           // 000000001680: D72C006A
	v_cndmask_b32_e32 v0, v106, v136, vcc_lo                   // 000000001684: 0201116A
	v_cndmask_b32_e64 v101, 0x400, 64, s12                     // 000000001688: D5010065 003180FF 00000400
	s_add_u32 s4, s4, s54                                      // 000000001694: 80043604
	s_addc_u32 s5, s5, 0                                       // 000000001698: 82058005
	s_delay_alu instid0(VALU_DEP_3) | instskip(NEXT) | instid1(VALU_DEP_3)// 00000000169C: BF870193
	v_add_nc_u32_e32 v110, v110, v103                          // 0000000016A0: 4ADCCF6E
	v_add_nc_u32_e32 v106, v105, v106                          // 0000000016A4: 4AD4D569
	global_load_b128 v[17:20], v109, s[26:27] offset:64        // 0000000016A8: DC5E0040 111A006D
	global_load_b128 v[21:24], v109, s[26:27] offset:80        // 0000000016B0: DC5E0050 151A006D
	global_load_b128 v[25:28], v109, s[26:27] offset:96        // 0000000016B8: DC5E0060 191A006D
	global_load_b128 v[29:32], v109, s[26:27] offset:112       // 0000000016C0: DC5E0070 1D1A006D
	v_cndmask_b32_e64 v110, v106, v110, s12                    // 0000000016C8: D501006E 0032DD6A
	global_load_b128 v[33:36], v109, s[28:29] offset:128       // 0000000016D0: DC5E0080 211C006D
	global_load_b128 v[37:40], v109, s[28:29] offset:144       // 0000000016D8: DC5E0090 251C006D
	global_load_b128 v[41:44], v109, s[28:29] offset:160       // 0000000016E0: DC5E00A0 291C006D
	global_load_b128 v[45:48], v109, s[28:29] offset:176       // 0000000016E8: DC5E00B0 2D1C006D
	global_load_b128 v[49:52], v109, s[30:31] offset:192       // 0000000016F0: DC5E00C0 311E006D
	global_load_b128 v[53:56], v109, s[30:31] offset:208       // 0000000016F8: DC5E00D0 351E006D
	global_load_b128 v[57:60], v109, s[30:31] offset:224       // 000000001700: DC5E00E0 391E006D
	global_load_b128 v[61:64], v109, s[30:31] offset:240       // 000000001708: DC5E00F0 3D1E006D
	global_load_b128 v[65:68], v109, s[32:33] offset:256       // 000000001710: DC5E0100 4120006D
	global_load_b128 v[69:72], v109, s[32:33] offset:272       // 000000001718: DC5E0110 4520006D
	global_load_b128 v[73:76], v109, s[32:33] offset:288       // 000000001720: DC5E0120 4920006D
	global_load_b128 v[77:80], v109, s[32:33] offset:304       // 000000001728: DC5E0130 4D20006D
	global_load_b128 v[81:84], v109, s[34:35] offset:320       // 000000001730: DC5E0140 5122006D
	global_load_b128 v[85:88], v109, s[34:35] offset:336       // 000000001738: DC5E0150 5522006D
	global_load_b128 v[89:92], v109, s[34:35] offset:352       // 000000001740: DC5E0160 5922006D
	global_load_b128 v[93:96], v109, s[34:35] offset:368       // 000000001748: DC5E0170 5D22006D
	global_load_b128 v[97:100], v109, s[36:37] offset:384      // 000000001750: DC5E0180 6124006D
	global_load_b128 v[120:123], v109, s[36:37] offset:400     // 000000001758: DC5E0190 7824006D
	global_load_b128 v[124:127], v109, s[36:37] offset:416     // 000000001760: DC5E01A0 7C24006D
	global_load_b128 v[128:131], v109, s[36:37] offset:432     // 000000001768: DC5E01B0 8024006D
	global_load_b128 v[132:135], v109, s[4:5] offset:448       // 000000001770: DC5E01C0 8404006D
	global_load_b128 v[136:139], v109, s[4:5] offset:464       // 000000001778: DC5E01D0 8804006D
	global_load_b128 v[140:143], v109, s[4:5] offset:480       // 000000001780: DC5E01E0 8C04006D
	global_load_b128 v[144:147], v109, s[4:5] offset:496       // 000000001788: DC5E01F0 9004006D
	s_waitcnt lgkmcnt(1)                                       // 000000001790: BF89FC17
	.long 0xd7000469                                           // 000000001794: D7000469
	v_cndmask_b32_e32 v1, s10, v111, vcc_lo                    // 000000001798: 0202DE0A
	s_waitcnt lgkmcnt(0)                                       // 00000000179C: BF89FC07
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000017A0: BF870001
	v_add_co_ci_u32_e64 v106, s4, v108, v113, s4               // 0000000017A4: D520046A 0012E36C
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000017AC: BF870001
	v_mov_b32_e32 v108, v105                                   // 0000000017B0: 7ED80369
	v_mov_b32_e32 v109, v106                                   // 0000000017B4: 7EDA036A
	global_load_b32 v167, v[105:106], off                      // 0000000017B8: DC520000 A77C0069
	global_load_b32 v166, v[108:109], off offset:4             // 0000000017C0: DC520004 A67C006C
	s_waitcnt vmcnt(33)                                        // 0000000017C8: BF8987F7
	v_mul_f32_e32 v165, 0x3e0293ee, v1                         // 0000000017CC: 114A02FF 3E0293EE
	v_mul_f32_e32 v164, 0x3e0293ee, v2                         // 0000000017D4: 114804FF 3E0293EE
	v_mul_f32_e32 v163, 0x3e0293ee, v3                         // 0000000017DC: 114606FF 3E0293EE
	v_mul_f32_e32 v162, 0x3e0293ee, v4                         // 0000000017E4: 114408FF 3E0293EE
	s_waitcnt vmcnt(32)                                        // 0000000017EC: BF8983F7
	v_mul_f32_e32 v161, 0x3e0293ee, v5                         // 0000000017F0: 11420AFF 3E0293EE
	v_mul_f32_e32 v160, 0x3e0293ee, v6                         // 0000000017F8: 11400CFF 3E0293EE
	v_mul_f32_e32 v159, 0x3e0293ee, v7                         // 000000001800: 113E0EFF 3E0293EE
	v_mul_f32_e32 v158, 0x3e0293ee, v8                         // 000000001808: 113C10FF 3E0293EE
	s_waitcnt vmcnt(31)                                        // 000000001810: BF897FF7
	v_mul_f32_e32 v157, 0x3e0293ee, v9                         // 000000001814: 113A12FF 3E0293EE
	v_mul_f32_e32 v156, 0x3e0293ee, v10                        // 00000000181C: 113814FF 3E0293EE
	v_mul_f32_e32 v155, 0x3e0293ee, v11                        // 000000001824: 113616FF 3E0293EE
	v_mul_f32_e32 v154, 0x3e0293ee, v12                        // 00000000182C: 113418FF 3E0293EE
	s_waitcnt vmcnt(30)                                        // 000000001834: BF897BF7
	v_mul_f32_e32 v153, 0x3e0293ee, v13                        // 000000001838: 11321AFF 3E0293EE
	v_mul_f32_e32 v152, 0x3e0293ee, v14                        // 000000001840: 11301CFF 3E0293EE
	v_mul_f32_e32 v151, 0x3e0293ee, v15                        // 000000001848: 112E1EFF 3E0293EE
	v_mul_f32_e32 v150, 0x3e0293ee, v16                        // 000000001850: 112C20FF 3E0293EE
	v_cvt_f16_f32_e32 v109.l, v165                             // 000000001858: 7EDA15A5
	v_cvt_f16_f32_e32 v108.l, v164                             // 00000000185C: 7ED815A4
	v_cvt_f16_f32_e32 v106.l, v163                             // 000000001860: 7ED415A3
	v_cvt_f16_f32_e32 v105.l, v162                             // 000000001864: 7ED215A2
	v_cvt_f16_f32_e32 v103.l, v161                             // 000000001868: 7ECE15A1
	v_cvt_f16_f32_e32 v16.l, v160                              // 00000000186C: 7E2015A0
	v_cvt_f16_f32_e32 v15.l, v159                              // 000000001870: 7E1E159F
	v_cvt_f16_f32_e32 v14.l, v158                              // 000000001874: 7E1C159E
	v_cvt_f16_f32_e32 v13.l, v157                              // 000000001878: 7E1A159D
	v_cvt_f16_f32_e32 v12.l, v156                              // 00000000187C: 7E18159C
	v_cvt_f16_f32_e32 v11.l, v155                              // 000000001880: 7E16159B
	v_cvt_f16_f32_e32 v10.l, v154                              // 000000001884: 7E14159A
	v_cvt_f16_f32_e32 v9.l, v153                               // 000000001888: 7E121599
	v_cvt_f16_f32_e32 v8.l, v152                               // 00000000188C: 7E101598
	v_cvt_f16_f32_e32 v7.l, v151                               // 000000001890: 7E0E1597
	v_cvt_f16_f32_e32 v6.l, v150                               // 000000001894: 7E0C1596
	v_bfe_u32 v165, v109, 0, 16                                // 000000001898: D61000A5 0241016D
	s_waitcnt vmcnt(29)                                        // 0000000018A0: BF8977F7
	v_mul_f32_e32 v164, 0x3e0293ee, v17                        // 0000000018A4: 114822FF 3E0293EE
	v_mul_f32_e32 v163, 0x3e0293ee, v18                        // 0000000018AC: 114624FF 3E0293EE
	v_mul_f32_e32 v162, 0x3e0293ee, v19                        // 0000000018B4: 114426FF 3E0293EE
	v_mul_f32_e32 v161, 0x3e0293ee, v20                        // 0000000018BC: 114228FF 3E0293EE
	s_waitcnt vmcnt(28)                                        // 0000000018C4: BF8973F7
	v_mul_f32_e32 v160, 0x3e0293ee, v21                        // 0000000018C8: 11402AFF 3E0293EE
	v_mul_f32_e32 v159, 0x3e0293ee, v22                        // 0000000018D0: 113E2CFF 3E0293EE
	v_mul_f32_e32 v158, 0x3e0293ee, v23                        // 0000000018D8: 113C2EFF 3E0293EE
	v_mul_f32_e32 v157, 0x3e0293ee, v24                        // 0000000018E0: 113A30FF 3E0293EE
	s_waitcnt vmcnt(27)                                        // 0000000018E8: BF896FF7
	v_mul_f32_e32 v156, 0x3e0293ee, v25                        // 0000000018EC: 113832FF 3E0293EE
	v_mul_f32_e32 v155, 0x3e0293ee, v26                        // 0000000018F4: 113634FF 3E0293EE
	v_mul_f32_e32 v154, 0x3e0293ee, v27                        // 0000000018FC: 113436FF 3E0293EE
	v_mul_f32_e32 v153, 0x3e0293ee, v28                        // 000000001904: 113238FF 3E0293EE
	s_waitcnt vmcnt(26)                                        // 00000000190C: BF896BF7
	v_mul_f32_e32 v152, 0x3e0293ee, v29                        // 000000001910: 11303AFF 3E0293EE
	v_mul_f32_e32 v151, 0x3e0293ee, v30                        // 000000001918: 112E3CFF 3E0293EE
	v_mul_f32_e32 v150, 0x3e0293ee, v31                        // 000000001920: 112C3EFF 3E0293EE
	v_mul_f32_e32 v149, 0x3e0293ee, v32                        // 000000001928: 112A40FF 3E0293EE
	v_cvt_f16_f32_e32 v109.l, v164                             // 000000001930: 7EDA15A4
	v_bfe_u32 v164, v108, 0, 16                                // 000000001934: D61000A4 0241016C
	v_bfe_u32 v148, v106, 0, 16                                // 00000000193C: D6100094 0241016A
	v_cvt_f16_f32_e32 v108.l, v163                             // 000000001944: 7ED815A3
	v_bfe_u32 v163, v105, 0, 16                                // 000000001948: D61000A3 02410169
	v_bfe_u32 v106, v103, 0, 16                                // 000000001950: D610006A 02410167
	v_cvt_f16_f32_e32 v105.l, v162                             // 000000001958: 7ED215A2
	v_bfe_u32 v162, v16, 0, 16                                 // 00000000195C: D61000A2 02410110
	v_bfe_u32 v103, v15, 0, 16                                 // 000000001964: D6100067 0241010F
	v_cvt_f16_f32_e32 v32.l, v161                              // 00000000196C: 7E4015A1
	v_bfe_u32 v161, v14, 0, 16                                 // 000000001970: D61000A1 0241010E
	v_bfe_u32 v31, v13, 0, 16                                  // 000000001978: D610001F 0241010D
	v_cvt_f16_f32_e32 v30.l, v160                              // 000000001980: 7E3C15A0
	v_bfe_u32 v160, v12, 0, 16                                 // 000000001984: D61000A0 0241010C
	v_bfe_u32 v29, v11, 0, 16                                  // 00000000198C: D610001D 0241010B
	v_cvt_f16_f32_e32 v28.l, v159                              // 000000001994: 7E38159F
	v_bfe_u32 v159, v10, 0, 16                                 // 000000001998: D610009F 0241010A
	v_bfe_u32 v27, v9, 0, 16                                   // 0000000019A0: D610001B 02410109
	v_cvt_f16_f32_e32 v26.l, v158                              // 0000000019A8: 7E34159E
	v_bfe_u32 v158, v8, 0, 16                                  // 0000000019AC: D610009E 02410108
	v_bfe_u32 v25, v7, 0, 16                                   // 0000000019B4: D6100019 02410107
	s_waitcnt vmcnt(25)                                        // 0000000019BC: BF8967F7
	v_mul_f32_e32 v33, 0x3e0293ee, v33                         // 0000000019C0: 104242FF 3E0293EE
	v_mul_f32_e32 v34, 0x3e0293ee, v34                         // 0000000019C8: 104444FF 3E0293EE
	v_mul_f32_e32 v35, 0x3e0293ee, v35                         // 0000000019D0: 104646FF 3E0293EE
	v_mul_f32_e32 v36, 0x3e0293ee, v36                         // 0000000019D8: 104848FF 3E0293EE
	v_cvt_f16_f32_e32 v24.l, v157                              // 0000000019E0: 7E30159D
	v_bfe_u32 v157, v6, 0, 16                                  // 0000000019E4: D610009D 02410106
	s_waitcnt vmcnt(24)                                        // 0000000019EC: BF8963F7
	v_mul_f32_e32 v37, 0x3e0293ee, v37                         // 0000000019F0: 104A4AFF 3E0293EE
	v_mul_f32_e32 v38, 0x3e0293ee, v38                         // 0000000019F8: 104C4CFF 3E0293EE
	v_mul_f32_e32 v39, 0x3e0293ee, v39                         // 000000001A00: 104E4EFF 3E0293EE
	v_mul_f32_e32 v40, 0x3e0293ee, v40                         // 000000001A08: 105050FF 3E0293EE
	s_waitcnt vmcnt(23)                                        // 000000001A10: BF895FF7
	v_mul_f32_e32 v41, 0x3e0293ee, v41                         // 000000001A14: 105252FF 3E0293EE
	v_mul_f32_e32 v42, 0x3e0293ee, v42                         // 000000001A1C: 105454FF 3E0293EE
	v_mul_f32_e32 v43, 0x3e0293ee, v43                         // 000000001A24: 105656FF 3E0293EE
	v_mul_f32_e32 v44, 0x3e0293ee, v44                         // 000000001A2C: 105858FF 3E0293EE
	s_waitcnt vmcnt(22)                                        // 000000001A34: BF895BF7
	v_mul_f32_e32 v45, 0x3e0293ee, v45                         // 000000001A38: 105A5AFF 3E0293EE
	v_mul_f32_e32 v46, 0x3e0293ee, v46                         // 000000001A40: 105C5CFF 3E0293EE
	v_mul_f32_e32 v47, 0x3e0293ee, v47                         // 000000001A48: 105E5EFF 3E0293EE
	v_mul_f32_e32 v48, 0x3e0293ee, v48                         // 000000001A50: 106060FF 3E0293EE
	s_waitcnt vmcnt(21)                                        // 000000001A58: BF8957F7
	v_mul_f32_e32 v49, 0x3e0293ee, v49                         // 000000001A5C: 106262FF 3E0293EE
	v_mul_f32_e32 v50, 0x3e0293ee, v50                         // 000000001A64: 106464FF 3E0293EE
	v_mul_f32_e32 v51, 0x3e0293ee, v51                         // 000000001A6C: 106666FF 3E0293EE
	v_mul_f32_e32 v52, 0x3e0293ee, v52                         // 000000001A74: 106868FF 3E0293EE
	s_waitcnt vmcnt(20)                                        // 000000001A7C: BF8953F7
	v_mul_f32_e32 v53, 0x3e0293ee, v53                         // 000000001A80: 106A6AFF 3E0293EE
	v_mul_f32_e32 v54, 0x3e0293ee, v54                         // 000000001A88: 106C6CFF 3E0293EE
	v_mul_f32_e32 v55, 0x3e0293ee, v55                         // 000000001A90: 106E6EFF 3E0293EE
	v_mul_f32_e32 v56, 0x3e0293ee, v56                         // 000000001A98: 107070FF 3E0293EE
	s_waitcnt vmcnt(19)                                        // 000000001AA0: BF894FF7
	v_mul_f32_e32 v57, 0x3e0293ee, v57                         // 000000001AA4: 107272FF 3E0293EE
	v_mul_f32_e32 v58, 0x3e0293ee, v58                         // 000000001AAC: 107474FF 3E0293EE
	v_mul_f32_e32 v59, 0x3e0293ee, v59                         // 000000001AB4: 107676FF 3E0293EE
	v_mul_f32_e32 v60, 0x3e0293ee, v60                         // 000000001ABC: 107878FF 3E0293EE
	s_waitcnt vmcnt(18)                                        // 000000001AC4: BF894BF7
	v_mul_f32_e32 v61, 0x3e0293ee, v61                         // 000000001AC8: 107A7AFF 3E0293EE
	v_mul_f32_e32 v62, 0x3e0293ee, v62                         // 000000001AD0: 107C7CFF 3E0293EE
	v_mul_f32_e32 v63, 0x3e0293ee, v63                         // 000000001AD8: 107E7EFF 3E0293EE
	v_mul_f32_e32 v64, 0x3e0293ee, v64                         // 000000001AE0: 108080FF 3E0293EE
	s_waitcnt vmcnt(17)                                        // 000000001AE8: BF8947F7
	v_mul_f32_e32 v65, 0x3e0293ee, v65                         // 000000001AEC: 108282FF 3E0293EE
	v_mul_f32_e32 v66, 0x3e0293ee, v66                         // 000000001AF4: 108484FF 3E0293EE
	v_mul_f32_e32 v67, 0x3e0293ee, v67                         // 000000001AFC: 108686FF 3E0293EE
	v_mul_f32_e32 v68, 0x3e0293ee, v68                         // 000000001B04: 108888FF 3E0293EE
	s_waitcnt vmcnt(16)                                        // 000000001B0C: BF8943F7
	v_mul_f32_e32 v69, 0x3e0293ee, v69                         // 000000001B10: 108A8AFF 3E0293EE
	v_mul_f32_e32 v70, 0x3e0293ee, v70                         // 000000001B18: 108C8CFF 3E0293EE
	v_mul_f32_e32 v71, 0x3e0293ee, v71                         // 000000001B20: 108E8EFF 3E0293EE
	v_mul_f32_e32 v72, 0x3e0293ee, v72                         // 000000001B28: 109090FF 3E0293EE
	s_waitcnt vmcnt(15)                                        // 000000001B30: BF893FF7
	v_mul_f32_e32 v73, 0x3e0293ee, v73                         // 000000001B34: 109292FF 3E0293EE
	v_mul_f32_e32 v74, 0x3e0293ee, v74                         // 000000001B3C: 109494FF 3E0293EE
	v_mul_f32_e32 v75, 0x3e0293ee, v75                         // 000000001B44: 109696FF 3E0293EE
	v_mul_f32_e32 v76, 0x3e0293ee, v76                         // 000000001B4C: 109898FF 3E0293EE
	v_cvt_f16_f32_e32 v23.l, v156                              // 000000001B54: 7E2E159C
	s_waitcnt vmcnt(14)                                        // 000000001B58: BF893BF7
	v_mul_f32_e32 v156, 0x3e0293ee, v77                        // 000000001B5C: 11389AFF 3E0293EE
	v_mul_f32_e32 v78, 0x3e0293ee, v78                         // 000000001B64: 109C9CFF 3E0293EE
	v_mul_f32_e32 v79, 0x3e0293ee, v79                         // 000000001B6C: 109E9EFF 3E0293EE
	v_mul_f32_e32 v80, 0x3e0293ee, v80                         // 000000001B74: 10A0A0FF 3E0293EE
	v_cvt_f16_f32_e32 v77.l, v155                              // 000000001B7C: 7E9A159B
	s_waitcnt vmcnt(13)                                        // 000000001B80: BF8937F7
	v_mul_f32_e32 v155, 0x3e0293ee, v81                        // 000000001B84: 1136A2FF 3E0293EE
	v_mul_f32_e32 v82, 0x3e0293ee, v82                         // 000000001B8C: 10A4A4FF 3E0293EE
	v_mul_f32_e32 v83, 0x3e0293ee, v83                         // 000000001B94: 10A6A6FF 3E0293EE
	v_mul_f32_e32 v84, 0x3e0293ee, v84                         // 000000001B9C: 10A8A8FF 3E0293EE
	v_cvt_f16_f32_e32 v81.l, v154                              // 000000001BA4: 7EA2159A
	s_waitcnt vmcnt(12)                                        // 000000001BA8: BF8933F7
	v_mul_f32_e32 v154, 0x3e0293ee, v85                        // 000000001BAC: 1134AAFF 3E0293EE
	v_mul_f32_e32 v86, 0x3e0293ee, v86                         // 000000001BB4: 10ACACFF 3E0293EE
	v_mul_f32_e32 v87, 0x3e0293ee, v87                         // 000000001BBC: 10AEAEFF 3E0293EE
	v_mul_f32_e32 v88, 0x3e0293ee, v88                         // 000000001BC4: 10B0B0FF 3E0293EE
	v_cvt_f16_f32_e32 v85.l, v153                              // 000000001BCC: 7EAA1599
	s_waitcnt vmcnt(11)                                        // 000000001BD0: BF892FF7
	v_mul_f32_e32 v153, 0x3e0293ee, v89                        // 000000001BD4: 1132B2FF 3E0293EE
	v_mul_f32_e32 v90, 0x3e0293ee, v90                         // 000000001BDC: 10B4B4FF 3E0293EE
	v_mul_f32_e32 v91, 0x3e0293ee, v91                         // 000000001BE4: 10B6B6FF 3E0293EE
	v_mul_f32_e32 v92, 0x3e0293ee, v92                         // 000000001BEC: 10B8B8FF 3E0293EE
	v_cvt_f16_f32_e32 v89.l, v152                              // 000000001BF4: 7EB21598
	s_waitcnt vmcnt(10)                                        // 000000001BF8: BF892BF7
	v_mul_f32_e32 v152, 0x3e0293ee, v93                        // 000000001BFC: 1130BAFF 3E0293EE
	v_mul_f32_e32 v94, 0x3e0293ee, v94                         // 000000001C04: 10BCBCFF 3E0293EE
	v_mul_f32_e32 v95, 0x3e0293ee, v95                         // 000000001C0C: 10BEBEFF 3E0293EE
	v_mul_f32_e32 v96, 0x3e0293ee, v96                         // 000000001C14: 10C0C0FF 3E0293EE
	v_cvt_f16_f32_e32 v93.l, v151                              // 000000001C1C: 7EBA1597
	s_waitcnt vmcnt(9)                                         // 000000001C20: BF8927F7
	v_mul_f32_e32 v151, 0x3e0293ee, v97                        // 000000001C24: 112EC2FF 3E0293EE
	v_mul_f32_e32 v98, 0x3e0293ee, v98                         // 000000001C2C: 10C4C4FF 3E0293EE
	v_mul_f32_e32 v99, 0x3e0293ee, v99                         // 000000001C34: 10C6C6FF 3E0293EE
	v_mul_f32_e32 v100, 0x3e0293ee, v100                       // 000000001C3C: 10C8C8FF 3E0293EE
	v_cvt_f16_f32_e32 v97.l, v150                              // 000000001C44: 7EC21596
	s_waitcnt vmcnt(8)                                         // 000000001C48: BF8923F7
	v_mul_f32_e32 v150, 0x3e0293ee, v120                       // 000000001C4C: 112CF0FF 3E0293EE
	v_mul_f32_e32 v121, 0x3e0293ee, v121                       // 000000001C54: 10F2F2FF 3E0293EE
	v_mul_f32_e32 v122, 0x3e0293ee, v122                       // 000000001C5C: 10F4F4FF 3E0293EE
	v_mul_f32_e32 v123, 0x3e0293ee, v123                       // 000000001C64: 10F6F6FF 3E0293EE
	v_cvt_f16_f32_e32 v120.l, v149                             // 000000001C6C: 7EF01595
	s_waitcnt vmcnt(7)                                         // 000000001C70: BF891FF7
	v_mul_f32_e32 v149, 0x3e0293ee, v124                       // 000000001C74: 112AF8FF 3E0293EE
	v_mul_f32_e32 v125, 0x3e0293ee, v125                       // 000000001C7C: 10FAFAFF 3E0293EE
	v_mul_f32_e32 v126, 0x3e0293ee, v126                       // 000000001C84: 10FCFCFF 3E0293EE
	v_mul_f32_e32 v127, 0x3e0293ee, v127                       // 000000001C8C: 10FEFEFF 3E0293EE
	v_bfe_u32 v124, v109, 0, 16                                // 000000001C94: D610007C 0241016D
	s_waitcnt vmcnt(6)                                         // 000000001C9C: BF891BF7
	v_mul_f32_e32 v128, 0x3e0293ee, v128                       // 000000001CA0: 110100FF 3E0293EE
	v_mul_f32_e32 v129, 0x3e0293ee, v129                       // 000000001CA8: 110302FF 3E0293EE
	v_mul_f32_e32 v130, 0x3e0293ee, v130                       // 000000001CB0: 110504FF 3E0293EE
	v_mul_f32_e32 v131, 0x3e0293ee, v131                       // 000000001CB8: 110706FF 3E0293EE
	v_bfe_u32 v109, v108, 0, 16                                // 000000001CC0: D610006D 0241016C
	v_bfe_u32 v108, v105, 0, 16                                // 000000001CC8: D610006C 02410169
	v_bfe_u32 v105, v32, 0, 16                                 // 000000001CD0: D6100069 02410120
	v_bfe_u32 v32, v30, 0, 16                                  // 000000001CD8: D6100020 0241011E
	v_bfe_u32 v30, v28, 0, 16                                  // 000000001CE0: D610001E 0241011C
	v_bfe_u32 v28, v26, 0, 16                                  // 000000001CE8: D610001C 0241011A
	v_bfe_u32 v26, v24, 0, 16                                  // 000000001CF0: D610001A 02410118
	v_bfe_u32 v24, v23, 0, 16                                  // 000000001CF8: D6100018 02410117
	v_bfe_u32 v77, v77, 0, 16                                  // 000000001D00: D610004D 0241014D
	v_bfe_u32 v81, v81, 0, 16                                  // 000000001D08: D6100051 02410151
	v_bfe_u32 v85, v85, 0, 16                                  // 000000001D10: D6100055 02410155
	v_bfe_u32 v89, v89, 0, 16                                  // 000000001D18: D6100059 02410159
	v_bfe_u32 v93, v93, 0, 16                                  // 000000001D20: D610005D 0241015D
	v_bfe_u32 v97, v97, 0, 16                                  // 000000001D28: D6100061 02410161
	v_bfe_u32 v120, v120, 0, 16                                // 000000001D30: D6100078 02410178
	v_lshl_add_u32 v3, v162, 16, v106                          // 000000001D38: D6460003 05A921A2
	v_cvt_f16_f32_e32 v106.l, v33                              // 000000001D40: 7ED41521
	v_lshl_add_u32 v4, v161, 16, v103                          // 000000001D44: D6460004 059D21A1
	v_cvt_f16_f32_e32 v103.l, v34                              // 000000001D4C: 7ECE1522
	v_lshl_add_u32 v5, v160, 16, v31                           // 000000001D50: D6460005 047D21A0
	v_cvt_f16_f32_e32 v35.l, v35                               // 000000001D58: 7E461523
	v_bfe_u32 v162, v106, 0, 16                                // 000000001D5C: D61000A2 0241016A
	v_cvt_f16_f32_e32 v106.l, v36                              // 000000001D64: 7ED41524
	v_bfe_u32 v161, v103, 0, 16                                // 000000001D68: D61000A1 02410167
	v_lshl_add_u32 v6, v159, 16, v29                           // 000000001D70: D6460006 0475219F
	v_cvt_f16_f32_e32 v103.l, v37                              // 000000001D78: 7ECE1525
	v_bfe_u32 v160, v35, 0, 16                                 // 000000001D7C: D61000A0 02410123
	v_cvt_f16_f32_e32 v38.l, v38                               // 000000001D84: 7E4C1526
	v_bfe_u32 v159, v106, 0, 16                                // 000000001D88: D610009F 0241016A
	v_lshl_add_u32 v7, v158, 16, v27                           // 000000001D90: D6460007 046D219E
	v_cvt_f16_f32_e32 v106.l, v39                              // 000000001D98: 7ED41527
	v_bfe_u32 v158, v103, 0, 16                                // 000000001D9C: D610009E 02410167
	v_cvt_f16_f32_e32 v103.l, v40                              // 000000001DA4: 7ECE1528
	v_bfe_u32 v40, v38, 0, 16                                  // 000000001DA8: D6100028 02410126
	v_lshl_add_u32 v8, v157, 16, v25                           // 000000001DB0: D6460008 0465219D
	v_cvt_f16_f32_e32 v41.l, v41                               // 000000001DB8: 7E521529
	v_bfe_u32 v157, v106, 0, 16                                // 000000001DBC: D610009D 0241016A
	v_cvt_f16_f32_e32 v106.l, v42                              // 000000001DC4: 7ED4152A
	v_bfe_u32 v103, v103, 0, 16                                // 000000001DC8: D6100067 02410167
	v_lshl_add_u32 v2, v163, 16, v148                          // 000000001DD0: D6460002 065121A3
	v_cvt_f16_f32_e32 v43.l, v43                               // 000000001DD8: 7E56152B
	v_bfe_u32 v163, v41, 0, 16                                 // 000000001DDC: D61000A3 02410129
	v_cvt_f16_f32_e32 v44.l, v44                               // 000000001DE4: 7E58152C
	v_bfe_u32 v148, v106, 0, 16                                // 000000001DE8: D6100094 0241016A
	v_lshl_add_u32 v1, v164, 16, v165                          // 000000001DF0: D6460001 069521A4
	s_waitcnt vmcnt(5)                                         // 000000001DF8: BF8917F7
	v_mul_f32_e32 v165, 0x3e0293ee, v132                       // 000000001DFC: 114B08FF 3E0293EE
	v_mul_f32_e32 v164, 0x3e0293ee, v133                       // 000000001E04: 11490AFF 3E0293EE
	v_mul_f32_e32 v106, 0x3e0293ee, v134                       // 000000001E0C: 10D50CFF 3E0293EE
	v_mul_f32_e32 v42, 0x3e0293ee, v135                        // 000000001E14: 10550EFF 3E0293EE
	s_waitcnt vmcnt(4)                                         // 000000001E1C: BF8913F7
	v_mul_f32_e32 v41, 0x3e0293ee, v136                        // 000000001E20: 105310FF 3E0293EE
	v_mul_f32_e32 v39, 0x3e0293ee, v137                        // 000000001E28: 104F12FF 3E0293EE
	v_mul_f32_e32 v38, 0x3e0293ee, v138                        // 000000001E30: 104D14FF 3E0293EE
	v_mul_f32_e32 v37, 0x3e0293ee, v139                        // 000000001E38: 104B16FF 3E0293EE
	s_waitcnt vmcnt(3)                                         // 000000001E40: BF890FF7
	v_mul_f32_e32 v36, 0x3e0293ee, v140                        // 000000001E44: 104918FF 3E0293EE
	v_mul_f32_e32 v35, 0x3e0293ee, v141                        // 000000001E4C: 10471AFF 3E0293EE
	v_mul_f32_e32 v34, 0x3e0293ee, v142                        // 000000001E54: 10451CFF 3E0293EE
	v_mul_f32_e32 v33, 0x3e0293ee, v143                        // 000000001E5C: 10431EFF 3E0293EE
	s_waitcnt vmcnt(2)                                         // 000000001E64: BF890BF7
	v_mul_f32_e32 v9, 0x3e0293ee, v144                         // 000000001E68: 101320FF 3E0293EE
	v_mul_f32_e32 v10, 0x3e0293ee, v145                        // 000000001E70: 101522FF 3E0293EE
	v_mul_f32_e32 v11, 0x3e0293ee, v146                        // 000000001E78: 101724FF 3E0293EE
	v_mul_f32_e32 v12, 0x3e0293ee, v147                        // 000000001E80: 101926FF 3E0293EE
	v_cvt_f16_f32_e32 v13.l, v45                               // 000000001E88: 7E1A152D
	v_cvt_f16_f32_e32 v14.l, v46                               // 000000001E8C: 7E1C152E
	v_cvt_f16_f32_e32 v15.l, v47                               // 000000001E90: 7E1E152F
	v_cvt_f16_f32_e32 v16.l, v48                               // 000000001E94: 7E201530
	v_cvt_f16_f32_e32 v17.l, v49                               // 000000001E98: 7E221531
	v_cvt_f16_f32_e32 v18.l, v50                               // 000000001E9C: 7E241532
	v_cvt_f16_f32_e32 v19.l, v51                               // 000000001EA0: 7E261533
	v_cvt_f16_f32_e32 v20.l, v52                               // 000000001EA4: 7E281534
	v_cvt_f16_f32_e32 v21.l, v53                               // 000000001EA8: 7E2A1535
	v_cvt_f16_f32_e32 v22.l, v54                               // 000000001EAC: 7E2C1536
	v_cvt_f16_f32_e32 v23.l, v55                               // 000000001EB0: 7E2E1537
	v_cvt_f16_f32_e32 v25.l, v56                               // 000000001EB4: 7E321538
	v_cvt_f16_f32_e32 v27.l, v57                               // 000000001EB8: 7E361539
	v_cvt_f16_f32_e32 v29.l, v58                               // 000000001EBC: 7E3A153A
	v_cvt_f16_f32_e32 v31.l, v59                               // 000000001EC0: 7E3E153B
	v_cvt_f16_f32_e32 v45.l, v60                               // 000000001EC4: 7E5A153C
	v_cvt_f16_f32_e32 v46.l, v61                               // 000000001EC8: 7E5C153D
	v_cvt_f16_f32_e32 v47.l, v62                               // 000000001ECC: 7E5E153E
	v_cvt_f16_f32_e32 v48.l, v63                               // 000000001ED0: 7E60153F
	v_cvt_f16_f32_e32 v49.l, v64                               // 000000001ED4: 7E621540
	v_cvt_f16_f32_e32 v50.l, v65                               // 000000001ED8: 7E641541
	v_cvt_f16_f32_e32 v51.l, v66                               // 000000001EDC: 7E661542
	v_cvt_f16_f32_e32 v52.l, v67                               // 000000001EE0: 7E681543
	v_cvt_f16_f32_e32 v53.l, v68                               // 000000001EE4: 7E6A1544
	v_cvt_f16_f32_e32 v54.l, v69                               // 000000001EE8: 7E6C1545
	v_cvt_f16_f32_e32 v55.l, v70                               // 000000001EEC: 7E6E1546
	v_cvt_f16_f32_e32 v56.l, v71                               // 000000001EF0: 7E701547
	v_cvt_f16_f32_e32 v57.l, v72                               // 000000001EF4: 7E721548
	v_cvt_f16_f32_e32 v58.l, v73                               // 000000001EF8: 7E741549
	v_cvt_f16_f32_e32 v59.l, v74                               // 000000001EFC: 7E76154A
	v_cvt_f16_f32_e32 v60.l, v75                               // 000000001F00: 7E78154B
	v_cvt_f16_f32_e32 v61.l, v76                               // 000000001F04: 7E7A154C
	v_cvt_f16_f32_e32 v62.l, v156                              // 000000001F08: 7E7C159C
	v_cvt_f16_f32_e32 v63.l, v78                               // 000000001F0C: 7E7E154E
	v_cvt_f16_f32_e32 v64.l, v79                               // 000000001F10: 7E80154F
	v_cvt_f16_f32_e32 v65.l, v80                               // 000000001F14: 7E821550
	v_cvt_f16_f32_e32 v66.l, v155                              // 000000001F18: 7E84159B
	v_cvt_f16_f32_e32 v67.l, v82                               // 000000001F1C: 7E861552
	v_cvt_f16_f32_e32 v68.l, v83                               // 000000001F20: 7E881553
	v_cvt_f16_f32_e32 v69.l, v84                               // 000000001F24: 7E8A1554
	v_cvt_f16_f32_e32 v70.l, v154                              // 000000001F28: 7E8C159A
	v_cvt_f16_f32_e32 v71.l, v86                               // 000000001F2C: 7E8E1556
	v_cvt_f16_f32_e32 v72.l, v87                               // 000000001F30: 7E901557
	v_cvt_f16_f32_e32 v73.l, v88                               // 000000001F34: 7E921558
	v_cvt_f16_f32_e32 v74.l, v153                              // 000000001F38: 7E941599
	v_cvt_f16_f32_e32 v75.l, v90                               // 000000001F3C: 7E96155A
	v_cvt_f16_f32_e32 v76.l, v91                               // 000000001F40: 7E98155B
	v_cvt_f16_f32_e32 v78.l, v92                               // 000000001F44: 7E9C155C
	v_cvt_f16_f32_e32 v79.l, v152                              // 000000001F48: 7E9E1598
	v_cvt_f16_f32_e32 v80.l, v94                               // 000000001F4C: 7EA0155E
	v_cvt_f16_f32_e32 v82.l, v95                               // 000000001F50: 7EA4155F
	v_cvt_f16_f32_e32 v83.l, v96                               // 000000001F54: 7EA61560
	v_cvt_f16_f32_e32 v84.l, v151                              // 000000001F58: 7EA81597
	v_cvt_f16_f32_e32 v86.l, v98                               // 000000001F5C: 7EAC1562
	v_cvt_f16_f32_e32 v87.l, v99                               // 000000001F60: 7EAE1563
	v_cvt_f16_f32_e32 v88.l, v100                              // 000000001F64: 7EB01564
	v_cvt_f16_f32_e32 v90.l, v150                              // 000000001F68: 7EB41596
	v_cvt_f16_f32_e32 v91.l, v121                              // 000000001F6C: 7EB61579
	v_cvt_f16_f32_e32 v92.l, v122                              // 000000001F70: 7EB8157A
	v_cvt_f16_f32_e32 v94.l, v123                              // 000000001F74: 7EBC157B
	v_cvt_f16_f32_e32 v95.l, v149                              // 000000001F78: 7EBE1595
	v_cvt_f16_f32_e32 v96.l, v125                              // 000000001F7C: 7EC0157D
	v_cvt_f16_f32_e32 v98.l, v126                              // 000000001F80: 7EC4157E
	v_cvt_f16_f32_e32 v99.l, v127                              // 000000001F84: 7EC6157F
	v_cvt_f16_f32_e32 v100.l, v128                             // 000000001F88: 7EC81580
	v_cvt_f16_f32_e32 v121.l, v129                             // 000000001F8C: 7EF21581
	v_cvt_f16_f32_e32 v122.l, v130                             // 000000001F90: 7EF41582
	v_cvt_f16_f32_e32 v123.l, v131                             // 000000001F94: 7EF61583
	v_cvt_f16_f32_e32 v125.l, v165                             // 000000001F98: 7EFA15A5
	v_cvt_f16_f32_e32 v126.l, v164                             // 000000001F9C: 7EFC15A4
	v_cvt_f16_f32_e32 v106.l, v106                             // 000000001FA0: 7ED4156A
	v_cvt_f16_f32_e32 v42.l, v42                               // 000000001FA4: 7E54152A
	v_cvt_f16_f32_e32 v41.l, v41                               // 000000001FA8: 7E521529
	v_cvt_f16_f32_e32 v39.l, v39                               // 000000001FAC: 7E4E1527
	v_cvt_f16_f32_e32 v38.l, v38                               // 000000001FB0: 7E4C1526
	v_cvt_f16_f32_e32 v37.l, v37                               // 000000001FB4: 7E4A1525
	v_cvt_f16_f32_e32 v36.l, v36                               // 000000001FB8: 7E481524
	v_cvt_f16_f32_e32 v35.l, v35                               // 000000001FBC: 7E461523
	v_cvt_f16_f32_e32 v34.l, v34                               // 000000001FC0: 7E441522
	v_cvt_f16_f32_e32 v33.l, v33                               // 000000001FC4: 7E421521
	v_cvt_f16_f32_e32 v9.l, v9                                 // 000000001FC8: 7E121509
	v_cvt_f16_f32_e32 v10.l, v10                               // 000000001FCC: 7E14150A
	v_cvt_f16_f32_e32 v11.l, v11                               // 000000001FD0: 7E16150B
	v_cvt_f16_f32_e32 v12.l, v12                               // 000000001FD4: 7E18150C
	v_bfe_u32 v43, v43, 0, 16                                  // 000000001FD8: D610002B 0241012B
	v_bfe_u32 v44, v44, 0, 16                                  // 000000001FE0: D610002C 0241012C
	v_bfe_u32 v13, v13, 0, 16                                  // 000000001FE8: D610000D 0241010D
	v_bfe_u32 v14, v14, 0, 16                                  // 000000001FF0: D610000E 0241010E
	v_bfe_u32 v15, v15, 0, 16                                  // 000000001FF8: D610000F 0241010F
	v_bfe_u32 v16, v16, 0, 16                                  // 000000002000: D6100010 02410110
	v_bfe_u32 v17, v17, 0, 16                                  // 000000002008: D6100011 02410111
	v_bfe_u32 v18, v18, 0, 16                                  // 000000002010: D6100012 02410112
	v_bfe_u32 v19, v19, 0, 16                                  // 000000002018: D6100013 02410113
	v_bfe_u32 v20, v20, 0, 16                                  // 000000002020: D6100014 02410114
	v_bfe_u32 v21, v21, 0, 16                                  // 000000002028: D6100015 02410115
	v_bfe_u32 v22, v22, 0, 16                                  // 000000002030: D6100016 02410116
	v_bfe_u32 v23, v23, 0, 16                                  // 000000002038: D6100017 02410117
	v_bfe_u32 v151, v25, 0, 16                                 // 000000002040: D6100097 02410119
	v_bfe_u32 v152, v27, 0, 16                                 // 000000002048: D6100098 0241011B
	v_bfe_u32 v153, v29, 0, 16                                 // 000000002050: D6100099 0241011D
	v_bfe_u32 v154, v31, 0, 16                                 // 000000002058: D610009A 0241011F
	v_bfe_u32 v45, v45, 0, 16                                  // 000000002060: D610002D 0241012D
	v_bfe_u32 v46, v46, 0, 16                                  // 000000002068: D610002E 0241012E
	v_bfe_u32 v47, v47, 0, 16                                  // 000000002070: D610002F 0241012F
	v_bfe_u32 v48, v48, 0, 16                                  // 000000002078: D6100030 02410130
	v_bfe_u32 v49, v49, 0, 16                                  // 000000002080: D6100031 02410131
	v_bfe_u32 v50, v50, 0, 16                                  // 000000002088: D6100032 02410132
	v_bfe_u32 v51, v51, 0, 16                                  // 000000002090: D6100033 02410133
	v_bfe_u32 v52, v52, 0, 16                                  // 000000002098: D6100034 02410134
	v_bfe_u32 v53, v53, 0, 16                                  // 0000000020A0: D6100035 02410135
	v_bfe_u32 v54, v54, 0, 16                                  // 0000000020A8: D6100036 02410136
	v_bfe_u32 v55, v55, 0, 16                                  // 0000000020B0: D6100037 02410137
	v_bfe_u32 v56, v56, 0, 16                                  // 0000000020B8: D6100038 02410138
	v_bfe_u32 v57, v57, 0, 16                                  // 0000000020C0: D6100039 02410139
	v_bfe_u32 v58, v58, 0, 16                                  // 0000000020C8: D610003A 0241013A
	v_bfe_u32 v59, v59, 0, 16                                  // 0000000020D0: D610003B 0241013B
	v_bfe_u32 v60, v60, 0, 16                                  // 0000000020D8: D610003C 0241013C
	v_bfe_u32 v61, v61, 0, 16                                  // 0000000020E0: D610003D 0241013D
	v_bfe_u32 v62, v62, 0, 16                                  // 0000000020E8: D610003E 0241013E
	v_bfe_u32 v63, v63, 0, 16                                  // 0000000020F0: D610003F 0241013F
	v_bfe_u32 v64, v64, 0, 16                                  // 0000000020F8: D6100040 02410140
	v_bfe_u32 v65, v65, 0, 16                                  // 000000002100: D6100041 02410141
	v_bfe_u32 v66, v66, 0, 16                                  // 000000002108: D6100042 02410142
	v_bfe_u32 v67, v67, 0, 16                                  // 000000002110: D6100043 02410143
	v_bfe_u32 v68, v68, 0, 16                                  // 000000002118: D6100044 02410144
	v_bfe_u32 v69, v69, 0, 16                                  // 000000002120: D6100045 02410145
	v_bfe_u32 v70, v70, 0, 16                                  // 000000002128: D6100046 02410146
	v_bfe_u32 v71, v71, 0, 16                                  // 000000002130: D6100047 02410147
	v_bfe_u32 v72, v72, 0, 16                                  // 000000002138: D6100048 02410148
	v_bfe_u32 v73, v73, 0, 16                                  // 000000002140: D6100049 02410149
	v_bfe_u32 v74, v74, 0, 16                                  // 000000002148: D610004A 0241014A
	v_bfe_u32 v75, v75, 0, 16                                  // 000000002150: D610004B 0241014B
	v_bfe_u32 v76, v76, 0, 16                                  // 000000002158: D610004C 0241014C
	v_bfe_u32 v78, v78, 0, 16                                  // 000000002160: D610004E 0241014E
	v_bfe_u32 v79, v79, 0, 16                                  // 000000002168: D610004F 0241014F
	v_bfe_u32 v80, v80, 0, 16                                  // 000000002170: D6100050 02410150
	v_bfe_u32 v82, v82, 0, 16                                  // 000000002178: D6100052 02410152
	v_bfe_u32 v83, v83, 0, 16                                  // 000000002180: D6100053 02410153
	v_bfe_u32 v84, v84, 0, 16                                  // 000000002188: D6100054 02410154
	v_bfe_u32 v86, v86, 0, 16                                  // 000000002190: D6100056 02410156
	v_bfe_u32 v87, v87, 0, 16                                  // 000000002198: D6100057 02410157
	v_bfe_u32 v88, v88, 0, 16                                  // 0000000021A0: D6100058 02410158
	v_bfe_u32 v90, v90, 0, 16                                  // 0000000021A8: D610005A 0241015A
	v_bfe_u32 v91, v91, 0, 16                                  // 0000000021B0: D610005B 0241015B
	v_bfe_u32 v92, v92, 0, 16                                  // 0000000021B8: D610005C 0241015C
	v_bfe_u32 v94, v94, 0, 16                                  // 0000000021C0: D610005E 0241015E
	v_bfe_u32 v95, v95, 0, 16                                  // 0000000021C8: D610005F 0241015F
	v_bfe_u32 v96, v96, 0, 16                                  // 0000000021D0: D6100060 02410160
	v_bfe_u32 v98, v98, 0, 16                                  // 0000000021D8: D6100062 02410162
	v_bfe_u32 v99, v99, 0, 16                                  // 0000000021E0: D6100063 02410163
	v_bfe_u32 v100, v100, 0, 16                                // 0000000021E8: D6100064 02410164
	v_bfe_u32 v121, v121, 0, 16                                // 0000000021F0: D6100079 02410179
	v_bfe_u32 v122, v122, 0, 16                                // 0000000021F8: D610007A 0241017A
	v_bfe_u32 v123, v123, 0, 16                                // 000000002200: D610007B 0241017B
	v_bfe_u32 v150, v125, 0, 16                                // 000000002208: D6100096 0241017D
	v_bfe_u32 v149, v126, 0, 16                                // 000000002210: D6100095 0241017E
	v_bfe_u32 v106, v106, 0, 16                                // 000000002218: D610006A 0241016A
	v_bfe_u32 v42, v42, 0, 16                                  // 000000002220: D610002A 0241012A
	v_bfe_u32 v41, v41, 0, 16                                  // 000000002228: D6100029 02410129
	v_bfe_u32 v39, v39, 0, 16                                  // 000000002230: D6100027 02410127
	v_bfe_u32 v38, v38, 0, 16                                  // 000000002238: D6100026 02410126
	v_bfe_u32 v37, v37, 0, 16                                  // 000000002240: D6100025 02410125
	v_bfe_u32 v165, v36, 0, 16                                 // 000000002248: D61000A5 02410124
	v_bfe_u32 v164, v35, 0, 16                                 // 000000002250: D61000A4 02410123
	v_bfe_u32 v156, v34, 0, 16                                 // 000000002258: D610009C 02410122
	v_bfe_u32 v155, v33, 0, 16                                 // 000000002260: D610009B 02410121
	v_bfe_u32 v9, v9, 0, 16                                    // 000000002268: D6100009 02410109
	v_bfe_u32 v10, v10, 0, 16                                  // 000000002270: D610000A 0241010A
	v_bfe_u32 v11, v11, 0, 16                                  // 000000002278: D610000B 0241010B
	v_bfe_u32 v12, v12, 0, 16                                  // 000000002280: D610000C 0241010C
	v_lshl_add_u32 v124, v109, 16, v124                        // 000000002288: D646007C 05F1216D
	v_lshl_add_u32 v125, v105, 16, v108                        // 000000002290: D646007D 05B12169
	v_lshl_add_u32 v126, v30, 16, v32                          // 000000002298: D646007E 0481211E
	v_lshl_add_u32 v127, v26, 16, v28                          // 0000000022A0: D646007F 0471211A
	v_lshl_add_u32 v128, v77, 16, v24                          // 0000000022A8: D6460080 0461214D
	v_lshl_add_u32 v129, v85, 16, v81                          // 0000000022B0: D6460081 05452155
	v_lshl_add_u32 v130, v93, 16, v89                          // 0000000022B8: D6460082 0565215D
	v_lshl_add_u32 v131, v120, 16, v97                         // 0000000022C0: D6460083 05852178
	v_lshl_add_u32 v24, v161, 16, v162                         // 0000000022C8: D6460018 068921A1
	v_lshl_add_u32 v25, v159, 16, v160                         // 0000000022D0: D6460019 0681219F
	v_lshl_add_u32 v26, v40, 16, v158                          // 0000000022D8: D646001A 06792128
	v_lshl_add_u32 v27, v103, 16, v157                         // 0000000022E0: D646001B 06752167
	v_lshl_add_u32 v28, v148, 16, v163                         // 0000000022E8: D646001C 068D2194
	v_lshl_add_u32 v29, v44, 16, v43                           // 0000000022F0: D646001D 04AD212C
	v_lshl_add_u32 v30, v14, 16, v13                           // 0000000022F8: D646001E 0435210E
	v_lshl_add_u32 v31, v16, 16, v15                           // 000000002300: D646001F 043D2110
	v_lshl_add_u32 v13, v18, 16, v17                           // 000000002308: D646000D 04452112
	v_lshl_add_u32 v14, v20, 16, v19                           // 000000002310: D646000E 044D2114
	v_lshl_add_u32 v15, v22, 16, v21                           // 000000002318: D646000F 04552116
	v_lshl_add_u32 v16, v151, 16, v23                          // 000000002320: D6460010 045D2197
	v_lshl_add_u32 v17, v153, 16, v152                         // 000000002328: D6460011 06612199
	v_lshl_add_u32 v18, v45, 16, v154                          // 000000002330: D6460012 0669212D
	v_lshl_add_u32 v19, v47, 16, v46                           // 000000002338: D6460013 04B9212F
	v_lshl_add_u32 v20, v49, 16, v48                           // 000000002340: D6460014 04C12131
	v_lshl_add_u32 v32, v51, 16, v50                           // 000000002348: D6460020 04C92133
	v_lshl_add_u32 v33, v53, 16, v52                           // 000000002350: D6460021 04D12135
	v_lshl_add_u32 v34, v55, 16, v54                           // 000000002358: D6460022 04D92137
	v_lshl_add_u32 v35, v57, 16, v56                           // 000000002360: D6460023 04E12139
	v_lshl_add_u32 v36, v59, 16, v58                           // 000000002368: D6460024 04E9213B
	v_lshl_add_u32 v163, v61, 16, v60                          // 000000002370: D64600A3 04F1213D
	v_lshl_add_u32 v162, v63, 16, v62                          // 000000002378: D64600A2 04F9213F
	v_lshl_add_u32 v161, v65, 16, v64                          // 000000002380: D64600A1 05012141
	v_lshl_add_u32 v40, v67, 16, v66                           // 000000002388: D6460028 05092143
	v_lshl_add_u32 v160, v69, 16, v68                          // 000000002390: D64600A0 05112145
	v_lshl_add_u32 v159, v71, 16, v70                          // 000000002398: D646009F 05192147
	v_lshl_add_u32 v43, v73, 16, v72                           // 0000000023A0: D646002B 05212149
	v_lshl_add_u32 v44, v75, 16, v74                           // 0000000023A8: D646002C 0529214B
	v_lshl_add_u32 v45, v78, 16, v76                           // 0000000023B0: D646002D 0531214E
	v_lshl_add_u32 v46, v80, 16, v79                           // 0000000023B8: D646002E 053D2150
	v_lshl_add_u32 v47, v83, 16, v82                           // 0000000023C0: D646002F 05492153
	v_lshl_add_u32 v48, v86, 16, v84                           // 0000000023C8: D6460030 05512156
	v_lshl_add_u32 v49, v88, 16, v87                           // 0000000023D0: D6460031 055D2158
	v_lshl_add_u32 v50, v91, 16, v90                           // 0000000023D8: D6460032 0569215B
	v_lshl_add_u32 v51, v94, 16, v92                           // 0000000023E0: D6460033 0571215E
	v_lshl_add_u32 v52, v96, 16, v95                           // 0000000023E8: D6460034 057D2160
	v_lshl_add_u32 v53, v99, 16, v98                           // 0000000023F0: D6460035 05892163
	v_lshl_add_u32 v54, v121, 16, v100                         // 0000000023F8: D6460036 05912179
	v_lshl_add_u32 v55, v123, 16, v122                         // 000000002400: D6460037 05E9217B
	v_lshl_add_u32 v56, v149, 16, v150                         // 000000002408: D6460038 06592195
	v_lshl_add_u32 v57, v42, 16, v106                          // 000000002410: D6460039 05A9212A
	v_lshl_add_u32 v58, v39, 16, v41                           // 000000002418: D646003A 04A52127
	v_lshl_add_u32 v59, v37, 16, v38                           // 000000002420: D646003B 04992125
	v_lshl_add_u32 v60, v164, 16, v165                         // 000000002428: D646003C 069521A4
	v_lshl_add_u32 v61, v155, 16, v156                         // 000000002430: D646003D 0671219B
	v_lshl_add_u32 v62, v10, 16, v9                            // 000000002438: D646003E 0425210A
	v_lshl_add_u32 v63, v12, 16, v11                           // 000000002440: D646003F 042D210C
	v_mov_b32_e32 v9, 0                                        // 000000002448: 7E120280
	v_mov_b32_e32 v164, 0xff61b1e6                             // 00000000244C: 7F4802FF FF61B1E6
	v_mov_b32_e32 v37, v163                                    // 000000002454: 7E4A03A3
	v_mov_b32_e32 v38, v162                                    // 000000002458: 7E4C03A2
	v_mov_b32_e32 v39, v161                                    // 00000000245C: 7E4E03A1
	v_mov_b32_e32 v41, v160                                    // 000000002460: 7E5203A0
	v_mov_b32_e32 v42, v159                                    // 000000002464: 7E54039F
	s_waitcnt vmcnt(1)                                         // 000000002468: BF8907F7
	v_readlane_b32 s59, v167, 0                                // 00000000246C: D760003B 000101A7
	s_waitcnt vmcnt(0)                                         // 000000002474: BF8903F7
	v_readlane_b32 s58, v166, 0                                // 000000002478: D760003A 000101A6
	v_mov_b32_e32 v165, s17                                    // 000000002480: 7F4A0211
	.long 0xd70004a3                                           // 000000002484: D70004A3
	v_cndmask_b32_e32 v1, s16, v104, vcc_lo                    // 000000002488: 0202D010
	v_mov_b32_e32 v162, 0                                      // 00000000248C: 7F440280
	s_mul_i32 s57, s59, s50                                    // 000000002490: 9639323B
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_4) | instid1(VALU_DEP_4)// 000000002494: BF870254
	s_mul_i32 s55, s58, s50                                    // 000000002498: 9637323A
	v_mov_b32_e32 v161, s55                                    // 00000000249C: 7F420237
	v_mov_b32_e32 v160, s57                                    // 0000000024A0: 7F400239
	s_mul_hi_u32 s59, s59, 0x4000                              // 0000000024A4: 96BBFF3B 00004000
	s_mul_hi_u32 s58, s58, 0x4000                              // 0000000024AC: 96BAFF3A 00004000
	v_add_co_ci_u32_e64 v165, s4, v165, v102, s4               // 0000000024B4: D52004A5 0012CDA5
	v_mov_b32_e32 v159, s58                                    // 0000000024BC: 7F3E023A
	s_delay_alu instid0(VALU_DEP_3) | instid1(VALU_DEP_4)      // 0000000024C0: BF870203
	v_cndmask_b32_e64 v161, v160, v161, s6                     // 0000000024C4: D50100A1 001B43A0
	v_mov_b32_e32 v160, s59                                    // 0000000024CC: 7F40023B
	.long 0xd70004a3                                           // 0000000024D0: D70004A3
	v_cndmask_b32_e32 v1, v163, v110, vcc_lo                   // 0000000024D4: 0202DDA3
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_4)      // 0000000024D8: BF870202
	v_cndmask_b32_e64 v160, v160, v159, s6                     // 0000000024DC: D50100A0 001B3FA0
	s_delay_alu instid0(VALU_DEP_2)                            // 0000000024E4: BF870002
	v_add_co_ci_u32_e64 v165, s4, v165, v162, s4               // 0000000024E8: D52004A5 001345A5
	.long 0xd700040a                                           // 0000000024F0: D700040A
	v_cndmask_b32_e32 v1, v163, v161, vcc_lo                   // 0000000024F4: 020343A3
	s_nop 3                                                    // 0000000024F8: BF800003
	v_add_co_ci_u32_e64 v11, s4, v165, v160, s4                // 0000000024FC: D520040B 001341A5
	global_load_b64 v[10:11], v[10:11], off                    // 000000002504: DC560000 0A7C000A
	s_waitcnt vmcnt(0)                                         // 00000000250C: BF8903F7
	v_perm_b32 v159, v10, 0, 0x50004                           // 000000002510: D644009F 03FD010A 00050004
	v_perm_b32 v167, v10, 0, 0x70006                           // 00000000251C: D64400A7 03FD010A 00070006
	v_perm_b32 v166, v11, 0, 0x50004                           // 000000002528: D64400A6 03FD010B 00050004
	v_perm_b32 v158, v11, 0, 0x70006                           // 000000002534: D644009E 03FD010B 00070006
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000002540: BF870214
	v_and_b32_e32 v157, 0x7f007f, v159                         // 000000002544: 373B3EFF 007F007F
	v_and_b32_e32 v156, 0x7f007f, v167                         // 00000000254C: 37394EFF 007F007F
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000002554: BF870214
	v_and_b32_e32 v155, 0x7f007f, v166                         // 000000002558: 37374CFF 007F007F
	v_and_b32_e32 v154, 0x7f007f, v158                         // 000000002560: 37353CFF 007F007F
	v_lshlrev_b32_e32 v159, 8, v159                            // 000000002568: 313F3E88
	.long 0xcc0a4099                                           // 00000000256C: CC0A4099
	.long 0x1a00639d                                           // 000000002570: 1A00639D
	.long 0xcc0a4098                                           // 000000002574: CC0A4098
	.long 0x1a00639c                                           // 000000002578: 1A00639C
	.long 0xcc0a4097                                           // 00000000257C: CC0A4097
	.long 0x1a00639b                                           // 000000002580: 1A00639B
	.long 0xcc0a4096                                           // 000000002584: CC0A4096
	.long 0x1a00639a                                           // 000000002588: 1A00639A
	v_lshlrev_b32_e32 v167, 8, v167                            // 00000000258C: 314F4E88
	v_lshlrev_b32_e32 v166, 8, v166                            // 000000002590: 314D4C88
	.long 0xcc0c4095                                           // 000000002594: CC0C4095
	.long 0x1a033199                                           // 000000002598: 1A033199
	v_lshlrev_b32_e32 v158, 8, v158                            // 00000000259C: 313D3C88
	.long 0xcc0c4094                                           // 0000000025A0: CC0C4094
	.long 0x1a032d97                                           // 0000000025A4: 1A032D97
	v_pk_mad_u16 v147, v157, s47, 0x3c003c00                   // 0000000025A8: CC094093 1BFC5F9D 3C003C00
	v_pk_mad_u16 v146, v156, s47, 0x3c003c00                   // 0000000025B4: CC094092 1BFC5F9C 3C003C00
	v_pk_mad_u16 v145, v155, s47, 0x3c003c00                   // 0000000025C0: CC094091 1BFC5F9B 3C003C00
	v_pk_mad_u16 v144, v154, s47, 0x3c003c00                   // 0000000025CC: CC094090 1BFC5F9A 3C003C00
	.long 0xcc0c4095                                           // 0000000025D8: CC0C4095
	.long 0x1a032995                                           // 0000000025DC: 1A032995
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000025E0: BF870091
	.long 0xcc0a4094                                           // 0000000025E4: CC0A4094
	.long 0x1a006195                                           // 0000000025E8: 1A006195
	v_or_b32_e32 v149, v149, v148                              // 0000000025EC: 392B2995
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000025F0: BF870091
	v_and_b32_e32 v149, 0x80008000, v149                       // 0000000025F4: 372B2AFF 80008000
	.long 0xd4450004                                           // 0000000025FC: D4450004
	v_cndmask_b32_e32 v0, v149, v128, vcc_lo                   // 000000002600: 02010195
	s_delay_alu instid0(VALU_DEP_1)                            // 000000002604: BF870001
	s_cmp_lg_i32 s4, 0                                         // 000000002608: BF018004
	s_delay_alu instid0(SALU_CYCLE_1)                          // 00000000260C: BF870009
	s_cbranch_scc0 91                                          // 000000002610: BFA1005B <g_ink_attention_flash2_far+0x1780>
	s_mov_b32 s59, -4.0                                        // 000000002614: BEBB00FF C0800000
	s_mov_b32 s58, 0x60402000                                  // 00000000261C: BEBA00FF 60402000
	s_mov_b32 s57, 0x3b3b3b00                                  // 000000002624: BEB900FF 3B3B3B00
	s_mov_b32 s55, 0x3c3c3c3c                                  // 00000000262C: BEB700FF 3C3C3C3C
	v_perm_b32 v149, s58, s59, v157                            // 000000002634: D6440095 0674763A
	v_perm_b32 v157, s55, s57, v157                            // 00000000263C: D644009D 06747237
	v_perm_b32 v148, s58, s59, v156                            // 000000002644: D6440094 0670763A
	v_perm_b32 v156, s55, s57, v156                            // 00000000264C: D644009C 06707237
	v_perm_b32 v143, s58, s59, v155                            // 000000002654: D644008F 066C763A
	v_perm_b32 v142, s58, s59, v154                            // 00000000265C: D644008E 0668763A
	v_perm_b32 v155, s55, s57, v155                            // 000000002664: D644009B 066C7237
	v_perm_b32 v154, s55, s57, v154                            // 00000000266C: D644009A 06687237
	s_mov_b32 s59, 0xf000f                                     // 000000002674: BEBB00FF 000F000F
	v_lshl_add_u32 v157, v157, 8, v149                         // 00000000267C: D646009D 0655119D
	v_lshl_add_u32 v156, v156, 8, v148                         // 000000002684: D646009C 0651119C
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 00000000268C: BF870214
	v_lshl_add_u32 v155, v155, 8, v143                         // 000000002690: D646009B 063D119B
	v_lshl_add_u32 v154, v154, 8, v142                         // 000000002698: D646009A 0639119A
	.long 0xcc064095                                           // 0000000026A0: CC064095
	.long 0x1a03323b                                           // 0000000026A4: 1A03323B
	.long 0xcc064094                                           // 0000000026A8: CC064094
	.long 0x1a03303b                                           // 0000000026AC: 1A03303B
	.long 0xcc06408f                                           // 0000000026B0: CC06408F
	.long 0x1a032e3b                                           // 0000000026B4: 1A032E3B
	.long 0xcc06408e                                           // 0000000026B8: CC06408E
	.long 0x1a032c3b                                           // 0000000026BC: 1A032C3B
	.long 0xcc0a4099                                           // 0000000026C0: CC0A4099
	.long 0x1a006199                                           // 0000000026C4: 1A006199
	v_bfi_b32 v157, v149, v157, v147                           // 0000000026C8: D612009D 064F3B95
	v_bfi_b32 v156, v148, v156, v146                           // 0000000026D0: D612009C 064B3994
	v_bfi_b32 v155, v143, v155, v145                           // 0000000026D8: D612009B 0647378F
	v_bfi_b32 v154, v142, v154, v144                           // 0000000026E0: D612009A 0643358E
	.long 0xcc0a4098                                           // 0000000026E8: CC0A4098
	.long 0x1a006198                                           // 0000000026EC: 1A006198
	.long 0xcc0a4097                                           // 0000000026F0: CC0A4097
	.long 0x1a006197                                           // 0000000026F4: 1A006197
	.long 0xcc0a4096                                           // 0000000026F8: CC0A4096
	.long 0x1a006196                                           // 0000000026FC: 1A006196
	v_bfi_b32 v159, 0x80008000, v159, v157                     // 000000002700: D612009F 06773EFF 80008000
	v_bfi_b32 v167, 0x80008000, v167, v156                     // 00000000270C: D61200A7 06734EFF 80008000
	v_bfi_b32 v166, 0x80008000, v166, v155                     // 000000002718: D61200A6 066F4CFF 80008000
	v_bfi_b32 v158, 0x80008000, v158, v154                     // 000000002724: D612009E 066B3CFF 80008000
	.long 0xcc06409d                                           // 000000002730: CC06409D
	.long 0x1a03323b                                           // 000000002734: 1A03323B
	.long 0xcc06409c                                           // 000000002738: CC06409C
	.long 0x1a03303b                                           // 00000000273C: 1A03303B
	.long 0xcc06409b                                           // 000000002740: CC06409B
	.long 0x1a032e3b                                           // 000000002744: 1A032E3B
	.long 0xcc06409a                                           // 000000002748: CC06409A
	.long 0x1a032c3b                                           // 00000000274C: 1A032C3B
	v_mov_b32_e32 v153, 0x7fc07fc0                             // 000000002750: 7F3202FF 7FC07FC0
	s_delay_alu instid0(VALU_DEP_1)                            // 000000002758: BF870001
	v_bfi_b32 v159, v157, v153, v159                           // 00000000275C: D612009F 067F339D
	v_bfi_b32 v167, v156, v153, v167                           // 000000002764: D61200A7 069F339C
	v_bfi_b32 v166, v155, v153, v166                           // 00000000276C: D61200A6 069B339B
	v_bfi_b32 v158, v154, v153, v158                           // 000000002774: D612009E 067B339A
	s_branch 12                                                // 00000000277C: BFA0000C <g_ink_attention_flash2_far+0x17b0>
	v_bfi_b32 v159, 0x80008000, v159, v147                     // 000000002780: D612009F 064F3EFF 80008000
	v_bfi_b32 v167, 0x80008000, v167, v146                     // 00000000278C: D61200A7 064B4EFF 80008000
	v_bfi_b32 v166, 0x80008000, v166, v145                     // 000000002798: D61200A6 06474CFF 80008000
	v_bfi_b32 v158, 0x80008000, v158, v144                     // 0000000027A4: D612009E 06433CFF 80008000
	.long 0xd70004a3                                           // 0000000027B0: D70004A3
	v_cndmask_b32_e32 v1, v163, v101, vcc_lo                   // 0000000027B4: 0202CBA3
	v_lshlrev_b32_e32 v157, 16, v159                           // 0000000027B8: 313B3E90
	v_and_b32_e32 v159, 0xffff0000, v159                       // 0000000027BC: 373F3EFF FFFF0000
	v_lshlrev_b32_e32 v156, 16, v167                           // 0000000027C4: 31394E90
	v_and_b32_e32 v167, 0xffff0000, v167                       // 0000000027C8: 374F4EFF FFFF0000
	v_add_co_ci_u32_e64 v165, s4, v165, v162, s4               // 0000000027D0: D52004A5 001345A5
	.long 0xd700040a                                           // 0000000027D8: D700040A
	v_cndmask_b32_e32 v1, v163, v161, vcc_lo                   // 0000000027DC: 020343A3
	v_lshlrev_b32_e32 v163, 16, v166                           // 0000000027E0: 31474C90
	v_and_b32_e32 v166, 0xffff0000, v166                       // 0000000027E4: 374D4CFF FFFF0000
	v_lshlrev_b32_e32 v162, 16, v158                           // 0000000027EC: 31453C90
	v_and_b32_e32 v161, 0xffff0000, v158                       // 0000000027F0: 37433CFF FFFF0000
	v_add_co_ci_u32_e64 v11, s4, v165, v160, s4                // 0000000027F8: D520040B 001341A5
	v_cvt_f16_f32_e32 v123.l, v157                             // 000000002800: 7EF6159D
	v_cvt_f16_f32_e32 v122.l, v159                             // 000000002804: 7EF4159F
	v_cvt_f16_f32_e32 v121.l, v156                             // 000000002808: 7EF2159C
	v_cvt_f16_f32_e32 v120.l, v167                             // 00000000280C: 7EF015A7
	global_load_b64 v[10:11], v[10:11], off                    // 000000002810: DC560000 0A7C000A
	v_cvt_f16_f32_e32 v109.l, v163                             // 000000002818: 7EDA15A3
	v_cvt_f16_f32_e32 v108.l, v166                             // 00000000281C: 7ED815A6
	v_cvt_f16_f32_e32 v106.l, v162                             // 000000002820: 7ED415A2
	v_cvt_f16_f32_e32 v105.l, v161                             // 000000002824: 7ED215A1
	v_bfe_u32 v167, v123, 0, 16                                // 000000002828: D61000A7 0241017B
	v_bfe_u32 v166, v122, 0, 16                                // 000000002830: D61000A6 0241017A
	v_bfe_u32 v165, v121, 0, 16                                // 000000002838: D61000A5 02410179
	v_bfe_u32 v163, v120, 0, 16                                // 000000002840: D61000A3 02410178
	v_bfe_u32 v162, v109, 0, 16                                // 000000002848: D61000A2 0241016D
	v_bfe_u32 v161, v108, 0, 16                                // 000000002850: D61000A1 0241016C
	v_bfe_u32 v160, v106, 0, 16                                // 000000002858: D61000A0 0241016A
	v_bfe_u32 v159, v105, 0, 16                                // 000000002860: D610009F 02410169
	v_lshl_add_u32 v64, v166, 16, v167                         // 000000002868: D6460040 069D21A6
	v_lshl_add_u32 v65, v163, 16, v165                         // 000000002870: D6460041 069521A3
	v_lshl_add_u32 v66, v161, 16, v162                         // 000000002878: D6460042 068921A1
	s_delay_alu instid0(VALU_DEP_4)                            // 000000002880: BF870004
	v_lshl_add_u32 v67, v159, 16, v160                         // 000000002884: D6460043 0681219F
	s_waitcnt vmcnt(0)                                         // 00000000288C: BF8903F7
	v_perm_b32 v167, v10, 0, 0x50004                           // 000000002890: D64400A7 03FD010A 00050004
	v_perm_b32 v166, v10, 0, 0x70006                           // 00000000289C: D64400A6 03FD010A 00070006
	v_perm_b32 v165, v11, 0, 0x50004                           // 0000000028A8: D64400A5 03FD010B 00050004
	v_perm_b32 v163, v11, 0, 0x70006                           // 0000000028B4: D64400A3 03FD010B 00070006
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 0000000028C0: BF870214
	v_and_b32_e32 v162, 0x7f007f, v167                         // 0000000028C4: 37454EFF 007F007F
	v_and_b32_e32 v161, 0x7f007f, v166                         // 0000000028CC: 37434CFF 007F007F
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 0000000028D4: BF870214
	v_and_b32_e32 v160, 0x7f007f, v165                         // 0000000028D8: 37414AFF 007F007F
	v_and_b32_e32 v159, 0x7f007f, v163                         // 0000000028E0: 373F46FF 007F007F
	v_lshlrev_b32_e32 v167, 8, v167                            // 0000000028E8: 314F4E88
	.long 0xcc0a409e                                           // 0000000028EC: CC0A409E
	.long 0x1a0063a2                                           // 0000000028F0: 1A0063A2
	.long 0xcc0a409d                                           // 0000000028F4: CC0A409D
	.long 0x1a0063a1                                           // 0000000028F8: 1A0063A1
	.long 0xcc0a409c                                           // 0000000028FC: CC0A409C
	.long 0x1a0063a0                                           // 000000002900: 1A0063A0
	.long 0xcc0a409b                                           // 000000002904: CC0A409B
	.long 0x1a00639f                                           // 000000002908: 1A00639F
	v_lshlrev_b32_e32 v166, 8, v166                            // 00000000290C: 314D4C88
	v_lshlrev_b32_e32 v165, 8, v165                            // 000000002910: 314B4A88
	.long 0xcc0c409a                                           // 000000002914: CC0C409A
	.long 0x1a033b9e                                           // 000000002918: 1A033B9E
	v_lshlrev_b32_e32 v163, 8, v163                            // 00000000291C: 31474688
	.long 0xcc0c4099                                           // 000000002920: CC0C4099
	.long 0x1a03379c                                           // 000000002924: 1A03379C
	v_pk_mad_u16 v152, v162, s47, 0x3c003c00                   // 000000002928: CC094098 1BFC5FA2 3C003C00
	v_pk_mad_u16 v151, v161, s47, 0x3c003c00                   // 000000002934: CC094097 1BFC5FA1 3C003C00
	v_pk_mad_u16 v150, v160, s47, 0x3c003c00                   // 000000002940: CC094096 1BFC5FA0 3C003C00
	v_pk_mad_u16 v149, v159, s47, 0x3c003c00                   // 00000000294C: CC094095 1BFC5F9F 3C003C00
	.long 0xcc0c409a                                           // 000000002958: CC0C409A
	.long 0x1a03339a                                           // 00000000295C: 1A03339A
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000002960: BF870091
	.long 0xcc0a4099                                           // 000000002964: CC0A4099
	.long 0x1a00619a                                           // 000000002968: 1A00619A
	v_or_b32_e32 v154, v154, v153                              // 00000000296C: 3935339A
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000002970: BF870091
	v_and_b32_e32 v154, 0x80008000, v154                       // 000000002974: 373534FF 80008000
	.long 0xd4450004                                           // 00000000297C: D4450004
	v_cndmask_b32_e32 v0, v154, v128, vcc_lo                   // 000000002980: 0201019A
	s_delay_alu instid0(VALU_DEP_1)                            // 000000002984: BF870001
	s_cmp_lg_i32 s4, 0                                         // 000000002988: BF018004
	s_delay_alu instid0(SALU_CYCLE_1)                          // 00000000298C: BF870009
	s_cbranch_scc0 91                                          // 000000002990: BFA1005B <g_ink_attention_flash2_far+0x1b00>
	s_mov_b32 s59, -4.0                                        // 000000002994: BEBB00FF C0800000
	s_mov_b32 s58, 0x60402000                                  // 00000000299C: BEBA00FF 60402000
	s_mov_b32 s57, 0x3b3b3b00                                  // 0000000029A4: BEB900FF 3B3B3B00
	s_mov_b32 s55, 0x3c3c3c3c                                  // 0000000029AC: BEB700FF 3C3C3C3C
	v_perm_b32 v154, s58, s59, v162                            // 0000000029B4: D644009A 0688763A
	v_perm_b32 v162, s55, s57, v162                            // 0000000029BC: D64400A2 06887237
	v_perm_b32 v153, s58, s59, v161                            // 0000000029C4: D6440099 0684763A
	v_perm_b32 v161, s55, s57, v161                            // 0000000029CC: D64400A1 06847237
	v_perm_b32 v148, s58, s59, v160                            // 0000000029D4: D6440094 0680763A
	v_perm_b32 v147, s58, s59, v159                            // 0000000029DC: D6440093 067C763A
	v_perm_b32 v160, s55, s57, v160                            // 0000000029E4: D64400A0 06807237
	v_perm_b32 v159, s55, s57, v159                            // 0000000029EC: D644009F 067C7237
	s_mov_b32 s59, 0xf000f                                     // 0000000029F4: BEBB00FF 000F000F
	v_lshl_add_u32 v162, v162, 8, v154                         // 0000000029FC: D64600A2 066911A2
	v_lshl_add_u32 v161, v161, 8, v153                         // 000000002A04: D64600A1 066511A1
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000002A0C: BF870214
	v_lshl_add_u32 v160, v160, 8, v148                         // 000000002A10: D64600A0 065111A0
	v_lshl_add_u32 v159, v159, 8, v147                         // 000000002A18: D646009F 064D119F
	.long 0xcc06409a                                           // 000000002A20: CC06409A
	.long 0x1a033c3b                                           // 000000002A24: 1A033C3B
	.long 0xcc064099                                           // 000000002A28: CC064099
	.long 0x1a033a3b                                           // 000000002A2C: 1A033A3B
	.long 0xcc064094                                           // 000000002A30: CC064094
	.long 0x1a03383b                                           // 000000002A34: 1A03383B
	.long 0xcc064093                                           // 000000002A38: CC064093
	.long 0x1a03363b                                           // 000000002A3C: 1A03363B
	.long 0xcc0a409e                                           // 000000002A40: CC0A409E
	.long 0x1a00619e                                           // 000000002A44: 1A00619E
	v_bfi_b32 v162, v154, v162, v152                           // 000000002A48: D61200A2 0663459A
	v_bfi_b32 v161, v153, v161, v151                           // 000000002A50: D61200A1 065F4399
	v_bfi_b32 v160, v148, v160, v150                           // 000000002A58: D61200A0 065B4194
	v_bfi_b32 v159, v147, v159, v149                           // 000000002A60: D612009F 06573F93
	.long 0xcc0a409d                                           // 000000002A68: CC0A409D
	.long 0x1a00619d                                           // 000000002A6C: 1A00619D
	.long 0xcc0a409c                                           // 000000002A70: CC0A409C
	.long 0x1a00619c                                           // 000000002A74: 1A00619C
	.long 0xcc0a409b                                           // 000000002A78: CC0A409B
	.long 0x1a00619b                                           // 000000002A7C: 1A00619B
	v_bfi_b32 v167, 0x80008000, v167, v162                     // 000000002A80: D61200A7 068B4EFF 80008000
	v_bfi_b32 v166, 0x80008000, v166, v161                     // 000000002A8C: D61200A6 06874CFF 80008000
	v_bfi_b32 v165, 0x80008000, v165, v160                     // 000000002A98: D61200A5 06834AFF 80008000
	v_bfi_b32 v163, 0x80008000, v163, v159                     // 000000002AA4: D61200A3 067F46FF 80008000
	.long 0xcc0640a2                                           // 000000002AB0: CC0640A2
	.long 0x1a033c3b                                           // 000000002AB4: 1A033C3B
	.long 0xcc0640a1                                           // 000000002AB8: CC0640A1
	.long 0x1a033a3b                                           // 000000002ABC: 1A033A3B
	.long 0xcc0640a0                                           // 000000002AC0: CC0640A0
	.long 0x1a03383b                                           // 000000002AC4: 1A03383B
	.long 0xcc06409f                                           // 000000002AC8: CC06409F
	.long 0x1a03363b                                           // 000000002ACC: 1A03363B
	v_mov_b32_e32 v158, 0x7fc07fc0                             // 000000002AD0: 7F3C02FF 7FC07FC0
	s_delay_alu instid0(VALU_DEP_1)                            // 000000002AD8: BF870001
	v_bfi_b32 v167, v162, v158, v167                           // 000000002ADC: D61200A7 069F3DA2
	v_bfi_b32 v166, v161, v158, v166                           // 000000002AE4: D61200A6 069B3DA1
	v_bfi_b32 v165, v160, v158, v165                           // 000000002AEC: D61200A5 06973DA0
	v_bfi_b32 v163, v159, v158, v163                           // 000000002AF4: D61200A3 068F3D9F
	s_branch 12                                                // 000000002AFC: BFA0000C <g_ink_attention_flash2_far+0x1b30>
	v_bfi_b32 v167, 0x80008000, v167, v152                     // 000000002B00: D61200A7 06634EFF 80008000
	v_bfi_b32 v166, 0x80008000, v166, v151                     // 000000002B0C: D61200A6 065F4CFF 80008000
	v_bfi_b32 v165, 0x80008000, v165, v150                     // 000000002B18: D61200A5 065B4AFF 80008000
	v_bfi_b32 v163, 0x80008000, v163, v149                     // 000000002B24: D61200A3 065746FF 80008000
	v_lshlrev_b32_e32 v162, 16, v167                           // 000000002B30: 31454E90
	v_and_b32_e32 v167, 0xffff0000, v167                       // 000000002B34: 374F4EFF FFFF0000
	v_lshlrev_b32_e32 v161, 16, v166                           // 000000002B3C: 31434C90
	v_and_b32_e32 v166, 0xffff0000, v166                       // 000000002B40: 374D4CFF FFFF0000
	v_lshlrev_b32_e32 v160, 16, v165                           // 000000002B48: 31414A90
	v_and_b32_e32 v165, 0xffff0000, v165                       // 000000002B4C: 374B4AFF FFFF0000
	v_lshlrev_b32_e32 v159, 16, v163                           // 000000002B54: 313F4690
	v_and_b32_e32 v163, 0xffff0000, v163                       // 000000002B58: 374746FF FFFF0000
	v_cvt_f16_f32_e32 v123.l, v162                             // 000000002B60: 7EF615A2
	v_cvt_f16_f32_e32 v122.l, v167                             // 000000002B64: 7EF415A7
	v_cvt_f16_f32_e32 v121.l, v161                             // 000000002B68: 7EF215A1
	v_cvt_f16_f32_e32 v120.l, v166                             // 000000002B6C: 7EF015A6
	v_cvt_f16_f32_e32 v109.l, v160                             // 000000002B70: 7EDA15A0
	v_cvt_f16_f32_e32 v108.l, v165                             // 000000002B74: 7ED815A5
	v_cvt_f16_f32_e32 v106.l, v159                             // 000000002B78: 7ED4159F
	v_cvt_f16_f32_e32 v105.l, v163                             // 000000002B7C: 7ED215A3
	v_bfe_u32 v167, v123, 0, 16                                // 000000002B80: D61000A7 0241017B
	v_bfe_u32 v166, v122, 0, 16                                // 000000002B88: D61000A6 0241017A
	v_bfe_u32 v165, v121, 0, 16                                // 000000002B90: D61000A5 02410179
	v_bfe_u32 v163, v120, 0, 16                                // 000000002B98: D61000A3 02410178
	v_bfe_u32 v162, v109, 0, 16                                // 000000002BA0: D61000A2 0241016D
	v_bfe_u32 v161, v108, 0, 16                                // 000000002BA8: D61000A1 0241016C
	v_bfe_u32 v160, v106, 0, 16                                // 000000002BB0: D61000A0 0241016A
	v_bfe_u32 v159, v105, 0, 16                                // 000000002BB8: D610009F 02410169
	v_lshl_add_u32 v68, v166, 16, v167                         // 000000002BC0: D6460044 069D21A6
	v_lshl_add_u32 v69, v163, 16, v165                         // 000000002BC8: D6460045 069521A3
	v_lshl_add_u32 v70, v161, 16, v162                         // 000000002BD0: D6460046 068921A1
	v_cndmask_b32_e64 v167, 0, 4, s8                           // 000000002BD8: D50100A7 002108FF 00000000
	v_lshl_add_u32 v71, v159, 16, v160                         // 000000002BE4: D6460047 0681219F
	v_cndmask_b32_e64 v166, 1, 5, s8                           // 000000002BEC: D50100A6 00210AFF 00000001
	v_cndmask_b32_e64 v165, 2, 6, s8                           // 000000002BF8: D50100A5 00210CFF 00000002
	v_cndmask_b32_e64 v163, 3, 7, s8                           // 000000002C04: D50100A3 00210EFF 00000003
	v_cndmask_b32_e64 v162, 4, 0, s8                           // 000000002C10: D50100A2 002100FF 00000004
	v_cndmask_b32_e64 v161, 5, 1, s8                           // 000000002C1C: D50100A1 002102FF 00000005
	v_cndmask_b32_e64 v160, 6, 2, s8                           // 000000002C28: D50100A0 002104FF 00000006
	v_cndmask_b32_e64 v159, 7, 3, s8                           // 000000002C34: D501009F 002106FF 00000007
	s_waitcnt lgkmcnt(0)                                       // 000000002C40: BF89FC07
	v_mov_b32_e32 v72, v9                                      // 000000002C44: 7E900309
	v_mov_b32_e32 v73, v9                                      // 000000002C48: 7E920309
	v_mov_b32_e32 v74, v9                                      // 000000002C4C: 7E940309
	v_mov_b32_e32 v75, v9                                      // 000000002C50: 7E960309
	v_mov_b32_e32 v76, v9                                      // 000000002C54: 7E980309
	v_mov_b32_e32 v77, v9                                      // 000000002C58: 7E9A0309
	v_mov_b32_e32 v78, v9                                      // 000000002C5C: 7E9C0309
	v_mov_b32_e32 v79, v9                                      // 000000002C60: 7E9E0309
	v_mov_b32_e32 v80, v9                                      // 000000002C64: 7EA00309
	v_mov_b32_e32 v81, v9                                      // 000000002C68: 7EA20309
	v_mov_b32_e32 v82, v9                                      // 000000002C6C: 7EA40309
	v_mov_b32_e32 v83, v9                                      // 000000002C70: 7EA60309
	v_mov_b32_e32 v84, v9                                      // 000000002C74: 7EA80309
	v_mov_b32_e32 v85, v9                                      // 000000002C78: 7EAA0309
	v_mov_b32_e32 v86, v9                                      // 000000002C7C: 7EAC0309
	v_mov_b32_e32 v87, v9                                      // 000000002C80: 7EAE0309
	v_mov_b32_e32 v88, v9                                      // 000000002C84: 7EB00309
	v_mov_b32_e32 v89, v9                                      // 000000002C88: 7EB20309
	v_mov_b32_e32 v90, v9                                      // 000000002C8C: 7EB40309
	v_mov_b32_e32 v91, v9                                      // 000000002C90: 7EB60309
	v_mov_b32_e32 v92, v9                                      // 000000002C94: 7EB80309
	v_mov_b32_e32 v93, v9                                      // 000000002C98: 7EBA0309
	v_mov_b32_e32 v94, v9                                      // 000000002C9C: 7EBC0309
	v_mov_b32_e32 v95, v9                                      // 000000002CA0: 7EBE0309
	v_mov_b32_e32 v132, v9                                     // 000000002CA4: 7F080309
	v_mov_b32_e32 v133, v9                                     // 000000002CA8: 7F0A0309
	v_mov_b32_e32 v134, v9                                     // 000000002CAC: 7F0C0309
	v_mov_b32_e32 v135, v9                                     // 000000002CB0: 7F0E0309
	v_mov_b32_e32 v136, v9                                     // 000000002CB4: 7F100309
	v_mov_b32_e32 v137, v9                                     // 000000002CB8: 7F120309
	v_mov_b32_e32 v138, v9                                     // 000000002CBC: 7F140309
	v_mov_b32_e32 v139, v9                                     // 000000002CC0: 7F160309
	v_mov_b32_e32 v140, v9                                     // 000000002CC4: 7F180309
	v_mov_b32_e32 v141, v9                                     // 000000002CC8: 7F1A0309
	v_mov_b32_e32 v142, v9                                     // 000000002CCC: 7F1C0309
	v_mov_b32_e32 v143, v9                                     // 000000002CD0: 7F1E0309
	v_mov_b32_e32 v144, v9                                     // 000000002CD4: 7F200309
	v_mov_b32_e32 v145, v9                                     // 000000002CD8: 7F220309
	v_mov_b32_e32 v146, v9                                     // 000000002CDC: 7F240309
	v_mov_b32_e32 v147, v9                                     // 000000002CE0: 7F260309
	v_mov_b32_e32 v148, v9                                     // 000000002CE4: 7F280309
	v_mov_b32_e32 v149, v9                                     // 000000002CE8: 7F2A0309
	v_mov_b32_e32 v150, v9                                     // 000000002CEC: 7F2C0309
	v_mov_b32_e32 v151, v9                                     // 000000002CF0: 7F2E0309
	v_mov_b32_e32 v152, v9                                     // 000000002CF4: 7F300309
	v_mov_b32_e32 v153, v9                                     // 000000002CF8: 7F320309
	v_mov_b32_e32 v154, v9                                     // 000000002CFC: 7F340309
	v_mov_b32_e32 v155, v9                                     // 000000002D00: 7F360309
	v_mov_b32_e32 v168, v9                                     // 000000002D04: 7F500309
	v_mov_b32_e32 v169, v9                                     // 000000002D08: 7F520309
	v_mov_b32_e32 v170, v9                                     // 000000002D0C: 7F540309
	v_mov_b32_e32 v171, v9                                     // 000000002D10: 7F560309
	v_mov_b32_e32 v172, v9                                     // 000000002D14: 7F580309
	v_mov_b32_e32 v173, v9                                     // 000000002D18: 7F5A0309
	v_mov_b32_e32 v174, v9                                     // 000000002D1C: 7F5C0309
	v_mov_b32_e32 v175, v9                                     // 000000002D20: 7F5E0309
	v_mov_b32_e32 v176, v9                                     // 000000002D24: 7F600309
	v_mov_b32_e32 v177, v9                                     // 000000002D28: 7F620309
	v_mov_b32_e32 v178, v9                                     // 000000002D2C: 7F640309
	v_mov_b32_e32 v179, v9                                     // 000000002D30: 7F660309
	v_mov_b32_e32 v180, v9                                     // 000000002D34: 7F680309
	v_mov_b32_e32 v181, v9                                     // 000000002D38: 7F6A0309
	v_mov_b32_e32 v182, v9                                     // 000000002D3C: 7F6C0309
	v_mov_b32_e32 v183, v9                                     // 000000002D40: 7F6E0309
	s_cmp_lt_i32 s61, s60                                      // 000000002D44: BF043C3D
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000002D48: BF870009
	s_cbranch_scc0 1324                                        // 000000002D4C: BFA1052C <g_ink_attention_flash2_far+0x3200>
	s_mov_b64 s[4:5], exec                                     // 000000002D50: BE84017E
	s_and_b64 s[24:25], s[12:13], s[4:5]                       // 000000002D54: 8B98040C
	s_cbranch_scc0 13                                          // 000000002D58: BFA1000D <g_ink_attention_flash2_far+0x1d90>
	v_mad_u32_u24 v191, v119, 0x44, v118                       // 000000002D5C: D60B00BF 05D9FF77 00000044
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000002D68: BF870091
	v_mad_u32_u24 v191, v107, 17, v191                         // 000000002D6C: D60B00BF 06FDFF6B 00000011
	v_lshlrev_b32_e32 v191, 4, v191                            // 000000002D78: 317F7E84
	ds_store_b128 v191, v[64:67]                               // 000000002D7C: DB7C0000 000040BF
	ds_store_b128 v191, v[68:71] offset:128                    // 000000002D84: DB7C0080 000044BF
	s_branch 124                                               // 000000002D8C: BFA0007C <g_ink_attention_flash2_far+0x1f80>
	s_and_b64 s[4:5], s[0:1], s[4:5]                           // 000000002D90: 8B840400
	s_cbranch_scc0 122                                         // 000000002D94: BFA1007A <g_ink_attention_flash2_far+0x1f80>
	v_mov_b32_e32 v191, 8                                      // 000000002D98: 7F7E0288
	v_perm_b32 v190, v64, v68, 0x1000504                       // 000000002D9C: D64400BE 03FE8940 01000504
	v_perm_b32 v189, v66, v70, 0x1000504                       // 000000002DA8: D64400BD 03FE8D42 01000504
	v_perm_b32 v188, v64, v68, 0x3020706                       // 000000002DB4: D64400BC 03FE8940 03020706
	v_perm_b32 v187, v66, v70, 0x3020706                       // 000000002DC0: D64400BB 03FE8D42 03020706
	v_sub_nc_u32_e32 v191, v119, v191                          // 000000002DCC: 4D7F7F77
	v_perm_b32 v186, v65, v69, 0x1000504                       // 000000002DD0: D64400BA 03FE8B41 01000504
	v_cndmask_b32_e64 v185, v190, v189, s8                     // 000000002DDC: D50100B9 00237BBE
	v_perm_b32 v184, v67, v71, 0x1000504                       // 000000002DE4: D64400B8 03FE8F43 01000504
	v_cndmask_b32_e64 v158, v188, v187, s8                     // 000000002DF0: D501009E 002377BC
	v_cndmask_b32_e64 v191, 0, v191, s0                        // 000000002DF8: D50100BF 00037E80
	v_perm_b32 v157, v65, v69, 0x3020706                       // 000000002E00: D644009D 03FE8B41 03020706
	v_perm_b32 v156, v67, v71, 0x3020706                       // 000000002E0C: D644009C 03FE8F43 03020706
	v_cndmask_b32_e64 v123, v186, v184, s8                     // 000000002E18: D501007B 002371BA
	v_cndmask_b32_e64 v190, v189, v190, s8                     // 000000002E20: D50100BE 00237DBD
	v_mad_u32_u24 v191, v191, 0x140, v116                      // 000000002E28: D60B00BF 05D1FFBF 00000140
	v_cndmask_b32_e64 v189, v187, v188, s8                     // 000000002E34: D50100BD 002379BB
	v_cndmask_b32_e64 v188, v157, v156, s8                     // 000000002E3C: D50100BC 0023399D
	v_cndmask_b32_e64 v187, v184, v186, s8                     // 000000002E44: D50100BB 002375B8
	v_cndmask_b32_e64 v186, v156, v157, s8                     // 000000002E4C: D50100BA 00233B9C
	v_mad_u32_u24 v184, v167, 20, v191                         // 000000002E54: D60B00B8 06FDFFA7 00000014
	v_mad_u32_u24 v157, v166, 20, v191                         // 000000002E60: D60B009D 06FDFFA6 00000014
	v_mad_u32_u24 v156, v165, 20, v191                         // 000000002E6C: D60B009C 06FDFFA5 00000014
	v_mad_u32_u24 v122, v163, 20, v191                         // 000000002E78: D60B007A 06FDFFA3 00000014
	v_mad_u32_u24 v121, v162, 20, v191                         // 000000002E84: D60B0079 06FDFFA2 00000014
	v_mad_u32_u24 v184, v117, 0xa0, v184                       // 000000002E90: D60B00B8 06E1FF75 000000A0
	v_mad_u32_u24 v157, v117, 0xa0, v157                       // 000000002E9C: D60B009D 0675FF75 000000A0
	v_mad_u32_u24 v156, v117, 0xa0, v156                       // 000000002EA8: D60B009C 0671FF75 000000A0
	v_mad_u32_u24 v122, v117, 0xa0, v122                       // 000000002EB4: D60B007A 05E9FF75 000000A0
	v_mad_u32_u24 v121, v117, 0xa0, v121                       // 000000002EC0: D60B0079 05E5FF75 000000A0
	v_lshlrev_b32_e32 v184, 2, v184                            // 000000002ECC: 31717082
	v_lshlrev_b32_e32 v157, 2, v157                            // 000000002ED0: 313B3A82
	v_lshlrev_b32_e32 v156, 2, v156                            // 000000002ED4: 31393882
	v_lshlrev_b32_e32 v122, 2, v122                            // 000000002ED8: 30F4F482
	v_mad_u32_u24 v120, v161, 20, v191                         // 000000002EDC: D60B0078 06FDFFA1 00000014
	ds_store_b32 v184, v185 offset:8704                        // 000000002EE8: D8342200 0000B9B8
	v_lshlrev_b32_e32 v185, 2, v121                            // 000000002EF0: 3172F282
	v_mad_u32_u24 v184, v160, 20, v191                         // 000000002EF4: D60B00B8 06FDFFA0 00000014
	v_mad_u32_u24 v191, v159, 20, v191                         // 000000002F00: D60B00BF 06FDFF9F 00000014
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_3)// 000000002F0C: BF870194
	v_mad_u32_u24 v121, v117, 0xa0, v120                       // 000000002F10: D60B0079 05E1FF75 000000A0
	v_mad_u32_u24 v184, v117, 0xa0, v184                       // 000000002F1C: D60B00B8 06E1FF75 000000A0
	s_delay_alu instid0(VALU_DEP_3) | instskip(NEXT) | instid1(VALU_DEP_3)// 000000002F28: BF870193
	v_mad_u32_u24 v191, v117, 0xa0, v191                       // 000000002F2C: D60B00BF 06FDFF75 000000A0
	v_lshlrev_b32_e32 v121, 2, v121                            // 000000002F38: 30F2F282
	ds_store_b32 v157, v158 offset:8704                        // 000000002F3C: D8342200 00009E9D
	s_delay_alu instid0(VALU_DEP_3) | instskip(NEXT) | instid1(VALU_DEP_3)// 000000002F44: BF870193
	v_lshlrev_b32_e32 v184, 2, v184                            // 000000002F48: 31717082
	v_lshlrev_b32_e32 v191, 2, v191                            // 000000002F4C: 317F7E82
	ds_store_b32 v156, v123 offset:8704                        // 000000002F50: D8342200 00007B9C
	ds_store_b32 v122, v188 offset:8704                        // 000000002F58: D8342200 0000BC7A
	ds_store_b32 v185, v190 offset:8704                        // 000000002F60: D8342200 0000BEB9
	ds_store_b32 v121, v189 offset:8704                        // 000000002F68: D8342200 0000BD79
	ds_store_b32 v184, v187 offset:8704                        // 000000002F70: D8342200 0000BBB8
	ds_store_b32 v191, v186 offset:8704                        // 000000002F78: D8342200 0000BABF
	s_add_u32 s61, s61, 1                                      // 000000002F80: 803D813D
	s_min_i32 s59, s61, s56                                    // 000000002F84: 893B383D
	v_mov_b32_e32 v191, s59                                    // 000000002F88: 7F7E023B
	v_mov_b32_e32 v190, s11                                    // 000000002F8C: 7F7C020B
	.long 0xd70004bd                                           // 000000002F90: D70004BD
	v_cndmask_b32_e32 v1, s10, v111, vcc_lo                    // 000000002F94: 0202DE0A
	s_waitcnt lgkmcnt(0)                                       // 000000002F98: BF89FC07
	s_barrier                                                  // 000000002F9C: BFBD0000
	s_mov_b32 s59, 0xfff8fff8                                  // 000000002FA0: BEBB00FF FFF8FFF8
	s_delay_alu instid0(VALU_DEP_3)                            // 000000002FA8: BF870003
	v_lshlrev_b32_e32 v188, 3, v191                            // 000000002FAC: 31797E83
	v_lshrrev_b32_e32 v191, 29, v191                           // 000000002FB0: 337F7E9D
	s_delay_alu instid0(VALU_DEP_3) | instid1(VALU_DEP_4)      // 000000002FB4: BF870203
	v_add_co_ci_u32_e64 v190, s4, v190, v113, s4               // 000000002FB8: D52004BE 0012E3BE
	s_mov_b32 s58, 0x7f897f89                                  // 000000002FC0: BEBA00FF 7F897F89
	s_mov_b32 s57, 0x100010                                    // 000000002FC8: BEB900FF 00100010
	s_delay_alu instid0(VALU_DEP_3)                            // 000000002FD0: BF870003
	.long 0xd700040a                                           // 000000002FD4: D700040A
	v_cndmask_b32_e32 v1, v189, v188, vcc_lo                   // 000000002FD8: 020379BD
	s_nop 3                                                    // 000000002FDC: BF800003
	v_add_co_ci_u32_e64 v11, s4, v190, v191, s4                // 000000002FE0: D520040B 00137FBE
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000002FE8: BF870101
	v_mov_b32_e32 v21, v10                                     // 000000002FEC: 7E2A030A
	v_mov_b32_e32 v22, v11                                     // 000000002FF0: 7E2C030B
	global_load_b32 v191, v[10:11], off                        // 000000002FF4: DC520000 BF7C000A
	global_load_b32 v190, v[21:22], off offset:4               // 000000002FFC: DC520004 BE7C0015
	s_waitcnt vmcnt(1)                                         // 000000003004: BF8907F7
	v_readlane_b32 s55, v191, 0                                // 000000003008: D7600037 000101BF
	s_waitcnt vmcnt(0)                                         // 000000003010: BF8903F7
	v_readlane_b32 s54, v190, 0                                // 000000003014: D7600036 000101BE
	v_mov_b32_e32 v189, s17                                    // 00000000301C: 7F7A0211
	.long 0xd70004bc                                           // 000000003020: D70004BC
	v_cndmask_b32_e32 v1, s16, v104, vcc_lo                    // 000000003024: 0202D010
	v_mov_b32_e32 v187, 0                                      // 000000003028: 7F760280
	s_mul_i32 s53, s55, s50                                    // 00000000302C: 96353237
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_4) | instid1(VALU_DEP_4)// 000000003030: BF870254
	s_mul_i32 s49, s54, s50                                    // 000000003034: 96313236
	v_mov_b32_e32 v186, s49                                    // 000000003038: 7F740231
	v_mov_b32_e32 v185, s53                                    // 00000000303C: 7F720235
	s_mul_hi_u32 s55, s55, 0x4000                              // 000000003040: 96B7FF37 00004000
	s_mul_hi_u32 s54, s54, 0x4000                              // 000000003048: 96B6FF36 00004000
	v_add_co_ci_u32_e64 v189, s4, v189, v102, s4               // 000000003050: D52004BD 0012CDBD
	v_mov_b32_e32 v184, s54                                    // 000000003058: 7F700236
	s_delay_alu instid0(VALU_DEP_3) | instid1(VALU_DEP_4)      // 00000000305C: BF870203
	v_cndmask_b32_e64 v186, v185, v186, s6                     // 000000003060: D50100BA 001B75B9
	v_mov_b32_e32 v185, s55                                    // 000000003068: 7F720237
	.long 0xd70004bc                                           // 00000000306C: D70004BC
	v_cndmask_b32_e32 v1, v188, v110, vcc_lo                   // 000000003070: 0202DDBC
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_4)      // 000000003074: BF870202
	v_cndmask_b32_e64 v185, v185, v184, s6                     // 000000003078: D50100B9 001B71B9
	s_delay_alu instid0(VALU_DEP_2)                            // 000000003080: BF870002
	v_add_co_ci_u32_e64 v189, s4, v189, v187, s4               // 000000003084: D52004BD 001377BD
	.long 0xd700040a                                           // 00000000308C: D700040A
	v_cndmask_b32_e32 v1, v188, v186, vcc_lo                   // 000000003090: 020375BC
	s_nop 3                                                    // 000000003094: BF800003
	v_add_co_ci_u32_e64 v11, s4, v189, v185, s4                // 000000003098: D520040B 001373BD
	global_load_b64 v[10:11], v[10:11], off                    // 0000000030A0: DC560000 0A7C000A
	s_waitcnt vmcnt(0)                                         // 0000000030A8: BF8903F7
	v_perm_b32 v184, v10, 0, 0x50004                           // 0000000030AC: D64400B8 03FD010A 00050004
	v_perm_b32 v191, v10, 0, 0x70006                           // 0000000030B8: D64400BF 03FD010A 00070006
	v_perm_b32 v190, v11, 0, 0x50004                           // 0000000030C4: D64400BE 03FD010B 00050004
	v_perm_b32 v158, v11, 0, 0x70006                           // 0000000030D0: D644009E 03FD010B 00070006
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 0000000030DC: BF870214
	v_and_b32_e32 v157, 0x7f007f, v184                         // 0000000030E0: 373B70FF 007F007F
	v_and_b32_e32 v156, 0x7f007f, v191                         // 0000000030E8: 37397EFF 007F007F
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 0000000030F0: BF870214
	v_and_b32_e32 v123, 0x7f007f, v190                         // 0000000030F4: 36F77CFF 007F007F
	v_and_b32_e32 v122, 0x7f007f, v158                         // 0000000030FC: 36F53CFF 007F007F
	v_lshlrev_b32_e32 v184, 8, v184                            // 000000003104: 31717088
	.long 0xcc0a4079                                           // 000000003108: CC0A4079
	.long 0x1a00779d                                           // 00000000310C: 1A00779D
	.long 0xcc0a4078                                           // 000000003110: CC0A4078
	.long 0x1a00779c                                           // 000000003114: 1A00779C
	.long 0xcc0a406d                                           // 000000003118: CC0A406D
	.long 0x1a00777b                                           // 00000000311C: 1A00777B
	.long 0xcc0a406c                                           // 000000003120: CC0A406C
	.long 0x1a00777a                                           // 000000003124: 1A00777A
	v_lshlrev_b32_e32 v191, 8, v191                            // 000000003128: 317F7E88
	v_lshlrev_b32_e32 v190, 8, v190                            // 00000000312C: 317D7C88
	.long 0xcc0c406a                                           // 000000003130: CC0C406A
	.long 0x1a02f179                                           // 000000003134: 1A02F179
	v_lshlrev_b32_e32 v158, 8, v158                            // 000000003138: 313D3C88
	.long 0xcc0c4069                                           // 00000000313C: CC0C4069
	.long 0x1a02d96d                                           // 000000003140: 1A02D96D
	v_pk_mad_u16 v103, v157, s57, 0x3c003c00                   // 000000003144: CC094067 1BFC739D 3C003C00
	v_pk_mad_u16 v100, v156, s57, 0x3c003c00                   // 000000003150: CC094064 1BFC739C 3C003C00
	v_pk_mad_u16 v99, v123, s57, 0x3c003c00                    // 00000000315C: CC094063 1BFC737B 3C003C00
	v_pk_mad_u16 v98, v122, s57, 0x3c003c00                    // 000000003168: CC094062 1BFC737A 3C003C00
	.long 0xcc0c406a                                           // 000000003174: CC0C406A
	.long 0x1a02d36a                                           // 000000003178: 1A02D36A
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 00000000317C: BF870091
	.long 0xcc0a4069                                           // 000000003180: CC0A4069
	.long 0x1a00756a                                           // 000000003184: 1A00756A
	v_or_b32_e32 v106, v106, v105                              // 000000003188: 38D4D36A
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 00000000318C: BF870091
	v_and_b32_e32 v106, 0x80008000, v106                       // 000000003190: 36D4D4FF 80008000
	.long 0xd4450004                                           // 000000003198: D4450004
	v_cndmask_b32_e32 v0, v106, v128, vcc_lo                   // 00000000319C: 0201016A
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000031A0: BF870001
	s_cmp_lg_i32 s4, 0                                         // 0000000031A4: BF018004
	s_delay_alu instid0(SALU_CYCLE_1)                          // 0000000031A8: BF870009
	s_cbranch_scc0 91                                          // 0000000031AC: BFA1005B <g_ink_attention_flash2_far+0x231c>
	s_mov_b32 s55, -4.0                                        // 0000000031B0: BEB700FF C0800000
	s_mov_b32 s54, 0x60402000                                  // 0000000031B8: BEB600FF 60402000
	s_mov_b32 s53, 0x3b3b3b00                                  // 0000000031C0: BEB500FF 3B3B3B00
	s_mov_b32 s49, 0x3c3c3c3c                                  // 0000000031C8: BEB100FF 3C3C3C3C
	v_perm_b32 v106, s54, s55, v157                            // 0000000031D0: D644006A 06746E36
	v_perm_b32 v157, s49, s53, v157                            // 0000000031D8: D644009D 06746A31
	v_perm_b32 v105, s54, s55, v156                            // 0000000031E0: D6440069 06706E36
	v_perm_b32 v156, s49, s53, v156                            // 0000000031E8: D644009C 06706A31
	v_perm_b32 v97, s54, s55, v123                             // 0000000031F0: D6440061 05EC6E36
	v_perm_b32 v96, s54, s55, v122                             // 0000000031F8: D6440060 05E86E36
	v_perm_b32 v123, s49, s53, v123                            // 000000003200: D644007B 05EC6A31
	v_perm_b32 v122, s49, s53, v122                            // 000000003208: D644007A 05E86A31
	s_mov_b32 s55, 0xf000f                                     // 000000003210: BEB700FF 000F000F
	v_lshl_add_u32 v157, v157, 8, v106                         // 000000003218: D646009D 05A9119D
	v_lshl_add_u32 v156, v156, 8, v105                         // 000000003220: D646009C 05A5119C
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000003228: BF870214
	v_lshl_add_u32 v123, v123, 8, v97                          // 00000000322C: D646007B 0585117B
	v_lshl_add_u32 v122, v122, 8, v96                          // 000000003234: D646007A 0581117A
	.long 0xcc06406a                                           // 00000000323C: CC06406A
	.long 0x1a02f237                                           // 000000003240: 1A02F237
	.long 0xcc064069                                           // 000000003244: CC064069
	.long 0x1a02f037                                           // 000000003248: 1A02F037
	.long 0xcc064061                                           // 00000000324C: CC064061
	.long 0x1a02da37                                           // 000000003250: 1A02DA37
	.long 0xcc064060                                           // 000000003254: CC064060
	.long 0x1a02d837                                           // 000000003258: 1A02D837
	.long 0xcc0a4079                                           // 00000000325C: CC0A4079
	.long 0x1a007579                                           // 000000003260: 1A007579
	v_bfi_b32 v157, v106, v157, v103                           // 000000003264: D612009D 059F3B6A
	v_bfi_b32 v156, v105, v156, v100                           // 00000000326C: D612009C 05933969
	v_bfi_b32 v123, v97, v123, v99                             // 000000003274: D612007B 058EF761
	v_bfi_b32 v122, v96, v122, v98                             // 00000000327C: D612007A 058AF560
	.long 0xcc0a4078                                           // 000000003284: CC0A4078
	.long 0x1a007578                                           // 000000003288: 1A007578
	.long 0xcc0a406d                                           // 00000000328C: CC0A406D
	.long 0x1a00756d                                           // 000000003290: 1A00756D
	.long 0xcc0a406c                                           // 000000003294: CC0A406C
	.long 0x1a00756c                                           // 000000003298: 1A00756C
	v_bfi_b32 v184, 0x80008000, v184, v157                     // 00000000329C: D61200B8 067770FF 80008000
	v_bfi_b32 v191, 0x80008000, v191, v156                     // 0000000032A8: D61200BF 06737EFF 80008000
	v_bfi_b32 v190, 0x80008000, v190, v123                     // 0000000032B4: D61200BE 05EF7CFF 80008000
	v_bfi_b32 v158, 0x80008000, v158, v122                     // 0000000032C0: D612009E 05EB3CFF 80008000
	.long 0xcc06409d                                           // 0000000032CC: CC06409D
	.long 0x1a02f237                                           // 0000000032D0: 1A02F237
	.long 0xcc06409c                                           // 0000000032D4: CC06409C
	.long 0x1a02f037                                           // 0000000032D8: 1A02F037
	.long 0xcc06407b                                           // 0000000032DC: CC06407B
	.long 0x1a02da37                                           // 0000000032E0: 1A02DA37
	.long 0xcc06407a                                           // 0000000032E4: CC06407A
	.long 0x1a02d837                                           // 0000000032E8: 1A02D837
	v_mov_b32_e32 v121, 0x7fc07fc0                             // 0000000032EC: 7EF202FF 7FC07FC0
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000032F4: BF870001
	v_bfi_b32 v184, v157, v121, v184                           // 0000000032F8: D61200B8 06E2F39D
	v_bfi_b32 v191, v156, v121, v191                           // 000000003300: D61200BF 06FEF39C
	v_bfi_b32 v190, v123, v121, v190                           // 000000003308: D61200BE 06FAF37B
	v_bfi_b32 v158, v122, v121, v158                           // 000000003310: D612009E 067AF37A
	s_branch 12                                                // 000000003318: BFA0000C <g_ink_attention_flash2_far+0x234c>
	v_bfi_b32 v184, 0x80008000, v184, v103                     // 00000000331C: D61200B8 059F70FF 80008000
	v_bfi_b32 v191, 0x80008000, v191, v100                     // 000000003328: D61200BF 05937EFF 80008000
	v_bfi_b32 v190, 0x80008000, v190, v99                      // 000000003334: D61200BE 058F7CFF 80008000
	v_bfi_b32 v158, 0x80008000, v158, v98                      // 000000003340: D612009E 058B3CFF 80008000
	.long 0xd70004bc                                           // 00000000334C: D70004BC
	v_cndmask_b32_e32 v1, v188, v101, vcc_lo                   // 000000003350: 0202CBBC
	v_lshlrev_b32_e32 v157, 16, v184                           // 000000003354: 313B7090
	v_and_b32_e32 v184, 0xffff0000, v184                       // 000000003358: 377170FF FFFF0000
	v_lshlrev_b32_e32 v156, 16, v191                           // 000000003360: 31397E90
	v_and_b32_e32 v191, 0xffff0000, v191                       // 000000003364: 377F7EFF FFFF0000
	v_add_co_ci_u32_e64 v189, s4, v189, v187, s4               // 00000000336C: D52004BD 001377BD
	.long 0xd700040a                                           // 000000003374: D700040A
	v_cndmask_b32_e32 v1, v188, v186, vcc_lo                   // 000000003378: 020375BC
	v_lshlrev_b32_e32 v188, 16, v190                           // 00000000337C: 31797C90
	v_and_b32_e32 v190, 0xffff0000, v190                       // 000000003380: 377D7CFF FFFF0000
	v_lshlrev_b32_e32 v187, 16, v158                           // 000000003388: 31773C90
	v_and_b32_e32 v186, 0xffff0000, v158                       // 00000000338C: 37753CFF FFFF0000
	v_add_co_ci_u32_e64 v11, s4, v189, v185, s4                // 000000003394: D520040B 001373BD
	v_cvt_f16_f32_e32 v123.l, v157                             // 00000000339C: 7EF6159D
	v_cvt_f16_f32_e32 v122.l, v184                             // 0000000033A0: 7EF415B8
	v_cvt_f16_f32_e32 v121.l, v156                             // 0000000033A4: 7EF2159C
	v_cvt_f16_f32_e32 v120.l, v191                             // 0000000033A8: 7EF015BF
	global_load_b64 v[10:11], v[10:11], off                    // 0000000033AC: DC560000 0A7C000A
	v_cvt_f16_f32_e32 v109.l, v188                             // 0000000033B4: 7EDA15BC
	v_cvt_f16_f32_e32 v108.l, v190                             // 0000000033B8: 7ED815BE
	v_cvt_f16_f32_e32 v106.l, v187                             // 0000000033BC: 7ED415BB
	v_cvt_f16_f32_e32 v105.l, v186                             // 0000000033C0: 7ED215BA
	v_bfe_u32 v191, v123, 0, 16                                // 0000000033C4: D61000BF 0241017B
	v_bfe_u32 v190, v122, 0, 16                                // 0000000033CC: D61000BE 0241017A
	v_bfe_u32 v189, v121, 0, 16                                // 0000000033D4: D61000BD 02410179
	v_bfe_u32 v188, v120, 0, 16                                // 0000000033DC: D61000BC 02410178
	v_bfe_u32 v187, v109, 0, 16                                // 0000000033E4: D61000BB 0241016D
	v_bfe_u32 v186, v108, 0, 16                                // 0000000033EC: D61000BA 0241016C
	v_bfe_u32 v185, v106, 0, 16                                // 0000000033F4: D61000B9 0241016A
	v_bfe_u32 v184, v105, 0, 16                                // 0000000033FC: D61000B8 02410169
	v_lshl_add_u32 v64, v190, 16, v191                         // 000000003404: D6460040 06FD21BE
	v_lshl_add_u32 v65, v188, 16, v189                         // 00000000340C: D6460041 06F521BC
	v_lshl_add_u32 v66, v186, 16, v187                         // 000000003414: D6460042 06ED21BA
	s_delay_alu instid0(VALU_DEP_4)                            // 00000000341C: BF870004
	v_lshl_add_u32 v67, v184, 16, v185                         // 000000003420: D6460043 06E521B8
	s_waitcnt vmcnt(0)                                         // 000000003428: BF8903F7
	v_perm_b32 v191, v10, 0, 0x50004                           // 00000000342C: D64400BF 03FD010A 00050004
	v_perm_b32 v190, v10, 0, 0x70006                           // 000000003438: D64400BE 03FD010A 00070006
	v_perm_b32 v189, v11, 0, 0x50004                           // 000000003444: D64400BD 03FD010B 00050004
	v_perm_b32 v188, v11, 0, 0x70006                           // 000000003450: D64400BC 03FD010B 00070006
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 00000000345C: BF870214
	v_and_b32_e32 v187, 0x7f007f, v191                         // 000000003460: 37777EFF 007F007F
	v_and_b32_e32 v186, 0x7f007f, v190                         // 000000003468: 37757CFF 007F007F
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000003470: BF870214
	v_and_b32_e32 v185, 0x7f007f, v189                         // 000000003474: 37737AFF 007F007F
	v_and_b32_e32 v184, 0x7f007f, v188                         // 00000000347C: 377178FF 007F007F
	v_lshlrev_b32_e32 v191, 8, v191                            // 000000003484: 317F7E88
	.long 0xcc0a409e                                           // 000000003488: CC0A409E
	.long 0x1a0077bb                                           // 00000000348C: 1A0077BB
	.long 0xcc0a409d                                           // 000000003490: CC0A409D
	.long 0x1a0077ba                                           // 000000003494: 1A0077BA
	.long 0xcc0a409c                                           // 000000003498: CC0A409C
	.long 0x1a0077b9                                           // 00000000349C: 1A0077B9
	.long 0xcc0a407b                                           // 0000000034A0: CC0A407B
	.long 0x1a0077b8                                           // 0000000034A4: 1A0077B8
	v_lshlrev_b32_e32 v190, 8, v190                            // 0000000034A8: 317D7C88
	v_lshlrev_b32_e32 v189, 8, v189                            // 0000000034AC: 317B7A88
	.long 0xcc0c407a                                           // 0000000034B0: CC0C407A
	.long 0x1a033b9e                                           // 0000000034B4: 1A033B9E
	v_lshlrev_b32_e32 v188, 8, v188                            // 0000000034B8: 31797888
	.long 0xcc0c4079                                           // 0000000034BC: CC0C4079
	.long 0x1a02f79c                                           // 0000000034C0: 1A02F79C
	v_pk_mad_u16 v120, v187, s57, 0x3c003c00                   // 0000000034C4: CC094078 1BFC73BB 3C003C00
	v_pk_mad_u16 v109, v186, s57, 0x3c003c00                   // 0000000034D0: CC09406D 1BFC73BA 3C003C00
	v_pk_mad_u16 v108, v185, s57, 0x3c003c00                   // 0000000034DC: CC09406C 1BFC73B9 3C003C00
	v_pk_mad_u16 v106, v184, s57, 0x3c003c00                   // 0000000034E8: CC09406A 1BFC73B8 3C003C00
	.long 0xcc0c407a                                           // 0000000034F4: CC0C407A
	.long 0x1a02f37a                                           // 0000000034F8: 1A02F37A
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000034FC: BF870091
	.long 0xcc0a4079                                           // 000000003500: CC0A4079
	.long 0x1a00757a                                           // 000000003504: 1A00757A
	v_or_b32_e32 v122, v122, v121                              // 000000003508: 38F4F37A
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 00000000350C: BF870091
	v_and_b32_e32 v122, 0x80008000, v122                       // 000000003510: 36F4F4FF 80008000
	.long 0xd4450004                                           // 000000003518: D4450004
	v_cndmask_b32_e32 v0, v122, v128, vcc_lo                   // 00000000351C: 0201017A
	s_delay_alu instid0(VALU_DEP_1)                            // 000000003520: BF870001
	s_cmp_lg_i32 s4, 0                                         // 000000003524: BF018004
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000003528: BF870009
	s_cbranch_scc0 91                                          // 00000000352C: BFA1005B <g_ink_attention_flash2_far+0x269c>
	s_mov_b32 s59, -4.0                                        // 000000003530: BEBB00FF C0800000
	s_mov_b32 s57, 0x60402000                                  // 000000003538: BEB900FF 60402000
	s_mov_b32 s55, 0x3b3b3b00                                  // 000000003540: BEB700FF 3B3B3B00
	s_mov_b32 s54, 0x3c3c3c3c                                  // 000000003548: BEB600FF 3C3C3C3C
	v_perm_b32 v122, s57, s59, v187                            // 000000003550: D644007A 06EC7639
	v_perm_b32 v187, s54, s55, v187                            // 000000003558: D64400BB 06EC6E36
	v_perm_b32 v121, s57, s59, v186                            // 000000003560: D6440079 06E87639
	v_perm_b32 v186, s54, s55, v186                            // 000000003568: D64400BA 06E86E36
	v_perm_b32 v105, s57, s59, v185                            // 000000003570: D6440069 06E47639
	v_perm_b32 v103, s57, s59, v184                            // 000000003578: D6440067 06E07639
	v_perm_b32 v185, s54, s55, v185                            // 000000003580: D64400B9 06E46E36
	v_perm_b32 v184, s54, s55, v184                            // 000000003588: D64400B8 06E06E36
	s_mov_b32 s59, 0xf000f                                     // 000000003590: BEBB00FF 000F000F
	v_lshl_add_u32 v187, v187, 8, v122                         // 000000003598: D64600BB 05E911BB
	v_lshl_add_u32 v186, v186, 8, v121                         // 0000000035A0: D64600BA 05E511BA
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 0000000035A8: BF870214
	v_lshl_add_u32 v185, v185, 8, v105                         // 0000000035AC: D64600B9 05A511B9
	v_lshl_add_u32 v184, v184, 8, v103                         // 0000000035B4: D64600B8 059D11B8
	.long 0xcc06407a                                           // 0000000035BC: CC06407A
	.long 0x1a033c3b                                           // 0000000035C0: 1A033C3B
	.long 0xcc064079                                           // 0000000035C4: CC064079
	.long 0x1a033a3b                                           // 0000000035C8: 1A033A3B
	.long 0xcc064069                                           // 0000000035CC: CC064069
	.long 0x1a03383b                                           // 0000000035D0: 1A03383B
	.long 0xcc064067                                           // 0000000035D4: CC064067
	.long 0x1a02f63b                                           // 0000000035D8: 1A02F63B
	.long 0xcc0a409e                                           // 0000000035DC: CC0A409E
	.long 0x1a00759e                                           // 0000000035E0: 1A00759E
	v_bfi_b32 v187, v122, v187, v120                           // 0000000035E4: D61200BB 05E3777A
	v_bfi_b32 v186, v121, v186, v109                           // 0000000035EC: D61200BA 05B77579
	v_bfi_b32 v185, v105, v185, v108                           // 0000000035F4: D61200B9 05B37369
	v_bfi_b32 v184, v103, v184, v106                           // 0000000035FC: D61200B8 05AB7167
	.long 0xcc0a409d                                           // 000000003604: CC0A409D
	.long 0x1a00759d                                           // 000000003608: 1A00759D
	.long 0xcc0a409c                                           // 00000000360C: CC0A409C
	.long 0x1a00759c                                           // 000000003610: 1A00759C
	.long 0xcc0a407b                                           // 000000003614: CC0A407B
	.long 0x1a00757b                                           // 000000003618: 1A00757B
	v_bfi_b32 v191, 0x80008000, v191, v187                     // 00000000361C: D61200BF 06EF7EFF 80008000
	v_bfi_b32 v190, 0x80008000, v190, v186                     // 000000003628: D61200BE 06EB7CFF 80008000
	v_bfi_b32 v189, 0x80008000, v189, v185                     // 000000003634: D61200BD 06E77AFF 80008000
	v_bfi_b32 v188, 0x80008000, v188, v184                     // 000000003640: D61200BC 06E378FF 80008000
	.long 0xcc0640bb                                           // 00000000364C: CC0640BB
	.long 0x1a033c3b                                           // 000000003650: 1A033C3B
	.long 0xcc0640ba                                           // 000000003654: CC0640BA
	.long 0x1a033a3b                                           // 000000003658: 1A033A3B
	.long 0xcc0640b9                                           // 00000000365C: CC0640B9
	.long 0x1a03383b                                           // 000000003660: 1A03383B
	.long 0xcc0640b8                                           // 000000003664: CC0640B8
	.long 0x1a02f63b                                           // 000000003668: 1A02F63B
	v_mov_b32_e32 v158, 0x7fc07fc0                             // 00000000366C: 7F3C02FF 7FC07FC0
	s_delay_alu instid0(VALU_DEP_1)                            // 000000003674: BF870001
	v_bfi_b32 v191, v187, v158, v191                           // 000000003678: D61200BF 06FF3DBB
	v_bfi_b32 v190, v186, v158, v190                           // 000000003680: D61200BE 06FB3DBA
	v_bfi_b32 v189, v185, v158, v189                           // 000000003688: D61200BD 06F73DB9
	v_bfi_b32 v188, v184, v158, v188                           // 000000003690: D61200BC 06F33DB8
	s_branch 12                                                // 000000003698: BFA0000C <g_ink_attention_flash2_far+0x26cc>
	v_bfi_b32 v191, 0x80008000, v191, v120                     // 00000000369C: D61200BF 05E37EFF 80008000
	v_bfi_b32 v190, 0x80008000, v190, v109                     // 0000000036A8: D61200BE 05B77CFF 80008000
	v_bfi_b32 v189, 0x80008000, v189, v108                     // 0000000036B4: D61200BD 05B37AFF 80008000
	v_bfi_b32 v188, 0x80008000, v188, v106                     // 0000000036C0: D61200BC 05AB78FF 80008000
	v_and_b32_e32 v187, 31, v0                                 // 0000000036CC: 3776009F
	v_lshlrev_b32_e32 v186, 16, v191                           // 0000000036D0: 31757E90
	v_and_b32_e32 v191, 0xffff0000, v191                       // 0000000036D4: 377F7EFF FFFF0000
	v_lshlrev_b32_e32 v185, 16, v190                           // 0000000036DC: 31737C90
	v_and_b32_e32 v190, 0xffff0000, v190                       // 0000000036E0: 377D7CFF FFFF0000
	v_and_b32_e32 v187, 15, v187                               // 0000000036E8: 3777768F
	v_lshlrev_b32_e32 v184, 16, v189                           // 0000000036EC: 31717A90
	v_and_b32_e32 v189, 0xffff0000, v189                       // 0000000036F0: 377B7AFF FFFF0000
	v_lshlrev_b32_e32 v158, 16, v188                           // 0000000036F8: 313D7890
	v_and_b32_e32 v188, 0xffff0000, v188                       // 0000000036FC: 377978FF FFFF0000
	v_mul_u32_u24_e32 v187, 0x110, v187                        // 000000003704: 177776FF 00000110
	v_cvt_f16_f32_e32 v123.l, v186                             // 00000000370C: 7EF615BA
	v_cvt_f16_f32_e32 v122.l, v191                             // 000000003710: 7EF415BF
	v_cvt_f16_f32_e32 v121.l, v185                             // 000000003714: 7EF215B9
	v_cvt_f16_f32_e32 v120.l, v190                             // 000000003718: 7EF015BE
	ds_load_b128 v[68:71], v187                                // 00000000371C: DBFC0000 440000BB
	v_cvt_f16_f32_e32 v109.l, v184                             // 000000003724: 7EDA15B8
	v_cvt_f16_f32_e32 v108.l, v189                             // 000000003728: 7ED815BD
	v_cvt_f16_f32_e32 v106.l, v158                             // 00000000372C: 7ED4159E
	ds_load_b128 v[96:99], v187 offset:16                      // 000000003730: DBFC0010 600000BB
	s_waitcnt lgkmcnt(0)                                       // 000000003738: BF89FC07
	v_mov_b32_e32 v189, v68                                    // 00000000373C: 7F7A0344
	v_mov_b32_e32 v190, v69                                    // 000000003740: 7F7C0345
	v_mov_b32_e32 v191, v70                                    // 000000003744: 7F7E0346
	v_mov_b32_e32 v192, v71                                    // 000000003748: 7F800347
	v_mov_b32_e32 v193, v96                                    // 00000000374C: 7F820360
	v_mov_b32_e32 v194, v97                                    // 000000003750: 7F840361
	v_mov_b32_e32 v195, v98                                    // 000000003754: 7F860362
	v_mov_b32_e32 v196, v99                                    // 000000003758: 7F880363
	v_cvt_f16_f32_e32 v105.l, v188                             // 00000000375C: 7ED215BC
	v_bfe_u32 v205, v123, 0, 16                                // 000000003760: D61000CD 0241017B
	v_bfe_u32 v204, v122, 0, 16                                // 000000003768: D61000CC 0241017A
	ds_load_b128 v[206:209], v187 offset:4352                  // 000000003770: DBFC1100 CE0000BB
	v_bfe_u32 v203, v121, 0, 16                                // 000000003778: D61000CB 02410179
	v_bfe_u32 v202, v120, 0, 16                                // 000000003780: D61000CA 02410178
	v_bfe_u32 v201, v109, 0, 16                                // 000000003788: D61000C9 0241016D
	ds_load_b128 v[210:213], v187 offset:4368                  // 000000003790: DBFC1110 D20000BB
	v_wmma_f32_16x16x16_f16 v[214:221], v[189:196], v[1:8], 0  // 000000003798: CC4040D6 1A0203BD
	v_bfe_u32 v200, v108, 0, 16                                // 0000000037A0: D61000C8 0241016C
	v_bfe_u32 v199, v106, 0, 16                                // 0000000037A8: D61000C7 0241016A
	ds_load_b128 v[188:191], v187 offset:32                    // 0000000037B0: DBFC0020 BC0000BB
	v_bfe_u32 v198, v105, 0, 16                                // 0000000037B8: D61000C6 02410169
	v_lshl_add_u32 v68, v204, 16, v205                         // 0000000037C0: D6460044 073521CC
	v_lshl_add_u32 v69, v202, 16, v203                         // 0000000037C8: D6460045 072D21CA
	s_waitcnt lgkmcnt(1)                                       // 0000000037D0: BF89FC17
	v_wmma_f32_16x16x16_f16 v[222:229], v[206:213], v[1:8], 0  // 0000000037D4: CC4040DE 1A0203CE
	ds_load_b128 v[192:195], v187 offset:48                    // 0000000037DC: DBFC0030 C00000BB
	v_lshl_add_u32 v70, v200, 16, v201                         // 0000000037E4: D6460046 072521C8
	v_lshl_add_u32 v71, v198, 16, v199                         // 0000000037EC: D6460047 071D21C6
	ds_load_b128 v[196:199], v187 offset:4384                  // 0000000037F4: DBFC1120 C40000BB
	ds_load_b128 v[200:203], v187 offset:4400                  // 0000000037FC: DBFC1130 C80000BB
	ds_load_b128 v[204:207], v187 offset:64                    // 000000003804: DBFC0040 CC0000BB
	ds_load_b128 v[208:211], v187 offset:80                    // 00000000380C: DBFC0050 D00000BB
	ds_load_b128 v[230:233], v187 offset:4416                  // 000000003814: DBFC1140 E60000BB
	s_waitcnt lgkmcnt(5)                                       // 00000000381C: BF89FC57
	v_wmma_f32_16x16x16_f16 v[214:221], v[188:195], v[124:131], v[214:221]// 000000003820: CC4040D6 1F5AF9BC
	ds_load_b128 v[234:237], v187 offset:4432                  // 000000003828: DBFC1150 EA0000BB
	ds_load_b128 v[188:191], v187 offset:96                    // 000000003830: DBFC0060 BC0000BB
	s_waitcnt lgkmcnt(5)                                       // 000000003838: BF89FC57
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 00000000383C: BF870144
	v_wmma_f32_16x16x16_f16 v[222:229], v[196:203], v[124:131], v[222:229]// 000000003840: CC4040DE 1F7AF9C4
	ds_load_b128 v[192:195], v187 offset:112                   // 000000003848: DBFC0070 C00000BB
	ds_load_b128 v[196:199], v187 offset:4448                  // 000000003850: DBFC1160 C40000BB
	s_waitcnt lgkmcnt(5)                                       // 000000003858: BF89FC57
	v_wmma_f32_16x16x16_f16 v[214:221], v[204:211], v[24:31], v[214:221]// 00000000385C: CC4040D6 1F5A31CC
	ds_load_b128 v[200:203], v187 offset:4464                  // 000000003864: DBFC1170 C80000BB
	ds_load_b128 v[204:207], v187 offset:128                   // 00000000386C: DBFC0080 CC0000BB
	s_waitcnt lgkmcnt(5)                                       // 000000003874: BF89FC57
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 000000003878: BF870142
	v_wmma_f32_16x16x16_f16 v[222:229], v[230:237], v[24:31], v[222:229]// 00000000387C: CC4040DE 1F7A31E6
	ds_load_b128 v[208:211], v187 offset:144                   // 000000003884: DBFC0090 D00000BB
	ds_load_b128 v[230:233], v187 offset:4480                  // 00000000388C: DBFC1180 E60000BB
	s_waitcnt lgkmcnt(5)                                       // 000000003894: BF89FC57
	v_wmma_f32_16x16x16_f16 v[214:221], v[188:195], v[13:20], v[214:221]// 000000003898: CC4040D6 1F5A1BBC
	ds_load_b128 v[234:237], v187 offset:4496                  // 0000000038A0: DBFC1190 EA0000BB
	ds_load_b128 v[188:191], v187 offset:160                   // 0000000038A8: DBFC00A0 BC0000BB
	s_waitcnt lgkmcnt(5)                                       // 0000000038B0: BF89FC57
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 0000000038B4: BF870142
	v_wmma_f32_16x16x16_f16 v[222:229], v[196:203], v[13:20], v[222:229]// 0000000038B8: CC4040DE 1F7A1BC4
	ds_load_b128 v[192:195], v187 offset:176                   // 0000000038C0: DBFC00B0 C00000BB
	ds_load_b128 v[196:199], v187 offset:4512                  // 0000000038C8: DBFC11A0 C40000BB
	s_waitcnt lgkmcnt(5)                                       // 0000000038D0: BF89FC57
	v_wmma_f32_16x16x16_f16 v[214:221], v[204:211], v[32:39], v[214:221]// 0000000038D4: CC4040D6 1F5A41CC
	ds_load_b128 v[200:203], v187 offset:4528                  // 0000000038DC: DBFC11B0 C80000BB
	ds_load_b128 v[204:207], v187 offset:192                   // 0000000038E4: DBFC00C0 CC0000BB
	s_waitcnt lgkmcnt(5)                                       // 0000000038EC: BF89FC57
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 0000000038F0: BF870142
	v_wmma_f32_16x16x16_f16 v[222:229], v[230:237], v[32:39], v[222:229]// 0000000038F4: CC4040DE 1F7A41E6
	ds_load_b128 v[208:211], v187 offset:208                   // 0000000038FC: DBFC00D0 D00000BB
	ds_load_b128 v[230:233], v187 offset:4544                  // 000000003904: DBFC11C0 E60000BB
	s_waitcnt lgkmcnt(5)                                       // 00000000390C: BF89FC57
	v_wmma_f32_16x16x16_f16 v[214:221], v[188:195], v[40:47], v[214:221]// 000000003910: CC4040D6 1F5A51BC
	ds_load_b128 v[234:237], v187 offset:4560                  // 000000003918: DBFC11D0 EA0000BB
	ds_load_b128 v[188:191], v187 offset:224                   // 000000003920: DBFC00E0 BC0000BB
	s_waitcnt lgkmcnt(5)                                       // 000000003928: BF89FC57
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 00000000392C: BF870142
	v_wmma_f32_16x16x16_f16 v[222:229], v[196:203], v[40:47], v[222:229]// 000000003930: CC4040DE 1F7A51C4
	ds_load_b128 v[192:195], v187 offset:240                   // 000000003938: DBFC00F0 C00000BB
	ds_load_b128 v[196:199], v187 offset:4576                  // 000000003940: DBFC11E0 C40000BB
	s_waitcnt lgkmcnt(5)                                       // 000000003948: BF89FC57
	v_wmma_f32_16x16x16_f16 v[214:221], v[204:211], v[48:55], v[214:221]// 00000000394C: CC4040D6 1F5A61CC
	ds_load_b128 v[200:203], v187 offset:4592                  // 000000003954: DBFC11F0 C80000BB
	s_waitcnt lgkmcnt(4)                                       // 00000000395C: BF89FC47
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_1) | instid1(VALU_DEP_2)// 000000003960: BF870122
	v_wmma_f32_16x16x16_f16 v[222:229], v[230:237], v[48:55], v[222:229]// 000000003964: CC4040DE 1F7A61E6
	s_waitcnt lgkmcnt(2)                                       // 00000000396C: BF89FC27
	v_wmma_f32_16x16x16_f16 v[214:221], v[188:195], v[56:63], v[214:221]// 000000003970: CC4040D6 1F5A71BC
	s_waitcnt lgkmcnt(0)                                       // 000000003978: BF89FC07
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 00000000397C: BF870112
	v_wmma_f32_16x16x16_f16 v[222:229], v[196:203], v[56:63], v[222:229]// 000000003980: CC4040DE 1F7A71C4
	v_max_f32_e32 v187, 0xff61b1e6, v214                       // 000000003988: 2177ACFF FF61B1E6
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_3)// 000000003990: BF870191
	v_max_f32_e32 v187, v187, v215                             // 000000003994: 2177AFBB
	v_max_f32_e32 v186, 0xff61b1e6, v222                       // 000000003998: 2175BCFF FF61B1E6
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 0000000039A0: BF870101
	v_dual_max_f32 v187, v187, v216 :: v_dual_max_f32 v186, v186, v223// 0000000039A4: CA95B1BB BBBBBFBA
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000039AC: BF870091
	v_dual_max_f32 v187, v187, v217 :: v_dual_max_f32 v186, v186, v224// 0000000039B0: CA95B3BB BBBBC1BA
	v_dual_max_f32 v187, v187, v218 :: v_dual_max_f32 v186, v186, v225// 0000000039B8: CA95B5BB BBBBC3BA
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000039C0: BF870091
	v_dual_max_f32 v187, v187, v219 :: v_dual_max_f32 v186, v186, v226// 0000000039C4: CA95B7BB BBBBC5BA
	v_dual_max_f32 v187, v187, v220 :: v_dual_max_f32 v186, v186, v227// 0000000039CC: CA95B9BB BBBBC7BA
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000039D4: BF870091
	v_dual_max_f32 v184, v187, v221 :: v_dual_max_f32 v185, v186, v228// 0000000039D8: CA95BBBB B8B9C9BA
	v_dual_max_f32 v187, v184, v184 :: v_dual_max_f32 v186, v185, v229// 0000000039E0: CA9571B8 BBBBCBB9
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 0000000039E8: BF870091
	v_max_f32_e32 v186, v186, v186                             // 0000000039EC: 217575BA
	v_max_f32_e32 v187, v187, v186                             // 0000000039F0: 217775BB
	ds_swizzle_b32 v186, v187 offset:swizzle(SWAP,16)          // 0000000039F4: D8D4401F BA0000BB
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000039FC: BF870001
	v_dual_max_f32 v187, v187, v187 :: v_dual_max_f32 v184, v164, v164// 000000003A00: CA9577BB BBB949A4
	v_add_f32_e32 v185, 0x41000000, v164                       // 000000003A08: 077348FF 41000000
	s_mov_b64 s[4:5], exec                                     // 000000003A10: BE84017E
	s_waitcnt lgkmcnt(0)                                       // 000000003A14: BF89FC07
	v_max_f32_e32 v158, v186, v186                             // 000000003A18: 213D75BA
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_3)      // 000000003A1C: BF870181
	v_max_f32_e32 v187, v187, v158                             // 000000003A20: 21773DBB
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_4)// 000000003A24: BF870211
	v_max_f32_e32 v158, v187, v187                             // 000000003A28: 213D77BB
	.long 0xd4140018                                           // 000000003A2C: D4140018
	v_cndmask_b32_e32 v1, v187, v185, vcc_lo                   // 000000003A30: 020373BB
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 000000003A34: BF870112
	v_max_f32_e32 v187, v184, v158                             // 000000003A38: 21773DB8
	s_and_b64 s[4:5], s[24:25], s[4:5]                         // 000000003A3C: 8B840418
	s_cmp_lg_i32 s4, 0                                         // 000000003A40: BF018004
	s_delay_alu instid0(VALU_DEP_1)                            // 000000003A44: BF870001
	v_cndmask_b32_e64 v187, v164, v187, s24                    // 000000003A48: D50100BB 006377A4
	s_cbranch_scc0 69                                          // 000000003A50: BFA10045 <g_ink_attention_flash2_far+0x2b68>
	v_sub_f32_e32 v205, v164, v187                             // 000000003A54: 099B77A4
	v_exp_f32_e32 v205, v205                                   // 000000003A58: 7F9A4BCD
	s_waitcnt_depctr depctr_hold_cnt(0) depctr_sa_sdst(0) depctr_va_vdst(0) depctr_va_sdst(0) depctr_va_ssrc(0) depctr_va_vcc(0) depctr_vm_vsrc(0)// 000000003A5C: BF880000
	v_mul_f32_e32 v9, v9, v205                                 // 000000003A60: 10139B09
	v_mul_f32_e32 v72, v72, v205                               // 000000003A64: 10919B48
	v_mul_f32_e32 v73, v73, v205                               // 000000003A68: 10939B49
	v_mul_f32_e32 v74, v74, v205                               // 000000003A6C: 10959B4A
	v_mul_f32_e32 v75, v75, v205                               // 000000003A70: 10979B4B
	v_mul_f32_e32 v76, v76, v205                               // 000000003A74: 10999B4C
	v_mul_f32_e32 v77, v77, v205                               // 000000003A78: 109B9B4D
	v_mul_f32_e32 v78, v78, v205                               // 000000003A7C: 109D9B4E
	v_mul_f32_e32 v79, v79, v205                               // 000000003A80: 109F9B4F
	v_mul_f32_e32 v80, v80, v205                               // 000000003A84: 10A19B50
	v_mul_f32_e32 v81, v81, v205                               // 000000003A88: 10A39B51
	v_mul_f32_e32 v82, v82, v205                               // 000000003A8C: 10A59B52
	v_mul_f32_e32 v83, v83, v205                               // 000000003A90: 10A79B53
	v_mul_f32_e32 v84, v84, v205                               // 000000003A94: 10A99B54
	v_mul_f32_e32 v85, v85, v205                               // 000000003A98: 10AB9B55
	v_mul_f32_e32 v86, v86, v205                               // 000000003A9C: 10AD9B56
	v_mul_f32_e32 v87, v87, v205                               // 000000003AA0: 10AF9B57
	v_mul_f32_e32 v88, v88, v205                               // 000000003AA4: 10B19B58
	v_mul_f32_e32 v89, v89, v205                               // 000000003AA8: 10B39B59
	v_mul_f32_e32 v90, v90, v205                               // 000000003AAC: 10B59B5A
	v_mul_f32_e32 v91, v91, v205                               // 000000003AB0: 10B79B5B
	v_mul_f32_e32 v92, v92, v205                               // 000000003AB4: 10B99B5C
	v_mul_f32_e32 v93, v93, v205                               // 000000003AB8: 10BB9B5D
	v_mul_f32_e32 v94, v94, v205                               // 000000003ABC: 10BD9B5E
	v_mul_f32_e32 v95, v95, v205                               // 000000003AC0: 10BF9B5F
	v_mul_f32_e32 v132, v132, v205                             // 000000003AC4: 11099B84
	v_mul_f32_e32 v133, v133, v205                             // 000000003AC8: 110B9B85
	v_mul_f32_e32 v134, v134, v205                             // 000000003ACC: 110D9B86
	v_mul_f32_e32 v135, v135, v205                             // 000000003AD0: 110F9B87
	v_mul_f32_e32 v136, v136, v205                             // 000000003AD4: 11119B88
	v_mul_f32_e32 v137, v137, v205                             // 000000003AD8: 11139B89
	v_mul_f32_e32 v138, v138, v205                             // 000000003ADC: 11159B8A
	v_mul_f32_e32 v139, v139, v205                             // 000000003AE0: 11179B8B
	v_mul_f32_e32 v140, v140, v205                             // 000000003AE4: 11199B8C
	v_mul_f32_e32 v141, v141, v205                             // 000000003AE8: 111B9B8D
	v_mul_f32_e32 v142, v142, v205                             // 000000003AEC: 111D9B8E
	v_mul_f32_e32 v143, v143, v205                             // 000000003AF0: 111F9B8F
	v_mul_f32_e32 v144, v144, v205                             // 000000003AF4: 11219B90
	v_mul_f32_e32 v145, v145, v205                             // 000000003AF8: 11239B91
	v_mul_f32_e32 v146, v146, v205                             // 000000003AFC: 11259B92
	v_mul_f32_e32 v147, v147, v205                             // 000000003B00: 11279B93
	v_mul_f32_e32 v148, v148, v205                             // 000000003B04: 11299B94
	v_mul_f32_e32 v149, v149, v205                             // 000000003B08: 112B9B95
	v_mul_f32_e32 v150, v150, v205                             // 000000003B0C: 112D9B96
	v_mul_f32_e32 v151, v151, v205                             // 000000003B10: 112F9B97
	v_mul_f32_e32 v152, v152, v205                             // 000000003B14: 11319B98
	v_mul_f32_e32 v153, v153, v205                             // 000000003B18: 11339B99
	v_mul_f32_e32 v154, v154, v205                             // 000000003B1C: 11359B9A
	v_mul_f32_e32 v155, v155, v205                             // 000000003B20: 11379B9B
	v_mul_f32_e32 v168, v168, v205                             // 000000003B24: 11519BA8
	v_mul_f32_e32 v169, v169, v205                             // 000000003B28: 11539BA9
	v_mul_f32_e32 v170, v170, v205                             // 000000003B2C: 11559BAA
	v_mul_f32_e32 v171, v171, v205                             // 000000003B30: 11579BAB
	v_mul_f32_e32 v172, v172, v205                             // 000000003B34: 11599BAC
	v_mul_f32_e32 v173, v173, v205                             // 000000003B38: 115B9BAD
	v_mul_f32_e32 v174, v174, v205                             // 000000003B3C: 115D9BAE
	v_mul_f32_e32 v175, v175, v205                             // 000000003B40: 115F9BAF
	v_mul_f32_e32 v176, v176, v205                             // 000000003B44: 11619BB0
	v_mul_f32_e32 v177, v177, v205                             // 000000003B48: 11639BB1
	v_mul_f32_e32 v178, v178, v205                             // 000000003B4C: 11659BB2
	v_mul_f32_e32 v179, v179, v205                             // 000000003B50: 11679BB3
	v_mul_f32_e32 v180, v180, v205                             // 000000003B54: 11699BB4
	v_mul_f32_e32 v181, v181, v205                             // 000000003B58: 116B9BB5
	v_mul_f32_e32 v182, v182, v205                             // 000000003B5C: 116D9BB6
	v_mul_f32_e32 v183, v183, v205                             // 000000003B60: 116F9BB7
	s_branch 0                                                 // 000000003B64: BFA00000 <g_ink_attention_flash2_far+0x2b68>
	v_sub_f32_e32 v205, v214, v187                             // 000000003B68: 099B77D6
	v_sub_f32_e32 v204, v215, v187                             // 000000003B6C: 099977D7
	v_sub_f32_e32 v203, v216, v187                             // 000000003B70: 099777D8
	v_sub_f32_e32 v202, v217, v187                             // 000000003B74: 099577D9
	v_sub_f32_e32 v201, v218, v187                             // 000000003B78: 099377DA
	v_exp_f32_e32 v205, v205                                   // 000000003B7C: 7F9A4BCD
	v_exp_f32_e32 v204, v204                                   // 000000003B80: 7F984BCC
	v_exp_f32_e32 v203, v203                                   // 000000003B84: 7F964BCB
	v_exp_f32_e32 v202, v202                                   // 000000003B88: 7F944BCA
	v_exp_f32_e32 v201, v201                                   // 000000003B8C: 7F924BC9
	v_sub_f32_e32 v200, v219, v187                             // 000000003B90: 099177DB
	v_sub_f32_e32 v199, v220, v187                             // 000000003B94: 098F77DC
	v_sub_f32_e32 v198, v221, v187                             // 000000003B98: 098D77DD
	v_add_f32_e32 v197, 0, v205                                // 000000003B9C: 078B9AFF 00000000
	v_exp_f32_e32 v200, v200                                   // 000000003BA4: 7F904BC8
	v_exp_f32_e32 v199, v199                                   // 000000003BA8: 7F8E4BC7
	v_exp_f32_e32 v198, v198                                   // 000000003BAC: 7F8C4BC6
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000003BB0: BF870091
	v_add_f32_e32 v197, v197, v204                             // 000000003BB4: 078B99C5
	v_add_f32_e32 v197, v197, v203                             // 000000003BB8: 078B97C5
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000003BBC: BF870091
	v_add_f32_e32 v197, v197, v202                             // 000000003BC0: 078B95C5
	v_add_f32_e32 v197, v197, v201                             // 000000003BC4: 078B93C5
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000003BC8: BF870091
	v_add_f32_e32 v197, v197, v200                             // 000000003BCC: 078B91C5
	v_add_f32_e32 v197, v197, v199                             // 000000003BD0: 078B8FC5
	s_delay_alu instid0(VALU_DEP_1)                            // 000000003BD4: BF870001
	v_add_f32_e32 v197, v197, v198                             // 000000003BD8: 078B8DC5
	ds_swizzle_b32 v196, v205 offset:swizzle(SWAP,16)          // 000000003BDC: D8D4401F C40000CD
	ds_swizzle_b32 v195, v204 offset:swizzle(SWAP,16)          // 000000003BE4: D8D4401F C30000CC
	ds_swizzle_b32 v194, v203 offset:swizzle(SWAP,16)          // 000000003BEC: D8D4401F C20000CB
	ds_swizzle_b32 v193, v202 offset:swizzle(SWAP,16)          // 000000003BF4: D8D4401F C10000CA
	ds_swizzle_b32 v192, v201 offset:swizzle(SWAP,16)          // 000000003BFC: D8D4401F C00000C9
	ds_swizzle_b32 v191, v200 offset:swizzle(SWAP,16)          // 000000003C04: D8D4401F BF0000C8
	ds_swizzle_b32 v190, v199 offset:swizzle(SWAP,16)          // 000000003C0C: D8D4401F BE0000C7
	ds_swizzle_b32 v189, v198 offset:swizzle(SWAP,16)          // 000000003C14: D8D4401F BD0000C6
	s_waitcnt lgkmcnt(7)                                       // 000000003C1C: BF89FC77
	v_cndmask_b32_e64 v188, v205, v196, s8                     // 000000003C20: D50100BC 002389CD
	v_cndmask_b32_e64 v205, v196, v205, s8                     // 000000003C28: D50100CD 00239BC4
	s_waitcnt lgkmcnt(6)                                       // 000000003C30: BF89FC67
	v_cndmask_b32_e64 v186, v204, v195, s8                     // 000000003C34: D50100BA 002387CC
	v_cndmask_b32_e64 v204, v195, v204, s8                     // 000000003C3C: D50100CC 002399C3
	s_waitcnt lgkmcnt(5)                                       // 000000003C44: BF89FC57
	v_cndmask_b32_e64 v185, v203, v194, s8                     // 000000003C48: D50100B9 002385CB
	v_cndmask_b32_e64 v203, v194, v203, s8                     // 000000003C50: D50100CB 002397C2
	s_waitcnt lgkmcnt(4)                                       // 000000003C58: BF89FC47
	v_cndmask_b32_e64 v184, v202, v193, s8                     // 000000003C5C: D50100B8 002383CA
	v_cndmask_b32_e64 v202, v193, v202, s8                     // 000000003C64: D50100CA 002395C1
	s_waitcnt lgkmcnt(3)                                       // 000000003C6C: BF89FC37
	v_cndmask_b32_e64 v164, v201, v192, s8                     // 000000003C70: D50100A4 002381C9
	v_cndmask_b32_e64 v201, v192, v201, s8                     // 000000003C78: D50100C9 002393C0
	s_waitcnt lgkmcnt(2)                                       // 000000003C80: BF89FC27
	v_cndmask_b32_e64 v158, v200, v191, s8                     // 000000003C84: D501009E 00237FC8
	v_cndmask_b32_e64 v200, v191, v200, s8                     // 000000003C8C: D50100C8 002391BF
	s_waitcnt lgkmcnt(1)                                       // 000000003C94: BF89FC17
	v_cndmask_b32_e64 v157, v199, v190, s8                     // 000000003C98: D501009D 00237DC7
	v_cndmask_b32_e64 v199, v190, v199, s8                     // 000000003CA0: D50100C7 00238FBE
	s_waitcnt lgkmcnt(0)                                       // 000000003CA8: BF89FC07
	v_cndmask_b32_e64 v156, v198, v189, s8                     // 000000003CAC: D501009C 00237BC6
	v_cndmask_b32_e64 v198, v189, v198, s8                     // 000000003CB4: D50100C6 00238DBD
	v_cvt_f16_f32_e32 v123.l, v188                             // 000000003CBC: 7EF615BC
	v_cvt_f16_f32_e32 v122.l, v205                             // 000000003CC0: 7EF415CD
	v_cvt_f16_f32_e32 v121.l, v186                             // 000000003CC4: 7EF215BA
	v_cvt_f16_f32_e32 v120.l, v204                             // 000000003CC8: 7EF015CC
	v_cvt_f16_f32_e32 v109.l, v185                             // 000000003CCC: 7EDA15B9
	v_cvt_f16_f32_e32 v108.l, v203                             // 000000003CD0: 7ED815CB
	v_cvt_f16_f32_e32 v106.l, v184                             // 000000003CD4: 7ED415B8
	v_cvt_f16_f32_e32 v105.l, v202                             // 000000003CD8: 7ED215CA
	v_cvt_f16_f32_e32 v103.l, v164                             // 000000003CDC: 7ECE15A4
	v_cvt_f16_f32_e32 v100.l, v201                             // 000000003CE0: 7EC815C9
	v_cvt_f16_f32_e32 v99.l, v158                              // 000000003CE4: 7EC6159E
	v_cvt_f16_f32_e32 v98.l, v200                              // 000000003CE8: 7EC415C8
	v_cvt_f16_f32_e32 v97.l, v157                              // 000000003CEC: 7EC2159D
	v_cvt_f16_f32_e32 v96.l, v199                              // 000000003CF0: 7EC015C7
	v_cvt_f16_f32_e32 v23.l, v156                              // 000000003CF4: 7E2E159C
	v_cvt_f16_f32_e32 v22.l, v198                              // 000000003CF8: 7E2C15C6
	v_bfe_u32 v205, v123, 0, 16                                // 000000003CFC: D61000CD 0241017B
	v_and_b32_e32 v204, 31, v0                                 // 000000003D04: 3798009F
	v_bfe_u32 v203, v122, 0, 16                                // 000000003D08: D61000CB 0241017A
	v_bfe_u32 v202, v121, 0, 16                                // 000000003D10: D61000CA 02410179
	v_bfe_u32 v201, v120, 0, 16                                // 000000003D18: D61000C9 02410178
	v_bfe_u32 v200, v109, 0, 16                                // 000000003D20: D61000C8 0241016D
	v_and_b32_e32 v204, 15, v204                               // 000000003D28: 3799988F
	v_bfe_u32 v199, v108, 0, 16                                // 000000003D2C: D61000C7 0241016C
	v_bfe_u32 v198, v106, 0, 16                                // 000000003D34: D61000C6 0241016A
	v_bfe_u32 v188, v105, 0, 16                                // 000000003D3C: D61000BC 02410169
	v_bfe_u32 v186, v103, 0, 16                                // 000000003D44: D61000BA 02410167
	v_mul_u32_u24_e32 v204, 0x50, v204                         // 000000003D4C: 179998FF 00000050
	v_bfe_u32 v185, v100, 0, 16                                // 000000003D54: D61000B9 02410164
	v_bfe_u32 v184, v99, 0, 16                                 // 000000003D5C: D61000B8 02410163
	v_bfe_u32 v164, v98, 0, 16                                 // 000000003D64: D61000A4 02410162
	v_bfe_u32 v158, v97, 0, 16                                 // 000000003D6C: D610009E 02410161
	v_bfe_u32 v157, v96, 0, 16                                 // 000000003D74: D610009D 02410160
	v_bfe_u32 v156, v23, 0, 16                                 // 000000003D7C: D610009C 02410117
	v_bfe_u32 v123, v22, 0, 16                                 // 000000003D84: D610007B 02410116
	v_sub_f32_e32 v122, v222, v187                             // 000000003D8C: 08F577DE
	v_sub_f32_e32 v121, v223, v187                             // 000000003D90: 08F377DF
	v_sub_f32_e32 v120, v224, v187                             // 000000003D94: 08F177E0
	v_sub_f32_e32 v109, v225, v187                             // 000000003D98: 08DB77E1
	v_sub_f32_e32 v108, v226, v187                             // 000000003D9C: 08D977E2
	v_exp_f32_e32 v122, v122                                   // 000000003DA0: 7EF44B7A
	v_exp_f32_e32 v121, v121                                   // 000000003DA4: 7EF24B79
	v_sub_f32_e32 v106, v227, v187                             // 000000003DA8: 08D577E3
	v_sub_f32_e32 v105, v228, v187                             // 000000003DAC: 08D377E4
	ds_load_b128 v[189:192], v204 offset:8704                  // 000000003DB0: DBFC2200 BD0000CC
	v_lshl_add_u32 v205, v203, 16, v205                        // 000000003DB8: D64600CD 073521CB
	v_lshl_add_u32 v206, v201, 16, v202                        // 000000003DC0: D64600CE 072921C9
	v_lshl_add_u32 v207, v199, 16, v200                        // 000000003DC8: D64600CF 072121C7
	ds_load_b128 v[193:196], v204 offset:8720                  // 000000003DD0: DBFC2210 C10000CC
	v_lshl_add_u32 v208, v188, 16, v198                        // 000000003DD8: D64600D0 071921BC
	v_lshl_add_u32 v209, v185, 16, v186                        // 000000003DE0: D64600D1 06E921B9
	v_lshl_add_u32 v210, v164, 16, v184                        // 000000003DE8: D64600D2 06E121A4
	ds_load_b128 v[213:216], v204 offset:9984                  // 000000003DF0: DBFC2700 D50000CC
	v_lshl_add_u32 v211, v157, 16, v158                        // 000000003DF8: D64600D3 0679219D
	v_lshl_add_u32 v212, v123, 16, v156                        // 000000003E00: D64600D4 0671217B
	ds_load_b128 v[217:220], v204 offset:10000                 // 000000003E08: DBFC2710 D90000CC
	s_waitcnt lgkmcnt(2)                                       // 000000003E10: BF89FC27
	s_nop 3                                                    // 000000003E14: BF800003
	v_wmma_f32_16x16x16_f16 v[72:79], v[189:196], v[205:212], v[72:79]// 000000003E18: CC404048 1D239BBD
	ds_load_b128 v[188:191], v204 offset:11264                 // 000000003E20: DBFC2C00 BC0000CC
	v_sub_f32_e32 v203, v229, v187                             // 000000003E28: 099777E5
	v_exp_f32_e32 v202, v120                                   // 000000003E2C: 7F944B78
	v_exp_f32_e32 v201, v109                                   // 000000003E30: 7F924B6D
	ds_load_b128 v[192:195], v204 offset:11280                 // 000000003E34: DBFC2C10 C00000CC
	s_waitcnt lgkmcnt(2)                                       // 000000003E3C: BF89FC27
	v_wmma_f32_16x16x16_f16 v[80:87], v[213:220], v[205:212], v[80:87]// 000000003E40: CC404050 1D439BD5
	v_exp_f32_e32 v200, v108                                   // 000000003E48: 7F904B6C
	v_add_f32_e32 v199, 0, v122                                // 000000003E4C: 078EF4FF 00000000
	ds_load_b128 v[213:216], v204 offset:12544                 // 000000003E54: DBFC3100 D50000CC
	v_exp_f32_e32 v198, v106                                   // 000000003E5C: 7F8C4B6A
	v_exp_f32_e32 v196, v105                                   // 000000003E60: 7F884B69
	v_exp_f32_e32 v203, v203                                   // 000000003E64: 7F964BCB
	s_delay_alu instid0(VALU_DEP_1) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 000000003E68: BF870141
	v_add_f32_e32 v199, v199, v121                             // 000000003E6C: 078EF3C7
	ds_load_b128 v[217:220], v204 offset:12560                 // 000000003E70: DBFC3110 D90000CC
	s_waitcnt lgkmcnt(2)                                       // 000000003E78: BF89FC27
	v_wmma_f32_16x16x16_f16 v[88:95], v[188:195], v[205:212], v[88:95]// 000000003E7C: CC404058 1D639BBC
	v_add_f32_e32 v199, v199, v202                             // 000000003E84: 078F95C7
	ds_load_b128 v[188:191], v204 offset:13824                 // 000000003E88: DBFC3600 BC0000CC
	s_waitcnt lgkmcnt(1)                                       // 000000003E90: BF89FC17
	v_wmma_f32_16x16x16_f16 v[132:139], v[213:220], v[205:212], v[132:139]// 000000003E94: CC404084 1E139BD5
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_1) | instid1(VALU_DEP_1)// 000000003E9C: BF8700A2
	v_add_f32_e32 v199, v199, v201                             // 000000003EA0: 078F93C7
	ds_load_b128 v[192:195], v204 offset:13840                 // 000000003EA4: DBFC3610 C00000CC
	v_add_f32_e32 v199, v199, v200                             // 000000003EAC: 078F91C7
	ds_load_b128 v[213:216], v204 offset:15104                 // 000000003EB0: DBFC3B00 D50000CC
	s_waitcnt lgkmcnt(1)                                       // 000000003EB8: BF89FC17
	v_wmma_f32_16x16x16_f16 v[140:147], v[188:195], v[205:212], v[140:147]// 000000003EBC: CC40408C 1E339BBC
	ds_load_b128 v[217:220], v204 offset:15120                 // 000000003EC4: DBFC3B10 D90000CC
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_1) | instid1(VALU_DEP_1)// 000000003ECC: BF8700A2
	v_add_f32_e32 v199, v199, v198                             // 000000003ED0: 078F8DC7
	ds_load_b128 v[188:191], v204 offset:16384                 // 000000003ED4: DBFC4000 BC0000CC
	v_add_f32_e32 v199, v199, v196                             // 000000003EDC: 078F89C7
	ds_load_b128 v[192:195], v204 offset:16400                 // 000000003EE0: DBFC4010 C00000CC
	s_waitcnt lgkmcnt(2)                                       // 000000003EE8: BF89FC27
	v_wmma_f32_16x16x16_f16 v[148:155], v[213:220], v[205:212], v[148:155]// 000000003EEC: CC404094 1E539BD5
	s_delay_alu instid0(VALU_DEP_2)                            // 000000003EF4: BF870002
	v_add_f32_e32 v199, v199, v203                             // 000000003EF8: 078F97C7
	ds_load_b128 v[213:216], v204 offset:17664                 // 000000003EFC: DBFC4500 D50000CC
	ds_load_b128 v[217:220], v204 offset:17680                 // 000000003F04: DBFC4510 D90000CC
	s_waitcnt lgkmcnt(2)                                       // 000000003F0C: BF89FC27
	v_wmma_f32_16x16x16_f16 v[168:175], v[188:195], v[205:212], v[168:175]// 000000003F10: CC4040A8 1EA39BBC
	s_waitcnt lgkmcnt(0)                                       // 000000003F18: BF89FC07
	v_wmma_f32_16x16x16_f16 v[176:183], v[213:220], v[205:212], v[176:183]// 000000003F1C: CC4040B0 1EC39BD5
	ds_swizzle_b32 v205, v122 offset:swizzle(SWAP,16)          // 000000003F24: D8D4401F CD00007A
	ds_swizzle_b32 v186, v121 offset:swizzle(SWAP,16)          // 000000003F2C: D8D4401F BA000079
	ds_swizzle_b32 v185, v202 offset:swizzle(SWAP,16)          // 000000003F34: D8D4401F B90000CA
	ds_swizzle_b32 v184, v201 offset:swizzle(SWAP,16)          // 000000003F3C: D8D4401F B80000C9
	ds_swizzle_b32 v164, v200 offset:swizzle(SWAP,16)          // 000000003F44: D8D4401F A40000C8
	ds_swizzle_b32 v158, v198 offset:swizzle(SWAP,16)          // 000000003F4C: D8D4401F 9E0000C6
	ds_swizzle_b32 v157, v196 offset:swizzle(SWAP,16)          // 000000003F54: D8D4401F 9D0000C4
	ds_swizzle_b32 v156, v203 offset:swizzle(SWAP,16)          // 000000003F5C: D8D4401F 9C0000CB
	s_waitcnt lgkmcnt(7)                                       // 000000003F64: BF89FC77
	v_cndmask_b32_e64 v123, v122, v205, s8                     // 000000003F68: D501007B 00239B7A
	v_cndmask_b32_e64 v122, v205, v122, s8                     // 000000003F70: D501007A 0022F5CD
	s_waitcnt lgkmcnt(6)                                       // 000000003F78: BF89FC67
	v_cndmask_b32_e64 v120, v121, v186, s8                     // 000000003F7C: D5010078 00237579
	v_cndmask_b32_e64 v121, v186, v121, s8                     // 000000003F84: D5010079 0022F3BA
	s_waitcnt lgkmcnt(5)                                       // 000000003F8C: BF89FC57
	v_cndmask_b32_e64 v109, v202, v185, s8                     // 000000003F90: D501006D 002373CA
	v_cndmask_b32_e64 v202, v185, v202, s8                     // 000000003F98: D50100CA 002395B9
	s_waitcnt lgkmcnt(4)                                       // 000000003FA0: BF89FC47
	v_cndmask_b32_e64 v108, v201, v184, s8                     // 000000003FA4: D501006C 002371C9
	v_cndmask_b32_e64 v201, v184, v201, s8                     // 000000003FAC: D50100C9 002393B8
	s_waitcnt lgkmcnt(3)                                       // 000000003FB4: BF89FC37
	v_cndmask_b32_e64 v106, v200, v164, s8                     // 000000003FB8: D501006A 002349C8
	v_cndmask_b32_e64 v200, v164, v200, s8                     // 000000003FC0: D50100C8 002391A4
	s_waitcnt lgkmcnt(2)                                       // 000000003FC8: BF89FC27
	v_cndmask_b32_e64 v105, v198, v158, s8                     // 000000003FCC: D5010069 00233DC6
	v_cndmask_b32_e64 v198, v158, v198, s8                     // 000000003FD4: D50100C6 00238D9E
	s_waitcnt lgkmcnt(1)                                       // 000000003FDC: BF89FC17
	v_cndmask_b32_e64 v103, v196, v157, s8                     // 000000003FE0: D5010067 00233BC4
	v_cndmask_b32_e64 v196, v157, v196, s8                     // 000000003FE8: D50100C4 0023899D
	s_waitcnt lgkmcnt(0)                                       // 000000003FF0: BF89FC07
	v_cndmask_b32_e64 v100, v203, v156, s8                     // 000000003FF4: D5010064 002339CB
	v_cndmask_b32_e64 v203, v156, v203, s8                     // 000000003FFC: D50100CB 0023979C
	v_cvt_f16_f32_e32 v123.l, v123                             // 000000004004: 7EF6157B
	v_cvt_f16_f32_e32 v122.l, v122                             // 000000004008: 7EF4157A
	v_cvt_f16_f32_e32 v120.l, v120                             // 00000000400C: 7EF01578
	v_cvt_f16_f32_e32 v121.l, v121                             // 000000004010: 7EF21579
	v_cvt_f16_f32_e32 v109.l, v109                             // 000000004014: 7EDA156D
	v_cvt_f16_f32_e32 v99.l, v202                              // 000000004018: 7EC615CA
	v_cvt_f16_f32_e32 v108.l, v108                             // 00000000401C: 7ED8156C
	v_cvt_f16_f32_e32 v98.l, v201                              // 000000004020: 7EC415C9
	v_cvt_f16_f32_e32 v106.l, v106                             // 000000004024: 7ED4156A
	v_cvt_f16_f32_e32 v97.l, v200                              // 000000004028: 7EC215C8
	v_cvt_f16_f32_e32 v105.l, v105                             // 00000000402C: 7ED21569
	v_cvt_f16_f32_e32 v96.l, v198                              // 000000004030: 7EC015C6
	v_cvt_f16_f32_e32 v103.l, v103                             // 000000004034: 7ECE1567
	v_cvt_f16_f32_e32 v23.l, v196                              // 000000004038: 7E2E15C4
	v_cvt_f16_f32_e32 v100.l, v100                             // 00000000403C: 7EC81564
	v_cvt_f16_f32_e32 v22.l, v203                              // 000000004040: 7E2C15CB
	v_bfe_u32 v203, v123, 0, 16                                // 000000004044: D61000CB 0241017B
	v_bfe_u32 v202, v122, 0, 16                                // 00000000404C: D61000CA 0241017A
	v_bfe_u32 v201, v120, 0, 16                                // 000000004054: D61000C9 02410178
	v_bfe_u32 v200, v121, 0, 16                                // 00000000405C: D61000C8 02410179
	v_bfe_u32 v198, v109, 0, 16                                // 000000004064: D61000C6 0241016D
	v_bfe_u32 v196, v99, 0, 16                                 // 00000000406C: D61000C4 02410163
	v_bfe_u32 v123, v108, 0, 16                                // 000000004074: D610007B 0241016C
	v_bfe_u32 v122, v98, 0, 16                                 // 00000000407C: D610007A 02410162
	v_bfe_u32 v121, v106, 0, 16                                // 000000004084: D6100079 0241016A
	v_bfe_u32 v120, v97, 0, 16                                 // 00000000408C: D6100078 02410161
	v_bfe_u32 v109, v105, 0, 16                                // 000000004094: D610006D 02410169
	v_bfe_u32 v108, v96, 0, 16                                 // 00000000409C: D610006C 02410160
	v_bfe_u32 v106, v103, 0, 16                                // 0000000040A4: D610006A 02410167
	v_bfe_u32 v105, v23, 0, 16                                 // 0000000040AC: D6100069 02410117
	v_bfe_u32 v103, v100, 0, 16                                // 0000000040B4: D6100067 02410164
	v_bfe_u32 v100, v22, 0, 16                                 // 0000000040BC: D6100064 02410116
	ds_load_b128 v[188:191], v204 offset:8736                  // 0000000040C4: DBFC2220 BC0000CC
	v_lshl_add_u32 v205, v202, 16, v203                        // 0000000040CC: D64600CD 072D21CA
	v_lshl_add_u32 v206, v200, 16, v201                        // 0000000040D4: D64600CE 072521C8
	v_lshl_add_u32 v207, v196, 16, v198                        // 0000000040DC: D64600CF 071921C4
	ds_load_b128 v[192:195], v204 offset:8752                  // 0000000040E4: DBFC2230 C00000CC
	v_lshl_add_u32 v208, v122, 16, v123                        // 0000000040EC: D64600D0 05ED217A
	v_lshl_add_u32 v209, v120, 16, v121                        // 0000000040F4: D64600D1 05E52178
	v_lshl_add_u32 v210, v108, 16, v109                        // 0000000040FC: D64600D2 05B5216C
	ds_load_b128 v[213:216], v204 offset:10016                 // 000000004104: DBFC2720 D50000CC
	v_lshl_add_u32 v211, v105, 16, v106                        // 00000000410C: D64600D3 05A92169
	v_lshl_add_u32 v212, v100, 16, v103                        // 000000004114: D64600D4 059D2164
	ds_load_b128 v[217:220], v204 offset:10032                 // 00000000411C: DBFC2730 D90000CC
	s_waitcnt lgkmcnt(2)                                       // 000000004124: BF89FC27
	s_nop 3                                                    // 000000004128: BF800003
	v_wmma_f32_16x16x16_f16 v[72:79], v[188:195], v[205:212], v[72:79]// 00000000412C: CC404048 1D239BBC
	ds_load_b128 v[188:191], v204 offset:11296                 // 000000004134: DBFC2C20 BC0000CC
	v_add_f32_e32 v203, v197, v199                             // 00000000413C: 07978FC5
	ds_load_b128 v[192:195], v204 offset:11312                 // 000000004140: DBFC2C30 C00000CC
	s_waitcnt lgkmcnt(2)                                       // 000000004148: BF89FC27
	v_wmma_f32_16x16x16_f16 v[80:87], v[213:220], v[205:212], v[80:87]// 00000000414C: CC404050 1D439BD5
	s_delay_alu instid0(VALU_DEP_2)                            // 000000004154: BF870002
	v_add_f32_e32 v9, v9, v203                                 // 000000004158: 06139709
	ds_load_b128 v[196:199], v204 offset:12576                 // 00000000415C: DBFC3120 C40000CC
	ds_load_b128 v[200:203], v204 offset:12592                 // 000000004164: DBFC3130 C80000CC
	s_waitcnt lgkmcnt(2)                                       // 00000000416C: BF89FC27
	v_wmma_f32_16x16x16_f16 v[88:95], v[188:195], v[205:212], v[88:95]// 000000004170: CC404058 1D639BBC
	ds_load_b128 v[188:191], v204 offset:13856                 // 000000004178: DBFC3620 BC0000CC
	ds_load_b128 v[192:195], v204 offset:13872                 // 000000004180: DBFC3630 C00000CC
	s_waitcnt lgkmcnt(2)                                       // 000000004188: BF89FC27
	v_wmma_f32_16x16x16_f16 v[132:139], v[196:203], v[205:212], v[132:139]// 00000000418C: CC404084 1E139BC4
	ds_load_b128 v[196:199], v204 offset:15136                 // 000000004194: DBFC3B20 C40000CC
	ds_load_b128 v[200:203], v204 offset:15152                 // 00000000419C: DBFC3B30 C80000CC
	s_waitcnt lgkmcnt(2)                                       // 0000000041A4: BF89FC27
	v_wmma_f32_16x16x16_f16 v[140:147], v[188:195], v[205:212], v[140:147]// 0000000041A8: CC40408C 1E339BBC
	ds_load_b128 v[188:191], v204 offset:16416                 // 0000000041B0: DBFC4020 BC0000CC
	ds_load_b128 v[192:195], v204 offset:16432                 // 0000000041B8: DBFC4030 C00000CC
	s_waitcnt lgkmcnt(2)                                       // 0000000041C0: BF89FC27
	v_wmma_f32_16x16x16_f16 v[148:155], v[196:203], v[205:212], v[148:155]// 0000000041C4: CC404094 1E539BC4
	ds_load_b128 v[196:199], v204 offset:17696                 // 0000000041CC: DBFC4520 C40000CC
	ds_load_b128 v[200:203], v204 offset:17712                 // 0000000041D4: DBFC4530 C80000CC
	s_waitcnt lgkmcnt(2)                                       // 0000000041DC: BF89FC27
	v_wmma_f32_16x16x16_f16 v[168:175], v[188:195], v[205:212], v[168:175]// 0000000041E0: CC4040A8 1EA39BBC
	s_waitcnt lgkmcnt(0)                                       // 0000000041E8: BF89FC07
	v_wmma_f32_16x16x16_f16 v[176:183], v[196:203], v[205:212], v[176:183]// 0000000041EC: CC4040B0 1EC39BC4
	s_barrier                                                  // 0000000041F4: BFBD0000
	v_mov_b32_e32 v164, v187                                   // 0000000041F8: 7F4803BB
	s_branch 64209                                             // 0000000041FC: BFA0FAD1 <g_ink_attention_flash2_far+0x1d44>
	s_cmp_lg_i32 s51, 0                                        // 000000004200: BF018033
	s_delay_alu instid0(SALU_CYCLE_1)                          // 000000004204: BF870009
	s_cbranch_scc0 223                                         // 000000004208: BFA100DF <g_ink_attention_flash2_far+0x3588>
	ds_swizzle_b32 v205, v9 offset:swizzle(SWAP,16)            // 00000000420C: D8D4401F CD000009
	.long 0xd4420000                                           // 000000004214: D4420000
	v_cndmask_b32_e32 v0, v117, v128, vcc_lo                   // 000000004218: 02010175
	v_mul_f32_e32 v204, 0x3f317218, v164                       // 00000000421C: 119948FF 3F317218
	s_waitcnt lgkmcnt(0)                                       // 000000004224: BF89FC07
	v_add_f32_e32 v203, v9, v205                               // 000000004228: 07979B09
	s_delay_alu instid0(VALU_DEP_3)                            // 00000000422C: BF870003
	s_and_saveexec_b64 s[0:1], s[0:1]                          // 000000004230: BE802100
	s_cbranch_scc0 27                                          // 000000004234: BFA1001B <g_ink_attention_flash2_far+0x32a4>
	v_mad_u32_u24 v205, v112, 24, v115                         // 000000004238: D60B00CD 05CDFF70 00000018
	s_mul_i32 s61, s3, 12                                      // 000000004244: 963D8C03
	s_add_u32 s4, s20, s61                                     // 000000004248: 80043D14
	s_addc_u32 s5, s21, 0                                      // 00000000424C: 82058015
	s_add_u32 s6, s22, s61                                     // 000000004250: 80063D16
	s_delay_alu instid0(VALU_DEP_1)                            // 000000004254: BF870001
	v_lshlrev_b32_e32 v205, 2, v205                            // 000000004258: 319B9A82
	s_addc_u32 s7, s23, 0                                      // 00000000425C: 82078017
	v_mad_u32_u24 v202, s3, 3, v115                            // 000000004260: D60B00CA 05CDFE03 00000003
	s_mov_b64 s[8:9], exec                                     // 00000000426C: BE88017E
	global_store_b32 v205, v204, s[4:5]                        // 000000004270: DC6A0000 0004CCCD
	.long 0xd4420004                                           // 000000004278: D4420004
	v_cndmask_b32_e32 v0, v202, v128, vcc_lo                   // 00000000427C: 020101CA
	s_delay_alu instid0(VALU_DEP_1)                            // 000000004280: BF870001
	s_and_b64 s[4:5], s[4:5], s[8:9]                           // 000000004284: 8B840804
	global_store_b32 v205, v203, s[6:7]                        // 000000004288: DC6A0000 0006CBCD
	s_cbranch_scc0 4                                           // 000000004290: BFA10004 <g_ink_attention_flash2_far+0x32a4>
	v_mov_b32_e32 v205, s52                                    // 000000004294: 7F9A0234
	v_lshlrev_b32_e32 v204, 2, v112                            // 000000004298: 3198E082
	global_store_b32 v204, v205, s[14:15]                      // 00000000429C: DC6A0000 000ECDCC
	s_mov_b64 exec, s[0:1]                                     // 0000000042A4: BEFE0100
	v_and_b32_e32 v205, 31, v0                                 // 0000000042A8: 379A009F
	v_lshlrev_b32_e32 v204, 9, v115                            // 0000000042AC: 3198E689
	.long 0xd72c00cb                                           // 0000000042B0: D72C00CB
	v_cndmask_b32_e32 v0, v114, v255, vcc_lo                   // 0000000042B4: 0201FF72
	.long 0x00003000                                           // 0000000042B8: 00003000
	s_mov_b32 s61, 0x600                                       // 0000000042BC: BEBD00FF 00000600
	s_mul_i32 s61, s3, s61                                     // 0000000042C4: 963D3D03
	s_delay_alu instid0(VALU_DEP_3)                            // 0000000042C8: BF870003
	v_and_b32_e32 v202, 15, v205                               // 0000000042CC: 37959A8F
	v_lshrrev_b32_e32 v205, 4, v205                            // 0000000042D0: 339B9A84
	s_delay_alu instid0(VALU_DEP_3) | instid1(VALU_DEP_4)      // 0000000042D4: BF870203
	v_add_nc_u32_e32 v204, v204, v203                          // 0000000042D8: 4B9997CC
	s_add_u32 s0, s18, s61                                     // 0000000042DC: 80003D12
	s_addc_u32 s1, s19, 0                                      // 0000000042E0: 82018013
	s_delay_alu instid0(VALU_DEP_3)                            // 0000000042E4: BF870003
	v_mul_u32_u24_e32 v203, 0x3000, v202                       // 0000000042E8: 179794FF 00003000
	s_add_u32 s60, s61, 64                                     // 0000000042F0: 803CC03D
	s_add_u32 s2, s18, s60                                     // 0000000042F4: 80023C12
	s_addc_u32 s3, s19, 0                                      // 0000000042F8: 82038013
	s_mov_b32 s60, 0x80                                        // 0000000042FC: BEBC00FF 00000080
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_2)      // 000000004304: BF870101
	v_add_nc_u32_e32 v204, v204, v203                          // 000000004308: 4B9997CC
	s_add_u32 s60, s61, s60                                    // 00000000430C: 803C3C3D
	s_add_u32 s4, s18, s60                                     // 000000004310: 80043C12
	s_addc_u32 s5, s19, 0                                      // 000000004314: 82058013
	s_mov_b32 s60, 0xc0                                        // 000000004318: BEBC00FF 000000C0
	s_delay_alu instid0(VALU_DEP_1) | instid1(VALU_DEP_4)      // 000000004320: BF870201
	v_lshl_add_u32 v205, v205, 2, v204                         // 000000004324: D64600CD 073105CD
	s_add_u32 s60, s61, s60                                    // 00000000432C: 803C3C3D
	s_add_u32 s6, s18, s60                                     // 000000004330: 80063C12
	s_addc_u32 s7, s19, 0                                      // 000000004334: 82078013
	s_mov_b32 s60, 0x100                                       // 000000004338: BEBC00FF 00000100
	global_store_b32 v205, v72, s[0:1]                         // 000000004340: DC6A0000 000048CD
	s_add_u32 s60, s61, s60                                    // 000000004348: 803C3C3D
	s_add_u32 s8, s18, s60                                     // 00000000434C: 80083C12
	s_addc_u32 s9, s19, 0                                      // 000000004350: 82098013
	s_mov_b32 s60, 0x140                                       // 000000004354: BEBC00FF 00000140
	s_add_u32 s60, s61, s60                                    // 00000000435C: 803C3C3D
	s_add_u32 s10, s18, s60                                    // 000000004360: 800A3C12
	s_addc_u32 s11, s19, 0                                     // 000000004364: 820B8013
	s_mov_b32 s60, 0x180                                       // 000000004368: BEBC00FF 00000180
	s_add_u32 s60, s61, s60                                    // 000000004370: 803C3C3D
	s_add_u32 s12, s18, s60                                    // 000000004374: 800C3C12
	s_addc_u32 s13, s19, 0                                     // 000000004378: 820D8013
	s_mov_b32 s60, 0x1c0                                       // 00000000437C: BEBC00FF 000001C0
	s_add_u32 s61, s61, s60                                    // 000000004384: 803D3C3D
	s_add_u32 s14, s18, s61                                    // 000000004388: 800E3D12
	s_addc_u32 s15, s19, 0                                     // 00000000438C: 820F8013
	global_store_b32 v205, v73, s[0:1] offset:8                // 000000004390: DC6A0008 000049CD
	global_store_b32 v205, v74, s[0:1] offset:16               // 000000004398: DC6A0010 00004ACD
	global_store_b32 v205, v75, s[0:1] offset:24               // 0000000043A0: DC6A0018 00004BCD
	global_store_b32 v205, v76, s[0:1] offset:32               // 0000000043A8: DC6A0020 00004CCD
	global_store_b32 v205, v77, s[0:1] offset:40               // 0000000043B0: DC6A0028 00004DCD
	global_store_b32 v205, v78, s[0:1] offset:48               // 0000000043B8: DC6A0030 00004ECD
	global_store_b32 v205, v79, s[0:1] offset:56               // 0000000043C0: DC6A0038 00004FCD
	global_store_b32 v205, v80, s[2:3]                         // 0000000043C8: DC6A0000 000250CD
	global_store_b32 v205, v81, s[2:3] offset:8                // 0000000043D0: DC6A0008 000251CD
	global_store_b32 v205, v82, s[2:3] offset:16               // 0000000043D8: DC6A0010 000252CD
	global_store_b32 v205, v83, s[2:3] offset:24               // 0000000043E0: DC6A0018 000253CD
	global_store_b32 v205, v84, s[2:3] offset:32               // 0000000043E8: DC6A0020 000254CD
	global_store_b32 v205, v85, s[2:3] offset:40               // 0000000043F0: DC6A0028 000255CD
	global_store_b32 v205, v86, s[2:3] offset:48               // 0000000043F8: DC6A0030 000256CD
	global_store_b32 v205, v87, s[2:3] offset:56               // 000000004400: DC6A0038 000257CD
	global_store_b32 v205, v88, s[4:5]                         // 000000004408: DC6A0000 000458CD
	global_store_b32 v205, v89, s[4:5] offset:8                // 000000004410: DC6A0008 000459CD
	global_store_b32 v205, v90, s[4:5] offset:16               // 000000004418: DC6A0010 00045ACD
	global_store_b32 v205, v91, s[4:5] offset:24               // 000000004420: DC6A0018 00045BCD
	global_store_b32 v205, v92, s[4:5] offset:32               // 000000004428: DC6A0020 00045CCD
	global_store_b32 v205, v93, s[4:5] offset:40               // 000000004430: DC6A0028 00045DCD
	global_store_b32 v205, v94, s[4:5] offset:48               // 000000004438: DC6A0030 00045ECD
	global_store_b32 v205, v95, s[4:5] offset:56               // 000000004440: DC6A0038 00045FCD
	global_store_b32 v205, v132, s[6:7]                        // 000000004448: DC6A0000 000684CD
	global_store_b32 v205, v133, s[6:7] offset:8               // 000000004450: DC6A0008 000685CD
	global_store_b32 v205, v134, s[6:7] offset:16              // 000000004458: DC6A0010 000686CD
	global_store_b32 v205, v135, s[6:7] offset:24              // 000000004460: DC6A0018 000687CD
	global_store_b32 v205, v136, s[6:7] offset:32              // 000000004468: DC6A0020 000688CD
	global_store_b32 v205, v137, s[6:7] offset:40              // 000000004470: DC6A0028 000689CD
	global_store_b32 v205, v138, s[6:7] offset:48              // 000000004478: DC6A0030 00068ACD
	global_store_b32 v205, v139, s[6:7] offset:56              // 000000004480: DC6A0038 00068BCD
	global_store_b32 v205, v140, s[8:9]                        // 000000004488: DC6A0000 00088CCD
	global_store_b32 v205, v141, s[8:9] offset:8               // 000000004490: DC6A0008 00088DCD
	global_store_b32 v205, v142, s[8:9] offset:16              // 000000004498: DC6A0010 00088ECD
	global_store_b32 v205, v143, s[8:9] offset:24              // 0000000044A0: DC6A0018 00088FCD
	global_store_b32 v205, v144, s[8:9] offset:32              // 0000000044A8: DC6A0020 000890CD
	global_store_b32 v205, v145, s[8:9] offset:40              // 0000000044B0: DC6A0028 000891CD
	global_store_b32 v205, v146, s[8:9] offset:48              // 0000000044B8: DC6A0030 000892CD
	global_store_b32 v205, v147, s[8:9] offset:56              // 0000000044C0: DC6A0038 000893CD
	global_store_b32 v205, v148, s[10:11]                      // 0000000044C8: DC6A0000 000A94CD
	global_store_b32 v205, v149, s[10:11] offset:8             // 0000000044D0: DC6A0008 000A95CD
	global_store_b32 v205, v150, s[10:11] offset:16            // 0000000044D8: DC6A0010 000A96CD
	global_store_b32 v205, v151, s[10:11] offset:24            // 0000000044E0: DC6A0018 000A97CD
	global_store_b32 v205, v152, s[10:11] offset:32            // 0000000044E8: DC6A0020 000A98CD
	global_store_b32 v205, v153, s[10:11] offset:40            // 0000000044F0: DC6A0028 000A99CD
	global_store_b32 v205, v154, s[10:11] offset:48            // 0000000044F8: DC6A0030 000A9ACD
	global_store_b32 v205, v155, s[10:11] offset:56            // 000000004500: DC6A0038 000A9BCD
	global_store_b32 v205, v168, s[12:13]                      // 000000004508: DC6A0000 000CA8CD
	global_store_b32 v205, v169, s[12:13] offset:8             // 000000004510: DC6A0008 000CA9CD
	global_store_b32 v205, v170, s[12:13] offset:16            // 000000004518: DC6A0010 000CAACD
	global_store_b32 v205, v171, s[12:13] offset:24            // 000000004520: DC6A0018 000CABCD
	global_store_b32 v205, v172, s[12:13] offset:32            // 000000004528: DC6A0020 000CACCD
	global_store_b32 v205, v173, s[12:13] offset:40            // 000000004530: DC6A0028 000CADCD
	global_store_b32 v205, v174, s[12:13] offset:48            // 000000004538: DC6A0030 000CAECD
	global_store_b32 v205, v175, s[12:13] offset:56            // 000000004540: DC6A0038 000CAFCD
	global_store_b32 v205, v176, s[14:15]                      // 000000004548: DC6A0000 000EB0CD
	global_store_b32 v205, v177, s[14:15] offset:8             // 000000004550: DC6A0008 000EB1CD
	global_store_b32 v205, v178, s[14:15] offset:16            // 000000004558: DC6A0010 000EB2CD
	global_store_b32 v205, v179, s[14:15] offset:24            // 000000004560: DC6A0018 000EB3CD
	global_store_b32 v205, v180, s[14:15] offset:32            // 000000004568: DC6A0020 000EB4CD
	global_store_b32 v205, v181, s[14:15] offset:40            // 000000004570: DC6A0028 000EB5CD
	global_store_b32 v205, v182, s[14:15] offset:48            // 000000004578: DC6A0030 000EB6CD
	global_store_b32 v205, v183, s[14:15] offset:56            // 000000004580: DC6A0038 000EB7CD
	s_waitcnt_vscnt null, 0x0                                  // 000000004588: BC7C0000
	s_endpgm                                                   // 00000000458C: BFB00000
