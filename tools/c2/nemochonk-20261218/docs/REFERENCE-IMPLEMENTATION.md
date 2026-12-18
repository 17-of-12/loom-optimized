# NemoChonk-Nano-95B-A7B-Preview — reference implementation deep-dive

Task `nemochonk-20261218`. Reference repo `ref/Mistral5-NemoChonk-Preview` (Mistral/vllm fork @
`16916ca8d880553d3fa46e40715654c1b6d2f2c3`); all `file:line` below are relative to that root.
Checkpoint facts from `docs/params.json` (sha256 `71eac6d5…`), `docs/consolidated.safetensors.index.json`,
`docs/WEIGHTS.md`. Machine map: `records/ref-code-map.json`.

## 1. Which code IS the reference implementation

The fork holds **two** parallel implementations of this architecture:

| package | registered as | our checkpoint? |
|---|---|---|
| `vllm/models/mistral/mistral_large5/nvidia/` (+`mistral/common/`) | `MistralLarge5ForCausalLM`, `MistralLarge5ForConditionalGeneration`, `MistralLarge5MTP` (`registry.py:180-186,578-581`) | **YES** — weight names `layers.N.attention.*`, `layers.N.ffn.ffn.*`, `mtp_*` are exactly the ML5 loader's names (`mistral_large5/nvidia/model.py:234-301`, `mistral/common/moe_weight_loading.py:151-159`) |
| `vllm/models/nemotron_shortcut/nvidia/` | `Nemotron4ForConditionalGeneration`, `NemotronShortcutMTPModel` (`registry.py:595-598,798-801`; shim `tests/models/nemotron_shortcut/configuration_nemotron4.py:13-17`) | same architecture, NVIDIA naming (`model.layers.*` + `.moe.experts.0.wN.qscale_weight`, `tests/models/nemotron_shortcut/test_mtp.py:19-30`) |

Fork README:14 "Native vLLM serving engine for Mistral 5 Nano (95B-A7B) and Mistral 5 Flash
(422B-A24B)"; README:49 "**this is not max brrrr** … a *reference implementation*". Our
`docs/params.json` loads via the Mistral **params format** converter:
`vllm/transformers_utils/configs/mistral.py:41-42` detects `hybrid_layer_pattern`+`gdp` ⇒
`architectures=["MistralLarge5ForCausalLM"]` (`mistral.py:65-67`; README:214 — the `Error
parsing config … model_type` startup log is the documented harmless fallback to params.json).
Decisive test: `tests/models/mistral/test_mistral_large5.py:51-54` `ML5_NANO_PATTERN` is
byte-identical to our pattern and `:250-271` (dim 3072 = ours) asserts ML5 arch, 40 layers, 8
`F` layers. **This doc treats ML5 as authoritative**, citing nemotron_shortcut where its math is
more explicit. Flash (422B) has a different pattern (`test_mistral_large5.py:50-54`).

## 2. Exact layer schedule

Semantics — `vllm/models/mistral/common/layer_pattern.py:9-17`: `M` = gated **delta-product**
linear mixer (GDN), `*` = full attention, `E` = MoE FFN, `.`/`-` = dense FFN; pairing rule
(`:19-42`, `_expand_ml5_layer_pattern:125-163`): every `E`/`-` attaches to the **preceding
mixer block**. `docs/params.json` `hybrid_layer_pattern` (72 chars, 32 `M` / 8 `*` / 28 `E` / 4
`-`) ⇒ 40 blocks, expanded pattern `"M-M-M*-E-M-E-M*-…-E-M-E-M--"` (`mistral.py:536-541`,
length-checked vs `n_layers:72`; `layer_types[3]="sparse_mla"`; `ffn_layer_types`
`["moe","dense","moe","moe","dense",…]` `mistral.py:577-587`).

Schedule (params → index, verified `records/model-inventory.json`, `docs/WEIGHTS.md` §3):
- 44 layer indices = 32 `M` + 8 `*` + 4 `-`; the 28 `E` MoE blocks fold into the preceding
  mixer's index → 20 GDN+MoE, 8 DSA+MoE.
- `-` dense-FFN sublayers [1,3,69,71] → `layers.{1,3,69,71}.ffn.ffn.{w1,w2}[.qscale_weight]`,
  `hidden_dim 12288`, squared-relu clamp 16 (`mistral.py:614-621`; `squared_relu`+
  `squared_relu_tanh_clamp_scale:16.0` params).
