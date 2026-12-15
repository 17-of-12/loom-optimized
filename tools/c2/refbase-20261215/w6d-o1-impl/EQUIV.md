# W6-D EQUIV — what is proved about `casper-deployed.w6d-o1.loom` vs the pristine monolith

Claim vocabulary per `lean-kernel/AGENTS.md`: proved_symbolic / proved_concrete / tested /
refuted / unsupported / timeout / not_attempted, each with scope and artifact hash.

Artifacts: patched monolith sha256 `631fffd0…922ba`, patch `8545790a…d29f`, generator
`378cbda0…f215`, FK1-lite hsaco `85946d2d…eec6` (full list: `artifacts.sha256`).

## 1. proved_symbolic — the fused kernel computes the pair's exact output values

Scope: every (token τ ∈ [0,t), channel χ ∈ [0,2304)) of every one of the 96 rewritten sites,
for every input state. Argument, all steps checkable against the artifact text:

- **add_on=1 sites (88).** The original pair per site: (a) `g_ink_sconv_stat_c2304` writes
  `o[τ,χ] = 0.4472135954999579·(x3 + Σᵢ wᵢ·xᵢ)` for live τ and χ<2304, `0.0` for dead τ
  (body at pristine :20041, extracted verbatim by `mkw6d.py` — brace-matched, sha-pinned);
  (b) `g_ink_add` (:18194) writes `out[τ,χ] = a[τ,χ] + b[τ,χ]` for ALL τ, χ (grid (t,3)×256,
  `vector.addf %va, %vb`, a=res_in first), with b = the stat output (0 for dead τ).
  The fused kernel writes `res_in + conv` (live) and `res_in + 0.0` (dead) with the same
  operand order (`scalar.addf %ain_s, %y_s`). IEEE-754 addition is deterministic per operand
  pair, so the fused value equals the pair's composed value bit-for-bit, including the
  −0.0/+0.0 corner (both paths compute `r + 0.0`, never `r` directly).
- **add_on=0 sites (8, steps 0,6,…,42).** Original: stat writes conv/0 straight to `%ffn_inp`,
  no add. Fused with `add_on=0`: same stores, `res_in` bound but never loaded.
- **Coverage.** The fused grid (t,9)×256 covers every (τ,χ) the stat launch covered; the add
  launch covered every (τ,χ) too (no liveness gate), so no address the pair wrote is left
  unwritten, and none written by the pair is skipped.
- **Ordering.** Fused launch takes the stat launch's position (before the commit launch); the
  add launch's position (after commit) is vacated. Fused reads: `%y` (cur), arena reader slot,
  weights, `res_in`; writes: `out`. Commit reads `%y`, origins, metadata, arena reader slot
  (fallback path), writes arena writer slot + `sc_cap`. No read-write set overlap between
  fused and commit; the fused→commit order preserves the original stat→commit→add hazard
  structure (history read before history overwrite).
- **Everything else byte-identical.** Advance band, post-verify tail, and head up to the
  kernel-def insertion are byte-identical to the pristine file (asserted in this lane's diff
  check: 15,762 / 1,960 lines respectively); the 96 commit launches are text-untouched.

Not proved_symbolic: that the Loom verifier's dataflow analysis accepts the fused kernel as
equivalent — the argument above is by construction, not by an external prover. No Lean
certificate exists for either kernel (not_attempted; the wavetheorem ladder is out of this
lane's scope).

## 2. tested — compiler-level and structural gates (all on venus, this lane)

- Whole patched file parse+typecheck: `loom-compile casper-deployed.w6d-o1.loom --root=@g_ink_sconv_stat_add_c2304_t4`
  exit 0 (`build/monolith_fk1lite.log`; report sha `07e3cb54…e356`). All 96 dispatch sites
  typecheck against the new 13-argument signature; a signature/arity mistake anywhere in the
  83,864-line file would fail here.
- FK1-lite root-compile: exit 0, hsaco `85946d2d…eec6`, status OK, VGPR 16 / SGPR 26 / occ 100
  / 0 spills / 0 LDS (metrics_out.txt).
- Standalone ≡ monolith codegen: hsaco byte-identical between `fk1_standalone.loom` and the
  patched monolith roots (same sha256); reports byte-identical too.
- Dispatch census: static verify-band sites 5158 → 5070 (Δ −88 exactly); t4-regime walk
  (`w5b-o1-design/band_walk.py`): 1979 → 1891 (Δ −88); sconvt block 280 → 192.
- Site-count assertions in the generator: 96 fused / 96 commit / 0 stat / 0 add in the verify
  band; flag split 40+48 add_on=1, 8 add_on=0; every site regex-anchored to its step header.

## 3. NOT proved — on-device numerical equivalence (the open gate)

`not_attempted` (no card in this lane). What remains unproven:

- That the patched program produces bit-identical logits/tokens to the deployed program on
  gfx1201 for real prompts. The value argument in §1 is at IR level; it does not cover
  compiler-internal reassociation, arena aliasing assumptions the runtime makes, or any
  behavior of kernels I did not touch.
- L1 (emulator) — there is no numerical emulator in SDK 0.3.0 (`loom-check` is a diagnostics
  runner: "No device is opened and numerical checks are not executed"; checked this lane).
  So the ladder's first on-device rung is L2 content-level, per `docs/23` as cited in
  `lean-kernel/AGENTS.md` §1.
- The L2 instrument's known limit applies as recorded: content-only at depth; reasoning text
  is not reproducible at ≥8k context on this service (measurement, not assumption). The window
  draft therefore gates on token-level agreement at short context + dispatch-count evidence,
  not on reasoning-text identity.

## 4. refuted (carried from NOTES-premises.md, receipts there)

- DESIGN.md §5.0's "sites sit in ¬single ∧ ¬gemm context" — false: the c2304 sites sit in
  `scf.if %single`'s else only; they run for every t ≠ 1 including t ≥ 64. In-place
  substitution is still value-correct at every t (grid adapts), but the L1 gate premise
  "fused kernels do not run at t=8" must become "t=8 outputs bit-identical".
- DESIGN.md §5.1/§5.3's race-freedom premise for single-launch conv+commit fusion —
  refuted by `g_gdn_slots` (:18016) reader==writer in the non-fork regime, corroborated by
  `g_ink_sconv_replay_all` (:21012) and sconvt16's own refusal. Hence FK1-lite ships and
  FK1-as-designed does not.
- DESIGN.md's implicit "commit_cap_c2304 is root-compilable" — refuted: TARGET/003 inherited
  (`build/base_commit.log`).