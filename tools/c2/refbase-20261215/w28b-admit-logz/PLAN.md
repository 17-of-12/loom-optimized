# PLAN — Lane W28-B (implement-qwen4): /logz ADMIT mapping + admission_overtakes variants on the production deck — PRE-REGISTERED

Pre-registered 2026-12-17T05:36Z on venus, **before any round ran on a card** in this window.
The only measurements preceding this file are read-only staging probes (no restart, no deploy,
no generation), recorded as such in §1. Card lane: casper GPU 1 (`loom-serve-gfx12`, :8402) —
the only lane touching casper this round. GPU 0 / qwen35 / casper-gpu-api untouched.

## 0. Question

W27-A (no card) derived the request→row mechanism: telemetry serial → pending FIFO →
`admission.c` overtake cursor → lowest-idle-row → pack_spans, and predicted the packer's
truncation target from the row table. It also claimed the server publishes the answer in the
`/logz` model stream (`prepared` records: session, row, queue_rank, overtake_budget). W27-B
(no ADMIT capture) measured: concurrent 4×1025 rotates the truncated session; stagger 250 ms
or 1 s pins it to the **last-arriving** session (bit-identical to the control's truncated
family `626ab98305e1…`). W27-C established the transport: `GET /logz` with header
`X-Loom-Model: inkling-4x192k-agent` = model stream (no header = server scope, counters only);
its capture already shows one `prepared` record with `"overtake_budget":0`.

Two open questions this window closes:

- **Q1 (mapping):** does the ADMIT record (session→row→queue_rank) predict which session's
  output is the truncated family, per round, on the live production deck?
- **Q2 (deck-fact reconciliation):** W27-A says "the p4096 control deck doesn't set
  `admission_overtakes` ⇒ budget 4 (default rows)"; the task brief and W27-B's PLAN say the
  live deck sets 0. Read both decks, and settle the effective budget from the server itself
  (`overtake_budget` in ADMIT), then test the variant.

## 1. Staging facts (measured 2026-12-17T05:31-05:33Z, read-only ssh probes; receipts pasted in §7)

| fact | value | how |
|---|---|---|
| production pins | all 9 == production: `534f6e73 3a111c8a ebe653e0 a390abcf 5133094f 00c66e64 / 7581042b 7c5804bf 4aa49897` | sha256sum on casper |
| ExecStart deck path | `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` (single `--model=`) | `systemctl cat` |
| **live deck field** | sha `7581042b…` == pin; line 21: `"admission_overtakes": 0` — **the live deck DOES set 0 explicitly** | grep on casper; byte-identical local pinned copies exist (w18a `prod-deck.draft0.json`, w18b `deckA-draft0-7581042b.json`, both sha `7581042b…`, both set 0) |
| W27-B 8192 deck | `deploy-inkling-4x192k-agent.w27b-prefill8192.json` present in arm-docs (unreferenced since W27-B restore); byte-copy of live deck with only `prefill_capacity 4096→8192`; **retains `"admission_overtakes": 0`** | venus copy `w27b-ordered-submit/work/w27b-prefill8192-deck.json` |
| `ff03baf4` deck | **not found** in any w27a/w27b record (grep); the "p4096 control deck" in W27-B = the live deck 7581042b itself | grep |
| logz transport | `GET /logz` blocks/streams (killed by --max-time 12 after ~14.8 s); ring capacity 128 with `gap` events ⇒ old records are dropped ⇒ **live SSE capture required**, post-hoc one-shot insufficient | live probe |
| event vocabulary | `stream`, `stream_begin`, `snapshot`, `text_activity` (has `epoch_spans`, `epoch_tokens`, `prefill_rows`, `decode_rows`), `text_work`, `text_memory`, `text_backing`, `parameter_activity`, `shared_pool_memory`, `request_begin`, `prepared` (the ADMIT record: session, row, queue_rank, overtake_budget, appended_tokens, queue_ns, prepare_ns, …), `counters`, `cursor` | W27-C evidence + live probe |
| clock basis | client `time.monotonic_ns()` == `/proc/uptime` exactly (5052105.33); server `time_ns` same order/base (event 5052094631423651 ns observed while client read 5052113599927002 ns) ⇒ **server time_ns and client CLOCK_MONOTONIC ns are directly comparable** (calibration receipt per round below) | live probe |
| `/v1/sessions` | live read works with the model header; per-row entries with `position`, `resident_tokens`, per-session counters; `incarnation`+`identity` reset per restart. Auxiliary only — not identifying per client session | live probe |
| round cost anchor | ≈18-20 s/round (restart + registration poll + 4×1025×256) | W22-A/W27-B driver logs |
| cut texts | 1025 prompts = W22-A pin `f76e7bf6…`; re-verified exact on this instance before the arms (`/tokenize` == 1010 and `usage.prompt_tokens` == 1025, 4/4, accept-only-==) | W27-B staging + this window re-verifies |

