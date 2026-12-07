# apu-rebase-l2-20261207 — L2 content-equivalence ladder, arm A vs arm B

**Verdict: `tested` — gate verdict INCONCLUSIVE (no content break found; 0 mismatches in 45×45
comparisons, 5 of the 6 answerable cells EQUAL on both arms, `180k/n` undecidable at the
registered budget).** Scope of the claim: greedy temperature-0 *free-running content* at
2k/32k/180k on `loom-serve-apu` (strix-play), arm A `854354a3…` vs arm B `c8ab834b…`. This is
the content half of `docs/23`'s L2 surface, not the full-vocabulary KL rung (loom-serve has no
logprob channel; a KL claim for this pair needs a capture-patched sequence package for **both**
arms, which does not exist).

Provenance: `PROVENANCE` in this directory. Protocol: `PLAN.md` / `plan.json`, committed
(`3e425c8`) at 02:36Z **before** the first graded request. Instrument: `gate.py`, the only
interpretation the window produces (`data/GATE.{txt,json}`).

## 1. Why this window exists

`apu-rebase-batch-20261206` shipped on speed (composite **1.2797**) but its amendment 3 changed
**both** of arm B's inputs: the rebased honest program *and* the Swift package's weights +
tokenizer. Speed across a weight-family change does not license a deployment, so the L2 ladder
has to be run on B against the A baseline. The speed window itself was not re-run.

## 2. What ran

| step | utc | evidence |
|---|---|---|
| preflight | 02:36:12 | `data/preflight.json` — host, both units active, exactly **1** `[l]oom-serve --device` process (no second service appeared), live program sha `854354a3…`, memory_bytes 64gib, arm A + arm B package shas, request-set sha, dmesg baseline 0 faults |
| serve A | 02:36:42 | `data/swap-A.json` — 12 s, `/v1/models=['inkling-apu-pool64']` (non-empty; the ~6 s empty-window defect did not recur) |
| arm A 2k | 03:03:30 | 45 records (all three reps of all 15 keys) |
| arm A 32k + 180k | 06:23:04 | 90 records |
| serve B | 06:25:05 | `data/swap-B.json` — 17 s, live program sha read back from the unit's deck→package **`c8ab834b…`** = the registered arm-B sha, `/v1/models=['inkling-apu-pool64']` |
| arm B 2k + 32k + 180k | 09:34:02 | 135 records |
| restore A | 09:34:16 | `data/swap-restore.json`, `data/restore-check.json` — **PASS**: sha `854354a3…`, registration `ready`, 0 compile errors, `/v1/models` non-empty, units `['active','active']`, 1 serve process, completion containing **391**, dmesg 0 faults |
| gate | 09:34:18 | `data/GATE.txt`, `data/GATE.json` |

`G-R1 PASS: 270 graded records, every one sent while its arm's registered program was live, on a
registered prompt sha, at max_tokens 1024 / temperature 0.0` — the live sha is re-read from the
serve unit before **every** send, so no request can be attributed to the wrong program.
`G-R2 PASS` — 45/45 ok for every (arm, depth) cell.

## 3. The answerable cells (these are the only ones with a defined answer)

| depth | key | expected | arm A (3 reps) | arm B (3 reps) | status |
|---|---|---|---|---|---|
| 2k | `a` | `391` | `391`, `391`, `391` (231 tok each) | `391`, `391`, `391` (191 tok each) | **EQUAL** |
| 2k | `n` | `INKLING-NEEDLE-271` | ×3, all identical | ×3, all identical | **EQUAL** |
| 32k | `a` | `391` | `391`, `391`, `391` (353 / 618 / 192 tok) | `391`, `391`, `391` (191 tok each) | **EQUAL** |
| 32k | `n` | `INKLING-NEEDLE-272` | ×3, identical (409 / 363 / 422 tok) | ×3, identical (439 tok each) | **EQUAL** |
| 180k | `a` | `391` | `391`, `391`, `391` (450 / 395 / 490 tok) | `391`, `391`, `391` (234 tok each) | **EQUAL** |
| 180k | `n` | `INKLING-NEEDLE-273` | `INKLING-NEEDLE-273` (381 tok), `INKLING-NEEDLE-273` (552 tok), **`finish=length`, 1024 tok, empty content** | `INKLING-NEEDLE-273` ×3 (390 tok each) | **MIXED → not decidable** |

