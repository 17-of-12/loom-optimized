# APU-SUBMISSION-20261202 — how one decode step reaches the GPU: one burst, one doorbell, one wait

Box: balthasar (192.168.4.14, gfx1151 Strix Halo, 32 CU, LPDDR5X-8000), `loom-serve` 0.3.0,
deck `k-r8-p4096`. Date: 2026-12-02. Scope: read-only, source-level audit of the submission
path in `/home/user/projects/inkling/reference/hrx-system/` (line numbers verified today),
plus the existing APU measurements in `tools/c2/apu-profile-20261202/`. This document is the
evidence record for the correction block in `docs/APU-TIMING-20261202.md` (its §3–§6
interpreted the Δ gap as per-launch host cost; that reading is refuted below).

## Answer (read this first)

**One decode step is one Loom command, recorded once into one reusable HAL command buffer,
submitted with one non-blocking `iree_hal_queue_execute` (one AQL ring write, one doorbell),
after which the host blocks exactly once — on the step's completion/feedback semaphore.
There is no per-dispatch enqueue, per-dispatch doorbell, and no host wait between dispatches.
The host is not the per-step bottleneck.**

All ~1,339 dispatches of a step travel as blocks inside that single AQL submission packet, and
the per-dispatch start/end timestamps in the dispatch-events profile (the "CU" spans) are
stamped by **GPU firmware on the device** (`packet.h:101-104`). Therefore Δ = CU-sum − wall
(34.2 ms of the 61.7 ms 1K step in the APU-TIMING §3 table) is **device-side** time —
firmware per-packet overhead and span overlap between dispatches — not host re-entry time.

## Code trace (evidence)

All paths under `/home/user/projects/inkling/reference/hrx-system/`.

1. **Record — one command per step, one buffer.**
   `loom/src/loom/serve/service/text/stages.c:306-326` — `loom_serve_text_record_execute`
   iterates the step's stages and records each stage's *whole program* once into
   `stage->command` via `loom_runtime_jit_stage_record` (`stages.c:319-321`; definition
   `loom/src/loom/runtime/program/jit.c:1737-1776`, `range == NULL` → full program). The
   stage binding exposes exactly that one command buffer:
   `stages.c:383-405` (`.command_buffer = stage->command`, `stages.c:396`).
2. **One buffer holds every dispatch.**
   `loom/src/loom/runtime/command/hal_command_buffer.c:366-446` —
   `loom_cmd_program_hal_record`: `iree_hal_command_buffer_begin` (`:373`), records all
   barrier waves (i.e. all ~1,339 dispatches), `iree_hal_command_buffer_end` (`:440`). The
   buffer is reusable: `loom/src/loom/runtime/execution/execution.h:146-150` —
   "Enqueues reusable commands … Success returns an accepted submission value, not a
   completed result."
3. **One non-blocking submit per step.**
   `loom/src/loom/runtime/program/module.c:147-148` —
   `loom_runtime_execution_execute(module->execution, stage->command_buffer, table,
   out_value)`, once per stage invocation, i.e. once per decode step.
   `loom/src/loom/runtime/execution/execution.c:315-339` — a single
   `iree_hal_queue_execute` (`:330-332`); the step's timeline value advances once
   (`:334`); the function returns immediately with the accepted submission value.
4. **Driver: one ring write, one doorbell, no wait.**
   `runtime/src/iree/hal/driver/amd/gpu/queue/aql/queue.c:1390-1449` —
   `iree_hal_amd_gpu_aql_queue_execute`: acceptance flag check (not a capacity wait), one
   profile operation per execute when dispatch-events capture is on, one submission built
   from the single command buffer (`:1440-1443`), then
   `iree_hal_amd_gpu_aql_queue_enqueue_entry` (`queue.c:847-862`) — a pure publisher-ring
   enqueue plus handoff notify (the doorbell). No wait, no capacity block, no per-dispatch
   work. The publisher worker then issues the single AQL packet
   (`queue.c:480`, `iree_hal_amd_gpu_aql_publish_execute`); every dispatch block lives in
   that one packet.
5. **The spans are stamped by firmware, on the device.**
   `runtime/src/iree/hal/driver/amd/gpu/queue/aql/packet.h:101-104` —
   `start_timestamp` "Firmware packet-start clock tick when queue profiling is enabled",
   `end_timestamp` "Firmware packet-end clock tick, published before completion". The CU
   spans in the profile are written by the device, not by the host.
