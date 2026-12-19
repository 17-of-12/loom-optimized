# A4 architect design v2 (qwen-architect revision, 2026-12-19) — reviewer pass 2 recorded

Pin: `nemochonk@0f0e1e17a6775a23f017228aa5f7d59e50ced9f1`.
This supersedes `PLAN-ARCHITECT.md` (kept for review trail). Addresses `PLAN-REVIEW.md` criticals/warnings and `AUDIT-INVESTIGATOR.md`.
Reviewer pass 2 (operator review, 2026-12-19) corrections are applied in place below and recorded in `PLAN-REVIEW.md` § Reviewer pass 2. A4 CPU-only static pre-work: `ab4/` compile reports + `records/d2p-static.json`.

## Goal and framing
The top over-budget bucket is ffn/shared+latent MoE decode (pre-move v1: +0.976 ms/tok @2k at divisor 1.0, +0.754 at playbook floor/0.9 — superseded, t4_k1536 was then counted in ffn; after A3 correction t4_k1536 -> attn: 2.718 vs 2.217 = +0.501 @2k, +0.354 @32k primary). D1 attacks the decode byte path; D2' attacks the prefill MXFP4 operand-decode path. D2 (fitted rank-768 shared expert) is DROPPED from Bundle A as an owner-decision model change (golden/near-tie cannot gate a controlled quality regression; decisions.md §8); if ever reopened it needs fixed lat_dn/lat_up basis fit on recorded production x_shortcut hidden states plus capability eval.

## Design 1 (D1) — MXFP4 requantization of always-on glue (same model, weight format)
q8_0 glue read per step: 31.76 MB/block x 28 MoE blocks (shared_up view<13369344xi8> + shared_dn + lat_dn view<2506752xi8> + lat_up; `nc_verify.loom:2824-2832`); t8e 19.03 MB + t8d 15.88 MB on s_dec8. MXFP4 halves each (same layout as routed up: 384 B/row fp4 data + 24 B/row scale at K=768 — 1 B per 32 elements, 96 B/row at K=3072, 128 B/row at K=4096; `dec.loom:1398` stride 1,671,168; scales +1,572,864): shared 13,369,344 -> 6,684,672 B (data 6,291,456 + scale 393,216); lat 2,506,752 -> 1,179,648 B data + 73,728 B scale each; router 3,145,728 -> 786,432 B data + 49,152 B scale. Delta 445 MB/step shared+lat; +64.7 MB router (509 MB total) optional.
Pricing at stated measured 200-219 GB/s: 445-509 MB/step = -2.03..-2.55 ms/step = -0.67..-0.84 ms/tok @2k. Post-A3 @2k 2.7181 -> 1.88-2.05 (straddles the corrected 2.2177 budget, divisor 0.9). @32k (2.667 tps) -0.76..-0.96 ms/tok (2.03/2.55 divided by 2.667). G6 price band per capture: @2k -0.67..-0.84 ms/tok (3.048 tps), @32k -0.76..-0.96 ms/tok (2.667 tps).
Implementation requirements:
- new quantizing prep kernels in staged-input form (cannot in-place shrink; precedent router 6,291,456 -> 3,145,728 at `nc_weights.loom:76-83`); existing nc_prep_mxfp4_* are lossless layout transforms only; up already uses 2-bit E8M0 deltas (`:99`, `dec.loom:1068,1172-1190`).
- dual-format residency: MXFP4 sidecar for decode readers; retain original q8_0 for prefill readers (`nc_lin_mt_q8_0_relu2_p2p`, `nc_linear_q8_0_wmma_128x256_f16x_shdn_latup_panelA_k64_f16out`, `nc_linear_bf16_q8_router_latdn[_panelA_k64]`) because prefill is compute-bound and MXFP4 WMMA runs 32.2 vs Q8_0 40.4 TFLOP/s. Cost +444 MB resident. The retained q8_0 view also keeps the dual-format lin1 set (`nc_lin_mt_q8_0` / `nc_lin_mt_q8_0_add` / `nc_lin_mt_f32`) working.
- new MXFP4 decode variants of `nc_t8e_moe_in_t4/t8`, `nc_t8d_shdn_latup_t8`, and split lin_mt-path glue for s_dec1/s_dec4/s_dec4_nd (`nc_verify.loom:2833-2850`); budgeted capture runs dec_mode==4/s_dec8 and work is in `_t4` (t8e_t4 is the dominant one: ~2,177 us/step at 2k, ~2,298 us/step at 32k; t8e_t8 is ~284 us/step at 2k — 27.4 launches/step x 10.36 us — and ~18 us/step at 32k; `nc_verify.loom:817-818,2833-2840`).
- router requant optional extension gated by top-10 selection agreement, not RMS alone.
- MTP glue branch (`mtp_shdn_latup_t1`, `mtp_su_ld_rg_t1`, ~365us/step) explicitly out of scope. Next in-bucket lever: dense FFN blk 0/1/38/39 Q8_0 (~82ms of 190ms ffn @2k).

