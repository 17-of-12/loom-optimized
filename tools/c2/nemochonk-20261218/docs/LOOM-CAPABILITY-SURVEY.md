# Loom capability survey — NemoChonk-Nano-95B-A7B-Preview on strix-play (gfx1151)

Campaign `nemochonk-20261218`, 2026-12-18. Machine-readable companion: `records/loom-capability.json`.
Every number below comes from a file in this campaign, from the installed Loom 0.3.0 SDK, from the
`loom-kb` knowledge base, or from arithmetic on those files; each row names its source. Nothing here is
a measured Loom run of this model — Loom has never loaded these weights (see §5).

**Verdict.** The weight *formats* are covered; the *architecture* is only partly covered, and the
cheapest blocker is not quantization — it is that Loom's MoE generator does not accept the expert format
this checkpoint ships (`mxfp4s`) and does not express this checkpoint's routing shape (512 experts, top-10).
The single biggest unmeasured risk is the Strix Halo **`preload_max_weight_bytes = 40,000,000,000`** rule
(63.28 GB shipped > 40 GB), which decides how the weights get into the device at all.

## 0. What the model is (measured census, not the task's summary)

`docs/WEIGHTS.md` §2 and `records/model-inventory.json` (this campaign) are authoritative for the files;
`work/loom-survey/headers.json` (60,861 parsed tensor headers, this session) is the raw input for the
per-tensor-class lines, and `work/loom-survey/composition.txt` + `size_table.txt` are its renderings.

| fact | value | source |
|---|---|---|
| weight files | 4 safetensors, 63,290,582,542 B on disk; index `total_size` 63,283,851,710 B (58.94 GiB) | `docs/WEIGHTS.md` §1–2, `docs/consolidated.safetensors.index.json` |
| tensor count | 60,861 (19,285 / 22,578 / 16,962 / 2,036 per shard) | `docs/WEIGHTS.md` §2 == `work/loom-survey/headers.json` |
| U8 (packed experts + their scales) | 59,392 tensors, 49,627,004,928 B = 29,696 nibble planes (46,707,769,344 B) + 29,696 E8M0 scale planes (2,919,235,584 B) | `work/loom-survey/size_table.txt` |
| BF16 (everything else) | 1,328 tensors, 13,493,602,750 B | same |
| F32 (`qscale_weight` sidecars, `router_biases`, norms) | 141 tensors, 163,244,032 B | same |
| materialised layers | 44 trunk layers + 1 `mtp_layers.0`; `params.json` says `n_layers: 72` | `work/loom-survey/composition.txt` |
| layer composition | 28 layers = attention + 512-expert MoE FFN; 12 = attention only; 4 = dense FFN only. The 8 DSA layers are layers 5, 12, 21, 30, 39, 48, 57, 64 = exactly the 8 `full` entries of `dsa.sharing` (1-indexed 6…65) minus 1 | same |
| pattern cross-check | `hybrid_layer_pattern` is 72 chars, one per layer index 0–71: `M` 32, `E` 28, `*` 8, `-` 4. All 28 `E` indices carry **zero tensors** in the export | same |
| expert shapes | every one of the 29,696 expert matrices is `X.weight` U8 `[rows, K/2]` + `X.weight_scale` U8 `[rows, K/32]`; per layer 512 experts × {`w1` [4096,768], `w2` [768,4096]} → 3,342,336 B/expert, 28 trunk layers + 1 MTP = 93.39 B params at 4.25 bpw | `headers.json`; `docs/params.json` `moe.expert_hidden_dim 4096`, `expert_latent_dim 768` |
| attention config | `dim 3072`, `n_heads 16`, `head_dim 256` (→ `wq` [4096,3072]), `n_kv_heads 1` (→ `wk`/`wv` [256,3072], `wo` [3072,4096]); 32 GDN-shaped attention sets (`wq` [3072,3072], `wk` [9216,3072], `wv` [4608,3072], `w_beta` [72,3072], q/k/v `*_conv1d` k=4, `o_norm` [1536], `wo_gate` [1536,3072]) | `headers.json`, `docs/params.json` |
| config scalars | `vocab_size 262144`, `max_position_embeddings 1048576`, `ffn_type squared_relu` + `squared_relu_tanh_clamp_scale 16.0`, `moe.num_experts 512` / `num_experts_per_tok 10` / `num_shared_experts 1` / `routed_scale 3.16`, `dsa.topk 2048` / `dsa.n_heads 4` / `dsa.head_dim 128` / `fp8_indexer true` / `fp8_kv_cache false`, `gdp.n_qk_heads 24` / `n_v_heads 24` / `qk_head_dim 128` / `v_head_dim 64` / `conv_kernel_size 4` / `output_gate mamba2` / `num_householder 3`, `mtp.n_layers 1` / `depth 3`, `residual.wide_residual.num_residuals 3`, `vision_encoder` 30 × 2048 / 16 heads / `intermediate 6144` | `docs/params.json` |
| how the rest was quantised | `quantization.qformat_weight fp8_e4m3`, `qscheme_weight BLOCK`, `block_size_in 32`, **`use_ue8m0_for_qscales true`**, `quantize_attn_projections true`; `converted.PackMxfp4RoutedExperts true` | `docs/params.json` |

