# REPORT — Lane W10-A (implement-qwen4): deploy combined candidate 534f6e73… to casper production

Date: 2026-12-15. Deploy 20:47:19Z → verify 20:47:36Z; soak 20:48:00Z → 20:49:16Z (UTC).
Host: casper (192.168.4.15), GPU 1 / `loom-serve-gfx12` only. Pre-registered in `DEPLOY.md`
(sha `0bca0ec6…`, frozen before any casper mutation). No rollback needed; none triggered.

## Pre-deploy state (read back before any mutation)

- program `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224` (rows 2-19),
  prepare `3a111c8a…`, drop-in `7c5804bf…`, deck `ab5de9d3…` (`draft_depth 2`), model
  `inkling-4x192k-agent`, unit active, MainPID 2489649, NRestarts 0, page faults 87,
  no stray `.new` — driver P0 preflight, `evidence/deploy-driver.log` first line. Candidate
  `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` (84,701 lines,
  5,904,465 B) verified on venus and again on casper pre-install.
- Read-only observation (not touched): `loom-serve-qwen35` (GPU 0, :8081) **already inactive
  since 2026-12-04 07:31:44**; `casper-gpu-api` active; not ours to restore — finding 1 below.
- **Drafter preflight (ledger rule 2, draft_depth 2): PASS, exit 0, no advisories**
  (`evidence/drafter_preflight_candidate.json` sha `021d342e…`; inputs: storage.loom `5133094f…`
  = row-17 pin, control.loom `ebe653e0…` = row-11 pin, deck `ab5de9d3…`).
- **Gate honesty (DEPLOY.md §2 + ledger row 20):** proven (`tested`) = W8-A draft0 PASS (16/16,
  median rT 0.9807); W9-A production-deck draft2 PASS (14/16, median rT 0.9906, bar met);
  content-level equivalence GATE_PASS both decks (draft2 t=1: 81.4 % accepted drafts). NOT run =
  formal docs/23 L1/L2 ladder; **L2 KL NOT run** — AGENTS §1 deviation authorized by the brief,
  stated in the ledger row.

## Install + verification (`bin/deploy_w10a.sh` as-executed sha `43f6789a…`)

Driver line: `P0 preflight OK (all pins) → P1 backup OK → P2 install OK → P3 ready after 20s →
P4 verify OK — [w10a 2026-12-15T20:47:36Z] DEPLOY_OK` (`evidence/deploy-driver.log`).

- Backup `/home/austinsr/deploy/llm.loom.pre-w10acombined.20261215T204719Z` = `113c95b7…` +
  `.sha256` sidecar (`sha256sum -c` OK at backup, re-verified after soak); install `.new` + sha
  verify + atomic `mv` + read-back `534f6e73…`; restart = recovery pattern stop → reset-failed →
  start, `ready` in 20 s. Verify: program `534f6e73…`; prepare `3a111c8a…` unchanged;
  drop-in/deck unchanged; `/v1/models` = `inkling-4x192k-agent`; completion HTTP 200 with text
  (`evidence/casper-work/deploy_receipt.json` verdict `DEPLOY_OK`); VRAM 20,966,731,776 →
  20,761,288,704 B; page faults 87 → 87; MainPID 2489649 → 2492704. Independent post-soak
  read-back from venus: same shas, active, MainPID 2492704, NRestarts 0, `registration: ready`,
  faults 87, no stray `.new`.

## Soak (trap 23, `bin/soak_w10a.sh` sha `e70174e4…`) — **SOAK_PASS**

Two consecutive 4×33K/256/T=0/seed-7 rounds, same server session (MainPID 2492704 unchanged),
distinct salts at the FRONT (`a50aa49b9ac5`, `116304e10538`): harness `w6a_workload.py`
`6b142a96…` REFUSES runs with `cached_tokens > 0`, so identical prompts twice in one session
would have been refused warm in round 2; salt-at-front (row 18/19 precedent) made both cold.

| round | prompt sha | sessions | tok/sess | cached | TTFT s | decode_s sum | agg tok/s | needle | faults Δ |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `41fc6470…` | 4/4 | 256 ×4 | 0 ×4 | ~30.9 | **25.440 s** | **160.38** | 391 (200) | 0 |
| 2 | `e93eed6f…` | 4/4 | 256 ×4 | 0 ×4 | ~31.2 | **24.864 s** | **164.09** | 391 (200) | 0 |

Pre-registered gates (DEPLOY.md §5): S1 4/4 × 256 tok both rounds — PASS (harness-enforced);
S2 models + needle `391` + ready after each — PASS; S3a dsum ≤ 25.79 s (W9-A arm-A median 25.28
+ 2 %) — PASS; S3b agg ≥ 158.0 — PASS; S4 page-fault Δ ≤ 0 — PASS (87→87); S5 MainPID stable,
final sha `534f6e73…`, no stray `.new`, ready — PASS.

