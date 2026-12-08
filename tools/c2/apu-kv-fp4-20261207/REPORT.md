# apu-kv-fp4-20261207 — f4e2m1 + e8m0 block-scaled KV on the deployed APU program

**Scope.** CPU-only, pre-card feasibility study. No casper, no strix-play, no service restart, no
deployment, no production change. Every number below comes from a file in this window or from a
command whose output is pasted.

**Question.** The deployed APU program (`c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`)
stores KV as e4m3 at 1,024 B per position per plane (16 KiB per token). The `Dovetail` shape asks
for FP4 storage with fp8/f16 compute and fused conversion. Halving the KV read is the same order of
lever as the drafter we already measured (+20 % at 32 K). Is the *storage format* the blocker, and
if not, what exactly is?

## Verdict

| # | question | verdict | evidence |
|---|---|---|---|
| 1 | Does the toolchain carry f4e2m1 + e8m0? | **yes, and the deployed program already uses it** | `loom-0.3.0 …/loom/format/cxx/expressions.py:33-70`; in-program precedent `@g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i` compiled below |
| 2 | Is the format the blocker for a KV arena? | **no — the addressing is** | `REFUSE STRIDE_MISMATCH … program [1024, 2048] vs storage [544, 2048]` |
| 3 | Is the geometry coherent (gate-passing) once the stride constant moves? | **yes** | `pass` — `records/gate-f4e2m1-fp8-deck-pool.json`, registered as `apu-kv-fp4-converted` |
| 4 | Is a constant patch enough to run it? | **no** | the patch carries no quantizer and no inline-scale addressing; `loom-optimized:docs/PATCHERS.md`, AGENTS.md traps 41/42/46 |
| 5 | Does the R9700 (casper, gfx1201) compile the in-program f4e2m1 lowering? | **no** | `ERR_TARGET_052 … Function target conflicts with specialization target` — the lowering is bound to `amdgpu.target<gfx11-generic>` |

It is **not** a capacity project: 4×192 K fits at fp8 today. It is a stride-and-conversion question,
and both halves are answerable from artifacts already on disk.

## 1. Byte arithmetic (both blockings, and why 544)

`encoding.f4e2m1` as shipped: `payload_elements 32`, `payload_packing little_endian_nibbles`,
`scale_format e8m0`, `scale_group_elements 32`, `scale_topology block_1d`, `affine scale_only`,
`zero_scale_fallback true`; `payload_registers = ceil(payload_elements / 8) = 4`
(`expressions.py:233-240`). So one encoding instance is 4 payload registers (**16 B**) plus **1 B**
of e8m0 scale, and it covers 32 elements.

