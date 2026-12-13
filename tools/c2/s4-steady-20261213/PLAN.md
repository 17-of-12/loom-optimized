# s4-steady-20261213 — the steady-state four-stream 32K decode row (pre-registered plan)

Written and committed **before** the first measured round (2026-12-13). Nothing in this file is
back-filled from a measurement; the numbers quoted here are either pins verified by command, or
predictions explicitly labelled as predictions.

## 0. The row this fills, and the withdrawal it answers

`loom-optimized:docs/OFFICIAL-BENCH-COMPARISON-20261206.md` publishes the reference's
four-stream aggregate at 32K — undrafted **105.7 / 106.1 / 108.5**, drafted 118.5 / 119.5 / 122.2 —
and then withdraws our own number in the same document:

> "Our historical 32.4 was not steady-state aggregate either. A measurement attempt today returned
> 242 tok/s 'aggregate', and that number is a harness artefact — a 100 s prefill per stream with a
> short decode delta, so the per-stream rates are computed over windows that were not all four
> streams decoding together. Neither 32.4 nor 242 is comparable to the official steady-state 106.
> **No valid 4-stream comparison exists yet**, in either direction."

The same document names the fix: *"(a) a proper steady-state 4-stream run, four streams decoding
simultaneously inside a fixed window, tokens counted in-window"*. This window is that run. The
comparison arm is the reference's **undrafted** row, so no drafting correction is needed on either
side.

## 1. Provenance pins (every one read by command, not remembered)

| item | value | how verified |
|---|---|---|
| host | strix-play (192.168.6.143), gfx1151 Strix Halo APU | `hostname` over ssh |
| device | `amdgpu://id/000000e200000080ae8bb2b429a187f4` (AMD Radeon 8060S) | `grep ^ExecStart= /etc/systemd/system/loom-serve-apu.service` |
| serve binary | `/home/austinsr/loom03/bin/loom-serve` | same ExecStart line |
| **program measured** | `llm.loom` sha256 `bad809057596ff9065e0b687d9766a8c1e580b11e45943d6c119249f12230501`, `/home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom` | `sha256sum` 2026-12-13 13:18 UTC; equals `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` row 19 (the 03:53 UTC `c8ab834b → bad80905` swap). **Every number in this window is a `bad80905` number** and is not compared against anything measured on `c8ab834b`. |
| **deck measured** | `inkling-apu-pool64.json` sha256 `890fbb841b699166fdc4df7131beff03b0f1c9de111308ae892bd216f84a1a0d` — `draft_depth 0`, rows 4, context 196,608, max_tokens 16,384, prefill 4,096, prefix_cache 16 | `sha256sum` + field read, 2026-12-13; matches ledger row 18's pin. Same `model.path` as the live deck, so the only thing that changes is `draft_depth`. |
| live deck (restore target) | `inkling-apu-pool64-d3-rebased.json` sha256 `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07`, `draft_depth 3` | `sha256sum` 2026-12-13; matches the task pin and ledger row 19 |
| serve tool | `tools/serve_deck.sh` sha256 `77b18b7c3f4b3aa723bde04b4ef73b636cc6776934f5318c50fb2af24b084fde` | `sha256sum` in this worktree == the `serve_tool_sha256` registered in ledger row 19; the staged copy on the box is this file |
| readiness poller | `tools/c2/windowlib/registration_poll.py` (the single shared fail-fast poller, L4 contract) | staged next to the tool; `serve_deck.sh` refuses to run without it |
| worktree | `loom-optimized` branch `s4/steady-20261213` @ `174790d`, `$D = tools/c2/s4-steady-20261213` | `git worktree add` this session |
| box scratch | `/home/austinsr/s4-steady-20261213/{serve_deck.sh,windowlib/,steady4.py,run_window.sh,pre-units/,logs/,records/}` — never `/tmp` | created this session |

## 2. The arm: undrafted, on the current program

