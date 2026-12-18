# LANE CHARTER — APU (strix-play, gfx1151) prefill/decode lane

Target path: `docs/LANE-CHARTER-20261206.md` (written 2026-12-06, read-only authoring pass;
the orchestrator commits it).
Authority: this file is the finish line for the APU prefill/decode lane. It exists because
`loom-roofline` §0/§5 requires a TARGET-then-stretch plus a budget before a lane starts, and
`loom-optimize` "Keep going" requires every lever to close on a named stop reason with its
numbers. Neither was ever written down for this box; 48 h of windows therefore closed with new
questions. This charter binds the next lanes to the two rules.

Scope: single-row prefill TTFT at 8K / 126K / 261K, single-row decode at 496 and 126K, and
4-row per-row throughput at 32K, on strix-play (gfx1151, Strix Halo APU, `--memory_bytes=64gib`,
elastic pool) serving `inkling-apu-pool64`. Out of scope: casper/gfx1201, llama.cpp tuning, the
non-APU cards, and any engine/infra fix dressed as an optimisation.

## 0. Baseline identity (re-read before the first graded request of ANY window)

| item | value | source |
|---|---|---|
| program | `854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360` (BF, 5,909,119 B) | `tools/c2/apu-bf-profile-20261206/NOTES.md` (Restore & verify) |
| deck (live) | sha `890fbb841b69`, `prefix_cache_capacity: 16`, rows 4, ctx 196,608, prefill 4,096, draft_depth 0 (as of 2026-12-06; APU moved to `draft_depth 3` at ledger row 18, 2026-12-08) | `tools/c2/apu-bfcache-20261205/REPORT.md` §5; `docs/DRAFTING-RECORD-20261206.md` |
| deck (repo copy) | `deploy/inkling-apu-pool64.json` **still says `prefix_cache_capacity: 8`** — serving the repo copy drops cache 16→8 and changes the 4-row repeat rows. Fix or diff before any window. | `git` + `deploy/inkling-apu-pool64.json:17` |
| pool | committed 34.691 GiB of 64 (peak, after cold+repeat) | bf-profile NOTES, admission section |

Any window whose preflight does not read back both shas is VOID and must not grade a request.

## 1. Per-metric: baseline, target, stretch, budget

Target = the leader on the same silicon (`tools/c2/apu-reference-diff-20261203/NOTES.md`,
`datayoda/Inkling-2-Mini-Swift-loom`, f16 KV ~30.9 KiB/token, NVFP4 experts, adaptive drafter,
draft_depth 3) where the ceiling allows; the roofline target otherwise. `bench/roofline.json`
does not exist in this tree, so the leader **is** the target until a roofline is run in-window;
stretch is the fixed rule "target + 20 %" until the roofline's stretch replaces it (marked *).

