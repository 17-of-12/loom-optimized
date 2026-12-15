# W5-A gemv-group fusion window — REPORT (2026-12-15)

## What I was asked
A/B card window on casper (GPU 1, unit loom-serve-gfx12): arm A = pristine program
`113c95b7…`, arm B = W4-B fused variant `3c56d474…` (g_ink_attngrp8_t4_q8_r1 replaces 5
g_mv_q8_0_k2304_t4_q8_r1 launches/visit in t∈{2,3,4}). Pre-register PLAN.md, run an
equivalence gate (identical output across 4-session runs, abort on any discrepancy) BEFORE
timing, then 16 alternating adjacent pairs at 33,390-token prompts × 4 sessions, T=0 seed 7,
frozen decision rule (median rT ≤ 0.995 & ≥12/16 pairs B faster; t=1 probe must not regress),
restore production and verify.

## What I did
1. Verified every pinned input sha locally (program A/B, patch, decks, drop-ins, prompts
   `9beebe04…`, W4-B artifacts) — all match the task pins.
2. Pre-registered `PLAN.md` (mtime 14:20:10Z, before any casper activity; first setup
   14:26:32Z). Read lean-kernel AGENTS.md, attnvar GATE.txt lessons, loom skill.
3. Built harness in `bin/`: `w5a_workload.py` (shape gate [30000,34000], cached==0 gate,
   text sidecars), `run_window.sh` (drop-in swap w/ sha sidecars, fresh restart per slot,
   page-fault delta check, restore trap), `analyze_w5a.py` (frozen rule, 12/12 selftest),
   `admission_probe.py`, `compare_equiv.py`, `compare_t1.py`.
4. **Halt 1 (14:29Z):** admission probe saw 5 concurrent completions vs max_sessions=4 →
   fail-closed halt + restore (verified). Diagnosis: `concurrency_probe.py` measured decode
   rows — service queues excess sessions; decode never runs >4 rows (table below). PLAN.md
   Addendum A (14:31Z) revised the admission metric (HTTP overlap ≠ decode concurrency).
5. **Halt 2 (14:33:43Z):** relaunched; equivalence gate fired `EQUIV_UNSTABLE` — E0 vs E1
   (SAME program, fresh restart) differ on sessions 1,3. Driver halted, restored, verified.
   Zero timing pairs collected.
6. Post-halt bounded diagnostics (PLAN Addendum B, 14:35–14:41Z): `diag_equiv.py`
   (3rd 33k replicate + short-context determinism + short-context A-vs-B) and `t1_diag.py`
   (t=1 wrapper transparency). Both ended on verified production restore.
7. Final verification: `casper-serve-ready.sh` → `READY: models=1 probe=READY` (rc 0);
   drop-in `7c5804bf…` w/ `--model=…deploy-inkling-4x192k-agent.json`; program
   `113c95b7…`; prepare `3a111c8a…`; decks `ab5de9d3…`/`50b7453c…`; unit active; no stray
   `llm.loom.new`; completions OK.

## What I measured
**Decode row cap (concurrency_probe.json, short prompts, 64 tok/session):**

| N | wall s | per-session tok/s (by end time) |
|---|---|---|
| 1 | 0.75 | 94.2 |
| 4 | 1.14 | 62.3–62.4 ×4 (one batch) |
| 5 | 1.89 | 62.1 ×4 @1.14s + **94.5 solo @1.89s** (queued after batch) |
| 8 | 2.15 | 62.5 ×4 @1.13s + 70.4 ×4 @2.15s (two waves) |

→ t>4 unreachable; sessions >4 queue. The t=8 probe is infeasible on stronger grounds than
the documentary premise.

**Equivalence gate at 33,390×4 (T=0, seed 7, cached=0, tokens=256 all runs; text shas, 12 chars):**

| run | sess0 | sess1 | sess2 | sess3 |
|---|---|---|---|---|
| e0_a (A) | 6cf3969e1585 | 06c740c323ea | 7a68923ba195 | 9a180dc16711 |
| e1_a (A) | 6cf3969e1585 | **76a0c9ff2b80** | 7a68923ba195 | **0a081fb31c50** |
| e2_b (B) | **861089a4cfa9** | **a3f9f180fa24** | 7a68923ba195 | 9a180dc16711 |
| x3_a (A, diag) | **861089a4cfa9** | 76a0c9ff2b80 | 7a68923ba195 | **ea9c74fa277c** |

