# PLAN.md — apu-bf-deploy-20261205 (arm BF = arm B + the `far` port)

Window: `tools/c2/apu-bf-deploy-20261205/` · plan_version 1 · status **pre-registered
2026-12-05 (protocol commit before the first graded request; the precommit anchor is
`PRECOMMIT.json`, copied to `data/plan_commit.json` by `driver.py init`)**.

Author: this branch. The decision is computed by `gate.py` (committed in the protocol
commit, before the first invocation) from `plan.json` + `data/records.jsonl` alone — no
live query, no hand arithmetic, no statistic chosen after seeing data (docs/TOOLING.md
rule 4).

## Question

Does arm BF — arm B (span_l1 KV staged through LDS, decode 189.294 → 143.398 ms/token
at 4x192K, in production since the apu-spanl1-deploy-20261205 gate KEEP) composed with
the arm-F `far` prefill port — cut single-row 126k prefill TTFT by **≥ 15 %** versus
arm B, **without changing what the model answers**? If so, deploy BF to production with
the full discipline used for arm B and prove it end-to-end with two consecutive
4-session 192K soak rounds.

The deciding measurement is **inherited verbatim** from
`tools/c2/apu-far-port-20261205/PLAN.md` (single-row 126k TTFT, cap0 decks,
`max_tokens 4`, two warm rounds plus three position-aligned pairs). That plan recorded a
known gap: "Arm F is derived from arm A, so a promotion decision also needs either
(i) arm F re-based onto arm B, or (ii) a second registered pair arm B vs arm F." This
window resolves it by (i): BF is arm B's source with the far port applied, and the
registered pair is **B vs BF**.

The far plan's own gate was `median(TTFT(F_i)/TTFT(A_i)) <= 0.85` over three
position-aligned pairs. The inherited gate, re-based to the incumbent:

> **PASS iff n == 3 and median(TTFT(BF_i) / TTFT(B_i)) <= 0.85**

Anything else is a fail and is recorded as a fail — including `n < 3`, which cannot be
patched by re-running after the fact. **If the gate fails, or the content check
diverges: do not deploy; keep B in production; report the measured ratio.**

## Arms

| arm | program | sha256 | role |
|---|---|---|---|
| B | `$HOME/models/Inkling-attnv2-pool64-spanl1lds/program/llm.loom` (= the production program) | `bbd1589a3001d31d…9e59d426` | incumbent (in production) |
| BF | `$HOME/models/Inkling-attnv2-pool64-bf/program/llm.loom` | `854354a3579fe000…077360` | candidate (B + far port) |

