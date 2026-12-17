# DETERMINISM-BOUNDARY — what end-to-end determinism covers on the Inkling text service

Date: 2026-12-17 (UTC). Lane W29-A (implement-qwen4). **No card, no service touched** — this
document compiles committed records only; every number below is bound to the record named beside
it. Verdict source: W28-A master-architect review
(`tools/c2/refbase-20261215/w28a-architect/REPORT.md`, verdicts A/C/D).

## The scope sentence (required on any end-to-end determinism claim)

> End-to-end determinism holds given a fixed epoch plan (row table + cursor + caps); concurrent
> admission order under epoch-budget overrun is outside the proven boundary and is a
> host-scheduler property, not a kernel property.

— W28-A REPORT verdict A. Practical form for claim authors: an end-to-end reproducibility claim
(fingerprint sets, A-vs-A token identity, cross-restart logit comparison) must state that admission
order was fixed — one session, ordered (staggered) submission, or Σ active-row tokens ≤
`prefill_capacity` — or else carry the sentence above.

## 1. The mechanism chain

Row table → packer → overrun → truncated span → divergent continuation numerics → T=0 text
fanout. Each link is cited; nothing here is new measurement.

1. **Row table (which session sits in which row)** is set by host admission: accept-time serial +
   `arrival_time` (`inkling:reference/hrx-system/loom/src/loom/serve/service/text/telemetry.c:42`),
   FIFO append (`.../pending_queue.c:93`), the admission cursor (`.../admission.c:8-16`), lowest-idle-row
   binding (`.../session.c:26-52`, `.../request_admission.c:361,381`), pack call
   (`.../service.c:1236-1244`), cursor write-back (`.../service.c:479-481`).
   — W27-A REPORT §1.1 (`tools/c2/refbase-20261215/w27a-packing-order/REPORT.md`).
2. **The packer is a pure function** of (ready table, cursor, three caps): it visits rows in the
   cyclic rotation starting at `cursor`, claims every admitted row's `minimum_count` first, then
   pours the leftover `token_capacity` into the rows in visit order (each capped at
   `min(ready, chunk_size)`); the span where the budget runs out is truncated, and `next_row`
   rotates the shorting into the next epoch (`packing.c:50-57`, pinned source sha256
   `75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b`).
   — W27-A REPORT §1.2 (probe output `w27a-packing-order/records/packprobe-all-cursors.txt`);
   W28-C REPORT §1 (`w28c-fair-share/REPORT.md`).
3. **The boundary is the epoch budget**: an epoch truncates iff Σ active-row tokens >
   `prefill_capacity` (= `token_capacity` = `chunk_size` on the deployed path). The boundary moves
   1:1 with `prefill_capacity`: 4×1025 (Σ 4100) truncates at 4096 (k=4 plans) and is k=1 at 8192;
   4×2049 (Σ 8196) truncates at both. — W27-A REPORT §3.3; W27-B REPORT arms C1/C2
   (`w27b-ordered-submit/REPORT.md`, verdict `w27b-ordered-submit/records/w27b-verdict-20261217.json`
   sha256 `0325da707e2f2a2bcd2389e0335b5e23ce2bdfc795284af105256d8c00bac079`).
4. **The truncated span's continuation epoch has different numerics** than a full-span epoch: the
   first differing captured position is the continuation-epoch output row; within a factorisation
   class rows are bit-identical across fresh restarts (3/3, 2/2, 4/4). — W26-A REPORT
   (`w26a-armd/REPORT.md`, pairing record `w26a-armd/records/w26a-pairing.json` sha256
   `638eb9f5b5b9358a169847658056ea283d658a6bf0a3378566754a1c298ad027` — corrected 2026-12-17,
   W29-C D1; see §4).
