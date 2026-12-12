# C1 — hoist the relative-bias dot out of the attention inner loop

Lane L2, from `lean-kernel:research/KERNEL-GAP-20261210.md` item C1. **~6 h, NO card.**
Round of 2026-12-11 on worktree `c1/relbias-20261210`. Built, proved bit-identical,
costed on the emulator, pre-registered, and **stopped before the card**: the next
round runs the window.

## The lever

The APU program (`c8ab834b…`, `llm.loom:42973`) computes the relative bias
`dot(r16[tok,hd], table[dist])` **inside** the online-softmax chain, between
`dotf(q,k)` and `maxnumf` — a dynamically-indexed load plus a dot on the
recurrence's critical path, per key position. Both upstreams materialise the bias
first (llama.cpp `rel_bias_f32` kernel, sink folded; vLLM `qr_clip_rel_tokens`
prologue slab + `shift_rel_proj` multi-shift table). Precomputing keeps the dot
order in the softmax unchanged, so **L1 must stay bit-identical** — that is the
gate, not a tolerance.

## What was built (in `programs/variant.loom`, sha `bbdd8e01a19758937ef5c3e0a7997913032a347f2bea40c97b17ae4a0f9e09ab`)

- **The slab**: a per-block buffer `%rel_slab`, 24 tables × 1024 f32 (98,304 B).
  Allocated in `@llm_advance` and `@llm_verify`. The earlier zero-ABI design (slab
  inside the 64 KiB `rel_bias` weight buffer) was **rejected**: `rel_bias` is a
  read-only model weight and the host write path corrupts it; the slab needs its
  own allocation and an explicit producer launch per block.
- **The producers**: `g_ink_attn_rel_slab` (V1 `dotf` form) and
  `g_ink_attn_rel_slab_log2` (V2 log2e-scaled form), launched once per block
  (48 per command, 96 program-wide) after the GEMM/`qr_prep` step that produces
  `%r_buf`. Grid `[tokens, 24, 1]`.
- **The hoist**: the 5 kernels that carry in-loop bias in the launched family —
  `g_ink_attn_split`, `_split_swa`, `_split_span`, `_split_span_q1/q2/q4` (V1),
  `_split_swa_span`, plus the qN V2 block — read the precomputed value from the
  slab instead of the load+dot. Each gains one buffer argument (the slab view).
- **Reverted, on the gate**: `g16_ink_attn_split_listed{,_swa}` — the 16-lane d
  layout does not take the slab form bit-identically, so they stay exactly as
  base (HSACOs byte-identical, hash unchanged from the pre-C1 registry).
- `g_ink_attn_direct` and `g_ink_attn_split{,_span}` (0 launch sites in the
  deployed program) are out of scope / covered by the L1 chain respectively.

Site list (base.loom line numbers = the deployed program): `records/abi-wiring-20261211.json`.

## Evidence (all in `records/`, committed)

| gate | result |
|---|---|
| **L1 bit-identity** (`work/check_l1.py`, 12 shapes: dense-p128/p2048, q1/q2/q4, span-4tok/far, swa-long/short, swa-span-long/short) | **OVERALL PASS — every output (pm/pl/po) EXACT, n_diff = 0 at every shape** |
| **Resources** (compile reports, `work/hsaco/{base,variant}/*.json`) | vgpr down on every hoisted kernel: split 60→36, split_swa 56→24, split_span 144→72, swa_span 144→68, q1 82→81, q2 107→105, q4 176→172; **occupancy split_span/swa_span 10→16 waves/SIMD**; sgpr unchanged; the producers are tiny (36 / 5 vgpr) |
| **Emulator** (`records/emulator-cost-20261211.json`, gfx1151, `wave_instructions` axis) | short (span-4tok): span kernel 504,096→438,312 (**−13.05 %**), producer +9,120, net −56,664 (−11.2 %); long (span-far, 2048 positions): 22,255,500→21,078,012 (**−5.29 %**), producer +154,944, net −1,022,544 (−4.6 %) |
| **Emulator — launched family** (`records/emulator-cost-launched-20261211.json`, gfx1151, `wave_instructions`; 8 shapes × 3 runs, all rc=0; HSACO sha256 re-verified against `work/hsaco-sums.json`) | split_swa −20.7 %/−22.3 % (short/long), swa_span −11.9 %/−11.9 %, q1 −4.3 %/−0.9 %, q2 −1.5 %, q4 −2.8 %; **site-weighted (80/80/32/16/16, long shapes) −12.7 %**. This is the costed arm: the span-kernel row above has **0 launch sites** in the deployed program (`records/abi-wiring-20261211.json`) |