- `*` DSA sublayers **[5,12,21,30,39,48,57,64]** → block indices [3,7,12,17,22,27,32,36]
  (identical to the `dsa.sharing`="full" positions).
- MTP adds composite index `mtp_layers.0` (§8).
- `n_block_attention_repeat_interval` is a general-Mistral alias (`mistral.py:223`) with no
  value in our params — schedule comes solely from the pattern string.
- `index_topk_pattern`: full→F, shared→S, off→D (`common/config_normalization.py:40-41`,
  `mistral.py:~630`); our `dsa.sharing` = `full` at exactly the 8 `*` positions, `off` at all
  others ⇒ all-F: **every attention layer computes its own indexer; no index sharing** (MTP:
  `mtp.dsa.sharing=null`, pattern `["F"]` `mistral.py:905-926`).

## 3. Attention / DSA (the 8 `*` layers)

`mistral_large5/nvidia/sparse_mqa.py:1-54` + `nvidia/model.py:917-971` + `common/attention.py`
(`MistralAttention`/`MistralMultiLatentAttention`) + `common/multi_token_attention.py`.

- **MQA 16×256, 1 KV head** (params `n_heads:16`, `head_dim:256`, `n_kv_heads:1`; test:269-271).
  **NoPE** — `nope:"nope"` (`mistral.py:525` requires it), `dsa.rope_head_dim:0` +
  `match_nope:true` (aliases `mistral.py:654-665`); "position information only enters the model
  through the GDP mixers" (`nemotron_shortcut/nvidia/model.py:116`); `rope_theta:10000` unused
  by text, `lerope:false`, `yarn:null`, `llama_4_scaling:null`, `kv_sharing:null`.
- **No MLA** for Nano (`q_lora_rank/qk_nope_head_dim/v_head_dim` all null ⇒ plain MQA, not
  `MistralMultiLatentAttention`, `common/attention.py:54-81`); `ragged_attention:null`
  (`common/ragged.py`, `ragged_attention.py` unused).
- **Sparse**: `use_sparse` forced for `sparse_mla`; nemotron twin asserts `topk∈{512,2048}`,
  `index_n_heads*index_head_dim == qkv projection size`, pattern all `F`
  (`nemotron_shortcut/nvidia/model.py:148-160`); sparse layers read the shared top-k buffer,
  normalize with their own softmax, skip KV-page gather (`model.py:107-113`); DCP must be 1 for
  FP8 DSA + head_dim 256 (`config_validation.py:523-527`, `model.py:788-790`).
- **Indexer** (params `dsa.n_heads:4`, `dsa.head_dim:128`, `dsa.norm_eps:1e-6`,
  `ssmax_scaling:false`; `nvidia/indexer.py` class ~:185; `common/indexer.py:215-333`):
  `wq_b [512,3072]` (4×128; fp8 quant fused into the projection — triton
  `_ml5_indexer_q_quant_scale` `indexer.py:169`, scale=amax/fp8_max `indexer.py:93-100`,
  `quantize_indexer_q_projection:true`); `wk [128,3072]` + `weights_proj [4,3072]` merged
  (`common/indexer.py:233-239`, `indexer.py:616`); **k_norm LayerNorm w/ bias, eps 1e-6**
  ("Mistral Large 5-flavoured DSA indexer with LayerNorm scaling" `indexer.py:1-3`); the
  `q_input_norm.*` params exist in the checkpoint but are **never loaded for ML5, zero-filled**
  (`nvidia/mtp.py:116-126`). `dsa.fp8_indexer:true` ⇒ `index_kv_dtype:"fp8"`
  (`config_normalization.py:62-64`), cache built by `KimiK3IndexerBackend` (`indexer.py:30-33`,
  `kimi_k3_indexer.py`), amax floors 0 (`indexer.py:619-623`, `model.py:964-970`).
- **Top-k 2048**: indexer writes one `[num_tokens,2048] int32` row (`-1`=pad) into a
  model-level buffer allocated once (`model.py:712-719`) and consumed by attention layers.
