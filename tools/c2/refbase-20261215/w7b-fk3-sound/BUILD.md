# W7-B BUILD — FK3-sound (verify-band conv chains 5 -> 3 launches) on a monolith copy

Lane W7-B, 2026-12-15. No card, no service, no casper writes. Everything below is on `venus`.

## Input (pinned, read-only)

`/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom`
sha256 `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`, 83,582 lines —
asserted inside both generators on every run. Byte-identical to
`evidence/programs/llm.v0.1.2-deployed.loom` (checked this lane: same sha, diff 0 lines).

## Build chain

```bash
cd /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w7b-fk3-sound
timeout 300 python3 mkw7b.py                        # generator; sha + band + site + census asserts
mkdir -p build
timeout 1800 /home/austinsr/loom-0.3.0/.venv/bin/loom-compile casper-deployed.w7b-fk3.loom \
  --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@g_ink_sconvt_swa_kv_prep_store \
  --output=build/monolith_w7b_a.hsaco --compile-report=details \
  --compile-report-output=build/monolith_w7b_a.report.json          # exit 0 — whole patched file
timeout 1800 /home/austinsr/loom-0.3.0/.venv/bin/loom-compile casper-deployed.w7b-fk3.loom \
  --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@g_ink_sconvt_dyn_kv_prep_store \
  --output=build/monolith_w7b_d.hsaco --compile-report=details \
  --compile-report-output=build/monolith_w7b_d.report.json          # exit 0
# base-kernel metrics (pristine root compiles + assume variants, see NOTES-premises.md §5):
timeout 120 python3 mkw7b_base.py                  # base_stat/dyn_c1024_assume.loom (metrics only)
timeout 900  loom-compile <pristine> --root=@g_ink_kv_prep_store_swa_ring ... # OK
timeout 900  loom-compile <pristine> --root=@g_ink_kv_prep_store ...          # OK
timeout 900  loom-compile base_stat_c1024_assume.loom --root=@g_ink_sconv_stat_c1024 ... # OK
timeout 900  loom-compile base_dyn_c1024_assume.loom  --root=@g_ink_sconv_dyn_c1024 ...  # OK
```

## What shipped: a launch-site rewrite, no new kernel code

The fused kernels already exist in the deployed monolith and @llm_advance already launches
them (NOTES-premises.md §1). Inside `@llm_verify`'s else (t<64, t!=1) paths only:

- 40 SWA visits: [stat K, commit_cap K, stat V, commit_cap V, store_swa_ring]
  -> [g_ink_sconvt_swa_kv_prep_store, commit_cap K, commit_cap V]
- 8 FULL visits (slots 5,11,17,23,29,35,41,47): [dyn K, commit_cap K, dyn V, commit_cap V,
  paged store] -> [g_ink_sconvt_dyn_kv_prep_store, commit_cap K, commit_cap V]

