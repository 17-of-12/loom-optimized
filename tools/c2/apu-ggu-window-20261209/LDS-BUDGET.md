# LDS budget on gfx1151 — the ceiling, and the exact shortfall for a second K-tile

Lane: `tools/c2/apu-ggu-tile2-20261209` (target kernel `g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i`).
Step 5 of the task: *"if LDS cannot hold two tiles, compute the exact shortfall in bytes and stop
there; a named budget wall is a result."* It cannot. The shortfall is **4,096 bytes**.

## 1. The measurement method (why this is a ceiling and not an opinion)

`work/lds_probe.py` takes the deployed kernel body verbatim (`work/base-kernel.loom`, the
567-line kernel extracted from the linked program, SHA-pinned in `work/base-spec.json`) and
rewrites only the three `buffer.alloca<workgroup>` byte counts to a target total. The body is
byte-identical otherwise, so the register allocation is pinned at 40 SGPR / 152 VGPR and only the
LDS row of the residency table moves. Each program is compiled with

```
/home/austinsr/loom-0.3.0/.venv/bin/loom-compile --target=amdgpu:gfx1151 --report-format json
```

and `probe/<target>.report.json` is kept next to `probe/<target>.loom` / `.hsaco`. The
`amdgpu.lds` row reports `pool_units` (the pool an occupancy domain offers),
`rounded_units` (what the allocation costs at the pool's 1,024-byte granularity) and
`independent_tier` (subgroups per SIMD that allocation permits).

## 2. Result

| probed LDS / workgroup | compile status | `pool_units` | `independent_tier` | subgroups/SIMD | occupancy |
|---|---|---|---|---|---|
| 36,864 (deployed) | OK | 131,072 | 6 | 6 | 37.5 % |
| 55,296 | OK | 131,072 | 4 | 4 | 25.0 % |
| **65,536** | **OK** | 131,072 | 4 | 4 | 25.0 % |
| **65,552** | **FAILED_PRECONDITION (code 9, backend `amdgpu-hal`, `entries.count = 0`)** | — | — | — | — |

**The per-workgroup LDS ceiling on gfx1151 is 65,536 bytes (64 KiB) = exactly half of the
131,072-byte occupancy-domain pool.** 65,536 B compiles; 65,552 B (+16 B, one granularity step)
is rejected before codegen (`status.code = 9`, no entries). The tier law the reports follow is
`subgroups_per_SIMD = min(16, floor(131072 / rounded_lds_bytes) / subgroups_per_workgroup ×
subgroups_per_workgroup)` — verified on all three compiles: 36,864 → floor 3 workgroups → 6
subgroups/SIMD (3 workgroups × 8 subgroups ÷ 4 SIMDs); 55,296 and 65,536 → 2 workgroups → 4
subgroups/SIMD. `reduction_units_to_next_better_tier` confirms the tier-6/tier-4 boundary sits at
43,008 B (55,296 − 12,288 and 65,536 − 22,528 both land on it) and the tier-8 boundary at 32,768 B
(36,864 − 4,096). The `amdgpu.workgroup_slots` fixed limit is 16 and never binds here.

## 3. What two K-tiles would cost, and by how much they miss

Staged bytes for a workgroup tile follow the deployed layout rule — every staged row is
`K + 8` f16 wide (the +8 padding that `docs/50` row 66 proved load-bearing) — and the fused
kernel stages one A-tile of `M` rows plus one weight tile per gemm (`G = 2`: gate and up), each
`N` rows:

```
staged_bytes(M, N, K) = 2 · (M + G·N) · (K + 8)
```

| shape (M, N, K) | staged bytes | fits 65,536? | v_wmma / wave / iteration | LDS bytes per v_wmma |
|---|---|---|---|---|
| 128, 64, 64 — **deployed** | **36,864** | yes (tier 6) | 32 (measured) | 1,152 |
| 128, 64, **128** — two K-tiles | **69,632** | **no — 4,096 B over** | 64 | 1,088 |
| 128, 128, 64 | 55,296 | yes (tier 4) | 64 | 864 |
| 256, 64, 64 | 55,296 | yes (tier 4) | 64 | 864 |
| 256, 128, 64 | 73,728 | no (8,192 B over) | 128 | 576 |
| 128, 96, 64 | 66,080 | no (544 B over) | 48 | 1,376 |
| 128, 64, 120 | 65,536 | exactly at the ceiling, but 2304 / 120 = 19.2 — K must divide K_total | 64 | 1,024 |
| 128, 64, 96 | 53,248 | yes | 48 | 1,109 |

Two facts fall out of the table:

1. **The named lever ("stage two K-tiles") is exactly 4,096 bytes too big.** The padded-row rule
   charges 8 f16 per staged row and the fused kernel stages `M + 2N = 256` rows, so the padding
   alone costs 4,096 B — precisely the excess. Halving the padding to the minimum legal 1,024-byte
   granularity cannot recover it; only abandoning the padding rule could, and `docs/50` row 66
   retired that option (-50.6 % prefill, 24/24, p ≈ 6e-8).
2. **Doubling K is nearly ratio-neutral while doubling an output axis is not.** LDS bytes per
   v_wmma goes 1,152 → 1,088 (+5.6 %) for K×2 but 1,152 → 864 (+33 %) for M×2 or N×2 at the same
   64 v_wmma per iteration. The A/B reuse the kernel already exploits (each A fragment feeds 4
   v_wmma, each B fragment feeds 2) is what sets this ratio, and K does not enter it.

That is why the variant built in this lane is **M=128, N=128, K=64** (55,296 B, 64 v_wmma per
iteration) — the largest legal shape on the 256-thread family grid that reaches the task's 64
WMMA-per-iteration target — with the reason documented here rather than a silently-dropped
requirement. The sibling evidence agrees: the same program ships `g_gemm_bf16_store_m256`
(M=256, N=128, one gemm, 64 v_wmma, 393 lines) but the *fused* ggu family ships only
`_m128i` and `_s64i` — with two gemms the weight staging doubles and M=256/N=128 needs 73,728 B.
The LDS ceiling, not a generator gap, is why no `ggu ... _m256i` exists.

## 4. Cost of the substitution, stated up front

55,296 B costs the LDS tier: 6 → 4 subgroups per SIMD (37.5 % → 25 % occupancy). The emulator
counts dispatched instructions and is blind to occupancy, so a variant win here is an
*instruction-count* result, not a cycle-count result, and the verdict must say so.