- **KV cache** (`dsa.fp8_kv_cache:false`): bf16 = `[num_tokens,2,256]` contiguous rows
  (`common/multi_token_attention.py:77-91`) + paged MTP spec `get_extra_mtp_key_spec`
  (`:107-124`, wired `model.py:794-799`). The fp8 DS-MLA layout (used when fp8;
  `attn.quantize_kv_a:false` opts out here): `[num_blocks,64,1]`, **528 B/head row** = 256 B K
  + 256 B V (e4m3) + 4×fp32 pow2 scales (one per 128 values), scale/round
  `sparse_mqa_triton.py:56-62` (scale 0 ⇒ row zeros), page spec via
  `nvfp4_packed_head_row_bytes`/`nvfp4_kv_cache_full_dim` (`sparse_mqa_triton.py:64-71`;
  nemotron `sdsa/backend.py:79-87` `SDSA_CORE_HEAD_SIZE=256`, `page_bytes=2*PAGE*…`).
  README:214 documents fp8 (`--kv-cache-dtype fp8_ds_mla block_size 64`) vs bfloat16.
- **Kernels**: Triton sparse-MQA on SM90 **and** SM100 (`sparse_mqa_triton.py:5-16`; prefill
  dequantizes fp8 into bf16 ragged workspace `:74-117`; fp8 prefill only at head-tile 256 for
  bf16-compatible rows `:98+`, `model.py:1084-1093`); SM100 builds use FlashMLA kernels
  (`sparse_mqa.py:145-152`); FP8 attention requires FP8 KV (`model.py:1087-1093`;
  `check_sdsa_attn_fp8_supported` nemotron `model.py:633-643`).
- **Softmax/gating**: `softmax_tanh_gating:null` ⇒ `LogitsProcessor`/soft-cap **None**
  (`model.py:1070-1081`, `common/attention.py:683-690`) — plain softmax over the selected 2048
  keys + current token. Per-head output norms `norm_head/norm_tail` (RMSNorm over the two
  128-halves of each 256-d head, `common/attention.py`); `o_proj wo [3072,4096]` with **fp32
  gate** (`MISTRAL5_FP32_LINEARS {"gate": fp32}` `model.py:67`, `model.py:528-531`).
- **GQA** = MQA (`n_kv_heads:1`); cross-attention exists only in the FP8 **vision** tower
  (`common/attention.py:184-441`), not in text.

## 4. gdp recurrence (the 32 `M` layers)

`mistral_large5/nvidia/gdp.py` (`MistralGDPAttention:684`, extends vendored
`GatedDeltaNetAttention`; shim `nvidia/mamba1_config_shim.py:121-136`), params
`gdp={n_qk_heads:24, n_v_heads:24, qk_head_dim:128, v_head_dim:64, conv_kernel_size:4,
output_gate:"mamba2", decay:{activation:"softplus", lower_bound:null}, num_householder:3}`.

- **State/checkpoint math** (`gdp.py:160-173`): `conv_dim = key_dim +
  num_householder*(key_dim+value_dim)` = `3072+3*(3072+1536)=16896` — exactly the checkpoint:
  `wq [3072,3072]`, `wk [9216,3072]` (3×24×128 — one key **per Householder step**), `wv
  [4608,3072]` (3×24×64), `q/k/v_conv1d` k=4 causal depthwise (groups=channels), `wo
  [3072,1536]`, `wo_gate [1536,3072]`, `w_beta [72,3072]` (3×24), `w_decay [24,3072]`,
  `A_log`/`dt_bias [24]` fp32.
- **Recurrence** (`nemotron_shortcut/nvidia/gdp_recur.py:10-14`): `alpha_t = exp(-exp(A_log)·softplus(a_t+dt_bias))` (softplus threshold 20), `L_tj = I - k_tj k_tj^T` (j=1..3), `M_t = (Π L_tj) diag(α_t)`, `N_t = Σ_j (Π_{i<j} L_ti) diag(α_t) v_tj` — delta rule with **3 Householder reflectors/token** (gated delta *product*); `[K,K]`/`[K,D]` state tiles (256-token tile, 4 blocks/head, `gdp_recur.py:49-51 HEAD_K/HEAD_V/NHH`). ML5 executes each token's updates as **consecutive gated-delta-rule steps** by expanding q into `num_householder` copies (`gdp.py:129-152`); prefill = vendored **chunked** GDR (`gdp.py:172`, `csrc/mamba/...`; chunking contract also in `csrc/flashkda_registration.cpp`).
- **Output gate `mamba2`**: `RMSNormGated(group=head_v_dim 64, activation="silu", norm_before_gate=False)` over 24×64=1536 v-outputs, weight `wo_gate` (`gdp.py:792-800`). `num_gqa = n_v_heads//n_k_heads = 1`; single cached state `[[K|V],num_v_heads,128]`, mamba page aligned `MAMBA_PAGE_SIZE_BYTES//4//num_v_heads` (`gdp.py:731-754`).
- **Backends** (`gdp.py:100-119,700-765`): cuDNN "Frost" SM100/103/107-only (`gdp.py:247`),
  FlashInfer `cake_gated_delta_product_mtp` (SM90 or SM100 family, `:756-757`;
  `VLLM_MISTRAL_GDN_VERIFY_GLUE` `:765`), NVRTC `gdn_prefill_sm{90,100}` (`:96`), FLA fallback.
  No AMD path exists in the fork — the portable contract for Loom is the §4 math + shapes.