**Deck-fact reconciliation, pre-registered conclusion pending window:** W27-A's "p4096 deck
doesn't set it" claim is **wrong about the deck file** — the live deck sets 0 explicitly
(read back above, and the field was in every pinned byte-copy since W18-A). W27-A's
*mechanism* reading (default = rows; head-skip rotation when budget > 0) is untested for the
0.3.1 service and is what arm B tests by deleting the key. The live ADMIT `overtake_budget`
field is ground truth per round and must read 0 on arms A/C. W27-B's measurement (stagger ⇒
last-arrival truncated, bit-identical) independently corroborates FIFO/budget-0 on the live
deck: with W27-A's budget-4 rotation, the stagger arms would have truncated the FIRST arrival.

## 2. Arms (budget ~15 min card time)

All arms: fresh restart per round → registration poll → 4×1025-exact prompts (pin `f76e7bf6…`),
temperature 0, seed 7, max_new 256, nsess 4, `cached_tokens==0` receipt, shape gate ==1025,
token-count gate ==256; refused rounds do not count. **Every round runs under a live SSE
capture of the model stream** started after the registration poll and killed ≤3 s after the
workload exits (`records/logz/<label>.sse` + clock receipts before/after).

| arm | deck | submission | N | tool | purpose / prediction |
|---|---|---|---|---|---|
| A | live 7581042b as-is | concurrent (4 threads) | 6 | w28b_conc.py | W22-A/W27-B control + ADMIT capture. Expect `overtake_budget:0`; row == queue_rank per prepared (FIFO); truncated session == the queue_rank-3 (last-admitted) session in every *unambiguously linked* round; truncated session varies across rounds (race over "last"); truncated sha ∈ this-window per-session truncated families |
| C | live 7581042b as-is | stagger 250 ms | 4 | w28b_stag.py | link-machinery validation + fixed order: queue_rank == row == send order (s0→row0 … s3→row3); **s3 truncated every round**; sha == control truncated family if it recurs |
| B1 | key-omitted deck (admission_overtakes deleted; default) | concurrent | 4 | w28b_conc.py | budget test: expect `overtake_budget:4` (default rows). Row pattern per W27-A's admission.c reading: rank0→row3, rank1→row0, rank2→row1, rank3→row2 (head skipped). Truncated session == queue_rank-**0** (first admission) session when linked |
| B2 | key-omitted deck | stagger 250 ms | 4 | w28b_stag.py | sharp discriminator: under the rotation reading **s0 (first arrival) truncated every round**; under a "default is still FIFO" reading s3 again. Either outcome is informative; no forcing |

Run order: A → C → B1 → B2 (swap-free arms first; B last behind the trap-guarded drop-in
swap, W27-B arm-C pattern). Arm B deck install: new file
`/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.w28b-noovertake.json` (byte-copy
of live deck with exactly `,\n  "admission_overtakes": 0` deleted; JSON-diff must show exactly
that key removed; sha pinned at staging) + drop-in = prod `10-variant.conf` with only the
`--model=` path changed. Registration refusal ⇒ recorded result + restore (not a window
failure). Needle sanity (`17 x 23` → `391`) on the variant deck before its rounds.

**Deviation from the task text, stated:** the task's arm B asks for "explicit 0 (if the live
deck doesn't already set 0) vs omitted, N=4 each". The live deck DOES set 0 (§1), so the
explicit-0 condition is already covered by arms A (N=6) and C (N=4) on the live deck; only the
omitted variant needs new rounds (B1+B2, N=4 each). No duplicate-deck rounds are run.

Guards (elapsed from T0 at block start): B2 skipped if > 640 s; arm B skipped entirely if
> 560 s; A and C mandatory. `WITH_ARM_B=0` env skips B.

## 3. Correlation method (client session ↔ server request)

Primary: **clock pairing**. Client tools record `t_send_mono_ns` (CLOCK_MONOTONIC ns, same
basis as the server's `time_ns`, §1) per session; the SSE capture records server `request_begin`
/`prepared` `time_ns`. Per round the correlator pairs the 4 sorted client sends with the 4
sorted server accepts; a link is **unambiguous** iff the min pairwise gap on both sides ≥ 5 ms
and the implied offset (server−client) is consistent (spread ≤ 5 ms) across the 4 pairs;
otherwise the round's link is marked `ambiguous` and excluded from prediction scoring (still
reported). Calibration receipt: offset per round + capture-window sanity (first stream event
within [before, after+1 s]).

