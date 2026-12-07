# PLAN — does the published reference package also diverge at ≥2 prefill epochs?

**Status: PRE-REGISTERED, NOT RUN.** Written 2026-12-06 on venus, read-only. No request has been
sent, no service touched, no package inspected on `strix-play`. The box is in another window
tonight. This file is the protocol; it is committed **before** the first graded request of the
window, and the window's report must paste the commit that carries it.

**Companion:** `FINDINGS.md` in this directory (the assertion, the repro, the mechanism candidates).

---

## 1. The question, and why this experiment

`FINDINGS.md` §1-§3 establish that our production program, at `temperature 0` with the prefix cache
**off** (`cached_tokens = 0` in-band), returns three different greedy outputs for one 32k prompt
while 2k is byte-identical. The flip sits at the second 4096-token prefill epoch.

That leaves two families of explanation, and they demand opposite follow-up work:

- **(P) Our package.** The engine's multi-epoch prefill is sound, and something in *our* program's
  kernels or in *our* fp8-KV state path produces different bytes across runs. → bisect our kernels.
- **(E) The engine or the model.** The divergence is in the shared serving path or in the model, and
  our program only amplifies it. → stop bisecting our kernels; file upstream.

No amount of reading `llm.loom` can separate them: `FINDINGS.md` §8 records that the launch schedule,
the `%origins` records and the page map are all **runtime inputs** that the program file does not
contain. The separation has to be empirical, and it has exactly one clean form — **run the published
reference package on the same box, under the same deck constraints, and ask it the same question.**

The discriminator is **intra-arm**: each package is asked only whether *its own* three runs agree.
Nothing compares the two packages' outputs to each other. That is deliberate — the two packages have
different tokenizers, different text quantisation (nvfp4-q8 + f16 KV vs our fp8 KV) and different
program shapes, so a cross-package output comparison would be meaningless, while an intra-arm
determinism test needs none of those to match.

---

## 2. Objects, with their pins

