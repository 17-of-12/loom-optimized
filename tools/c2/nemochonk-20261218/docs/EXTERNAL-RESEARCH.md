# NemoChonk / Mistral 5 Nano — external research (2026-12-18)

**[measured]** = bytes read or command run; **[published]** = primary vendor/runtime source with
URL+date; **[extrapolation]** = arithmetic over those two; **[hypothesis]** = unverified. Sources are
`[S1]`…`[S25]` (S11/S18 folded into neighbours), listed at the end and machine-readable in
`records/external-research.json`. No weights downloaded, no serve run, no card/service/git touched;
**llama.cpp was not run here**, so every Strix Halo throughput quoted is somebody else's measurement.

## 1. Architecture and positioning

**Positioning [published S1, S2].** `mistralai/NemoChonk-Nano-95B-A7B-Preview` (released 2026-12-17,
lastModified 2026-12-17T22:03Z, public, ungated, 963 likes, 0 API downloads) is 95.2 B total / 6.7 B
active, 1 M context, text+image in, reasoning effort low/high/max (default high), tokenizer n4-v6
(262,144 vocab, `tekken.json` v15). The "NemoChonks" were pretrained with NVIDIA on the DSX AI
Factory Platform inside the Nemotron Coalition (Mistral+Nemotron pretraining, Mistral post-training);
AA Intelligence Index 35.7 (card) / 35.6 (chart), Flash is the 422B-A24B sibling. Upstream vLLM has
no merged support: PR #75326 is open [S15].

**Layer census — [measured, S6] from the four safetensors headers** (HTTP range reads of the 2.13/2.49/
1.88/0.23 MB headers; 60,861 tensors; total 63,283,851,710 B = the index `total_size`):

| item | count | indices / shape |
|---|---|---|
| Megatron sublayer slots used | 44 of 0..71 | sparse numbering, e.g. `layers.5` then `layers.7` |
| GDP linear-attention mixers (`M`) | 32 | e.g. 0,2,4,7,9,11,… |
| DSA sparse-attention mixers (`*`) | 8 | 5, 12, 21, 30, 39, 48, 57, 64 |
| MoE FFN (`E`) | 28 | includes all 8 DSA layers |
| dense FFN (`-`) | 4 | standalone slots 1, 3, 69, 71 (non-gated, 12288) |

Plus 8 mixers with no FFN at all. That reconciles `params.hybrid_layer_pattern` (72 chars / 40 mixer
blocks: 32 `M`, 8 `*`, 28 `E`, 4 `-`) with the checkpoint: 40 mixer slots + 4 dense-only slots = 44
`layers.N` indices, with `M`=GDP, `*`=full/sparse attention, `-`=dense, `E`=MoE in `layer_pattern.py`
and `E` folded onto the preceding mixer's index — the sibling weights lane states the rule and
verifies the present-set equals `M`∪`*`∪`-`, with the same 32/8/28/4 split [S25]. `dsa.sharing` has
72 entries, `full` at exactly the 8 DSA indices — no Nano layer reuses another's top-k (Mistral Large
4 does; its AMD path documents index-sharing).

**Per component, and how well it is publicly documented:**

