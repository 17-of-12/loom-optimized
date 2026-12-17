# W28-B — /logz ADMIT mapping + admission_overtakes variants on the production deck

Date: 2026-12-17. Host: casper GPU 1 (`loom-serve-gfx12`, inkling-4x192k-agent, :8402).
Windows: scoring `w28b-20261217T060700Z` (18 rounds, all captures per-arm); fingerprints also in
`w28b-20261217T055300Z` (captures lost to a path collision — Amendment A3). Plan pre-registered in
`PLAN.md` with amendments A1-A3. Production restored and verified after every window
(`VERIFY_FAILS=0`, drop-in `7c5804bf71b4…`, needle `391`, `records/w5/driver.log`).

## Correction, 2026-12-17 (lane W30-A, post W29-C) — the effective budgets are in the `admit` records, not the `prepared` placeholders

Original text is untouched; this block supersedes the readings named below. Source: W29-C
independent verification (`../w29c-verify/REPORT.md` §3, discrepancy **D2**, filed as investigation
`f6428f67-19b9-46dc-94d6-a00382d08b6b`; and **D3**, cosmetic), recounted directly from the
committed captures `records/w5/scan{A,C,B1,B2}/logz/*.stream` by W30-A on 2026-12-17 (same numbers
as W29-A commit `3c71693` and `lean-kernel:docs/50-OPEN-ITEMS.md` rows 393/394).

1. **§1 — "Server ground truth on the live deck: `overtake_budget: 0` in 72/72 prepared records"
   is a reading of a placeholder field.** In all 72 `prepared` records (all four arms) the tuple
   `(session, overtake_budget, queue_ns, queue_rank)` reads `(0, 0, 0, 0)`, contradicting the
   `admit` records of the same requests. The live-deck number is right only because `admit`
   agrees: `admit.overtake_budget` is **0 in 40/40 live-deck records** (scanA 24 + scanC 16) and
   **4 — the default `rows` — in 32/32 key-absent-variant records** (scanB1 16 + scanB2 16).
   The fields that carry information in a `prepared` record are `request`, `row`, `time_ns`,
   `appended_tokens`, `prepare_ns` (row 394).
2. **§2 — "unwired placeholders in this build or the budget is genuinely 0; indistinguishable from
   outside" is settled by this report's own captures** for three of the four fields: `admit` carries
   the real `session` (1–4 per round), the real `overtake_budget` (0 live / 4 variant) and a
   populated `queue_ns` (nonzero in 72/72). `queue_rank` reads 0 in **all 72** `admit` records of
   all four arms — still indistinguishable (`unsupported`; row 393). The correlator
   `bin/w28b-correlate.py` parses `prepared`, `request_begin`, `stream`, `snapshot`,
   `text_activity`, `span`, `epoch` but **never `admit`** (D2) — the fix is a parse addition; no
   published behavioural number moves, because `admit.overtakes` reads **0 in 72/72** and the
   FIFO conclusion (`acc_i → row_i` 18/18) is unaffected.
3. **§2 — D3 (cosmetic): the map sha256_16 `b0ed3ef33b0943f0` is the hash of
   `w28b-admit-map.json`**, not of the `.md` this sentence cites; the `.md` is
   `0901726d8e54e71092cded75014feef80b8691094709cebd4f4a1d5744569a48`. Both re-verified by
   re-running the correlator (W29-C R7: rerun outputs byte-identical to both committed files).
4. **§2 — the `span`/`epoch` parenthetical is confirmed, with counts:** the deployed build emits
   the telemetry on the model-scoped ring — arm A alone holds **6,150 `span` + 1,542 `epoch`**
   records; the whole scoring window holds 18,450 `span` + 4,626 `epoch` (counted 2026-12-17;
   row 391; W29-A `3c71693`). W27-C's negative capture was the wrong ring/capture mode, not a
   dead channel.
