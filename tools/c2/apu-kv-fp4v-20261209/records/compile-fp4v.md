# compile-fp4v — fp4v program, gfx1151, hrx-loom 0.3.0

```
/home/austinsr/loom-0.3.0/.venv/bin/loom-compile work/out/llm.fp4v-own.loom \
  --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@<kernel> \
  --output=work/compile-fp4v/llm.fp4v-own.<kernel>.hsaco \
  --compile-report=details --compile-report-output=work/compile-fp4v/llm.fp4v-own.<kernel>.report.json
```

Program `work/out/llm.fp4v-own.loom` sha256
`54d9c8366011fa5fb7d8ac8691222bb16f2466cf83eab8bf3b96aaab858b4ec3`.
All four lane kernels compiled, `status OK` (code 0) in their
`*.report.json`. HSACO shas match the chain run record
(`records/chain-fp4v-own.json` hsaco_sha256).

| kernel | instructions | hsaco sha256 (16) |
|---|---:|---|
| g_ink_kv_prep_store | 430 | `986505a82c78c236` |
| g_ink_far_zero | 14 | `ede5a01c0a9bea0c` |
| g_ink_attention_flash2_far | 2,136 | `1ee221ca911bdf90` |
| g_ink_attention_flash2_ts2 | 3,215 | `cf197c8c1b6c30f7` |

(Instruction counts read from the `*.report.json` compile reports; the
reports carry no sgpr/vgpr rows in this SDK's detail schema.)
