# NemoChonk-Nano-95B-A7B-Preview → Loom on strix-play (gfx1151): feasibility plan

Source: master-architect (qwen4-max, read-only) pass 2026-12-18, after the inventory,
reference-code, Loom-capability and external-research lanes. Full supporting detail in
`REFERENCE-IMPLEMENTATION.md`, `LOOM-CAPABILITY-SURVEY.md`, `WEIGHTS.md`, `EXTERNAL-RESEARCH.md`.

## Recommendation

**Yes — worth porting as a staged spike.** The 63.28 GB checkpoint is directly usable:
- Experts stay **MXFP4** (packed U8 nibbles + E8M0 scales per 32; Loom KB has `mxfp4` rdna3-verified).
- Trunk is **BF16** (with F32 ue8m0-valued `qscale_weight` descriptors); no fp8 weight decode exists.
- **Target 8-bit = Q8_0 trunk (int8 activations + i8 WMMA) + int8 KV per-32 f16 scales** (reuse the
  `kvint8-apu-port-20261217` contract); fp8 in any hot path is rejected on gfx1151 (no fp8 instruction).
- Fit: stored weights 58.95 GiB + int8 DSA KV/indexer ~5.3 GiB at 1M + GDP state ≈ **~67 GiB at 1M,
  ~62 GiB at 128K** on 124.5 GiB GTT. Serialize card windows with the production Inkling APU service.

Top risks:
1. Semantic fidelity of the novel composition (wide-residual rounding, shortcut-read timing pre-mixer,
   Householder decay placement, score-space router bias, bf16 cast inside clamped_relu2). Need a per-sublayer
   golden oracle before integration.
2. MXFP4 transport convention vs Loom (nibble order, code table, E8M0 bias) — Phase 0 byte gate.
3. Decode economics: GDP ×3 projections make trunk ~2B params; bf16-trunk AR ~15–18 tok/s expected,
   Q8_0 trunk ~25–30, MTP depth-3 ×~1.8–2.2; indexer scans full context (~1.06 GB/token at 1M).

## Architecture (verified from reference code + safetensors)

- **40 blocks from a 72-sublayer pattern**: 32 GDP (M) + 8 DSA (`*` at sublayers 5,12,21,30,39,48,57,64);
  28 MoE FFN folded into preceding mixer, 4 dense FFN (1,3,69,71), 8 bare mixers; MTP layer 0 separate.
- **GDP (×32)**: 24 qk heads ×128 / 24 v heads ×64; q/k/v projections ×3 Householder; conv k=4 depthwise;
  state fp32 [24,64,128]; decay softplus fp32, beta sigmoid fp32; gated RMSNorm + SiLU output gate.
- **DSA (×8)**: NoPE MQA 16 q heads ×256, 1 KV head; 4×128 weighted-ReLU indexer (LayerNorm with bias,
  eps 1e-6) top-2048 tokens/query, private indexers; reference KV row 528 B (fp8 K/V + 4 pow2 scales),
  indexer K row 132 B.
- **MoE (×28 + MTP)**: router gate [512,3072] fp32; selection key sigmoid(logits)+router_biases (score space),
  top-10, raw sigmoid weights renormalized ×3.16; latent down 768 → 512 experts w1[4096,768]/w2[768,4096]
  non-gated clamped_relu2 (16·tanh(x/16) → bf16 → relu → square) → RMSNorm(768) → up 3072; shared expert
  non-latent; shortcut reads wide-residual streams at block start (pre-mixer write).
- **Wide residual (all)**: 3 streams of 3072 bf16; write x_s ← x_s(1−0.1σ(−r_s)) + u·2σ(w_s); read mix
  Σσ(read_s)x_s then RMSNorm; embeddings initialise all 3 streams identically.
- **MTP**: depth 3, one shared block = DSA sparse MQA (top-2048, bf16 KV) + latent MoE 512.
- **Vision**: pixtral ViT 30 layers, patch_merge, adapter — deferred.
- **Tokenizer/chat**: tekken.json (262,144 tokens), reasoning effort low/high/max (default high per card),
  sampling temp 1.0/top_p 1.0/min_p 0.005.

## Loom 0.3.0 capabilities vs gaps

Have: MXFP4 MoE expert decode/GEMV/grouped GEMM (rdna3-verified), 512-expert top-k patterns (qwen4exp),
GDN recurrence/conv/fold (qwen35/qwen4exp), QSA-style indexer + sparse attention (block-granular),
NoPE/flash2 wide-head attention, hyper-connection multi-stream plumbing, MTP/drafter verify/fold plumbing,
safetensors model source with hf_names map, vision encoder infra.

Must author (bounded variants):
- `gen_moe`: `mxfp4s` format support (`gen_moe.FMT` lacks it; 78% bytes), non-gated w1/w2 if absent,
  clamped_relu2 activation, score-space sigmoid-bias routing ×3.16, latent wrapper (down/RMSNorm/up) + shortcut.
- `gen_gdn`: `num_householder=3` (×3 k/v projections, 3-step state update: decay only step1, q read only step3;
  prefill expansion).
- DSA: token-granular top-2048 (QSA selects 512 4-cell blocks), weighted-ReLU indexer scoring,
  LayerNorm-with-bias prep, NoPE sparse MQA head_dim 256, int8 indexer writer.