Both arms are served by **cap0 decks** (`prefix_cache_capacity 0`, everything else
field-identical to the arm-B deck, `--memory_bytes=64gib`):
`inkling-apu-pool64-b-cap0` (model id for B) and `inkling-apu-pool64-bf-cap0` (model id
for BF). cap0 removes the prefix cache from the equation entirely: with a single row and
sequential rounds the pool is fresh after every serve, and `cached_tokens == 0` is the
expected cache state at every position (the far plan's round-valid rule).

### The composition (task step 1, done before this plan was written)

BF was built **both ways** and the two are byte-identical:

* far port (`apu-far-port-20261205/work/patch_arm_f.py`) applied to arm B's source
  (`apu-spanl1-lds-20261203/patched_a.llm`);
* span_l1 patch (`apu-spanl1-lds-20261203/patch_spanl1_lds.py`) applied to arm F's
  source (`apu-far-port-20261205/work/arm_f.llm`).

Both patchers accepted the composition; both outputs are sha256
`854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360` (5,909,119 B,
84,392 lines). `work/verify_composition.py` (fail-closed, `work/composition.json`)
verified at the kernel level:

* the `g_ink_attn_split_span_l1` kernel block of BF is **byte-identical to arm B's**;
* the `g_ink_attention_flash2_ts2`, `g_ink_attention_flash2_ts2_rdna4`,
  `g_ink_attention_flash2_far` and `g_ink_far_zero` kernel blocks of BF are
  **byte-identical to arm F's**;
* of the 164 kernels shared with arm A, **161 are byte-identical to arm A's**; the only
  three that differ are exactly ts2, ts2_rdna4 (the far patch) and span_l1 (the B
  patch); the only kernels new versus A are `far` and `far_zero`;
* the line-level diff of B→BF is confined to the far patch's documented regions
  (ts2 56 lines, far 590, far_zero 23, ts2_rdna4 1, driver 66 — the three new global
  allocas and the launch wiring); the line-level diff of F→BF is confined to the
  span_l1 kernel (29 lines);
* machine code (gfx1151, loom-compile 0.3.0, whole-program context, 137 roots, 0
  failures): F vs BF combined objects
  `cc21c5658481ea73…` (746,840 B) vs `20810eb559c43f07…` (746,840 B) —
  **136 of 137 kernels byte-identical; the only different kernel is
  `g_ink_attn_split_span_l1` (9,120 → 11,336 B, the span_l1 staging)**, and
  `far`/`far_zero`/`ts2` are present in BF and byte-identical to F's
  (`work/perkernel-f-vs-bf.txt`). The far port does not perturb any other kernel's
  machine code, and BF's whole-program compilation is clean — the registration safety
  net for the three new global allocas (the far plan's deploy-time risk §4; a launch
  OOM, not a compile error, would be caught by the registration + the soak).

## Protocol (fixed before the first invocation)

Inherited from the far plan, operationalized for this box:

* One row per round, **126,000 prompt tokens** (the pinned fitted prompt is
  **125,996** tokens; the accept band is [125,500, 126,500] — see the prompt below),
  `max_tokens 4`, **cap0 decks**, temperature 1.0 (deployment comparison, rule 1 —
  never mixed with the greedy four-session numbers).
* **Two warm rounds per arm, then three measured rounds per arm.** Pair *i* = (B_i,
  BF_i) is measured at the **same deck position**: the i-th round after a fresh serve.
  The cap0 serve restarts the unit and resets the pool, so "the same pool state before
  the pair" is the post-serve baseline, recorded in the swap record and re-checked
  (±5 % of committed bytes) before each graded round. The third measured round is
  mandatory, not optional: the third-vs-fourth position artifact alone is ~21–25 ms, so
  with fewer than three rounds an arm effect cannot be separated from a position effect,
  and with more the arms stop being position-aligned.
* Arms alternate within a position (**B then BF**) so arm order cannot correlate with
  position.
* A round counts only if: the row is `ok`, `finish_reason` in {stop, length},
  `prompt_tokens` within [125,500, 126,500], the server's own usage accounting reports
  the expected cache state for that position (`cached_tokens == 0`, cap0), and TTFT
  comes from the service's own accounting — operationalized (pre-registered here,
  before the first graded request) as: **the wall time on the live service stream from
  request start to the first non-empty delta chunk, with the token/cache accounting
  that validates the round taken from the server's `usage` object, never a client
  estimate, and never the benchmark instrument** (rule 7: instrument microseconds are
  not service microseconds; the benchmark folds different buffer base addresses into
  immediates). This is the same capture contract the apu-reference-diff-20261203
  126k measurement and the apu-spanl1-deploy-20261205 window used on this service.
* Nothing may be excluded after the fact except a round whose raw row fails the
  above; every exclusion is written to `data/records.jsonl` with its reason. No
  suspect list, no re-runs.
* The production box is never left in a variant state at the end of the window:
  gate PASS → production runs BF (verified); gate fail or content fail → production
  runs B (verified). The emergency trap converges to B unless the gate has finalized.
  Every round's `PROGRAM` read-back must match the arm's sha (rule 5) — the driver
  checks the live program sha before every graded send.

### The prompt (pinned fixture)

* Generator: `/home/austinsr/apuprof/driver.py :: prompt_for(chars, seed)` (the
  deterministic LOG-line harness prompt used by every window on this card), seed **131**
  (arbitrary, pinned), fitted on the live service's tokenizer (`/tokenize` only — no
  completion was sent to fit it) to **125,996 tokens / 347,060 chars**, sha256
  `2ae4032789066aaf6965b35293132d34a2b550eb51bb98d805d29ccdbe29a8b6`. The prompt and
  its pins live in `prompt-126k.json` (file sha256
  `3f23bca59e82247e7814afcd93c943334e6e293d26b3d096f8efb351114e0bda`), committed in
  this protocol commit.

