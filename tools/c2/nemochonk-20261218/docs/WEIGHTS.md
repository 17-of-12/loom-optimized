# NemoChonk-Nano-95B-A7B-Preview — weights inventory (strix-play)

Task `nemochonk-20261218`. Model left in place at
`strix-play:/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview/` (63.30 GB).
Machine-readable facts: `records/model-inventory.json` (built by
`tools/build_inventory.py`). File/hash facts `tested` (strix, 2026-12-18);
layout interpretations `tested` where an empirical check is cited, else
`unsupported`.

## 1. Files, sizes, hashes — 10/10 verified (entire HF repo)

HF repo `mistralai/NemoChonk-Nano-95B-A7B-Preview`, lastModified
2026-12-17T22:03:08Z, Xet storage (CDN redirects carry `Hash-Algorithm=SHA256`).
Per-file chain: HF API size == `curl -sIL` content-length == on-disk size;
Xet files' 64-hex `x-linked-etag` = content sha256 vs strix `sha256sum`;
git-blob files' 40-hex etag = git blob sha1 vs strix `git hash-object`.

| file | size (B) | sha256 (strix) | match |
|---|---|---|---|
| consolidated-00001-of-00004.safetensors | 19,998,636,842 | f7a6ffbcbe96242076b318ede8d13e9e38564722a32408d8518a8120ba25ba3e | etag ✓ |
| consolidated-00002-of-00004.safetensors | 19,978,548,978 | 6b7d762f3d42c0814af95b8072eeb80cf6fdf84bce5a11872cc76d8d7b5f156e | etag ✓ |
| consolidated-00003-of-00004.safetensors | 19,998,712,196 | c223213ae9037270e62d21d140c9df7dea0811c7f7cd5586b2cb1eeb59e3e1c5 | etag ✓ |
| consolidated-00004-of-00004.safetensors | 3,314,684,526 | 259048d286b6ba23b26c9664336be73976a7d9f296ac975420152c9a26b5bf54 | etag ✓ |
| tekken.json | 33,528,416 | 27aeaa4a09f008272de4fb4636d39e11822ac0fe6b6c7431344a191d8f1bb70c | etag ✓ |
| consolidated.safetensors.index.json | 5,169,469 | 9e0350894488e0523c593261ce9a952fb89ef2c8b086ad75cba7943c848bd36c | blob sha1 d87754a3… ✓ |
| params.json | 3,908 | 71eac6d54e6636845b090254b840e7950992e0be5ff4a0fe0ef5e8fa03b4a297 | blob sha1 78f3dd24… ✓ |
| README.md | 15,278 | 710fdd545f36fe36e1393b5e13e397070735218284f54feca0f8a25f58bfbe32 | blob sha1 ab8d1335… ✓ |
| LICENSE.md | 3,010 | 6fe2ba6703c7530629e338d7e6cbb5e31a3bce8140872798fd75f21f2f70d38b | blob sha1 a0e01412… ✓ |
| .gitattributes | 1,567 | a1533fad1fb49e1230aff61a60028ea63bc924b4cc4501447351b50b9c840683 | blob sha1 ed18453a… ✓ |

Raw receipts: `records/{sha256.txt,hf_etags.txt,git_blob_sha1.txt}`; venus-side
metadata copies in `docs/` carry the same blob shas. Download: 4 parallel
`curl -L -C -` streams, ~00:41–00:50 UTC, ~100 MB/s aggregate, zero retries.

## 2. Tensor census (from the 4 safetensors headers; 60,861 tensors)

Index `weight_map` entries == header tensor counts per shard
(19,285 / 22,578 / 16,962 / 2,036). Index `total_size` 63,283,851,710 B ==
sum of per-dtype tensor bytes exactly. No `__metadata__` dict in any file.

| dtype | tensors | bytes | share |
|---|---|---|---|
| U8 | 59,392 | 49,627,004,928 | 78.4% — 100% packed routed experts + their scales |
| BF16 | 1,328 | 13,493,602,750 | 21.3% — everything else |
| F32 | 141 | 163,244,032 | 0.3% — `qscale_weight` sidecars + `router_biases` |