First-diff positions: within-arm sess1 at reason char 9 (first-token flip), sess3 at char
249 (mid-stream). Cross-arm: sess1 shows the same char-9 flip; sess0 flips mid-stream (char
284) — but the same mid-stream flip also occurs within arm A (x3_a). **Arm A produced
arm B's sess0 text (861089a4) in x3_a** — divergence is service non-determinism, not
attributable to the patch. Across 6 pairwise comparisons of the 4 runs: 2–3 sessions flip
each time; sess2 never flips; sess1 shows three distinct attractors (06c740c3 / 76a0c9ff /
a3f9f180).

**Short-context diagnostic (~102-token prompts, 4 sessions, t=4, 256 tok, T=0):**

| run | sess0 | sess1 | sess2 | sess3 |
|---|---|---|---|---|
| s0_a (A) | 037660081999 | 83f7e599c130 | 5fdf2293a6a1 | f3e57db63777 |
| s1_a (A) | identical | identical | identical | identical |
| s2_b (B) | identical | identical | identical | identical |

→ within-arm determinism holds at this depth; **A and B byte-identical on the fused
t=4 decode path**. t=1 probe (`t1_diag.json`): A `037660081999` == B `037660081999`,
256 tok, prompt 102 — wrapper transparency holds; and t=1 text == t=4 text for the same
prompt (cross-regime consistency of single-token vs fused kernels).

**Frozen analyzer verdict** (`evidence/window/ANALYZER-OUTPUT.txt`):
`FINAL VERDICT: INCONCLUSIVE-EQUIV — equivalence gate decision=EQUIV_UNSTABLE (not EQUIV_PASS)`
— zero pairs in the table, no timing number exists.

**Page faults:** all three window runs delta 0 (cum 87→87, `gpu_page_faults_cum`). Flagged
anomaly: setup baseline read 89 at 14:26Z, now 87 with dmesg buffer head unchanged — a −2
decrease I cannot explain; no increase occurred, so no run was fault-tainted.

## What I conclude
- **Window verdict: aborted at the equivalence gate (EQUIV_UNSTABLE); no A/B timing number.**
  The gate premise — deterministic 4-session output at 33k on this service — is **refuted** by
  measurement (3 within-arm replicates). Fail-closed as pre-registered.
- Fused kernel content-equivalence: **tested** (on-card, byte-identical) at t=4 / ~102-token
  context / 4 sessions / T=0 scope; t=1 wrapper transparency **tested**. The stronger
  proved_symbolic L1 argument in W4-B EQUIV.md stands; what is newly missing is a
  long-context end-to-end instrument — it does not exist on this service at ≥8k, now
  measured on casper too, not just assumed.
- Any performance claim about the fused build from this window: **unsupported** (no timing).
- Cherry-pick recommendation: cannot be made from this window. If the controller wants the
  timing number, the instrument must change (e.g., gate on first-N-token prefix stability or
  token-logprob agreement — a rule change I will not make unilaterally), or the window must
  move to a depth where T=0 is reproducible, at the cost of leaving the lane's 33k regime.

## What I could not determine
- Whether the fused kernel changes anything at 33k depth (within-arm flips ≥ cross-arm
  flips; the instrument cannot see through the service's restart non-determinism).
- The cause of the 33k non-determinism (prefill scheduling / elastic-pool layout / reduction
  order at depth — not isolated; would need kernel-level buffer capture, outside this lane).
- The −2 dmesg page-fault count drift (reported above; safe direction).
- t=2/t=3 band equivalence specifically: short runs are dominated by t=4 (t∈{2,3} tail not
  separately exercised; t=1/t=4 bracket the band — argument, not measurement).

## Friction
Unclear directions: the task's equivalence gate presumes deterministic output at the lane's
33k regime; that premise is false on this service (measured). No guidance was given for the
EQUIV_UNSTABLE case beyond "abort and report" — I added bounded diagnostics on my own
judgment, clearly labeled as not satisfying the pre-registered gate.
Surprising defaults: `max_sessions=4` does not bound HTTP concurrency (5th request is served,
queued) — the admission probe's original metric conflated the two and halted the first launch.
Missing tooling: a token-id/logprob-level equivalence instrument for deep context (free-text
sha comparison is unenforceable at ≥8k here); `dmesg` needs sudo under
`kernel.dmesg_restrict=1` (setup script already used `sudo -n`; ad-hoc checks must too).