| # | metric (workload) | baseline | leader | TARGET | arithmetic | STRETCH |
|---|---|---|---|---|---|---|
| R1 | decode, 496-token prompt, 192 gen, card sampling | 41.4 tok/s = 24.155 ms/tok | 60.4 tok/s = 16.556 ms/tok | **60.4 tok/s** | 1000/41.4 − 1000/60.4 = 7.60 ms/tok to remove; 60.4/41.4 = 1.459× | 75.5 * |
| R2 | decode at 126,846-token prompt, 128 gen | 27.4 tok/s = 36.496 ms/tok | 37.0 tok/s = 27.027 ms/tok | **37.0 tok/s** | 36.496 − 27.027 = 9.47 ms/tok; 37.0/27.4 = 1.350× | 46.3 * |
| R3 | prefill TTFT, 9,082-token cold prompt ("8K row") | 5.6485 s = 1,608 tok/s | 2,354 tok/s @2,896 / 2,360 @11,496 | **3.858 s** (=9,082/2,354) | 5.6485/3.858 = 1.464×; 1.791 s to remove | 3.09 s * |
| R4 | prefill TTFT, 126,011-token cold prompt | 106.013 s = 1,188.6 tok/s | 79.3 s measured (1,599 tok/s) | **79.3 s** | 106.013 − 79.3 = 26.7 s; 1.337× | 63.4 s * |
| R5 | prefill TTFT, 261,144-token cold prompt | 289.002 s = 903.6 tok/s | **not measured at this depth** | **216.7 s** (derived: 79.3 × 2.072^1.38, our measured exponent) | 289.0 − 216.7 = 72.3 s; 1.334× | **164.3 s** (leader's 126K rate held to depth, i.e. ×2.072 linear) |
| R6 | 4-row decode at 32K, per-row | 17.4 tok/s/row, 69.5 total, 2.15× the 32.4 single-row | **not measured at 4 rows** | **3.0× total** (24.3 tok/s/row) | 97.2 − 69.5 = +27.7 tok/s (+40 %) to reach | **4.0×** (per-row parity = linear batching) |

Notes that must travel with the table:
- R5 is **arithmetic, not a leader number**. It and R6's leader column are the two rows this
  charter cannot defend as measured; the measurement that replaces them is in §3 (L9).
- R6's baseline is greedy (`T=0`, kit `dec`) while R1/R2 are card sampling (`T=1.0, top_p 1.0,
  top_k 20, min_p 0`); the *ratio* 2.15× is comparable, the absolute rates are not. Both arms of
  R6 get re-measured in card sampling the first time the row is worked.
- R3 is defined at the measured point (9,082 tokens). The 8,000-token interpolant (4.98 s → 3.40 s)
  is an extrapolation and is **not** the row, because 4,096-token prefill epochs make 8.0k two
  epochs and 9.08k three.

Bucket budgets (measured shares, `apu-bf-profile-20261206`):
- R4/R5 prefill: at 126K — far 28.5 %, MoE nvfp4 ~27 %, GEMM q8_0 8.7 %, swa 7.5 %, ts2 1.7 %;
  at 261K — far 45.6 % (132,083 of 289,002 ms), ts2 1.3 %; at 8K — far 2.2 %, ts2 2.1 %, swa-like
  attention is the dominant attention piece. `ts2 1.3–1.7 %` is why ts2 is closed (D3).
- R1/R2 decode: moe 41.6 %, gemv 31.9 %, norm_conv 7.2 %, lm_head 5.4 %, attention 4.6 %,
  quantize 1.1 %, combine 1.2 %, other 3.1 %; ~1,585 dispatches/step, p50 inter-dispatch gap
  601 ns, inter-step 159.5 µs, device-busy 95–98 % in both 1-row and 4-row.

## 2. Budget and windows

Lane budget: **20 h of card wall-clock**, no metric may exceed its allocation, and the reserve is
never spent on a new attempt.

| allocation | hours | attempt cost (measured) | attempts it buys |
|---|---|---|---|
| R1/R2 decode | 6.0 | 126K decode pair ≈ 12 min (106 s prefill + 128 gen per arm + 2 serves) | ~30 |
| R3/R4 prefill | 6.0 | 126K TTFT pair = 10 min (`docs/PREFILL-PLAN-20261205.md` step 1); 8K pair ≈ 4 min | ~30 |
| R5 261K | 3.0 | 261K single request 289 s + serve ≈ 7 min; pair 14 min | ~12 |
| R6 4-row | 3.0 | 1-row+4-row 32K pair ≈ 9 min; 4×192K cold+repeat = 21 min | ~20 |
| reserve (gates + report + restore) | 2.0 | `LEVEL=dev` gates: not yet measured on this box — 60 min assumed per promotion | 2 promotions |

Windowing rules:
1. **One card window at a time.** No two drivers on `/dev/kfd`; a second `loom-serve` on a held
   device exits 1 silently.
2. **No window over 2 h.** Longer work is chunked into stages; every stage ends by writing a JSONL
   record and a restore point. Three stages per at most: S0 preflight + restore point (5 min,
   mandatory), S1 measurement, S2 analysis + restore + verify (5 min). A stage whose predecessor left
   no restore record does not start.
3. **No attempt that cannot finish its deciding measurement plus restore inside the remaining
   window.** This is `loom-roofline`'s overrun rule and it is what the 261K and 4×192K rows get
   wrong most often (14 and 21 min apiece).
4. Reserve is 2 h and is only for gates, the report and the restore. A lane that spends reserve on
   an experiment has failed the lane.
5. A device fault (wedge) is a budget event, not a target event: last one cost 11 h of a service
   systemd still reported `active` (`apu-f16-arena-20261206/NOTES.md`). Clock keeps running; the
   targets do not change.
6. Lane closes when every metric is met, or when every lever on it has a stop reason from §3 with
   its number. Nothing else closes a lane.

## 3. Lever table with stop reasons

`At the roof` / `Ceiling below 1 %` / `Diminishing returns` / `Leader's net is zero` / `Correctness` /
`Costs another row more` are the only admissible reasons (`loom-optimize`, "Keep going"). Each row
names the reason it would close with, the evidence that reason requires, and the one measurement
that decides it.

| # | lever | bucket / share | closes with | evidence required | deciding measurement |
|---|---|---|---|---|---|
| L1 | **f16 arena** (KV arena at 2,048 B/pos, f16; donors 200 VGPR / 43 % occ) | far 45.6 % @261K; +12.000 GiB ⇒ 46.691 of 64 | **Correctness** — until every writer is converted and both gates pass | one program whose KV **writers and readers share one geometry** (today readers 2048/f16, writer 1024/f8E4M3: `apu-l1-harness-20261206/REPORT3.md` §4, far refused at byte 39,583,743 of a 20,971,520-byte arena, margin −18,612,224); arena-geometry gate exit 0 on **every** chain link, not layer 7 only; both quality gates on the served variant (golden/near-tie + consistency) with the ≥8K determinism guard live; no device fault on a single-request isolation run | **single 2k request, `max_tokens` 32, dmesg delta and serve log** (5 min) before any TTFT pair. Reproduces the `gpu.event_wait` DATA_LOSS fault ⇒ Correctness, permanently. Then 126K TTFT A/B (10 min) carries the speed claim |
| L2 | **far inside its own body** (`g_ink_attention_flash2_far`: 2,160 instr, 238 VGPR, 37 % occ) | far 45.6 % @261K | **At the roof** *or* **Diminishing returns** | At the roof: far's read bytes ÷ far device time ≥ 90 % of 228 GB/s. Diminishing returns: ≥2 structurally different body designs, last three each within ±2 % end-to-end or <3 % on far in isolation | **effective KV bandwidth of the far kernel** = KV bytes its dispatches must read (from the program's own constants + `pos`) ÷ profiled far device time. ≥205 GB/s ⇒ At the roof and only fewer bytes (L3) can win; < 205 GB/s ⇒ not at the roof, and no closure is admissible until 2+ designs measured. ≤10 min (one 261K or 126K prefill with a complete IRPF bundle) |
| L3 | **far KV bytes** (quantised / tilted far-KV reads) | far 45.6 % @261K; 16 KiB/token today | **Correctness** (KV format moves numerics + arena geometry) or **Ceiling below 1 %** | KV-format A/B kernel bench + arena-geometry gate + golden/near-tie gate; bytes/token before and after | bytes/token × keys walked vs the attention term of the roofline at 261K; kernel A/B interleaved |
| L4 | **4-row MoE/GEMV superlinearity** | moe 41.6 % + gemv 31.9 % of decode; per-dispatch mean 18.8→32.0 µs at 4 rows | **Diminishing returns** (≥2 designs within ±2 %), or **At the roof** if the batched kernels already run ≥205 GB/s | 4-row vs 1-row IRPF pair at 32K in card sampling, 0 dropped, per-family busy and per-dispatch mean at matched tokens/step (136); then an end-to-end 4-row round | **per-family 4-row/1-row time ratio**. ≈1.05 ⇒ already linear, the 41 % is elsewhere and R6 changes owner; ≈1.9 ⇒ R6's 3.0× stands. ≈9 min pair |
| L5 | **≥8K same-path determinism defect** — a GATE, not a lever | blocks every row at ≥8K | **not closable by a stop reason**; it must *pass* (never stop with a correctness gate failing) | `apu-determinism-defect-20261206/FINDINGS.md` §2 repro (3 hashes, cap0, `cached=0`, guards) and `PLAN.md` D-A/D-B on the reference package; `distinct(h)=1` over 3 reps at 32K with all §3.3 guards passing | **3 graded requests at 32K, cap0, + 3 on the reference package** (< 5 min). Until it passes, R3–R6 verdicts are conditional: a ±2 % A/B bar on a non-reproducible path is not a bar |
| L6 | **adaptive drafter / `draft_depth`** | decode rows; the leader's 60.4 includes drafting | **Correctness** (depth 2 = −42 % single-session at 100K, acceptance 0.519 on the old pre-rebase program) or **Costs another row more** (pool/memory cost is ~0.4 GiB in-model head weights + ~1-2 GiB draft region/state, **not** the retracted 21.4 GiB attribution; measure pool committed/cached) | `spec_check.py` spec gate (identical greedy output with drafting on), pool ≤58 GiB at 4×196,608, decode A/B in card sampling | decode A/B at 496 and 126K, card sampling; and the reference at `draft_depth 0` to price the drafting share of R1/R2 |
| L7 | **launch gaps / fusion** | 5.2 % of a decode step (1,585 dispatches, 601 ns p50 gaps) | **Ceiling below 1 %** if the removable share <1 % of the row; else **Diminishing returns** | IRPF timeline gap sum ÷ step span; a fusion design priced by `loom-optimize` §4 | gap sum at 1 row and 4 rows; a design that cannot remove ≥3 % of the step is closed by arithmetic |
| L8 | **prefix cache / admission** (cap 16) | not throughput | **Done** — regression guard only (4×196,608 admitted 4/4, repeat 20.5–24.3 s TTFT, wall 58.96 s; vs BF-deploy 909–917 s / 58–59 s, reproduced within ~1.5 %) | rerun the two-round probe as a keep-check on every deploy | the repeat round |
| L9 | **leader-at-depth measurement** | unpins R5 and R6, and prices drafting in R1/R2 | **Done** when measured (it closes a *target*, not a lever) | one 261K cold request and one 4×136-token 32K round against the reference package on the same box, same decks except `draft_depth`, `cached_tokens=0` asserted | 261K request (~163–217 s predicted) + 4-row 32K round (~15 s); `draft_depth 3 → 0` rerun prices L6 |