5. **Which session is truncated is chosen by admission order.** The deployed binary assigns rows
   strict FIFO by accept order (`acc_i → row_i` in 18/18 rounds, both decks, concurrent and
   stagger) and the **last-accepted** session is truncated in 18/18 rounds (span evidence: row 3
   gets 1021 + a 4-token continuation, `scheduled=4096 prefill_tokens=4096`). Under concurrency the
   accept order is the client's arrival race, so the deviating fingerprint rotates; with ordered
   submission the truncation is pinned to the last arrival. — W28-B REPORT §2-§3
   (`w28b-admit-logz/REPORT.md`; admit map `w28b-admit-logz/records/w5/w28b-admit-map.md` sha256
   `a291997d316686931fbe3b86bb2bf5acbcca021ea98259cea672d23718bcfe29` — re-read and corrected
   2026-12-17 by W31-B, see §4; the superseded value read
   `0901726d8e54e71092cded75014feef80b8691094709cebd4f4a1d5744569a48`; verdict
   `w28b-admit-logz/records/w5/w28b-verdict.json` sha256
   `d5af06ae410e0a91c8e32ca9a81eedee420268dc143bbf4e61ce6aa2a4a580b1`).
6. **The overtake budget is not the lever in production.** The live deck
   `w18b-det-ablation-stage/decks/deckA-draft0-7581042b.json` sha256
   `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e` sets
   `"admission_overtakes": 0` (line 21; the deployed file on casper is
   `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` — W31-B corrected the name
   on 2026-12-17, see §4). The effective budgets, read from
   the `admit` records in the committed captures (`w28b-admit-logz/records/w5/scan{A,C,B1,B2}/logz/*.stream`,
   recounted 2026-12-17): **0** in 40/40 live-deck records (arms A/C) and **4** — the default
   `rows` — in 32/32 key-absent-variant records (arms B1/B2; variant deck sha256
   `a54b7afb3ac1639b04bbc6c66747ae5c4cdf20a2b2677951156e1e1401b5c825`). So budget 4 **was in
   force** on the variant arms and head-skip still never fired: the queue never held two entries
   (admission latency 0.16–0.91 ms, `prepare_ns` in the captures). Behaviour is identical on both
   decks — FIFO 18/18, last-accepted truncated 18/18 — so the key's presence is behaviorally
   irrelevant under this workload class; **arrival order is what pins determinism**. Note the
   `prepared` records' same-named fields (`session`, `overtake_budget`, `queue_ns`) are
   placeholders: they read 0 on every arm **including the budget-4 ones**, while the `admit`
   records of the same requests carry `session` 1–4 and the real budget (W28-B §2 flagged the
   prepared fields as "unwired placeholders … or indistinguishable from outside"; the captures
   settle it). — W28-B REPORT §1-§4, as corrected by its own committed captures. This
   **refutes** W27-A's §1.1/§3.2/§3.4 deck premise
   (its "p4096 control deck" was a different deck, `context_capacity` 16384, not a live-deck copy);
   correction block filed in `w27a-packing-order/REPORT.md`.

## 2. What IS deterministic (claim class `tested`, scope = the cited windows)