Truncated-session identification: per round, per-session text sha vs the arm's per-session
modal sha (W22-A §4 semantics); the deviating session is the truncated one (control cells
show exactly one deviator per round). Family agreement with W27-B shas (`626ab983 626ab…`
truncated-s3, `ad60636f 16c21b81 b72e9333 212782b9` full-span) recorded when seen, but the
within-window modal map is the primary identifier (W22-A pre-existing finding: repertoires
vary across windows).

Epoch/span events: `text_activity.epoch_spans`/`epoch_tokens` deltas across the round are
extracted per round (the task's "span/epoch events"); `snapshot.phase` transitions recorded.

## 4. Decision rules (pre-registered)

- **A premise check:** A must show ≥2 distinct round fingerprints (W27-B: 3/6). If A is
  `none-observed`, premise fails on this instance → record, run C, skip B's fingerprint
  scoring (deterministic anyway), flag the report.
- **Q1 verdict `ADMIT_PREDICTS_TRUNCATION`:** ⇔ in arm C, s3 truncated in 4/4 rounds AND the
  linked truncated session == max-queue_rank session in 4/4; AND in arm A, truncated == max-rank
  in ≥ 90% of unambiguously linked rounds (with ≥3 unambiguous rounds required; if A yields
  <3 unambiguous rounds, the verdict rests on C + the A pattern reported qualitatively).
- **Q1 verdict `ADMIT_REFUTES`:** ⇔ linked truncated session ≠ max-rank in the majority of
  unambiguous A rounds, or C shows the truncated session ≠ max-rank in ≥2/4.
- **Q2 verdict:** effective budget read from ADMIT: arms A/C must show `overtake_budget:0`
  (else the deck read is wrong — stop and report). B1/B2 show the effective budget of the
  key-omitted deck. Row-pattern verdict: FIFO (row==rank for all) vs rotation (rank0→row3,
  rank1..3→row0..2) per W27-A §1.1. **Dwell rotation:** report whether the row↔rank mapping
  pattern is stable across rounds within an arm (fresh restart per round ⇒ cursor resets;
  any rotation would be within-round and visible in the 4 prepared records of one round).
- **B2 discriminator:** truncated == s0 in ≥3/4 ⇒ rotation reading SUPPORTED (W27-A
  mechanism, default=budget-rows). Truncated == s3 in ≥3/4 ⇒ "default behaves as FIFO/0 on
  0.3.1" or the key omission didn't take effect (check `overtake_budget` to separate:
  budget 4 + s3 truncated ⇒ admission semantics differ from W27-A's reading; budget 0 ⇒
  the deck default is 0 in 0.3.1, W27-A's configuration.c:291 reading doesn't match the
  deployed build). Mixed ⇒ report per-round, no forcing.
- Fingerprint classes per W22-A §4 (`nondeterministic-observed` / `none-observed`), N=6 power
  per W27-B §4.

## 5. Tools (staged to casper `stage/` with PINS, sha-verified at preflight)

| tool | pin | role |
|---|---|---|
| `w28b_conc.py` | staged (fork of w6a_workload.py `6b142a96…` + per-session `t_send_mono_ns`/`t_send_wall_ns` receipts; all gates kept; selftest) | arms A, B1 |
| `w28b_stag.py` | staged (fork of w27b_stagger.py `a99c0527…` + `t_start_mono_ns` summary + per-session `t_send_mono_ns`/`t_first_event_mono_ns`; all gates kept; selftest) | arms C, B2 |
| `registration_poll.py` | `06a41442…` (W27-B pin) | registration poll |
| `w20d-restore-verify.sh` | `b8a4e2a2…` (W27-B pin) | end verify |
| `w22a_fp_table.py` | `e82ad37c…` (W22-A pin) | per-arm fp tables |
| `scan/pin-1025/prompts.json` | `f76e7bf6…` (W22-A pin) | cut texts |
| `w28b-noovertake-deck.json` + `w28b-noovertake-dropin.conf` | staged (built fail-closed from live deck bytes; JSON-diff-verified) | arm B |
| `bin/w28b-driver.sh` | sha recorded at staging | driver (runs on casper) |
| `bin/w28b-correlate.py` | venus-side, not staged | joins SSE captures + round JSONs → per-round mapping tables + verdict JSON |

