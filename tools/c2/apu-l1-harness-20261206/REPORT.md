# apu-l1-harness-20261206 — L1 for the far/near port (gfx1151 path + reduced-shape program)

Closes the L1 gap left by `854354a3` (production far/near port), whose emulator evidence was `g_ink_far_zero` alone. `work/` holds the bridge preset work, the reduced program, the fixture / oracle / controls tooling, every hsaco + compile log, and the run dirs (`work/runs/gfx1151/*/{spec.json,*.raw,run.log}`, `work/runs/results.json`, `work/runs/controls.json`).

## What runs as-is (existing `gfx1201_r9700` preset, program `146a8b54…`)

Compiled with `loom-compile 0.3.0`, `--target=amdgpu:gfx1201 --format=amdgpu-hsaco`, one attempt per kernel, logs kept in `work/compile1201/` (`--format=vm` → 16-byte `IREEVM` header, still a dead end; the bridge consumes `amdgpu-hsaco`):

| kernel | result | evidence |
|---|---|---|
| `g_ink_far_zero` | **compiles** (9,176 B) | `arm_f.g_ink_far_zero.log` empty, rc 0 — the only kernel the port ever ran on the emulator |
| `g_ink_attention_flash2_far` | **rejected at compile** | `arm_f.llm:25613:7: error [AMDGPU/023]: AMDGPU target '__loom_target_context_0_0' export 'g_ink_attention_flash2_far' … rejected 'vector.fragment.load' … source-to-low constraint 'fragment_memory.payload_layout' is not satisfied` — 14,516 B of them, first at the `view<32x136xf16>` K-fragment loads, the same load class the fp8 `view<8x128xf8E4M3>` adaptation uses |
| `g_ink_attention_flash2_ts2` | **rejected at compile** | `arm_f.llm:25824:1: error [TARGET/052]: function '@g_ink_attention_flash2_ts2' target record '@rdna3' is incompatible with specialization target 'gfx1201'` |
| `g_ink_attention_flash2_ts2_rdna4` | compiles (33,792 B) | the rdna4 twin builds, so the rdna3-authored body is the blocker, not the bridge |

So `far` never reaches the gfx1201 emulator: it fails in the compiler, not with an illegal instruction — that is item 1's answer, and the reason the port's L1 stopped at far_zero.

## The gfx1151 path

The venus source ships `…/rocjitsu/configs/gfx1151.json`; the bridge knew only the gfx1201 preset and a gfx1201-built harness. Added, additively (3 one-line edits in lean-kernel + 1 new guest file, nothing existing altered):

- `run_bridge.sh`: `PRESET=${PRESET:-gfx1201_r9700}`, `HARNESS=${HARNESS:-$GUEST/harness}`; `build_harness.sh`: `OUT=${OUT:-$GUEST/harness}`
- `guest/config-gfx1151-plugins.json` (new). Diff vs `config-gfx1201_r9700-plugins.json`: `arch rdna4→rdna3_5`, `gfx_target_version 120001→110501`, `gpu_id/device_id 8716/30033→5510`, `family_id 152→145`, `simd_count 128→64`, `num_shader_engines 4→2` (`se[0:4]→se[0:2]`, generator `end 4→2`), `sgprs_per_wf 128→106`, `local_mem_size 32,061,259,776→55,319,121,920` (29.9→51.5 GiB guest), `l2_size_kb 8192→6144`, `l2_line_size 256→128`, `num_sdma_engines 2→1`, `num_cp_queues 4→8`, `max_engine_clk_fcompute 2350→2700`, `max_ticks 100000→10000000`
- `work/harness-gfx1151` (52 KB, `--offload-arch=gfx1151`), next to `work/harness-gfx1201`. Bridge self-test after the change is green: `compile: ok … target=gfx1201` / `run: ok kernel=g_ink_slot_copy` / `oracle: ok (1536 bytes)` / `counters: ok` / `perturbation: ok`.
- hsacos: `work/compile1151/` (full `arm_f.llm` for gfx1151 — far_zero, far, ts2, ts2_rdna4, all rc 0) and `work/compile1151_small/` (reduced program, 3 kernels).
- proof (`work/runs/gfx1151/*/run.log`, every emulator call wrapped in `timeout`): `harness: ok kernel=g_ink_far_zero grid=[1,1,1] block=[256,1,1] args=2`; `harness: ok kernel=g_ink_attention_flash2_far grid=[8,8,1] block=[768,1,1] args=13`; `harness: ok kernel=g_ink_attention_flash2_ts2 grid=[8,8,1] block=[192,1,1] args=18`. **All three kernels of the protocol now execute on venus** — previously only far_zero had.

## Reduced-shape program (`work/arm_f_small.llm`, sha `db010413…`)

`work/gen_reduced.py` (fail-closed: input-hash pin, `@llm.pool` range check, layer-group detection, `--selftest`) instead of hand editing. Manifest: input `arm_f.llm` `146a8b54…`, 84,391 → 54,620 lines, `@llm.pool 1280`, `llm_advance`/`llm_verify` keep one far layer group (`%slot_5`; 15,776→524 and 15,037→518 body lines), `llm_prep_q8_0_q4_0` and both `llm_dflash_*` commands untouched. Derived: `%page_bytes = 1024` (fp8 e4m3, 8 KV heads × 128 dims — the `cFAR_MIN 1024 + 32` page) and arena `2,621,440 B`, four orders of magnitude under the 29.9 GiB guest, same `far_zero → far → ts2` protocol and argument plumbing.

