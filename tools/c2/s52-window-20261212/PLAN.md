# s52-window-20261212 — plan (pre-registered)

**This file is the pre-registration.** It is committed before any measurement of this
window (two-step, the `apu-spanl1-deploy-20261205` convention: the protocol commit —
`PLAN.md`, `plan.json`, `driver.py`, `analyze.py`, `serve_deck.sh`, `run.sh`,
`commonbd.py`, both prompt sets, `windowlib/` — then `PRECOMMIT.json` recording that
commit's sha and committer timestamp; every record the driver writes must postdate it).
Nothing here is a result. Results live only in `data/records.jsonl` and the
`data/GATE.txt` that `analyze.py` renders — `analyze.py` is the only interpreter, the
driver measures and never verdicts.

The window is designed to be **one command** the moment the treatment program exists:
`bash run.sh --arm-b-sha <sha>` on strix-play. Everything it needs to decide is already
written down here.

## 1. The decision the window will make

Arm **A** = the deployed APU program `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`
(attention family `q1/q2/q4`, all LDS staging 0) — what production serves today.
Arm **B** = the same program with the **S52 LDS staging re-applied to `q1`**
(`g_ink_attn_split_span_q1`: the FAR-loop KV fetched through a 4 KiB workgroup page),
authored by the sibling lane at `tools/c2/s52-restore-20261212/patched.llm`,
sha256 `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501`.

Arm B's sha is **parameterised, never guessed** (`plan.json arms.B`: `--arm-b-sha` →
`$S52_ARM_B_SHA` → `arms.B.program_sha256` → `SHA256SUMS`), and every arm-B path **fails
closed**: no file at the pinned path, a file that hashes to something else, or a missing
`records/serve-correctness-B-<sha>.json` (the C0 aud
`windowlib/verify_pre_registration.py`) each
refuse with `rec=refusal`, exit 1, and serve nothing. Status today: `PUBLISHED-UNSTAGED` —
the program exists in the sibling's worktree, its package/deck are not yet staged on
strix-play, so this window has produced **no measured round** and cannot yet.

## 2. Service state the plan relies on (verified by `preflight`, fail-closed)

Host `strix-play`; units `loom-serve-apu` + `loom-pool-guard-apu` both active;
`--model=$HOME/loom-decks/inkling-apu-pool64-d3-rebased.json` (sha256
`6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07`),
`--memory_bytes=64gib`, `--pool_backing=elastic`, `--parameter_idle_ms=0`, **no**
`--device_profiling` (its presence in `ExecStart` is a refusal — it changes the thing being
measured); readyz 200; `/v1/models` non-empty; `/dev/kfd` held only by the serve unit's
MainPID; dmesg fault-line count baselined at `init`. This is the state read on 2026-12-12
and it is re-checked, not remembered, by every run.

## 3. Workload (both shapes are the ones the trace used)

| series | role | shape | pairs |
|---|---|---|---|
| **S1** | **decision** | 4 × 192K decode — the four fitted 191,996-token prompts (`prompts-4x192k.json`, sha256 `348e6536…1507`), fired concurrently, `max_tokens 256`, `temperature 1.0`; round value = median of the four rows' `decode_ms_tok = 1000·gen_s/completion_tokens` | **≥ 16** |
| S2 | sign-agreement (advisory only) | short-context single row (`shortprompts.json`, sha256 `5cfb58ec…0fa9`), `max_tokens 256` | 1 (max 4) |

AGENTS trap 21: within-session repeatability is ~2.5 %, so 16 adjacent pairs is the floor,
not a courtesy. **Schedule: strict adjacency** — pair *i* is round A_i immediately followed
by round B_i (each behind its own serve), 16 pairs back-to-back, 10 s round gap, never an
arm block longer than one round. Trap 20 is the reason the statistic is paired: a ratio of
per-arm means across a drifting session once reported +3.3 % for a void window.

## 4. The decision rule (and the only script allowed to compute it)

`analyze.py` (this directory). Verdict scheme `prereg-v2`, with the statistic functions
ported **verbatim** from `apu-spanl1-lds-20261203/gate_spanl1.py` (`median`, `binom_sf`,
`k_for`, `recompute_round_value`, the bar rule):