## 5. MoE (512 experts, top-10 + 1 shared, latent 768)

`mistral_large5/nvidia/moe.py` (`MistralLatentMoE` ~:52) + `nvidia/mlp.py` +
`common/gate.py` + `common/moe.py` + `common/moe_weight_loading.py`; params
`moe={num_experts:512, num_experts_per_tok:10, num_shared_experts:1, expert_hidden_dim:4096,
expert_latent_dim:768, expert_latent_rms_norm:true, routed_scale:3.16,
renorm_strategy:"NORMALIZED_SIGMOID", use_load_balancing_bias:true, router_bias_space:"score",
experts_fake_quant:"mxfp4", shortcut_moe_pos1:true, first_k_dense_replace:0, num_expert_groups:1}`.

- **Router**: `gate [512,3072]` forced **fp32** (docstring `common/gate.py:1-15`) +
  `router_biases [512]` fp32 (`common/gate.py:160-176`). Sigmoid scores + bias (space=score) →
  top-10 → **NORMALIZED_SIGMOID** renorm (`common/gate.py:77-130`); `num_expert_groups:1` ⇒
  group router == standard (`common/gate.py:177-191`).
- **Routed scale 3.16** applied to routed output (single-expert literal
  `default_to_moe routed_scale=3.16` `model.py:561-564`; README:54 "512 routed experts (10
  active + 1 shared)").
- **Latent** (params `expert_latent_dim:768` + `expert_latent_rms_norm:true` →
  `moe_use_norm_before_up_proj`, `mistral.py:~607`; `common/moe.py:936-981`): shared-across-
  experts `routed_expert_down_proj 3072→768` → `routed_expert_norm` RMSNorm(768) →
  `routed_expert_up_proj 768→3072`; stored BF16 without scales (`fp8_scales.py:26-27`).
- **Per-expert** ×512: `w1 [4096×768]`, `w2 [768×4096]`; activation clamped relu2 —
  `relu(16·tanh(x/16))²` (`nvidia/mlp.py:81-96` `ClampedReLU2FeedForward`; MoE via
  `MoEActivation.CLAMPED_RELU2_NO_MUL` `moe.py:212-226`).
- **Shared expert**: intermediate `moe_intermediate_size×num_shared_experts = 4096`
  (`moe.py:~355`); own `shared_experts.w1/w2[.qscale_weight]`; reads the post-mixer normed value.
- **`shortcut_moe_pos1`** semantics (`nemotron_shortcut/nvidia/model.py:401-482`): the
  **routed/latent branch reads the block input** (pre-mixer, "pos-1"), shared expert reads
  post-mixer; ML5 implements via `mlp.shortcut_wide_residual` reader +
  `forward(hidden,residual,expert_input=shortcut_in)` (`model.py:344-352,486-523`); MTP raises
  on `shortcut_moe_*` tensors without `mtp.shortcut_moe:true` (`nvidia/mtp.py:64-68`).