| object | identity | source of the pin |
|---|---|---|
| **arm A** (ours) | package `~/models/Inkling-attnv2-pool64`, `program/llm.loom` sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`, 5,855,509 B | `apu-determinism-20261203/RESULTS.md`; local byte-identical copy `apu-spanl1-lds-20261203/base.llm` (re-hashed 2026-12-06) |
| **arm R** (reference) | `datayoda/Inkling-2-Mini-Swift-loom` at `~/models/Inkling-2-Mini-Swift-loom`, `program/llm.loom` sha256 `a0c2d09a893c3bb5bed02db9b563b66098c53b16eddf5a8589b29c195adc1fc5` | `apu-reference-diff-20261203/NOTES.md` §"Reference package"; local byte-identical copy `apu-prefill-port-20261203/work/ref.llm`, re-hashed 2026-12-06 (`sha256sum` → `a0c2d09a…adc1fc5`, 8,009,177 B) |
| host | `strix-play` (192.168.6.143), gfx1151, `hrx_loom 0.3.0`, one `loom-serve` resident at a time, port 8402 | as above |
| production deck | `~/loom-decks/inkling-apu-pool64.json` (`prefill_capacity 4096`, `draft_depth 0`, `continuation_epochs 1`, `prefix_cache_capacity 8`, `rows 4`, `context_capacity 196608`) — repo copy `deploy/inkling-apu-pool64.json` | read 2026-12-06 |
| reference deck | `tools/c2/apu-reference-diff-20261203/deck-inkling-2-mini-swift-loom.json` (its own preset: `rows 4`, `context_capacity 262144`, `prefill_capacity 4096`, `max_tokens 8192`, `draft_depth 3`, `continuation_epochs 1`, `prefix_cache_capacity 8`) | read 2026-12-06 |
| prompt | `apu-determinism-20261203/results/prompts-fit.json` → `depths["32k"].text` (88,093 chars; 31,996 tokens **under arm A's tokenizer**; sha256 `87a94251db5946e4b67c0dbec7a3fe5ab8cf681eaad8918ca147a418bcf16569`) and `depths["2k"].text` (5,387 chars; 1,996 tokens; sha256 `e635c5f3808cce0e69b1386c12ed5b8c52c25fa9e460ce15bb664600997a281f`) | committed artifact, re-read 2026-12-06 |

> **Correction (2026-12-07, record repair):** the prompt row's char counts do not match the
> committed artifact. `depths["32k"].text` is **88,171 chars** (not 88,093) and `depths["2k"].text`
> is **5,511 chars** (not 5,387) — both `wc -c` of the text as stored in
> `apu-determinism-20261203/results/prompts-fit.json`, unchanged since its commit `ea9068d`. The
> two pinned sha256 values in the row are correct. The token counts (31,996 / 1,996, arm A's
> tokenizer) are separate measurements and are untouched. See `FINDINGS.md` §2's correction block.

**The reference package is present on `strix-play` and absent on venus.** `~/models` exists on venus
and is empty; the package was fetched to `strix-play` on 2026-12-03/04 and left in place inert
(`apu-reference-diff-20261203/NOTES.md` §Restore: "Left in place (inert): reference package in
`$HOME/models/Inkling-2-Mini-Swift-loom` (~18 GiB)"). This plan does **not** assume that is still
true — P0 below refuses if it is not.

---

## 3. Pre-registration

### 3.1 Phases (each has a hard timeout; the driver's EXIT trap restores production on any non-zero exit)

| phase | what it does | refuses if |
|---|---|---|
| **P0 preflight** | hostname `strix-play`; both units active; `~/models/Inkling-2-Mini-Swift-loom/program/llm.loom` exists and its sha256 == `a0c2d09a…adc1fc5`; `df -h $HOME` ≥ 45 GiB free; production program sha == `4632583b…`; `/dev/kfd` held only by the unit's MainPID; `MemAvailable` > 40 GiB; dmesg/journal fault baseline recorded | any check fails → **stop, name the failing check, send no graded request** |
| **P1 arm A cap0** | render `~/loom-decks/inkling-apu-pool64-detcap0.json` from the production deck changing **only** `definition.prefix_cache_capacity: 8 → 0`; verify by diffing the two decks that no other field differs; serve at `--memory_bytes=64gib`; verify registration ready + 0 compile errors + a `391` completion | deck differs in more than that field; registration not ready; compile errors ≠ 0 |
| **P2 arm A graded** | 3 reps of the 32k prompt, sequential, one request in flight, distinct `X-Loom-Session` per rep; then 2 reps of the 2k prompt | live program sha drifts before any request |
| **P3 arm R cap0-d0** | render `~/loom-decks/inkling-2-mini-swift-detcap0-d0.json` from the reference deck changing **exactly two** fields: `definition.prefix_cache_capacity: 8 → 0` and `definition.draft_depth: 3 → 0`; diff-verify; serve the reference package at `--memory_bytes=64gib` | same refusals as P1 |
| **P4 arm R fit + graded** | `POST /tokenize` the **same prompt bytes** against arm R, record the measured count (its tokenizer differs); require **≥ 8,192** tokens (two epochs at `prefill_capacity 4096`); then 3 reps of the 32k prompt and 2 reps of the 2k prompt, same shape as P2 | measured count < 8,192 → arm R is **VOID**, not deterministic |
| **P5 arm R control d3** | re-serve the reference deck with `prefix_cache_capacity: 0` and `draft_depth: 3` (its own preset), 3 reps of the 32k prompt | as P3 |
| **P6 restore + verify** | re-serve the production deck (`inkling-apu-pool64`, `64gib`, tag `detdef-restore`); verify program sha `4632583b…`, `registration=ready`, a real `391` completion, both units active, `/dev/kfd` held only by the unit, deck `prefix_cache_capacity == 8` | any check fails → report FAIL, leave the backups in place, name the check |

Every phase boundary writes a JSONL record; the live program sha is re-read and compared before
**every** request (the pattern `det.py --phase run` already implements).

### 3.2 The request (identical for both arms, verbatim)

```json
{"model": "<arm's model id>",
 "messages": [{"role": "user", "content": "<prompt bytes, verbatim>"}],
 "max_tokens": 256, "temperature": 0, "stream": true,
 "stream_options": {"include_usage": true}}
