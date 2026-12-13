# s4-steady-20261213 — steady-state four-stream decode at 32K: the measurement

**Result (one line):** our undrafted four-stream aggregate at 32K is **69.85 – 70.55 tok/s**
(three rounds), against the reference's **105.7 / 106.1 / 108.5** → ratio **0.657, defended
interval [0.6438, 0.6674]**, i.e. **1.52× behind**, **not inside their band**. The withdrawn
"~32.4 / 3.3× behind" row is replaced by a number that is actually comparable.

| provenance | value |
|---|---|
| host | strix-play (192.168.6.143), `amdgpu://id/000000e200000080ae8bb2b429a187f4`, `:8402` |
| **program every number came from** | `llm.loom` sha256 `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501` (ledger row 19, the 03:53 UTC swap; re-hashed before and after the run — unchanged) |
| **deck every number came from** | `/home/austinsr/loom-decks/inkling-apu-pool64.json` sha256 `890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d` — `draft_depth 0` (the undrafted arm the reference row is quoted at) |
| live deck restored afterwards | `inkling-apu-pool64-d3-rebased.json` sha256 `6db07d0a50da0eb11e…`(task/row-19 pin), see §Restore |
| protocol | temperature 1.0, top_p 1.0, no top-k / no min-p (= the reference's top-k 0 / min-p 0), default high reasoning, 32,036-token prompts, `max_tokens 1,024`, 3 rounds |
| records | `records/summary-s4r-{1,2,3}.json`, `records/events-s4r-{1..3}-s{1..4}.jsonl` (12,264 timed token events), `records/prompts-s4r.json`, `records/probe-inkling-apu-pool64.json`, `work/{serve,probe,measure-s4r}.log` |

## 1. The pre-registered definition (committed in `PLAN.md` as `c3dfc69`, before the run)

`W = [ max_i first_token_i , min_i last_token_i ]` over the four streams. A stream that is
prefilling is not counted (its decode span begins at its own first token); only tokens whose
arrival timestamp lies inside `W` enter the numerator; prefill wall is reported in its own column
and never divided into a rate; a round needs all four streams to succeed. Arithmetic: 4 × (32,000
+ 1,024) = 132,096 ≤ the deck's 196,608 context (all four rows resident, no eviction), 3.2 %
context growth so every counted token is a 32K-regime token, ~4,096 counted tokens per round so a
one-token error is 0.025 % of the answer, three rounds because within-session repeatability here is
~2.5 % (trap 21) and the reference itself published three trials.

## 2. Raw results (every figure from this run)

| round | fired (UTC) | prefill wall (s/stream) | `usage_prompt` | `cached` | counted span | tokens in W | **A_window** | A_rate (used) |
|---|---|---|---|---|---|---|---|---|
| s4r-1 | 13:30:33 | 66.91 / 67.86 / 67.92 / 67.97 | 32,036 ×4 | **0** ×4 | 58.211 s | 4,074 | 69.987 | **69.850** |
| s4r-2 | 13:32:44 | 7.20 / 8.25 / 8.30 / 8.36 | 32,036 ×4 | 28,669–28,672 | 57.796 s | 4,072 | 70.454 | **70.321** |
| s4r-3 | 13:33:55 | 7.26 / 8.32 / 8.37 / 8.42 | 32,036 ×4 | 28,669–28,672 | 57.721 s | 4,072 | 70.547 | **70.410** |

Per-stream decode rate, tok/s (`(usage.completion − 1) / (last − first)`, all 12 requests returned
`usage.completion = 1,024`, `finish_reason = length`):

| round | s1 | s2 | s3 | s4 |
|---|---|---|---|---|
| s4r-1 | 17.5297 | 17.2578 | 17.5252 | 17.5377 |
| s4r-2 | 17.3519 | 17.6501 | 17.6552 | 17.6635 |
| s4r-3 | 17.3710 | 17.6784 | 17.6735 | 17.6868 |

**Answer to the task's question:** 1.52× below their undrafted four-stream band — said plainly, not
hedged. Inside-the-band was the other possible answer and this is not it. The gap is *smaller* than
the withdrawn 3.3× by a factor of 2.2; the withdrawn figure was a harness artefact (its denominator
was prefill wall — visible here: round 1's wall was 126.3 s of which 67.9 s/stream was prefill).

## 3. Ratio and the interval defended

* three rounds: 69.850 / 70.321 / 70.410 → mean **70.19**, round spread **1.0 %** (below the 2.5 %
  repeatability floor, so no round is quarantined).
* point vs their trial mean 106.77: **0.6574** → **1.52× behind**.
* defended interval **[0.6438, 0.6674]** (worst round ÷ their best trial, best round ÷ their worst
  trial — the widest honest interval given their three trials and our spread).
* `inside_reference_band = false` in all three round records.

## 4. Instrument, and the labelled proxy

`usage.completion_tokens` supplies token counts; SSE event timestamps supply token times. The
server batches tokens per event (measured: 42 tokens in 35 text-bearing events at d0, ~2 tokens per
event at d3), so the pre-registered fallback fired and the headline uses the **rate-sum**
definition — both definitions are in every summary and differ by ≤ 0.2 % (69.85 vs 69.99). The
d3/d0 SSE structure probe is `probe_sse.py` / `records/probe-inkling-apu-pool64.json`; it also
measured the chat-template overhead (15 tokens) that the prompt sizing uses.

## 5. Deviations from the plan (all disclosed, none change the answer)

1. **Prompt size 32,036, not 32,000 (+0.11 %).** `/tokenize` sized the content at 31,971 after six
   probes (the fitter's ceiling) while the endpoint charged 32,036 for the same string, i.e.
   `/tokenize` under-counts long content by ~50 tokens — not the constant 15 the short probe
   measured. Reported as measured rather than renamed.
2. **Rounds 2 and 3 were warm** (`cached` 28,670/28,672 = 89.5 % of the prompt): rounds reuse the
   same prompt strings, so the prefix cache served them (prefill 8.3 s vs 67.9 s cold). The plan's
   rule requires a nonzero `cached` be reported as such — it is. Effect on decode: 17.35–17.69
   (warm) vs 17.26–17.54 (cold), **+0.8 %**, so the cache does not inflate the decode rate; the
   headline is dominated by round 1 anyway (cold, `cached = 0`).
3. **`--stage analyze` documented but not implemented** in `steady4.py` (the analysis runs inside
   `--stage measure` and its output is stored in `summary-*.json`, which is what this report is
   computed from). Corrected here rather than by editing the pre-registered plan after the fact.
4. **Restore-stage bug found and fixed** (`run_window.sh` polled the *measured* model id after
   restoring the d3 deck → `registration=missing` for 840 s although the service was serving
   `inkling-apu-pool64-d3-rebased` normally). The stage now derives the id from the live unit's own
   `--model=` deck; re-run clean (below).

## 6. Restore verification (the state the box is in now)

```
restore: deck=/home/austinsr/loom-decks/inkling-apu-pool64-d3-rebased.json model=inkling-apu-pool64-d3-rebased
registration=ready after 12.0s (model inkling-apu-pool64-d3-rebased; compilation: commands=289 kernels=4642 errors=0)
RESTORE-OK model=inkling-apu-pool64-d3-rebased answer='391' serve_unit_sha256=7f0f25a92c6322e24eea81bd6f770e9a8bd4e1ac1bdb7c0d9ab1c010106c4ff5 (== pre-run)
f874e066d64ee873667e8dc1fdca775374f6f4be9fb66b24272d15d1c9b9a136  pre-units/loom-pool-guard-apu.service
7f0f25a92c6322e24eea81bd6f770e9a8bd4e1ac1bdb7c0d9ab1c010106c4ff5  pre-units/loom-serve-apu.service
active
active
```
Post-restore checks: `llm.loom` re-hashed `bad809057596ff9065e0…` (unchanged), live deck
`6db07d0a50da…` (row 19's pin), `/v1/models` → `inkling-apu-pool64-d3-rebased`, 17×23 → **391**,
both units active. Program file was never touched by this window (a deck swap only), so the
program measured is the program still live.

## 7. What this does not claim

Not a single-stream number; not the drafted arm (our live d3 deck vs their drafted 118.5–122.2 is a
separate row); not a prefill number (prefill wall is excluded and reported separately); valid for
`bad80905` only — per rule 47b, replacing the program makes this row stale, not inherited.
