# NemoChonk low-hanging package — recommendation + ready deck (2026-12-19)

`tools/c2/nemochonk-lowhanging-20261219/` — consolidation of the NemoChonk artifacts listed under `consolidates` in `records/recommendation.json`. No card window was run by this package: nothing served, stopped or restarted, no strix or casper change, `model.json` untouched, no existing campaign edited, nothing committed. Every figure below is read from an artifact named beside it.

**Deliverables:** `decks/nemochonk-p64-d7.json` (sha256 `52e65461…`, byte-identical to the deck the measured p64-d7 arm served) · `decks/README.md` (exact serve/restore command, not executed) · `records/recommendation.json` (ranked levers, evidence paths, deck sha) · `records/deck-check.txt` (sha, `cmp`, `check-decks.py`) · `verify.py` → `records/verify.txt` (137/137 checks re-derive every figure below from the cited artifact; exit 0).

## 1. Verdict — ranked, and what each is worth

| # | lever | class | status | worth |
|---|---|---|---|---|
| 1 | **serve `chat-1m` with `prefix_cache_capacity 64`** | deck config | **CONFIRMED** at the table, session gain **extrapolated** | **−1,774 s = −43.7 %** of model time (−43.6 % of the 4,069 s wall; 68 → ~38 min) |
| 2 | **cap thinking level** (`xhigh`→`max` today; use `high`/`low`) | agent loop | inferred from the fit, unmeasured at lower effort | **−1,054 s ≈ −26 %** of wall at a 50 % output cut |
| 3 | **keep `draft_depth 7`** (do not set 0) | deck config | **CONFIRMED** as a screening result | +49.33 % decode on short completions |
| 4 | `max_tokens` 65,536 → 32,768 / compaction tuning | deck + client | **no measured gain**; rationale (H2) falsified | 0 s here; hygiene only |
| 5 | kernel work on the hot chain | kernel | hardware-bound, or needs a card window + KL gate | no candidate quantified |

Only #1 and #3 are ship-ready on evidence. #2 is the largest remaining lever but carries an unmeasured quality cost. #5 is not "low-hanging" in this package's sense — §4.

## 2. Confirmed — measured, with the artifact

**(a1) `prefix_cache_capacity 16` was the binding constraint (H1).** Identical prompts on four arms (`analysis.txt`: `Lever verdicts` + per-arm sections; per-request telemetry `run-<deck>/prefix.json` `requests[].telemetry`, arm aggregate `analysis.json` `decks[].prefix.telemetry`):

| arm | telemetry after the run | chain#1 re-send | chain#2 re-send |
|---|---|---|---|
| p16-d7 (`9b1f144a…`) | `prefix_cache {capacity:16, endpoints:16}` | cached **0** of expected 4,096 → **evicted** | **4,096 of 12,288** → **shallow** |
| p16-d0 (`f6e66031…`) | `{capacity:16, endpoints:16}` | 0 → **evicted** | 4,096 of 12,288 → **shallow** |
| p64-d7 (`52e65461…`) | `{capacity:64, endpoints:21}` | 4,096 → **retained** | **12,288 → retained (full depth)** |
| p64-d0 (`6a06087b…`) | `{capacity:64, endpoints:22}` | 4,096 → **retained** | **12,288 → retained** |

Cap 16 filled its table exactly (16/16) and evicted the re-sent records; cap 64 stayed under half full (21–22/64) and answered every re-send at its recorded depth. The chain curve itself is identical on all four arms (11/11 expected matches, mean cached ratio 0.6667): capacity acts through eviction, not through the curve.

**(a2) `draft_depth` 7 vs 0, screening A/B** (`analysis.txt`, same block; `max_tokens` 64, temp 0, distinct ~3,189-token prompts, n=2 measured requests per arm): p16 pair **56.737 vs 37.995** decode tok/s (**+49.33 %**), p64 pair **55.084 vs 39.197** (+40.5 %); wall rate 26.957 vs 21.934 tok/s (+23 %, TTFT-dominated at 64 tokens). Depth 7 pays on gfx1151 — the opposite of Inkling casper, where the SDK's rows>1 draft gate makes depth pure cost at rows=4 (`lean-kernel/AGENTS.md` trap 45, W17-A/W17-B). Scoped to this package and host.

