# APU-TIMING-20261202 — where APU tok/s go at 1K/10K, and how much is dispatch overhead

Box: balthasar (192.168.4.14, gfx1151 Strix Halo, 32 CU, LPDDR5X-8000), `loom-serve` 0.3.0, deck `k-r8-p4096`
(rows 8, ctx 147456, prefill_capacity 4096, prefix_cache 8), fp8 package `Inkling-2-Mini-fp8kv` (113c95b7…).
Protocol (existing harness, `tools/c2/apu-profile-20261202/` + APU `~/apuprof`): fresh server on :8403,
`--device_profiling_mode=dispatch-events`; driver = 2 pings(48 tok) + 1 new(256 mt) + 1 cached (same session);
B−A SIGTERM-dump diff isolates the cached request = D=254 decode steps + one tail-chunk re-prefill (O rows).
Regimes (co-tenancy: llama.cpp CPU burn + `wolf` game):
- **cont-H** (1202 arms + microbench, today 01:34–01:41Z): GPU 98 % busy, 70–71 °C, game + llama. All 1K/10K arms + µs/launch below.
- **cont-M** (1201 arms, yesterday): GPU 100 %, 63–89 °C, llama CPU burn. f10k2/f127k.
- **quiet**: no window available (game never idled). Given references only: 38.8 ms 1K step (≈25.8 tok/s), 23.7 tok/s @1K.

## 0. Correction (2026-12-02): the "per-launch dispatch re-entry" interpretation was wrong

> The original §3–§6 of this document read the 1K gap Δ = 34.2 ms (25.5 µs × 1,339 launches) as
> **per-launch dispatch re-entry**: the queue drains between dispatches, so every launch pays
> ~the isolated latency, and "55 % of the cont-H 1K step is per-launch dispatch re-entry, not
> work" (§3), with the CU/wall inflation attributed to "KFD queue re-entry under co-tenancy"
> (§4). **That claim was wrong; this correction supersedes it.**
>
> A source audit (full trace with line numbers: `docs/APU-SUBMISSION-20261202.md`) shows a
> decode step is **one Loom command**, recorded once into **one reusable HAL command buffer**
> (`loom/src/loom/serve/service/text/stages.c:318-322`,
> `loom/src/loom/runtime/command/hal_command_buffer.c:366-446`), submitted with **one
> non-blocking `iree_hal_queue_execute`** (`loom/src/loom/runtime/execution/execution.c:315-339`),
> and the host waits **exactly once** per step on the feedback semaphore
> (`execution.c:501-506`). There is no per-dispatch enqueue, doorbell or block: all ~1,339
> dispatches ride as blocks in one AQL submission packet
> (`runtime/src/iree/hal/driver/amd/gpu/queue/aql/queue.c:847-862`), and the per-dispatch
> start/end profile ticks are stamped by **firmware on the device**
> (`runtime/src/iree/hal/driver/amd/gpu/queue/aql/packet.h:101-104`).
>
> **Therefore Δ = CU-sum − wall is device-side**: firmware per-packet overhead and span overlap
> between dispatches, not host time. A host-block story cannot produce CU-sum > wall in any
> regime (disjoint device spans cannot sum past the wall that contains them), yet CU-sum
> exceeds wall in the solo single-request arms with no GPU co-tenant
> (`tools/c2/apu-profile-20261202/decomp.json`: f10k2 31.63 vs 27.6 ms; f127k 106.72 vs
> 80.12 ms). And `host_execution_*_total=0` is **structural**: the AMD GPU profile driver emits
> no host-execution rows at all — it supports only the QUEUE / DISPATCH / EXECUTABLE-METADATA
> families (`runtime/src/iree/hal/driver/amd/gpu/profile.c:626-633`) — so the field had nothing
> to sum; it was read as missing attribution when it means "this driver does not produce that
> family."
>
> **Unaffected by this correction:** every measurement — the §1 census (1,338.8 launches/step),
> the §2 microbench (24.8 / 8.6 / 3.6 / 2.9 µs vs batch depth), the §3 CU/wall table — and the
> §5 fusion arithmetic, which sized removable launch cost at **≈6.8 ms/step at 1K (11 %) and
> ≈1.7 ms/step at 10K (5 %)**. The fusion estimate is unaffected while the 34 ms figure was
> wrong: Δ is device-side span overhead, not per-launch host cost, and it is not the removable
> amount — the removable amount is the device time of the launches fusion eliminates, which the
> per-target sums compute. The superseded readings are left in place in §3/§4/§6, each marked
> where it is wrong.

