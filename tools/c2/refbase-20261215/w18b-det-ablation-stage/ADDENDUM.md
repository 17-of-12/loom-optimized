# ADDENDUM to W17-C PLAN.md — W18-B determinism-ablation staging audit (2026-12-16/17)

Lane W18-B (implement-qwen4), card-free on venus. This addendum resolves the deck facts the PLAN
left open (§2 item 2), records the W18-A live-deck change against the PLAN's pins, and lists the
plan defects found with their fixes. It changes **no pre-registered rule**; every fix is a
staging/preflight requirement or a recorded correction of a citation. The companion RUN-SHEET.md
has the window commands. Receipts: `evidence/selftest-receipts.txt`, `evidence/staged-shas.txt`.

---

## A. Deck facts — read back from casper files (read-only ssh, 2026-12-16/17)

Read via `ssh austinsr@192.168.4.15 'sha256sum …; python3 -c …json…'` on the files themselves;
full paste in the dispatch report. Fields below are from the read-back, not from memory.

| deck | sha256 | draft_depth | prefill_capacity | prefix_cache_capacity | other deltas |
|---|---|---:|---:|---:|---|
| **live** `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` (served now) | `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e` | **0** | **4096** | 2 | name `inkling-4x192k-agent`, max_tokens 8192, admission_overtakes 0, rows/max_sessions 4, ctx 196608 |
| PLAN §1 pin, now a **backup** `/home/austinsr/deploy/deploy-inkling-4x192k-agent.json.pre-w18adraft0.20261216T192239Z` | `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` | 2 | **4096** | 2 | identical except draft_depth |
| W15-A chat-control deck `/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft0.json` | `50b7453cb4e59af4a7ce0de30616a3fc03b88d9ab8e6884e4d2fe06ac0891516` | 0 | **4096** | 2 | name `inkling-fp8-4x192k`, max_tokens 32768, **no** admission_overtakes |
| W15-A sequence KL deck `w15a-gates-window/bin/deploy-w15a-kl.json` (venus copy, sha `ac22c028…`) | — | (field absent) | **512** | (field absent) | `kind: sequence`, context 8192 |
| W17-A arm decks (`w17a-draft-ab/records/pins.json`) | prod `ab5de9d3…`, d0 `7581042b…` | 2 / 0 | 4096 / 4096 | 2 / 2 | program constant `534f6e73…` |

**Resolutions of the open items:**

1. **W15-A's chat rounds ran `prefill_capacity 4096`, not 512.** W16-B REPORT.md:25's citation
   ("W15-A's *chat* rounds ran prefill_capacity 512 — deploy-w15a-kl.json read-back") is
   **refuted**: `deploy-w15a-kl.json` is the sequence-service KL deck (`kind: sequence`,
   context 8192, prefill 512 — read back above); W15-A's fingerprint control ran
   `window.sh arm-prod` on `deploy-fp8-4x192k-big.draft0.json`, whose own read-back is 4096.
   The PLAN §2 table's "not recorded in this refbase" cell is now **4096**.
2. **Fork-gate behavior (gate = span length < 1024, W6-B; `g_ink_swa_fork_copy_all` gate
   `llm.loom:21107-21112`):** all four *text* decks have prefill_capacity 4096 ⇒ COW spans
   4096 ≥ 1024 ⇒ **the gate has no trigger surface on the chat path for any of them** (W16-B's
   residual schedule-dependent case — a pin landing immediately before the final 622-token chunk
   or first decode step — is the only exception, unchanged). W16-B's claim that "the two chat
   regimes have opposite gate behavior" is **wrong** (both 4096). The 512 deck is a different
   service shape (sequence) whose receipts (`diff_slot 0/207`, no rotation) show the fork path was
   never exercised there; it has no bearing on the chat fork gate.
3. **The PLAN §1 production-deck pin is stale at the live path.** W18-A deployed
   `7581042b…` (draft_depth 0) over `ab5de9d3…` at 2026-12-16T19:22Z (receipt:
   `w18a-deck-deploy/evidence/casper-work/deploy_receipt.json`, deploy-driver.log P1/P2/P4) and
   its backup holds the draft2 deck at the path above (sha re-verified in this audit). Live state
   re-read at audit time: unit `loom-serve-gfx12` active, drop-in dir exactly
   `10-variant.conf` + `20-stop-timeout.conf`, `/v1/models` = `[inkling-4x192k-agent]` ready,
   `llm.loom` = `534f6e73…`.
4. **`prefix_cache_capacity: 0` is valid and honoured — prior in-band evidence exists, but not on
   this program/host.** `tools/c2/apu-determinism-20261203/RESULTS.md:21` ("verified in-band") and
   its `results/records.jsonl` preflight row: deck `inkling-apu-pool64-cap0.json`, read-back
   `"prefix_cache_capacity": 0`, telemetry `prefix_cache_endpoints: 0.0`, `pass: true`
   (strix-play, program `4632583b…`). The explicit-field bypass of `iree_min(2,…)` is source-traced
   in `tools/c2/engine-probes/probe1b-NOTES.md:118-119` (`configuration.c:443`,
   `cache_select` explicit path) and measured at cap 8 (probe 1c). Cap 0 has **never run on casper
   gfx12 with program `534f6e73…`** — the PLAN's canary and served-deck read-back stay mandatory;
   defect D3 adds the missing failure path (deck rejected at registration).

