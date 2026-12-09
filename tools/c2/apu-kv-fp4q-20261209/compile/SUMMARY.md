# compile evidence -- CPU only, SDK hrx_loom 0.3.0, `--target=amdgpu:gfx1151`

```
/home/austinsr/loom-0.3.0/.venv/bin/loom-compile <PROGRAM> --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@<ROOT> \
  --output=<tag>.<ROOT>.hsaco --compile-report=details \
  --compile-report-output=<tag>.<ROOT>.report.json
```

`base` = the pair program `26b5ff49f440`; `retyped` = this tool's output `llm.fp4f-final.loom` (sha256 `dc22eaf78f55`).
Instruction counts are `llvm-objdump -d` instruction lines; register/occupancy facts are the SDK's own
`--compile-report=details` JSON. Objects and reports are in `work/compile/`.

| root | program | status | instructions | SGPR | VGPR | occupancy | limiting |
|---|---|---|---:|---:|---:|---:|---|
| `g16_ink_attn_split_listed` | base | OK | 440 | 34 | 56 | None | None |
| `g16_ink_attn_split_listed` | retyped | OK | 440 | 34 | 56 | None | None |
| `g_ink_attn_direct` | base | OK | 450 | 32 | 60 | None | None |
| `g_ink_attn_direct` | retyped | OK | 450 | 32 | 60 | None | None |
| `g_ink_attn_split` | base | OK | 714 | 38 | 56 | None | None |
| `g_ink_attn_split` | retyped | OK | 714 | 38 | 56 | None | None |
| `g_ink_attn_split_span` | base | OK | 1621 | 57 | 144 | None | None |
| `g_ink_attn_split_span` | retyped | OK | 1621 | 57 | 144 | None | None |
| `g_ink_attn_split_span_q1` | base | OK | 4524 | 56 | 82 | None | None |
| `g_ink_attn_split_span_q1` | retyped | OK | 4485 | 66 | 82 | None | None |
| `g_ink_attn_split_span_q2` | base | OK | 5481 | 72 | 107 | None | None |
| `g_ink_attn_split_span_q2` | retyped | OK | 5460 | 72 | 102 | None | None |
| `g_ink_attn_split_span_q4` | base | OK | 8397 | 106 | 176 | None | None |
| `g_ink_attn_split_span_q4` | retyped | OK | 8354 | 106 | 176 | None | None |
| `g_ink_attention_flash2_far` | base | OK | 2285 | 62 | 238 | None | None |
| `g_ink_attention_flash2_far` | retyped | OK | 2285 | 62 | 238 | None | None |
| `g_ink_attention_flash2_partial` | base | OK | 9700 | 84 | 243 | None | None |
| `g_ink_attention_flash2_partial` | retyped | OK | 9735 | 84 | 243 | None | None |
| `g_ink_attention_flash2_ts2` | base | OK | 4218 | 75 | 255 | None | None |
| `g_ink_attention_flash2_ts2` | retyped | OK | 4220 | 75 | 255 | None | None |
| `g_ink_kv_prep_store` | base | OK | 317 | 22 | 26 | None | None |
| `g_ink_kv_prep_store` | retyped | OK | 317 | 22 | 26 | None | None |
| `g_ink_kv_prep_store_lv` | base | OK | 324 | 22 | 26 | None | None |
| `g_ink_kv_prep_store_lv` | retyped | OK | 324 | 22 | 26 | None | None |
| `g_ink_sconv1_dyn_kv_prep_store` | base | OK | 629 | 34 | 47 | None | None |
| `g_ink_sconv1_dyn_kv_prep_store` | retyped | OK | 629 | 34 | 47 | None | None |

26/26 compilations OK.
