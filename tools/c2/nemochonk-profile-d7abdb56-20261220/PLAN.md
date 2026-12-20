# A3 re-profile on `d7abdb56` — leased card window plan (2026-12-20)

**Bundle:** A (NemoChonk `d7abdb56` bucket roofline + top-bucket design round)
**Task:** A3 re-profile on the current pin `d7abdb56b95e6f542b46dfe6c354befefad24495`
(trap 47b: a measurement is valid only for the artifact it was taken on; the
`0f0e1e17` capture cannot be reused for A5). This directory is the d7abdb56 capture;
`tools/c2/nemochonk-profile-0f0e1e17-20261219/` stays untouched as historical evidence.

**Device / host:** strix-play (192.168.6.143), gfx1151 Radeon 8060S, 40 CU, 124.5 GiB unified.
**Production service (must be live after every exit path):** `loom-serve-apu` :8402 serving
`inkling-apu-pool64-d3-rebased` — deck `6db07d0a50da0eb11da776c9f9ff99548dd6e27363bd471e9895c1c4819bef07`,
program `7f5aefe6f9d12452a7ee3ad2cf6f07650485a17487f8ae56edf5d7eb7f3a1dbe`,
storage `8d386b65e7f3d79ace45c4b8fa3550c5db02989283d219f1ecd32075781d96ce`
(`lean-kernel:docs/34-DEPLOYMENT-LEDGER.md` row 25). Never leave NemoChonk serving.

**Package under profile:** `/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-d7abdb56`
(materialized by hardlink clone + the 6-file swap; identity record:
`tools/c2/nemochonk-d7abdb56-rebase-20261219/records/identity.json`).
Served by `/home/austinsr/loom03/bin/loom-serve` (`loom-serve 0.3.0 (commit e2c41a720363...)`,
the same binary the production unit uses) — no `/opt/loom` write, no Inkling model-dir write.

**Lease:** `window-lease.py --hold --owner bundle-a-profile-d7abdb56
--deck-sha 5e47fad14bd9a56f27180afbcc09308484339fb1df62424f7c83cbd019b765d0`
(the d7abdb56 package's materialized `model.json` sha256; it is byte-identical to the
0f0e1e17 `model.json` — shared inode 28710690 — per the rebase record, so the deck
identity is the same value the previous window recorded). The old lease
`bundle-a-profile-0f0e1e17` ended 2026-12-19T17:11:05Z and is expired; `opt-preflight.sh
--card` only probes, it does not hold.

## Shapes (identical to the proven 0f0e1e17 A3 kit)

| kind | prompt | max_tokens |
|---|---|---|
| short  | `What is 17 x 23? Reply with only the number.` (44 chars) | 64 |
| 2k     | pangram paragraph x 80 (12,880 chars) | 64 |
| 32k    | pangram paragraph x 1200 (193,200 chars) | 16 |

Prompt/completion token counts are taken from each capture's own `/v1/chat/completions`
usage block (the d7abdb56 `encode.loom` changed, so the 0f0e1e17 counts are not assumed).

## Profiling route (no MCP execute tools)

`loom-serve --device_profiling_mode=dispatch-events,executable-metadata,queue-events
--device_profiling_flush_interval_ms=200 --device_profiling_output=<kind>.irpf`, one serve
per shape, exactly as the proven kit did. `strix-rocminfo` / `strix-amd-smi` are used
read-only; `rocprofgui`/`uprof` execute tools are not used. Capture analysis is done off-card
with `irpf-peek` (the documented local route used by the 0f0e1e17 analysis).

## Steps (pre-registered)

1. Readiness (read-only): `window-lease.py` probe on 192.168.6.143:8402 must be FREE;
   `opt-preflight.sh --package nemochonk` must not be STALE; `strix-rocminfo`
   / `strix-amd-smi` device + process read-back; `GET /v1/models` + `GET /v1/status`
   healthy and exactly one `loom-serve` process; dmesg amdgpu fault baseline.
2. Take the lease (`--hold`), then run `opt-preflight.sh --package nemochonk --card
   --owner bundle-a-profile-d7abdb56 --deck-sha <model.json sha>` and paste the output.
3. Run `run_profile.sh` on the host: snapshot -> stop Inkling -> serve+capture short, 2k,
   32k -> `trap restore EXIT INT TERM` restarts `loom-serve-apu` + `loom-pool-guard-apu`,
   waits for `"ready"`, runs the `17 x 23` probe, re-hashes program/storage/deck and dmesg.
4. Pull the capture artifacts into this directory; commit them before analysis.
5. Analysis (`../nemochonk-profile-analysis-d7abdb56-20261220/analyze.py`) and bucket
   ranking (`../nemochonk-d7abdb56-bucket-20261220/gen_buckets.py`, schema
   `nemochonk-buckets/2`, `revision` = d7abdb56). The 0f0e1e17 `records/buckets.json`
   is not overwritten.

## Stop conditions (before touching the GPU)

* Lease verdict `LEASED` or `ERROR` (exit 3 / 4) -> do not start the window.
* Preflight refusal -> stop.
* `/v1/models` not `ready` at snapshot, or a second GPU process that is not production
  `loom-serve-apu` -> stop.
* If restore cannot be proven (units not active, shas differ from the ledger, no `391`
  completion) -> the driver's exit path re-runs restore and the run is reported failed.

## Boundaries

strix-play only (no casper); no service config change beyond the window swap; no writes to
`/opt/loom`, `/home/austinsr/models/Inkling-*`, or the NemoChonk packages (read-only hash
checks); absolute paths, no `find /`; every exit path restores production.
