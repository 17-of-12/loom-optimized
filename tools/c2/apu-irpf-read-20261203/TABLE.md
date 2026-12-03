# apu-irpf-read-20261203 — reading `step4x192k.irpf` end to end

Scope: fetch the bundle that `tools/c2/apu-prof-20261203` produced on strix-play, decode it with
the working reader, and answer the four questions the capture exists for (per-kernel, per-queue,
where the 1212 s went, what the format cannot say). Analysis ran on **venus only**; the single
remote action was one `scp` of the bundle.

## Method — exact commands

```sh
# 1. fetch (the one allowed action on strix-play) and verify against the capture record
sshpass -p '***' scp -o StrictHostKeyChecking=no \
    austinsr@192.168.6.143:apu-prof-20261203/step4x192k.irpf /tmp/step4x192k.irpf
$ ls -l /tmp/step4x192k.irpf
-rw-r----- 1 austinsr austinsr 1094728 Dec  3 12:22 /tmp/step4x192k.irpf
$ sha256sum /tmp/step4x192k.irpf
96f1e7802a174bfcdcd77618cc0cb3534c28f2f4ad62110c42164792bd9343b6  /tmp/step4x192k.irpf
```

Size and digest match `tools/c2/apu-prof-20261203/NOTES.md` ("1,094,728 B",
`96f1e7802a174bfc…` / full digest `96f1e7802a174bfcdcd77618cc0cb3534c28f2f4ad62110c42164792bd9343b6`).

```sh
# 2. the existing reader, as-is (no library source touched)
/home/austinsr/rocprofgui/target/release/profile-core /tmp/step4x192k.irpf        # whole Capture as JSON
/home/austinsr/rocprofgui/target/release/profile-core /tmp/step4x192k.irpf --hidden
    -> "Hidden latency requires detailed SQTT waves" (exit 1 — no waves in a dispatch-only bundle)

# 3. scratch crate (this directory, `reader/`; also at /home/austinsr/irpf-peek) that depends on
#    the cloned profile-core by path and prints the tables below + writes kernels.csv
cd /home/austinsr/irpf-peek
RUSTUP_TOOLCHAIN=1.93 cargo build --release
./target/release/irpf-peek /tmp/step4x192k.irpf .../tools/c2/apu-irpf-read-20261203/kernels.csv
```

`reader/main.rs` calls only the crate's public API — `irpf::summarize()` (the structural bundle
summary) and `project::load_input()` (the same fingerprinted router the GUI/MCP use, which is what
the bare CLI goes through) — plus `profile_core::interval_union` for the busy-time union. Every
number below is a field of the returned `Capture`/`BundleSummary` or arithmetic on
`Dispatch.start`/`Dispatch.end`. Nothing is modelled or extrapolated except the one line marked
*extrapolation*. `reader/Cargo.toml` and `reader/main.rs` are committed here so the tables are
reproducible; the ROCprofGUI clone itself is unmodified.

## 1. Decode

| Field (from `irpf::summarize` + `Capture`) | Value |
|---|---|
| format | `HRX native profile · IRPF 2.0` (`hrxProfileFormat: IRPF 2.0`) |
| magic / version / header | `IRPF`, v2.0, header 24 B; header total-size field **1,094,728** (== file size); header block-count field **151** |
| finalized | `true` (session-end record present; `failedSessions: []`) |
| sessions / producers | 1 / `amd-gpu`; `hrxDevices: HRX device 0 (amd-gpu)` |
| unit | **ns** — raw device ticks scaled by `hrxTimestampFrequencyHz: 99810000`; only relative timing is meaningful (importer warning) |
| origin / start / end | `111359891725700` ticks → elapsed axis `0.0 … 5,229,214,557.66 ns` (**5.229 s span**) |
| dispatch records | **4,096** (`hrxDispatchCount: 4096`, ids `dispatch-events:1…4096`, strictly ascending with time) |
| producer-declared drops | `truncated: [{family: dispatch-events, dropped: **421,978**}]` — chunk carries `CHUNK_FLAG_TRUNCATED` |
| distinct kernels | **52** (`hrxFunctionCount: 52`, `hrxCodeObjectCount: 52`) — real model kernel names |
| queues | **1** queue label on the records (`HRX queue 0`); `hrxQueueEventCount: 0` |
| empty collections | waves 0, intervals 0, instructions 0, counters 0, eventCounters 0, monitorIntervals 0, hostCalls 0, markers 0, decoderEvents 0, otherSimd 0, `pcSamplingObservations: null`, `realtime: null`, `sources: {}` |

