# A2/A3 audit + current MoE source facts (deepseek-flash-investigator, 2026-12-19, read-only)

## A2 roofline
- Gathered-row bug confirmed real: `roofline.py:67,143-146`; GGUF shape padded `[3072,262144,1,1]`; pre-fix shape[-1]=1. Corrected JSON reproduces exactly on metadata.
- Record GGUF path was a sparse 64 MiB local stub, sha256 72160b38…/c920310c… != lock acaa1922…/c874ab8b…. The numbers are metadata-only and valid; identity link must be corrected. (Parent re-hashed real strix-play shards 2026-12-19: both match lock exactly.)
- Local patch splits both skill trees on one inode; install manifest differs; refresh would revert it unless upstream fixed. File as finding.
- DSA KV: `ratios: []` means sparse branch never fires; KV=8192 B/token (8 full f16 KV layers). REPORT's 1M pessimism note correct; no A3 conclusion depends on 1M row.
- `upstream-parity-check.py` dual-tree paths resolve to one inode on this host, so the two checks cannot fail independently.

## A3 bucket audit
Reproduced 2k decode: 700.278ms/64=10.942 ms/tok; seven rows sum to 10.9418. Experts 157.72 exact; attn 227.58 = gdp 212.80 + dsa 32.66 - recur 17.87; recurrent 17.87; embed/head 56.08; other 15.96; ffn 190.19 = moe 262.70 -157.72 + linear 85.20. **Sum exact.**
Confirmed defects:
1. ffn numerator includes attention-weight streaming: `nc_linear_q8_0_t4_k1536` (16.23ms=0.254 ms/tok) is `blk.N.attn_output` for 32 GDP layers (`nc_verify.loom:1816,1864,1871,548-556`), GGUF bucket attn. Move it to attn; DSA attn_output (8 layers) sits in t4_k32 and is not separable. Bound >=0.254 ms/tok of ffn over-budget is attention. Top bucket stays ffn under all variants.
2. kv bucket silently dropped. 2k kv=0.072ms/step (0.024ms/tok); at 48,016-token "32k" capture full f16 KV=1.73ms/step=0.648ms/tok. `buckets.json` omitted kv; 32k attn over-budget +0.047 is not decidable under full-KV vs actual DSA; 2k unaffected.
3. Budget divisor: playbook says budget=floor/0.9; buckets.json used 1.0. ffn over is +0.976 at 1.0, +0.754 at 0.9, +0.412 at 0.78 (robust); attn flips sign at 0.9. Use floor/0.9.
4. 2k capture dropped 24.8% records; decode busy 700.28 vs client decode window 874.63 (80.1%); summed per-step spans 965ms exceed client window. 32k covers 186.27/189.08=98.5%. Use 32k as primary complete capture, 2k as lower-bound cross-check; do not claim 2k steps complete internally.
5. short capture decode busy 240ms > client window 170ms => phase segmentation leaks records; no published table uses short, label regime.
6. recurrent state floor is DRAM state read vs serial recurrence; should use irreducible_ms; over-budget is model artifact.
7. mtp family name-matched lower bound; expert kernels launch 33.3x/step at 2k vs 28 trunk MoE layers; ~5.3 launches/step (~25ms, 0.39ms/tok) belongs to MTP draft block and sits in experts bucket.
8. Prefill: MoE up+dn pair 29.62% (not 29.7) of 32k prefill; recompute 1.6916e14 flops / 5.25s = 32.2 TFLOP/s (not 31.8). Q8_0 qkvg GEMM: 32 layers*2*48016*18432*3072 / 4.303s = 40.4 TFLOP/s (plausible; derive in record). Compare MXFP4 vs Q8_0 rate only with same MMA mnemonic caveat.
9. indexer.attn_k/q_b tensors are in roofline attn but their kernels classify as linear/ffn; small leakage.

Verified: ffn/attn/embed-head shared weights divide by tokens_per_step; experts budget not divided by tps is conservative; expert per-token bytes 935,854,080 correct; 32k prefill shares exact; input hashes match files.

