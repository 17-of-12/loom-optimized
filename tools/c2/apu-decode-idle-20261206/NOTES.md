# apu-decode-idle-20261206 — attribution of the ~41 % decode "idle"

## TL;DR

**The 41 % idle is not real device idle. It is a measurement artifact.** The
`--print_device_statistics` per-kernel histogram that apu-bf-profile-20261206
used to compute "58.9 % device utilization" **silently drops ~40 % of the
dispatch records** (`dropped_records=258,345` in our S1 log). Its busy total
therefore reflects only the ~60 % of dispatches it kept. The raw IRPF dispatch
timeline — no drops, zero overlapping intervals — shows decode is **~95–98 %
device-busy**. The 4-row test the plan called for confirms it: 4-row decode is
**97.8 % busy**, not ~59 %.

The task's own gate — "verify the dispatch total is consistent with the token
count before trusting the share" — caught this: retained + dropped dispatches
in the stats log equal the bundle's total **exactly** (654,555 = 654,555),
which is only possible if the dropped records are real dispatches missing from
the histogram.

## What was run

One window on the APU (192.168.6.143, `austinsr`), production
`Inkling-attnv2-pool64` deck, production program
`854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360`, port 8402:

| session | purpose | result |
|---|---|---|
| S1 | stats flags exactly as bf-profile (`--print_device_statistics`, flush 100 ms), kit `dec` (39-token nonce prompt + 400-token essay, T=0) | busy 5803.67 ms / wall 9463.0 ms = **61.3 % apparent**; retained 396,210 dispatches, **dropped 258,345** |
| S2 | same shape + `--device_profiling_output` IRPF bundle (flush 40 ms, no `--print` — see below) | **654,555 dispatch records, 0 dropped**; queue union busy 9495.36 ms / span 10111.36 ms = **93.9 %** |
| S3/S5 | 32k single-row, 136 completion tokens, 2 reps | round 28.57 / 28.84 s; bundle 23.9 MB each |
| S4/S6 | 32k four-row (4×136 tokens), 2 reps | round 113.40 / 113.34 s; bundle 31.1 MB each |

Reps agree within 1 %; production restored and verified at the end
(`registration: ready`, real `391` completion, program sha above, units active —
`results/verify-live.json`).

Flag note (S0): `--print_device_statistics` and `--device_profiling_output`
cannot be combined — the serve exits `INVALID_ARGUMENT` at startup. So bundle
sessions run without `--print`; S1 (identical shape) supplies the HAL table for
the cross-check. Bundle sessions flush every 40 ms: single-row short-context
decode emits ~44k dispatch records/s, which would overflow the 4096-record
drain window at the 100 ms interval (retention verified 0 dropped after the
fact via the reader).

## The reconciliation (why 58.9 % is an artifact)

| | S1 stats route | S2 IRPF bundle |
|---|---|---|
| dispatch records kept | 396,210 | 654,555 |
| records dropped | **258,345** | 0 |
| **total dispatches** | **654,555** | **654,555** |
| busy | 5803.67 ms (kept only) | 9495.36 ms (union, 0 overlaps) |
| per-dispatch mean | 14.6 µs | 14.6 µs |

- `396,210 + 258,345 = 654,555` = the bundle's total, exactly. Both routes
  captured the same work; the histogram lost 39.5 % of it.
- Per-dispatch duration is identical in both routes, so scaling is valid:
  `5803.67 × 654,555/396,210 = 9584 ms` ≈ bundle union 9495 ms (0.9 % apart,
  warmup-boundary effects).
