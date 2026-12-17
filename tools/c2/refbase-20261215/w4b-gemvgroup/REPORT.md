# REPORT — Lane W4-B: gemv group fusion completed on our monolith, both arms

Date 2026-12-15. Work dir `tools/c2/refbase-20261215/w4b-gemvgroup/` (writes confined there; no
git commit; no card; no service). Monolith `tmp/from-tmp-20261210/feat/casper-deployed.loom`
sha `113c95b7…4238224`, 83,582 lines — read-only, copied for edits.

## What W2-F left

`w2f-densemv/DESIGN.md` + `proto_group.loom`: a 5-tensor q8-arm prototype (q, rel, gate, k, v —
the five `g_mv_q8_0_k2304_t4_q8_r1` launches per visit) with uniform tensor selectors modeled on
`tmp/ref-r9700/program/kernel/dense/gemv.loom:236`. It compiled: VGPR 56/72, occ 100 %, LDS 48 B,
dot4 32 unchanged, +41 instructions (589 vs 548 — re-verified from its report). The bf16 arm was
NOT built. Correction to the task's framing: the bf16 group is **not** 3 projections per visit —
it is sink (1 launch, all 48 visits) + k_conv/v_conv (2 launches, only the 8 FULL visits) = 64
launches total, 0.2255 ms as 64 × 3.52 µs. Design decision: **one kernel** with a uniform branch
(reference style) — the branch is on workgroup id (row band), so it is uniform per workgroup and
costs one scalar compare; two kernels would need two dispatch sites and lose the sink-row fusion.

## What I did

1. Read DESIGN.md, proto_group.loom, mkproto.py, the reference selector, the monolith's band
   structure (pristine :50837–66598) and every launch site; mapped per-visit properties (k/v
   activation origin, conv presence) from the launch lines themselves.
2. Wrote `mkw4b.py` (deterministic generator, sha `7ce83cf4…`): extracts the t4 and bf16 kernel
   bodies verbatim from the pristine file, builds the fused kernel `g_ink_attngrp8_t4_q8_r1`
   (q8 arm rows [0,8576) / bf16 arm rows [8576,8664), grid 96×8600 SWA-visit, 96×8664 conv
   visit), rewrites the 48 visit blocks in `@llm_advance` (fused launch replaces the 5-launch
   q8 group; sink + conv launches wrapped in `scf.if %w4sep_N` = ¬(2≤t≤4); conv weight params
   moved up), inserts `%nGRPS`/`%nGRPG` constants. Emits patched monolith + standalone copy.
3. Compiled with `/home/austinsr/loom-0.3.0/.venv/bin/loom-compile --target=amdgpu:gfx1201
   --format=amdgpu-hsaco --root=…` (root-scoped; unrooted is rejected on this mixed-category
   module — whole file is parse+typechecked by every root compile). Metrics from
   `--compile-report=details` + `llvm-objdump -d`.

## What I measured (pasted)

| kernel | hsaco B | VGPR f/p | SGPR f/p | occ % | limiting | LDS B | instrs | v_dot4 | wmma | spills |
|---|---|---|---|---|---|---|---|---|---|---|
| base t4 (pristine) | 9,200 | 56/57 | 30/32 | 100 | max_waves | 48 | 548 | 32 | 0 | 0 |
| base bf16 (pristine) | 9,184 | 68/69 | 20/25 | 100 | max_waves | 12 | 347 | 0 | 0 | 0 |
| **fused (both arms)** | **13,296** | **68/69** | **56/59** | **100** | **max_waves** | **60** | **988** | **32** | **0** | **0** |
| W2-F 5-tensor proto | 9,208 | 56/57 | 36/46 | 100 | max_waves | 48 | 589 | 32 | 0 | 0 |

