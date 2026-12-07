# PLAN — apu-rebase-l2-20261207: L2 content-equivalence ladder on arm B

Written before the first graded request. `plan.json` in this directory is the machine-readable
version; `driver.py` executes it and `gate.py` is the only interpretation. Neither decides
anything the plan does not already state.

## 1. The question

`apu-rebase-batch-20261206` shipped on speed (composite **1.2797**: P12 1.4492, P78 1.3391,
D32 1.2096, D132 1.1424) — but **amendment 3 of that window changed both of arm B's inputs**:
arm B is the rebased honest program (`c8ab834b…`) **plus the Swift package's weights and
tokenizer**, while arm A is the deployed program (`854354a3…`) with the p40/pool64 weight family
and its own tokenizer. A 28 % speed win measured across a weight-family change is not a content
result. This window runs the L2 content ladder on both arms and diffs them.

Per `lean-kernel/docs/23-EQUIVALENCE-METRICS.md` this is the *content* half of the L2 surface
(greedy free-running content), not the full-vocabulary KL rung that doc-23 names as L2 proper:
loom-serve has no logits/logprobs channel, so KL needs a capture-patched sequence package for
**both** arms, which does not exist for this pair. That is stated, not substituted. What this
window does provide is the instrument every previous L2 window on this box used
(`apu-spanl1-lds-l2-20261203`, `apu-l2-bisect-20261204`): greedy temperature-0 content
comparison at 2k/32k/180k, whose semantics — a match is stability, a mismatch is proof — are
recalled in §4.

## 2. Arms (identical deck apart from `model.path`; verified on the box before any request)

| | arm A (baseline, and what must be serving at the end) | arm B (candidate) |
|---|---|---|
| deck | `/home/austinsr/loom-decks/inkling-apu-pool64.json` | `/home/austinsr/loom-decks/inkling-apu-pool64-rebasehonest.json` |
| model id | `inkling-apu-pool64` | `inkling-apu-pool64` (unchanged, so no probe special-cases an arm) |
| package | `/home/austinsr/models/Inkling-attnv2-pool64` | `/home/austinsr/apu-rebase-batch-20261206/armb-swift` |
| `program/llm.loom` | `854354a3579fe000…` (5,909,119 B; the same bytes are in `Inkling-attnv2-pool64-bf`) | `c8ab834bde52a74f…` (8,017,381 B) + `storage.loom 5133094f…` |
| `prepare.loom` | `3a111c8a5efd8251…` | `3450779e6f3517ed…` (Swift) |
| `tokenizer.json` | `a45fdc4e7e66a035…` | `440cd8cf3b7f6ba2…` (Swift) |

**Declared arm-pairing defect (not fixable inside this window):** the two arms tokenize
differently. The request set was fitted to arm A's tokenizer, so the same prompt text realizes a
different server-side `prompt_tokens` on arm B. Every request records the server's own
`prompt_tokens` and the per-depth table reports both arms' numbers; the set is **not** re-fitted
for arm B, because the task forbids changing the request set between arms.

## 3. Request set and parameters (one source, never changed mid-run)

`l2prompts.json` (sha `4bd4d1317fbb5942…`, byte-identical copy of the L2 window's fitted set,
copied from `apu-l2-bisect-20261204`): 15 keys × 3 depths (2k / 32k / 180k), **3 reps per key**,
**270 graded requests** for the pair, sent one at a time.

`temperature 0.0, top_p 1.0, top_k 20, min_p 0.0, stream true + include_usage, max_tokens 1024,
gap 5 s, timeout 1800 s`.

`max_tokens` is the one parameter this window has to choose, and it is chosen here rather than in
flight: the set's own header says 256, and `apu-l2-bisect-20261204` proved that a 256 cap fakes a
content break (arm BD's greedy trajectory on the 2k arith probe is 386 tokens, so at 256 it
*always* returns empty content with `finish=length`); its recommendation was ≥ 448, "use ≥ 1024
given the §5 concurrency outlier", and `apu-bf-deploy-20261205` used exactly 1024 for the same
instrument. The bisect's own step 5 used 4096 ≈ 8 h per arm on this box. **1024** is the
recommended floor, the recent precedent, and it is fixed for both arms.

Sequential, never concurrent: greedy decode on this box is non-deterministic under concurrency
(`apu-l2-bisect-20261204` §5 — arm A's 2k trajectory went 231 → 587 tokens under a concurrent
load; `docs/23` "Measured floor (2)", 2026-12-03). The live service is already arm A, so arm A's
135 requests still run after a fresh `serve_deck.sh` restart, exactly like arm B's, so that neither
arm gets a warmer service than the other.

## 4. Instrument and its known limits (read before believing a row)

* Content equality uses `content_sha_ws` (whitespace-stripped, lowercased sha — the instrument the
  2026-12-03 determinism window established as the only usable one at depth).
* `docs/23` and the 2026-12-03 window both record that greedy **free-running** generations at
  ≥ 8,192 context are **not bit-reproducible even for one arm and one prompt**: at 32k one arm's
  own reps differ from each other (the `m`/`c` open-ended counting streams especially). So a
  cross-arm difference at 32k/180k is only an *arm* effect if the arm's own three reps agree;
  otherwise the cell is `UNSTABLE-WITHIN-ARM` and is recorded, not charged to arm B.
* `finish_reason` and `completion_tokens` are checked **before** any content claim (task item 3):
  both-`length` ⇒ `BOTH-TRUNCATED` (no content claim), one-stop-one-length ⇒
  `TRUNCATION-ASYMMETRIC` (the 256-cap failure mode, a reasoning-length difference).
* Only the `a` (arith → `391`) and `n` (needle → `INKLING-NEEDLE-271/272/273`) keys have a
  defined answer at each depth; those six cells decide the verdict. The 12 `m` keys + `c`
  contribute a content comparison but their equality is a stability statement, not a measurement.

## 5. Sequence, safety, restore

`preflight → serve A → run A (2k, 32k, 180k) → serve B → run B (2k, 32k, 180k) → restore A →
gate`. Every serve goes through `serve_deck.sh` (the sanctioned, flock-serialized swap route,
byte-identical to the one the bisect and the bf-deploy used): it backs the units up with sha
sidecars, renders only `--model`, restarts, refuses a model with compile errors, runs a real
`17 x 23 → 391` completion and reverts on failure. The readiness gate is a **non-empty
`/v1/models`** (the service answers `ready` ~6 s before the list fills,
`apu-test-tiers-20261206` defect 1), not an HTTP 200.

Before **every** graded request the driver re-reads the live unit's `ExecStart → deck → package →
program/llm.loom` sha and refuses to send if it is not the arm's registered sha (G-R1), so no
request can be silently attributed to the wrong program.

No permanent deployment: the window ends with the production deck served and verified. `run.sh`
holds a single-instance guard and an EXIT trap that restores arm A and runs the restore-check
whenever the run ends without a finalized gate. No other unit is started, stopped, enabled or
disabled; the preflight records the `loom-serve` process list so a second service appearing on
the box is reported rather than touched.

## 6. Deliverables

`data/records.jsonl` (all 270 graded requests with full content + reasoning + usage),
`data/swap-*.json`/`data/restore-check.json`, `data/GATE.{txt,json}` (per-depth table + the exact
diff for every mismatch + the one-line verdict), `REPORT.md`, `PROVENANCE`.
