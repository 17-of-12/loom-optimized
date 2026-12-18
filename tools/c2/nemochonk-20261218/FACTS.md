# NemoChonk-Nano-95B-A7B-Preview — shared facts (2026-12-18)

Model: `mistralai/NemoChonk-Nano-95B-A7B-Preview` (HF, public, not gated, lastModified 2026-12-17T22:03Z)
License: mistral-5-ecosystem-open-weight-license.

Files (HF API sizes):
- consolidated-00001-of-00004.safetensors  19,998,636,842 B
- consolidated-00002-of-00004.safetensors  19,978,548,978 B
- consolidated-00003-of-00004.safetensors  19,998,712,196 B
- consolidated-00004-of-00004.safetensors   3,314,684,526 B
- consolidated.safetensors.index.json       5,169,469 B
- tekken.json                              33,528,416 B
- params.json 3,908 B, README.md 15,278 B, LICENSE.md 3,010 B
Total weights ~63.30 GB (58.95 GiB).

Local copies:
- metadata: `/home/user/projects/loom-optimized/tools/c2/nemochonk-20261218/docs/{README.md,params.json,LICENSE.md,consolidated.safetensors.index.json}`
- reference vLLM fork (depth-1 clone): `/home/user/projects/loom-optimized/tools/c2/nemochonk-20261218/ref/Mistral5-NemoChonk-Preview`
- target host: strix-play 192.168.6.143 (gfx1151, 124.5 GiB unified, 915 GB free disk; production loom-serve-apu must not be disturbed).

README headline facts:
- Mistral 5 Nano Preview, NemoChonk family, jointly pretrained with NVIDIA (Nemotron Coalition).
- 95.2B total / 6.7B active, 1M-token context, multimodal (text+image in, text out), tunable reasoning effort low/high/max (default high).
- Precision MXFP4; required hardware "1x H100 or 1x H200 (FP8)".
- Tokenizer n4-v6 (~262k vocab). Recommended sampling temp 1.0, top_p 1.0, min_p 0.005.
- Reference inference: Mistral vLLM fork https://github.com/mistral/Mistral5-NemoChonk-Preview (includes model impl, quantization kernels, sparse-attention kernels, Mistral tokenizer/reasoning/tool parsers). README calls it a reference implementation, not max-brrrr.
- Benchmarks listed in README (AA Intelligence Index etc.).

params.json (exact fields in docs/params.json):
- dim 3072, n_layers 72, head_dim 256, hidden_dim 12288, n_heads 16, n_kv_heads 1, rope_theta 10000, norm_eps 1e-5, vocab 262144, tied_embeddings false, max_position_embeddings 1048576.
- dsa: topk 2048, n_heads 4, head_dim 128, rope_head_dim 0, match_nope true, norm_eps 1e-6, sharing string of off/full across layers, fp8_indexer true, fp8_kv_cache true.
- moe: 512 experts, top-10, routed_scale 3.16, expert_hidden_dim 4096, num_shared_experts 1, expert_latent_dim 768, expert_latent_rms_norm true, shortcut_moe_pos1 true, experts_fake_quant "mxfp4", renorm_strategy NORMALIZED_SIGMOID, use_load_balancing_bias true, router_bias_space score.
- vision_encoder: 30 layers, intermediate 6144, heads 16, hidden 2048, image 1540, patch 14, max_image 1540, mm_projector patch_merge, spatial_merge 2, add_pre_mm_projector_layer_norm true.
- mtp: 1 layer, depth 3, target_activation_layers -1, norm_strategy megatron, is_moe true, shortcut_moe true, dsa topk 2048 n_heads4 head_dim128 fp8_indexer true fp8_kv_cache false.
- hybrid_layer_pattern: `M-M-M*EMEMEM*EMEMEMEM*EMEMEMEM*EMEMEMEM*EMEMEMEM*EMEMEMEM*EMEMEM*EMEM-M-` (length to be checked; M/E semantics to be determined in ref code).
- layer_naming_convention megatron; ffn_type squared_relu; squared_relu_tanh_clamp_scale 16.0; unemb_logits_in_fp32 true.
- gdp: qk_heads 24, v_heads 24, qk_head_dim 128, v_head_dim 64, conv_kernel_size 4, output_gate mamba2, decay softplus, num_householder 3.
- residual: wide_residual num_residuals 3, wide_embedding false, write_init_scale 0.01, retention init 0.999 max_forget 0.1.
- quantization: qscheme_act BLOCK, qformat_weight fp8_e4m3, qdynamic_act true, qscheme_weight BLOCK, use_ue8m0_for_qscales true, block_size_out 1, block_size_in 32, quantize_kv_a false, qformat_act fp8_e4m3, quantize_attn_projections true, quantize_indexer_q_projection true.
- converted: PackMxfp4RoutedExperts true.

Open questions for the lanes:
- Actual tensor storage formats/dtypes in the 4 safetensors (params says qformat_weight fp8_e4m3; README says MXFP4; experts PackMxfp4RoutedExperts + experts_fake_quant mxfp4 — determine per-tensor dtypes, block scales, packed layouts).
- Exact architecture per layer (M/E/star semantics), attention types, DSA indexer/top-k, gdp recurrence/householder, wide residual, shortcut_moe, latent MoE, squared_relu gating, MTP/drafter.
- What Loom 0.3.0 supports on gfx1151: quant formats accelerated (int8 dot `v_dot4_i32_i8`, Q8_0, NVFP4/int4? F16/BF16 WMMA; fp8 absent; MXFP4?), model-card/loader formats, existing kernels for GDN/GDP, DSA/top-k sparse attention, MoE, vision, MTP; what must be authored.
- Practical 8-bit format choice for strix-play (hardware-accelerated, memory fit with 1M ctx / realistic ctx; KV cache format int8 vs f16/fp8; sparse attention / dsa indexer).
- How to drop the model on strix-play (target `/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview/`) and inspect on box.