## Design 2 (D2') — prefill MXFP4 GEMM operand pre-decode (same model, instruction/dataflow)
Current `nc_moe_pf_up_tm128_t6` / `nc_moe_pf_dn_tm128_f16ys` (`pf.loom:3400/7644`) decode MXFP4 in the vector.mma inner loop (TM=128, TN=256, K=768, N=4096, grid (16,max_tiles); workgroup 256 for pf_up / 512 for pf_dn per `records/d2p-static.json`; pf_up LDS 20,480 B: x_stage 18,432 + sc_lds 2,048, pf_dn LDS 34,816 B). Measured pair rate 32.2 TFLOP/s (1.6916e14 flops / 5.25s) vs 40.4 TFLOP/s for Q8_0 qkvg GEMM (32*2*48016*18432*3072 / 4.303s; same-MMA caveat). Hypothesis: v_perm/f16-pack decode sits on WMMA critical path.
Arms:
(i) control current kernel;
(ii) LDS pre-decode: decode 256 rows x 32 elem = 16,384 B f16 into LDS double buffer (32,768 B), overlap tile T+1 decode with tile T WMMA; inner loop becomes v_lds + vector.mma; use identical shifted-LUT decode (`pf.loom:3382`) so f16 values bit-identical;
(iii) VGPR decode-prefetch: 2-K-block register double buffer, no LDS growth.
Static pre-check (executed 2026-12-19; committed script `ab4/static_d2p.sh` under the **0.3.0** loom-compile, reports `ab4/compile/*.report.json`, summary `records/d2p-static.json`): current `pf_up` 192 VGPR (peak live 189) / 40 SGPR / 0 spill / 50 % occupancy / 20,480 B LDS, VGPR-limited (needs <= 168 to move tier); `pf_dn` 160 (peak 141) / 48 / 0 / 56 % / 34,816 B LDS, VGPR-limited (needs <= 144); decode siblings `up_act` 70 / 20 / 0 / 100 % / 0 B LDS (max_waves-limited) and `dn_km` 64 (peak 57) / 32 / 0 / 100 % / 8,192 B (max_waves-limited); t8e 116 / 30 / 0 / 75 % / 16,384 B and t8d 120 / 18 / 0 / 75 % / 8,448 B, both VGPR-limited (needs <= 96). All six roots compiled rc=0 under 0.3.0 (target amdgpu:gfx1151; per-root workgroup 256 / 512 / 64 / 512 / 256 / 128 for pf_up / pf_dn / up_act / dn_km / t8e / t8d, `records/d2p-static.json` `workgroup_flat`). Only the 0.3.0 reports are committed for this lane; the 0.2.0/0.3.0 agreement claim is not retained (no committed 0.2.0 reports). Arm (ii) LDS arithmetic (expected values, to be read from the arm compile reports): UP arm (ii) 20,480 + 32,768 B f16 double buffer = 53,248 B -> WG/CU drops 3 -> 1 at the 64 KB/CU boundary; DN arm (ii) 34,816 + 32,768 = 67,584 B > 64 KB/CU, does NOT fit -> DN arm (ii) must use a 64-row slice (58,368 B) or arm (iii) VGPR decode-prefetch; UP fallback is the x_stage 64-row double slice (9,216 B). Emulator only for static instruction mix; card is verdict.
Gates: winner >=38.0 TFLOP/s and >=+10% over control => proceed; 34-38 marginal/decide on end-to-end; <34 kill D2' and record stop reason; any golden divergence is a decode bug (expected bit-identical prefill).
Impact: pair 5.25s -> 4.19s at 40.4 (-1.06s, -6.0% of 17,727ms 32k prefill); realistic 4.45-4.70s at 36-38 TFLOP/s (1.6916e14/38e12 = 4.45, /36e12 = 4.70); saving 0.55-0.80s = -3.1..-4.5% of 17,727 ms 32k prefill.