## 1. Launch census per decode step (B−A diff, D=254, O removed; identical at 1K/10K/127K)

Total **1,338.8 launches/step** decode (+3.8 amortized O = 1,342.6 raw; total Δ 341,018 in all four arms). Classes: GEMM/MoE-GEMM 530 · attention 193 · elementwise/routing/other 616 · O 3.8.

| # | kernel | launches/step | µs/step @10K cont-M | µs/launch @10K |
|---|--------|--------------:|--------------------:|---------------:|
| 1 | g_mv_q8_0_k2304_q8_r1 | 240.9 | 5,002 | 20.8 |
| 2 | g_ink_rms_norm_q8 | 152.6 | 646 | 4.2 |
| 3 | g_mv_f32_k4608_r1 | 96.4 | 658 | 6.8 |
| 4 | g_ink_concat_rms | 96.4 | 238 | 2.5 |
| 5 | g_ink_ctrl_apply | 96.4 | 674 | 7.0 |
| 6 | g_ink_sconv1_stat_add_c2304 | 88.3 | 249 | 2.8 |
| 7 | g_mv_f32_k2304_r1 | 48.2 | 282 | 5.8 |
| 8 | g_mv_q8_0_k3072_q8_r1 | 48.2 | 1,725 | 35.8 |
| 9 | g_ink_attn_combine_l1 | 48.2 | 247 | 5.1 |
| 10 | g_ink_attn_combine_l1_merge | 48.2 | 105 | 2.2 |

(7 more at 48.2/step: moe_topk, moe_combine, qr_prep + ties; moe_gu/dn_nvfp4 44.2 each; attn_split 8.0;
attn_split_swa + sconv1_swa_kv_prep 40.2 each; ~60 more small kernels make up the 616/step elementwise class.)
**Per prefill**: ~1.0–1.5K launches per ≤4K-token chunk (O rows 970; f127k A-arm 1.4K/chunk avg over 32 chunks,
±30 %); 1K prompt = 1 chunk ≈ 1K launches; 127K new prefill ≈ 45K launches.

## 2. Per-launch overhead — direct measurement (cont-H)

Method: trivial kernel (1 WG × 8 lanes, copies 64 B) in a Loom `check.benchmark`, run with `loom-benchmark
--measure=dispatch_complete --device=amdgpu` (device 5510/8060S = this APU). Score = host submit → queue
completion (wall); N dispatches serialized per batch; 1,000 batches:

| batch N | dispatches | µs/launch (mean) | p50 | min/max |
|--------:|-----------:|-----------------:|----:|--------:|
| 1 (isolated) | 1,000 | **24.8** | 20.1 | 11.6 / 81.0 |
| 8 | 8,000 | 8.6 | 8.4 | 5.1 / 16.7 |
| 32 | 32,000 | 3.6 | — | — |
| 128 | 34,176 | **2.9** | — | — |

Isolated (single-dispatch) submit→completion latency ≈ 20–25 µs; dense-burst per-dispatch
≈ 2.9–3.6 µs. Raw: `~/apuprof/r{1,8,32,128}.json`.
**Reading (corrected 2026-12-02)**: each batch is one command buffer submitted in one execute
(see `docs/APU-SUBMISSION-20261202.md`), so the per-launch figures are the amortized cost per
dispatch of one burst of N — host record + one execute + device execution — **not a
per-dispatch host round trip**. The original label "steady-state submit cost ≈ 3 µs" is
superseded: the host submits once per burst, not once per launch.

## 3. Step-time decomposition (CU-sum/step from B−A dispatch table; wall from driver, B-cached request)

| depth | regime | wall | CU-sum | CU/wall | Δ = CU−wall | Δ per launch |
|-------|--------|-----:|-------:|--------:|------------:|-------------:|
| 1K (a1k) | cont-H | 61.7 ms | 95.8 ms | 1.55 | 34.2 ms | **25.5 µs** |
| 10K (a10k) | cont-H | 67.6 ms | 73.0 ms | 1.08 | 5.4 ms | 4.0 µs |
| 10K (f10k2) | cont-M | 27.6 ms | 31.6 ms | 1.15 | 4.0 ms | 3.0 µs |
| 127K (f127k) | cont-M | 80.1 ms | 105.8 ms | 1.32 | 25.7 ms | 19.2 µs |

