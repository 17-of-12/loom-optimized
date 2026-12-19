# NemoChonk kernel-chain analysis — short / 2k / 32k captures (2026-12-19)

Record `records/analysis.json` (sha256 `948049c2…`); reproduce: `python3 /home/user/projects/loom-optimized/tools/c2/nemochonk-profile-analysis-20261219/analyze.py` — re-dumps the dispatch streams from the three `.irpf` bundles (irpf-peek), cross-checks every sum against `kernels-*.json`, asserts dropped counts against the brief. Captures: `tools/c2/nemochonk-profile-20261219/` (strix-play, gfx1151 Radeon 8060S, 40 CU; chat-1m: rows 4, context 1048576, prefill_capacity 4096, draft_depth 7; flags dispatch-events,executable-metadata,queue-events, flush 200 ms). Program sources read read-only from strix; local snapshot hashes equal strix's (in `analysis.json:program_source_hashes`). Tags: **[m]** measured · **[d]** derived · **[h]** hypothesis.

## 1. Inventory and truncation bounds [m]

| capture | prompt/out tok | recorded | dropped (frac) | recorded sum (lower bound) | span | names excl cmd |
|---|---:|---:|---:|---:|---:|---:|
| short | 29 / 21 | 7,127 | 1,314 (15.6 %) | 373.75 ms | 8.666 s | 98 |
| 2k | 3,216 / 64 | 24,604 | 8,597 (**25.9 %**) | 1,989.02 ms | 4.331 s | 107 |
| 32k | 48,016 / 16 | 18,495 | 1,447 (7.3 %) | 18,753.69 ms | 26.018 s | 111 |

Sums are **lower bounds** (bounded ring per 200 ms flush; nothing extrapolated over a hole). The 2k damage is decode: four bursts cap at exactly 4,096 records (ring cap); 2k decode is 75.0 % device-busy vs 97.5 % / 83.0 %. 2k prefill is intact: 3,216 tok = one chunk, 923 records, 99.9 % busy. 128 `__command_launch_counts_*` records per capture cost 1.38 / 5.00 / 1.95 ms = **0.37 / 0.25 / 0.01 %** — command overhead is not a lever.

## 2. Phase classification — from stream markers, not assumed [m]

`nc_packet_decode` opens the request / each prefill chunk; `nc_head_q4_build_lazy` closes each chunk (one-shot lazy head build: 6.5–11.6 ms first, 0.6–0.9 µs guards after) and opens each decode head pass; `nc_head_q4_scan_wmma_ep` (~2.1 ms) is the real 262k-vocab head pass. Prefill kernels: panel/tiled names, chunk-multiple counts (`*_pf_*`, `*_panelA_*`, `*_tm128`; grid `4096 × 832 × 1` on `nc_moe_pf_up_tm128`); decode kernels: token-width names (`*_t4_g`, `*_t1`, `*_t8`), per-layer counts (t4_g 188 ≈ 6 steps × 32 GDP layers).

| phase | short | 2k | 32k |
|---|---|---|---|
| cold activation | 38 rec / 1.8 ms dev / 8.287 s wall | 38 / 1.6 ms / 2.071 s | 38 / 1.9 ms / 7.193 s |
| prompt pass (t<64; 29 tok never enters the panel path) | 599 / 129.1 ms / 99.7 % | — | — |
| prefill (t≥64 chunks) | — | 923 / 1,170.4 ms / 99.9 % | 11,417 / 18,489.6 ms / 99.9 % |
| decode (head passes) | 6,490 / 242.8 ms / 97.5 %, 6 passes | 23,643 / 817.1 ms / 75.0 % (trunc), 18 | 7,040 / 262.2 ms / 83.0 %, 7 |

Cold activation is **host-bound**: 28 `nc_prep_f32_bf16_kern` dispatches of ~60 µs, prep spans **7.642 / 1.829 / 6.372 s** (gaps 0.07–0.53 s) — 1.6–1.9 ms device inside 2.1–8.3 s wall. The brief's "~4.5 s" is the mean of values differing 3.5×; 2k (run second, warm page cache) is the fast outlier; why 32k's is 3.5× 2k's on identical weights is not attributable from dispatch events.

## 3. Family shares (rules in `analysis.json:family_rules`) [m]