```

plus header `X-Loom-Session: detdef-<arm>-<depth>-r<n>`. **No** `top_p`, `top_k`, `min_tokens`,
`ignore_eos`, `draft` — `FINDINGS.md` §5.2 records that the prior window's prose listed fields its
code never sent; this plan sends only what it means to send.

### 3.3 The observable, and the validity guard that makes it meaningful

Per rep: `h = sha256(reasoning_content + "\n===REASONING===\n" + content)`, and
`cached = usage.prompt_tokens_details.cached_tokens`.

> **Correction (2026-12-07, record repair):** the reasoning-first form above is this lane's
> pre-registered observable, implemented by `m3_dirty_arena.py` (`h_a5`). The earlier lane's
> instrument `apu-determinism-20261203/det.py:227` computes the content-first form
> `sha256(content + marker + reasoning)`, matching that lane's own pre-registration and every
> committed receipt there; it is **not** an implementation of this form. The M3 control recorded
> both orderings per rep and they agreed (`M3-REPORT-20261207.md`). See `FINDINGS.md` §2's
> correction block.

**Decision, per arm:** `distinct(h)` over its 3 reps at 32k.

**Validity guard — an arm is VOID, and must be reported VOID rather than deterministic, if any of:**

1. `cached != 0` on any rep (the cache-off condition did not hold in-band);
2. `len(reasoning_content) == 0` on all 3 reps — the observable is degenerate. **This is not a
   hypothetical:** `FINDINGS.md` §5.1 shows arm A's content channel was empty in 39/39 rows at
   `max_tokens 256`, so a content-only hash there hashes `sha256("")` and can never fail. The guard
   is the reason this plan hashes the *concatenation* and checks non-emptiness.
3. `finish_reason != "length"` on any rep (a truncated or refused run is not a determinism sample);
4. arm R's measured prompt tokens < 8,192 (it never reached a second prefill epoch, so it was never
   asked the question).

An arm that passes the guard and shows `distinct == 1` is **deterministic**. An arm with
`distinct >= 2` is **non-deterministic**.

### 3.4 Decision rules — written before the first graded request

Let `A32` = arm A's distinct count at 32k, `R32` = arm R's at 32k, `A2`/`R2` = the 2k controls,
`R32_d3` = the draft-depth-3 control.

| rule | condition | verdict | what it means, and what we do next |
|---|---|---|---|
| **D-A** | `A32 >= 2`, `R32 == 1`, all guards pass | **the defect is in our package** | the engine *can* be deterministic across prefill epochs on this box, so the epoch machinery is not inherently racy. Next: bisect **our** program at **8k**, not 32k — the ablation ladder (`tools/c2/ablation/`, `reproduce_program.sh`) against the 8k prompt with the same 3-rep cap0 observable, halving the kernel families. |
| **D-B** | `A32 >= 2`, `R32 >= 2`, all guards pass | **the defect is in the engine or the model** | our kernels are an amplifier, not the cause. Stop bisecting kernels. File upstream with both program hashes, both decks, the shared signature (reasoning-only, chars ~126–367, flip at epoch ≥ 2), and the fact that it survives `prefix_cache_capacity 0`. |
| **D-C** | `R32 == 1` at `draft_depth 0` but `R32_d3 >= 2` (or the reverse) | **the path difference is speculative decoding** | a third outcome, and a narrower one than D-A/D-B: the reference's determinism depends on whether speculation is on. Report as such; it implicates the *decode/prefill epoch mixing* that `consistency.py:122-124` already names as a near-tie cause. |
| **D-void** | any arm trips a §3.3 guard | **inconclusive** | report the guard that tripped, verbatim, with the raw rows. Do **not** substitute another prompt, another `max_tokens` or another deck to force a verdict. |
| **D-null** | `A32 == 1` (arm A does **not** reproduce in this window) | **the window is void for arm A** | cross-window state differs from the 2026-12-04 window. Do not read D-A/D-B off it. Re-run P1-P2 once; if it still does not reproduce, the defect is not reproducible on demand and that is itself the headline — report it as such. |

**Both D-A and D-B are informative.** There is no outcome in which this window produces nothing,
except D-void and D-null, and those are reported as failures rather than smoothed into a verdict.

### 3.5 What this plan does **not** control for (stated, not hidden)

- **`context_capacity` differs**: 196,608 (arm A) vs 262,144 (arm R's preset). Changing it was
  declined because it is a capacity field whose change can alter compilation and registration, and
  the discriminator is intra-arm. Recorded as a residual difference.
- **Text quantisation and KV dtype differ** (nvfp4-q8 text + f16 KV vs our fp8 KV). This is *why*
  D-A cannot be read as "our kernels race": D-A also says "or our fp8-KV state path", and the plan
  does not distinguish those two. Only D-B is a clean statement.
- **Tokenizer differs**, so "the same prompt" means the same **bytes**, not the same token count.
  P4 records arm R's measured count; the ≥8,192 requirement is what makes the comparison valid.
- **`max_tokens` in the decks differs** (16,384 vs 8,192); the request overrides it to 256, so this
  is inert, but it is listed so nobody has to re-derive it.
- **Not in scope:** the 4,096/4,097 epoch-vs-resource scan (`FINDINGS.md` §6 M1), the
  `--print_device_statistics` dispatch-count check (§6 M2), and the dirty-arena control (§6 M3).
  Each is cheaper than this window and each is a separate pre-registration.
  **Update (2026-12-07, record repair):** the dirty-arena control is no longer unrun — it has its
  own pre-registration and result: `M3-PREREG-20261207.md` (commit `ec10241`) and
  `M3-REPORT-20261207.md`, verdict **`refuted`** (rule M3-B) for arm B at cap 16, with the
  cache-cold limitation stated in the report (`lean-kernel:docs/50-OPEN-ITEMS.md` row 26). The M1
  scan and the M2 dispatch-count check remain unrun and carry no receipt; this plan's D-A/D-B
  separator (reference package `a0c2d09a…`) also remains unrun.

---

## 4. Cost estimate, and the restore

| item | estimate |
|---|---|
| arm A 32k prefill | ≈22.7 s TTFT per rep (measured, `apu-determinism-20261203/results/cost.json`) → 3 reps ≈ 70 s |
| arm A 2k | ≈1.2 s per rep → ≈3 s |
| arm R 32k | the reference prefills ≈1.45–1.58× faster than arm A on this box (`apu-reference-diff-20261203/NOTES.md` §"Five workloads": 2,354/2,360 vs 1,622/1,591 tok/s) → ≈15 s per rep → ≈45 s |
| reference registration | 12 s measured cold; 6 s warm |
| serves | 4 (A-cap0, R-cap0-d0, R-cap0-d3, restore) + trap |
| total device time | **< 5 minutes**, excluding serve restarts and reference-package load |

Restore: `serve_deck.sh ~/loom-decks/inkling-apu-pool64.json inkling-apu-pool64 64gib detdef-restore`
backs the units up into `~/deploy-backups/`, refuses to overwrite a backup, restores on any failure,
and its final step runs one real completion. The window driver wraps it in an EXIT trap that restores
and then verifies, per AGENTS.md trap 29. Reference package and both test decks stay in place inert,
as the 2026-12-03 window left them.

---

## 5. Reporting obligation

The window's report must paste: the commit carrying this `PLAN.md`; P0's read-back lines; both
decks' diffs; every rep's `cached`, `finish`, `len(reasoning_content)`, `len(content)`, `h`; the
`distinct(h)` per arm; which of D-A / D-B / D-C / D-void / D-null fired; and P6's verification block.
Claim vocabulary per AGENTS.md §7 — `tested` for the verdicts, and for D-A the explicit caveat that
it does not separate "our kernels" from "our fp8-KV path" (§3.5).

---

## Friction

**Unclear directions:** the task said "the same box" without naming it, and named
`$HOME/models/Inkling-2-Mini-Swift-loom` — a path that exists on venus and is **empty** there. The
package is on `strix-play`. I wrote the plan against `strix-play` and made P0 a hard refusal rather
than an assumption.

**Surprising defaults:** the reference deck's own preset carries `draft_depth: 3` while our production
deck carries `draft_depth: 0`. A naive "same prompt, same deck field" comparison would have mixed a
speculative-decoding difference into a determinism verdict. P5 exists only because of that field.

**Missing tooling:** no driver in the tree sends the *same prompt bytes* to two packages with
different tokenizers and records both measured token counts. `bench_common.Package` can tokenize for
one package; nothing cross-checks that two arms were asked the same *question* in epochs. P4 hand-rolls
that check with a single `/tokenize` call and a ≥8,192 floor.