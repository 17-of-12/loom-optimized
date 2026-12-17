# PLAN — Lane W26-A: EXP-2 arm D — fresh-overrun multi-row logit capture

Pre-registered 2026-12-17T03:5xZ (before any card action). Lane: W26-A (implement-qwen4).
Card: casper GPU 1 only (`loom-serve-gfx12`, :8402). No git commit (lane dir untracked).

## 1. Question

W25-A Window 2 (`../w25a-exp2-window/REPORT.md`) ran EXP-2 72/72 rows, all bit-identical across
4 fresh restarts — but **no arm captured the known-nondeterministic cell**: fresh multi-session
*overrun* submissions under full row occupancy (4 concurrent fresh sessions × depth > 4096/4).
W22-A measured TEXT nondeterminism at rows4/nsess4 fresh D=1025 (t_pre=4100); W25-A A4 measured
it at D=1028 (t_pre=4112, aligned, 3 distinct families / 6 rounds, pairwise 20%). Arm B's clean
result covers a *different epoch factorisation* (explicit 1024 prefill + 1-token continuation).
W25-B: `packet(4096, 4100, 4) = (ordinal 93, records 4096)` — the raw sums are pre-padding sums;
the epoch record is always a catalog capacity, and overrun continuation is the mechanism locus.

**Arm D captures that cell's geometry through /v1/sequences on pkg-kl-B + deck B** and asks:
are the logit rows bit-identical across fresh restarts, or does numeric nondeterminism live in
the fresh-overrun decomposition?

## 2. Arms

