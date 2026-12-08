# compile evidence — CPU only, SDK hrx_loom 0.3.0, `--target=amdgpu:gfx1151`

```
  /home/austinsr/loom-0.3.0/.venv/bin/loom-compile <PROGRAM> \
    --target=amdgpu:gfx1151 --format=amdgpu-hsaco --root=@<ROOT> \
    --output=<tag>.<ROOT>.hsaco --compile-report=details \
    --compile-report-output=<tag>.<ROOT>.report.json
```

`base` = the deployed APU program `c8ab834b…`; `fp4` = the lane-B patch `26b5ff49…`. Instruction
counts come from `llvm-objdump -d <hsaco>`; the base `g_ink_attn_direct` count (408) reproduces
the number in apu-kv-fp4-20261207/REPORT.md §3, so the two columns share a measuring stick. The
f4e2m1 lowering here is the APU program's own `gfx11-generic` record, so gfx1151 only — gfx1201
still dies on ERR_TARGET_052 at llm.loom:5133 (REPORT.md §3), unchanged by this patch.

| root | program | status | instructions | SGPR | VGPR | occupancy | limiting |
|---|---|---|---:|---:|---:|---:|---|
| `@g_ink_kv_prep_store` | deployed `c8ab834b` | OK | 297 | 20 | 24 | 100 | max_waves |
| `@g_ink_kv_prep_store` | patched `26b5ff49` | OK | 297 | 22 | 26 | 100 | max_waves |
| `@g_ink_attn_split` | deployed `c8ab834b` | OK | 634 | 38 | 60 | 100 | max_waves |
| `@g_ink_attn_split` | patched `26b5ff49` | OK | 605 | 38 | 56 | 100 | max_waves |
| `@g_ink_attn_direct` | deployed `c8ab834b` | OK | 408 | 32 | 60 | 100 | max_waves |
| `@g_ink_attn_direct` | patched `26b5ff49` | OK | 393 | 32 | 60 | 100 | max_waves |
| `@g_ink_attention_flash2_ts2` | deployed `c8ab834b` | OK | 3947 | 68 | 240 | 31 | amdgpu.lds |
| `@g_ink_attention_flash2_ts2` | patched `26b5ff49` | OK | 3819 | 75 | 255 | 31 | amdgpu.vgpr |
| `@g_ink_attention_flash2_far` | deployed `c8ab834b` | OK | 2080 | 62 | 238 | 37 | amdgpu.vgpr |
| `@g_ink_attention_flash2_far` | patched `26b5ff49` | OK | 2077 | 62 | 238 | 37 | amdgpu.vgpr |
| `@g_ink_attn_split_span_q1` | deployed `c8ab834b` | OK | 3458 | 64 | 82 | 100 | max_waves |
| `@g_ink_attn_split_span_q1` | patched `26b5ff49` | OK | 3406 | 56 | 82 | 100 | max_waves |

All twelve `status OK`. Six of the fourteen patched definitions are compiled; they cover
every addressing shape: addresser-inlining writers/readers (`g_ink_kv_prep_store`,
`g_ink_attn_direct`, `g_ink_attn_split`, `g_ink_attention_flash2_ts2`) and the two
self-addressing families (`g_ink_attention_flash2_far`, `g_ink_attn_split_span_q1`). The fork is
instruction-neutral-to-positive (−52 to +0; `ts2` −128) because the K→V gap went from a runtime
`%pool x 1024` scale to a constant 528 add. **Instrument code, not service code** (AGENTS.md 32):
buffer bases are folded per process, so only the relative counts mean anything.

## The addresser as a root — refusal, verbatim

`--root=@g_kv_offset8` cannot be compiled: a `func.def` is not a HAL entry point. The same
command fails on the **deployed** program too (full text of both runs in `compile/
g_kv_offset8.refusal.txt`), so it is not a defect of this patch.

```
../work/llm.f4e2m1-pair-kv.loom:37:1: error [AMDGPU/025] in export 'g_kv_offset8': AMDGPU HAL-kernel ABI direct argument 0 requires descriptor register-class ID 0 with 1-32 unit(s), but found reg<amdgpu.vgpr>
```

### Direct evidence for the forked address arithmetic

`work/gen_addr_probe.py` copies `@g_kv_offset8` **verbatim** out of each program into a one-kernel
probe that calls it once with a K plane and once with its V partner:

| probe | addresser | status | instructions | SGPR | VGPR | occupancy | limiting |
|---|---|---|---:|---:|---:|---:|---|
| `g_fp8_addr_probe` | plane-slot x 1024 (deployed) | OK | 36 | 14 | 3 | 100 | max_waves |
| `g_fp4_addr_probe` | pair-slot x 1104 + parity x 528 (patched) | OK | 34 | 14 | 3 | 100 | max_waves |

`compile/probe.fp4-nobound.loom` is the same probe with the added `index.assume` on `%plane`
removed: it also compiles `status OK` at 34 instructions, because inside a kernel the callers'
own `range(%layer, 0, 7)` supplies the bound. The assume is kept anyway — it makes the addresser
self-contained (the func-as-root path is exactly where an unbounded `%plane` fails), it costs
nothing, and its bound is a promise the callers keep rather than a loosening. The value is
derived from the artifact by `plane_evidence()`, not typed in: 2 x pairs − 1 = 15.

## Gate runs (read-only, `lean-kernel/scripts/arena-geometry-check.py`)

| pair | deck | verdict | record |
|---|---|---|---|
| patched program x favourable pair storage | 68,719,476,736 / 4 rows / 196,608, pools stated `kv=4194304, draft=16777216` | **pass** (regions 1,104 B x 8 and 2,048 B x 2; arena 37,044,092,928, max offset 32,630,654,160) | `records/gate-fp4-pair-fp8-deck-pool.json` |
| **deployed** program x the same storage | same deck | `REFUSE STRIDE_MISMATCH` — `program [1024, 2048] vs storage [1104, 2048]` | `records/gate-fp4-pair-vs-fp8-program.json` |
| patched program x the same storage, pool **derived** | same deck, no `--pool` | `REFUSE POOL_NOT_ADMITTED` — deck derives 7,780,737 slots, the program assumes ≤ 4,194,304 | `records/gate-fp4-pair-derived-pool.json` |
