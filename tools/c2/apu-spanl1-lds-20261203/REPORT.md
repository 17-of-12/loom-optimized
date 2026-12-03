# REPORT — apu-spanl1-lds-20261203 · `g_ink_attn_split_span_l1` stops fetching the same KV line three times

Window `tools/c2/apu-spanl1-lds-20261203` · host venus (`austinsr-Venus-series`) · 2026-12-03 · compiler `/home/austinsr/loom-0.3.0/.venv/bin/loom-compile`, target `amdgpu:gfx1151`; disassembler `/home/austinsr/rocjitsu-venus/rocm-prefix/rocm/lib/llvm/bin/llvm-objdump -d --mcpu=gfx1151`.
**All three handed-over defects confirmed · shape (a) implemented · kernel and whole program compiled · L1 equivalence PROVEN on the emulator (every output byte identical) · NOT deployed — `PLAN.md` is the pre-registered measurement a later window runs.**

## 1. Defects verified

`base.llm` **is** the deployed program: `sha256 4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef` (83,683 lines vs the 83,682 quoted — same hash, so a line-count convention). Its single-root compile `base_spanl1.hsa` (17,392 B) disassembles to `base_spanl1.gfx1151.lst`, **byte-identical to the readpath window's `../apu-attn-readpath-20261203/span_l1.gfx1151.lst`** except the `llvm-objdump` header line — the audited listing reproduces, so every number below is measured here, not quoted.

| # | claim | measured | verdict |
|---|---|---|---|
| 1 | **MLP = 1**: `s_waitcnt vmcnt(0)` 1–4 instructions after every KV `global_load_b32`, at `0x1A10 0x1BC8 0x1D80 0x1F38 0x2150 0x2308 0x24C0 0x2678` | the arm's 8 KV loads — K `0x1a08 0x1ba8 0x1d60 0x1f18`, V `0x2148 0x22e8 0x24a0 0x2658` — each have `s_waitcnt vmcnt(0)` **+1 or +5** instructions later. Correction: the eight quoted offsets are the *wait* addresses, 8–32 B past the loads they name; substance exact. Control: the 5 `b128` q/r loads at `0x10f4–0x1134` *are* staggered (`vmcnt(4)…(0)`) — the backend batches where the IR groups | **confirmed** (offset correction noted) |
| 2 | **3× duplicate fetch**: all three waves issue byte-identical KV addresses; `%hd = kh*3+wave` feeds only q/r | every use of the wave id `v5 = v0>>5` is `0x1070` (`v_mad_u32_u24 v7, s3, 3, v5` = `%hd`), `0x10bc`, `0x10fc` (q/r/rel-bias) and `0x3154`, `0x31fc` (outputs); the KV address registers `v[46:47]` (K), `v[40:41]`/`v[42:43]` (V) never contain `v5` | **confirmed** — 3 requests per 128 B line, 2 stalls buy nothing |
| 3 | **4 B/lane**: KV loads are `global_load_b32`; ~192 of 1,571 instructions are the fp8→f32 expansion | 13 `global_load_b32` (+9 `b128`, +1 `b64`; report `global_load_byte_count` 204); expansion = 96 `v_bfi_b32` + 72 `v_perm_b32` + 24 `v_pk_mad_u16` = **exactly 192** of 1,571 | **confirmed exactly** |

## 2. Design — shape (a); why not (b)

