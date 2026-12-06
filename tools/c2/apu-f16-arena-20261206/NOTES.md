# f16 arena window — notes (2026-12-06)

## Status: ABORTED AT MEASUREMENT — NOT-SERVABLE, KEEP-BF, box wedged (human reboot required)

Full report: `REPORT.md`. Evidence: `data-evidence/` (local) + `~/apu-f16-arena-20261206/`
on the APU (serve logs, stage0.json, pins.json, dmesg snapshot, decision.json).

## Findings

1. **Stage 0 HOLDS.** Live readback against the running 0.3.0 runtime: f16
   storage.loom (2048 B/pos x 16 planes) gives 32,768 B/position;
   `memory_bytes` = 68,719,476,736 B (cmd + status agree); derived pool =
   2,097,152 == expected. The 128 GiB figure never appears.
2. **First-run device fault.** Both candidate serves faulted at first kernel
   use: `IREE HAL driver_failure code=DATA_LOSS(15) message="gpu.event_wait"`.
   The c261 candidate then hung ring comp_1.3.0 (seq 178491/178492); kernel
   GPU reset(64) succeeded but the follow-up MES queue teardown failed
   ("MES might be in unrecoverable state", "Pasid 0x9f8 destroy queue 1
   failed, ret -110"). The device has not recovered: no `/dev/kfd` opens,
   sysfs reads fail "Device or resource busy", the production unit is stuck
   D-state, halogen/strix-console down.
3. **Attribution.** Production (BF arena) program ran 180k prefills cleanly at
   07:46 UTC; first fault at 07:54 on the first candidate request; only
   change was the f16 program pair. Quality NOT measured (503s = serve dead),
   measurements NOT run (GPU wedged).
4. **Disposition.** Keep BF. Do not re-run the f16 program on this box until
   rebooted + triaged (reproducible, 2/2 serves, device-level). Investigation
   filed: `cac67780-3a8d-4c80-847f-025d712aeff1` (infrastructure).
5. **Window bugs fixed during the run** (committed with this window):
   missing `global CUR` (preflight/main), model-id pinning after unit
   restarts, PeakTrigger never notified, fit solver rewritten to calibrated
   two-point exact solve, drift-check path prefix, warmup budget 1800->3600 s.

## For the post-reboot triage run

- Single-request isolation: register candidate, send ONE 2k probe, watch
  serve log + dmesg. If it faults again, the f16 program's queue/memory path
  is the trigger; compare against a control run of the BF program on the same
  freshly-rebooted box.
- `devcoredump/data` was 0 bytes at this fault — consider enabling/verifying
  the coredump size limit before the next supervised run
  (`/sys/module/amdgpu/parameters/...` or the dmesg path in the skill §5.1).

## Recovery 2026-12-06 14:23Z (human-authorised reboot, no other tenant on the box)

The wedge was cleared by `systemctl reboot`, with the operator confirming strix-play had no other
tenant. Post-boot state, read back:

| check | result |
|---|---|
| uptime | `up 0 minute`, boot `2026-12-06 09:23:44` local |
| GPU | `gpu_busy_percent` = 0 (readable again), `/dev/kfd` present |
| `loom-serve-apu` | active, process state `Ssl` (was `Dsl`), `loom-pool-guard-apu` active |
| journal | 9 `{"event":"ready"}` records for the boot |
| dmesg | 0 matches for `unrecoverable|MES.*fail|ring .* timeout|amdgpu.*ERROR` |
| /v1/models | serves `inkling-apu-pool64` on :8402 |
| program on disk | `854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360` (BF), 5,909,119 B |
| probe | "product of 17 and 23" -> content `391`, finish `stop`, 64 completion tokens, 5 s wall, `cached_tokens` 0 |

So the box came back on BF, not on the quarantined variant: the variant was served from a scratch
package and the live model directory was never repointed at it. The recovery cost is one reboot and
no data; the cost of *not* knowing it needed one was 11 hours of a dead service that systemd still
reported `active`.

`/tmp/probe.json` is the raw reply. Nothing else was run on the card after the reboot beyond this
probe.
