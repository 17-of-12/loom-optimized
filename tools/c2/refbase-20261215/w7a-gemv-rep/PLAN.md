# PLAN — Lane W7-A (implement-qwen4): gemv-fusion A/B REPLICATION, pooled-32 decision, casper R9700 GPU 1

Pre-registered 2026-12-15 (this file's mtime is the freeze time), BEFORE any swap, probe or
measurement on casper beyond read-only inspection (§0). Any decision number taken before this
file existed is void. The pooled decision rule (§3) is frozen here before a single W7-A slot
runs; the analyzer (`bin/analyze_pooled.py`, sha in §10) recomputes every ratio from raw
committed records and its output is the decision — never the driver's, never a mean of means.

This window replicates W6-A (`tools/c2/refbase-20261215/w6a-gemv-window2/`, REPORT.md verdict
**PASS** on its own 16-pair rule: median(rT)=0.9858, 12/16 favour B) because the favour count
sits **exactly at the PASS minimum** — knife-edge, P(X≥12|Bin(16,½))=0.0384 — and a deployment
decision must not rest on it. W7-A adds 16 fresh adjacent pairs under the identical protocol;
the decision statistic is the **pooled 32** (W6-A c02..c17 + W7-A c02..c17).

## 0. State read back before this plan (read-only, 2026-12-15)

Casper (`ssh austinsr@192.168.4.15`, 16:37:34Z):
- `systemctl is-active loom-serve-gfx12` → `active`; `/v1/status` registration → `ready`;
  `/v1/models` → id `inkling-4x192k-agent`.
- `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` → `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (arm A = production).
- `.../program/prepare.loom` → `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54`.
- drop-in `/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf` → `7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302` (production).
- decks: `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` → `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` (production);
  `.../deploy-fp8-4x192k-big.draft0.json` → `50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516` (window deck).
- GPU-1 cumulative dmesg page faults: **87** (same baseline W6-A ended at); no stray `*.new` files in the program dir.
- W6-A's casper work dir `/home/austinsr/wt/w6a-gemv-window2/work/` still present (not reused; W7-A stages fresh).

Venus (local, 2026-12-15):
- Arm B artifact `tools/c2/refbase-20261215/w4b-gemvgroup/casper-deployed.w4b.loom` → `3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618` ✓ (= W6-A pin).
- 33k timing prompts `tools/c2/attnvar-window-20261213/evidence/prompts.json` → `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` ✓.
- W6-A harness shas re-verified against its window_meta: workload `6b142a96…` ✓, comparator
  `13a98dbb…` ✓ (both reused byte-identical; see §10).
- W6-A evidence integrity probe: all 136 timing rows across c01..c17 have prompt_tokens=33390,
  cached_tokens=0, tokens=256, and every context carries the correct arm pin + model id
  (0 violations) — the pooled analyzer's fail-closed invariants hold on W6-A's records today.
- `analyze_pooled.py --check-w6a` (validation-only dry run, this directory's evidence): recomputes
  W6-A's subset from raw records → median(rT)=0.9858428886, favour 12/16, drift 0.008002, card
  faults [] — **exactly** W6-A's committed `ANALYZER-OUTPUT.json` summary_stats (fail-closed match
  within 1e-9). The subset machinery is record-bound before the window starts.

## Question

Does the W4-B fused attention-input group (`g_ink_attngrp8_t4_q8_r1` replacing 5
`g_mv_q8_0_k2304_t4_q8_r1` launches + bf16 sink/conv wrappers per visit in the t∈{2,3,4} band;
304 launches → 48 per band visit; step launches 1,982 → 1,726) reproduce W6-A's ≈1.4 % decode
gain on 16 **fresh** adjacent pairs, such that the **pooled 32-pair** statistic clears the
pre-registered bar? This is the replication gate on a deployment decision; no campaign number is
claimed (T=0 paired one-kernel comparison per W6-A PLAN; `BENCHMARK-METHOD.md §0`).

## Arms (identical to W6-A; the pooled statistic is only defined for identical arms)

| arm | what | program sha256 | bytes |
|---|---|---|---|
| **A** | pristine monolith (= today's production program, restore target) | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | 5,849,037 |
| **B** | W4-B fused variant | `3c56d4747443e86bc4d7d5faeaf02ee8a23809de06add0dfd8e0e00aa9619618` | 5,901,344 |

Arm B staged from the W4-B artifact (§0); arm A copied on-card from the live production file,
never scp'd. Swap mechanics identical to W6-A: backup + `.new` + sha verify + atomic `mv` +
read-back; production backup sha sidecar; restore contract §8 on every exit path.

## Deck and workload (identical pins to W6-A)

- Undrafted deck `/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json` sha
  `50b7453c…`, `draft_depth 0`, model id **inkling-fp8-4x192k** — installed via the w4a drop-in
  recipe (production drop-in `7c5804bf…` backed up with sha sidecar; generated draft0 drop-in
  differs from production in exactly the `--model=` line; device and pool flags preserved).
- Timing prompts: the pinned 4 token-disjoint 33,390-token prompts (`9beebe04…`), 4 concurrent
  sessions, `max_tokens 256`, `temperature 0.0`, `seed 7`, streaming. Per-slot gates: prompts-sha
  pin; shape gate prompt_tokens ∈ [30000, 34000]; prefix-cache gate cached_tokens == 0 (fresh
  restart per slot + token-disjoint prompts ⇒ must never fire); **token-count gate: exactly 256
  completion tokens per session** (refusal `TOKEN_COUNT_REFUSED`).
- Gate prompts: regenerated on-card from the W5-A recipes, sha-verified against the W6-A pins
  (short4 `c6115425…`, short2 `bd5117b9…`, t1 `bba693e0…`).

## 1. Equivalence gate — re-run of the W6-A suite, fresh (dispatch: "re-run it")

Same four groups as W6-A PLAN §1, same named outcomes, every run a fresh restart (except G2b's
r2), draft0 deck active, ~102-token prompts, 256 completion tokens, T=0 seed 7, cached==0:

- **G1a** — t=4 regime (the fused band at full batch), 4 sessions: `g1a_a1 g1a_a2 g1a_b1 g1a_b2`.
  PASS iff all four identical per session on (text_sha256, tokens, prompt_tokens).
- **G1b** — t=1 regime (out-of-band; fused kernel inert): `g1b_a1 g1b_a2 g1b_b1 g1b_b2`, 1 session.
- **G2a** — t=2 regime (lower edge of the fused band), 2 sessions: `g2a_a1 g2a_a2 g2a_b1 g2a_b2`.
- **G2b** — same-restart repeats: `g2b_a_r1 g2b_a_r2 | g2b_b_r1 g2b_b_r2` (r2 no restart).

Named outcomes (W6-A §1): within-arm mismatch → `GATE_UNSTABLE` (instrument problem); within-arm
stable but cross-arm mismatch → `GATE_FAIL` (wiring bug). Overall `GATE_PASS` iff all four pass
(comparator `bin/compare_gates.py`, byte-identical to W6-A's; analyzer re-checks from embedded
summaries — defense in depth). Any non-PASS: **window aborts before timing**, restore, verdict
INCONCLUSIVE-GATE. Any gate run rc≠0 halts the window (strict phase).

**33k full-text equality is NOT a gate** (W6-A PLAN §1.5, citing W5-A `EQUIV_UNSTABLE`: the
service is nondeterministic at 33k T=0 across restarts; within-arm replicates differ; arm A
reproduced arm B's sess0 text). Cross-arm 33k text-sha differences in the timing runs are
**forensics only**, never window falsifiers.

Cross-window forensics (reported, NOT blocking): the analyzer compares W7-A's gate session-0 text
shas per group against W6-A's (W6-A's equalled W5-A's earlier the same day). A mismatch would be
reported; only W7-A's own gate decides whether W7-A timing runs.

## 2. Timing window — 16 fresh adjacent pairs (cycle 1 warm-up discarded)

- **17 cycles**, each = 2 adjacent slots; **every slot starts from a fresh service** (program swap
  + restart: empty pool, empty prefix cache, cold page tables). Cycle order alternates with the
  **same per-cycle parity as W6-A** (odd cycle (A,B), even cycle (B,A); cycle 1 = (A,B) warm-up,
  discarded per the attnvar/W5-A/W6-A precedent; cycles 2..17 = the 16 measured pairs). W7-A's
  cycle i carries the same arm order as W6-A's cycle i, so pooled pair j is matched by cycle
  label across the two windows.
- Per slot: install arm program (backup+`.new`+sha+`mv`+read-back) → restart → wait ready
  (bounded 900 s) → verify (program sha on disk, unit active, model id, one completion) → run the
  4×33k workload → record GPU state before/after (mclk, junction temp, VRAM, cumulative page
  faults; per-slot `page_fault_delta`).
- Serialized arms: the two arms of a pair never run concurrently (one loom-serve per device).
- Record per run: `prompt_tokens`, `cached_tokens`, `ttft`, `decode_s`, `tokens`, `tok_s`,
  `full_s`, `wall_s`, per-session text-sha + byte sidecars — the same schema W6-A's analyzer
  consumes, so the pooled engine treats both windows identically.

## 3. Decision rule (FROZEN — the analyzer's output is the decision)

Definitions (identical to W6-A PLAN §3, which froze them before the W6-A data):
- Per run: `decode_time_sum` = Σ per-session `decode_s`; `agg_tok_s` = Σ per-session
  `tok_s = (completion_tokens − 1)/(t_last − t_first)` (attnvar `analyze.py` formula).
- Per pair i: **rT_i = decode_time_sum(B_i)/decode_time_sum(A_i)** (decision; "≤ 0.995" is a
  TIME-ratio reading — W5-A PLAN §4 / W4-B PREREG / W6-A PLAN §3 all applied this reading to the
  identical rule text); **rS_i = agg_tok_s(B_i)/agg_tok_s(A_i)** (secondary, reported).
  "Pair favours B" ⇔ rT_i < 1.

**Decision statistic: the pooled 32 pairs** — W6-A's 16 (c02..c17, recomputed from W6-A's
committed raw records, bound to its `ANALYZER-OUTPUT.json` summary_stats fail-closed) + W7-A's
16 fresh pairs.

**PASS-CONFIRMED iff pooled median(rT) ≤ 0.995 AND pooled count(rT<1) ≥ 24/32.**
**Else FAIL**, naming the unmet clause(s); baseline `113c95b7…` stays; the patch remains a
cherry-pick candidate in the work dir. No re-declaration.

**Bar provenance and the dispatch divergence (stated per the dispatch's "state your rule"):**
the W7-A dispatch offered "e.g. ≥ 22/32". The pooled bar **24/32** is the rule frozen in W6-A
PLAN §3 — *"decide on the pooled 32: PASS iff median(rT) ≤ 0.995 AND count(rT<1) ≥ 24/32 (the
same 3/4 proportion)"* — written **before any pair data existed**. 22/32 is weaker (68.75 % vs
75 %) and was written after W6-A's 12/16 was known; adopting it would be post-hoc rule-weakening,
which this programme forbids. **24/32 governs.** The verdict the 22/32 example would have given
is reported as context only, never as the decision. Arithmetic consequence stated now: with W6-A
at 12/16, PASS-CONFIRMED requires W7-A to contribute **≥ 12/16** favouring B; W7-A at ≤ 11/16
cannot PASS-CONFIRM regardless of medians.

Sign-test context (reported by the analyzer, exact binomial tails, not bars):
P(X≥24|Bin(32,½)) = 0.0035; P(X≥22|Bin(32,½)) = 0.0251; P(X≥12|Bin(16,½)) = 0.0384.
(Note: W6-A PLAN §3 quoted "0.1432" as the pooled-32 context tail; the exact tail is 0.0035 —
0.1432 matches no tail of Bin(32,½) near 24 (P(X≥19)=0.1885, P(X≥20)=0.1077). Context-only
number; the bar is the count threshold itself. Filed as a pre-existing finding.)

## 4. Falsifiers and window-level outcomes (analyzer-computed; W7-A internal)

1. **CARD_FAULT**: any W7-A run (gate or timing) with GPU-1 page-fault delta > 0 → window void,
   restore once, NO retry (trap 46). Baseline cumulative count recorded at setup (87 expected).
2. **DRIFT**: |median(decode_time_sum A, W7-A cycles 14..17) / median(A, W7-A cycles 2..5) − 1|
   > 0.05 → verdict INCONCLUSIVE-DRIFT (W7-A's own window; W6-A's drift 0.0080 was its own).
3. **UNDERPOWERED-NO-DECISION**: fewer than 16 complete W7-A measured pairs → the pooled statistic
   is not defined on the pairs on hand; **no decision** (fail closed — the dispatch acceptance
   requires the full 16); descriptive subset stats reported.
4. Refusals (prompts-sha / shape / cache / token-count) → incomplete slot; **3 cumulative failed
   slots → halt**, restore, UNDERPOWERED path.
5. **GATE failure** (G1a/G1b/G2a/G2b or recheck) → INCONCLUSIVE-GATE, abort before timing.
6. **HARD CAP**: 240 min from driver start, 15 min stop buffer; projection after each cycle;
   on breach: stop, restore, `cap_stop.json`, flag UNDERPOWERED. Expected usage ≈ 40 min
   (gate ≈ 5 min + 34 timing slots × ~100–120 s + transitions; W6-A took 36.5 min end-to-end).
7. NOT falsifiers: 33k cross-arm text-sha differences (§1).
8. Cross-window binding (analyzer, fail-closed → AnalyzeError, not a verdict): W6-A evidence not
   GATE_PASS; W6-A committed verdict not PASS; recomputed W6-A subset ≠ committed summary_stats;
   any arm/deck/prompt/model pin differing between the two windows' records; any W7-A timing
   record with wrong arm pin, tokens≠256, cached≠0, prompt_tokens≠33390, or rc≠0 with summary.

## 5. What this window does NOT claim

- No campaign benchmark number (T=0 paired comparison; `BENCHMARK-METHOD.md §0`).
- No kernel attribution: per `docs/45-PROFILING-STACK.md`, external profilers cannot see a Loom
  dispatch; the gain (if it replicates) is end-to-end. Launch-count facts (1,982→1,726/step) are
  compile-time facts from W4-B, re-stated, not re-measured here.
- t=1 no-regression stays `not_attempted` as a PREREG-grade probe (no dedicated pairs; G1b n=2
  descriptive only — same scope statement as W6-A PLAN §3). t=8 probe remains infeasible
  (decode rows capped at 4, W5-A measured).
- Content equivalence claim scope if GATE_PASS: **tested** at t=1/t=2/t=4, ~102-tok, ≤4 sessions,
  T=0 seed 7, on program `3c56d474…` vs `113c95b7…`; logprob-level `unsupported` (the service
  computes no logprobs — W6-A PLAN §0 binary inspection).

## 6. Rule provenance (quoted)

W7-A dispatch: "PRE-REGISTER PLAN.md (replication): same arms, same equivalence gate as W6-A
(short-context byte-identical t=1,2,4 — re-run it), 16 fresh adjacent pairs (or 16 more so that
combined W6-A+W7-A = 32 pairs is pre-registered as the decision statistic: e.g. PASS-CONFIRMED
iff combined pair count favouring B >= 22/32 and combined median ratio <= 0.995; state your
rule). … Restore production, verify READY + program sha 113c95b7 + deck ab5de9d3 + completion."

W6-A PLAN §3 (frozen pre-data): "median(rT) ≤ 0.995 AND count(rT<1) ∈ {10, 11} → **EXTEND to
32**: run 16 further pairs (cycles 18..33, same alternating order, same fresh-restart-per-slot),
decide on the pooled 32: PASS iff median(rT) ≤ 0.995 AND count(rT<1) ≥ 24/32 (the same 3/4
proportion); else FAIL. No re-declaration."

Numbering note: W6-A's "cycles 18..33" was a placeholder for "the next 16 cycles". W7-A is an
independent replication window with its own warm-up (its protocol requires discarding the first
pair, as W6-A's did), so its records are labelled w7a-c01..c17; pooled pair j is matched by
cycle label across windows. The arm-order parity of every pooled pair position equals W6-A's
(cycle 2 (B,A) … cycle 17 (A,B) in both windows). The pooled statistic is over the 32 pairs,
not over cycle numbers.

## 7. Restore contract (mandatory, every exit path — normal, gate abort, refusal, cap, ERR, SIGINT/TERM)

1. Program: restore `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` from the production backup
   (`.new` + sha verify `113c95b7…` + `mv` + read-back).
2. Drop-in: re-install the saved production `10-variant.conf` byte-identical (sha `7c5804bf…`
   verified after copy); `daemon-reload`; `restart loom-serve-gfx12`.
3. Verify: unit active; `lean-kernel/scripts/casper-serve-ready.sh` prints READY (from venus
   after the window, plus the in-driver checks); program sha `113c95b7…`; `prepare.loom` sha
   `3a111c8a…`; `/v1/models` id `inkling-4x192k-agent`; one real completion; deck read-back
   (drop-in `--model=` line points at `deploy-inkling-4x192k-agent.json`, deck file sha
   `ab5de9d3…`); page-fault delta recorded; `restore_receipt.json` written.
4. Any restore failure = CRITICAL, manual intervention named in the report. A window that ends
   without the restore receipt is reported as such, not as a clean finish.

## 8. Boundaries

GPU 1 only (`GPU-df296ae94fa9916a`, BDF `0000:64:00.0`). Never GPU 0 (`0000:05:00.0`), never
`loom-serve-qwen35`/radiance/`:8081`/`casper-gpu-api`. `/opt/loom` program swap only within the
window, with backup + `.new` + sha sidecar + restore (§7). `timeout` on every ssh/request/wait.
Never `find /`. Scratch on casper: `/home/austinsr/wt/w7a-gemv-rep/work/`. Local writes confined
to this directory; no git commit. Fail closed on any sha mismatch, refusal or HTTP failure:
stop, restore, report.

## 9. Artifact set

This directory: `PLAN.md` (this file), `bin/` (w6a_workload.py, compare_gates.py — byte-identical
W6-A reuse; setup_casper.sh, run_window.sh — W7-A adaptations; analyze_pooled.py — the frozen
pooled decision engine), `evidence/` (pins.json, gate + timing records, driver.log, analyzer
output, restore receipts copied back from casper), `REPORT.md`.