Whole capture excl command, short / 2k / 32k: moe 52.3 / 43.1 / 37.8 % · gdp 21.8 / 28.6 / 28.7 % · linear 11.1 / 13.2 / 14.7 % · dsa 1.8 / 4.1 / 9.6 % · norm_resid 1.3 / 6.3 / 8.7 % · lm_head 5.5 / 2.6 / 0.1 % · mtp 5.5 / 1.7 / 0.1 %. Two functional regroupings vs name-prefix rules: the `…gdp_qkvg…` panel GEMM counts as **gdp**; `*shdn_latup*` / `router_latdn` count as **moe**. Decode-phase (2k): moe 43.7 · gdp 26.6 · linear 10.7 · dsa 6.0 · lm_head 6.2 · mtp 4.2 %. 32k prefill-only: moe 37.8 · gdp 28.7 · linear 14.8 · dsa 9.6 · norm_resid 8.8 %.

## 4. 32K prefill: 385.1 µs/token, flat except DSA [m+d]

`48016 = 11×4096 + 2960` → 12 chunks, bodies exactly 923 records. Body busy grows 1,476.8 → 1,661.5 ms (+12.5 %) chunk 1→11 while **non-DSA busy is flat** (1,428.5 → 1,414.5 ms): all growth is DSA (48.3 → 247.0 ms; 3.3 → 14.9 % of chunk). Per-chunk table + per-kernel DSA breakdown: `analysis.json:captures.32k.prefill_chunks`. **32K prefill per prompt token = 18,489.6 / 48,016 = 385.1 µs = 2,597 tok/s** [d]; 2k: 363.9 µs. Dominant chain (share of prefill busy):

| kernel | n | ms | µs/launch | % prefill |
|---|---:|---:|---:|---:|
| `nc_linear_q8_0_wmma_128x256_f16x_gdp_qkvg_f16_panelA_k64` | 384 | 4,341.1 | 11,305 | 23.5 % |
| `nc_moe_pf_up_tm128` | 336 | 2,795.0 | 8,318 | 15.1 % |
| `nc_moe_pf_dn_tm128_f16ys` | 336 | 2,652.0 | 7,893 | 14.3 % |
| `nc_linear_…relu2_f16_pad128_to_panel_k64` (every FFN gate GEMM) | 384 | 1,210.5 | 3,152 | 6.5 % |
| `nc_linear_…shdn_latup_panelA_k64_f16out` (latent MoE up) | 336 | 1,017.0 | 3,027 | 5.5 % |
| `nc_gdp_prefill_f16_panel_k64` | 384 | 967.8 | 2,520 | 5.2 % |
| `nc_dsa_prefill_sparse_wmma_panel_k64` | 96 | 789.6 | 8,225 | 4.3 % |

Roofline [d]: qkvg GEMM = grid ceil(4096/128)×72 panels × K=3072 (`nc_linear_wmma.loom:13830-13841`) = 463.9 GFLOP/launch → **41.0 TFLOP/s** (no supported peak anchor: all 1,322 `vector.mma` sites are `vector<16xf16>`; the earlier 43.8 TFLOP/s i8-WMMA peak is retracted in `nemochonk-kernel-review-20261219`). Whole prefill: 643 TFLOP → **34.8 TFLOP/s** over 18.49 s; 99.9 % device-busy. **No kernel is anomalously slow vs roofline** — the qkvg GEMM is the measured ceiling; anomalies are DSA (§5) and short's cold decode tail (§6). MoE pf pair spreads 5.4–9.9 ms/launch — data-dependent tiling (`workgroups(16, max_tiles)`, `nc_moe_mxfp4_pf.loom:2443-2450`), not variance.

## 5. DSA: runtime dense→sparse path switch, then superlinear growth [m]

Chunks 1–5 run the **dense** path (`nc_dsa_prefill_flash2_panel_k64` active, 1.42 ms/launch at chunk 1; `nc_dsa_topk_1wg_b128`, `nc_dsa_idx_topk2048` are 0.7–0.9 µs guards); chunks 6–12 the **sparse** path (those become guards; topk_1wg 340→624 µs/launch, `idx_score_pf_v4` 252→448 µs, sparse_wmma 7.7→13.6 ms/launch). The split is runtime metadata — `n_sparse`/`n_dense` load from `sp_meta[0]/[1]` (`nc_epoch.loom:977-982`); the predicate is invisible to dispatch records, so the switch point (~20K live context) is observed, not derived. 128 launches/chunk = 8 layers × 16 sub-batches (`sb0..sb15`, `nc_epoch.loom:1499-1694`). Terms across chunks 1→11: `sparse_wmma` 3.0→13.6 ms with **fixed top-2048 work per token** — a KV-gather locality effect [h; prove: metrix L2/HBM counters at two context lengths]; `topk_1wg` 0.7→624 µs ≈ linear in live context; `idx_score` 19.5→448 µs = 23× for 10.7× context (superlinear, confounded by the switch). At 32K DSA is 9.6 % of prefill; extrapolating the slope it dominates at 128K+ — **not attempted** (no 128K capture).

