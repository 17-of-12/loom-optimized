# W18-A — deploy the draft_depth 0 deck to casper production (SHIP from W17-A)

Date: 2026-12-16 (UTC). Lane W18-A (implement-qwen4), the only lane touching casper this round.
Pre-registration: `DEPLOY.md` (frozen before any casper mutation; sha `3b8e1330…` in
`evidence/local_shas.txt`). Drivers: `bin/{deploy,rollback,soak}_w18a.sh` (executed copies pulled
back to `evidence/casper-work/`). Host: casper (192.168.4.15), GPU 1, unit `loom-serve-gfx12`.

## Pre-deploy state (read back 2026-12-16 19:19-19:22 UTC, P0 in the driver log)

- program `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`, prepare
  `3a111c8a…`, drop-in `7c5804bf…`, model.json `00c66e64…` — all as pinned in the brief.
- live deck `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` =
  `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` (draft_depth 2).
- `systemctl cat loom-serve-gfx12`: the drop-in `--model=` line points at that **path** — the deck is
  NOT embedded in the drop-in, so the change is a file-content swap at the live path; drop-in stays
  `7c5804bf…`.
- Candidate: W17-A's d0 deck `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e`
  (2,002 B) — verified to equal the prod deck with only `draft_depth` changed; the diff is exactly
  one line (`15c15 < "draft_depth": 2, --- > "draft_depth": 0,`, re-verified on casper at P0,
  "exactly 2 diff lines" gate). No new deck was created.
- Unit active (MainPID 2686021, NRestarts 0), model id `inkling-4x192k-agent`, page faults 85
  (W17-A's restore baseline, re-read not assumed), no stray `.new`.
- Drafter preflight at the d0 deck (`evidence/drafter_preflight_d0deck.json` sha `742bdb43…`):
  **PASS (advisory)** — the documented draft_depth-0 verdict; run on venus against program
  `534f6e73…` + the live package's storage/control (shas re-verified equal to casper's).

## Install + verify (deploy_w18a.sh, driver log sha `3f4b82b9…`)

    P0 preflight OK (all pins above; candidate diff = draft_depth line only)
    P1 backup OK: /home/austinsr/deploy/deploy-inkling-4x192k-agent.json.pre-w18adraft0.20261216T192239Z
       = ab5de9d3… (+ sidecar, sha256sum -c OK)
    P2 install OK: live deck = 7581042b… (draft_depth 0)   [.new + sha verify + atomic mv]
    P3 ready after 20s (recovery restart: stop -> reset-failed -> start)
    P4 verify OK: program 534f6e73… unchanged, prepare unchanged, drop-in unchanged,
       deck 7581042b…, model inkling-4x192k-agent, completion 200 'The user asks: "Reply with
       the single word' (reasoning head, non-empty), faults 85, MainPID 2686021 -> 2694861

**Driver defect, recorded (fail-closed worked as designed):** the first run passed P0-P4 but its
receipt write died on a `sys.argv[1:12]` slice (12 args, expected 12 unpacked names) — ValueError,
rc 1. Auto-rollback did NOT fire (correctly: it arms on `fail()` after the live deck changed, and
the deploy was healthy); no mutation followed the error. Receipt regenerated from that run's driver
log exact values (`evidence/casper-work/deploy_receipt.json`, flag
`regenerated_from_driver_log: true`); script fixed (`[1:13]` + note) and re-uploaded; the executed
run differs from the executed-then-fixed script only in that slice and the note (P0-P4 identical).

**Independent post-soak read-back from venus (read-only, pasted):**

    534f6e73…  llm.loom            3a111c8a…  prepare.loom        00c66e64…  model.json
    7581042b…  live deck           7c5804bf…  drop-in             ab5de9d3…  backup file
    unit active, NRestarts 0, MainPID 2694861; model inkling-4x192k-agent; registration ready;
    no stray .new; dmesg page faults 85; deck fields: name inkling-4x192k-agent, draft_depth 0,
    rows 4, ctx 196608, max_tokens 8192, prefix_cache_capacity 2, admission_overtakes 0.

## Soak (soak_w18a.sh — trap 23, SOAK_PASS; receipt `evidence/casper-work/soak.json` sha `cd590e18…`)

Two consecutive 4×33K/256/T=0/seed-7 cold rounds, same server session, salts at the FRONT
(`e61f39b180a3`, `fa0a796c74b7`; `cached_tokens` 0 in all 8 sessions, harness refuses warm runs):

| round | decode_time_sum | bound S3a ≤ 25.63 | aggregate tok/s | bound S3b ≥ 155.0 | sessions | needle | reg |
|---|---|---|---|---|---|---|---|
| 1 | **22.518 s** | pass | **181.19** | pass | 4/4 × 256 tok | `391` 200 | ready |
| 2 | **24.862 s** | pass | **164.10** | pass | 4/4 × 256 tok | `391` 200 | ready |

