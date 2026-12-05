# REPORT — apu-far-port-20261205 · arm F = our program + the ported `far` kernel

Task `docs/PREFILL-PLAN-20261205.md` (commit `6b4a1ea`). Candidate: `work/arm_f.llm` — **sha256 `146a8b5418ecc65cedb4760af2e4ce04aa1e2690a273245e4c8ae77d3bb6b355`**, 5,909,065 B, 84,390 lines, from `work/patch_arm_f.py` (24-line edit manifest: `work/build_manifest.txt`; a rebuild to another path is byte-identical). Sources re-hashed, matching the task's values: ours `4632583b80b36cfe…2fb315ef`, ref `a0c2d09a893c3bb5…adc1fc5`. Status: **compile pre-gate measured, L1 partially executed, card window registered but not run.**

## Donor

`g_ink_attention_flash2_far`, ref.llm:1004-1590, f16 KV at `pos_bytes 2048`, launched with `g_ink_far_zero` (ref.llm:52672) at ref.llm:69437-69439 immediately before ts2. 768 lanes = 8 subtiles x 16 query rows sharing one staged KV tile (8x amortisation of load -> `extf` -> `ds_store` -> barrier -> fragment -> MMA), K-loader waves 0-7 / V-loader waves 8-15, no bias, mask or sink inside the loop, `cFAR_MIN = 1056` (ref.llm:1069): far covers keys below `((pos - 1024) / 32) * 32`.

Deliberately not imported: the donor's f16 relative-bias staging and f16 numerics (+70 % reasoning trajectory for zero speed, `apu-d-numerics-20261204`). Arm D's bias change is not part of arm F — the near band keeps our f32 `dotf` bias.

## Adaptation (A1 — fp8 KV instead of the donor's f16)

* The five constants that are the whole arithmetic of `@g_kv_offset8` (`bytes = plane_slot * pos_bytes + head * 128 + dim`) are halved — our arena is e4m3 (1 B/dim), the donor's was f16 (2 B/dim): `pos_bytes 2048->1024`, `page_bytes 32768->16384`, `c256_o 256->128`, `c16_o 16->8`, `c128_o 128->64`. The donor hoists the page map instead of calling `@g_kv_offset8`, so the constants are edited in place rather than replaced by a call.
* The four arena reads become `view<8xf8E4M3>` + `vector.load` + `vector.extf` -> `vector<8xf16>`, keeping the donor's SSA names, so the f16 LDS staging, the fragments and the MMAs downstream are untouched.
* **ts2** = arm A's body + the donor's launch signature (`+ %far_m/%far_l/%far_end`), the donor's far-end read (`%key_low = scf.select %use_window, %window_start, %far_pos`) and the `has_far_init` merge prologue, which at `far_end == 0` reproduces arm A's `%sink_raw`, `%one_init`, `%init` and `%l_init` bit-identically. The rdna4 ts2 gains the three arguments on its launch line so `template.decl` and both `template.def`s keep one arity (STRUCTURE/013).
* **Driver**: the donor's far allocas (5 lines) after each `%fb_ml` alloca in both command bodies, and `kernel.launch @g_ink_far_zero` + `@g_ink_attention_flash2_far` in front of **all 16 ts2 apply sites (8 global slots x 2 loop passes)**; each far launch's q/info/tiles/origins/arena/out arguments are read off the ts2 site it precedes, so the pair provably addresses the same slot.
* **Refusal demonstrated**: `patch_arm_f.py --ours … --ref … --selftest` -> **`selftest PASS (11 cases)`** (`work/selftest.txt`): 10 single-line mutations — renamed ts2 header, missing apply site, wrong apply types, missing rdna4 template.def, rdna4 launch line missing `%a14`, missing `%fb_ml` alloca, renamed far header, missing far_zero kernel, a `%pos_bytes` that is neither 2048 nor 1024, inputs swapped — each refused with the message that names the site, plus the unmutated pair building.

## Compile pre-gate (measured before any card time — `work/compile.sh`, `work/compare.py`)

| kernel | instr | code B | vvalu | salu | MMA | VGPR (rounded) | LDS B | spills | occ | wgs/SIMD |
|---|---|---|---|---|---|---|---|---|---|---|
| far — donor (ref.llm) | 1,864 | 11,108 | 978 | 222 | 32 | 200 (216) | 18,944 | 0 | 43 % | 7 |
| far — arm F | 2,160 | 13,712 | 1,295 | 252 | 32 | 238 (240) | 18,944 | 0 | **37 %** | 6 |
| ts2 — arm A | 6,462 | 38,544 | 3,697 | 689 | 48 | 249 (264) | 18,944 | 0 | 31 % | 5 |
| ts2 — arm F | 6,716 | 39,736 | 3,787 | 726 | 48 | 254 (264) | 18,944 | 0 | 31 % | 5 |

Gate vs the plan: instructions 1,900-2,300 -> **2,160 pass**; <= 6 loop bodies -> **2 pass**; 0 spills -> **0 pass**; occupancy ~43 % -> **37 %, miss**: the `extf` chain costs 38 VGPR over the donor (238 vs 200), which rounds to the 240 tier and drops one resident subgroup (6 vs 7), while the 8x staging amortisation the diagnosis is about stays intact. ts2 moves +254 instructions (+3.9 %) for the merge prologue at the same occupancy tier and LDS. Target `amdgpu:gfx1151`, loom-compile 0.3.0.

