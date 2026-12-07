# PROTOCOL — apu-rebase-batch-20261206 (pre-registered, strix-play batched window)

Pre-registered **before the box was touched**: this file and `analyze.py` are committed (see
`## Provenance` at the bottom for the commit hashes) and no measurement in this window uses a
threshold, a depth or a pairing that is not written here. Per `lean-kernel/AGENTS.md` trap 20 the
decision is computed by `analyze.py`, never by hand, and the report pastes that script's output.

## 1. Question

Does `llm.rebase-fp8.honest.loom` (the rebased honest program, arm B) run faster, at the same
shape, than the program deployed on strix-play (arm A)? Nothing about correctness is in scope —
arm B's correctness surface is the arena-geometry gate (PASS, registered pair
`apu-rebase-fp8-assume-honest`) and the L1 chain gate (ACCEPT, bit-identical to the unpatched
rebase), both recorded in `../apu-rebase-20261206/`. The only unmeasured effect is on-card:
`g_ink_attention_flash2_ts2` went from 9 to 46 spill rows and its limiting resource moved
VGPR → LDS at unchanged 31 % occupancy. That is visible only on the card, which is why this
window exists.

## 2. Arms, host, hold discipline

| | |
|---|---|
| host | strix-play (192.168.6.143), gfx1151, one GPU, one `loom-serve` at a time |
| arm A (production, restore target) | `deploy/inkling-apu-pool64.json` → `/home/austinsr/models/Inkling-attnv2-pool64/model.json`, `program/llm.loom` sha256 `854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360`; deck rows 4, context 196,608, `prefix_cache_capacity` 16, `draft_depth` 0, served `--memory_bytes=64gib` |
| arm B (candidate) | `/home/user/projects/loom-optimized/tools/c2/apu-rebase-20261206/out/llm.rebase-fp8.honest.loom` sha256 `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3`. The patch produced **no** `storage.rebase-fp8.honest.loom`; `out/storage.rebase-fp8.loom` is `5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f`, byte-identical to the deployed `program/storage.loom` (verified on the card), so arm B changes `llm.loom` **only** — one variable |
| arm B package | `/home/austinsr/models/Inkling-attnv2-pool64-rebasehonest` = `cp -a` of the arm-A package with `program/llm.loom` swapped (the staging route used by `apu-f16-arena-20261206/window.py::phase_stage_candidate`); every other file verified byte-identical to arm A, and `program/llm.loom` verified sha256 `c8ab834b…` **on the box** before the unit is touched |
| arm B deck | `/home/austinsr/loom-decks/inkling-apu-pool64-rebasehonest.json` = the arm-A deck with `model.path` → the arm-B package and `name` left `inkling-apu-pool64` (so the served model id is identical across arms and no probe has to special-case it); no capacity field is changed |
| swap route | `/home/austinsr/apu-scaling-20261203/serve_deck.sh` (the sanctioned path: unit backup with sha sidecar → render → restart → `registration=ready` → compile-error check → real completion → revert-on-failure). Used for both the arm-B deploy and the arm-A restore |
| hold | preflight refuses to start unless the only `loom-serve` on the box is the arm-A one (`pgrep -f '[l]oom-serve --device'`, one pid) and both `loom-serve-apu` + `loom-pool-guard-apu` are `active`. Anything else holding the GPU ⇒ stop and report, do not measure |
| readiness | a **non-empty `/v1/models` data list**, never HTTP 200 (`apu-test-tiers-20261206/NOTES.md` defect 1: the list is empty for ~6 s after the journal says ready) |

## 3. Depths and request shapes (arm-matched to `apu-official-bench-20261206/records/apu-matched-20261206.json`)

