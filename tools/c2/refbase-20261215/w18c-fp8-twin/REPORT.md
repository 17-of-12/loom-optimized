# REPORT — Lane W18-C: f16 twin of 534f6e73 — construction, transferability, pre-registered KL plan

Lane W18-C (implement-qwen4), 2026-12-16/17. Venus only — **no card, no service mutation, no git
commit** (dispatch instruction; record + report sit uncommitted in this lane dir, artifacts under
`/home/user/projects/loom-optimized/tmp/w18c-fp8-twin/`, NFS-visible). Question: can we build an
f16 twin of the deployed monolith 534f6e73 and measure KL(fp8||f16) against it?

## 1. Twin availability — none exists; construction is proven, and built

**No f16-KV twin of 534f6e73 exists on disk.** The lineage is fp8 from the Nov-21 `gen_fp8.py`
fork onward: recorded KL arms `69fe2cdb…` (fp8) / `6ed9429d…` (f16) are the OLDER C=64 program;
`3037bff8`, `113c95b7`, `8d6a44e7` are all fp8-KV (ledger rows 8–20; `evidence/transfer-comparison.txt`).
`gen_fp8.py` is one-way (no revert flag). So the twin had to be constructed — and it is:

- **Revert is oracle-proven on 10 of 12 defs.** The gen_fp8 substitution class inverted on 534f6e73
  reproduces the f16 ancestor (`llm.spliced.loom`) — 8 defs byte-identical (3 writers incl. the
  layer-assume 0..7→0..47 fix, `g16_ink_attn_split_listed`, 4 flash kernels), 2 (attn_split,
  attn_split_span) differ only in the C=64→256 span constants (20/78 changed lines, 0 fp8-related).
  Receipt: `evidence/revert-dryrun-output.txt` (verdict: "revert count-exact; every
  ancestor-bearing def reproduces its f16 form").
- **2 defs have no f16 oracle anywhere** (`g_ink_sconvt_dyn_kv_prep_store`,
  `g_ink_attn_split_span_l1` — both post-fork). Same mechanical class, census-exact counts
  (off8→off 1 each; f8E4M3 swapped 8/48; 1024→2048 1 each; zero residue). Class `tested` with that
  scope only — they have never had a content-level test of any kind.
- **Twin built + capture arm built.** `build/twin-f16-llm.loom` sha
  `a9a9bd032efe0146…`; twin storage byte-equal to f16 source `d1b75d64…` (inverse of gen_fp8's
  3 substitutions, fail-closed). Capture package `build/pkg-kl-C`: kl-patch-seq d2edf75
  (`2a7fba05…`) 16 anchors each hit exactly once (patcher's own fail-closed `patch()`); support
  files match W18-D identity pins (`aa8d5185`/`3d9ac16a`/`b1c75c8e`/`ea19784b`); patched llm
  `75ed0d64…`, patched storage `798d36ca…`.
- **Intervention manifest** (`evidence/intervention-manifest.txt`): arm B (fp8, W18-D pkg-kl-B) vs
  arm C (twin) — storage diff = exactly the 3 geometry substitutions; llm diff 414 changed lines,
  all 12 hunk anchors inside the reverted defs (+1 alignment artifact whose body is byte-identical);
  `g_logits_capture` body identical; arm C residue f8E4M3=0, off8=0. The pair isolates KV format.
- **L0 compile gate passed** (venus, SDK 0.3.0; `evidence/compile-gate.log`): harness validation —
  fp8 sconvt_dyn from 534f6e73 reproduces recorded w7b-d hsaco `e56f9c34b8db…` exactly. All 12 f16
  kernels compile: gfx1201 10/12; the 2 `@rdna3`-annotated flash kernels are rejected TARGET/052 on
  gfx1201 **identically in fp8 form** (same line 25722 → revert-neutral; the card runs the `_rdna4`
  variants, which compile clean: `16fce956…`, `085ef461…`); both compile on gfx1151 (fp8
  `c0c8df71`/`66542413`, twin `66f4a9d7`/`01f5b5f0`). Stability: untouched
  `g_ink_sconvt_stat_add_c2304` byte-identical 534f6e73 vs twin (`10e2ef11…` = recorded W18-D
  value). Capture kernel from patched twin == W18-D arm B (`21fb8573…`). Unrooted: documented
  mixed-entry rejection only, STRUCTURE 0.

## 2. Transferability — fp8 math identical across the lineage; the 0.00304 record is band evidence, not a substitute

`evidence/transfer-comparison.txt` (534f6e73 vs 113c95b7 vs recorded-0.00304-fp8-arm):

- 10 shared fp8 defs **byte-identical** across all three; attn_split/attn_split_span differ only in
  span constants (0 fp8-related lines — the e4m3 rounding math is untouched by C=64→256);
  sconvt_dyn/span_l1 absent from the recorded arm.
- The recorded **KL 0.00304 @ 184,000 positions, top-1 99.72%** (docs/23 correction table;
  `inkling:STATUS.md:141`) was measured fp8 arm = Nov-22 C=64 `fp8kv-seq` package
  (`69fe2cdb53bb…`), f16 arm = `Inkling-2-Mini-f16-seq` (`6ed9429ddbd4…`) — README
  `inkling:tools/c2/ablation/bundle/kl-arm-2026-11-26/`. The same harness re-measured
  **0.0028036, top-1 359/360 (99.72%)** on 2026-11-26 with arm A = `3037bff8` — whose fp8 defs are
  byte-identical to 534f6e73's except sconvt_dyn (which 3037bff8 lacks).
- **Verdict:** the fp8 rounding arithmetic whose error the record measures is byte-identical to
  what 534f6e73 runs (per-value: identical fptrunc→e4m3 writers, identical extf readers, identical
  ×1024 offset math). But the record's f16 arm is the C=64 program, 534f6e73 additionally runs two
  no-oracle post-fork defs, and W4-B/W6-D/W7-B changed dispatch wiring (W18-D expects that to
  contribute KL 0). So: **the band transfers as a scoped expectation; the L2 record does not.**
  docs/34 row 20's deviation ("L2 KL NOT run for this candidate") needs the fresh capture.

## 3. Plan — pre-registered in this lane's PLAN.md (frozen before any card window)

Route: pair **arm B** (534f6e73 + kl patch, llm `9e5c760f…`, storage `5ca4b9c6…` fp8) with
**arm C** (twin + kl patch, llm `75ed0d64…`, storage `798d36ca…` f16) on casper GPU 1, W15-A/W18-D
instrument unchanged: probe gate (pad `0x80644000` ×6), teacher-forced `POST /v1/sequences`,
`l2-ids-103.json` (`b43011dc…`, plain_qa), chunk 102 → **one row at position 102**, venus scoring
(`kl_npz.py` + `kl-stats.py 60448f59…`). C1 floor: arm C vs arm C byte-identical (November floor
was exactly 0 over 72M columns). Verdict (direction reversed vs W18-D — positive KL is signal):
KL=0 + identical rows → SUSPICIOUS, diagnose, escalate to the 184k tier (the recorded band lives at
deep positions: worst 35,328/134,144/81,408); `0 < KL ≤ 0.00304` ∧ top-1 ≥ 99% → PASS, deviation
closed at depth 102, class `tested`, n=1; `KL > 0.00304` ∨ top-1 < 99% ∨ tail rule → FAIL, bisect
the two no-oracle defs first. Optional extension tier: November corpus (`030644e7…`, 184,000 tok,
360 rows) for band-scale evidence directly comparable to 0.00304/0.00280. Restore: W15-A/W18-D
pattern + twin-specific reinstallation of production storage `5133094f…` and program `534f6e73…`.
Budget ≤ 90 min card occupancy (depth-102 tier ≈ 40 min). **KL measurement: `not_attempted`** —
no card in this dispatch.

## Friction
Unclear directions: the task's "f16-twin the 8 global reads" (W17-D R1) understates the surface —
the revert is 12 defs (4 writers/readers beyond the 8 reads) + storage geometry; I took the census
(W17-D records) as the authority, not the R1 phrasing.
Surprising defaults: `compile_all.sh`'s stability-check trick (untouched kernel must reproduce a
recorded hsaco) is what made this lane's L0 cheap and decisive — worth standardizing; also
`loom-compile` root-compiles a 5.9 MB monolith kernel in ~1 s, so compile gates are nearly free.
Missing tooling: no revert path in `gen_fp8.py` (one-way by design); `kl-patch-seq.py`'s
`build_arm()` has no storage override — the twin arm needed a 20-line wrapper (this lane's
`bin/build_twin.py`); neither is a defect, both are gaps.

## Pre-existing findings
1. `inkling:tmp/reproduce/guarded.loom` (`d9e1ddec…`) is NOT the pinned 3037bff8 — it is a
   regenerated variant differing in 10 `index.assume` range constants (e.g. `1, 1088`→`1, 1280` at
   line 22453); the canonical file is `guarded-3037bff8.loom` (`3037bff8d13c…`).
2. Trap 41 confirmed and widened: live fp8 surface is 12 defs (gen_fp8's 11 + `sconvt_dyn`), and
   `g_ink_attn_direct` — which gen_fp8 converted — no longer exists in 534f6e73; the fp8 surface
   drifted in both directions since the fork.
3. The `@rdna3`-annotated flash kernels cannot root-compile for gfx1201 (TARGET/052, both fp8 and
   f16); the card path is the `_rdna4` variants. Anyone bisecting with `--root=@g_ink_attention_flash2_ts2`
   on the card target hits this and may misread it as a patch defect.
4. `w8a-combined/bin/compile_all.sh` labels `tmp/from-tmp-20261210/feat/casper-deployed.loom`
   "PRISTINE" — it is 113c95b7 (verified sha), correct for its purpose, but the label plus
   W18-D's confused comment ("pristine(113c95b7=BASE? no: base is 534f6e73)") show the base/combined
   naming needs one authoritative legend.
5. This lane's first compile-gate script printed a false "DIFFER" for a byte-identical pair
   (script artifact; re-run `cmp` rc=0, both `10e2ef11…`) — comparison scripts in this programme
   should emit sha receipts, not just cmp verdicts.