## RESOLVED CORRECTIONS (2026-12-18, after inventory + reference analysis)
- strix-play is **40 CUs** (Radeon 8060S / Ryzen AI MAX+ 395), not 16 CUs (16 is the CPU core count). Any
  roofline/kernel sizing must use 40 CUs.
- Stored weights (verified from all 4 safetensors headers, 60,861 tensors, 63,283,851,710 B):
  - Routed experts (28 MoE layers + MTP = 14,848 experts): **U8 packed MXFP4** (`w1 [4096,384]`, `w2 [768,2048]`)
    + **U8 E8M0 scale planes** per 32-K-block (`w1 [4096,24]`, `w2 [768,128]`); 44.62 GiB total; nibble order
    even=low / odd=high; dequant `val = code_table[nibble] * 2^(e-127)`.
  - Trunk (GDP/DSA/indexer/dense FFN/shared experts/latent/router/MTP attn): **BF16** values, with F32
    `*.qscale_weight` per-(1x32) UE8M0-valued scales on the fp8-marked layers. **No FP8/F16/FP4 dtype keys**
    (U8 59,392; BF16 1,328; F32 141). `params.json quantization: fp8_e4m3` is a fake-quant/online-requant
    description, not storage. qscale_weight is a grid descriptor, NOT a multiplier to apply to BF16 weights.
  - BF16-native without scales: GDN/gdp projections, latent/router/embedding/norms/vision.
- Layer schedule: `hybrid_layer_pattern` is a 72-sublayer string (M=GDP, *=DSA full attention, -=dense FFN,
  E=MoE FFN attached to preceding mixer). 40 materialised blocks = 32 GDP + 8 DSA (sublayers 5,12,21,30,39,48,57,64,
  all with private "full" indexers); FFNs = 28 MoE + 4 dense (1,3,69,71) + 8 none. Checkpoint has 44 layer indices
  (mixer indices + dense FFN indices) + MTP layer 0.
- Reference implementation is `vllm/models/mistral/mistral_large5/nvidia/` (MistralLarge5, weight-name match;
  tests `ML5_NANO_PATTERN` equals params). The fork's `vllm/models/mistral/amd/` path is ML4-era and must not be
  mined as ML5 reference; `vllm/models/nemotron_shortcut/nvidia/` is the same architecture under NVIDIA naming.
- DSA: NoPE MQA 16 heads x256 / 1 KV head, 4x128 weighted-ReLU indexer (LayerNorm q/k with bias, eps 1e-6),
  top-2048 tokens/query, fp8 indexer cache; reference KV row 528 B = 256 K e4m3 + 256 V e4m3 + 4 fp32 pow2
  scales per-128; indexer K row 132 B.
- GDP: 24 qk heads x128, 24 v heads x64, 3 Householder updates/token (decay only on first, q read only on last),
  conv k=4 depthwise, state fp32 [24,64,128], gated RMSNorm + SiLU output gate, decay softplus fp32.
- MoE: latent shortcut MoE: down 768 -> 512 experts w1[4096,768]/w2[768,4096] non-gated clamped_relu2
  (16*tanh(x/16) -> bf16 cast -> relu -> square) -> RMSNorm(768) -> up 3072; shared expert non-latent with
  same activation; router uses score-space bias (`sigmoid(logits)+bias` for selection, raw sigmoid weights
  renormalized x3.16); shortcut reads wide-residual streams at block start (pre-mixer write).
- Wide residual: 3 streams of 3072 bf16; write x_s <- x_s*(1-0.1*sigmoid(-r_s)) + update*(2*sigmoid(w_s));
  read mix = sum sigmoid(read_s)*x_s then RMSNorm; embeddings initialise all 3 streams identically.
- MTP: 1 shared block depth 3, DSA sparse MQA (top-2048, bf16 KV) + latent MoE 512 experts, single stream.
- Vision: pixtral ViT 30 layers, hidden 2048, 16 heads, patch 14 conv, patch_merge 2x2, adapter; deferred.
- Loom 0.3.0 / gfx1151: NO fp8 instructions (software-emulated); int8 accelerated (Q8_0 int8-act matvec/WMMA,
  i8 WMMA ~43.8 TFLOP/s @85W); MXFP4 experts supported (integer decode, no fp4 matrix units); f16/bf16 WMMA.
  Trunk storage BF16 is usable directly; recommended 8-bit target = **Q8_0 trunk (int8 act/WMMA) + int8 KV
  with per-32 f16 block scales** (kvint8-apu-contract) + MXFP4 experts kept as stored. fp8 hot paths rejected.
  Known Loom gaps: `gen_moe.FMT` lacks `mxfp4s` (`quant/mxfp4s: moe:false`) while 78% bytes are mxfp4s;
  families stop at 256 experts/top-8 vs 512/top-10; `preload_max_weight_bytes` 40GB on strix-halo (tested band
  35B pass / 122B OOM; 63GB untested); no GDP-Householder / wide-residual / token-granular top-2048 indexer
  kernel yet; tokenizer is tekken.json (no tokenizer.json).
- Memory (124.459 GiB GTT): stored weights 58.95 GiB; DSA int8 KV+indexer ~5.27 KiB/token -> ~5.3 GiB at 1M,
  ~0.66 GiB at 128K; GDP state ~25.2 MiB fp32 + conv 3.2 MiB per sequence; ~67 GiB total at 1M, ~62 GiB at 128K.
  Must be serialized with production Inkling APU service (64 GiB pool) on the same device.