Closed, with the reason on record — **do not reopen without a new measurement**:

| lever | result | stop reason |
|---|---|---|
| MoE split-128 expert pairing | 9.897 % median traffic cut vs the 10 % bar (100/100 pairs positive, p = 1.58e-30); 1.78 % of token-space elements differ, max_ulp 2.15e9 | **Correctness + Ceiling** |
| fp8 MMA on gfx1151 | no fp8/bf8 WMMA class below gfx12 in the ISA tables or the SDK catalog; no native fp8 convert | **Leader's net is zero / hardware** |
| ts2 instruction reduction (arm D) | 6,462 → 3,597 instructions (−44 %) moved 4k prefill 0.8 %, 10/16 sign vs a 5 % bar | **Diminishing returns** |
| far VGPR 238 → ≤216 | chain is dead at the allocation peak; (a) 256 refused by AMDGPU/052, (b) 240 = same tier | **At the roof of what the allocator allows** (the live lever is L1, not IR) |

Measurement discipline for every row above (these are what made two of this lane's numbers wrong):
1. `dropped_records > 0` ⇒ the busy figure is a **lower bound** and must be reconciled against an
   IRPF bundle before it is quoted. The 58.9 % and 41 %-idle decode numbers were both artefacts of
   dropped records; the true figure is 95–98 % busy (`apu-decode-idle-20261206/NOTES.md`).
2. State the sampler. Card sampling for throughput rows; `temperature 0` only where determinism is
   the question (and then the observable must be asserted non-constant).
3. Paired, interleaved, same-session A/B against a **sha**, not a branch; keep a change only if it
   wins its row and regresses no other by more than noise; re-measure near a target before declaring
   met or missed.

## 4. Decision rule (apply at dispatch time, no other context needed)

A proposed lane enters the queue **only if all eight hold**, and is closed **only by §3's reasons**.

1. **One row.** It names exactly one of R1–R6 and quotes that row's current number and its gap in
   the row's own unit (ms/token, s TTFT, tok/s/row). "Faster prefill" is not a row.
2. **One lever.** It names one lever from §3 (or adds one, with its bucket share) and states the
   bucket's measured share of that row.
3. **One number it will produce.** It states, before the first graded request, the single
   measurement that decides it and the threshold that closes it, from §3's column 6.
4. **One stop reason.** It names which of the six reasons it will claim if it fails, and the
   evidence that reason requires. "The first design lost" is not one.
5. **Fits the clock.** Deciding measurement + restore ≤ the row's remaining budget and ≤ 2 h, and
   the window has a restore point before its first graded request.
6. **Correctness precondition.** If it touches the ≥8K path, L5 is closed (determinism passes) or the
   dispatch states that its verdict is provisional on L5. No promotion ever rests on a failing gate.
7. **Not a fix in disguise.** Engine, pool, admission, service or deck work is not an optimisation
   row; it goes to the infrastructure ledger and does not consume this lane's budget.
8. **Records both outcomes.** The result (win or loss) is written with its number, the sha it was
   measured against, and the sampler — in `docs/RESULTS.md` and, for a design choice, in
   `bench/decisions.jsonl` at the moment of the choice.

Closure: a lane is done when the row meets its TARGET (re-measured once, inside noise), or when every
lever on that row's over-budget buckets carries one of the six reasons with its number. Stopping short
of a target is a result and is reported as the remaining per-bucket gap. **A lane that ends with a new
question instead of a number is recorded as a failed dispatch**, with the clock it burned.

## 5. What would make this charter wrong

Each item names the assumption, the consequence if it is false, and the measurement that settles it.

| # | assumption | if false | settled by |
|---|---|---|---|
| W1 | The leader is a fair reference for R1/R2 | its 60.4 / 37.0 include adaptive drafting at depth 3 on f16 KV, which our deck ran at `draft_depth 0` when this charter was written (APU moved to `draft_depth 3` at ledger row 18) on fp8 KV. If drafting is worth the whole gap, R1/R2 are unreachable inside this lane and the target is not a target but an argument for L6 | the reference re-run at `draft_depth 0` (L9), ~20 min. If its decode falls to ≤37–60, the target moves to that number the same day |
| W2 | R5's 216.7 s is a real depth target | it is arithmetic (our exponent 1.38 applied to the leader's 126K TTFT), not a leader measurement. If the reference degrades faster than 1.38, 216.7 s is unreachable; if it holds its 126K rate, our *stretch* is the real target | one 261K cold request against the reference (L9), ≈5 min + serves |
| W3 | far is not at the device roof | if far already streams ≥90 % of 228 GB/s, no body design can win: R4/R5 then depend entirely on L3 (fewer KV bytes), which is Correctness-gated, and R5's target becomes conditional on a gate we may lose | L2's effective-bandwidth measurement (one profiled 261K prefill) |
| W4 | ≥8K paths are reproducible run-to-run | if the defect is in the engine (D-B), every 8K+ number is a sample from a non-reproducible path: the ±2 % noise bar, the paired sign tests and "re-measure near the target" all lose their basis, and R3–R6 verdicts are unsound rather than merely uncertain | `apu-determinism-defect-20261206/PLAN.md` D-A/D-B (3 + 3 requests) |
| W5 | The pool absorbs the f16 arena | 34.691 + 12.000 = 46.691 GiB was derived against the ≤58 GiB gate, not measured on a 4-row round. If the repeat round commits >58 GiB, L1 closes as **Costs another row more** and fp8 KV stays | the 4×192K repeat round on the f16 variant (21 min) |
| W6 | The 4-row superlinearity is ours (kernels) | if the 4-row/1-row per-family ratio is ≈1.0, the 41 % lives in the engine's step scheduling: R6 changes owner, 3.0× is outside this lane, and the row is re-owned or dropped | L4's per-family ratio from a 4-row IRPF bundle |
| W7 | No device fault | a wedge voids the **budget**, not the targets: the 20 h is card wall-clock and excludes reboot; if a fault costs a night, the lane reports what it measured and stops | any wedge; record it, reboot, re-read §0 |
| W8 | The baseline is the sha in §0 | production has already moved once under this record (live deck cap 16 vs repo copy cap 8). If a window serves a different deck or program, every number in §1 is a different measurement and the targets must be recomputed | §0 preflight readback, every window |