## B. Plan defects found (fixes are preflight/staging requirements; no rule changes)

- **D1 — stale live-deck pin + ownership conflict (critical).** PLAN §1 pins arm A's deck at
  `ab5de9d3…` at the live path; W18-A replaced it (`7581042b…`, draft0) and owns that path.
  **Fix:** the window never writes `/home/austinsr/draft195/arm-docs/`. Decks are served via the
  W15-A `start_arm` drop-in pattern from sha-pinned staged copies (RUN-SHEET §1-§3). Arm A's deck
  is a **recorded preflight choice** between the two staged candidates — `ab5de9d3…` (draft2, the
  PLAN pin verbatim; defect reproduces per W9-A draft2-acceptance-0) or `7581042b…` (draft0, the
  current live production; closest to the W15-A baseline deck) — recorded in `preflight.json`
  **with the number that forced it, before round 1** (PLAN §10 deviation rule). The decision rule
  is unchanged; W16-B acceptance (i) (arm A must reproduce ≥ the W15-A defect level) is the
  invalidation guard either way. Restore obligations are redefined against the **pre-window live
  state** (D1b): drop-in dir back to its pre-window listing, live deck path untouched, program at
  `534f6e73…`.
- **D2 — W16-B's 512 mis-citation propagated into the fork-gate argument.** Resolved in §A.2;
  the window record must carry the corrected table (§A) so the next lane does not repeat it.
- **D3 — cap-0 failure path incomplete.** The PLAN's canary catches "0 not honoured"
  (`CAP0_NOT_HONOURED`) but not "0 rejected at parse/registration" (parser is strict —
  `prod-deck.json` notes). **Fix:** a registration failure after installing the cap-0 deck is a
  named stop `DECK_REJECTED_CAP0` → restore drop-in dir + program pins, report `refuted` for the
  cap-0 drop-in premise; do not reinterpret, do not retry with cap 1.
- **D4 — round directory creation.** `window.sh` never creates `$WORK/fp`/`$WORK/s1` and
  `w6a_workload.py` does not create the `--out` parent (no `makedirs`); W15-A's 32 rounds wrote
  fine only because the dirs existed at run time. **Fix:** the round loop does
  `mkdir -p "$WORK/<arm>"` before round 1 (RUN-SHEET §3).
- **D5 — depth-scan probe search cannot run in preflight.** PLAN §5 places the ±2-token binary
  search "during preflight", but the search needs a *running service on the arm's deck* (usage
  read-back), and preflight runs before any arm starts; the live service serves W18-A's deck.
  **Fix:** the search runs inside each arm's window after arm start, before that arm's scan rounds
  (probe log recorded; scan prompt files sha-pinned before any scan round — PLAN requirement kept).
  Search probes are 1-token completions; cache warming they cause is cleared by the per-round
  restart and cannot contaminate a round (restart-per-round + `cached_tokens == 0` validity gate).
- **D6 — the pre-registered scorers cannot see scan rounds.** `fingerprint_gate.py` and
  `ablation_decision.py` hard-code `PROMPT_SHAPE (30000, 34000)`, so 8,183/15,990/4,090-4,100
  rounds are INVALID to them by construction; `ablation_decision.py --scan` would report
  `valid 0` for every scan. **Fix:** scan rounds are scored by the new descriptive
  `bin/scan_score.py` (this lane, selftest 3/3, sha in `evidence/staged-shas.txt`), which computes
  **no verdict** (PLAN §5: the scan "cannot override the binary verdict"). `ablation_decision.py`
  is run **without** `--scan` for the verdict; the pre-registered scorer is not edited.
- **D7 — S1 cross-window fingerprint value is not a gate.** W15-A's S1 fingerprint
  `4a06f06d6ac6…` (verified stable across its 6 rounds, `records/s1-rounds/`) was measured on deck
  `50b7453c…` (`inkling-fp8-4x192k`, max_tokens 32768). The window's S1 runs on the window's deckA;
  deck deltas make equality with `4a06f06d…` unguaranteed. **Fix:** the S1 acceptance is
  **cross-program identity within the window** (production vs patched, same deck: per-session
  4-tuples of `sha256(content+NUL+reason)` must match exactly; mismatch stops the window).
  `4a06f06d…` is recorded as a cross-window reference only.
- **D8 — timing anchors.** W15-A's measured 26.4 min / 32 rounds ≈ **49.6 s/round** incl. restart
  + registration (window-stdout-final.log 14:29:31→14:55:56) — the PLAN's 43 s anchor is
  optimistic, the 106 s tier-scaled anchor conservative; the round-1 timing gate (> 320 s ⇒ stop,
  report `timeout` with the number) is unchanged and remains the authority.

## C. Open items unchanged by this audit

- **SDK binary vs source checkout** (deployed `17.11.7718286333-1` vs traced
  `17.11.7688725750-1`): stays open until receipt B (sequence-tap checkpoint-restore window,
  PLAN §7). Nothing in this audit touches it.
- **Deck arms re-read at window time** (task fact 3): recorded as RUN-SHEET preflight step P4 —
  the live deck sha is read back and recorded whatever arm A's choice is, and the cap-0 drop-in is
  built from the *chosen* arm-A deck at staging time (both candidates pre-built here, D1).