**Every answer the two arms give is byte-identical** (`content_sha_ws` equal) wherever both arms
complete. The one non-decidable cell is a **cap artifact on arm A's own third rep**, not a
content break: arm A's rep 1 and rep 2 both return `INKLING-NEEDLE-273` with sha
`99b95ef0ac0c…`, which is **the same string arm B returns three times**, and A's rep 3 spent the
whole 1024-token budget in the reasoning channel (`reasoning_chars` 4223, needle present there)
without reaching a terminal answer. Per the pre-registered rule an answerable cell that is not
fully ANSWERED yields INCONCLUSIVE rather than a pass — the rule was written before the run
(`plan.json → classification.verdict_rule`) and is not being renegotiated here. That is exactly
the shape `apu-l2-bisect-20261204/REPORT.md:46` warns about — arm BD's 2k arith trajectory is
**386 completion tokens (~383 reasoning + `391`)**, so under a 256 cap it "always truncates with
empty content", and `REPORT.md:131` concludes "a content-only diff at a tight cap is a fragile
gate for *any* arm"; arm A's own trajectory there is **217–231**, and this window measured
exactly **231 ×3** on the same arm and prompt. `finish_reason` and `completion_tokens` were
checked before any content claim, as the task requires.

## 4. Status distribution (45 keys×depths compared, 3 reps each)

| depth | EQUAL | BOTH-TRUNCATED | MIXED | MISMATCH | INCOMPLETE |
|---|---|---|---|---|---|
| 2k | 2 (`a`,`n`) | 13 | 0 | **0** | 0 |
| 32k | 2 | 13 | 0 | **0** | 0 |
| 180k | 1 | 13 | 1 | **0** | 0 |

The 13 per depth are the 12 `m*` keys + `c`: "count from 1 to 400 in words" continuations that
have no terminal answer, so at any finite `max_tokens` **both** arms end with `finish=length` and
no content claim is possible — recorded as `BOTH-TRUNCATED` with both arms' lengths, exactly as
the bisect's REPORT §4 prescribes. `MISMATCH` requires both cells ANSWERED with different
content; it never fires.

## 5. Cross-arm measurements the ladder produced

* **Tokenizer pairing (PLAN §2 declared defect) — measured, and the prediction was wrong.** The
  plan predicted arm B would realize a different server-side `prompt_tokens` for the same prompt
  text (the two packages ship different `tokenizer.json`: `a45fdc4e…` vs `440cd8cf…`). Measured:
  the server reports **identical** `prompt_tokens` for both arms at every depth
  (2k `{1992, 2005, 2011}`, 32k `{32761, 32767, 32780}`, 180k `{179992, 180005, 180011}`),
  and the +15 delta vs the fitted table (the chat template) is the same on both arms. Recorded
  per request as `prompt_tokens` / `registered_prompt_tokens` / `prompt_tokens_delta_vs_fitted`.
