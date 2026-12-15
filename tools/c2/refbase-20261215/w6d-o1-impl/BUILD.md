# W6-D BUILD — O1 phase-1 (FK1 family) on a monolith copy

Lane W6-D, 2026-12-15. No card, no service, no casper writes. Everything below is on `venus`.

## Input (pinned, read-only)

`/home/user/projects/loom-optimized/tmp/from-tmp-20261210/feat/casper-deployed.loom`
sha256 `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`, 5,849,037 B, 83,582 lines —
asserted inside the generator on every run; this is also the deployed card program's sha
(`lean-kernel/AGENTS.md` §1 program row).

## Build chain

```bash
cd /home/user/projects/loom-optimized/tools/c2/refbase-20261215/w6d-o1-impl
timeout 120 python3 mkw6d.py                          # generator; asserts sha + every site count
mkdir -p build
timeout 900 /home/austinsr/loom-0.3.0/.venv/bin/loom-compile fk1_standalone.loom \
  --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@g_ink_sconv_stat_add_c2304_t4 \
  --output=build/fk1_lite.hsaco --compile-report=details \
  --compile-report-output=build/fk1_lite.report.json            # exit 0
timeout 1800 /home/austinsr/loom-0.3.0/.venv/bin/loom-compile casper-deployed.w6d-o1.loom \
  --target=amdgpu:gfx1201 --format=amdgpu-hsaco --root=@g_ink_sconv_stat_add_c2304_t4 \
  --output=build/monolith_fk1lite.hsaco --compile-report=details \
  --compile-report-output=build/monolith_fk1lite.report.json    # exit 0 — WHOLE patched file
                                                                 # parse+typechecked; the 96 rewritten
                                                                 # dispatch sites typecheck against the
                                                                 # new kernel signature here
```

Base-kernel metrics extractions (`base_stat_assume.loom`, `base_commit_assume.loom`) carry the
program's own `index.assume %chan_off_arg [range(%chan_off_arg, 0, 1048576)]` before the cast —
the sconvt16 NOTES finding-2 convention — because root-scoped compiles of the pristine kernels
fail TARGET/005 otherwise (W5-B receipts `w5b-o1-design/build/g_ink_sconv_stat_c2304.report.json`,
status FAILED_PRECONDITION).

## What shipped: FK1-lite `g_ink_sconv_stat_add_c2304_t4`

Grid (t, 9) × 256. `g_ink_sconv_stat_c2304`'s body text-exact (brace-matched extraction,
mechanical SSA rename with KEEP whitelist) plus the removed `g_ink_add`'s operation
in-register behind an `%add_on` flag:

- `add_on=1` (88 sites: 40 attn-post + 48 ffn-post): live tokens store `res_in + conv`,
  dead tokens store `res_in + 0.0` — the exact value pair the separate stat (writes 0 for
  dead) + add (writes `a+b`, `a`=res_in first, matching `vector.addf %va, %vb` at :18194+)
  launches produced, in the same operand order.
- `add_on=0` (the 8 direct-write visits, steps 0,6,12,…,42): store conv / 0, exactly
  `g_ink_sconv_stat_c2304`.

The conv-state commit stays the untouched, separately ordered `g_ink_sconv_commit_cap_c2304`
launch. This is the fusion shape the shipped advance band already runs
(`g_ink_sconvt_stat_add_c2304`, :22133).

Site rewrite: inside `@llm_verify` only (pristine 66599–81623), 96 stat lines → one fused
launch each (two comment lines + launch), 88 add lines deleted, 96 commit lines untouched.
Every site's arguments come from the pristine text by regex; every substitution asserts its
count (88/8/40/48, 96 fused, 96 commits, 0 stat, 0 add post-rewrite).

## What did NOT ship: FK1-as-designed (two independent refutations)

`g_ink_sconv_stat_add_commit_c2304_t4` (DESIGN.md §5.1, grid (t+spans, 9)) is built and
compiled here as an artifact, but is **not** in the patch:

1. **Arena race (refuted, see NOTES-premises.md §3).** The conv arm reads the arena reader
   slot and the commit arm writes the writer slot in the SAME launch; `g_gdn_slots` (:18016)
   makes reader == writer whenever start != fork — the common decode regime. The separate,
   ordered stat/commit dispatches are the barrier that makes in-place history rotation
   correct. sconvt16 already refused this exact fusion once.
2. **TARGET/003, inherited (measured, this lane).** The verbatim kernel fails gfx1201
   root-compile: `index.div %chan_off_arg, %c12` in the cap branch cannot satisfy
   `amdgpu.address.u32`. The BASE kernel `g_ink_sconv_commit_cap_c2304` fails the same way
   (`build/base_commit.log`: TARGET/003 at the same div) — the obstacle is inherited, not
   introduced. A one-line variant (div on the prologue's assumed `%chan_off_b`,
   `fk1_commit_v2_standalone.loom`) compiles, and its metrics are below — but it does not
   cure refutation 1.

## Metrics (gfx1201, loom-compile 0.3.0; reports under `build/`)

