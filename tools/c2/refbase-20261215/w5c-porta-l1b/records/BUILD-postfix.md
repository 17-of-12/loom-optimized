# BUILD.md -- W2-D (halogen) Port A -- fp8 e4m3 KV on the reference modular tree

- **Date:** 2026-12-15
- **Toolchain:** `/home/austinsr/loom-0.3.0/.venv/bin/loom-link` and `loom-compile` (hrx-loom 0.3.0), `--target=amdgpu:gfx1201 --format=amdgpu-hsaco`
- **Harness:** `build.py` -- the Q1 recipe from `q1-build/assemble.py` (per root: `loom-link <files in model.json order> --root=@ROOT --mode=link --to=text`, then `loom-compile <linked.loom> --target=amdgpu:gfx1201 --format=amdgpu-hsaco --compile-report=details --compile-report-output=<report.json>`). Q1's finding that the flat single-module assembly cannot compile (`@inkling.packet_capacity` is both a func and a config symbol) still holds, so each root is materialised as its own closure.
- **Trees built with the same code path:** `tmp_ref` (patched) and `tmp_ref_ref` (pristine). Linked modules, hsacos, compile reports and logs under `build/<tree>/`, summaries in `build/<tree>/build.json`.

## Build table (per root, both trees)

| root | tree | link rc | compile rc | hsaco B | hsaco sha256 | wmma | vreg | sreg | spills | occ % | limiting resource | LDS B | instr | conv | gld B | gst B |
|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| `inkling_attn_conv_commit` | tmp_ref | 0 | 0 | 9200 | `6ce00c13133fb723…` | 0 | 10 | 20 | 0 | 100 | max_waves | 0 | 119 | 0 | 8 | 4 |
| `inkling_attn_kv_append` | tmp_ref | 0 | 0 | 9192 | `5192860e9e343531…` | 0 | 23 | 36 | 0 | 100 | max_waves | 0 | 245 | 12 | 32 | 8 |
| `inkling_attn_merge` | tmp_ref | 0 | 0 | 9184 | `bd99372589b7f84f…` | 0 | 12 | 23 | 0 | 100 | max_waves | 0 | 202 | 2 | 20 | 4 |
| `inkling_attn_post` | tmp_ref | 0 | 0 | 9184 | `bdc12ee87f46a8fb…` | 0 | 23 | 40 | 0 | 100 | max_waves | 0 | 568 | 14 | 64 | 16 |
| `inkling_attn_prep` | tmp_ref | 0 | 0 | 9184 | `58c5f6031bce1ed1…` | 0 | 28 | 53 | 0 | 100 | max_waves | 528 | 546 | 2 | 76 | 10 |
| `inkling_attn_tile` | tmp_ref | 0 | 0 | 29664 | `2ea93217b681481b…` | 16 | 256 | 95 | 0 | 25 | amdgpu.lds | 32000 | 3514 | 408 | 1128 | 16 |
| `inkling_capture_rows` | tmp_ref | 0 | 1 | — | see refusal | — | — | — | — | — | — | — | — | — | — | — |
| `inkling_fork_state` | tmp_ref | 0 | 1 | — | see refusal | — | — | — | — | — | — | — | — | — | — | — |
| `inkling_prep_spans` | tmp_ref | 0 | 1 | — | see refusal | — | — | — | — | — | — | — | — | — | — | — |
| `inkling_attn_conv_commit` | tmp_ref_ref | 0 | 0 | 9200 | `6ce00c13133fb723…` | 0 | 10 | 20 | 0 | 100 | max_waves | 0 | 119 | 0 | 8 | 4 |
| `inkling_attn_kv_append` | tmp_ref_ref | 0 | 0 | 9192 | `0d40e7c0ad6fd932…` | 0 | 12 | 36 | 0 | 100 | max_waves | 0 | 194 | 0 | 32 | 16 |
| `inkling_attn_merge` | tmp_ref_ref | 0 | 0 | 9184 | `bd99372589b7f84f…` | 0 | 12 | 23 | 0 | 100 | max_waves | 0 | 202 | 2 | 20 | 4 |
| `inkling_attn_post` | tmp_ref_ref | 0 | 0 | 9184 | `4fc4a280185bd7c6…` | 0 | 12 | 40 | 0 | 100 | max_waves | 0 | 517 | 2 | 64 | 24 |
| `inkling_attn_prep` | tmp_ref_ref | 0 | 0 | 9184 | `58c5f6031bce1ed1…` | 0 | 28 | 53 | 0 | 100 | max_waves | 528 | 546 | 2 | 76 | 10 |
| `inkling_attn_tile` | tmp_ref_ref | 0 | 0 | 25568 | `c4ba2cfc4c8b928a…` | 16 | 256 | 95 | 0 | 25 | amdgpu.lds | 32000 | 2665 | 24 | 1384 | 16 |
| `inkling_capture_rows` | tmp_ref_ref | 0 | 1 | — | see refusal | — | — | — | — | — | — | — | — | — | — | — |
| `inkling_fork_state` | tmp_ref_ref | 0 | 1 | — | see refusal | — | — | — | — | — | — | — | — | — | — | — |
| `inkling_prep_spans` | tmp_ref_ref | 0 | 1 | — | see refusal | — | — | — | — | — | — | — | — | — | — | — |