**No-regression reading, honestly:** round 1 dsum 25.440 s is +0.6 % over arm-A median 25.28 s
(within the pre-registered 2 %; round-1 agg 160.38 below arm-A's agg median 161.4, above the
158.0 floor); round 2 (24.864 s / 164.09) beats arm A's median; window arm-B medians 25.04 s /
162.9 tok/s — the rounds straddle them. W9-A: 16 cycles, fresh restart per slot; soak: 2 rounds,
one session — same harness, prompts (salted), bounds.

## Ledger

- `lean-kernel:docs/34-DEPLOYMENT-LEDGER.md`: **row 20** added (2026-12-15 20:47 UTC,
  `113c95b7…` → `534f6e73…` full sha + size, prepare unchanged, evidence paths, rollback file,
  soak record, explicit "L2 KL NOT run / L1-L2 ladder not run" gate note with the AGENTS §1
  deviation); `LEDGER-LIVE` anchor → `program=534f6e73…`. `lean-kernel:AGENTS.md` §2
  deployed-program row → full new hash (checker parses this row); `inkling:AGENTS.md` row
  re-pointed at the ledger (local copy `tmp/reproduce/live/llm.loom` deliberately NOT re-pinned —
  sha-checked campaign input).
- `lean-kernel:docs/20-DEPLOYED-KERNEL-INDEX.md` regenerated via `scripts/kernel-index.sh`:
  166 defs / 155 launched / 7,863 launch sites (was 164 / 157 / 8,239).
- Gates: `deploy-ledger-check.sh` **PASS rc=0** (host == anchor == AGENTS §2; serving anchor
  intact); `docs-index.py --check` **OK** (54 docs); `doc-staleness-check.sh` **PASS rc=0** (after
  re-writing row 20's bare evidence tokens as `loom-optimized:`-prefixed paths);
  `loom-optimized:gate/check.sh` **rc=0 "no blocking defect"** (5 pre-existing REVIEW_REQUIRED +
  5 WAIVED, none from this lane); `cpu-only-check.sh` **GATE: PASS_PUBLIC** (receipt
  `evidence/cpu-only-gate-receipt.json` 2026-12-15T20:58:10Z — all core sections PASS; only
  pre-existing `redaction` skipped; log `evidence/cpu-only-check.log`). No git commit in any tree.

## Rollback readiness

- File `/home/austinsr/deploy/llm.loom.pre-w10acombined.20261215T204719Z` (sha `113c95b7…`,
  sidecar verified at backup and after soak); kept, not consumed (ledger convention).
- Procedure: `bash /home/austinsr/wt/w10a-deploy/work/rollback_w10a.sh
  /home/austinsr/deploy/llm.loom.pre-w10acombined.20261215T204719Z` — restore via `.new` + sha
  verify + `mv`, recovery restart, poll ready ≤ 900 s, verify `113c95b7…` + models + completion,
  write `rollback_receipt.json`; auto-invoked by both drivers on any failure (armed, never fired);
  command also in ledger row 20's rollback cell.

## What could not be determined here

- Day-to-day replication of the −0.94 % gain (single window; the soak is liveness/no-regression);
  per-fusion attribution (no own FK1-lite/FK3-sound windows — W8-A §9); content equivalence at
  ≥8k depth / logprob-level (instrument limits, unchanged from W9-A).

## Friction

Unclear directions: the brief's restart form ("stop/start? use the casper recovery pattern…") was
a question; used stop → reset-failed → start unconditionally (superset of plain restart).
Surprising defaults: (a) `w6a_workload.py` refuses `cached_tokens > 0` — salt-at-front is
load-bearing (see soak). (b) `rocm-smi` exits nonzero on casper with valid output; under
`pipefail` the `|| echo "?"` fallback appended a stray `?` to the deploy receipt's VRAM field
(cosmetic; fixed before the soak; as-executed script preserved in evidence). (c)
`doc-staleness-check.sh` treats bare backticked filenames in ledger rows as path claims — row 20
failed 3× until prefixed; undocumented in "Updating the ledger".
Missing tooling: none — every step used existing pinned tooling.

## Pre-existing findings (max 5)

1. **`loom-serve-qwen35` (casper GPU 0, :8081) inactive (dead, disabled) since 2026-12-04
   07:31:44** — `lean-kernel:AGENTS.md` §1 / `docs/34` describe it as running; state: open, not
   ours to restart (GPU 0 boundary); co-tenant-contention reasoning is stale.
2. `rocm-smi -d 1` exits nonzero on casper with valid output; `pipefail` pipelines consuming it
   degrade silently — fixed here; other lanes may carry the latent bug.
3. `docs/34` "Updating the ledger" omits doc-staleness bare-filename parsing; bare evidence
   filenames in a row fail the gate — state: open, hit once here.
4. `inkling:tmp/reproduce/live/llm.loom` is "local copy of the deployed program" but also a
   sha-pinned campaign input (`tools/c2/kl-control-20261129/setup_klcontrol.sh`); re-pinning at
   deploy time breaks those records — standing hazard (row now says so).
5. W9-A acceptance-clause vacuity (0/32,512 both arms at 4×33K): "no acceptance regression" could
   not fire here either — unchanged from W9-A §4.