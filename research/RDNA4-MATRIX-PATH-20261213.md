# RDNA4 matrix path: what the card supports, what our program uses, and the port

2026-12-13. Everything below is a command that was run or a page that was read, with the output quoted.

## 1. What the R9700 actually has

| | value | source |
|---|---|---|
| memory | 32 GB GDDR6, 256-bit, **640 GB/s** | AMD product page / datasheet |
| vector FP32/FP16 | **47.8 TFLOPS** | AMD datasheet |
| FP16 matrix | **191 TFLOPS** dense | AMD datasheet |
| FP8 matrix (E4M3/E5M2) | **383 TFLOPS** dense | AMD datasheet |
| INT8 matrix | **383 TOPS** | AMD datasheet |
| INT4 matrix | 766 TOPS | AMD datasheet |

So the matrix rate is **4x the vector rate for f16, 8x for fp8**, and RDNA4 is the first Radeon with
**native FP8 matrix**. The card is not short of compute; the question is whether the build reaches it.

## 2. The instruction set, verified against the assembler

RDNA4's WMMA set differs from RDNA3's in ways that matter. From LLVM's own MC test
(`llvm/test/MC/AMDGPU/gfx12_asm_wmma_w32.s`), gfx12 has:

`v_wmma_f32_16x16x16_f16` · `_bf16` · **`_fp8_fp8`** · **`_bf8_bf8`** · **`_fp8_bf8`** / `_bf8_fp8` ·
`v_wmma_i32_16x16x16_iu8` · `v_wmma_i32_16x16x16_iu4` · `v_wmma_i32_16x16x32_iu4`, plus **SWMMAC**
structured-sparsity twins (`v_swmmac_f32_16x16x32_fp8_fp8`, `v_swmmac_i32_16x16x64_iu4`, ...).

**The operand layout changed, and that is the whole story.** The same instruction, assembled:

```
gfx1151:  v_wmma_f32_16x16x16_f16  v[0:7],  v[8:15], v[16:23], v[24:31]   ACCEPT
gfx1201:  v_wmma_f32_16x16x16_f16  v[0:7],  v[8:15], v[16:23], v[24:31]   REJECT
gfx1201:  v_wmma_f32_16x16x16_f16  v[8:15], v[0:3],  v[4:7],   v[8:15]    ACCEPT
gfx1151:  v_wmma_f32_16x16x16_f16  v[8:15], v[0:3],  v[4:7],   v[8:15]    REJECT
```

RDNA3 takes **8 registers per source**; RDNA4 takes **4**. A kernel written for one is not the other, and
the compiler enforces it at the *payload-layout* level, not at run time.

## 3. Why that is our `AMDGPU/023`

Loom expresses a matrix tile as a fragment: `vector.fragment.load ... -> vector<Nxf16>` and
`vector.mma %a, %b, %c`. The width is the operand layout. Reproduced on the SDK's own gfx12 test,
`loom/target/amdgpu/test/native/gfx12/wave64_matrix_accumulation.loom`, compiled with
`loom-compile --target=amdgpu:gfx1201`:

| fragment width in the source | gfx1201 |
|---|---|
| `vector<4xf16>` (as shipped) | **OK — `wmma_count: 1`** |
| `vector<16xf16>` (the gfx11 width) | **FAIL `AMDGPU/023`** |

`AMDGPU/023` is `fragment_memory.payload_layout is not satisfied` — the same error our attention kernel hit
when compiled for gfx1201. It was never a hardware limitation. It was a fragment declared at the wrong width
for the card.

## 4. What our program actually does today

The deployed program `113c95b7` carries **1,216 `vector.mma` sites across 30 defs**, in matched pairs:

| fragment width | sites | which |
|---|---|---|
| `vector<16xf16>, vector<16xf16>` | **608** | `target(@rdna3)` templates |
| `vector<8xf16>, vector<8xf16>` | **608** | `target(@rdna4)` templates |

So the gfx12 path **already exists in our build** — and it works:

| kernel | gfx1201 compile | matrix instructions |
|---|---|---|
| `g_ink_attention_flash2_partial_rdna4` | OK | **80 WMMA** |
| `g_moe_gu_q8_0_fused_q8_k2304_r4` | OK | **0 WMMA, 16 `v_dot4_i32_i8`** |