## 6. Corrections this charter makes to the brief

1. `prefix cache 16` — **confirmed by the record** (`apu-bfcache-20261205/REPORT.md` §5: live deck
   sha `890fbb84`, `prefix_cache_capacity: 16`), but the **repo copy still says 8**
   (`deploy/inkling-apu-pool64.json:17`): the tree and the live box disagree, and the record (live
   deck) wins. Any window that serves the repo deck silently reverts the cache.
2. `per-kernel share of 261K prefill: far 45.6 %, ts2 1.3–1.7 %` — confirmed (bf-profile table,
   far 132,082.99 ms of 289,784.8 ms busy; ts2 3,732.49 ms = 1.29 %). Note the c126/c261 tables'
   own caveat: their warm-up requests add ~0.6–0.8 s to the busy total.
3. `decode device utilisation 95–98 %` — confirmed, and the two withdrawn figures (58.9 %, 41 %
   idle) are named in §3's discipline rules so they cannot come back.
4. `4-row 2.15× total / 0.54× per row at 32K` — confirmed, but the measurement is greedy (`T=0`)
   and therefore not on the same regime as the 41.4 / 27.4 rows; the charter re-measures R6 in card
   sampling rather than quoting 17.4 tok/s/row against 41.4.

---

## Addendum (orchestrator, 2026-12-06, after the charter was written)