| kernel | status | VGPR | SGPR | occ% | LDS | spills | wmma | dot | scal_alu | vec_alu |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| FK1-lite (shipped) | OK | 16 | 26 | 100 | 0 | 0 | 0 | 0 | 79 | 56 |
| monolith FK1-lite root emit | OK | 16 | 26 | 100 | 0 | 0 | 0 | 0 | 79 | 56 |
| FK1-as-designed v1 (verbatim) | FAILED_PRECONDITION (TARGET/003) | — | — | — | — | — | — | — | — | — |
| FK1-as-designed v2 (div fix) | OK | 18 | 26 | 100 | 0 | 0 | 0 | 0 | 184 | 65 |
| base `g_ink_sconv_stat_c2304` (+assume) | OK | 16 | 22 | 100 | 0 | 0 | 0 | 0 | 65 | 53 |
| base `g_ink_sconv_commit_cap_c2304` (+assume) | FAILED_PRECONDITION (TARGET/003, inherited) | — | — | — | — | — | — | — | — | — |
| base `g_ink_add` (W5-B receipt `../w5b-o1-design/build/g_ink_add.report.json`) | OK | 12 | 9 | 100 | 0 | 0 | 0 | 0 | 11 | 7 |

Readings: FK1-lite costs +4 SGPR and +14 scalar ALU over base stat, at unchanged occupancy
(100, max_waves-limited) and zero spills/LDS — while deleting one launch per site. The pair
it replaces was 2 launches (16+12 VGPR, 22+9 SGPR); the fused kernel is 1 launch at 16/26.
Monolith root-emit hsaco is byte-identical to the standalone hsaco
(sha256 `85946d2d…552eec6` both), and the monolith compile report is byte-identical to the
standalone report (sha256 `07e3cb54…e356` both) — the kernel's codegen does not depend on
the file it is extracted from.

## Ledger

| | pristine | FK1-lite | design's FK1-as-designed |
|---|---:|---:|---:|
| sconvt block launches in `@llm_verify` (t4-reachable) | 280 (96 stat + 96 commit + 88 add) | 192 (96 fused + 96 commit) | 96 (refuted) |
| O1 ledger (design §: 667 base) | 667 | **579** | 483 |

Static whole-band check (this lane): verify band 5158 → 5070 dispatch sites, Δ = **−88**
exactly; t4 regime walk (`w5b-o1-design/band_walk.py`, t4): 1979 → 1891, Δ = −88; sconvt
block walk: pristine `96 g_ink_sconv_stat_c2304 + 96 g_ink_sconv_commit_cap_c2304 + 88
g_ink_add` → patched `96 g_ink_sconv_stat_add_c2304_t4 + 96 g_ink_sconv_commit_cap_c2304`.
FK3 (240 → 48 as designed; sound sketch 240 → 144, see NOTES-premises.md §3) remains for a
later phase; combined sound phase-1 target: 667 → 483 via FK1-lite + FK3-sketch.

## Patch scope (verified by diff, `w6d-o1.patch`, 837 lines, 185 hunks)

- 1 hunk `@@ -20421,0 +20422,178 @@`: the FK1-lite kernel def inserted after
  `g_ink_sconv_commit_cap_c2304`'s closing brace.
- 184 hunks, all inside [67027, 81554] ⊂ verify band: 88 add sites × 2 hunks
  (stat→fused, add deleted) + 8 direct sites × 1 hunk (stat→fused).
- Byte-identical (asserted): advance band (15,762 lines), post-verify tail (1,960 lines),
  head up to the insertion.
- `g_ink_sconv_stat_c2304` def kept: still launched 8× by `@llm_advance`.
  `g_ink_add` def kept but now unreferenced anywhere in the file (0 launches) — harmless,
  whole-file compile exit 0; removal would enlarge the diff for no gain.
- `%y2` alloca kept; in the verify band it is now written and read 0 times (the 8
  direct-write fused launches bind it as `%res_in` but never load it, `add_on=0`).

## Artifact hashes (`artifacts.sha256`)

```
631fffd071a9d58981d90b51974ed89386932fc61664c88f78e5213e184922ba  casper-deployed.w6d-o1.loom
8545790a4c19131b53682aae667ef932ab744bb1023896ecee42064df2edd29f  w6d-o1.patch
378cbda048bb8346687f4c0b424888733767d6d7bbbfd59124dbcbb1ba8ef215  mkw6d.py
85946d2df41e255917288d6b7d0e13dab7772883e37b38155810f684c552eec6  build/fk1_lite.hsaco
85946d2df41e255917288d6b7d0e13dab7772883e37b38155810f684c552eec6  build/monolith_fk1lite.hsaco
```

## Traps hit (so the next lane does not hit them)

1. Kernel bodies extracted by brace matching do NOT include the closing `}`; the def line's
   `{` must be counted from the def line (the `} launch(...) {` line nets 0).
2. Both kernel bodies end with their own `kernel.return` — a two-arm kernel must strip it
   from each arm body (the first build duplicated it; PARSE/003).
3. `func.def inline` bodies: same off-by-one on the closing brace (PARSE/003 at EOF).
4. Commit arm span id: `index.sub %token_id, %tokens` — the verifier accepts it, and the
   compile confirms.
5. The cap-branch `index.div %chan_off_arg` is a gfx1201 root-compile blocker inherited
   from the base kernel (TARGET/003); any future kernel embedding the commit arm needs the
   assumed-value div or a target relaxation.