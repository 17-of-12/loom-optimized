# DEPLOY.md — Lane W10-A: deploy combined candidate 534f6e73… to casper production (PRE-REGISTERED)

Frozen before any casper mutation beyond read-only reads. Date: 2026-12-15.
Driver: `bin/deploy_w10a.sh` (install + verify, auto-rollback on any failure),
`bin/soak_w10a.sh` (trap-23 soak), `bin/rollback_w10a.sh` (restore path, used by both).
All run as `austinsr` on casper (192.168.4.15), GPU 1 / `loom-serve-gfx12` only.

## 1. Candidate identity (read back on venus 2026-12-15, before this plan)

- file: `loom-optimized:tools/c2/refbase-20261215/w8a-combined/build/casper-deployed.w8a-combined.loom`
- sha256: `534f6e7353c0544fc96d3b1200fc232909f9dd7820dfca15aacb51800d251bbb`
- 84,701 lines, 5,904,465 B (matches the dispatch brief exactly)
- content: W4-B gemv group fusion + W6-D FK1-lite + W7-B FK3-sound applied to
  the live program `113c95b7adade76d30b68366caa995cc6cb3f1c80c0caeb0553ffc9cc4238224`
  (dispatch-wiring to existing byte-identical kernels + one new fused kernel)
- installed over: `113c95b7…` 5,849,037 B, 83,582 lines (ledger rows 2-14, verified live on the host 2026-12-15)
- `prepare.loom` `3a111c8a…` and the production deck `ab5de9d3…` are NOT touched;
  only `program/llm.loom` is swapped (exactly the swap W8-A/W9-A exercised per slot).

## 2. Gate status — honest record (what is proven, what is NOT)

**Proven (claim class: tested, end-to-end on the live service):**

| evidence | what it covers |
|---|---|
| W8-A window (`…/w8a-combined/REPORT.md`) | 4×33K/256 T=0 seed 7, **draft_depth 0** deck: 16/16 pairs favour candidate, median rT **0.9807**, PASS |
| W9-A window (`…/w9a-combined-proddeck/REPORT.md`, analyzer `evidence/ANALYZER-OUTPUT.txt`) | same workload under the **production deck** (`ab5de9d3…`, draft_depth 2, `inkling-4x192k-agent`): median rT **0.9906**, 14/16 favour B, pre-registered bar met (median ≤ 0.995 ∧ ≥12/16 ∧ ACC_OK), **FINAL VERDICT: PASS**; acc_agg A=B=0.0000; 0 page-fault deltas in 50 slots |
| Equivalence gate, draft0 (W8-A) and draft2 (W9-A) | short-context (~102-tok prompts, t=1/2/4, ≤4 sessions) **content-level** byte-identity (`text_sha256`, `tokens`, `prompt_tokens`), cached==0, T=0 seed 7; at draft2 the t=1 group had 81.4 % accepted draft tokens — the patched verify path was exercised with the drafter actively feeding the stream. GATE_PASS both |
| Drafter preflight (`inkling:bin/drafter_preflight.py`) | to be run against the candidate + production deck (draft_depth 2) **before** the swap; a REFUSE aborts the deploy |

**NOT proven / NOT run (state this in the ledger row):**

- **Formal docs/23 L1/L2 ladder: NOT run for this candidate. The L2 KL capture was NOT run**
  (no `kl-patch-seq.py` / `kl_arm.sh` execution against `534f6e73…`). Equivalence rests on the
  service-level content gates above, i.e. claim class **tested**, not **proved_symbolic**.