The live service runs `draft_depth 3`. The reference row this window answers is the **undrafted**
arm, and the task pins "undrafted", so the measured arm is served from the d0 deck
(`inkling-apu-pool64.json`, same `model.path` → same `bad80905` program, `draft_depth 0`) through
the registered serve tool, and the d3-rebased deck is put back afterwards. This is a **deck** swap,
not a program swap: the program file is not touched, so the trap-52 class (a program whose
allocations the billed arena does not contain) is not re-opened by this window — the exact
deck+program pair being served here already served successfully as the row-18 configuration.

Prediction (labelled, not a claim): single-stream decode for this program at 32K is quoted at
29.2–29.45 tok/s in `apu-official-bench-20261206` (d0 deck, `c8ab834b`). Four rows on one device
typically share, so a plausible pre-registered band is 20–35 tok/s per stream and therefore
~80–140 tok/s aggregate. This window measures it; nothing here is asserted.

## 3. Steady-state definition (pre-registered, and checkable from the records)

For each stream *i* the harness records four timestamps: **send** (`t_send`, when its HTTP
connection opens), **first** (timestamp of its first decoded-token event), **last** (timestamp of
its last token event before the stream closed), **end** (when `[DONE]` arrived). All timestamps are
taken from the single streaming response of that request, so a stream's decode phase is
`D_i = [first_i, last_i]` — everything before `first_i` is that stream's prefill and everything
after `last_i` is closeout.

The measured window is

```
W = [ S, E ]  =  [ max_i first_i ,  min_i last_i ]        (the intersection of the four decode spans)
```

and the rules are:

1. **A stream that is prefilling is not counted.** By construction: `S` is the first instant at
   which *every* stream has begun decoding, and `E` is the last instant at which *every* stream is
   still decoding. Inside `W` no stream is prefilling, and no stream has finished.
2. **Only tokens whose arrival timestamp lies inside `W` are counted.** Tokens a stream generated
   before `S` (while another stream was still prefilling) and after `E` are excluded from the
   numerator. The measured quantity is `A = Σ_i tokens_i(S, E] / (E − S)`.
3. **Prefill never enters a rate.** Per-stream prefill wall (`first_i − t_send_i`) is reported in
   its own column, and the aggregate divides by `E − S`, never by round wall time. The 242
   artefact existed precisely because a 100 s prefill was divided into a short decode delta.
4. **All four streams must succeed.** A round in which fewer than four streams return `usage` is
   recorded and excluded from the aggregate — with three streams you cannot compute a
   four-stream intersection, so it cannot produce a number for this row.
5. **Token counts come from the server, not from the client's chunk count.** `usage.completion_tokens`
   is the numerator; the SSE event stream supplies the times. See §5 for the one-token-per-event
   check that makes the two agree, and for the labelled proxy when they do not.

## 4. The arithmetic behind the shape (why 4 × 32,000 with 1,024 generated tokens)

