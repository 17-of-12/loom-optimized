# W6-D premise checks (run before writing the generator)

All line numbers on the pristine copy `casper-deployed.pristine.loom`
(sha256 `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`, 83,582 lines,
verified identical to `/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom`).

## 1. Site structure (census re-verified by grep, this lane)

| band (pristine lines) | stat_c2304 | commit_cap_c2304 | g_ink_add |
|---|---:|---:|---:|
| `@llm_verify` 66599–81623 | 96 | 96 | 88 |
| `@llm_advance` 50837–66598 | 8 | 0 | 0 |
| `@llm_dflash_warm`+ 81624+ | 0 | 0 | 0 |

`@llm_verify` = command.def at :66599; next command (`@llm_dflash_warm`) at :81624 → region end 81623.
Block shape per visit (e.g. step 1, :67313-67317): `scf.if %single { sconv1_stat_add } else {
stat_c2304 ; commit_cap_c2304 ; [g_ink_add] }`. attn-post add visits: add = `(%t, %x, %y2, %ffn_inp)`;
ffn-post (all 48): add = `(%t, %ffn_inp, %y2, %x)`; the 8 direct-write visits (out arg `%ffn_inp`
on the stat line, no add line). `%off_ap = index.constant 24576` (:66629), `%off_fp = 52224`,
`%zero_i32`/`%one_i32` in scope (:66631-66632). `%t`/`%spans` = `config.get` (:66603-66604).

`%y2` usage in the verify band: 177 sites = 1 alloca + 88 stat writes + 88 add reads — nothing
else touches it (fusing stat+add makes it dead in this band; the alloca stays, harmless).

## 2. CONTROL-FLOW CORRECTION to DESIGN.md §5.0

The c2304 sites sit in `scf.if %single`'s **else** only — there is **no ¬gemm guard** around them
(read at :67024-67029). They therefore execute for every t ≠ 1, including 5 ≤ t < 64 and t ≥ 64.
The design's claim "every replaced site already sits in ¬single ∧ ¬gemm context … the fused exports
are unreachable at t≥64" is **false for these sites**; the W5-B walker (t4 regime) counted them as
reachable-at-t4, which is all the census needs, but the transparency claim does not follow.
In-place substitution is still value-correct at every t (grid adapts: t + spans), but the L1 gate's
"t=8 transparency: fused kernels do not run there" premise must be replaced by "t=8 outputs are
bit-identical pristine vs patched".

## 3. READER == WRITER — the design's race-freedom premise is REFUTED

`g_gdn_slots` (:18016-18034):
```
%reader64 = scf.select %at_fork, %read64, %write64 : i64     ; at_fork = (start64 == fork64)
%writer   = write64 + layer_bytes                            ; always
```
select(cond, a, b) = cond ? a : b (direction confirmed on mkw4b.py's base-selector usage).
So **non-fork ⇒ reader = writer = write64**: the history the conv arm READS is the same arena
bytes the commit arm WRITES. Three independent in-tree confirmations:

1. `g_ink_sconv_replay_all` (:21012) comment: "Compute 3 new history values BEFORE writing
   (reader == writer in-place safe!)" — the deployed code knows reader == writer happens and is
   made safe by in-workgroup load-then-store ordering.
2. `inkling/tools/c2/ablation/sconvt16/gen_sconvt_inputs.py:19-21`: the pop case is
   "populated ring, fresh=0, **at_fork=0 so reader=writer**"; origins fixture = `origins(0,0,0)`.
3. sconvt16 NOTES.md: the 5-launch SWA chain was fused into **two** launches (A conv+store,
   B commit) and the one-launch form was explicitly declined: "the 1-launch form needs A to detect
   span-end per token and re-prove" — this project already refused conv-read + commit-write inside
   one kernel once.

Consequence: FK1-as-designed (conv arm + commit arm in one launch) and FK3-as-designed (store arm
inline conv + commit arm in one launch) race in the non-fork regime: the conv/store arm's history
loads can observe the commit arm's in-flight history stores. The original program is safe only
because stat (read) and commit (write) are SEPARATE, ORDERED dispatches — the 691 ns dispatch gap
the design wants to delete is also the barrier that makes in-place rotation correct.
The reference agrees: ref `inkling_conv_res` (conv+res) and `inkling_conv_commit`/`attn_post`
commit arms are separate launches; the reference never reads conv history and writes it in one launch.

**Sound phase-1 shape: fuse stat+add only (commit stays a separate ordered launch).**
280 → 192 (96 fused stat+add + 96 commit), Δ = −88, not −184. Kernel name
`g_ink_sconv_stat_add_c2304_t4`; the shipped advance-band `g_ink_sconvt_stat_add_c2304`
(:22133, VGPR 16 / SGPR 24 / occ 100 per W5-B receipt) proves this exact fusion shape in production.
The FK1-as-designed kernel is still built and compiled here (metrics + refutation artifact), but it
is NOT shipped in the patch.

FK3 status: same refutation. Sound sketch (not built this lane): fuse {stat/dyn K, stat/dyn V,
store} per visit into one launch (inline conv for both planes, K-clip/V-norm/f16/store), commits
stay separate: 240 → 144 (48 fused + 96 commit), Δ = −96. Combined with FK1-lite: 667 → 483.

## 4. Compile facts

- Root-scoped compile of stat_c2304 / commit_cap_c2304 from the pristine file FAILS
  (TARGET/005; W5-B receipts `w5b-o1-design/build/g_ink_sconv_stat_c2304.report.json` etc. carry
  status FAILED_PRECONDITION, no hsaco). sconvt16 NOTES finding 2 documents the convention: insert
  the program's own t==1-kernel assume `index.assume %chan_off_arg [range(%chan_off_arg, 0, 1048576)]`
  before the cast for standalone extraction; the new kernels carry it natively.
- sconvt16 NOTES finding 3: "SSA names are unique per kernel scope, not per scf.if" — the two-arm
  FK1 must rename each arm's SSA names; mkw6d.py does this mechanically with an assert-every-site policy.
- Report fields: `target_resources.{scalar,vector}.final.register_count`,
  `target_resources.occupancy_percent`, `.limiting_resource`; `static_instruction_mix.{wmma_count,
  dot_count,scalar_alu_count,vector_alu_count}`; `allocation.spill_count`; LDS via
  `residency_constraints.rows[name==amdgpu.lds].units`.
- **TARGET/003 inherited by the commit arm (measured this lane, `build/base_commit.log`):**
  root-compiling `g_ink_sconv_commit_cap_c2304` on gfx1201 fails at the cap branch's
  `index.div %chan_off_arg, %c12` — `amdgpu.address.u32` unsatisfied. The same div blocks the
  verbatim FK1-as-designed kernel (`build/fk1_commit.log`). A one-line variant dividing the
  prologue's ASSUMED `%chan_off_b` compiles (`fk1_commit_v2_standalone.loom`, VGPR 18 / SGPR 26 /
  occ 100 / 0 spills, `build/fk1_commit_v2.report.json`). This is a second, independent obstacle
  to FK1-as-designed on top of the §3 race: any future kernel embedding the commit arm needs the
  assumed-value div (or a target relaxation) before it can produce a root-compile receipt.
- No numerical emulator in SDK 0.3.0: `loom-check` is a diagnostics runner ("No device is opened
  and numerical checks are not executed", `--agents_md` read this lane). The equivalence ladder's
  first on-device rung is L2 content-level (docs/23, as cited in lean-kernel/AGENTS.md §1).