## Cheap ablations (before card)
- D1 ab1 CPU: dequant/requant shared_up/dn, lat_up/dn to MXFP4; per-tensor rel_rms <=0.05, GEMV <=0.03. No NemoChonk x_shortcut hidden-state capture or calibrated KL reference exists yet: core D1 (no router) proceeds on CPU RMS/GEMV; the router is an optional extension gated by top-10 selection agreement (boundary rank correlation + agreement fraction) on a later instrumented x_shortcut capture. No calibrated KL reference yet => G2-G4 is the current gate set.
- D1 ab2 GPU microbench: real glue shapes (3072->4096, 4096->3072, 3072->768, 768->3072, 3072->512), T=1/8, >=100 iters; compare q8_0 rates t8e 219, t8d 200 GB/s. Gates: T=8 >=180 GB/s D1 as designed; 150-180 shared-only (drop lat); <150 infeasible as designed.
- D2' static CPU compile check (above), then ab2p GPU `ab_kernel.py` A/B arms (i)-(iii), tile shape, 10 random experts x full tiles + one partial tile (valid_rows=37), >=100 dispatches/arm, ABBA; rate from dispatch busy via profile_stats.py, not wall.
- Measured corrections used (post A3 fix): t8e_t4 79.4us, t8d 80.0us (per launch, 2k), up_act 169.3us (2k mean; 168/144 32k), dn_km 56.4us (2k); t8e+t8d 4.37ms/step at 2k (52.8% of ffn) and 4.36ms/step at 32k (56.6% of post-move ffn 7.70ms/step); up_act 98.7GB/s, dn_km 296GB/s (>228 -> L2/MALL byte-model caveat; directionally 3.0-3.2x); prefill MoE pair 29.62% of 32k prefill at 32.22 TFLOP/s; qkvg Q8_0 40.43 TFLOP/s.

## A3 record corrections (mandatory before A5; parent/implement owner)
- Move `nc_linear_q8_0_t4_k1536` 16.23ms (0.254ms/tok) @2k from ffn to attn (GDP attn_output; DSA attn_output in t4_k32 not separable).
- Add kv rows: 2k 0.072ms/step =0.024ms/tok; 32k 48,016-token full-f16-KV 1.73ms/step=0.648ms/tok with full-KV vs DSA undecidable caveat.
- Recompute budgets at divisor 0.9 (playbook §2.2; 1.0 kept as reference): after the t4_k1536 move, ffn @2k 2.7181 vs 2.2177 = +0.500 (1.0: +0.722); @32k 2.8884 vs 2.5346 = +0.354 (1.0: +0.607); attn @2k +0.084 (3.8096 vs 3.7259; 1.0: +0.456); attn @32k -0.079 (4.1794 vs 4.2582); top bucket stays ffn under both divisors.
- Document (do NOT move) the MTP inference as a caveat on the experts bucket: ~5.3 extra expert launches/step at 2k (33.29/step up_act+dn_km vs 28 trunk MoE layers) inferred MTP draft-block traffic; ~25 ms per 2k capture = ~1.19 ms/step = ~0.39 ms/tok. Inferred, not traced; the measured experts (active) sum is left unchanged.
- Coverage and record drop are different quantities: 32k = 98.5% decode-window coverage (186.271/189.083 ms) with 8.8% of records dropped; 2k = 80.1% (700.278/874.635 ms) with 24.8% dropped. 32k is primary, 2k is a lower-bound cross-check (its steps are not called internally complete); short capture decode busy 240.24 ms > client window 169.83 ms (phase segmentation leak) => never in any published table.
- Prefill pair corrected to 29.62% / 32.2 TFLOP/s; 40.4 derivation pasted.
- Roofline GGUF identity: record must state real strix shards match lock (parent re-hash 2026-12-19: acaa1922.../c874ab8b...), local sparse stub was metadata-only.
- New gen_buckets.py producing buckets.json byte-for-byte with self-check; align analyze.py classification.
- Recurrent state over-budget is model artifact (serial recurrence needs irreducible_ms); note.

