# compile evidence -- CPU only, SDK hrx_loom 0.3.0, `--target=amdgpu:gfx1151`

```
/home/austinsr/loom-0.3.0/.venv/bin/loom-compile <PROGRAM> --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@<ROOT> \
  --output=<tag>.<ROOT>.hsaco --compile-report=details \
  --compile-report-output=<tag>.<ROOT>.report.json
```

`base` = the pair program `26b5ff49f440`; `retyped` = this tool's output `llm.fp4b3-far2v.loom` (sha256 `565b74dee464`).
Instruction counts are `llvm-objdump -d` instruction lines; register/occupancy facts are the SDK's own
`--compile-report=details` JSON. Objects and reports are in `work/compile/`.

| root | program | status | instructions | SGPR | VGPR | occupancy | limiting |
|---|---|---|---:|---:|---:|---:|---|
| `g_ink_attention_flash2_far` | base | OK | 2285 | 62 | 238 | None | None |
| `g_ink_attention_flash2_far` | retyped | OK | 2666 | 58 | 232 | None | None |

2/2 compilations OK.
