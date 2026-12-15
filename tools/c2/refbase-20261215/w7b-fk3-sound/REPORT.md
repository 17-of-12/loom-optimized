# W7-B REPORT — FK3-sound: fuse K/V conv + store per visit, commits stay separate (240 -> 144)

Lane W7-B, 2026-12-15. Host: venus only. No card, no service, no casper writes, no git commit.
Work dir: `/home/user/projects/loom-optimized/tools/c2/refbase-20261215/w7b-fk3-sound/`.
Cited, not restated: `lean-kernel/AGENTS.md` (floor), `loom-optimized/AGENTS.md` §1-§3
(records bind numbers), `docs/45-PROFILING-STACK.md` (window H2).

## What I was asked

Build the FK3-sound patch: inside `@llm_verify`'s conv bands, fuse {stat/dyn K, stat/dyn V,
store} per SWA/FULL visit into one launch, keep commits separate; census-verify 240 -> 144
launches; produce a compiled patched monolith, EQUIV doc, and window pre-registration draft,
modelled on W6-D's artifacts (`mkw6d.py`, `WINDOW-PRE-REG.md`, `EQUIV.md`).

## What I did

1. **Census correction first.** The pinned monolith (sha `113c95b7…`, = `llm.v0.1.2-deployed.loom`)
   **already ships both fused kernels** — `g_ink_sconvt_swa_kv_prep_store` (:21331) and
   `g_ink_sconvt_dyn_kv_prep_store` (:21818) — and `@llm_advance` launches them 40x + 8x in
   production. So the lane became a **launch-site rewrite** inside `@llm_verify`'s else
   (t<64) paths, zero new kernel code. Also: the task's `g_dsp_kv_store_swa/paged` counts
   belong to `@llm_dflash_warm` (:81739/:81809/:81880), are absent from `census_out.txt`,
   and are outside the 240. See `NOTES-premises.md` §1-§2.
2. **Generator** `mkw7b.py` (W6-D pattern: input sha asserted, brace-matched verify band
   [66599, 81616], regex-captured per-site names, 40 SWA + 8 FULL block asserts, census
   asserts, head/tail byte-identical asserts). Fused launches modelled on @llm_advance's
   deployed lines; the two `commit_cap` launches per site kept verbatim — **required**, not
   conservative: `commit_kv` is not cap-aware (def :21629 read; no sc_cap path) and the
   verify band verifies speculative spans. `mkw7b_base.py` builds assume-variants for base
   metrics (TARGET/005 trap, NOTES §5).
3. **Compiled**: whole patched file exit 0; root A and root D OK; base kernels measured;
   both pristine stat/dyn root-compiles captured as TARGET/005 failure receipts.
4. **Cross-campaign receipt**: root-A hsaco from the pinned monolith is **byte-identical**
   to sconvt16's card-verified `sconvt_A.hsaco` (sha `ba8c9cac…ac8f`, `cmp`):
   `ba8c9cac70fbdf0f34c725ef7a7244d8c905eca3b651c291b1db568a2e33ac8f` both.
5. **Docs**: `EQUIV.md`, `BUILD.md`, `WINDOW-PRE-REG.md` (draft), `NOTES-premises.md`,
   `records-w7b-fk3.json`, `artifacts.sha256` (26 rows).

Commands (all in the work dir):
`python3 mkw7b.py`; `loom-compile casper-deployed.w7b-fk3.loom --target=amdgpu:gfx1201
--root=@g_ink_sconvt_swa_kv_prep_store --format=amdgpu-hsaco` (and `…_dyn_…`); base
root-compiles + assume variants per `BUILD.md`.

## What I measured

Generator final run (`build/generator_run_final.txt`):

