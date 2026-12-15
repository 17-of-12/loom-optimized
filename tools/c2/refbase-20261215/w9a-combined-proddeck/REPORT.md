# REPORT — Lane W9-A (implement-qwen4): combined candidate under the PRODUCTION deck (draft_depth 2) — equivalence gate + 16-pair window

Date: 2026-12-15. Window on casper R9700 GPU 1, 19:54:47Z → 20:31:23Z (36 m 36 s).
Pre-registered in `PLAN.md` (frozen 2026-12-15T19:51:21Z, before any casper mutation beyond the
read-only §0 read-back at 19:49:42Z). All receipts in this directory:
`evidence/w9a-casper-evidence/` (driver.log, window_meta.json, pins.json, equivalence_gate.json,
351 run records, restore_receipt.json), `evidence/ANALYZER-OUTPUT.txt` + `.json`,
`evidence/local_bin_shas.txt`.

## Verdict (frozen analyzer output, pasted verbatim)

    FINAL VERDICT: PASS — median(rT)=0.9906, count(rT<1)=14/16 (P(X>=12|Bin(16,1/2))=0.0384) — bar met: median<=0.995 and 14/16 favour B and ACC_OK (acc_agg B 0.0000 >= A 0.0000 - 0.02)

Under the **production deck** (`ab5de9d3…`, draft_depth 2, model `inkling-4x192k-agent`), the
combined candidate `534f6e73…` cut the 4×33K/256 T=0 decode-time sum by a median **0.94 %**
(rT median 0.9906) with **14/16 measured adjacent pairs favouring B**, cleared the
pre-registered bar (median ≤ 0.995 AND ≥ 12/16 AND no acceptance regression), and passed the
short-context equivalence gate **byte-identical at draft_depth 2** — with the drafting machinery
measurably active. Claim class: **tested** — end-to-end paired A/B on the live service, one
window, one deck (draft2), one workload.

## 1. Plan (what was asked, what was pre-registered)

Dispatch: close the lane's open risk — the combined patches (w4b gemv fusion + w6d FK1-lite +
w7b FK3-sound) rewrite sites inside `@llm_verify` (the speculative-verify path) and were only
exercised at draft_depth 0 (W8-A: PASS 16/16, median 0.9807). Production runs draft_depth 2.
Needed: (i) equivalence gate at the production deck, (ii) 16 adjacent pairs at 4×33K/256 with
the production deck, same W8-A rule plus no acceptance/throughput regression, (iii) confirmation
that only the program file is swapped (model id/deck config unchanged), (iv) restore + verify.

`PLAN.md` froze, before any slot: arms A=`113c95b7…` / B=`534f6e73…`; window deck = production
`ab5de9d3…` (drop-in `7c5804bf…` untouched for the whole window); the gate compares per-session
(`text_sha256`, `tokens`, `prompt_tokens`) via the byte-identical W6-A comparator; a frozen
FB-1/FB-2/FB-3 fallback ladder for the within-arm-instability contingency (the dispatch's
"if drafting makes texts differ within-arm" branch); the acceptance clause (`acc_agg(B) >=
acc_agg(A) − 0.02`, measured schema-1 counters via `tools/c2/acceptance.py` sha `8dfac17b…`);
PASS/REPORT_ONLY/FAIL structure; falsifiers; restore contract. The dispatch's alternative
fallback wording ("compare only when acceptance > 0") is ambiguous; §4 of the PLAN states the
chosen reading and why. Harness: `w6a_workload.py` `6b142a96…` and `compare_gates.py`
`13a98dbb…` byte-identical W6-A/W8-A reuse; `analyze_w9a.py` derived from `analyze_w8a.py` with
exactly the two pre-registered changes (acceptance clause; FB-3 gate mapping). Two analyzer bugs
(a list/dict typo, a partial-mode recheck that treated the expected P-suite instability as a
fail-closed trigger) were caught by the four-case synthetic smoke test
(`tmp/smoke_analyze_w9a.py`, ALL PASS) **before any casper slot ran** — no measurement was taken
on a broken decision engine.

Commands (essentials): read-back §0 → `bin/setup_casper.sh` on casper (all pins verified,
FB-2 draft0 drop-in regenerated to the exact W8-A byte-pin `bb3135a8…`, page-fault baseline 87)
→ `nohup timeout 15600 bash bin/run_window.sh` (driver pid 2477276) → evidence tarred back →
`python3 bin/analyze_w9a.py evidence/w9a-casper-evidence`.

## 2. Gate — GATE_PASS at draft_depth 2 (the risk this lane existed to close)

