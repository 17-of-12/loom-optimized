# c2 — BF prefill profile: per-kernel tables + 126k/261k scaling + admission re-run

Date: 2026-12-06 (UTC) · Box: APU `192.168.6.143` (strix-halo, R9700) · Program: `854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360` (bf-deploy) · Deck: `inkling-apu-pool64` (196,608 ctx)

## Harness

Route: `loom-serve` + IREE device-group statistics, parsed with the **kit** (`~/.agents/skills/loom-benchmark/scripts/profile_requests.py` + `profile_stats.py`) — byte-identical staged copy (sha-verified) with exactly two documented deviations:

1. `profile_requests.py`: warm-up and prefill `max_tokens` 2→4. Inkling emits **2 hidden thinking tokens** at the start of every response (even with `chat_template_kwargs.enable_thinking=false`, which the 0.3.0 server accepts but treats as a no-op). With a 2-token budget no visible token ever arrives and the kit's `go()` crashes on `round(None)` for TTFT.
2. (serve side, not the kit) three flags beyond the task's `--print_device_statistics`:
   - `--device_profiling_mode=dispatch-events` — without it, IREE runs *lightweight execution-statistics mode*: only queue-level rows, all dispatch records dropped. Discovered via `libiree.so` strings (the kit's own `devlab_perf.sh` with the real `profile:V` serve-side flags is DevLab-local, not in the skill tree).
   - `--device_profiling_flush_interval_ms=100` — the per-session profiling ring is **exactly 4096 records** and one-shot without a flush interval: only the first small request's dispatches aggregate, everything after is silently dropped. Proof: `flagtest.sh` (1 request) → exactly 4096/4096 dispatches, `dropped_records=8677`; `flagtest2.sh` (+flush) → 15,733 dispatches, `dispatch_function_total=5924 ms` (vs 167 ms without), far/ts2 present.
   - The window (`window.py`) also derives the model id from the deck's `name` field (model id ≠ model path dir; a mismatch yields readyz 200 + no model registration).

Scenario structure: one serve session per scenario (statistics print at shutdown), production deck + production flags except the three above. `profile:V` kit scenarios = warm-up 1×, then 3 measured: pf2k = 3×2k-doc, pf8k = 3×8k-doc, dec = 400 tokens (max_tokens 412 for the hidden-preamble margin). The scenario sessions never touch the llama-server/reference path (`bench_common.py` `stream/doc/server_draft_counters` only; `/metrics` 404-safe) — verified in source.

## pf8k per-kernel table (required artifact, full)

**pf8k: 27,246 tokens (3×~9,080 + warm-up), device busy 16,949.6 ms (0.6221 ms/token), request wall 17,091.3 ms (99.2 % busy)**

| family | dispatches | ms | ms/token | % of busy |
|---|---|---|---|---|
| other | 26967 | 14063.38 | 0.51616 | 83.0 |
| GEMM q8_0 | 2592 | 1990.33 | 0.07305 | 11.7 |
| producers (norm/residual/row-scale/quant/silu) | 2270 | 775.70 | 0.02847 | 4.6 |
| matvecs q8_0 | 3080 | 76.60 | 0.00281 | 0.5 |
| MTP proposals | 19 | 23.74 | 0.00087 | 0.1 |
| matvecs, other | 1530 | 12.25 | 0.00045 | 0.1 |
| embed | 21 | 3.36 | 0.00012 | 0.0 |
| prep (load-time, once) | 1 | 3.33 | 0.00012 | 0.0 |
| attention (fallback list) | 9 | 0.63 | 0.00002 | 0.0 |
| bookkeeping | 30 | 0.14 | 0.00001 | 0.0 |
| verify head (bf16 lm_head) | 19 | 0.11 | 0.00000 | 0.0 |

| kernel | dispatches | ms | ms/token | % | avg us |
|---|---|---|---|---|---|
| g_moe_ggu_nvfp4_fused_sc_k2304 | 396 | 3577.85 | 0.13132 | 21.1 | 9035.0 |
| g_moe_gdn_nvfp4_k1152 | 396 | 2171.95 | 0.07972 | 12.8 | 5484.7 |
| g_gemm_q8_0_store_m256 | 2592 | 1990.33 | 0.07305 | 11.7 | 767.9 |
| g_ink_attention_flash2_swa | 360 | 1520.93 | 0.05582 | 9.0 | 4224.8 |
| g_ink_ctrl_apply_pre | 864 | 661.14 | 0.02427 | 3.9 | 765.2 |
| g_ink_bf16_proj | 1273 | 574.27 | 0.02108 | 3.4 | 451.1 |
| g_moe_combine_sorted_lv | 432 | 530.41 | 0.01947 | 3.1 | 1227.8 |
| g_row_scale_f16_live_lv | 1296 | 463.95 | 0.01703 | 2.7 | 358.0 |
| g_ink_concat_rms_lv | 864 | 458.28 | 0.01682 | 2.7 | 530.4 |
| g_moe_route_tr_live | 432 | 424.91 | 0.01560 | 2.5 | 983.6 |
| g_ink_rms_norm_plane_f16_lv | 1368 | 399.72 | 0.01467 | 2.4 | 292.2 |
| g_ink_sconv_stat_c1024 | 720 | 397.55 | 0.01459 | 2.3 | 552.1 |
| **g_ink_attention_flash2_far** | **72** | **372.39** | **0.01367** | **2.2** | **5172.1** |
| g_ink_mix2 | 1227 | 369.42 | 0.01356 | 2.2 | 301.1 |
| g_ink_sconvt_stat_add_c2304_lv | 792 | 354.32 | 0.01300 | 2.1 | 447.4 |
| **g_ink_attention_flash2_ts2** | **72** | **348.18** | **0.01278** | **2.1** | **4835.8** |
| g_moe_ggu_q8_0_fused_k2304 | 36 | 339.69 | 0.01247 | 2.0 | 9435.9 |
| g_row_scale_f16_tiles | 432 | 306.97 | 0.01127 | 1.8 | 710.6 |
| g_ink_mix4 | 671 | 235.49 | 0.00864 | 1.4 | 351.0 |
| g_moe_gdn_q8_0_k1152 | 36 | 210.48 | 0.00773 | 1.2 | 5846.6 |
| g_ink_mix3 | 720 | 196.32 | 0.00721 | 1.2 | 272.7 |
| g_gemm_f32_store | 864 | 180.23 | 0.00661 | 1.1 | 208.6 |
| g_ink_attention_flash2_partial | 72 | 35.98 | 0.00132 | 0.2 | 499.7 |
| g_ink_attention_flash2_partial_swa | 360 | 32.73 | 0.00120 | 0.2 | 90.9 |
| (remaining 60 kernels <0.2 % each — see `results/table-prof-pf8k.md`) | | | | | |

**far vs ts2: 372.39 ms vs 348.18 ms → far 51.6 % / ts2 48.4 % of the two, ratio 1.07:1** (8k prefill — roughly even; swa 1,520.93 ms / 9.0 % is the dominant attention piece at this length).

## far / ts2 across lengths (device-busy totals from each session's statistics)

| scenario | tokens | device busy ms | wall ms | busy % | far ms | ts2 ms | far % | ts2 % | far/ts2 |
|---|---|---|---|---|---|---|---|---|---|
| pf2k | 7,335 | 4,880.2 | 4,912.1 | 99.3 | 18.58 | 71.86 | 0.4 | 1.5 | 1 : 3.9 |
| pf8k | 27,246 | 16,949.6 | 17,091.3 | 99.2 | 372.39 | 348.18 | 2.2 | 2.1 | 1.07 : 1 |
| c262-126 | 126,011 | 106,594.1 | 106,013.0 | ~100 | 30,351.95 | 1,824.91 | 28.5 | 1.7 | 16.6 : 1 |
| c262-261 | 261,144 | 289,784.8 | 289,002.0 | ~100 | 132,082.99 | 3,732.49 | 45.6 | 1.3 | 35.4 : 1 |
| dec (400) | 400 | 5,580.2 | 9,478.0 | 58.9 | 0.04 | 0.38 | 0.0 | 0.0 | — |

(c126/c261 tables carry the kit's usual attribution caveat: their 2 warm-up requests add ~0.6–0.8 s to the busy total. Their table headings say "pf8k" because the unmodified renderer takes the scenario label from the requests file; token accounting = prompt tokens.)

**far scaling: ~quadratic in context.** far ms/token 0.0137 (8k) → 0.2409 (126k) → 0.5058 (261k); 126k→261k: 4.35× time for 2.072× tokens → exponent ≈ 2.02 (512 dispatches, avg 258 ms each at 261k). ts2 stays flat-small (1.3–1.7 %) — the port's target.

## 126k / 261k long-prefill TTFT (c262 deck: cap0 prefix-cache, 262,144 ctx)

| prompt served | TTFT | source |
|---|---|---|
| 126,011 | **106.013 s** | bf-deploy fixture (reproduces their 105.9 s) |
| 261,144 | **289.002 s** | fitted to raw 261,129 + measured overhead 15 (server /tokenize, exact) |

Scaling 126k→261k: 2.727× time for 2.072× tokens → **exponent ≈ 1.38** (between linear and quadratic). Pre-port (139.2 s @126k measured, ~539 s @261k derived, same method): 3.872× → exponent ≈ 1.86 (near-quadratic). The far/near prefill port cut 261k TTFT by ~250 s and moved the scaling exponent from ~1.86 to ~1.38.

Device breakdown of the 105.9 s (126k, busy 106,594 ms): far 30,352 (28.5 %) · MoE nvfp4 ggu+gdn+q8 ≈ 29,000 (~27 %) · prefill GEMM q8_0 9,224 (8.7 %) · swa 7,965 (7.5 %) · ts2 1,825 (1.7 %). Full tables: `results/table-c126.md`, `results/table-c261.md`.

## Admission (re-run, 4×192,011 prompt, 196,608 ctx, 256 gen, 4 concurrent)

**Verdict: 4/4 admitted, zero errors.**

- Cold (warm round): TTFT 921.95 / 925.56 / 925.70 / 925.84 s (all `cached_tokens=0`), round wall 960.87 s.
- Repeat round: TTFT 20.48 / 24.05 / 24.18 / 24.31 s, wall 58.96 s, cached 188,413–188,416 of 192,011.
- Consistency vs bf-deploy: their cold 909–917 s / repeat wall 58–59 s — reproduced within ~1.5 %.
- Pool billing (elastic pool64, limit 68,719,476,736 B = 64 GiB):
  - parameters.primary committed **17,384,951,808** (16.2 GiB) — static.
  - peak (4 active): retained committed **37,249,175,552** (34.7 GiB), reserved 97.5 GB, cached 52.96 MB, workspace 4.97 GB.
  - after both rounds (idle): retained committed **37,249,175,552** — *identical to peak* (no persistent growth across cold+repeat; the elastic pool holds the warm watermark, releases nothing until idle-timeout).
- Soak pins: `/v1/status` polled during the warm round (peak snapshot `results/status-peak-warm.json`) + after each round; registration stayed `ready` throughout, queued_requests 0.

## Restore & final verify (production back before any profiling)

Window restore path (and final-verify record): units `loom-serve-apu` + `loom-pool-guard-apu` **active**; readyz 200; registration **ready**; program sha **854354a3579fe00021a2f8e55f36a81beb0ecf627ff2b3471cab1588fd077360**; `/v1/models` → 1 model `inkling-apu-pool64` (context 196,608, registration ready); **391 probe answered "391"**; compile_errors 0 (1,601 kernels); kfd: single loom-serve process. Final-verify ok=true, 05:50:33Z.

## Next lever

1. **far attention at long context** — now the single dominant prefill cost: 28.5 % at 126k, **45.6 % at 261k (132.1 s of 289.0 s)**, ~quadratic, avg 258 ms per dispatch. Quantized/tilted far-KV reads (or a better long-range tiling in `g_ink_attention_flash2_far`) is the highest-value target; ts2 (the old bottleneck) is already at 1.3–1.7 %.
2. MoE nvfp4 ggu+gdn (~18–22 % of prefill busy; top-2 kernels at 8k) — second priority.
3. Decode runs at 58.9 % device utilization (busy 5,580 ms vs wall 9,478 ms for 400 tokens; 42.2 tok/s wall vs 71.7 tok/s device rate) — MTP/verify + host gaps, separate lever.

## Friction / surprises

- `--print_device_statistics` alone does **not** give per-kernel data: (a) IREE defaults to lightweight execution-statistics mode (queue rows only) — needs `--device_profiling_mode=dispatch-events`; (b) the profiling ring is a one-shot **4,096 records** — without `--device_profiling_flush_interval_ms` only the first small request aggregates and the rest is silently dropped (`dropped_records`). Both discovered from `libiree.so` strings; the kit's `devlab_perf.sh` (which carries the real `profile:V` serve-side flags) is DevLab-local and not in the skill tree.
- **2 hidden thinking tokens** start every response (`enable_thinking=false` accepted but no-op on 0.3.0): TTFT needs max_tokens ≥ 4; the kit's 2-token scenarios crash on `round(None)` → staged kit copy bumped to 4 (only kit deviation).
- Model id = deck `name` field, not the model path dir (c262 deck named `inkling-apu-bfprof-c262-cap0`). Wrong model id → readyz 200 but no registration — top suspect if a c262 serve ever looks "up but empty".
- `/v1/models` returns `{data: [...]}`, not a bare list.
- dmesg ring buffer: page-fault/GCVM/oom counts drift between reads (27 at final verify; old lines scroll out) — treat the count as noisy, the absence of new entries as the signal.
- The unmodified kit renderer ZeroDivides on the probe scenario (no measured request → toks=0); the window records the probe's statistics presence instead (marker true, dispatch_function_total 190.4 ms, warm-up only).

## Artifacts

- `window.py` — the whole window (stop-units → probe/pf2k/pf8k/dec kit sessions → admission → c262 126k/261k → restore → verify), with trap-based restore.
- `flagtest.sh` / `flagtest2.sh` — the 4096-ring proof and the flush-fix proof.
- `results/` (on the APU, mirrored below): `records.jsonl` (every phase), `table-prof-{pf2k,pf8k,dec}.md`, `table-c{126,261}.md` (+ `.json`), `samples-{warm,repeat}.csv`, `status-peak-warm.json`, `verify-live.json`, `prompt-261k.json`, serve logs `../logs/serve-*.log`.

---

## Correction 2026-12-06 (from `apu-decode-idle-20261206`): the 58.9 % utilisation is an artefact

The `dec`-scenario utilisation figure in this window (58.9 % device busy) is **wrong**, and the error is
in the statistics route, not in the service. The `--print_device_statistics` histogram **dropped 258,345
of 654,555 dispatches** (`dropped_records`), so its busy total covered ~60 % of the work.

Reconciliation, exact: retained 396,210 + dropped 258,345 = 654,555 = the IRPF bundle's dispatch total for
the same shape. Scaled for the drop, the histogram's 5,803.7 ms becomes **9,584 ms** against the bundle's
raw-timeline union of 9,521.4 ms — 0.7 % apart. The real figure is **95.3-97.8 % busy**, with ~5 % true
idle (601 ns p50 inter-dispatch launch gaps, ~0.16 ms inter-step).

Consequences for anyone reading the tables above: the *shares* are still usable (they are ratios within
the retained set), but **no absolute busy fraction from this window is**. The rule now recorded in
`lean-kernel/docs/45-PROFILING-STACK.md`: if `dropped_records > 0`, the busy total is a lower bound and
must be reconciled against a bundle before it is quoted.