## Current MoE source facts (0f0e1e17)
- `nc_moe_mxfp4_up_act_t6_b16`: `dec.loom:1398`, grid `(16,10*n_tokens,16)`, 64 lanes, 1,671,168 B/expert stride, scales at +1,572,864, applies phi_16 and stores f32 (`:1522-1525`), **no zero-skipping**.
- `nc_moe_mxfp4_dn_km_sk2_w16`: `dn_km.loom:831`, grid `(6,10,n_tokens)`, 512 lanes, sk2 zero-skip ReLU² path.
- Prefill `nc_moe_pf_up_tm128_t6` / `dn_tm128_f16ys` at `pf.loom:3400/7644`, tile/sparse driven.
- **Up and down layouts differ**: down is lossless byte transpose K-major 128 blocks x 13,056 B (`dn_km.loom:138-430,831-850`); up is row-major split with **2-bit scale deltas** (`dec.loom:1068,1172-1190`, `pf.loom:6617`), not raw lossless MXFP4. `nc_weights.loom:3-4` "unified lossless K-major" is true for down, false for up; `:99` says T6 W1 2-bit scale packing.
- s_dec8 budgeted stage confirmed: stage tags `nc_prepare.loom:693-719`, selection `:144-147`, `is_t8de_st`/`is_dec8` `nc_verify.loom:802-822`; measured capture dec_mode==4. **Work is in `_t4` kernel**: per step t8e_t4 ~2450us vs t8e_t8 20us, roles swap in 2/19 steps (`nc_verify.loom:817-818,2833-2840`).
- s_dec1/s_dec4 split q8_0 `lin_mt` path confirmed (`nc_verify.loom:2841-2850`); fix must cover both.
- Incidental: short capture **does** run drafted t8de path (28 t8e_t4 +28 t8d per step, 7 steps ~3 tok/step); no `nc_lin_mt_*` in any capture.
- Timings vs CSVs (2k | short | 32k us): t8e_t4 79.4|88.1|91.3; t8d 80.0|80.6|81.8; up_act 169.3|179.3|144.2; dn_km 56.4|73.6|45.2; route 5.6|5.7|6.6; combine 4.7|4.6|4.6. Architect's 235/67.4/87/79.4 do not all reproduce; up_act 39% high, dn_km 20% high. t8e/t8d total 4.70 ms/step = 52% of ffn (not 61%). Bandwidth: up_act 16.71MB/169.3us=98.7 GB/s; dn_km 16.71/56.4=296 GB/s (>228 -> byte model/cache caveat). Directional 3.0-3.2x slower up vs down.
- D1 compatibility: size-reducing weight transform is supported pattern (`nc_weights.loom:76-83` router 6,291,456->3,145,728 via prep). But no prep produces MXFP4 from q8_0; needs new quantizing prep kernels with staged-input form (cannot in-place shrink); program is AUTO-GENERATED (`nc_epoch.loom:1-2`, `nc_verify.loom:1`) with hardcoded views (`nc_verify.loom:2824-2832`: view<13369344xi8>, view<2506752xi8>, view<3145728xi8>); D1 must regenerate program. Router requant needs top-10 selection-agreement test, not RMS only. D1 byte delta 445MB/step (+64.7 router) at 200-219 GB/s = -2.44ms/step (-0.80ms/tok), not -2.78/-0.91.
- Response of `nc_linear_q8_0_t4_k1536` gated on k==1536&&n==3072 = GDP attn_output; `t4_k32` mixes DSA attn_output and ffn; no per-launch k/n trace in CSV.

## Friction/gaps
- no committed generator analysis.json -> buckets.json; carve-outs exist only in JSON.
- no per-launch (k,n)/param-name trace in dispatches CSV; kernel name cannot resolve to tensor without source reading.
- record GGUF path sparse stub; roofline load() never reads data so stub passes.
- `nc_weights.loom:3-4` header contradicts code (`:99`, 2-bit scale packing).
- `nc_prepare.loom` comment says level-2 3-4 streams selects s_dec4_nd, code passes s_dec8.
- dual skill-tree check compares one inode twice.
