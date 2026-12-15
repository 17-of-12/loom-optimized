# PLAN — Lane W9-A (implement-qwen4): combined candidate under the PRODUCTION deck (draft_depth 2) — equivalence gate + 16-pair window, casper R9700 GPU 1

Pre-registered 2026-12-15 (this file's mtime is the freeze time), BEFORE any swap, probe or
measurement on casper beyond the read-only state read-back of §0. Any decision number taken
before this file existed is void. The decision rule (§3/§4) is frozen here before a single slot
runs; the analyzer (`bin/analyze_w9a.py`, sha in §10) recomputes every ratio from raw committed
records and its output is the decision — never the driver's, never a mean of means.

## 0. State read back before this plan (read-only, 2026-12-15T19:49:42Z)

Casper (`ssh austinsr@192.168.4.15`, command in this directory's history; all six lines below
are the read-back):

- `systemctl is-active loom-serve-gfx12` → `active`; `/v1/models` → id `inkling-4x192k-agent`.
- `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` → `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (arm A = production).
- `.../program/prepare.loom` → `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54`.
- drop-in `/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf` → `7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302` (production).
- decks: `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` → `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed`, fields read back: `name inkling-4x192k-agent, draft_depth 2, context_capacity 196608, max_tokens 8192, prefix_cache_capacity 2, admission_overtakes 0` (production deck = the window deck for this lane); `.../deploy-fp8-4x192k-big.draft0.json` → `50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516` (FB-2 fallback deck only).
- `/metrics` (schema **"1"** — measured denominators exist): `loom_serve_model_observation_total{model="inkling-4x192k-agent",…,field="draft_proposed_tokens"} 40`, `…field="draft_accepted_inputs"} 25`, `loom_serve_model_output_tokens_total{…} 47` (cumulative since incarnation 1; the drafter IS live on this service).
- GPU-1 cumulative dmesg page faults: **87** (same baseline W6-A/W7-A/W8-A ended at); no stray `*.new` files in the program dir; GPU-1 VRAM used 20,966,727,680 B.

Venus (local):
- Arm B artifact `w8a-combined/build/casper-deployed.w8a-combined.loom` → `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`, 5,904,465 B, 84,701 lines (re-hashed this session; assembly receipts in `w8a-combined/evidence/ASSEMBLY.md`, PASS 16/16 median rT 0.9807 at the draft0 deck, W8-A REPORT).
- 33k timing prompts `tools/c2/attnvar-window-20261213/evidence/prompts.json` → `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c` ✓ (4 distinct prompts).
- Harness pins re-verified this session: `w6a_workload.py` `6b142a96…`, `compare_gates.py` `13a98dbb…`, W8-A-generated draft0 drop-in recipe output `bb3135a82ee024f865a06315febfb5a6744e826555bedf8d2181e9bfd510d163`, `acceptance.py` `8dfac17b15a761220392e8020670f9f64d0404e41b06ff00ef352f221c88066b` (selftest ALL PASS on venus this session).

## 1. Arms and the premise being tested

| arm | program | sha256 | lines |
|---|---|---|---:|
| A | pristine monolith (= today's production) | `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` | 83,582 |
| B | combined candidate (W4-B gemv group fusion + W6-D FK1-lite + W7-B FK3-sound) | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` | 84,701 |

Arm B's assembly, disjointness proofs, compile receipts and launch-count ledger are W8-A's
(`w8a-combined/PLAN.md` §1, `evidence/ASSEMBLY.md`) — re-cited, not re-done.

**The risk this lane closes (dispatch fact):** B's patches rewrite sites inside `@llm_verify`
(the speculative-verify path). W8-A exercised them only at the **draft0** deck; production runs
**draft_depth 2** (deck `ab5de9d3…`, service id `inkling-4x192k-agent`). At T=0 the drafted-deck
acceptance is ≈0.0–0.002 (`w4a-draft0-c4/summary.json`, docs/50 row 147), i.e. the drafter
proposes and almost nothing is accepted — the verify path runs on every decode step but yields
≈1 target token per step. This window asks: (i) does B behave identically to A on the
short-context suite **under active drafting**, and (ii) does B still cut decode time ≥ the
pre-registered bar under the production deck.