The six roots the task names (`attn_tile`, `attn_kv_append`, `attn_prep`, `attn_merge`, `attn_conv_commit`, `attn_post`) compile in **both** trees. The other three roots `build.py` attempts (`inkling_fork_state`, `inkling_prep_spans`, `inkling_capture_rows`) fail identically in both trees -- refusals verbatim below.

### Verbatim refusals (both trees)

```
# build/tmp_ref/build.json  root=inkling_capture_rows  link_rc=0  compile_rc=1  status=compile_failed
build/tmp_ref/inkling_capture_rows.link.loom:3:1: error [SYMBOL/007]: config '@inkling.tokens' requires an exact definition for final compilation (unresolved count: 1)
 3 | config.decl @inkling.tokens : %value: index where [range(%value, 1, 2147483647)]
   | ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
   = help: Supply an exact config value before final compilation

# build/tmp_ref/build.json  root=inkling_fork_state  link_rc=0  compile_rc=1  status=compile_failed
build/tmp_ref/inkling_fork_state.link.loom:1:1: error [SYMBOL/007]: config '@inkling.spans' requires an exact definition for final compilation (unresolved count: 1)
 1 | config.decl @inkling.spans : %value: index where [range(%value, 1, 2147483647)]
   | ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
   = help: Supply an exact config value before final compilation

# build/tmp_ref/build.json  root=inkling_prep_spans  link_rc=0  compile_rc=1  status=compile_failed
build/tmp_ref/inkling_prep_spans.link.loom:5:1: error [SYMBOL/007]: config '@inkling.packet_capacity' requires an exact definition for final compilation (unresolved count: 3)
 5 | config.decl @inkling.packet_capacity : %value: index where [range(%value, 2, 2147483646)]
   | ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
   = help: Supply an exact config value before final compilation

# build/tmp_ref_ref/build.json  root=inkling_capture_rows  link_rc=0  compile_rc=1  status=compile_failed
build/tmp_ref_ref/inkling_capture_rows.link.loom:3:1: error [SYMBOL/007]: config '@inkling.tokens' requires an exact definition for final compilation (unresolved count: 1)
 3 | config.decl @inkling.tokens : %value: index where [range(%value, 1, 2147483647)]
   | ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
   = help: Supply an exact config value before final compilation

# build/tmp_ref_ref/build.json  root=inkling_fork_state  link_rc=0  compile_rc=1  status=compile_failed
build/tmp_ref_ref/inkling_fork_state.link.loom:1:1: error [SYMBOL/007]: config '@inkling.spans' requires an exact definition for final compilation (unresolved count: 1)
 1 | config.decl @inkling.spans : %value: index where [range(%value, 1, 2147483647)]
   | ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
   = help: Supply an exact config value before final compilation

# build/tmp_ref_ref/build.json  root=inkling_prep_spans  link_rc=0  compile_rc=1  status=compile_failed
build/tmp_ref_ref/inkling_prep_spans.link.loom:5:1: error [SYMBOL/007]: config '@inkling.packet_capacity' requires an exact definition for final compilation (unresolved count: 3)
 5 | config.decl @inkling.packet_capacity : %value: index where [range(%value, 2, 2147483646)]
   | ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
   = help: Supply an exact config value before final compilation

```

