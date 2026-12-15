# EQUIV — what the fused group guarantees, and what would prove it

Claim status: **proved_symbolic** (whole-file parse + typecheck, structural census, byte-identical
untouched kernels, byte-identical standalone-vs-monolith fused artifact). **Not executed** — this
lane has no card boundary; `loom-run` requires a live HAL device (checked: it refuses without
one), so no L1/L2 run was possible here.

## 1. The q8 arm (q, rel, gate, k, v) — verbatim reuse, selector-only difference

The fused kernel's q8 arm is the monolith's `g_mv_q8_0_k2304_t4_q8_r1` launch body, taken
verbatim by `mkw4b.py` (it extracts the kernel text from the pristine file — no hand retyping),
with exactly three kinds of change:

1. **Buffer rebinding through uniform selectors.** Per workgroup, scalar selects choose
   (weight, activation-origin, output) triples by row band:
   rows [0,3072) → q, [3072,3456) → rel, [3456,6528) → gate, [6528,7552) → k, [7552,8576) → v,
   [8576,8600) → sink (bf16 arm). The selects are `scf.select` on `index.cmp` — uniform per
   workgroup, outside the row/token loops, compiled to scalar `s_cselect` (74 → 166 in the
   static count; all uniform, none in the inner loop).
2. **Grid.** `kernel.launch.config workgroups(%token_groups, %row_groups, 1) workgroup_size(96,1,1)`
   with `%row_groups = %rows_total / 1` — the *same formula* as the t4 kernel (verified against
   pristine :965-973). The six row bands concatenated (3072+384+3072+1024+1024+24 = 8600; +64
   conv rows = 8664) reproduce, row for row and in the same order, the grids of the five
   separate launches (96×3072, 96×384, 96×3072, 96×1024, 96×1024) plus the sink's 24 rows.
   Row r of band T therefore computes the same dot product, on the same weight bytes, from the
   same activation bytes, as row r of the original launch for T.
3. **Activation origins.** q/rel/gate read `%h16q` (as before); k reads `%hk16q` on the 32
   visits whose original k launch read `%hk16q`, else `%h16q`; v likewise (per-visit property
   extracted from each original launch line by the generator, never assumed from FULL/SWA).

**Arithmetic identity evidence** (static, from the compile reports):
- `dot_count = 32` in fused == 32 in base t4 (`static_instruction_mix.dot_count`; objdump
  `v_dot4` count 32 in both). The Q8_0 inner loop — same `g_q8_0_icodes` helper, same 34-byte
  group layout, same dot4 sequence, same f32 accumulation per row, same `g_store_row` store
  path with the same `%accumulate = %zero_i32` semantics — is instruction-for-instruction the
  t4 kernel's. Same byte order: identical view shapes (`view<7520256xi8>` etc.), identical
  weight tensors bound.
- The W2-F 5-tensor prototype (same construction, q8 arm only) independently showed dot4 32
  unchanged at +41 instructions; the 8-tensor fused kernel keeps dot4 32 at +93 vs the two
  bases — the delta is selector/branch glue, not arithmetic.

## 2. The bf16 arm (sink, k_conv, v_conv) — same reuse

The bf16 arm is the monolith's `g_ink_bf16_proj` body verbatim: same f32 accumulation
(`v_fma` 32 in base bf16 and fused), same BF16 weight byte order (sink `view<110592xi8>` =
24×4608; conv `view<147456xi8>` = 32×4608), same `%info` live-token gating read the same way.
Rows [8576,8600) compute the original sink launch's 24 rows; rows [8600,8664) compute the two
conv launches' 32+32 rows (conv visits only — the grid simply ends at 8600 elsewhere, so the
conv rows are unreachable outside the 8 FULL visits; the unused conv weight/output arguments
are bound to `%wsink_N`/`%sink_buf` and never selected).

Input-liveness at the fused position (the original bf16 launches ran later in the visit):
- `%h`, `%hk`, `%hv` are written by the visit's rms_norm kernels *before* the q/gate block
  (checked per visit: every `%hk` rms_norm precedes the q block) and are not rewritten between
  that point and the fused launch — same values the later original launches would have read.
- `%info` is written once per step (`g_token_info` at pristine :51047, before step 0) and never
  rewritten inside `@llm_advance` — stable at the fused position.

## 3. Dispatch equivalence (the wrapper logic)

- The fused launch sits in the `else` branch of `scf.if %single` inside `scf.if (t ≤ 4)` within
  `scf.if %gemm`'s else — i.e. it runs exactly when 2 ≤ t ≤ 4 (with `%gemm` = t ≥ 64 false
  throughout that band; verified: all 48 fused launches in-else, checker output in BUILD.md).
  The five launches it replaces occupied exactly this control context in all three band blocks
  (q/gate, k/v, rel — all use constant 4 for the le4 bound; verified at pristine :271, :311, :345).
- The k/v/rel t4 launches were removed (replaced by comments) because the fused launch — which
  runs under the *same* (t, %gemm, %single) condition — already wrote `%k_raw`, `%v_raw`,
  `%r_buf` earlier in the visit; no consumer sits between the fused position and the removed
  positions (the intervening blocks do not read those buffers; `qr_prep`/sconv run after).
- Sink/conv launches: wrapped in `scf.if %w4sep_N` = ¬(2 ≤ t ≤ 4), the exact complement of the
  fused launch's run condition. t = 1 or t > 4: the original launches run unchanged (same
  arguments, same order relative to each other). 2 ≤ t ≤ 4: the fused launch wrote the same
  outputs. No double-write, no skipped write, in any band.
- Ordering: kernel launches within a command dispatch in order; the fused launch's outputs are
  consumed only by later kernels (`qr_prep`, sconv, attention), as before.

## 4. What is NOT proved, and the gate that would prove it

Not proved (no execution in this lane):
- The row-band arithmetic (8576/8600/8664 boundaries) and selector select-order — verified by
  construction and typecheck, not by running a single workgroup.
- That the fused kernel's per-token guard (`%ok`, token groups of 4) behaves identically to the
  t4 kernel for every t ∈ {2,3,4} at runtime — the guard code is verbatim, but unexecuted.
- Any numerical drift — there should be none (same arithmetic order per row), but that is an
  expectation, not a measurement.

**Expected result: bit-identical.** Every output element is produced by the same instruction
sequence on the same inputs (same dot4 order, same f32 accumulator chain, same store path).
Tolerance: **0 — exact byte equality**, on `%q`, `%r_buf`, `%gate`, `%k_raw`, `%v_raw`,
`%sink_buf` (all 48 visits) and `%dyn_k`, `%dyn_v` (the 8 FULL visits), for t ∈ {2,3,4}.

**L1 shape for a follow-up window** (when a card is granted):
1. Capture phase: run `@llm_advance` at t = 2, 3, 4 on the pristine monolith
   (113c95b7…) with fixed weights and fixed input activations; dump the eight output buffers
   per visit (hash each: sha256 of the buffer bytes).
2. Run phase: same inputs on the patched monolith (3c56d474…); compare hashes.
3. PASS iff all hashes match exactly (any mismatch is a wiring bug — row offsets or selector
   order — not arithmetic; localize by bisecting the 48 visits, since each visit is an
   independent 8600-row launch).
4. Also run t = 1 and t = 8 on both: outputs must be byte-identical too (the fused kernel does
   not run there; only the wrappers differ, and they must be transparent).

L2 (content-level) is the wrong instrument for this change: it is content-only at depth and
reasoning text is not reproducible at ≥8k context on the service; a compile-time wiring change
is gated by exact buffer equality at L1, full stop.