| quantity | value | source / reasoning |
|---|---|---|
| per-stream prompt | **32,000 tokens** (`usage.prompt_tokens` target; content sized to 32,000 − measured chat-template overhead, which the probe stage reads from the server itself) | the reference protocol line the task pins: 32,000-token inputs |
| per-stream `max_tokens` | **1,024** | see below |
| total context in flight | 4 × (32,000 + 1,024) = **132,096** ≤ 196,608 (`context_capacity` of the measured deck, rows 4, max_sessions 4) → all four rows are resident for the whole window; no eviction or row-count limit is in play | deck fields read in §1 |
| regime containment | the window spans 32,000 → 33,024 tokens of context per stream, a **3.2 %** growth, so every measured token is a 32K-regime token. The deck's own 16,384 max would carry the streams to 48K mid-window, where the reference's own single-row number is 51.5, not 52.3 — a regime change inside the measured span | reference table in §0 |
| counted tokens | ~**4,096** generated tokens inside `W`; a single-token attribution error moves the aggregate by ≤ 0.025 % | 4 × 1,024 |
| span length | ~25–50 s, and the interval endpoints are event timestamps whose observed granularity is ~25 ms (measured in `probe_sse.py`: 8 tokens delivered at t = 0.161/0.189/0.216/0.236/0.236 s) → endpoint error ≤ 0.7 % of the span | probe run 2026-12-13 |
| why 3 rounds | within-session repeatability on this box is ~2.5 %, not 0.5 % (`AGENTS.md` trap 21), so one round cannot carry an interval; the reference itself published 3 trials, and 3 rounds matches their trial count at ~7 min of card time instead of the ~25 min a 4×192K round costs | trap 21 + the reference table |
| predicted prefill wall | ~95 s for 128,000 prompt tokens at the ~1,340 tok/s prefill this program shows at 12–84K; the 4×60,000 cold round in ledger row 18 took 151.5 s for 240,000 tokens (1,584 tok/s aggregate). **Measured per stream and reported separately.** | prediction; row 18 + `apu-official-bench-20261206` |
| round cost | ≈ 95 s prefill + ~40 s decode + 5 s gap ≈ **140 s**; 3 rounds ≈ 7 min, + serve ≈ 2 min, + restore ≈ 2 min | bounded per the every-card-call-under-a-timeout rule |

## 5. Instrument, and the one assumption the rates depend on

`steady4.py` fires the four requests from one process in one `ThreadPoolExecutor` batch (all four
connections open within ~50 ms) and writes, per stream, an `events-<round>-<sess>.jsonl` with a
client timestamp for **every** SSE `data:` line, plus the server's `usage` and `finish_reason`.
`summary-<round>.json` then contains `S`, `E`, per-stream rates, tokens inside `W`, the aggregate,
the ratio and the per-stream prefill wall — so the definition is recomputable from the records
(`--stage analyze` re-runs the analysis on stored records without touching the card).

**The assumption.** `usage.completion_tokens` is the token count; SSE events supply the times. If
the server batches several tokens into one event, event timestamps are *coarse* but still bound
each token's arrival. So the harness **verifies the 1:1 relation per request**
(`n_text_events == usage.completion_tokens`) rather than assuming it:

* measured at `draft_depth 3` (`probe_sse.py`, 2026-12-13, `max_tokens 8`): 8 SSE data lines,
  **6** choice-deltas, 4 text-bearing deltas carrying ~2 tokens each (" user wants", " only the"),
  `usage.completion_tokens` 8 → the drafted server **does** batch tokens per event, and every
  delta carries `index: 0`. That is exactly why the 242 artefact was computable-but-wrong, and why
  this harness checks the relation per request instead of trusting chunk counts.
* measured at `draft_depth 0` by the serve stage's own probe (`steady4.py --stage probe`, recorded
  in `records/probe-<model>.json` before any measured round): the report states the observed
  events-per-token for the arm actually measured.
* **pre-registered fallback.** If a round's streams are 1:1, the primary statistic is
  `aggregate_window_tok_s` (tokens inside `W` ÷ |W|). If any stream batches, that round's number is
  computed from the **rate sum** `Σ_i (N_i − 1)/(last_i − first_i)` and every table cell derived
  from it is labelled `rate_sum (per-token timestamps inexact)` — which is uniform-spacing within
  each stream's own decode span, a proxy, and says so. Both numbers are always written to the
  summary so the reader can see which definition produced the headline.

The probe stage also records the exact **chat-template overhead**
(`usage.prompt_tokens − /tokenize(content)`), which is how "32,000-token input" becomes a content
string of the right size, and confirms the service accepts `top_p` (the reference pins top-p 1.0)
without a 400.

## 6. Protocol fidelity