**(a3) Agent-session time decomposition** (`nemochonk-agent-slow-20261219/records/session-analysis.json`): wall **4,069.0 s**, model **4,060.45 s**, tools 7.3 s, wall−model **8.5 s (0.21 %)**. Fit `duration_s = 0.523642 ms × uncached_input + 22.929 ms × output`, R² 0.9927, residual RMS 5.7 s → prefill **1,910 tok/s** (1,984 s, 48.9 %), decode **43.6 tok/s** (2,107 s, 51.9 %). Four near-pure-prefill turns read 1,780/1,816/1,838/1,839 tok/s, bracketing the fitted rate.

**(a4) The latch and what it cost** (same record): `cacheRead` sits at **151,552 = 37 × 4,096** from turn 13 and holds for all 52 later turns while the prompt grows to 269,138. Post-plateau: 3,608,479 uncached tokens, 117,072 genuinely new ⇒ **3,491,407 re-prefilled = 1,828 s = 45.0 %** of model time. Unbounded replay of the same prompt sequence needs **402,234** prefill tokens (−89 %) ⇒ **−1,774 s = 43.7 %** of model time (43.6 % of the 4,069 s wall). The 43.7 % sits below 45.0 % because capture is chunk-granular: each turn still re-prefills its new tokens plus up to 4,095 tail tokens.

**(a5) Output volume is the other half** (same record): 91,896 output tokens × 22.929 ms = **2,107 s = 51.9 %** of model time; one output token costs as much wall as **43.8 input tokens**; thinking 219,710 chars vs visible text 5,581 chars (2.45 chars/token).