## 6. Decode: fixed step signature, two anomalies [m]

2k records/step: `[1039, 1111, 1886, 1111, 1111, 1874, …]` ((1111, 1111, ~1874)×5); 32k: `[1039, 1111, 1886, 1111, 1111, 689, 93]` (tail truncated). The ~1874 steps are either deeper MTP draft rounds or intervals spanning a dropped marker (2k lost 25.9 % in 4,096-capped bursts); this capture cannot separate them — a re-capture with larger ring / flush ≤50 ms or per-step acceptance stats would [h]. Tokens per head pass: short 3.50, 2k 3.56, 32k 2.29 (draft_depth 7 ⇒ max 8; acceptance not exposed). **Anomaly 1 — short's decode is cold-contaminated**: `nc_moe_mxfp4_up_act` first launches 1.3–2.0 ms decay to ~0.2 ms within one step; `down_split` mean 1,020.7 µs in short vs 59.4 / 73.3 µs in 2k / 32k (short's 0.13 s prompt pass never warms the weights) — after deactivation the first tokens pay 5–10× MoE/GDP costs. **Anomaly 2 — GDP decode launch pair**: `nc_gdp_in_proj_q8_0_t4_g` 271 µs × 188/712/188 launches vs its `…_t8` sibling at 0.8–0.9 µs × the same counts — an **empty guard** (`range(%nt_u, 1, 4)`, `nc_linear_fast.loom:2014-2028`); at ≤4 tok/step it costs dispatch slots, no bytes. Not a lever here.

## 7. Wall-time reconciliation [m; formulas in analysis.json]

| capture | client wall | capture span | uncovered | cold span | prefill | TTFT check |
|---|---:|---:|---:|---:|---:|---|
| short | 8.854 s | 8.666 s | 0.188 s | 8.287 s | 0.130 s | 8.287+0.130+0.24 glue ≈ 8.66 vs **8.659** |
| 2k | 7.065 s | 4.331 s | **2.734 s** | 2.071 s | 1.171 s | 2.071+1.171+**2.80 unattributed** vs **6.045** |
| 32k | 26.081 s | 26.018 s | 0.063 s | 7.193 s | 18.509 s | 7.193+18.509+0.16 glue ≈ 25.86 vs **25.864** |

Residuals: cold activation (host weight load between prep dispatches), dropped records (2k decode; lower-bound sums), CPU/streaming glue (0.16–0.24 s), MTP (4.2–7.2 % of decode busy). **2k's 2.734 s uncovered wall (38.7 % of wall) is not attributable from dispatch events** — candidates: host weight work before the first prep dispatch, or server request handling before the first dispatch. A fully dropped prefill chunk is ruled out (3,216 tok fit one chunk); a dropped decode step is ~43 ms, not 2.7 s. Settling it needs host-side timing (uprof on loom-serve in-window) — not attempted.

## 8. Kernel definitions read (strix read-only; lines in the hash-equal local snapshot)

- `…gdp_qkvg_f16_panelA_k64` (`nc_linear_wmma.loom:13830`): grid ceil(n/128)×72, wg 256 — GDP q|k|v|g|a|b projection GEMM, prefill panel path. `nc_moe_pf_up_tm128` / `…_dn_tm128_f16ys` (`nc_moe_mxfp4_pf.loom:2443/7371`): grid (16|6, max_tiles) — prefill MoE, data-dependent tiling.
- `nc_dsa_topk_1wg_b128` (`nc_dsa_topk_1wg_b128.loom:43`): one 256-thread WG/token — sparse-path top-2048. `nc_dsa_idx_score_pf_v4` (`nc_dsa_idx_pf_v4.loom:27`): grid (⌈stride/4096⌉, ⌈n/32⌉) — indexer scoring, 16-way sub-batched. `nc_moe_mxfp4_up_act` (`nc_moe_mxfp4_dec.loom:246`): grid (256, 10, n_tokens) — decode MoE, **every token walks its own 10 experts, no bucketing**.
- `nc_gdp_in_proj_q8_0_t4_g` (`nc_linear_fast.loom:2014`): grid (2316, has_t4), tokens from the epoch header bounded `range(1,4)` — decode GDP in-proj, ≤4 tok/launch.

## 9. Ranked opportunities vs hardware-bound work

