# W8-A assembly receipts (combined candidate, 2026-12-15)

All commands run from `/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w8a-combined`
on venus unless stated. Logs in `build/`. Every sha pasted is a read-back.

## Inputs (all verified before assembly)

| file | sha256 | note |
|---|---|---|
| `../../tmp/from-tmp-20261210/feat/casper-deployed.loom` (pristine monolith) | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | 83,582 lines; == live production program |
| `../w4b-gemvgroup/w4b.patch` | `2782cf97051a6d0a0d2a84f33d22c4d0bc5a89cb6bcfed0a9f62545c795aeccc` | gemv group fusion |
| `../w4b-gemvgroup/casper-deployed.w4b.loom` | `3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618` | lane artifact |
| `../w6d-o1-impl/w6d-o1.patch` | `8545790a4c19131b53682aae667ef932ab744bb1023896ecee42064df2edd29f` | FK1-lite |
| `../w6d-o1-impl/casper-deployed.w6d-o1.loom` | `631fffd071a9d58981d90b51974ed89386932fc61664c88f78e5213e184922ba` | lane artifact |
| `../w7b-fk3-sound/w7b-fk3.patch` | `d02c2104ed87e4bfbca9277aad1aabe58cb7338e349671f0b7371b7e3cd46bda` | FK3-sound |
| `../w7b-fk3-sound/casper-deployed.w7b-fk3.loom` | `e5d5f703a0181e30d2d1070f93eeb71de3d440e5df495d466dd9b866f312900e` | lane artifact |

## Disjointness

`bin/overlap_check.py` (exit 0): pairwise hunk ranges in pristine coordinates extended by 3
context lines — w4b∩w6d ∅ (margin 1,103 lines), w4b∩w7b ∅ (margin 1,107), w6d∩w7b ∅ (margin
1,527). No two patches touch the same line or context.

## Stepwise application (dispatch order w4b → w6d → w7b)

1. `patch --fuzz=0 pristine w4b.patch` → rc 0, 230 hunks, all "succeeded … at offset"
   (`build/step1-apply.log`), zero fuzz. Result `build/step1-w4b.loom` sha
   `3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618` — **byte-exact W4-B pin**.
2. w6d: **trap found.** Hunk #1 is a zero-context pure insertion (`@@ -20421,0 +20422,178 @@`);
   patch(1) cannot anchor it and after w4b's +435-line shift it inserted the FK1-lite kernel.def
   mid-kernel-body. Caught by the whole-file root-scope compile of the first assembled file:
   `error [COMPILE/STRUCTURE]: error [STRUCTURE/012]: Expected '}' at end of kernel definition`
   and `error [COMPILE/STRUCTURE]: error [STRUCTURE/049]: Invalid 'return' statement at
   combined :20422` (`build/compile-unrooted-full.log`, first attempt; that log was from the
   broken build and is retained as evidence).
   Rebuild (position-exact): the 184 anchored w6d hunks (patch file lines 182..end,
   `build/w6d-anchored-only.patch`) applied with `--fuzz=0`, all at offset +933, no fuzz
   (`build/step2-anchored.log`); the 178-line def block — verified equal to both the patch's
   `+` lines and the byte-pinned w6d artifact's lines 20422..20599 (which sit between pristine
   lines 20421 and 20422, both blank) — inserted before line 20856 of the step-1 file
   (= pristine 20421 + 435).
3. `patch --fuzz=0 step2 w7b.patch` → rc 0, 48 hunks, all at offset, no fuzz
   (`build/step3-apply.log`). Result `build/casper-deployed.w8a-combined.loom`:
   **sha256 `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`, 84,701 lines,
   5,904,465 bytes.**

## Composition invariants (step 2)

- verify band (15,129 lines) byte-identical to the w6d artifact's verify band: **True**
- advance band (16,260 lines) byte-identical to the w4b artifact's advance band: **True**
- FK1-lite def at combined line 20857, followed by `g_ink_sconv1_stat_c2304` (pristine order
  preserved).

## Order-independence (route B)

Alternate route w7b → w6d → w4b (`build/routeB*.log`, no failures): final file
**byte-identical** (`cmp` equal; sha `534f6e73…` both routes).

## Single-patch sanity reproductions (pristine + one patch = lane artifact)

- `build/sanity-w4b-alone.loom` — sha `3c56d474…` == W4-B pin ✓
- `build/sanity-w6d-alone.loom` — sha `631fffd0…` == W6-D pin ✓
- `build/sanity-w7b-alone.loom` — sha `e5d5f703a0181e30d2d1070f93eeb71de3d440e5df495d466dd9b866f312900e` == W7-B pin ✓

## Compile (gfx1201, SDK 0.3.0 `/home/austinsr/loom-0.3.0/.venv/bin/loom-compile`)

`build/compile-all.log` (all reports `status OK, code 0`):
- unrooted pristine: exit 1 `error [COMPILE/REQUEST]: unrooted module has mixed default entry
  categories; select roots explicitly` — unrooted combined: **identical rejection**. The combined
  file adds no new rejection class; root-scoped compiles are this monolith's compile mode.
- root `@g_ink_attngrp8_t4_q8_r1` → hsaco `714f50f1fe66e42fcf186bf6caba543ebc897723b30462a8a58c8ca203e5f9c4`
  == W4-B pin ✓
- root `@g_ink_sconv_stat_add_c2304_t4` (FK1-lite) → hsaco `85946d2df41e255917288d6b7d0e13dab7772883e37b38155810f684c552eec6`
  == W6-D pin ✓
- root `@g_ink_sconvt_swa_kv_prep_store` → hsaco `ba8c9cac70fbdf0f34c725ef7a7244d8c905eca3b651c291b1db568a2e33ac8f`
  == W7-B pin (== sconvt16 card-verified) ✓
- root `@g_ink_sconvt_dyn_kv_prep_store` → hsaco `e56f9c34b8dbb655824e9e20b0766c9203e56c9599d0ba7aef58880dcb54a14e`
  == W7-B pin ✓
- untouched-kernel codegen stability: `@g_ink_sconvt_stat_add_c2304` compiled from pristine AND
  combined → byte-identical hsaco `10e2ef113bdb18affcf9cb50cf037f4bc1caba619449ecc727679e659dd056a2` ✓

## Launch-count ledger (`build/ledger-final.txt`)

| count | pristine | w4b | w6d | w7b | combined |
|---|---:|---:|---:|---:|---:|
| verify-band sites (launch+apply) | 5158 | 5158 | 5070 | 5062 | **4974** |
| verify t4 walk | 1979 | — | — | — | **1795** |
| verify t1 walk | 1603 | — | — | — | **1603** |
| advance t4 walk | 1731 | — | — | — | **1603** |
| whole-file strict launch | 8239 | 8047 | 8151 | 8143 | **7863** |
| whole-file substring | 8403 | 8212 | 8316 | 8307 | **8029** |

Fail-closed reproductions of lane numbers (verify 5158/5070/5062, file_sub 8403/8307) all PASS.
Combined arithmetic: verify 5158 − 88 (FK1-lite) − 96 (FK3) = 4974 ✓; whole-file 8239 − 192
(gemv static) − 88 − 96 = 7863 ✓. The dispatch's expected 1,542 does not match any band count —
see PLAN §1 premise flag (the 1,982 capture is verify-band composition; gemv's −256 is an
advance-band runtime figure).