`evidence/w9a-casper-evidence/equivalence_gate.json`, decision **GATE_PASS**, all four groups
within-arm AND cross-arm identical on (`text_sha256`, `tokens`, `prompt_tokens`), cached==0,
T=0 seed 7, 256 tok, fresh restart per slot (G2b r2 same-restart), analyzer recheck of every
group from the embedded summaries: True. The FB-2 fallback ladder was **not needed** (mode
`full`).

Drafting was measurably active during the gate (per-slot `/metrics`, measured schema-1
counters):

| group | regime | acceptance per slot | tokens/step | reading |
|---|---|---|---|---|
| G1a (t=4) | 4 sessions ×2/arm | 0 / 2032 = 0.0 | 1.0 | drafter proposes, nothing accepted |
| G1b (t=1) | 1 session ×2/arm | **158 / 194 = 0.8144** | **2.6122** | drafter strongly active; accepted drafts enter the text |
| G2a (t=2) | 2 sessions ×2/arm | 0 / 1016 = 0.0 | 1.0 | drafter proposes, nothing accepted |
| G2b | same-restart repeats | 0 / 2032 | 1.0 | identical incl. no-restart repeat |

So the t=1 group tested equivalence with **81.4 % of tokens being accepted draft tokens** —
A and B produced the identical sha `d5e034372141…` on all four runs: the patched verify path
preserves content when the acceptance machinery actually feeds the stream. Cross-regime note
(forensics): G1a/G2b session-0 sha `037660081999a613…` equals the draft0-era 102-token output
recorded by W6-B (2026-12-13), i.e. at 0 % acceptance the draft2 text is the draft0-era greedy
text; G1b's text differs from that era's t=1 output (`d5e03437…` vs `03766008…`) because at 1
row the drafter now runs and accepts — measured, mechanism not investigated here.

**Scope of the equivalence claim: content-level, tested**, at t=1/t=2/t=4, ~102-tok prompts,
≤4 sessions, T=0 seed 7, draft_depth 2, on `534f6e73…` vs `113c95b7…`. **Not proved**:
logprob-level (service computes none), content equality at ≥8k depth (L2 instrument is
content-only; 33k full-text equality is NOT a gate — W5-A `EQUIV_UNSTABLE`, W6-B), and any
t=1 PREREG-grade no-regression claim (G1b descriptive below).

G1b descriptive (NOT blocking, n=2/arm): median decode_s A=2.002 B=1.989, ratio 0.9935.

## 3. Pairs — 16 adjacent pairs, 4×33K/256, T=0 seed 7, production deck

Protocol per `PLAN.md` §5: 17 cycles (cycle 1 warm-up discarded), AB/BA alternating, fresh
restart per slot (program swap: backup + `.new` + sha verify + atomic `mv` + read-back),
4×33,390-token prompts (sha `9beebe04…`), max_tokens 256, temperature 0.0, seed 7, 4 concurrent
streaming sessions, per-slot shape/cached/token-count gates, `/metrics` before+after every slot.
Full table = `evidence/ANALYZER-OUTPUT.txt`; summary rows:

| cyc | A_dsum_s | B_dsum_s | rT | rS | text_diff (forensics) | A_acc | B_acc |
|---:|---:|---:|---:|---:|---|---|---|
| 2 | 25.71 | 24.82 | 0.9655 | 1.0358 | True | 0/2032 | 0/2032 |
| 3 | 25.68 | 25.07 | 0.9761 | 1.0245 | True | 0/2032 | 0/2032 |
| 4 | 25.65 | 24.88 | 0.9701 | 1.0308 | True | 0/2032 | 0/2032 |
| 5 | 25.26 | 25.23 | 0.9988 | 1.0012 | True | 0/2032 | 0/2032 |
| 6 | 25.68 | 25.11 | 0.9779 | 1.0226 | True | 0/2032 | 0/2032 |
| 7 | 25.38 | 25.01 | 0.9855 | 1.0147 | True | 0/2032 | 0/2032 |
| 8 | 25.62 | 24.99 | 0.9754 | 1.0252 | True | 0/2032 | 0/2032 |
| 9 | 25.23 | 25.52 | **1.0118** | 0.9883 | True | 0/2032 | 0/2032 |
| 10 | 25.10 | 25.06 | 0.9985 | 1.0015 | True | 0/2032 | 0/2032 |
| 11 | 25.07 | 25.02 | 0.9981 | 1.0019 | True | 0/2032 | 0/2032 |
| 12 | 25.02 | 24.86 | 0.9937 | 1.0063 | False | 0/2032 | 0/2032 |
| 13 | 25.09 | 25.36 | **1.0110** | 0.9892 | True | 0/2032 | 0/2032 |
| 14 | 25.25 | 25.08 | 0.9931 | 1.0069 | True | 0/2032 | 0/2032 |
| 15 | 24.94 | 24.71 | 0.9907 | 1.0095 | False | 0/2032 | 0/2032 |
| 16 | 25.30 | 24.94 | 0.9858 | 1.0143 | True | 0/2032 | 0/2032 |
| 17 | 25.44 | 25.20 | 0.9904 | 1.0096 | True | 0/2032 | 0/2032 |

