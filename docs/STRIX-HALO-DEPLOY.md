# Running the model on Strix Halo (gfx1151): what is required

The research arm is `docs/STRIX-HALO.md` (capacity vs bandwidth, the verification ladder, non-goals).
The host bring-up for balthasar is `docs/STRIX-HALO-BALTHASAR.md`. This document answers one question:
**does the deployed model need work before it runs on an APU, and what predicts the performance?**

Verification date 2026-11-30. Every claim below carries its provenance, because a number quoted next to a
measured one reads as measured.

## 1. No compiler or program work is required

The deployed program (`113c95b7…`, 5,849,037 B) is gfx1151-ready as shipped.

| claim | value | provenance |
|---|---|---|
| kernel inventory | 164 `kernel.def` = 134 target-agnostic + 15 `target(@rdna3)` + 15 `target(@rdna4)` | verified, `grep -c '^kernel.def'` |
| `@rdna3` kernels compile for gfx1151 | 15/15, `.text` byte-identical to the gfx1100 build | verified (`cmp` over `llvm-objcopy -O binary --only-section=.text`) |
| target-agnostic kernels | 120 of 134 compile standalone for gfx1151 (120 HSACOs on disk) | verified, artifact count |
| the 14 that do not | 9 sconv family (`TARGET/005`, documented trap: those kernels predate the check and the shipped binary was built before it) + 5 rms/concat (`SUBRANGE/009`) | sconv: documented in `AGENTS.md` §5 trap 15. The 5 `SUBRANGE/009` were **not** re-checked against gfx1201 — treat as unverified |
| the `@rdna4` kernels | correctly refuse to specialize for gfx1151; they are simply not selected on an APU | verified (`TARGET/052` gate fires) |
| serve-side runtime | `libloomc.so` carries **22** `gfx1151` references, including per-target LDS scheduling tables (`amdgpu.lds.gfx1151.wave32.b16/b32/b128.*`) | verified by `strings` |

The `@rdna3` scope is `gfx11-generic`, and `gfx1151` is a member of that family — which is why the twins
exist at all and why the coverage is not a coincidence.

## 2. fp8 is not a compute problem

Disassembly of the compiled kernels shows **zero fp8 MMA instructions**. The only matrix instruction in
the program is `v_wmma_f32_16x16x16_f16`, present in 15 kernels (7 gemm, 4 moe, 4 flash2) and identical
on both architectures. The heavy matmuls are `q8_0` int8 regardless.

The single RDNA4-only feature the codegen exploits is `v_cvt_pk_f32_fp8_e32` (pack two f32 into e4m3) in
the KV store/read path. On gfx1151 the compiler substitutes a bit-manipulation sequence — measured on
`g_ink_attn_split_span_l1`: 24 uses in the gfx1201 object, **0** in the gfx1151 object, replaced by
`v_bfi_b32`/`v_perm_b32`/`v_lshlrev`/`v_and`/`v_cndmask`. That is extra VALU in a kernel whose cost is
dominated by 16 KiB/token of memory traffic. Not a blocker, not free either.

Note on the model name: "fp8kv" refers to the KV cache format. `f8E4M3` appears at 186 sites across 12
kernels (the three `kv_prep_store` families and the attention read paths), which is why the conversion
path above matters more than its instruction count suggests.

## 3. The one thing that will bite on an APU: memory accounting

On a fused device KFD reports the memory scope `SYSTEM_BACKED`, and the runtime's live memory observation
then reads `/proc/meminfo` instead of the BIOS carve-out:

- `libamdf/src/gpu/umd/kfd/topology.c:700` — `integrated = ids_flags & AMDGPU_IDS_FLAGS_FUSION`
- `libamdf/src/gpu/umd/kfd/device.c:89-93` — `flags = AVAILABLE_BYTES | (integrated ? SYSTEM_BACKED : 0)`
- `libamdf/src/platform/linux/host_memory.c:36-92` — capacity = `/proc/meminfo` **MemTotal**
- `runtime/src/iree/hal/driver/amd/fabric/memory_backend.c:1184` — a pool's `physical_capacity` is the
  bound scope's capacity
- `loom/src/loom/runtime/storage/memory.c:344-353` — `limit = min(--memory_bytes, physical_capacity)`

Consequence: **on an APU, `loom-serve` sees MemTotal as device memory and the elastic pool limit becomes
`min(--memory_bytes, MemTotal)`.** Omitting `--memory_bytes` lets the pool commit toward all system RAM,
where on the card the same omission is harmless because capacity is 32 GiB of VRAM. Passing it is
mandatory on an APU, and the value must be sized against *free* memory, not total — there is no
partition, so an over-sized pool competes with whatever else is resident.