Serve logs show `host_execution_*_total=0` — **structural, not missing attribution**: the AMD
GPU profile driver emits no host-execution rows at all (QUEUE / DISPATCH / EXECUTABLE-METADATA
families only; `runtime/src/iree/hal/driver/amd/gpu/profile.c:626-633`), so the counters had
nothing to sum. The table sums are firmware-stamped device spans
(`runtime/src/iree/hal/driver/amd/gpu/queue/aql/packet.h:101-104`).
**Reading (corrected 2026-12-02; see §0)**: Δ = CU-sum − wall is **device-side** — firmware
per-dispatch packet overhead plus span overlap between dispatches inside the single per-step
submission burst. There is no per-launch host cost: one command, one reusable buffer, one
non-blocking `iree_hal_queue_execute`, one host wait per step
(`docs/APU-SUBMISSION-20261202.md`). The original reading — queue drains per launch, every
launch pays ~isolated latency, 1,339 × 25.5 ≈ 34 ms = "55 % of the step is per-launch dispatch
re-entry", "anchors match" the §2 isolated 24.8 µs — **was wrong and is superseded**; the §2
anchor match was a coincidence (the microbench measures a single-dispatch submit→completion
round trip, a different quantity). At 10K the same launches cost 4–5 ms (6–8 %): longer
kernels keep the pipe full. CU class split @10K cont-M: GEMM 53 % / attn 15 % / O 18 % / elementwise 14 %; @1K cont-H:
57 / 13 / 16 / 14 (GEMM inflated by BW sharing: g_mv_f32_k4608_r1 130 µs cont-H vs 6.8 µs cont-M ≈ 65 vs
145 GB/s effective — game on LPDDR5X). Quiet split of the given 38.8 ms 1K step: **not measured** (no quiet
window available today).

## 4. Card comparison — skipped (read-only check only)

