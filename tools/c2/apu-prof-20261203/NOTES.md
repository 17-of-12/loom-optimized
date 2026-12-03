# apu-prof-20261203 — first IRPF dispatch bundle for the four-row 192K step

Host: `strix-play` (`ssh austinsr@192.168.6.143`), service `loom-serve-apu.service`
(loom-serve 0.3.0, `gfx1151` APU, deck `$HOME/loom-decks/inkling-apu-pool64.json`,
model `inkling-apu-pool64`, rows 4, context 196,608, `--memory_bytes=64gib`,
program `llm.loom` sha256 `4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`).
Artifacts live in `$HOME/apu-prof-20261203/` on the box (bundle, `SHA256SUMS`, logs,
`requests.jsonl`, `summary.json`, probe bundle).

## Headline

`--device_profiling_mode=executable-traces` (the family the task specified) is **accepted by the
CLI but rejected at runtime** by the amdf backend: the profiled instance exited at startup with

```
runtime/src/iree/hal/driver/amd/gpu/profile.c:633: UNIMPLEMENTED; unsupported GPU profiling data families 0x40
```

and the binary strings name the hardware reason: *"GPU has no coherent host-visible control and
executable backing profile"* — the 8060S has no such profile, so `executable-traces` cannot work
on this box in this build. The full family list (from the `--device_profiling_mode` flag help in
`$HOME/loom03/bin/libiree.so`) is:

```
['queue-events', 'host-execution', 'device-queue-events', 'dispatch-events', 'memory-events',
 'device-metrics', 'command-region-events', 'counters', 'counter-ranges',
 'executable-metadata', 'executable-traces']
```

The probe (below) established that `dispatch-events` **does** work on this APU and produces a
genuine IRPF bundle, so the four-row 192K step was captured with `dispatch-events`. The bundle
was written to the task-specified path `$HOME/apu-prof-20261203/step4x192k.irpf`.

## Baseline (before touching anything)

```
$ systemctl show loom-serve-apu.service -p ExecMainPID,ActiveState
ActiveState=active
ExecMainPID=369036
$ sha256sum $HOME/models/Inkling-attnv2-pool64/program/llm.loom
4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef  /home/austinsr/models/Inkling-attnv2-pool64/program/llm.loom
$ curl -s http://127.0.0.1:8402/v1/status   (registration state)
"registration":"ready"   (model inkling-apu-pool64, ctx 196608, pool elastic 64gib)
$ completion 17*23, max_tokens 16
usage {"prompt_tokens":28,"completion_tokens":16,"total_tokens":44} — all 16 tokens went to
reasoning_content ("The user wants just the number for 17*23. Compute:"), content empty,
finish_reason length. (The restore-time 391 probe used max_tokens 64, temperature 0.0.)
```

## Commands