- This is a **documented deviation from lean-kernel:AGENTS.md §1** (deployment condition: "program
  bundle passed docs/23's L1 and L2"), authorized explicitly by the W10-A dispatch brief, which
  requires the deviation to be stated in the ledger row.
- The W9-A verdict wording is **PASS** (pre-registered bar met), not the literal token "SHIP";
  the brief treats the W9-A production-deck PASS as the SHIP basis. Recorded as-is.
- Content equivalence at ≥8k context depth and logprob-level equivalence: not established by any
  instrument here (W5-A EQUIV_UNSTABLE / W6-B standing finding: 33k cross-arm text differs 14/16,
  pre-registered as forensics, not a gate).

## 3. Pre-deploy state (must hold at P0, else abort — no mutation)

- program sha `113c95b7…`, prepare `3a111c8a…`, drop-in `7c5804bf…`,
  deck `ab5de9d3…`, model id `inkling-4x192k-agent`, unit `active`
- no stray `*.new` in `/opt/loom/Inkling-2-Mini-fp8kv/program/`
- baselines recorded: GPU-1 page-fault cumulative count (dmesg, BDF 0000:64:00.0), VRAM used B
  (`rocm-smi -d 1`), unit MainPID. W9-A restore left faults at **87** (re-read at P0).

## 4. Deploy steps (bin/deploy_w10a.sh)

1. **Backup**: live `llm.loom` → `/home/austinsr/deploy/llm.loom.pre-w10acombined.<UTC ts>`
   (ledger naming convention) + `.sha256` sidecar; `sha256sum -c` must pass; backup sha must equal
   `113c95b7…`. Any mismatch aborts before any mutation.
2. **Install**: candidate (scp'd, sha-verified on casper) → `llm.loom.new` → sha check → atomic
   `mv` → read-back sha must equal `534f6e73…`.
3. **Restart** (casper recovery pattern, unconditionally): `systemctl stop` → `reset-failed` →
   `start`; poll `/v1/status` registration until `ready` (≤ 900 s).
4. **Verify** (all must hold): unit active; program sha `534f6e73…`; prepare unchanged `3a111c8a…`;
   drop-in unchanged `7c5804bf…`; deck unchanged `ab5de9d3…`; `/v1/models` id
   `inkling-4x192k-agent`; a real completion returns 200 with non-empty text; VRAM + page-fault
   counts recorded.
5. **Any failure at 2-4 → automatic rollback** (step 6) before exiting nonzero.

## 5. Soak (bin/soak_w10a.sh) — AGENTS trap 23, two consecutive workload runs

- Workload: the W8-A/W9-A harness `w6a_workload.py` (sha `6b142a96…`, byte-identical reuse) with
  the pinned 4×33,390-token prompt file (base sha `9beebe04…`, re-verified from the W9-A staging
  dir on casper), **max_tokens 256, temperature 0.0, seed 7, 4 concurrent sessions**.
- **Distinct derived salt per round, at the FRONT** (row 19's trap-23 pattern + row 18's
  correction; the harness REFUSES any run with `cached_tokens > 0`, so identical prompts twice in
  one server session would be refused as warm in round 2):
  `salt_rN = sha256("w10a-deploy-soak-20261215-round-N")[:12]`, prepended as one line to each of
  the 4 prompts. Salted files + shas recorded in the soak evidence.
- Both rounds in the **same server session, no restart between them** (rows 12/19 precedent:
  MainPID must stay unchanged).
- After **each** round: `/v1/models` non-empty = `inkling-4x192k-agent`; a real needle completion
  (`17 x 23` → text contains `391`, T=0); registration `ready`; GPU state recorded.

**Pre-registered gates (any failure → rollback):**

| id | gate | bound (derived from W9-A analyzer output, the window this deploys) |
|---|---|---|
| S1 | both rounds complete, 4/4 sessions, exactly 256 tok each | harness-enforced (TOKEN_COUNT_REFUSED on any early EOS) |
| S2 | after each round: models id + needle `391` + registration ready | hard |
| S3a | **no regression vs 113c95b7**: per-round `decode_time_sum` ≤ **25.79 s** | W9-A arm A (113c95b7, draft2) dsum median 25.28 s + 2.0 % |
| S3b | per-round `aggregate_tok_s` ≥ **158.0** | below W9-A arm A's worst observed slot (158.71) |
| S4 | GPU-1 page-fault delta from pre-deploy baseline ≤ **0** across the whole soak | W9-A: 0 across 50 slots; trap 46 treats any delta as a card fault |
| S5 | MainPID unchanged across both rounds; final program sha still `534f6e73…`; no stray `.new`; final registration ready | hard |

Expected reference (context, W9-A production-deck window, never pooled across decks):
arm B (candidate) dsum median **25.04 s**, agg median **162.9 tok/s**;
arm A (113c95b7) dsum median **25.28 s**, agg median **161.4 tok/s**.
A soak round landing near the B medians with S3 met = no regression.

## 6. Rollback (bin/rollback_w10a.sh — invoked automatically on any failure, or by hand)

1. restore `/home/austinsr/deploy/llm.loom.pre-w10acombined.<ts>` (sha must equal `113c95b7…`)
   via `llm.loom.new` + sha verify + atomic `mv`;
2. recovery restart (stop → reset-failed → start), poll until `ready` (≤ 900 s);
3. verify: program sha `113c95b7…`, prepare `3a111c8a…`, models id, real completion;
4. write `rollback_receipt.json`; exit nonzero if any step fails (manual intervention then).

Rollback file stays in `/home/austinsr/deploy/` afterwards (ledger convention: rollback files are
kept, never consumed except by a later deliberate act).

## 7. Evidence layout (this directory)

- `evidence/preflight.json`, `evidence/deploy_receipt.json`, `evidence/soak.json`,
  `evidence/rollback_receipt.json` (if ever), run summaries + text sidecars, driver logs —
  tarred back from casper `/home/austinsr/wt/w10a-deploy/work/`.
- `REPORT.md` — the lane report with read-backs pasted.

## 8. Boundaries

GPU 1 only; never GPU 0 / `loom-serve-qwen35` / `casper-gpu-api`; no builds on casper;
timeout-bound (`timeout 1800` deploy, `timeout 2400` soak over ssh); never `find /`;
absolute paths; fail closed on any sha mismatch; no git commit in this lane.