- **Packed MXFP4** (`nvidia/mxfp4_routed_experts.py:1-35`): "transport format — `wN.weight`
  packs two 4-bit e2m1 values per u8 (even=low nibble, `mxfp4_utils.py`), `wN.weight_scale`
  one e8m0 per 32-element K-block"; loaded into CuTe-DSL MMA layout (`_empty_mma_scales:57-80`,
  block 32 `:65`), runtime `flashinfer_cute_dsl_mxfp4` (B200/B300 tuned configs `:35`,
  `use_sub_byte_indexing=False :226`), single-expert variants `MistralSingleExpertMoe`
  (`moe.py:~640`, registered `pack_mxfp4_routed_experts` `common/moe.py:~3054`), our params
  route through `MistralBf16Mxfp4Mxfp8RoutedExpertsConfig:114`. Kernels: CuTe-DSL W4A8
  Blackwell, **Humming** W4A8 SM90 (`moe.py:263-268`), Marlin/`moe_wna16` fallback. **Experts
  are never re-quantized at serve** (packed format IS the storage; dequant inside kernel = W4A8).
- **`experts_fake_quant:"mxfp4"`** meaning: experts quantized offline during training/export;
  trunk quantization is separate (`mistral.py:319-353`, exclusions `fp8_scales.py:25-27`).

## 6. Wide residual / discount / wide_embedding / retention; norms; logits

`nvidia/wide_residual.py:1-3` ("fused write + read + RMSNorm (+ MXFP8 quant)") +
`nvidia/model.py:225-311` + alias `mistral.py:714` (`residual.wide_residual→wide_residual_config`):

- Params `residual={residual_discount:null, wide_residual:{num_residuals:3,
  wide_embedding:false, write_init_scale:0.01, retention:{init:0.999, max_forget:0.1}}}`.
- **Read**: `read_i = RMSNorm(x_i)` × `sigmoid(read_logit)` — reader loads one stream (per-stream
  norm weights `[3]`) (`model.py:225-246`). **Write** (fused custom op): `Y_k = gamma_k·X_k +
  2·sigmoid(w_k)·U` (`model.py:247-256`; gammas `:258-270`); **discount/retention**
  `retention = 1 − max_forget·sigmoid(−r)` — `max_forget 0.1`, `retention_logit` init ~0.999
  (`model.py:270`, `write_init_scale 0.01`).
- Checkpoint scalars `[3]` per sublayer: `layers.<k>.{attention,ffn,shortcut_moe}_connection.
  {reader.write_logit, writer.write_logit, writer.discount.retention_logit}` + final
  `wide_residual_readout.read_logit` (71 tensors — `docs/WEIGHTS.md` §5). `wide_embedding:false`
  ⇒ embedding uses the plain path (no wide readout embedding); MTP layers set
  `uses_wide_residual=False` (`mtp.py:152-157`).
- **Norms**: RMSNorm eps `1e-5` everywhere (`norm_eps→rms_norm_eps` `mistral.py:228`);
  fp8-serving keeps **bf16 norms** (`common/norm.py:211`); plus per-head `norm_head/norm_tail`
  (§3), GDP `o_norm` (§4), latent norm (§5).
- **Logits**: `unemb_logits_in_fp32:true` ⇒ `ParallelLMHead dtype=float32`
  (`model.py:1070-1081`; `logits_dtype→logits_fp32` alias `mistral.py:747`);
  `tied_embeddings:false` — two `[262144,3072]` BF16 tensors (params, `docs/WEIGHTS.md` §2).

## 7. Vision

- Params `vision_encoder`: hidden 2048, 30 layers, 16 heads, intermediate 6144, patch 14,
  image/max 1540, `spatial_merge_size:2`, `mm_projector_id:"patch_merge"`,
  `add_pre_mm_projector_layer_norm:true`, `projector_gelu_tanh_approximate:true`,
  `adapter_bias:false`, image/break/end ids 10/12/13; mistral-common schema
  `transformers_utils/configs/.../mistral_common vision.py:14-56` (`PixtralVisionConfig`),
  remapped `mistral.py:172-177`.
- Checkpoint: `vision_encoder.{ln_pre,patch_conv,transformer.layers.0-29.*}`,
  `patch_merger.merging_layer.weight`, `pre_mm_projector_norm.weight`,
  `vision_language_adapter.{text,global}_scaler` (`docs/WEIGHTS.md` §5). Served via
  `MistralLarge5ForConditionalGeneration` (`registry.py:578-581`, `mistral_large5/__init__.py →
  pixtral.py`). NVIDIA twin tower (`nemotron_shortcut/nvidia/vision.py:1-60`, EVO2 NoPE RoPE
  589824, `model.vision_tower.*`, adds `video_patch_conv` `:92-113`) = same arch, `model.`-prefixed
  naming; **this checkpoint is image-only** (no video tensors). Images merge into text embeds at
  `[IMG]` positions (multimodal merge `common/model/__init__.py`, shared with MTP `common/mtp.py`).

