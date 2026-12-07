# PROTOCOL — apu-ref-d3-vs-deployed-d3-20261207 (pre-registered: the mainline reference at `draft_depth 3` vs the deployed program at `draft_depth 3`, in ONE window, decode only)

Pre-registered **before the box is touched** (`PROTOCOL.md`, `analyze.py`, `window.py` committed
together; `window.py` writes that commit sha into `results/<runid>/window.json` and the report quotes
it). Per `lean-kernel/AGENTS.md` trap 20 the decision is computed by `analyze.py`, never by hand, and
the report pastes that script's output.

## 1. Question — the one comparison the two existing numbers cannot make

The fleet holds two decode numbers for these two configurations, and they come from **two different
windows**:

| arm | measured in | D32 | D132 |
|---|---|---|---|
| reference `a0c2d09a…` at its shipped `draft_depth 3` | `../apu-ref-vs-fp8kv-20261207` (`20261207T155547Z`) | 44.37 / 41.55 | 30.86 / 29.19 |
| deployed `c8ab834b…` at `draft_depth 3` | `../apu-deployed-d3-decode-20261207` (`20261207T180901Z`) | 45.86 / 40.34 | 34.77 / 35.20 |

Subtracting them is a **cross-window** comparison — the defect AGENTS trap 13 names ("a verdict that
compares an arm measured by one session against a baseline measured by another is invalid") and the
reason `apu-ref-d0-decode-20261207` exists for the d0 cell. **Question: with drafting equal at 3, is
our program faster, slower or neutral than mainline at 32K and at 132K, and by how much against the
registered MDE?** `r = metric_B / metric_A` with A = reference, B = deployed, so `r > 1` answers "are
we beating mainline" in its cleanest available form.

Prefill is not re-measured and is not at risk: the only window that measured both programs at prefill
reports P12 1.0263 IND, P78 0.9928 IND (`apu-ref-vs-fp8kv-20261207`), and the `flash2_*` family —
including `g_ink_attention_flash2_ts2` — sits behind `scf.if %gemm` with `%gemm = t >= 64`, i.e. the
prefill path, in both arms.

## 2. Arms, host, serve route (every pin re-read from the box by `window.py preflight`, not from a document)

| | arm A — the mainline reference | arm B — our deployed program | restore target (not an arm) |
|---|---|---|---|
| package | `/home/austinsr/models/Inkling-2-Mini-Swift-loom` | `/home/austinsr/models/Inkling-attnv2-pool64` | `Inkling-attnv2-pool64` (= arm B's package) |
| `program/llm.loom` | `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5` | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` | `c8ab834b…` (identical to arm B) |
| `program/storage.loom` | `d1b75d6420b892c6b297ed3f73331faa349f0f0f4f514e7a450d8f9327ebc666` (f16 KV, 2,048 B/plane) | `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f` (fp8 KV, 1,024 B/plane) | `5133094f…` |
| deck | `/home/austinsr/loom-decks/inkling-2-mini-swift-loom.json` sha `6859f225…` (committed: `../apu-reference-diff-20261203/deck-inkling-2-mini-swift-loom.json`) | `/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json` sha `6db07d0a…` (committed: `../apu-deployed-d3-decode-20261207/deck-inkling-apu-pool64-d3.json`) | `/home/austinsr/loom-decks/inkling-apu-pool64.json` sha `890fbb84…` (the live production d0 deck) |
| `definition.draft_depth` | **3** | **3** | 0 |
| served model id | `inkling-2-mini-swift-loom` | `inkling-apu-pool64-d3-rebased` | `inkling-apu-pool64` |
| host | strix-play (192.168.6.143), gfx1151, **one GPU, one `loom-serve` at a time** | same | same |
| serve route | `/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh` sha `b6e14985e128e61633972a0327304fe2bc4fd30366b3f837d0897dc77ad4ee10`, `--memory_bytes=64gib` for every serve, `PROBE_TIMEOUT` 900 s (arm A, the value that window used) / 2400 s (arm B, the d3 compile budget) | same | same, `PROBE_TIMEOUT` 900 s |
| units | **only** `loom-serve-apu` + `loom-pool-guard-apu`; no other unit is started, stopped, enabled or disabled | same | same |
| readiness | a non-empty `/v1/models` listing the arm's model id **and** `registration=ready` with 0 compile errors, never HTTP 200 alone | same | same |

**Deck deviation (declared, not fixed) — the same rule the reused reference window applied.** The task
forbids changing any deck field other than the arm's own deck selection, so **no deck is rendered for
this window**: each arm is served from the deck that arm already owns, and the difference set between
the two decks is part of the comparison's scope, recorded here as
`apu-ref-vs-fp8kv-20261207` §2 recorded its own:

| field | arm A deck | arm B deck | effect on this measurement |
|---|---|---|---|
| `rows` | 4 | 4 | none |
| `context_capacity` | 262,144 | 196,608 | none at the registered depths (max 132,026 + 256 tokens) |
| `max_tokens` | 8,192 | 16,384 | none (legs ask 1 / 8 / 256) |
| `draft_depth` | **3** | **3** | **equal — this is the confound the window removes** |
| `prefix_cache_capacity` | 8 | 16 | decode legs warm their own prefix (two `max_tokens 1` warm-ups per probe), and each arm's two blocks use identical content |
| `continuation_epochs`, `admission_overtakes`, `kind`, `preset`, `programs` | 1, 0, text, chat, source | 1, 0, text, chat, source | none |

Two consequences, stated rather than hidden. (1) This is **not** a deck-normalized A/B: arm A's number
is the number arm A's own deck produces, which is exactly the configuration the 44.37/41.55 figure
describes, so the two prior numbers stay individually consistent while becoming paired. (2) Arm B's
deck is the committed d3 render of the production deck (three lines from `890fbb84…`: `name`,
`draft_depth`, `options.notes`), so the closing restore of `inkling-apu-pool64.json` returns arm B's
package to its shipped d0 configuration byte-for-byte.

## 3. Depths and legs (the reused protocols' decode legs, unchanged)

`FILLER = "The quick brown fox jumps over the lazy dog. "` (45 B = 12 tokens). A decode probe = two
`max_tokens 1` warm-ups (establish the cached prefix) + the (`max_tokens 8`, `max_tokens 256`) pair;
**`decode_tps = (ct₂₅₆ − ct₈) / (wall₂₅₆ − wall₈)`**, so the shared prefix's prefill cancels between
the legs. A leg whose `cached_tokens < 0.95 × prompt_tokens` voids the probe.

| id | depth | FILLER×N | expected `prompt_tokens` | tier wall | abort budget (3×) | cache policy |
|---|---|---|---|---|---|---|
| `D32` | decode at 32K | 3,202 | 38,426 | 30.0 s | 90 s | warm: identical content in both of the arm's blocks |
| `D132` | decode at 132K | 11,002 | 132,026 | 114.0 s | 345 s | as D32 |

A run whose reported `prompt_tokens` is > 1 % from the expectation is **void** (trap 44: a label is not
evidence of its shape); a void run does not abort the window (record first, enforce second) — only a
block with both depths void does. `analyze.py` refuses records carrying a `void_reason`.

**`temperature 1.0`** on every measured leg — the value all three reused drivers use
(`apu-ref-vs-fp8kv-20261207/window.py:302`, `apu-ref-d0-decode-20261207/window.py:324`,
`apu-deployed-d3-decode-20261207/window.py:469`), and therefore the value the two numbers being
replaced were produced at. The dispatch brief states `temperature 0.0` for these legs; that matches
only the restore-check prompt (`max_tokens 64, temperature 0.0`), which this window also uses. The
protocol value wins and the discrepancy is reported in Friction rather than silently adopted, because
changing it would move the legs away from both arms' own baselines for no comparative gain.

**Acceptance is recorded as raw counters, never as a rate.** The `/metrics` scrape of a
drafter-enabled serve on this SDK exports `draft_accepted_inputs` **without** `draft_proposed_tokens`
(the d0 export carries both, as 0 — `apu-deployed-d3-decode-20261207` §9b amend 2). Both arms here run
a drafter, so **no acceptance rate is computable for either arm**; `window.py` records the absolute
counters for every probe/deploy/preflight/restore, keeps the raw scrape bytes in
`results/<runid>/metrics-<tag>.txt`, and reports an absent denominator as absent instead of folding it
into 0 (which would print a fabricated `0 %`).

**Metric caveat, stated rather than hidden** (the reused windows' finding, and unavoidable here): the
formula is tokens delivered per wall second, which is exactly what speculative decoding changes, and it
is not arm-work-normalised — the two programs emit different `completion_tokens` for one prompt
(`apu-ref-d0-decode-20261207` measured 105/106 vs 123/127 at d0). With both arms at depth 3 the two
legs at least mean the same operation, and `prompt_tokens`, `ct_8`, `ct_256`, `new_tokens`, `wall_8`,
`wall_256` and every `finish_reason` are recorded per run so a reader can rebuild the ratio any other
way.

## 4. Design: the block plan, and the serve count it costs

`BLOCK_PLAN = {"A": (1, 4), "B": (2, 3)}` → executed **A B B A**, eight records (4 blocks × 2 depths),
pairs **(A1, B2)** and **(A4, B3)** — one per arm, adjacent in execution order (trap 20), no arm
measured twice in a row, and each arm's two measurements separated by the other arm's two blocks so
within-session drift cannot inflate one arm at one depth.

Neither arm is the service that is live at window start — the box runs the **production d0 deck**,
which is neither arm's deck — so the plan costs four `serve_deck.sh` invocations, two of which are arm
*switches*:

| # | serve | serves | produces | why |
|---|---|---|---|---|
| 1 | `refd3-block1` | arm A | block 1 | arm A must be served for block 1; it cannot be measured "with no restart" because it is not the live deck |
| 2 | `d3deployed` | arm B | blocks 2 **and** 3 | one arm-B incarnation, measured twice with no restart in between (the reused shape) |
| 3 | `refd3-block4` | arm A | block 4 | the paired second arm-A measurement; here it is a re-serve, not a restore |
| 4 | `d3window` | the production d0 deck | the §6.5 restore proof | task step 4: the box is handed back to `inkling-apu-pool64.json`, `draft_depth 0` |

`apu-deployed-d3-decode-20261207` got away with two serves only because its arm A *was* the live deck
and its restore doubled as block 4. Here the restore target is not an arm, so the restore is a fourth
serve and cannot be a measurement. Everything else about the shape is the reused one: one service
incarnation per arm per block-pair, two arm switches (A→B, B→A), the window ends on the reference and
is then handed back.

## 5. Statistic, MDE and decision rule (the reused protocols', carried over verbatim)

* Per pair (one A, one B at the same depth): `r = decode_tps_B / decode_tps_A`; **`r > 1` ⇒ our program
  is faster than the reference at equal draft depth**. Per depth: `median` of that depth's two pair
  ratios (n = 2 ⇒ their mean; the raw pair ratios and their spread are printed alongside, never hidden).
* Composite: geometric mean of the two per-depth ratios. **Never a mean of means.**
* **MDE**: per depth **7.0 %** (σ = 2.5 % per trap 21 → paired sd 3.54 %, n = 2 ⇒ SE 2.5 %), composite
  **3.5 %**, both carried over verbatim — including the caveat registered by the window that derived
  them: the composite MDE was derived for four depths and this window averages two, so the registered
  threshold is kept rather than re-derived and every window is judged on one yardstick. **A delta
  smaller than 7.0 % at a depth (or 3.5 % composite) is IND, not a win** — that is the answer to "by
  how much against the registered MDE".
* Per depth, `d = 0.07`: `r ≥ 1 + d` → **WIN** (ours faster), `r ≤ 1 − d` → **LOSS** (ours slower), else
  **IND**. Window verdict, precedence: (1) any depth LOSS → **REGRESS**; (2) else composite ≥ 1.035 →
  **SHIP** (the claim "we beat mainline at equal draft depth" holds); (3) else composite ≤ 0.965 →
  **REGRESS**; (4) else **HOLD** (the two programs decode equally, within the MDE).
* Everything the report says about *other* windows (`PRIOR_RECORDS` in `analyze.py`: the two numbers
  this window replaces, plus both programs' d0 numbers) is a registered constant printed by the script,
  per AGENTS §9b — not a figure typed into prose. So is the **cross-window proxy** (median/median of
  the two prior windows, labelled `NOT evidence, because the two sides come from different sessions`),
  which lets the report put this window's paired ratio next to the number it replaces.

## 6. Stop rules (every one of them ends in a restore)

1. **Preflight** — refuse to start unless: the ssh target's hostname is `strix-play`;
   `loom-serve-apu` and `loom-pool-guard-apu` are both `active`; `pgrep -af '[l]oom-serve --device'`
   returns **exactly one** process (one lane on the box); the live unit's `--model=` resolves to the
   **production** deck `inkling-apu-pool64.json` (so the window starts from the state it registers);
   all three deck shas (`6859f225…`, `6db07d0a…`, `890fbb84…`), both arms' `llm.loom`
   (`a0c2d09a…`, `c8ab834b…`) and both `storage.loom` (`d1b75d64…`, `5133094f…`) equal their pins;
   `serve_deck.sh`'s sha equals the §2 pin; `/v1/models` is non-empty and lists `inkling-apu-pool64`;
   each deck's declared `name`, `draft_depth` and `context_capacity` match the arms registered in
   `analyze.py`. Any mismatch stops before anything is touched.
2. **Readiness** — a serve that fails to produce `registration=ready` + a non-empty `/v1/models`
   listing that deck's model id within its `PROBE_TIMEOUT` counts as one attempt; **two** failed
   attempts abort the window and the driver restores the production deck. **A refusal of either arm is
   the answer** (task acceptance rule 4): both attempt outputs are kept verbatim
   (`deploy-arm-a-block1.json`, `deploy-arm-b.json`, `deploy-arm-a-block4.json`, `restore.json`) and the
   window stops — nothing is forced, nothing is retried beyond the registered second attempt, and
   nothing is substituted. Budgets: 900 s for arm A and the restore (the reference d3 serve answered in
   14.6 s in `apu-ref-vs-fp8kv-20261207`), 2400 s for arm B (the d3 compile budget, as in
   `apu-deployed-d3-decode-20261207` §6.2).
3. **Pool stop rule (the trap-45 guard)** — `analyze.POOL_STOP_GIB = 10.0`. The pool is read at
   preflight, after every serve and **before and after every probe**; any `cached_bytes` above 10 GiB
   ends the window and restores, and the reading is written to `results/<runid>/pool-stop.json`.
   Registered baselines: the live d0 deck reads `cached 0.049-0.076 GiB`; the d3 arm of
   `apu-deployed-d3-decode-20261207` peaked at `0.073 GiB` while `committed` rose 16.90 → 26.28 GiB —
   the same signature trap 45 recorded at 21.4 GiB, far below the stop line. **No 4×192K shape is run**
   (the task's boundary; trap 45's terminal `error.code 8` lives at that shape and stays untested).
4. **Run budget** — a probe over 3× its registered tier is recorded void; a block aborts only when both
   its depths are void.
5. **Deadline** — 150 min from start; the `atexit`/signal backstop runs `restore_production()` so the
   box is never left on a d3 deck (trap 29: a run that can leave production down is not a run).
6. **No tuning** — deck values, depths and thresholds are never edited to improve a number; every serve
   backs both unit files up with sha sidecars (done by `serve_deck.sh` itself) and every verify re-reads
   the on-disk shas.
7. **Lease** — no lease on `:8402`, so `ss -tn state established '( sport = :8402 )'` is captured before,
   at every block boundary and after; `serve_deck.sh`'s `flock` is taken by all four serves.

### 6.5 Restore verification (task step 4)

After block 4 the production d0 deck is restored through `serve_deck.sh` and verified with the same
`verify()` the three arm serves go through: the production deck sha (`890fbb84…`) and its declared
`draft_depth == 0`, the package `llm.loom` sha (`c8ab834b…`) and `storage.loom` sha, `/v1/models`
non-empty and listing `inkling-apu-pool64`, `registration=ready` with 0 compile errors and
`context_length 196608`, a real completion containing **391**, both units `active`, and the dmesg
GPU-event count. `analyze.restore_pool_gate` computes the pool-return check:
`post_restore.cached ≤ pre_window.cached + 0.25 GiB`. Why the reused window's second argument is not
passed here (registered, not hidden): that window's restore target *was* its arm A, so it compared the
restored reading against `max(preflight, arm-A block 1)`; here the restore target is not an arm and the
preflight reading is the one that describes that exact deck, so the ceiling is `pre + tol`.
`verify-live.json` carries the readings and the verdict; `restore.json` carries the serve output.

## 7. Artifacts and provenance

`window.py` (driver, run from the repo host over ssh), `analyze.py` (the registered statistic),
`results/<runid>/` (`runs.jsonl`, `preflight.json`, `window.json`, `deploy-arm-a-block1.json`,
`deploy-arm-b.json`, `deploy-arm-a-block4.json`, `restore.json`, `verify-live.json`,
`block-{1,2,3,4}-{A,B}.json`, `ss-{before,after,block-*}.{json,txt}`,
`metrics-*.txt` for every probe/deploy/preflight/restore, `analysis.txt`, `window-<attempt>.log`),
`REPORT.md`. `window.json.protocol_commit` is `git rev-parse HEAD` at run start — the commit that
contains this file, `analyze.py` and `window.py`, both `--selftest` suites passing on it.

## 8. Out of scope

No prefill probes (answered in `apu-ref-vs-fp8kv-20261207`, and unchanged by this window), no other deck
field change and no new deck render, no change to either program or to either package, no 4×192K shape,
no numerics sampling beyond the `391` completion the restore requires (the arm-B correctness surface is
the L1/L2/L3 chain in `../apu-rebase-l2-20261207/`; the arms differ in program, not in weights), no
per-kernel timing (`--device_profiling_mode` changes what is measured), no concurrency (every probe is
single-row), no casper. If an arm refuses to serve, the window reports which arm and why from the kept
serve output rather than substituting anything.
