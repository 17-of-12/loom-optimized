# W27-A (implement-halogen): what determines the packer's truncation choice, and what fixes or sidesteps it

Date: 2026-12-18. Card: none. Service touched: **none** (read-only analysis; no restart, no deploy).
Predecessors read: `w22a-exact-bisect`, `w23a-rows-geometry`, `w25a-alignment`, `w25b-c1-contract`,
`w25c-abi-v1-surface`, `w26a-armd`, `w26b-rowscale-overrun`, `w27b-ordered-submit` (PLAN + decks).

## Correction, 2026-12-17 (lane W29-A, post W28-B/W28-C) — the deployed-deck premise is refuted; the k rule carries one measured exception

Original text is untouched; this block supersedes the claims named below. Evidence: W28-B
(`../w28b-admit-logz/REPORT.md`, scoring window `w28b-20261217T060700Z`; verdict record
`../w28b-admit-logz/records/w5/w28b-verdict.json` sha256
`d5af06ae410e0a91c8e32ca9a81eedee420268dc143bbf4e61ce6aa2a4a580b1`) and W28-C
(`../w28c-fair-share/REPORT.md`; record `../w28c-fair-share/records/w28c-fairsim-20261217T063248Z.json`
sha256 `139d4a597355ddffc0ea7b281fcf641a09249ef6fa1eb43c4fbe1af6a3ce15d5`). Also
`lean-kernel:docs/50-OPEN-ITEMS.md` row 377 (same refutation, filed while W28-B was being written up).

1. **REFUTED — "the deployed p4096 control deck does not set `admission_overtakes` ⇒ default
   `rows` (=4) ⇒ head-skip rotation queue[1],[2],[3],[0]"** (§0 item 3; §1.1 "budget default" row;
   §1.4 prediction 3; §3.2 "(new) deck `admission_overtakes: 0`" row; §3.4 knob row; the §5 table's
   fix ranking). Measured on the deployed binary:
   - The live production deck (sha256
     `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e`, byte-copy
     `../w18b-det-ablation-stage/decks/deckA-draft0-7581042b.json`) **sets** `"admission_overtakes": 0`
     (definition, line 21); server ground truth `overtake_budget: 0` in **72/72** prepared records.
   - The "p4096 control deck" this report measured was a **different deck** (`context_capacity`
     16384), not a live-deck copy; both earlier facts are true of their own decks (W28-B §1).
   - The deployed binary assigns rows **strict FIFO by accept order** (`acc_i → row_i` in 18/18
     rounds, both decks, concurrent and stagger — no rotation ever observed) and the
     **last-accepted** session is truncated in 18/18 rounds (span evidence: row 3 gets 1021 + a
     4-token continuation). Head-skip was never observed.
   - A key-absent variant of the live deck (sha256
     `a54b7afb3ac1639b04bbc6c66747ae5c4cdf20a2b2677951156e1e1401b5c825`) behaves identically across
     8 rounds: under this workload class (admission latency 0.16-0.91 ms) the key's presence is
     behaviorally irrelevant — null-result scope caveat in W28-B §3 (queue depth > 1 may never
     have occurred).
   - The live observations this report cited (W22-A's four truncation variants, W26-A, W27-B's
     rotating sessions) are **equally explained by the arrival race under strict FIFO**, which
     W28-B now measures directly. Consequently the ranked fix "(a) set `admission_overtakes: 0`"
     is **already in production and is not what pins determinism** — arrival order does (stagger
     250 ms/1 s ⇒ 1 fingerprint on both decks, W27-B B1/B2; W28-B arms C/B2).
   - The **source** facts survive: the C default is `rows`
     (`inkling:reference/hrx-system/loom/src/loom/serve/server/configuration.c:291`) and a non-zero
     budget head-skips (`inkling:reference/hrx-system/loom/src/loom/serve/service/text/admission.c:9-16`).
     The refutation is of the deployed-deck premise and the predicted binary behavior, not of the
     code reading.

2. **k-formula refinement (W28-C §4a).** This report's rule — "k=1 if Σ active-row tokens ≤
   `token_capacity`, else k = number of active rows" — was scored against all 37 geometries
   W28-C simulated: it predicts **36/37**. The single exception is a `chunk_size` cell:
   `rows4 4×1025 cap4096 chunk1024` — the rule's else-branch says 4, the deployed packer measures
   k=1, because `chunk_size` == the prompt length pins every row's grant to the same value and the
   visit order cannot change the assignment (record `rule_check.exceptions`). This report's 23-cell
   table is unaffected: the 21 cells it shares with W28-C agree **21/21** (record
   `w27a_crosscheck`), and the `active rows` (not `min(rows, span_capacity)`) reading is confirmed
   by the rows2/rows8 cells.

