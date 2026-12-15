---
status: reference
owner: engine (lane W3-A)
---

# Lane W3-A fair-pool reference window — reference R9700 at 4x33K, max_new 256 (2026-12-15)

**Verdict (frozen rule, 16/16 measured rounds, ALL truly concurrent): INCONCLUSIVE** — fair-pool
reference median **157.40 tok/s** vs baseline **164.36**, ratio **0.9576** (inside the
[0.95, 1.05) band). **The direction is not ambiguous: the reference does NOT beat ours.**
W2-A's REBASE-STANDS (201.97, ratio 1.2288) was the fixed-pool serialization artifact: with a
pool that holds all 4 sessions, the median drops 44.57 tok/s and lands 4.2% **below** baseline,
per-stream concurrent decode is slightly slower than ours (39.37 vs 40.97, ratio 0.961), and the
4-session batch wall is still worse (52.5 s vs 37.3 s). W2-A's pre-registered prediction
("~4x~40 = ~160, near our number, not above it") is confirmed: measured 157.40.

## What was asked

With a pool that holds all 4 sessions' 33K KV, does the reference R9700 package beat our
164.36 tok/s at 4x33K / max_new 256? W2-A had found the reference's `--pool_backing=fixed`
default under-provisions (holds 3 of 4 sessions, serializes the 4th, +16.2 s TTFT). This lane
fixes the pool and re-measures. 16 measured rounds, casper GPU 1, restore production at the end.

## How the pool was sized (mechanism discovery, evidence)

1. **`loom-serve --help` / `--help=all` (0.3.0, casper, 2026-12-15)**: `--pool_backing` default
   **elastic**; `--memory_bytes` = "Shared **elastic** physical-backing budget; a nonzero limit
   requires elastic backing … Zero selects physical source capacity; a nonzero budget can tighten
   it". **No flag sizes a fixed pool** (`--help=all` checked; slab flags are "Ignored for fixed
   backing").
2. **Published serving contract** (rocm.github.io/hrx-system/loom/serving/model-documents/,
   fetched 2026-12-15, saved `evidence/model-documents.txt` sha `e43ea315…`), verbatim:
   > "Cache addressability is serving policy, not a model field. **Fixed backing reserves one
   > context_capacity shared across the model's resident rows.** Elastic backing derives each
   > model's addressable page count from the selected backing pool's physical capacity and the
   > source-declared bytes per cache page. An explicit memory_bytes budget can tighten that
   > bound."
3. **W2-A empirical confirmation**: fixed held 3 × 33,390 = 100,170 positions but not
   4 × 33,390 = 133,560, every round — exactly consistent with the single-context_capacity
   reservation of 131,072 (preset `chat-r9700`; the preset carries **no pool-size field**:
   `rows: 4, context_capacity: 131072, prefill_capacity: 2048, checkpoint_capacity: 4,
   max_tokens: 4096, session_cache_capacity: 0, prefix_cache_capacity: 16`). The production deck
   (`ab5de9d3…`) is the same story: deck fields are deployment capacities, not a pool-size knob.