- Wide-residual kernel (3 streams, scalar sigmoids; simpler than HC mixers).
- Family map `hf_names/nemochonk.json` (megatron sublayer naming, qscale companions, expert packing).
- Tokenizer: tekken.json → tokenizer.json (round-trip gated), mistral reasoning/tool parser, reasoning_effort
  template kwarg, min_p sampler verification.
- Deferrable: vision, MTP depth3, int8 KV, Q8_0 trunk, 1M context, reasoning-effort switching, tool calling.

## Phased plan and gates

**Phase 0 (card-free, ~1–2 lane-days): formats + tokenizer + golden reference**
1. Read real tensor byte samples on strix-play: MXFP4 expert w1/w2 + scales; trunk BF16 + qscale sidecars.
2. `mxfp4_oracle.py`: reference fork dequant vs Loom MXFP4 decode on ≥4 experts × both matrices; 100% value
   match (kill: irreconcilable encodings); negative control nibble swap fails.
3. `mxfp8_grid_check.py`: sample ≥8 trunk tensors, verify BF16 values on the e4m3×ue8m0 grid implied by
   qscale_weight (record exact-hit fraction; informs Q8_0 risk).
4. `convert_tekken.py`: convert to HF tokenizer.json via mistral_common; ≥10k-string round-trip identical;
   extract chat template + reasoning effort/tool markers.
5. `ml5_ref.py`: standalone CPU PyTorch reference of one GDP, DSA (dense below 2048), latent MoE,
   wide residual, clamped_relu2, router; golden logits + per-sublayer intermediate dumps on 3 pinned prompts.

**Phase 1 (card-free, ~3–5 lane-days): family map + kernels + L1 emulator**
6. `hf_names/nemochonk.json` + inspect_safetensors/inspect outputs: sublayer naming, expert packing, qscale
   companions, per-tensor native/prepared decisions; unconsumed-tensor report empty except vision/qscales.
7. `gen_nemochonk.py` family generator reusing/extending gen_gdn, gen_moe, gen_qsa, gen_flash2s, new
   wide-residual kernel.
8. Kernel tests vs Phase-0 oracles, with failing negative controls: GDP×3 decode, wide-residual read/write
   rounding, clamped_relu2 bf16 cast, router tie-breaking, indexer scores+top-2048 (ties pick lower ids),
   sparse MQA decode, latent MoE end-to-end; MXFP4 matvec vs real expert oracle.
9. Storage/pool design: bf16 KV rows (1024 B) + bf16 indexer (256 B) first; all regions declared in geometry
   (kvint8 B1 lesson). int8 KV variant designed but not enabled yet.

**Phase 2 (card windows, ~3–5 lane-days): trunk integration on gfx1151**
10. Full 40-block bf16 trunk decode at 32K, greedy, golden token-by-token vs reference + near-tie log-prob
    analysis; layer-by-layer bisection on divergence. Serialize with production service; restore + verify.
11. Prefill kernels: GDP×3 chunked, MoE grouped GEMM ws128 over MXFP4, sparse prefill attention (dense ≤2048
    then selected), wide-residual prefill; prefill→decode state handoff exact; pp2k probe.
12. Accept first spike: coherent greedy text matching reference; 2K/12K probes pass; AR decode measured
    (expect ~15–18 tok/s bf16). Kill: (a) golden cannot match after 2 windows → escalate semantics; (b) AR
    <8 tok/s with no lever → reassess before Phase 3.

**Phase 3 (serving, ~2–3 lane-days)**: model.json/deck with safetensors parameters (symlink), chat template +
reasoning parser, min_p if absent, pool sizing 32K/128K/1M, preload mode per KB (>40GB weight note), tool-call
gate, 4-stream concurrency, 128K/1M admission.

**Phase 4 (gated optimizations)**: Q8_0 trunk requant (golden + near-tie bands; expect AR ~25–30); int8 KV +
int8 indexer (writer byte-exact, golden, rel-L2, 1M capacity); MTP depth3; vision; perf loop per loom-optimize;
publish card only via gate/derive.

## Edge cases / traps

- Rounding points: wide-residual bf16 casts, clamped_relu2 bf16 cast before relu², router fp32 logits, beta/g
  fp32. Band in oracles.
- Top-k ties (post-ReLU zeros; router packed-key order): lower ids.
- Householder decay placement: step 1 decay only, step 3 q read only.
- Shortcut timing: router/down read streams before mixer write.
- MXFP4 conventions: Phase-0 gate mandatory.
- Undeclared cache regions (indexer plane, GDP state, KV) fault on first store.
- MALL microbenchmark trap; benchmark full-size tensors.
- Never run the spike beside loom-serve-apu; restore/verify each card window.
- 1M decode indexer scan ~1.06 GB/token; set expectations.

## What the other lanes delivered (references)

- `WEIGHTS.md` / `records/model-inventory.json`: 4-shard download verified (sha256 vs HF Xet etags),
  60,861 tensors, dtype census, MXFP4/UE8M0 layout, layer map.
- `REFERENCE-IMPLEMENTATION.md` / `records/ref-code-map.json`: ML5 implementation path, layer/op semantics.
- `LOOM-CAPABILITY-SURVEY.md` / `records/loom-capability.json`: Loom format/device facts, gaps.
- `EXTERNAL-RESEARCH.md` / `records/external-research.json`: public ecosystem (no gfx1151 path exists in
  any engine; AMD support is gfx950/gfx1201; Strix Halo only llama.cpp Vulkan 20.18 tok/s; Loom mxfp4s layout
  matches; qscale trap).
