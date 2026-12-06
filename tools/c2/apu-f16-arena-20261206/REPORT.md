# F16 arena window — final report (2026-12-06)

> The CPU-side build claim confirmation (43 % far, 200 VGPR, byte-identical donor
> object) lives in `BUILD-REPORT.md`. This report covers the serve window run.

**Verdict: NOT-SERVABLE — KEEP-BF.** The Stage 0 refutation gate HOLDS; the
variant is not servable because its first inference run faulted the GPU device
and wedged the box. The 261k/126k/admission legs did not run.

## Stage 0 (the refutation gate) — HOLDS

Live, against the running 0.3.0 runtime on the APU (strix-play), after
registering `Inkling-attnv2-f16arena-pool64` with the f16 `storage.loom`
(`d1b75d64`, 2048 B/position x 16 planes) and `ours_f16.llm` (`8b470204`, 5.9 MB):

| check | value |
|---|---|
| `memory_bytes` (cmd line + status, agree) | 68,719,476,736 B |
| `kv_position_bytes` / `plane_count` (storage.loom live) | 2048 / 16 |
| bytes per KV position | 32,768 |
| derived pool = memory / per-position | 2,097,152 == expected 2,097,152 (64 GiB) |
| dmesg fault delta across probe+register+status | 0 (27 -> 27, both historical) |

The 128 GiB figure (4,194,304 slots) never appears. The pool assertion the
whole f16 arena rests on is confirmed. `data/stage0.json` (evidence copy in
`data-evidence/`).

## What went wrong: first-run device fault

Timeline (UTC, 2026-12-06):

| time | event |
|---|---|
| 07:35 | window start; preflight clean (16 GB free, no KFD holders, no game, guard up) |
| 07:35–07:42 | pins frozen from the incumbent serve: 2k=391, 32k=17,534 (GOLDEN-HERON-4471), 180k=56,135; all dmesg-delta clean |
| 07:46 | production program verified: 180k prefill ran clean (129.2 s TTFT, 4471-heron byte-identical) |
| 07:54 | **candidate 1/3** registered (q0, 180k pin); first request (2k context, 32 max-tokens) hung — 0 delta for 370 s — serve logged `IREE HAL driver_failure code=DATA_LOSS(15) backend_result=0x9 message="gpu.event_wait"`; quality rows 503 model-unavailable |
| 07:57 | candidate package re-registered with fresh 261k pin; serve started clean (ready in ~40 s) |
| 08:00 | **candidate 2/3** (c261) warmup started (261k request) — hung |
| 08:03 | q0 candidate serve dead (31-min warmup timeout); restore begins |
| 08:05–08:09 | 261k candidate request completes at 269.7 s TTFT, **2/513 tokens** (401 stop, 612 finish) — serve logs `DEADLINE_EXCEEDED(4) 0x30000006e GPU terminal native access unproven; preserving ownership`; warmup then times out again |
| 08:09:13 | kernel: `ring comp_1.3.0 timeout, signaled seq=178491, emitted seq=178492`; ring reset fails (`failed to wait on hqd deactivate`), `GPU reset begin!`; `GPU reset(64) succeeded!`, "device wedged, but recovered through reset" |
| 08:09:15 | `MES failed to respond to msg=REMOVE_QUEUE`; "MES might be in unrecoverable state, issue a GPU reset"; second reset; `Pasid 0x9f8 destroy queue 1 failed, ret -110`; KFD queue teardown fails — **no recovery since** |
| 08:13+ | restore unit restarts: new serve process enters kernel D-state (`__flush_workqueue`), 11 ms total CPU, no `/dev/kfd` fd, never ready; readyz fails |

Attribution: between the last healthy observation (production program running
180k prefills at 07:46) and the first fault (q0 candidate's first request at
07:54), the only change was the f16 arena program (new `storage.loom` +
`ours_f16.llm`). Both candidate serves faulted at first kernel use on the same
`gpu.event_wait` path; the pin (production program) never faulted in the same
session. The kernel's ring dump names the processes holding the ring (including
labwc's compositor compute queue, which is always present on this box) — it is
not a job attribution.

**Quality status: NOT MEASURED.** All six quality rows (2k x6) returned HTTP
503 model-unavailable because the candidate serve died mid-session. This is a
device failure, not a quality judgment. No `token_mismatch` / `empty_output` /
`crash` verdicts can be drawn.

**Measurements: NOT RUN.** The 261k leg's warmup wedged the GPU (the ring
timeout above); 126k, admission, pf8k, dec4, and the far-kernel table were
never executed. The `driver_failure` evidence makes the numbers moot anyway:
the 2/513-token c261 sample is a fault artifact, not a speed sample.

## Box state (as of 09:10 UTC) — wedged, human reboot required

- No process can open `/dev/kfd`; the driver's KFD/MES state failed teardown.
- `cat /sys/class/drm/card0/device/gpu_busy_percent` → "Device or resource busy".
- `loom-serve-apu` unit: stuck D-state in a driver workqueue (11 ms CPU total,
  never ready); `halogen` and `strix-console` down (their pre-reset KFD
  contexts were destroyed by the GPU reset); `loom-pool-guard-apu` active.
- Desktop (labwc, pid 855949) alive. No game running (game-state confirmed
  before all heavy phases).
- AMDGPU devcoredump file created at the fault but 0 bytes.

Per the strix-play skill: host reboot is human-only (documented exception:
repeated failed amdgpu resets + wedged KFD — this is that case, but the
reboot itself is not agent-executable). No halogen restart was attempted
(would only add another D-state tenant). No module operations attempted.

## Disposition

1. **Keep the BF arena program as the registered production model** — it is
   what is registered and the one thing that works.
2. **Do not re-run the f16 arena program on this box** until (a) the box is
   rebooted by a human and (b) the first-run fault is triaged. The fault is
   reproducible (2/2 candidate serves, first kernel use, same IREE event path)
   and device-level (DATA_LOSS on `gpu.event_wait`, ring hang, MES teardown
   failure) — a kernel/driver interaction with the f16 program's queue or
   memory layout, not a quality issue.
3. Triage inputs preserved: `data-evidence/` (dmesg snapshot, both candidate
   serve logs, pin serve log, stage0/pins/plan/preflight/quality/records).
   The f16 program pair (`tools/c2/apu-f16-arena-20261206/variants/f16/`) and
   the BF control package stay in place for a post-reboot, single-request
   isolation run under supervision.

## Window bugs found and fixed during the run

- missing `global CUR` in `phase_preflight` / `main` (registration failed on
  the first launch, aborted at preflight with empty dmesg diff)
- `registration()` model-id pinning (post-restart probes hit the stale id)
- `PeakTrigger` never notified; `fit_key` token-count solver rewritten from
  step-based to calibrated two-point (pad-run) linear solve with exact
  verification (32k/126k/180k/261k all hit exact on the mock tokenizer)
- quality drift-check path prefix bug (walk started at `program/`, swapped
  file had bare `models/` prefix)
- warmup timeout raised 1800 s -> 3600 s (production 261k warmup alone is
  289 s plus a 180k prefill — the old budget could not complete a clean
  warmup on the pin either)

Window artifacts on the APU: `~/apu-f16-arena-20261206/` (logs, data,
results, decision.json final=NOT-SERVABLE, run.log).