## 2. Question

Under the PRODUCTION deck (`ab5de9d3…`, draft_depth 2, model `inkling-4x192k-agent`) on the live
casper service: does the combined candidate `534f6e73…` (a) pass the short-context equivalence
gate against pristine `113c95b7…` with the drafting machinery active, and (b) reproduce a decode
gain ≥ 0.5 % median (rT ≤ 0.995, ≥ 12/16 pairs favouring B) on the 4×33K/256 T=0 seed 7
workload, with no acceptance or throughput regression?

## 3. Decision rule (FROZEN — the analyzer's output is the decision)

Definitions (identical metric family to W5-A/W6-A/W7-A/W8-A): per run
`decode_time_sum` = Σ per-session `decode_s`; per measured pair i:
**rT_i = decode_time_sum(B_i)/decode_time_sum(A_i)** (decision; the "median ≤ 0.995" reading
W5-A/W4-B/W6-A/W7-A/W8-A applied to identical rule text), `rS_i = agg_tok_s(B_i)/agg_tok_s(A_i)`
(secondary, reported). "Pair favours B" ⇔ rT_i < 1.

**Acceptance per slot (NEW in W9-A, from the dispatch's "record acceptance field each round"):**
each slot dumps `/metrics` immediately before and after the workload run (same incarnation — no
restart between the two dumps; `tools/c2/acceptance.py` refuses reset pairs, sha `8dfac17b…`).
With the live schema-1 counters the record is the MEASURED rate:
`acc_i = Δdraft_accepted_inputs / Δdraft_proposed_tokens` (`proposed_source=measured`), plus
`steps = generated − accepted`, `tokens_per_step`. Acceptance records are written per slot
(`runs/<label>.acceptance.json`) and embedded in `runs/<label>.context.json`.

**Acceptance no-regression clause (FROZEN):** per arm, aggregate across the 16 measured slots,
`acc_agg = Σaccepted / Σproposed` (measured counters only).
`ACC_OK ⇔ acc_agg(B) >= acc_agg(A) − 0.02` (absolute 2-point tolerance; at the expected
acceptance level ≈0.00–0.05 this clause is low-power by construction and is reported as such —
its failure mode is a >2-point behavioural divergence, which is what "no regression in
acceptance" is required to catch). The clause is evaluable only where every measured slot's
record has `proposed_source=measured` and non-None counters; a missing/derived/absent record
makes the clause **not evaluable**, which caps the verdict at REPORT_ONLY (fail closed — a
conjunct whose status is unknown cannot support a PASS).

**PASS iff all three hold:** median(rT) ≤ 0.995 AND count(rT<1) ≥ 12/16 AND ACC_OK.

**REPORT-ONLY iff median(rT) ≤ 0.995 but (count(rT<1) < 12/16 OR ¬ACC_OK OR acceptance not
evaluable)** — the dispatch-specified mixed branch (W8-A wording, extended by this dispatch's
"plus no regression in acceptance or throughput"): report the numbers, name the unmet clause, no
PASS/FAIL verdict, no extension phase pre-registered, deployment decision deferred to the
controller.

**FAIL iff median(rT) > 0.995** (regardless of favour count or acceptance; the unmet clause is
named). Throughput no-regression is enforced by the rT clause itself (decode-time sum is the
decision metric; rS is reported, never a separate bar — W8-A precedent).

Sign-test context (analyzer-reported, not bars): P(X≥12|Bin(16,½)) = 0.0384.

## 4. Equivalence gate — W6-A/W8-A short-context suite, re-run fresh UNDER THE PRODUCTION DECK

Same four groups as W6-A PLAN §1 / W8-A §4, same pinned prompts, same named outcomes, every run
a fresh restart (except G2b's r2), **production deck active (draft_depth 2)**, ~102-token
prompts, 256 completion tokens, T=0 seed 7, cached==0, token-count gate:

- **G1a** — t=4 regime (4 concurrent sessions), 4 runs: `g1a_a1 g1a_a2 g1a_b1 g1a_b2`.
- **G1b** — t=1 regime (1 session), 4 runs: `g1b_a1 g1b_a2 g1b_b1 g1b_b2`.
- **G2a** — t=2 regime (2 sessions), 4 runs: `g2a_a1 g2a_a2 g2a_b1 g2a_b2`.
- **G2b** — same-restart repeats: `g2b_a_r1 g2b_a_r2 | g2b_b_r1 g2b_b_r2` (r2 no restart).

**What the gate compares (dispatch requirement, stated here pre-data):** per session, the tuple
(`text_sha256`, `tokens`, `prompt_tokens`), where `text_sha256` = sha256(content + "\x00" +
reason) over the streamed completion (byte sidecars kept). Drafting CAN change which tokens are
generated (accepted draft tokens enter the text; at acceptance ≈0 the text should be the pure
greedy target stream, but that is a hypothesis this gate tests, not an assumption). Comparator:
`bin/compare_gates.py`, byte-identical W6-A/W8-A reuse (sha `13a98dbb…`): within-arm mismatch →
`GATE_UNSTABLE` (instrument); within-arm stable but cross-arm mismatch → `GATE_FAIL` (wiring);
overall `GATE_PASS` iff all four groups pass. Each gate slot ALSO records its acceptance
(before/after `/metrics`) — descriptive: it shows whether the drafter was actually proposing on
~102-token prompts (a gate suite where `Δproposed = 0` everywhere would be "exercised but
inert" and is reported as such; it does NOT change the gate decision).

**Pre-registered fallback ladder (fires ONLY if a group reports a within-arm mismatch — the
dispatch's "if drafting makes texts differ within-arm" branch; dispatch ambiguity flagged in the
report):**

- **FB-1 (diagnostic, no verdict change):** G2b's same-restart runs discriminate
  restart/state-induced from per-run-induced nondeterminism; first-diff positions are computed
  from the byte sidecars and reported verbatim.
- **FB-2 (the dispatch's "W5-A/W6-A deterministic regime" fallback):** re-run the IDENTICAL
  suite fresh under the **draft0 deck** (drop-in swapped by the sha-verified W4-A recipe to
  `deploy-fp8-4x192k-big.draft0.json`; regenerated drop-in must hash to `bb3135a8…`, the W8-A
  byte-pin; labels suffixed `_d0`; comparator `bin/compare_gates_d0.py`, frozen fork of
  compare_gates.py; then the production drop-in is restored and re-verified before any timing).
  This is the regime W6-B measured deterministic at ~102 tokens (22/22 observations, draft0).
- **FB-3 (verdict mapping, frozen; implemented identically in driver and analyzer, which
  re-checks it from the embedded records):**
  * `GATE_PASS` (P suite) → proceed to timing, mode `full`.
  * `GATE_UNSTABLE` (P suite) AND FB-2 `GATE_PASS` AND every P within-arm diff field is
    `text_sha256` only (tokens/prompt_tokens stable in every group) → proceed to timing, mode
    `partial`: the byte-equivalence claim moves to the deterministic (draft0) regime, and the
    draft2 within-arm text instability is reported as an instrument finding (verdict string
    carries the `GATE_PARTIAL` caveat; it never upgrades to an unqualified equivalence claim).
  * `GATE_FAIL`, `GATE_ERROR`, or any other combination (incl. tokens/prompt_tokens diffs, or
    FB-2 also unstable) → **halt before timing**, restore, verdict `INCONCLUSIVE-GATE`. Fail
    closed: no timing number is taken on a build the gate cannot clear.
  * The dispatch's alternative fallback wording ("compare only when acceptance > 0") is
    addressed as follows: the acceptance records of §4 make the drafter's activity on the gate
    suite visible; if the gate is unstable within-arm AND the gate slots show `Δproposed > 0`
    (drafter live), the instability is attributable to the drafting machinery, and FB-2 is the
    comparison that survives — which is exactly the mapping above. This wording is reported as
    ambiguous; the mapping chosen is the one that keeps a byte-identical comparison in a regime
    where the instrument is known deterministic.

Scope if GATE_PASS (mode `full`): content equivalence **tested** at t=1/t=2/t=4, ~102-tok,
≤4 sessions, T=0 seed 7, draft_depth 2, on `534f6e73…` vs `113c95b7…`; logprob-level
`unsupported` (service computes no logprobs). Scope if mode `partial`: content equivalence
**tested** at the same shapes under draft0, plus the draft2 instability finding; the draft2
byte-equivalence claim is **unsupported** (refuted-as-instrument, not refuted-as-patch).

**33k full-text equality is NOT a gate** (W5-A `EQUIV_UNSTABLE`; W6-B: at ≥ one prefill epoch
the service draws from per-session repertoires, P(two runs of the SAME program agree) ≈ 4.8 %).
Cross-arm 33k text-sha differences are forensics only.

## 5. Timing window — 16 adjacent pairs (cycle 1 warm-up discarded)

- **17 cycles**, each = 2 adjacent slots; **every slot starts from a fresh service** (program
  swap + restart: empty pool, empty prefix cache, cold page tables). Cycle order alternates: odd
  cycle (A,B), even cycle (B,A); cycle 1 = (A,B) warm-up, discarded (W5-A/W6-A/W7-A/W8-A
  precedent); cycles 2..17 = the 16 measured pairs.
- Per slot: install arm program (backup + `.new` + sha verify + atomic `mv` + read-back) →
  restart → wait ready (bounded 900 s) → verify (program sha on disk, unit active, model id
  `inkling-4x192k-agent` — SAME for both arms, since the id comes from the deck, and one
  completion) → `/metrics` before → run the 4×33k workload (4 token-disjoint 33,390-token
  prompts, `max_tokens 256`, `temperature 0.0`, `seed 7`, streaming, 4 concurrent sessions) →
  `/metrics` after → acceptance record → record GPU state before/after (mclk, junction temp,
  VRAM, cumulative page faults; per-slot `page_fault_delta`).
- Per-slot gates: prompts-sha pin; shape gate prompt_tokens ∈ [30000, 34000]; prefix-cache gate
  cached_tokens == 0; token-count gate exactly 256 completion tokens (`TOKEN_COUNT_REFUSED`).
- Serialized arms: the two arms of a pair never run concurrently (one loom-serve per device).
- **Deck config is constant and untouched**: the production drop-in (`7c5804bf…`) and deck
  (`ab5de9d3…`) are verified at preflight and after every slot's program swap (model id + deck
  file sha + drop-in sha); only `program/llm.loom` is ever swapped (the sole exception is the
  FB-2 branch, which restores the production drop-in before timing and verifies it).

## 6. Falsifiers and window-level outcomes (analyzer-computed)

1. **CARD_FAULT**: any run with GPU-1 page-fault delta > 0 → window void, restore once, NO
   retry (trap 46). Baseline cumulative count 87 recorded at setup.
2. **DRIFT**: |median(decode_time_sum A, cycles 14..17)/median(A, cycles 2..5) − 1| > 0.05 →
   INCONCLUSIVE-DRIFT.
3. **UNDERPOWERED-NO-DECISION**: fewer than 16 complete measured pairs → no decision (fail
   closed; the dispatch acceptance requires the full 16); descriptive subset stats reported.
4. Refusals (prompts-sha / shape / cache / token-count) → incomplete slot; **3 cumulative failed
   slots → halt**, restore, UNDERPOWERED path.
5. **GATE failure** per the §4 FB-3 mapping → INCONCLUSIVE-GATE, abort before timing.
6. **HARD CAP**: 240 min from driver start, 15 min stop buffer; projection after each cycle; on
   breach: stop, restore, `cap_stop.json`, flag UNDERPOWERED. Expected usage ≈ 45–70 min (W8-A
   took 36.5 min for the same shape at draft0; draft2 slots are slower per step — the cap guard
   projects after each cycle).
7. NOT falsifiers: 33k cross-arm text-sha differences (§4).

## 7. Restore contract (mandatory, every exit path — normal, gate abort, refusal, cap, ERR, SIGINT/TERM)

1. Program: restore `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` from the production backup
   (`.new` + sha verify `113c95b7…` + `mv` + read-back).
2. Drop-in: re-install the saved production `10-variant.conf` byte-identical (sha `7c5804bf…`
   verified after copy — a no-op re-copy unless the FB-2 branch ran); `daemon-reload`;
   `restart loom-serve-gfx12`.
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
window, with backup + `.new` + sha sidecar + restore (§7); the drop-in is touched only by the
FB-2 branch and is restored byte-verified in the same branch. `timeout` on every
ssh/request/wait. Never `find /`. Scratch on casper: `/home/austinsr/wt/w9a-combined-proddeck/`.
Local writes confined to this directory; no git commit. Fail closed on any sha mismatch, refusal
or HTTP failure: stop, restore, report. This lane is the only one touching the casper service
this round (dispatch fact; inkling slots idle).

## 9. What this window does NOT claim

- No campaign benchmark number (T=0 paired comparison; `BENCHMARK-METHOD.md §0`).
- No kernel attribution: per `docs/45-PROFILING-STACK.md`, external profilers cannot see a Loom
  dispatch; the result is end-to-end. Launch-count facts are W8-A compile-time facts, re-cited.
- Whether the draft2 result replicates W8-A's draft0 −1.93 %: different deck, different day; the
  two windows are compared as context, never pooled.
- Acceptance-level claims beyond the measured counters of this window (the ≈0.0–0.002 figure is
  W4-A's record, re-cited as context).
- Per-fusion attribution (W8-A §9 carries over).

## 10. Artifact set and frozen shas

This directory: `PLAN.md` (this file), `bin/` (`w6a_workload.py` `6b142a96…` and
`compare_gates.py` `13a98dbb…` — byte-identical W6-A/W8-A reuse; `acceptance.py` `8dfac17b…` —
byte-identical `tools/c2/acceptance.py`; `compare_gates_d0.py` — frozen FB-2 fork;
`setup_casper.sh`, `run_window.sh` — W9-A adaptations of the W8-A driver; `analyze_w9a.py` —
the frozen decision engine), `evidence/` (pins, gate + timing records, driver log, analyzer
output, restore receipts copied back from casper), `REPORT.md`. All shas recorded in
`evidence/pins.json` at staging and re-verified by the driver preflight.

## 11. Rule provenance (quoted)

Dispatch: "PRE-REGISTER PLAN.md: arms A=113c95b7, B=combined; deck = production ab5de9d3
(draft_depth 2); equivalence gate (short-context suite as W6-A/W8-A, but note drafting may add
tokens — say what the gate compares: text_sha256 per session; if drafting makes texts differ
within-arm, report and define a fallback e.g. compare only when acceptance > 0 or use the W5-A/
W6-A deterministic regime); timing: 16 adjacent pairs, 4x33K/256, T=0 seed 7, fresh restart per
slot; decision rule as W8-A; record acceptance field each round. … Also confirm the candidate's
model id/deck config is unchanged (only program file swapped via backup + .new + mv with sha
sidecars). … Pre-registered plan; gate; 16 pairs; restore verified."