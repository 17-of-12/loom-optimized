# REPORT — Lane W27-B: ordered-submission test for the packing race (+ boundary-move deck)

Date: 2026-12-17. Card: casper GPU 1 only (`loom-serve-gfx12`, :8402); GPU 0 / qwen35 /
casper-gpu-api untouched. Window `w27b-20261217T044924Z`: **612 s** wall, 32/32 rounds valid,
zero refusals. Production restored + verified (on-card `VERIFY_FAILS=0` + independent venus
read-back `records/venus-readback.txt`, 9/9 pins). No git commit. Pre-registered `PLAN.md`
(`e20102cf…`) frozen before the first card round. Claim class **`tested`**, scope = the captured
cells of arms A/B1/B2/B3/C1/C2 on the chat/production-program text path (not the sequences API).

## Pre-registration

`PLAN.md` pre-registered the arms, both hypotheses' predictions, the fingerprint definition and
the decision rules before any round. Staged tools pin-verified (PINS checked on casper at
preflight): `w6a_workload.py` `6b142a96…` (W18-B pin), new `w27b_stagger.py` `a99c0527…`
(fork adding `--stagger-ms` / `--event-gated` + `t_send_rel`/`t_first_event_rel` receipts; all
w6a gates kept; selftest PASS 8 groups), arm-C deck `46d72f31…` (live deck bytes, exactly one
field `prefill_capacity 4096→8192`, JSON-diff-verified) + drop-in `94fe09b3…`. Cut texts reused:
1025 = W22-A pin `f76e7bf6…`, 2049 = W23-A pin `5aba17b1…`; both re-verified exact on the live
instance before their arms (`usage.prompt_tokens` == D, 4/4, accept-only-==).

## Results

Per-round fingerprint = session-sorted tuple of `sha256(content + NUL + reasoning)`; fp tables
`w22a_fp_table.py` `e82ad37c…` (per arm: `records/w27b-table-*.md`), cross-arm family map
`records/w27b-family-map.{json,md}`.

| arm | submission | depth | N | valid | distinct FP | repertoire | truncated session(s) |
|---|---|---|---|---|---|---|---|
| A | concurrent | 1025 | 6 | 6 | **3** | [2,2,2] | r1 s0, r2 s1, r3 s3, r4 s1, r5 s3, r6 s0 (s2 never) |
| B1 | stagger 250 ms | 1025 | 6 | 6 | **1** | [6] | **s3 every round** |
| B2 | stagger 1000 ms | 1025 | 6 | 6 | **1** | [6] | **s3 every round** |
| B3 | event-gated | 1025 | 4 | 4 | **1** | [4] | s0/s1/s2 ≠ any control family; s3 == control full-span |
| C1 | concurrent, prefill 8192 | 1025 | 6 | 6 | **1** | [6] | none (4100 ≤ 8192) |
| C2 | concurrent, prefill 8192 | 2049 | 4 | 4 | **4** | [1,1,1,1] | r1 s3, r2 s0, r3 s1, r4 s2 |

Control A reproduces the premise (`nondeterministic-observed`; 3 fps this window vs W22-A's 4 —
the rotation repertoire varies across restart sets, s2 simply never drew last here).

**Bit-identity receipts (the decisive ones):**
- B1 and B2: s3's sha == the control's s3 **truncated**-family sha `626ab98305e1…` in every
  round; s0/s1/s2 == the control's **full-span** families (`ad60636f…`, `16c21b81…`, `b72e9333…`).
  Ordered submission does not merely stabilise the outcome — it reproduces the control's own
  truncated-round numerics, with the truncation pinned to the **last-arriving** session.
- Arrival receipts: B1 `t_send_rel` = [0.0002, 0.2515, 0.5025, 0.7539]; B2 = [0.0004, 1.0019,
  2.0027, 3.0038]; yet in **both** arms all four `t_first_event_rel` ≈ 6.107-6.111 s — the server
  batches staggered admissions into **one** prefill epoch; the truncated span is the last
  admission regardless of spread (250 ms vs 3 s makes no difference).
- B3 tool defect (recorded, receipts in `records/w27b-verdict-20261217.json`): the gate waits on
  the first SSE data line, which precedes the first generated token by 0.25-0.8 s (s1: first
  event +0.249 s after send, first token +1.004 s) — so B3 achieved ~250 ms **admission**
  spacing, not first-token spacing. Its outcome is deterministic (1 fp / 4) but a **different,
  stable factorisation**: s0/s1/s2 land in a third family absent from every control family, s3 ==
  control full-span. Mechanism not instrumented here (W27-A lane); it does not bear on the
  B1/B2 verdict.
- C1: registration **accepted** `prefill_capacity: 8192` (W25-B range question answered: the
  deck field validates); needle `391` ok; all 4 sessions == control full-span families, 1 fp.
