# RESULT — nt-hint-20261210 (R9700 non-temporal cache-hint window)

Campaign `tools/c2/nt-hint-20261210`. Protocol: `records/PREGISTER.md` (written and committed
before any measurement of the NT variant). Raw data: `results/` (`rounds.jsonl` + 32 per-rep
JSONs + `verdict.json`). Decision machine: `analyze.py` (committed before the results existed).

## Verdict

**ROLL BACK.** The NT variant is **5.78 % slower** at the pre-registered workload, and the
sign test rejects the hypothesis outright: of the 16 pre-registered adjacent pairs, **2 favour
NT and 14 favour base** (exact one-sided p = 0.99974 against p = ½). The rule
(`PREGISTER §6`: KEEP iff pooled paired median ≥ +2.0 % **and** the sign test agrees) is not
met on either limb. The lever is rolled back; the production program
`113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` stays live on the card
(re-verified after the window — see §5).

The correctness half of the question is answered separately and cleanly: the pinned greedy
probe produced **byte-identical** outputs for the two arms while the two arms ran different
program files (base `113c95b7…` vs NT `2bce232c…`), so the measured slowdown is not a
side-effect of a broken variant — the variant computes the same tokens, more slowly.

## 1. What was measured (`PREGISTER §6`, executed as written)

* Workload **`dec4x32@8k`**: 4 concurrent sessions (the deployed t=4 decode shape), each with a
  salted 8,192-token context, `max_tokens=32`, `temperature=1.0, seed=7`.
* Metric: per row `ms_per_token = decode_s · 1000 / completion_tokens`; per run the median of
  the 4 rows; the paired statistic uses `ms_per_token` only. `aggregate_tok/s` is recorded too.
* Prefix-cache gate: every run carries a unique salt; every one of the 32 runs reported
  `cached_tokens = 0` for all 4 sessions (no run was refused for cache reuse).
* Blocks `A1,B1,A2,B2` × 8 reps, arms strictly alternating base→NT→base→NT → **16 adjacent
  pairs**, all 16 valid (0 invalid, 0 dry-run rows).

## 2. The measured table (`results/verdict.json`, recomputed from `results/rounds.jsonl`)

| block | arm | n | median ms/tok | min | max | mean |
|---|---|--:|---:|---:|---:|---:|
| A1 | base | 8 | 22.765 | 21.500 | 23.141 | 22.590 |
| A2 | base | 8 | 22.726 | 20.766 | 23.093 | 22.259 |
| B1 | nt   | 8 | 24.312 | 22.922 | 25.031 | 24.156 |
| B2 | nt   | 8 | 23.290 | 22.312 | 24.922 | 23.494 |

Base is also repeatable across its two blocks (22.765 vs 22.726 median, 0.2 % apart — inside
the 2.5 % noise floor), and the two NT blocks differ by 4.4 %, i.e. the NT arm moved while the
base arm did not: the pair-level effect is not drift between the two halves of the window.

| pair | base ms/tok | nt ms/tok | ratio (base/nt) | faster |
|---|---:|---:|---:|---|
| A11/B11 | 23.141 | 24.843 | 0.9315 | base |
| A12/B12 | 22.312 | 22.922 | 0.9734 | base |
| A13/B13 | 22.656 | 24.843 | 0.9120 | base |
| A14/B14 | 22.907 | 23.062 | 0.9933 | base |
| A15/B15 | 22.203 | 24.547 | 0.9045 | base |
| A16/B16 | 23.125 | 23.922 | 0.9667 | base |
| A17/B17 | 21.500 | 24.078 | 0.8929 | base |
| A18/B18 | 22.875 | 25.031 | 0.9139 | base |
| A21/B21 | 22.734 | 24.922 | 0.9122 | base |
| A22/B22 | 21.375 | 24.516 | 0.8719 | base |
| A23/B23 | 22.718 | 22.922 | 0.9911 | base |
| A24/B24 | 22.812 | 22.781 | 1.0014 | nt |
| A25/B25 | 23.093 | 23.657 | 0.9762 | base |
| A26/B26 | 22.812 | 22.312 | 1.0224 | nt |
| A27/B27 | 20.766 | 24.000 | 0.8652 | base |
| A28/B28 | 21.766 | 22.843 | 0.9529 | base |

| statistic | value |
|---|---|
| pooled paired median ratio (base/nt) | 0.94217 → **−5.783 %** |
| per-block paired medians | A1/B1 0.92268 (0/8 nt faster) · A2/B2 0.96451 (2/8 nt faster) |
| mean ratio (description only, never the rule) | 0.942583 |
| sign test | 2 faster / 14 slower, one-sided p = 0.9997406 |
| noise floor (`AGENTS` trap 21) | 2.5 % — the measured effect is 2.3× the floor in the wrong direction |
| KEEP threshold (`PREGISTER §6`) | +2.0 % and sign agreement — **not met** |
| **verdict** | **ROLLBACK** |

Reproduce: `python3 analyze.py --out results/verdict.json` (exit 0, `VERDICT: ROLLBACK`).