Rounded VGPR tier (gran. 24) = 72 for fused, base bf16 and the W2-F proto alike — no new tier.
Spills: `allocation_spill_count = 0`, `private_memory_count = 0` (fused and all bases);
`spill_traffic_lowering_count = 1` identical in all four reports (toolchain artifact).
Fused hsaco sha `714f50f1…f9c4`, **byte-identical** from standalone and in-monolith compiles.
Patched t4/bf16 kernel hsaco byte-identical to pristine compiles (kernels untouched).

Census (verified by count): pristine `@llm_advance` 240 t4 + 64 bf16 = 304 fusible → patched
48 fused + 0 t4 + 64 wrapped bf16; Δ = −256 (matches W2-F's 1982 − 256 = 1726). The 495 total
dense/mv figure is W2-F's; I verified the 304 subset only. Structural checks: 48/48 fused
launches in the `else` branch of `scf.if %single` inside the t≤4 band (the exact control context
of the five replaced launches; `%gemm` = t≥64 is false throughout 2≤t≤4); 56 wrappers = 48 sink
+ 8 conv; 0 leftover t4 in `@llm_advance`; diff = −256/+1,189 lines, 293/294 hunks inside
`@llm_advance`, the other being the kernel-def insertion; `@llm_verify` byte-identical.

Artifacts: `w4b.patch` (sha `2782cf97…`), `casper-deployed.w4b.loom` (sha `3c56d474…`, 84,515
lines), `BUILD.md`, `EQUIV.md`, `PREREG.md`, `build/*.report.json`, `build/*.hsaco`.

## Equivalence (claim: proved_symbolic; execution not attempted — no card)

Per-row arithmetic is the t4/bf16 kernel bodies verbatim: same dot4 order (dot4 32 == base),
same f32 accumulator chain, same Q8_0/BF16 byte order (same views), same store path, same
`%accumulate = 0` semantics; grid formula identical to t4's (pristine :965-973); row bands
concatenate the original grids in order. Expected output: **bit-identical** (tolerance 0) on
q, r_buf, gate, k_raw, v_raw, sink_buf (48 visits) + dyn_k, dyn_v (8 FULL visits) for t∈{2,3,4},
and byte-identical at t∈{1,8} (fused inert). Full argument + the L1 shape (hash-compare run on
pristine vs patched at t∈{1,2,3,4,8}; any mismatch = wiring bug, bisect by visit) in EQUIV.md.
`loom-run` refuses without a live HAL device, so no offline L1 was possible here.

## Window pre-registration draft

PREREG.md: L1 exact-equality gate first (abort on any mismatch); 4-row decode (in-band),
decode-time-only, serialized arms; 16 adjacent (A,B) pairs, alternating block order; PASS iff
median(B)/median(A) ≤ 0.995 and ≥12/16 pairs favor B; FAIL below; 10–11/16 → extend to 32;
no-regression probes at t=1 and t=8 (any >0.5 % slowdown blocks PASS); mandatory restore with
sha read-back receipt. 16 pairs per AGENTS.md trap 21 (1–3 % effects need ≥16 adjacent pairs).

## What I could not determine

- Runtime equivalence (no card; L1/L2 follow-up, shape in EQUIV.md §4).
- The actual gain (~0.2 ms/step is W2-F's estimate; only the A/B window measures it).
- Whether the 495-launch total census is right (verified the 304 fusible subset only).
- Production regime: if the service decodes at batch 1, the fused kernel never runs (t=1 uses
  the single-token kernels) — the window must measure at 4 rows.

## Friction

Unclear directions: the task's "240 t4 launches per decode step" is band-conditional (2≤t≤4
only) — the monolith's five-way token-band structure (single/le4/le8/pair/gemm@64) is nowhere in
the task text or DESIGN.md, and the "3 bf16 projections per visit" framing overstates conv (8
FULL visits only, not 48).
Surprising defaults: unrooted `loom-compile` rejects this module by design (mixed entry
categories); `loom-run` is not an offline L1 emulator (needs a live device); `%dyn_k`/`%dyn_v`
are one global buffer shared by all 8 FULL visits, not per-visit; the t4 launches sit inside
`scf.if %single`'s *else* — a dispatch fact a naive census misses.
Missing tooling: no offline L1 emulator in SDK 0.3.0; no dispatch-census tool (wrote ~40 lines
of Python); loom-compile stops at 20 cascading errors, first-error hunting is manual.

## Pre-existing findings (max 5)

1. `@llm_verify` (pristine :66599+) is a second full copy of the decode unroll (240 t4 + 64 bf16
   launches) — untouched by this patch; fused and unfused decode paths now coexist in one program.
2. Fusion benefit is strictly band-limited (batch 2–4). Batch 1 runs 144 single-token
   `g_mv_q8_0_k2304_q8_r1` launches + sink + conv; batch ≥5 runs pair_t8/t16 — a separate,
   larger fusion opportunity if those regimes matter.
3. `%info` is written once per step (pristine :51047) and never rewritten in `@llm_advance`;
   any future kernel reading it mid-step sees step-start liveness, not per-visit liveness.
4. `@llm_advance` + `@llm_verify` duplicate the entire 48-visit dispatch (~15.8K lines each);
   every dispatch patch must be scoped to one copy or both — a maintenance hazard.
5. `spill_traffic_lowering_count = 1` in every compile report including untouched kernels —
   toolchain artifact; do not chase it as a regression.
## Correction 2026-12-17T13:26Z — the census "304 fusible → 48 fused, Δ −256" is the t4-band / 2≤t≤4 runtime figure; the static advance-band ledger delta is −192 (304 → 112)

Filed by lane W34-A. The whole original report above is preserved verbatim; this block
disambiguates the §"Census" paragraph above, which the FINAL report's launch-count ledger then
consumed as a static count ("advance band t≤4 runtime launches 304 → 48").

The census above is correct as written: pristine `@llm_advance` 240 t4 + 64 bf16 = 304 launch
sites; patched 48 fused + 64 wrapped bf16; Δ = −256 counts the *t4-band replaced sites*
(240 → 48). What the census does not state — and what the FINAL report's static table must not
imply — is the status of the 64 bf16 sites in the patched program.

Re-verified 2026-12-17 by brace-matching `@llm_advance` in the committed programs (pristine
`113c95b7…` = `../w8a-combined/build/step0-pristine.loom`; combined `534f6e73…` =
`../w8a-combined/build/casper-deployed.w8a-combined.loom`) and classifying every
`kernel.launch` site by its enclosing `scf.if` guards:

* pristine: 240 `g_mv_q8_0_k2304_t4_q8_r1` (all under `%le4_p*` t≤4 guards) + 64
  `g_ink_bf16_proj` (unguarded) = **304** sites.
* combined: 48 `g_ink_attngrp8_t4_q8_r1` (under `%le4_p*` guards) + 64 `g_ink_bf16_proj`,
  **all 64 under `scf.if %w4sep_*` guards** (= ¬(t>1 ∧ t≤4), i.e. t==1 or t>4) + 0 t4 =
  **112** sites.
* static delta: 304 → 112 = **−192**, matching `../w8a-combined/build/ledger-final.txt`'s
  advance band (launch 4,021 → 3,829).

So **−256 / "304 → 48" stands as the t4-band figure and the 2≤t≤4 runtime launch count** — at
2≤t≤4 the fused kernel subsumes the sink/conv work and the 64 bf16 sites do not launch (W8-A
G2a t=2 GATE_PASS tested exactly that path, byte-identical) — but it is not the static
launch-count ledger figure, and "t≤4" overstates the runtime band (t==1 still launches the 64
bf16 sites). The FINAL report's table now carries 304 → 112 (−192, static). The verify-band
−184 and whole-file −376 figures are unaffected. The counts are bound in
`records/final-report-figures-20261217.json` (figure `w8a_advance_fusible_counts`, brace-matched
from the two programs, fail-closed).