1. Stop (guard first — it is a pin/trim/**restart** supervisor for the serve unit; stopping it
   after serve would let it bring serve back and take the device):

   ```
   sudo -n systemctl stop loom-pool-guard-apu && sudo -n systemctl stop loom-serve-apu
   ```

   Device-free check: `fuser -v /dev/dri/renderD128 /dev/kfd` → no holders; port 8402 dead.

2. Profiled instance (mirrors the production unit's ExecStart; only `--listen` narrowed to
   `127.0.0.1` and the two profiling flags added). First attempt with
   `--device_profiling_mode=executable-traces` → died at startup with the UNIMPLEMENTED message
   above (that log was overwritten by the next attempt's `serve.log`; the message was captured
   in the run report). Probe (one small request per family) → `dispatch-events` comes up ready and writes a
   real bundle; the probe bundle is kept as `probe-dispatch.irpf`. Main instance:

   ```
   cd /home/austinsr/loom03
   LD_LIBRARY_PATH=/home/austinsr/loom03/lib nohup /home/austinsr/loom03/bin/loom-serve \
     --device="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295" \
     --model=/home/austinsr/loom-decks/inkling-apu-pool64.json \
     --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib \
     --listen=127.0.0.1:8402 \
     --device_profiling_mode=dispatch-events \
     --device_profiling_output=/home/austinsr/apu-prof-20261203/step4x192k.irpf \
     > /home/austinsr/apu-prof-20261203/serve.log 2>&1 &
   ```

   Ready: `curl http://127.0.0.1:8402/readyz` → 200 `{"status":"ready"}`.
   **Note:** the task said to wait for `/v1/readyz` — that path 404s ("unknown service
   endpoint"). The actual routes (binary help text: *"`/healthz` and `/readyz` report server
   availability; `/v1/status` reports registration progress*") are `/readyz` and `/healthz` at
   the root; the previous windows' harness (`bench4x192k.py`) waited on
   `/v1/status` registration=ready instead.

3. Workload (`prof4x192k.py`, committed in this directory, runs on the box): the exact r1
   strings of the apu-4x192k-20261203 window — `prompt_for(chars, seed)` from
   `$HOME/apuprof/driver.py` (sha256 `80088d48…`, the same file that window imported),
   seeds 11..14, same `X-Loom-Session` ids `4x192k-s1..s4` — reconstructed, sha256-verified
   against `$HOME/apu-4x192k-20261203/prompts.json`, and **re-measured through `POST /tokenize`**
   (band 191,000–192,000 enforced), then fired as four concurrent non-streaming requests,
   `max_tokens 16`, sampling `{"temperature":1.0,"top_p":1.0,"top_k":20,"min_p":0.0,"seed":1234}`.

   Recovery detail that cost one failed attempt: `prompts.json` records `chars` = the length of
   the **generated** string, but `prompt_for(n, seed)` takes the size-search target `n` and
   emits more than `n` chars (documented in the apu-4x192k REPORT). Reconstructing with
   `prompt_for(recorded_chars, seed)` therefore mismatches. The builder inputs were recovered by
   brute force over `n ∈ [L-130, L+5]` against each recorded sha256:

   | key | seed | builder input `n` | generated len | /tokenize re-measure | recorded sha256 (verified) |
   |-----|------|-------------------|---------------|----------------------|----------------------------|
   | s1  | 11   | 528908            | 529038        | 191,996              | `6e1307931d75…`            |
   | s2  | 12   | 528879            | 529009        | 191,971              | `633115718487…`            |
   | s3  | 13   | 528856            | 528986        | 191,996              | `87c5f0354d62…`            |
   | s4  | 14   | 528904            | 529034        | 191,996              | `9a540a02d3a9…`            |

   (`usage.prompt_tokens` = /tokenize count + 15 chat-template tokens — same offset the
   apu-4x192k window observed.)

4. Stop + bundle: `kill -TERM <pid>` → exited in 5 s, bundle flushed at exit (the file stays 0
   bytes while the instance runs; `--device_profiling_flush_interval_ms` defaults were not
   probed).

## Profiled run — timings and the four requests

Round wall: **1212.4 s** (≈ 20 min 12 s; the apu-4x192k window's r1 with max_tokens 512 was
1303.1 s, so the 16-token cap saved ~90 s of decode, as expected for prefill-dominated work).

| session | measured input tokens (/tokenize) | usage prompt_tokens | completion_tokens | wall (s) | finish |
|---------|-----------------------------------|---------------------|-------------------|----------|--------|
| 4x192k-s1 | 191,996 | 192,011 | 16 | 1212.243 | length |
| 4x192k-s2 | 191,971 | 191,986 | 16 | 1212.085 | length |
| 4x192k-s3 | 191,996 | 192,011 | 16 | 1212.345 | length |
| 4x192k-s4 | 191,996 | 192,011 | 16 | 1212.391 | length |

All HTTP 200, `cached_tokens` 0 (fresh instance), all four rows generating concurrently.

## Bundle

```
$ ls -l $HOME/apu-prof-20261203/step4x192k.irpf
-rw-r----- 1 austinsr austinsr 1094728 Dec  3 12:16 step4x192k.irpf
$ sha256sum step4x192k.irpf   (also in $HOME/apu-prof-20261203/SHA256SUMS)
96f1e7802a174bfcdcd77618cc0cb3534c28f2f4ad62110c42164792bd9343b6  step4x192k.irpf
first 12 bytes: 49 52 50 46 02 00 00 00 18 00 00 00   ("IRPF", version 2, header size 0x18)
```

Size 1,094,728 bytes (1.04 MiB) — non-trivial, above the 1 MiB expectation. The header carries
total size (1,094,728) and a block count (151). Structure walked by tag scan: `session`,
`devices` (amd-gpu), 5× `queues`, 2× `command-buffers` (startup), ~74 executable groups
(`executables` / `executable-functions` / `executable-code-objects` / `executable-code-object-loads`)
naming real model kernels (e.g. `g_prep_q8_0_q4_0`), then the terminal `dispatch-events` block,
then a trailing `session` block.

Workload-attribution check: the probe instance (one 4,036-token request) produced
`probe-dispatch.irpf` (1,495,618 B, sha256 `9b7b076ed573dac1b5469806df4c4ffe90c409acf0c4fa964c0fd525a8124ded`,
kept in the same directory) whose `dispatch-events` payload-size field is 21,839, versus
**421,978** in `step4x192k.irpf` — a ~19× ratio consistent with 4×192K vs 1×4K of prefill.
The dispatch-events payload also contains ~10.6k u64 values in the nanosecond-timestamp range.

## Restore verification

Restored with `bash $HOME/apu-scaling-20261203/serve_deck.sh $HOME/loom-decks/inkling-apu-pool64.json
inkling-apu-pool64 64gib prof-20261203` (unit files were already at baseline values, so the
re-render is byte-equivalent; backups of both units taken to
`$HOME/deploy-backups/*.pre-prof-20261203.20261203T171933Z`, shas recorded in
`shas.pre-prof-20261203.20261203T171933Z`). Output:

```
ready t=6s registration=ready
status ctx/commands/kernels/errors/pool_limit_bytes: 196608 92 1587 0 68719476736
completion probe: 17 x 23 -> '391'
OK: inkling-apu-pool64 served at --memory_bytes=64gib from /home/austinsr/loom-decks/inkling-apu-pool64.json
```

Post-restore checks:

```
systemctl show loom-serve-apu.service -p ExecMainPID,ActiveState  → ActiveState=active, ExecMainPID=390374
systemctl show loom-pool-guard-apu.service -p ExecMainPID,ActiveState → ActiveState=active, ExecMainPID=390445
/v1/status  → inkling-apu-pool64 registration: ready
/v1/models  → ['inkling-apu-pool64']
sha256sum $HOME/models/Inkling-attnv2-pool64/program/llm.loom
→ 4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef   (== baseline)
completion (max_tokens 64, temperature 0.0) 17*23 → content '391', usage 28/51/79
fuser /dev/dri/renderD128 → held by the unit's loom-serve (390374) only
```

`halogen.service`, `/opt/loom`, port 8081, casper: untouched. No builds or installs on the box.

## What the bundle should tell us once a reader exists

- The four concurrent 192K prefills share one pool: per-queue dispatch timelines for the
  ~768K input tokens (48 prefill chunks × 4 rows, `prefill_capacity` 4096) — where the 8060S
  spends the ~1210 s round wall, per-kernel (the executable groups give the kernel names and
  code objects to join against).
- Overlap/serialization of the four rows' dispatches on the queues (the 5 `queues` blocks),
  i.e. whether the rows interleave or queue behind each other, and the gap between
  submit and completion timestamps (the ns-range u64 pairs).
- Command-buffer granularity: 2 command-buffer blocks in the main bundle vs 3 in the probe —
  a reader should show whether the 4×192K round's command buffers are recorded at all or
  whether dispatch-events alone carry the per-dispatch detail.
- The 16-token decodes (4 rows × 16 steps) interleaved with prefill — the draft_depth-0 path.

## What I could not determine

- **Whether the specified family was ever going to work.** `executable-traces` is hard-
  unsupported by the amdf backend in loom-serve 0.3.0 on gfx1151 (profile.c:633; the GPU "has
  no coherent host-visible control and executable backing profile"). The task's "verified" fact
  covered CLI acceptance only. No build/install was in bounds to change this.
- **The other families.** Only `dispatch-events` (main run) and `dispatch-events` (probe) were
  exercised. `counters`/`counter-ranges` (strings: *"GPU queue profiling does not support
  hardware counters"*), `device-metrics`, `executable-metadata`, `queue-events`,
  `host-execution`, `device-queue-events`, `memory-events`, `command-region-events` were not
  tested — each would need its own window (device is single-holder).
- **IRPF v2 event semantics.** The format is only partially walked (header, block tags, the
  dispatch-events payload-size field, timestamp-range heuristics). Event record layout, the
  meaning of the 88-byte post-tag record, and why the probe bundle carries more executable
  groups than the main bundle (cold vs warm code-object load state between the two instances)
  are undetermined without the writer's spec or a reader.
- **Flush behavior.** The bundle is 0 bytes until process exit (SIGTERM flush ≈ 5–10 s for
  ~1 MB). The default `--device_profiling_flush_interval_ms` was not probed; a longer run's
  intermediate state is therefore unknown.
- **Why usage content was empty**: with `max_tokens 16` all completion tokens go to
  reasoning_content (the model's default reasoning level is `high`); the 391 answers in this
  report use `max_tokens 64` / `temperature 0.0` as the project's probe does.