## 3. Correctness gate (`PREGISTER §5`)

| arm | program the service ran | pinned-probe content |
|---|---|---|
| base | `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` @ `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | 3 reps, `finish_reason=stop`, 307 content bytes each |
| nt | same path @ `2bce232cc1042bc64762ba8c6f7e0afeaa082ef9621f9cf2bbbd9d894a5530fd` | 3 reps, byte-identical to base |

`analyze.py` reports `{"status": "IDENTICAL", "programs_differ": true}` — the two arms produced
the same greedy token stream from different program files, which is the equivalence the
protocol demands before any timing claim is believed. The compile side of the same gate is in
`PREGISTER §4` (both HSACOs differ only by the `th:TH_LOAD_NT scope:SCOPE_DEV` annotation on
the dn kernel, with an identical opcode histogram).

## 4. How the window was actually executed (disclosed, not smoothed over)

The window ran as **two invocations** of `work/harness/window.sh`, and the ledger
(`work/deploys.jsonl`) shows it:

| ts (UTC) | action | variant | installed sha | ready |
|---|---|---|---|---|
| 2026-12-10T21:58:46Z | deploy | base | `113c95b7adad…` | 10.0 s |
| 2026-12-10T21:59:53Z | restore | base | `113c95b7adad…` | 10.0 s |
| 2026-12-10T22:04:39Z | deploy | nt | `2bce232cc104…` | 10.0 s |
| 2026-12-10T22:05:48Z | deploy | base | `113c95b7adad…` | 10.0 s |
| 2026-12-10T22:06:56Z | deploy | nt | `2bce232cc104…` | 10.0 s |
| 2026-12-10T22:07:58Z | restore | base | `113c95b7adad…` | 10.0 s |

The first invocation completed **A1** and then died on a harness bug (a deploy lock that was
never released, so B1 refused); its `trap` restored production, which is the second row above.
The second invocation ran **B1, A2, B2** and restored (last row). The result is still exactly
the pre-registered 4 blocks × 8 reps in order, with every block measured on the sha the
protocol registers for its arm; the interruption cost nothing but is recorded here because the
protocol's claim is that a single script run performs the window.

Two harness defects were found and fixed during the window (both in `work/harness/`, both
covered by `tests/`): `deploy_program.py` left `deployed <variant>` in `work/deploy.lock` after
a successful deploy, which made every subsequent block refuse with "deployment in flight" — the
lock now exists only while a deploy is in flight; and `g2a_probe.py` never called
`resolve_model()` / used a stale program-path schema, so the arm captures carried a null
provenance field — the base and nt captures were regenerated with the fix and are what
§3 reports.

## 5. Card state after the window

`sha256sum /opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` =
`113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (the pre-registered
production program), `systemctl is-active loom-serve-gfx12` = `active`, served model
`inkling-4x192k-agent`. GPU 0 and `casper-gpu-api` were never touched; nothing was compiled on
the card.

## 6. What this closes

The hypothesis in `research/KERNEL-RESEARCH-B-20261210.md` item 1 — that marking nvfp4 weight
loads non-temporal stops the weight stream evicting KV and raises decode throughput — is
**refuted at this shape on this card**: −5.8 % paired, 14/16 pairs against it. The variant
(`work/nt/llm.loom`) is not adopted; keep it as the artefact of the experiment. The
whole-stream NT variant set that is worth keeping is not this one: the r4 pair measured here is
the t<64 path, and the earlier session's whole-program NT variant covering every weight load in
the program (~3,300 sites) remains available in `work/nt-wide.loom` for a future window if
anyone wants to test the "evict everything except KV" version of the idea. No further NT work
on the r4 pair is proposed from this result.

## Friction

* **`deploy_program.py` lock semantics.** A "successful deploy" left the lock file behind with a
  different state word instead of removing it, which is invisible in dry-run tests (they never
  reach the release path against a real service) but fatal to a four-block window. Fixing it
  meant reading the code, not the tests. Now covered by `tests/test_deploy_program.py` and the
  abort test.
* **Two ways to capture a remote file, one of which silently changes it.** `subprocess.run(...,
  text=True).stdout` for `ssh cat file` drops the trailing newline, so the first production
  backup hashed to something the live file never was (`995bf38f…` vs `113c95b7…`) and the
  "never overwrite the backup" rule then refused every later deploy. Everything byte-exact is
  `scp` now; the sha check in `backup_live()` is what caught it.
* **Provenance fields that are `null` but present.** `g2a_probe.py` shipped a `resolve_model()`
  that nothing called and a program-path reader for an older `model.json` schema; both left the
  capture files syntactically valid and semantically empty (`"service_program_sha256": null`),
  which an audit would pass and a reader would not notice. The fix and the regenerated captures
  are in §3/§4.
* **No `tests/run.sh`.** The campaign had four test files and no single entry point, so "run
  the tests" was a different command depending on which file you remembered. `tests/run.sh` is
  now the one command (and runs the abort test too).