**(a) is the sibling's staging grafted onto the hot arm and nothing else**: a 4,096 B workgroup buffer `view<2x16x32x4xf8E4M3>` (2 planes × 16 positions × 32 lanes × 4 B — the sibling's exact type, `:23429`), a wave-0-only write loop (`index.cmp eq, %wave, %c0`, sibling `:23539`) with `pipeline(%c16)`, `kernel.barrier<workgroup>` after it, and the arm's eight `vector.load %kc*/%vc*[…] : view<8x32x4xf8E4M3>` retargeted to `%ldsv[plane, j, %lane, %c0]`. On the three axes the task named: *LDS* — the patched compile reports `local_bytes 4,096`, `required_tier 1 / best_tier 16 / current_tier 16`, `launchable true`, `limiting_resource: max_waves` unchanged, i.e. the page is free space exactly as the sibling's is; *registers* — +21 VGPR (75 → 96, peak live 81, `spill_count 0`, still 16 subgroups/SIMD, occupancy 100 %), which is the ceiling the 16-subgroup budget allows, so it fits but consumes all headroom; *barriers* — 2 per 16-position page (the sibling's one, plus a trailing one it lacks, required because one buffer cannot be rewritten while waves 1–2 still read it). It also delivers readpath §11.1 for free: `wait_plan.max_outstanding_before` 5 → 32.

**Shape (b) is not better and is riskier.** LDS cannot discriminate — a 16-position page is 4,096 B however it is written and a 3-way split gives each wave 1,365 B (not a multiple of the 128 B the lanes need), so both shapes want the same buffer and the same 2 barriers. The real difference is codegen risk: (a) is a literal port of IR that already ships, and §4 shows the patched staging block reproduces the sibling's codegen shape exactly (32 `global_load_b32` with a `vmcnt(31)…(0)` ladder + 32 `ds_store_b32` at `offset:0/128/…/3072`, `2048/2176/…`) — the strongest available proof the *consumer* is untouched. (b) needs addressing no kernel in the program uses (a `view<8x96x4xf8E4M3>` wave-sliced re-index, readpath §11.2) and uneven 11/11/10 work per wave; it would free ~11 live VGPRs but 96 already fits, so it buys nothing today. (b) — or double-buffering — is the correct **follow-up** if wave 0's staging proves to be the critical path (96 memory ops on wave 0 vs 32 on the others), and shipping (a) first leaves defect 3 untouched so a moved step time is attributable.

## 3. Patch

`patch_spanl1_lds.py SRC.loom DST.loom [--expect-sha256 SHA] [--dry-run]` locates the kernel by `kernel.def`, checks every site count and refuses (exit 2, nothing written) otherwise. Output for `base.llm → patched_a.llm`:

```
# base.llm  sha256 4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef  (83683 lines)
# region  L24541..L24842 (302 lines) -> 303 lines
  L24577: insert LDS buffer after `%scale4` (4 lines)
  L24691: insert wave-0 KV staging + barrier in `scf.if %full_pg` (16 lines)
  L24692..24731: 40 load lines -> 20 (8 global KV loads retargeted to %ldsv, 16 view lines dropped)
  L24789: insert trailing barrier before `scf.yield %fu0, %fu1, %fu2`
```

Fail-closed evidence (`patch-refusals.txt`): re-running on `patched_a.llm` → `REFUSING: … already carries the apu-spanl1-lds-20261203 marker (line 24578); refusing to patch twice [exit 2]`; wrong `--expect-sha256` → `REFUSING: … != expected 0000…0000 [exit 2]`; a 3-line file → `REFUSING: … has 0 lines matching the kernel definition, expected 1 [exit 2]`; `--dry-run` writes nothing; and `base.llm → /tmp/repro.llm` is **byte-identical to `patched_a.llm`** (deterministic).

**Patched program: `patched_a.llm`, sha256 `bbd1589a3001d31d9e8b5ca325a654cffe7ec1ae2846270e9fcc9ad69e59d426`, 5,855,563 B, 83,684 lines (+1).** The whole program was built the pool64 way (`compile_all_compare.sh` — their script with its hardcoded `LC=/home/austinsr/loom03/bin/loom-compile` made overridable, since that path does not exist here): 135 roots, `all.base.hsaco` 730,264 B `sha 3259a4828d02402d…`, `all.patch.hsaco` 734,360 B `sha ceea59db31f5c5cf…`, **134/135 kernels byte-identical** — `g_ink_attn_split_span_l1` alone differs (`all-compare.txt`, `allcmp-per-kernel.txt`). The listings below are single-root compiles (1,571 / 2,009 instructions); the same source yields 1,639 instructions when built with all 135 roots, so both arms were always built with the identical root list.

## 4. ISA delta — KV fetches per position 3 → 1 (full histograms in `HISTOGRAM.txt`)

| metric (report / listing) | base | patched |
|---|---|---|
| `emission.instruction_count` / listing lines | 1,406 / 1,571 | 1,761 / 2,009 |
| `code_byte_count` | 8,804 (0x2264) | 11,196 (0x2bbc) |
| `global_load_count` | 23 (13 b32 · 9 b128 · 1 b64) | 47 (37 b32 · 9 b128 · 1 b64) |
| `local_memory_count` / `s_barrier` | 0 / 0 | 40 (32 `ds_store_b32` + 8 `ds_load_b32`) / 2 |
| `wait_plan.max_outstanding_before` / full drains / partial | 5 / 27 / 4 | 32 / 29 / 35 |
| VGPR final·peak·spills / SGPR final·peak | 75 · 76 · 0 / 38 · 38 | 96 (+15 ovh) · 81 · 0 / 64 · 65 |
| subgroups per SIMD · occupancy · limiter | 16 · 100 % · `max_waves` | 16 · 100 % · `max_waves` |
| `memory.local_bytes` / fp8→f32 expansion | 0 / 192 | 4,096 / 192 |
| **KV fetches per position per workgroup** | **3** (one per wave, byte-identical) | **1** (32 staging loads, wave 0 only) |

**Why the 3 → 1 is real and not just a shorter listing:** the patched kernel gains exactly one new subgroup-varying gate — `s_mov_b64 s[22:23], exec` + `s_and_b64 s[14:15], …` + `s_cbranch_scc0` — while its two pre-existing `s_and_saveexec_b64` gates (the `is_l0` output writes) are unchanged, and `probe_gate.loom` (compiled in this window) shows that triple is exactly how loom lowers `scf.if` on a *subgroup-varying* condition (vs `s_and_saveexec_b64` for a lane-varying one): the gated region's memory ops are off-exec for the other subgroups, so they do not issue. The 8 consumer loads became `ds_load_b32` at `offset:0/128/256/384` and `2048/2176/2304/2432` — the same 4 K + 4 V words the arm used to fetch globally, now read from the page. **vmcnt pattern: staggered** (the task asks which) — up to 32 loads in flight on a `vmcnt(31)…(0)` ladder, the arm's eight `vmcnt(0)` KV drains gone, the `ds_load_b32`s served by `s_waitcnt lgkmcnt(0)` at +0…+4. The +438 instructions are the 32 explicit addresses where base reused 4 registers plus `offset:` immediates (109 `v_add_co_ci_u32_e64` vs 27) plus the 32 stores; defect 3's issue pressure is deliberately untouched.

## 5. Equivalence — proved / not proved

**Proved (L1, emulator oracle).** `lean-kernel/scripts/rocjitsu-qual/loom-bridge/run_pair.sh l1-4sess base.llm patched_a.llm spanl1-lds` — the sanctioned bridge for this kernel at the 4-session production shape (tokens 4, spans 4, blocks 192, pool 4,096; rows at positions 2000 / 3000 / 1 / 1100 → far, full-page-unrolled and near arms; `s_eff` 251/256/1/138), each program compiled `--root=@g_ink_attn_split_span_l1 --target=amdgpu:gfx1201` and both HSACOs run under the Rocjitsu emulator on byte-identical inputs. Both `harness: ok`; **all three output buffers byte-identical**: `pm.raw` 98,304 B `b59278b8a7382394…`, `pl.raw` 98,304 B `4bb5036c978dd6f8…`, `po.raw` 12,582,912 B `4fc5689440f70032…`; `check_split_diff.py` → **`pass: true`**, `bitwise_equal` 15,504/15,504 · 15,504/15,504 · 1,984,512/1,984,512, `differing: 0`, `max_abs: 0.0`, zeroed regions clean (`bridge-l1-4sess-diff.json`, `bridge-l1-4sess-run.log`). Numerics are also unchanged by construction — the arm's math text is carried over verbatim and only the *source* of the bytes changed (LDS instead of global), which those hashes confirm.

**Proved (structure):** 134/135 kernels of the program are byte-identical, so no other kernel's machine code moved. **Not proved:** the emulator target is gfx1201, so the gfx1151 codegen that will actually run is validated only by the compile report (launchable, tier 16, 0 spills, 100 % occupancy); one shape at pool 4,096 — the 192K page-map depth is not exercised; no L2/L3 (KL, perplexity) — those need the card; and the patched kernel has never executed on strix-play.

## 6. Plan (one line)

Paired 4 × 191,996-token decode-step timing on strix-play, arm A `4632583b…` vs arm B `bbd1589a…`, ≥ 16 pairs, median paired difference with a pre-registered ≥ 5 % + sign-test pass bar — full protocol, commands (`serve_deck.sh`, `burstn.py`) and restore in `PLAN.md`; **not run by this window**.

## 7. Risks

* **VGPR headroom is gone**: 96 is exactly the 16-subgroup limit, so any later change that adds a register spills or drops to 15 subgroups. Fallback: shape (b) (~11 live staging VGPRs).
* **Wave 0 may become the critical path** (32 loads + 32 stores + 32 reads vs 32 reads on the other waves); the fix is (b) or double-buffering, not more LDS.
* **The added trailing barrier is load-bearing**: if it were wrong the kernel would be silently wrong, and only the emulator diff (already clean) or the paired run would catch it.
* **gfx1151 runtime behaviour is unobserved**; if the step time does not move, the next lever is defect 3 (192 unpack instructions per 4 positions), not more read-path work.

## Friction

* **Unclear directions:** the defect-1 offsets are `s_waitcnt` addresses, not the `global_load_b32` addresses they name (8–32 B off); `docs/23-EQUIVALENCE-METRICS.md` is not in `loom-optimized/docs` (read from `lean-kernel/docs`); the program is 83,683 lines here vs 83,682 quoted (same sha).
* **Surprising defaults:** pool64's `compile_all_compare.sh` hardcodes a `LC` path that does not exist on this box (my copy makes it overridable); the same source compiles to 1,571 instructions single-root but 1,639 whole-program, so "the" listing depends on the root set; `run_pair.sh` builds the L1 kernel for gfx1201, so the emulator arm can never exercise the gfx1151 codegen.
* **Missing tooling:** `check_split_diff.py` crashes *after* writing its JSON whenever every element is bitwise equal (`TypeError: unsupported format string passed to NoneType.__format__` on `p99_abs=None`) — the exact case a perfect patch produces; and `timeout N <loom-compile>` fails to exec (`timeout: failed to execute process: No such file or directory`) while the same binary run directly works, so compiles could not be timeout-bounded as the boundaries ask.
