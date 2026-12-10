# Bisect: what blocks the fp4 KV package's serve-time registration

Lane `apu-kv-fp4-l2-20261210`, 2026-12-10. One bounded card window on strix-play
(192.168.6.143, apu, iGPU 0000:c5:00.0). Cells a/b/c run; cell d stopped by the
GPU-fault boundary after c. Numbers: `records/bisect-matrix.json`; raw captures
`work/bisect/cell-{a,b,c}/`.

## 1. What was already excluded (from prior evidence)

- Stale caches/locks: `~/.cache/loom` untouched since Dec 3 (24,254 entries).
- Another instance holding the device: no `loom-serve` process after unit stop;
  production re-registered between every window.
- Deck/toolchain: the fp8 control arm (same deck, same hrx-loom 0.3.0) registered
  in 12 s; production serves the same toolchain daily.
- Compilation: root-only + full-module verification passed 193/193 roots
  (`records/compile-fp4.md`); at serve time the fp4 module reuses the full
  compilation cache (kernels=4642, reused_kernels=47071) — the CPU burst is
  materialization/proof, not codegen.
- "Slowness": CPU flat for 9.7 min (prior lane) — blocked, not slow.
- What this lane added: the "hang" is not a hang. Registration deterministically
  REJECTS at t≈14 s and the server parks in `registration: failed`, /health 503
  forever (trap-50: the single "ready" log line is written at listener bind; the
  failure is visible only via /v1/status, which the prior windows never polled).

## 2. Staged packages found (root: `/home/austinsr/models`, decks `/home/austinsr/loom-decks`)

| package | path | llm.loom sha256 | storage.loom sha256 |
|---|---|---|---|
| fp8 arm | `Inkling-apu-smoke-arm-fp8` | 905e2742…de91819 | 5ca4b9c6…25cf793 |
| fp4 arm | `Inkling-apu-smoke-arm-fp4` | e13ed2b8…fad235 | a12a4001…1117a5 |
| mixed c (fp4 prog + fp8 stor) | `Inkling-apu-bisect-c-fp4prog-fp8stor` | e13ed2b8…fad235 | 5ca4b9c6…25cf793 |
| mixed d (fp8 prog + fp4 stor) | `Inkling-apu-bisect-d-fp8prog-fp4stor` | 905e2742…de91819 | a12a4001…1117a5 |

Decks: `inkling-apu-smoke-arm-fp8.json` (77254334…525fe),
`inkling-apu-smoke-arm-fp4.json` (cfc14045…fc9d4),
`inkling-apu-bisect-c.json` (d8a7dcd9…3c69),
`inkling-apu-bisect-d.json` (4c23b4ef…50b9) — pool 4194304 everywhere.
Mixed arms built by hardlink + single-file swap; sha-verified one-file diff
against the source arm each. All four staged shas match the Dec 10 commit records
exactly. `diff -rq` between the two source arms: only `program/llm.loom` and
`program/storage.loom` differ — clean bisect inputs.

## 3. Matrix (each cell: bounded serve, /v1/status q5s, CPU counters)

| cell | pair | station reached | CPU Δ (100 Hz ticks) | GPU fault |
|---|---|---|---|---|
| a | fp8 prog + fp8 stor | reg=ready t=13 s; gen rc=0 | 0→8259 by ready | none |
| b | fp4 prog + fp4 stor | **reg=FAILED t=14 s**; /health 503 full window | 0→2245(t4)→6847(t14)→6849(t155), flat | none |
| c | fp4 prog + fp8 stor | reg=ready t=13 s; first gen → **GPU wedge → driver reset → recovered** | 0→2278(t3)→9106(t13) | **YES (one reset, succeeded)** |
| d | fp8 prog + fp4 stor | NOT RUN (fault boundary) | — | — |

Card time ≈ 287 s served (cap 2400 s).

## 4. Cell (b) — first-ever /v1/status of the "hang"

Progression: `t=4 registration=preparing` → `t=14 registration=failed`,
`compilation` completed (289 commands, 4642 kernels, 47071 reused, **errors=886**),
`parameters.primary=failed`, status.phase=failed. 31 polls: never leaves failed.
All 886 errors are the same class, `TARGET/059`, on `pool_arg`, e.g. the first:

> llm.loom:42549:3 TARGET/059: target 'amdgpu-rdna3-5' export
> 'g_ink_sconv1_dyn_kv_prep_store' config 'amdgpu.rdna3_5.core' rejected
> 'index.assume' … predicate 'range' on 'pool_arg' requires range
> [16, 4194304] but known facts prove range [5315552, 5315552]