## 6. Restore / verify obligations

Arms A/C: verify-only. Arm B: drop-in swapped, trap-guarded restore on every exit path
(W27-B arm-C pattern); live deck `7581042b…` NEVER written; program files never written
(pin re-check at the swap). The variant deck file remains in arm-docs unreferenced (W27-B
precedent for its 8192 deck). End state: 9 pins + live deck + both drop-ins + ddir contents
exactly `10-variant.conf 20-stop-timeout.conf` + no stray `.new` + unit active + exactly one
loom-serve == ExecMainPID + `/v1/models` ready + needle `391` via `w20d-restore-verify.sh`
(`b8a4e2a2…`) + **independent venus read-back over a separate ssh** (`records/venus-readback.txt`)
+ live deck back to `7581042b…` referenced by ExecStart.

## 7. Staging receipts (read-only, before this file)

```
7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e  /home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
21:  "admission_overtakes": 0
534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb  program/llm.loom
3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54  program/prepare.loom
ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633  program/control.loom
a390abcfc00a5cd0a2969751194f79bf064f8174d1ed045e985006a2cfd8832b  program/service.loom
5133094f7abd220a5daab1f4a352942af1086791ba7e51dea578b151e1fd173f  program/storage.loom
00c66e6404d2d52c8c2129be9322c1033777cf9a868d72c7dbc2e5afb0768607  model.json
7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302  10-variant.conf
4aa498974491523557b84c12c82dd6ab6eacd6c771c2b08eb204ca8386d1514e  20-stop-timeout.conf
ExecStart=... --model=/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json
client_mono_ns 5052105328315653 == /proc/uptime 5052105.33 (s)
live one-shot logz (header): stream scope=model identity 5049952021783909:1, gap 0..15075,
  parameter_activity time_ns 5052094631423651 while client read 5052113599927002 (same base)
  one-shot blocked to --max-time (client before/after 5052113599927002/5052113614695218)
/v1/sessions: {"incarnation":1,...,"time_ns":5052113620227189,"data":[{"id":1,...,"position":78,...}]}
```

## 8. Stop reasons (fail closed)

pin mismatch (nine files / staged tools / cut file / arm-B deck+dropin) at preflight or end;
`overtake_budget != 0` on arms A/C (deck-fact contradiction — stop B, restore, report);
registration failure after any restore restart; a second loom-serve on the device; cut
exactness failure at 1025 (abort to restore); mid-window program/package mutation; SSE capture
missing `prepared` records in ≥2 rounds of one arm (instrument failure — name it, stop that
arm); global cap breach (guards skip B2/B; restore first).

## 9. Records (this lane, `w28b-admit-logz/records/`)

`preflight.json`, `cutverify-1025.json/.log`, per-round JSONs (`scanA/`, `scanC/`, `scanB1/`,
`scanB2/` as `x4_1025_<r>.json`), `logz/<label>.sse` + clock receipts, `w28b-fp-table-<arm>.*`,
`w28b-admit-map.{json,md}` (per-round correlation), `w28b-verdict-<ts>.json`, driver log,
`pins-after.txt`, `restore-verify.txt`, `venus-readback.txt`, `staging-shas.txt` (venus).
No git commit (task instruction).
## Amendment A1 — instrument fix, 2026-12-17T05:44Z, BEFORE the scoring window's rounds

Window `w28b-20261217T054000Z` (first attempt) was killed at arm A round 5 (driver PID 2831982,
kill safe: no swap active; production verified intact after kill: live deck `7581042b…`,
drop-in `7c5804bf…`, unit active, /v1/models serving). Failure: the pre-started `curl -sN
/logz` capture received only the ring **replay** (13 events at connect) and no live events —
`prepared records: 0` in 4/4 completed rounds (receipt: `log/driver.log` lines
"round a1025_1025_{1..4} ok (prepared records: 0)"; capture files 2.8-4.7 KB, all pre-round
events). Root cause: `GET /logz` is snapshot-then-hold; live push requires the SSE endpoint /
negotiation (W27-C's run-sheet §2.3 uses post-round one-shot for exactly this reason: the ring
is per-incarnation and a fresh restart per round leaves ~60 events ≪ capacity 128). Fix
(pre-registered here, before any round of the new window): **post-round one-shot capture**
`curl -sS -m 8 /logz` (background, 2 s, kill; retry once at 5 s if < 200 bytes), file
`records/logz/<base>.jsonl`, clock receipt `clock-<base>-post.txt`; correlator accepts both
JSONL and SSE framing. Validated on the idle service 05:43Z: 67 events / 19.2 KB in <2 s,
ends with the `cursor` event, 67/67 lines parseable. The killed window's 5 arm-A round JSONs
(fingerprints valid, captures void) are NOT merged into the new window; they are preserved on
casper under the old window dir as the instrument-failure receipt.

