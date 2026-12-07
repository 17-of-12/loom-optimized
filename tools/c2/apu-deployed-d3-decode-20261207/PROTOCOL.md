# PROTOCOL — apu-deployed-d3-decode-20261207 (pre-registered: the DEPLOYED program at `draft_depth 0` vs the SAME program at `draft_depth 3`, decode only)

Pre-registered **before the box is touched** (`PROTOCOL.md`, `analyze.py`, `window.py`, `mkdeck.py`, the
rendered arm-B deck and its `deck-vs-arm-a.diff` committed together; `window.py` writes that commit sha
into `results/<runid>/window.json` and the report quotes it). Per `lean-kernel/AGENTS.md` trap 20 the
decision is computed by `analyze.py`, never by hand, and the report pastes that script's output.

## 1. Question — is the -9 % drafting figure about the program we now run?

Three numbers exist about drafting in this family and none of them describes the deployed program:

| source | what it measured | result |
|---|---|---|
| `../apu-test-tiers-20261206/records/d2_fixed.json` | **program `854354a3`** (the pre-rebase fork, 16 drafter kernels), same 32K shape | d0 29.45 / d2 26.79 / restored 30.05 → **−9.0 %** at 46.3 % acceptance (62/134) |
| `../apu-draft-recheck-20261203` | **program `4632583b`** (also pre-rebase), d0 vs d3 | short **+12.26 %** (25.15→22.07 ms/tok), 4×192K **+4.07 % slower** at d3, +7.1 GiB pool |
| `../apu-ref-d0-decode-20261207` | the mainline reference `a0c2d09a`, d3 vs d0 | **≈ +27 %** for the reference's own drafter (D32 44.37/41.55 at d3 vs 34.65/35.33 at d0) |

The deployed program (`c8ab834b…`, the rebased program that inherits the reference's **26** drafter
kernels) has only ever been measured at `draft_depth 0`: D32 35.84/35.95 and 35.96/35.08, D132
25.09/25.99 and 25.92/25.84. **Question: does drafting help or hurt *this* program at 32K and at 132K,
by how much, and what does its acceptance look like — and if it helps, is the gain outside the MDE?**

Prefill is out of scope and not at risk: both arms **are** the same program, so the prefill verdicts
carry over unchanged (`apu-ref-vs-fp8kv-20261207`: P12 1.0263 IND, P78 0.9928 IND).

## 2. Arms — one program, two decks (A = the denominator, exactly as in the reused window)