No FP8/F16/FP4 dtype keys exist anywhere; quantization info lives in sidecar
scale tensors (§4). Byte groups: packed experts 46.22 GiB · GDN/DSA attn 4.16
GiB · vision 3.05 · embeddings+head 3.00 (2×[262144,3072] BF16, untied) ·
shared experts 1.36 · dense FFN 0.56 · misc 0.44 · F32 scales 0.15 GiB.

## 3. Layer map — the index numbering is the pattern position

`params.json` `hybrid_layer_pattern` (72 chars: 32 `M`, 8 `*`, 28 `E`, 4 `-`)
maps 1:1 onto sublayer positions, and the checkpoint contains exactly 44 layer
indices: `M` positions = 32 GDN (Gated DeltaProduct linear-attention) layers;
`*` positions = [5,12,21,30,39,48,57,64] = the 8 DSA full-attention layers
(identical to the `dsa.sharing`="full" positions); `-` positions [1,3,69,71] =
4 standalone dense-FFN layers; each `E` (MoE) sublayer's weights are folded
into the preceding attention layer's index. Verified: present-index set ==
M∪*∪− positions, zero mismatches (`records/model-inventory.json:
architecture`); semantics (`M`=GDP, `*`=full attention, `-`/`E`=dense/MoE FFN)
from ref `vllm/models/mistral/common/layer_pattern.py`.

Per-layer contents (44 indices): GDN mixers carry q/k/v_conv1d, decay
A_log/dt_bias [24], w_beta [72,3072], w_decay [24,3072], wo_gate [1536,3072],
wq [3072,3072], wk [9216,3072], wv [4608,3072], wo [3072,1536] (24 qk heads ×
128, 24 v heads × 64, ×3 householder/streams — shape math consistent with
`gdp`). DSA layers add indexer (wq_b [512,3072] = 4 heads × 128, wk [128,3072],
weights_proj [4,3072]) and store wq [4096,3072] / wk,wv [256,3072] / wo
[3072,4096] (16 heads × 256, 1 kv head). 20 of the 28 MoE layers are GDN+MoE,
8 are DSA+MoE; MoE block = gate [512,3072] + router_biases F32 [512] + 512
experts + shared expert + latent shortcut (up [3072,768], down [768,3072],
norm [768]) + wide-residual reader/writer logits [3].
MTP: `mtp_layers.0` = one DSA+MoE layer with 512 experts, plus mtp_linear
[3072,6144] and norms {mtp_norm, mtp_norm_e, mtp_norm_h} (3 wide-residual
streams). Wide residual also appears as per-layer
`{attention,ffn,shortcut_moe}_connection.{reader,writer}` logits and a final
`wide_residual_readout.read_logit` [3].

## 4. Quantization layout — what a port must know

**Routed experts (14,336 main + 512 MTP = 14,848): packed MXFP4, U8 storage.**
- `w1.weight` U8 [4096,384] = logical [4096,768] (latent→hidden 4096), packed
  2 values/byte along K; `w1.weight_scale` U8 [4096,24] = UE8M0 (bias 127),
  one scale per 32-element K-block. `w2.weight` U8 [768,2048] = logical
  [768,4096] (hidden→latent); `w2.weight_scale` U8 [768,128].
