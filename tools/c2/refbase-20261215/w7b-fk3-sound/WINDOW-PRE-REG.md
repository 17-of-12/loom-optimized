# WINDOW PRE-REGISTRATION (DRAFT) — W7-B FK3-sound paired-measurement window

Status: DRAFT for controller review. Not authorized to run; no card was touched by this lane.
Protocol cited, not restated: `lean-kernel/AGENTS.md` §1 (paired-measurement form, the four
deployment conditions, rollback), `docs/23` (L1/L2 ladder), `docs/45-PROFILING-STACK.md`
(which profilers can see a Loom dispatch at all), `loom-optimized/AGENTS.md` §1 (records bind
numbers).

## 1. Question this window answers

Does `casper-deployed.w7b-fk3.loom` (FK3-sound: 48 verify-band conv chains 5 -> 3 launches,
96 fewer dispatches per verify pass) produce the same service behavior as the deployed
program, at no throughput cost, on the Inkling card? Verdict: SHIP / NO-SHIP for the patch
as a deployment candidate (deployment itself still needs the four §1 conditions and a
separate authorization).

## 2. Pre-registered hypotheses (falsifiable, recorded before the window)

- H1 (correctness): for greedy completions at short context (<8k), the patched program's
  token sequences are identical to the deployed program's on the window's prompt set. The
  prompt set must include at least one spec-verify continuation (non-fork, reader==writer
  regime — the regime the commit_cap path exists for) and one fresh-span prompt; FULL layers
  (slots 5,11,17,23) are on every prompt path, so FULL-visit parity is covered by any prompt.
- H2 (dispatch): a profiler that can see Loom dispatches (per docs/45) shows, per verify
  pass, 40 `g_ink_sconvt_swa_kv_prep_store` + 8 `g_ink_sconvt_dyn_kv_prep_store` + 96
  `g_ink_sconv_commit_cap_c1024` in the verify conv bands, and 0 `g_ink_sconv_stat_c1024` /
  0 `g_ink_sconv_dyn_c1024` / 0 `g_ink_kv_prep_store*` in the else paths, where the deployed
  program shows 80 + 16 + 96 + 40 + 8. (%gemm paths keep their stat/dyn/swa_cur chains —
  expected counts above are else-path-only; a profiler trace at t<64 decode sees no %gemm.)
- H3 (performance): decode tok/s on the standard probe is >= the deployed baseline minus the
  pre-registered noise band (baseline variance measured in a same-window A/B-A control).
  Expected direction: small improvement. Bounding argument (not a prediction): the patch
  removes 2 of 5 dispatches per visit; sconvt16 measured the same fused kernel in the 2-
  dispatch form at −59.6% chain span (10,200 -> 4,120 ns, t=16, fresh/pop), of which ~2,014
  ns was dispatch overhead for 3 removed dispatches (~671 ns each); the W7-B form removes 2
  dispatches (~1.3 µs/visit) plus the stat+store kernel-work fusion, so the per-visit span
  saving should land between ~1.4 µs and sconvt16's 6.1 µs — the window measures where.

## 3. Artifacts (fail closed if any hash differs)

| artifact | sha256 |
|---|---|
| patched monolith `w7b-fk3-sound/casper-deployed.w7b-fk3.loom` | `e5d5f703a0181e30d2d1070f93eeb71de3d440e5df495d466dd9b866f312900e` |
| generator `w7b-fk3-sound/mkw7b.py` | `a7f2a5a24ee907dd4b325b57fdd0b2f88b9035ad7e4bb66b195023607294a4ba` |
| deployed program (baseline, on card) | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` |

The window re-runs `mkw7b.py` against the pinned pristine file and asserts the patched sha
reproduces before any ssh (generator is deterministic; this catches tree drift).

## 4. Procedure (paired measurement, `lean-kernel/AGENTS.md` §1 form 1)

1. Backup: copy the deployed `program/llm.loom` to the scratch package path; record sha256
   (must equal `113c95b7…`); the backup step is what makes automatic restore possible.
2. Stop `loom-serve-gfx12`; start against the scratch package with the patched program;
   `timeout`-bound every step. GPU 1 only; GPU 0 / `loom-serve-qwen35` / `casper-gpu-api`
   untouched.
3. G1 load: service healthy, `/v1/models` correct, one real completion.
4. G2 token parity: the campaign's fixed prompt set (short context only), greedy, recorded
   token-by-token for BOTH programs in the same window (A/B-A: deployed -> patched ->
   deployed, to separate drift from patch effect).
5. H3 probe: standard decode/prefill probes on both programs, same window.
6. H2 evidence: one multi-token request profiled with a docs/45-visible profiler; paste the
   verify conv-band kernel counts.
7. G5 restore: stop, restore the backup program, restart, verify sha256 back to `113c95b7…`,
   `/v1/models`, one completion. A window that does not restore is an outage.

Optional add-ons (controller's call):
- A D-specific fixture receipt: a FULL/paged arena comparison for `sconvt_dyn` (the gap in
  EQUIV.md §3 — sconvt16's harness was SWA-shaped; needs records[4] page-pool origins).
- sconvt16-style chain-span micro-measurement of the 3-dispatch form ([A, commit_cap K,
  commit_cap V]) at t=16, fresh + pop, to locate H3's saving without waiting for tok/s noise.
- A combined W6-D + W7-B patch window (the controller's 667 -> 483 target) — the two patches
  touch disjoint hunks; assembling them is outside this lane.

## 5. Gates and verdict rule

- SHIP requires ALL of: G1 pass; G2 100% token parity on the prompt set (any mismatch ->
  NO-SHIP, no debugging in-window); H3 within the pre-registered band (baseline − 3σ, σ from
  the A/B-A control leg); H2 counts exact; G5 restore verified.
- Any gate failing -> NO-SHIP with the numbers pasted; the patch stays in this directory,
  no promotion. Records go to `tools/c2/<campaign>-<date>/records/*.json` before any document
  cites them (`loom-optimized/AGENTS.md` §1, §3).

## 6. Out of scope for this window

The %gemm (t>=64) conv paths (they read the k_conv/v_conv globals via swa_cur; fusing them
needs a kernel change, not a launch rewrite); @llm_advance (already fused);
@llm_dflash_warm's g_dsp_kv_store_* (different dataflow, out of the 240); any deployment
write; >=8k-context reasoning-text identity (L2 instrument is content-only at depth, by
measurement); the c2304 stat+add family (that is W6-D's lane).

## 7. Known risks recorded before the window

- `sconvt_dyn` (8 FULL sites) has no fixture-level receipt — only deployment + static
  op-order equivalence (EQUIV.md §1c). A FULL-layer-specific token mismatch would point
  here first; G2's prompt set exercises FULL layers on every completion.
- The fused launches bind `%kconv_N`/`%vconv_N` (the 16 KiB conv-weight parameters) as A/D's
  `%wk`/`%wv` — the same binding @llm_advance uses, but if the runtime's weight layout for
  the verify band's parameters ever diverged from the advance band's, G1/G2 catch it before
  any perf claim.
- The store now runs BEFORE the commits (inside the fused launch) instead of after them.
  Ring/paged-vs-conv/sc_cap disjointness is argued (EQUIV.md §1d) and is the coexistence
  @llm_advance has run in production since v0.1.2; a parity failure in the spec-verify
  regime would point here — hence H1's mandatory spec-verify continuation.
- `g_ink_sconv_stat_c1024` / `dyn_c1024` / the two store kernels remain exported but are now
  launched only by @llm_advance (%gemm paths); if the service validates exports against a
  manifest, check that first (G1 catches it cheaply).