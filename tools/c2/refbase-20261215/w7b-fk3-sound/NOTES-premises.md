# W7-B NOTES — premises, corrections, findings

Lane W7-B, 2026-12-15. No card, no service, no casper writes. Everything on `venus`.
Claim vocabulary per `lean-kernel/AGENTS.md`; receipts in `BUILD.md` / `EQUIV.md` / `artifacts.sha256`.

## 1. The task's central premise, corrected: the fused kernels already exist and ship

The task planned to build the FK3-sound fused kernel ({stat/dyn K, stat/dyn V, store} per
visit, commits separate). Finding: the deployed monolith (sha `113c95b7…`, = `evidence/
programs/llm.v0.1.2-deployed.loom`, byte-identical — checked this lane) **already contains
both fused kernels and @llm_advance already launches them in production** for every t>=2
visit:

- `g_ink_sconvt_swa_kv_prep_store` def :21331 — stat K+V conv + ring store, grid (t,1)x256,
  14 launch args; launched 40x by @llm_advance (:51220…:66174, one per SWA visit).
- `g_ink_sconvt_dyn_kv_prep_store` def :21818 — dyn K+V conv + paged store, grid (t,1)x256,
  18 launch args; launched 8x by @llm_advance (:52510…:66445, one per FULL visit).

So W7-B is a **launch-site rewrite** inside `@llm_verify`'s else (t<64) paths — zero new
kernel code. The 240 -> 144 arithmetic of NOTES-premises.md §3 (W6-D) holds unchanged:
48 visits x 5 launches -> 48 visits x 3, Δ = −96.

## 2. Census corrections (task facts vs the pinned file)

- `g_dsp_kv_store_swa 2, g_dsp_kv_store_paged 1` (task) — these kernels exist (defs :40708,
  :40837) and are launched 2x + 1x, but **inside `@llm_dflash_warm`** (:81739, :81809,
  :81880 — after the verify band), on the DSpark warm path (%carry/%kcn dataflow). They are
  NOT in the W5-B census_out.txt (checked: zero occurrences there) and NOT in the 240-launch
  conv band. Out of scope for this lane; the task's census set conflated the two.
- The task's other four counts (stat_c1024 80, dyn_c1024 16, kv_prep_store 8,
  kv_prep_store_swa_ring 40) are confirmed **as the @llm_verify else-path conv band**:
  census_out.txt line numbers match the pinned file's launches exactly (e.g. :66979 stat K,
  slot_0, arg list identical). 80+16+8+40 = 144 kernel launches + 96 commit_cap = 240.
- The census's per-step kernel list shows 5 conv launches per step; the current file has 10
  per SWA visit because the verify band carries TWO paths per visit (see §3). The census
  counts are else-path-scoped — which is exactly the task's 240 scope.

## 3. The verify band has two conv paths per visit; only one is fusible

Per SWA visit in `@llm_verify` (pristine :66599-81616, brace-matched end; W6-D's recorded
81623 is the `@llm_dflash_warm` command.def line — the gap lines carry no launches):

- `%gemm` path (t>=64 prefill): [stat K, commit_cap K, stat V, commit_cap V, **swa_cur**] —
  swa_cur reads the k_conv/v_conv f32 globals, which the fused kernels do NOT write.
  NOT fusible with A/D without a kernel change. 80 stat + 80 commit_cap live here.
- `else` path (t<64 decode, t!=1): [stat K, commit_cap K, stat V, commit_cap V,
  **store_swa_ring**] — the task's target. -> [A, commit_cap K, commit_cap V].

Same split for FULL visits: %gemm path vs else path with [dyn K, commit_cap K, dyn V,
commit_cap V, **paged store**] -> [D, commit_cap K, commit_cap V]. The t==1 branches
(sconv1_swa / sconv1_dyn_kv_prep_store) are already fused upstream and untouched.

## 4. "Commits stay separate" is REQUIRED, not just conservative