- **median rT = 0.9906** (−0.94 %); range 0.9655..1.0118; **14/16 < 1** (the two unfavourable
  pairs, cycles 9 and 13, are both +1.1 %; sign test context P(X≥14|Bin(16,½)) = 0.0021, the
  pre-registered bar's P(X≥12) = 0.0384).
- Falsifiers: card_fault_runs = [] (page-fault delta 0 in all 50 slots, cumulative 87 → 87);
  drift 0.0151 ≤ 0.05; 16/16 complete pairs; 0 failed slots; cap not approached (36 m 36 s of
  240 min; per-slot wall 37.3–37.6 s).
- 33k cross-arm text-sha differences: 14/16 pairs — **forensics only, pre-registered as NOT a
  falsifier** (W6-B: at ≥ one prefill epoch the service draws from per-session repertoires;
  within-arm restart flips ≥ cross-arm).
- Context, not a pooled claim (different deck/day/program-deck regime): W8-A draft0 measured
  median rT 0.9807, 16/16, A_dsum median 24.95 s. Under draft2 the same candidate shows a
  smaller gain (0.9906, 14/16) and A is ~1.3 % slower in decode than at draft0 (25.28 vs
  24.95 s median) — drafting at 0 % acceptance is overhead the fusion partially claws back.
  The two windows are never pooled; the bar is met in each regime on its own terms.

## 4. Acceptance (the field recorded each round, per the dispatch)

- **33k workload, all 34 timing slots (17 cycles × 2 arms), both arms: accepted 0, proposed
  34,544 (17×2032); measured slots only (cycles 2..17): 0 / 32,512 per arm.** `acc_agg A =
  0.0000, acc_agg B = 0.0000 → ACC_OK = True` (0.0000 ≥ 0.0000 − 0.02). Honest reading, as
  pre-registered in PLAN §3: the clause is **vacuous by measurement** here — the in-model
  drafter proposes ~32.5k tokens per arm at 4×33K and **not one is accepted**, matching W4-A's
  0.0–0.002 record (docs/50 row 147) for 4-row workloads. "No regression in acceptance" means
  "both exactly zero"; the clause would only catch a >2-point divergence, which did not occur.
- Gate slots: see §2 table — the drafter is active and regime-dependent (0 % at t=4/t=2,
  81.4 % at t=1).
- Instrument note (from `acceptance.py`, verbatim in every record): the measured
  `draft_proposed_tokens` counter disagrees with the width-derived reconstruction
  (`proposed/width=677.3 disagrees with generated-accepted=1024`); the rate is reported from
  the **measured** counters (`proposed_source=measured`), the derivation kept for audit.
- Per-slot records: `runs/<label>.acceptance.json` for all 50 slots (mandatory-field enforcement:
  a slot whose `/metrics` dump failed 3 tries fails the slot; none did).

## 5. Model id / deck config unchanged (dispatch item iii)

Only `program/llm.loom` was ever swapped (backup + `.new` + sha verify + atomic `mv` +
read-back, per slot). The production drop-in was **never modified** (the FB-2 branch never ran):
`run_slot` re-verified the drop-in sha (`7c5804bf…`) and deck sha (`ab5de9d3…`) after every
one of the 50 slots, and the model id was checked to be `inkling-4x192k-agent` at every slot
verify (both arms — the id comes from the deck, not the program). Deck file untouched throughout.

## 6. Restore (independently verified from venus, 2026-12-15T20:33Z)

Driver-side (`evidence/w9a-casper-evidence/restore_receipt.json`, gate_mode `full`):

    program_sha 113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224
    prepare_sha 3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54
    dropin_sha  7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302
    unit_active true; model_id inkling-4x192k-agent
    dropin_model_line --model=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
    prod_deck_sha ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed
    gpu_page_faults_cum 87 (unchanged)

Independent re-read from venus after the window: the same three shas above, `active`,
`inkling-4x192k-agent`, page faults 87, zero stray `*.new` files, and
`lean-kernel/scripts/casper-serve-ready.sh` → `READY: models=1 probe=READY`.

## 7. Conclusions

1. **The combined candidate is safe and beneficial under the production deck.** The patched
   `@llm_verify` path passes the byte-identical equivalence gate at draft_depth 2 (including a
   regime where 81 % of tokens are accepted drafts), and the decode-time gain survives the
   switch to drafting: median −0.94 %, 14/16 pairs, bar met. PASS.
2. The gain is smaller under draft2 than at draft0 (0.9906 vs W8-A's 0.9807 — context, not
   pooled), and drafting at 4×33K is pure overhead (0/32,512 accepted per arm). The candidate
   still clears the same pre-registered bar in the regime production actually runs.
3. The dispatch fact "acceptance ~0.0–0.002 at T=0" is **regime-scoped**: it holds at 4 rows
   (this window: exactly 0), but at 1 row the in-model drafter accepts 81 % on the same prompts
   (§2). Anything that reasons about "drafting is worthless here" from the 4-row figure should
   know the 1-row figure exists.

## 8. What could not be determined here

- Per-fusion attribution (W8-A §9 carries over: no own windows for FK1-lite/FK3-sound).
- The acceptance clause's power at non-zero acceptance (both arms measured exactly 0 at 33k;
  the clause is vacuous by measurement, not by design weakness alone).