The gemma4 vLLM instance on balthasar had this happen in production: its logs report `114.99/115.0 GiB`
as device-free on a 125 GiB host.

Device selection: `--device=amdgpu://GPU-<16hex>` matches the KFD `unique_id`, not an index, and is
rejected when the id is zero — which is common on APUs (`balthasar` node 1: `unique_id 0`). Fallbacks are
`amdgpu://0` and `amdgpu://id/<32hex>`. On Strix Halo also pass the active-wait flag
(`amdgpu://0?completion_spin_ns=4294967295`): firmware gates the memory clocks on CPU activity, and the
default pacing has been measured 10-45 % slower on this platform.

## 4. What predicts performance

Decode at depth is at the memory-bandwidth floor, and the model is validated against the card:

| term (4 x 124K, per decode step) | size |
|---|---|
| fp8 KV, 8 global visits x 2,048 B/position | 8.1 GiB |
| SWA rings, 40 visits x 1024 positions | 0.34 GiB |
| active experts (4 sessions, top-8, 48 visits) | ~6.8 GiB |
| dense weights incl. the x3 loop re-read of layers 12-23 | ~2.8 GiB |
| **total** | **~18 GiB** |

`18 GiB / 575 GB/s` (measured achieved bandwidth on the card) = **31.3 ms**, against **32.1 ms measured**.
The model is good to ~3 %, so decode at this depth is bandwidth-bound and the step time scales with the
memory system and nothing else.

Strix Halo is 256-bit LPDDR5X-8000: 256 GB/s theoretical. Two anchors exist, both on balthasar-class
hardware: a local `sglang` bench records **~240 GB/s peak, 165-197 GB/s effective**, and a community figure
of ~215 GB/s circulates. At 205-230 GB/s:

| workload | predicted | card measured |
|---|---|---|
| 4 x 124K decode | 78-88 ms/step, 45-51 tok/s total (12-13/session) | 32.1 ms, 121 tok/s |
| batch 1 at 124K | 29-33 ms, 30-34 tok/s | - |
| batch 1 at 8K | 20-22 ms, 45-50 tok/s | - |

**These are predictions with one assumed input (efficiency). The first hardware run exists to falsify
them.** What is not in doubt is the direction: the APU trades roughly 2.5x decode speed for about 4x the
memory, which buys resident depth rather than throughput.

## 5. Bytes per token is disputed in our own documents — measure it before sizing anything

Three figures for KV cost per token appear in this repo:

| figure | where | what it is |
|---|---|---|
| 16 KiB/token | `docs/MODEL-GEOMETRY.md:92`, `RESULTS.md:610` (`8 x 2,048 B`) | the architectural KV: 8 global visits x 2 planes x 8 KV heads x 128 dims x 1 B |
| 4,096 B/token | `RESULTS.md:279` | **the drafter's own KV** (`kv_layers 1 x 8 heads x 128 x 2 planes`), not the model's |
| ~37.7 KB/token | the deployed capacity headline (27.16 GiB accounted / 772,560 resident tokens) | total pool accounting, which includes weights, storage and workspace alongside the slabs |

The 4,096 B/token figure is a drafter delta and must not be used for sizing a pool — a claim to that
effect in an earlier draft of `STRIX-HALO-BALTHASAR.md` cited the deploy json's `options.notes`, which
does not contain it. Corrected there.

The remaining gap between 16 KiB/token and the 37.7 KB/token total is not explained by any document here,
and it decides whether a 28 GiB pool holds four 124K sessions or two. **The measurement that settles it
costs one session pair on any host:** run one session at 32K and one at 124K with otherwise identical
settings, read the pool's accounted bytes after each, and take the delta. Until that is done, size the
pool from the card's measured commit (~25.6 GiB for the 4 x 124K shape) rather than from a per-token model.

## 6. Verdict

**Works today:** the program, the compiler, the server binary. gfx1151 is a first-class target in the
serve-side library; every kernel in scope compiles; two kernels from the deployed program (the vector copy
fixture and `g_quant_q8`) have run byte-exactly on the gfx1151 emulator.

**Needs a change:** only host-side configuration — an explicit `--memory_bytes` sized against free RAM, a
device string that works when `unique_id` is zero, and the active-wait flag. Plus re-deriving launch
geometry for 40 CUs instead of 64: the split counts and tiles in the geometry work came from card
counters, and per the arm's own non-goals those are re-measured, not ported.

**Must be measured on the real APU before anyone promises a number:** bytes per token (§5), achieved
bandwidth under co-tenancy, and whether the ~18 GiB per-step traffic model holds when the memory system is
shared with another resident model. Strix Halo has no partition, so co-tenancy is not a scheduling
question — it is a bandwidth question, and it is the one that turns a 45 tok/s prediction into 20.
