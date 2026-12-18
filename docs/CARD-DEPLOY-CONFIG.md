# CARD-DEPLOY-CONFIG — production card (casper, R9700 gfx1201, loom-serve-gfx12 :8402)

> **2026-12-18 note:** this is the 2026-12-01/02 card snapshot. The "drafter retains ~21.4 GiB"
> explanation below is retracted: the 21.406 GiB `cached` after the failed 4×60K burst was
> deactivated primary weights, not drafter state; the in-model MTP head costs ~0.36 GiB weights +
> ~0.7-1.7 GiB draft region/state (`docs/POSTMORTEM-DSPARK-POOL-20261202.md` corrections). Casper's
> live deck later moved `draft_depth 2 -> 0` at ledger row 21 because the rows>1 draft gate makes
> drafting pure cost at rows=4; strix-play runs `draft_depth 3` since ledger row 18
> (`docs/DRAFTING-RECORD-20261206.md`).

Every field below is either measured or explicitly undetermined with the settling measurement named.
Verified read-only on the card 2026-12-01; sources are absolute repo paths unless noted.

## 1. What is loaded right now (verified on the card)

- Drop-in (the only one): `/etc/systemd/system/loom-serve-gfx12.service.d/10-variant.conf`,
  sha256 `a5ec832a0f11e19ea9649391f20a98639a8d4f6a4cd7aae70efb6afe9a8c712c`
- Loaded deploy doc: `/home/austinsr/draft195/arm-docs/deploy-fp8-4x192k-big.draft2.json`,
  sha256 `061b6f95468ff5f2bc62fd3ac11f53f2d541c8af36ee2f776b8cfa57754c1a2d`
- Fields: `max_sessions 4, rows 4, context_capacity 196608, prefill_capacity 4096, max_tokens 32768,
  draft_depth 2, continuation_epochs 1, prefix_cache_capacity 2`
- **2026-12-02 correction (reasoning updated 2026-12-18):** the `draft_depth 2` deck hit the code-8
  pool failure; the 21.406 GiB `cached` left by the failed burst was **deactivated primary weights**,
  not drafter state (the original attribution is retracted; see `docs/POSTMORTEM-DSPARK-POOL-20261202.md`
  corrections). The in-model head costs ~0.36 GiB weights + ~0.7-1.7 GiB draft region/state.
  `draft_depth 0` is required for this 28 GiB 4×192K deck; the fixed deck is checked in as
  `deploy/deploy-fp8-4x192k-big.draft0.json`. Casper's later live deck also uses `draft_depth 0`
  (ledger row 21, rows>1 draft gate makes d>0 pure cost).
- Cmdline (MainPID 160460): `--pool_backing=elastic --memory_bytes=28gib --parameter_idle_ms=15000
  --listen=0.0.0.0:8402 --model=…draft2.json` (no `--workspace_idle_ms`)
- `/v1/status`: registration `ready`, incarnation 1; pool limit 30,064,771,072 B (28 GiB), committed
  18.56 GiB, cached 16.05 GiB, workspace 2.11 GiB; parameter idle 15000 ms.
- `/metrics`: `session_capacity 4`, `pool_capacity 1,468,000` (draft region carved from 1,835,008 —
  draft195b G1_DRAFT_CHARGE_CHANNEL), `prefix_cache_endpoints 0`, draft counters live.
- Program shas at pins (ledger one-line check): llm `113c95b7…`, prepare `3a111c8a…`, control
  `ebe653e0…`, service `a390abcfc00a…`.
- Not loaded: `/opt/loom/deploy-fp8-4x192k-big.json` sha `50b7453c…` (cap 2, draft_depth 0; byte-identical
  to `evidence/deploy-fp8-4x192k-big.json`) — the later revision after the 2026-11-29 budget window; the
  base unit's `/opt/loom/deploy-gfx12.json` (2×192k prototype) is masked by the drop-in.
- The three answers resolved: **loaded = cap 2** (draft195b shipped it 2026-11-30, ledger row 10).
  Cap 8 was gated (K1∧K2∧K2b∧K3) and soaked with verdict KEEP on 2026-11-28
  (`tools/c2/cap8-deploy-20261128/RESULTS.md`), then **reverted 2026-11-29** (lean-kernel
  `docs/34-DEPLOYMENT-LEDGER.md:169-174`). The note's "Gated+soaked" claim is historical, not standing.