## Amendment A2 — instrument fix 2, 2026-12-17T05:52Z, BEFORE the scoring window's rounds

Two incidents between A1 and the scoring window, both receipts on casper:

1. **Dual-driver incident:** the A1-window kill (`kill 2831982`) hit the ssh wrapper, not the
   driver (child PID 2831984); the A1 driver continued through arms C and B (installing the
   noovertake deck at 05:43Z) while the A1-fixed window (PID 2833784, launched 05:42:24Z) ran
   concurrently — its arm-A rounds 1-3 were refused (SHAPE_REFUSED prompt_tokens None: the
   other driver's restarts/arm-B swap killed its workloads mid-flight) and its captures caught
   the other driver's incarnations. Both drivers killed by PID (verified: NO_DRIVER_PROCS);
   production restored manually from the A1 window's verified backup
   (`10-variant.conf.prod` sha `7c5804bf…` re-checked after cp; needle 391; single loom-serve).
   Neither window's post-05:42:24Z data is used. Lesson recorded: kill the process GROUP
   (`setsid` + pgrep of the window dir), and verify the driver PID is the bash running the
   script, not the wrapper.
2. **Ring-retention incident:** window `w28b-20261217T054800Z` (post-A1 instrument) ran arm A
   6/6 valid rounds + arm C round 1, then was killed: the post-round one-shot capture loses the
   ADMIT records — periodic telemetry runs ~10 records/s (10-record groups at ~1 Hz), so the
   128-record ring retains ~13 s < the ~16 s round; every capture showed `gap` evicting the
   `prepared` records (receipt: driver log "prepared: 0, gap-events: 1" ×7; the ring tail did
   retain 50 `span` + 13 `epoch` records per round). **New fact:** the deployed binary emits
   `span` (request, session, row, kind, tokens, position) and `epoch` (scheduled_tokens,
   prefill_tokens, spans, continued_prefill_tokens) records — W27-C RUN-SHEET design B's
   "zero call sites" statement holds for the 0.3.1 checkout, not for this binary
   (`tested` on this build's stream).

Fix (pre-registered here, before any round of the scoring window): PRIMARY capture = live SSE
on **`/logz/stream`** (verified live push 05:48Z: 885 lines/20 s incl. request_end/span/epoch;
connected after registration poll, before the first request, killed ≤3 s after the workload);
SECONDARY = post-round one-shot `.jsonl` ring tail (span/epoch bonus). Correlator extended to
extract prefill spans (per-row granted tokens = the truncation shape, server-side), the
server's session→row map from span records, and prefill epoch records. The 054800Z window's
arm-A fingerprint rounds are preserved on casper as the incident receipt, not merged.

## Amendment A3 — capture-path fix + ADMIT field semantics, 2026-12-17T06:06Z

Window `w28b-20261217T055300Z` ran all 18 rounds valid (fingerprints complete for all four
arms) but wrote every capture to one flat `records/logz/` with arm-shared basenames — later
arms overwrote earlier arms' captures. Survivors, identified by byte-count match against the
driver log + stream `identity` timestamps: arm A rounds 5-6 and arm B2 rounds 1-4 (receipt:
`records/logz/` listing, 24 files). Fixes: captures now go to per-arm `$outdir/logz/`.

**ADMIT field semantics observed in the surviving captures (this build):** in the `prepared`
records of a concurrent round, the literal `queue_rank` and `session` fields are placeholders
(`0` for all four records); the informative fields are `request` (accept order 1-4), `row`
(0-3, assigned in accept order — FIFO under `overtake_budget: 0`), `time_ns`,
`appended_tokens`, `overtake_budget` (= 0, the live-deck ground truth), `prepare_ns`.
The correlator therefore derives accept-rank from `prepared.time_ns` order and identifies the
truncated request from the `span` records (first prefill span < 1025 tokens, or the row with
a continuation prefill span). Validated on the surviving arm-A captures: acc0→r0 … acc3→r3,
trunc row r3 (1021 tok + r3:4 continuation), rank-hit 2/2, overtake_budget 0.
The scoring window (w28b-20261217T06xx) re-runs all four arms with the fixed paths; the
055300Z window's fingerprints remain a valid cross-window receipt but are not merged.
