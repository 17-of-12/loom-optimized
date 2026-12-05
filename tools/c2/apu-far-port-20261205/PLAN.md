# PLAN.md — apu-far-port-20261205 (arm F: the `far` port) — registered, NOT run

Window: `tools/c2/apu-far-port-20261205/` · plan_version 1 · status **pre-registered 2026-12-05,
measurement not started** (the task says: register the plan, do not run it).
Author: this branch. The decision is computed by `gate.py` (to be committed before the first
invocation) from `plan.json` + `data/rounds.jsonl` alone — no live query, no hand arithmetic,
no statistic chosen after seeing data (docs/TOOLING.md rule 4).

## Question

Does arm F (our program + the ported `g_ink_attention_flash2_far`, A1 fp8 adaptation) cut
single-row 126k prefill TTFT by **>= 15 %** versus the prefill baseline arm A?
The diagnosis being tested is `docs/PREFILL-PLAN-20261205.md` (commit `6b4a1ea`): the 1.55x
deep-prefill gap is not instruction count (a 44 % cut in ts2 bought 0.8 %), it is ts2's shape —
the reference amortises the staging chain 8x in a separate far kernel and never runs deep keys
through ts2.

## Arms

| arm | program | sha256 | role |
|---|---|---|---|
| A | `apu-prefill-gemm-20261203/work/ours.llm` | `4632583b80b36cfe…2fb315ef` | baseline (the prefill line's baseline, used by the gemm and port-D windows) |
| F | `apu-far-port-20261205/work/arm_f.llm` | `146a8b5418ecc65c…3bb6b355` | candidate (this window) |

Note on the incumbent: production on strix-play serves arm B (`bbd1589a`,
`apu-spanl1-deploy-20261205`, gate KEEP). Arm F is derived from arm A, so a promotion decision
also needs either (i) arm F re-based onto arm B, or (ii) a second registered pair arm B vs arm F.
That is recorded here as a known gap; it is not resolved by this window's gate.

## Protocol (fixed before the first invocation)

* One row per round, **126,000 prompt tokens**, `max_tokens 4`, **cap0 deck** (no pool cap),
  temperature 1.0 (deployment comparison, docs/TOOLING.md rule 1 — never mixed with the
  greedy four-session numbers).
* **Two warm rounds per arm, then three measured rounds per arm.** Pair *i* = (A_i, F_i) is
  measured at the **same deck position** (position-aligned: the same slot in the deck order, the
  same pool state before the pair). The third measured round is mandatory, not optional: the
  third-vs-fourth position artifact alone is ~21-25 ms, so with fewer than three rounds an arm
  effect cannot be separated from a position effect, and with more the arms stop being
  position-aligned.
* Arms alternate within a position (A then F) so arm order cannot correlate with position.
* A round counts only if: the row is `ok`, `finish_reason` in {stop, length}, prompt_tokens ==
  126000, the server reports the expected cache state for that position, and TTFT comes from the
  server's own accounting (no client-side proxy, docs/TOOLING.md rule 7).
* Nothing may be excluded after the fact except a round whose raw row fails the above; every
  exclusion is written to `data/rounds.jsonl` with its reason. No suspect list, no re-runs.
* The card is never left in a variant state: the window runs under the standing
  `tools/serve-variant.sh` backup/restore contract (rule 8) and both arms' `PROGRAM.sha256`
  read-back must match the table above on every round (rule 5).

## Gate (the only number that decides)

`ratio_i = TTFT(F_i) / TTFT(A_i)` over the three position-aligned pairs.

**PASS iff n == 3 and median(ratio) <= 0.85** (a >= 15 % TTFT cut). Anything else is a fail and
is recorded as a fail — including `n < 3`, which cannot be patched by re-running after the fact.

Secondary, recorded but non-deciding (reported next to the verdict, never used to flip it):
per-pair ratios, the spread of the three F rounds, decode ms/token from the same rounds, and the
instruction-count delta already measured in `work/compile-f/ALL-COMPARE.txt`.

## Pre-flight checks (before the first card invocation)

1. `work/patch_arm_f.py --selftest` passes and regenerates `work/arm_f.llm` byte-identically.
2. `work/compile.sh --all` reproduces `work/compile-f/` (every cached hsaco hash unchanged) and
   `work/compare.py` still reports 134 identical + 1 different + 2 new.
3. `gate.py` committed; `plan.json` written with the two arm shas and this gate.
4. The device-memory admission check for 4x196,608 served contexts is re-run on the candidate
   (the three new global allocas move device memory) — see REPORT.md §Deploy-time risks.

## Explicitly not part of this window

* The deciding run itself (registered here, executed later).
* Any change to arm A's near-band numerics (arm D's f16 rel-bias is not imported).
* The `far`/`ts2` emulator L1 links listed in REPORT.md §L1 as outstanding.
