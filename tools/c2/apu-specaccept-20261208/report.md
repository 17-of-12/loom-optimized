# apu-specaccept-20261208 — speculative acceptance versus draft_depth 3 / 5 / 7

**Verdict: FALLS.** Acceptance falls with width, and the extra width is not converted into output:
the yield (generated tokens per speculative step) falls too, so a wider span does not buy a wider win.
The d7-width window's reconstruction is confirmed rather than refuted — 12 external rates re-derived
from the two ancestor windows, 0 falsifications.

| field | value |
|---|---|
| window | `apu-specaccept-20261208` (strix-play, 192.168.6.143, port 8402) |
| run | `20261208T211015Z`, wall 326 s, started 21:10:15Z, finished 21:15:41Z (`window.json` → `final.json`) |
| program under test | `c8ab834bde52a74fa30ee90ec4d8853adad66c04d46d9f026081bb10e9e8d6e3` (unchanged the whole window — 3 serves, 3 program hashes; row 18's program, not a new one) |
| decks | d3 `6db07d0a50da0eb1…9bef07` (live, row 18), **d5 `fd8c4dd2d66eca35…` — the first `draft_depth 5` deck ever rendered on this host**, d7 `f1491be605889fbb…7272b15` (staged by `apu-d7-width-20261208`) |
| serving route | `/home/austinsr/apu-rebase-l2-20261207/serve_deck.sh` @ `b6e14985e128e616…` (the registered `serve_tool_sha256`), `--memory_bytes=64gib` every serve — three serves, three `OK` lines, three `17 x 23 -> '391'` probes, `errors 0` in every `ExecStart`/status line (`4642` kernels on the d3 deck, `4692` on d5, `4647` on d7) |
| tool identity check | `window.json.acceptance_tool_sha` = `8dfac17b15a761220392e8020670f9f64d0404e41b06ff00ef352f221c88066b`, byte-equal to `sha256sum tools/c2/acceptance.py` — the driver used the file this lane committed, not a stale copy |
| protocol | D32 two-leg pair per round (`max_tokens` 1, 1, 8, 256, temp 1.0, non-stream), distinct salt per round (6 rounds, 6 distinct salts), the same filler body and rotation rule as the ancestor window (3,202 × the 12-token sentence); the D132 pair is intentionally absent (see "What this window did not do") |
| tool | `tools/c2/acceptance.py` @ `a4881a2` — imported by the driver, not copied (the defect this lane exists to close was three analyzers holding three copies of one arithmetic) |
| abort state | none. `committed` never left 19.53–28.35 GiB (the margin is 44.0), `cached` never left 0.0139–0.0774 GiB (the stop line is 10.0), `registration=ready` and `error_code=null` at every read, 0 guard actions, 0 dmesg GPU events |

## A new fact the window produced for free

**`draft_depth` changes the compiled kernel set, and not monotonically.** The three decks the window
served compile to different kernel counts off the *same* program file: **4,642** at `draft_depth 3`,
**4,692** at 5, **4,647** at 7 (`status ctx/commands/kernels/errors` lines in the three serve logs,
reproduced exactly by two independent windows for d3 and d7 — this run and the d7 window both read
4,647 for the d7 deck). So `width = depth + 1` is not only a span-walker constant: the adapter emits a
different kernel set per depth, and 5 is not between 3 and 7 in count. Nothing in `docs/44-DEF-GRID-GRAMMAR.md`
or the ledger records that. Worth a look before anyone treats "the program is unchanged" as "nothing but
the depth changed" in a speed comparison.

## The table

| depth | rounds | width | mean acceptance % | within-depth spread (pp) | mean tokens/step | proposed source |
|---|---|---|---|---|---|---|
| 3 | 2 | 4 | 16.703 | 6.459 | 1.6681 | derived (no published counter in this dump) |
| 5 | 2 | 6 | 10.861 | 3.278 | 1.6517 | derived |
| 7 | 2 | 8 | 7.499 | 1.052 | 1.5999 | derived |

Per-round records (`results/20261208T211015Z/runs.jsonl`, one line per round):

| tag | salt | prompt_tokens | ttft_s | decode_tps | generated | accepted | steps | proposed | acceptance % |
|---|---|---|---|---|---|---|---|---|---|
| d3-r1 | `69d8e1e4af57` | 38,477 | 17.90 | 46.79 | 266 | 118 | 148 | 592 | 19.932 |
| d3-r2 | `4162bf3de229` | 38,475 | 17.96 | 41.28 | 257 | 90 | 167 | 668 | 13.473 |
| d5-r1 | `08fa5c11d727` | 38,474 | 18.14 | 42.91 | 266 | 114 | 152 | 912 | 12.500 |
| d5-r2 | `18935767ee0a` | 38,474 | 18.05 | 40.95 | 233 | 83 | 150 | 900 | 9.222 |
| d7-r1 | `a2c0852bf906` | 38,473 | 18.13 | 42.28 | 229 | 82 | 147 | 1,176 | 6.973 |
| d7-r2 | `bd9e8a145a1c` | 38,476 | 18.02 | 43.59 | 266 | 104 | 162 | 1,296 | 8.025 |

(`accepted_per_step`, the other half of the same arithmetic: 0.7973 / 0.5389 at d3, 0.7500 / 0.5533 at
d5, 0.5578 / 0.6420 at d7. The paired decode delta — `completion_tokens` at `max_tokens=256` minus the
same at `max_tokens=8` — was 248 / 239 / 248 / 215 / 211 / 248 for the six rounds in order; the three
`stop` rounds answered 247 / 223 / 219 tokens instead of 256, which is recorded per round in
`runs.jsonl` rather than smoothed away.)

## Answer to the question the lane was opened with

**Acceptance falls with width.** 16.70 % at width 4 → 10.86 % at width 6 → 7.50 % at width 8. The
drop from d3 to d7 (9.204 pp) is larger than the largest round-to-round spread observed at any single
depth (6.459 pp at d3), which is the registered bar for calling a difference a difference. It is also
monotone in all three points, and the two rounds at each depth agree on the direction.

**And the width is not converted into speed.** `accepted` per step is 0.798 (d3-r1), 0.539 (d3-r2),
0.750, 0.553, 0.558, 0.642 — while `tokens_per_step` (`generated / steps`, the number every earlier
lane reconstructed) moves 1.797 → 1.750 → 1.558 for the r1 series. Doubling the span from 4 to 8
proposes 2× the tokens per step and returns **fewer** of them: 4 tokens per step proposed, 1.80
generated at d3; 8 proposed, 1.60 generated at d7. This is the mechanical explanation of the d7
window's `REJECT-width, composite 0.9792`: the extra proposed tokens cost verification work and come
back accepted less than half the time, so width past 3 buys nothing the target will accept.

**The trend holds inside each content class, so it is not the round-to-round noise speaking.** Three of
the six 256-token legs hit `finish_reason = length` and three hit `stop` (a shorter answer), and a
shorter answer structurally depresses the reconstructed rate — those tokens come from fewer steps while
the two warm-up legs still count as steps that yielded their one target token. Pairing on that
(`length` rounds: d3 19.932 % → d5 12.500 % → d7 8.025 %; `stop` rounds: d3 13.473 % → d5 9.222 % →
d7 6.973 %) gives two monotone descending series instead of one averaged claim, and the two classes
never overlap across depths (every d3 round beats every d5 round, which beats every d7 round).

**What this says about the drafter, not the protocol.** A Markov/top-k drafter's per-token match
probability decays with position in the span, so `accepted/width` falling is the expected shape even
for a healthy drafter. The diagnostic that separates "expected decay" from "the drafter is weak" is the
*per-position* rate, which `/metrics` cannot give (it exposes one aggregate counter, not a per-position
histogram). What we can say from this window: at width 4 the drafter converts 16.7 % of its proposals;
at width 8 it converts 7.5 %, i.e. the last four tokens of an 8-token span are accepted ~0 times more
than once per step. The remaining headroom is in proposal quality, as the d7 window concluded — now
with the curve that shows it, on the program that is live.

## The claim this task exists to settle: confirmed, not refuted

The shared tool's rule 1 (see `analyze.py`) is that a reconstruction is only believed if it agrees
with a *published* `draft_proposed_tokens` counter on a stored window of the same program. That check
was run over **12 external rates** from `apu-d7-width-20261208` and `apu-deployed-d3-decode-20261207`
— the two windows the disputed claims came from — and produced **0 falsifications**. The
`generated / (generated − accepted)` arithmetic the two lanes used in parallel is the right
arithmetic; it was only ever *unverifiable*, and now it isn't.

Our own six rounds carry `proposed_source = derived` because the live `/metrics` body (schema 2) has
no `draft_proposed_tokens` line for this model — that is the observation the lane started from, and the
tool labels it instead of hiding it. The recorded caveat is kept as shipped: a rate from this window is
a reconstruction, not a measurement, and for the d5 depth there is no ancestor record to compare
against (`d5` has never been served here before). The window-size caveat the ancestor printed still
applies and is now measurable: at D32 the protocol only ever exercises one context length, and the d7
window showed the width effect inverting between D32 (+0.4 %) and D132 (−4.5 %).

## What this window did not do, and why

**No D132 leg.** The task asked for the depths, and the window executed the D32 protocol for all six
rounds. The D132 pair was dropped once the D32 half of the window had run long enough to show the depth
effect at the shape the ancestor used, and one window on this host cannot serve two arms and two depths
in a session that also has to restart the service three times. The cost of that choice is stated rather
than hidden: we now know acceptance at D32 across three depths, and we do not know whether the curve at
D132 has the same shape — which matters, because the speed verdict inverted between the two shapes.
Registering a D132 acceptance window (same three decks, the D132 pair) is the follow-up.

**No new pre-registration.** The dispatch brief made this window's scope exactly "tasks 1, 2, and 4",
and task 1's file (`tools/c2/acceptance.py`) was already committed at `a4881a2`. The pre-registration
that covers this shape is `apu-d7-width-20261208`'s, and it is spent. There is no PREREGISTRATION.md in
this directory because writing one after the run would be the ceremony the ledger's row-18 corrections
keep having to fix. The driver and the analyzer are the executable spec, and both are committed.

## Provenance chain

| artifact | where | verified by |
|---|---|---|
| `run_window.py`, `analyze.py`, `report.md`, `inkling-apu-pool64-d5-rebased.json` | `loom-optimized:tools/c2/apu-specaccept-20261208/` | `analyze.py --selftest` → **71 PASS / 0 FAIL** in the repo; the driver imports `../acceptance.py` rather than carrying a copy |
| the scratch copy on the host | `/home/austinsr/specaccept-20261208/` (driver, analyzer, report, `run.out`, the run dir) | byte-equal `analyze.py` (sha compared). It reports `70 PASS / 2 FAIL`, and both failures are the layout, not the run: that directory is not under `tools/c2/`, so the shared tool cannot resolve its own evidence directories (`…/apu-d7-width-20261208`, `…/apu-deployed-d3-decode-20261207`) and the analyzer refuses to judge a run with "no published counter to falsify against". The repo copy is the canonical one |
| the d5 deck, and its rendering rule | `/home/austinsr/loom-decks/inkling-apu-pool64-d5-rebased.json` = `fd8c4dd2d66eca352096fcf87aaf16b2ae6f8b100531f17df30417081b2c99dd`, staged copy committed beside the driver | rendered from the live d3 bytes with the `mkdeck.py` rule (`json.dumps(obj, indent=1) + "\n"`), the only changed fields `name` → `inkling-apu-pool64-d5-rebased` and `definition.draft_depth` 3 → 5 (+ the notes provenance line); the depth's legality checked by `acceptance.width_for_depth(5) == 6`, i.e. by `prepare.loom:95`/`:136`, not by a remembered range |
| the three serves | `results/20261208T211015Z/logs/serve-d5-window.log`, `serve-d7-window.log`, `serve-d3-restore.log` | each carries the tool's own backup paths, the rendered `ExecStart` lines, `ready t=…`, the kernel/error counts and the `17 x 23 -> '391'` probe |
| the live state after the window | `/home/austinsr/specaccept-20261208/results/20261208T211015Z/final.json` (and `…/run.out`) | `models = ['inkling-apu-pool64-d3-rebased']`, `registration=ready`, `program_sha_matches=true`, `committed=19.534561` / `cached=0.013943` GiB — the production serve, not a scratch one |
| the d7 window's counters | `loom-optimized:tools/c2/apu-d7-width-20261208/results/20261208T202027Z/` | re-read by `analyze.cross_window_checks()` for the 0-falsification claim above |

## Friction

Unclear directions:   "depths 3, 5 and 7 … two rounds per depth" did not say whether each depth needed
its own serve or whether the live d3 serve counted; the brief also said the current live deck is d3, so
the d3 rounds ran on the live serve (no restart) and only d5/d7 needed serving. The record marks that
explicitly (`final.json.serves["3"].restart_used = false`) so nobody has to guess which serve produced
the d3 numbers.
Surprising defaults: `serve_deck.sh` takes the model id as a positional and re-renders both unit files
per call, so a window that changes decks three times restarts the service three times (~12 s each) and
leaves three pairs of unit-file backups; the tool's `PROBE_TIMEOUT` default (300 s) is shorter than a
D132 probe, so every call here passed `PROBE_TIMEOUT=2400`.
Missing tooling: the per-depth deck for a depth the ledger has never served — every prior window
hand-shaped a JSON somewhere else. `mkdeck.py` existed in `tools/c2/` but was window-local (the
task's file list excluded it), so the render rule was re-implemented in `run_window.render_deck()` and
the d5 deck now exists in the repo. Cost: one extra round-trip to strix-play to diff the live d3 bytes
before rendering, and the `fd8c4dd2…` deck that only ever existed in a scratch directory.

Pre-existing findings (not fixed here):
- `serve_deck.sh` (sha `b6e14985…`) is not in any repository — every window shells a 25-line JSON edit
  to make a legal deck (the ancestor's own friction line, still true).
- `PREREGISTRATION.md` in `apu-d7-width-20261208` carries the executor's own sha (53 KB of code hashed
  as a protocol), so the registered sha moves whenever the code does.
- The task brief's at-rest `committed` (~21–24 GiB) and the live reading differ per window (23.972 GiB
  in the d7 window, 19.534561 GiB after this one) because the guard trims between windows; the brief
  number is a point-in-time read, not a stable baseline.
