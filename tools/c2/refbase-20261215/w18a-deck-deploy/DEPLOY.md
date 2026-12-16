# DEPLOY.md — Lane W18-A: deploy the draft_depth 0 deck to casper production (PRE-REGISTERED)

Frozen before any casper mutation beyond read-only reads. Date: 2026-12-16 (UTC).
Driver: `bin/deploy_w18a.sh` (backup + install + verify, auto-rollback on any failure),
`bin/soak_w18a.sh` (trap-23 soak), `bin/rollback_w18a.sh` (restore path, invoked by both on failure).
All run as `austinsr` on casper (192.168.4.15), GPU 1 / `loom-serve-gfx12` only.
Lane W18-A is the only lane touching casper this round (dispatch brief).

## 1. The change — one field, one file

The live deck **file contents** change from `draft_depth 2` to `draft_depth 0`; the file stays at the
live path the drop-in already references. Nothing else moves:

| item | before | after |
|---|---|---|
| live deck path (from `systemctl cat loom-serve-gfx12`, drop-in `10-variant.conf` `--model=` line) | `/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.json` | **same path — unchanged** |
| live deck sha256 | `ab5de9d35b12f06e55db515117e9be94a0a3677991d9d9b9ec20caef4efcdbed` (2,002 B) | `7581042bd1cfc139c03dc9b773ee98dfe8985bfe3833eb2d7cfc94d46987d49e` (2,002 B) |
| `definition.draft_depth` | 2 | **0** |
| every other deck field (name `inkling-4x192k-agent`, rows 4, context_capacity 196608, max_tokens 8192, prefix_cache_capacity 2, admission_overtakes 0, continuation_epochs 1, …) | — | **byte-identical** |
| drop-in `10-variant.conf` | `7c5804bf71b47ffae61ea261207eb6ea41af7a128eaf6a99b898ee4077e0f302` | **unchanged** (the deck is NOT embedded in the drop-in; `systemctl cat` shows `--model=<live path>`) |
| program `/opt/loom/Inkling-2-Mini-fp8kv/program/llm.loom` | `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb` | **untouched** |
| `prepare.loom` | `3a111c8a5efd8251e3546dd8dddf53d927873cef95058952f89bd7c6502e4d54` | **untouched** |
| `model.json` | `00c66e64…` (per brief) | **untouched** |
| service id / port | `inkling-4x192k-agent`, :8402 | **unchanged** |

The candidate content is the W17-A d0 deck already staged on casper at
`/home/austinsr/draft195/arm-docs/deploy-inkling-4x192k-agent.draft0.json`
(sha `7581042b…`, pinned in `w17a-draft-ab/records/pins.json`). It was re-read to venus into
`evidence/prod-deck.draft0.json` (sha re-verified locally) and the diff against the prod deck
(`evidence/prod-deck.draft2.json`, sha `ab5de9d3…`, = `w10a-deploy/evidence/preflight-inputs/prod-deck.json`)
is **exactly one line**, verified 2026-12-16 on venus:

```
$ diff prod-deck.draft2.json prod-deck.draft0.json
15c15
<   "draft_depth": 2,
---
>   "draft_depth": 0,
```

The deploy driver re-verifies this diff on casper at P0 (exactly 2 diff lines, one `<` one `>`) and
the JSON field assertions (`draft_depth == 0`, name/rows/context/max_tokens/prefix_cache_capacity/
admission_overtakes as production) before touching anything; any mismatch aborts pre-mutation.

## 2. SHIP basis — honest record (what is proven, what is NOT)

**Proven (claim class: tested):**

| evidence | what it covers |
|---|---|
| W17-A (`…/w17a-draft-ab/REPORT.md`, records/ANALYZER-OUTPUT.json sha `6922776d93dcce4c9f3c565fdf13799f1fd4a157ccae71e774f73cee09eb7b32`) | pre-registered deck-swap A/B on the **production program 534f6e73**, 4×33K/256/T=0/seed 7, rows=4, 16 adjacent pairs: **PASS_DRAFT0** — median rT 0.9730 (bar ≤ 0.995 ∧ ≥12/16), 16/16 pairs favour draft0, rTTFT median 0.9967 (TTFT unchanged), drift 0.35 %; arm A (draft2, rows=4) acceptance **0 / 32,512 = 0.0000**; arm B identity check ok on every d0 slot |
| W17-B (`…/w17b-gate-forensics/REPORT.md`) | the rows>1 draft gate is **intentional design**: `control_state[1700]` built by `@prepare` (prepare.loom:247-271) writes `(verify_stage << 8) | (shape_index+1)` at slot spans for decode shapes only; SDK shape catalog emits power-of-two span counts → gated slots {1,2,4,8,16} → at rows=4 drafting is gated off. So draft_depth 2 at rows=4 is pure overhead (0 accepted proposals, every drafted epoch pays the 38.5–62.6 ms host gap W17-A priced at +2.7 % wall) |
| W17-A arm C | drafter alive at rows=1 under draft2 (acceptance 0.7624, 154/202) — the gate, not the drafter, is what rows=4 turns off |
| lean-kernel:AGENTS.md trap 45 | "`draft_depth 0` is the validated config for 4×192K; the draft gate is the reason." This change moves the live deck TOWARD the validated config |
| drafter preflight (`inkling:bin/drafter_preflight.py`, `evidence/drafter_preflight_d0deck.json` sha `742bdb43e48499961a668e61751155e3cb40cc5b73b5670f90849e3b1b85b302`) | run 2026-12-16 on venus against program `534f6e73…` + the live package's `storage.loom`/`control.loom` (shas re-verified equal to casper's copies: `5133094f…`, `ebe653e0…`) + the d0 deck config: **PASS (advisory)** — the documented verdict for draft_depth 0 (drafting off, drafter path unvalidated by design) |
| W4-A history | the d0 deck shape ran a week on the APU; W8-A ran draft0 end-to-end on this exact program before row 20 |

