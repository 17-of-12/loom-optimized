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

**Falsified on 2026-11-30, and by more than the assumed input explains.** Measured on balthasar (single
session, warm): **25.8 tok/s at ~10K tokens** where this table predicted 45-50, and **7.06 tok/s at 126,839
tokens** where it predicted 30-34. Implied effective bandwidth is ~250 GB/s at 10K — the LPDDR5X ceiling, so
the model is right at shallow depth — but ~76 GB/s at 127K, which the traffic model cannot produce. The
balance of the step time at depth is attention work per token, and on gfx1151 the e4m3 conversion is software
(`v_cvt_pk_f32_fp8_e32` is RDNA4-only; the gfx1151 build emits ~96 `v_bfi_b32` + 72 `v_perm_b32` per site).

That corrects this document's own earlier judgement that the software conversion was "extra VALU next to
18 GiB of traffic". At 10K it is; at 127K it is not. Measurement detail and the falsification test (f16-KV and
int8-KV builds at depth) are in `STRIX-HALO-BALTHASAR.md` §2b. What survives from the model: decode at
shallow depth is bandwidth-bound at the ceiling, the capacity direction, and the 2.5x-vs-card order of
magnitude at moderate depth.

**Original predictions, retained as the pre-registered falsifiable form.** What is not in doubt is the direction: the APU trades roughly 2.5x decode speed for about 4x the
memory, which buys resident depth rather than throughput.

## 5. Bytes per token: 16 KiB is the admission rate, the footprint is about half

Three figures for KV cost per token circulate in this repo. One measurement table settles which is right.

`docs/FP8-RESULTS.md:74-82` records, for a **single** run of four rows at 193,140 tokens each, a total of
**24.91 GiB retained committed**, of which **2.18 GiB is workspace** and **0.07 GiB storage**. Subtracting
the weights leaves the KV:

| term | value |
|---|---|
| resident tokens | 4 x 193,140 = 772,560 |
| retained committed | 26.75e9 B |
| less weights (16.19-16.40 GiB) | -17.4 to -17.6e9 B |
| less workspace 2.18 GiB, storage 0.07 GiB | -2.42e9 B |
| **KV** | **6.26-6.47 GiB** |
| **per token** | **8,700-8,992 B = 8.5-8.8 KiB** |

That is **4 full-attention layers x 2,048 B = 8,192 B**, plus rounding — not the 16,384 B that
`MODEL-GEOMETRY.md:92` and `RESULTS.md:610` state.

**The measured total excludes the 16 KiB figure on its own, without depending on the weights estimate.**
The same run accounts 27.16 GiB in total, of which 16.19 GiB is weights and 0.07 GiB storage. Workspace plus
KV therefore cannot exceed 10.9 GiB, and with the separately stated 2.18 GiB of workspace the KV ceiling is
**8.72 GiB = 11.8 KiB/token**. A 16 KiB/token footprint would need 11.79 GiB and would push the total to
30.2 GiB — above the 28 GiB pool it ran in. So retention is at most ~12 KiB/token, and the best estimate from
the subtraction is 8.5-8.8 KiB.

Both numbers are then self-consistent for different purposes: **16 KiB/token is the admission rate the pool
charges**, and the deployed storage is about half that, which is why four 193K rows fit with headroom rather
than by luck. Whether the residual ~0.5 KiB/token above four layers is a partial plane or accounting
rounding is not resolved by this table; the 32K-versus-124K slope settles it, and nothing here depends on
that answer.

**Cross-check, independent of the subtraction.** The engine's own admission formula is
`28 GiB / 1,835,008 capacity tokens = 16,384 B/token` (`FP8-RESULTS.md:63`) — exactly the 16 KiB figure,
i.e. the pool deliberately admits at 1.8x the measured cost. That is why four 193K rows fit in a 28 GiB pool
with 27.16 GiB accounted instead of overflowing.

**What this changes.** Row slabs for the shapes we deploy, at the measured 8.8 KiB:

| shape | KV at 8.8 KiB (measured) | at 16 KiB (documented) |
|---|---|---|
| 4 x 124,416 | 4.17 GiB | 7.59 GiB |
| 4 x 193,140 | 6.47 GiB | 11.79 GiB |

So the 4x124K commit is ~16.19 + 0.14 + 4.1 + 4.17 = **24.6 GiB**, against the card's ~25.6 GiB measured.
The corrected model lands within 4 % of the card; the documented one overshoots by 3 GiB.

**Residual uncertainty, named.** The subtraction depends on which weights figure is right (16.19 or 16.40
GiB, a 0.28 KiB/token swing) and on there being no other retained component. The experiment that removes
both: one session at 32K and one at 124K, read the pool's accounted bytes after each, and take the slope.
Until then, size pools from the card's measured commit rather than from any per-token figure, and treat
16 KiB/token as the ingress admission rate, which is what the engine actually uses it for.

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
