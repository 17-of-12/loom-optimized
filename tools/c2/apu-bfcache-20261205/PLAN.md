# PLAN.md — apu-bfcache-20261205 (BF prefix-cache capacity ladder)

Window: `tools/c2/apu-bfcache-20261205/` · plan_version 1 · status **pre-registered
2026-12-05 (protocol commit before the first graded request; the anchor is
`PRECOMMIT.json`, copied to `data/plan_commit.json` by `driver.py init`)**. The
decision is computed by `gate.py` from `plan.json` + `data/records.jsonl` alone —
no live query, no hand arithmetic, no statistic chosen after seeing data.

## What fired last time (and what this tests)

`apu-bf-deploy-20261205` tested arm BF — arm B (span_l1, `bbd1589a…`, production)
composed with the arm-F `far` prefill port (`854354a3…`). Its **measurement gate
passed decisively** (single-row 126k TTFT, median ratio 0.75894 ≤ 0.85, i.e. a
24.1 % cut: B 139.2–140.0 s vs BF 105.8–106.0 s) and its **content check passed
12/12** — the far port is a real, content-safe prefill win. The deployment was
reverted because its two-round 4×192K soak failed on two pre-registered
keep-criteria, **neither a kernel or numerics problem**:

1. **Pool charge**: 39.253 GiB committed, outside the bar [32.96, 36.43] GiB
   (arm B committed 34.691 GiB under the identical protocol — +4.56 GiB, the far
   port's three new global allocas, ≈ 1.14 GiB per served row).
2. **Prefix-cache coverage**: with `prefix_cache_capacity: 8` (GiB), only **1 of
   4 rows** kept its warm 192k prefix on the repeat rounds (s2 at 188,413 cached
   tokens, 11 s TTFT); the other three matched only the ~4k shared header
   (4,094–4,096 cached) and paid a full ~660 s cold prefill **every round**. Round
   walls were 690–693 s against the < 300 s bar (arm B's r1/r2 walls were 71.3/
   71.4 s with all four rows cached in the same 8 GiB cache).

**The hypothesis tested here:** the prefix cache is a fixed capacity and BF's
per-row entries no longer fit inside it. The pool has headroom — 64 GiB limit
against 34.7 GiB committed on B and 39.25 GiB on BF — so the cheap fix is **a
larger prefix cache (a deck field), not a new kernel**. If a larger capacity
restores 4/4 row coverage at acceptable pool charge, the far port's single-row
win becomes a production win on the 4×192K workload. If no capacity works, that
is a legitimate outcome and it says the far port's win needs a cache-exclusion
change in the program (exclude the `far`/`far_zero` scratch from the prefix-cache
entry), not a config knob.

## Arms

| arm | program (sha256) | deck (model id) | prefix cache | role |
|---|---|---|---|---|
| B8 | `bbd1589a…9e59d426` (production) | `$HOME/loom-decks/inkling-apu-pool64.json` (the production deck, `40c35808…`) — `inkling-apu-pool64` | 8 GiB | **baseline** (current production, untouched) |
| BF16 | `854354a3…077360` (BF package) | `$HOME/loom-decks/inkling-apu-pool64-bf-cap16.json` — `inkling-apu-pool64-bf-cap16` | 16 GiB | candidate |
| BF24 | `854354a3…077360` | `…-bf-cap24.json` — `inkling-apu-pool64-bf-cap24` | 24 GiB | candidate |
| BF32 | `854354a3…077360` | `…-bf-cap32.json` — `inkling-apu-pool64-bf-cap32` | 32 GiB | candidate |

All four decks are field-identical except `name`, `model.path` (BF arms point at
the BF package), `prefix_cache_capacity` and `options.notes` — the stage phase
verifies this drift bound against the production deck before any serve. The BF
package was already verified single-variable vs the B package in the previous
window (only `program/llm.loom` differs). One server per device: exactly one deck
is served at a time.

## Rounds

Per arm, in the order **B8, BF16, BF24, BF32** (ascending capacity):

1. **Fresh serve** of the arm's deck via `serve_deck.sh … 64gib <label>` (unit
   restart → pool reset; registration + 0 compile errors + a real `391`
   completion verified by the script; post-serve program readback must equal the
   arm's pin).
2. **WARM round** — the four 191,996-token rows (`soakprompts.json`, pinned sha
   `348e6536…`, the same fixture as both previous soak windows) fired
   concurrently, `max_tokens 256`, T=0. Fresh pool: no row may report
   `cached_tokens >= 180,000` (no row carried in a full 192k prefix from
   before this arm's serve). Header-level matches are expected and do not
   invalidate the round: all four rows share a ~4,096-token header, so a
   concurrently-fired row can legally match its sibling's header block
   (~4,094–4,096 cached — exactly what both previous windows observed).
3. **REPEAT round** — the same four rows, same parameters, warm pool.
4. **`391` probe** after the repeat round — a real arithmetic question
   ("What is 17 x 23? Reply with only the number."); the 126k fixture's
   count-to-400 ending cannot answer 391 (the previous window's extcheck
   lesson, applied here from the start).

Per row we record `ok`, `finish_reason`, `prompt_tokens`, `cached_tokens`,
`completion_tokens`, TTFT (from the service stream, first non-empty delta — the
same capture contract as the previous windows), wall, content sha256. Per round
we record round wall (start → last row returns), pool committed/cached/
limit/peak, registration, compile errors, dmesg count. Hard timeouts: 2,400 s
per warm row, 900 s per repeat row, 2,400 s per serve; the emergency trap in
`run.sh` restores production if the window dies before finalizing.

## Decision rule (the only numbers that decide)

What we actually want: **the far port in production without paying a cold 192k
prefill on any of the four rows.** A BF arm **PASSES** iff, on its **repeat
round**:

1. **4/4 rows cached**: `cached_tokens >= 180,000` for all four rows. (The
   cache fills in ~128-token pages: the known-good fully-cached rows in both
   previous windows report 188,413–188,416 of 191,996 tokens, ~98.1 % of the
   row, so the 180,000 bar sits ~8,400 tokens below the observed good
   minimum and ~176,000 tokens above a header-only row's ~4,094–4,096 — the
   two cases are unconfusable. A row stuck at the shared header is not
   cached.)
2. **Round wall ≤ 340 s** (arm B's repeat walls are ~71 s; the bar is generous
   to a partially-cached-but-better round, while a 3-cold-row round — ~690 s —
   fails decisively).
3. **Pool committed ≤ 58 GiB** in the post-round snapshot (58 = 39.25 + ~19,
   i.e. room for the far port's +4.56 GiB charge plus the cache growth the
   ladder is meant to measure, against the 64 GiB limit).
4. **Zero registration failures**: registration `ready` and 0 compile errors in
   the post-round snapshot (and the serve itself came up clean — a serve that
   failed to register aborts the arm).
5. **Zero errors**: all four rows `ok` with `finish_reason ∈ {stop, length}`;
   zero journal error-class lines for `loom-serve-apu` over the whole window; no
   new dmesg fault line vs the preflight baseline (21).
6. **The `391` probe answers 391.**

The **WARM round must additionally be a valid warm round**: all four rows `ok`
and **no row with `cached_tokens >= 180,000`** — the pool must have been fresh
with respect to the row prefixes (a concurrent sibling's ~4k header match is
fine, a carried-in 192k prefix is not) — otherwise the repeat round's cache
state is uninterpretable. An arm failing any single criterion **FAILS** the
rule; the failure is recorded, not explained away.

**The 3/4 clause (explicit):** if a BF arm's repeat round caches only **3/4**
rows (or 2/4, 1/4), **that arm FAILS the rule — 4/4 is required for deploy.**
The observed (cache size, rows cached) pair is recorded as footprint data and
the ladder continues to the next larger cache size if one remains. **No arm may
be deployed with fewer than 4/4 cached rows on its repeat round.** If no cache
size achieves 4/4, **production stays arm B at cache 8 (KEEP-B)** and the
measured table is the reported outcome: it then implies the far port's per-row
cache entry exceeds what the 64 GiB pool can afford at 4 rows, i.e. the win
needs a cache-exclusion change in the program, not a config knob.

**Deploy choice:** if one or more BF arms pass, **deploy the smallest passing
cache size** (the cheapest footprint that passes); the ladder runs to
completion regardless, so the footprint arithmetic has all four data points.

**B8 is the baseline arm, not a rule target.** Its repeat round is expected to
cache 4/4 (spanl1 window: 188,413–188,416, walls 71.3/71.4 s, pool 34.691 GiB)
and is reported for the before/after comparison. A B8 repeat failure is recorded
as an ISSUE (production anomaly, advisory) — it does not gate the BF decision,
which is defined on the BF arms.

## Deploy (only on `DEPLOY-BF<cap>`)

In-place production change — the `apu-bf-deploy-20261205` discipline extended
with the deck: (1) backup the production **deck** and the production package's
`program/llm.loom` with sha256 sidecars; (2) rewrite the production deck's
`prefix_cache_capacity` 8 → the passing size (no other field changes — the new
deck is field-identical otherwise, verified before writing); (3) atomic `cp
.new` + sha-verify + `os.replace` of `program/llm.loom` to the BF program
(`854354a3…`); (4) serve the production deck; (5) wait ready; (6) restart the
guard; (7) verify: readback sha `854354a3…` via the production deck→package
path, new production deck sha, `/v1/models` lists `inkling-apu-pool64`, readyz
200, registration ready + 0 compile errors, both units active, `/dev/kfd` held
only by the serve unit's MainPID, and a real `391`.

**Post-deploy soak:** the same two-round protocol on the deployed production
model — a WARM round (stage `post-warm`, fresh pool after the deploy's serve
restart) then a REPEAT round (stage `post-repeat`) — and **`post-repeat` must
satisfy the same repeat rule** (4/4 ≥ 180,000, wall ≤ 340 s, pool ≤ 58 GiB, reg
ready, 0 errors) with a valid `post-warm` round. `post-repeat`'s wall is the
"after" round wall for the report, measured against arm B's 300 s production
bar (the spanl1 window's r1/r2 walls were 71.3/71.4 s). Any deploy/verify/soak
failure → **ROLLBACK**: restore the backed-up program + deck, serve the
production deck, re-verify B live. **A failed restore is the first line of the
report.**

## Footprint arithmetic (pre-registered method)

Let `E` be a row's cache entry (bytes), `h` the shared 4,096-token header
entry, `C` the cache capacity (GiB), and `k` the number of full rows retained
in a 4-row round at capacity `C`. All four rows share the 4,096-token header,
so `h ≈ (4096/191996)·E ≈ 0.02132·E` (the header is one full row's entry
scaled — the cached rows in both previous windows report 188,413–188,416 of
191,996 tokens, i.e. ~98.1 % of the row). From a (C, k) observation:

* **k full rows retained:** `k·E + (4−k)·h ≤ C` and, if k < 4,
  `(k+1)·E + (4−k−1)·h > C` (one more full row did not fit).
* **B8 (C=8, k=4):** `4·E_B + h ≤ 8` → `E_B ≤ 8/4.02132 ≈ 1.99 GiB` (~10.9
  KiB per cached token at 188,413 tokens).
* **BF@8 from the previous window (C=8, k=1):** `2·E_BF + 2h > 8` → `E_BF >
  8/2.04265 ≈ 3.92 GiB`; `E_BF + 3h ≤ 8` → `E_BF ≤ 8/1.06397 ≈ 7.52 GiB`.
  Point estimate (ignoring headers, as the previous report did): 8 GiB held one
  BF row where it held four B rows → **~4×**, consistent with the far
  path's per-row attention scratch being cached with the prefix.

Each BF arm adds one (C, k) pair that tightens the interval; the report states
the final `E_BF` interval, `E_BF/E_B`, and the KiB-per-cached-token figure for
both arms from the measured rows. (If a repeat round at some C caches k rows
with k < 4, the "one more did not fit" inequality uses that C.)

## Pre-flight (fail-closed, before the first graded request)

1. Host `strix-play`; both units active; readyz 200; production live at
   `bbd1589a…` on the production deck (`40c35808…`) at 64gib.
2. Both packages pinned (B `bbd1589a…` 5,855,563 B; BF `854354a3…` 5,909,119
   B); the BF package single-variable vs B (tokenizer/model.json/storage
   byte-identical); `soakprompts.json` at `348e6536…`; device held only by the
   serve unit's MainPID; live registration ready + 0 compile errors; dmesg
   fault baseline recorded (21 at the last window).
3. Stage: the three BF decks generated from the BF cap0 deck, each differing
   from the production deck only in `name`/`model.path`/`prefix_cache_capacity`/
   `options.notes`; model paths absolute and existing.
4. The B8 arm is the production state itself: its serve is a plain
   `serve_deck.sh` of the production deck (unit restart, cold pool) — no
   configuration change of any kind.

## Deadlines (hard; expiry stops graded work and the gate calls INSUFFICIENT)

* all graded work: **2026-12-06T08:00:00Z**

## Explicitly not part of this window

* Any change to the B or BF programs (both frozen artifacts with their own
  windows); no builds on the box.
* The single-row TTFT measurement (already decided: 0.75894, PASS) and the
  content check (already decided: 12/12 PASS) — not re-run.
* Any change outside the two loom units; no writes on the box outside `$HOME`
  (the serve/rollback deck+program swaps and the unit re-renders of
  `serve_deck.sh` are the sanctioned deploy mechanism, with backups).
