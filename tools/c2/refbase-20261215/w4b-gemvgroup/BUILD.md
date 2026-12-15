# BUILD — W4-B gemv group fusion on our monolith (both arms)

Date: 2026-12-15. Lane W4-B (implement-qwen4). No card, no service, no git commit.
Work dir: `tools/c2/refbase-20261215/w4b-gemvgroup/` (all writes confined here).

## Inputs (read-only)

| file | sha256 | lines |
|---|---|---|
| `/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom` (pristine monolith) | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | 83,582 |

## Outputs

| file | sha256 | lines/bytes |
|---|---|---|
| `casper-deployed.w4b.loom` (patched monolith, deploy candidate) | `3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618` | 84,515 |
| `w4b.patch` (unified diff vs pristine) | `2782cf97051a6d0a0d2a84f33d22c4d0bc5a89cb6bcfed0a9f62545c795aeccc` | 3,169 |
| `mkw4b.py` (generator; deterministic — rerun reproduces the patched file byte-identically) | `7ce83cf4dd44b32164fcca262936351082baa5f8a24e3c197a7dda69507b1066` | — |
| `attngrp8_standalone.loom` (kernel + helpers only, compile-iteration copy) | `e50ee68594fa55bff2e5b3f87bbdd08abb0e962d58458a1516ce0bd569038c6a` | — |
| `build/attngrp8.hsaco` (fused kernel from patched monolith) | `714f50f1fe66e42fcf186bf6caba543ebc897723b30462a8a58c8ca203e5f9c4` | 13,296 B |
| `build/attngrp8_standalone.hsaco` (fused kernel from standalone copy) | `714f50f1fe66e42fcf186bf6caba543ebc897723b30462a8a58c8ca203e5f9c4` | 13,296 B — **byte-identical to the in-monolith artifact** |
| `build/base_mv_t4.hsaco` (untouched t4 kernel from pristine) | `286c2e24a2475523cc5918e88f54bd86ff2271aef18a8162b066080e8b144fc1` | 9,200 B |
| `build/base_bf16.hsaco` (untouched bf16 kernel from pristine) | `0286f867e287d3278d9205ca0d8b83ada8635e39484b18ac8e5703a2496456ef` | 9,184 B |

Patch size: −256 lines removed, +1,189 added, 294 hunks. 293 hunks inside `@llm_advance`
(pristine lines 50837–66598); the one outside is the fused kernel definition insertion at
pristine line 19424. `@llm_verify` (the second unrolled decode copy, pristine :66599+) is
byte-identical to the pristine file — not touched by this patch.

## Build chain

```bash
cd /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w4b-gemvgroup
timeout 120 python3 mkw4b.py                    # generator: pristine -> patched + standalone
# compile evidence (root-scoped; whole file is parse+typechecked — dispatch-site type errors
# surface here even though only the root kernel is emitted):
timeout 600 /home/austinsr/loom-0.3.0/.venv/bin/loom-compile casper-deployed.w4b.loom \
  --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@g_ink_attngrp8_t4_q8_r1 \
  --output=build/attngrp8.hsaco --compile-report=details \
  --compile-report-output=build/attngrp8.report.json          # exit 0, status OK
# same for --root=@g_mv_q8_0_k2304_t4_q8_r1 and --root=@g_ink_bf16_proj from the patched file
# (both exit 0; their hsaco are byte-identical to the pristine-file compiles — kernels untouched)
```

Unrooted compile is rejected by design on this module
(`error [COMPILE/REQUEST]: unrooted module has mixed default entry categories; select roots
explicitly`), so root-scoped compiles are the compile mode for this monolith — the same mode
`i2-ourcompile` used.

## Metrics (gfx1201, loom-compile 0.3.0; reports in `build/*.report.json`)

| kernel | hsaco B | VGPR final/peak | SGPR final/peak | occ % | limiting | LDS B | instrs | v_dot4 | wmma | spills |
|---|---|---|---|---|---|---|---|---|---|---|
| base `g_mv_q8_0_k2304_t4_q8_r1` (pristine) | 9,200 | 56/57 | 30/32 | 100 | max_waves | 48 | 548 | 32 | 0 | 0 |
| base `g_ink_bf16_proj` (pristine) | 9,184 | 68/69 | 20/25 | 100 | max_waves | 12 | 347 | 0 | 0 | 0 |
| **fused `g_ink_attngrp8_t4_q8_r1` (both arms)** | **13,296** | **68/69** | **56/59** | **100** | **max_waves** | **60** | **988** | **32** | **0** | **0** |
| W2-F 5-tensor proto (reference) | 9,208 | 56/57 | 36/46 | 100 | max_waves | 48 | 589 | 32 | 0 | 0 |

- VGPR rounded tier (granularity 24): 72 for base t4, base bf16, fused, and the W2-F proto
  alike (`residency_constraints` rows) — the fused kernel adds **no** rounded-VGPR pressure.
- SGPR 56 (vs 30/20) from the 24 launch arguments; still inside the 128-granularity tier.
- Spills: `allocation_spill_count = 0`, `private_memory_count = 0` for fused and for every
  base. `spill_traffic_lowering_count = 1` appears identically in all four reports (a lowering
  artifact of the toolchain, not a regression).
- `v_dot4` count 32 in fused == base t4: the q8 inner loop is instruction-for-instruction the
  t4 kernel's (see EQUIV.md). Instruction delta vs the two bases (548+347=895): +93 static
  instructions = tensor selectors + arm branch + token-band glue; per *visit* this replaces
  5×548 + 347 = 3,087 static instructions of body across 6–8 launches with one 988-instruction
  body, and (the actual win) 6–8 dispatches with 1.

## Launch census (verified by count, pristine vs patched, `@llm_advance`)

| | pristine | patched |
|---|---|---|
| `g_mv_q8_0_k2304_t4_q8_r1` launches | 240 (5 × 48 visits) | 0 |
| `g_ink_bf16_proj` launches | 64 (48 sink + 16 conv) | 64, all wrapped in `scf.if %w4sep_N` |
| `g_ink_attngrp8_t4_q8_r1` fused launches | — | 48 |
| fusible → fused | 304 | 48 (Δ = −256, matches W2-F's 1982 − 256 = 1726) |

Structural checks (all pass): 48/48 fused launches sit in the `else` branch of `scf.if %single`
inside the `t ≤ 4` band — exactly the control context the five replaced t4 launches occupied
(`%gemm` = t ≥ 64 is false throughout 2 ≤ t ≤ 4, so the band condition is t-based only);
56 wrappers = 48 sink + 8 conv (the 8 FULL visits); 0 leftover t4 launches in `@llm_advance`.