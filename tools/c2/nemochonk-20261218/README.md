# NemoChonk-Nano-95B-A7B-Preview — Loom feasibility campaign (2026-12-18)

Subject: `mistralai/NemoChonk-Nano-95B-A7B-Preview` (Mistral 5 Nano Preview, 95.2B total / 6.7B active,
1M context, multimodal, MXFP4 experts).

Status: **feasibility research complete; weights downloaded and verified on strix-play; no Loom port started.**

## What is here

| file | what |
|---|---|
| `FACTS.md` | shared facts + resolved corrections (storage dtypes, layer schedule, reference code map, Loom gap) |
| `docs/WEIGHTS.md` | download/verification receipts, tensor census, dtypes, packing/scale layout, memory math |
| `docs/REFERENCE-IMPLEMENTATION.md` | implementation-level map of the Mistral vLLM fork (ML5): GDP×3, DSA/indexer, latent MoE, wide residual, MTP, vision, quant |
| `docs/LOOM-CAPABILITY-SURVEY.md` | what Loom 0.3.0 / gfx1151 supports and accelerates (weights/KV formats, kernel gaps) |
| `docs/EXTERNAL-RESEARCH.md` | public ecosystem research: Mistral 5 / NemoChonk, llama.cpp/vLLM/ROCm threads, Loom catalog/format docs |
| `docs/FEASIBILITY-PLAN.md` | master-architect phased port plan, acceptance/kill criteria, risks |
| `records/` | machine-readable inventory, sha256 receipts, headers, capability/ref/external maps |
| `tools/` | safetensors header parser/inventory builders (working copies) |
| `work/loom-survey/` | loom-kb/wheel extractions used by the capability survey |

Reference vLLM fork clone: `ref/Mistral5-NemoChonk-Preview` (gitignored, commit 16916ca).

Downloaded model on strix-play: `/home/austinsr/models/NemoChonk-Nano-95B-A7B-Preview/` (10 files, 63.28 GB,
sha256 verified against HF Xet/blob etags; download lane ran 2026-12-18 00:41–00:50 UTC).

## Headline findings

- Checkpoint storage is **packed MXFP4 experts** (U8 nibbles + U8 E8M0 scales per 32-K block; 78% of bytes)
  plus **BF16 trunk** with F32 ue8m0-valued `qscale_weight` descriptors. No FP8/FP4 dtype keys; no fp8 weight
  decode path is needed. qscale weights are grid descriptors, not multipliers.
- Architecture is a hybrid: 32 GDP (Householder×3 linear attention) + 8 DSA sparse attention (NoPE MQA 16×256,
  weighted-ReLU indexer top-2048) + 28 latent MoE (512 top-10, 768 latent, shortcut) + wide residual (3 streams)
  + 1M context + vision (deferred) + MTP depth-3.
- Loom on gfx1151: **int8 is the accelerated 8-bit format** (Q8_0 int8 act/WMMA, i8 WMMA ~43.8 TFLOP/s @85W);
  fp8 is software-emulated (no fp8 instruction); MXFP4 experts decode with integer arithmetic (no fp4 units);
  f16/bf16 WMMA available. Recommended: MXFP4 experts as stored + Q8_0 trunk (after lossless BF16 spike) +
  int8 KV per-32 f16 scales (kvint8-apu contract); fp8 hot paths rejected.
- Fit: stored weights 58.95 GiB; int8 DSA KV+indexer ~5.3 GiB at 1M; ~67 GiB at 1M context on 124.5 GiB GTT.
  Serialize card windows with the production Inkling APU service.
- Gaps before a port: `gen_moe.FMT` lacks `mxfp4s`; 512 experts/top-10 > documented 256/top-8; preload
  40GB ceiling on strix-halo (63GB untested); no GDP-Householder / wide-residual / token-granular top-2048
  indexer kernel yet; tekken.json tokenizer needs conversion; vision/MTP deferrable.
