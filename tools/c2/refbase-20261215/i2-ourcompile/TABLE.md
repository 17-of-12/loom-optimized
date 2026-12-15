# i2-ourcompile — gfx1201 compile table

Command (per root):
```
loom-compile /home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom \
  --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@<root> \
  --output=<workdir>/<root>.hsaco --compile-report=details \
  --compile-report-output=<workdir>/<root>.report.json
```

| root | exit code | vector register_count | occupancy_percent | limiting_resource | LDS bytes | wmma count |
|---|---|---|---|---|---|---|
| @g_ink_attention_flash2_ts2_rdna4 | — | — | — | — | — | — |
| @g_ink_attention_flash2_swa_rdna4 | — | — | — | — | — | — |
| @g_ink_attention_flash2_partial_rdna4 | — | — | — | — | — | — |
| @g_moe_ggu_nvfp4_fused_sc_k2304_rdna4 | — | — | — | — | — | — |
| @g_moe_gdn_nvfp4_k1152_rdna4 | — | — | — | — | — | — |
| @g_moe_gu_q8_0_fused_q8_k2304_r4 | 0 | 24 | 100 | max_waves | 96 (rounded 1024) | 0 |
| @g_moe_gu_q8_0_fused_k2304_rdna4 | — | — | — | — | — | — |
| @g_gemm_q8_0_store_m256_rdna4 | — | — | — | — | — | — |

Missing roots (exact spelling greps found nothing; nearest monolith spellings shown for reference):
- `g_ink_attention_flash2_ts2_rdna4` — no flash2/attention kernel at all in the monolith (only `g_attention_fallback_list`, `g_dsp_attn_*`, `g_ink_attn_*`, `g16_ink_attn_*`)
- `g_ink_attention_flash2_swa_rdna4` — no flash2/attention kernel (closest swa: `@g16_ink_attn_split_listed_swa`, `@g_dsp_attn_split_swa`, `@g_ink_attn_split_swa`, `@g_ink_attn_split_swa_span`, `@g_ink_kv_prep_store_swa_cur*`, `@g_ink_sconv1_swa_kv_prep_store`)
- `g_ink_attention_flash2_partial_rdna4` — no flash2/partial kernel (closest: none by name)
- `g_moe_ggu_nvfp4_fused_sc_k2304_rdna4` — no `ggu`/`sc` nvfp4 kernel (closest: `@g_ink_moe_gu_nvfp4_w1_k2304_r4`, `@g_ink_moe_dn_nvfp4_w1_k1152_r4`)
- `g_moe_gdn_nvfp4_k1152_rdna4` — no `gdn` nvfp4 kernel (closest: `@g_ink_moe_dn_nvfp4_w1_k1152_r4`)
- `g_moe_gu_q8_0_fused_k2304_rdna4` — no plain-`k2304` variant (closest: `@g_moe_gu_q8_0_fused_q8_k2304_r4`, the only fused gu k2304 kernel, which compiled)
- `g_gemm_q8_0_store_m256_rdna4` — no `gemm` kernel at all (monolith has no g_gemm_*; nearest: `@g_moe_gu_q8_0_fused_q8_k2304_r4`)

Notes:
- wmma count for the one compiled root: report `static_instruction_mix.wmma_count = 0`; `llvm-objdump -d <hsaco> | grep -ci wmma` → `0` (objdump exits 0 and disassembles the hsaco; no wmma instructions found).
- LDS bytes: from `target_resources`/`pooled_resource` (`amdgpu.lds`, allocation_scope=workgroup, pool_units=131072, allocation_granularity=1024, units=96, rounded_units=1024).
- Note: report `target_resources` itself carries only vector/sgpr register_count, subgroup/residency and occupancy_percent/limiting_resource; the LDS bytes come from the `pooled_resource` entry (units=96).
- Only the compiled root produced `.hsaco`/`.report.json` (9,216 bytes hsaco, status from `status` field; see report).