The last two rows are the survey's most useful finding: the checkpoint stores its non-expert linears as
**fp8-e4m3 values with E8M0 block-of-32 scales, dequantised into BF16** (the BF16 value + an F32
`qscale_weight` sidecar), and its routed experts as **OCP MXFP4 in split planes**. It is not a 95 GB
8-bit checkpoint — it is a 58.94 GiB checkpoint, 78.4 % of it 4-bit expert planes.

## 1. Q1 — weight/KV quantisation formats Loom supports end-to-end, and what gfx1151 accelerates

### 1a. The supported format set (KB `quant/`, verbatim)

`/home/austinsr/.pi/agent/skills/loom-kb/quant/` holds one node per format
(`bf16 f16 f32 iq3_s iq4_nl iq4_xs mxfp4 mxfp4s q3_k q4_0 q4_k q5_0 q5_k q6_k q8_0`), each with a
`format.json` carrying `bytes_per_block`, `bits_per_weight`, `low_bit`, `int8_path`, `moe`, `ktest.*`.
Rendered (this session, all 14 nodes):

| format | ggml | block | B/block | bpw | low_bit | int8_path | usable for MoE experts | int8 matvec | default GEMM |
|---|---|---|---|---|---|---|---|---|---|
| `f32` | F32 | 32 | 128 | 32.0 | – | – | no | – | – |
| `bf16` | BF16 | 32 | 64 | 16.0 | – | – | no | – | – |
| `f16` | F16 | 32 | 64 | 16.0 | – | – | no | – | – |
| `q8_0` | Q8_0 | 32 | 34 | 8.5 | – | **yes** | **yes** | yes | yes |
| `q6_k` | Q6_K | 256 | 210 | 6.5625 | – | yes | yes | yes | yes |
| `q5_k` | Q5_K | 256 | 176 | 5.5 | – | yes | yes | yes | yes |
| `q5_0` | Q5_0 | 32 | 22 | 5.5 | – | yes | yes | yes | yes |
| `q4_k` | Q4_K | 256 | 144 | 4.5 | – | yes | yes | yes | yes |
| `q4_0` | Q4_0 | 32 | 18 | 4.5 | **yes** | – | yes | – | – |
| `iq4_nl` | IQ4_NL | 32 | 18 | 4.5 | yes | – | no | – | – |
| `iq4_xs` | IQ4_XS | 256 | 136 | 4.25 | yes | – | no | – | – |
| `q3_k` | Q3_K | 256 | 110 | 3.4375 | yes | – | no | – | – |
| `iq3_s` | IQ3_S | 256 | 110 | 3.4375 | yes | – | no | – | – |
| `mxfp4` | MXFP4 | 32 | 17 | 4.25 | – | – | **yes** | – | – |
| **`mxfp4s`** | *(no ggml type)* | 32 | 16 (+1 B scale plane) | 4.25 | – | – | **no** | – | – |

