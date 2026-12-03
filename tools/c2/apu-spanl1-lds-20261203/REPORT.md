# REPORT — apu-spanl1-lds-20261203: LDS-staged KV in `g_ink_attn_split_span_l1` (defect 2)

**Host:** `strix-play` (AMD gfx1151, Strix Halo), one service `loom-serve-apu.service`
+ guard `loom-pool-guard-apu.service`, port 8402, `--memory_bytes=64gib`.
**Date:** 2026-12-03. **Window runs:** 3 (two arm-B deployment failures, both auto-restored;
see §7). **Data:** `data/rounds.jsonl` (56 records), `data/GATE.txt`, `data/bar-decision.json`,
`data/state.json`, `data/prompts-{A,B}.json`, `data/window.log` — all in this directory (copied
from `$HOME/apu-spanl1-lds-20261203/` on the box).

## 1. Verdict

**PASS** (gate `gate_spanl1.py`, verdict in `data/GATE.txt`)

| Statistic | Value | Bar | Result |
|---|---|---|---|
| n (pairs after suspect exclusion) | **16** | >= 16 | ok (no suspects) |
| median(decode, A) | **189.294 ms/tok** | — | — |
| median(decode, B) | **143.398 ms/tok** | — | — |
| median(d), d = A − B | **45.757 ms/tok** | > 0 | **P1 size: pass** |
| median(d) / median(A) | **0.24172 (24.17 %)** | >= bar = 0.05 | pass (4.8x the bar) |
| sign test count(d_i > 0) | **16 / 16** (0 ties) | >= k(16) = 13 | **P2 sign: pass** |
| exact one-sided p (Binomial(16, 0.5)) | **1.5e-05** | — | — |
| bar (one-time arm-A-variance check) | **0.05** (mad_ratio 0.00141 <= 0.025 → stays 0.05) | — | `data/bar-decision.json` |