| statement | evidence (record) |
|---|---|
| Given a fixed epoch plan — **including fresh restarts** — generations are bit-identical; logit-level: 72/72 rows captured, 80/80 position comparisons, max\|Δv\| = max\|Δx\| = 0.0, every compared column (200,058 × 80) at 0 ULP, 0 argmax changes, min capped margin 5.68 (non-vacuous) | W25-A window 2 EXP-2, `w25a-exp2-window/records/w23b-exp2-verdict-20261217.json` sha256 `61e1a4de9a27be6c11d5b93f63a37821f2160d80ad1bb0d3b6d5af6105582d50`. **Coverage caveat (same record): no arm captured the known-nondeterministic overrun cell itself** |
| Within a factorisation class, rows are bit-identical across fresh restarts (3/3, 2/2, 4/4); the first differing position is the continuation-epoch output row | W26-A arms D/D2, `w26a-armd/records/w26a-pairing.json` (sha above); rowdiff rule-4 OK 31 / WARN 0 / IMPOSSIBLE 0 |
| Ordered submission (stagger 250 ms / 1 s) pins the truncated session to the **last arrival** and reproduces the control's own truncated-round numerics bit-identically: 1 fingerprint 6/6 per arm; truncated sha `626ab98305e1d77a40b89229a71e816e4a88b372bf774a492fac76cdc71ad1ca` = the control's truncated family in every round; the other three sessions = the control's full-span families | W27-B arms B1/B2, `w27b-ordered-submit/records/w27b-family-map.json`, verdict record sha above |
| Same on the production deck and on the key-absent deck: stagger arms 1 fingerprint 6/6 on both, truncated session s3, truncated family `626ab983…` 8/8 variant+live stagger rounds | W28-B arms C/B2, `w28b-admit-logz/records/w5/` (scan tables + verdict record sha above) |
| No-overrun geometries are deterministic (k=1): 4×1024 exact-fit, 4×1023, 2×2047 rows2, rows1@1025, and every cell with Σ active-row tokens ≤ `prefill_capacity` | W25-A window 1 arms A1/A2/A3a/A3b (`w25a-alignment/records/`); W22-A rows1 (`w22a-exact-bisect/records/w22a-fp-table-rows1.json`); k rule: W27-A REPORT §2 + W28-C §4a (36/37, one exception, below) |
| The k-multiplicity rule: k=1 if Σ active-row tokens ≤ `token_capacity`, else k = number of **active** rows; one measured exception — `chunk_size` == prompt length pins every grant and collapses k to 1 under overrun (4×1025 chunk1024: rule says 4, measured 1); 36/37 cells | W28-C record `w28c-fair-share/records/w28c-fairsim-20261217T063248Z.json` sha256 `139d4a597355ddffc0ea7b281fcf641a09249ef6fa1eb43c4fbe1af6a3ce15d5` (`rule_check`, 36/37); W27-A `w27a-packing-order/records/k-table.json` sha256 `bb92e693b38b2445f73421af9baaa58a0bb16dc959bc34304dbb4ab36fbfa4d6` (23 cells; 21/21 shared cells agree with W28-C) |

## 3. What is NOT deterministic (claim class `tested`, scope = the cited windows)

**Concurrent multi-session prefill whose token sum exceeds `prefill_capacity`.** The host
admission/accept order selects which span is truncated; the rotation is the arrival race, measured:

| window | cell | distinct fingerprints | record |
|---|---|---|---|
| W22-A | rows4 4×1025, 6 rounds | 4 (all four rotations seen; exactly one deviating session per round) | `w22a-exact-bisect/records/w22a-fp-table-rows4.json` sha256 `ad10a7f141515d459d5485e3f2c2a67c7780836c6245d213d909840abc5d0d8a` |
| W25-A A4 | rows4 4×1028, 6 rounds | 3, pairwise 3/15 = 20 % | `w25a-alignment/records/` (window 1 table) |
| W26-A D/D2 | 4×1025 / 4×1028, 4 fresh reps each | 4 of 12 cells differ; deviants = the sessions whose factorisation changed | `w26a-armd/records/w26a-pairing.json` |
| W27-B arm A | rows4 4×1025 concurrent, 6 rounds | 3 | `w27b-ordered-submit/records/` |
| W28-B arms A/B1 | live + key-absent deck, concurrent | 3 distinct fps over 6 rounds, repertoire [3,2,1] (arm A); truncated sessions rotate (arm A: s1,s0,s3,s0,s0,s3; arm B1: s3,s3,s3,s0) | `w28b-admit-logz/records/w5/` |

The repertoires are **not stable across windows** (W22-A saw 4, W27-B saw 3 in the same cell) — any
claim of the form "exactly k fingerprints" needs per-window re-derivation (W27-B pre-existing
finding 3). Claim class for the FIFO/last-accepted rule: `tested` at 18/18 with span-level server
evidence, **not** proved against the binary's source — the deployed binary's provenance is murky
(W27-C REPORT §6, `w27c-abi-audit/REPORT.md`).

## 4. Corrections and refutations this boundary subsumes (originals untouched; dated blocks filed)

