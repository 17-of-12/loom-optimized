# The outcome instrument

**Status: design, borrowed deliberately.** No card needed to build it; nothing in this repository can be
judged without it.

## Why it exists

Every claim this project wants to make next is a claim about *behaviour*: does int8 KV cost anything at
depth, does LoopCD extract more reasoning per token, does a swapped table help. Our current instrument is
twelve executable coding tasks where fp8 and f16 both score 11/12, and
`docs/FP8-RESULTS.md:220` already states the limitation in the project's own words — "a 1-in-12
difference would be invisible".

A KL gate cannot answer any of those questions, because it is designed to detect *differences*, not to
decide whether a difference matters. So the instrument is not a nicety; it is the only thing that can
turn a behaviour change into a decision.

## Where the design comes from

The PopQA probe in `/home/user/projects/engram-transplant` (D-024, `research/M5B2A-ATTRIBUTION.md`) had
the same problem — judge a behaviour change against a model that already looks fine — and solved it with
a structure worth copying outright:

| element | their choice | why it transfers |
|---|---|---|
| **base-ignorance screen** | keep only items the base model scores 0/5 on, five prompt templates, greedy | removes ceiling effects; an item the base already answers cannot show a gain |
| **item count** | ≥ 200 measurement items, or report the real count and stop below 50 | makes a 20-point margin statistically visible |
| **strata** | frequency terciles | stops a win in the head from being reported as a win on the tail |
| **controls** | real / permuted / zeroed rows, plus param-matched FFN and LoRA | separates "the mechanism works" from "extra parameters help" |
| **statistics** | paired bootstrap, frozen analyzer, pre-registered margin, CI must exclude 0 | an analyzer written after seeing the data is not an analyzer |
| **claim tags** | `[measured]` / `[published]` / `[extrapolation]` / `[hypothesis]` | stops an estimate being quoted later as a measurement |

We should take all six. The one thing we cannot take is their subject matter: PopQA measures factual
lookup, and our work is judged by whether an agent completes engineering tasks.

## What our version measures

**Primary: task completion at depth, scored by execution.** Sixty to a hundred tasks in three families:

1. **Code repair** — a failing test, a source file, a stated constraint. Pass = the test suite exits 0.
2. **Symbolic/Lean goals** in the `lean-kernel` style — a goal, core-only tactics, pass = the module
   compiles and the axiom footprint is unchanged.
3. **Long-context retrieval-and-use** — a fact buried at 60 K/124 K depth that must appear in the answer
   *and* in a computed result, so a lucky guess does not pass.

Each task is scored by a subprocess with a timeout, exactly as `bin/quality.py` already did for the
12-task suite. No rubric, no model judging.

**Secondary, and the one that matters for agent work:** tokens per successful task, and premature
termination rate (answer emitted before the work is done — the failure mode LoopCD's own authors report).

**Stratification:** task difficulty tercile rather than corpus frequency, since our failure mode is
depth and complexity, not rarity.

## The design that makes it decisive

The trap in a before/after suite is that both arms look fine and the difference is 1–2 tasks. So:

- **Screen first.** Run each task against the current deployed program five times at temperature 0;
  keep tasks where it fails at least once. Tasks the base already solves are calibration, not measurement.
  If fewer than 50 survive, say so and stop — do not weaken the suite to reach a number.
- **Pre-register the margin.** Write, before the first candidate run, the smallest difference worth
  acting on. For a 60-item suite, 0.20 absolute is ~12 items; that is the same margin the PopQA probe
  chose, and it is the smallest one a bootstrap will separate from zero at that n.
- **Paired, not pooled.** Same tasks, same order, same seeds, candidate against control, paired
  bootstrap over tasks, CI excluding zero. A pooled comparison across different suites is how this
  project's 1.42× happened.
- **Report the whole table.** Every arm's pass count, tokens, premature terminations, and the CI. A
  headline without the arm table is not a result.

## How it grades the two candidates already in flight

**int8 KV** — arm A e4m3 (deployed), arm B int8+block, same suite at 32 K and at 124 K. The question is
not "is B better on average" but "does A degrade with depth relative to B". If A does not degrade, int8
ships nothing and the bytes stay unspent.

**LoopCD** — arm A stock three passes, arm B three passes with `ω`, both at full concurrency, measured on
pass count, tokens per success, and premature termination. A gain in tokens with a fall in pass rate is
a regression, not a win.

## What this does not do

It does not measure "intelligence". It measures whether a specific engineering task succeeds, which is
the only claim we are entitled to make and the only one an operator can act on.

It also does not replace the KL ladder. KL still answers "is this numerically the same function"; the
instrument answers "does the difference matter". Both, or neither.
