# PLAN — Lane W5-A: A/B card window for the W4-B gemv group fusion, casper R9700 GPU 1

Pre-registered 2026-12-15, BEFORE any swap, probe or measurement. Any decision number taken before
this file existed is void. This plan implements the W4-B lane's PREREG.md
(`tools/c2/refbase-20261215/w4b-gemvgroup/PREREG.md`) on the granted card window, with the
task-dispatched rule quoted verbatim in §6. Measurement only; the live program `113c95b7…` and the
production deck `ab5de9d3…` (model `inkling-4x192k-agent`) are restored and verified at the end.

## Question

Does the W4-B fused attention-input group (kernel `g_ink_attngrp8_t4_q8_r1`, replacing 5
`g_mv_q8_0_k2304_t4_q8_r1` launches + bf16 sink/conv wrappers per visit in the t∈{2,3,4} band;
step launches 1,982 → 1,726) reduce decode time at the lane's 4-row regime by ≥ 0.5 %, with no
regression outside the band?

## Arms

| arm | what | program sha256 | bytes | lines |
|---|---|---|---|---|
| **A** | pristine monolith (= today's production program) | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | 5,849,037 | 83,582 |
| **B** | W4-B fused variant | `3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618` | 5,901,344 | 84,515 |

- Arm B artifact: `tools/c2/refbase-20261215/w4b-gemvgroup/casper-deployed.w4b.loom` (patch
  `w4b.patch` sha `2782cf97…`; compile evidence BUILD.md: VGPR 68/69 tier 72, occ 100 %, 0 spills,
  hsaco `714f50f1…`). Local sha read back 2026-12-15 before this plan was written.
- Arm A is the file currently at `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` on casper
  (sha read back 2026-12-15T14:16Z: `113c95b7…`). It is also the restore target.
- Program swap mechanics per task: backup of the production file with sha sidecar; each arm
  installed as `llm.loom.new`, sha-verified, then atomic `mv` over `llm.loom`, sha read back;
  service restarted to pick it up. `/opt/loom/Inkling-2-Mini-fp8kv/program/` is owned by
  austinsr (read back); no sudo needed for the program file.

## Deck (both arms identical — drafting noise cannot swamp a ~1 % delta)

Undrafted deck `/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json`, sha
`50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516` (read back on casper
2026-12-15), `draft_depth 0`, model id **inkling-fp8-4x192k**. Swapped in once via the attnvar
drop-in recipe (production drop-in `10-variant.conf` sha `7c5804bf…` backed up with sha sidecar;
generated draft0 drop-in differs in exactly the `--model=` line; device `GPU-df296ae94fa9916a`
and pool flags `--pool_backing=elastic --memory_bytes=32256mib --parameter_idle_ms=0` preserved).
The drop-in is held constant for the whole window; only the program file swaps per slot.
Production deck for restore: `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json`
sha `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` (read back on casper).

## Workload (both arms, every run)

- Pinned prompts: `tools/c2/attnvar-window-20261213/evidence/prompts.json`, sha
  `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` (read back locally and in
  the attnvar pins.json; 4 fixed token-disjoint prompts, measured 33,390 prompt tokens each in
  the 2026-12-13 window). No calibration request is needed — the prompts are already pinned.
- 4 concurrent sessions, `max_tokens 256`, `temperature 0.0`, `seed 7`, streaming.
  Temperature-0 note: per `BENCHMARK-METHOD.md §0` this forbids campaign benchmark numbers; this
  window is a dispatched paired one-kernel comparison, so T=0 makes the decode stream
  deterministic and the equivalence gate enforceable. **No campaign number is claimed.**
- Gates per run (refusal = no summary, pair incomplete): prompts sha; shape gate
  `prompt_tokens ∈ [30000, 34000]`; prefix-cache gate `prompt_tokens_details.cached_tokens == 0`
  (fresh restart per slot + token-disjoint prompts ⇒ must never fire).
- Per-round record: `prompt_tokens`, `cached_tokens`, `ttft`, `decode_s`, `tokens`, `tok_s`,
  `full_s`, `wall_s`, and per-session sha256 of `content + "\x00" + reasoning_content`
  (text-sha; enables a post-hoc equivalence re-check over the whole timing window — see §4).

## 1. Equivalence gate — BEFORE any timing (task: "if any difference, abort and report")

The W4-B claim status is `proved_symbolic`, not executed (EQUIV.md §4); the L1 buffer-hash
instrument needs a live HAL device, which this window is. The card-level instrument available is
the deterministic end-to-end run: T=0 + fixed prompts + fresh service ⇒ the token stream is
deterministic, so identical programs must produce byte-identical responses. Phases, each with a
fresh service restart:

- **E0**: arm A, 4-session workload (the timing workload shape). Save per-session full text.
- **E1**: arm A again (fresh restart, same run). **E0 vs E1 must be byte-identical** —
  within-arm determinism at 33k context is a precondition for interpreting A-vs-B. If E0 ≠ E1:
  abort, named `EQUIV_UNSTABLE` (service non-determinism makes the gate unenforceable), restore,
  report. (Tightening of the task rule, justified: without it a A-vs-B mismatch cannot be
  attributed.)
- **E2**: arm B, same run. **E0 vs E2 must be byte-identical** per session:
  sha256(content + "\x00" + reasoning_content) and `completion_tokens`. Any difference: abort,
  named `EQUIV_FAIL` (wiring bug per EQUIV.md §4 — bisect by visit is the follow-up), restore,
  report. No timing is collected on a build that is not content-identical.
- The t∈{2,3,4} band is exercised by the 4-session run (t=4 while all four sessions decode,
  t=3/2 briefly as they finish staggered); t=1 is exercised by the probes (§2). t=8 is
  unreachable on this service — see §2.

## 2. No-regression probes (block PASS per task: ">0.5% regression at t=1/t=8 blocks")

- **t=1 probe (measured)**: single-session runs on `prompts[0]`, 256 tokens, T=0, seed 7, fresh
  restart per run, interleaved adjacent order A,B,A,B,A,B (3 adjacent pairs). Per-arm statistic =
  median of the 3 runs' `decode_s`. **Block PASS iff median_B/median_A > 1.005.** Text-sha of the
  single session must match across arms (wrapper transparency at t=1); mismatch ⇒ `EQUIV_BREACH`,
  window void. (PREREG said "one short run per arm"; 3 runs/arm is a tightening — more data for
  the same threshold, never a loosening.)
- **t=8 probe: declared INFEASIBLE, with a preflight falsification test.** The draft0 deck caps
  `max_sessions 4` / `rows 4`, so concurrent decode rows t ≤ 4 and the t>4 bands (le8/pair/gemm)
  are unreachable on this service. Preflight test (recorded, not a decision input): fire 5
  concurrent minimal requests at the draft0 service and record how many are admitted. If 5 are
  admitted (contradicting the deck), the window stops and this plan is revised before any
  measurement continues. If ≤ 4 admitted (expected), t=8 stays declared infeasible; the
  structural argument stands (EQUIV.md §3: at t>4 the fused launch's condition 2≤t≤4 is false and
  the `w4sep` wrappers run the original launches — code path identical to pristine up to scalar
  condition evaluation), but no t=8 number is claimed. Claim vocabulary for t=8:
  `not_attempted (infeasible: max_sessions=4)`.

## 3. Timing window — 16 adjacent pairs (task/PREREG), warm-up discarded

- **17 cycles**, each cycle = 2 adjacent slots; **every slot starts from a fresh service**
  (program swap + `systemctl restart`: empty pool, empty prefix cache, cold page tables).
- Cycle order alternates to cancel thermal/cache drift (PREREG: "A,B,B,A alternating block
  order"): odd cycles run (A,B), even cycles run (B,A). Cycle 1 (A,B) is **warm-up, discarded**
  (attnvar precedent); cycles 2..17 = the **16 measured adjacent pairs**. 34 slots total.
- Per slot: swap program (backup+`.new`+`mv`+sha sidecar, §Arms) → restart → wait ready
  (bounded 900 s) → verify (program sha on disk, model id, one completion) → run workload →
  record context (GPU state before/after: mclk, junction temp, VRAM used, cumulative page faults;
  `page_fault_delta` per slot).
- Serialized arms: the two arms of a pair never run concurrently (lane charter; one loom-serve
  per device, AGENTS.md §4).

## 4. Metric and decision rule (pre-registered; frozen — the analyzer's output is the decision)

Per run: `agg_tok_s = Σ tok_s` over the 4 sessions (attnvar `analyze` formula;
`tok_s = (completion_tokens − 1)/(t_last − t_first)` per session) and
`decode_time_sum = Σ decode_s` over the 4 sessions (decode-only time aggregate).
Per measured pair i: **rT_i = decode_time_sum(B_i)/decode_time_sum(A_i)** (decision metric —
PREREG's ≤0.995 direction is a time ratio) and **rS_i = agg_tok_s(B_i)/agg_tok_s(A_i)**
(attnvar-style secondary, reported, same expected direction).

**PASS iff median(rT) ≤ 0.995 AND ≥ 12/16 pairs favor B (rT < 1)** — task/PREREG verbatim:
"PASS iff median(B)/median(A) <= 0.995 AND >= 12/16 pairs favor B".
- 10–11/16 favor B with median(rT) ≤ 0.995 → **extend to 32**: run 16 further pairs (cycles
  18..33, same alternating order), then decide on the pooled 32: PASS iff median(rT) ≤ 0.995 AND
  count(rT<1) ≥ 24/32 (the same 3/4 proportion, fixed now before any data); else FAIL.
  No re-declaration.
- median(rT) > 0.995 → **FAIL** (improvement < 0.5 % or regression); keep baseline, the patch
  stays in the work dir as a cherry-pick candidate.
- median passes but count(rT<1) < 10 → **FAIL**.
- t=1 probe block (§2) → **FAIL** regardless of the 4-row result.
- Sign-test context (reported, not a bar): P(X ≥ 12 | Bin(16, ½)) = 2517/65536 = 0.0384.
- Rationale (set now): within-session decode noise floor ~2.5 % (AGENTS trap 21; attnvar's 16
  pairs showed ±2–3 % per-pair spread); a ≈1 % effect needs 16 adjacent pairs at usable power;
  the 0.995 bar is half the expected effect, so mildly optimistic estimates do not manufacture a
  PASS.

**Window-level falsifiers (analyzer-computed):**
1. **DRIFT**: |median(decode_time_sum A, cycles 14..17) / median(A, cycles 2..5) − 1| > 0.05 →
   window void, verdict INCONCLUSIVE-DRIFT.
2. **CARD_FAULT**: any measured run with GPU-1 page-fault delta > 0 → window void, restore once,
   NO retry (trap 46). Baseline cumulative count recorded at window start (read back: 89 at
   2026-12-15T14:2xZ); only per-slot deltas gate.
3. **EQUIV_BREACH**: text-sha mismatch between arms on ANY measured pair (the equivalence gate
   was a precondition; a late breach voids the window).
4. **UNDERPOWERED**: < 16 complete measured pairs → rule applied literally to pairs on hand,
   flagged; < 12 pairs can never PASS.
5. Refusals (shape/cache/prompts-sha) → incomplete pair; **3 cumulative failed slots → halt**,
   restore, UNDERPOWERED.
6. **HARD CAP**: 240 min from driver start, 15 min stop buffer; projection after each cycle
   (elapsed + remaining slots × (mean run wall + 45 s transition)); on breach: stop, restore,
   `cap_stop.json`, flag UNDERPOWERED. (Expected usage ≈ 75 min: 34 slots × ~90 s + phases.)

## 5. Restore contract (mandatory, every exit path — normal, refusal, cap, ERR, SIGINT/TERM)

1. Program: restore `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` from the production backup
   (`.new` + sha verify `113c95b7…` + `mv` + read-back).
2. Drop-in: re-install the saved production `10-variant.conf` byte-identical (sha `7c5804bf…`
   verified after copy); `daemon-reload`; `restart loom-serve-gfx12`.
3. Verify: unit active; `/home/user/projects/lean-kernel/scripts/casper-serve-ready.sh` prints
   READY (registration ready + model listed + real completion); program sha `113c95b7…`;
   `prepare.loom` sha `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54`;
   `/v1/models` id `inkling-4x192k-agent`; one real completion; page-fault delta recorded.
   Deck drop-in read-back pasted in the report.
4. Any restore failure = CRITICAL, manual intervention named in the report. A window that ends
   without the restore receipt is reported as such, not as a clean finish.

## 6. Rule provenance (quoted)

Task dispatch: "rule from PREREG: PASS iff median(B)/median(A) <= 0.995 AND >= 12/16 pairs favor
B; 10-11/16 -> extend to 32; any L1/equivalence failure or >0.5% regression at t=1/t=8 blocks."
W4-B PREREG.md: "**PASS** iff median(B)/median(A) ≤ 0.995 (≥ 0.5 % improvement …) **and** ≥ 12/16
pairs favor B"; "**INCONCLUSIVE** iff PASS on the median but 10–11/16 pairs — extend to 32 pairs
before any decision; do not re-declare."; "No-regression probes: any 1-row or 8-row slowdown
> 0.5 % blocks PASS regardless of the 4-row result."

## Boundaries

GPU 1 only (`GPU-df296ae94fa9916a`, BDF `0000:64:00.0` — both read back on casper). Never GPU 0
(`0000:05:00.0`), never `loom-serve-qwen35`/radiance/`:8081`/`casper-gpu-api`. `/opt/loom`
program swap only within the window, with backup + `.new` + sha sidecar + restore (§5). `timeout`
on every ssh/compile/request/wait. Never `find /`. Scratch on casper:
`/home/austinsr/wt/w5a-gemvgroup/work/`. Local writes confined to this directory; no git commit.
Fail closed on any sha mismatch, refusal or HTTP failure: stop, restore, report.

## Artifact set

This directory: `PLAN.md` (this file), `bin/` (w5a_workload.py, run_window.sh,
analyze_w5a.py), `evidence/` (pins.json, preflight.log, equiv-phase records, t1-probe records,
runs/*, driver.log, restore receipts copied back from casper), `REPORT.md`.
---

## Addendum A (2026-12-15T14:50Z, written BEFORE any window measurement resumes)

**Admission ceiling measured; the §2 t=8 infeasibility declaration stands on measurement, not
assumption.**

What happened: the pre-window admission probe (5 concurrent HTTP requests, max_tokens 8) recorded
5 completions with max HTTP in-flight overlap 5. §2's premise ("max_sessions=4 ⇒ t≤4") was
documentary, and the probe's interval-overlap metric conflated **HTTP concurrency** with **decode
concurrency**. The driver halted and restored exactly as §2/§5 require (restore receipt
14:27:26Z: program 113c95b7, drop-in 7c5804bf, model inkling-4x192k-agent, completion ok, page
fault delta 0). The window collected no measurement data before the halt.

The diagnostic `concurrency_probe.py` (evidence `concurrency_probe.json`, draft0 deck, pristine
program, short distinct prompts, max_tokens 64, T=0, seed 7) settled the question with a
decode-rate signature test — solo rows run at ~94 tok/s, batched rows at ~62 tok/s:

```
N=1: 94.2 tok/s x1                      (solo row)
N=4: 62.3 tok/s x4, wall 1.14s          (4 batched rows)
N=5: 62.1 tok/s x4 (decode_s 1.014) + 94.5 tok/s x1 (decode_s 0.666), wall 1.89s
     -> 1.89 ≈ 1.14 + 0.67: the 5th session ran SOLO after the batch freed a row,
        not concurrently (its rate equals the N=1 rate, not the batched rate)
N=8: two waves of 4 — 62.5 tok/s x4 then 70.4 tok/s x4, wall 2.15s ≈ 1.01 + 0.90
     -> no wave ever exceeded 4 rows
N=4 repeat: 62.2 tok/s (stable)
```

**Finding:** the service admits arbitrary concurrent HTTP sessions but multiplexes decode into at
most 4 rows (deck `rows`/`max_sessions` = 4 enforced at the decode layer; excess sessions queue).
t>4 decode rows are unreachable on this service — **measured**.

Consequences:
1. The t=8 no-regression probe remains **INFEASIBLE** — claim vocabulary: `not_attempted
   (infeasible: decode rows capped at 4 by the service; excess sessions queue — measured,
   evidence/concurrency_probe.json)`. t=1 remains the measured out-of-band probe; wrapper
   transparency at t>4 remains the structural argument (EQUIV.md §3: at t>4 the fused launch's
   2≤t≤4 condition is false and the w4sep wrappers run the original launches).
2. Driver phase A no longer re-fires the 5-request probe (its result is superseded by this
   evidence); it verifies `concurrency_probe.json` exists and fails closed if absent.
3. No other plan element changes. The measurement regime (4 sessions) sits exactly at the row
   cap — no queueing occurs there — and the equivalence gate, timing structure, decision rule and
   restore contract are untouched.
4. The 2026-12-15T14:27Z halt is reported as a pre-measurement fail-closed stop, not a window
   failure: zero measurement data was collected, production was restored and verified within 24 s
   of the halt.

---

## Addendum B — post-halt diagnostics (2026-12-15T14:35-14:41Z, appended before report writing)

After the window halted EQUIV_UNSTABLE and restored (14:33:43Z), two bounded
diagnostics were run, both self-terminating on a verified production restore:

1. `bin/diag_equiv.py` -> evidence/diag_equiv.json:
   - D1: a third arm-A 33k replicate (x3_a) via the gated harness, to
     characterize the flip rate (3 replicates total).
   - D2/D3: 4-session runs at SHORT (~102-token) prompts — arm A twice
     (s0_a, s1_a; determinism check) then arm B (s2_b; equivalence check).
     Same t=4 decode path the patch touches; prompts pinned by sha in the
     record; cached_tokens must be 0; fresh restart per run.
2. `bin/t1_diag.py` -> evidence/t1_diag.json: the t=1 wrapper-transparency
   text check the halted window never reached (single session, short prompt,
   arms A vs B, fresh restarts, production restore verified).

No timing measurement of any kind was taken in the diagnostics. The window
verdict stands as recorded: INCONCLUSIVE-EQUIV, no A/B timing number.
