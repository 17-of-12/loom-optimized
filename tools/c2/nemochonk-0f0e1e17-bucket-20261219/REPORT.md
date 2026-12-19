# Bundle A — NemoChonk 0f0e1e17 bucket rank (2026-12-19)

**Pin:** `nemochonk@0f0e1e17a6775a23f017228aa5f7d59e50ced9f1`
**Roofline:** `/home/user/projects/loom-optimized/bench/roofline-nemochonk.json`
**Profile:** `/home/user/projects/loom-optimized/tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/records/analysis.json`
**Bucket table:** `/home/user/projects/loom-optimized/tools/c2/nemochonk-0f0e1e17-bucket-20261219/records/buckets.json`

## A1 parity

`python3 /home/user/projects/lean-kernel/scripts/upstream-parity-check.py --registry /home/user/projects/loom-optimized/bench/packages.json --json`
returned rc 0: `nemochonk` CURRENT at `0f0e1e17a6775a23f017228aa5f7d59e50ced9f1`; all four sampled skill files CURRENT in both skill trees.

## A2 roofline

`roofline.py` run on the served UD-Q4_K_XL two-shard GGUF metadata (both shards, hashes from `model.json.lock`)
with the 0f0e1e17 `llm_config.json` plus `prefill_capacity=5632` from the `chat-1m` preset.
`bench/roofline-nemochonk.json` records the pin, GGUF shard hashes, model.json sha, and a tool note.

Local roofline.py fix applied before generating the committed record: GGUF reader pads shapes to 4 dims
(`[3072, 262144, 1, 1]`), so the gathered `token_embd.weight` row count was `shape[-1] == 1`, counting
855.6 MB instead of one 3,264 B row. Corrected row count is `math.prod(shape[1:])`; this moved the
decode roofline ceiling from 35.4 to 40.9 tok/s and c4 from 98.2 to 108.1 tok/s. Roofline prefill
figures are unchanged. This is a canonical-skill defect and is recorded as a finding.

Corrected roofline headline (undrafted, 85 W):
- decode ceiling 40.9 tok/s, target 31.9, stretch 36.0; @2k 40.8 / 31.8 / 35.9;
  @131k 34.3 / 27.6 / 30.6; @1M 16.1 / 14.2 / 15.0 (DSA sparse KV not modeled; see audit note)
- prefill @85 W: 4226 (1k), 3860 (16k), 2319 (131k), 554 (1M)
- c4 steady: 108.1 ceiling, target 91.9, stretch 102.7

## A3 measured buckets

Profile capture on strix-play `0f0e1e17` (chat-1m preset: rows 4, context 1M, prefill_capacity 5632,
draft_depth 7, prefix_cache_capacity 16; profiling flags dispatch-events, executable-metadata,
queue-events, flush 200 ms). Captures: short 29/21 tok, 2k 3216/64 tok, 32k 48016/16 tok; Inkling restored
(program `7f5aefe6…`, storage `8d386b65…`, deck `6db07d0a…`, probe 391).

Whole-model 32k prefill: 17,727 ms busy / 48,016 prompt tokens = 369.2 us/token.
Family shares of 32k prefill busy: moe 37.6 %, gdp 29.6 %, linear 14.5 %, dsa 9.1 %, norm_resid 8.9 %.

Decode (measured busy per completion token, 2k capture; 3.048 tokens/step; 10.942 ms/tok total):

| bucket | measured ms/tok | floor ms/step | budget ms/tok | over ms/tok |
|---|---:|---:|---:|---:|
| ffn (dense+shared+latent+router) | 2.972 | 6.083 | 1.996 | **+0.976** |
| mtp (draft cost, no roofline budget) | 0.545 | 0 | 0 | +0.545 |
| other | 0.249 | 0.086 | 0.028 | +0.221 |
| attn (gdp+dsa) | 3.556 | 10.220 | 3.353 | +0.203 |
| recurrent state | 0.279 | 0.221 | 0.072 | +0.207 |
| embed/head | 0.876 | 3.753 | 1.231 | -0.355 |
| experts (active) | 2.464 | 4.105 | 4.105 | -1.640 |

The `experts (active)` budget is not divided by tokens/step because each verified token routes to its own
top-10 experts; the negative gap is attributable to expert reuse/MALL and the fact that the roofline is a
DRAM bound. The largest **over-budget** bucket is **ffn/shared+latent MoE**: +0.976 ms/tok at 2k and
+0.907 ms/tok at 32k (32k: measured 3.188, budget 2.281 ms/tok). MTP overhead rises to +1.043 ms/tok at
32k because tokens/step falls from 3.05 to 2.67. Attention is +0.203 ms/tok at 2k and +0.047 at 32k.
MoE dominates prefill as well: up+dn tm128 pair is 29.7 % of 32k prefill at 31.8 TFLOP/s versus the
40.9 TFLOP/s Q8_0 GEMM family.

**Top bucket: MoE FFN/shared+latent path (decode) and MoE MXFP4 prefill pair (prefill), with MTP draft
overhead at 32k as a separate serving-policy lever.** The top single over-budget decode bucket is ffn;
the MoE family as a whole is 37.5 % of 2k decode and 37.6 % of 32k prefill.

## A4 design

Delegated to `qwen-architect` with the pinned sources and this evidence; design and review filed in
`PLAN-ARCHITECT.md` / `PLAN-REVIEW.md` before any CARD implementation window.

## Caveats

- Profile dispatch sums are lower bounds where the ring dropped records (6.2 % short, 24.8 % 2k,
  8.8 % 32k); decode steps in the 2k/32k captures are complete marker-delimited steps.
- Roofline does not model DSA sparse KV/indexer (it models 8 full f16 KV layers = 8192 B/token);
  the 1M decode ceiling is therefore pessimistic.
- Roofline ffn/expert split follows GGUF tensor names; kernel-family classification is documented in
  `tools/c2/nemochonk-profile-analysis-0f0e1e17-20261219/analyze.py`.
- Drafting is active (draft_depth 7); tokens/step observed 3.05 at 2k and 2.67 at 32k.
