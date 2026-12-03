# REPORT — arm C (`apu-spanl1-wide-20261203`): fewer issued instructions per byte of KV

Base = arm B (`tools/c2/apu-spanl1-lds-20261203/`, program `bbd1589a3001d31d…`). **Arm C program: `patched_c.llm`, sha256 `324f90c7a2673fa815861043763fd4fcef3667c16d88829bb9bc265dc4234d73`, 5,855,194 B** (arm B: 5,855,563 B). Every number below comes from a committed artifact in this directory: `loom-compile` 0.3.0 `--target=amdgpu:gfx1151` reports (`patched_c.report.json`), `llvm-objdump -d --mcpu=gfx1151` listings parsed by `scripts/isa.py` (`data/{armA,armB,armC}_spanl1.isa.json`), `compile_all_compare.sh` + `all-compare.txt` + `allcmp-per-kernel.txt`, the LDS ladder probes (`lds-ladder-probes.txt`), and the emulator pair run (`bridge-l1-4sess-run.log`, `spanl1-wide-diff.json`).

## 1. Issue cost now (step 1 — arm B, arm A as reference)

Metric as defined in `../apu-attn-readpath-20261203/SPAN_L1.md` §10: issued instructions per **256 B of unique KV** — what one position costs a workgroup (2 planes x 128 B = 32 lanes x 4 B per plane; arm A's three waves issue byte-identical loads for it, defect 2). "fp8->f32 expansion" = the `v_bfi_b32`/`v_perm_b32`/`v_pk_mad_u16` group: on gfx1151 one `vector.extf vector<4xf8E4M3> -> vector<4xf32>` is an f16 detour costing ~19–33 instructions (`patched_a.gfx1151.lst` 0x2548–0x271c is one such group); the loads themselves are 1 instruction each.

| | arm A (deployed) | arm B (`patched_a.llm`) | **arm C (`patched_c.llm`)** |
|---|---|---|---|
| kernel listing, instruction lines | 1,571 | 2,009 | **3,601** |
| entry + prologue + wave-0 staging | 456 | 938 | **3,091** |
| consumer body (the 4-position iteration between the two workgroup barriers) | 782 | 745 | **180** |
| epilogue (`po`/`pl` stores) | 327 | 324 | **328** |
| fp8->f32 expansion instructions (kernel total) | 192 | 192 | **576** |
| KV loads `global_load_b32` / `ds_load_b32` / `ds_load_b128` | 13 / 0 / 0 | 37 / 8 / 0 | **37 / 0 / 8** |
| code bytes | 8,804 | 11,196 | **21,104** |
| **issued instructions per 256 B** (body/4 x 3 waves + staging/16) | **588** | **588** (186x3 + 30) | **300** (45x3 + 165) |
| **bytes moved per issued instruction** | 0.44 | 0.44 | **0.85** (1.96x) |

Read-out: arm B fixed the traffic and the waits but **not** the issue cost — its staging block (482 instructions/page) added back exactly what its consumer body saved (782 -> 745), so 256 B still cost 588 issues; the cause is structural, the three waves convert the same fp8 bytes three times and the conversion, not the load, is the expensive part. Arm C executes it once per workgroup: **588 -> 300**.

## 2. Design choice (step 2)

**(b) `vector.dot4f8` — rejected on the numerics boundary.** It is real on this ISA (`dot4f8<fp8fp8>` -> `v_dot4_f32_fp8_bf8`; probe `fe1_dot4f8` and the whole card documented in `../../../docs/E1-DOT4.md`), but it needs Q `fptrunc`ed to e4m3 and reorders the QK accumulation: the E1 bridge diff records live-region differences (`pm max_abs ≈ 5.5`, the Q-quantization signature) and its measured verdict is "NOT perf-positive … borderline" — neither a no-op nor a win, so the dispatch's "a variant that alters the result is rejected" applies. **(c) is arm B's own shape** (fp8 in LDS, converted per use), so it cannot improve on arm B by construction. **That leaves (a)**, and the DSL decides the rest of it: a `vector.load` type is derived from the view's last dimension, so `view<…x4xf8E4M3>` can only ever yield `vector<4xf8E4M3>` = 4 B/lane — the global side already moves one full 128 B line per request and cannot be widened at all — while `view<…x4xf32>` yields `vector<4xf32>` = **16 B/lane = 512 B per wavefront**, exactly the width candidate (a) asks for. Arm C therefore stages the *converted* f32 KV (16 KiB) instead of the raw fp8 (4 KiB): wave 0 converts once and stores with `ds_store_b128`, the three waves read `vector<4xf32>` (8 `ds_load_b128`, up from 8 `ds_load_b32`). Numerics are untouched because `extf` is a pure function of the fp8 byte — the value a wave would have computed is the value it now loads (proved in §5).

**Against register pressure** (the named hard constraint: arm B 96 VGPR, 0 spills, 16 subgroups/SIMD): **arm C = 80 VGPR, 0 spills** — 16 registers below arm B (56 SGPR vs 64) — because the consumer's live set shrinks from 8 f32 + 8 fp8 registers to 8 f32 registers, the conversion results now dying at the LDS store instead of staying live across the dot. **What it costs is not registers, it is LDS**: 4,096 -> 16,384 B makes `amdgpu.lds` the limiting resource and drops residency to **6 subgroups/SIMD (occupancy 37 %)**. The ladder, measured by recompiling arm B's program with only `%cLDS` changed: 4,096 B -> 16 sg/SIMD (100 %), 8,192 -> 12 (75 %), 12,288 -> 8 (50 %), 16,384 -> 6 (37 %) — so 6,144 B is the most any arm can spend and keep all 16 workgroups, and a full f32 page needs 16,384 B. Arm C buys 1.96x issue efficiency with 62 % of the residency; that trade is exactly what the pre-registered window measures, and §6 names the 8,192 B fallback if it loses.

## 3. Patch (step 3)

`patch_spanl1_wide.py` patches exactly three named sites inside `kernel.def export("g_ink_attn_split_span_l1")` or refuses: **(1)** the kernel-scope buffer block — `%cLDS = index.constant 4096 -> 16384`, `view<2x16x32x4xf8E4M3> -> view<2x16x32x4xf32>`, marker comment; **(2)** the wave-0 staging body in `scf.if %full_pg` — two `vector.extf` added and both `vector.store`s retyped to `vector<4xf32>` (`ds_store_b32 -> ds_store_b128`); **(3)** the consumer `scf.for %j = [%c0 to %c16 step %c4]` load block — 8 fp8 loads + 8 `vector.extf` collapse into 8 `vector<4xf32>` loads with the same value names (`%k4_0..%k4_3`, `%v4_0..%v4_3`), so the four unrolled softmax blocks downstream are byte-for-byte unchanged. The `near`/`boundary` arms keep their direct global fp8 loads + extf exactly as arm B left them (`vector.extf` 12 -> 6, `vector<4xf8E4M3>` 28 -> 12, `kernel.barrier` 2 -> 2, `vector.dotf` 7 -> 7). `patch-refusals.txt` records five invocations verbatim: correct dry-run rc=0; wrong `--expect-sha256` rc=2; already-patched source rc=2 ("`already carries the apu-spanl1-wide-20261203 marker (line 24579); refusing to patch twice`"); arm A's `base.llm` rc=2 ("`site 'workgroup-buffer block' matched 0 times … expected exactly 1`"); a file without the kernel rc=2 ("`0 lines matching the kernel definition, expected 1`"); plus the two in-development refusals that produced the final `CHECKS` table. Re-running the patcher on `patched_c.llm` refuses, so the artifact is reproducible from arm B's file alone.

## 4. ISA delta (step 4 — kernel alone + the whole-program compare)

| | arm A | arm B | **arm C** |
|---|---|---|---|
| vector registers (final / scheduled peak) | 75 / 76 | 96 / 81 | **80 / 79** |
| scalar registers | 38 | 64 | **56** |
| `allocation.spill_count` / `materialized_spill_store_count` | 0 / 0 | 0 / 0 | **0 / 0** |
| `memory.local_bytes` (LDS) | 0 | 4,096 | **16,384** |
| `occupancy_percent` / `resident_subgroups_per_simd` | 100 / 16 | 100 / 16 | **37 / 6** |
| limiting resource | `max_waves` | `max_waves` | **`amdgpu.lds`** |
| `emission.instruction_count` / hsaco bytes | 1,406 / 17,392 | 1,761 / 17,392 | **3,089 / 29,680** |
| `execution_barrier_count` | 0 | 2 | **2** |
| `wait_plan.max_outstanding_before` (`max_drained_count`) | 5 (5) | 32 (5) | **32 (18)** |
| `static_instruction_mix.global_load_count` / bytes | 23 / 204 B | 47 / 300 B | **47 / 300 B** (unchanged vs B) |

Arm B's 96-VGPR ceiling is **not exceeded** (80 VGPR, 0 spills); §2 states what it cost instead. Whole program, the arm-B 135-root compare (`compile_all_compare.sh`): base = arm B's program, combined hsaco `734360 B ceea59db31f5c5cf…` — byte-for-byte the object arm B recorded — vs arm C `742552 B ec1b14227b7407b5…`; `allcmp-per-kernel.txt` (via `scripts/perkernel_cmp.py`): **134/135 kernels identical**, only `g_ink_attn_split_span_l1` differs (11,336 -> 21,268 B). The change is localized.

## 5. Equivalence (step 5 — emulator L1 against **arm B**, not arm A)

`run_pair.sh l1-4sess <arm B program> <arm C program> spanl1-wide` (`bridge-l1-4sess-run.log`: base hsaco 13,296 B `8091151bba217362…`, variant 13,296 B `e7954ad1a35bde24…`, `harness: ok kernel=g_ink_attn_split_span_l1 grid=[4,8,256] block=[96,1,1] args=14` on both sides), then `check_split_diff.py` -> `spanl1-wide-diff.json`:

```
"pass": true    "hsaco_cmp": "differ"    "spans_spec": [[1,2000,0,0],[1,3000,0,1],[1,1,0,2],[1,1100,0,3]]
  pm  24576 elements  live  15504  bitwise_equal  15504  differing 0  max_abs 0.0   ok true
  pl  24576 elements  live  15504  bitwise_equal  15504  differing 0  max_abs 0.0   ok true
  po 3145728 elements live 1984512 bitwise_equal 1984512 differing 0  max_abs 0.0   ok true
```

`pass: true`, `max_abs = 0.0` on all three arrays — bitwise equal, not merely within tolerance (raw `pm/pl/po` sha256s match across the two workdirs: `b59278b8a7382394…`, `4bb5036c978dd6f8…`, `4fc5689440f70032…`). The shape covers the full-page arm (spans 2,000 / 3,000 / 1,100 -> `s_eff` 251 / 256 / 138) plus the 1-token boundary span, i.e. both the patched and the untouched arms of the kernel. What stays unproven, stated plainly: the bridge runs the **gfx1201** codegen, so it certifies IR semantics and not the gfx1151 codegen (the same gap arm B's report carries); for arm C no gap is expected because the f32 values are identical by construction — the `extf` moved, it did not change.

## 6. Risks

1. **Occupancy 100 % -> 37 %** is the dominant risk: 6 vs 16 subgroups/SIMD leaves fewer waves to hide the remaining global-load latency, so the 1.96x issue win can be cancelled. Measured but unimplemented fallback: the same patch at 8,192 B (f32 for K, V read directly as arm A did) -> 12 sg/SIMD (75 %), or two 8-position f32 half-pages; the window decides which arm to carry forward.
2. **Static code size doubles** (2,009 -> 3,601 lines, 11,196 -> 21,104 B) because the staging loop is unrolled with a conversion in every slot — an instruction-cache footprint risk the same window measures.
3. **No window was run here** (per the dispatch). `PLAN.md` (v3) is the pre-registration; the gate is arm B's `gate_spanl1.py` (unchanged, selftest 14/14) reading a `plan.json` instantiated from that file before the first request.
4. `check_split_diff.py` writes its json correctly and then dies formatting `p99_abs=None` when nothing differs (`TypeError`, line 298) — worked around by reading the json; filed as investigation `a95f6ed1-e500-4a11-8a5a-f15246dbcd95`.

## Revision

```
1bcc480 arm C (apu-spanl1-wide-20261203): f32 KV in LDS to attack defect 3 on top of arm B
```
(The reporting edit that pasted this line is committed on top of it.)

## Friction

- **Unclear directions:** candidate (a) offers "`vector<16xf8E4M3>` or four adjacent 4 B lanes per lane" — the DSL derives the vector type from the view's last dimension, so `vector<16xf8E4M3>` is not expressible on a `view<…x4xf8E4M3>`; which spelling was meant had to be derived, not read.
- **Surprising defaults:** `loom-compile` prints `amdgpu.lds.pool_units = 131072` while the residency ladder it computes is built on 98,304 usable bytes (4 KiB -> tier 16, 8 KiB -> 12, 12 KiB -> 8, 16 KiB -> 6); the only way to learn the real ceiling was to compile four LDS sizes and read four reports.
- **Missing tooling:** (i) no per-kernel hash tool — arm B's `allcmp-per-kernel.txt` has no generating script and `roc-obj-extract` rejects loom's combined object, so `scripts/perkernel_cmp.py` was written; (ii) `compile_all_compare.sh` exists per-window instead of once in `tools/c2/`; (iii) `check_split_diff.py` crashes on `p99_abs=None` (investigation `a95f6ed1-e500-4a11-8a5a-f15246dbcd95`); (iv) `run_pair.sh` is not executable (`-rw-rw-r--`) and only runs via `bash`.
