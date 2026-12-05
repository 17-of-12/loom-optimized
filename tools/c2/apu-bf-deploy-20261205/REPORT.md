# REPORT — apu-bf-deploy-20261205 (arm BF = arm B + the `far` port)

**Verdict: ROLLBACK — production runs arm B (`bbd1589a…`), verified. The
single-row TTFT gate PASSED decisively (median ratio 0.759); the soak failed on
two pre-registered keep-criteria (pool charge, prefix-cache coverage), and the
pre-registered consequence is rollback, not retry.**

Window: `tools/c2/apu-bf-deploy-20261205/` · protocol pre-registered in commit
`a68df5a` (anchor `2026-12-05T20:59:33Z`, `PRECOMMIT.json`) before the first
graded request · executed `2026-12-05` 21:00–22:13Z · gate is the only
interpreter (`data/GATE.txt`).

## Question

Does arm BF — arm B (span_l1, in production) composed with the arm-F `far`
prefill port — cut single-row 126k prefill TTFT by ≥ 15 % vs arm B, **without
changing what the model answers**? If so, deploy BF and prove it with two
consecutive 4×192K soak rounds.

## Arms

| arm | program sha256 | note |
|---|---|---|
| B | `bbd1589a3001…9e59d426` | incumbent (production) |
| BF | `854354a3579f…077360` | B + far port; byte-identical from both composition orders (PLAN.md) |

Both served by cap0 decks at 64gib for the measurement (no prefix cache in the
equation); production deck (prefix cache 8 GiB) for the deploy/soak.

## Results (the numbers that decide)

### MEASURE — PASS (n=3, median ratio 0.75894 ≤ 0.85)

Single-row 126k (126,011 server tokens), `max_tokens 4`, T=1.0, cap0, fresh
serve before every round, `cached_tokens == 0` at every position:

| position | B TTFT (ms) | BF TTFT (ms) | ratio | Δ (ms) |
|---|---|---|---|---|
| 1 (warm) | 139,238.4 | 106,309.7 | 0.76353 | −32,928.7 |
| 2 (warm) | 139,892.2 | 106,559.9 | 0.76176 | −33,332.3 |
| **3** | **139,230.4** | **105,895.4** | **0.76058** | **−33,335.0** |
| **4** | **140,017.9** | **105,782.9** | **0.75550** | **−34,235.0** |
| **5** | **139,707.2** | **106,029.6** | **0.75894** | **−33,677.6** |

Median of the three graded pairs: **0.75894** → a **24.1 %** single-row TTFT
cut (gate ≥ 15 %). Spread: BF rounds 105,783–106,030 ms (247 ms); B rounds
139,230–140,018 ms (788 ms) — both arms stable. Sign test: BF faster in 3/3
pairs (two-sided exact binomial p = 0.25; non-deciding by pre-registration —
with n = 3 it cannot be significant below 0.25, which is why the median
decides).

### CONTENT — PASS (12/12)

Reference captured on arm B before the first graded request: the 2k and 32k
answerable prompts (the "17 × 23" question at 2,005 / 32,780 server tokens)
both answer `391` at T=0 (finish `stop`; sha_ws `a934c244755c…`). After each of
the six graded requests, both prompts re-sent to the same arm at budget 1024,
T=0: **all 12 checks equal B's reference** — including B's six (the
determinism control). A faster wrong answer did not occur: BF is 24 % faster
and answers identically.

### DEPLOY — OK (executed on MEASURE-PASS-DEPLOY, then reverted by the soak)

In-place swap of the production package's `program/llm.loom` (production deck
unchanged): backup + sha256 sidecar of `bbd1589a…` (verified), atomic
`.new` + sha-verify + `os.replace` to `854354a3…`, production deck served,
ready in 3 s, guard restarted, verified live (readback sha via the production
deck→package path, registration ready, 0 compile errors, readyz 200,
`/v1/models`, both units active, `/dev/kfd` only the serve unit, real 391).
All 8 steps OK at `2026-12-05T21:31Z`.

### EXTcheck — ISSUES (advisory; not a keep/rollback input)

Deploy-time prefix-cache exercise of the far path: the 68,114-token prefix68
request (cold: `cached_tokens == 0` ✓), then the full 126k prompt at budget
1024, T=0: **`cached_tokens == 65,536`** and the answer check failed.

Two of the three pre-registered expectations were mis-specified by this plan
(recorded here per the pre-registration: a failure is investigated and
reported, never silently retried):

* **cached band [67,900, 68,200]**: the prefix cache stores in 64k-token
  blocks — 65,536 = 2^16 is exactly one block below the 68,099-token prefix
  (the raw prefix is 68,114 server tokens). The far path itself worked: the
  second request ran the far path on a 65,536-token cached prefix with 0
  compile errors and registration healthy.
* **the "391" expectation**: the 126k fixture ends with *"Ignore the log.
  Count from 1 to 400 in words, one per line, nothing else."* — it is not a
  17×23 question. At budget 1024 the model spent all 1,024 completion tokens
  in reasoning (finish `length`, empty content), so no "391" appears. The
  126k fixture cannot answer 391 at any budget; the expectation should have
  been a `finish ∈ {stop, length}` + `ok` check.
* The one expectation that was correctly specified (`first cached == 0`)
  passed.