Raw header cross-check (independent of the reader, byte scan of the file): 220 content-type strings
= `executables` 52, `executable-functions` 52, `executable-code-objects` 52,
`executable-code-object-loads` 52, **`queues` 5**, `command-buffers` 2, `devices` 2, `session` 2,
`dispatch-events` **1**. So the header declares 5 queues and 52 executable groups, but the file
carries a **single** `dispatch-events` chunk, and every record in it is stamped `HRX queue 0`.

**Record count vs the capture record — three mismatches, stated plainly:**
1. **Queues: 1, not 5.** The header declares 5 queue blocks; only queue 0 ever appears on a dispatch
   record, and there is only one dispatch-events chunk. The other four queues contribute **zero** records.
2. **Executable groups: 52, not "~74".** (The same NOTES already note the probe bundle carries more
   groups than the main one and call that undetermined.)
3. **4,096 records, not 421,978.** NOTES reads the u64 at offset 88 as the dispatch-events *payload
   size* (21,839 for the probe vs 421,978 here, "~19× consistent with 4×192K vs 1×4K"). The reader's
   schema (`irpf.rs:118`) names that field **`dropped_record_count`**, and the chunk flag says
   TRUNCATED. Under the reader's reading, the session produced **426,074** dispatch events and
   the bundle keeps 4,096 of them — **1.0%**. That is the single most important caveat on every
   number in this file.

## 2. Per-kernel dispatch table (top 30 of 52; all 52 in `kernels.csv`)

Total captured dispatch time **4,556.008456 ms** (4.556 s) over a 5.229 s span.