| component | measured geometry | public documentation |
|---|---|---|
| GDP (gated DeltaProduct) linear attention | 24 qk heads ×128, 24 v heads ×64, conv k=4 (separate q/k/v `q_conv1d[3072,4]`, `k_conv1d[9216,4]`, `v_conv1d[4608,4]`), `w_beta[72,3072]` = 3×24, `w_decay[24,3072]`, `A_log[24]`, `dt_bias[24]`, mamba2 output gate `wo_gate[1536,3072]`+`o_norm[1536]`, `wo[3072,1536]`, `num_householder: 3`, decay softplus | vLLM fork `gdp.py` docstring: "one delta-rule update per token (GDN) and several Householder updates per token (Gated DeltaProduct)" [S3]. llama.cpp's own issue calls out that its existing `ggml_gated_delta_net_ext` "has 1 Householder step and requires S_k == S_v" — Nano has 3 and 128 vs 64 [S12] |
| DSA sparse MQA | 16 Q heads ×256, **1 KV head**, `wq[4096,3072] wk[256,3072] wv[256,3072] wo[3072,4096]`; indexer `wq_b[512,3072]` (4×128), `wk[128,3072]`, `weights_proj[4,3072]`, `q_input_norm[3072]`, `k_norm[128]`; top-2048 per query; `fp8_indexer`, `fp8_kv_cache` | fork `sparse_mqa.py`/`indexer.py` docstrings: indexer writes request-relative top-k positions into `[tokens, topk]` int32; each token's K and V are one `[K|V]` paged row, 528 B of FP8 + per-128 power-of-two scales with `kv_cache_dtype="fp8_ds_mla"` [S3]. DSA itself (lightning indexer + top-k + sparse MLA) is also public outside Mistral: cuDNN CuTe-DSL DSA module (indexer forward, indexer top-k, sparse attention fwd) [S20] and SGLang's DeepSeek-V3.2 path [S21] |
| MoE, 512 routed + 1 shared, **latent** | `gate[512,3072]` + `router_biases F32[512]`, top-10, `routed_scale 3.16`, `NORMALIZED_SIGMOID`; experts in **768-d latent**: `routed_expert_down_proj[768,3072]`, `routed_expert_norm[768]`, `routed_expert_up_proj[3072,768]`; each expert `w1[4096,768] w2[768,4096]`; shared expert is **not** latent: `shared_experts.w1[4096,3072] w2[3072,4096]` | fork `moe.py`: "Latent shortcut MoE with clamped squared-ReLU"; `shortcut_moe_pos1`, `shortcut_moe_pre_norm[3072]`, `shortcut_moe_reader.read_logit[3]` [S3] |
| wide residual, 3 streams | per sublayer `attention_connection`/`ffn_connection` each with `reader.read_logit[3]`, `writer.write_logit[3]`, `writer.discount.retention_logit[3]`; `num_residuals 3`, retention init 0.999, max_forget 0.1, write_init_scale 0.01, `wide_embedding false`, `unemb_logits_in_fp32` | fork `wide_residual.py`: 3 streams, fused write+read+RMSNorm(+MXFP8 quant) [S3] |
| MTP drafter | `mtp_layers.0` is a full 512-expert MoE layer + `mtp_linear[3072,6144]`, `mtp_norm/_e/_h[3072]`; `depth 3` | card: "multi-token prediction trained from scratch", "3-token MTP speculative decoding" [S1]; llama.cpp PR #35052 folds it into one GGUF [S12] |
| vision (Pixtral) | 30 layers, hidden 2048, 16 heads, FFN 6144 gated, `patch_conv[2048,3,14,14]`, image 1540 px, patch 14, adapter `w_in[3072,2048]`/`w_out[3072,3072]` (patch_merge, spatial_merge 2), bf16 throughout | card: "Pixtral vision encoder (native resolution up to 1540 px)"; llama.cpp `mmproj` GGUF 3.375 GB [S12] |
| quantization metadata | `quantization{qformat_weight fp8_e4m3, block_size_in 32, use_ue8m0_for_qscales, qformat_act fp8_e4m3, qdynamic_act}` | fork `model.py`: "on-the-fly BF16 + `qscale_weight` → MXFP8 + UE8M0 conversion" [S3]. **Trap [published S13]**: the trunk stores *real values in BF16* and `qscale_weight` only describes the FP8 grid (`max|W/scale|` = 448 on powers of two near 2⁻¹²); a converter that multiplies by the scale divides by ~4,000 and the model emits `O le le le le…` while still running at 25 tok/s |

## 2. Quantization: what the bytes are, what the hardware accelerates

**Storage, measured per dtype [S6]** (all four headers parsed):

| dtype | bytes | tensors | what it is |
|---|---|---|---|
| U8 | 49.627 GB | 59,392 | packed MXFP4 experts: `w1 U8[4096,384]` (768→4096 packed 2/byte) + `w1.weight_scale U8[4096,24]`, `w2 U8[768,2048]` + `[768,128]` |
| BF16 | 13.494 GB | 1,328 | everything else — attention, GDP, trunk MoE mats, shared expert, dense FFN, embeddings/head, vision tower, MTP linears |
| F32 | 0.163 GB | 141 | 112 `qscale_weight` block scales + `router_biases` |

