# apu-prof-20261203 window 2 — two flush-interval IRPF bundles (decode + prefill)

Host: `strix-play` (`ssh austinsr@192.168.6.143`), service `loom-serve-apu.service`
(+ `loom-pool-guard-apu.service`), loom-serve 0.3.0, `gfx1151` APU, deck
`$HOME/loom-decks/inkling-apu-pool64.json`, model `inkling-apu-pool64`, rows 4,
context 196,608, `--memory_bytes=64gib`, program `llm.loom` sha256
`4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef`.
Artifacts in `$HOME/apu-prof-20261203/` on the box (bundles, `SHA256SUMS`, logs,
`*-requests.jsonl`, `*-summary.json`); copies of the small artifacts in this
directory. Window ran 12:44–13:15 EST (17:44–18:15 UTC) 2026-12-03.

Companion to `NOTES.md` (window 1), whose bundle `step4x192k.irpf` proved the
mechanism but retained only 4,096 of 426,074 dispatches (the producer's 4,096-record
ring, flush-on-exit only). Window 2 re-captures with
`--device_profiling_flush_interval_ms=200` so the ring drains every 200 ms.

## Headline

- The combined family **`dispatch-events,queue-events,executable-metadata` was
  accepted** (instance ready in 10 s; no fallback to plain `dispatch-events` needed).
  `queue-events` and `executable-metadata` both produced data (14,490 / 12,295 queue
  events; 184 / 89 code objects in the two bundles).
- **The 200 ms flush works**: both bundles are non-zero *while the instance is still
  running* (decode: 79,917,056 B pre-SIGTERM → 80,061,025 B after exit; prefill:
  12,595,200 B → 12,598,387 B) — versus 0 B while running in window 1.
- **Truncation is gone for practical purposes but not literally zero** (the ring still
  overflows during prefill bursts at a 200 ms interval):
  | bundle | kept | dropped | kept % |
  |---|---|---|---|
  | `step4x192k.irpf` (window 1, no flush) | 4,096 | 421,978 | 1.0 % |
  | `decode4x192k.irpf` (200 ms flush) | **866,090** | 51,676 | 94.4 % |
  | `prefill4x192k.irpf` (200 ms flush) | **115,526** | 8,343 | 93.3 % |
  Counts from `/home/austinsr/rocprofgui/target/release/profile-core` on venus
  (`metadata.hrxDispatchCount` + the reader's TRUNCATED warning naming the producer's
  `dropped_record_count`); the kept lists match (`len(dispatches)` == kept count).

## Baseline (before touching anything)

```
systemctl show loom-serve-apu.service   → ActiveState=active, MainPID=390374
systemctl show loom-pool-guard-apu.service → ActiveState=active, MainPID=390445
sha256sum $HOME/models/Inkling-attnv2-pool64/program/llm.loom
  → 4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef
curl http://127.0.0.1:8402/v1/status → registration: ready, ctx 196608
391 probe (max_tokens 64, temperature 0.0) → content '391', usage 29/50/79, wall 1.197 s
```

## Commands

1. Stop (guard first — it restarts the serve unit; stopping it after serve would let it
   take the device back):

   ```
   sudo -n systemctl stop loom-pool-guard-apu && sudo -n systemctl stop loom-serve-apu
   ```

   Verified after stop: both `ActiveState=inactive, MainPID=0`, `fuser -v
   /dev/dri/renderD128 /dev/kfd` → no holders, port 8402 free.

2. Profiled instance — production ExecStart, `--listen` narrowed to `127.0.0.1`, plus the
   three profiling flags (`start-prof.sh`, committed here, runs on the box):

   ```
   cd /home/austinsr/loom03
   LD_LIBRARY_PATH=/home/austinsr/loom03/lib nohup /home/austinsr/loom03/bin/loom-serve \
     --device="amdgpu://id/000000e200000080ae8bb2b429a187f4?completion_spin_ns=4294967295" \
     --model=/home/austinsr/loom-decks/inkling-apu-pool64.json \
     --pool_backing=elastic --parameter_idle_ms=0 --memory_bytes=64gib \
     --listen=127.0.0.1:8402 \
     --device_profiling_mode=dispatch-events,queue-events,executable-metadata \
     --device_profiling_flush_interval_ms=200 \
     --device_profiling_output=/home/austinsr/apu-prof-20261203/decode4x192k.irpf \
     > /home/austinsr/apu-prof-20261203/serve-decode4x192k.log 2>&1 &
   ```

   Ready signal: `/v1/status` registration=ready (10 s). Log line:
   `{"event":"ready","address":"127.0.0.1:8402","models":1}`.
   Before the big round, one 48-token smoke request ("Count from 1 to 10 in words")
   proved dispatch recording + periodic flush end-to-end: instance stayed alive and the
   bundle was already 4,313,088 B. **Note:** the smoke's dispatches are the first records
   in `decode4x192k.irpf` (a ~30-token-context mini decode, ~48 steps), separable by
   timestamp from the 192 K round that follows.