The advance band pairs its fused kernel with `g_ink_sconv_commit_kv_c1024` (fused K+V
commit, 1 launch). That kernel is **not cap-aware**: no `%sc_cap` parameter, no speculative
span branch (def :21629 read in full this lane). The verify band verifies speculative spans
and must keep `g_ink_sconv_commit_cap_c1024`'s sc_cap capture path (speculative spans, flag
bit 4, store their conv inputs instead of rotating history). Substituting commit_kv for
commit_cap in the verify band would corrupt conv history on rejected candidates. The patch
therefore keeps BOTH commit_cap launches per visit verbatim — 176 commit_cap launches,
count unchanged (asserted).

## 5. TARGET/005 applies to the c1024 stat/dyn root compiles (measured)

Root-compiling pristine `g_ink_sconv_stat_c1024` and `g_ink_sconv_dyn_c1024` on gfx1201
fails: `index_cast.offset_non_negative requires range [0, 2^63-1]` at the un-assumed
`%chan_off = index.cast %chan_off_arg` (:19507 stat, :19889 dyn; receipts
`build/base_g_ink_sconv_stat_c1024.log`, `build/base_g_ink_sconv_dyn_c1024.log`).
The deployed c1024-family kernels that carry an assume in the prologue (commit_kv :21636
`%off_k_b = index.assume %off_k_arg [range(%off_k_arg, 0, 1048576)]`) are the program's own
convention (sconvt16 NOTES finding 2). Metrics for the base stat/dyn were taken from
assume-inserted variants (`mkw7b_base.py` -> `base_stat_c1024_assume.loom`,
`base_dyn_c1024_assume.loom`; both root-compile OK). The fused kernels A/D carry the assume
natively and root-compile clean from the patched monolith.

## 6. Receipt coverage: A is fixture-proved; D is not (honest gap)

- **A (`sconvt_swa`)**: sconvt16 (card window 3, 2026-11-25, gfx12) verified A against the
  separated chain — full-arena byte comparison (diff_arena.py, 8,093,696 B), fresh + pop
  cases, `sample.passed=True, expectations=1, failures=0` — and measured the fused chain
  span 10,200 -> 4,120 ns (−59.6%, but that form is [A, commit_kv] = 2 dispatches; the
  W7-B form keeps 2 commit_cap dispatches, so the span saving will be smaller — the window
  measures it). **This lane added**: root-compiling A from the pinned monolith yields an
  hsaco **byte-identical** to sconvt16's card-verified `sconvt_A.hsaco`
  (sha256 `ba8c9cac70fbdf0f34c725ef7a7244d8c905eca3b651c291b1db568a2e33ac8f` both) — the
  deployed A IS the sconvt16-verified A at codegen level.
- **D (`sconvt_dyn`)**: no fixture receipt exists (sconvt16 fixtures were SWA-shaped only;
  a FULL/paged fixture needs the records[4] page-pool origins). Backing: (a) D ships in the
  deployed program and @llm_advance has run it in production since v0.1.2; (b) this lane
  read both D's def and the (dyn_c1024 + kv_prep_store) defs in full and compared op-order
  (EQUIV.md §1): same inputs, same ops, same order; the old chain's f32 global roundtrip
  (k_conv/v_conv) is bit-exact, so the in-register handoff is value-identical; (c) the
  window's G2 token parity covers FULL layers on every prompt. A fixture-level D receipt is
  `not_attempted` here and is the natural add-on for the measurement window.

## 7. Dead end tried

None reached within the lane. Two searches that returned nothing and were dropped:
a kernel.def for `g_ink_sconvt_swa_kv_prep_store` anywhere under /home/user/projects/inkling
(sconvt16's fused program lived in a now-gone tmp path, `$INK/tmp/reproduce/sconvt16/
llm.sconvtfuse.loom`); the hsaco comparison in §6 replaced the source-text comparison it
would have served.