### The content check (added by the task; the far plan lacks it)

> After each graded request, the returned content must equal B's for the same prompt
> at 2k and 32k (answerable keys only, budget ≥ 1024, `finish_reason == stop`), because
> a faster wrong answer is a loss.

Operationalized (fixed here, before the first graded request):

* The **reference** is captured on **arm B** (cap0 deck) **before the first graded
  request**: the answerable key `a` of `l2prompts.json` (sha256
  `4bd4d1317fbb5942090c6c004cbd2a600bf569ce9992fbb805aca7958fbd4686`) at the 2k depth
  (1,990 tokens, text sha256 `2b913043304eb4…`) and the 32k depth (32,765 tokens, text
  sha256 `50824122cd9e80d7…`), each at `max_tokens 1024`, temperature 0.0. Both
  reference captures must finish `stop`; the reference (content + whitespace-insensitive
  sha) is pinned in `data/refcontent.json`.
* After **each** of the six graded requests (3 positions × 2 arms, i.e. after B_i and
  after BF_i at positions 3, 4, 5), the same two prompts are sent to the same arm
  (`max_tokens 1024`, temperature 0.0) — 12 content checks in total.
* A content check **passes** iff: `ok`, `finish_reason == stop`,
  `max_tokens == 1024`, prompt sha matches the pinned fixture, and the
  whitespace-insensitive content sha (`content_sha_ws`, the usable equivalence
  instrument at depth — determinism window 2026-12-03) **equals B's reference** for
  that depth.
* B's six checks are the determinism control: if B diverges from its own reference the
  gate calls it FAIL (conservative direction: keep the incumbent) and the divergence is
  reported, not explained away.
* Any missing/failed check → content **INSUFFICIENT** (no deploy); any divergence →
  content **FAIL** (no deploy).

## Gate (the only numbers that decide)

* `ratio_i = TTFT(BF_i) / TTFT(B_i)` over the three position-aligned graded pairs.
* **MEASURE: PASS iff n == 3 and median(ratio) <= 0.85.**
* **CONTENT: PASS iff all 12 checks pass** (any divergence → FAIL, any missing →
  INSUFFICIENT).
* **Overall (measurement stage): MEASURE-PASS-DEPLOY iff MEASURE PASS and CONTENT
  PASS.** n < 3 → FAIL-INSUFFICIENT; median > 0.85 → FAIL (the measured ratio is
  reported); content != PASS → FAIL-CONTENT. In every non-pass case: **no deploy, B
  stays in production, the measured ratio is reported.**
* Secondary, recorded but non-deciding (reported next to the verdict, never used to
  flip it): per-pair ratios, the sign test over the three pairs (two-sided exact
  binomial, reported for the record — with n = 3 it can never be significant below
  0.25, which is why the median, not the sign test, decides), the spread of the three
  BF rounds, and decode ms/token from the same rounds.

## Deploy (only on MEASURE-PASS-DEPLOY)

Full discipline used for arm B (apu-spanl1-deploy-20261205): in-place swap of the
production package's `program/llm.loom` (the unit's deck is the unchanged production
deck `inkling-apu-pool64.json`, prefix cache 8 GiB): backup + sha256 sidecar of
`bbd1589a…`, atomic `cp .new` + sha-verify + `os.replace`, serve the production deck,
wait ready, restart the guard, then verify: program sha `854354a3…` read back from the
production deck→package path, registration ready, 0 compile errors, readyz 200,
`/v1/models` lists `inkling-apu-pool64`, both units active, `/dev/kfd` held only by
the serve unit's MainPID, and a real **391** completion.

**Extcheck (advisory, recorded, reported, not a keep/rollback input)** — the far
plan's deploy-time prefix-cache validation, run once after the deploy on production:
the 68,099-token prefix68 request (pinned in `prompt-126k.json`, sha256
`d0e8cdf87cb2f7f4…`; expected `cached_tokens == 0`), then the full 125,996-token
prompt at budget 1024, temperature 0 (expected `cached_tokens` within
[67,900, 68,200] and a `391` answer). It exercises the far path with a cached prefix —
the one configuration the measurement phase deliberately never runs (cap0).