| # | kernel | family | dispatches | total ms | mean ms | p50 ms | max ms | share |
|--:|--------|--------|-----------:|---------:|--------:|-------:|-------:|------:|
| 1 | `g_moe_ggu_nvfp4_fused_sc_k2304` | moe | 87 | 1017.444 | 11.695 | 11.705 | 12.014 | 22.33% |
| 2 | `g_moe_gdn_nvfp4_k1152` | moe | 87 | 610.388 | 7.016 | 7.017 | 7.408 | 13.40% |
| 3 | `g_gemm_q8_0_store_m256` | prefill_gemm | 551 | 544.747 | 0.989 | 0.639 | 1.661 | 11.96% |
| 4 | `g_ink_attention_flash2_swa` | attention | 76 | 355.638 | 4.679 | 4.672 | 5.171 | 7.81% |
| 5 | `g_ink_ctrl_apply_pre` | other | 192 | 201.111 | 1.047 | 1.040 | 1.358 | 4.41% |
| 6 | `g_ink_bf16_proj` | prefill_gemm | 122 | 171.369 | 1.405 | 1.267 | 2.535 | 3.76% |
| 7 | `g_ink_attention_flash2_ts2` | attention | 15 | 165.213 | 11.014 | 9.486 | 14.720 | 3.63% |
| 8 | `g_moe_combine_sorted_lv` | combine | 91 | 150.197 | 1.651 | 1.645 | 1.943 | 3.30% |
| 9 | `g_row_scale_f16_live_lv` | quantize | 283 | 140.231 | 0.496 | 0.555 | 0.579 | 3.08% |
| 10 | `g_ink_concat_rms_lv` | norm_conv | 192 | 137.661 | 0.717 | 0.714 | 0.952 | 3.02% |
| 11 | `g_moe_route_tr_live` | moe | 91 | 120.900 | 1.329 | 1.330 | 1.428 | 2.65% |
| 12 | `g_ink_sconv_stat_c1024` | norm_conv | 152 | 118.983 | 0.783 | 0.776 | 1.123 | 2.61% |
| 13 | `g_ink_rms_norm_plane_f16_lv` | norm_conv | 293 | 117.191 | 0.400 | 0.387 | 0.543 | 2.57% |
| 14 | `g_ink_mix2` | prefill_gemm | 124 | 114.274 | 0.922 | 1.014 | 1.603 | 2.51% |
| 15 | `g_ink_sconvt_stat_add_c2304_lv` | norm_conv | 166 | 102.660 | 0.618 | 0.616 | 0.932 | 2.25% |
| 16 | `g_row_scale_f16_tiles` | quantize | 91 | 87.495 | 0.961 | 0.957 | 1.203 | 1.92% |
| 17 | `g_ink_mix4` | prefill_gemm | 68 | 68.824 | 1.012 | 0.858 | 2.596 | 1.51% |
| 18 | `g_ink_mix3` | prefill_gemm | 72 | 57.887 | 0.804 | 0.682 | 2.085 | 1.27% |
| 19 | `g_gemm_f32_store` | prefill_gemm | 192 | 51.628 | 0.269 | 0.268 | 0.321 | 1.13% |
| 20 | `g_moe_ggu_q8_0_fused_k2304` | moe | 4 | 47.753 | 11.938 | 11.949 | 12.130 | 1.05% |
| 21 | `g_ink_qr_prep_lv` | other | 92 | 34.420 | 0.374 | 0.373 | 0.432 | 0.76% |
| 22 | `g_moe_gdn_q8_0_k1152` | moe | 4 | 29.032 | 7.258 | 7.259 | 7.268 | 0.64% |
| 23 | `g_ink_kv_prep_store_swa_cur_lv` | other | 76 | 18.008 | 0.237 | 0.235 | 0.264 | 0.40% |
| 24 | `g_ink_attention_flash2_partial_swa` | attention | 76 | 17.839 | 0.235 | 0.234 | 0.254 | 0.39% |
| 25 | `g_ink_mix5` | prefill_gemm | 14 | 16.477 | 1.177 | 1.031 | 3.015 | 0.36% |
| 26 | `g_ink_attention_flash2_partial` | attention | 15 | 10.112 | 0.674 | 0.663 | 0.841 | 0.22% |
| 27 | `g_ink_sconv_stat_c2304` | norm_conv | 16 | 9.143 | 0.571 | 0.566 | 0.591 | 0.20% |
| 28 | `g_ink_copy_slot_lv` | other | 18 | 6.191 | 0.344 | 0.344 | 0.367 | 0.14% |
| 29 | `g_moe_bucket` | moe | 91 | 5.419 | 0.060 | 0.059 | 0.080 | 0.12% |
| 30 | `g_dfl_tap` | other | 7 | 3.707 | 0.530 | 0.522 | 0.573 | 0.08% |

Rows 31-52 (all ≤ 3.344 ms, 1-182 dispatches each: `g_prep_q8_0_q4_0` 3.344 ms ×1,
`g_ink_sconvt_dyn_kv_prep_store`, `g16_ink_attn_split_listed`, `g_ink_copy_buf_lv`,
`g16_ink_attn_split_listed_swa`, `g_ink_swa_fork_copy_all`, `g_ink_swa_commit`,
`g_ink_slot_to_buf_lv`, `g_ink_slot_to_slot_lv`, `g_head_mv_t4_q8_p40`, `g_embed`,
`g_moe_wscale_lv`, `g_ink_sconv_commit_c1024`, `g_ink_sconv_commit_c2304`,
`g16_ink_attn_combine_listed`, `g_quant_q8`, `g_ink_rms_norm_plane_lv`,
`g_attention_fallback_list`, `g_ink_sconv_commit_kv_c1024`, `g_token_info`,
`__command_launch_counts_0`, `g_head_select`) are in `kernels.csv`.

## 3. Per-queue and the interleave question

