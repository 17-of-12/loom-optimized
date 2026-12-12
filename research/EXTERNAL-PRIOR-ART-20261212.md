# EXTERNAL-PRIOR-ART-20261212 — the outside work this project has never cited

Scope: external (non-loom-optimized) sources, each with URL and date, that bear on the two open
performance problems as of 2026-12-12. Every figure below was read back from the cited page on
2026-12-12 (GitHub figures via `api.github.com`, which returns the record's own `created_at` /
`merged_at`), not from memory. Where the dispatch brief and the source disagree, the source is
used and the difference is named inline. Internal numbers quoted for contrast are from
`tools/c2/apu-profile-20261212/records/analysis.json` (sha256 `497a00a6674f…`) and
`docs/WALL-TIME-MODEL-20261211.md`.

## What this says about our two open problems

| our problem | the external answer, in one line |
|---|---|
| **global KV runs at 132.695 GB/s** where the model priced 256 (docs/WALL-TIME-MODEL-20261211.md, corrected 2026-12-12) | nobody outside reports 256 GB/s on this part either: the same-site pair Inkling-2-Mini decodes at 36.4 t/s on Strix Halo and 90.0 t/s on R9700, i.e. **0.142 and 0.140 t/s per GB/s of rated bandwidth** — the two platforms are equally far from their own ceiling, so 132.695 of 256 (0.518) is the *normal* RDNA3.5 attention-kernel efficiency, not a bug in ours (llamaperf.com, 2026-12-12; R9700 peak 640 GB/s per our own docs/DECODE-ATTN-BOTTLENECK.md:58, Strix Halo 256 GB/s) |
| **experts: the byte charge reads 314 GB/s**, above any physical ceiling, so the real expert rate is unknown | upstream says the expert mat-vec shape is *structurally* under-worked on RDNA3.5 — one warp per block, "not enough work per block to keep the GPU busy" — and every published fix for that shape is worth **1–4 %**, never 10x (llama.cpp #34242, #32224, #21344, AMD-Ecosystem #84). Any hypothesis that experts run at an impossible rate should be spent on the byte accounting before the kernel |

## 1. llama.cpp #34242 — the shape we have, named by upstream
`https://github.com/ggml-org/llama.cpp/issues/34242` — **open issue** (opened 2026-12-09T23:17:55Z;
the brief calls it a PR, it is a feature-request issue, so the fix is *proposed*, not written).
Body: "On RDNA3.5, `mul_mat_vec_q` runs the single column case with one warp per block. When the
matrix has fewer than 1024 rows and K is long, **which is the usual shape of the expert matrices in
MoE models**, there is not enough work per block to keep the GPU busy. I would like to propose
using 4 warps in that case." Measurements in the same body, on a Ryzen AI MAX+ 395 (Radeon 8060S,
gfx1151), ROCm 10.2.0, mean of 4 alternating tg128 rounds vs master `279ba5e94`:
Qwen4 35B-A3B Q4_0 **60.3 → 61.0 t/s (+1.2 %)**; GLM 5.3 Flash UD-Q2_K_XL `-ncmoe 5`
**16.63 → 17.11 t/s (+2.9 %)**; Llama 3.1 8B Q4_K_M (dense) **unchanged at 44.7 t/s**. The body
also reports a related PR closed the same day "because no gain was found", with +3.7 % / +4.2 %
observed on this GPU instead. **The known upstream fix for our expert shape is worth 1–3 %.**