The producer **pays for itself 7–8×** at both shapes: it costs 13.9 % / 13.2 % of
the saving. Its cost scales with context depth (9,120 at near ctx → 154,944 at
far ctx for the same grid — the d-loop runs to full 1024 extent only at depth,
i.e. in the decode regime), so the per-launch ratio is the right one to bank on.

Per token (measured, 4-token shapes): short net −14,166 wave-ins/token; long
net −255,636 wave-ins/token. Per 16-position span page: short −56,664; long
−8,014. The epoch-level net (48 producer launches vs 224 span-family launches per
command) is exactly what the window measures — not modelled further here.

Correction (2026-12-11): the span-kernel row above was the pre-launch proxy. The
launched-family row is the costed arm; the per-token / per-span-page arithmetic in
this section was computed on the span shapes and is not carried into the window
prediction — the window is decode-only, and the wall model consumes the per-kernel
fractions from `records/emulator-cost-launched-20261211.json`.

## The pre-registration (written before any arm-B data exists)

`work/window/plan.json` + `records/pre-registration-20261211.json`; the rule is
script-computed by `work/window/gate_c1.py` (selftest: **ALL EXPECTATIONS MET,
12 cases**, output in `work/window/gate-selftest.txt`).

- Arms: A = production `c8ab834b…` (live, verified), B = C1 `bbdd8e01…`.
  (2026-12-11 re-registration, plan v2: arm A registered to the live production
  **d3-rebased** deck `inkling-apu-pool64-d3-rebased` — v1 had the stale d0 deck
  from the older window template; same package/program sha, deck differs only in
  name + draft_depth 0→3. See the `reregistration` block in
  `records/pre-registration-20261211.json`.)
- 4 × 192K decode prompts (the pool64 seed set 11..14), fitted once per arm,
  byte-identical re-sent; 16 valid adjacent A rounds, one swap, 16 valid
  adjacent B rounds → **16 adjacent pairs**, `pair i = (A_i, B_i)`.
- Statistic `d_i = decode_ms_tok(A_i) − decode_ms_tok(B_i)` (median of the 4
  rows); suspect rounds (>25 % from the arm's own median) excluded from both
  medians.
- **PASS iff n ≥ 16, median(d) > 0, median(d)/median(A) ≥ 2.5 % (fixed floor),
  and ≥ 13/16 pairs positive** (k(16)=13, one-sided p = 0.0106).
  FAIL / INSUFFICIENT / DEPLOY-FAILED otherwise.
- **Falsifier**: if the emulator's wave-instruction saving does not clear 2.5 %
  at 192K decode, C1 closes as a negative result (the `loop_ctrl` pattern: the
  per-block producer launch dominates at epoch level).

## The handoff (one command, next round)

```
bash tools/c2/c1-relbias-20261210/work/handoff.sh
```

It re-runs the 12-shape L1 matrix, checks the program shas against the plan,
re-runs the gate selftest, stages the window tree + the arm-B package (production
package with one swapped program file — the box is never left on a failing arm;
`run_window_c1.sh` restores production and verifies sha/readyz/391-completion on
**every** exit path), runs the ~3 h window (12 h hard cap), and pulls `GATE.txt`
+ the round records back into `work/results-window/`.

## Stop conditions honoured

No card, no service, no deploy, no change to the program of record — everything
above is local (repo host + the emulator bridge); the box is touched for the
first time by the handoff, in the next round.