5. **§3 — "`overtake_budget: 0` 8/8" reads the placeholder; the variant arms ran with budget 4 in
   force**, and the stated caveat ("key absent ⇒ effective budget 0" vs "budget 4 but head-skip
   never fires") is **answered by these captures**: budget 4 was in force (32/32 `admit` records)
   and head-skip never fired (`admit.overtakes` 0 in 72/72). The reason is measured, not supposed:
   `admit.prepare_ns` spans **155,010–967,654 ns** over all 72 records, so the queue never held
   two entries (row 393). The behavioural conclusion of §3 stands unchanged — under this workload
   class the key's presence is behaviorally irrelevant — but it is now a **measurement**
   (`tested`), not a two-reading null result.
6. **§4 — "Status of the budget-4-on-deployed-binary claim: unsupported" is refined:** budget 4
   *was* on the deployed binary's variant arms (measured, 32/32 `admit` records), confirming
   W27-A's source reading (default `rows`, `configuration.c:291`); the predicted *rotation*
   consequence never fired because the queue never held two entries. The deploy-fix ranking
   conclusion is unchanged: arrival order, not the budget, pins determinism.

Note: the same "72/72 prepared records" sentence was copied into the W29-A correction block in
`../w27a-packing-order/REPORT.md`; there too the live-deck number is correct (admit agrees at 0)
but its source is the `admit` records, not the `prepared` placeholders.

## Correction, 2026-12-17 (W29-C D2 code fix, post W30-A) — the correlator now parses `admit`; map regenerated

Original text untouched again; this block supersedes the map-hash citation in §2 (updated
in place, noted below) and completes the D2 fix the block above named. The correlator
`bin/w28b-correlate.py` now parses the `admit` event alongside `prepared` (W29-C D2, filed as
investigation `f6428f67-19b9-46dc-94d6-a00382d08b6b`):

1. **Correlator change (additive, schema-compatible).** Each round entry of the map JSON gains
   `n_admit` and `admit_records` (per record: `request`, `session`, `row`, `queue_rank`,
   `overtake_budget`, `overtakes`, `prepare_ns`, `queue_ns`, `time_ns`, sorted by `time_ns`);
   each arm gains `overtake_budget_values_admit`, `admit_overtakes_observed` and
   `n_admit_records`. The `.md` gains one admit-budget line per arm and a `budgets(admit)`
   column per round. All pre-existing fields and numbers are untouched.
2. **Map regenerated from the committed captures** (`records/w5/scan{A,C,B1,B2}/logz/*.stream`,
   re-run of the correlator; the pre-fix rerun was byte-identical per W29-C R7, so the only
   deltas are the new fields/columns). Post-fix hashes: sha256_16 `558ce2b3f02a1916`
   (`w28b-admit-map.json`) / `a291997d31668693` (`.md`); pre-fix pair `b0ed3ef33b0943f0`
   (`.json`) / `0901726d8e54e71092cd` (`.md`). §2's hash citation was updated in place to the
   post-fix pair (the one factual pointer this block edits in the original text).
3. **What the regenerated map shows (measured, 72/72 admits):** `prepared` budgets `['0']` in
   all four arms (72/72 records); `admit` budgets `['0']` in arms A and C (n=40 live-deck
   admits) and `['4']` in arms B1 and B2 (n=32 key-absent-variant admits); `admit.overtakes`
   `['0']` in all four arms (72/72); `admit.session` 1–4 per round vs `prepared.session` 0
   everywhere; `admit.queue_ns` populated in 72/72 vs `prepared.queue_ns` 0 in 72/72;
   `admit.queue_rank` 0 in 72/72 (still indistinguishable, row 393).
4. **§2's "indistinguishable from outside" bullet** is thereby superseded for the three fields
   the captures settle (`session`, `overtake_budget`, `queue_ns`) — the map now carries the
   `admit` values directly next to the `prepared` placeholders; only `queue_rank` remains
   indistinguishable (0 on both sides in 72/72).
5. **§3's "`overtake_budget: 0` 8/8" bullet** read the placeholder: in the regenerated map all
   8 variant rounds show admit budget `4` with `overtakes` 0 — exactly the answer the W30-A
   block gave from the raw captures, now machine-visible in the artifact. No published
   behavioural number moves (FIFO `acc_i→row_i` 18/18, span-evidence 18/18, fps unchanged).
6. The pre-capture flat map of window T055300Z (`records/w28b-admit-map.{json,md}`) is left
   as committed: its rounds are `MISSING_CAPTURE` (captures lost to the A3 path collision, §6
   incident 3), so the `admit` parse adds nothing there.

## 1. The two deck facts, reconciled (task Q2)

| deck | file | `admission_overtakes` | evidence |
|---|---|---|---|
| live production | `deploy-inkling-4x192k-agent.json`, sha `7581042b…` | **sets 0** (definition, line 21) | pinned byte-copies (w18b `deckA-draft0-7581042b.json`, w27b stage) + preflight in both windows |
| W27-B 8192 deck | byte-copy of live deck | **sets 0** | w27b staging copy |
| W27-A "p4096 control deck" | context_capacity **16384** (w27a REPORT line 302) — a *different* deck, not a live-deck copy | does **not** set the key | W27-A REPORT §budget default |
| W28-B variant (new) | live deck minus that one key, sha `a54b7afb3ac1639b…` | key absent | `work/stage/w28b-noovertake-deck.json`, diff = exactly one key |

Both earlier facts are true **of their own decks**. The live deck and W27-B's deck set 0; the
p4096 control deck (different geometry) doesn't. W28-B adds the direct test: key-absent on the
live-deck geometry behaves identically to setting 0 (§3).

Server ground truth on the live deck: **`overtake_budget: 0` in 72/72 prepared records** (18
rounds × 4 sessions, SSE `/logz/stream` captures, `records/w5/scan*/logz/*.stream`).

## 2. ADMIT mapping on this build (task Q1)

From `records/w5/w28b-admit-map.md` (correlator `bin/w28b-correlate.py`; post-W29-C-D2-fix map
sha256_16 `558ce2b3f02a1916` (`.json`) / `a291997d31668693` (`.md`) — pre-fix pair
`b0ed3ef33b0943f0` (`.json`) / `0901726d8e54e71092cd` (`.md`); see the 2026-12-17 correction
block):

- `prepared.request` = accept order; **row assignment is strict FIFO**: `acc_i → row_i` in
  **18/18 rounds**, both decks, concurrent and stagger. No rotation ever observed.
- **Truncation shape constant**: row 3 (last accepted) gets first prefill span **1021 tokens** +
  continuation span **4** (`r0:1025, r1:1025, r2:1025, r3:1021, r3:4`), epoch
  `scheduled=4096 prefill_tokens=4096`, in **18/18 rounds**.
- **The literal `queue_rank`, `session`, `overtakes`, `overtake_budget` fields of `prepared`
  records read 0 in every record of every arm** — including the key-absent deck. Either they are
  unwired placeholders in this build or the budget is genuinely 0; indistinguishable from outside.
  (Same divergence direction as the `span`/`epoch` records, which this build emits although the
  0.3.1 checkout has no call sites — W27-C's source citations do not transfer to the binary.)
- Prediction rule **"last-accepted session is truncated"**: server-side **18/18** (span evidence +
  accept order). Client-side: stagger rounds with unambiguous clock pairing (C r1/r3/r4; B2 all 4)
  give fp-deviator = s3 = acc3 = row-3 occupant; concurrent rounds have ambiguous clock links
  (sends within ~5 ms) and the fp-deviator rotates with the arrival race.

## 3. Deck-variant result: removing the key changes nothing observable

Arms B1/B2 ran the variant deck (ExecStart swap to `…w28b-noovertake.json`, registered, fresh
restart per round; `arm-b-installed.json`). 8 variant rounds across two windows:

| arm | deck | mode | fps | truncated sessions (per round) |
|---|---|---|---|---|
| A | live | concurrent | 3/6 rounds: [3,2,1] | s1,s0,s3,s0,s0,s3 |
| C | live | stagger | **1, 6/6 = 100%** | s3 ×4 |
| B1 | noovertake | concurrent | 2/4 rounds: [3,1] | s3,s3,s3,s0 |
| B2 | noovertake | stagger | **1, 6/6 = 100%** | s3 ×4 |

(Window 4 repeats: A 4 fps [3,1,1,1], C 1 fp, B1 3 fps, B2 1 fp — same structure.)

- Stagger ⇒ deterministic on both decks; truncated session = last arrival (s3), truncated text
  family `626ab98305e1…` (W27-B's control-truncated family) in 8/8 variant+live stagger rounds.
- Concurrent ⇒ nondeterministic on both decks; truncation rotates across all four sessions.
- **No head-skip signature on the variant deck**: `acc_i→row_i` 8/8, `overtake_budget: 0` 8/8.

**Caveat (scope of the null result):** admission latency is sub-ms (`prepare_ns` 0.16–0.91 ms), so
a queue depth > 1 may never have occurred even in "concurrent" rounds. The experiment therefore
cannot distinguish *"key absent ⇒ effective budget 0"* from *"budget 4 but head-skip never fires
at depth 1"*. What is settled: **under this workload class the key's presence is
behaviorally irrelevant on the deployed binary.**

## 4. W27-A reconciliation

W27-A's "key absent ⇒ budget = rows = 4 ⇒ rotation queue[1],[2],[3],[0]" rests on source
(`configuration.c:291`, 0.3.1 tree) + an offline packprobe; its live observations (W22-A's 4
truncation variants, W26-A, W27-B's rotating sessions) are **equally explained by the arrival
race under strict FIFO** — which W28-B now measures directly (FIFO 18/18, last-accepted truncated
18/18). Status of the budget-4-on-deployed-binary claim: **unsupported** (not observed in 8
variant rounds; the actual p4096 control deck file and a forced depth>1 queue were not tested
this window). The deploy-fix W27-A ranked "(a) set `admission_overtakes: 0`" is already in
production and, per §3, is not what pins determinism — **arrival order does**: stagger 250 ms
makes 4×1025 deterministic (1 fp, 100%) on both decks.

## 5. Claim vocabulary

See `records/w5/w28b-verdict.json` (statuses: tested / unsupported, with scope + artifact
hashes). Nothing here is `proved_symbolic`; the FIFO/last-accepted rule is `tested` at 18/18
with span-level server evidence, not proved against the binary's source (which we don't have —
W25-C §2/§9).

## 6. Instrument incidents (all fixed, all documented in PLAN.md amendments)

1. One-shot `GET /logz` is snapshot-then-hold; the 128-record ring evicts `prepared` before
   post-round capture (13 s retention vs ~16 s rounds). Fix: SSE `/logz/stream` pre-started
   capture (A1).
2. A killed window's driver *child* survived the ssh-wrapper kill; two windows ran concurrently
   and contaminated each other. Production restored manually mid-incident (drop-in `7c5804bf…`
   verified). Fix: `setsid` + explicit PID tracking (A2).
3. Captures written to one flat dir with arm-shared basenames — later arms overwrote earlier
   arms'. Survivors (A5/A6, B2×4) identified by byte-count + stream-identity match. Fix:
   per-arm dirs; full re-run as the scoring window (A3).

## 7. Files

- `PLAN.md` (pre-registration + A1-A3), `bin/w28b-driver.sh`, `bin/w28b-correlate.py`,
  `bin/w28b-build-deck-noovertake.py`, `work/stage/` (pinned kit + variant deck + drop-in)
- `records/` — window T055300Z (fingerprints; flat `logz/` with the A3 collision documented)
- `records/w5/` — scoring window: `driver.log`, `scan{A,C,B1,B2}/` (round JSONs + per-arm
  `logz/` captures), `*-fptable.txt`, `w28b-admit-map.{json,md}`, `w28b-verdict.json`,
  `arm-b-installed.json`, `restore-verify` block in driver.log
- Casper-side receipts retained: `/home/austinsr/w28b-20261217T05{40,45,48,53}00Z`,
  `…T060700Z`

Note: the refbase lane trees are not registered in `gate/` (no `w2*` keys in
`gate/{claims,measurements,receipts}.json`), consistent with W27-A/B/C practice — the lane
REPORT + records are the artifacts.