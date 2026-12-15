# PLAN — Lane W6-A (implement-qwen4): gemv-fusion A/B window v2, casper R9700 GPU 1

Pre-registered 2026-12-15, BEFORE any swap, probe or measurement on casper. Any decision number
taken before this file existed is void. The only casper activity so far is read-only inspection
(unit state, `sha256sum` of the production files, `/v1/models` listing, a `strings` probe of the
loom-serve binary) — read back in §0. This plan implements the W6-A dispatch on top of the W4-B
variant (`tools/c2/refbase-20261215/w4b-gemvgroup/`, PREREG.md sha `1dcdf621…`, EQUIV.md sha
`ef0daee8…`) after W5-A (`w5a-gemvgroup-window/REPORT.md`) aborted at its 33k full-text
equivalence gate because this service is nondeterministic at 33k T=0 across restarts.

## 0. State read back before this plan (read-only, 2026-12-15)

- `systemctl is-active loom-serve-gfx12` → `active`.
- `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` → `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (production arm A).
- `/opt/loom/Inkling-2-Mini-fp8kv/program/prepare.loom` → `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54`.
- drop-in `/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf` → `7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302` (production).
- `/v1/models` → id `inkling-4x192k-agent` (production deck `ab5de9d3…`).
- loom-serve binary probe: `strings /opt/loom/venv03/bin/loom-serve | grep -i logprob` returns
  only `"logprobs":null` response serialization; no `top_logprobs` handling string exists.
  **The service does not compute logprobs** — this refutes the logprob option of the dispatch's
  check-(ii) example by inspection; check (ii) is therefore designed without logprobs (§2 G2).

## Question

Does the W4-B fused attention-input group (kernel `g_ink_attngrp8_t4_q8_r1`, replacing 5
`g_mv_q8_0_k2304_t4_q8_r1` launches + bf16 sink/conv wrappers per visit in the t∈{2,3,4} band;
304 launches → 48 per band visit; step launches 1,982 → 1,726) reduce decode time at the lane's
4-row regime by ≥ 0.5 %, with content-equivalence enforced by an instrument that CAN pass?

## Arms

| arm | what | program sha256 | bytes | lines |
|---|---|---|---|---|
| **A** | pristine monolith (= today's production program) | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | 5,849,037 | 83,582 |
| **B** | W4-B fused variant | `3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618` | 5,901,344 | 84,515 |

- Arm B artifact: `tools/c2/refbase-20261215/w4b-gemvgroup/casper-deployed.w4b.loom` (patch
  `w4b.patch` sha `2782cf97…`; local sha read back 2026-12-15 before this plan: `3c56d474…` ✓).
- Arm A is the file currently at `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` on casper
  (§0) and is also the restore target.
- Swap mechanics: backup of the production file with sha sidecar; each arm staged as
  `llm.loom.new`, sha-verified, atomic `mv` over `llm.loom`, sha read back; service restarted.

## Deck (both arms identical for the whole window; drafting noise cannot swamp a ~1 % delta)

Undrafted deck `/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json`, sha
`50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516`, `draft_depth 0`, model id
**inkling-fp8-4x192k** (the dispatch's "draft0 deck"). Installed once via the w4a drop-in recipe
(production drop-in `7c5804bf…` backed up with sha sidecar; generated draft0 drop-in differs in
exactly the `--model=` line; device `GPU-df296ae94fa9916a` and pool flags
`--pool_backing=elastic --memory_bytes=32256mib` preserved). Production deck for restore:
`/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` sha
`ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed`.

## Workload

- **Timing prompts (pinned)**: `tools/c2/attnvar-window-20261213/evidence/prompts.json`, sha
  `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` (read back locally
  2026-12-15 ✓; 4 token-disjoint prompts, 33,390 prompt tokens each measured in the 2026-12-13
  window). 4 concurrent sessions, `max_tokens 256`, `temperature 0.0`, `seed 7`, streaming.
  T=0 note per `BENCHMARK-METHOD.md §0`: this forbids campaign benchmark numbers; this is a
  dispatched paired one-kernel comparison. **No campaign number is claimed.**
- **Equivalence-gate prompts (~102 tokens, deterministic depth)**:
  - `prompts_short4.json` — the 4 prompts of W5-A `diag_equiv.py` (`PROMPTS_SHORT`), reconstructed
    byte-identically; `sha256(json.dumps(...))` = `c61154254e9981ebb6c1e85e32691425f63cf9c65b8fb05d5933cedce69d12b5`,
    read back locally 2026-12-15 and matching W5-A `evidence/diag_equiv.json:short_prompts_sha` ✓.
    Measured prompt_tokens = 102 per session in W5-A (3 runs × 4 sessions).
  - `prompts_short2.json` — the first two of those; `sha256(json.dumps(...))` =
    `bd5117b9331e5a63c54d6f760497c85e0cb9ed3cc1242018ba5f3821058e733e` (new pin; computed locally
    from the same recipe).
  - `prompts_t1.json` — the single W5-A `t1_diag.py` prompt (`PROMPT`); file
    `json.dumps([PROMPT])` sha = `bba693e07006e3a9f75731f9237f33e057e3a4fed953ba6a3932a61df2c59b28`
    (new pin); prompt text sha `388acf4c…` matches W5-A `evidence/t1_diag.json` ✓; measured
    prompt_tokens = 102.
- Gates per run (refusal = no summary, slot incomplete): prompts sha pin; shape gate
  `prompt_tokens` in the per-phase range (timing: [30000, 34000]; gate: [50, 500]); prefix-cache
  gate `prompt_tokens_details.cached_tokens == 0` (fresh restart per slot + token-disjoint prompts
  ⇒ must never fire); **token-count gate: every session must return exactly `max_new` = 256
  completion tokens** (new in W6-A: an early-EOS session makes the decode-time aggregate
  incomparable; refusal named `TOKEN_COUNT_REFUSED`).
- Per-round record: `prompt_tokens`, `cached_tokens`, `ttft`, `decode_s`, `tokens`, `tok_s`,
  `full_s`, `wall_s`, and per-session sha256 of `content + "\x00" + reasoning_content`
  (text-sha) + byte sidecars.

## 1. Equivalence gate — BEFORE any timing, and it CAN pass

W5-A's gate (E0/E1/E2 at 33k, fresh restarts) fired `EQUIV_UNSTABLE`: within-arm A replicates
differ at 33k (evidence: `w5a-gemvgroup-window/evidence/equivalence_gate.json`, decision
`EQUIV_UNSTABLE`; REPORT.md text-sha table — e0_a/e1_a/x3_a flip sessions 1 and 3, and arm A
itself produced arm B's sess0 text `861089a4cfa9` in x3_a). The 33k full-text instrument is
therefore **not** used as a gate here (§1.5). The W5-A post-halt diagnostics established that at
~102-token context the service IS deterministic and A vs B byte-identical at t=4
(`diag_equiv.json`: s0_a == s1_a == s2_b; `t1_diag.json`: A == B at t=1, both
`037660081999…`). This gate re-runs that regime, fresh, with more repeats, and adds a t=2 band
check W5-A never measured.

Every gate run: draft0 deck active, fresh service restart (except where stated), cached==0
enforced, prompts sha-pinned, 256 completion tokens required, text sidecars saved. Any gate run
that errors (rc≠0) halts the window (strict phase).

### G1a — t=4 regime (the fused band at full batch), 4 sessions, ~102-token prompts

Runs, each a fresh restart: `g1a_a1`, `g1a_a2` (arm A), `g1a_b1`, `g1a_b2` (arm B).
**PASS iff all four runs are identical per session** on (text_sha256, tokens, prompt_tokens).
Named outcomes: within-arm mismatch (a1≠a2 or b1≠b2) → `GATE_UNSTABLE` (the instrument, not the
patch, is the problem — same class as W5-A's halt); within-arm stable but cross-arm mismatch →
`GATE_FAIL` (wiring bug per W4-B EQUIV.md §4; bisect-by-visit is the follow-up).

### G1b — t=1 regime (out-of-band; fused kernel inert, wrappers must be transparent)

Single session, `prompts_t1.json`, 256 tokens, T=0 seed 7, fresh restart per run:
`g1b_a1`, `g1b_a2`, `g1b_b1`, `g1b_b2`. **PASS iff all four identical.** Same named outcomes.
(W5-A's t1_diag ran this once per arm; ≥2 repeats is the dispatch's tightening.)

### G2 — independent second check (does NOT rely on 33k determinism; no logprobs — §0)

The dispatch's check-(ii) examples were logprob comparison or same-restart alternating probes.
Logprobs: **not supported by this service** (§0, binary inspection) — unavailable. Same-restart
A/B alternation: **not possible** — the program file is fixed at service start, so one restart
serves exactly one arm; A/B alternation exists only across restarts (which the timing window does
per pair). What IS possible and is pre-registered instead:

- **G2a — t=2 band (the lower edge of the fused band, 2 concurrent sessions).** Two sessions on
  `prompts_short2.json`, 256 tokens, T=0 seed 7, fresh restart per run: `g2a_a1`, `g2a_a2`,
  `g2a_b1`, `g2a_b2`. With two equal-length sessions the batch sits at t=2 for essentially the
  whole run, so this exercises the fused band at its lower edge — the regime W5-A's REPORT left
  as "argument, not measurement" ("t=2/t=3 band equivalence specifically: … t∈{2,3} tail not
  separately exercised"). **PASS iff all four runs identical per session.**
- **G2b — same-restart repeat stability.** On one arm-A restart run the G1a workload twice
  back-to-back (`g2b_a_r1`, `g2b_a_r2`, no restart between); same on arm B
  (`g2b_b_r1`, `g2b_b_r2`). **PASS iff the two runs within each restart are identical.** This
  separates restart-induced flips from intra-service flips and is the "same-restart probe" the
  dispatch allows, adapted to what the server permits.

Gate overall: `GATE_PASS` iff G1a, G1b, G2a, G2b all PASS (comparator
`bin/compare_gates.py` → `evidence equivalence_gate.json`; the analyzer re-checks it from the
embedded run summaries — defense in depth). Any `GATE_UNSTABLE`/`GATE_FAIL`/`GATE_ERROR`:
window aborts, restore, report. No timing is collected on a build that has not passed the gate.

### 1.5 Explicit non-gate: 33k full-text equality

**33,390-token full-text equality between arms (or within an arm across restarts) is NOT a gate
in this window.** Reference: `w5a-gemvgroup-window/REPORT.md` ("Equivalence gate at 33,390×4"
table) and `evidence/equivalence_gate.json` — 2–3 of 4 sessions flip between same-program
replicates at 33k T=0 (first-token flip at reason char 9; mid-stream flips; arm A produced arm
B's sess0 text in its own third replicate). A cross-arm 33k text mismatch therefore carries no
information about the patch. Consequence for the analyzer: per-session text-shas of the 33k
timing runs are recorded as **forensics only** (the count of pairs whose A/B text differs is
reported as service-noise context); a 33k text-sha difference is NOT a window falsifier.

## 2. Timing window — 16 adjacent pairs (dispatch), warm-up discarded

- **17 cycles**, each cycle = 2 adjacent slots; **every slot starts from a fresh service**
  (program swap + `systemctl restart`: empty pool, empty prefix cache, cold page tables).
- Cycle order alternates: odd cycles (A,B), even cycles (B,A). Cycle 1 (A,B) is **warm-up,
  discarded** (attnvar + W5-A precedent); cycles 2..17 = the **16 measured adjacent pairs**.
  34 slots total.
- Per slot: install arm program (backup+`.new`+sha+`mv`+read-back) → restart → wait ready
  (bounded 900 s) → verify (program sha on disk, unit active, model id, one completion) → run
  the 4×33k workload → record GPU state before/after (mclk, junction temp, VRAM, cumulative page
  faults; `page_fault_delta` per slot).
- Serialized arms: the two arms of a pair never run concurrently (lane charter; one loom-serve
  per device).

## 3. Metric and decision rule (pre-registered; frozen — the analyzer's output is the decision)

Dispatch rule, verbatim: **"PASS iff median(B)/median(A) <= 0.995 AND >=12/16 pairs favor B;
10-11 -> extend to 32; decide and report."** Metric instruction, verbatim: **"metric aggregate
as attnvar analyze"**.

Definitions (frozen now, before any data):
- Per run: `decode_time_sum` = Σ per-session `decode_s` (decode-only time) and
  `agg_tok_s` = Σ per-session `tok_s`, `tok_s = (completion_tokens − 1)/(t_last − t_first)`
  (the attnvar `analyze.py` aggregate formula, read back from
  `tools/c2/attnvar-window-20261213/analyze.py`).
- Per measured pair i, **decision metric rT_i = decode_time_sum(B_i)/decode_time_sum(A_i)** —
  the dispatch's "median(B)/median(A) <= 0.995" is a TIME ratio (≤ 0.995 = B at most 99.5 % of
  A's time); this is the same reading W5-A PLAN §4 and W4-B PREREG.md applied to the identical
  rule text. **"Pairs favor B" = rT_i < 1.**
- Secondary (attnvar-style aggregate direction): **rS_i = agg_tok_s(B_i)/agg_tok_s(A_i)**;
  a PASS implies rS ≥ 1/0.995 ≈ 1.005. Reported, not separately decision-bearing.
- **PASS iff median(rT) ≤ 0.995 AND count(rT<1) ≥ 12/16.**
- median(rT) ≤ 0.995 AND count(rT<1) ∈ {10, 11} → **EXTEND to 32**: run 16 further pairs
  (cycles 18..33, same alternating order, same fresh-restart-per-slot), decide on the pooled 32:
  PASS iff median(rT) ≤ 0.995 AND count(rT<1) ≥ 24/32 (the same 3/4 proportion); else FAIL.
  No re-declaration. (A median > 0.995 with 10–11 favours is FAIL, not EXTEND — consistent with
  W4-B PREREG: extend only when the median clears the bar.)
- median(rT) > 0.995 → **FAIL** (improvement < 0.5 % or regression); keep baseline; the patch
  stays in the work dir as a cherry-pick candidate.
- median passes but count(rT<1) < 10 → **FAIL**.
- < 16 complete measured pairs → rule applied literally to pairs on hand, flagged
  **UNDERPOWERED**; < 12 pairs can never PASS.
- Sign-test context (reported, not a bar): P(X ≥ 12 | Bin(16, ½)) = 2517/65536 = 0.0384;
  pooled-32 bar P(X ≥ 24 | Bin(32, ½)) = 0.1432 (computed by the analyzer).
- Rationale (set now): within-session decode noise floor ~2.5 % (lean-kernel AGENTS trap 21;
  attnvar's 16 pairs showed ±2–3 % per-pair spread); a ≈1 % effect needs 16 adjacent pairs at
  usable power; the 0.995 bar is half the expected effect, so mildly optimistic estimates do not
  manufacture a PASS.

**No-regression note (t=1):** the W4-B PREREG no-regression probe ("any 1-row slowdown > 0.5 %
blocks PASS") is NOT re-run as dedicated probe pairs in this window, and the G1b gate runs
(n=2/arm, short context, no prior noise-floor estimate for this instrument) do not carry a
blocking 0.5 % threshold — an unenforceable bar is worse than a named gap (W5-A lesson). The
G1b decode_s medians are reported descriptively with their scope. Claim status for the
t=1 no-regression question in this window: `not_attempted (no dedicated probe pairs; G1b
n=2 descriptive only)`. The t=8 probe remains infeasible: decode rows are capped at 4 by the
service, excess sessions queue (W5-A PLAN Addendum A, measured, `concurrency_probe.json`) —
claim `not_attempted (infeasible: decode rows capped at 4)`.

## 4. Window-level falsifiers (analyzer-computed)

1. **CARD_FAULT**: any measured run with GPU-1 page-fault delta > 0 → window void, restore once,
   NO retry (trap 46). Baseline cumulative count recorded at setup; only per-slot deltas gate.
2. **DRIFT**: |median(decode_time_sum A, cycles 14..17) / median(A, cycles 2..5) − 1| > 0.05 →
   window void, verdict INCONCLUSIVE-DRIFT. (Fixed on cycles 2..5 vs 14..17 whether or not the
   extension runs.)
3. **UNDERPOWERED**: < 16 complete measured pairs → rule applied to pairs on hand, flagged.
4. Refusals (prompts-sha / shape / cache / token-count) → incomplete slot; **3 cumulative failed
   slots → halt**, restore, UNDERPOWERED path.
5. **GATE failure** (any of G1a/G1b/G2a/G2b not PASS) → window aborts before timing; verdict
   INCONCLUSIVE-GATE.
6. **HARD CAP**: 240 min from driver start, 15 min stop buffer; projection after each cycle
   (elapsed + remaining slots × (mean run wall + 45 s transition)); on breach: stop, restore,
   `cap_stop.json`, flag UNDERPOWERED. (Expected usage: gate ≈ 8 min; 34 timing slots × ~100–120 s
   ≈ 60–70 min; restore ≈ 3 min; with extension ≈ +55 min.)
7. NOT a falsifier: 33k cross-arm text-sha differences (§1.5) — recorded as forensics only.

## 5. Restore contract (mandatory, every exit path — normal, gate abort, refusal, cap, ERR, SIGINT/TERM)

1. Program: restore `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` from the production backup
   (`.new` + sha verify `113c95b7…` + `mv` + read-back).
2. Drop-in: re-install the saved production `10-variant.conf` byte-identical (sha `7c5804bf…`
   verified after copy); `daemon-reload`; `restart loom-serve-gfx12`.
3. Verify: unit active; `lean-kernel/scripts/casper-serve-ready.sh` prints READY (run from venus
   after the window, plus the in-driver checks below); program sha `113c95b7…`; `prepare.loom`
   sha `3a111c8a…`; `/v1/models` id `inkling-4x192k-agent`; one real completion; deck read-back
   (drop-in `--model=` line points at `deploy-inkling-4x192k-agent.json`, deck file sha
   `ab5de9d3…`); page-fault delta recorded; `restore_receipt.json` written.
4. Any restore failure = CRITICAL, manual intervention named in the report. A window that ends
   without the restore receipt is reported as such, not as a clean finish.

## 6. Rule provenance (quoted)

Dispatch (W6-A): "PRE-REGISTER PLAN.md: fixed equivalence gate that CAN pass: (i) short-context
(~102 tok) A==B byte-identical at t=1 and t=4 (re-run it, fresh, >=2 repeats; this is the gate),
(ii) an independent second check of your choice that does not rely on 33k determinism …, (iii)
state explicitly that the 33k full-text equality is NOT a gate (with the W5-A evidence reference).
Then timing: 16 adjacent pairs A/B (alternating order) at 4x33K prompts sha 9beebe04…, max_new
256, T=0 seed 7, draft0 deck, fresh restart per slot; metric aggregate as attnvar analyze; rule:
PASS iff median(B)/median(A) <= 0.995 AND >=12/16 pairs favor B; 10-11 -> extend to 32; decide
and report."

W4-B PREREG.md (sha `1dcdf621…`): "**PASS** iff median(B)/median(A) ≤ 0.995 (≥ 0.5 % improvement
…) **and** ≥ 12/16 pairs favor B"; "INCONCLUSIVE iff PASS on the median but 10–11/16 pairs —
extend to 32 pairs before any decision; do not re-declare."

## Boundaries

GPU 1 only (`GPU-df296ae94fa9916a`, BDF `0000:64:00.0`). Never GPU 0 (`0000:05:00.0`), never
`loom-serve-qwen35`/radiance/`:8081`/`casper-gpu-api`. `/opt/loom` program swap only within the
window, with backup + `.new` + sha sidecar + restore (§5). `timeout` on every ssh/request/wait.
Never `find /`. Scratch on casper: `/home/austinsr/wt/w6a-gemv-window2/work/`. Local writes
confined to this directory; no git commit. Fail closed on any sha mismatch, refusal or HTTP
failure: stop, restore, report.

## Artifact set

This directory: `PLAN.md` (this file), `bin/` (w6a_workload.py, compare_gates.py,
analyze_w6a.py, run_window.sh, setup_casper.sh), `evidence/` (pins.json, gate + timing records,
driver.log, analyzer output, restore receipts copied back from casper), `REPORT.md`.