**Siblings** (`work/compile-f/ALL-COMPARE.txt`, pasted in full there): 135 shared roots, **134 byte-identical**, **1 different** — `g_ink_attention_flash2_ts2`, the intended one — plus 2 new roots (`g_ink_attention_flash2_far`, `g_ink_far_zero`), 0 missing, 0 failed compiles (135 ok on arm A; 135 ok + 2 seeded on arm F). `swa` 7,815 B, `partial` 9,806 B, `partial_swa` 7,825 B hash identical on both sides. Whole-program objects: arm A 730,264 B `3259a4828d02402d…` — identical to the artifact the arm-D window recorded for arm A, which cross-validates this toolchain against theirs; arm F 746,840 B `cc21c5658481ea73…`.

## L1 (emulator)

Executed — `g_ink_far_zero`, the first link of the `far_zero -> far -> ts2-merge -> read` chain, on `/home/austinsr/rocjitsu-venus` (R9700/gfx1201 preset, 32 CUS, wave32, 64 KB LDS) through `lean-kernel/scripts/rocjitsu-qual/loom-bridge` (`harness` + `spec.json`); kernel built from `arm_f.llm --target=amdgpu:gfx1201 --root=@g_ink_far_zero` (9,176 B, `76bfe60f3cf1c190…`). Specs and run logs: `work/l1-emu/`, collated in `work/l1-emu/L1-far-zero.log`.

| case | spec | expectation | result |
|---|---|---|---|
| correct | grid [2,1,1] x 256, tokens=300, `far_end` 1,200 B pre-filled 0xFF | all 300 i32 words == 0 | **PASS** (0 nonzero words) |
| control: under-launched grid | grid [1,1,1] x 256, tokens=300 | must fail: words 256-299 keep the fill | **fails as required** (44 nonzero words, exactly 256-299) |
| control: wrong entry symbol | `g_ink_far_zro` | must fail: the symbol the driver launches must exist | **fails as required** (rc=2 `entry_not_found`, nothing written) |

Outstanding: the `far` and `ts2-merge` links need a reduced-shape program (the production arena is 34.691 GiB against 29.9 GiB of emulated memory) plus the `far_end` oracle for `far` and the `att` byte-identity check against arm A at `far_end == 0`; the remaining controls (wrong page map, the 1056/1024/32 off-by-one) belong to those links — the generator refuses a wrong page map at build time (the A1 constant mutation), the strongest form of that control but not the runtime one. The sibling prefill windows (gemm, port-D) shipped compile-level evidence with no emulator harness at all, so this exceeds their bar while still not completing the chain.

## Plan

`PLAN.md` is committed and **not run**: single-row 126k TTFT, cap0 deck, `max_tokens 4`, two warm rounds plus three position-aligned measured pairs per arm, gate **median(TTFT_F / TTFT_A) <= 0.85** (>= 15 %). Registered gaps: arm F derives from arm A while production serves arm B (`bbd1589a`), so promotion needs a re-base or a second pair; `gate.py` must be committed before the first run.

## Deploy-time risks

* **Device memory moves** (three new global allocas per command): the served-context admission at **4x196,608 must be re-run** before serving — a program that fits at 4 rows without them can stop fitting with them, and that failure mode is a launch-time OOM, not a compile error.
* **`far_zero` must precede `far` every epoch**, including a cached-prefix extension (68k base + delta), not only cold prefill: `far` trusts `far_end` rather than recomputing it, so a deploy that reorders or drops one changes results silently.
* **Occupancy** on far is 37 % vs the donor's 43 % — read the gate against this number; if the window lands under 15 % the first suspect is the register tier, not the algorithm.
* **Emulated vs silicon**: the L1 evidence is a gfx1201 build of the same source; the card window and all 273 hsacos plus both combined objects are gfx1151.
* **Arm-B gap**: arm F is arm A + far. If arm B (LDS-staged, deployed) is the incumbent, the 1.55x gap being closed may not be the one production currently has.

## Friction

* **Unclear directions:** the task names the generator `work/patch_arm_f.py` while the session had created `work/build_arm_f.py` (renamed, internal tags fixed); "the same 135-root compare" versus a patched program with 137 roots (read as 135 shared + 2 new, which is what is reported); the plan attributes "4 loop bodies" to the donor, whose source contains 2 `scf.for` loops (arm F: 2, gate <= 6) — reported as measured, not reconciled.
* **Surprising defaults:** `apu-spanl1-lds-20261203/compile_all_compare.sh` builds its root list from the union of both programs, so a patched program that *adds* kernels cannot be compared pairwise — the base side dies with `root symbol '@g_ink_attention_flash2_far' was not found` and the attribution parser (which greps `export '…'`) reports "failure not attributable to a kernel". Worked around with per-kernel compiles plus two single-file self-pair runs; the D-style pairwise `all-compare.txt` only works when the patch adds no roots.
* **Missing tooling:** no per-kernel compare script was published by the earlier windows (arm D shipped one combined `all-compare.txt`), so `work/compare.py` was written here; no emulator fixture generator exists for the far/ts2 family (only combine / swa / slot_copy) and no gfx1151 harness is built on venus — hence L1 covers the `far_zero` link only. Nothing else applies.