* `d_i = value(A_i) − value(B_i)` over pairs whose two rounds are both valid;
* **P1 (size)** `median(d) > 0` **and** `median(d)/median(value(A)) ≥ bar`, `bar = 0.05`
  (the anchor's own adjustment rule applies: with ≥ 16 valid arm-A rounds whose
  MAD/median > 0.025 the bar rises to `min(0.10, max(0.05, 2·mad_ratio))`; it can also be
  set explicitly by a committed `data/bar-decision.json` dated before pair 9's B round);
* **P2 (sign)** `count(d_i > 0) ≥ k(n)`; `k(16) = 13` (exact one-sided binomial
  p = 0.0106); for n > 16 the smallest k with P(X ≥ k | n, 0.5) ≤ 0.01; ties count neither way;
* **prediction band: 15.0 % – 28.0 %** (derivation in `plan.json prediction`: the trace
  says `q1` is 94.78 ms of the 138.05 ms step at 132.75 GB/s, → −19.1 % on the step at the
  184 GB/s hot rate, and ledger row 15 measured **−24.2 % wall** for this same lever on the
  pre-rebase lineage; 15.0 % = the lever firing at 78 % of the modelled gain, still 6× the
  noise floor; 28.0 % sits above both predictions and below the 33.1 % physical ceiling);
* **verdicts** `PENDING | INSUFFICIENT | FAIL-GATES | NULL | NO-SIGN | OUT-OF-BAND | CONFIRMED`.

`analyze.py --selftest` is the anti-inversion proof: it re-runs the pipeline on the
previous window's records and must reproduce its published
`RESULT` (PASS, ratio 0.24172, n 16, sign 16/16, p 1.5e-05) plus five synthetic windows
(CONFIRMED / NO-SIGN-for-inverted / NULL / OUT-OF-BAND / INSUFFICIENT) and two gate cases
(bad arm-B sha, missing restore → FAIL-GATES). An analyzer that read row 15's −24.2 % as a
regression would fail its first line.

## 5. Falsifiers (each one is a published outcome, not a re-run)

| id | condition | verdict |
|---|---|---|
| a | `\|median gain\| < 2.5 %` | `NULL` — the effect is inside the within-session repeatability band |
| b | median gain outside `[15.0 %, 28.0 %]` | `OUT-OF-BAND` — direction may hold, the magnitude model is falsified |
| c | `count(d_i > 0) < 13` of 16 | `NO-SIGN` — direction not established at p ≤ 0.01 |
| d | any G1–G4 gate fails | `FAIL-GATES` — no measurement verdict is issued at all |
| e | `sign(S2) ≠ sign(S1)` | `SIGN-DIVERGENCE` — advisory downgrade + investigation, does not void S1 |

## 6. The gate list (G1–G4), all four checked by script

* **G1 program sha read-back per round** — every round record carries the sha256 read from
  the live unit's own `ExecStart --model` deck → package → `program/llm.loom`, and it
  equals that round's arm pin (plus the deck sha and `memory_bytes 64gib`); a round without
  a matching read-back is recorded invalid and never counted. Folded in: the
  `PRECOMMIT.json` anchor — every record must postdate `precommit_committed_utc`.
* **G2 pairing** — 16 pairs, each pair index carrying exactly one valid A round and one
  valid B round written by one pair transaction; no duplicate index, no orphan arm round;
  ≥ 16 required (completeness short of 16 is `INSUFFICIENT`, an orphan is a gate failure).
* **G3 pool** — every round carries `pool_before`/`pool_after`; arm B's committed bytes at
  every S1 round within ±5 % of arm A's (the S52 lever changes LDS usage *inside* a kernel,
  not the pool allocation), the pool limit is 64 GiB in every record, and the arm-B
  package's `storage.loom` is sha-identical to arm A's.
* **G4 restore** — a `rec=restore` + `rec=verify-live` pair exists after the last measured
  round (and after the abort test) reading back `c8ab834b…` through the production deck,
  `/v1/models` non-empty, one real completion (17 × 23 → 391), both units active,
  `/dev/kfd` held only by the MainPID, dmesg count ≤ baseline. Trap 46: a GPU fault is a
  STOP with no retry, so the restore path is produced by the EXIT path on **every** exit,
  including abort.

## 7. The load-rehearsal contract (`docs/WINDOW-LOAD-REHEARSAL.md`)

C1 **fail fast**: every readiness wait goes through `windowlib/registration_poll.py`, the
one shared poller — exit 0 ready / 10 terminal rejection (error block pasted into the
record) / 1 timeout. The base driver's `_wait_ready` polled `registration == "ready"` and
ignored `failed`, which cost C2 921.7 s of card time for a rejection the status object
already carried at 4.6 s; a driver that serves a treatment arm without the poller is an
automatic reject. C2/C0 **rehearse**: `driver.py probe --arm A|B` runs
`serve_deck.sh --probe-only` (serve → poll → one real completion → restore → verify
production healthy) and writes the `records/serve-correctness-<arm>-<sha>.json` the C0
auditor requires before arm B may be served at all.

**Rehearsed 2026-12-12 with arm A, served twice** (the variant's package is not staged on
the box yet): `probe --arm A` in `$HOME/s52-window-20261212` and `--abort-test` in
`$HOME/s52-window-20261212-abort`. Transcripts and records live in this directory
(`data/`, `records/`, `run.log`).

## 8. Running it (once arm B exists)

```bash
# on strix-play, staged from this directory
bash run.sh --arm-b-sha bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501
```
`run.sh` = single-instance guard → `init` → `preflight` → `capture` (the two unit files,
the hard fallback) → `pair --index 1..16` → `analyze.py`, with an EXIT trap that restores
and re-verifies production unless `data/state.json` is finalized. Estimated 3.5–4 h
(`S1.budget_minutes 240`). No measured round exists in this window yet, and none is
allowed to be taken by the task that produced this file.