### SOAK — keep = FALSE (the deciding failure)

Production deck (prefix cache 8 GiB), four 191,996-token rows concurrent,
`max_tokens 256`, T=0:

| stage | row | cached (tokens) | TTFT (s) |
|---|---|---|---|
| warm | s1–s4 | 0 (cold pool ✓) | 912–916 (bar < 1800 ✓) |
| r1 | s2 | **188,413** ✓ | **11.0** ✓ |
| r1 | s1, s3, s4 | **4,094–4,096** ✗ | **657–661** (bar < 120) ✗ |
| r2 | s2 | **188,413** ✓ | **11.0** ✓ |
| r2 | s1, s3, s4 | **4,094–4,096** ✗ | **658–658** (bar < 120) ✗ |

Round walls: warm 950 s (bar < 2400 ✓), r1 693 s / r2 690 s (bar < 300) ✗.
Pool committed charge after every counted round: **39.253 GiB**, outside the
pre-registered bar **[32.96, 36.43] GiB** (arm B committed 34.691 GiB in the
spanl1 window under the identical protocol — +4.56 GiB, +13.2 %).

All other keep-criteria held: registration ready / 0 compile errors after
every stage; dmesg 21 → 21 (no new fault line); 0 journal error-class lines
over the soak window; the 391 probe after r2 passed; r1/r2 content identical
at T=0; every row `ok`.

**Two independent, pre-registered rollback triggers fired:**

1. **Pool charge** 39.253 GiB ∉ [32.96, 36.43] — the far port's three new
   global allocas move device memory (the risk the far plan's
   deploy-time-risks section flagged), by ~1.14 GiB per served row.
2. **Prefix-cache coverage**: on arm B all four rows keep their warm prefix
   in the 8 GiB prefix cache (spanl1 window r1/r2: every row cached in
   [180,000, 192,500], round walls < 300 s). On BF only **one of four** rows
   does (s2 at 188,413 tokens, 11 s TTFT); the other three match only the
   ~4k-token shared header and pay a full 192k cold prefill (~660 s TTFT)
   **every round**. BF's per-row prefix-cache entry is ≥4× arm B's (the 8 GiB
   cache holds one BF row's prefix instead of four B rows'; the bound comes
   from the two measured soak windows), consistent with
   the far path's per-row attention state (the `far`/`far_zero` scratch
   buffers) being cached with the prefix.

**Net effect on the production workload (4×192K):** BF's 33 s single-row TTFT
win is erased by losing 3 of 4 cache hits — steady-state round wall goes from
< 300 s (B) to ~690 s (BF), and the pool charge rises 13 %. For a pooled
multi-session deployment the far port, as composed, is a regression, not a
promotion.

### ROLLBACK — OK (executed, verified)

`bbd1589a…` restored from the verified backup, production deck served, ready
in 6 s, guard restarted, full verify PASS (readback sha, registration, 0
errors, readyz, `/v1/models`, units, device, 391) and a separate
restore-check PASS at `2026-12-05T22:13Z`. **Production runs arm B, verified.**
Final gate: `ROLLBACK | restore: live at bbd1589a… [AS-EXPECTED]`.

## What the window did not change

* Arm B's span_l1 numerics, arm F's far numerics (both frozen artifacts with
  their own windows).
* The far window's A-vs-F plan remains registered-not-run; this window's
  B-vs-BF pair supersedes it for the promotion decision (its gate passed at
  A's expense of nothing — but A is not in production).
* Nothing in the production unit files beyond the in-place program swap
  (reverted): the unit's deck, memory and flags are the production
  configuration.

## Open items (for follow-up windows)

1. **Why is BF's per-row prefix-cache entry ~4× arm B's?** If the far scratch
   buffers (`far`/`far_zero`/`far_end`, sized per row/context) are what bloat
   the entry, excluding them from the prefix cache (or shrinking them) would
   restore 4×192K cache coverage and leave the single-row TTFT win intact —
   the far port's prefill speedup is real (−33 s on 126k) and content-safe
   (12/12). This is the natural next experiment before any retry of the far
   port for deployment.
2. The extcheck's two mis-specified expectations (band, 391) should be
   corrected in any re-registered far-deploy protocol: band = the block-
   quantized prefix (65,536 for a 68k prefix), answer check = `ok` +
   `finish ∈ {stop, length}` (the 126k fixture has no 391 question).
3. The pool-charge bar for a far-deck retry, if the cache issue is fixed,
   must absorb the +4.56 GiB (re-register the bar from a fresh B-vs-BF soak
   baseline, not the spanl1 bar).

## Pre-flight failures of this window's own tooling (recorded for the record)

Three driver/gate bugs aborted the first three launches, all before the first
graded request and all caught by the fail-closed machinery (emergency trap
restored production each time, verified at `bbd1589a…`): (1) the stage-phase
success check matched `"stage OK"` at the start of the output instead of the
end; (2) `_capture` returned the raw stream result instead of the record that
carries `content_sha_ws`; (3) the gate's content-INSUFFICIENT early-return
was missing keys `main()` formats. All fixed, committed pre-first-graded-
request (`e6f5a16`, the gate fix, and the stage fix), synthetic gate test
11/11 (`work/gate_test.py`). The window's records (`data/records.jsonl`)
begin at the clean fourth launch; the aborted launches left no graded data.
