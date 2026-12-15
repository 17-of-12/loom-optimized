# i1-refcompile — reference kernel root table (gfx1201)

Command (one per root):

```
/home/austinsr/loom-0.3.0/.venv/bin/loom-compile /home/user/projects/loom-optimized/tmp/ref-r9700/ref_ok.loom \
  --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@ROOT \
  --output=<workdir>/<root>.hsaco \
  --compile-report=details --compile-report-output=<workdir>/<root>.report.json
```

## Result

**All 10 roots failed with exit code 1: the assembled reference program
`/home/user/projects/loom-optimized/tmp/ref-r9700/ref_ok.loom` does not parse.**
The failure is in the file itself, not the root or the flags: the parser
reports `error [PARSE/001]` (undefined SSA values) for a function body at line
699 onward whose `func.def` header was dropped during assembly (see Notes).
No `.hsaco` or `.report.json` was produced for any root, so all report-derived
fields are blank (there is no `target_resources` to read).

| root | exit code | vector register_count | occupancy_percent | limiting_resource | shared/LDS bytes | wmma count |
|---|---|---|---|---|---|---|
| @inkling_attn_tile | 1 | — | — | — | — | — |
| @inkling_attn_prep | 1 | — | — | — | — | — |
| @inkling_attn_kv_append | 1 | — | — | — | — | — |
| @inkling_attn_merge | 1 | — | — | — | — | — |
| @inkling_experts_gate_up_wmma | 1 | — | — | — | — | — |
| @inkling_experts_down_wmma | 1 | — | — | — | — | — |
| @inkling_experts_gate_up | 1 | — | — | — | — | — |
| @inkling_experts_down | 1 | — | — | — | — | — |
| @inkling_ctrl_down | 1 | — | — | — | — | — |
| @inkling_mix_states | 1 | — | — | — | — | — |

wmma count: no `.hsaco` was produced, so `llvm-objdump -d` has nothing to decode
(the loom venv has no llvm-objdump; the system one is `/usr/bin/llvm-objdump`,
available but unused — nothing to disassemble).

## Error (identical for every root; `inkling_attn_prep.log`)

```
/home/user/projects/loom-optimized/tmp/ref-r9700/ref_ok.loom:699:36: error [PARSE/001]: undefined SSA value '%packet_capacity_arg'
 699 |   %packet_capacity = scalar.assume %packet_capacity_arg [range(%packet_capacity_arg, 2, 2147483646)] : i64
     |                                    ^^^^^^^^^^^^^^^^^^^^
/home/user/projects/loom-optimized/tmp/ref-r9700/ref_ok.loom:700:25: error [PARSE/001]: undefined SSA value '%rows_arg'
 700 |   %rows = scalar.assume %rows_arg [range(%rows_arg, 1, 2147483647)] : i64
     |                         ^^^^^^^^^
/home/user/projects/loom-optimized/tmp/ref-r9700/ref_ok.loom:715:31: error [PARSE/001]: undefined SSA value '%rows'
 715 |   %origin_bytes = scalar.muli %rows, %origin_stride : i64
     |                               ^^^^^
... (19 more PARSE/001 errors, same root cause) ...
/home/user/projects/loom-optimized/tmp/ref-r9700/ref_ok.loom:747:31: error [PARSE/012]: too many errors (20), stopping
 747 |   %output_bytes = scalar.muli %packet_capacity, %word_bytes : i64
     |                               ^^^^^^^^^^^^^^^^
```

The full per-root logs (identical content) are in the same work dir:
`inkling_attn_tile.log`, `inkling_attn_prep.log`, `inkling_attn_kv_append.log`,
`inkling_attn_merge.log`, `inkling_experts_gate_up_wmma.log`,
`inkling_experts_down_wmma.log`, `inkling_experts_gate_up.log`,
`inkling_experts_down.log`, `inkling_ctrl_down.log`, `inkling_mix_states.log`.

## What is broken (evidence)

`ref_ok.loom` is 11,975 lines. Around line 662 the file has

```
}
config.def @inkling.layers = 24 : index
```

followed by ~35 blank lines, then a dangling body starting at line 699 with
`%packet_capacity = scalar.assume %packet_capacity_arg ...`. In the source
`/home/user/projects/loom-optimized/tmp/ref-r9700/program/storage.loom` (line 13)
this body is inside `func.def public @inkling.storage(%packet_capacity_arg: i64, %context: i64, %pool: i64, %rows_arg: i64, %pins: i64) -> (buffer, buffer, buffer, buffer, buffer) {` — the assembly dropped the `func.def` header (and the `config.decl` / `func.decl @inkling_packet_bytes` / `func.decl @inkling_feedback_bank_bytes` lines), so the body references parameters that do not exist at module scope. A second dropped-header fragment appears around line 1490–1530 (a packet-capacity block referencing `%shape_count` / `%prefill` / `%rows_arg`), but the parser stops at 20 errors.

`ref_ok.loom` is outside the assigned work dir, so it was not modified.
