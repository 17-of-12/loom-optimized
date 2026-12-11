# C3 combine-norm — lane record (2026-12-10)

Task: fold the next sublayer's RMSNorm into `g_ink_moe_combine_sconv_span_add_c2304` (audit C3,
the upstream quartet). ~7 h budget, NO card. **Outcome: STOP at step 2 (the contract stop clause).
No build, no L1, no census, no pre-registration.**

Program: `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (local
`/home/user/projects/inkling/tmp/reproduce/apu/llm.loom`; sha verified against the task and the
`docs/51` header before any read). Worktree branch `c3/combine-norm-20261210`; scratch under
`work/`, nothing in /tmp.

## 1. SMOKE (done)

Module `work/combine_norm.loom` (both kernels + `g_gdn_span`/`g_gdn_slots` helpers, extracted
verbatim), compiled gfx1151:

```
loom-compile work/combine_norm.loom --target=amdgpu:gfx1151 --format=amdgpu-hsaco \
    --output=work/combine_norm-gfx1151.hsaco --compile-report=details
```

hsaco 17,512 B, sha256 `ee2bf5454af5ee6c21bfb8b9405e1217f1453b38563c278978468f78cd0d8390`.
(First compile exited 2: `%off_fp` has no bound outside the program context; one explicit `assume`
added in the standalone module — the same pattern the loop-ctrl lane used. See Friction.)

Resources (gfx1151, `--compile-report=details`):

| kernel | sgpr (peak) | vgpr (peak) | LDS | private | occ | limiting |
|---|---|---|---|---|---|---|
| `g_ink_moe_combine_sconv_span_add_c2304` | 32 (35) | 32 (32) | 0 B | 0 | 100 % (16/16) | max_waves |
| `g_ink_mix2_norm_q8f` | 24 (29) | 45 (62) | 160 B | 0 | 100 % (16/16) | max_waves |

Emulator (rocjitsu-venus guest harness gfx1151 via loom-bridge; per-dispatch runs, counters
extracted immediately after each because the plugin sink is wiped per run):

| run | grid | wgs | waves/wg | wave_instructions | families (sc/vec/mat/lds/global/ctrl/other) |
|---|---|---|---|---|---|
| combine t=1 | (1,9,1) | 9 | 8 | **19,728** | 5976 / 6336 / 0 / 0 / 3024 / 4392 / 0 |
| combine t=4 | (4,9,1) | 36 | 8 | **77,832** | 23472 / 25344 / 0 / 0 / 12096 / 16920 / 0 |
| mix2_norm_q8f t=1 | (1,1,1) | 1 | 8 | **9,098** | 870 / 5344 / 0 / 120 / 166 / 2598 / 0 |
| mix2_norm_q8f t=4 | (4,1,1) | 4 | 8 | **36,392** | 3480 / 21376 / 0 / 480 / 664 / 10392 / 0 |

Per-token wi: combine 19,728 (t=1) → 19,458 (t=4, the span-0 zfill loop amortises); mix 9,098 flat.

Bytes per token, derived from the tile shapes (records/emulator.json):

| kernel | reads | writes |
|---|---|---|
| combine (spans=t, 1 tok/span) | 147,488 B = ys 73,728 + taps 36,864 + res_in 9,216 + state 27,648 + wts 32 + info 4 | 36,864 B = x 9,216 + state 27,648 |
| mix2_norm_q8f | 36,868 B = s0 9,216 + s1 9,216 + query 9,216 + nw 9,216 + info 4 | 12,096 B = h 9,216 + q8 2,304 + meta 576 |

Run authenticity: t=1 outputs verified against a Python f64 oracle (combine out max rel 1.4e-5 /
abs 2.5e-7 — f32 reassociation noise, not error; arena state commit rows 0/1 bit-identical shifts,
row 2 = the f32 mixture; mix h max rel 3.3e-5 — f32 `rsqrt`/`expf<afn>` vs f64 oracle).

## 2. The norm site (identified from launch order, not assumed)

- The step block runs **48 MoE sublayers** (`slot_0`..`slot_47`, weights through `blk.47`) — the
  lever's "48 visits/step" is the sublayer count. ✓
- After each sublayer's MoE GEMMs + combine, the next sublayer's prologue is
  `g_ink_sconv1_stat[_add]_c2304` (reads combine's `%x` and the attn output `%y`, writes
  `%ffn_inp`) followed by `g_ink_mixN_norm_{q8f|f16_lv}` (N = 2..5 sources, `%gemm` selects the
  twin). **The live q8 norm is `g_ink_mix2_norm_q8f` at slot 0** (the pair above); the same
  structure repeats with mix3/4/5 variants at other slots. Some slots' mixes read `%x` directly
  (e.g. slot 6) instead of `%ffn_inp` — the quartet pattern is not uniform (records/site-analysis.json).
- `%x` has **no consumer other than these prologue/mix sites** (all 62 non-def uses are
  `kernel.launch` arguments) — so in the quartet pattern the combine output can be kept in
  registers and never written.

## 3. The fusion contract — and why this lane stops

**The norm's reduction does not run over the tile the combine already holds.**

- combine tile: `(spans, 9) × 256` — each WG holds **256 of the 2304 channels**; the norm it would
  fold in reduces over the **whole 2304-channel row**. Folding into the existing tile means a
  cross-WG reduction across the 9 channel-block WGs (global atomics / grid sync). **The fold is not
  free → stop, per the task's step-2 clause.**
- The vLLM-style retile (1 WG/token, 256 lanes × 9 ch, both sconv recurrences in-thread — legal
  only because decode spans are length 1) makes the reduction intra-WG but is a new kernel, and:
  (a) **decode-only** — prefill spans are long, the sconv recurrence is serial across them, so the
  staged chain survives for prefill and the component kernels don't disappear (audit §5-5: a merge
  that leaves the twins is a loss, not a win); (b) the 32-ch q8 block stops aligning with 9-ch
  ownership (today 1 q8 block = 8 consecutive lanes → clean 8-lane amax reduce); (c) ~100+ VGPR
  without staging vs 32/45 today — occupancy 16 → ~4 waves/SIMD unless ≤27,648 B of row
  intermediates go through LDS (64 KB available).

Economics of the quartet fold (records/stop-decision.json, per token): staged
combine+sconv1_stat_add+mix2_norm = 353,128 B + 3 dispatches; fused = 325,480 B + 1 dispatch →
**saved: 27,648 B/token (x write+read, ffn_inp read; the ffn_inp write stays — it is the next
combine's `res_in`) + 2 dispatches**. The audit bounded this at "1 dispatch + one 9,216 B/token
round-trip"; the measured quartet bound is 3 rows, not 1. Against that: the closed bit-identical
`loop_ctrl` fusion (audit I4) found this exact fold class "never cheaper, one WG per token", and
27,648 B is ~8 % of the staged quartet traffic while the retile's per-dispatch instruction cost is
the loop_ctrl lane's measured +18,433 ticks/WG class.

## 4. Handoff to a builder who disagrees with the stop

1. The fused kernel is **decode-only** (spans length 1). Name it e.g.
   `g_ink_moe_combine_sconv_span_add_mix_norm_c2304`; tile `(t,1,1) × 256`, 9 ch/thread.
2. Phases: (1) per-channel: expert mix + moe-sconv step + commit, sconv1 step on `%y` + commit —
   ~11 live f32/channel; (2) mix+norm+q8 exactly as `mix2_norm_q8f` does it today (576-H4-unit
   layout, 8-lane q8 blocks) — either keep that layout and stage the phase-1 results in LDS
   (≤27,648 B) or re-derive an aligned 9-ch layout. Keep every arithmetic op in the **same order**
   the staged kernels use, or L1 must declare a tolerance instead of identity (the falsifier is
   bit-equality first — audit C3).
3. Re-derive per slot which mix variant (N=2..5) and which residual (`%x` vs `%ffn_inp`) it reads
   before touching slot 0's siblings; slot 0 is the cleanest instance (records/site-analysis.json).
4. L1: byte-identity of `ffn_inp`, `h`, `h16q` against the staged 3-kernel chain at t=1 and a
   long-tile shape, 3 negative controls (loop-ctrl lane pattern).
5. Census: dispatch count, wi, families, before/after at t=1 and t=4; separate bytes saved from
   instructions saved.
6. Falsifier window (not pre-registered — no build): paired decode at 196,608, ≥16 adjacent pairs,
   2.5 % floor, script-computed, §52 bar (16/16, p = 1.5e-5).

## 5. Artifacts

- `records/compile.json` — resources, hsaco sha, tile shapes
- `records/emulator.json` — per-dispatch wi/families + tile-derived byte model + quartet economics
- `records/site-analysis.json` — norm-site identification, 48-slot topology, `%x` consumer check
- `records/stop-decision.json` — stop clause, tile analysis, economics, voided steps
- `work/combine_norm.loom`, `work/combine_norm-gfx1151.hsaco` (+ sha in compile.json)
- `work/gen_inputs.py`, `work/runs/t{1,4}/{cb,mx}.{spec.json,counters.json,instr-mix.log}`

## Friction

- `loom-compile --compile-report=details` dumps the full report to **stderr as a ~2.5 MB JSON blob**
  with no file-output flag; `2>&1 | head` looks like an error (it is the report, rc=0). A
  `--compile-report-out=` flag would prevent misreading.
- The bridge plugin sink (`$GUEST/plugin-out`) is wiped **per run and host-global**: N bridge runs
  leave only the last run's counters. A `--sink-dir` per-workdir flag (or the harness copying the
  sink into the workdir) would make multi-run censuses non-destructive.
- The `buffer.alloca`-ed `%ffn_inp` being handed as `res_in` to every combine (and written by
  `sconv1_stat*`) read as "uninitialised residual" until the prologue pattern was mapped; a
  comment at the alloca would have saved ~20 min.

## Pre-existing findings

- `%off_fp` (=52224, the fp conv-state channel offset) is unbound at all 48 combine sites; any
  standalone recompile of that kernel outside the program needs the same `assume` the loop-ctrl
  lane added.
- The audit's C3 bound ("one dispatch + one 9,216 B/token round-trip") undercounts the measured
  quartet saving (2 dispatches + 27,648 B/token) — the combine output `%x` has no consumer other
  than the folded prologue, so its write+read also disappear.