**(a6) Provider sampling is temperature 1.0** (`~/.pi/agent/models.json`, provider `strix-nemochonk`: `temperature 1.0 / top_p 1.0 / top_k 0`, the card's own recommendation). The 68-minute session decoded **fully sampled**, while every card-window decode number here is **greedy temp 0**: dividing 43.6 by 60.5/55.7 is a different-regime comparison, not a gap.

**(a7) Restore verified.** The five `restore.txt` the tree retains (four arms + the failed p64-d0 attempt) each read `units: active active` / `probe_verdict: ok 391` (`results-20261219/run-*/restore.txt`); pins `llm 7f5aefe6…`, `storage 8d386b65…`, `deck 6db07d0a…` matched at preflight 04:42:59Z and per the window REPORT again at 05:01:52Z. Ten windows ran; earlier ones were replaced by re-runs (`PLAN.md` §6), so five survive. Not re-verified here — reading a record is not a service check.

## 3. Inferred / unmeasured — do not quote these as measurements

- **H2 is falsified as pre-registered** (capture/epoch rule ⇒ NO_EFFECT): cap 64 extended past 16 records and retained every re-send. The narrower *silent-pin-refusal* variant is not reproduced either (cap-16 arms reached 16/16 endpoints). **Residual unknown:** the session fits a **capacity-11** replay exactly (64/64 turns) while capacity 16 predicts a turn-17 extension to 159,744 that never happened (record `plateau_predicted` 196,608). Why 11 of 16 records were usable in a 269 K conversation is unexplained at the 70,019-token scale the window measured. The 44 % does not depend on the number 11 — only on "the table stopped extending", which both the replay and the window support.
- **The 44 % is a replay extrapolation, not an end-to-end A/B.** The window measured retention at ≤70 K tokens; the session plateaued at 151,552.
- **The thinking-cut estimate** is a coefficient from the fit; no run at `high` exists, and `reasoning_effort` is not in the session JSONL at all — only pi's `thinking_level: xhigh`.
- **MTP acceptance is unmeasured anywhere** in this tree; the evidence is indirect (3.50/3.56/2.29 tokens per head pass at depth 7 of max 8, plus the +49 % screening A/B).
- **Kernel candidates** (kernel-review §4): C1 wide-residual f16 streams (ceiling ≈3.6 % of prefill), C2 MXFP4 decode at 29 % of prefill and 22 % below the Q8_0 rate, C3/C4 DSA, C5 decode-MoE granularity, C6 LDS occupancy. Each needs a card window **and** a golden+KL gate, and **no L1 fixture exists for any `nc_*` kernel**, so each starts by paying for one.
- **`max_tokens` / compaction**: reservation is `input + max_tokens − 1 + draft_depth − 1` ≈ 65,541 positions per turn, largest observed output 19,324; pi's `reserveTokens 73,728` puts compaction at 974,848 tokens and the run peaked at 269,138, so it never fired. 16,384 is **not** safe; 32,768 is. Cutting it buys nothing measured — its purpose was H2 headroom, and H2 is falsified.

## 4. Hardware-bound — measured rates, not opinions

| item | measured | share of 32 K prefill |
|---|---|---|
| Q8_0 GEMM chain (qkvg + relu2 + shdn_latup) | **40.4–41.0 TFLOP/s, 167.8–170.3 GB/s** across three unrelated shapes | 35.5 % |
| MXFP4 MoE prefill pair (up/dn) | 31.0 / 32.6 TFLOP/s (31.8 weighted), 102.9 / 108.4 GB/s | 29.0 % |
| `nc_hc_write_read_norm_f16_pad128_u16` (wide residual) | **207.0 GB/s** | 3.5 % |
| prefill host/launch overhead | 99.9 % device-busy; command records ≤0.37 % | — |

A shape-independent rate is a machine rate, not a tiling defect. Anchors: 256 GB/s theoretical, ~240 peak / 165–197 effective. **Retraction carried forward:** the profile-analysis line "41.0 TFLOP/s = 94 % of the 43.8 TFLOP/s i8-WMMA peak" does not hold — all 1,322 `vector.mma` sites in the 17 sources are `vector<16xf16>` (zero integer mma) and `v_wmma_i32_16x16x16_iu8` does not assemble on gfx1151 in the f16 operand form. The ceiling is a **byte** ceiling. Also mind the two regimes of "32 K prefill ≈2.6 k tok/s": **2,597 tok/s** is the device prefill phase (385.1 µs/token); the same capture's client-side `prefill_tok_s` is **1,856** because it includes a 7.19 s cold activation.

## 5. The deck — contents, validation, serve and restore

`decks/nemochonk-p64-d7.json`, sha256 **`52e6546117117374b6fa1eb98c16696bbdb0ec6f8813f7a9f73dc57d594dea82`**, **byte-identical** (`cmp`) to `nemochonk-prefix-test-20261219/decks/nemochonk-p64-d7.json` and to the sha the measured arm recorded in `run-nemochonk-p64-d7/meta.json` (`status: ok`, `ready_seconds: 2`). Fields: `kind text`, `rows 4`, `max_sessions 4`, `context_capacity 1048576`, `prefill_capacity 4096`, `max_tokens 65536`, `draft_depth 7`, `continuation_epochs 1`, `checkpoint_capacity 16`, **`prefix_cache_capacity 64`**, `admission_overtakes 0`. Against the kit's baseline arm only `prefix_cache_capacity` (16→64), the deck name and the notes differ; against the card's own `chat-1m` block the diff is exactly that plus `max_sessions`/`admission_overtakes`, which the card preset does not carry (kit convention, held constant across all four measured arms — the deck's `options.notes` says so).

Validation (`records/deck-check.txt`):

```
# check-decks: .../nemochonk-lowhanging-20261219/decks
# card: .../nemochonk-prefix-test-20261219/ref/card-preset-20261219.json (f1b8e760a6b0…)
OK    nemochonk-p64-d7.json
# 1 deck(s), 0 error(s), 0 warning(s)
```

Serve (reference — not executed; full text in `decks/README.md`). The supported path is the kit driver, which snapshots pins, stops Inkling, serves, measures and restores on any exit: `ssh austinsr@192.168.6.143 '/home/austinsr/nemochonk-prefix-test-20261219/window.sh --deck nemochonk-p64-d7 --yes'`. Underneath it runs, from `/home/austinsr/loom03` (the cwd matters): `LD_LIBRARY_PATH=…/loom03/lib setsid nohup …/loom03/bin/loom-serve --device='amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295' --model=…/decks/nemochonk-p64-d7.json --pool_backing=elastic --listen=127.0.0.1:8402`.

Two traps. (i) The ready gate must require a **non-empty** `/v1/models` `data` array — the server answers `data:[]` with HTTP 200 while registering, which cost one full no-data run; and a bad deck **exits 1 silently**, so read `serve.log`. (ii) **The served model id becomes the deck name** — `nemochonk-p64-d7`, not the card id — so `pi` needs a provider model entry with that id and `/logz/stream` needs `X-Loom-Model: nemochonk-p64-d7`.

Restore is the kit's `EXIT INT TERM` trap. The only accepted restored state: NemoChonk pid gone and nothing else signalled (one `loom-serve` per device), both APU units `active`, `/v1/models` lists `inkling-apu-pool64-d3-rebased`, the 17×23 probe returns `391`, and the three pins still match.

## 6. pi provider settings — the rest of the wall time, no infrastructure change

- **Thinking level is the lever.** `~/.pi/agent/settings.json` sets `defaultThinkingLevel: xhigh`; `models.json` maps `xhigh→max`, `high→high`, `low→low`, `off→none`. The served model advertises exactly `["none","low","high","max"]` with default `high`, so nothing is lost by lowering the default: use `high` normally, `low` for mechanical turns (port/edit/grep loops), `max` only for the analysis turn. Cost of not doing it: **2,107 s of 4,060 s** went to output.
- **Temperature**: the provider samples 1.0/1.0/0, the card's recommendation, and that is why the session's implied 43.6 tok/s cannot be compared with the windows' greedy 60.5/55.7. If a comparison is wanted, run temp 0 as an explicit A/B — a silent provider edit changes model behaviour and the numbers together.
- **max_tokens**: pi `maxTokens 65536` equals the deck's `max_tokens`; each request reserves prompt+65,535+(draft_depth−1) positions. 32,768 is the safe cut (largest output 19,324), 16,384 is not. No measured gain.
- **Compaction**: `reserveTokens 73,728` ⇒ trigger at 974,848 tokens; the run peaked at 269,138, so it never fired (a compaction *would* un-latch the prefix table — irrelevant once capacity is 64).
- **Why the prefix fix is ~44 %**: the table latched at turn 13, so every later request re-prefilled its whole prompt past 151,552 tokens — 3,491,407 of 3,608,479 post-plateau prefill tokens were recomputation (45.0 % of model time) — and an unbounded table removes 89 % of all prefill tokens (−1,774 s, 43.7 % of model time). The two levers address disjoint halves of the fit (prefill 1,984 s, decode 2,107 s); they could be stacked, but no run measures the stack.

## 7. Limits

One session, one conversation, one host (strix-play 192.168.6.143), one package revision (`f4be381f`). The decomposition is a 2-parameter fit on 64 points, not device counters. The window measured a 70 K-token chain, four arms, n=2 draft requests each, and one arm failed once on a transient `libamdf ERRNO 0xB` (recovered with a 30 s settle). Kernel rates are derived from launch shapes, and the capture dropped 7.3–25.9 % of records, so its sums are lower bounds.

## Friction

Unclear directions: "low-hanging" was not bounded, so I took it as "already measured, ship-ready config" and ranked kernel candidates out of scope instead of inventing a step count. The brief's "H2 superseded" needed care: only the pre-registered form was falsified, while the arithmetic residual (11 of 16 records) was never explained — I report both rather than letting "superseded" cover the gap. The brief also asked for the deck to be produced "by copying the validated kit deck" while preserving "all other chat-1m fields"; that conflicts with adding a recommendation note to `options.notes`, so I copied verbatim — the sha stays equal to the measured arm — and put the recommendation in `decks/README.md`.
Surprising defaults: serving a deck renames the served model to the deck's `name`, so a pi provider pinned to the card id silently loses the model — the same deck that improves the run breaks the client config; found by diffing two `models.json` snapshots, not by reading a doc.
Missing tooling: no gate binding for this package — `gate/derive.py` needs a `RECEIPTS` entry and a `block()`, outside this task's "no edits outside the new dir", so every number is cited by path into its source artifact instead of derived. Typing figures into an unregistered document is what the gate exists to prevent; a later sweep should register `records/recommendation.json` and render this report from it.

## Pre-existing findings
`lean-kernel/docs/23` L1 fixtures are absent for every `nc_*` kernel — `tools/c2/nemochonk-kernel-review-20261219` — no `check.file.read.npy`, so every kernel candidate here is blocked at step 2.
`nemochonk-profile-analysis-20261219/REPORT.md` §4 still divides the qkvg rate into a 43.8 TFLOP/s integer-WMMA peak the shipped kernel does not use; the retraction lives only in the kernel-review's Pre-existing findings.
The prefix window's 10 windows survive as 5 `restore.txt` — `tools/c2/nemochonk-prefix-window-20261219/results-20261219/` — re-running a deck replaces its evidence directory (`PLAN.md` §6), so "10/10" is prose only.
`session-analysis.json` stores both `plateau_predicted: 196608` (cap 16) and a first-mismatch prediction of 159,744 in `per_turn`; the two readings differ and the REPORT prints only the second.
`/v1/models` returns `{"object":"list","data":[]}` with HTTP 200 while a model registers, so any ready-gate that greps for `"ready"`/`"data"` false-positives (cost one 4-arm no-data run).