| arm | package | deck | ids | geometry | reps |
|---|---|---|---|---|---|
| D | pkg-kl-B (llm `9e5c760f`, storage `5ca4b9c6`, + 4 shared) | B `ff03baf4` (rows4/16384/p4096) | `ids4-1025.json` `a17e6ee2…` (4 salted texts × 1025 ids, per_session) | `w22b-kl-multi.py fresh`: 4 concurrent sessions (thread barrier), each position 0, 1025 ids in ONE submission; 4×1025 = 4100 > 4096 epoch budget | 4 fresh-restart reps (unit restart per rep, deck B drop-in held) |
| D2 | same | same | `ids4-1028.json` (BUILT THIS LANE, sha recorded in receipt; t_pre = 4112 = aligned overrun, W25-A A4's text-nondet geometry) | same, depth 1028 | 4 |

**Rows semantics (what comes back):** `w22b-kl-multi.py` streams one SSE chunk per engine
cohort; each chunk carries exactly ONE row (800256 B = 200058 softcapped f32 + 6 pad sentinel),
keyed by `next_position` (the consumed count — W20-D's keying convention). It is NOT 1025
positions per session: W25-A observed 1 row per chunk on every clean cell (arm B r1: one 0→1024
chunk = 1 row; arm A: 512/512/1 = 3 rows). Arm D will return 1 row/session if the engine sends
each 1025-id submission as one cohort, or 2 (1024+1) if it splits — **the chunk structure per
rep is recorded, never gated** (arrival skew can split an epoch; a split is a measurement).

**T (text-fingerprint re-confirm) — SKIPPED, named reason.** (a) It would run on the production
program `534f6e73`, not pkg-kl-B, so it cannot tie directly to arm D's rows; (b) the text-nondet
cells are already committed records for this exact geometry (W22-A at 1025, W25-A A4 at 1028,
same day); (c) W25-A's fingerprint driver hardcodes its own scan pins (`pin-1028` dir,
pmin/pmax) and per-text protocol receipts — re-running it for 1025 is not cheap. The committed
records are cited instead (see §4 R5).

## 3. Predictions (pre-registered from committed records; the logit answer is the measurement)

- **P1 (geometry, G rule — W24-B/W25-A):** both arms overrun the 4096 epoch budget under full
  row occupancy ⇒ a continuation epoch exists (D: 4100; D2: 4112). Predicted: the engine accepts
  the submissions (W22-A's chat runs did at this geometry) and the per-session chunk structure
  shows the continuation (however the packer factorises it — unequal spans per W24-B M1 are
  possible and would be recorded).
- **P2 (text):** nondeterministic — W22-A (1025, chat), W25-A A4 (1028, 3/6 families). Cited,
  not re-measured (T skipped).
- **P3 (logits, UNKNOWN — this window):** two readings, both informative:
  - **R-ident:** every cell (session k, chunk position key) bit-identical across the 4 reps ⇒
    text fanout is NOT driven by logit-vector differences at captured chunk positions ⇒ the
    nondet locus is the decode/sampling path or un-captured state (intra-chunk state not
    exported by the kl tap). Scope: captured cells only.
  - **R-differ:** ≥1 cell differs ⇒ numeric nondeterminism located; report first differing
    position, max|Δv|/max|Δx|, ULP histogram, margins, rule-4 soundness.

## 4. Verdict rules (pre-registered)

Scoring chain (venus, pinned tools unless noted): pull kl tree → `w23b-dedupe.py` (lane copy,
LABEL_RE extended `^(d2|[abcd])-r` — recorded deviation) → per (rep, session)
`w23b-meta-convert.py` (pinned) → per session `w22b-rowdiff.py d-r1-sK d-r2-sK d-r3-sK d-r4-sK`
(pinned; numpy 2.3.5) → new `w26a-pairing.py` (per-cell sha verdict).

- **R1** per cell (session k, depth key): the 4 rep row-shas identical ⇒ bit-identical cell;
  any cell with >1 distinct sha ⇒ variation (text identity is NOT variation: the 4 sessions are
  4 salted texts, compared only within the same session k — W25-A's pairing lesson).
- **R2** for differing cells: first differing position (stream order), max|Δv| capped, max|Δx|
  raw (saturation-excluded), ULP ≤1/>1 split, argmax changes, capped+raw margins,
  rule-4 sound check (IMPOSSIBLE ⇒ instrument failure ⇒ stop, investigate before scoring).
- **R3** margins at differing positions: whether the difference exceeds the top1−top2 bound
  (sound form: argmax flip ⟹ d > m/2).
- **R4 (cross-arm, venus-side, same pinned package+deck, both fresh-restart):** if arm D yields
  a row keyed 1024 (and/or 1025), compare its shas against W25-A arm B's `b-r*-r1` row@1024 /
  `b-r*-r2` row@1025 (same salted texts, prefix-identical ids). Equal ⇒ the fresh-overrun
  decomposition is logit-equivalent to the explicit 1024+cont factorisation (tension #2 of
  W25-A resolved toward "clean"); different + R1-ident ⇒ the fresh-overrun factorisation itself
  is the numeric locus; different + R1-differ ⇒ report both facts separately.
- **R5** tie the verdict to the committed text records (W22-A 1025, W25-A A4 1028) by citation;
  claim class `tested`, scope = captured cells only, artifact hashes throughout.

## 5. Machinery and recorded deviations

- **Driver:** lane copy `bin/window_w26a.sh` of the W24-C FIXED driver source `ee134407…`
  (PIN_MULTI placeholder; stage-check substitutes). Changes vs `ee134407` (full diff pasted in
  `records/w26a-driver.diff`): `PHASES="preflight install arm-d arm-d2 restore"`; arm-a/b/c
  functions removed; `arm-d()`/`arm-d2()` added (deck B drop-in via `start_arm`,
  `MODEL_FOR_ARM=$MODEL_B`, probe once, 4 reps × restart+poll+`multi_capture`);
  `PIN_IDS4_1028` literal + `verify_stage` entry added. Everything else byte-identical
  (fail-closed pins, disk gate, D8-clean stop_arm before restore, staged-path restore-verify).
- **ids4-1028.json:** lane copy `bin/w26a-build-ids4-1028.py` of pinned `w23b-build-ids.py`
  `e0dff77e…` with ONE change (ids4 depths `(1024, 1025)` → `(1024, 1025, 1028)`); run under
  `tmp/w15a/tok-venv` (tokenizers 0.21.0); gates G-id-1/G-id-2 must PASS; **equivalence gate:**
  every regenerated shipped file (ids1-*, ids4-1024/1025) must match its pin byte-for-byte —
  a mismatch stops the lane before staging. ids4-1028 sha recorded in the receipt.
- **Staging:** RUN-SHEET-AUDIT §4 fixed commands (one `scp -r`, pin check from inside `stage/`).
- **Chain:** `bin/w26a-chain.sh` (casper), per-phase timeouts D4-sized: preflight 600, install
  1800, arm-d 6600, arm-d2 6600, restore 1800. Worst arm phase = 4×(restart+poll 840) +
  4×600 capture ≪ 6600 (W25-A measured ~12 s/rep on this package).
- **Venus gate before staging:** `--stage-check` on the mirror (check_phases + all pins incl.
  ids4-1028) + two tamper tests (phase-name drift; wrong ids4-1028 pin) — both must FAIL-CLOSED.
- **D8 lesson honoured:** each arm phase ends in `stop_arm` (unit inactive + drop-in purged)
  before `restore`; restore's `systemctl start` is never a no-op on an active unit.

## 6. Stop reasons (W23-B §4 / RUN-SHEET-AUDIT §5, verbatim class list)

pin mismatch anywhere; probe refusal; capture refusal (incl. the engine refusing >prefill or
>share submissions — a named stop, not a workaround); 0-row capture; registration timeout; a
second loom-serve on the device. Abort path: `--stop-after restore` or RUN-SHEET-AUDIT §5's
manual block. Between `install` and `restore` production is DOWN — that is the serialized card
window (~5 min expected).

## 7. Acceptance

Arm D + D2 captured (or a named stop reason with receipts); per-position logit comparison
across the 4 reps with a verdict under R1–R5; restore verified (`w20d-restore-verify`
`b8a4e2a2` rc=0, VERIFY_FAILS=0) + independent venus read-back (9/9 pins, unit active, ddir
exactly `10-variant.conf 20-stop-timeout.conf`, no stray `.new`, /v1/models ready); records
under this dir before any document cites a number; no git commit.