`FILLER = "The quick brown fox jumps over the lazy dog. "` (45 B), `temperature 1.0` for every
request (the export's protocol). A prefill probe's content is `"[<nonce>] " + FILLER*N +
"\n\nReply with OK."` with a fresh nonce per trial, so the prompt's first token differs between
trials and `usage.prompt_tokens_details.cached_tokens` must be 0; `/v1/pools/trim` is called
before the probe. A decode probe is the 8-vs-256 delta after two warm-ups (the
`deep_decode.py` method): two `max_tokens 1` warm-ups establish the cached prefix, then the pair
(`max_tokens 8`, `max_tokens 256`) is timed and `decode_tps = (ct256 − ct8) / (wall256 − wall8)`.

| id | depth | FILLER×N | expected `prompt_tokens` | request | cache policy | tier wall | abort timeout |
|---|---|---|---|---|---|---|---|
| `P12` | prefill 12K | 1,002 | 12,023 | `max_tokens 1` | cold: fresh nonce, pool trim, `cached_tokens` must be 0 | 9.8 s | 30 s |
| `P78` | prefill 78K | 6,502 | 78,020 | `max_tokens 1` | cold: as above | 63.3 s | 195 s |
| `D32` | decode at 32K | 3,202 | 38,426 | 2× warm(`max_tokens 1`) + `max_tokens 8` + `max_tokens 256` | warm: same content as the arm's first block, measured pair must report `cached ≥ 0.95 × prompt_tokens` | 30 s (22.6 prefill + 7.4 pair) | 90 s |
| `D132` | decode at 132K | 11,002 | 132,026 | as D32 | warm, same rule | 114 s (98-106 prefill + 7.8 pair) | 345 s |

Expected token counts come from the arm-A record itself (trap 44: a label is not evidence of its
shape, so the depth is defined by the byte count of the prompt and the API-reported count is
checked, not assumed). **A run whose reported `prompt_tokens` is more than 1 % from the expected
count is `void`**, and a void run aborts the window (restore + re-pre-register); it is never
quietly kept. Tier walls and the 3× abort timeouts are the measured tiers from
`apu-test-tiers-20261206/NOTES.md` scaled per task brief.

Both decode depths use the *same* content in both of an arm's blocks, so the second block reads a
prefix the first block already established — symmetric between the arms, and the prefill depths
are forced cold by the nonce so nothing in the protocol depends on a cache hit for a verdict.

## 4. Design (blocks, order, pairing)

The protocol asks for `A B B A` per depth. On this box an arm change is a service restart, so the
counterbalancing is applied at the **block** level, which keeps the same ABBA order while costing
two arm switches instead of sixteen:

```
block 1 = A (arm A is already the live service — measured with no restart)
block 2 = B   (deploy arm B)
block 3 = B   (arm B still live, no restart)
block 4 = A   (restore arm A, then measure)
```

Every block runs the four depths in the fixed order `P12, P78, D32, D132`, so depth position is
identical in every block and cannot interact with the arm. Each block produces one record per
depth, so each arm gets 2 measurements per depth and the pairs are **(block 1, block 2)** and
**(block 4, block 3)** — adjacent in the execution order, one per arm, as trap 20 requires. No
arm's two measurements of a depth are adjacent, so within-session drift cannot inflate one arm's
number at a depth; and an arm is never measured at a depth twice in a row.

## 5. Statistic and MDE

* Per pair (one A, one B at the same depth): `r = metric_B / metric_A`, where metric is
  `prefill_tps` for P12/P78 and `decode_tps` for D32/D132 (higher is better in both cases).
* Per depth: `median` of the two pair ratios (with n = 2 this is their mean — `analyze.py` says so
  in the row rather than hiding it).
* Composite: geometric mean of the four per-depth ratios.
* **Never a mean of means**: the per-depth figure is the median over that depth's pairs, and the
  composite is the geometric mean over depths, both computed by `analyze.py` from the raw run
  records, which are committed as `results/runs.jsonl`.

MDE, derived not asserted. Single-measurement repeatability on this box is **σ = 2.5 %** (trap 21;
the same-arm repeat pair in the reference record — 57.44 s and 57.55 s at 78,020 tokens — is
0.19 %, but the conservative documented figure is used). A paired difference therefore has
sd σ√2 = 3.54 %, and with n = 2 pairs per depth the standard error is 2.5 %, so
**MDE(α = 0.05 two-sided, power 0.8) = 2.8 × 2.5 % = 7.0 % per depth**. Across the four depths
(4 pairs) the composite SE is 1.25 % ⇒ **MDE 3.5 % composite**. Effects smaller than these are
reported as indeterminate, not as "no difference".

## 6. Decision rule (thresholds fixed here, implemented in `analyze.py`)

Per depth, with `r` the per-depth ratio and `d = 0.07`:

| condition | verdict |
|---|---|
| `r ≥ 1 + d` | `WIN` (B faster at that depth) |
| `r ≤ 1 − d` | `LOSS` (B slower at that depth) |
| otherwise | `IND` (indeterminate at n = 2 — not "equal") |

Window verdict, in this precedence order:

| # | condition | verdict |
|---|---|---|
| 1 | any depth `LOSS` | `REGRESS` (the depths are named; a win elsewhere does not buy back a loss — the deployed program is the incumbent) |
| 2 | else composite `≥ 1.035` | `SHIP` (arm B becomes the new candidate for the deploy lane) |
| 3 | else composite `≤ 0.965` | `REGRESS` |
| 4 | else | `HOLD` (inside the ±3.5 % composite floor; the window neither ships nor rejects) |

**ts2 attribution rule** (the reason the window exists, stated as a rule so the answer is
mechanical): the `flash2_*` family — including `g_ink_attention_flash2_ts2` — is behind
`scf.if %gemm` with `%gemm = t >= 64`, i.e. it runs on the **prefill** path only; a cached-prefix
decode probe does not execute it. So: if `min(r_P12, r_P78) ≤ 0.93` **and**
`min(r_D32, r_D132) > 0.93`, `analyze.py` prints
`ts2_signal = "prefill-only regression — consistent with the 9→46 spill rows"`; if the prefill
depths are not a loss it prints `ts2_signal = "no prefill regression visible"`. Anything else is
`"mixed; not attributable to ts2 from wall time alone"`. Wall time cannot name a kernel; this rule
only states when the pattern matches the one known codegen defect.

## 7. Stop rules (all of them end in a restore)

1. **Readiness**: an arm-B deploy that fails to produce a non-empty `/v1/models` with
   `registration=ready` within `PROBE_TIMEOUT=900 s` counts as one failure; **two** failed
   attempts abort the window and restore arm A.
2. **Run timeout**: any probe exceeding 3× its tier (table §3) aborts the window, restores arm A,
   and the abort is the result — the remaining blocks are not "finished off".
3. **Deadline**: the driver kills itself at 150 min from start (the f16 window shipped a 180 min
   wall; this window's work is ~35 min) and the exit trap restores arm A.
4. **Any** exception, `SIGINT` or `SIGTERM` after the units are first touched runs the restore and
   the verification battery. `results/restore.json` + `results/verify-live.json` are the proof.
5. Deck values and thresholds are never edited to improve a number: the arm-B deck differs from
   the arm-A deck in exactly two fields (`name` path + `model.path`), asserted by the driver.

## 8. Artifacts

`window.py` (driver, staged to `$HOME/apu-rebase-batch-20261206/` on strix-play and run once,
under `setsid` with a log), `analyze.py`, `results/runs.jsonl` (every raw run),
`results/stage.json`, `results/deploy-arm-b.json`, `results/restore.json`,
`results/verify-live.json`, `REPORT.md`. All committed in this directory.

## 9. Out of scope

No per-kernel/per-dispatch timing this window (`--device_profiling_mode` +
`--print_device_statistics` are a hard runtime error together, and profiling changes what is
measured), no correctness/numerics sampling beyond the 391 probe, no concurrency (the rows-4 deck
is untouched but every probe is single-row, because a parallel arm inherits the unattributed
251 s outlier filed in `apu-test-tiers-20261206/NOTES.md`), no deck change, no casper.

## 10. Amendment 1 (2026-12-07, before any arm was measured): the registered FILLER counts were wrong

The first run of `window.py` aborted at `P12` with `TimeoutError` after 30.1 s and restored arm A
(`results/window-abort.json`, `results/restore.json`). Cause, measured — not a service fault and
not arm B: the registered repeat counts (§3 as first written) came from a wrong chars-per-token
assumption, so the prompts did not have the registered token counts.

| evidence | value |
|---|---|
| `FILLER×6,000` + the same suffix, sent to arm A at 23:40Z, `usage.prompt_tokens` | **72,024** (twice: 72,024 and 72,024) |
| that request's wall | 53.39 s → **1,349 tok/s**, i.e. exactly the arm-A prefill rate the reference record reports (1,307 / 1,355 at 78,020 tokens) — the request was fine, its *depth* was wrong |
| a 29-token probe at the same moment | 1.81 s / 1.94 s (matches the 1.5 s tier — the service was healthy) |
| true tokenizer ratio for this FILLER | 270,049 B / 72,024 tok = **3.75 B/token**, i.e. **12 tokens per FILLER repeat**, not the 22.46 B/token the first version of §3 assumed |

Recomputing the repeat counts as `tokens / 12` reproduces all four registered depths and agrees
with the committed tooling to within a token: `FILLER×11,002` ↔ 132,024 vs the 132,026 the
reference record reports for `deep_decode.py` (`filler×11,000`), and `FILLER×6,502` ↔ 78,024 vs
the record's 78,020. So the **depths are unchanged** (12,023 / 78,020 / 38,426 / 132,026 tokens,
the numbers the reference record measures); only the byte counts that realize them are corrected,
plus the D132 tier (98-106 s, from 132,026 tok at 1,307-1,349 tok/s).

The aborted attempt produced **no measurement**: the probe raised before `results/runs.jsonl`
existed, and no arm-B file was touched (`results/` holds only preflight/restore/verify/abort). The
`30 s` timeout that fired is itself derived from the same §3 table and stays as written.

Related defect worth recording (not fixed here): `tools/c2/apu-official-bench-20261206/cold_prefill.py`
issues `base×6,000` and its record reports 78,020/84,020-token trials, while
`apu-test-tiers-20261206/NOTES.md` prints "12,023 tok prompt" for the same 6,000-repeat shape.
The two documents cannot both describe that script; the measured 72,024 says the tiers table is the
one that is wrong for that script.

## 11. Amendment 2 (2026-12-07, after attempt 2): the budget rule is a data gate, not a kill switch

Attempt 2 (`results/20261206T2348Z` style dir `attempt-2-inline`, now in the repo) measured arm A
block 1 and then died on `A/D132 probe wall 365.2s exceeds the 3x tier budget 345s`. The three
usable arm-A numbers it produced — P12 1,600.7 tps (12,053 tok, 7.53 s), P78 1,327.9 tps (78,053
tok, 58.78 s), D32 29.68 tps (38,450 tok, cached 36,864, pair 5.98 s) — were **lost**, because the
budget check raised before the record was written. Attempt 1 (amendment 1) had died the same way.

Two changes to `window.py`, no change to any measured rule:

1. **Record first, enforce second.** Every probe writes its record to `runs.jsonl` before the
   protocol checks are applied, and a failed check sets `void_reason` on the record instead of
   raising. A block aborts only if *all four* depths come back void (nothing measured at all), and
   a request failure (HTTP error, unparseable body, socket timeout) is recorded as a void leg with
   the error text. The registered budgets, the `cached_tokens == 0` rule for prefill, the
   `cached >= 0.95 x prompt_tokens` rule for decode and the token-count tolerance are unchanged —
   only their enforcement changed from "kill the window" to "void the datapoint".
   `analyze.py` refuses records with a `void_reason`, so nothing void can enter a mean.
2. **Per-attempt result directories** (`results/<UTC stamp>/` plus a `LATEST` symlink), so a later
   attempt can never overwrite an earlier attempt's preflight/restore/verify records.

Recorded as a pre-existing finding, not fixed here: on this box the 132K single-row probe wall has
now been observed at 106 s (tiers note), 289 s (tiers note, 261K two-row) and 365 s (attempt 2),
while the 12K/78K/38K probes land within ~25% of their tiers. The registered D132 budget is the
one the protocol keeps; a void there is a reportable property of the box, not of either arm.

## 12. Attempt 3 outcome and the deck-builder fix (2026-12-07)

Attempt 3 (`results/20261207T000507Z`) measured **arm A block 1 completely and without voids** —
P12 1,551.2 tps (12,053 tok, 7.77 s), P78 1,308.1 (78,053, 59.67 s), D32 28.7 (38,450, cached
36,864, 34.62 s), D132 20.69 (132,050, 102.65 s) — and then aborted in `stage_candidate`: the
arm-B deck check compared the deck against itself *after* editing `notes`, so it could only fail.
The reference implementation is now `build_arm_deck()` (pure, and the arm-B deck it produces for
the real production deck is verified off-box: name and every capacity field identical, only
`model.path` and the notes stamp differ). `window.py --selftest` runs off-box checks for the deck
builder, the depth arithmetic of §3 as corrected by amendment 1, and the record writers; all pass.
Attempt 3's records are kept on the box and in the repo; the window was re-run as attempt 4 with
no change to any measured rule.

## 13. Result

See `REPORT.md` in this directory: the window is **void** — arm A measured (three blocks), arm B
unsevable as staged (`error.code 3`, head weight-policy mismatch), arm A restored and verified.

## 14. Amendment 3 (2026-12-07, unblocking): arm B's package is the Swift package, not arm A's

Attempt 4 was void for one reason and it was not a service failure: the staged arm-B package carried
**arm A's weights with arm B's program**. `out/llm.rebase-fp8.honest.loom` declares the q8 head
(17 occurrences of the extent 492,106,752, zero of 259,275,168) while the arm-A package and every
other package on the box carry the p40 policy (259,275,168), so registration refused it
(`error.code 3`) and the pool guard restart-looped until the revert. §2's "arm B package = `cp -a`
of the arm-A package with `llm.loom` swapped" was the wrong recipe for **this** candidate: that
staging rule was inherited from `apu-f16-arena-20261206`, whose candidate *was* an arm-A-family
program. The candidate's own family is the Swift package — `ref/ref.llm.loom`
(`a0c2d09a893c3bb5…`, `ref/SOURCES.sha256`) is byte-identical to
`/home/austinsr/models/Inkling-2-Mini-Swift-loom/program/llm.loom`, and the candidate declares the
same 791 parameters at the same byte sizes as that package (`d1_mismatch: 0`).

Three changes; **no measured rule, depth, tier, budget or arm-A artefact changes**:

1. **`preflight.py`** (this directory) — the pre-deploy compatibility check that did not exist, and
   whose absence cost four ~20-minute deploy-and-revert cycles. It parses the candidate program's
   `command.parameter` extents and the package's declared weight policy (`weights.loom`,
   `head_weights.loom`, the package's own program table, the checkpoint headers via `model.json`)
   and refuses with a one-line reason **before** the service is touched. Its two registered
   controls — arm A's package + this candidate → REFUSE with the service's exact sentence, and the
   Swift package + this candidate → PASS — are pasted in `CONTROLS.md`, together with an 11-case
   hermetic `--selftest`. `window.py` now runs it as a hard gate in `stage_candidate()`.
2. **Arm B's package** (supersedes the §2 row) —
   `/home/austinsr/apu-rebase-batch-20261206/armb-swift`: a hardlink copy of the Swift package
   (`model.json`, `llm_config.json`, `tokenizer.json`, `weights.loom`, `head_weights.loom`,
   `weights/*.gguf`, `program/{control,prepare,service,vision_*}.loom`) with the program pair
   replaced by the candidate's `program/llm.loom` (`c8ab834b…`) and `program/storage.loom`
   (`5133094f…`) — the pair the rebase lane produced and the arena gate passed with. The per-file
   sha256 inventory recorded before deploying is `results/<attempt>/package-preflight.json`.
   `window.py`'s paths are now env-overridable (`WINDOW_CAND_PKG`, `WINDOW_CAND_SOURCE`,
   `WINDOW_CAND_DECK`, `WINDOW_CAND_LLM`, `WINDOW_CAND_STORAGE`, `WINDOW_PROD_*`,
   `WINDOW_PREFLIGHT_PY`) so an amendment of this kind does not require editing the driver, and
   `stage.sh` ships `preflight.py` and `storage.rebase-fp8.loom` alongside `window.py`.
3. **Arm B's deck** — same file path as §2 registered
   (`/home/austinsr/loom-decks/inkling-apu-pool64-rebasehonest.json`), still derived from the arm-A
   deck with only `model.path` (→ the scratch package) and the notes stamp differing, `name` still
   `inkling-apu-pool64`. No capacity field touched.

The protocol's measurement side is untouched: the four depths of §3 (as corrected by amendment 1),
the record-before-enforce rule of amendment 2, the A B B A block order, the single-serve invariant,
the swap route and `analyze.py`'s acceptance rules are exactly as registered. What changes is only
*which package arm B is deployed from* and *that the pairing is proven before the deploy*.
