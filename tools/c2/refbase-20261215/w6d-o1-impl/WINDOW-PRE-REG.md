# WINDOW PRE-REGISTRATION (DRAFT) — W6-D FK1-lite paired-measurement window

Status: DRAFT for controller review. Not authorized to run; no card was touched by this lane.
Protocol cited, not restated: `lean-kernel/AGENTS.md` §1 (paired-measurement form, the four
deployment conditions, rollback), `docs/23` (L1/L2 ladder), `docs/45-PROFILING-STACK.md`
(which profilers can see a Loom dispatch at all), `loom-optimized/AGENTS.md` §1 (records bind
numbers).

## 1. Question this window answers

Does `casper-deployed.w6d-o1.loom` (FK1-lite: 96 stat+add fusions in `@llm_verify`, 88 fewer
dispatches per verify pass) produce the same service behavior as the deployed program, at no
throughput cost, on the Inkling card? Verdict: SHIP / NO-SHIP for the patch as a deployment
candidate (deployment itself still needs the four §1 conditions and a separate authorization).

## 2. Pre-registered hypotheses (falsifiable, recorded before the window)

- H1 (correctness): for greedy completions at short context (<8k), the patched program's
  token sequences are identical to the deployed program's on the window's prompt set.
- H2 (dispatch): a profiler that can see Loom dispatches (per docs/45) shows, per verify pass,
  96 `g_ink_sconv_stat_add_c2304_t4` launches and 0 `g_ink_sconv_stat_c2304` / 0 `g_ink_add`
  in the O1 block, where the deployed program shows 96+96+88.
- H3 (performance): decode tok/s on the standard probe is ≥ the deployed baseline minus the
  pre-registered noise band (baseline variance measured in a same-window A/B-A control);
  the expected direction is a small improvement (−88 dispatches/pass, fused kernel at occ 100,
  VGPR 16 / SGPR 26 / 0 spills per `w6d-o1-impl/BUILD.md`).

## 3. Artifacts (fail closed if any hash differs)

| artifact | sha256 |
|---|---|
| patched monolith `w6d-o1-impl/casper-deployed.w6d-o1.loom` | `631fffd071a9d58981d90b51974ed89386932fc61664c88f78e5213e184922ba` |
| generator `w6d-o1-impl/mkw6d.py` | `378cbda048bb8346687f4c0b424888733767d6d7bbbfd59124dbcbb1ba8ef215` |
| deployed program (baseline, on card) | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` |

The window re-runs `mkw6d.py` against the pinned pristine file and asserts the patched sha
reproduces before any ssh (generator is deterministic; this catches tree drift).

## 4. Procedure (paired measurement, `lean-kernel/AGENTS.md` §1 form 1)

1. Backup: copy the deployed `program/llm.loom` to the scratch package path; record sha256
   (must equal `113c95b7…`); the backup step is what makes automatic restore possible.
2. Stop `loom-serve-gfx12`; start against the scratch package with the patched program;
   `timeout`-bound every step. GPU 1 only; GPU 0 / `loom-serve-qwen35` / `casper-gpu-api`
   untouched.
3. G1 load: service healthy, `/v1/models` correct, one real completion.
4. G2 token parity: the campaign's fixed prompt set (short context only), greedy, recorded
   token-by-token for BOTH programs in the same window (A/B-A: deployed → patched → deployed,
   to separate drift from patch effect).
5. H3 probe: standard decode/prefill probes on both programs, same window.
6. H2 evidence: one multi-token request profiled with a docs/45-visible profiler; paste the
   sconvt-block kernel counts.
7. G5 restore: stop, restore the backup program, restart, verify sha256 back to `113c95b7…`,
   `/v1/models`, one completion. A window that does not restore is an outage.

Optional add-on (controller's call): a t=8 probe via a scratch deck with `draft_depth 7`,
replacing the design's withdrawn "fused kernels do not run at t≥8" premise with measured
parity at t=8 (NOTES-premises.md §2: the sites are NOT ¬gemm-guarded and do run at t≥64).

## 5. Gates and verdict rule

- SHIP requires ALL of: G1 pass; G2 100% token parity on the prompt set (any mismatch →
  NO-SHIP, no debugging in-window); H3 within the pre-registered band (baseline − 3σ, σ from
  the A/B-A control leg); H2 counts exact; G5 restore verified.
- Any gate failing → NO-SHIP with the numbers pasted; the patch stays in this directory,
  no promotion. Records go to `tools/c2/<campaign>-<date>/records/*.json` before any document
  cites them (`loom-optimized/AGENTS.md` §1, §3).

## 6. Out of scope for this window

FK3 (design refuted as written; sound sketch in NOTES-premises.md §3 not yet built); any
deployment write; ≥8k-context reasoning-text identity (L2 instrument is content-only at
depth, by measurement); t-regimes beyond those probed; the c1024 sconvt family.

## 7. Known risks recorded before the window

- The fused kernel changed 96 dispatch sites' argument lists; a typecheck-passing call can
  still bind the wrong buffer at runtime if the campaign's origins/arena fixtures diverge
  from what G2 exercises — G2's prompt set must include at least one spec-verify continuation
  (non-fork, reader==writer regime) and one fresh-span prompt.
- `g_ink_add` becomes unreferenced but stays in the export table; if the service validates
  exports against a manifest, check that first (G1 catches it cheaply).