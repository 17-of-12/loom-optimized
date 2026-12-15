# W7-B EQUIV — what is proved about `casper-deployed.w7b-fk3.loom` vs the pristine monolith

Claim vocabulary per `lean-kernel/AGENTS.md`: proved_symbolic / proved_concrete / tested /
refuted / unsupported / timeout / not_attempted, each with scope and artifact hash.

Artifacts: patched monolith sha256 `e5d5f703a0181e30d2d1070f93eeb71de3d440e5df495d466dd9b866f312900e`,
patch `d02c2104…46bda` (w7b-fk3.patch), generator `a7f2a5a2…4ba` (mkw7b.py), root-A hsaco
`ba8c9cac…ac8f` (byte-identical to sconvt16's card-verified sconvt_A.hsaco), root-D hsaco
`e56f9c34…` (full list: `artifacts.sha256`). Pristine input `113c95b7…8224`, asserted on
every generator run.

## 1. proved_symbolic — the rewrite preserves the chain's output values and state

Scope: every (token τ, channel χ) written by the 48 rewritten else-path chains, for every
input state, at every t in [2, 8192). Argument, all steps checkable against the artifact text:

**1a. The fused kernels are the deployed ones.** The patch adds no kernel code: every
rewritten site launches `g_ink_sconvt_swa_kv_prep_store` (def :21331) or
`g_ink_sconvt_dyn_kv_prep_store` (def :21818), both byte-present in the pristine file and
already launched by @llm_advance. Root-compiling A from the pristine/patched monolith yields
hsaco sha256 `ba8c9cac…ac8f` — **byte-identical to sconvt16's card-verified `sconvt_A.hsaco`**
(inkling/tools/c2/ablation/sconvt16/run/hsaco/, sha compared this lane with `cmp`).

**1b. A (SWA, 40 sites) — fixture-proved equivalence, carried from sconvt16.** sconvt16
(card window 3, 2026-11-25) byte-compared the full arena (8,093,696 B) produced by
[A, commit] against the separated [stat K, stat V, store_swa_ring, commits] chain: fresh and
pop cases, `sample.passed=True, expectations=1, failures=0` (sconvt16 NOTES.md §"Card A/B").
The store arm is a same-thread register handoff — A's def read in full this lane: the conv
arm computes `%kout`/`%vout` per (τ, kh, lane, d∈[0,4)) and the same thread fptrunc-stores
them to the ring (`vector.store %k16, %kc[%kh, %lane, %c0]`, `%kc = buffer.view %arena[%ko]`);
there is no k_conv/v_conv global in A at all, hence no cross-workgroup read and no barrier
dependency. K-clip (`min(qk_thr/(sqrt(Σk²)+eps), 1)`) and V-norm (`rsqrtf<afn>(Σv²/128+eps)`)
match the separated store kernel's ops; the conv scales (0.4472 both planes in A) cancel in
the RMS-normalised output up to the eps term, which is below f16 precision — the byte-exact
arena comparison is the direct receipt for this, not the scale argument.

**1c. D (FULL, 8 sites) — static op-order equivalence (this lane), no fixture receipt.**
D's def (:21818-22130) and the replaced kernels' defs (`g_ink_sconv_dyn_c1024` :19880,
`g_ink_kv_prep_store` :23348) read in full and compared:

- conv: D computes `kres = x3 + Σⱼ wⱼ·x_{τ-3+j}` with `wⱼ = wk[j] + dyn[τ, kh, 3-j]`
  (dyn index 3-j confirmed identical in dyn_c1024's def, :19880+70/95/120/145), scaled by
  1/3 (D's `%sc4` = 0.3333333333333333 = dyn_c1024's `%sc`). Same operand order.
- norm+store K: D does `ksq = dotf(kconv,kconv)`, subgroup reduce, `min(qk_thr/(sqrt+eps),1)`,
  fptrunc **f8E4M3**, store via `g_kv_offset8(origins, row, pos, blocks, kv_slot*2, pool)` —
  op-for-op the paged store's K arm, with `row` from `g_gdn_span` (the stat/dyn kernels'
  own source of `row`; the paged store's `info[τ,0]` is the same value — sconvt16's
  byte-exact comparison of A relied on the same identity) and `k_plane = kv_slot*2` = the
  paged store's `layer*2` with the same `%fslot_N` argument.
- norm+store V: `rsqrtf` (no afn — the paged path's variant, distinct from the ring path's
  `rsqrtf<afn>`), `vo8 = ko8 + pool*1024` = the paged store's `vo`.
- The old chain's k_conv/v_conv f32 globals are a bit-exact roundtrip (f32 store then load),
  so D's in-register handoff produces bit-identical norm inputs; the f8E4M3 fptrunc sees the
  same f32 bits.

**1d. Ordering and disjointness (both families).** Per visit the new order is
[fused, commit_cap K, commit_cap V] vs old [conv K, commit K, conv V, commit V, store]:

- The fused kernel reads the conv-block history (`kold`/`vold` via `g_gdn_slots`) and the raw
  inputs; the commit_cap launches then rotate the conv block and capture speculative inputs.
  Dispatch order is the barrier (W6-D NOTES-premises §3): the fused kernel's history reads
  complete before any commit write — same hazard structure as the original stat-before-commit.
- Write sets are disjoint: fused writes only the ring region (`swa_off_N + …`, A) or the
  paged pool (`g_kv_offset8` over `records[4]`, D); commit_cap writes the conv block
  (`layer*79872 + off_k/off_v` …) and `sc_cap`. The commits never read the ring or the paged
  pool; the fused kernels never write the conv block or `sc_cap`. The store-before-commit
  reorder (old: store last; new: store first, inside the fused launch) is therefore safe —
  this is the exact coexistence @llm_advance has run in production since v0.1.2 ([D,
  commit_kv] and [A, commit_kv] per visit).
- The two commit_cap launches are text-verbatim from the pristine file (generator keeps them
  byte-identical; asserted), so cap semantics (speculative-span sc_cap capture) are
  unchanged — NOTES-premises.md §4: commit_kv is not cap-aware and was NOT substituted.

**1e. Everything else byte-identical.** Head (lines 1-66598), @llm_advance, and the
post-verify tail are byte-identical to the pristine file (asserted in mkw7b.py); all 48
patch hunks lie inside [66976, 81462] ⊂ verify band [66599, 81616]; no `kernel.def` edited
(count asserted); t==1 branches, %gemm paths, @llm_dflash_warm untouched.

Not proved_symbolic: that the Loom verifier's dataflow analysis accepts the substitution as
equivalent — the argument is by construction, not by an external prover. No Lean certificate
exists (not_attempted; out of lane scope).

## 2. tested — compiler-level and structural gates (all on venus, this lane)

- Whole patched file parse+typecheck: `loom-compile casper-deployed.w7b-fk3.loom
  --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@g_ink_sconvt_swa_kv_prep_store`
  exit 0 (`build/monolith_w7b_a.report.json`, status OK). All 48 rewritten dispatch sites
  typecheck against the deployed 14-/18-argument signatures — the same signatures @llm_advance
  already binds, so a arity/type mistake anywhere would fail here.
- Root A: OK, SGPR 34 / VGPR 39 / occ 100 (max_waves) / 0 spills / 0 LDS; hsaco
  `ba8c9cac…ac8f` ≡ sconvt16's card-verified sconvt_A.hsaco (cmp, this lane).
- Root D: OK, SGPR 40 / VGPR 44 / occ 100 (max_waves) / 0 spills; hsaco `e56f9c34…`.
- Base kernels: `g_ink_kv_prep_store_swa_ring` OK (17/16), `g_ink_kv_prep_store` OK (20/17);
  pristine stat/dyn root-compiles fail TARGET/005 (un-assumed chan_off cast, :19507 —
  `build/base_g_ink_sconv_stat_c1024.log`), assume-variants OK (stat 22/16, dyn 24/16).
- Dispatch census (mkw7b.py asserts, numbers pasted in BUILD.md): verify-band conv band
  240 -> 144 (stat 80->0, dyn 16->0, ring 40->0, paged 8->0, commit_cap 96->96, A 0->40,
  D 0->8); verify-band dispatch sites 5158 -> 5062 (Δ −96); whole-file kernel.launch
  8403 -> 8307; every remaining verify-band stat launch is a %gemm-path chain (swa_cur
  within +4 lines, asserted); sconv1_*/sconvt_stat_add_c2304/swa_cur counts unchanged.
- Site-count assertions in the generator: 40 SWA / 8 FULL blocks, slot set exactly
  {0..46}\{5,11,17,23,29,35,41,47} / {5,11,17,23,29,35,41,47}, no pre-existing fused launch
  in the verify band, per-block N-consistency across all five lines.

## 3. NOT proved — on-device numerical equivalence (the open gate)

`not_attempted` (no card in this lane). What remains unproven:

- That the patched program produces bit-identical logits/tokens to the deployed program on
  gfx1201 for real prompts. The value argument in §1 is at IR level plus a carried fixture
  receipt (A) plus a static comparison (D); it does not cover compiler-internal reassociation,
  arena aliasing assumptions the runtime makes, or behavior of kernels not touched.
- L1 (emulator) — SDK 0.3.0 has no numerical emulator (W6-D EQUIV.md §3: `loom-check` opens
  no device and runs no numerical checks). First on-device rung is L2 content-level.
- The L2 instrument's recorded limit applies: content-only at depth; reasoning text is not
  reproducible at >=8k context on this service (measurement, not assumption). The window
  draft gates on token-level agreement at short context + dispatch-count evidence.
- **D-specific gap**: no fixture-level arena comparison exists for `sconvt_dyn` (sconvt16's
  fixtures were SWA-shaped). D's backing is deployment + static op-order equivalence (§1c).
  A FULL/paged fixture receipt is `not_attempted` and is the natural window add-on.

## 4. refuted / corrected premises (receipts in NOTES-premises.md)

- Task census "g_dsp_kv_store_swa 2, g_dsp_kv_store_paged 1": the kernels exist but live in
  `@llm_dflash_warm` (:81739/:81809/:81880), absent from census_out.txt, outside the 240.
- W6-D's verify-band end 81623: brace-matched command end is 81616; 81623 is the
  `@llm_dflash_warm` command.def line. Both asserted in mkw7b.py; no launch lives in the gap.
- "Build the fused kernel" (task): superseded — both fused kernels are already deployed and
  card-proved (A) / production-run (D); the lane is a launch-site rewrite.