No step-level profile exists on the card (casper, R9700): serve logs carry no HAL dispatch dumps; C2/SWA
artifacts are kernel A/B device times only (e.g. quiet-card `g_ink_attn_split_swa_span` ≈ 41 µs isolated); new
card runs need a card window — forbidden. Record says: HANDOFF (quiet card, batch-1) device vs host wall
within 3–5 % → quiet CU/wall ≈ 1.0. **Launch count is a model property (identical 1,339/step on APU); the
CU/wall inflation (1.08–1.55) is an APU/regime property — device-side per-dispatch span
overhead (firmware packet service + span overlap), largest when kernels are short relative to
per-dispatch service time (corrected 2026-12-02; the original attribution, "KFD queue
re-entry under co-tenancy," was wrong — §0).**

## 5. What fusion buys

X = removable launch cost, from the per-target sums below: **≈6.8 ms/step @1K cont-H (~11 %);
≈1.7 ms/step @10K (~5 %)** — **this estimate is unaffected by the 2026-12-02 correction**
(§0). The original §5 headline ("1,339 × per-launch: 34.2 ms/step @1K (55 %); host-submit
floor 1,339 × 2.9 µs ≈ 3.9 ms") was part of the superseded reading: Δ is device-side span
overhead, not per-launch host cost, so the 34 ms figure was wrong, and there is no per-launch
host-submit floor to begin with (one burst, one doorbell per step; the 2.9 µs/launch is a
dense-burst per-dispatch figure, §2). The removable amount is the device time of the launches
fusion eliminates — exactly what the per-target sums below compute, in µs/launch.
Top-3 fusion targets (launches × µs, elementwise; each latency-bound launch ≈ 1 global round-trip
(~1.5 µs) + device-side per-dispatch service (~3 µs), so fusing removes the launch's device time; work-anchor =
cont-M 10K µs/launch):
1. **g_ink_ctrl_apply** — 96.4/step × 7.0 µs = 674 µs/step @10K (fuse into attn/MoE boundary). @1K: 96.4 × 28.2 = 2.71 ms = 4.4 % of cont-H step.
2. **g_ink_rms_norm_q8** — 152.6/step × 4.2 µs = 646 µs/step @10K (fuse into GEMM epilogue). @1K: 152.6 × 16.9 = 2.58 ms = 4.2 %.
3. **MoE bookkeeping** {moe_topk 48.2×4.8, moe_combine 48.2×1.8, qr_prep 48.2×5.1} = 365 µs/step @10K, 144.6 launches (fuse into expert-GEMM boundary). @1K: 144.6 × ~10.5 ≈ 1.5 ms = 2.4 %.

Combined: ≈1.7 ms/step @10K (~5 % of CU), ≈6.8 ms @1K cont-H (~11 %); launches 1,339 → ~950/step. The launch-count
cut is regime-invariant; cont-H µs overstate quiet gains (BW-sharing inflates every launch), quiet gains ≥ the
10K anchor. Biggest single kernel by time is g_mv_q8_0_k2304_q8_r1 (8.2 ms/step @127K, 5.0 @10K, 241 launches)
— work (weight streaming): a kernel-tuning/epilogue lever, not a launch-overhead one.

**Kernel-work side, measured 2026-12-02 (V2 attention staging).** `g_ink_attn_split` (8.0
launches/step; the kernel carrying 44 % of decode time at 127K per `docs/APU-KNOBS-20261202.md`)
with V2 = 4 KB K/V page staged to LDS (wave 0, `pipeline(16)` burst, one workgroup barrier;
stock per-token compute from LDS) measured **−48.6 % kernel time at 127K (3495 → 1798
µs/launch)** and **+35.7 % end-to-end (17.98 → 24.40 tok/s)**: three interleaved pairs,
per-pair kernel ratios 0.514 / 0.517 / 0.513 (e2e 1.370 / 1.337 / 1.365), **bit-identical to
stock in L1 on all three emulator cases** (cross worst 0.0 in A/B/C), needle (ZQ-4417-K,
126,839-token prompt) and arithmetic (139,759-token prompt → 391) checks passed, sibling
kernels unchanged (`g_ink_attn_split_swa` 34.5 vs 34.6 µs). The e2e delta (14.6 ms/step at
127K) matches 8 × 1.697 ms kernel delta. At 10K the same variant is −30.8/−30.7 % kernel with
+2.0/+4.6 % e2e (attn is only ~4–6 % of dispatch at 10K). Measured contended (no quiet window;
clean-box verdict INCONCLUSIVE per the pre-registered boundary; the V1 fallback trigger was not
met). Source: `/home/user/projects/inkling/docs/APU-ATTN-V2-20261202.md`,
`/home/user/projects/inkling/tools/c2/attnvar-20261202/`.

## 6. Answer to the 1.7× gap (corrected 2026-12-02)

At 1K under co-tenancy the step is kernel work + BW sharing (game on LPDDR5X) + device-side
per-dispatch span overhead (the 34 ms Δ of §3, originally misread as host dispatch re-entry —
that claim was wrong, §0). The controllable APU-side costs are unchanged in kind: **launch
count** (fusion, §5: ≈6.8 ms/step at 1K, ≈11 %) and **kernel work** (the V2 attention staging
result in §5 shows the attention lever is real: −48.6 % kernel at 127K, +35.7 % e2e) →
**fusion + attention staging first at 1K, kernel tuning (GEMM) first at 10K+**. The quiet
38.8 ms split remains unmeasured — needs a quiet window; the §2 isolated 24.8 µs is a
single-dispatch submit→completion round trip, i.e. an upper bound on the *per-step* host submit
cost (one submit per step, not per launch), not a per-launch penalty.

## 7. Commands & traceability

```
ssh austinsr@192.168.4.14   # arms, cont-H 01:34–01:38Z, deck k-r8-p4096, :8403:
~/apuprof/arm.sh ~/k-r8-p4096.json k-r8-p4096 {a1k,a10k}-{a,b} --chars {4000,30000} --new 1 --cached {0,1} --max-tokens 256
~/loom03/bin/loom-benchmark ~/launchovh/trivial.loom --benchmark=@triv_bench --device=amdgpu \
  --measure=dispatch_complete --batch-size={1,8,32,128} --output=rN.json
python3 tools/c2/apu-profile-20261202/analyze.py a1k serve-a1k-a.log serve-a1k-b.log --decode-steps 254
```
Artifacts: `tools/c2/apu-profile-20261202/` (serve/driver a1k*, a10k*, decomp.json; f10k2/f127k = 1201) + APU `~/apuprof/`, `~/launchovh/`.
Driver walls ms/step: a1k 62.35/61.65, a10k 67.70/67.60, f10k2 44.92(cold)/
27.28/27.60, f127k 80.12(cached). State: :8402 untouched (pid 731974, k-r8-p4096, health ok); :8403 free; sampler killed; co-tenants unmodified.