## Soak (only after a successful deploy)

Two consecutive four-session 192K rounds with pool charge and error counts — the
standing soak protocol of this card (same prompts and bars as
apu-spanl1-deploy-20261205): `soakprompts.json` (sha256
`348e6536cc51c57bb6a5088ed08b589fc54df471283d99fa73af248cc1151507`), four
191,996-token rows fired concurrently, `max_tokens 256`, temperature 0:

* **warm** — the first round after the deploy (cold pool: `cached_tokens` must be 0,
  TTFT < 1,800 s per row);
* **r1, r2** — the two counted consecutive rounds (warm pool: `cached_tokens` within
  [180,000, 192,500], TTFT < 120 s per row, wall < 300 s per round).

Keep-criteria (all must hold): registration ready and 0 compile errors after every
stage; pool committed charge within **[32.96, 36.43] GiB** (spanl1 window: A and B
committed 34.691 GiB of the 64 GiB pool at 4x192K; bar = ±5 % — the far port's three
new global allocas move device memory, so a materially worse charge is a rollback, not
a retry); no new `dmesg` fault line since the baseline; zero journal error-class lines
for `loom-serve-apu` over the soak window; the 391 probe after r2; r1/r2 content
identity at temperature 0; every row `ok`.

**The round time before/after is the end-to-end proof** — prefill dominates a 192K
round: the spanl1 window's r1/r2 round walls are the "before" (production at arm B),
the BF soak's r1/r2 walls the "after". Both are reported next to the verdict.

**KEEP** iff the deploy verified and the soak keeps; otherwise **ROLLBACK**: restore
`bbd1589a…` from the verified backup, serve the production deck, and re-verify B live
(readback sha, ready, 0 errors, `/v1/models`, units, device, 391). A failed restore is
the first line of the report.

## Deadlines (hard; expiry stops graded work and the gate calls INSUFFICIENT)

* measurement: **2026-12-06T04:00:00Z**
* soak: **2026-12-06T12:00:00Z**

## Pre-flight (fail-closed, before the first card invocation)

1. `work/stage_artifacts.py` succeeded: the BF package is single-variable versus the
   arm-B package (only `program/llm.loom` differs, at `854354a3…`); both cap0 decks
   exist, parse, and differ from the arm-B deck in exactly `name`, `model.path` and
   `prefix_cache_capacity` (8 → 0); model paths exist and are absolute.
2. `driver.py preflight`: host is `strix-play`; both units active; readyz 200;
   production live at `bbd1589a…` on the production deck at 64gib (the state the
   spanl1 window left); production + BF package programs at their pins;
   `l2prompts.json` / `soakprompts.json` / `prompt-126k.json` at their pinned shas;
   device held only by the serve unit's MainPID; live model ready with 0 compile
   errors; dmesg fault baseline recorded.
3. **cap0 smoke**: with the B cap0 deck served, a small request (the 391 probe)
   completes with `cached_tokens == 0` — the cap0 deck is a new configuration on this
   box (no prior window served cap0 at 64gib), so it is smoke-tested before any graded
   round; a failure aborts the window (production restored) instead of measuring on a
   broken deck.
4. The device-memory admission for 4x196,608 served contexts (the far plan's
   pre-flight 4) is the registration of the BF cap0 deck itself at 64gib — the pool is
   reserved at registration (the production model reserves 17,384,951,808 bytes for
   the 4 rows) — and is re-proven under load by the soak.

## Explicitly not part of this window

* Any change to arm B's span_l1 numerics or arm F's far numerics (both are frozen
  artifacts with their own windows).
* The greedy four-session campaign (rule 1): the soak is temperature 0 but it is a
  stability/charge check, not a deployment comparison, and its walls are reported as
  wall time, not ms/token.
* Re-running the far window's A-vs-F measurement (its plan remains registered-not-run
  on arm A; this window's B-vs-BF pair supersedes it for the promotion decision).