| reference | this window |
|---|---|
| temperature 1.0 | `temperature: 1.0` on every request |
| top-p 1.0 | `top_p: 1.0` on every request (accepted per the probe) |
| top-k 0, min-p 0 (= both disabled) | our request body sends no top-k and no min-p, which **is** "disabled" on this server; the served API has no `top_k`/`min_p` field in this surface, so sending one would risk a 400 without changing behaviour |
| undrafted arm | served from the `draft_depth 0` deck (§2) |
| headless, default high thinking | no `reasoning` field sent → the model's `default_reasoning_level: high`, matching their "default high thinking" |
| 32,000-token inputs | 32,000-token prompts per stream (§4) |
| 3 trials | 3 rounds |
| "aggregate steady-state throughput, not single-stream decode" | §3's definition, and §4's regime containment |

## 7. Rounds, statistics, and the decision rule

* 3 rounds, each `max_tokens 1024`, 5 s apart, one fire-batch per round, same prompt strings for
  all three rounds (the per-stream salt is fixed in `prompts-<tag>.json` and every prompt's sha256
  is recorded; `cached_tokens` must read 0 per stream — a nonzero value means the round measured
  the prefix cache, which is the row-18 failure mode and is reported as such).
* **Reported number**: per-stream rates (3 × 3 values), per-stream prefill wall, per-round
  aggregate, and the aggregate set `{A_1, A_2, A_3}`.
* **Ratio**: point `A_mean / 106.67` (their trial mean) and the **defended interval**
  `[A_min / 108.5, A_max / 105.7]` — our lowest round divided by their highest trial, our highest
  round divided by their lowest trial; the widest honest interval given three reference trials.
* **Label rule** (pre-registered): `INSIDE` iff every round's aggregate lies in [105.7, 108.5];
  otherwise the verdict names the direction and the distance ("3.3× below", "1.1× above") — no
  hedging either way.
* If the three rounds disagree by more than the 2.5 % repeatability floor (trap 21) the report
  states which rounds differ and quotes the spread instead of smoothing it.

## 8. Abort and restore policy

* `serve_deck.sh` refuses and reverts on its own if the measured deck does not come up ready
  (exit 4), and its restore path is the shared poller's fail-fast path (L4 contract C1: a terminal
  `registration: failed` costs seconds, not the 900 s timeout).
* Every stage runs under `timeout` (serve 1200 s, probe 600 s, measure 900 s, restore 900 s). One
  attempt per stage; a second hang is reported verbatim, not worked around.
* **A GPU fault is a STOP with no retry** (`IREE HAL driver_failure`, GPU reset, D-state process —
  traps 46/52): restore the pre-run units, verify, report the fault as the result.
* Restore = put the byte-exact pre-run unit files back (`pre-units/` + their sha sidecar, taken by
  `run_window.sh --stage pre` **before** anything was served), `daemon-reload`, restart
  `loom-serve-apu`, poll the restored model to `registration: ready` through the shared poller,
  run the 17×23 → 391 completion probe, restart `loom-pool-guard-apu`, and print
  `RESTORE-OK` with the before/after unit shas plus the live program sha.
* Recovery line if this session dies mid-window (identical to the restore stage):
  `ssh austinsr@192.168.6.143 'cd /home/austinsr/s4-steady-20261213 && ./run_window.sh --stage restore'`
* Boundaries honoured: strix-play only (never casper), no `systemctl` run locally, no inference
  infrastructure touched, scratch only under `$D/work` (repo side) and `/home/austinsr/s4-steady-20261213`
  (box side), never `/tmp`.

## 9. What this measurement does NOT claim

* It is not a single-stream number: it measures four rows sharing one device, which is exactly the
  reference's 4-stream row and nothing else.
* It is not the drafted arm: our d3 figure would need the d3 deck and their drafted band
  (118.5–122.2), and trap 45 / the drafting record say d3-vs-d0 is a per-workload trade on this box.
* It is not a prefill number: prefill wall is reported separately and excluded from the rate.
* It is one program (`bad80905`), one deck, one day, three rounds. Per rule 47b, if the program is
  replaced, this row is stale for the new program and must be re-measured, not inherited.