| | arm A — `draft_depth 0` (live at window start) | arm B — `draft_depth 3` (this window's render) |
|---|---|---|
| package | `/home/austinsr/models/Inkling-attnv2-pool64` | **the same package** |
| `program/llm.loom` | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | **identical** (one read in preflight, asserted equal for both arms) |
| deck | `/home/austinsr/loom-decks/inkling-apu-pool64.json` sha `890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d` | `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` sha `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07` |
| `definition.draft_depth` | **0** | **3** |
| every other executed field | rows 4, context_capacity 196,608, prefill_capacity 4,096, max_tokens 16,384, continuation_epochs 1, prefix_cache_capacity 16, admission_overtakes 0, kind text | **identical** (proven by `deck-vs-arm-a.diff`, 3 changed lines) |
| served model id | `inkling-apu-pool64` | `inkling-apu-pool64-d3-rebased` (the deck name *is* the served model id — precedent `inkling-apu-pool64-d3.json`, `inkling-2-mini-swift-loom-d0.json`) |
| host | strix-play (192.168.6.143), gfx1151, one GPU, one `loom-serve` at a time | same |
| serve route | `/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh` sha `b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10`, `--memory_bytes=64gib`, `PROBE_TIMEOUT` 900 s (arm A) / 2400 s (arm B, see §6.2) | same |
| units | **only** `loom-serve-apu` + `loom-pool-guard-apu`; no other unit is started, stopped, enabled or disabled | same |
| readiness | a non-empty `/v1/models` listing the arm's model id **and** `registration=ready`, never HTTP 200 | same |

### 2a. The arm-B deck, and why the existing `-d3` deck is not reused

`mkdeck.py` renders arm B's deck **from arm A's exact bytes**: it parses the arm-A deck (asserted in
`mkdeck.py --selftest` to hash to the pinned `890fbb84…`), changes `name` and `definition.draft_depth`
(appending one provenance sentence to the non-executed `options.notes`), and re-emits it with
`json.dumps(indent=1)` — which round-trips the arm-A file byte-for-byte, so `deck-vs-arm-a.diff` shows
exactly three changed lines and nothing else can silently move.

The pre-existing `/home/austinsr/loom-decks/inkling-apu-pool64-d3.json` (`eb7ac164…`, from
`apu-draft-recheck-20261203`) is **not** used: it carries `prefix_cache_capacity: 8` while the live deck
carries 16 (raised 2026-12-05 by `apu-bfcache-20261205`), so serving it would change **two** executed
fields at once — precisely the confound this window exists to remove — and overwriting it would destroy
that window's artifact. `inkling-apu-d2.json` is likewise unusable (depth 2 *and* prefix_cache 2).

The program's own acceptance of the value is static: `program/prepare.loom:95`
`@require draft_depth <= 7` (code 3 above 7), so 3 is in range and is the value the reference deck uses.

## 3. Depths and legs (the reused window's decode legs, unchanged)

`FILLER = "The quick brown fox jumps over the lazy dog. "` (45 B = 12 tokens), `temperature 1.0`.
A decode probe = two `max_tokens 1` warm-ups (establish the cached prefix) + the (`max_tokens 8`,
`max_tokens 256`) pair; **`decode_tps = (ct₂₅₆ − ct₈) / (wall₂₅₆ − wall₈)`**, so the shared prefix's
prefill cancels between the legs. A leg whose `cached_tokens < 0.95 × prompt_tokens` voids the probe.

| id | depth | FILLER×N | expected `prompt_tokens` | tier wall | abort budget (3×) | cache policy |
|---|---|---|---|---|---|---|
| `D32` | decode at 32K | 3,202 | 38,426 | 30.0 s | 90 s | warm: identical content in both of the arm's blocks |
| `D132` | decode at 132K | 11,002 | 132,026 | 114.0 s | 345 s | as D32 |

A run whose reported `prompt_tokens` is > 1 % from the expectation is **void** (trap 44: a label is not
evidence of its shape); a void run does not abort the window (amendment 2: record first, enforce second)
— only a block with both depths void does. `analyze.py` refuses records carrying a `void_reason`.

**Metric caveat, stated rather than hidden** (the prior window's finding 2, and sharper here): the
formula is *tokens delivered per wall second*, which is exactly what speculative decoding changes — but
it is not arm-work-normalised, because the two arms can emit different `completion_tokens` for the same
prompt (at d3 the accepted run length differs). So `r` answers "does the caller get more tokens per
second", which is the question asked; `prompt_tokens`, `ct_8`, `ct_256`, `new_tokens`, `wall_8`,
`wall_256` and every `finish_reason` are recorded per run so a reader can rebuild the ratio any other way.

## 4. Design: the block plan

The reused protocol's rule is *"the arm that is live at window start is measured in blocks 1 and 4, with
block 4 being that arm's post-restore measurement; the other arm takes blocks 2 and 3; pairs are one
measurement from each arm, adjacent in execution order (trap 20), and no arm is measured twice in a row."*
The live arm here is the `draft_depth 0` deck, which §2 names **A**, so the plan is executed **A B B A**:

`BLOCK_PLAN = {"A": (1, 4), "B": (2, 3)}` → 1 = A (the live d0 service, **no restart**), 2 = B (served
from the d3 deck), 3 = B (same d3 incarnation, no restart), 4 = A (**is** the restore measurement — the
restore proof and the second arm-A datapoint come from the same service incarnation). Pairs are
**(A1, B2)** and **(A4, B3)**, one per arm, adjacent. Reading the instruction literally as `{"B": (1,4),
"A": (2,3)}` would force a serve before the first block, measure d3 twice before any d0 baseline, end the
window on the d3 deck and need a third deploy to restore — that is the shape the reused window rejected
in its own Friction row, so the rule is reused, not the letters.

Cost: two arm switches (serve the d3 deck, restore the d0 deck). The same ordering, pairing and
one-service-per-arm structure as `apu-ref-d0-decode-20261207` (executed `B A A B` there because the
deployed program was arm B in that window).

## 5. Statistic, MDE and decision rule (the reused protocol's, carried over verbatim)

* Per pair (one A, one B at the same depth): `r = decode_tps_B / decode_tps_A`; **`r > 1` ⇒ drafting at
  depth 3 is faster than depth 0**. Per depth: `median` of that depth's two pair ratios (n = 2 ⇒ their
  mean; the raw pair ratios and their spread are printed alongside, never hidden).
* Composite: geometric mean of the two per-depth ratios. **Never a mean of means.**
* **MDE**: per depth **7.0 %** (σ = 2.5 % per trap 21 → paired sd 3.54 %, n = 2 ⇒ SE 2.5 %), composite
  **3.5 %**, both carried over verbatim. Same caveat the reused window registered: the composite MDE was
  derived for four depths and this window averages two; the registered threshold is kept rather than
  re-derived, so the two windows are judged on one yardstick. **A "gain" smaller than 7.0 % at a depth
  (or 3.5 % composite) is IND, not a win** — that is the answer to the task's "is the gain within MDE".
* Per depth, `d = 0.07`: `r ≥ 1 + d` → **WIN** (drafting helps), `r ≤ 1 − d` → **LOSS** (it hurts), else
  **IND**. Window verdict, precedence: (1) any depth LOSS → **REGRESS** (keep `draft_depth 0`);
  (2) else composite ≥ 1.035 → **SHIP** (adopt `draft_depth 3`); (3) else composite ≤ 0.965 →
  **REGRESS**; (4) else **HOLD**.
* Everything the report says about *other* windows (`deployed_d0`, `old_fork_d2`, `old_fork_d3`,
  `reference_d3` in `analyze.py:PRIOR_RECORDS`) is a registered constant printed by the script, per
  AGENTS §9b — not a figure typed into prose.

## 6. Stop rules (every one of them ends in a restore)

1. **Preflight** — refuse to start unless: the ssh target's hostname is `strix-play`; `loom-serve-apu`
   and `loom-pool-guard-apu` are both `active`; `pgrep -af '[l]oom-serve --device'` returns exactly one
   process (one lane on the box); the live unit's `--model=` resolves to the **arm-A** deck; the arm-A
   and arm-B deck shas equal the §2 pins; the package `llm.loom` equals the shared `c8ab834b…` pin
   (read once, asserted for both arms); `serve_deck.sh`'s sha equals the §2 pin; `/v1/models` is non-empty
   and lists `inkling-apu-pool64`. Any mismatch stops before anything is touched.
2. **Readiness** — a serve that fails to produce `registration=ready` + a non-empty `/v1/models` within
   its `PROBE_TIMEOUT` counts as one attempt; **two** failed attempts abort the window and
   `serve_deck.sh` reverts the units itself. **A refusal of the d3 serve is the answer** (task
   acceptance rule 4): the journal line and the tool's own output are kept verbatim in
   `results/<runid>/deploy-arm-b.json` and the window stops — nothing is forced, nothing is retried
   beyond the registered second attempt. Budget per arm: 900 s for the d0 deck (the reused window's
   serve answered in 11.7 s) and **2400 s** for the d3 deck, because the first d3 registration compiles
   the drafter kernels (the same reason `apu-draft-recheck-20261203/driver.py:35` set 2400).
3. **Pool stop rule (the trap-45 guard)** — `analyze.POOL_STOP_GIB = 10.0`. The pool is read
   (`/v1/status → server.resources.pools[0].memory.retained`, the `apu192k-20261203/snap192k.py` parse)
   at preflight and **before and after every probe**; any `cached_bytes` above 10 GiB ends the window and
   restores, and the reading is written to `results/<runid>/pool-stop.json`. Registered baseline here:
   the live d0 service reads `cached 0.076 GiB / committed 22.779 GiB / limit 64.00 GiB` — so the
   threshold is ~130× the d0 baseline and ~half of the 21.4 GiB that trap 45 recorded before the
   terminal `error.code 8`. `analyze.py` re-computes the same rule from the records and prints
   `pool stop rule … max … breaches N`, so the claim in the report is derived, not asserted.
   **No 4×192K shape is run** (the task's boundary; trap 45's failure mode lives at that shape).
4. **Run budget** — a probe over 3× its registered tier is recorded void; a block aborts only when both
   its depths are void.
5. **Deadline** — 150 min from start; the `atexit`/signal backstop runs `restore_and_verify()` so the box
   is never left on the d3 deck (trap 29).
6. **No tuning** — deck values, depths and thresholds are never edited to improve a number.
7. **Lease** — no lease on `:8402`, so `ss -tn state established '( sport = :8402 )'` is captured before,
   at every block boundary and after; `serve_deck.sh`'s `flock` is taken by both serves.

### 6.5 Restore verification (task step 4)

After block 3 the d0 deck is restored through `serve_deck.sh` and verified: the arm-A deck sha, the
arm-A `draft_depth == 0`, the package `llm.loom` sha, `/v1/models` non-empty and listing
`inkling-apu-pool64`, `registration=ready` with 0 compile errors, a real completion containing **391**,
both units `active`, the dmesg GPU-event count, and the **pool return** check.
`analyze.restore_pool_gate` computes that last one: `post_restore.cached ≤ max(preflight.cached,
arm-A block-1 cached) + 0.25 GiB`. Reason it is not an equality check (registered, not hidden): pool
state belongs to one `loom-serve` process (`apu192k-20261203/snap192k.py:6-8`), so the post-restore
process cannot *equal* the pre-window process's value, and `cached` legitimately grows with the KV that
process allocated. What the check does answer is "did the d3 arm's retention go away": the restored d0
service may hold at most what a d0 service that ran this window's own block-1 workload holds — never
what the d3 arm was holding. `verify-live.json` carries the two readings and the verdict.

## 7. Artifacts and provenance

`window.py` (driver, run from the repo host over ssh), `analyze.py` (the registered statistic),
`mkdeck.py` + `deck-inkling-apu-pool64-d3.json` + `deck-vs-arm-a.diff`, `stage.sh` (stages the deck to
the box and refuses on any sha mismatch), `results/<runid>/` (`runs.jsonl`, `preflight.json`,
`window.json`, `deploy-arm-b.json`, `block-{1..4}-{A,B}.json`, `ss-{before,after,block-*}.json`,
`restore.json`, `verify-live.json`, `pool-stop.json` if fired, `analysis.txt`), `REPORT.md`.
`window.json.protocol_commit` is `git rev-parse HEAD` at run start — the commit that contains this file.

## 8. Out of scope

No prefill probes (answered, and identical by construction here), no other deck field change, no change
to the deployed program or to the `apu-draft-recheck-20261203` d3 deck, no 4×192K shape, no numerics
sampling beyond the `391` completion the restore requires, no per-kernel timing, no concurrency, no
casper. If the deployed program refuses `draft_depth 3`, the window reports the refusal and stops.

## 9b. Amendments (post-registration; the registered text above is unchanged)

**Amend 1 — 2026-12-07, after attempt 1 (`results/20261207T180212Z`).** Attempt 1 measured blocks 1 (A),
2 (B) and 3 (B) cleanly and then aborted in `restore_and_verify` on a **driver defect, not a measurement
or service failure**: `restore_pool_gate` was handed the run-record pool shape (`after_gib`) where it
reads the snapshot vocabulary (`cached_gib`), so it answered `missing pool reading` and the §6.5 gate
returned False even though every other restore check passed (deck sha `890fbb84…`, `draft_depth 0`,
program `c8ab834b…`, `/v1/models` non-empty, `registration=ready`, 0 compile errors, `391` correct, both
units active, dmesg GPU events 0, and the actual reading 0.048779 GiB against a 0.325535 GiB ceiling —
verifiable in that directory's `verify-live.json`). The mapping is now `window.py:after_snapshot`, with a
selftest case for it. Block 4 was never measured on attempt 1, so **attempt 2 re-runs the whole §4 plan**
(rather than back-filling one block) because the statistic requires all four blocks from one run; nothing
about the arms, depths, thresholds, block plan or stop rules changed. Attempt 1's directory stays in
`results/` as the evidence for this amendment.

**Amend 2 — 2026-12-07, same cause.** §3 records acceptance from `/metrics`
(`draft_proposed_tokens` / `draft_accepted_inputs`). Attempt 1's d3 arm exported
`draft_accepted_inputs` (= 29 at deploy, then +41/+62/+38/+70 across the four probes) **without** a
`draft_proposed_tokens` line, while the d0 arm exports both as 0 — so the *rate* is not computable for
the d3 arm, only the accepted-token counts. The old `−9 %` record quotes a rate (62/134 = 46.3 %) and
the reused reference window quotes one too (144/55), so this asymmetry is the SDK's, not this window's
omission. The driver now (a) reports an absent counter as absent instead of folding it into 0
(`window.py:acceptance_delta`, so the row prints `accepted=70 (proposed counter absent)` rather than a
fabricated `0 %`), and (b) writes the raw scrape it parsed to `results/<runid>/metrics-<tag>.txt` for
every probe, deploy, preflight and restore, so the counter claim in the report is backed by bytes.
