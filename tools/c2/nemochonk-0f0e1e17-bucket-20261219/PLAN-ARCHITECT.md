# A4 architect design (qwen-architect, 2026-12-19) — unverified, pending review

Pin: `nemochonk@0f0e1e17a6775a23f017228aa5f7d59e50ced9f1`.
Mandatory reads done: `TODO_CAMPAIGN.md` Bundle A/A4, `AGENTS.md` §8b/§8c, `OPTIMIZATION-PLAYBOOK.md`, A3 records at commit `a8ed0d17`.

## Goal
Design the NemoChonk `0f0e1e17` top over-budget bucket — MoE FFN/shared+latent decode path (+0.976 ms/tok at 2k, +0.907 at 32k).

## Bucket dataflow (architect summary)
Budgeted path is the `s_dec8` verify stage (T<=8). Per MoE block from the 2k capture:
- `nc_t8e_moe_in_t4` (shared_up 13.37 MB + lat_dn 2.51 MB q8_0 + router 3.15 MB bf16): 19.03 MB, ~87 us, 219 GB/s.
- `nc_moe_route`: ~6.4 us.
- `nc_moe_mxfp4_up_act_t6_b16`: 10 experts x 1.671 MB = 16.71 MB, ~235 us, 71 GB/s (experts bucket).
- `nc_moe_mxfp4_dn_km_sk2_w16`: 16.71 MB, ~67.4 us, 248 GB/s (experts bucket).
- `nc_decode_combine_rmsnorm_sk2_768`: ~5.4 us.
- `nc_t8d_shdn_latup_t8` (shared_dn 13.37 MB + lat_up 2.51 MB q8_0): 15.88 MB, ~79.4 us, 200 GB/s.

The t8e/t8d mega-kernels are ~4.66 ms/step (~61% of the ffn bucket). The undrafted T=1 path (`s_dec1`) runs split q8_0 `lin_mt` kernels instead, so any fix must cover both stage paths.

## Design 1 — requantize always-on glue to MXFP4 (quantization lever)
Extend MXFP4 to shared_up/dn (13.37 -> 6.68 MB each), lat_up/dn (2.51 -> 1.25 MB each), optionally router (3.15 -> 0.84 MB).
Add MXFP4 variants of `nc_t8e_moe_in_t4/t8`, `nc_t8d_shdn_latup_t8`, and the split `lin_mt` path.
Priced at measured 200-219 GB/s: ~-2.78 ms/step = -0.91 ms/tok @2k, ffn 2.06 ms/tok (at the 1.996 budget; not under).
Premise Q2: MXFP4 matvec bandwidth at K=3072 is unproven (existing K=768 up_act 71 GB/s vs dn_km 248 GB/s).
Gate: K=3072 T=8 >=180 GB/s holds; 150-180 shared-only; <150 D1 infeasible as designed.

## Design 2 — re-express shared expert in latent space, fused as 11th expert (structural, model-changing)
Replace shared rank-4096 with fitted rank-768 shared expert and fuse into routed up/down kernels.
Priced: net -2.8..-3.7 ms/step = -0.92..-1.21 ms/tok; requires offline least-squares fit and full golden suite.
Premise Q3: fraction of shared output in latent subspace; gate R² >=0.98 viable, 0.90-0.98 stretch, <0.90 killed.

## Required ablations (A4 pricing)
1. `ab1_quant_error.py` (CPU): dequant/re-quant shared/latent/router to MXFP4; per-tensor and GEMV rel_rms; gate rel_rms <=0.05, GEMV <=0.03.
2. `ab2` MXFP4 matvec microbench (GPU, Inkling stop/restore/verify): K=3072/N=4096 and K=768/N=768, T=1/8; >=100 iters; compare q8_0 reference (t8e 219, t8d 200, up_act 71, dn_km 248 GB/s).
3. `ab3_rank768_probe.py` (CPU): fit shared output against rank-768 latent on real embeddings + random x; R² and residual rel_rms per block.

## A5 forward plan
Canonical `ab_perf.py` ABBA + whole `profile_stats.py` on modified package; golden token-by-token + near-tie vs 0f0e1e17; agent tool-call gate; Inkling restore with hashes and probe 391; both s_dec1/s_dec4/s_dec8 stage paths; expected delta ffn -0.91 ms/tok @2k for D1.

## Architect incidental findings (to verify, not yet accepted)
- short capture decode runs split q8_0 `lin_mt` path with 1-token steps while 2k/32k run drafted t8de path; A3 REPORT should label the serve regime.
- `nc_moe_mxfp4_up_act_t6_b16` is 3.5x slower per byte than `dn_km` (71 vs 248 GB/s) and sits in the under-budget experts bucket; candidate for a later bundle.
- split-path router `nc_linear_bf16_wmma_64x128_f16x` 106 us for 3.15 MB = 30 GB/s on undrafted path.
- `gdp_in_proj_q8_0_t4_g` is the largest single decode kernel (~275 us/layer) and next likely bucket.
- A2 roofline token_embd row-count bug fixed locally only; canonical upstream skill still defective; tracker finding must be confirmed/filed.
