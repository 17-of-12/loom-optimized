
work/nt/g_ink_moe_dn_nvfp4_w1_k1152_r4.hsaco:	file format elf64-amdgpu

Disassembly of section .text:

0000000000001000 <g_ink_moe_dn_nvfp4_w1_k1152_r4>:
	s_load_b256 s[8:15], s[0:1], 0x8                           // 000000001000: F4006200 F8000008
	s_load_b32 s2, s[0:1], 0x4                                 // 000000001008: F4000080 F8000004
	v_add_nc_u32_e32 v1, 32, v0                                // 000000001010: 4A0200A0
	s_and_b32 s0, ttmp7, 0xffff                                // 000000001014: 8B00FF73 0000FFFF
	s_lshl_b32 s1, ttmp9, 2                                    // 00000000101C: 84018275
	v_lshrrev_b32_e32 v2, 1, v0                                // 000000001020: 32040081
	v_and_b32_e32 v3, 1, v0                                    // 000000001024: 36060081
	s_mov_b32 s3, 0x480                                        // 000000001028: BE8300FF 00000480
	s_wait_kmcnt 0x0                                           // 000000001030: BFC70000
	s_load_b32 s4, s[8:9], s1 offset:0x0                       // 000000001034: F4000104 02000000
	v_mov_b32_e32 v4, s2                                       // 00000000103C: 7E080202
	s_mul_i32 s1, ttmp9, s3                                    // 000000001040: 96010375
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_1) | instid1(VALU_DEP_4)// 000000001044: BF870224
	v_lshrrev_b32_e32 v5, 1, v1                                // 000000001048: 320A0281
	v_and_b32_e32 v6, 1, v1                                    // 00000000104C: 360C0281
	v_lshl_add_u32 v3, v2, 1, v3                               // 000000001050: D6460003 040D0302
	s_delay_alu instid0(VALU_DEP_4)                            // 000000001058: BF870004
	v_mad_u32_u24 v2, v4, 0x90, v2                             // 00000000105C: D60B0002 0409FF04 00000090
	s_mov_b32 s3, 0x120                                        // 000000001068: BE8300FF 00000120
	s_wait_kmcnt 0x0                                           // 000000001070: BFC70000
	s_max_i32 s4, s4, 0                                        // 000000001074: 8A048004
	s_delay_alu instid0(VALU_DEP_3) | instid1(VALU_DEP_4)      // 000000001078: BF870203
	v_lshl_add_u32 v6, v5, 1, v6                               // 00000000107C: D6460006 04190305
	v_mad_u32_u24 v4, v4, 0x90, v5                             // 000000001084: D60B0004 0415FF04 00000090
	s_min_i32 s4, s4, 0x7f                                     // 000000001090: 8904FF04 0000007F
	s_add_co_u32 s6, s10, s1                                   // 000000001098: 8006010A
	s_wait_alu 0xfffe                                          // 00000000109C: BF88FFFE
	s_mul_i32 s3, ttmp9, s3                                    // 0000000010A0: 96030375
	s_add_co_ci_u32 s7, s11, 0                                 // 0000000010A4: 8207800B
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_3)// 0000000010A8: BF870194
	v_lshlrev_b32_e32 v3, 4, v3                                // 0000000010AC: 30060684
	v_lshlrev_b32_e32 v5, 4, v6                                // 0000000010B0: 300A0C84
	s_wait_alu 0xfffe                                          // 0000000010B4: BF88FFFE
	s_add_co_u32 s8, s10, s3                                   // 0000000010B8: 8008030A
	v_lshlrev_b32_e32 v2, 3, v2                                // 0000000010BC: 30040483
	s_add_co_ci_u32 s9, s11, 0                                 // 0000000010C0: 8209800B
	s_delay_alu instid0(VALU_DEP_4)                            // 0000000010C4: BF870004
	v_lshlrev_b32_e32 v4, 3, v4                                // 0000000010C8: 30080883
	s_add_co_u32 s16, s10, s1                                  // 0000000010CC: 8010010A
	s_add_co_ci_u32 s17, s11, 0                                // 0000000010D0: 8211800B
	s_add_co_u32 s18, s10, s3                                  // 0000000010D4: 8012030A
	s_add_co_ci_u32 s19, s11, 0                                // 0000000010D8: 8213800B
	global_load_b128 v[8:11], v3, s[6:7]                       // 0000000010DC: EE05C006 00000008 00000003
	global_load_b128 v[12:15], v5, s[16:17]                    // 0000000010E8: EE05C010 0000000C 00000005
	global_load_b32 v2, v2, s[8:9]                             // 0000000010F4: EE050008 00000002 00000002
	global_load_b32 v3, v4, s[18:19]                           // 000000001100: EE050012 00000003 00000004
	.long 0xd4490006                                           // 00000000110C: D4490006
	v_cndmask_b32_e32 v0, v0, v136, vcc_lo                     // 000000001110: 02011100
	v_mov_b32_e32 v4, 0                                        // 000000001114: 7E080280
	v_mov_b32_e32 v5, 0xf0f0f0f                                // 000000001118: 7E0A02FF 0F0F0F0F
	v_mov_b32_e32 v6, 0x3020100                                // 000000001120: 7E0C02FF 03020100
	v_mov_b32_e32 v7, 0xc080604                                // 000000001128: 7E0E02FF 0C080604
	v_mov_b32_e32 v16, 0xfdfeff00                              // 000000001130: 7E2002FF FDFEFF00
	v_mov_b32_e32 v17, 0xf4f8fafc                              // 000000001138: 7E2202FF F4F8FAFC
	s_mov_b32 s1, 0                                            // 000000001140: BE810080
	s_mov_b32 s3, 4                                            // 000000001144: BE830084
	s_mov_b32 s5, 0x7f                                         // 000000001148: BE8500FF 0000007F
	s_and_saveexec_b64 s[8:9], s[6:7]                          // 000000001150: BE882106
	s_cbranch_scc0 471                                         // 000000001154: BFA101D7 <g_ink_moe_dn_nvfp4_w1_k1152_r4+0x8b4>
	v_add_nc_u32_e32 v18, 64, v0                               // 000000001158: 4A2400C0
	v_mov_b32_e32 v19, s2                                      // 00000000115C: 7E260202
	s_mov_b32 s2, 0x480                                        // 000000001160: BE8200FF 00000480
	s_wait_alu 0xfffe                                          // 000000001168: BF88FFFE
	s_mul_i32 s2, ttmp9, s2                                    // 00000000116C: 96020275
	s_wait_alu 0xfffe                                          // 000000001170: BF88FFFE
	s_add_co_u32 s16, s10, s2                                  // 000000001174: 8010020A
	s_delay_alu instid0(VALU_DEP_2)                            // 000000001178: BF870002
	v_lshrrev_b32_e32 v20, 1, v18                              // 00000000117C: 32282481
	v_and_b32_e32 v18, 1, v18                                  // 000000001180: 36242481
	s_mov_b32 s2, 0x120                                        // 000000001184: BE8200FF 00000120
	s_wait_alu 0xfffe                                          // 00000000118C: BF88FFFE
	s_mul_i32 s2, ttmp9, s2                                    // 000000001190: 96020275
	s_add_co_ci_u32 s17, s11, 0                                // 000000001194: 8211800B
	s_delay_alu instid0(VALU_DEP_2) | instid1(VALU_DEP_3)      // 000000001198: BF870182
	v_mad_u32_u24 v19, v19, 0x90, v20                          // 00000000119C: D60B0013 0451FF13 00000090
	s_delay_alu instid0(VALU_DEP_2) | instskip(SKIP_3) | instid1(VALU_DEP_2)// 0000000011A8: BF870142
	v_lshl_add_u32 v18, v20, 1, v18                            // 0000000011AC: D6460012 04490314
	s_wait_alu 0xfffe                                          // 0000000011B4: BF88FFFE
	s_add_co_u32 s10, s10, s2                                  // 0000000011B8: 800A020A
	s_add_co_ci_u32 s11, s11, 0                                // 0000000011BC: 820B800B
	v_lshlrev_b32_e32 v19, 3, v19                              // 0000000011C0: 30262683
	s_delay_alu instid0(VALU_DEP_2)                            // 0000000011C4: BF870002
	v_lshlrev_b32_e32 v18, 4, v18                              // 0000000011C8: 30242484
	global_load_b32 v19, v19, s[10:11]                         // 0000000011CC: EE05000A 00000013 00000013
	global_load_b128 v[20:23], v18, s[16:17]                   // 0000000011D8: EE05C010 00000014 00000012
	s_branch 432                                               // 0000000011E4: BFA001B0 <g_ink_moe_dn_nvfp4_w1_k1152_r4+0x8a8>
	s_mov_b64 exec, s[8:9]                                     // 0000000011E8: BEFE0108
	s_wait_loadcnt 0x1                                         // 0000000011EC: BFC00001
	v_cndmask_b32_e64 v19, 0, v19, s6                          // 0000000011F0: D5010013 001A2680
	s_wait_loadcnt 0x0                                         // 0000000011F8: BFC00000
	v_cndmask_b32_e64 v18, 0, v20, s6                          // 0000000011FC: D5010012 001A2880
	v_cndmask_b32_e64 v20, 0, v21, s6                          // 000000001204: D5010014 001A2A80
	v_cndmask_b32_e64 v21, 0, v22, s6                          // 00000000120C: D5010015 001A2C80
	v_cndmask_b32_e64 v22, 0, v23, s6                          // 000000001214: D5010016 001A2E80
	s_nop 3                                                    // 00000000121C: BF800003
	v_mov_b32_e32 v23, v22                                     // 000000001220: 7E2E0316
	v_mov_b32_e32 v22, v21                                     // 000000001224: 7E2C0315
	v_mov_b32_e32 v21, v20                                     // 000000001228: 7E2A0314
	v_mov_b32_e32 v20, v18                                     // 00000000122C: 7E280312
	v_add_nc_u32_e32 v18, 64, v0                               // 000000001230: 4A2400C0
	v_mov_b32_e32 v24, 0x47                                    // 000000001234: 7E3002FF 00000047
	v_lshrrev_b32_e32 v25, 2, v0                               // 00000000123C: 32320082
	v_and_b32_e32 v26, 3, v0                                   // 000000001240: 36340083
	v_lshrrev_b32_e32 v27, 2, v1                               // 000000001244: 32360282
	v_and_b32_e32 v1, 3, v1                                    // 000000001248: 36020283
	v_min_i32_e32 v18, v18, v24                                // 00000000124C: 22243112
	s_delay_alu instid0(VALU_DEP_1)                            // 000000001250: BF870001
	v_lshrrev_b32_e32 v24, 2, v18                              // 000000001254: 32302482
	v_and_b32_e32 v18, 3, v18                                  // 000000001258: 36242483
	s_wait_loadcnt 0x0                                         // 00000000125C: BFC00000
	s_wait_kmcnt 0x0                                           // 000000001260: BFC70000
	s_wait_alu 0xfffe                                          // 000000001264: BF88FFFE
	s_cmp_lt_i32 s1, s3                                        // 000000001268: BF040301
	s_delay_alu instid0(SALU_CYCLE_1)                          // 00000000126C: BF870009
	s_cbranch_scc0 395                                         // 000000001270: BFA1018B <g_ink_moe_dn_nvfp4_w1_k1152_r4+0x8a0>
	v_lshlrev_b32_e32 v28, 1, v26                              // 000000001274: 30383481
	v_lshlrev_b32_e32 v29, 1, v1                               // 000000001278: 303A0281
	s_mul_i32 s2, s0, 4                                        // 00000000127C: 96028400
	s_mov_b32 s6, 0xa20                                        // 000000001280: BE8600FF 00000A20
	s_mov_b32 s7, 0x16c800                                     // 000000001288: BE8700FF 0016C800
	s_delay_alu instid0(VALU_DEP_2)                            // 000000001290: BF870002
	v_mad_u32_u24 v28, v25, 9, v28                             // 000000001294: D60B001C 0471FF19 00000009
	s_wait_alu 0xfffe                                          // 0000000012A0: BF88FFFE
	s_add_co_u32 s2, s2, s1                                    // 0000000012A4: 80020102
	s_mul_i32 s6, s0, s6                                       // 0000000012A8: 96060600
	s_mul_i32 s7, s4, s7                                       // 0000000012AC: 96070704
	s_mov_b32 s8, 0x288                                        // 0000000012B0: BE8800FF 00000288
	s_wait_alu 0xfffe                                          // 0000000012B8: BF88FFFE
	s_add_co_u32 s6, s6, s7                                    // 0000000012BC: 80060706
	s_mul_i32 s7, s1, s8                                       // 0000000012C0: 96070801
	s_wait_alu 0xfffe                                          // 0000000012C4: BF88FFFE
	s_add_co_u32 s6, s6, s7                                    // 0000000012C8: 80060706
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_3)// 0000000012CC: BF870191
	v_lshlrev_b32_e32 v28, 2, v28                              // 0000000012D0: 30383882
	v_mad_u32_u24 v29, v27, 9, v29                             // 0000000012D4: D60B001D 0475FF1B 00000009
	v_lshlrev_b32_e32 v30, 1, v18                              // 0000000012E0: 303C2481
	s_wait_alu 0xfffe                                          // 0000000012E4: BF88FFFE
	s_add_co_u32 s8, s12, s6                                   // 0000000012E8: 8008060C
	s_add_co_ci_u32 s9, s13, 0                                 // 0000000012EC: 8209800D
	s_add_co_u32 s10, s12, s6                                  // 0000000012F0: 800A060C
	s_add_co_ci_u32 s11, s13, 0                                // 0000000012F4: 820B800D
	s_wait_storecnt 0x0                                        // 0000000012F8: BFC10000
	global_load_b64 v[32:33], v28, s[10:11] offset:4 th:TH_LOAD_NT scope:SCOPE_DEV// 0000000012FC: EE05400A 00180020 0000041C
	v_lshlrev_b32_e32 v28, 2, v29                              // 000000001308: 30383A82
	v_mad_u32_u24 v29, v24, 9, v30                             // 00000000130C: D60B001D 0479FF18 00000009
	s_add_co_u32 s10, s12, s6                                  // 000000001318: 800A060C
	s_add_co_ci_u32 s11, s13, 0                                // 00000000131C: 820B800D
	s_add_co_u32 s16, s12, s6                                  // 000000001320: 8010060C
	s_add_co_ci_u32 s17, s13, 0                                // 000000001324: 8211800D
	global_load_b64 v[30:31], v28, s[16:17] offset:4 th:TH_LOAD_NT scope:SCOPE_DEV// 000000001328: EE054010 0018001E 0000041C
	v_lshlrev_b32_e32 v28, 2, v29                              // 000000001334: 30383A82
	s_add_co_u32 s16, s12, s6                                  // 000000001338: 8010060C
	s_add_co_ci_u32 s17, s13, 0                                // 00000000133C: 8211800D
	s_add_co_u32 s6, s12, s6                                   // 000000001340: 8006060C
	s_add_co_ci_u32 s7, s13, 0                                 // 000000001344: 8207800D
	global_load_b64 v[28:29], v28, s[6:7] offset:4 th:TH_LOAD_NT scope:SCOPE_DEV// 000000001348: EE054006 0018001C 0000041C
	v_mad_u32_u24 v34, v25, 36, v26                            // 000000001354: D60B0022 0469FF19 00000024
	v_mad_u32_u24 v35, v27, 36, v1                             // 000000001360: D60B0023 0405FF1B 00000024
	v_mad_u32_u24 v36, v24, 36, v18                            // 00000000136C: D60B0024 0449FF18 00000024
	global_load_u8 v34, v34, s[8:9] th:TH_LOAD_NT scope:SCOPE_DEV// 000000001378: EE040008 00180022 00000022
	global_load_u8 v35, v35, s[10:11] th:TH_LOAD_NT scope:SCOPE_DEV// 000000001384: EE04000A 00180023 00000023
	global_load_u8 v36, v36, s[16:17] th:TH_LOAD_NT scope:SCOPE_DEV// 000000001390: EE040010 00180024 00000024
	s_wait_loadcnt 0x5                                         // 00000000139C: BFC00005
	v_and_b32_e32 v37, v32, v5                                 // 0000000013A0: 364A0B20
	v_lshrrev_b32_e32 v32, 4, v32                              // 0000000013A4: 32404084
	v_and_b32_e32 v38, v33, v5                                 // 0000000013A8: 364C0B21
	v_lshrrev_b32_e32 v33, 4, v33                              // 0000000013AC: 32424284
	s_delay_alu instid0(VALU_DEP_4) | instskip(NEXT) | instid1(VALU_DEP_4)// 0000000013B0: BF870214
	v_and_b32_e32 v39, 0x8080808, v37                          // 0000000013B4: 364E4AFF 08080808
	v_and_b32_e32 v32, 0xf0f0f0f, v32                          // 0000000013BC: 364040FF 0F0F0F0F
	s_wait_loadcnt 0x4                                         // 0000000013C4: BFC00004
	v_and_b32_e32 v40, v30, v5                                 // 0000000013C8: 36500B1E
	v_lshrrev_b32_e32 v30, 4, v30                              // 0000000013CC: 323C3C84
	v_and_b32_e32 v33, 0xf0f0f0f, v33                          // 0000000013D0: 364242FF 0F0F0F0F
	v_and_b32_e32 v37, 0x7070707, v37                          // 0000000013D8: 364A4AFF 07070707
	v_and_b32_e32 v32, v32, v5                                 // 0000000013E0: 36400B20
	v_lshrrev_b32_e32 v39, 1, v39                              // 0000000013E4: 324E4E81
	v_and_b32_e32 v30, 0xf0f0f0f, v30                          // 0000000013E8: 363C3CFF 0F0F0F0F
	v_and_b32_e32 v41, v31, v5                                 // 0000000013F0: 36520B1F
	v_lshrrev_b32_e32 v31, 4, v31                              // 0000000013F4: 323E3E84
	v_and_b32_e32 v42, 0x8080808, v38                          // 0000000013F8: 36544CFF 08080808
	v_and_b32_e32 v43, 0x8080808, v40                          // 000000001400: 365650FF 08080808
	v_and_b32_e32 v33, v33, v5                                 // 000000001408: 36420B21
	v_or_b32_e32 v39, 0x3020100, v39                           // 00000000140C: 384E4EFF 03020100
	v_and_b32_e32 v38, 0x7070707, v38                          // 000000001414: 364C4CFF 07070707
	v_lshrrev_b32_e32 v42, 1, v42                              // 00000000141C: 32545481
	v_and_b32_e32 v31, 0xf0f0f0f, v31                          // 000000001420: 363E3EFF 0F0F0F0F
	v_and_b32_e32 v30, v30, v5                                 // 000000001428: 363C0B1E
	v_and_b32_e32 v40, 0x7070707, v40                          // 00000000142C: 365050FF 07070707
	v_perm_b32 v44, v7, v6, v37                                // 000000001434: D644002C 04960D07
	v_perm_b32 v37, v17, v16, v37                              // 00000000143C: D6440025 04962111
	v_lshrrev_b32_e32 v43, 1, v43                              // 000000001444: 32565681
	v_and_b32_e32 v45, 0x8080808, v32                          // 000000001448: 365A40FF 08080808
	v_or_b32_e32 v42, 0x3020100, v42                           // 000000001450: 385454FF 03020100
	v_and_b32_e32 v32, 0x7070707, v32                          // 000000001458: 364040FF 07070707
	v_perm_b32 v37, v37, v44, v39                              // 000000001460: D6440025 049E5925
	v_and_b32_e32 v31, v31, v5                                 // 000000001468: 363E0B1F
	v_lshrrev_b32_e32 v39, 1, v45                              // 00000000146C: 324E5A81
	v_or_b32_e32 v43, 0x3020100, v43                           // 000000001470: 385656FF 03020100
	v_and_b32_e32 v44, 0x8080808, v41                          // 000000001478: 365852FF 08080808
	v_and_b32_e32 v41, 0x7070707, v41                          // 000000001480: 365252FF 07070707
	s_wait_loadcnt 0x2                                         // 000000001488: BFC00002
	v_and_b32_e32 v45, 0x7f, v34                               // 00000000148C: 365A44FF 0000007F
	v_perm_b32 v46, v7, v6, v38                                // 000000001494: D644002E 049A0D07
	v_perm_b32 v38, v17, v16, v38                              // 00000000149C: D6440026 049A2111
	v_and_b32_e32 v47, 0x8080808, v33                          // 0000000014A4: 365E42FF 08080808
	v_perm_b32 v48, v7, v6, v40                                // 0000000014AC: D6440030 04A20D07
	v_perm_b32 v40, v17, v16, v40                              // 0000000014B4: D6440028 04A22111
	v_or_b32_e32 v39, 0x3020100, v39                           // 0000000014BC: 384E4EFF 03020100
	v_lshrrev_b32_e32 v44, 1, v44                              // 0000000014C4: 32585881
	v_perm_b32 v38, v38, v46, v42                              // 0000000014C8: D6440026 04AA5D26
	v_and_b32_e32 v33, 0x7070707, v33                          // 0000000014D0: 364242FF 07070707
	v_perm_b32 v40, v40, v48, v43                              // 0000000014D8: D6440028 04AE6128
	v_lshrrev_b32_e32 v42, 1, v47                              // 0000000014E0: 32545E81
	v_dot4_i32_iu8 v37, v37, v8, v4 neg_lo:[1,1,0]             // 0000000014E4: CC164025 7C121125
	v_or_b32_e32 v43, 0x3020100, v44                           // 0000000014EC: 385658FF 03020100
	v_and_b32_e32 v44, 0x8080808, v30                          // 0000000014F4: 36583CFF 08080808
	v_and_b32_e32 v30, 0x7070707, v30                          // 0000000014FC: 363C3CFF 07070707
	s_wait_loadcnt 0x1                                         // 000000001504: BFC00001
	v_and_b32_e32 v46, 0x7f, v35                               // 000000001508: 365C46FF 0000007F
	v_cvt_f32_u32_e32 v47, v45                                 // 000000001510: 7E5E0D2D
	v_add_nc_u32_e32 v48, 0x3b8, v45                           // 000000001514: 4A605AFF 000003B8
	v_perm_b32 v49, v7, v6, v32                                // 00000000151C: D6440031 04820D07
	v_perm_b32 v32, v17, v16, v32                              // 000000001524: D6440020 04822111
	v_perm_b32 v50, v7, v6, v41                                // 00000000152C: D6440032 04A60D07
	v_perm_b32 v41, v17, v16, v41                              // 000000001534: D6440029 04A62111
	v_dot4_i32_iu8 v37, v38, v9, v37 neg_lo:[1,1,0]            // 00000000153C: CC164025 7C961326
	v_lshrrev_b32_e32 v38, 1, v44                              // 000000001544: 324C5881
	v_perm_b32 v32, v32, v49, v39                              // 000000001548: D6440020 049E6320
	v_mul_f32_e32 v39, 0x3a800000, v47                         // 000000001550: 104E5EFF 3A800000
	v_perm_b32 v41, v41, v50, v43                              // 000000001558: D6440029 04AE6529
	v_and_b32_e32 v43, 0x8080808, v31                          // 000000001560: 36563EFF 08080808
	v_lshlrev_b32_e32 v44, 20, v48                             // 000000001568: 30586094
	v_or_b32_e32 v42, 0x3020100, v42                           // 00000000156C: 385454FF 03020100
	v_or_b32_e32 v38, 0x3020100, v38                           // 000000001574: 384C4CFF 03020100
	v_and_b32_e32 v31, 0x7070707, v31                          // 00000000157C: 363E3EFF 07070707
	v_lshrrev_b32_e32 v43, 1, v43                              // 000000001584: 32565681
	v_dot4_i32_iu8 v40, v40, v12, v4 neg_lo:[1,1,0]            // 000000001588: CC164028 7C121928
	s_wait_loadcnt 0x0                                         // 000000001590: BFC00000
	v_and_b32_e32 v47, 0x7f, v36                               // 000000001594: 365E48FF 0000007F
	.long 0xd4490006                                           // 00000000159C: D4490006
	v_cndmask_b32_e32 v0, v45, v136, vcc_lo                    // 0000000015A0: 0201112D
	v_perm_b32 v45, v7, v6, v33                                // 0000000015A4: D644002D 04860D07
	v_perm_b32 v33, v17, v16, v33                              // 0000000015AC: D6440021 04862111
	v_cvt_f32_u32_e32 v48, v46                                 // 0000000015B4: 7E600D2E
	v_add_nc_u32_e32 v49, 0x3b8, v46                           // 0000000015B8: 4A625CFF 000003B8
	v_perm_b32 v50, v7, v6, v30                                // 0000000015C0: D6440032 047A0D07
	v_perm_b32 v30, v17, v16, v30                              // 0000000015C8: D644001E 047A2111
	s_wait_alu 0xf1fe                                          // 0000000015D0: BF88F1FE
	v_cndmask_b32_e64 v39, v44, v39, s6                        // 0000000015D4: D5010027 001A4F2C
	v_perm_b32 v33, v33, v45, v42                              // 0000000015DC: D6440021 04AA5B21
	v_and_b32_e32 v42, v28, v5                                 // 0000000015E4: 36540B1C
	v_lshrrev_b32_e32 v28, 4, v28                              // 0000000015E8: 32383884
	v_and_b32_e32 v44, v29, v5                                 // 0000000015EC: 36580B1D
	v_lshrrev_b32_e32 v29, 4, v29                              // 0000000015F0: 323A3A84
	v_perm_b32 v30, v30, v50, v38                              // 0000000015F4: D644001E 049A651E
	v_dot4_i32_iu8 v32, v32, v10, v37 neg_lo:[1,1,0]           // 0000000015FC: CC164020 7C961520
	v_and_b32_e32 v28, 0xf0f0f0f, v28                          // 000000001604: 363838FF 0F0F0F0F
	v_dot4_i32_iu8 v37, v41, v13, v40 neg_lo:[1,1,0]           // 00000000160C: CC164025 7CA21B29
	v_and_b32_e32 v29, 0xf0f0f0f, v29                          // 000000001614: 363A3AFF 0F0F0F0F
	v_mul_f32_e32 v38, 0x3a800000, v48                         // 00000000161C: 104C60FF 3A800000
	v_and_b32_e32 v40, 0x7070707, v42                          // 000000001624: 365054FF 07070707
	v_and_b32_e32 v41, 0x8080808, v42                          // 00000000162C: 365254FF 08080808
	v_and_b32_e32 v28, v28, v5                                 // 000000001634: 36380B1C
	v_and_b32_e32 v29, v29, v5                                 // 000000001638: 363A0B1D
	v_lshlrev_b32_e32 v42, 20, v49                             // 00000000163C: 30546294
	v_and_b32_e32 v45, 0x7070707, v44                          // 000000001640: 365A58FF 07070707
	v_lshrrev_b32_e32 v41, 1, v41                              // 000000001648: 32525281
	v_and_b32_e32 v44, 0x8080808, v44                          // 00000000164C: 365858FF 08080808
	v_perm_b32 v48, v7, v6, v40                                // 000000001654: D6440030 04A20D07
	v_perm_b32 v40, v17, v16, v40                              // 00000000165C: D6440028 04A22111
	v_perm_b32 v49, v7, v6, v45                                // 000000001664: D6440031 04B60D07
	v_or_b32_e32 v41, 0x3020100, v41                           // 00000000166C: 385252FF 03020100
	v_lshrrev_b32_e32 v44, 1, v44                              // 000000001674: 32585881
	v_perm_b32 v45, v17, v16, v45                              // 000000001678: D644002D 04B62111
	v_and_b32_e32 v50, 0x8080808, v28                          // 000000001680: 366438FF 08080808
	v_and_b32_e32 v28, 0x7070707, v28                          // 000000001688: 363838FF 07070707
	v_perm_b32 v40, v40, v48, v41                              // 000000001690: D6440028 04A66128
	v_or_b32_e32 v41, 0x3020100, v44                           // 000000001698: 385258FF 03020100
	v_or_b32_e32 v43, 0x3020100, v43                           // 0000000016A0: 385656FF 03020100
	v_lshrrev_b32_e32 v44, 1, v50                              // 0000000016A8: 32586481
	.long 0xd4420006                                           // 0000000016AC: D4420006
	v_cndmask_b32_e32 v0, v34, v5, vcc_lo                      // 0000000016B0: 02000B22
	.long 0xd4490008                                           // 0000000016B4: D4490008
	v_cndmask_b32_e32 v0, v46, v136, vcc_lo                    // 0000000016B8: 0201112E
	v_perm_b32 v34, v45, v49, v41                              // 0000000016BC: D6440022 04A6632D
	v_and_b32_e32 v41, 0x8080808, v29                          // 0000000016C4: 36523AFF 08080808
	v_or_b32_e32 v44, 0x3020100, v44                           // 0000000016CC: 385858FF 03020100
	v_and_b32_e32 v29, 0x7070707, v29                          // 0000000016D4: 363A3AFF 07070707
	v_perm_b32 v45, v7, v6, v31                                // 0000000016DC: D644002D 047E0D07
	v_perm_b32 v31, v17, v16, v31                              // 0000000016E4: D644001F 047E2111
	v_lshrrev_b32_e32 v41, 1, v41                              // 0000000016EC: 32525281
	v_dot4_i32_iu8 v40, v40, v20, v4 neg_lo:[1,1,0]            // 0000000016F0: CC164028 7C122928
	v_cvt_f32_u32_e32 v46, v47                                 // 0000000016F8: 7E5C0D2F
	v_add_nc_u32_e32 v48, 0x3b8, v47                           // 0000000016FC: 4A605EFF 000003B8
	v_perm_b32 v49, v7, v6, v28                                // 000000001704: D6440031 04720D07
	v_perm_b32 v28, v17, v16, v28                              // 00000000170C: D644001C 04722111
	s_wait_alu 0xf1ff                                          // 000000001714: BF88F1FF
	v_cndmask_b32_e64 v38, v42, v38, s8                        // 000000001718: D5010026 00224D2A
	v_cndmask_b32_e64 v39, v39, 0, s6                          // 000000001720: D5010027 00190127
	v_perm_b32 v31, v31, v45, v43                              // 000000001728: D644001F 04AE5B1F
	v_dot4_i32_iu8 v32, v33, v11, v32 neg_lo:[1,1,0]           // 000000001730: CC164020 7C821721
	v_perm_b32 v28, v28, v49, v44                              // 000000001738: D644001C 04B2631C
	v_dot4_i32_iu8 v30, v30, v14, v37 neg_lo:[1,1,0]           // 000000001740: CC16401E 7C961D1E
	v_dot4_i32_iu8 v33, v34, v21, v40 neg_lo:[1,1,0]           // 000000001748: CC164021 7CA22B22
	v_mul_f32_e32 v34, 0x3a800000, v46                         // 000000001750: 10445CFF 3A800000
	v_lshlrev_b32_e32 v37, 20, v48                             // 000000001758: 304A6094
	v_or_b32_e32 v40, 0x3020100, v41                           // 00000000175C: 385052FF 03020100
	.long 0xd4420006                                           // 000000001764: D4420006
	v_cndmask_b32_e32 v0, v35, v5, vcc_lo                      // 000000001768: 02000B23
	.long 0xd4490008                                           // 00000000176C: D4490008
	v_cndmask_b32_e32 v0, v47, v136, vcc_lo                    // 000000001770: 0201112F
	v_perm_b32 v35, v7, v6, v29                                // 000000001774: D6440023 04760D07
	v_perm_b32 v29, v17, v16, v29                              // 00000000177C: D644001D 04762111
	v_dot4_i32_iu8 v30, v31, v15, v30 neg_lo:[1,1,0]           // 000000001784: CC16401E 7C7A1F1F
	s_wait_alu 0xf1ff                                          // 00000000178C: BF88F1FF
	v_cndmask_b32_e64 v38, v38, 0, s6                          // 000000001790: D5010026 00190126
	v_cndmask_b32_e64 v31, v37, v34, s8                        // 000000001798: D501001F 00224525
	v_dot4_i32_iu8 v28, v28, v22, v33 neg_lo:[1,1,0]           // 0000000017A0: CC16401C 7C862D1C
	v_perm_b32 v29, v29, v35, v40                              // 0000000017A8: D644001D 04A2471D
	v_cvt_f32_i32_e32 v32, v32                                 // 0000000017B0: 7E400B20
	v_dual_mul_f32 v33, v39, v2 :: v_dual_mul_f32 v34, v38, v3 // 0000000017B4: C8C60527 21220726
	.long 0xd4420006                                           // 0000000017BC: D4420006
	v_cndmask_b32_e32 v0, v36, v5, vcc_lo                      // 0000000017C0: 02000B24
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_1) | instid1(VALU_DEP_4)// 0000000017C4: BF870224
	v_dot4_i32_iu8 v28, v29, v23, v28 neg_lo:[1,1,0]           // 0000000017C8: CC16401C 7C722F1D
	v_cvt_f32_i32_e32 v29, v30                                 // 0000000017D0: 7E3A0B1E
	v_fmaak_f32 v30, v32, v33, 0x0                             // 0000000017D4: 5A3C4320 00000000
	s_delay_alu instid0(VALU_DEP_4) | instskip(SKIP_1) | instid1(VALU_DEP_4)// 0000000017DC: BF870224
	s_wait_alu 0xf1ff                                          // 0000000017E0: BF88F1FF
	v_cndmask_b32_e64 v31, v31, 0, s6                          // 0000000017E4: D501001F 0019011F
	v_cvt_f32_i32_e32 v28, v28                                 // 0000000017EC: 7E380B1C
	s_delay_alu instid0(VALU_DEP_3) | instid1(VALU_DEP_4)      // 0000000017F0: BF870203
	v_fma_f32 v29, v29, v34, v30                               // 0000000017F4: D613001D 047A451D
	s_delay_alu instid0(VALU_DEP_3) | instskip(SKIP_2) | instid1(VALU_DEP_1)// 0000000017FC: BF8700B3
	v_mul_f32_e32 v30, v31, v19                                // 000000001800: 103C271F
	s_nop 3                                                    // 000000001804: BF800003
	v_fma_f32 v28, v28, v30, v29                               // 000000001808: D613001C 04763D1C
	v_add_f32_dpp v28, v28, v28 quad_perm:[1,0,3,2] row_mask:0xf bank_mask:0xf bound_ctrl:1// 000000001810: 063838FA FF08B11C
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 000000001818: BF870091
	v_add_f32_dpp v28, v28, v28 quad_perm:[2,3,0,1] row_mask:0xf bank_mask:0xf bound_ctrl:1// 00000000181C: 063838FA FF084E1C
	v_add_f32_dpp v28, v28, v28 row_half_mirror row_mask:0xf bank_mask:0xf bound_ctrl:1// 000000001824: 063838FA FF09411C
	s_delay_alu instid0(VALU_DEP_1) | instskip(NEXT) | instid1(VALU_DEP_1)// 00000000182C: BF870091
	v_add_f32_dpp v28, v28, v28 row_mirror row_mask:0xf bank_mask:0xf bound_ctrl:1// 000000001830: 063838FA FF09401C
	v_permlanex16_b32 v29, v28, 0, 0                           // 000000001838: D65C001D 0201011C
	.long 0xd4420006                                           // 000000001840: D4420006
	v_cndmask_b32_e32 v0, v0, v128, vcc_lo                     // 000000001844: 02010100
	s_delay_alu instid0(VALU_DEP_2) | instskip(NEXT) | instid1(VALU_DEP_2)// 000000001848: BF870112
	v_add_f32_e32 v28, v28, v29                                // 00000000184C: 06383B1C
	s_and_saveexec_b64 s[6:7], s[6:7]                          // 000000001850: BE862106
	s_cbranch_scc0 14                                          // 000000001854: BFA1000E <g_ink_moe_dn_nvfp4_w1_k1152_r4+0x890>
	v_mov_b32_e32 v29, 0                                       // 000000001858: 7E3A0280
	s_mov_b32 s8, 0x2400                                       // 00000000185C: BE8800FF 00002400
	s_wait_alu 0xfffe                                          // 000000001864: BF88FFFE
	s_mul_i32 s8, ttmp9, s8                                    // 000000001868: 96080875
	s_lshl_b32 s2, s2, 2                                       // 00000000186C: 84028202
	s_wait_alu 0xfffe                                          // 000000001870: BF88FFFE
	s_add_co_u32 s2, s8, s2                                    // 000000001874: 80020208
	s_wait_alu 0xfffe                                          // 000000001878: BF88FFFE
	s_add_co_u32 s8, s14, s2                                   // 00000000187C: 8008020E
	s_add_co_ci_u32 s9, s15, 0                                 // 000000001880: 8209800F
	global_store_b32 v29, v28, s[8:9]                          // 000000001884: EE068008 0E000000 0000001D
	s_wait_alu 0xfffe                                          // 000000001890: BF88FFFE
	s_mov_b64 exec, s[6:7]                                     // 000000001894: BEFE0106
	s_add_co_u32 s1, s1, 1                                     // 000000001898: 80018101
	s_branch 65137                                             // 00000000189C: BFA0FE71 <g_ink_moe_dn_nvfp4_w1_k1152_r4+0x264>
	s_wait_storecnt 0x0                                        // 0000000018A0: BFC10000
	s_endpgm                                                   // 0000000018A4: BFB00000
	s_and_not1_b64 exec, s[8:9], s[6:7]                        // 0000000018A8: 91FE0608
	s_cbranch_scc1 65102                                       // 0000000018AC: BFA2FE4E <g_ink_moe_dn_nvfp4_w1_k1152_r4+0x1e8>
	s_branch 8                                                 // 0000000018B0: BFA00008 <g_ink_moe_dn_nvfp4_w1_k1152_r4+0x8d4>
	s_mov_b64 exec, s[8:9]                                     // 0000000018B4: BEFE0108
	v_mov_b32_e32 v20, 0                                       // 0000000018B8: 7E280280
	s_delay_alu instid0(VALU_DEP_1)                            // 0000000018BC: BF870001
	v_mov_b32_e32 v21, v20                                     // 0000000018C0: 7E2A0314
	v_mov_b32_e32 v22, v20                                     // 0000000018C4: 7E2C0314
	v_mov_b32_e32 v23, v20                                     // 0000000018C8: 7E2E0314
	v_mov_b32_e32 v19, v20                                     // 0000000018CC: 7E260314
	s_branch 65525                                             // 0000000018D0: BFA0FFF5 <g_ink_moe_dn_nvfp4_w1_k1152_r4+0x8a8>
	s_mov_b64 exec, s[8:9]                                     // 0000000018D4: BEFE0108
	s_branch 65109                                             // 0000000018D8: BFA0FE55 <g_ink_moe_dn_nvfp4_w1_k1152_r4+0x230>