**Correction to what this session said earlier:** the claim "our program emits zero matrix instructions" was
measured on three kernels that happen to be the int8/q8_0 path and is wrong as a statement about the program.
Attention runs on matrix cores. **The MoE and dense GEMMs do not** — they run on vector int8 dot products,
which is ~96 TOPS against the card's 383 TOPS of int8 matrix.

## 5. The lever is bounded by arithmetic, and we are nowhere near the memory wall

At 4 x 33K, aggregate decode 164 tok/s means 41 steps/s; the step moves roughly 4 GB (active NVFP4 weights plus
4 x 32K of fp8 KV), so **~164 GB/s of 640 GB/s = 26 %**. The reference at 235 tok/s is ~37 %. Neither build is
bandwidth-bound: both are limited by instruction throughput in the GEMMs. That is precisely the resource the
matrix cores multiply by 4-8x.

## 6. What the toolchain can and cannot express today

| construct | gfx1201 via Loom 0.3.0 |
|---|---|
| f16/bf16 MMA at the gfx12 width (`vector<8xf16>`) | **works** — emits `v_wmma` |
| **int8 MMA** (`vector<8xi8>`, i32 accumulate) | **rejected**: `AMDGPU/021 matrix constraint 'required_operands' is not satisfied (source_bits=0, target_bits=16384)` — the AMDGPU descriptor set has no int8 operand schema |
| 8-bit **storage** decoded into a wider fragment | **supported pattern**: `encoding.define #encoding.operand<element_format=f8e4m3, payload_elements=16, payload_registers=4, rounding=finite_only>` and `vector.fragment.load ... using {scale = ...} -> vector<16xbf16>` (SDK test `gfx11/fp8_finite_storage_fragments.loom`) |
| fp8 MMA | hardware has `v_wmma_f32_16x16x16_fp8_fp8`; Loom has the operand schema but no gfx12 test asserting the lowering — **unproven, and it is the first thing to prove** |

## 7. The plan

**P0 — prove the fragment chain on gfx1201 (half a day, no card).** Reproduce the SDK's fp8-storage fragment
pattern at `gfx12-generic`/wave32 and confirm (a) it compiles for gfx1201, (b) the MMA it feeds emits `v_wmma`,
(c) `wmma_count` rises with tile count. Gate: a report paste with `wmma_count > 0` and the emitted mnemonics.
If the fp8 → wider-fragment chain does not lower on gfx12, the int8 branch is the only exact one and it needs a
descriptor patch (P0b, below) — that decision is made by this gate, not by preference.

**P1 — port one MoE GEMM.** `g_moe_gu_q8_0_fused_q8_k2304_r4` (k=2304, n=1152, top-8) is the single largest
compute consumer. Port its inner product to the matrix path, compare against the vector baseline:
register count (VGPR must not cross the 240 cliff that killed the two far-kernel designs), occupancy,
emulator instruction mix, and **L1 correctness** — with the caveat that an fp8 input path is *not* byte-exact,
so L1 becomes a tolerance test and L2 (KL) becomes mandatory. Our byte-exactness discipline survives intact only
on the int8 branch.

**P2 — the window.** 16 adjacent pairs, pre-registered, on casper, restore discipline, the usual gates. This is
the measurement that decides whether the port ships.

**P3 — widen.** Dense q8_0 GEMMs, then the NVFP4 heads via the scaled-fragment pattern (`using {scale = ...}`),
which is the same mechanism the reference uses for its `wmma_load_input8_clamped` helpers.

**P0b — the exact branch, if wanted.** `v_wmma_i32_16x16x16_iu8` exists on the card and Loom cannot express it.
Adding an int8 operand schema to the AMDGPU descriptor set is a bounded change to the SDK, and it would give a
matrix path with **no rounding at all**, which is the only version of this work our Lean verification can
close by proof rather than by tolerance. Cost: an SDK patch we would then own.

## 8. The strategic fork this settles

| path | cost | outcome |
|---|---|---|
| **port the matrix path into our build** (above) | P0-P3, ~1-2 weeks of lanes | keeps the +24 % we measured today, keeps fp8 KV, keeps the verification ladder; ceiling unknown until P1 |
| **rebase onto the December reference** | weekend-scale integration | 235 tok/s immediately, but discards our patches, our KV format and the parts we can prove |

Neither is obviously right, which is why P0 and P1 are cheap: they measure the ceiling of the first path before
anyone commits to either.