| layout | payload / plane position | scale / plane position | total | 16 planes = per token | vs fp8 |
|---|---|---|---|---|---|
| deployed e4m3 (`%kv_position_bytes 1024`) | 1,024 × 1 B = 1,024 B | — (scale carried by the norm/clip arithmetic) | 1,024 B | 16,384 B = 16 KiB | — |
| **f4e2m1 + e8m0, group 32 (this proposal)** | 1,024 nibbles = **512 B** | 1,024/32 = 32 × 1 B = **32 B** | **544 B** | **8,704 B = 8.5 KiB** | **−46.9 %** |
| NVFP4 (the in-program precedent's blocking: 16 elements, e4m3 scale) | 1,024 nibbles = 512 B | 1,024/16 = 64 × 1 B = 64 B | 576 B | 9,216 B = 9 KiB | −43.8 % |

```
arithmetic: payload 1024 elements x 0.5 B = 512 B; scales 1024/32 = 32 x 1 B = 32 B; plane
position = 544 B; x 16 planes = 8704 B/token = 8.5 KiB/token; page = 544 x 16 = 8704 B
(block_bytes); 16-B aligned: yes
```

544 is a multiple of 16, so every position's payload stays 16-byte aligned — the alignment the
4-register (`payload_registers = 4`) load needs. Page geometry is preserved: `block_bytes` moves
16,384 → 8,704 (544 × the storage's 16 slots per page).

Depth arithmetic the lever is quoted on: 131,072 tokens × 4 rows × 16,384 B = 8,589,934,592 B
(8.0 GiB ≈ the "~8.6 GB" figure) at fp8; the same read at 8,704 B/token is 4,526,877,184 B
(4.2 GiB). 4×196,608 tokens = 786,432 slots → 12.0 GiB of KV at fp8, 6.375 GiB at f4e2m1.

## 2. Which sites carry the 1,024-byte stride (counted from the artifact, not from a docstring)

`work/kv-sites.py` enumerates all five definition kinds (`kernel.def`, `func.def`, `command.def`,
`template.def`, `low.func.def`) with brace-matched bodies — the AGENTS.md trap-41/12 pattern — and
emits `records/kv-sites-apu-c8ab834b.json`. `work/patch_fp4_addr.py` reads that inventory, refuses
to write if the base sha moved, and asserts the per-definition substitution count.

`work/patch_fp4_addr.py` output (14 definitions carry an inline 1,024-byte per-position stride):

```
base    /home/user/projects/inkling/tmp/reproduce/apu/llm.loom (c8ab834bde52)
stride  1024 -> 544 bytes per position per plane
edited  14 line(s) across 14 definition(s):
  line 40       g_kv_offset8                                 addresser
  line 1143     g_ink_attention_flash2_far                   caller
  line 1744     g_ink_attention_flash2_ts2                   caller
  line 42327    g_ink_sconv1_dyn_kv_prep_store               caller
  line 44329    g_ink_kv_prep_store                          caller
  line 44447    g_ink_attn_split                             caller
  line 44758    g_ink_attn_direct                            caller
  line 44868    g_ink_attn_split_span                        caller
  line 45347    g_ink_attn_split_span_q1                     caller
  line 46011    g_ink_attn_split_span_q2                     caller
  line 47090    g_ink_attn_split_span_q4                     caller
  line 52924    g_ink_attention_flash2_partial               caller
  line 55195    g16_ink_attn_split_listed                    caller
  line 107177   g_ink_kv_prep_store_lv                       caller
```

14, not 11 and not 12: `tools/gen_fp8.py`'s docstring count describes the *fp8 fork*, and the
deployed APU program has grown callers since (AGENTS.md trap 41 says exactly this — "say which of
the two a number describes"). The drafter region's `2048` sites (`@g_kv_offset:14` and its callers)
are **not** touched — trap 42: a 2,048-byte stride is a different region, not the target cache.

**The sidecar asymmetry the patch exposes.** The gate reports for the 544 region
`reader_count 34`, `writer_count 0`; for the 2,048 region `writers []` too (the same blind spot the
f16-wconv window was built to fix). Separately, this APU program has **no e4m3 scale-sidecar
addresser**: `grep -oE "@g_kv_offset[a-z0-9_]*"` returns only `@g_kv_offset` (×4) and
`@g_kv_offset8` (×16). The fp8 KV here is scale-free; `g_kv_offset8s` (the 64 B/plane sidecar in
AGENTS.md §4) belongs to the casper program, not this one. An f4e2m1 arena **must** materialize
scales, and the SDK's rendering does it in one address — `loom::encoding::define<loom::encoding::
f4e2m1{…}>()` places the 4 payload registers and the scale byte together — so the scale half of the
layout comes from the encoding, not from a second addresser.

## 3. The conversion (FP4 → compute dtype), with the authored lowering pasted

The in-program precedent's authored dequant, `tmp/reproduce/apu/llm.loom:63942-63990`:

```
amdgpu.target<gfx11-generic> @t_nvfp4_gfx11 {subgroup_size = 32}

low.func.def target<amdgpu.gfx11.generic.core>(@t_nvfp4_gfx11) @g_nvfp4_deq16_low(
    %q0: reg<amdgpu.vgpr>, %q1: reg<amdgpu.vgpr>, %d_pk: reg<amdgpu.vgpr>) -> (reg<amdgpu.vgpr x8>) asm {
  %lut_lo = v_mov_b32 1583110144
  %lut_hi = v_mov_b32 1717854816
  %zero = v_mov_b32 0
  %m0_lo = v_and_b32_lit %q0, 117901063
  %lut0_lo = v_perm_b32 %lut_hi, %lut_lo, %m0_lo
  %s0_lo = v_lshlrev_b32_src0_inline %q0, 4
  %s0_lo_m = v_and_b32_lit %s0_lo, 2155905152
  %h0_lo = v_or_b32 %lut0_lo, %s0_lo_m
  … (the same 5-op group for %q1, and the high-nibble pair for %q0/%q1: 4 v_perm_b32 +
     8 v_and_b32_lit + 2 v_lshlrev + 2 v_lshrrev + 4 v_or_b32) …
  %p0..%p7 = v_perm_b32_src2_lit %zero, %h*, 17563660 | 51118604     (8 pack perms)
  %r0..%r7 = v_pk_mul_f16 %p*, %d_pk                                   (the block scale, 8 fused)
  %out = concat(%r0 … %r7) -> reg<amdgpu.vgpr x8>
  return %out
}
```

39 asm ops per **16 elements** = **2.44 VALU ops per element**, and the block scale enters as
`%d_pk` — the scale already materialized as a packed f16 pair and applied with `v_pk_mul_f16`,
8 fused multiplies for the 16 elements of the group. That is exactly the fused convert-multiply the
Dovetail shape wants, and it exists today. For an **e8m0** scale (the encoding's `scale_format`)
the materialization is `(e8m0 − 127 + 15) << 10` — 2 ops per *group*, i.e. 0.06 ops/element — and
`scalar.bitcast … : i16 to f16` is the same idiom the MoE callers already use for their scales.

Measured instruction counts, all three compiled from this program with SDK 0.3.0
(`/home/austinsr/loom-0.3.0/.venv/bin/loom-compile … --target=amdgpu:gfx1151
--format=amdgpu-hsaco --compile-report=details`; reports kept in `/home/austinsr/tmp`, counts
re-verified with `llvm-objdump`):

| root (all `status OK`, target `gfx1151`) | instrs | `v_perm_b32` | `v_and_b32` | `v_cvt_f16*` | `v_lshlrev` | `v_bfi_b32` |
|---|---|---|---|---|---|---|
| `g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i` (the f4e2m1 kernel) | 1,686 | 24 | 34 | 64 | 28 | 0 |
| `g_moe_ggu_q8_0_fused_f16o_k2304_m128i` (same tile, q8_0 weights) | 1,566 | 16 | 16 | 64 | 20 | 0 |
| `g_ink_attn_direct` (the deployed e4m3 KV reader) | 408 | 12 | 12 | 0 | 20 | 16 |

The f4 kernel costs **+120 instructions (+7.7 %) over its q8_0 twin on the identical tile shape**;
the delta is the inlined dequant (the extra `v_and_b32`/`v_perm_b32`/`v_lshlrev` are the mask + LUT +
shift + pack group). So the **conversion is not the expensive part** — 7.7 % on a kernel whose whole
purpose is reading weight tiles — while the storage halves. That is the trade the proposal is
buying, and the precedent prices it on real codegen rather than on a model.

**gfx1201 (casper) cannot use this lowering today:**

```
nvfp4.gfx1201.report.json: "status": {"code": 9, "name": "FAILED_PRECONDITION"}
  ERR_TARGET_052 / domain TARGET: "Function target conflicts with specialization target."
  origin: /home/user/projects/inkling/tmp/reproduce/apu/llm.loom:5133
  excerpt: %dq1_0 = low.invoke @g_nvfp4_deq16_low(%dq1_0_q0, %dq1_0_q1, %dq1_0_dpk)
           : (vector<1xi32>, vector<1xi32>, vector<2xf16>) -> (vector<16xf16>)
```

The `low.func.def` is bound to `target<amdgpu.gfx11.generic.core>(@t_nvfp4_gfx11)`. A casper KV
conversion needs either a `gfx12-generic` target record for the same lowering or an authored
generic-via-typed-view path. This is the one item that would be a *hard* stop on casper and is not
a stop on the APU program (where the record exists).

## 4. Gate registrations (loom-optimized `tools/c2/apu-kv-fp4-20261207`)

Generated artifacts (all reproducible from `work/*.py`, all fail-closed with counted substitutions):

| file | sha256 | what |
|---|---|---|
| `work/storage.f4e2m1.loom` | `e1084ace7fe89454c9fa02136418872cf57315aed7e2142c79992938948757d5` | the registered fp8 storage (`5133094f…`) with the kv region retyped to f4e2m1+e8m0 (544 B/pos, block 8,704) |
| `work/llm.f4e2m1-kv.loom` | `61f0f7b634393d6412564f7793b02f7070b3e136247126900525beae709623b3` | the deployed program (`c8ab834b…`) with 14 stride constants retyped 1,024 → 544 |
| `records/kv-sites-apu-c8ab834b.json` | — | the addressing-site inventory the patcher's counts are read from |

Gate runs (`lean-kernel/scripts/arena-geometry-check.py`), every record kept:

| pair | deck | verdict | record |
|---|---|---|---|
| `apu-kv-fp4-unbuilt` — deployed program × f4e2m1 storage | 68,719,476,736 / 4 rows / 196,608 | `REFUSE STRIDE_MISMATCH` — `program [1024, 2048] vs storage [544, 2048]` | `records/gate-fp8-program-vs-f4e2m1-storage.json` |
| `apu-kv-fp4-converted` — patched program × f4e2m1 storage | 68,719,476,736 / 4 rows / 196,608, pools `kv=4194304, draft=16777216` | **`pass`** (544 region margin 2,174,738,464; 2,048 region margin 33,957,054,464) | `records/gate-f4e2m1-fp8-deck-pool.json` |
| same pair, pool *derived* instead of stated | 68,719,476,736 | `REFUSE POOL_NOT_ADMITTED` — derived pool 7,895,160 vs the program's own `range(%pool_arg, 16, 4194304)` | `records/gate-f4e2m1-derived-pool.json` (34 GiB variant) |
| same pair, pool derived from the geometry's own byte count | 36,507,234,816 | `REFUSE POOL_NOT_ADMITTED` — derived pool 4,194,305, ceiling 4,194,304 | same file |

The two refusals are not a weakened gate — they are the gate doing its job in both directions, and
they are registered *as refusals* rather than edited away:

* `STRIDE_MISMATCH` on the deployed program is the proposal's own thesis: the format exists, the
  fp8 addressing cannot read a 544-byte plane.
* `POOL_NOT_ADMITTED` when the pool is inferred is AGENTS.md §4's `pool >= max_slot + 1` rule seen
  from the other side — **the program's `index.assume` is the contract**, and a storage whose
  implied pool sits one slot above the ceiling is not servable by that program. The registration
  states the pool the program admits (4,194,304 = 2²², the fp8 deck's own pool) exactly as the
  `f16-window-base` entry does, and records both the stating and the inferring runs.

Registry (`lean-kernel/scripts/arena-pairs.json`) now carries 7 pairs; `--all` re-verifies every
pinned hash and matches every expectation:

```
OK       apu-rebase-fp8-assume-honest pass (None)
OK       f16-arena-variant        refuse (STRIDE_MISMATCH)
OK       f16-arena-converted      refuse (OUT_OF_BOUNDS)
OK       f16-window-base          refuse (OUT_OF_BOUNDS)
OK       apu-rebase-fp8           refuse (OUT_OF_BOUNDS)
OK       apu-kv-fp4-unbuilt       refuse (STRIDE_MISMATCH)
OK       apu-kv-fp4-converted     pass (None)
```

## 5. What this does not prove, and the steps that need the card

1. **A constant patch is not a build.** `work/llm.f4e2m1-kv.loom` changes addresses, not arithmetic:
   it contains no fp32→f4e2m1 quantizer on the write path and no dequant on the read path (the
   readers still `extf` as if the bytes were e4m3). Per `loom-optimized:docs/PATCHERS.md` (a patcher emits a text transformation of a
   generated program, verified by byte-exact replay), a geometry verdict is the most this class of
   artifact can carry. The real build must regenerate the 14 KV definitions with the
   `low.invoke @g_nvfp4_deq16_low` (or the typed `f4e2m1` view) and the block-scale load.
2. **Numerics are unmeasured.** e4m3→f4e2m1 KV is a precision change to model behaviour, so it needs
   the `docs/23` L1/L2/L3 ladder before any speed number is quoted; and per AGENTS.md 35 the campaign
   fixtures are zero/synthetic-weight, so a per-kernel timing from them is a bandwidth measurement
   only. The KV4 pre-screen pattern (an envelope of corpora vs the encode) applies.
3. **Card steps to write down, not run here** (paired-measurement form per AGENTS.md §1): stop
   `loom-serve-gfx12`, launch against a scratch package built from the regenerated program, run the
   reduced-shape L1 chain *and* the geometry preflight before any launch, measure, restore, verify
   the program hash is back. Also per AGENTS.md 46: prove the arena geometry agrees **and** pass the
   L1 chain — the f16 variant's `gpu.event_wait` wedge was a geometry disagreement, not a kernel bug.
4. **The casper half needs a target record.** Until a `gfx12-generic` f4e2m1 lowering exists
   (§3, `ERR_TARGET_052`), an fp4 KV arena is an APU-side project only.
