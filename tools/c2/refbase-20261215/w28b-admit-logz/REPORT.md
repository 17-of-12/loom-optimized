# W28-B — /logz ADMIT mapping + admission_overtakes variants on the production deck

Date: 2026-12-17. Host: casper GPU 1 (`loom-serve-gfx12`, inkling-4x192k-agent, :8402).
Windows: scoring `w28b-20261217T060700Z` (18 rounds, all captures per-arm); fingerprints also in
`w28b-20261217T055300Z` (captures lost to a path collision — Amendment A3). Plan pre-registered in
`PLAN.md` with amendments A1-A3. Production restored and verified after every window
(`VERIFY_FAILS=0`, drop-in `7c5804bf71b4…`, needle `391`, `records/w5/driver.log`).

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

From `records/w5/w28b-admit-map.md` (correlator `bin/w28b-correlate.py`, map sha256_16
`b0ed3ef33b0943f0`):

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