`work/gen_inputs.py` derives every operand shape from the program (per-kernel arg tables: `%tokens/%context/%layer/%mode` + 2–18 buffers) and cross-checks each against the authored fixture shapes in `tools/c2/fixtures.py` (`q (t,24,128)@6σ`, `r (t,24,16)@0.3σ`, `gate (t,24,128)`, `sinks (t,24)`, `rel_bias (1024,16)`, `info (t,4)` col 1 = the token's absolute position / col 2 = 1, `tiles (t,)` = count + tile starts, `origins` = word 8 holds 40 then the identity page map). Written buffers are poisoned (0xff → NaN as f32, −1 as i32) so an unwritten buffer cannot read back as a match; any size disagreement between the program-derived and the authored shape refuses instead of guessing.

## Oracle (`work/oracle.py`) — 792,832 elements compared

float64 mirror of the kernel recurrence (Q round-tripped f32→f16→f64; arena planes decoded from fp8 exactly as the kernel reads them), recorded in `work/runs/results.json`:

| kernel | buffer | n | n_exact | max_abs | mean_abs | max_rel |
|---|---|---|---|---|---|---|
| far_zero | far_end | 128 | **128** | 0.0 | 0.0 | 0.0 |
| far | out | 393,216 | 0 | 401.7554 | 9.2028 | 8.4e7 |
| far | far_m | 3,072 | 0 | 15.1913 | 1.5273 | 264.95 |
| far | far_l | 3,072 | 0 | 577.0758 | 29.1842 | 411.94 |
| far | far_end | 128 | 0 | 1024.0 | 1024.0 | 0.889 |
| ts2 | out | 393,216 | 0 | NaN | NaN | NaN |

far_zero is **exact**. `far` runs and writes all four outputs but the scores disagree: `far_m`/`far_l` sit in the right magnitude band (mean 1.53 / 29.2) without being equal, and `far_end` is written as the constant **128** where the program's own `info` says the token positions are 1152…1279 — far republishes `tokens`, not the key end-position, at this shape. `ts2` executes and its `out` is all-NaN, so the merged `att` is not scorable yet. Leading explanation, consistent with all three rows: the `tiles` list is authored here in the *prefill* form only, so the ts2 section (`offset t//2`) and far's per-kernel-group list are empty at this shape — the kernels run on validated-but-empty work. That, plus far_end = 128, is the remaining L1 work; the harness, fixtures and oracle are in place to iterate on it.

## Negative controls (`work/controls.py` → `work/runs/controls.json`)

| control | injected defect | verdict | evidence |
|---|---|---|---|
| A `skip_far_zero` | run far and ts2 with `far_end` left at the −1 poison instead of the 0 that far_zero publishes | **does not fire** | far's four outputs are byte-identical with and without far_zero (`out 3e9f60f8…`, `far_m fe61a941…`, `far_l f4f48091…`, `far_end 8fccf3db…`) and ts2's `out` is identical too → **far never reads `far_end`**, it only republishes it, so a skipped far_zero is invisible to these two kernels; reported per-kernel so the fix shows up the moment far/ts2 consume it |
| B `wrong_physical_page` | page map `block i → (i+1) % blocks` in `origins` | **fires** | every value buffer changes — `out 3e9f60f8→ee5c4693`, `far_m fe61a941→1fa047ad`, `far_l f4f48091→82743dee` (`far_end` cannot change: positions, not values) → the kernel really reads the arena through the page map the harness hands it |
| C `cfar_min_off_by_one` | program regenerated at pool 1055 and pool 1056 (`gen_reduced`), `far` compiled for gfx1151 from each and run | **does not fire (blocked)** | both compile (21 KB hsacos) and both run rc 0, but at *both* pools far writes only the poison while at pool 1280 it writes values → the 1024/32 boundary cannot be read out until far produces output at those shapes; shape-sensitivity itself (1280 vs 1055/1056 behaving differently) is confirmed |

## What this now gates

- L1 for any future port on venus at gfx1151 without touching the gfx1201 preset or the deployed program: `gen_reduced.py` → `loom-compile` → `gen_inputs.py gen --run` → `oracle.py` → `controls.py`, deterministic and refusing on bad input at every step.
- Compile-ability per target is now recorded fact for 4 kernels × 2 targets and 3 shapes; the `far` rdna3/gfx1201 refusal is on file with the compiler text.
- Until the oracle agrees on `far → ts2 → att`, an L1 "pass" means *executed without fault and did not leave buffers unwritten* — weaker than the C2 equality gate and it should be cited that way. Controls A and C will report real verdicts the moment far's fixture/shape handling is fixed; B already fires, so the arena path is proven live.

## Friction

**Unclear directions:** whether "a `configs/gfx1151.json` preset exists" meant the venus source config (it does) or a bridge-side `guest/config-gfx1151-plugins.json` (it did not) — the acceptance wording reads as the bridge file, so that is what I built and reported; and item 5 says each control "must fail" without saying what counts when a kernel is structurally incapable of observing the injected defect (A) or of producing output at the tested shape (C).
**Surprising defaults:** `run_bridge.sh` hard-coded `PRESET`/`HARNESS`, making the existing gfx1151 preset unreachable without an edit (fixed additively); `max_ticks 100000` in the shipped gfx1201 preset is far too small for a 768-lane kernel and nothing documents that each new arch preset needs it raised; `find_hsaco` accepted only three literal filenames.
**Missing tooling:** no `bin/` script that compiles a program for a named target and files the per-kernel hsaco + log (I invoked `loom-compile` inline); no fixture builder for shapes other than C2's three (decode 16 / prefill 2048 / partial 32), so a 128-token program needs its own derivation; no timeout inside `run_bridge.sh`, so every caller must wrap it.
