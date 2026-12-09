# PREREGISTRATION — apu-ggu-decode-interleave-20261209 card window

Window: base vs variant of the two `g_moe_ggu_nvfp4_fused_sc_f16o_k2304_*` kernels on the
live APU service (strix-play, gfx1151). Written and sha-pinned BEFORE the first graded
request. The analyzer (`analyze.py`) computes the decision by script; there are no
means of means and no post-hoc statistic.

## 1. The technique under test

`g_moe_ggu_nvfp4_fused_sc_f16o_k2304_m128i` / `_s64i` (the gu GEMM family; the deployed
program's name for the kernel the brief calls `g_moe_ggu_nvfp4_fused_sc_k2304` — the
brief's name does not exist in `c8ab834b`, the family does). Technique: **prefetch/WMMA
interleaving** — the NVFP4→f16 decode of the NEXT K block's weight payload moves from the
top of the K loop (between the consume barrier and the store barrier, fully exposed) into
the WMMA window (between the two barriers), carried across in the scf.for carry as decoded
f16 instead of the encoded payload. The global-load prefetch half already existed in the
base; the decode half is what moves.

Pre-card evidence (venus, SDK 0.3.0, gfx1151 target):
- variant program sha256 `83cbbdbe2ad7adedbd7bc04a4260ee4c19d8ca055c6e10fbed147533afab4fe2`
  (base `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`);
- compile reports: occupancy and LDS unchanged (m128i 37 %/6 subgroups/36,864 B; s64i
  50 %/8/27,648 B), VGPR totals DOWN (m128i 163→148, s64i 117→102), wmma/ds_load/ds_store
  counts identical per loop iteration (32/48/8 m128i; 16/40/6 s64i);
- cost: +40 % dynamic wave instructions (emulator counters; vector +62 %) — register-
  allocator evacuation/restore movs for the enlarged carry (~120 static movs/iteration,
  80 inside the window, 40 after the consume barrier);
- MoE chain gate (device-vs-oracle, rocjitsu emulator): F1+F2 ACCEPT, every delta equal
  to the committed base run, and all six gu output files BYTE-IDENTICAL base vs variant
  (`records/chain-record.json`, this directory's parent);
- the emulator does NOT count bank conflicts; LDS byte traffic is identical by
  construction (same stores, same loads), so no LDS-side signal exists pre-card.

The card question: does moving ~109 instructions of exposed decode/ALU work out of the
inter-iteration serialization region (166→140 static instructions, −16 %) outweigh the
+85 window instructions (mostly cheap movs) in a kernel that is 15-21 % of prefill busy?

## 2. Arms

| | arm A (base) | arm B (variant) |
|---|---|---|
| deck | `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` sha `6db07d0a50da0eb1…` (pin verified at preflight) | rendered from the live deck: `name` → `inkling-apu-pool64-gguil`, `model.path` → the variant package; every other field byte-identical (draft_depth 3, context 196,608, prefix_cache 16) |
| package | `/home/austinsr/models/Inkling-attnv2-pool64` (llm.loom `c8ab834b…`, sha verified at preflight) | `/home/austinsr/models/Inkling-attnv2-pool64-gguil` — full copy (`cp -r`, trap 38), `program/llm.loom` replaced by the variant (`83cbbdbe…`, sha verified on the box after copy); tokenizer.json sha must equal the live one |
| model id | `inkling-apu-pool64-d3-rebased` | `inkling-apu-pool64-gguil` |
| serve | direct subprocess with the unit's own ExecStart argv, `--model` replaced (the `apu-refprofile-20261206` pattern); units stopped for the block, guard included | same |

## 3. Blocks, rounds, prompts

Four blocks, forced order **A B B A**, one serve session per block, no swap inside a block.
6 rounds per shape per block → **12 adjacent pairs per shape** ((A1_r, B1_r) and (B2_r,
A2_r), r = 1..6).

Shapes (served prompt-token targets; identical text to both arms for a given
(block, shape, round); every text distinct — salt carries the block index, so all 96
prompts are cold):

| shape | target tokens | max_tokens | metric |
|---|---|---|---|
| pf12 | 12,000 | 1 | wall_s (prefill) |
| pf78 | 78,000 | 1 | wall_s (prefill) |
| dec32 | 32,000 | 256 | ms/tok = 1000·(wall_s − ttft_s)/completion_tokens |
| dec132 | 132,000 | 256 | ms/tok, same formula |

T = 1.0, fixed seed = 1000·block + 100·shape_index + round (the official protocol's
temperature; spanl1/refprofile precedent). Text = FOX×n + salt line + tail, fitted to the
served-token target via the arm's own `/tokenize` (the refprofile `fit_shape` method,
tolerance ±12 served tokens; per-round served `prompt_tokens` recorded regardless).

Per block: stop units → serve → wait registration ready (≤900 s) → read back program sha +
deck sha + compile errors → 2 uncounted warm-ups → 24 graded requests → per-request pool
check → stop serve → restart units + guard → verify units active.

**Pool abort**: after every graded request, read `/v1/status` →
`server.resources.pools[0].memory.retained.committed_bytes`; if > **44 GiB** (of the 64
GiB limit; docs/50 row 49's growth ~1.5-3 GiB per 240K fresh tokens, row 51's trim no-op),
abort the block: stop serve, restore units, mark the block `ABORTED_POOL`. A block's
committed baseline is the fresh-serve value (~20-22 GiB expected; recorded, not assumed).
If ≥2 of 4 blocks abort on pool, the window verdict is `INCONCLUSIVE_POOL`.

## 4. Decision (computed by `analyze.py`, nothing by hand)

- Per shape, 12 pairs; invalid pair if either request failed, `finish_reason` not in
  {stop, length}, or the two served `prompt_tokens` differ by >12.
- `rel_diff_i = (metric_A − metric_B) / metric_A` — positive = variant faster.
- **Bar**: base 0.025 (the MDE registered from trap 21's ~2.5 % within-session
  repeatability). One-time arm-A-variance check after block A1 only (raise-only, cap
  0.10): with A1's 6 rounds per shape, `mad_ratio = median(|x − median x|)/median x`; if
  `mad_ratio > 0.0125` then `bar = min(0.10, 2·mad_ratio)`, else bar stays 0.025. Written
  to `results/bar-decision.json` before the first B round.
- **Verdict per shape and for prefill (pf12+pf78 pooled, 24 pairs)**:
  - `PASS` (variant faster): median(rel_diff) ≥ bar AND sign count ≥ 9 of 12 (exact
    one-sided binomial p ≤ 0.0161; for pooled prefill ≥ 18 of 24).
  - `REFUTED` (variant slower): median(rel_diff) ≤ −bar AND sign count ≤ 3 of 12 (p ≤
    0.0161 the other way; pooled ≤ 6 of 24).
  - else `INCONCLUSIVE` (report median, sign count, p, per-round table).
- Cross-check (recorded, not gating): per-round completion-text sha256 equality across
  arms for the decode shapes — the variant is bit-transparent on the emulator, so a text
  mismatch on the card would contradict the pre-card evidence and is reported as such.

## 5. Restore and verify (trap-armed from the first stop-units)

On any exit path: serve stopped, `loom-serve-apu` + `loom-pool-guard-apu` restarted, live
deck active. Final verify (all must pass or the report says so): units active; live deck
sha `6db07d0a…`; live program sha `c8ab834b…`; `/v1/models` non-empty; probe
`17×23 → 391` (http 200); dmesg diff vs the preflight baseline empty (a new GPU fault is
a hard stop, no retry — the reboot-only case).

## 6. Pins (fixed now)

| what | sha256 |
|---|---|
| base program (live, and arm A package) | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` |
| variant program (arm B package) | `83cbbdbe2ad7adedbd7bc04a4260ee4c19d8ca055c6e10fbed147533afab4fe2` |
| live deck | `6db07d0a50da0eb1…` (full sha read at preflight, recorded) |
| base HSACO m128i / s64i (venus) | `0453f54053981038…` / `566d6a4a9ac57e59…` (first 16, = chain report pins) |
| variant HSACO m128i / s64i (venus) | `1e274317062167dc…` / `4ce199b9c88fdfdf…` (first 16) |
| window.py / analyze.py | shas recorded in `results/pins.json` at window start |

Deadline: 200 min from window start. Every request bounded (timeout per shape: pf 1800 s,
dec 1800 s); every subprocess bounded. No `find /`, absolute paths only.