Named kernels: `g_ink_sconv1_dyn_kv_prep_store` (42549), `g_ink_kv_prep_store`
(44556), `g_ink_attn_split_span_q1/q2/q4` (45811/46495/47594), … every
pool-indexed KV kernel. Program text: `%pool = index.assume %pool_arg
[range(%pool_arg, 16, 4194304)]` (and `[1, 4194304]` on the split_span kernels);
the production fp8 program carries the identical assume at 8 sites.

Hang capture (at cap): 13 threads, **12× S on futex_do_wait** (idle worker pool),
1× S on kfd_wait_on_events (IREE device poll thread); 0 D-state; 0 GPU journal
lines. The process is parked on a failed registration, not blocked in storage.

## 5. Verdict: program vs storage — STORAGE

- Cell c proves the fp4 **program** registers cleanly when fp8 storage is present:
  the same `[16, 4194304]` assume accepted a materialized pool_arg of 4194304.
  So the program's range is not the blocker.
- The materialized pool_arg changes with the **storage** half: fp8 storage →
  4194304 (accepted); fp4 storage → **5315552** (rejected by both programs).
  Cell d's outcome is therefore determined without running it: the fp8 program's
  identical assume also rejects 5315552 (prediction recorded in
  `bisect-matrix.json`); it was not run because the GPU-fault boundary fired
  (see §6) and running it would repeat the just-faulted mismatched-pair class.
- 5315552 is also geometrically inconsistent with the fp4 storage's own
  declaration: the header says one record per position, 1104 B/pos, 8 regions,
  token = 8832 B; the declared arena is 37,044,092,928 B = exactly
  4,194,304 × 8,832 B. 5,315,552 records would need 46,946,955,264 B — 9.90 GB
  more than the arena that file itself sizes.
- 5315552 is not a literal anywhere in the repo, not in either program text, not
  in the hrx-loom 0.3.0 python package (that tree is the compiler DSL only).
  It is produced by the **native serve-time materializer**
  (loom-serve / libloomc.so). No `loom-serve` flag dumps materialized launch
  config offline; pinning the exact formula needs the SDK source.

**The fp4 arm cannot register until serve-time pool materialization for the fp4
(pair-record) storage geometry yields the deck's pool count (4,194,304) instead
of 5,315,552.** The program's assume ranges are correct for this deck (they
match the storage's own arena arithmetic). Two ways to unblock, in increasing
invasiveness: (1) fix the SDK materializer's pool derivation for
multiple-records-per-token / pair-record storage, or make the fp4 storage declare
the pool unit the materializer expects; (2) rebuild the program + storage with
pool 5,315,552 and a 46.95 GB arena — rejected here, since the storage header's
one-record-per-position design contradicts that count.

The prior lane's static gate (pair consistency at pool=4,194,304, all max_offsets
inside the 37 GB arena) passed because it substituted the deck's pool for
pool_arg. The serve materializer derives its own; that gap — static gate vs
runtime materialization — is what the gate did not cover.

## 6. GPU fault in cell (c) — boundary stop

The mismatched pair c (fp4 program + fp8 storage) registered, then the first
generate: IREE `driver_failure status=DATA_LOSS(15) "gpu.event_wait"`, kernel
`sq_intr error` ×7, `GPU reset succeeded`, `device wedged, but recovered through
reset`, one `*ERROR* Failed to initialize parser -125` at reset. 12:16:17
-05:00. Zero amdgpu lines in journal/dmesg since. Production restored 12:16:30
(unit active, drop-in 0 bytes, sha, /v1/models, verify generate rc=0), and a
second verify generate rc=0 at 12:24:49 — the iGPU is stable. Per the boundary
(trap 46 / "if GPU errors in dmesg, STOP"), the bisect stops at cell c. No
mismatched pair is served again.

## 7. Reproduction

`work/bisect/run_cell.sh <a|b|c|d> <arm> <deck> [cap_s]` (sha 8290217179bb…8cdc)
— P0 preflight (unit active, health, drop-in 0), P1 stop, P2 loose serve on
8402 (journal → serve.log), P3 poll /health+q /v1/status 5 s + CPU ticks
(utime+stime via pgrep -x loom-serve), P4 ready→16-token gen, on-fail hang
capture (ps -L, per-thread wchan+stack, status-last, health-last, fds), P5
restore, P6 verify (drop-in, unit, health, sha, models, gen, gpu journal).
Remote scripts: `work/bisect/remote-{probe1,probe2,build-arms}.sh`.