- Contradiction on record, unsmoothed: the ledger states the revert as an observed all-503 residency
  failure with the co-tenant resident; `tools/c2/capwin-20261129/NOTES.md` calls the rollback "on the
  belief" and its own table shows ctx196k-pfx8 resident with a real completion. Both stand.

## 2. Field-by-field recommendation

| field | loaded | recommend | source (why) |
|---|---|---|---|
| prefix_cache_capacity | 2 | **2 now; 8 only after a re-test window** | Benefit real: cap8 K2 122,880/122,926 cached, TTFT 38.753→0.286 s; APU 139,264/139,781, 285.92→3.19 s, ~2 GiB pin/head (`cap8-deploy-20261128/RESULTS.md`; FINDINGS.md:232-235). Against it: under 4×124k concurrency retention is ~1 deep head at *either* cap — retention is bounded by pool bytes, not entry count (`tools/c2/capwin-20261129/NOTES.md`); the 2026-11-29 revert (docs/34:169); and resid-20261129 (below). Settling measurement: the FINDINGS.md:248 open item — cap-8 re-test under the resid-20261129 soak discipline. |
| draft_depth | 2 | **0** | `docs/POSTMORTEM-DSPARK-POOL-20261202.md` (2026-12-02; **2026-12-18 correction**): depth 2 hit terminal code 8 in the 28 GiB 4×192K deck; the 21.406 GiB `cached` was deactivated primary weights, **not** drafter state — the 21.4 GiB "drafter state" claim is retracted; the in-model head costs ~0.36 GiB weights + ~0.7-1.7 GiB region/state. Casper's later deck moved to 0 again at ledger row 21 because the rows>1 draft gate suppresses proposals at rows=4 (d2 cost +2.7 % wall with 0 accepted). On the rebased APU program d3 is +19.8 % D32 / +35.4 % D132 over d0 (ledger row 18). |
| continuation_epochs | 1 | **1** | `docs/FP8-RESULTS.md:623-625`: epochs=2 + depth ≥60K crashes the server with no log line. Loaded epochs=1, so the crash condition does not apply; do not raise to 2 without a window. |
| prefill_capacity | 4096 | **4096** | `docs/FP8-RESULTS.md:650-660`: 4096 beats 2048 from 32.8k up (4,741 vs 4,590 tok/s at 32.8k). ≥8192 does not compile on gfx1151 (FINDINGS.md:236-239); never measured on the card — no basis to raise. |
| max_tokens | 32768 | **32768 — undetermined, keep** | No measurement discriminates it; inherited by every 4×192k doc; all recorded soaks ran 64 decode tokens. Settling measurement: none planned; revisit only if a >32k-token generation is required. |
| rows | 4 | **4** | Four-session shape is the workload; budget window 4/4 at 25.57/26.57 GiB committed (docs/34:130-155). |
| max_sessions | 4 | **4** | Same source; `/metrics session_capacity 4` confirms. |
| context_capacity | 196608 | **196608** | Largest honest four-session shape measured 4×190,003 (1.43 GiB spare); declared 196,608 leaves ~1.0 GiB — "honest to within 1%" (`tools/c2/budget-20261129/NOTES.md:34`). The four-row committed charge is the binding constraint, not the declared cap; capwin's ctx262k/393k rows show admission, not four-session residency. |
| options.notes | budget record | rewrite (parser-strict: `definition.options` is the only free-form slot, prepare.loom:79 never reads it) | keep the four-session budget arithmetic + the `--workspace_idle_ms` warning; replace the stale cap-8 "Gated+soaked" claim with §1's resolution; add the epochs-2 landmine and the cap2-pending-retest decision. |

## 3. Diff against what is loaded

```
- prefix_cache_capacity 2      unchanged (8 gated on the re-test window, §4)
~ draft_depth 2 → 0            the 2026-12-02 fix; the loaded doc's draft2 caused the failed burst (21.4 GiB cache was deactivated weights, not drafter state — postmortem corrections)
- continuation_epochs 1, prefill_capacity 4096, max_tokens 32768,
  rows 4, max_sessions 4, context_capacity 196608     unchanged
~ options.notes                rewritten per §2 (stale cap-8 claim → decided record)
```
The one functional change warranted is `draft_depth 2 → 0` (the postmortem fix); everything else stays.
This document's other deliverable is that every value is now measured, or named undetermined, instead of
accumulated.

