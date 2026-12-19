# NemoChonk Loom upstream update — 7b3a3e7e (2026-12-19)

The revision measured in `PERF-RESULTS-20261219.md` was `f4be381fb550…` at 00:08Z. While this
session was running, upstream advanced to **`7b3a3e7eb8dd4b6563a4ad482ffc63a229ffc4dc`** at
13:54Z (seven commits: Main #5 hotfix, #6 T8-D/E3 decode + Panel-A/sw4 prefill + 2x-F16 WMMA
DSA, #7 ReLU^2 sparse W2 + 50%-occupancy GDP/MoE prefill, #7b undrafted mixed-prefill KV-leak
hotfix, #9 decode/vision/memory + 2-page/WG DSA indexer + 12 KB LDS rescore + long-context
greedy draft cap (`>=16K -> D<=3`), #9b rows=1 mixed-request stall hotfix, #10 dynamic 4-row
depth-first speculative tree + GDP/vision/draft-head fixes).

Read-back from the installed package on strix-play (192.168.6.143):

- package: `/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview-loom-7b3a3e7e`
- `model.json` sha256 `67ff58694f07d4b3b3f64cc458da8cde9f94cd75145c3bf7bceead28acca5013`
- `program/kernel/nc_dsa_kv.loom` sha256 `b7625bfd4333c7c029bc176ab212ae9b0661f90787a6353fdd9287d3d0d653dd`
  (unchanged from f4be381f: DSA main KV and indexer K are still f16)
- `program/kernel/nc_dsa_attn.loom` sha256 `8bd05e478f6d1f900ac1fc0942fa0833985f8277d25d25d72de091ad5039e059`

## Same-harness quick comparison on strix-play

Old package (`f4be381f`) `window-20261219/quick-20261219.json` vs new package (`7b3a3e7e`)
`window-7b3a3e7e-20261219/quick.json`; same bench.py, `chat-1m`, greedy temp 0 except four-stream
temp 1.0; Inkling restored after the window (units active, shas matched, probe `391`).

| test | old f4be381f | new 7b3a3e7e | change |
|---|---:|---:|---:|
| short decode (23 prompt / ~240 out) | 68.58 tok/s | 88.01 tok/s | +28.3% |
| 1657-token prompt decode | 67.66 tok/s | 75.28 tok/s | +11.3% |
| 25,954-token prompt decode | 58.52 tok/s | 74.95 tok/s | +28.1% |
| 25,954-token prompt prefill | 2585.8 tok/s | 2686.3 tok/s | +3.9% |
| four 6509-token streams, per-stream decode sum | 73.53 tok/s | 94.89 tok/s | +29.1% |
| four 6509-token streams, completion/wall | 23.69 tok/s | 26.72 tok/s | +12.8% |

Upstream card numbers for the new revision (GMKtec EVO-X2, 123 W): decode 67.9 short / 78.6 at 2k /
76.0 at 32k / 70.9 at 128k / 65.6 at 256k; prefill 2658.8 at 32k / 2434.5 at 128k; four-stream
161.1 greedy / 140.5 sampled; MTP acceptance 56%.

## What this means for the earlier review

- The old `nemochonk-profile-*`, `nemochonk-kernel-review-20261219` and C1/C2/C3/C4/C5/C6
  opportunity ranking are against `f4be381f` and must not be carried to the new package without
  re-profiling.
- Still not upstreamed: **f16 DSA KV/indexer K** (no int8 path) and **f32 wide-residual streams**
  (`nc_hc_fused.loom:68,139` still `view<[n]x3x3072xf32>`); the p64 prefix-cache finding also
  remains a deck-level change rather than an upstream default (model.json still sets
  `prefix_cache_capacity 16`).

## MCP tool status at the time of this check

- `strix-rocminfo`: works; gfx1151, Radeon 8060S, 40 CUs, 2900 MHz.
- `strix-amd-smi`: works for GPU/PID; container power/clock/VRAM telemetry still reads 0/unreliable.
- `strix-metrix` and `strix-linex`: metric list works, but `profile_metrics` /
  `profile_application` fail with `rocprofv3 failed exit 127` and
  `libdw.so.1: cannot open shared object file`; the podman MCP container also has no host
  `/home` mount, so it cannot launch the host `/home/austinsr/loom03/bin/loom-serve` as-is.
- `rocprofgui`: workspace already holds `short`, `2k`, `32k` IRPF captures from the old package;
  the 32k capture reports `counters=0`, `waves=0`, 1,447 dropped dispatch records, so it contains
  no hidden hardware-counter data. A new capture on `7b3a3e7e` (lower flush interval) would be
  needed for updated attribution.