These are the package's own configdecl-only roots (Q1 class *unresolved compile-time config*): `@inkling.spans`, `@inkling.packet_capacity`, `@inkling.tokens` are declared with `config.decl … where [range(...)]` and have no exact `config.def`, so `loom-compile` refuses them regardless of this port. The pristine tree refuses them with the same message, so the port neither caused nor can fix it (see U4 in `CHANGES.md`).

## Cross-check against the upstream records

The pristine tree's artifacts were compared with the recorded Q1 and Q2 artifacts. All six compiled roots are byte-identical to Q1's recorded hsacos, and the **patched** reader is byte-identical to Q2's compile-checked fp8 artifact:

| root | this lane (pristine) | `q1-build/census.json` | identical |
|---|---|---|---|
| `inkling_attn_conv_commit` | `6ce00c13133fb7232bec3e4b377f2ba20df898c9f2f2247abfba478a3ac07734` | `6ce00c13133fb7232bec3e4b377f2ba20df898c9f2f2247abfba478a3ac07734` | YES |
| `inkling_attn_kv_append` | `0d40e7c0ad6fd9328cb641fa34ff62b845599b8c1534c23a63fa1a4201d36a23` | `0d40e7c0ad6fd9328cb641fa34ff62b845599b8c1534c23a63fa1a4201d36a23` | YES |
| `inkling_attn_merge` | `bd99372589b7f84f3df45afca7c5d223e85ec7d4d2c9da497c55893983dfa72d` | `bd99372589b7f84f3df45afca7c5d223e85ec7d4d2c9da497c55893983dfa72d` | YES |
| `inkling_attn_post` | `4fc4a280185bd7c635c43943690944f1e87e76a9de8b18d2bb17c40a6a7219a6` | `4fc4a280185bd7c635c43943690944f1e87e76a9de8b18d2bb17c40a6a7219a6` | YES |
| `inkling_attn_prep` | `58c5f6031bce1ed11823397ec170691c9578082758425c82519e56d72b3e726d` | `58c5f6031bce1ed11823397ec170691c9578082758425c82519e56d72b3e726d` | YES |
| `inkling_attn_tile` | `c4ba2cfc4c8b928a2404501429f4e24e69b3c0be1a494272850a254060320741` | `c4ba2cfc4c8b928a2404501429f4e24e69b3c0be1a494272850a254060320741` | YES |

### Patched reader vs the Q2 fp8 skeleton record

| field | this lane, `tmp_ref/inkling_attn_tile` | Q2 record `skel_fp8_attn_tile` |
|---|---|---|
| hsaco sha256 | 2ea93217b681481bb6e52a741bb82ddfbeabb16af688254f610c5137ad8bda14 | reports/skel_fp8_attn_tile.hsaco = 2ea93217b681481bb6e52a741bb82ddfbeabb16af688254f610c5137ad8bda14 |
| instruction_count | 3514 | 3514 |
| conversion_count | 408 | 408 |
| wmma_count | 16 | 16 |
| register_count_vector | 256 | 256 |
| register_count_scalar | 95 | 95 |
| occupancy_percent | 25 | 25 |
| limiting_resource | amdgpu.lds | amdgpu.lds |
| spill_count | 0 | 0 |
| shared_memory_bytes | 32000 | 32000 (q1-build/census.json inkling_attn_tile) |

For the writer, Q2's record is per-entry (its skeleton file is smaller than the package's linked root, so the hsacos differ: Q2 `083b132c1adf44e2…` vs this lane `5192860e9e343531…`), but the reported metrics agree exactly: Q2 `entries.inkling_attn_kv_append` = {"instr": 245, "conv": 12, "vgpr_peak_live": 39, "spills": 0, "global_store_byte_count": "16->8"}; this lane = instr 245, conv 12, peak_live v/s 23/39, spills 0, global_store_byte_count 8 (Q2 records that field as "16->8").

Pristine `inkling_attn_conv_commit`: this lane instr 119, Q2's f16 skeleton record says 118 -- see `records/hashes.json` for both raw records.