- Content equivalence at ≥8k depth and logprob-level equivalence (instrument limits).
- Why the drafter's acceptance is 81 % at 1 row and 0 % at 4 rows (measured here, mechanism
  not investigated — out of lane scope).
- Whether −0.94 % replicates on a different day/window (single window; W7-A precedent shows
  ±1-pair replication variance, and 14/16 leaves 2 pairs of headroom over the bar).

## Friction

- **Unclear directions:** the dispatch's fallback wording for the gate ("compare only when
  acceptance > 0 or use the W5-A/W6-A deterministic regime") admits two readings; PLAN §4 states
  the chosen one (FB-1/2/3 ladder: deterministic-regime comparison as FB-2, acceptance records
  as the drafter-activity diagnostic). The ladder never fired (GATE_PASS at draft2), so the
  ambiguity was not load-bearing this window.
- **Surprising defaults:** (a) the in-model drafter's acceptance is 0.814 at 1 row vs 0.0 at 4
  rows on identical short prompts — a regime dependence nowhere in docs/50; (b) the measured
  `draft_proposed_tokens` counter does not equal width×steps on this service (2032 vs 3072 at
  t=4) — `acceptance.py`'s derivation note fires in every slot, and only the measured-counter
  path is trustworthy; (c) the same candidate's measured gain shrinks when the deck switches
  from draft0 to draft2 (0.9807→0.9906) — a dispatcher quoting W8-A's number for the production
  deck would be quoting the wrong regime.
- **Missing tooling:** `acceptance.py --selftest` cannot run on casper (it reads venus-only
  apu-window dirs); a self-contained counterfactual fixture would let the target host verify the
  tool itself, not just its sha.

## Pre-existing findings (max 5)

1. **Drafter acceptance is batch-regime dependent on the production deck**: 158/194 = 81.4 % at
   1 row vs 0/2032 at 4 rows, same ~102-token prompts, same T=0 seed 7
   (`runs/g1b_*.acceptance.json` vs `runs/g1a_*.acceptance.json`). docs/50 row 147 and W4-A's
   0.0–0.002 figure are 4-row figures; single-stream production turns behave differently. No
   ledger row covers this.
2. **The proposed-counter mismatch is now measured on the production service**: 2032 measured vs
   3072 derived at t=4 (and 194 vs 294 at t=1) — `acceptance.py` notes it in every record; any
   future lane computing acceptance as width×steps would overstate the denominator by ~50 %.
3. **W6-B's production-nondeterminism finding re-measures under draft2**: 14/16 pairs differ
   cross-arm at 33k, 2 pairs agree — consistent with the per-session repertoire behaviour
   (W6-B), now observed on the draft2 deck too. Production outputs at ≥4,097 tokens remain not
   reproducible across restarts; still no docs/50 row for the casper instance.
4. **The draft2 t=4 gate text equals the draft0-era 102-token text** (session-0 sha
   `037660081999a613…`, matching W6-B's 2026-12-13 record) while the draft2 t=1 text does not
   (`d5e03437…`) — a free cross-regime consistency check that 0-acceptance speculation is
   text-neutral at t=4 but trajectory-changing at t=1 (where it accepts).
5. **The FB-2 draft0 drop-in recipe is byte-reproducible**: regenerating it from today's live
   production drop-in yields sha `bb3135a8…`, identical to W8-A's — the W4-A recipe is stable
   across days, so fallback artifacts can be pinned by sha, as done here.