All gate rules: G1_PLAN PASS, G2_VALIDITY PASS (every validity flag recomputed from the raw
row data; every round's read-back program sha256 matches its arm), G3_PAIRING PASS, G4_BAR PASS.

The patched program (arm B) is **L1-equivalent** (Emulator L1 diff pass:true, 134/135 kernels
byte-identical — commit `c98218c`) and decodes **24.17 % faster** (median, paired) under the
pre-registered bar. The gate's selftest was run before the first request
(`gate-selftest.txt`, 14/14 expectations; a 14th case was added after run 2 to pin the
historical-deploy_failed rule and re-passed — see §7.3).

## 2. Arms

| | Arm A (control, deployed) | Arm B (treatment) |
|---|---|---|
| model id | `inkling-apu-pool64` | `inkling-apu-pool64-spanl1lds` |
| package | `$HOME/models/Inkling-attnv2-pool64` | `$HOME/models/Inkling-attnv2-pool64-spanl1lds` (full copy, one file swapped) |
| `program/llm.loom` sha256 | `4632583b80b36cfe…` | `bbd1589a3001d31d…` (5,855,563 B) |
| deck | `$HOME/loom-decks/inkling-apu-pool64.json` | `$HOME/loom-decks/inkling-apu-pool64-spanl1lds.json` |
| change | — | `g_ink_attn_split_span_l1` stages KV through LDS: three waves fetch once instead of 3x |

Every round record carries a **read-back** of the program + deck sha256 of what the live unit
actually served (G2 verifies it matches the arm): all 16 A rounds read back `4632583b…`, all
16 B rounds read back `bbd1589a…`. The other program files (control/storage/service/prepare)
were verified byte-identical to the production package.

## 3. The plan amendment (required before collecting data)

The committed plan_version 1 (>= 16 pairs of *full* 4 x 191,996 rounds) was unusable: a fresh
four-row round measured **1,249.7 s wall** (single-row 271.1 s, same window, arm A only),
dominated by prefill, while the defect is decode-only — 32 such rounds would take ~11 h.

**Amendment commit: `269be11`** (amend of the tooling commit that carried it),
**2026-12-03 13:51:26 −0500 = 18:51:26 UTC** — **before the first graded request**
(first graded request = the arm-A warmup round, budget epoch `2026-12-03T18:53:39Z`,
`data/state.json`). The amendment is appended to `PLAN.md` (original text untouched),
was **written with no arm-B data in existence**, and pre-registers the new protocol in
`plan.json` (machine-readable; `spanwin.py` executes and `gate_spanl1.py` reads only this
file and the records):

- warm the four 192K prefixes **once per arm** (one uncounted 4-row round, `cached_tokens = 0`),
- then **decode-only rounds**: the same four byte-identical prompts re-sent concurrently,
  `max_tokens 256`, `temperature 1.0`; a round counts only if **every row** has
  `cached_tokens >= 180,000`, `ttft <= 120 s`, `ok`, `finish in {stop,length}` and round
  `wall <= 300 s` (hard timeout); **refuse any round with `cached_tokens` 0 (or below the
  bound) or TTFT above the bound** — every round below satisfies the bounds
  (cached 188,413–188,416; TTFT 28.6–38.2 s);
- block structure is **forced** (the prefix cache is per-process; every swap restarts
  `loom-serve`): Block A = 16 valid adjacent A rounds, one swap, Block B = 16 valid adjacent
  B rounds; pair i = (A_i, B_i);
- statistic: per-row `decode_ms_tok = 1000 * gen_s / completion_tokens`, round value =
  median of the 4 rows; P1 (median size, >= 5 % bar) AND P2 (sign test >= 13/16, exact
  one-sided binomial); suspect rule (> 25 % from arm median → excluded from medians, still
  reported); one-time bar adjustment from arm-A variance only (raise-only, cap 10 %),
  evaluated after arm A and **before the first B round**, written to `data/bar-decision.json`;
- budget 240 min from the first warmup request.

## 4. Prompts (identity, both arms)

Four prompts, `driver.py::prompt_for` seeds 11..14 (the pool64 prompt set), each fitted to
**191,996** measured tokens (band [191,500, 192,000]) via the arm's own `POST /tokenize`,
exactly once per arm, never refit. Fitted sha256s: `6e1307931d…`, `155b171156…`,
`87c5f0354d…`, `9a540a2d3…` — **identical across arms** (verified by the driver; the texts
are in `data/prompts-{A,B}.json` and re-sha-verified before every fire).

## 5. Per-round data (decode-only rounds; per row: `cached_tokens` / TTFT s / decode ms-tok)

Round value = median of the 4 rows. All 32 rounds valid on the **first attempt** (zero
rejections, zero re-warms, zero suspects). Times UTC 2026-12-03.

### Arm A (program `4632583b…`, 19:14:47–19:39:39Z)

| round | t (UTC) | row1 | row2 | row3 | row4 | round median | wall s |
|---|---|---|---|---|---|---|---|
| A01 | 19:16:00 | 188413 / 35.2 / 189.7 | 188416 / 29.8 / 209.6 | 188415 / 35.0 / 190.1 | 188414 / 35.4 / 189.2 | **189.899** | 83.8 |
| A02 | 19:17:36 | 188413 / 32.0 / 208.5 | 188416 / 37.2 / 188.7 | 188415 / 37.4 / 188.4 | 188414 / 37.6 / 187.9 | **188.550** | 85.7 |
| A03 | 19:19:09 | 188413 / 34.0 / 189.5 | 188416 / 33.8 / 189.8 | 188415 / 34.2 / 189.0 | 188414 / 28.6 / 209.5 | **189.696** | 82.6 |
| A04 | 19:20:42 | 188413 / 35.0 / 189.1 | 188416 / 29.6 / 209.1 | 188415 / 34.8 / 189.4 | 188414 / 35.1 / 188.6 | **189.297** | 83.4 |
| A05 | 19:22:19 | 188413 / 37.5 / 189.4 | 188416 / 32.3 / 209.0 | 188415 / 37.7 / 189.1 | 188414 / 37.9 / 188.6 | **189.260** | 86.2 |
| A06 | 19:23:55 | 188413 / 32.2 / 208.9 | 188416 / 37.4 / 189.3 | 188415 / 37.6 / 189.0 | 188414 / 37.8 / 188.4 | **189.112** | 86.0 |
| A07 | 19:25:28 | 188413 / 29.3 / 208.8 | 188416 / 34.7 / 188.5 | 188415 / 34.9 / 188.0 | 188414 / 34.6 / 188.9 | **188.705** | 83.1 |
| A08 | 19:27:05 | 188413 / 37.8 / 189.8 | 188416 / 32.6 / 209.3 | 188415 / 38.0 / 189.5 | 188414 / 38.2 / 188.9 | **189.625** | 86.6 |
| A09 | 19:28:39 | 188413 / 35.7 / 189.5 | 188416 / 35.8 / 189.2 | 188415 / 30.4 / 209.3 | 188414 / 36.0 / 188.6 | **189.312** | 84.3 |
| A10 | 19:30:12 | 188413 / 29.1 / 208.5 | 188416 / 34.5 / 188.6 | 188415 / 34.7 / 188.0 | 188414 / 34.3 / 188.9 | **188.721** | 82.8 |
| A11 | 19:31:45 | 188413 / 29.1 / 209.1 | 188416 / 34.5 / 189.2 | 188415 / 34.3 / 189.5 | 188414 / 34.7 / 188.6 | **189.347** | 83.0 |
| A12 | 19:33:20 | 188413 / 36.5 / 188.1 | 188416 / 31.2 / 208.2 | 188415 / 36.9 / 187.2 | 188414 / 36.7 / 187.8 | **187.916** | 84.8 |
| A13 | 19:34:55 | 188413 / 31.2 / 209.2 | 188416 / 36.7 / 188.7 | 188415 / 36.4 / 189.5 | 188414 / 36.6 / 189.2 | **189.359** | 85.0 |
| A14 | 19:36:31 | 188413 / 36.7 / 189.1 | 188416 / 36.9 / 188.6 | 188415 / 31.4 / 208.9 | 188414 / 36.5 / 189.4 | **189.291** | 85.2 |
| A15 | 19:38:03 | 188413 / 34.4 / 188.9 | 188416 / 28.9 / 209.4 | 188415 / 34.0 / 189.8 | 188414 / 34.2 / 189.5 | **189.633** | 82.8 |
| A16 | 19:39:39 | 188413 / 37.0 / 189.2 | 188416 / 31.9 / 208.6 | 188415 / 37.2 / 188.9 | 188414 / 37.4 / 188.4 | **189.090** | 85.7 |

### Arm B (program `bbd1589a…`, 21:09:45–21:30:30Z)

| round | t (UTC) | row1 | row2 | row3 | row4 | round median | wall s |
|---|---|---|---|---|---|---|---|
| B01 | 21:09:45 | 188413 / 36.9 / 143.2 | 188415 / 31.5 / 163.3 | 188414 / 36.7 / 143.4 | 188416 / 37.0 / 142.8 | **143.303** | 73.6 |
| B02 | 21:11:08 | 188413 / 36.5 / 143.3 | 188415 / 31.0 / 163.8 | 188414 / 36.2 / 143.9 | 188416 / 36.3 / 143.7 | **143.817** | 73.2 |
| B03 | 21:12:30 | 188413 / 35.4 / 142.9 | 188415 / 29.9 / 163.4 | 188414 / 35.2 / 143.2 | 188416 / 35.1 / 143.5 | **143.358** | 72.0 |
| B04 | 21:13:53 | 188413 / 30.7 / 163.4 | 188415 / 35.9 / 143.9 | 188414 / 36.0 / 143.7 | 188416 / 36.1 / 143.4 | **143.837** | 72.8 |
| B05 | 21:15:17 | 188413 / 31.5 / 164.0 | 188415 / 36.6 / 144.3 | 188414 / 36.8 / 144.0 | 188416 / 36.9 / 143.7 | **144.153** | 73.7 |
| B06 | 21:16:41 | 188413 / 31.8 / 163.9 | 188415 / 37.1 / 144.0 | 188414 / 36.9 / 144.3 | 188416 / 37.2 / 143.7 | **144.144** | 74.0 |
| B07 | 21:18:03 | 188413 / 35.3 / 143.6 | 188415 / 30.0 / 163.5 | 188414 / 35.5 / 143.0 | 188416 / 35.4 / 143.3 | **143.438** | 72.2 |
| B08 | 21:19:26 | 188413 / 36.3 / 143.4 | 188415 / 31.2 / 163.1 | 188414 / 36.5 / 143.2 | 188416 / 36.6 / 142.9 | **143.315** | 73.2 |
| B09 | 21:20:49 | 188413 / 35.9 / 142.7 | 188415 / 30.7 / 162.6 | 188414 / 36.1 / 142.5 | 188416 / 36.2 / 142.2 | **142.621** | 72.6 |
| B10 | 21:22:11 | 188413 / 28.9 / 164.1 | 188415 / 34.5 / 143.5 | 188414 / 34.2 / 144.0 | 188416 / 34.3 / 143.8 | **143.942** | 71.2 |
| B11 | 21:23:34 | 188413 / 36.9 / 142.7 | 188415 / 31.6 / 162.8 | 188414 / 36.8 / 142.9 | 188416 / 37.1 / 142.3 | **142.767** | 73.5 |
| B12 | 21:24:57 | 188413 / 36.0 / 143.4 | 188415 / 30.7 / 163.5 | 188414 / 36.1 / 143.2 | 188416 / 36.2 / 142.9 | **143.328** | 72.8 |
| B13 | 21:26:20 | 188413 / 31.1 / 163.3 | 188415 / 36.3 / 143.4 | 188414 / 36.4 / 143.2 | 188416 / 36.6 / 142.8 | **143.289** | 73.2 |
| B14 | 21:27:44 | 188413 / 36.6 / 143.8 | 188415 / 31.3 / 163.7 | 188414 / 36.5 / 144.0 | 188416 / 36.8 / 143.4 | **143.873** | 73.5 |
| B15 | 21:29:07 | 188413 / 30.8 / 163.4 | 188415 / 36.1 / 143.5 | 188414 / 36.0 / 143.7 | 188416 / 36.2 / 143.1 | **143.580** | 72.9 |
| B16 | 21:30:30 | 188413 / 31.1 / 162.3 | 188415 / 36.3 / 142.7 | 188414 / 36.4 / 142.5 | 188416 / 36.5 / 142.1 | **142.613** | 72.9 |

Warm rounds (uncounted, prefill — they document why the amendment was needed): arm A
19:14:36Z wall 1257.3 s (run 1), 20:06:31Z wall 1252.1 s (run 2), 20:47:41Z wall 1256.4 s
(run 3); arm B 21:08:31Z wall 1240.8 s; all with `cached_tokens = 0` and per-row TTFT
1198.5–1209.2 s (the 192K prefill), 256 completions each.

### Paired differences (d_i = A_i − B_i, ms/tok)

| i | A_i | B_i | d_i | d_i / A_i |
|---|---|---|---|---|
| 01 | 189.899 | 143.303 | 46.596 | 24.54 % |
| 02 | 188.550 | 143.817 | 44.733 | 23.72 % |
| 03 | 189.696 | 143.358 | 46.338 | 24.43 % |
| 04 | 189.297 | 143.837 | 45.460 | 24.02 % |
| 05 | 189.260 | 144.153 | 45.107 | 23.83 % |
| 06 | 189.112 | 144.144 | 44.968 | 23.78 % |
| 07 | 188.705 | 143.438 | 45.267 | 23.99 % |
| 08 | 189.625 | 143.315 | 46.310 | 24.42 % |
| 09 | 189.312 | 142.621 | 46.691 | 24.66 % |
| 10 | 188.721 | 143.942 | 44.779 | 23.73 % |
| 11 | 189.347 | 142.767 | 46.580 | 24.60 % |
| 12 | 187.916 | 143.328 | 44.588 | 23.73 % |
| 13 | 189.359 | 143.289 | 46.070 | 24.33 % |
| 14 | 189.291 | 143.873 | 45.418 | 23.99 % |
| 15 | 189.633 | 143.580 | 46.053 | 24.29 % |
| 16 | 189.090 | 142.613 | 46.477 | 24.58 % |

**Median ratio: 45.757 / 189.294 = 0.24172.** **Sign test: 16/16 positive** (p = 1.5e-05,
exact one-sided). Within-block trend (drift check): A first-8 median 189.279 → last-8
189.302; B 143.627 → 143.308 — flat.

Note (reported, not excluded): in every round of both arms exactly one row decodes ~10 %
slower than the other three (~209 vs ~189 ms/tok on A; ~163 vs ~143 on B), and the slow
session rotates. The effect is present identically on both arms, so it cancels in the paired
statistic; the round median (of 4 rows) is robust to it.

## 6. Exclusions from this window (as pre-registered)

No `--device_profiling_*` flags (preflight refuses them), no builds on the box (arm B's
package is a byte-identical copy of the production package with only `program/llm.loom`
swapped, copied from venus), no writes outside `$HOME` on strix-play.

## 7. Run timeline and incidents

Window 1 (18:53:30–19:40:00Z) and window 2 (19:45:29–20:22:02Z) each died at the arm-B
swap; window 3 (20:24:33–21:30:50Z) completed. All three restored production and every
restore was **verified** (three `restore-check` PASS records in `data/rounds.jsonl`; §8).
The arm-A block (A01–A16) was collected in window 1 and is the arm-A block of the final
window (windows 2/3 re-served and re-warmed A, but its 16 valid rounds were already on hand
and are skipped by design; the gate pairs from the records).

1. **Deployment failure #1 (window 1, 19:39:49Z): arm-B deck missing.** The committed
   `deck-inkling-apu-pool64-spanl1lds.json` and the `Inkling-attnv2-pool64-spanl1lds`
   package had never been copied to the box; `serve_deck.sh` was never even invoked
   (the driver crashed computing the deck sha). The window's trap restored production
   (verified 19:40:00Z). **Fix:** assembled arm B on the box (full `cp -a` of the
   production package + the patched `llm.loom`, sha-verified `bbd1589a…`/5,855,563 B;
   the plan §7 "copy model.json only" step was incomplete — `model.json` references the
   weights by relative path) and the deck; **preflight now verifies both arms' deck and
   program exist with the declared shas before anything is served** (commit `19f327c`).
2. **Deployment failure #2 (window 2, 20:21:52Z): deck `model.path` used `$HOME`.** The
   server does not expand `$HOME` in a deck `model.path`; it resolved it *relative to the
   deck's directory* and registration failed
   (`unable to open file /home/austinsr/loom-decks/$HOME/models/…/model.json`).
   `serve_deck.sh` burned its 900 s probe, auto-reverted, exit 4; the window recorded
   `deploy_failed` and restored production (verified 20:22:02Z). **Fix:** the deck now
   carries the absolute path (commit `002b5e6`), and preflight verifies each arm's deck
   `model.path` is absolute and points at an existing file.
3. **Gate defect (found after window 2):** `gate_spanl1.py` verdicted DEPLOY-FAILED on the
   presence of *any* historical `deploy_failed` record, which would have sunk the otherwise
   complete window 3 (B did come up ready and produced 16 valid rounds). The plan's
   definition is "arm B **never** came up ready or produced **zero** B rounds", so the gate
   now requires *no valid B rounds* plus deployment evidence (a `deploy_failed` record, or
   B rounds never having run at all — a B block that ran and rejected everything is
   INSUFFICIENT, not DEPLOY-FAILED). A 14th selftest case (`deploy_failed_then_success` →
   PASS) pins this; selftest 14/14 (`gate-selftest.txt`).

Budget: epoch 18:53:39Z, final round ended 21:30:30Z → **~157 min of the 240 min budget**;
the window would have had 83 min of margin had it been needed.

## 8. Restore evidence (final, 21:30:50Z — `restore-check` PASS)

- production program served: `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`
  (read back from the live unit's `--model` deck → package → `program/llm.loom`)
- `--memory_bytes=64gib`, registration `ready`, 0 compilation errors, model `inkling-apu-pool64`
  listed, `/readyz` 200
- real completion: "17 x 23?" → **391**
- units: `loom-serve-apu` active, `loom-pool-guard-apu` active
- device: `/dev/kfd` held by exactly one process, `loom-serve` pid 415112 = the unit's MainPID

The same evidence (sha 4632583b…, 391, ready, units active, device unit-only) was verified
after every restore in all three windows (19:40:00Z, 20:22:02Z, 21:30:50Z).

## 9. Re-derivation

`python3 gate_spanl1.py <this dir>` reads `plan.json` + `data/rounds.jsonl` +
`data/bar-decision.json` only (no live service, no re-measurement) and reproduces
`data/GATE.txt`: **verdict PASS**, P1 (0.24172 >= 0.05), P2 (16/16 >= 13, p = 1.5e-05).
`python3 gate_spanl1.py --selftest` → 14/14.

## 10. Tooling (committed before the first graded request)

- `PLAN.md` — amendment (plan_version 2), appended; original text untouched
- `plan.json` — machine-readable pre-registration of every bound
- `spanwin.py` — phases: preflight / snapshot / serve / fit-warm / round / block /
  bar-decision / restore-check / gate (executes plan.json only)
- `run_window.sh` — protocol order, hard timeouts, trap → restore (+ hard fallback),
  GATE.txt on every exit path
- `gate_spanl1.py` — the gate + selftest; `gate-selftest.txt` — pre-run evidence
- data: `rounds.jsonl` (56 records: 3 preflight, 4 warmup, 32 round, 2 swap-failure +
  1 deploy_failed, 5 swap, 3 restore, …), `GATE.txt`, `bar-decision.json`, `state.json`,
  `prompts-{A,B}.json`, `window.log`