## A5/A6 integration and gates
Two card candidates: D1 is the first A5/A6 card window; D2' is a separately leased block (never both in one window).
Window: one leased card block via scripts/window-lease.py, plus `opt-preflight.sh --package nemochonk --card --owner <lane> --deck-sha <sha>` as preflight; Inkling stop/scratch/measure/restore/verify hash + probe 391 (program 7f5aefe6..., storage 8d386b65..., deck 6db07d0a...); never a second loom-serve on held device.
Candidate build: extend package generator (AUTO-GENERATED headers `nc_epoch.loom:1-2`, `nc_verify.loom:1`) to emit sidecar params + decode/prefill variants with new views; if generator unavailable hand-patch via committed patcher (never edit pinned files in place) + file finding.
Gates:
G1 ab_kernel.py kernel tests for every changed kernel vs f32/numpy reference at real shapes (T=1/T=8; all glue shapes; s_dec1/s_dec4/s_dec4_nd/s_dec8 stage shapes; partial tile for D2').
G2 golden token-by-token + near-tie vs 0f0e1e17 (cached llama.cpp reference).
G3 agent tool-call gate (agent_golden.py).
G4 LEVEL=dev gates.sh (spec/consistency/ctx_admit/determinism/sampling).
G5 served-context re-check at served context (device memory +444MB; pool committed/cached/GTT read-back).
G6 ab_perf.py ABBA on 2k and 32k (32k primary) + full profile_stats.py: ffn delta within -0.67..-0.84ms/tok price band, tokens/step kept-token check, whole-row tok/s.
G7 undrafted run (draft off) to exercise s_dec1/s_dec4.
G8 Inkling restore + hash read-back + probe 391.
D2' same set with prefill-row assertions (32k prefill busy, MoE-pair share 29.62%).
Records: perf_log.jsonl + decisions.jsonl rows, gate/derive.py --check, TODO_CAMPAIGN update, walls.jsonl for stop reasons, docs/50 findings.

## Risks/edge cases
- Router requant changes top-10 routing; optional gate selection agreement; core D1 without router proceeds.
- Stage coverage s_dec1/s_dec4/s_dec4_nd untested by profile; G1/G7 cover.
- dn_km implied 296GB/s >228 => L2/MALL reuse; price D1 at 200-219 GB/s not 296.
- D2' LDS budget must be read from compile report not assumed; fallbacks x_stage 64-row or arm iii.
- D2' if both arms tie control, kill and file re-profile finding; do not force a win.
- +444MB resident under elastic pool; registration failure is restore-and-report.
- Every card command timeout-bounded; no sleep-and-poll.

## Incidental findings
1. `nc_weights.loom:3-4` "unified lossless K-major" true for down false for up (2-bit scale deltas at `:99`, `dec.loom:1068,1172-1190`, `pf.loom:6617`).
2. `nc_prepare.loom` comment level-2 3-4 streams selects s_dec4_nd, code passes s_dec8.
3. No committed analysis.json -> buckets.json generator.
4. Dispatch CSVs lack per-launch (k,n)/param-name trace.
5. roofline.py load() never reads tensor data; sparse stub passed; identity now verified remote.
6. Local gathered-row fix on one inode; dual-tree parity check cannot fail independently; upstream defective.
7. Experts bucket includes ~5.3 MTP launches/step (~0.39ms/tok @2k).
8. up vs down decode asymmetry 98.7 vs 296 GB/s; candidate later bundle.