## 4. Window plan (cap-8 re-test; the only deployment form allowed is AGENTS.md §1)

Pre-registration committed before first card touch; rule computed by script, never by hand (trap 20).
- Before: on the current config, two consecutive 4×124k (or 2×196k×64) runs; record `/v1/status`
  committed (expect ~25.6/26.6 GiB), `rocm-smi` VRAM, page faults; journal baseline.
- K1 deploy verification: unit active, `/v1/models` non-empty, real completion, program/prepare/drop-in
  shas at pins, telemetry `prefix_cache.capacity` == 8 read from the logz stream past the ring head,
  polled past pre-init `capacity 0` snapshots (trap 25b; cap8 incident 2).
- K2 benefit (reuse `tools/c2/cap8-deploy-20261128` K2 shape): H1 cached==0; H2 cached ≥ 120,000 and
  TTFT ≤ 1.0 s; C1 disjoint control cached ≤ 4,096, TTFT ≥ 10 s; H2r hit after interleaved control.
  K2b: re-hit after soak churn (pre-registered CHURN_REPOPULATED branch).
- K3 soak (trap 23): two consecutive 4×124k runs; after **each**: `/v1/models` non-empty + real
  completion, VRAM ≤ 32.6 GB, page faults recorded, **zero** `residency is waiting for capacity`
  journal lines since deploy. Nothing at 84k×4 (trap 26).
- Acceptance (project rules): perf claims use paired ratios vs `1 + MDE`, `MDE = 2·IQR/1.349`
  (type-7, relative — draft195b G5); 1–3 % effects need ≥16 adjacent pairs (AGENTS.md trap 21), so the
  3-pair format is valid only while the effect is large; post-deploy floor `0.98·min(control)`
  (row-10 practice: 65.70). K2/K2b/K3 are pass/fail benefit+soak gates.
- Rollback file: `cp …/draft2.json /home/austinsr/deploy/…draft2.json.pre-cap8retest.<ts>` + sha256 sidecar.
- Rollback command: restore backup (`.new` + `mv`), `systemctl restart loom-serve-gfx12`, verify doc sha
  == backup, program shas at pins, `/v1/models`, real completion, capacity back to 2; a rollback that
  does not verify by hash is a TRAP-ALERT, not a pass.

## 5. Risks that take production down (each with its gate)

1. **resid-20261129** — one rejected deep round terminally fails registration: code 8, 503 for *every*
   request (incl. 4k) until restart; `fits` never credits the ~28.5 GiB stuck in `retained.cached_bytes`
   (`tools/c2/engine-probes/resid-20261129/SDK-BUG-REPORT.md` D1–D3). Gate: journal stall-line scan +
   health mark after every run; never soak at 84k×4; keep `--parameter_idle_ms=15000` (the only release
   lever — ledger row 0).
2. **Pool committed ceiling** — 4×196,608 corner ≈ 27.0 GiB committed (~1 GiB spare); a cap-8 pin is ~2 GiB
   per deep head and eats that spare. Gate: read committed after every round (K3).
3. **`--workspace_idle_ms` set short** — re-grows the workspace mid-round → 28.44/29 GiB → 4th session
   refused (3/4 twice) → terminal registration failure (budget-20261129 reproductions). Gate: never set it;
   drop-in diff at every deploy.
4. **continuation_epochs 2 at depth ≥60k** — silent server crash, `/tmp/*.log` ends at `ready`. Gate:
   epochs pinned 1; `bin/drafter_preflight.py` before any draft-field change (ledger "Updating" step 2).
5. **Co-tenant residency incident** (2026-11-29 cap-8 all-503; account contradiction in §1). Gate:
   post-restart residency proof (`/v1/models` + real 4k completion) before any deep workload.
6. **Stale drop-in** — an edited drop-in without `daemon-reload` + restart is not a configuration
   (budget window, 04:45-vs-04:34 UTC episode). Gate: verify `/proc/<MainPID>/cmdline` against the
   intended ExecStart at every phase boundary.
