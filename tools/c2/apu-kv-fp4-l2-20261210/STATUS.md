# apu-kv-fp4-l2-20261210 — fp4 KV served package + KL capture arms — STATUS (stopped at step 5: fp4 card-smoke registration hang)

**2026-12-10.** Two dispatches on this campaign, same day:

1. **Original dispatch — stopped at step 1** (patcher refusal, `records/smoke-refusal.json`).
2. **Resumed dispatch (patcher fixed at inkling `ca28c2b`) — stopped at step 5**: both arms
   built, identity and compile gates passed, the fp8 control card smoke **passed**, and the
   fp4 card smoke **failed on a serve-time registration hang** — the pre-registered stop
   condition ("The smoke is 3 min bounded; a failure is a stop — a compile failure, a
   registration failure, a hang — paste it"). The 184k KL arm was not run, per the task.

## Phase 1 — the refusal (kept for the record)

`inkling/bin/kl-patch-seq.py` (sha `0057f48b`, 2026-11-25) refused the APU bench package on
one anchor comment (`control.loom`, hunk 3: `// Sampling records follow...` vs the
December draft-3 program's `// Sampling + draft_depth records...`); all 14 other anchors
unique. Stopped per step 1. The inkling `ca28c2b` fix (copy_package symlink handling + the
anchor adaptation) landed before the resumed dispatch; its selftest passed on the real
package. Details: `records/smoke-refusal.json` and the git log of `inkling/bin/kl-patch-seq.py`.

## Phase 2 — resumed lane, results by step

| step | result | record |
|---|---|---|
| 1 SMOKE: selftest + fresh fetch + both patcher builds | PASS (selftest hermetic PASS; rsync -a preserves the `parameter` symlink; both arms built; staged-sha readbacks match) | this file, §smoke |
| 2 preflight bounds (4 programs × L1 geometry at 196,608 / pool 4,194,304) | PASS — no geometry change from the capture patch | `records/preflight-bounds.json` |
| 3 instrument identity (capture patch byte-identical across arms; pair-diff invariant) | PASS | `records/instrument-identity.json` |
| 4 compile, both arms, gfx1151 | PASS (arm-vs-source equivalence: 193/193 shared roots identical verdicts, 0 regressions; five files full-module verify; new `g_logits_capture` root-only TARGET/005 documented as tooling artifact) | `records/compile-fp8.md`, `records/compile-fp4.md` |
| 5 card smoke, control arm (fp8) | **PASS** — full window 28 s; registration 12 s; 16-token generate rc=0; production restored + verified; dmesg delta 0 | `records/smoke-fp8.md` |
| 5 card smoke, fp4 arm | **FAIL — registration hang** (stop) | `records/smoke-fp4.md` |

## The stop, in one line

The fp4 arm's serve-time registration burns ~82 CPU-s (module compile/link) and then
**blocks at zero CPU** with the server up and `/health` reporting 503
`No model is ready for HTTP inference. See /v1/status.` — deterministically, in two
independent bounded windows (300 s smoke + 600 s diagnostic), while the identical
procedure registers the fp8 control arm in 12 s and production re-registers cleanly
between the fp4 windows. Stale cache/lock ruled out (`~/.cache/loom` untouched since
Dec 3, 24 K). Full verbatim evidence: `records/smoke-fp4.md`.

## State of the world at stop

- **Production APU serve fully restored and verified** (after each window):
  `loom-serve-apu` active (MainPID 1219275, NRestarts=0), `loom-pool-guard-apu` active,
  `/health` ok, 16-token generate rc=0 on `inkling-apu-pool64-d3-rebased`, no gpu/amdgpu/kfd
  dmesg lines, no loose `loom-serve` process. Program sha `c8ab834b…` serving.
- Staged on the APU (kept for follow-up): `/home/austinsr/models/Inkling-apu-smoke-arm-fp8/`,
  `/home/austinsr/models/Inkling-apu-smoke-arm-fp4/` (with `smoke-serve.log`,
  `diag-arm-fp4.log`), `/home/austinsr/loom-decks/inkling-apu-smoke-arm-fp{8,4}.json`
  (smoke decks = production deck with only name + model.path changed).
- Scratch (worktree, gitignored): `work/pkg-fp8`, `work/pkg-fp4`, `work/arm-fp8`,
  `work/arm-fp4` (each 18 G incl. weights), `work/compile-fp{8,4}` (sweep verdicts + hsaco).
- No 184k corpus run. No production deck/unit change at any point (smoke decks are
  separate files, never referenced by any unit).

## For the follow-up lane (investigating the fp4 registration hang)

1. **`/v1/status` during registration** — the 503 body points there; it was not sampled in
   either window (the diagnostic polled `/health` only). One bounded window with
   `/v1/status` sampling every ~10 s will name the registration stage that blocks.
2. The 82-CPU-s burst is consistent with module compilation finishing early; the block is
   after that — candidate stages: device-side storage/arena init for the fp4 geometry,
   pool allocation, or weight preparation. The fp4v lane never ran this program through a
   serve registration (4 kernels root-only + static L1 gates), so this is the program's
   first serve-time exercise.
3. The exact deck geometry (rows 4 × context 196,608, 64 GiB elastic, pool kv=4,194,304)
   statically passes: `tools/c2/apu-kv-fp4-deck-20261209/records/gate-fp4v-own-vs-pair-storage.json`.
4. Harness note for any re-run: the smoke script must treat the in-registration **503**
   as "still preparing" (the 0.3.0 server logs `ready` at bind, before registration
   completes; `curl -f` counts 503 as failure — the fp8 arm's 12 s registration hid this).

## Friction

- **loom-serve 0.3.0 health semantics**: `{"event":"ready","models":1}` is written at
  listener bind, *before* registration finishes; `/health` returns 503
  `loom_route_error` ("No model is ready… See /v1/status") during registration. Any
  health-polling harness must branch on the status code, not on `curl -f`. The first fp4
  smoke's 300 s of "no health" was 300 s of this 503, which my script misread as failure
  and stopped on — before the diagnostic window revealed the zero-CPU block.
- **APU unit control needs sudo** from the austinsr ssh session (polkit):
  `systemctl stop loom-serve-apu` fails with "Access denied… interactive authentication"
  unless prefixed with `sudo`. Passwordless sudo is available. The first smoke run lost
  its phase-1 stop to this.
- **Root-only `loom-compile` is not a faithful compile gate for this program** — the live
  production baseline's own `g_ink_concat_rms` fails root-only (SUBRANGE/009) while
  serving daily; command-program roots are refused (`loomc_cmd_program_product_build`).
  The step-4 "compile with loom-compile" requirement was met with a full-module
  text→bytecode verify plus a per-root arm-vs-source equivalence sweep; the true
  serve-time compile verdict can only come from a serve window (the smoke).
- `loom-format --check` is a canonical-**formatting** check (all production program files
  are non-canonical, rc=1); module verification is the text→bytecode conversion
  ("the complete module is verified before output is written").
- Pre-registration sha discipline: three sha values carried from the pre-registration
  into draft records were wrong (fp4 source program `73d197a9…` → actual
  `54d9c836…`, confirmed by the committed fp4v lane records; both arm-fp8 values →
  actual `905e2742…`/`5ca4b9c6…`). Machine-generated records (sweep JSON, preflight
  JSON) were correct throughout. Shas belong in records only after a read-back.