Boundary consolidation: `loom-optimized:docs/DETERMINISM-BOUNDARY-20261217.md`; maintainer handoff
`../w29-maintainer-spec/SPEC.md`.

## 0. Answer, in six lines

1. **The packer is not the variable.** `loom_serve_pack_spans`
   (`inkling/reference/hrx-system/loom/src/loom/serve/service/text/packing.c`, sha256
   `75f0f1dd65d809b945f5ec5221789bd7ad26c1564511a4a301b7a099b4de525b`, = the file W25-C pins) is a pure
   function of five arguments. For fixed inputs it returns one answer.
2. **What varies is the row table** — which session sits in which row — set by
   `service.c:160 → telemetry.c:42 (serial) → pending_queue.c:93 (FIFO append) → admission.c:8-16
   (the overtake cursor) → request_admission.c:361,381 → session.c:26-52 (lowest idle row)`, plus the
   hysteresis cursor written back at `service.c:479-481`.
3. **`admission_overtakes` is the hidden lever and it is non-zero on the control deck.** Default is
   `rows` (`server/configuration.c:291`), not 0; with a budget the head of the queue is deliberately
   *skipped* (`admission.c:9-16`), so with 4 queued requests the row order is a rotation
   (`queue[1]→row0, queue[2]→row1, queue[3]→row2, queue[0]→row3`). The p4096 control deck does not set
   it ⇒ 4. W27-B's 8192 deck does (`"admission_overtakes": 0`).
4. **k (the number of admissible distributions) = 1 if the active rows' token sum fits
   `token_capacity`, else the number of active rows.** Verified by running the real packer over 28
   geometries and compared against all 6 measured cells (`records/k-table.json`). This corrects W26-B's
   table in 5 of its 6 listed cells and reproduces 6/6 measurements.
5. **Fix, ranked:** (a) set `admission_overtakes: 0` in the deck (one line, no rebuild, removes the
   row-order variable entirely); (b) ordered submission (W27-B arms B1-B3, no deck change); (c)
   `prefill_capacity` 4096→8192 (removes the overrun for ≤8192 tokens ⇒ k=1, but re-baselines numerics
   and memory); (d) the W25-C `control.loom` patch — it **does not** change the plan; it makes the plan
   *observable*, which is what the campaign actually lacks.
6. **W26-A's unresolved question ("which session is truncated varies, cause unknown") is answered:**
   arrival order + the overtake cursor, and the fingerprint data already proves it — W22-A's rows4@1025
   rounds show **exactly one** deviating session in **every** round (6/6), which is the signature of one
   shortened row, and W23-A's rows2@2049 rounds show **both** sessions deviating together, which is the
   signature of a 2-row cell where swapping the assignment changes both rows.

---

## 1. Q1 — the exact rule by which the engine picks which row is shortened

### 1.1 request → row (the part nobody instrumented)