## 8. MTP head

`nvidia/mtp.py` + `common/mtp.py` + `mistral.py:850-940` (`get_mistral_large_5_mtp_config`):

- Params `mtp={n_layers:1, depth:3, target_activation_layers:"-1", norm_strategy:"megatron",
  is_moe:true, shortcut_moe:true, nope:"nope", dsa:{topk:2048,n_heads:4,head_dim:128,
  fp8_indexer:true,fp8_kv_cache:false}, ragged_attention:null, dspark:null}`.
  `depth:3` + forced `n_predict:1` ⇒ **single shared sequential module repeated 3×**, not
  MultiModuleMTPSpeculator (`mistral.py:888-891`); `norm_strategy∈{eagle,megatron}`
  (`mistral.py:857-861`); `mtp.dsa.sharing` must be null (`mistral.py:905-907`); inherited DSA
  fields deleted and re-set from `mtp.dsa` (`mistral.py:870-933`).
- Topology `MistralLarge5MTPDecoderLayer` (`mtp.py:119-168`): EAGLE-style —
  `mtp_linear [3072,6144]` RowParallel projects `cat(inputs_embeds, hidden_states)` → 3072
  (`mtp.py:86-103`; `mtp_norm`=target final norm, `mtp_norm_e`=embedding norm, `mtp_norm_h`
  mapping `mtp.py:67-72`), then **one plain-single-residual DSA+MoE block** (`shortcut_moe_attn`
  family, `common/mtp.py:124`, `common/packed_layout.py:34`): `MistralSparseMQAAttention
  (has_indexer=True)` sharing the target's `topk_indices_buffer` + `MistralLatentMoE
  (has_shortcut=True, uses_wide_residual=False)` + its own 512 experts (`mtp_layers.0.*`).
- **Draft KV**: reuses the **target's** paged KV spec + `extra_mtp_key_spec`
  (`nvidia/mtp.py:246-268`, builder `nvidia/model.py:1128-1144`); with `mtp.dsa.fp8_kv_cache:false`
  draft K rows are bf16 (`common/mtp_sdsa_cache.py:70-79`; fp8-only spec would raise `:130-140`;
  index strategies v1/v2/v3 + CUTLASS builder `mtp_sdsa_cache.py:51-101`).
- Serving: `--speculative-config {"method":"mtp","num_speculative_tokens":3}` (README:215,229);
  draft logits via shared fp32 `lm_head`; VL variant `MistralLarge5MTPForConditionalGeneration`
  (`registry.py:184-186`).

## 9. Quantization + CUDA/Hopper/Blackwell specialization vs portable

- **Params→method**: `quantization={qformat_weight:"fp8_e4m3", qscheme_weight:"BLOCK",
  block_size_out:1, block_size_in:32, use_ue8m0_for_qscales:true, qdynamic_act:true,
  qformat_act:"fp8_e4m3", quantize_attn_projections:true, quantize_indexer_q_projection:true,
  quantize_kv_a:false}` + `converted.PackMxfp4RoutedExperts:true` ⇒
  `mistral_modelopt_mxfp8_mxfp4_mxfp8_routed_experts` (`mistral.py:41-58,319-341` incl. OCP
  `format:"mxfp8"`; `quantization/__init__.py:41-42`; class `mxfp4_routed_experts.py:114`;
  README:211).
- **Storage vs compute** (full dtype census `docs/WEIGHTS.md` §2-4): U8 59,392 tensors 49.6 GB =
  packed-MXFP4 experts + scales (4.25 bits/param, empirically validated on
  `mtp_layers.0.experts.103.w1`); BF16 1,328 tensors = everything else; F32 141 = `qscale_weight`
  sidecars + `router_biases`/`dt_bias`/`A_log`. Scale-bearing BF16 tensors (DSA/MTP attn
  `wq/wk/wv/wo`, `indexer.wq_b`, dense ffn, shared experts, `mtp_linear` — all 589,824 sampled
  sidecar values exact powers of two) are **requantized to MXFP8 at load**
  (`prepare_ml5_weights` `model.py:133-207`; `fp8_weight_format` u8 forced `:1014-1019`) then
  served FP8-weight/dynamic-FP8-act. **No-scale by design** (`fp8_scales.py:25-27`): GDN
  `wo_gate/w_beta/w_decay`, latent `routed_expert_{down,up}_proj`; MTP never quantizes
  `norm_e/norm_h` (`mtp.py:97-101`).
- **Arch-specific vs portable**: ModelOpt FP8 GEMM SM90+ (`model.py:755-764`); W4A8 CuTe-DSL
  (B200/B300 tuned `mxfp4_routed_experts.py:35`) / Humming (SM90 `moe.py:263-268`); DSA Triton
  SM90+SM100 + FlashMLA SM100 + trtllm-gen FP4 cores (`sparse_mqa.py:9-17`); GDP Frost
  SM100/103/107 + FlashInfer cake SM90/SM100 + NVRTC `gdn_prefill_sm{90,100}`; SM100-only
  fusions `csrc/attention/fusions/fc1_relu2q_sm100.py`, `all_reduce_wide_residual.py`,
  `sp_residual.py`, fused `spc` (`model.py:752,766-772`); `csrc/moe/lut_b_moe_sm107.cu`.
  **Nothing targets AMD** — Loom port contracts = the math (§3-§6) + formats (§9); fork naming
  variants `attention.fp8: bf16|fp8_block128|fp8_ue8m0_block32|mxfp8_block32|nvfp4_block16` +
  `indexer_fp8` (`nemotron_shortcut/config.py:15`, `configuration_nemotron4.py:13-19`).

## 10. Tokenizer + served chat format

- **tekken.json v15**, "n4-v6" (README:92 `mistral-common>=2.0.0rc1 (tekken.json v15)`;
  model README:85; file sha256 `27aeaa4a…`): BPE GPT-4-style regex, **262,144 ids** = 261,144 +
  1,000 specials; specials `<unk>`0 `<s>`1 `</s>`2 `[INST]`3 `[/INST]`4 `[IMG]`10 `<pad>`11
  `[IMG_BREAK]`12 `[IMG_END]`13 (`docs/WEIGHTS.md` §5).
- **Reasoning**: `--reasoning-parser mistral` → `MistralParserReasoningAdapter`
  (`vllm/reasoning/mistral_reasoning_parser.py:3-6` → `parser/engine/adapters.py:140`,
  `parser_engine.py:185-227`), `[THINK]…[/THINK]` → `message.reasoning` (README:216);
  `reasoning_effort∈{low,high,max}` — README:229 "defaults to `low` when omitted" vs model
  README:87 "default: High" (**conflict, §11**); recommended `temperature=1.0 top_p=1.0
  min_p=0.005` (model README:233). **Tools**: `--tool-call-parser mistral
  --enable-auto-tool-choice` (`vllm/tool_parsers/mistral_tool_parser.py`, README:216).
- Launch: `vllm serve --config-format mistral <repo> --reasoning-parser mistral
  --tool-call-parser mistral` (+ MTP spec-config, §8; `--load-format mistral|runai_streamer`
  README:210).

## 11. Not answered here (open / decided elsewhere)

1. **Loom format portability** — native gfx1151 MXFP4 experts & 528-B fp8 DSA rows vs dequant:
   fork has no AMD path; decide via hrx-loom SDK docs / loom-roofline, not this repo.
2. **`reasoning_effort` default conflict** — fork README:229 (`low`) vs model README:87 (High);
   code validates the three values only. Filed as investigation (see report).
3. **`head_dim_att`/`rope_style` not in Nano params** — conversion-only aliases
   (`config_normalization.py:95-137`); a port must not expect them in params.json.
4. **`moe_intermediate_size` field absent** — params use `expert_hidden_dim:4096`; shared-expert
   formula (`moe.py:~355`) resolves to the same 4096 (verified via checkpoint shapes).
5. **95.2 B param convention** vs stored 100.2 B (incl. MTP ~3.3 B + vision ~1.6 B) — left
   `not_attempted` in `docs/WEIGHTS.md` §4; code states no counting rule.
6. **Vision video path** — nemotron `vision.py:92-113` supports video; Nano params/checkpoint are image-only ⇒ treated as image-only. SM107/SM12x SKUs (`lut_b_moe_sm107.cu`, `gdp.py:247`) are NVIDIA SKUs irrelevant to the Loom target; no action.