| claim | status | correction |
|---|---|---|
| W27-A §1.1/§3.2/§3.4: "the deployed p4096 control deck does not set `admission_overtakes` ⇒ default `rows` ⇒ head-skip rotation queue[1],[2],[3],[0]" | **refuted** (W28-B §1-§4) | live deck sets 0; W27-A's measured deck was a different deck (ctx 16384); deployed binary is strict FIFO + accept-order race; head-skip never observed. Dated correction block in `w27a-packing-order/REPORT.md`; `lean-kernel:docs/50-OPEN-ITEMS.md` row 377 |
| W27-A ranked fix "(a) set `admission_overtakes: 0`" | **already in production, and not the lever** (W28-B §3-§4) | arrival order does; the key is behaviorally irrelevant under this workload class |
| W26-B: k = row_count for every geometry | **corrected** (W27-A; refined by W28-C) | k=1 if Σ fits else active rows; 36/37 with the chunk==prompt exception. Dated erratum (W27-A) + W28-C supplement in `w26b-rowscale-overrun/REPORT.md` |
| W25-C §6/§7: control_state [1680,1700) readable "via the same hal.buffer readback" | **refuted as written** (W27-C §3/§5) | no observer exists; control_state is host memory, not a device hal.buffer; span/epoch telemetry dead in the deployed build — **that last clause superseded 2026-12-17** (W29-A `3c71693`): the deployed build *does* emit span/epoch — §1 item 6 and §7 below; the superseded marker lives in the correction block there. Dated correction block in `w25c-abi-v1-surface/REPORT.md` |
| W22-A: "per-row epoch budget 1024 = 4096/4" | **corrected** (W26-C) | the 4096 budget is shared, not divided; packing fills span 0 first. Correction record `w22a-exact-bisect/records/w22a-exact-verdict-20261217.CORRECTION-20261217.json` |
| W27-A §2.2: "non-uniform draw over the 4 admissible plans" | **not supported** once both lanes pooling 4×1025 are combined (χ²=3.60, p=0.308) | W27-A REPORT §2.2 |
| **This document** §1 item 5 and §8 (`w28b-admit-logz/records/w5/w28b-admit-map.md` quoted as `0901726d8e54…`, its correlator `.json` as sha256_16 `b0ed3ef33b0943f0`) and §1 item 6 (the live deck named `deploy-inkling-4x192k-agent.json` paired with `7581042bd1cf…`) | **corrected in place** (W31-B, 2026-12-17, found by `tools/c2/refbase-20261215/w31b-docpins/check_doc_pins.py`) | the `.md` had been regenerated the same day by `f764639` (the W29-C D2 code fix): its sha256 is `a291997d316686931fbe3b86bb2bf5acbcca021ea98259cea672d23718bcfe29` and the `.json`'s is `558ce2b3f02a1916ae740736197c6d4ecd081329b425cc7ffa56ec547d213738` (`SHA256SUMS` lines 14837 and 14836) — the same `.md`/`.json` pairing confusion as D3 above. `7581042bd1cf…` is the sha256 of `w18b-det-ablation-stage/decks/deckA-draft0-7581042b.json` and of `w18a-deck-deploy/evidence/prod-deck.draft0.json` (SHA256SUMS 12940, 12935); `inkling:deploy/deploy-inkling-4x192k-agent.json` is a **different** deck (`56b20a1a755aff4abd47c8df4ab5f54121b32d7f6f9bd7bd69dc7b5aaa4ee697`), so §1 item 6 now names the committed path the way §8 row 181 already did |
| **This document** §1 item 4 and §8: `w26a-armd/records/w26a-pairing.json` quoted as sha256 `6baf8d54e5aff8750bf2265195783c8a710cae638b3264dc675723153a38e3d1` | **corrected in place** (W29-C D1/D4, applied by lane W30-A 2026-12-17) | the file's actual sha256 — also the git blob and the `SHA256SUMS` entry — is `638eb9f5b5b9358a169847658056ea283d658a6bf0a3378566754a1c298ad027`; the quoted `6baf8d54…` string existed nowhere in the tree (W29-C §3 D1, `w29c-verify/REPORT.md`; investigation `81af7e4a-aac6-4cbe-97e8-37f3828af115`). All 14 other §8 rows verify exactly (W29-C C20) |