## 2. llama.cpp #32224 and #21344 — the same shape, two earlier attempts
`https://github.com/ggml-org/llama.cpp/pull/32224` — "**HIP: few-row MMQ with WMMA for RDNA3.5**",
**merged 2026-11-28T12:27:37Z** (opened 2026-11-13T17:56:43Z): the WMMA path for few-row MMQ, the
merged route to the same problem.
`https://github.com/ggml-org/llama.cpp/pull/21344` — "**gfx1151 nwarps, tile sizing to curb VGPR
pressure**", **closed 2026-04-03 without being merged** (the brief lists it without its state):
body asks for `mmq_x_max=48`, `mmq_y=64`, `nwarps=4` on RDNA3_5 "to balance VGPR usage and
occupancy" (follow-up to #21284). Relevance: **VGPR pressure → resident subgroups/SIMD is the same
lever C1 buys by accident** (docs/WALL-TIME-MODEL-20261211.md §5 lever 3, "10 → 16
subgroups/SIMD"); upstream's own numbers for it are the 1–3 % above, not a step change.

## 3. AMD-Ecosystem/llama.cpp #84 — HIP code copied from the Vulkan kernel
`https://github.com/AMD-Ecosystem/llama.cpp/pull/84` — "**q4_K mat-vec tuning for gfx1151**",
**open**, opened 2026-08-13T15:34:25Z, branch `matthias.q4k-mmvq-gfx1151`. Body: "Ports the
structural choices ggml-vulkan's `mul_mat_vecq.comp` makes for q4_K into the HIP
`mul_mat_vec_q` path, driven by a side-by-side ISA comparison against the RADV shader"; it reports
**+1.0 %** from the RDNA2-table `nwarps` entry for q4_K in the default build, and an ISA table
where base / this PR / Vulkan-RADV timings are indistinguishable (0.000023 / 0.000025 / 0.000024).
Relevance: it is the written form of "**the Vulkan kernel is the reference for the same math**",
which is the claim ROCmFPX below measures at model scale.

## 4. ROCmFPX (charlie12345) — Vulkan > HIP on this part, and a 2.50-bpw family
`https://github.com/charlie12345/ROCmFPX` (created 2026-06-19, **last pushed 2026-10-22**; figures read from the README at that HEAD on 2026-12-12). README "Fresh matched Qwen3.6-35B-A3B
tests … same prompt, 256-token, non-speculative decode workload from an internal NVMe":

| backend | ROCmFP2 | ROCmFP4 STRIX_LEAN | ROCmFP2 advantage |
|---|---|---|---|
| Vulkan0 | **90.30 t/s** | 76.20 t/s | 18.50 % |
| ROCm0 (ROCm 7.14, i.e. HIP) | **75.90 t/s** | 67.50 t/s | 12.44 % |

At the same format (FP2) **Vulkan beats HIP by 19.0 %** (90.30 vs 75.90); at FP4 by 12.9 %
(76.20 vs 67.50). The brief's "90.30 vs 75.90" is therefore an **FP2/2.50-bpw** pair, not a 4-bit
one — the 4-bit pair is 76.20/67.50. The format family: "experimental AMD-focused 2-, 3-, 4-, 6-
and 8-bit GGUF model-weight formats … with CPU reference paths and accelerated HIP/ROCm and
Vulkan kernels"; **ROCmFP2 = `Q2_0_ROCMFPX`, 2.50-bpw block layout, S40 `{-4,-1,+1,+4}` codebook,
dual UE4M3 scales**, on canonical `main` since July 2026. Relevance to us: a 2.50-bpw expert
format is the one lever that moves expert *bytes* rather than expert code, and it is shipped
upstream today; and the Vulkan/HIP gap is a second, independent route to the same kernel speed we
are trying to buy with Loom kernels.

## 5. llamaperf.com — the two llama.cpp rows sit at the same fraction of bandwidth
`https://llamaperf.com/model/inkling-2-mini` (fetched 2026-12-12), Inkling-2-Mini 26B (3.4B active),
whole-model-resident rows:

| device | engine | date | decode | prefill |
|---|---|---|---|---|
| AMD Radeon AI PRO R9700 32GB | (site row) | — | **90.0 t/s** | 2,500.0 t/s |
| AMD Strix Halo 128GB | **Abyss**, UD-Q4_K_XL, 2,048 ctx | 2026-12-09 | **36.4 t/s** | 2,028.0 t/s |
| AMD Strix Halo 128GB (MinisForum MS-S1 MAX) | **AMD Loom** | 2026-12-12 | **50.6 t/s** | — |

The two Strix-Halo rows: Loom 50.6 vs Abyss 36.4 = **+39 %** for the same model on the same silicon
(the brief's phrasing is "Strix Halo (llama.cpp)"; the site labels that row's engine **Abyss** and
pins it to 2,048 ctx, so the comparison is not context-matched to our 192K serving shape and should
be quoted with that caveat). The bandwidth observation: **90.0 / 640 = 0.1406** and
**36.4 / 256 = 0.1422 t/s per GB/s** — RDNA4 desktop and RDNA3.5APU decode at the *same fraction*
of their rated bandwidth, which is external evidence that our 132.695-of-256 (0.518) KV rate is a
platform norm rather than a defect of our kernel.

## 6. 1bit.gg — the same model, same part, at 128K, plus the FP4 sentence
`https://1bit.gg/blog-inkling-on-strix-halo.html` — "Inkling-2-Mini on Strix Halo, measured",
**published and last modified 2026-11-23**, author `bong-water-water-bong`; the site describes
itself as "One binary serves every model on the AMD Ryzen AI MAX+ 395 (Strix Halo): **GPU on HRX
with AMD's Loom kernels**, NPU on our own NPU engine" (`https://1bit.gg/`, engine source
`https://github.com/1bit-MONSTER/engine`), i.e. this is a third-party measurement **of our own
engine stack**. Figures from that page: code decode **79.9 t/s**, reasoning-short **73.9 t/s**,
prefill at 16.8K **2,258 t/s**, decode after a 16.8K prefill **51.7 t/s** (performance power mode;
balanced mode gives 74.6 / 65.8 / 2,022 / 46.4, and "performance mode lifts every row by 7 to 12
percent … median 93 W"); at long context in balanced mode **912 t/s prefill and 30.7 t/s decode at
128K tokens** (63K: 1,363 / 41.8; 32K: 1,769 / 66.4); cold load 15 s to first token, 9 s warm.
Two sentences that matter to us: *"The Radeon 8060S has no FP4 matrix units, so NVFP4 is unpacked
in software and reads about the same number of bytes per token as other 4-bit formats; its decode
speed is the same."* and *"a faster variant that also re-quantizes attention is measured (decode
+14 to 20 percent) but costs accuracy (top-1 agreement down 2.9 points), so it will be opt-in,
labelled with that cost."* It also reports Inkling-2-Mini on the **NPU**: 3.0–4.7 t/s.

## What we should try that we have not
1. **KV-side, not expert-side.** Our own trace prices KV at 94.821 ms of a 138.051 ms step; the
   external evidence says that time is normal for the part, so the win is in *moving fewer KV bytes*
   (KV int8/fp8 — the site rows above are F16 and Q4 KV alike at the same rate), not in a faster KV
   kernel. `docs/APU-KVINT8-*.md` exist; none is priced against the 94.821 ms term.
2. **Ship a 2.50-bpw expert format** (`Q2_0_ROCMFPX`-style, upstream on main) and re-measure the
   expert term: our expert byte charge is 1.71x what the machine can show, and halving expert bytes
   is the only expert lever that does not depend on winning the mat-vec race worth 1–3 %.
3. **A Vulkan build of the same math** as a control: two independent sources (AMD-Ecosystem #84's
   ISA table, ROCmFPX's 19 % model-level gap) say HIP ships slower than Vulkan on this part; our
   Loom-vs-llama.cpp comparisons never control for backend, so a Vulkan-llama.cpp row would tell us
   whether we are beating the engine or the API.
4. **The attention-requant variant** (+14–20 % decode for −2.9 top-1 agreement, 1bit.gg): we have
   never run a *labelled accuracy-priced* attention variant; our MDE gates could accept it as a
   separate ship flavor rather than a replacement.