Two facts in §0 changed within the hour, both measured, and one tier table that the charter
assumed rather than stated:

1. **The repo deck is fixed.** `deploy/inkling-apu-pool64.json` now carries
   `prefix_cache_capacity: 16`, matching the live deck, committed with
   `tools/c2/apu-test-tiers-20261206/NOTES.md`. The §0 warning stands as history; serving the
   repo copy no longer reverts the cache.
2. **A testing-quick deck exists and its hypothesis was refuted**: `deploy/inkling-apu-quick.json`
   (rows 1, 32K, cache 0) restarts in 6.32 s against production's 6.20 s, so it saves no startup
   time - the pool is elastic and the program is already prepared. rows 1 also serialises two
   concurrent requests (13.2 s vs 6.6 s). Its only honest use is a deterministic single-stream
   test, not a faster one.
3. **Test tiers, measured** (production deck, BF): 2K probe 1.5 s; 12K cold 8.9-9.8 s; 32K 22.6 s;
   two identical 8K concurrent 4.1 s; four distinct 12K concurrent 8.42 s total; 126K 106 s;
   261K 289 s; 4x192K soak ~21 min. A smoke test that reaches the far path
   (`cFAR_MIN = 1056`) therefore costs ~9 s. Deep depths are needed for a verdict, not for
   "does this build work".