## 5. Mitigations, ranked (status per record)

1. **Client-side ordered submission** (stagger 250 ms or 1 s) — `tested`, works on both the live
   deck and the key-absent deck: 1 fingerprint, truncation pinned to the last arrival, numerics
   bit-identical to the control's truncated family. Caveats: the server batches admissions into one
   prefill epoch even across a ≥3 s spread (W27-B B2 receipts — the order *within* the batch window
   is what matters); the truncated session is still truncated (this pins *which* session, it does
   not remove the truncation); the event-gated variant (W27-B B3) produced a different stable
   factorisation whose mechanism is not instrumented (`not_attempted`).
2. **`prefill_capacity` 4096→8192** — moves the boundary (4×1025 becomes k=1), but re-baselines
   numerics and memory and changes `chunk_size`; **not adopted for production** (W28-A verdict C).
   Registration accepts it (`tested`, W27-B C1) — receipt exists, adoption does not.
3. **`admission_overtakes: 0`** — already in the production deck (line 21 of `7581042b…`); the
   key-absent variant ran with budget **4** in force (`admit` records, 32/32) and behaved
   identically, so the key's presence is behaviorally irrelevant under this workload class —
   measured, not a two-reading null result. Keep it; do not credit it.
4. **Host fair-share packing patch (W28-C variant A)** — the real packer-level fix: k=1 in 37/37
   simulated cells (deployed: k>1 in 20), epoch count unchanged in 37/37 cells and all 600 sweep
   tables, first-epoch v1 packet unchanged. Verified against the pinned **reference** source only —
   reference-vs-deployed caveat and the full handoff live in
   `tools/c2/refbase-20261215/w29-maintainer-spec/SPEC.md`.
5. **Not fixes / forbidden:** deploying the W25-C ABI patch (readback refuted, W27-C; named
   non-goal, W28-A C); a local SDK rebuild (binary not rebuildable; the host checkout is a stale
   Nov-22 snapshot — W28-A A); M2 reference-rule adoption (W28-A C).

## 6. Do not conflate: the APU boundary is a different mechanism

`lean-kernel:docs/23-EQUIVALENCE-METRICS.md` "Measured floor (2)" records an end-to-end
determinism boundary on **strix-play / gfx1151** at context ≥ 8,192: per-run non-deterministic
cross-span combination in the split-span attention kernel — a mechanism *inside the program*. The
boundary in this document is **host admission ordering on the casper text path** — outside the
program. Different hosts, different mechanisms; neither is evidence for the other.

## 7. What could not be determined (open, with scope)

- Which ADMIT fields are wired. The `admit` records carry real `session` (1–4), `overtake_budget`
  (0 live / 4 variant), `prepare_ns`, `queue_ns`; but `queue_rank` reads 0 in **all 72** admit
  records of all four arms — unwired, or genuinely rank 0 at depth 1; indistinguishable from
  outside (`unsupported`), and no route exposes a pending-queue depth. The `prepared` records'
  `session`, `overtake_budget` and `queue_ns` are placeholders (they contradict the `admit` records
  of the same requests; verified against the committed captures 2026-12-17). Telemetry cleanup is
  maintainer item 1 in the SPEC.
- Queue depth itself: "depth > 1 never occurred" on the budget-4 arms is an inference from
  `prepare_ns` (0.16–0.91 ms), not a reading — no route publishes the pending-queue depth.
- W22-A's 4×1026 cell: rounds 2-3 each deviated in **two** sessions; the single-epoch model
  predicts one (W27-A §2.3, open discrepancy with a stated hypothesis).
- Whether s2 can ever draw last under concurrency in a short window (W27-B's 6 restarts never did;
  W22-A did) — restart-to-restart repertoire variance.
- Deployed-binary provenance: strings + record vocabulary match the casper 0.3.1 checkout, but no
  build-id/commit link exists (W27-C §6).