Fused launches are modelled on @llm_advance's deployed lines (:59859 / :60236) with the
per-site slot/swa_off/kconv/vconv names captured from the pristine text by regex (never
retyped); the two commit_cap lines per site are kept verbatim. Untouched: t==1 branches,
%gemm (t>=64) paths (swa_cur reads the k_conv/v_conv globals the fused kernels don't write),
@llm_advance, @llm_dflash_warm, every kernel.def.

## Ledger

| | pristine | W7-B |
|---|---:|---:|
| verify-band conv band launches (the task's 240 scope) | 240 (80 stat + 16 dyn + 40 ring + 8 paged + 96 commit_cap) | **144** (40 A + 8 D + 96 commit_cap) |
| verify-band dispatch sites (kernel.launch + template.apply) | 5158 | **5062** (Δ −96) |
| verify-band kernel.launch | 4006 | 3910 |
| verify-band template.apply | 1152 | 1152 (unchanged) |
| whole-file kernel.launch | 8403 | 8307 |
| commit_cap launches (file-wide, incl. %gemm paths) | 176 | 176 (unchanged) |
| O1 ledger (W6-D design domain: 667 base) | 667 -> 579 (FK1-lite) | **483** when W6-D + W7-B are combined |

W6-D's FK1-lite (c2304 stat+add family) and this lane (c1024/dyn K/V conv family) touch
disjoint kernels and disjoint hunks; the combined patch is the controller's to assemble.
Combined sound phase-1 target 667 -> 483 (W6-D NOTES-premises §3) is met arithmetically:
579 − 96 = 483.

## Metrics (gfx1201, loom-compile 0.3.0; reports under `build/`)

| kernel | status | SGPR | VGPR | occ% | spills | LDS | scal_alu | vec_alu |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| A `g_ink_sconvt_swa_kv_prep_store` (40 sites) | OK | 34 | 39 | 100 (max_waves) | 0 | 0 | 107 | 207 |
| D `g_ink_sconvt_dyn_kv_prep_store` (8 sites) | OK | 40 | 44 | 100 (max_waves) | 0 | 0 | 139 | 244 |
| base `g_ink_sconv_stat_c1024` (+assume) | OK | 22 | 16 | 100 | 0 | — | 63 | 53 |
| base `g_ink_sconv_dyn_c1024` (+assume) | OK | 24 | 16 | 100 | 0 | — | 72 | 59 |
| base `g_ink_kv_prep_store_swa_ring` | OK | 17 | 16 | 100 | 0 | — | 30 | 83 |
| base `g_ink_kv_prep_store` (paged) | OK | 20 | 17 | 100 | 0 | — | 33 | 118 |
| base `g_ink_sconv_stat_c1024` (pristine root) | FAILED (TARGET/005, un-assumed chan_off cast :19507) | — | — | — | — | — | — | — |
| base `g_ink_sconv_dyn_c1024` (pristine root) | FAILED (TARGET/005, un-assumed chan_off cast :19889) | — | — | — | — | — | — | — |

Readings: per SWA visit the conv band goes 5 dispatches -> 3; the fused A replaces
stat+stat+store (3 launches, 22+22+17 SGPR / 16+16+16 VGPR across three kernels) with one
34/39 kernel at unchanged occupancy and zero spills. sconvt16's on-card measurement of the
same kernel in the [A, commit_kv] form: chain span 10,200 -> 4,120 ns (−59.6%, fresh; t=16).
The W7-B form keeps 2 commit_cap dispatches (cap semantics, NOTES-premises.md §4), so the
expected span saving is smaller than −59.6% — the window measures it (WINDOW-PRE-REG.md H3).

A's monolith-root hsaco is **byte-identical to sconvt16's card-verified sconvt_A.hsaco**
(sha256 `ba8c9cac70fbdf0f34c725ef7a7244d8c905eca3b651c291b1db568a2e33ac8f`, `cmp` this lane)
— the deployed A is the sconvt16-verified A at codegen level.

## Patch scope (verified by diff, `w7b-fk3.patch`)

- 626 lines, 48 hunks, all inside [66976, 81462] ⊂ verify band [66599, 81616].
- Each hunk: 3 deletions (stat/dyn K, stat/dyn V, store) + 1 addition (fused launch) +
  2 context commit_cap lines kept verbatim.
- Byte-identical (asserted in mkw7b.py): head (lines 1-66598), post-verify tail
  (81617-83583). `kernel.def export` count unchanged.

## Artifact hashes

See `artifacts.sha256` (input, patched monolith, patch, both generators, every hsaco and
report). Key rows:

```
113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224  <pristine monolith>
e5d5f703a0181e30d2d1070f93eeb71de3d440e5df495d466dd9b866f312900e  casper-deployed.w7b-fk3.loom
d02c2104ed87e4bfbca9277aad1aabe58cb7338e349671f0b7371b7e3cd46bda  w7b-fk3.patch
ba8c9cac70fbdf0f34c725ef7a7244d8c905eca3b651c291b1db568a2e33ac8f  build/monolith_w7b_a.hsaco (== sconvt16 sconvt_A.hsaco)
e56f9c34b8dbb655824e9e20b0766c9203e56c9599d0ba7aef58880dcb54a14e  build/monolith_w7b_d.hsaco
```

## Traps hit (so the next lane does not hit them)

1. The verify band carries TWO conv chains per visit (%gemm t>=64 path + else t<64 path);
   a naive "replace every 5-launch stat chain" also hits the %gemm path, which must keep the
   k_conv/v_conv globals for swa_cur. Site matching must require the 5th line to be the
   store (ring/paged), not swa_cur.
2. `g_ink_sconv_commit_kv_c1024` (the advance band's fused commit) is NOT cap-aware — no
   sc_cap path. Never substitute it for commit_cap in @llm_verify.
3. W6-D's band end 81623 is the @llm_dflash_warm command.def line, not the llm_verify
   closing brace (81616, brace-matched). The gap carries no launches; both bounds are
   asserted in mkw7b.py.
4. c1024 stat/dyn root-compiles fail TARGET/005 on the un-assumed `%chan_off_arg` cast
   (:19507) — same family as the c2304 trap; the assume-variant (sconvt16 finding-2
   convention, deployed precedent commit_kv :21636) is the metrics path.
5. A census-style count of `kernel.launch` over "the band" must use the band's true end:
   the patched file is 96 lines shorter, so a fixed [66599, 81616] slice on the patched file
   silently includes @llm_dflash_warm lines (this lane's first band recount did; corrected
   to [66599, 81520]).
6. `diff -u` embeds source-file mtimes in its `---`/`+++` header, so a patch generated by
   re-running the script has a different sha every run even when the hunks are identical.
   Fixed with explicit `--label=` on both sides; the patch sha is now deterministic across
   runs (verified: two consecutive generator runs, same sha `d02c2104…46bda`). Without this,
   the window's "re-run the generator, assert the patch sha" step (WINDOW-PRE-REG.md §3)
   would fail closed on a timestamp.