`quant/file_quants.json` (same KB) lists the GGUF *file* quants the factory accepts, in preference order:
**Q4_K_M, Q4_K_S, Q5_K_M, Q5_K_S, Q6_K, Q8_0** — i.e. the end-to-end, gate-proven path is a K-quant GGUF,
not an fp8 or MX file.

### 1b. What the silicon does

`device/rdna3/family.json`: `status: supported`, `gfx_generic: gfx11-generic`, `wave_size: 32`,
`matrix.isa: "wmma16"`, `matrix.fragment: "vector<16xf16>"` → the RDNA3 matrix unit is **f16/bf16 WMMA
only**. There is no fp8 matrix instruction on the rdna3 family, and no fp8 `v_cvt`: fp8 work is done by
**decoding to f16/bf16 in registers** and running the same WMMA/dot kernel.

For a *native* fp8 the SDK needs `bf8` (the byte-storage form of fp8) — which the KB only offers for the
bf16-style formats (no `bf8`/fp8-weight node exists in `loom-kb/quant/`; `mxfp4s/format.json` records
`ggml_type: null`, `int8_path: false`, `moe: false`). So fp8 e4m3 **weights** have no Loom format node at
all, and the answer to "is fp8 accelerated on gfx1151" is *no* — it is decode-to-f16, never a native op.

The int8 side is different: `q8_0` / `q5_0` / `q4_k` / `q5_k` / `q6_k` all carry `int8_path: true` with
`ktest.matvec_int8: true` and `ktest.gemm_default: true`, i.e. Loom has an int8 dot product path that is
tested and is the default GEMM for those formats. `q4_0`/`iq4_nl`/`q3_k` carry `low_bit: true` (a `low`
target op, not a matrix op) instead.

**The natural "8-bit accelerated" choice for strix-play is `q8_0`** (34 B per 32 values, 8.5 bpw,
`int8_path: true`, `moe: true`, ktest matvec+gemm green) — with `q6_k` / `q5_k` as the cheaper
gate-proven alternatives and `Q4_K_M` as the factory's first-choice file quant. fp8 and NVFP4-style
formats are not on that list; MXFP4 is (as `mxfp4`), `mxfp4s` is the one 4-bit format without an int8 path.

### 1c. Weight format vs activation/KV format, and the capacity math

Weight side, for this model (all three options are *format work*, not accuracy work):

| option | resident weight bytes | what it takes |
|---|---|---|
| **A — as shipped** | 63,283,851,710 B (58.94 GiB): 4.25 bpw experts + BF16 for 13.49 GB of fp8-quantised values | `q8_0`/`bf16` dense paths + a *new* mxfp4s expert format (§2) |
| **B — experts MXFP4, rest Q8_0** | ≈ 49.63 GB experts + 6.75 GB = **56.4 GB** (blended 4.8 bpw) | lossless-able expert format + standard q8_0 requant of the bf16 set |
| **C — Q4_K everywhere** | ≈ 0.5625 × 95.2 B params ≈ **53.5 GB** | standard K-quant path, but requantises the experts (Loom forbids requantising an already-quantised tensor) |
| **D — Q8_0 everywhere** | 8.5 bpw × 95.2 B ≈ **101 GB** | fits 124.5 GiB with 23 GB left for KV; needs full requantisation — the option the task's "~95 GB at 8-bit" figure implies, and the least faithful to the checkpoint |