```
launch @g_ink_sconv_stat_c1024: 240 -> 160        (160 = %gemm paths, untouched)
launch @g_ink_sconv_dyn_c1024: 16 -> 0
launch @g_ink_kv_prep_store_swa_ring: 40 -> 0
launch @g_ink_kv_prep_store[: 8 -> 0
launch @g_ink_sconv_commit_cap_c1024: 176 -> 176  (unchanged)
launch @g_ink_sconvt_swa_kv_prep_store: 40 -> 80  (advance 40 + verify 40)
launch @g_ink_sconvt_dyn_kv_prep_store: 8 -> 16
launch @g_ink_sconv1_swa_kv_prep_store: 80 -> 80 / sconv1_dyn: 16 -> 16 /
sconvt_stat_add_c2304: 176 -> 176 / swa_cur: 80 -> 80  (must be equal: all equal)
head (lines 1..66598) byte-identical: OK ; tail (81617..83583) byte-identical: OK
patch: 626 lines, 48 hunks ; out sha256: e5d5f703a0181e30d2d1070f93eeb71de3d440e5df495d466dd9b866f312900e
```

Verify-band conv band: **240 -> 144** (40 A + 8 D + 96 commit_cap); verify-band dispatch
sites 5158 -> 5062 (Δ−96); whole-file kernel.launch 8403 -> 8307. O1 ledger: 579 − 96 =
**483** when combined with W6-D (target met arithmetically; assembly is the controller's).

Compile metrics (gfx1201, `build/*.report.json`):

| kernel | status | SGPR/VGPR | occ% | spills |
|---|---|---:|---:|---:|
| A `sconvt_swa_kv_prep_store` | OK | 34/39 | 100 (max_waves) | 0 |
| D `sconvt_dyn_kv_prep_store` | OK | 40/44 | 100 (max_waves) | 0 |
| base stat_c1024 (+assume) | OK | 22/16 | 100 | 0 |
| base dyn_c1024 (+assume) | OK | 24/16 | 100 | 0 |
| base swa_ring / paged store | OK | 17/16, 20/17 | 100 | 0 |
| base stat/dyn pristine root | FAILED (TARGET/005 :19507 / :19889) | — | — | — |

Equivalence status (`EQUIV.md`, claim vocabulary with scope + hashes):
- A: **proved_symbolic** — construction + sconvt16 card receipt (full-arena byte comparison
  8,093,696 B, fresh+pop, `sample.passed=True`) + this lane's byte-identical hsaco.
- D: **proved_symbolic** — static op-order equivalence (defs read in full; f32 roundtrip
  bit-exact so in-register handoff is value-identical) + production use since v0.1.2.
  **No fixture receipt** — `not_attempted`; flagged as the window's natural add-on.
- On-device numerical equivalence: **not_attempted** (no card); window gate G2.

## What I conclude

The 240 -> 144 patch is buildable, compiles clean at both fused roots, preserves all commit
semantics and every non-band byte, and reduces verify-band dispatches by 96 per pass. A's
equivalence rides on a card-proved hsaco; D's on a full static comparison plus production
history. The patch is a deployment candidate pending the pre-registered window
(`WINDOW-PRE-REG.md`), which I did not run (not authorized, and no card in this lane).

## What I could not determine

- On-device behavior (token parity, span saving, tok/s): needs the card window. H3's
  expected saving is bounded between ~1.4 µs/visit (2 dispatch gaps, sconvt16 overhead
  scaling) and sconvt16's measured 6.1 µs (2-dispatch form); where it lands is measured,
  not predicted.
- A fixture-level arena receipt for `sconvt_dyn` (FULL/paged origins not built).
- Whether the combined W6-D + W7-B patch (667 -> 483) assembles cleanly — disjoint hunks
  are argued, not run.

## Friction

Unclear directions: the task's census set mixed `@llm_dflash_warm` kernels (`g_dsp_kv_store_*`)
into the 240-launch conv band; corrected here (NOTES §2) — worth a one-line fix in the lane
template so the next census doesn't inherit it.
Surprising defaults: W6-D's recorded verify-band end (81623) is the next command's
`command.def` line, not the command's brace-matched end (81616); both bounds are now
asserted in the generator, but the discrepancy cost a re-derivation.
Missing tooling: no numerical emulator in SDK 0.3.0 (W6-D already recorded this); a
`loom-compile --root` that root-compiles the *pristine* stat/dyn kernels without the
assume-insertion workaround would close the TARGET/005 metrics detour; `diff -u` header
mtimes made the patch sha nondeterministic across generator runs until fixed with explicit
`--label=` (BUILD.md trap 6) — worth remembering for every patch artifact in this programme.