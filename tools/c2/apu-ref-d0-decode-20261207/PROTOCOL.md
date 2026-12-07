# PROTOCOL — apu-ref-d0-decode-20261207 (pre-registered: the reference at `draft_depth 0` vs the deployed program, decode only)

Pre-registered **before the box is touched** (`PROTOCOL.md`, `analyze.py`, `window.py` and the new
deck committed together; `window.py` records that commit sha in `results/<runid>/window.json` and the
report quotes it). Per `lean-kernel/AGENTS.md` trap 20 the decision is computed by `analyze.py`,
never by hand, and the report pastes that script's output.

## 1. Question — the one cell the previous window left unmeasured

`../apu-ref-vs-fp8kv-20261207` (run `20261207T155547Z`) compared the mainline reference at
`draft_depth 3` with the deployed program at `draft_depth 0` and produced **prefill IND at both
depths (P12 1.0263, P78 0.9928) and decode LOSS (D32 0.8365, D132 0.8517), composite 0.9230
REGRESS** — while its own §2 declared the decode half **not attributable**, because the two arms
decode with different drafting settings, and its §Friction names the missing artifact as exactly the
deck this window adds ("fix: a future `inkling-2-mini-swift-loom-d0.json`").

**Question here: with drafting held equal at `draft_depth 0`, is our program faster, slower or
neutral on decode at 32K and at 132K — and what does that leave as the fp8-KV conversion's decode
cost?**