6. **One host wait per step.**
   The only two host-block primitives of the execution API are
   `loom_runtime_execution_wait` (`execution.c:495-500`, work semaphore) and
   `loom_runtime_execution_feedback_wait` (`execution.c:501-506`, feedback semaphore;
   declared `execution.h:190-200`). The host reads the step's output only after the
   feedback wait for the step's single submission value — one block per step. The image
   service shows the per-step usage explicitly (`service/image/model.c:1390,1393`); the
   text service uses the same execution object through the frontier
   (`module.c:208-221`).

## Why this refutes the re-entry reading of Δ

- A host-block story (queue drains between dispatches; host re-enters per launch) implies
  **CU-sum ≤ wall in every regime**: if the host waits between dispatches, the device spans
  are disjoint and contained in the wall that started at first submit. CU-sum > wall proves
  the spans *overlap on the device* — possible only because all dispatches were already
  resident in one burst.
- CU-sum exceeds wall in the solo single-request arms with no GPU co-tenant
  (`tools/c2/apu-profile-20261202/decomp.json`; cont-M arms f10k2/f127k ran with the
  llama.cpp CPU burn as the only co-tenant): f10k2 wall 27.6 ms vs CU-sum 31.63 ms;
  f127k wall 80.12 ms vs CU-sum 106.72 ms. (a1k: 61.65 vs 92.32 ms; a10k: 67.6 vs 72.97 ms —
  the argument does not depend on the regime, but these are the clean cases.)
- `host_execution_function_total=0` / `host_execution_queue_total=0` in the serve logs is
  **structural**, not "missing attribution": the AMD GPU profile driver supports only
  QUEUE_EVENTS | DISPATCH_EVENTS | EXECUTABLE_METADATA
  (`runtime/src/iree/hal/driver/amd/gpu/profile.c:626-633`; any other family →
  `IREE_STATUS_UNIMPLEMENTED`). The host-execution family is never emitted for this
  driver, so those counters had nothing to sum.

## What Δ is, then (device-side)

Per-dispatch firmware packet processing (each dispatch is a block the firmware services and
timestamps inside the submission packet) plus span overlap between consecutive dispatches —
at 1K the small kernels (2–5 µs) finish while successors are already scheduled. The
magnitudes are the unchanged §3 measurements of `docs/APU-TIMING-20261202.md`
(decomp.json: 30.67 ms @1K, 4.03–5.37 ms @10K, 26.6 ms @127K). The §2 microbench
(24.8 µs isolated / 2.9 µs at batch 128) measures host submit→completion wall for a trivial
kernel and remains a valid *host-side submit latency* datum — but it is not what Δ is, and
its coincidence with Δ/launch at 1K is a coincidence, not evidence of per-launch host work.

## Unresolved question (open)

**Is the per-packet firmware overhead reducible by splitting the step across the four
provisioned queues?** The splitting mechanism already exists but is wired to image models
only:

- `loom/src/loom/runtime/program/stage_table.c:100-131` —
  `loom_runtime_stage_table_record`: when `options->command_quantum` is 0 it appends the
  whole stage as a single part (`:104-106`, one command buffer); when non-zero it splits the
  program into `command_quantum`-sized ranges, each becoming its own part/submission.
- `loom/src/loom/serve/server/configuration.c:373-385` — `command_quantum` is parsed
  (`:381`) into **`image->command_quantum`** (`:385`) inside the *image* model
  configuration (field defined at `:457`); it flows to the image service
  (`service/image/model.c:555,735`, `model_registration.c:292`). The text model
  configuration does not parse it, so a text decode step always records as one whole
  command.

Named test: thread `command_quantum` through the text model configuration into the
stage-table options, then A/B a 1K and a 127K decode arm (wall + CU-sum + per-dispatch
spans) against the single-command baseline — first in a quiet window, since all Δ numbers
so far are contended.

## Provenance / scope

Read-only audit; no code changed, no APU load, no service change. Line numbers verified
2026-12-02 against `/home/user/projects/inkling/reference/hrx-system/`. Measurements:
`tools/c2/apu-profile-20261202/` (decomp.json, serve/driver a1k\*, a10k\*, f10k2\*,
f127k\*) + APU `~/apuprof/`. The superseded claim lives on, marked, in
`docs/APU-TIMING-20261202.md` (correction block) and in `FINDINGS.md` (correction entry).