Hardware-bound (at/near a recorded ceiling — treat as done):
1. **GDP qkvg prefill GEMM — 23.5 % of prefill at 41.0 TFLOP/s (no supported peak anchor; f16 WMMA kernel).** Only fewer FLOPs/bytes help; quant already Q8_0. Evidence: §4.
2. **Prefill host/launch overhead — 99.9 % device-busy, command records ≤0.37 %.** Nothing to reclaim.
3. **GDP in-proj decode — ~60 MB/launch at 271 µs ≈ 222 GB/s** vs 256 theoretical / ~240 peak / 165–197 effective anchors (`docs/STRIX-HALO-DEPLOY.md:88-90`). Bandwidth-bound; lever is bytes (Q4_K/Q5_K trunk). Confirm: golden+KL gate **and** step-time A/B.

Low-hanging candidates (share × distance from ceiling):
4. **Decode MoE — 38.5–43.7 % of decode busy; grid (256, 10, n_tokens), no expert bucketing.** ~28 layers × 10 experts × 3.34 MB ≈ 936 MB/step if reads are unique (mostly are, at 2.3–3.6 tok/step over 512 experts); MoE busy ~20 ms/step ⇒ ~47 GB/s ≈ 20 % of the 240 anchor — latency/occupancy-bound, not bandwidth-bound [d+h]. Confirm: metrix `hbm_bandwidth_utilization` + L2 hits on one step, or A/B of an (expert,row)-bucketed decode MoE.
5. **Prefill wide-residual + norm — 8.8 % of 32k prefill (1,635 ms; top two hc kernels 1,104 ms) reading F32 streams** (`nc_hc_fused.loom:2893` view `<[n]x3x3072xf32>`; update already f16); f16/bf16 streams halve the dominant traffic. Confirm: paired chunk A/B + numerical gate.
6. **DSA prefill superlinearity** — the only growing term (§5); 9.6 % at 32K, rising with context. Confirm: 128K capture with this script; the `sp_meta` producer pins the dense/sparse predicate.
7. **Cold-activation decode tail** (anomaly 1): warm-up or weight pinning removes the 5–10× first-step costs. Confirm: first-token latency A/B (card window — not attempted).
8. **MTP depth vs acceptance**: 2.29–3.56 tok/pass at depth 7; if acceptance is low at long context, depth is cost. Confirm: acceptance stats or draft_depth A/B (card window — not attempted); acceptance is not exposed in any local artifact.

Measured away: command/launch overhead (≤0.37 %), prefill host idle (0.1 %), activation device time (1.6–1.9 ms), empty t8 guard launches (0.8 µs each).

## 10. Limitations

Recorded sums are lower bounds; no extrapolation over holes. A dispatch-events bundle carries no counters, wave occupancy or ISA mix: "bandwidth-bound" here means *achieved rate against a recorded anchor*, never measured HBM utilisation. One request per capture, greedy, `reasoning_effort=low`, one cold start each, rows = 1 of 4. The 936 MB/step and 222 GB/s figures are byte models from the kernel definitions + FACTS.md geometry [d/h]. Draft acceptance unobservable.

## Friction
Unclear directions: the brief's "classify using … grid sizes" — `kernels-*.json` has no grid (name/count/min/max/total only); grids came from the irpf dump (partially recorded: `4096 × 832 × 1` on `nc_moe_pf_up_tm128`, "Not recorded" on the qkvg GEMM) plus each kernel.def's launch config. Surprising defaults: the 4,096-record ring cap per flush silently ate 25.9 % of the 2k capture in four decode bursts; irpf-peek's summary labels every `nc_*` kernel "other" and prints only the 5 largest bursts, so all structure had to be re-derived from the per-dispatch dump. Missing tooling: no counter path in a dispatch-events bundle (§9 items 4, 6 stay hypotheses); no per-step acceptance stats (the 1111/1874 pattern and MTP-depth question are unresolvable locally).

## Pre-existing findings
- Prior pass in the capture dir (`nemochonk-profile-20261219/analysis/REPORT.md`) claims 2k prep "packs 18 activation dispatches into 55 ms" and 2k tokens/step 2.71; the raw stream shows a 1.829 s prep span and 3.56 tok/observed-head-pass — different segmentation, both in the tree.
- Brief's "~4.5 s cold weight activation" = mean of 7.64 / 1.83 / 6.37 s prep spans (3.5× spread, same weights); per-capture values are the defensible ones.
- `kernels-*.json` (capture_analyze export) has no grid column; grid evidence needs the irpf dump, which records grids for only some kernels.
- 2k's 2.734 s uncovered wall (38.7 %) has no dispatch-event explanation; needs host-side timing.
- DSA dense/sparse predicate lives in runtime `sp_meta` (`nc_epoch.loom:977-982`); no capture artifact exposes it — the ~20K switch point is observed-only.