Category totals: routed experts 42.00 GiB + 2.62 GiB e8m0 scales = **44.62 GiB for 90.2 G params**
(4.25 bpw exactly; 3.0 MiB weights + 192 KiB scales per expert × 14,336 = 28 trunk-MoE layers × 512;
the MTP layer's own 512 experts sit in the 1.75 GiB MTP bucket); attention mixers 4.10 GiB; vision
3.08; embeddings+lm head 3.00 (805 M params each, untied, bf16); MTP 1.75; shared expert 1.40; dense
FFN 0.60; latent projections 0.25; router 0.08; DSA indexer 0.03; **58.94 GiB total**. MXFP4 is
*only* the routed experts (`converted.PackMxfp4RoutedExperts`); every byte outside them is already
BF16 (+0.163 GB of F32 scales), so a re-quantizer gets exact source values there.

**MXFP4 vs FP8 e4m3.** MXFP4 = E2M1 values, block-32, one E8M0 (power-of-two) scale per block;
the checkpoint declares `fp8_e4m3` + `block_size_in 32` + `use_ue8m0_for_qscales`, i.e. the same block
geometry at 8-bit for the trunk. Native FP4 matrix instructions exist only where the ISA has them
(Blackwell PTX `.kind::mxf4` [S19]); there is **none on AMD RDNA4** — Loom's own compile report for
gfx1201 prints `matrix_fp4_native_kind none` [S8]. Hopper has no FP4 path either: the fork runs the
experts as **W4A8** on Blackwell (FlashInfer CuTe-DSL) and via "Humming kernels" on Hopper [S4], and
llama.cpp's CUDA/HIP backend uses `mul_mat_q_case<GGML_TYPE_MXFP4, GGML_PREC_Q8>` plus dequant kernels,
reserving an MMA fast path for `blackwell_mma_available` [S22].

**AMD / gfx1151 (§2 of the question).**

- vLLM ROCm: MI355X (`gfx950`, CDNA4) has a *separate* PR (#75400) running packed MXFP4 experts,
  validated at TP2 for Nano — no gfx1151 claim [S16]; the Mistral fork adds an ML4-only gfx950
  MonoKernel decode path [S3].
- RDNA4 (`gfx1201`): a community PR in Mistral's own fork (#13) serves Nano at TP=2 on 2× Radeon AI
  PRO R9700, 28.31 GiB/GPU, with a fused MXFP4 Triton MoE that "unpacks E2M1 nibbles and E8M0
  block-32 scales in registers with zero BF16 weight materialization" — W4A16 emulation, no FP4
  hardware: 64.9 tok/s decode without MTP, 64–80 with MTP=3, prefill 1,663–2,151 tok/s [S5]. Its
  guard list maps the ROCm gaps: `RocmPlatform.supported_quantization` lacks the two NemoChonk quant
  methods; `supports_compute_capability` accepts only majors 9/10; indexer quant gated on
  `is_cuda()`; `rocm_*` indexer fallbacks limited to `gfx950`/`gfx942`; MXFP4 emulation materializes
  ~1.5 GiB/layer of BF16 experts (OOM on 32 GB).
- **gfx1151 (RDNA 3.5, Strix Halo): no NemoChonk path exists in any engine I could find.** Every
  AMD statement above is gfx950 or gfx1201. The one Strix Halo measurement is llama.cpp **Vulkan**
  (RADV), not ROCm: native MXFP4 GGUF 55.78 GiB fully on the iGPU, 20.18 tok/s `tg128`, 22.15 with
  MTP-2, `pp512` 336.59 tok/s, 31.2 s load, no slowdown to 8,192 tokens [S13].
- Capability probe [measured, Ubuntu LLVM 21.1.8 `llvm-mc -triple=amdgcn`]: on `gfx1151`
  `v_wmma_f32_16x16x16_f16`, `v_dot4_i32_i8`, `v_dot8_i32_i4`, `v_dot2_f32_f16` **assemble**; the
  fp8/bf8 WMMA and fp8 MFMA mnemonics I tried did **not** assemble on gfx1151, gfx1201 or gfx950 in
  that build — inconclusive about hardware, so gfx1151 fp8 stays **Unknown** (a third-party post
  claims e4m3 on RDNA 3.5 goes through WMMA [S23], unverified here).

**GGUF / int8 ports that exist [published, S12/S13/S14].** `ggml-org` publishes the official-day
conversion: `MXFP4.gguf` 59.897 GB (experts bit-exact MXFP4, other quantizable weights Q8_0),
`IQ2_M.gguf` 37.038 GB (experts requantized with an importance matrix; MTP experts stay MXFP4),
`mmproj…BF16.gguf` 3.375 GB; `llama-server -hf …:MXFP4 --spec-type draft-mtp`. ~25 further
GGUF/MLX/EXL3/NVFP4/radiance repacks appeared within a day. The 8-bit-trunk radiance `.rad`
container is 56.09 GiB against 58.79 GiB native — **2.70 GiB saved for 152 quantized trunk weights,
~20 % faster decode, 25–40 % faster prefill** [S14]. Nobody published an 8-bit *expert* variant; §5
says why.

## 3. Loom ecosystem

- Targets [published S7]: RDNA 3.5 `gfx1151` = HSACO / native execution / kernels yes / correctness
  broad / performance "tuned". RDNA 4 `gfx1201`, CDNA 3/4 likewise; XDNA2 "partial".
- Quant containers Loom carries [measured, `loom-kb/quant/`]: `bf16 f16 f32 q3_k q4_0 q4_k q5_0 q5_k
  q6_k q8_0 iq3_s iq4_nl iq4_xs mxfp4 mxfp4s` — **no fp8 weight container**. `q8_0`: 34 B/32 values
  (8.5 bpw), "int8 activation path, MoE experts", verified rdna3/rdna4. `mxfp4`: 17 B/block, MoE
  experts, verified rdna3/rdna4. `mxfp4s` is the OCP split-plane layout a safetensors producer emits
  (`X.weight U8[rows,K/2]` + `X.weight_scale U8[rows,K/32]`, element `2j` in the low nibble,
  `2^(e-127)` per 32) — exactly Nano's expert layout, whose nibble order the sibling lane confirms as
  even=low (vLLM/Quark order, **not** ggml's `j`/`j+16` split, so a GGUF-style repack must swap) and
  which Loom already reads (`loom-fun/amd-Qwen3.8-27B-Quark-AWQ-MXFP4-loom`) [S8, S25].
- Existing Loom ports that overlap Nano's blocks: hybrid GDN+MoE (`loom-fun/unsloth-Qwen3.5-35B-A3B-
  loom`, Q4_K_M, Strix Halo + R9700, vision + dflash speculative) [S9], MXFP4-expert MoE
  (gpt-oss-20b), vision towers, drafters; 85 packages total. **No Mistral 5 / NemoChonk / GDP /
  householder / DSA / top-k / wide-residual port exists** in `loom-fun` or `loom-kb`.
- What Loom recommends for 8-bit on Strix Halo: **Q8_0** (int8 dot, verified rdna3/4), not fp8; and on
  this repo's APU records int8 KV wins from ~32K (`+3.6 %` at 32K, `+9.2 %` at 127K, up to 2× under
  load) while fp8 KV is smaller [S24]. MXFP4 stays the 4-bit choice.

## 4. What a Loom port would borrow, and from where

| block | public reference to read | Loom side |
|---|---|---|
| DSA indexer + exact top-2048 + sparse MQA over `[K|V]` fp8 rows | vLLM fork `indexer.py`/`sparse_mqa.py`/`sparse_mqa_triton.py` [S3]; cuDNN CuTe-DSL DSA (indexer fwd, indexer top-k, sparse attn fwd, SM90/SM100) [S20]; SGLang DeepSeek-V3.2 [S21]; llama.cpp `src/models/nemochonk.cpp` (403 lines, merged) [S12] | nothing; must be authored (8 layers, so it is 8/40 of the mixers but the whole long-context story) |
| GDP with 3 Householders, S_k=128≠S_v=64 | fork `gdp.py` (1,636 lines); fork PR #15 fuses the Householder decode in Triton [S5] | GDN exists; the multi-Householder, unequal-state variant does not — llama.cpp had to extend its GDN op for the same reason [S12] |
| wide residual, 3 streams, per-layer learned read/write/forget logits | fork `wide_residual.py`, `sp_residual.py`, `all_reduce_wide_residual.py` [S3] | nothing; small (216 scalars) but structural: 3 residual streams change every layer's plumbing |
| latent shortcut MoE (768-d experts, 512 experts, top-10, normalized-sigmoid + bias, shared expert in full width) + clamped squared-ReLU `relu(16·tanh(x/16))²`, no gate | fork `moe.py`, `mxfp4_routed_experts.py`, `mlp.py`; llama.cpp `nemochonk.cpp` | MoE + MXFP4 experts exist for other models; latent bottleneck, shortcut reader and the activation are new |
| MTP drafter (full MoE layer, depth 3) | fork `mtp.py`; llama.cpp #35052; radiance config `num-speculative-tokens: 3` | Loom has drafter/speculative infrastructure [S8/S9] |

## 5. Download, license, memory

- **Weights**: 4 shards, 63.29 GB (58.94 GiB) + `tekken.json` 33.5 MB; `hf download` works (public,
  ungated). Community GGUFs: MXFP4 59.897 GB, IQ2_M 37.038 GB, mmproj 3.375 GB [S12]. Target on
  strix-play: `/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview/`.
- **License** [S10]: mistral-5-ecosystem-open-weight-license — MIT-like, with a separate commercial
  licence required if you operate Model-as-a-Service **or** your 12-month revenue exceeds USD 1 B;
  benchmarking/eval use is exempt. Repacked GGUFs inherit `license: other`.
- **KV cache, measured arithmetic**: per DSA layer per token K+V = 2×1 head×256×1 B = 512 B, indexer
  key = 128 B → 640 B × 8 layers = **5,120 B/token**: 160 MiB at 32K, 640 MiB at 128K, 5 GiB at 1M
  (fp8; bf16 doubles it). Cross-checks: vLLM plans 5.21 GiB at 1M for Nano TP1 [S17], radiance
  20.53 GiB/card = 2,097,168 tokens over 2 ranks = 10.5 KiB/token [S14], the APU blog derives the same
  5 KiB [S13]. The 32 GDP layers hold a fixed state instead (~0.375 MiB/layer/sequence → ~12 MiB per
  sequence, ~36 MiB if each of the 3 Householders keeps its own, [extrapolation]).
- **Fit on 124.5 GiB Strix Halo** [extrapolation from the measured byte counts]:

| configuration | weights | +KV 1M | verdict |
|---|---|---|---|
| native (MXFP4 experts + BF16 trunk) | 58.94 GiB | 5 GiB | fits alone (64 GiB); a 64 GiB production pool + this model do not co-reside |
| 8-bit **trunk**, MXFP4 experts (radiance-style) | ≈53.6 GiB (7.6 for a Q8_0 trunk vs 14.32 BF16) | 5 | +5 GiB headroom vs native; measured repack saved only 2.70 GiB because 44.62 GiB is already 4-bit |
| Q8_0 **experts** too | ≈89 (experts) + 7.6 (trunk) ≈ 97 GiB | 5 | **infeasible** — 90.2 G expert params at 8.5 bpw |
| IQ2_M GGUF (as published) | 34.5 GiB | 5 | fits with wide margin, quality loss unmeasured here |

  Practical reading: "8-bit" here can only mean the trunk. The lever on Strix Halo is not weight
  width — 58.94 GiB already fits 124.5 GiB — but decode bandwidth on the 6.7 B active parameters.

## 6. Not found (flagged Unknown)

1. Any NemoChonk/GDP/DSA path for **gfx1151** in any engine (vLLM, llama.cpp ROCm, radiance, Loom),
   and whether llama.cpp's ROCm backend reproduces the Vulkan Strix Halo throughput quoted above.
2. Any 8-bit **expert** quantization of this model (nobody published one; §5 explains why).
3. SGLang / TensorRT-LLM / Ollama support for NemoChonk: none found as of 2026-12-18 (SGLang has
   DSA for DeepSeek-V3.2/GLM-5, not this arch); Halogen: none [S13].
4. Whether gfx1151 has fp8/bf8 WMMA (llvm-mc probes inconclusive; Loom kb documents fp8 only for
   gfx12), and any measured throughput of an 8-bit Nano build or an int8-dot kernel on this weight
   distribution on Strix Halo.

## Sources

| id | source | date |
|---|---|---|
| S1 | HF card `mistralai/NemoChonk-Nano-95B-A7B-Preview/README.md` (local copy `docs/README.md`) | 2026-12-17 |
| S2 | https://mistral.ai/news/mistral-5/ | 2026-12-17 |
| S3 | vLLM fork `github.com/mistral/Mistral5-NemoChonk-Preview` @ `16916ca` (local `ref/`), files quoted above; its README for the Blackwell W4A8 / Hopper Humming / Triton sparse-MQA split | 2026-12-17 |
| S4 | Fork `README.md` + `vllm/models/mistral/amd/…` (ML4-only gfx950 MonoKernel decode) | 2026-12-17 |
| S5 | Fork PR #13 "Support ROCm (RDNA 4 / gfx1201)…", PR #15 (Householder decode) | 2026-12-17/18 |
| S6 | HF API `?blobs=true` + safetensors headers of the 4 shards (range reads) | 2026-12-18 |
| S7 | https://rocm.github.io/hrx-system/loom/targets/ | 2026-12-18 |
| S8 | `loom-kb` local: `device/rdna4/README.md`, `device/rdna3/strix-halo/README.md`, `quant/{q8_0,mxfp4,mxfp4s}/README.md` | 2026-12-06 |
| S9 | https://loom-fun.github.io/loom-dev/ + `loom-fun/unsloth-Qwen3.5-35B-A3B-loom` README | 2026-12-04 |
| S10 | `LICENSE.md` (local copy `docs/LICENSE.md`) | 2026-12-17 |
| S12 | llama.cpp PRs #35028 (merged), #35052 (merged), #35025 (open); issue #35027; `src/models/nemochonk.cpp` | 2026-12-17/18 |
| S13 | https://www.pondhouse-data.com/blog/mistral-5-nano-nemochonk-local-benchmark (secondary; quotes the qscale trap and Strix Halo Vulkan numbers) | 2026-12-17 |
| S14 | https://huggingface.co/1337Hero/nemochonk-nano-native-radiance (IQ8R recipe, radiance.yaml, sizes, sha256s) | 2026-12-18 |
| S15 | vLLM PR #75326 (open), #75369 (HiSparse), #75372 | 2026-12-17/18 |
| S16 | vLLM PR #75400 "[Model][ROCm] Mistral5 nemochonk gfx950" | 2026-12-18 |
| S17 | vLLM PR #75369 body: KV planning 5.21 GiB → 1.19 GiB at 1M with HiSparse | 2026-12-17 |
| S19/S20 | NVIDIA PTX ISA 9.5 `tcgen05.mma .kind::mxf4` (native Blackwell FP4) + cuDNN CuTe-DSL DSA (indexer fwd, indexer top-k, sparse attn fwd; SM90/SM100) https://docs.nvidia.com/cudnn/operations/sparse_attention/dsa | 2026 |
| S21 | SGLang DSA path for DeepSeek-V3.2/GLM-5 (`sglang` roadmap #15025, server args) | 2025-12→2026-07 |
| S22 | llama.cpp `ggml/src/ggml-cuda/{mmq.cu,convert.cu}`, `ggml-vulkan/ggml-vulkan.cpp` (grep, 2026-12-18) | 2026-12-18 |
| S23 | https://www.reddit.com/r/radeon/comments/1rlobkk/ (third-party claim on RDNA 3.5 fp8 → WMMA; unverified) | 2026-03-05 |
| S24 | repo-local APU records: `docs/APU-KNOBS-20261202.md`, `docs/APU-CAPACITY-CEILING-20261203.md` | 2026-12-02 |
| S25 | sibling lane, same campaign: `records/model-inventory.json` (on-disk parse of the 4 shards, file sha256s) — independent match on the 32/8/28/4 census, dtype histogram, expert byte counts, nibble order | 2026-12-18 |