4. **One unexplained anomaly is open**, and it matters for any concurrent A/B: two distinct
   ~9.6K prompts issued concurrently took 251.7 s and 251.3 s with `cached_tokens` 8191, while
   three cold prompts of the same size afterwards took 8.9-9.8 s. Filed in the tiers note, not
   attributed. **Until it is attributed, do not run two arms of an A/B concurrently** - run them
   interleaved and serial, as every prior window did.
5. `/v1/models` is empty for ~6 s after the journal logs `ready`, so readiness must be asserted
   as a non-empty model list, not as an HTTP 200.

## Amendment 2 (orchestrator, 2026-12-06): the kit's roofline tool replaces the hand arithmetic

The targets in the charter were derived by hand from the community leader's published numbers.
`loom-kb/method/decisions.md` -- which arrived with the 2026-12-06 upstream update and did not
exist in the installed copy -- is normative on this and says the opposite: *"The bar is the
hardware roofline of the row's whole data flow, not a leader's number and not a per-kernel or
overlay ceiling"*, and a leader is *"a floor on ambition, never a cap and never a stop reason."*

`loom-roofline/roofline.py` was run against the real GGUF on strix-play (CPU only, no card
time), `--device strix-halo --ctx 196608 --budget-h 20`, with the leader numbers we hold:

| metric | ceiling | TARGET | stretch | our measured |
|---|---|---|---|---|
| decode_tps | 98.5 | **76.8** | 84.5 | 41.4 warm |
| decode_tps_196k | 40.6 | **37.0** | 37.8 | 27.4 at 126K |
| prefill_196608 @ 85 W | 4607.4 | **2048.1** | 2792.8 | ~1,622 at 3K |
| c4_steady | 181.9 | **154.6** | 172.8 | ~32.4 aggregate at 4 rows |

Output: `bench/roofline-inkling-strix-halo.json`. Two consequences:

1. **The charter's leader-derived targets are withdrawn where they disagree.** `decode_tps`
   target is 76.8 (not 60.4), `prefill_196608` 2048.1, `c4_steady` 154.6. A leader number is a
   floor on the target, not the target.
2. **The largest measured gap is the 4-stream row**, not prefill: ~32.4 tok/s aggregate against
   a 154.6 target (4.8x), while decode at 196K is 27.4 against 37.0 (1.35x). The lane should be
   ordered by that gap, and the 4-row row's buckets should be profiled before more prefill work.

Caveat on the tool: `--leader prefill_196608=1599` did not lift the prefill target (it was
already below it), and the c4 ceiling assumes the row's stated throughput definition; both
should be re-checked when the first bucket profile lands (`--buckets`, per decisions.md §1).
