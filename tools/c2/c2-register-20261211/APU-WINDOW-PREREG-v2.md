# APU-WINDOW-PREREG v2 addendum (supersedes the Arm-B program pin of APU-WINDOW-PREREG.md)

Date: 2026-12-12 (investigation fafa7fcc follow-through, c2-register campaign)
Applies to: the APU-only re-registration in APU-WINDOW-PREREG.md (strix-play, no casper).
Everything in the base pre-registration is unchanged EXCEPT the items listed here.
The gates (G1/G2/G3/G4, the 16-paired-rounds rule, median ratio ≤ 1.0, suspect
exclusion, DEPLOY-FAILED semantics) are carried over unchanged, per the
base pre-registration's own no-post-hoc-adjustment rule.

## Why the Arm-B program changed

Arm-B program `b3690433` (v1) failed registration on strix-play with error code 12:
`source operation 'buffer.alloca.init' is not representable in a portable command
schedule`. Root cause (verified against the hrx-system loom source): the portable
command schedule (`loom_cmd_schedule_source_action`,
`loom/src/loom/target/arch/cmd/lower/schedule.c`) has a mapping for
`LOOM_OP_BUFFER_ALLOCA` (ALLOCATION) but none for `LOOM_OP_BUFFER_ALLOCA_INIT`,
and the cmd-plan normalization pipeline (`program_plan.c`: canonicalize, cse,
licm, inline-callables, symbol-dce, unroll-scf-for) does not run
`materialize-buffer-constants`, so the op reaches the schedule unexpanded and the
registration compile returns IREE_STATUS_UNIMPLEMENTED (schedule.c:342). An engine
fix is out of scope for this window: the initializer payload is carried nowhere in
the transient plan (`transients.c` has no payload field), so representing the op
needs a new command ABI plus runtime slab materialization changes, a full
hrx-system engine rebuild and an SDK redeploy — while this window is pinned to the
SDK 0.3.0 wheel the box already runs. The investigation ask sanctions a program-
level fix: hoist the `buffer.alloca.init` ops into a schedulable form.

## Arm-B program v2 (the new pin)

- **Arm-B program sha256: `3e9165f75fe23f0aa59e6163df7a2d80f5b66d0563bc93adb23bab2dd56002dc`**
  (`work/armB/llm.armB.v2.loom`, 107,477 lines; build script
  `work/armB/build_armb_v2.py` is deterministic and re-running it reproduces this
  sha). v1 (`b3690433`, `work/armB/llm.armB.loom`) is SUPERSEDED; it must not be
  staged or measured. On the box, v1 remains backed up in place at
  `$HOME/models/Inkling-attnv2-pool64-c2route/program/llm.loom.pre-v2.20261212T025448Z`.
- Surgery steps (a) 96 pair-site merges, (b) 14 census dead-def removals,
  (c) merged kernel def appended verbatim: UNCHANGED from the v1 pin.