4. **Decision — fair pool = `--pool_backing=elastic --memory_bytes=32256mib`**: the exact pool
   policy under which our 164.36 baseline was measured and production runs, so the comparison is
   like-for-like on the pool axis. Sizing arithmetic declared pre-run: KV demand 133,560
   positions × 39.4 KB/position (reference's own preset note) ≈ 5.3 GB + weights/overhead
   ≈ 19.9 GB ≈ 25.2 GB total < 31.5 GiB budget < physical capacity; elastic commits demand
   slabs, and the per-round concurrency gate is the empirical check that all 4 are held.
   Fixed-with-larger-reservation was rejected: no size flag exists, and editing the reference's
   `context_capacity` would change the model document under test.

## Plan (pre-registered, quoted)

`PLAN.md` sha256 `acbb8eecd74bae2171d4c0676f2c1ae2f999b6ebac8f0d804e9dc6795dddbe96`, written
2026-12-14 23:30:03 -0500 (04:30:03Z), before the driver start (04:31:50Z). Decision rule as
pre-registered:

> conc = measured rounds with TTFT spread <= 1.0 s (decision set)
> ref_median = median(aggregate tok/s over conc); ratio = ref_median / 164.36
> ratio < 0.95 → FALSIFIED-KEEP-OURS; ratio >= 1.05 → REBASE-STANDS;
> 0.95 <= ratio < 1.05 → INCONCLUSIVE (name it)
> n_conc == 0 → INCONCLUSIVE-NO-CONCURRENT-ROUNDS; n_conc < 12 → WEAK (REBASE cannot stand);
> serialized rounds are reported and excluded from the decision median — never silently counted.

Bands at baseline 164.36: falsifier < 156.14; rebase >= 172.58. Window falsifiers: CARD_FAULT
(page-fault delta > 0 → void, halt, no retry), DRIFT (|late4/early4 − 1| > 0.05 on the concurrent
subset → void), UNDERPOWERED/WEAK on the concurrent count. 17 rounds = 1 warm-up + 16 measured,
fresh reference-service restart every round; wall-time basis fixed pre-run (≈ 60–80 s/round →
17–23 min; cap 120 min never approached — actual total 17 min 02 s). Confounds pre-registered:
vs baseline, spin `4294967295` favors the reference, dispatch-events profiling penalizes it
(both were also present in W2-A, so W2-A↔W3-A stays a clean single-variable pool A/B); the
reference package was not edited (model.json / GGUF shas pinned in preflight).

## Rounds table (17 rounds; rc=0, cached=0, 33,390 prompt tokens, 256 tokens every session,
## page-fault delta 0 in every round; ALL rounds concurrent — spread 0.022–0.028 s)

| rnd | status | rc | agg tok/s | wall s | TTFT s (4) | spread s | per-stream tok/s (4) | pf delta |
|---|---|---|---|---|---|---|---|---|
| 1 | warm-up | 0 | 160.20 | 52.0 | 45.620/45.595/45.594/45.593 | 0.027 | 40.10/40.03/40.03/40.03 | 0 |
| 2 | measured | 0 | 154.07 | 52.6 | 45.953/45.952/45.951/45.974 | 0.023 | 38.50/38.50/38.50/38.57 | 0 |
| 3 | measured | 0 | 157.49 | 52.5 | 45.991/45.990/45.989/46.011 | 0.022 | 39.36/39.36/39.36/39.42 | 0 |
| 4 | measured | 0 | 159.89 | 52.4 | 46.016/46.015/46.037/46.013 | 0.024 | 39.95/39.96/40.02/39.96 | 0 |
| 5 | measured | 0 | 159.76 | 52.4 | 46.020/46.019/46.042/46.017 | 0.025 | 39.92/39.92/39.99/39.92 | 0 |
| 6 | measured | 0 | 157.30 | 52.6 | 46.093/46.068/46.067/46.066 | 0.027 | 39.38/39.31/39.31/39.31 | 0 |
| 7 | measured | 0 | 158.03 | 52.5 | 46.013/46.011/46.010/46.033 | 0.023 | 39.49/39.49/39.49/39.56 | 0 |
| 8 | measured | 0 | 156.94 | 52.6 | 46.035/46.034/46.033/46.056 | 0.023 | 39.22/39.22/39.22/39.28 | 0 |
| 9 | measured | 0 | 156.50 | 52.6 | 46.041/46.063/46.039/46.037 | 0.026 | 39.11/39.17/39.11/39.11 | 0 |
| 10 | measured | 0 | 158.69 | 52.5 | 46.032/46.031/46.053/46.029 | 0.024 | 39.66/39.66/39.72/39.66 | 0 |
| 11 | measured | 0 | 156.39 | 52.5 | 46.010/46.033/46.008/46.007 | 0.026 | 39.08/39.14/39.08/39.08 | 0 |
| 12 | measured | 0 | 156.79 | 52.6 | 46.078/46.052/46.051/46.050 | 0.028 | 39.25/39.18/39.18/39.18 | 0 |
| 13 | measured | 0 | 159.31 | 52.4 | 46.028/46.026/46.049/46.025 | 0.024 | 39.81/39.81/39.88/39.81 | 0 |
| 14 | measured | 0 | 159.15 | 52.5 | 46.031/46.053/46.029/46.028 | 0.025 | 39.77/39.84/39.77/39.77 | 0 |
| 15 | measured | 0 | 154.64 | 52.7 | 46.056/46.055/46.054/46.077 | 0.023 | 38.64/38.64/38.64/38.71 | 0 |
| 16 | measured | 0 | 154.56 | 52.7 | 46.042/46.041/46.040/46.063 | 0.023 | 38.62/38.63/38.63/38.69 | 0 |
| 17 | measured | 0 | 159.60 | 52.4 | 46.023/46.022/46.045/46.020 | 0.025 | 39.88/39.88/39.95/39.88 | 0 |

The full per-stream table (17 × 4 rows: prompt_tok, cached, TTFT, decode_s, tokens, tok/s) is
pasted in `evidence/TABLES.txt` (sha `8da9599c…`); every row: prompt 33390, cached 0, 256 tokens.

## Comparison to 164.36 (frozen metric: aggregate decode tok/s, sum of per-session tok_s)

| quantity | REF-FAIR (this window) | baseline (attnvar arm A) | W2-A (fixed pool, for reference) |
|---|---|---|---|
| median aggregate tok/s | **157.40** (157.3960) | **164.36** | 201.97 |
| min / max | 154.07 / 159.89 | 160.80 / 166.28 | 197.34 / 204.63 |
| n measured / concurrent | 16 / **16** | 16 / 16 (spread 0.003 s) | 16 / **0** (3-concurrent + 1-serialized mixture) |
| ratio | **0.9576** (bands: < 0.95 falsify, >= 1.05 rebase) | — | 1.2288 |
| per-stream concurrent tok/s | 39.37 median (38.50–40.10, n=68) | ~40.97 | 40.69 (3-stream) |
| TTFT | 46.03 s median (4-way prefill contention) | ~31.1 s | 35.9 s (3-way) / 52.1 s (late) |
| decode_s (256 tok) | 6.478 s median | ~6.2 s | 6.27 s (3-way) / 3.18 s (solo) |
| wall, all 4 done | 52.5 s median (52.4–52.7) | 37.3 s | 55.3 s |
| window falsifiers | CARD_FAULT=False, DRIFT=0.0109, n=16/16 — CLEAN | — | CLEAN |

**Decision (frozen rule output, pasted verbatim from `analyze_w3a.py`, `evidence/ANALYZER-OUTPUT.txt`):**

> FINAL VERDICT: INCONCLUSIVE — ratio 0.9576 inside [0.95, 1.05): ref median 157.40 vs baseline 164.36

**Pushback the decision-maker must see:**

- The frozen band says INCONCLUSIVE, but the **rebase premise is dead**: the fair-pool reference
  is *below* baseline, not above it (−6.96 tok/s, −4.2%). No reading of this window supports
  REBASE-STANDS; the nearest rebase bound (172.58) is 15.18 tok/s above the median — beyond the
  max of all 16 rounds (159.89) by 12.69 tok/s.
- W2-A's 1.2288 was **entirely** the serialization artifact: fixing the pool moved the median
  201.97 → 157.40 (−44.57 tok/s). The two windows differ in exactly one flag
  (`--pool_backing=fixed` → `elastic --memory_bytes=32256mib`).
- Per-stream like-for-like at 4-concurrent/33K: reference 39.37 vs ours 40.97 (ratio 0.961) —
  the reference is slightly slower per stream with all 4 resident, and its 4-session batch wall
  is 41% worse (52.5 s vs 37.3 s), driven by TTFT (46.0 s vs 31.1 s; 4-way prefill contention,
  prefill_capacity 2048 vs our deck's 4096).
- The confounds (spin favors ref, profiling penalizes ref) were pre-registered and left in place;
  the reference is *below* baseline even with the spin advantage — the direction is conservative.
- W2-A REPORT finding 3 predicted "~4x~40 = ~160, near our number, not above it" — measured
  157.40 = 4 × 39.35. The prediction stands as tested.

## Concurrency check (per round, from actual TTFTs)

Gate: all four TTFTs within 1.0 s (PLAN.md). **Result: 16/16 measured rounds concurrent, 0
serialized, 0 unclassifiable.** Spreads: 0.022–0.028 s (max 0.028, round 12) — three orders of
magnitude inside the gate; TTFTs 45.59–46.09 s across all 68 sessions. The elastic pool held all
4 sessions' 33K KV in every round (reference registered `ready | null` at every fresh restart;
4-way prefill completed with near-identical TTFTs). Census printed by the analyzer:
`census: 16 concurrent, 0 serialized, 0 unclassifiable`.

## Restore receipt

- Driver final restore (driver.log sha `d122896d…`): `FINAL RESTORE … 04:48:37Z` →
  `restore: model=inkling-4x192k-agent active=active program=113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`
  (04:48:45Z) → `restore: completion ok` (04:48:52Z) → `restore done (verify_ok=True)`.
  Production downtime ≈ 8 s (stop → model listed).
- `evidence/restore_final.json` sha256 `682ebae87613e0c4d7975b51bf5069c08826dd9fd95843aa02417f04f4238942`:
  `dropin_99_refwin: absent`, `program_sha: 113c95b7…`, `unit_active: active`,
  `model_id: inkling-4x192k-agent`, `verify_ok: true`,
  `gpu_page_faults_cum: 89` (= baseline 89 → **zero page-fault delta across the whole window**).
- Post-window read-backs (casper, 2026-12-15): drop-in dir = `10-variant.conf`,
  `20-stop-timeout.conf` (no 99-refwin.conf); `/v1/models` → `inkling-4x192k-agent`;
  unit `active`; `sha256sum /opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` →
  `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`.
- From venus: `bash /home/user/projects/lean-kernel/scripts/casper-serve-ready.sh` →
  **`READY: models=1 probe=READY`**.

## Artifacts (this directory)

| file | sha256 |
|---|---|
| PLAN.md (pre-registered 04:30:03Z, before run) | `acbb8eecd74bae2171d4c0676f2c1ae2f999b6ebac8f0d804e9dc6795dddbe96` |
| analyze_w3a.py (frozen; selftest PASS 13 checks) | `e95cfa6ed7dfa083796a5d7378733ccfb9557eff25c71260c694735d04d6618d` |
| run_window_w3a.sh (executed on casper as-is) | `60229a0830f8daff9ebc96d37471832a8c165c306ef482027f59b227282eb1d5` |
| evidence/driver.log | `d122896d03a1ce7c98dfc2e5708b4296541f9dc03d8769900af6b0c8fcb770a8` |
| evidence/analysis.json (analyzer output) | `1ccc93b650ceb88ed8d7042475d1ad7868e6296def212a2d2cd6c9db14f868e8` |
| evidence/ANALYZER-OUTPUT.txt | `b1bf392662cbcfa92709c13c55b8f5e24b2a502f50f46c6012e79251f401d2b4` |
| evidence/restore_final.json | `682ebae87613e0c4d7975b51bf5069c08826dd9fd95843aa02417f04f4238942` |
| evidence/window_meta.json | `8fdb82958be5f906fb078f8d8af4ef616a8890c23c768d599cac4076141a215a` |
| evidence/TABLES.txt (round + per-stream tables) | `8da9599c782545bb2df9245092a520c7d362b6ec9a6c2f607d53645c3bd0111e` |
| evidence/model-documents.txt (contract quote) | `e43ea315e7b447c7d70e496e3468d99d241b38bf7d0ca712c76fd02e9b902c71` |
| summary.json | `96e85f536aa7c2beffbdee58f00fe0daac37782703d954f9143aad4f7e1d11d2` |
| runs/ | 51 files: 17× context.json + summary.json + stdout |

Workload pins (verified on casper after staging copy, preflight re-verified): prompts `9beebe04…`,
workload.py `960dc56d…`, reference model.json `81c47371…`, reference GGUF `e6427665…`
(17,629,760,736 B, hashed in preflight), prod program `113c95b7…`.

## What did not work / killed numbers

- Nothing failed in the window: 17/17 rounds rc=0, 0 refusals, 0 page-fault deltas, cap guard
  never fired (projected ≤ 1812 s of a 7200 s cap).
- No flag exists to size a fixed pool (`--help=all`); the fair pool had to be elastic — a fixed
  backing at 4×33K is not reachable by configuration without editing the reference's model
  document (rejected: changes the artifact under test).
- The 16-token-window reference numbers (refwin-20261214, 238.72) remain unusable at this shape
  (W2-A finding 4); this window's 256-token windows are the valid comparison.

## Friction

Unclear directions:
- The dispatch's decision rule (<0.95 keep-ours / >=1.05 rebase-stands / else inconclusive) is
  identical to W2-A's, but the question changed from "does the rebase premise stand" to "with a
  fair pool, does the reference beat ours" — a ratio of 0.9576 answers the second question
  (no) while the frozen verdict word says INCONCLUSIVE. I pasted both; the decision-maker should
  read the direction, not just the band word.
- "Aim 16 measured; fewer acceptable if declared": I kept the W2-A/baseline structure (1
  warm-up + 16 measured) for structural like-for-like; the dispatch did not say whether the
  warm-up counts toward the "16".

Surprising defaults:
- `--pool_backing=fixed` without a size silently under-provisions for 4x33K (W2-A finding,
  re-confirmed at the mechanism level): the contract says fixed reserves ONE context_capacity
  shared across rows, but nothing in `--help`, the service logs, or `/v1/status` warns that the
  offered sessions exceed it — the 4th session queues invisibly. W2-A and this lane between them
  burned two windows on a flag interaction that is documented only in a web contract page.
- The reference's own REPORT.md documents `--pool_backing=fixed` invocations only; elastic is
  the SDK default but was never exercised by the package author on this card.

Missing tooling:
- No endpoint or status field reports pool capacity, KV occupancy, or admission decisions under
  either backing mode; concurrency had to be inferred client-side from TTFTs (as in W2-A).
- No `--flagfile`-style dry run that prints the resolved pool geometry at registration; the
  elastic addressable-page count is computed but not observable via HTTP.

## Pre-existing findings (max 5)

1. Fixed-pool default = one `context_capacity` shared across rows (contract L468-469): any
   4-session shape whose KV exceeds context_capacity is silently serialized. The reference's
   4-session 33K batch is exactly that case at context_capacity 131072.
2. Fair-pool reference at 4x33K/256: median 157.40 tok/s, 16/16 concurrent, ratio 0.9576 vs our
   164.36 — below baseline; per-stream 39.37 vs 40.97 (0.961); batch wall 52.5 s vs 37.3 s
   (TTFT 46.0 s vs 31.1 s, prefill_capacity 2048 vs 4096). The W2-A rebase edge (1.2288) was
   entirely the serialization artifact (−44.57 tok/s when fixed).
3. Elastic registration of the reference package works (ready in ~3-4 s every fresh restart,
   17/17) — the package's fixed-only documentation understates its configurations.
4. Reference 4-way prefill TTFT (46.0 s) is ~28% above its 3-way TTFT (35.9 s, W2-A) and ~48%
   above our deck's 4-way (31.1 s); prefill contention, not pool, now dominates the batch wall.
5. `completion_spin_ns=4294967295` + dispatch-events profiling remain in the reference staging
   (pre-registered confounds, W2-A→W3-A single-variable); a baseline-identical re-run (no spin,
   no profiling) was not needed to answer this lane's question but stays available if the
   controller wants the band edge probed.