- EXP-2 never captured the overrun cell at logit level (coverage caveat, §2 row 1).

## 8. Artifact pins (sha256, read back 2026-12-17 from the committed tree)

| artifact | sha256 |
|---|---|
| reference `packing.c` (Nov-22 snapshot; == W25-C pin; == W28-C `work/packing_ref.c`) | `75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b` |
| live production deck `deploy-inkling-4x192k-agent.json` (byte-copy `w18b-det-ablation-stage/decks/deckA-draft0-7581042b.json`) | `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e` |
| W28-B key-absent variant deck (`w28b-admit-logz/work/stage/w28b-noovertake-deck.json`) | `a54b7afb3ac1639b04bbc6c66747ae5c4cdf20a2b2677951156e1e1401b5c825` |
| W27-B 8192 deck (`w27b-ordered-submit/work/w27b-prefill8192-deck.json`) | `46d72f310cb7c52cd68711ea39b163972fd3dfe141a522d4e780f3c7138affbc` |
| W28-C fair-share patch A (`w28c-fair-share/patch/packing.c.patch`) | `a38d5456a5903a7554f8247b71234b1a0488161c6420863f43b7f984023f2958` |
| W28-C patched packer (`w28c-fair-share/work/packing_proposed.c`) | `2664f17756d6b91c0f182491ac013158e21860039c3eda3533978d4d492fc9da` |
| W28-C simulation record (`w28c-fair-share/records/w28c-fairsim-20261217T063248Z.json`) | `139d4a597355ddffc0ea7b281fcf641a09249ef6fa1eb43c4fbe1af6a3ce15d5` |
| W28-B verdict (`w28b-admit-logz/records/w5/w28b-verdict.json`) | `d5af06ae410e0a91c8e32ca9a81eedee420268dc143bbf4e61ce6aa2a4a580b1` |
| W28-B admit map (`w28b-admit-logz/records/w5/w28b-admit-map.md`; correlator map `.json` sha256_16 `558ce2b3f02a1916` — both re-read 2026-12-17 by W31-B, see §4; W30-A's row paired the `.md` with `0901726d…` and the `.json` with `b0ed3ef3…`) | `a291997d316686931fbe3b86bb2bf5acbcca021ea98259cea672d23718bcfe29` |
| W27-B verdict (`w27b-ordered-submit/records/w27b-verdict-20261217.json`) | `0325da707e2f2a2bcd2389e0335b5e23ce2bdfc795284af105256d8c00bac079` |
| W25-A EXP-2 verdict (`w25a-exp2-window/records/w23b-exp2-verdict-20261217.json`) | `61e1a4de9a27be6c11d5b93f63a37821f2160d80ad1bb0d3b6d5af6105582d50` |
| W22-A fp table rows4 (`w22a-exact-bisect/records/w22a-fp-table-rows4.json`) | `ad10a7f141515d459d5485e3f2c2a67c7780836c6245d213d909840abc5d0d8a` |
| W26-A pairing (`w26a-armd/records/w26a-pairing.json`) | `638eb9f5b5b9358a169847658056ea283d658a6bf0a3378566754a1c298ad027` |
| W27-A k-table (`w27a-packing-order/records/k-table.json`) | `bb92e693b38b2445f73421af9baaa58a0bb16dc959bc34304dbb4ab36fbfa4d6` |
| control truncated-family text fingerprint (not a file; the sha sessions share when truncated) | `626ab98305e1d77a40b89229a71e816e4a88b372bf774a492fac76cdc71ad1ca` |

## 9. Maintainer handoff

`tools/c2/refbase-20261215/w29-maintainer-spec/SPEC.md` — ADMIT field confirmation + placeholder-
field fixes (span/epoch telemetry is already live on the deployed build — §1 and §6 of this doc),
canonical `next_row`, FIFO row assignment, batch-submit option, patcher PINS fix,
`--print-effective-config`, and the fair-share patch A handoff with its verification protocol and
non-goals (no local SDK rebuild; no `prefill_capacity` 8192 production adoption; do not deploy the
W25-C ABI patch).