- Cross-check on bf-profile's own log: `386,431 + 255,352 = 641,783` total;
  scaled busy `5580.17 × 641,783/386,431 = 9267.5 ms / 9478.0 ms wall =
  **97.8 %** — not 58.9 %.

The `--print` histogram is lossy (its aggregation buffer drops records when
full, reporting the count as `dropped_records`); the IRPF output route drains
continuously and is complete (0 dropped in every bundle here).

## Where the (real) idle is — the raw timeline, S2 decode

400 tokens = 412 steps (anchor `g_token_info`, 1/step), step period
**p50 23.42 ms** (matches 43.1 tok/s):

- per step: **1,585 dispatches, 22.30 ms busy (p50) → 95.2 % of the step**
- intra-step: 1,586 inter-dispatch gaps, **p50 601 ns** (~0.95 ms/step) —
  kernel-launch / queue handoff
- inter-step gap (last dispatch → next step's first): **p50 159.5 µs**
- decode burst overall: 9043.8 ms busy / 9489.7 ms span (654405089.7 →
  10144130648.2 ns, 635,358 records) = **95.3 %**

So the only real idle is **~5 % of each step** of launch/handoff overhead.
The ~600 ns per-dispatch gap at ~1.6k dispatches/step is the floor of the
current launch-rate design; recovering it means fewer, fatter dispatches
(kernel fusion), not "finding" 41 %.

Per-kernel family shares (S2 short-context bundle, whole-capture; 96.3 % of
its busy is decode so this is a decode-dominated view): moe 41.6 %, gemv
31.9 %, norm_conv 7.2 %, lm_head 5.4 %, attention 4.6 %, prefill_gemm 3.9 %
(prefill-only), other 3.1 %, quantize 1.1 %, combine 1.2 %. Top kernels:
`g_ink_moe_gu_*` (22.4 %), `g_mv_q8_0_k2304_q8_r1` (20.5 %),
`g_ink_moe_dn_*` (11.5 %), `g_mv_q8_0_k3072_q8_r1` (6.9 %),
`g_head_mv_q8_p40` (5.3 %). The gemv family is by definition decode-time
(one-token rows); the 32k decode-only windows show the same 1,579–1,705
dispatches/step, confirming these are the decode families.

## 32k: 1-row vs 4-row (decode-only windows, prefill excluded)

| | 1 row (S3) | 4 rows (S4) |
|---|---|---|
| tokens | 136 | 544 (136 steps × 4) |
| decode span | 4195.5 ms | 7830.4 ms |
| union busy | 4041.9 ms | 7660.5 ms |
| **busy %** | **96.3 %** | **97.8 %** |
| step period | 29.16 ms (p50) | 57.6 ms |
| dispatches/step | 1,579 | 1,705 |
| busy/step | 29.72 ms | 56.3 ms |
| rate | 32.4 tok/s | 69.5 tok/s total = **17.4 tok/s/row** |

- **4-row per-row rate = 0.54× the 1-row rate** (17.4 vs 32.4 tok/s); total
  throughput = **2.15×**, not 4×.
- The device is **saturated in both** (96.3 % / 97.8 % busy) — the plan's
  discriminator ("if idle is a per-step constant, 4-row utilization should
  approach 100 %; if per-row, stay ~59 %") reads: **no per-row idle exists**.
- What caps 4-row throughput is **superlinear batched-kernel time**: 4 rows
  cost 56.3 ms/step = 1.9× the 1-row 29.7 ms for 4× the work. Batching already
  consolidates dispatches well (1,705 vs 4×1,579), but each batched dispatch
  runs ~1.7–1.9× longer (per-dispatch mean 18.8 µs → 32.0 µs). The MoE/GEMV
  kernels are the target: make row-batched time scale linearly and 4-row
  throughput approaches 4×.

## What would recover "the 41 %"

Nothing — there is no 41 % to recover. Decode is device-bound at ~95–98 % in
every configuration measured. Levers, in order of value:

1. **4-row batched-kernel scaling** (MoE + GEMV are the top decode kernel
   families, ~41.6 % + ~31.9 % of the decode-dominated bundle's busy): 1.9×
   time for 4× rows is the throughput ceiling; linear scaling would take
   4-row from 2.15× toward 4× total throughput.
2. **Per-step work at 1 row** (29.7 ms / 1,585 dispatches): fuse the many
   small kernels (norm/quant/combine families at 0.3–7 µs each) to cut the
   ~0.95 ms/step of 600 ns launch gaps and the fixed per-dispatch overhead.
3. **Histogram fix** (tooling, not throughput): the `--print_device_statistics`
   path must either stop dropping records or refuse to report a busy total
   while `dropped_records > 0` — as shipped it understates utilization by ~40 %
   and produced the phantom "41 % idle" that motivated this window.

## Reproduction

- Window: `window.py` (staged to `$HOME/apu-decode-idle-20261206/` via
  `stage.sh`); 6 serve sessions, ~7 min, trap-backed restore.
- Bundles read with the 12-03 `irpf-peek` reader (rebuilt on-box against
  `pwilkin/ROCprofGUI` profile-core 0.4.0, rustc 1.98).
- S2 decode step table: `irpf-peek dec-timeline.irpf --steps --anchor
  g_token_info --per-step 1 --expect-ms 23.2`.
- 32k decode windows: `--window <burst_start_ns>:<burst_end_ns>` (ns, as the
  reader prints them) on the final burst.
- All raw artifacts: this directory (`*.irpf`, `results/`), box copy at
  `$HOME/apu-decode-idle-20261206/`.