| step | file:line | what it fixes |
|---|---|---|
| HTTP accept | `service/text/service.c:160` `loom_serve_text_service_try_open` | one call per request, from the connection's proactor turn |
| receipt | `service/text/service.c:184-185` → `service/text/telemetry.c:42` `{++telemetry->next_serial, iree_time_now()}` | **monotonic serial at accept time ⇒ queue order == arrival order**, and `arrival_time` is sub-second (this is the timestamp W26-A wished it had; it is server-side, not the client's second-granular `issue_t_utc`) |
| queue | `service/text/pending_queue.c:93` `queue->values[queue->count++] = *pending` | FIFO append |
| admission | `service/text/admission.c:8-16` `loom_serve_text_admission_blocked(admission, count)`: if `overtakes < budget && cursor+1 < count` → `++cursor`, return *blocked* | with a non-zero budget the **head is skipped** and the queue index admitted is `queue[cursor]`, not `queue[0]` |
| budget default | `server/configuration.c:291` `text->admission_overtakes = text->rows;` (overridable, `:292-294`), passed through `server/model_registration.c:764` `.admission_overtakes = text->admission_overtakes` | **deployed p4096 deck = 4** (the deck JSON has no such key ⇒ default); W27-B's 8192 deck sets 0 |
| row binding | `service/text/request_admission.c:361,381` → `service/text/session.c:26-52` (lowest idle row) → `pending_queue.c:211,221` (`remove(cursor)`, `session->lifetime.serial = request.receipt.serial`) | the row→session table |
| row release | `service.c:381-383` `loom_serve_text_row_reset_retired` | which rows are idle next round (also timing-dependent) |
| pack | `service.c:1236-1244` `loom_serve_pack_spans(service->row_count, ready, scheduling.token_capacity, span_capacity, chunk_size, service->cursor, spans)` | one plan |
| hysteresis | `service.c:479-481` `service->cursor = loom_serve_text_epoch_prepare(...)` | the cursor for the **next** epoch (`packing.c:50-57` derives it from the plan) |

Two consequences worth stating flatly:

* The **only** inputs to the epoch's shape are (row table, cursor, three caps). The row table is a
  function of arrival order and the admission cursor; the cursor is persistent mutable state.
* **The server already publishes the answer**: `LOOM_SERVICE_TEXT_ADMIT` carries `.session`, `.row`,
  `.queue_rank`, `.overtakes`, `.overtake_budget`, `.queue_ns`
  (`pending_queue.c:196,265-272`; `LOOM_SERVICE_TEXT_SESSION_BEGIN` carries `.session`, `.row`), and
  it is readable over HTTP — `GET /logz` / `GET /logz/stream` (SSE JSONL, cursor-based) and
  `GET /v1/sessions` (`server/router.c:1429,1433-1436`). W26-A inferred the row table from logit-sha
  families; it can simply **read** it.

### 1.2 the packer's rule (what the code actually does)

`packing.c` in five moves (line refs to the pinned file):

1. Scan rows **cyclically from `cursor`** (`:16-18`).
2. A row is skipped if `token_count == 0` or its `minimum_count > token_capacity` (`:19-21`).
   For a PREFILL row `minimum_count` is always **1** (`service.c:402-404`
   `{input.count - input.offset, 1}`); only drafted DECODE rows carry `minimum_count = width`
   (`service.c:405-417`).
3. Every admissible row gets its `minimum_count` first (`:22-27`); the first row that cannot fit
   becomes `deferred_row` and the scan stops as soon as the budget or the span slots are exhausted
   (`:28-35`).
4. The leftover budget is then poured into the admitted spans in order, each capped at
   `max(existing, min(ready[row], chunk_size))` (`:37-49`). **This is where a row gets "shortened":
   the span where the budget runs out is truncated to whatever remains**, and rows after it keep only
   their minimum.
5. `next_row` (`:50-57`) = the row after the first *expanded* one (or the first deferred row) — the
   hysteresis that rotates the shorting across epochs.

`chunk_size` on the deployed path **equals `prefill_capacity`**
(`server/model_registration.c:759` `.chunk_size = text->prefill_capacity`, clamped at
`service.c:902` `min(options->chunk_size, token_capacity)`; `token_capacity` itself is
`model->token_capacity = options->prefill_capacity`, `model.c:159`, getter `model.c:971-973`).
`span_capacity` = `options->span_capacity ? options->span_capacity : options->row_count`
(`service.c:937`), and `schedule_mode`/`packing_mode` are hard-coded to
`PACKED`/`MIXED` (`model_registration.c:768-769`), so `loom_serve_text_separate_ready`
(`service.c:425-438`, only called for `SEPARATE`, `:1236-1238`) is dead code for deck-registered models.

### 1.3 what the client's 4 × 1025 submission produces — every cursor, from the binary

`work/packprobe.c` (compiled against the pinned `packing.c` with the W25-C `tests/shim`), full output in
`records/packprobe-all-cursors.txt`:

```
rows=4 token_capacity=4096 span_capacity=4 chunk_size=4096  ready = {1025,1} x 4
  cursor 0 -> t=4096 {0:1025,1:1025,2:1025,3:1021}  next_row=1
  cursor 1 -> t=4096 {1:1025,2:1025,3:1025,0:1021}  next_row=2
  cursor 2 -> t=4096 {2:1025,3:1025,0:1025,1:1021}  next_row=3
  cursor 3 -> t=4096 {3:1025,0:1025,1:1025,2:1021}  next_row=0
```

Exactly four assignments, each shortening a different row by 4 tokens — the observed family set. And
the follow-on epoch W26-A measured is reproduced too: with rows 0,1,2 finished and row 2 holding the
4-token remainder, `rows4 {0,0,4,0}` ⇒ `t=4, spans=1 {2:4}`, i.e. the `(4096, 4, 1)` ordinal-3
continuation W26-A recorded.

### 1.4 which of the two candidates it is — and why the arm data cannot separate them

W26-B's arm E4 asks "arrival order vs the packer's cursor". **For equal-depth concurrent sessions the
two hypotheses produce identical observable sets**, so no fingerprint window can separate them:

* If the row table varies (arrival race) with `cursor = 0`: the four possible tables map onto the four
  assignments above.
* If the row table is fixed and `cursor` varies: the same four assignments.

What *does* separate them, and what W27-B should therefore do (this is the actual fix for the
measurement problem, not just for the question):

1. **Read the ADMIT records** (`GET /logz`, fields `.session` + `.row` + `.queue_rank` + `.overtakes`).
   The row table is then *measured*, not inferred, and the two hypotheses collapse into one number:
   does `session → row` vary while `queue_rank` also varies, or does `queue_rank` stay put?
2. **Set `admission_overtakes: 0`** for the arm (one deck line). With budget 0,
   `admission_blocked()` always returns false with `cursor = 0` ⇒ strict FIFO ⇒ `row(session) = rank`
   exactly. Any residual variation after that is *not* the row table.
3. Predicted, with the default budget 4 and 4 requests queued at once: the row order is
   `queue[1], queue[2], queue[3], queue[0]`, so the row-3 occupant (the row the packer shortens when
   `cursor = 0`) is the **second-oldest** request, not a random one. That is checkable in one page of
   logz output.

### 1.5 one more consequence of `minimum_count = 1` (a W25-C claim retired)

W25-C §2/§9 concluded "the deployed binary's packing source is not in the casper 0.3.1 checkout",
because reference `packing.c` with `(1025, minimum_count=1025)` admits 3 rows and defers row 4 while the
deployed fills to capacity. The deployed never sets `minimum_count = 1025` for a prompt row
(`service.c:402-404` ⇒ 1), and with the deployed input the same file emits exactly
`{1025,1025,1025,1021}` — the measured deployed shape. **No divergence.** Filed as investigation
`67159280-7e11-4b11-b396-d96475da49fd`.

---

## 2. Q2 — the k-multiplicity discriminator, tested against every cell W26-A/B measured

`k` := number of distinct order-free `row → granted_tokens` assignments the packer can emit for a
geometry (all cursor values). It is the right quantity because a session's output row is a function of
*its own granted span* — W26-A measured bit-identical rows within a factorisation class (3/3, 2/2, 4/4)
and W26-B measured `row_scale`/padding inert; hence observed fingerprint-family count ≤ k, and equals k
in the limit N ≫ k.

Full machine-readable table: `records/k-table.json` (23 cells). Measured cells:

| cell (rows / p / depth) | Σ tokens | k (probe) | k (W26-B) | N | families observed | E[families] if k uniform | verdict |
|---|---|---|---|---|---|---|---|
| W26-A D  4×1025 | 4100 | **4** | 4 | 4 | 2 | 2.73 | ✓ |
| W26-A D2 4×1028 | 4112 | **4** | 4 | 4 | 2 | 2.73 | ✓ |
| W22-A 4×1025 | 4100 | **4** | 4 | 6 | 4 | 3.29 | ✓ (all four seen) |
| W22-A 4×1026 | 4104 | **4** | 4 | 4 | 3 | 2.73 | ✓ (see §2.3) |
| W26-A A / W22-A 4×1024 | 4096 | **1** | 4 | 6 | 1 | 1.00 | ✗ W26-B |
| W22-A 4×1020 | 4080 | **1** | 4 | 4 | 1 | 1.00 | ✗ W26-B |
| W26-B 4×2048 | 8192 | **4** | 4 | – | not measured | – | prediction supplied |
| W23-A B2 2×1025 rows4 | 2050 | **1** | 4 | 4 | 1 | 1.00 | ✗ W26-B |
| W23-A A2 2×2049 rows2 | 4098 | **2** | 4 | 6 | 2 | 1.97 | ✗ W26-B |
| W23-A A1 2×2048 rows2 | 4096 | **1** | 1 | 6 | 1 | 1.00 | ✓ |
| W26-A E / W22-A 1×4097 | 4097 | **1** | 4 | 4 | 1 | 1.00 | ✗ W26-B |
| W26-B 1×2049 rows1 | 2049 | **1** | 4 | – | not measured | – | correction supplied |
| W26-B 3×1025 / 3×1400 / 3×2049 rows4 | 3075/4200/6147 | **1/3/3** | 4/4/4 | – | not measured | – | corrections |
| W26-B 2×2048 / 2×1024 rows4 | 4096/2048 | **1/1** | 4/4 | – | not measured | – | corrections |

**Formula (corrected):** `k = 1` if `Σ ready_tokens(active rows) ≤ token_capacity`; otherwise
`k = number of active rows` (bounded by `span_capacity`). W26-B's `k = row_count` is right only in the
special case "all rows active **and** overflowing". Corrected table filed as investigation
`d3ad1c2d-bcf8-4f82-8547-0bc06ab26a0c`.

### 2.1 the structural test (this is the strongest evidence in the lane)

`w22a-fp-table-rows4.json["1025"]`, per-round session shas — in **all six rounds exactly one session
deviates from its own modal text**, and the deviating session takes all four values (s3,s1,s3,s0,s2,s2),
giving 4 distinct fingerprints in 6 rounds (= k):

| round | s0 | s1 | s2 | s3 | deviating session |
|---|---|---|---|---|---|
| x4_1025_1 | `ad60636f` | `16c21b81` | `b72e9333` | **`626ab983`** | s3 |
| x4_1025_2 | `ad60636f` | **`f21dda55`** | `b72e9333` | `212782b9` | s1 |
| x4_1025_3 | `ad60636f` | `16c21b81` | `b72e9333` | **`626ab983`** | s3 |
| x4_1025_4 | **`84d5425e`** | `16c21b81` | `b72e9333` | `212782b9` | s0 |
| x4_1025_5 | `ad60636f` | `16c21b81` | **`defadedf`** | `212782b9` | s2 |
| x4_1025_6 | `ad60636f` | `16c21b81` | **`defadedf`** | `212782b9` | s2 |

Per-session variant counts are exactly `[2,2,2,2]` (each session has exactly two texts: its full-span
text and its shortened text), and the deviant counts `{s0:1, s1:1, s2:2, s3:2}` sum to 6 = the number of
rounds. That is what "one row shortened per epoch, the other rows bit-identical" predicts and it is not
what "per-session sampling nondeterminism" predicts (the latter would give ≈6 distinct fingerprints and
unbounded per-session repertoires).

Same test on `w23a-fp-table-rows2.json["2049"]` (k=2): **both** sessions flip together in every round
(`010c9fb2` ×4 / `02486d15` ×2, per-session counts `[4,2]` and `[4,2]`) — exactly the 2-row case, where
swapping the assignment (`{0:2049,1:2047}` ↔ `{0:2047,1:2049}`) changes *both* rows. W23-A recorded the
phenomenon ("both sessions flip together per round") without being able to explain it; the assignment
model explains it, and W23-A's deterministic B2 cell (2×1025 rows4, 1 family in 4 rounds) is the k=1
prediction confirmed.

### 2.2 the distribution

Pooling the two lanes that measured the same cell (rows4/p4096, 4×1025): 10 observations
`{s0:2, s1:1, s2:5, s3:2}` → χ² vs uniform-over-4 = 3.60, df 3, **p = 0.308**. So the draws are
consistent with an equiprobable class variable; W26-B's "non-uniform draw over the 4 admissible plans"
(inferred from W26-A's 8 reps alone, where s3 never appeared, p = 0.10) is not supported once W22-A's 6
rounds are pooled in.

### 2.3 the one cell that does not fit, and why

W22-A 4×1026 deviants per round are `0, 2, 2, 0` (rounds 2 and 3 each deviate in **two** sessions), while
the single-epoch model predicts exactly one. Both deviant sets include s3 ({s0,s3}, {s1,s3}). The
single-epoch probe cannot decide this cell, because with 4×1026 the *second* epoch differs between
assignments in more than one row (`{0:1026,…}` vs `{…,1:1018}` shapes change which row is prefilling vs
decoding, and `t` for the shared epoch changes with the assignment). Report it as an open discrepancy
with a stated cause hypothesis rather than folding it into the model. A follow-up that simulates the
whole epoch *sequence* (not one epoch) — or W27-B's arm with `admission_overtakes: 0`, which pins the
row table and makes the trajectory reproducible — closes it.

---

## 3. Q3 — fixes

### 3.1 (a) the exact code change W25-C produced, and whether it is the whole fix

Artifacts (all in `tools/c2/refbase-20261215/w25c-abi-v1-surface/`):

| file | sha256 |
|---|---|
| `sources/abi_v1.loom` (the v1 catalog: `@level/@row_begin/@capacity/@packet/@packets`) | `b9c9f9e58b5163a94fbe9950953196e16821dd5f5cbb5a7f281cf13ddf6e9a56` |
| `sources/abi_v1.h` / `sources/abi_v1.c` (embeds the .loom, exposes the `catalog`/`packets` service roots) | `0264936ab60c18fa14b44aac84f632c5d86c484a19bacba6ec36fc23dca04541` / `ea5306fa321067174f3bc11c2691febe0a83052a67fdc9c24a82c45adbf6e07e` |
| `sources/packing.c` / `packing.h` | `75f0f1dd…` / `bb8a45463a048c60bbd1f8ada3c847b0540e67352c8c022f1e7b5a76fbe7ac09` |
| `sources/control.loom` (deployed patch base) | `ebe653e0ea884177987fd98058b2b06d8adfd22580d4d88effd8f0091b01a633` |
| `sources/prepare.loom` (gate-table builder) | `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54` |
| `patch/control.loom.patched` (+ sidecar, generated by `patch/patch_abi_surface.py`) | `56c8c7bad34fa527d0eeed8fef3c23b8e2bf0eb42f34cd940a8a7b5ffcb6ed7f` |

The patch itself: **+27 lines, one insertion after the draft-gate flag store at control_state offset
[1676] (line 4078 of control.loom)**, adding five fields at the free offsets [1680,1700):
`[1680] first_requested`, `[1684] first_granted`, `[1688] first_padding` (signed, negative ⇒ catalog
overflow), `[1692] next_requested`, `[1696] next_granted`. `@encode_epoch`'s signature is unchanged, the
host plan is untouched, no host rebuild, and the patcher is fail-closed (pinned source sha, unique
anchor, marker guard, byte-identical re-runs). Gate 5 (`loom-check --mode=verify`) passes on pristine
and patched; the open caveat is SDK-version verifier drift (local wheel 0.3.0 vs production 0.3.1).

**Is it the whole fix?** No — and it does not claim to be. It is a **reporting** change: after it, every
epoch exposes the `(requested, granted, padding)` triple, so two runs with different packings hash
apart instead of silently colliding. It changes neither the plan nor the row table, so it neither removes
the nondeterminism nor tells you *why* the plan was `1025,1025,1025,1021`; it tells you *that* it was.
Combining it with §1.4 closes the loop: `[1680,1700)` + the ADMIT record's `.row`/`.queue_rank` = a
complete, non-inferable description of the epoch (who is in each row, what each row was granted, how much
was padding). **Smaller alternative for the observability goal:** none smaller than "read `/logz`"
(zero program change) — but the /logz route gives session→row→queue_rank, not per-row *grants*; the
grants only exist in the plan, so if the campaign wants granted/padding per epoch without a deploy, the
harness can recompute them from the ADMIT records plus `packing.c` (that is exactly `work/packprobe.c`
run with the recorded row table), which is what W27-A did here.

### 3.2 W26-B's options M1/M2/M3, scored against the probe

| option | W26-B's text | W27-A verdict |
|---|---|---|
| **M1 canonical shorting** | always short the highest-numbered row, "the canonical form of what the deployed packer already emits: 1025,1025,1025,1021" | the deployed packer *already* emits exactly that whenever `cursor = 0` (`packing.c:50-57`, probe §1.3). Patching the program cannot remove the residual variance, because the variance is in the **row table**, not in the shorting rule: with a fixed rule, a different table still yields a different assignment. M1 is right only if paired with a `cursor`/row-order fix. |
| **M2 adopt the reference rule (whole rows, `(80,4096)+(66,2048)`)** | bigger behavioural change, moves the numerics (1540→2129 launches) | needs the 0.3.1-vs-deployed question settled first — §1.5 shows the reference `packing.c` **is** the deployed behaviour for prompt rows, so the `(66,2048)` continuation W26-B derived for this shape is a derivation artefact (the emitted continuation is `(3,4)`/`t=4`), not an alternative rule. Do not spend a re-baseline on M2 on the strength of this table. |
| **M3 never over-commit** | cap a submission at `@capacity`, residual next epoch; "equivalent to M1 for rows=4" | that is literally what the deployed does (see probe); so M3 describes the status quo, not a fix. |
| **(new) deck `admission_overtakes: 0`** | not in W26-B's list | the one-line change that actually pins `session → row` (FIFO), removes the row-order variable without a rebuild, and is already in W27-B's 8192 deck. |
| **(new) client-side ordered submission** | W27-B arms B1-B3 | the correct arm design; see §4. |

### 3.3 (c) does `prefill_capacity` fix *this* cell? yes — and the boundary is exactly linear

`token_capacity` in the packer **is** the deck's `prefill_capacity` (`model.c:159` → getter
`model.c:971-973` → `service.c:900-901`; the same value also sets `chunk_size`,
`model_registration.c:759`). So:

| shape | p=4096 (deployed) | p=8192 (W27-B deck) |
|---|---|---|
| 4×1025 (4100) | k=4, `{1025,1025,1025,1021}` | **k=1**, `{1025,1025,1025,1025}` — no row shortened, no continuation epoch |
| 4×2048 (8192) | k=4, `{2048,2046,1,1}` | **k=1** (fits exactly) |
| 4×2049 (8196) | k=4, `{2049,2044,1,1}` | k=4, `{2049,2049,2049,2045}` — the overrun moves with the cap |
| 4×2050 (8200) | k=4 | k=4, `{2050,2050,2050,2042}` |

i.e. the boundary moves 1:1 with `prefill_capacity` (4100 ≤ 8192 ⇒ no truncation at 4×1025; 8196 > 8192
⇒ still truncated at 4×2049) — confirmed by probe, not by arithmetic (all rows in
`records/packprobe-all-cursors.txt`). Caveats: (i) the *program-side* value is the catalog-snapped
capacity the `prepare` entry returns (`source.c:98-120`, `min(2^L, limit)` per W25-B/W25-C), so
8192 is the ceiling for the Inkling program and any value off the ladder is snapped; (ii) it changes the
epoch `t` for every prefill, so all baselines (and the kernel family) move — this is a re-baseline, not a
knob tweak; (iii) it also changes `chunk_size` (same field), which alone changes k (probe: with
chunk 1024 the 4×1025 cell is k=1 — the reference default would have had a deterministic cell).

### 3.4 the deck-knob map (task item 3), with citations and measured status

| knob | where it lands in the packer | cited | status |
|---|---|---|---|
| `rows` | `row_count`; and `span_capacity = options->span_capacity ?: options->row_count` | `configuration.c:286`, `model_registration.c:758`, `service.c:937` | measured at rows 1, 2, 4 (`k-table.json`); rows 8 probed (8×512 ⇒ k=1; 8×600 ⇒ k=8 with **two** shortened rows `600×6 + 495 + 1`) — untested live |
| `max_sessions` | `rows = min(rows, max_sessions)`; service rejects `row_count > max_sessions` | `configuration.c:288-290`, `service.c:853-857` | measured indirectly (W23-A B1/B2 = rows4 with 1 and 2 active sessions: both k=1 as predicted) |
| `admission_overtakes` | `pending.admission.budget` — the queue→row mapping (0 = strict FIFO) | `configuration.c:291-294`, `model_registration.c:764`, `admission.c:8-36` | **deployed p4096 = 4 (default)**; W27-B 8192 deck sets 0; W27-B's control arm runs with 4 |
| `prefill_capacity` | `token_capacity` **and** `chunk_size` | `configuration.c:298-299`, `model.c:159,966-973`, `service.c:900-905`, `model_registration.c:759` | see §3.3 |
| `context_capacity` | per-row KV capacity (`16384` p4096 deck, `196608` 8192 deck) — not the epoch budget | `configuration.c:296-297`, `service.c:931` | measured (the 4096-vs-4097 cell is `token_capacity`, not context) |
| `schedule_mode` / `packing_mode` | **not deck-settable**: hard-coded `PACKED` / `MIXED` | `model_registration.c:768-769` | `separate_ready` (`service.c:425-438`) unreachable for deck models |
| `continuation_epochs` | 1 or 2; 2 requires `draft_depth > 0` | `configuration.c:335-343`, `model_registration.c:770`, `epoch.c:66-158` | measured at 1 |
| `draft_depth` | sets `minimum_count = depth+1` for DECODE rows (verifier block) | `configuration.c:333-334`, `service.c:405-417` | measured at 0 |
| `scheduling_quantum_ms` | **does not exist on the text path** — the only `*_quantum` is `command_quantum`, and it belongs to the image component | `configuration.c:373-385,457` | the text service has no timer: advance cycles are event-driven (`service.c:1200-1203` `has_work`, `service.c:1265+` `loom_serve_text_advance`) |

### 3.5 the host (C/loom) change W27-A would actually ship

Ranked by (lines changed × blast radius):

1. **deck-only:** `admission_overtakes: 0` (+ `prefill_capacity` if the campaign accepts a re-baseline).
   Zero rebuild. Makes the row table a *function of submission order* — i.e. reproducible.
2. **observation-only (W27-C/W25-C class):** ship `control.loom.patched` (`56c8c7ba…`) so grants and
   padding are in the fingerprint. Plus read `/logz` ADMIT in the harness (zero program change, works
   today).
3. **host, small:** make `session_select`'s choice *canonical given the queue* rather than history-dependent —
   i.e. in `request_admission.c:361-363`/`session.c:26-52`, assign rows in queue order regardless of the
   overtake cursor when `budget == 0` (already true) and **stop advancing `service->cursor` from
   history** for the prefill-only case: `packing.c:50-57` could return `next_row = 0` when every eligible
   row was admitted in this epoch (no deferral), which removes the epoch-to-epoch rotation while leaving
   the deferral case untouched. ~3 lines in the pinned file, no signature change, and it is verifiable
   offline with `work/packprobe.c` (all cursors collapse to one assignment).
4. **host, protocol:** an explicit multi-session submission (batch submit) so the row table is supplied
   rather than raced. Biggest change, only worth it if the campaign's real product *is* batched agents.

Note that (3) is the minimal C change that removes the *variance* for the k>1 cells; §3.5(1) achieves the
same for the cost of a deck line. If the campaign's goal is a reproducible fingerprint baseline rather
than a scheduler redesign, ship (1) + (2) and leave `packing.c` alone.

---

## 4. What W27-B should see if this is right (pre-registered predictions)

| arm | prediction | if it fails |
|---|---|---|
| A control (rows4/p4096, 4 concurrent, overtakes=4) | 4 families in 6 rounds (W22-A measured exactly that); 2 in 4 reps (W26-A measured exactly that) | the packer input model is wrong, re-open `packing.c` provenance |
| B1 250 ms stagger / B2 1 s / B3 event-gated | **1 family per arm** and the factorisation becomes *per-session epochs* (each session alone in its own epoch ⇒ neither the control's full-span nor its shortened text), because a 1025-token prefill epoch lasts ≫ the stagger | ≥2 families ⇒ the client's send order is not the server's accept order; check `/logz` `queue_rank` vs the send order, and the proactor pool's connection servicing order (`service.c:907-910`) |
| C serial (one session at a time) | 1 family; each session's text equals the `rows1@1025` family (`w23a-fp-table-b1.json` `4628e954…`) | if not, per-session text depends on more than its own row → W26-B's "epoch-shape sensitivity" is real and quantifiable |
| D paired | see B | – |
| 8192 install arm | 1 family at 4×1025 and **no continuation epoch**; but this arm changes `prefill_capacity`, `admission_overtakes`, `context_capacity`, `max_tokens` and the preset at once — a positive result there does **not** discriminate the two hypotheses. Run the ordered arms on the *control* deck first. | if the A arm shows ≥2 families while the 8192 arm shows 1, attribute to `admission_overtakes` first (it is the knob that sets the row table) |

---

## 5. Corrections filed this lane

| claim | status | evidence |
|---|---|---|
| W26-B: k = row_count for every geometry | **corrected** (5 of 6 listed cells; also 6 unmeasured cells) | `records/k-table.json`, investigation `d3ad1c2d-bcf8-4f82-8547-0bc06ab26a0c` |
| W26-B: "non-uniform draw over the 4 admissible plans" | **not supported** once both lanes that measured 4×1025 are pooled (χ²=3.60, p=0.308) | §2.2 |
| W25-C: deployed binary built from a different SDK source than the casper 0.3.1 checkout | **retired** (their T2 input used `minimum_count=1025`; the deployed uses 1) | §1.5, investigation `67159280-7e11-4b11-b396-d96475da49fd` |
| W26-A: "could not determine why the truncation choice varies (arrival skew unresolved)" | **answered** — arrival order + `admission_overtakes` rotation; and the server's ADMIT record publishes the answer (`GET /logz`) | §1.1, §1.4 |
| W26-B M1/M2/M3 as the fix set | M1 is right only with a row-order fix; M2/M3 describe the status quo; add the deck knob | §3.2 |

## Friction

* **`minimum_count` is undocumented in the lanes.** Every prose description of "the factorisation" quotes
  span lengths, but the field that decides whether a row may be *partially* served (1021 of 1025) lives
  only in `service.c:402-417`. Two lanes drew wrong conclusions (W25-C §2; my own first pass) before
  reading it. A one-paragraph note in `w25b-c1-contract` ("what `ready[row]` is for each phase") would
  have prevented both.
* **`admission_overtakes` is invisible in the deck files.** It defaults to `rows` in C
  (`configuration.c:291`) and only appears in W27-B's deck as an explicit line; the p4096 control deck
  silently runs 4. Deck diffs should print effective values, not just written keys — otherwise two arms
  that look "deck-identical" differ in the one field that sets the row table.
* **Client-side timestamps are the wrong instrument.** `issue_t_utc` at second granularity was recorded as
  "arrival skew unresolved" while the server already keeps `receipt.arrival_time` (ns) and
  `.queue_ns`/`.queue_rank`/`.row` in `/logz`. Nothing in the harness reads it.
* **No way to list "what knobs exist" for the text service** without reading `configuration.c`. The deck
  schema is validated field-by-field there, but nothing renders it; a `--print-effective-config` (or a
  `/v1/config` read) would remove a whole class of "was it set or defaulted" questions.