3. Capture A (decode): `prof2x192k.py decode` (committed here) — the exact r1 strings of
   the apu-4x192k-20261203 window (seeds 11..14, same sha-verified reconstruction and
   `/tokenize` re-measurement as `prof4x192k.py`, band 191,000–192,000), four concurrent
   non-streaming requests, `max_tokens=256`, sampling
   `{"temperature":1.0,"top_p":1.0,"top_k":20,"min_p":0.0,"seed":1234}`.

4. Stop A: `kill -TERM` → exited in ~5 s, device released (`NO_HOLDERS`), final flush on
   exit. Restart the same instance with `--device_profiling_output=…/prefill4x192k.irpf`
   (same mode/flags; ready in 10 s).

5. Capture B (prefill): `prof2x192k.py prefill` — one 191,996-token request (s1),
   `max_tokens=16`, same sampling.

6. Stop B, then restore with the sanctioned tool:

   ```
   bash $HOME/apu-scaling-20261203/serve_deck.sh $HOME/loom-decks/inkling-apu-pool64.json \
     inkling-apu-pool64 64gib prof2-20261203T181409Z
   ```

   (unit files were already at baseline values, so the re-render is byte-equivalent;
   backups in `$HOME/deploy-backups/*.pre-prof2-20261203T181409Z.20261203T181412Z`.)

## Capture A — decode (4 x ~192 K, max_tokens=256)

Round wall: **1,249.7 s** (window 1's 16-token round was 1,212.4 s; the extra ~240 decode
steps per row cost ~37 s of wall, i.e. ≈ 0.154 s/decode-step with all four rows
generating — consistent with the ~0.183 s/step extrapolated from the 512-token r1).

| session | /tokenize measured | usage prompt/compl/total | wall (s) | finish |
|---|---|---|---|---|
| decode4x192k-s1 | 191,996 | 192,011 / 256 / 192,267 | 1,249.378 | length |
| decode4x192k-s2 | 191,971 | 191,986 / 256 / 192,242 | 1,249.533 | length |
| decode4x192k-s3 | 191,996 | 192,011 / 256 / 192,267 | 1,249.640 | length |
| decode4x192k-s4 | 191,996 | 192,011 / 256 / 192,267 | 1,249.686 | length |

All HTTP 200, `cached_tokens` 0 (fresh instance). The 15-token offset between measured
and `prompt_tokens` is the chat template (same as window 1). 256 x 4 rows = 1,024 decode
steps: total producer dispatches 917,766 (kept+dropped) vs 426,074 in window 1, i.e. the
~960 extra steps contribute ≈ 490 dispatches/step.

## Capture B — prefill (1 x 191,996, max_tokens=16)

Round wall: **271.1 s** (request wall 271.055 s), usage 192,011 / 16 / 192,027, finish
`length`, HTTP 200, `cached_tokens` 0. A *single* row's 192 K prefill takes 271 s versus
~1,209 s of the four-row window-1 round — the 4-row prefill is ≈ 4.5x slower than one
row, so the pool's 4-way prefill parallelism is not throughput-neutral (the rows
serialize/content on the single iGPU far more than they divide the work).

## Bundles

```
decode4x192k.irpf   80,061,025 B  45739a1f3598a24f976918df669cabadf43c20572f1f05e4dd07dd6bde6f6fa9
prefill4x192k.irpf  12,598,387 B  b5dc6a38b16abb63a17e6ac0a45189a0805542163b58becad600f2486e4e4976
```

`$HOME/apu-prof-20261203/SHA256SUMS` holds both lines (plus the window-1
`step4x192k.irpf` line). Live (pre-SIGTERM) sizes 79,917,056 B and 12,595,200 B — the
delta is the final flush at exit. First 12 bytes of both: `49 52 50 46 02 00 …`
("IRPF", v2) — verified by the reader, not just a header check.