* **Reasoning-length asymmetry** (the second axis doc-23's §4 says to report): on identical
  content, arm B is consistently **shorter** — 2k `a` 191 vs 231 tokens, 32k `a` 191 vs
  353/618/192, 180k `a` 234 vs 450/395/490, 180k `n` 390 vs 381/552/1024. Arm A's reasoning
  length varies between reps at 32k/180k while arm B's is identical across reps.
* **Intra-arm instability** matches the documented ≥8,192-context non-determinism
  (`docs/23` "Measured floor (2)", 2026-12-03; `apu-l2-bisect-20261204` §5): arm A has exactly
  **1** cell whose three reps are not mutually content-identical (180k `n`; its 2k and 32k cells
  are all self-consistent), arm B has **1** (32k `m11-s241`). Everything else is
  self-consistent within each arm; the sequential protocol did the rest (this run measured
  repeat-count=3 as the set prescribes, not the recommended ≥16 adjacent pairs).
  One partial disagreement with the parent, recorded rather than argued:
  `apu-l2-bisect-20261204/REPORT.md:101-103` says that at 32k/180k "the stream-at-the-cap is not
  reproducible even within one arm across reps (3 distinct content shas per cell)", measured at
  `max_tokens` 256/4096. At the 1024 budget used here arm A's 13 open-ended 32k cells and 12 of
  its 13 180k cells were mutually identical, so within-arm instability at depth looks
  budget-dependent as well as depth-dependent. One window cannot settle that.
* **Request time** (corroborates the speed window without re-running it — 1024-token budget, so
  these are mixed prefill+decode, not the speed window's separate arms): arm A 17.7 / 33.4 /
  158.3 min at 2k / 32k / 180k vs arm B 16.4 / 28.9 / 132.4 min (ratios 1.08 / 1.16 / 1.20).
  Confounded by the reasoning-length asymmetry above (B emits fewer tokens for the same answer),
  so it is reported, not used.

## 6. Tooling defects found during this window (both mine, both fixed and committed)

1. `driver.py` crashed at 02:37 on the first graded send — `KeyError: 'X-Loom-Session'`. On
   python 3.14 `urllib.request.Request` normalises header names to `X-loom-session`/
   `Content-type`, so reading `req.headers["X-Loom-Session"]` raises; the exception path raised
   the same error again. Fixed to hold the session id in a local (`e4c1c99`). Cost: the first
   attempt died after one completed request (its response was lost) and cost an extra serve
   cycle; the atexit restore fired correctly and `data/records.jsonl` still carries both
   restore-check records.
2. `gate.py` crashed on a partial data set (`AttributeError` in `answer_check` when a cell has a
   missing rep). Fixed to build every per-rep entry through `brief()`, which tolerates `None`
   (`33178fc`), then re-run to produce `data/GATE.json`. Neither defect affected a measurement.

## Friction

Unclear directions: the task states the ladder is "270 requests" while the request-set file's own
header (`l2prompts.json`, copied from `apu-l2-bisect-20261204`) registers `max_tokens: 256` and
`gap_s: 10`, and `apu-bf-deploy-20261205/plan.json → .content` uses `max_tokens 1024, gap_s 5`
while `apu-l2-bisect-20261204/plan.json → .step5` uses `max_tokens 4096`. I fixed the parameter
in `plan.json` before the first send (1024 / gap 5, the bisect's own written recommendation and
bf-deploy's value — rationale in PLAN §3) instead of discovering it mid-run.
Surprising defaults: `urllib.request.Request` on python 3.14 re-cases custom headers
(`X-Loom-Session` → `X-loom-session`) — the copied driver line cost one serve cycle and a lost
first response; reading a custom header back off `Request` is a trap, keep the value in a variable.
Missing tooling: the bisect's driver has no per-(arm,depth) status view, so `status` was
re-implemented here; cost ~0 and it is what let me confirm 45/45 mid-run instead of waiting for
the whole arm.

Pre-existing findings
`request-set header vs measured protocol` — tools/c2/apu-l2-bisect-20261204/l2prompts.json — its
`params` block still says `max_tokens: 256`, the value `REPORT.md:46` of the same window later
proved truncates a 386-token trajectory into empty content; the file was never updated after
that, so every later window has to restate the parameter elsewhere (this one declares 1024 in
`plan.json`, `apu-bf-deploy-20261205/plan.json → .content.budget` used 1024, and
`apu-l2-bisect-20261204/plan.json → .step5.max_tokens` used 4096).
`arm pair tokenizers` — arm A ships `tokenizer.json a45fdc4e…`, arm B (Swift) `440cd8cf…`, yet
the server reports **identical** `prompt_tokens` for both arms at every depth (2k 1992/2005/2011,
32k 32761/32767/32780, 180k 179992/180005/180011) — either the two packages carry one tokenizer
under two hashes or the deck resolves one of them for both; nothing documents which, and every
future "rebased program" arm inherits the question.
`sampling regimes never cross-referenced` — tools/c2/apu-rebase-batch-20261206/window.py:399
issues its speed requests with `temperature 1.0, stream false` while every L2 window on the same
arm pair measures at `temperature 0.0, stream true` (`apu-l2-bisect-20261204/plan.json
→ .params`); neither window references the other's parameters, so a speed win and a content
result are not measured on the same sampling configuration.