**NOT proven / NOT run (state this in the ledger row):**

- **No program equivalence gate applies**: the program is byte-identical (534f6e73, ledger row 20).
  docs/23 L1/L2 are program-change gates; a deck field change cannot alter compiled code. The
  behaviour difference (drafting off at rows=4) is exactly what W17-A measured end-to-end.
- **Formal L1/L2 not run for this change and not applicable** — claim class `tested`, not
  `proved_symbolic`. This is a serving-config deployment event (docs/34: "a restart is a deployment
  event even when no byte of any program changes"), not a program deployment; AGENTS §1's L1/L2
  deployment condition binds program swaps.
- The ≥8k-content L2 instrument limitation stands (content-only at depth; W5-A/W6-B nondeterminism
  at 33K — W17-A's 15/16 text-diff pairs were pre-registered as forensics, not a gate).
- Trap 45's 4×60K burst gate is written for **enabling** drafting (the 21.4 GiB retention signature).
  This change **disables** it — the validated direction. The soak records pool/draft counters
  (`/metrics` `draft_proposed_tokens`, `draft_accepted_inputs`, pool fields) as observation; the
  retention signature cannot occur by construction at depth 0 (W4-A: 0.01 GiB).

## 3. Pre-deploy state (must hold at P0, else abort — no mutation)

- unit `loom-serve-gfx12` active; program `534f6e73…`; prepare `3a111c8a…`
- drop-in `10-variant.conf` `7c5804bf…`; live deck `ab5de9d3…`; model id `inkling-4x192k-agent`
- candidate d0 deck file present with sha `7581042b…`; prod-vs-candidate diff = exactly the draft_depth line
- no stray `*.new` in `/opt/loom/Inkling-2-Mini-fp8kv/program/`
- baselines recorded: GPU-1 page-fault cumulative count (dmesg, BDF 0000:64:00.0), VRAM used B,
  unit MainPID + NRestarts, `/metrics` draft counters, full `/v1/status` snapshot.
  (W17-A's restore left page faults at **85**; re-read at P0, not assumed.)

## 4. Deploy steps (bin/deploy_w18a.sh)

1. **Backup**: live deck → `/home/austinsr/deploy/deploy-inkling-4x192k-agent.json.pre-w18adraft0.<UTC ts>`
   (ledger naming convention) + `.sha256` sidecar; `sha256sum -c` must pass; backup sha must equal
   `ab5de9d3…`. Any mismatch aborts before any mutation.
2. **Install**: candidate (sha-verified on casper) → `<deck>.new` → sha check → atomic `mv` over the
   live deck path → read-back sha must equal `7581042b…`; JSON re-parse must show `draft_depth == 0`
   and the production fields intact.
3. **Restart** (casper recovery pattern, unconditionally): `systemctl stop` → `reset-failed` →
   `start`; poll `/v1/status` registration until `ready` (≤ 900 s).
4. **Verify** (all must hold): unit active; program sha `534f6e73…` unchanged; prepare `3a111c8a…`
   unchanged; drop-in `7c5804bf…` unchanged; deck sha `7581042b…`; `/v1/models` id
   `inkling-4x192k-agent`; a real completion returns 200 with non-empty text; VRAM + page-fault
   counts + `/metrics` draft counters recorded (observation: with draft_depth 0 the drafter issues
   no extra proposals — W17-A arm B identity: proposed == generated tokens, accepted 0).
5. **Any failure at 2-4 → automatic rollback** (step 6) before exiting nonzero.

## 5. Soak (bin/soak_w18a.sh) — AGENTS trap 23, two consecutive workload runs

- Workload: the W8-A/W9-A/W17-A harness `w6a_workload.py` (sha `6b142a9675ad94fd0ea64d321108633a167e00186d15730a5db72e0af892643d`,
  byte-identical reuse) with the pinned 4×33,390-token prompt file (sha `9beebe042a47214ee81a1ae586a2431e685d7bb2376d9e469d021e94f53b111c`,
  re-verified on casper from the W9-A staging dir), **max_tokens 256, temperature 0.0, seed 7, 4 concurrent sessions**.
- **Distinct derived salt per round, at the FRONT** (row 19's trap-23 pattern + row 18's correction;
  the harness REFUSES any run with `cached_tokens > 0`):
  `salt_rN = sha256("w18a-deploy-soak-20261216-round-N")[:12]`, prepended as one line to each of
  the 4 prompts. Salted files + shas recorded in the soak evidence.
- Both rounds in the **same server session, no restart between them** (rows 12/19/20 precedent:
  MainPID must stay unchanged).
- After **each** round: `/v1/models` non-empty = `inkling-4x192k-agent`; a real needle completion
  (`17 x 23` → text contains `391`, T=0); registration `ready`; `/metrics` draft counters +
  `/v1/status` snapshot recorded; GPU state recorded.

**Pre-registered gates (any failure → rollback):**

| id | gate | bound (derived from W17-A ANALYZER-OUTPUT.json, the window this deploys) |
|---|---|---|
| S1 | both rounds complete, 4/4 sessions, exactly 256 tok each, `cached_tokens` 0 in all 8 sessions | harness-enforced (refuses warm runs / early EOS) |
| S2 | after each round: models id + needle `391` + registration ready | hard |
| S3a | **no regression vs the pre-deploy deck (draft2)**: per-round `decode_time_sum` ≤ **25.63 s** | W17-A arm A (draft2, program 534f6e73) dsum median **25.128 s** + 2.0 % |
| S3b | per-round `aggregate_tok_s` ≥ **155.0** | below W17-A arm A's worst observed slot (159.85), margin |
| S4 | GPU-1 page-fault delta from pre-deploy baseline ≤ **0** across the whole soak | trap 46: any delta is a card fault |
| S5 | MainPID unchanged across both rounds; final deck sha still `7581042b…`; program sha still `534f6e73…`; no stray `.new`; final registration ready | hard |

**Expected result (context, not a gate):** W17-A arm B (draft0) medians — dsum **24.3445 s**,
aggregate **167.5954 tok/s** — vs arm A (draft2) 25.128 s / 162.3678 tok/s. A soak round landing
near the arm-B medians with S3 met confirms the ~+2.7 % decode-wall gain end-to-end on production;
the tok/s numbers are recorded either way. (Ratios of medians 24.3445/25.128 = 0.9688; the analyzer's
median-of-ratios rT 0.9730 is the published figure — same direction, different aggregation.)

## 6. Rollback (bin/rollback_w18a.sh — invoked automatically on any failure, or by hand)

1. restore `/home/austinsr/deploy/deploy-inkling-4x192k-agent.json.pre-w18adraft0.<ts>`
   (sha must equal `ab5de9d3…`) via `<deck>.new` + sha verify + atomic `mv`;
2. recovery restart (stop → reset-failed → start), poll until `ready` (≤ 900 s);
3. verify: deck sha `ab5de9d3…`, program `534f6e73…`, prepare `3a111c8a…`, drop-in `7c5804bf…`
   all unchanged, `/v1/models` id, real completion;
4. write `rollback_receipt.json`; exit nonzero if any step fails (manual intervention then).

Rollback file stays in `/home/austinsr/deploy/` afterwards (ledger convention: rollback files are
kept, never consumed except by a later deliberate act). The W17-A sibling deck
`deploy-inkling-4x192k-agent.draft0.json` is left in place (it is now byte-identical to the live
deck; harmless, and it is W17-A's pinned artifact).

## 7. Evidence layout (this directory)

- `evidence/prod-deck.draft2.json`, `evidence/prod-deck.draft0.json` (the two deck contents, sha
  re-verified on venus), `evidence/drafter_preflight_d0deck.json` (+ `.err`), `evidence/pins.json`
  (P0 read-back), `evidence/deploy_receipt.json`, `evidence/soak.json`, `evidence/rollback_receipt.json`
  (if ever), driver logs — tarred back from casper `/home/austinsr/wt/w18a-deck-deploy/work/`.
- `REPORT.md` — the lane report with read-backs pasted.
- Records are committed-ready per loom-optimized AGENTS.md §3; **no git commit in loom-optimized
  this lane** (task instruction — the controller commits). lean-kernel docs (docs/34 row 21 +
  LEDGER-SERVING anchor, AGENTS.md §1 live-deck row, docs/INDEX.md) ARE committed here with
  explicit paths, as W10-A did.

## 8. Boundaries

GPU 1 only; never GPU 0 / `loom-serve-qwen35` / `casper-gpu-api`; no builds on casper;
timeout-bound (`timeout 1800` deploy, `timeout 2400` soak over ssh); never `find /`;
absolute paths; fail closed on any sha mismatch; one `loom-serve` per device (the unit is the only
instance on GPU 1 — verified at P0 via the unit's own state).