| queue | records | first start (ns) | last end (ns) | span (ns) | Σ duration (ns) | union (ns) | busy % of its span |
|---|---:|---:|---:|---:|---:|---:|---:|
| `HRX queue 0` | 4,096 | 0.0 | 5,229,214,557.66 | 5,229,214,557.66 | 4,556,008,456.06 | 4,556,008,456.06 | 87.13% |
| queues 1-4 (declared in header) | 0 | — | — | — | — | — | 0.00% |

`Σ duration == interval_union` exactly → **0 overlapping dispatch pairs** (checked on all 4,095
adjacent pairs after sorting by start; also 0 records with `end < start`, 0 with `end == start`).
The work **serialises**; there is no concurrent window on different queues inside this bundle,
because there is only one queue's worth of records.

Timestamps used (the three contiguous bursts the queue's records form, split at gaps ≥ 1 ms):

```
burst 1      0.0 ->         3,343,753.1 ns     1 record   g_prep_q8_0_q4_0 (grid 14404224 x 1 x 1)
             gap 663,204,338.2 ns  (663.2 ms of queue idle)
burst 2      666,548,091.4 -> 3,033,444,153.9 ns   2,129 records
             first g_token_info  …  last g_head_select        <- ends in the LM-head path
             gap 7,501,492.8 ns  (7.5 ms)
burst 3      3,040,945,646.7 -> 5,229,214,557.7 ns  1,966 records
             first g_token_info  …  last g_ink_qr_prep_lv     <- cut off mid-prefill by the flush
```

Reading (evidence, not inference): burst 2 is a prefill run that *ends* with the head path
(`g_quant_q8` @ 3,031,923,665 → `g_head_mv_t4_q8_p40` @ 3,032,226,239.9 → `g_head_select`
@ 3,033,441,749.3) and burst 3 starts 7.5 ms later with the same prologue pair a new prompt needs
(`g_token_info`, `g_embed` @ 3,042,882,647) and never reaches a head path before the stream ends.
The 4,096 records of queue 0 therefore hold the **tail of one request and the start of another**,
one after the other on the same queue. All 4,095 inter-dispatch gaps sum to 673.206 ms: 663.204 ms
is the single burst-1→2 gap and 7.501 ms the burst-2→3 gap; the remaining 2.500 ms across the other
4,093 pairs (median 0.601 ms, mean 0.611 ms) is launch-to-launch latency — that ~0.6 ms per
dispatch, not kernel speed, is why the queue is only 87.13% busy over its span. Caveat the bundle
itself imposes: dispatch records carry no request/session id,
so "which row" is read off the launch signature, not proven.

## 4. Where the 1212 s goes

| family | records | ms | share of captured dispatch time |
|---|---:|---:|---:|
| moe | 451 | 1,831.672 | 40.20% |
| prefill_gemm | 1,143 | 1,025.206 | 22.50% |
| attention | 275 | 553.274 | 12.14% |
| norm_conv | 1,184 | 489.827 | 10.75% |
| other (control, copies, embed, token/head bookkeeping) | 484 | 272.823 | 5.99% |
| quantize | 377 | 232.586 | 5.11% |
| combine | 182 | 150.621 | 3.31% |
| **total** | **4,096** | **4,556.008** | 100% |

Family assignment is the explicit 52-name table in `reader/main.rs::family()` and is exported in
`kernels.csv`, so it can be re-cut. Two judgement calls worth naming: `g_ink_mix2…5` (278 records,
257.461 ms) are counted as prefill GEMM — moving them to *other* takes prefill GEMM to 16.85% and
other to 11.64%; `g_moe_combine_sorted_lv` is counted as *combine* rather than *moe*.

**The honest answer to the headline question: the bundle does not account for 1,212.4 s — it covers
4.556 s of dispatch time inside a 5.229 s device-tick window, i.e. 0.376% of the round's wall time
(0.431% counting the whole span).** The remaining ~1,207 s is not represented by any record in this
file (421,978 of 426,074 dispatch events were dropped by the per-queue ring, and the four
concurrent rows' other queues produced no records at all). Everything above is a description of
~1% of the launch stream, not a breakdown of the round.
*Extrapolation, labelled as such:* at the captured density (4,096 records / 5.229 s = 783.6
records/s), the full 426,074-record stream would span ~544 s — ~45% of the 1,212.4 s round — which
is the shape of the argument the capture was supposed to settle and cannot yet settle.

**Decode-shaped work (16 completion tokens per row).** Measured, not modelled:

* The **LM-head path** — the one thing that proves a token was sampled — appears exactly **once**:
  `g_quant_q8` (96 × 4096 × 1) 0.301974 ms @ 3,031,923,665.0 ns, `g_head_mv_t4_q8_p40`
  (96 × 1563 × 1) 1.214908 ms @ 3,032,226,239.9 ns, `g_head_select` (1024 × 1 × 1) 0.002405 ms
  @ 3,033,441,749.3 ns. **3 records, 1.519287 ms, 0.0333% of captured dispatch time.** The round
  contains 4 rows × 16 tokens = 64 token steps; **1** of them is in the bundle.
* **Grids ≤ 65,536 global work items** (a 1024 × 256 tile or less; the 4,096-token prefill-chunk
  signature in this bundle is 1,048,576): 993 records, 198.155015 ms, 4.35% of captured time —
  dominated by `g_gemm_q8_0_store_m256` (276 rec / 136.484 ms) and `g_gemm_f32_store`
  (192 rec / 51.628 ms), i.e. small-M projection GEMMs, not a distinct decode kernel set.
* So the bundle shows **no 16-step decode phase**: no 16 small-M repetitions of the layer set, only
  the single head evaluation of the finished prefill plus the next prompt's prologue. The
  NOTES expectation "the 16-token decodes (4 rows × 16 steps) interleaved with prefill" is not
  observable here.

## 5. What this bundle cannot say

* **No hardware counters, no cycles.** `counters: []`, `eventCounters: []`, `counterSamples: 0`,
  `counterSets: 0`, `counterNames: []`; the reader's own warning: *"wave occupancy, ISA hotspots and
  hardware counters are not part of these IRPF bundles."* Anything in FLOPs, bytes moved, or
  %of-peak has to come from a counters capture, not from estimates on top of this file.
* **No waves / no instruction-level timing.** `waves: 0`, `intervals: 0`, `instructions: 0`,
  `pcSamplingObservations: null`; `--hidden` (hidden latency) exits 1 with *"Hidden latency requires
  detailed SQTT waves"*. No per-SIMD stalls, no wave occupancy, no per-instruction attribution.
* **No host timeline.** `hostCalls: 0`, `realtime: null`; `coverage: "HRX native IRPF dispatch
  stream; raw device ticks, no host-timeline alignment"`. So submit-vs-execute latency, queueing
  time in the driver, and any attribution to a request's HTTP wall time are unavailable — only
  relative device-tick ordering is meaningful (and the clock is 99.81 MHz ticks).
* **Partial by construction.** The single dispatch-events chunk is flagged TRUNCATED with
  421,978 dropped records, so per-kernel counts (and therefore the table in §2) describe the
  retained 1.0%, and cannot be read as "the number of launches kernel X made in the round".
  Also: only 1 of the 5 declared queues contributed, so 4 rows' work cannot be separated — every
  per-row number in §3 is a statement about one queue, not about the fleet.
* **No queue-events / memory-events / command-region-events data** (`hrxQueueEventCount: 0`,
  `executableTraces: 0`). The 2 `command-buffers` blocks are header records only; nothing in the
  parsed capture links dispatches to command buffers. The `sources` map is empty and no
  `LoomCompileReport` is attached, so nothing here joins dispatch timings to a `.loom` program
  version or to per-kernel static facts.
* **Nothing about the four-row concurrency** beyond "the captured queue ran one dispatch at a time".
  Interleaving between the rows on *their* queues, per-row queue assignment, and whether the round
  was launch-bound or memory-bound are all outside what this file carries.