## Records kept vs dropped (reader: rocprofgui profile-core, venus, RUSTUP_TOOLCHAIN=1.93)

`profile-core <bundle>` (headless; prints the whole capture as JSON):

| bundle | hrxDispatchCount (kept) | dropped (producer's counter, in reader warning) | total | queue events | code objects |
|---|---|---|---|---|---|
| step4x192k.irpf (window 1) | 4,096 | 421,978 | 426,074 | 0 (dispatch-only mode) | 52 |
| decode4x192k.irpf | 866,090 | 51,676 | 917,766 | 14,490 | 184 |
| prefill4x192k.irpf | 115,526 | 8,343 | 123,869 | 12,295 | 89 |

The reader's exact warning (both new bundles): *"IRPF dispatch-events chunk is
TRUNCATED: the producer dropped N record(s) from this stream. … The native AMD GPU
driver keeps a bounded ring per queue between flushes; re-capture with a periodic flush
(—device_profiling_flush_interval_ms) or a narrower filter."* So the residual drops are
ring overflows **between** the 200 ms flushes, concentrated in the prefill bursts
(> ~20 K dispatches/s into a queue for > 200 ms). A shorter interval (e.g. 50 ms) would
reduce the residual; 200 ms was the specified value and was kept.

## Restore verification

`serve_deck.sh` output (label `prof2-20261203T181409Z`):

```
ready t=9s registration=ready
status ctx/commands/kernels/errors/pool_limit_bytes: 196608 92 1587 0 68719476736
completion probe: 17 x 23 -> '391'
OK: inkling-apu-pool64 served at --memory_bytes=64gib from /home/austinsr/loom-decks/inkling-apu-pool64.json
```

Post-restore battery (`verify-prod.sh`, committed here):

```
loom-serve-apu:   ActiveState=active, MainPID=395396
loom-pool-guard-apu: ActiveState=active, MainPID=395463
registration: ready; ctx 196608, commands 92, kernels 1587, errors 0
pool reserved_bytes: 17384951808, backing: elastic
/v1/models: ['inkling-apu-pool64']
sha256sum …/program/llm.loom → 4632583b80b36cfe0795e9176fb973d6f69ca99a58afc52249271b502fb315ef  (== baseline)
fuser /dev/dri/renderD128 → held by the unit's loom-serve (395396) only
391 probe: content '391', finish stop, usage 29/50/79, wall 1.206 s
```

Final re-check a few minutes later: same (active/ready, holder 395396).
`halogen.service` untouched; no builds or installs on the box; only the two loom units
were stopped/started.

## Safety machinery (this window)

Local orchestrator `run.sh` (kept in `/tmp/apu-prof2/` on venus, not committed — it is
box-specific glue): every ssh call wrapped in a hard `timeout`, all wait loops bounded,
`ERR/INT/TERM` trap runs the restore procedure, plus a background watchdog that restores
if the orchestrator dies with production down (it never fired; it exited on
"run finished"). The profiled-instance scripts (`start-prof.sh`, `stop-prof.sh`) and the
workload (`prof2x192k.py`) are committed here; their box-side copies were sha256-verified
after scp (see run log `02-scripts.txt`).

## Deviations from the plan

- One 48-token smoke request was fired at the start of the decode instance (after
  readyz, before capture A) to prove the combined family + 200 ms flush on a live path;
  its dispatches are the first records of `decode4x192k.irpf`. The prefill bundle has no
  smoke.
- A 5.5 KB `loom-serve --help` dump was written to `/tmp/loomsrv-help.txt` on the box
  (diagnostic only; the only write outside `$HOME` in the window).
- Combined family accepted on first attempt, so the `dispatch-events` fallback path was
  never exercised.

## What the bundles should now answer

- Decode: the 1,024 decode steps (plus the 48-step smoke) with per-kernel dispatch
  records — `g_ink_attn_split_span_l1` once per step per row, and the queue
  interleave of the four rows (5 queue blocks + 14,490 queue events).
- Prefill: one row's 48-chunk (4,096-token) prefill of 191,996 tokens without decode
  noise — where the 271 s goes, per kernel, with the same queue detail.
- Code-object/executable-metadata blocks join kernel names to the dispatch records
  (184 / 89 objects recorded).