- C2: `8196 > 8192` overrun → nondet with a full 4-way rotation in 4 restarts; each session shows
  3 full-span + 1 truncated round. Cut-verify 2049 exact 4/4 on this instance.

## Interpretation

1. **H_arrival (truncation choice = arrival-order race) is SUPPORTED (`tested`)**: fixing the
   submission order (stagger 250 ms or 1 s) fixes the truncated span — always the last-arriving
   session, with bit-identical numerics to the concurrent control's truncated rounds. The
   concurrent control's rotation (this window: s0,s1,s3,s1,s3,s0; W22-A: 4 fps; W26-A: s2/s0) is
   the race drawing a different "last admission" each restart.
2. **H_notarrival (plan/index order or engine-internal race downstream of admission) is REFUTED**
   for the 250 ms / 1 s regimes: ordered arrival changes the outcome, so the choice is not fixed
   by plan order. The race window is at or before admission batching — a 3 s spread still batches
   into one epoch, so the ordering that matters is **admission order within the batch window**,
   not sub-millisecond HTTP arrival.
3. **Boundary = prefill_capacity under full occupancy, confirmed at 8192** (`tested`): C1 det
   (no overrun) / C2 nondet (overrun) on the 8192 deck extends W25-A's 4096 result — the epoch
   budget that governs truncation is the deck's `prefill_capacity`, and the deck field accepts it
   at registration (one attempt, no memory incident; sessions were 1-2k tokens).
4. **New fact for W27-A**: the truncation target under fixed admission order is the LAST
   admission (greedy fill in arrival order: 3×1025 = 3075, remainder 1021 → the 4th is shorted),
   and the batch window is ≥3 s wide (B2's spread still batched). The event-gated arm's distinct
   stable factorisation shows batch *composition* (not just order) can change the epoch structure —
   worth logit-level follow-up.

## Restore

Driver restore reinstalled the production drop-in from the pin-verified backup
(`7c5804bf…` re-checked), `daemon-reload` + restart; the 8192 deck file remains at its new path
(unreferenced). End state: on-card `w20d-restore-verify.sh` `b8a4e2a2…` → **VERIFY_FAILS=0**
(`records/casper-records/restore-verify.txt`, `pins-after.txt` 9/9); independent venus read-back
(separate ssh, `records/venus-readback.txt`): **9/9 pins == production** (`534f6e73 3a111c8a
ebe653e0 a390abcf 5133094f 00c66e64 / 7581042b 7c5804bf 4aa49897`), unit active, exactly one
loom-serve (PID 2825171 == ExecMainPID, live deck), ddir exactly `10-variant.conf
20-stop-timeout.conf`, `/v1/models` = inkling-4x192k-agent ready, needle `391`, qwen35
inactive/disabled, no w27b reference in the drop-in. Window dir left on casper at
`/home/austinsr/w27b-20261217T044924Z`.

## What did not work / could not determine

- B3's gate semantics (first data line ≠ first token) — recorded above with receipts; a
  first-token gate would need a different event predicate, not attempted (window budget).
- B3's third-family mechanism: not_attempted here (logit-level, W27-A lane).
- Whether s2 can ever draw last under concurrency in a short window: this window's 6 restarts
  never truncated s2 (W22-A did) — restart-to-restart repertoire variance, `tested` as observed.

## Friction

**Unclear directions:** (1) "wait for first event" as an ordering gate is ambiguous on this
service — the first SSE data line is an admission/role event ~0.25-0.8 s before the first token;
the PLAN pre-registered the intent ("first token"), the tool implemented the literal first data
line. Recorded as a tool defect rather than silently reinterpreting.
**Surprising defaults:** (1) The server batches admissions up to ≥3 s apart into one prefill
epoch (B2 receipts) — a client-side stagger of seconds does not split the batch, it only fixes
the order inside it. (2) `prefill_capacity: 8192` registers and serves without memory incident
at 1-2k-token sessions. (3) ssh behind `nohup … &` still hangs to timeout (rc=124, fourth
occurrence across lanes) — harmless here (PID printed, window ran) but it costs a poll cycle.
**Missing tooling:** none — the W22-A/W25-A stage kit (workload, poll, restore-verify, fp table)
covered everything; the only new tool was the stagger fork.

## Pre-existing findings

1. W26-A friction (ssh-hangs-behind-nohup) reproduced (4th occurrence).
2. W25-B's open question "does the deck validate prefill_capacity beyond the @llm.tokens
   catalog range?" — answered here: 8192 accepted at registration (`tested`).
3. W22-A's 4-fps control repertoire is not stable across windows (3 fps here) — any future claim
   of the form "exactly 4 fingerprints" needs per-window re-derivation.
4. W25-A boundary result (4096) now has a second point at 8192 — the boundary law is
   `prefill_capacity`, not a program constant.