KV/activation side: the only Loom KV formats are the f16/bf16-family caches plus `q8_0` (the shipped
`KVINT8-COMPLETE.md` line in this project's own docs, `docs/MODEL-CARD-INKLING2-20261206.md`). There is
no fp8 KV format node in `loom-kb/quant/`, so `dsa.fp8_indexer: true` and `mtp.dsa.fp8_kv_cache: false`
have no Loom equivalent — see §2's DSA row.

KV bytes for the 1M-context config, from the measured `wk`/`wv` shapes (256 rows × 128 per DSA layer…
`wv` [256,3072] = 2 × 128 latent rows; 8 DSA layers): a cached token costs 2 × 128 values per layer in
f16 = 512 B → **4 KiB/token** for the 8 DSA layers at full retention (the DSA scheme itself keeps the
whole cache but only attends 2,048 of it). 1 M tokens × 4 KiB = 4.0 GiB — comfortably inside the 65 GiB
headroom of config A. The earlier-round figure of "768 B/token" applies to the `E|H|G` 3-stream layout of
the `gdp`-only layers, whose state is constant-size (not per token) — see §2.

Throughput at these byte counts, using the KB's own measured Strix number
(`device/rdna3/strix-halo/device.json` `roofline.bw = 228,000,000,000` — "Loom streaming read of 1 GiB
… MEASURED"): one decode token must read every non-expert weight (13.66 GB) plus the 10 active experts
per MoE layer (28 × 3,342,336 B = 93.6 MB) → **14.6 GB/token → 64 ms/token → 15.6 tok/s** ceiling, and
**~11–14 tok/s** at the 0.72–0.90 efficiency the KB records for finished MoE ports (the KB records 0.72
for LFM2.5-24B-A2B, 0.78 for Flint 256×6 int4, 0.90 for the dense Nemotron-3.5-Bolt-E4B). Four grouped
rows amortise the dense read: (13.66 + 4 × 0.94) / 4 = 4.3 GB/token-row → ~53 tok/s aggregate. Prefill
ceiling for this model is compute-bound (43.8 TFLOP/s at the 85 W default, 59 TF spec).

## 2. Q2 — Loom kernel/feature coverage per NemoChonk component

Loom's supported architecture set is the KB `arch/` tree
(`arch/llm/dense`: gemma3, gemma4, granite, lfm3, llama, muse-glimmer, qwen2, qwen2vl, qwen3, qwen3vl,
spark2_5 · `arch/llm/moe`: deepseek2, flint, gpt-oss, inkling2, laguna, lfm2moe, mellum, qwen35moe,
qwen3moe, qwen4exp · `arch/llm/hybrid`: qwen35 · `arch/image/diffusion`: flux2, krea2, z-image ·
`arch/vision`). "Exists" below means a documented family with kernels, not a paper design.

| NemoChonk component | what exists in Loom | verdict / what must be written |
|---|---|---|
| Dense GEMM / GEMV | `gen_llm.py` + `gen_gemm.py`, all 14 formats of §1a, f16/bf16 WMMA on rdna3, mixed formats per tensor allowed | **exists** — the 13.49 GB of BF16 weights load as `bf16` matrices directly |
| MoE top-k routing, gather/scatter, grouped GEMM | `arch/llm/moe` (10 families); `gen_moe.FMT` supports q4_0/q4_k/q5_k/q6_k/q8_0/q5_0/mxfp4 experts; `gen_moe.MOE_DEFAULTS` records per-architecture routing (`softmax+norm_w`; qwen4exp's `router_biases` path exists) | **partial.** two hard limits: (a) **`mxfp4s` is not an expert format** (`mxfp4s/format.json: moe: false`) while it is exactly how these weights are stored; (b) the 512-expert / **top-10** shape must be checked against `MOE_DEFAULTS` (the recorded families top out at 256 experts / top-8, inkling2 128 / top-8) |
| Latent MoE (shared 3072→768 down, per-expert 768↔4096, shared 768→3072 up + `routed_expert_norm`, `shortcut_moe_pre_norm`, `shortcut_moe_reader.read_logit[3]`) | inkling2's expert-parallel layout and `moe_pad` work in this project; qwen35moe/qwen4exp family nodes | **partial** — Loom's MoE families use per-expert w1/w2/w3 or the padded/packed layouts; a *shared* latent projection around a 512-expert core is a new `cfg` shape, not a new kernel |
| `squared_relu` + `tanh` clamp FFN (`ffn_type squared_relu`, clamp scale 16.0) | `gen_llm` activation set (silu/gelu/geglu/paired-row geglu) | **gap** — `(relu(xW1)·tanh-clamped)² W2` is a new epilogue/activation variant; small, local (`gen_llm` act switch), but not present |
| DSA sparse attention: 4×128 indexer with fp8 keys, `topk 2048`, `match_nope`, `fp8_indexer true` | inkling2's Loom port (`docs/MODEL-CARD-INKLING2-20261206.md`, `programs/variants/.../guarded.loom`) has paged/span attention kernels and the fp8-KV fork; the shipped **QSA** implementations are *family-specific* (`arch/llm/moe/qwen4exp`) | **partial/gap** — an indexer + top-k-selection kernel exists only inside the qwen4exp family; reusing it needs (i) an `mxfp4s`/fp8 indexer key format and (ii) the shared-indexer semantics of `dsa.sharing` (64 `off` entries reuse the nearest preceding indexer) — Loom's existing QSA does not model index sharing |
| GDN / GDP / mamba2 recurrence (`num_householder 3`, qk 24×128, v 24×64, conv k=4, mamba2 output gate) | `arch/llm/hybrid/qwen35` + `gen_gdn.py`: `gdn_geometry`, `gdn_kernels`, `recurrence_pf`, `chunk_mode/chunk11_mode`, `fused_mode`, `split_qgate`; recurrent-slot storage protocol in `facet/hybrid-gdn` | **exists but wrong geometry** — `gen_gdn` sizes the state from *one* k/v set per v-head; this model runs **3 Householder terms** per step (3 k sets `wk[9216]`, 3 v sets `wv[4608]`, 3 betas `w_beta[72]`, one decay per v-head) and v_head_dim 64 ≠ qk 128 → new `gdn_geometry` + a 3-term recurrence kernel; everything else (slots, conv, norms, storage) is reusable |
| conv1d k=4 (q/k/v short conv) | `gen_gdn`'s conv stage and `arch/llm/hybrid` conv+norm fusions; `arch/llm/moe/lfm2moe` short-conv layers | **exists** — parameterised by channel counts, so the 3072/9216/4608 widths are a config change |
| Wide residual / hyper-connections (`num_residuals 3`, per-sublayer `reader.read_logit[3]`, `writer.write_logit[3]`, `writer.discount.retention_logit[3]`, init 0.01 / retention 0.999 max_forget 0.1; `wide_embedding false`) | inkling/qwen4exp **hyper-connection** kernels: `g_hc_spread`, `g_hc_pp*`, `g_hc_act*`, `g_hc_mix*`, `g_hc_post_pin`, `gen_hc.py` + `gen_hc_gemm.py` | **partial** — an HC implementation exists (4-stream, sigmoid-gate form `mixed = (1/HC) Σ sigmoid(gate_s)·xn_s`, `x_s += y·2·sigmoid(inj_s)`); NemoChonk's softmax-over-logit + *discount/retention* parameterisation is a different formula → new mix kernel, same file neighbourhood |
| MTP / drafter (`mtp.n_layers 1`, `depth 3`, its own DSA + MoE block, `mtp_linear`, `mtp_norm_e`, `mtp_norm_h`) | `starter/draft/gen_draft.py` (target verify + device accept + MTP drafter: `@llm_mtp_warm`, `@llm_mtp_propose`, `draft_depth` rounds, GDN state capture/replay for speculative spans), `kernel/sequence/qwen3_8/mtp_proposal.loom`, inkling `g_mtp_hc_concat` / `g_mtp_hc_in` | **exists** — and its GDN-aware path is exactly the hard case (speculative spans do not publish recurrent state; they capture pre-conv inputs and replay). Requires the GDN geometry fix above first |
| Sliding-window / 1M context | inkling: `WIN1 1023`, `WIN 1024`, `RING 1040` window constants (structural, no window argument in the launch ABI); `facet/kv-le2/decode.md` for ≤ 2-KV-head spans (`SEG_ATTN`, +21…+37 % at 32k) | **exists** but its window is fixed at 1024 — the `window 131072` of the DSA layers is outside the shipped windowed kernels |
| Vision encoder (30 × 2048, 16 heads, `intermediate 6144`, `patch_conv` [2048,3,2,14,14], `patch_merger.merging_layer`, `pre_mm_projector_norm`, `vision_language_adapter.w_in/w_out`) | `starter/vision/gen_vision.py` + `vision/encoder.py` `FAMILIES = (gemma4v, qwen3vl_merger, qwen2.5vl_merger, muse-glimmer, granite4_vision, minicpmv4_7)`; patch embed exists as `mcv_patch_embed` / `patch_im2col + gemm` / `patch_embed` with `layout="hf3d"` for exactly a `[E,3,2,P,P]` conv3d weight | **partial** — the conv3d patch embed and the 2×2 merge exist (granite4_vision / qwen3vl paths), but no family matches NemoChonk's ViT (2048 hidden, 16×128 heads, patch 14, no `pos_embed.weight`, plus an extra `vision_language_adapter` + `mtp_linear` path). Needs a new family map, not new kernels |
| Tokenizer / parsers | card schema `model-card.v1.schema.json`: `programs.tokenizers` (`format` is a free name; `loom-serve` has one `tokenizers.<name>` loader = huggingface-json); this campaign's own `work/loom-survey/runtime_tokenizer.py` documents the HF `tokenizer.json` normalisation; the repo ships **`tekken.json` only, no `tokenizer.json`** (verified via the HF tree API and `docs/WEIGHTS.md` §1) | **gap** — the tokenizer must be exported from Mistral's tekken format to HF `tokenizer.json` before any card can be served; 262,144-vocab, 1M ctx |

## 3. Q3 — packaging / loader constraints (and what it means on strix-play)

* **A Loom model = a card + programs + weights.** `model.json` (schema `model-card.v1`, `hrx_loom-0.3.0`
  wheel `loom/model/model-card.v1.schema.json`, extracted to `work/loom-survey/model-card.v1.schema.json`)
  declares `programs` (`config`, `parameters`, `tokenizers`, `voices`) + `services` + `variants` + `presets`;
  `serviceVariant.tokenizers` and `memory.weights_bytes` are schema fields; weight origins are
  `format: "safetensors"`, `"gguf"`, `"cxx"`, `"loombc"` (observed across the 6 shipped cards under
  `/home/austinsr/loom-0.3.0/library/model/*/*/model.json`: `Qwen/Qwen3.8-27B`, `Qwen/Qwen3.8-Flash-Next`,
  `Qwen/Qwen3-Embedding-0.6B`, `krea/Krea-2-Turbo`, `kyutai/pocket-tts`,
  `moonshine-ai/moonshine-streaming-tiny`). `loom-serve` takes `--model=path[/model.json]` (repeatable) and
  `--preset=NAME`; a multi-preset card requires the explicit `--preset`.
* **HF safetensors load natively — no GGUF conversion needed** for `bf16/f16/f32/U8+mxfp4s` origins; the
  KB documents this exact producer pattern in the model node
  `model/amd-Qwen3.8-27B-Quark-AWQ-MXFP4-loom` (Quark MXFP4 safetensors) and in `quant/mxfp4s/README.md`
  ("a repacked copy next to the original would need 2 × 12.9 GB on a 32 GB card, so the kernels read both
  planes as stored"). GGUF remains the path for the K-quant file quants of §1a.
* **Device/target registry.** `device/rdna3/strix-halo/device.json`: `gfx: gfx1151`,
  aliases `gfx1151`/`strix`, `memory: null` and `fit_table: null` (**the KB records no RAM size and no fit
  table for Strix Halo** — the 124.5 GiB figure is from this campaign's `FACTS.md`, not from Loom),
  `card.serve_args: ["--pool_backing=fixed"]` (elastic backing costs Strix 5–8 % steady prefill),
  `runner.labels: [strix-halo, devlab-dispatch, Linux, self-hosted]`, and
  **`card.preload_max_weight_bytes: 40,000,000,000`** — `--parameter_mode=preload` is used only where the
  weight set fits under that cap: *"the 35B-A3B class passed, the 122B OOMs"*. At 63.28 GB this model sits
  **above** the recorded preload cap and **below** the 122 GB that OOMs, in the untested band.
* **One GPU, one instance.** The target set is single-GPU (`amdgpu:0`) in both installed runners, and the
  project rule (this repo's `AGENTS.md` §4, one `loom-serve` per device) means a NemoChonk instance and the
  live `loom-serve-apu` compete for the same 124.5 GiB unless the live one is stopped.
* **Runner versions.** `docs/APU-POOL-CEILING-REVISIT-20261206.md` / `docs/MODEL-CARD-INKLING2-20261206.md`
  record strix-play's production service; the installed SDK here is 0.3.0
  (`/home/austinsr/loom-0.3.0/loom-install.json`, wheel `hrx_loom-0.3.0-py3-none-manylinux_2_39_x86_64.whl`).
  `/home/austinsr/loom03` (named by the task) **does not exist** on this host at survey time; the 0.3.0
  venv at `/home/austinsr/loom-0.3.0/.venv` ships only part of the python package (no `loom/format/**`),
  so the KB and the wheel's compiled `libloomc.so` were used as the format authorities instead.

## 4. Q4 — concrete gaps, ranked, and what the spike should do first

| # | gap | severity | cheapest move |
|---|---|---|---|
| 1 | **`mxfp4s` experts**: `gen_moe.FMT` has no mxfp4s (`moe: false`), yet 78 % of the file bytes are in that format | blocks any MoE run | add mxfp4s to the expert format set, reading both planes as stored (the dense precedent in `quant/mxfp4s/README.md` and `gen_llm.py (MXFP4S, @g_mxfp4s_values: two planes)` already exists; the *layout* differs from ggml `mxfp4` — vLLM element order vs ggml `j / j+16`, measured correlation 0.990 vs 0.06 — so a repack is a permutation, and the mxfp4s README's "read both planes as stored" argument applies equally) |
| 2 | **512-expert / top-10 routing** vs the recorded families (256×8 max, inkling2 128×8) | blocks MoE | verify `gen_moe.MOE_DEFAULTS` + `router_biases` for 512 experts top-10 before writing anything |
| 3 | **preload band**: 63.28 GB > the 40 GB `preload_max_weight_bytes` cap; the 122 GB case OOMed | capacity risk | measure resident bytes with `--parameter_mode` default on strix-play before attempting a full load; config B (56.4 GB) or C (53.5 GB) reduce exposure |
| 4 | **3-Householder GDN** geometry (3 k-sets / 3 v-sets / 3 betas, v 64 vs qk 128) | correctness of 32 of 44 layers | new `gdn_geometry` + recurrence variant in `gen_gdn.py`; reuse slot storage |
| 5 | **wide-residual formula** (softmax read/write logits + retention discount) vs the existing sigmoid HC | correctness of every layer | new mix kernel beside `gen_hc.py` |
| 6 | **squared_relu + tanh clamp** activation | correctness of the FFN | one `gen_llm` activation variant |
| 7 | **DSA indexer key format** (`fp8_indexer true`) and index sharing across layers | correctness of the 8 DSA layers | port the qwen4exp QSA kernel set, add the shared-indexer rule and an f16 (not fp8) indexer key for phase 1 |
| 8 | **tokenizer**: tekken.json, no tokenizer.json | blocks serving | export/convert to HF `tokenizer.json`, then the `programs.tokenizers` entry |
| 9 | **window 131072** vs the structural 1024 window; **no fp8 KV format** | long-context fidelity | phase 2 |
| 10 | **vision family**: no matching ViT family | image input only | phase 2 (new family map, not new kernels) |

**Do first on strix-play (in order, no card, no service, nothing touching `loom-serve-apu`):**
1. Resolve the resident-bytes question (gap 3) — that number decides whether this model is servable at all.
2. Prove the expert format (gap 1 + 2): one MoE layer, 512 experts, top-10, mxfp4s planes → `gen_moe` →
   kernel test vs a scalar reference, on device, no program (`ktest`-style, as `gen_moe` does per format).
3. Prove the 3-Householder recurrence single-layer on device vs the vLLM fork's math
   (`tools/c2/nemochonk-20261218/ref/Mistral5-NemoChonk-Preview`).
4. Only then assemble a 3-layer `llm.loom` (1 DSA+MoE, 1 GDN-only, 1 dense-FFN) as a spike program.

## 5. Explicit unknowns (not resolvable from these sources)

* Loom has **never loaded these weights**; no gate (golden / consistency / agent / vision) has ever been run
  for this architecture, so all correctness statements are structural, not measured.
* Whether 63.28 GB is *actually* resident-capable on strix-play's 124.5 GiB with the live service stopped —
  the KB carries no RAM figure (`memory: null`, `fit_table: null`) and the only size rule on record is the
  40 GB preload cap / 122 GB OOM pair.
* Whether `gen_moe` supports top-10 routing and 512 experts (needs a read of `gen_moe.py`'s router top-k set;
  `arch/llm/moe/inkling2/README.md` documents the inkling 128×8 layout only).
* Whether the 28 weight-less `E` layer indices in `hybrid_layer_pattern` are a Preview export truncation or
  intentional; the earlier round in this session reported the trunk as "72 layers / 56 sublayers", this
  session's full 4-shard header parse reports **44 layer indices + 1 MTP** and the reconciliation is in
  `work/loom-survey/composition.txt`.

## 6. Sources

`docs/LOOM-CAPABILITY-SURVEY.md`'s companion `records/loom-capability.json` lists each claim with its path. Files read this session: this campaign's `FACTS.md`, `docs/{WEIGHTS.md,params.json,README.md,LICENSE.md,
REFERENCE-IMPLEMENTATION.md,consolidated.safetensors.index.json}`, `records/{model-inventory.json,sha256.txt,
hf_etags.txt,git_blob_sha1.txt}`, `ref/Mistral5-NemoChonk-Preview` (`vllm/models/mistral/common/layer_spec.py`,
`layer_pattern.py`, `vllm/model_executor/models/deepseek_v2.py`, `deepseek_mtp.py`, `gemma4.py`, `glm4_moe_lite.py`,
`bailing_moe_v3.py`, `openpangu.py`, `config.py`); the Loom skill KB `/home/austinsr/.pi/agent/skills/loom-kb/`
(`SKILL.md`, `quant/*/format.json` × 14, `quant/file_quants.json`, `quant/mxfp4s/README.md`,
`device/rdna3/family.json`, `device/rdna3/strix-halo/device.json`, `device/rdna3/strix-halo/roofline.md`,
`arch/llm/README.md`, `arch/llm/moe/README.md`, `arch/llm/hybrid/README.md`, `arch/llm/hybrid/qwen35/`,
`arch/vision/porting.md`); the installed SDK `/home/austinsr/loom-0.3.0/` (`loom-install.json`,
`wheel-pypi/hrx_loom-0.3.0-py3-none-manylinux_2_39_x86_64.whl` → `loom/model/model-card.v1.schema.json`,
`loom/model/model-catalog.v1.schema.json`, `hrx_loom-0.3.0.dist-info/loom.json`, `library/model/*/*/model.json`,
`.venv/lib/python3.14/site-packages/loom/**`); and this project's own `docs/MODEL-CARD-INKLING2-20261206.md`,
`docs/APU-POOL-CEILING-REVISIT-20261206.md`, `programs/MANIFEST.md`, `docs/HANDOFF-CURRENT.md`.
Scratch artefacts (kept in the campaign dir, never `/tmp`): `work/loom-survey/{hdr.py,headers.json,
composition.txt,size_table.txt,model-card.v1.schema.json,model-catalog.v1.schema.json,loom.json,wheel/}`.

## Friction

1. **The task named a path that does not exist** (`/home/austinsr/loom03`), and the 0.3.0 venv ships only part
   of the python package (`loom/dialect/**`, no `loom/format/**`), so the *authoritative* GGUF/tensor format
   list had to come from the KB `quant/*/format.json` and the wheel rather than from installed code. One
   `sdk.json`-style pointer to "the real 0.3.0 tree" would remove the guesswork.
2. **Two sources disagree on the layer count** (`params.json n_layers 72` vs 44 materialised layer indices),
   and nothing in the campaign explained it until the full header parse. A one-line note in `docs/WEIGHTS.md`
   saying which layers are intentionally empty would stop every future agent re-deriving it.
3. **The KB records no memory size or fit table for Strix Halo** (`memory: null`, `fit_table: null`) while
   carrying a hard `preload_max_weight_bytes` rule; for a 124.5 GiB box that combination forces every large
   model survey to guess. A `fit_table` row (max weight bytes per parameter mode) would settle it.
4. The 40 GB preload cap and the 122 GB OOM note are prose inside `preload_note`, not a machine-readable
   band — the gate can't check them, and they are the single most decision-relevant number in this survey.