- Pre-deploy baseline (W17-A arm A, draft2, same program/workload): dsum median 25.128 s, agg
  median 162.37 tok/s. **Both rounds at or above the arm-A median; no regression.** Round 1 is
  faster than the W17-A arm-B (draft0) dsum median 24.3445 s; round 2 (24.862) sits inside the
  arm-B spread [24.064, 25.001]. The published gain figure remains W17-A's 16-pair median rT
  0.9730 (+2.7 %); this 2-round soak confirms no-regression and direction, not the magnitude
  (round-to-round decode spread 5.63 vs 6.22 s/session ≈ 10 %, wider than either A/B arm's spread).
- S4: page faults **85 → 85** (delta 0, trap 46 clean). S5: MainPID **2694861 unchanged** across
  both rounds, NRestarts 0; final deck sha `7581042b…`, program `534f6e73…`, no stray `.new`,
  registration ready. VRAM 19,948,244,992 B post-restart → 26,997,284,864 B post-soak.
- Drafting off at the service level (observation, `/metrics`): after 2,048 generated tokens
  `draft_proposed_tokens` **0**, `draft_accepted_inputs` **0** — under draft2 rows=4 the same shape
  proposed 32,512 per 1,024 generated (W17-A). Trap 45's retention signature cannot occur at depth
  0 by construction (W4-A: 0.01 GiB); the 4×60K burst gate is written for *enabling* drafting.

## Ledger / AGENTS / gates

- `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` **row 21** added (from/to deck shas, W17-A/W17-B
  pointers, gate honesty, the driver defect, soak record, rollback file) + `LEDGER-SERVING` anchor
  refreshed to `sha=7581042b…` + the 2026-12-02 snapshot blockquote and the 2026-12-13 correction
  paragraph now point at row 21. Commit **a7dba71**.
- `lean-kernel:AGENTS.md` §1 live-deck row → `7581042b…`, `draft_depth 0`, reason W17-A/W17-B;
  the model-geometry trap's "casper's live deck runs draft_depth 2" clause updated the same way.
  Same commit a7dba71. `docs/INDEX.md` regenerated + committed **cd95800** (committer-date column).
- Gates (all green, read-backs pasted in `evidence/cpu-only-check.log` sha `8db6b4bc…` and
  `evidence/cpu-only-gate-receipt.json`):
  - `scripts/deploy-ledger-check.sh` → `ledger check OK` incl. `serving config matches docs/34
    LEDGER-SERVING anchor (deploy-inkling-4x192k-agent.json)` (live deck sha checked on casper).
  - `scripts/doc-staleness-check.sh` → OK after fixing 4 bare relative paths in row 21 to
    `loom-optimized:`-qualified (the gate caught them; fixed before commit).
  - `scripts/docs-index.py --check` → `docs/INDEX.md matches the regeneration (54 docs)`.
  - `./scripts/cpu-only-check.sh` → **GATE: PASS_PUBLIC** (receipt
    `lean-kernel:tmp/gate-receipt.json`, copied to evidence).
- No git commit in loom-optimized (task instruction); records committed-ready per §3 layout.
  lean-kernel commits are explicit-paths only (NOTES.md, another agent's untracked file, untouched).

## Rollback (armed, not needed)

- File: casper `/home/austinsr/deploy/deploy-inkling-4x192k-agent.json.pre-w18adraft0.20261216T192239Z`
  (sha `ab5de9d3…` = rows 13-20's deck, `.sha256` sidecar, `sha256sum -c` OK at backup and
  re-verified post-soak). Script: `bash /home/austinsr/wt/w18a-deck-deploy/work/rollback_w18a.sh
  <that file>` — restore via `.new` + sha verify + `mv`, recovery restart, verify `ab5de9d3…` +
  models + completion + program/prepare/drop-in untouched, write receipt; the deploy/soak drivers
  invoke it automatically on any gate failure. No gate failed; no rollback occurred.

## Friction

Unclear directions: the brief said the W17-A d0 deck lives "under w17a-draft-ab/ records/bin" —
it is not in the local tree at all (records/ and bin/ hold scripts/JSON only); the deck exists only
on casper (`…/arm-docs/deploy-inkling-4x192k-agent.draft0.json`). I proceeded from the casper copy
after re-reading it to venus and verifying the one-line diff; a local copy of the deployed deck
contents would save the next window this lookup.
Surprising defaults: `doc-staleness-check.sh` exits 1 on FAIL but my first run piped through `tail`,
so `$?` showed tail's 0 — a gate can look green through a pipe; run gate scripts unpiped or check
PIPESTATUS. Also `docs-index.py --check` passes on uncommitted edits (modified column = committer
date), so INDEX only moves after the commit — the W10-A two-commit order is load-bearing.
Missing tooling: no idempotent deploy driver — a re-run of deploy_w18a.sh after a successful
install fails P0 (deck already at target sha) instead of recognizing "already deployed"; harmless
here, but a `--if-already-deployed` exit-0 path would make re-runs safe.

## Pre-existing findings (max 5)

- The ledger's 2026-12-02 serving snapshot table (docs/34, "value at 2026-12-02 17:10 UTC") still
  describes `deploy-fp8-4x192k-big.draft0.json` / model id `inkling-fp8-4x192k`; only the blockquote
  + anchor carry the live state — three generations of deck history now live in annotations around
  one stale table. — docs/34 — annotated, not restructured.
- `draft_proposed_tokens` semantics are undocumented: W17-A arm B (draft0) read proposed=1024
  (= generated) for its 4×256 slots, while today's draft0 service reads 0 after 2,048 generated
  tokens; the two instruments may count different things. — /metrics vs w17a acceptance.py records —
  unresolved, not load-bearing here (accepted 0 either way).
- The first W18-A driver run left the service healthy but rc 1 (receipt write); any automation
  above this lane that gates on driver rc would have seen a false failure. — bin/deploy_w18a.sh
  history — fixed in the committed script; receipts now carry the regeneration flag.
- W17-A's arm-B drop-in (`b4cc82ed…`, retargeted `--model=` to the sibling d0 deck) is now
  redundant: the live path holds d0 content and the sibling file is identical to it. — casper
  `/home/austinsr/wt/w17a-draft-ab/work/dropins/` + `…/arm-docs/*.draft0.json` — left in place
  (W17-A's pinned artifacts), noted as inert.
- `NOTES.md` sits untracked in lean-kernel root (not this lane's file); explicit-path commits
  worked around it. — lean-kernel — untracked, untouched.