- Step (d) CHANGED (this is the whole fix):
  - the two pre-existing `%cnt256` allocations stay plain
    `buffer.alloca<global> align(256) %count_size : buffer` — byte-identical to the
    base program (v1's plain→init conversion is dropped);
  - a new kernel def `g_cnt256_zero` (1 workgroup, 64 threads, each thread
    `view.store 0` into a `view<64xi32>` of the 256-byte buffer, no workgroup
    scratch, `workgroups(1,1,1) workgroup_size(64,1,1)`) is added before the first
    `command.def`;
  - one `kernel.launch @g_cnt256_zero[%c1](%cnt256) : [index](buffer)` is inserted
    immediately after each `%cnt256` allocation, in `@llm_advance` and
    `@llm_verify` — unconditional, and before the first merged-kernel launch of the
    command.
- Rationale (cnt_done == 0 at the first merged dispatch of every command
  execution): the portable command schedule issues command-body kernel launches in
  program order on the same queue, so the zero-init launch completes before the
  first merged dispatch; the dispatch boundary makes its plain stores visible to
  the merged kernel's device-scope acquire/release `cnt_done` traffic (the same
  guarantee the merged kernel's own end-of-run reset relies on). The merged kernel
  self-resets `cnt_done` to 0 at the end of every run, so later executions are
  clean. Without a guaranteed-zero start, a stale nonzero `cnt_done` makes the
  aggregator spin forever (final value S+tokens never equals tokens).
- Schedulability: every op added is a `kernel.def`, a command-level
  `kernel.launch`, or intra-kernel ops already used by the base program
  (`buffer.view`, `view.store`, `kernel.workitem.id<x>`, `index.assume`,
  `kernel.return`). Zero `buffer.alloca.init` in the output (build-asserted). The
  untouched plain `buffer.alloca` for `%cnt256` is exactly what the base program
  (c8ab834b) registers fine with.
- **Allocation / pool neutrality (G3 precondition), now stronger than v1:** the
  per-execution command-scratch allocation set is IDENTICAL to the base program in
  op kind, count, sizes and alignments (v1 changed two ops' kind; v2 changes none);
  the zero kernel adds no workgroup scratch (0 B); `storage.loom` byte-identical.
  The pool-arg arithmetic of the base pre-registration §3 is unaffected.

## Static verification (repo host, SDK 0.3.0 = the box's hrx_loom 0.3.0 dist-info)

- Post-build content checks: all PASS (96 merged launches, 2 zero-init launches,
  0 `g_moe_bucket_split128i` launches, 48 `g_ink_moe_topk_lv`, 96
  `g_ink_moe_topk`, 2 plain `%cnt256`, 0 `alloca.init` anywhere, 1 merged def,
  1 `g_cnt256_zero` def, 14 dead defs gone, 0 live references to the 14 names,
  zero-init launch precedes first merged launch in both commands).
- `loom-compile --target=amdgpu:gfx1151 --root=@g_moe_route_bucket_split128i`
  → RC=0, artifact 13304 bytes, zero diagnostics (full-module parse, symbol
  resolution, structure, command type-check; same artifact size as v1 — the delta
  is command-level launches plus one more kernel def).
- `loom-compile --target=amdgpu:gfx1151 --root=@g_cnt256_zero` → RC=0, artifact
  9176 bytes, zero diagnostics (full codegen of the new kernel for gfx1151).
- Base control: same-style invocation on the base program
  (root `@g_moe_bucket_split128i`) → RC=0, 9192 bytes (matches the v1 record).
- Negative control A: zero-init launch annotation broken
  (`[index](buffer)` → `[index](i32)`) under the merged root → `error [TYPE/001]`
  at the launch line, RC=1 (the inserted launch is really type-checked by the
  command pass).
- Negative control B: kernel body store to an undefined SSA (`%cv` → `%cvv`)
  under the zero root → `error [PARSE/001]` undefined SSA value, RC=1 (the kernel
  body is really checked by its root compile).
  (A naive `view<64xi32>`→`view<65xi32>` break does NOT fail: kernel-launch buffer
  parameters are opaque at the def; extent is only known at runtime.)
- Details: `records/armB-v2-build.json`.

## G4 census expectations (updated for v2)

`plan.json` arms.B for the re-dispatched window must pin:

- program sha256 `3e9165f7...` (above), 107,477 lines;
- expected_launch_counts: `g_moe_route_bucket_split128i` 96,
  `g_moe_bucket_split128i` 0, `g_ink_moe_topk_lv` 48, `g_ink_moe_topk` 96,
  **`g_cnt256_zero` 2**;
- expected_def_counts: `g_moe_route_bucket_split128i` 1,
  `g_moe_bucket_split128i` 1, **`g_cnt256_zero` 1**;
- dead_defs: the same 14 census names (unchanged);
- merged kernel file/sha: unchanged (`g_moe_route_bucket_split128i.loom`,
  sha 8b9a7cba…, embedded verbatim).
Local simulation of `spanwin_c2.py --phase g4-audit` against
`llm.armB.v2.loom` with these expectations: PASS (36 checks, 0 mismatches, kernel
embedded verbatim).

## Treatment-deck load rehearsal (DONE 2026-12-12, before re-registration)

Per the investigation ask, the treatment deck was rehearsed on strix-play with the
window's own protocol before re-registering the window:

1. Pre-checks (read-only): both units active; production model
   `inkling-apu-pool64-d3-rebased` registration=ready with 0 compile errors; live
   program sha `c8ab834b`; c2route deck present (sha 20dab588).
2. Arm-B package program swapped to v2 (sha verified in place; v1 backed up).
3. `systemctl stop loom-pool-guard-apu`;
   `serve_deck.sh $HOME/loom-decks/inkling-apu-pool64-c2route.json
   inkling-apu-pool64-c2route 64gib c2v2-rehearsal` (units auto-backed-up to
   `$HOME/deploy-backups/*.pre-c2v2-rehearsal.20261212T025453Z`; auto-restore on
   any failure).
4. RESULT: `ready t=12s registration=ready`; compile block 196608 ctx / 289
   commands / 4629 kernels / **0 errors** / 64 GiB pool; completion probe
   `17 x 23` → `391` — a real prefill+decode through the merged-kernel route with
   the zero-init launch on every `@llm_verify` execution; no hang (a stale
   nonzero `cnt_done` would have spun the aggregator and timed the probe out).
5. Full-size smoke at the window's measurement size:
   `burstn.py --rows 1 --tokens 192000 --max-tokens 64` (192k prefill + 64-token
   decode; merged kernel at the tokens+1 grid the window measures) — record in
   `records/armB-v2-rehearsal-burst.json`.
6. Restore: `serve_deck.sh` with the production deck
   (`inkling-apu-pool64-d3-rebased.json`, 64gib); live program sha verified back
   to `c8ab834b`, production model ready, completion probe re-passed.

## Re-dispatch instructions

Re-dispatch the APU window as before (bench6 lane materializes the window scripts
from the pre-registration at dispatch), with:

- plan.json arms.B pin updated per the G4 census expectations above (program sha
  `3e9165f7...`, the two extra census entries, 107,477 lines);
- staging copies `work/armB/llm.armB.v2.loom` into
  `$HOME/models/Inkling-attnv2-pool64-c2route/program/llm.loom` (already in place
  on the box as of 2026-12-12 02:54Z — re-verify sha, do not re-copy blindly);
- everything else (A/B pairing, 16 rounds, G1..G4, restore protocol, hard
  fallback) unchanged from the base pre-registration.