Prefill is **not** re-measured: it is already answered (IND at both depths by the window above, and
`../apu-armb-deploy-20261207` reproduces arm B's P12 within 0.1 %). The two arms and the ratio
direction are kept identical to that window so the new decode ratios are directly comparable with
its 0.8365 / 0.8517.

## 2. Arms (A = the denominator, exactly as in the reused window)

| | arm A — the reference **at `draft_depth 0`** | arm B — production, the restore target |
|---|---|---|
| package | `/home/austinsr/models/Inkling-2-Mini-Swift-loom` | `/home/austinsr/models/Inkling-attnv2-pool64` |
| `program/llm.loom` | `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5` | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` |
| KV geometry | f16 KV, 2,048 B/plane × 2 = 32,768 B/token | fp8 KV, 1,024 B/plane × 2 = 16,384 B/token |
| deck | `/home/austinsr/loom-decks/inkling-2-mini-swift-loom-d0.json` sha `74003b0638a50e95f7ee277506c7424e2518fc0c392fc3790c7b34674b689e74` | `/home/austinsr/loom-decks/inkling-apu-pool64.json` sha `890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d` |
| `draft_depth` | **0** | **0** |
| served model id | `inkling-2-mini-swift-loom-d0` | `inkling-apu-pool64` |
| host | strix-play (192.168.6.143), gfx1151, one GPU, one `loom-serve` at a time | same |
| serve route | `/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh` sha `b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10`, `--memory_bytes=64gib`, `PROBE_TIMEOUT=900` | same |
| units | **only** `loom-serve-apu` + `loom-pool-guard-apu`; no other unit is started, stopped, enabled or disabled | same |
| readiness | a non-empty `/v1/models` listing the arm's model id **and** `registration=ready`, never HTTP 200 | same |

Both program shas and both deck shas are read from the box in `preflight.json` and compared to the
pins above; a mismatch stops the window before any probe. The deployed deck and the deployed program
are **not** modified by this window (the two package files are only ever read; the two unit files are
backed up by `serve_deck.sh` with sha sidecars and restored).

### 2a. The deck this window adds, and the render proof

`deck-inkling-2-mini-swift-loom-d0.json` (repo) = `/home/austinsr/loom-decks/inkling-2-mini-swift-loom-d0.json`
(box), sha `74003b06…`, staged 2026-12-07 and re-hashed on the box against the repo copy.
Field-by-field against the reference's own deck (`../apu-reference-diff-20261203/deck-inkling-2-mini-swift-loom.json`,
sha `6859f225…`, unchanged): **every executed field is identical except `definition.draft_depth`,
which is the one field this render sets: 3 → 0.** `name` also differs
(`inkling-2-mini-swift-loom` → `inkling-2-mini-swift-loom-d0`) because the deck name *is* the served
model id (precedent: `inkling-apu-pool64-d3.json` serves model id `inkling-apu-pool64-d3` for the
`Inkling-attnv2-pool64` package), and `options.notes` carries the original text verbatim plus the
provenance of this render. `rows 4`, `context_capacity 262,144`, `prefill_capacity 4096`,
`max_tokens 8192`, `continuation_epochs 1`, `prefix_cache_capacity 8`, `admission_overtakes 0`,
`max_sessions 4`, `kind text`, `model.path`, `preset`, `programs` — all unchanged.
`diff -u` is committed as `deck-vs-reference.diff`.

Render validation (what `serve_deck.sh` actually does with a deck): its render block, extracted
byte-for-byte from the pinned `serve_deck.sh` (`sha256 4203a510c8cabbaa3df907d850975321fe7343d0efb83c9ad9f5966ac5d24b6e`),
was run in a temp dir against the **live** unit files and this deck — `RENDER OK`, and it produced
`ExecStart=/home/austinsr/loom03/bin/loom-serve … --model=/home/austinsr/loom-decks/inkling-2-mini-swift-loom-d0.json
… --memory_bytes=64gib --listen=0.0.0.0:8402` and the matching guard `--model inkling-2-mini-swift-loom-d0`,
with every other line preserved. The program's own acceptance of depth 0 is static and independent of
this deck: `program/prepare.loom:92` `%no_draft = scalar.cmpi eq, %draft_depth, %c0_i32` and `:95`
`%depth_ok = scalar.cmpi ule, %draft_depth, %c7_i32` — 0 is in range and is the documented
no-drafting path. If the serve itself still refuses the d0 render, that is the window's finding and
the driver reports it via `serve_deck.sh`'s own revert (two attempts, §5.2).

## 3. Depths and legs (the reused window's decode legs, unchanged)

`FILLER = "The quick brown fox jumps over the lazy dog. "` (45 B = 12 tokens), `temperature 1.0`.
A decode probe = two `max_tokens 1` warm-ups (establish the cached prefix) + the (`max_tokens 8`,
`max_tokens 256`) pair; **`decode_tps = (ct₂₅₆ − ct₈) / (wall₂₅₆ − wall₈)`**, so the shared prefix's
prefill cancels between the legs. A leg whose `cached_tokens < 0.95 × prompt_tokens` voids the probe.

| id | depth | FILLER×N | expected `prompt_tokens` | tier wall | abort budget (3×) | cache policy |
|---|---|---|---|---|---|---|
| `D32` | decode at 32K | 3,202 | 38,426 | 30.0 s | 90 s | warm: identical content in both of the arm's blocks |
| `D132` | decode at 132K | 11,002 | 132,026 | 114.0 s | 345 s | as D32 |

A run whose reported `prompt_tokens` is > 1 % from the expectation is **void** (trap 44: a label is
not evidence of its shape); a void run does not abort the window (amendment 2: record first, enforce
second), only a block with both depths void does. `analyze.py` refuses records carrying a
`void_reason`. The known limitation of the formula carries over unchanged: `usage.completion_tokens`
differs per program for an identical prompt, so `decode_tps` is not arm-work-normalised
(`apu-ref-vs-fp8kv-20261207` finding 3) — with **both** arms now at `draft_depth 0` the two arms at
least agree on what a token is.

## 4. Design: the block plan (executed order `B A A B`)

| block | arm | why |
|---|---|---|
| 1 | **B** | arm B is the live service at window start — measured with no restart |
| 2 | **A** | serve the reference-d0 deck, then measure |
| 3 | **A** | arm A still live, no restart |
| 4 | **B** | restore arm B through `serve_deck.sh`, then measure the second arm-B block |

Pairs are **(B block 1, A block 2)** and **(B block 4, A block 3)** — one per arm, adjacent in the
execution order (trap 20). No arm is measured twice in a row; the two measurements of each arm are
separated by the other arm's block, so within-session drift cannot inflate one arm's number. The plan
costs two arm switches (serve arm A, restore arm B) and block 4 **is** the post-restore arm-B
measurement — the restore proof and the second arm-B datapoint come from the same service
incarnation. `BLOCK_PLAN` in `analyze.py` (`{"B": (1, 4), "A": (2, 3)}`) is the single source of the
plan and of every column label in the rendering (`apu-ref-vs-fp8kv-20261207` friction row 1).

The brief words this as "blocks A B B A starting with the live arm". With the arms named as in the
brief — A = reference-d0, B = deployed `c8ab834b` — the live arm at window start **is** B (verified in
preflight: the unit's `--model=` resolves to the arm-B deck), so "start with the live arm" is
`B A A B`, and that is what is registered here. (Reading it the other way — block 1 = A — would force
a serve before the first block and end the window on the reference, which contradicts step 5
"restore arm B and verify".)

## 5. Statistic, MDE and decision rule (unchanged from the reused protocol)

* Per pair (one B, one A at the same depth): `r = decode_tps_B / decode_tps_A`; `r > 1` ⇒ our program
  is faster. Per depth: `median` of that depth's two pair ratios (n = 2 ⇒ their mean; the raw pair
  ratios and their spread are printed alongside, never hidden).
* Composite: geometric mean of the two per-depth ratios. **Never a mean of means.**
* **MDE**: per depth **7.0 %** (σ = 2.5 % per trap 21 → paired sd 3.54 %, n = 2 ⇒ SE 2.5 %), composite
  **3.5 %** — both carried over verbatim so the two windows are judged on the same yardstick. Note,
  stated rather than hidden: the composite MDE was derived for four depths; this window's composite
  averages two depths, and the registered threshold is kept rather than re-derived (re-deriving it
  would make the two windows' verdicts non-comparable, which is the whole point of this window).
* Per depth, `d = 0.07`: `r ≥ 1 + d` → **WIN**; `r ≤ 1 − d` → **LOSS**; else **IND**. Window verdict,
  precedence order: (1) any depth LOSS → **REGRESS**; (2) else composite ≥ 1.035 → **SHIP**;
  (3) else composite ≤ 0.965 → **REGRESS**; (4) else **HOLD**.
* `ts2_signal`: the reused rule needs prefill depths (the `flash2_*` family is prefill-only,
  `scf.if %gemm`, `t ≥ 64`), and this window measures none. The field is therefore a fixed string
  pointing at the prefill evidence that does exist (`apu-ref-vs-fp8kv-20261207`: P12 1.0263 IND,
  P78 0.9928 IND → "no prefill regression visible"), not a value computed from this window's data.
* `prior_window`: the registered confounded ratios (D32 0.8365, D132 0.8517) and the arm-B-side
  drafter record (`../apu-test-tiers-20261206/records/d2_fixed.json`: same program family, same
  32K shape, d0 29.45 / d2 26.79 / restored 30.05) are constants in `analyze.py` and printed next to
  the measured ones, so the "what changed when drafting was equalised" line is derived, not typed.

## 6. Stop rules (every one of them ends in a restore)

1. **Preflight** — refuse to start unless: the ssh target's hostname is `strix-play`; `loom-serve-apu`
   and `loom-pool-guard-apu` are both `active`; `pgrep -af '[l]oom-serve --device'` returns exactly
   one process; the live unit's `--model=` resolves to the arm-B deck; both arms' `llm.loom` and deck
   shas equal the §2 pins; `serve_deck.sh`'s sha equals the §2 pin; `/v1/models` is non-empty and
   lists the arm-B model. Any mismatch stops before anything is touched.
2. **Readiness** — a serve that fails to produce `registration=ready` + a non-empty `/v1/models`
   within `PROBE_TIMEOUT=900 s` counts as one attempt; **two** failed attempts abort the window (and
   `serve_deck.sh` reverts the units itself). A refusal of the reference-d0 render is a result, not
   something to force.
3. **Run budget** — a probe over 3× its registered tier is recorded void; a block aborts only when
   both its depths are void.
4. **Deadline** — 150 min from start; the `atexit`/signal backstop runs `restore_and_verify()` so the
   box is never left on a non-production program (trap 29).
5. **No tuning** — deck values, depths and thresholds are never edited to improve a number.
6. **Lease** — no lease on `:8402`, so `ss -tn state established '( sport = :8402 )'` is recorded
   before, after and at every block boundary; `serve_deck.sh`'s `flock` is taken by both serves.

## 7. Artifacts and provenance

`window.py` (driver, run from the repo host over ssh), `analyze.py`,
`deck-inkling-2-mini-swift-loom-d0.json` + `deck-vs-reference.diff`,
`results/<runid>/` (`runs.jsonl`, `preflight.json`, `window.json`, `deploy-arm-a.json`,
`block-{1..4}-*.json`, `ss-{before,after,block-*}.json`, `restore.json`, `verify-live.json`,
`analysis.txt`), `REPORT.md`. `window.json.protocol_commit` is `git rev-parse HEAD` at run start —
the commit that contains this file.

## 8. Out of scope

No prefill probes (answered), no numerics sampling beyond the `391` completion the restore requires,
no per-kernel timing, no concurrency, **no change to the deployed deck or the deployed program**, no
change to the reference's own d3 deck, no casper. If the reference refuses `draft_depth 0`, the
window reports the refusal and stops.