- Nibble order (ref `mxfp4_utils.py`: `evens | (odds << 4)`, "E2M1 values by
  4-bit code, sign in the high bit"): **even element = low nibble, odd = high
  nibble**, packed along the K (input) dim.
- Empirical check (`tested`, shard 4, `mtp_layers.0.experts.103.w1`): scale
  bytes ∈ {120..123} → 2^-7…2^-4, pure powers of two; dequantized row mean
  ≈ 1.2e-4, stdev ≈ 0.036 — plausible; layout interpretation holds.
- Stored density 4.25 bits/param incl. scales (49,627,004,928 B for 93.42 B
  logical expert params). Ref NVIDIA path swizzles scales into a CuTe MMA
  layout at load (`_empty_mma_scales`, 128-row/4-block); checkpoint itself is
  plain row-major transport format.

**BF16 weights + F32 block-scale sidecars (the "FP8" layers in params).**
Tensors with a paired `qscale_weight`: DSA/MTP attention wq/wk/wv/wo,
indexer.wq_b, dense-FFN w1/w2, shared_experts w1/w2, mtp_linear. Sidecar shape
[out, in/32] (block_size_out=1, block_size_in=32). All 589,824 sampled values
of `mtp_linear.qscale_weight` are exact powers of two (2^-13…2^-7) —
`use_ue8m0_for_qscales: true` confirmed empirically (`tested`). The stored
weight is already dequantized BF16; ref vLLM (`prepare_ml5_weights`) requantizes
to MXFP8/E4M3 at load via `quantize_weight_to_mxfp8(bf16_w, qscale)`. A Loom
port can (a) requantize with these scales to ~halve those tensors, or (b) keep
BF16. GDN projections, latent shortcut projections, router, norms, embeddings,
vision encoder, adapters have **no** scales and are BF16-native by design
(ref `fp8_scales.py` excludes exactly these from quantization).

**Params-vs-checkpoint size math.** Stored params ≈ 100.2 B (93.42 experts +
6.75 BF16 + 0.04 F32); README's 95.2 B total is consistent with excluding the
MTP head (~3.3 B) and/or vision tower (~1.6 B) — convention `not_attempted`.

## 5. Tokenizer / config (tekken.json, params.json — hash-verified)

Tekken v15 BPE, GPT-4-style regex pre-tokenizer; 262,144 ids = 261,144 BPE +
1,000 special. Key specials: `<unk>`0 `<s>`1 `</s>`2 `[INST]`3 `[/INST]`4
`[IMG]`10 `<pad>`11 `[IMG_BREAK]`12 `[IMG_END]`13 (match params vision token
ids), tool/result tags 5–9. `model_settings_builder`: reasoning_effort enum
{low, high, max} default **high**. Recommended sampling (README): temp 1.0,
top_p 1.0, min_p 0.005. Vision: 30-layer 2048-hidden encoder, patch 14, image
1540, spatial_merge 2 (merging_layer [2048,8192]), adapter w_in [3072,2048] →
w_out [3072,3072], all BF16.

## 6. Memory implications for strix-play (124.5 GiB unified)

- Checkpoint as stored: 63.28 GB — fits with room; experts alone are 46.2 GiB.
- Experts must stay packed (or dequantize per-tile at compute time): expanding
  all 14,848 experts to BF16 would need ~187 GB — impossible.
- MXFP4 E2M1 dequant is a 16-entry LUT × 2^-scale; no fp4 hardware needed for
  correctness, only for speed. gfx1151 has no fp8 path (FACTS), so requantized
  sidecar layers would need an int8/fp16 surrogate — open lane question.
- KV cache: only the 8 DSA layers carry the 1-kv-head [256] cache shape;
  `fp8_kv_cache: true` in params but no fp8 KV tensors in the checkpoint
  (runtime choice). 1M ctx × 8 layers × 256 × 2 (K+V) × 1 B ≈ 4.3 GB int8,
  8.6 GB f16. (Arithmetic, `unsupported` until measured.)
- MTP head adds 3.3 GB (512 packed experts + attention) for 3-token
  speculative decoding (README).

## 7. Unknowns / not attempted

- Exact M/E semantics beyond shapes (GDP householder wiring, shortcut_moe
  pos-1 routing, squared_relu clamp 16.0 placement) — port-lane ref-code work;
  this task inventoried storage only.
- Whether nibble order is literally low=even in *this* export (ref code says
  so; the empirical check confirms plausible distributions, not bit order);
  active-param (6.7 B) reconstruction; 95.2 B counting convention. No model
  was loaded or run; no service/GPU touched.
