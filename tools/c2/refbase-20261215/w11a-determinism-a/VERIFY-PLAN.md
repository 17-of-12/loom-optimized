# VERIFY-PLAN.md — W11-A verification, PRE-REGISTERED 2026-12-15 (no card this lane)

Subject: `casper-deployed.w11a-det.loom`, sha256
`ff1433eae82e466405e04db4754087bdd841a72b1bc710b2b58052d7010d9a9b` (built by `mkw11a.py` on
base `534f6e73…`). Contract: `CONTRACT-RECORDS2.md`. This plan is written BEFORE any card window
runs; the decision rules below are the ones `bin/fingerprint_gate.py` computes. Changing a rule
after seeing data invalidates the window and must be recorded as such.

## 0. Status of the artifact today

- Compile parity: WHOLE monolith, all 136 exported roots, gfx1201, base vs patched —
  122 clean on both, 14 fail identically on both (pre-existing SUBRANGE/009, failing on the
  deployed base too), **0 patch-induced failures** (`build/sweep.log`, `bin/parity.py`).
- Construction equivalence of (c): ported verbatim from W8-B (same anchors, same count-asserts,
  same construction argument — see `w8b-det-fix-impl/EQUIV.md` §"Fix (c) — value-preserving").
- (a)+(b') is NEW this lane: no runtime execution exists for it. Neither L1 nor L2 is proved.
  Claim vocabulary: **tested at compile level only** (gfx1201, loom-compile 0.3.0).

## 1. Prerequisite receipts (must exist before the gate runs — no gate without them)

| # | receipt | how |
|---|---|---|
| R1 | host zero-fills origins rows at creation | host code site + one row dump showing `records[2] == 0` on a fresh row |
| R2 | cov-write log ↔ rotation log one-to-one | ≥1 session at 33k: every rotation has exactly one `cov := S` write with S == that step's start, and no `cov` write on a non-rotating step |
| R3 | record dump across one rotation | host-side log of `records[0..4]` for one row across a rotation, showing the program's view (slots, fork, cov) matches host intent |

R1–R3 need a host-side instrument (loom-serve debug log); the service API exposes neither the
origins buffer nor the row bookkeeping. **Until R1–R3 exist, the gate below cannot distinguish
"fix works" from "host never wrote the marker"** — on the unmodified host the patched program
runs the legacy path bit-for-bit (census: 0 stores to `records[2]` anywhere), so a PASS there
would be meaningless.

## 2. The primary gate — fingerprint gate (determinism of the patched program)

**Prompt set (pinned before the window):** the W8-A primary set —
`prompts_sha 9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c`,
4 sessions, 33,390 prompt tokens — **with a session salt prefix** (fixed per-session string
recorded with its sha256 before the window). Rationale: (i) the salted set is byte-distinct from
every prompt the production pool has ever cached; (ii) fresh restarts flush the prefix cache —
precedent: W8-A ran this same prompt set across 50 summary files with fresh restarts per slot and
`cached_tokens_all_zero: true` on **all 50** (`w8a-combined/evidence/w8a-casper-evidence/runs/`);
(iii) the salt keeps the shape gate satisfiable (prompt length stays in [30000, 34000]).

**Protocol:** N ≥ 16 rounds. Per round: fresh service restart → 4 sessions (prompt-indexed,
prompts pairwise distinct), T=0, seed 7, 256 tokens each. Per session record: `text_sha256 =
sha256(content + "\x00" + reason)`, token count, `cached_tokens`, `prompt_tokens`.

**Round validity (all must hold, else the round is invalid and reported as such):**
every session returns exactly 256 tokens; `cached_tokens_all_zero == true`;
`prompt_tokens ∈ [30000, 34000]`.

**Fingerprint:** `FP_r = (text_sha256_0, text_sha256_1, text_sha256_2, text_sha256_3)` — ordered
(prompt k is session k; prompts are distinct, so session identity is well-defined).

**Decision rule (computed by `bin/fingerprint_gate.py`, exit 0/1/2):**

| verdict | condition |
|---|---|
| **PASS — fix demonstrated** | N ≥ 16 valid rounds AND exactly **1** distinct fingerprint across all valid rounds |
| **FAIL — defect persists** | ≥ 2 distinct fingerprints among valid rounds (any round differing) |
| **INCONCLUSIVE** | < 16 valid rounds, or any session token count ≠ 256, or any warm round |

**Sensitivity (why 16 rounds discriminate):** W6-B measured the defect at 33k: two fresh restarts
of the same program agree on all four sessions in only **10 of 210 pairs (4.8 %)**; 47 pairs share
zero sessions (`w6b-determinism/REPORT.md`). Under the defect, taking the measured pairwise
all-session agreement as the per-round model, P(all N identical) ≤ 0.048^(N−1) ≈ **1.4e−20** at
N=16; even under a conservative uniform draw from a 4-variant repertoire, 0.25^15 ≈ **9.3e−10**.
Under the fix, agreement is structural: the marker makes reader selection a function of the
packets and the host records alone, and the dense list removes the only atomic-order dependence
in the fallback path.

**A-vs-A interpretation (23-EQUIVALENCE-METRICS rule):** every round is a run of the SAME
program, so every round pair is simultaneously an A-vs-A control pair; there is no cached/prompt
confound (cold, fresh restart, pinned prompts, per-round `cached==0` gate). A divergence is
therefore **evidence of the defect**, not an "uninterpretable" verdict.

**Positive control (required, once):** run the gate against the **unmodified** host (which does
not maintain the contract). Expected: FAIL (defect present — the patched program is the legacy
program there). A PASS in the control means the gate is not measuring what it claims (warm cache,
or the host already maintains the contract): abort and investigate before trusting any later PASS.

**Honesty note:** the gate measures run-to-run determinism of the patched program **under a
contract-maintaining host**. It does not compare patched vs original text at ≥1 epoch: the
original's outputs were stale reads — difference there is the point of the fix, not a defect.

**Empirical grounding (measured 2026-12-15 on the W8-A data, before any card window):** the
scorer was run on the 34 W8-A rounds that share the primary prompt set (`9beebe042a47…`, BASE
program `534f6e73…`, fresh restart per round, all cold — `evidence/w8a-primary-fingerprint-
analysis.txt`). Result: **17 distinct fingerprints** (verdict FAIL, as expected for the base
program); **per-session distinct texts = {4, 3, 3, 4}** — the "fixed repertoire of 3–4 texts"
signature, measured; **pairwise full-fingerprint agreement 33/561 = 5.9 %** (per-session
24.4–40.1 %), consistent with W6-B's 4.8 %. Sensitivity recomputed on the measured rate:
P(all 16 rounds identical | defect) ≤ 0.059^15 ≈ **3.7e−19**. The decision rules above are
unchanged; this is sensitivity data only.

## 3. Secondary checks

| # | check | rule |
|---|---|---|
| S1 | **no-regression A/B at ≤1 epoch** (context < 1024, no rotation possible): original vs patched, ≥3 fresh-restart rounds each | outputs **bit-identical** (marker never fires, gate identical to legacy). Any difference = patch regression → FAIL |
| S2 | **depth scan** (W7-D §4): depths 4,090 / 4,096 / 4,097 / 4,100 and 8,183 / 15,990 / 33,390, ≥3 rounds each | table of variant counts per depth; localises where the repertoire stops being a singleton. Descriptive — no pass/fail |
| S3 | **L2 content-level** at 32k (w8c battery, A2A6 amendment rules) | KL/content gates on the fixed prompt set; reasoning text is NOT reproducible at ≥8k on this service by measurement — content-level metrics only |
| S4 | **compile parity re-run** after any further program edit | `bin/parity.py` exit 0 required before any redeploy |

## 4. Cost estimate (from `tools/c2/apu-test-tiers-20261206/NOTES.md` + W8-A wall time)

One gate round ≈ W8-A's 37.4 s wall for 4 sessions at 33k + restart overhead ≈ ~1 min.
16 rounds + control ≈ 20–30 min. S2 ≈ 7 depths × 3 rounds, cheap below 16k ≈ ~15 min.
S1 ≈ 6 rounds at <1k ≈ ~5 min. Whole card window ≈ **1–1.5 h**, serialized (one loom-serve per
device), on the Inkling card window only.

## 5. What this plan does NOT certify

- the host-side implementation of CONTRACT-RECORDS2.md (a loom-serve change; R1–R3 are its
  receipts);
- equivalence of patched vs original at ≥1 epoch under a maintaining host (expected difference);
- the paged-KV path (`records[4]`, W7-D diagnostic (d));
- the two out-of-scope workgroup-local atomics (moe scatter).